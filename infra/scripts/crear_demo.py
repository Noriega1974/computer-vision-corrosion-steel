#!/usr/bin/env python3
"""Seed the public demo: a "Demo" company with anonymized copies of the Corrida 3 test plates, plus a read-only demo user.

DRY RUN BY DEFAULT: without --aplicar it only reads and prints what it would create.
With --aplicar it creates (idempotent, safe to re-run):
1. The company `--empresa-nombre` (reused by name if it exists).
2. The Cognito user `--demo-email` (no email sent, permanent password, group `demo`) and its `usuarios` row (rol demo).
3. One block per plate in that company, named "Lámina <code>".
4. A copy of every measurement of the source block whose `nombre` starts with "<code>_": new ids, photo,
   thumbnail and result JSON copied under the Demo company, no `idem_key`, no real GPS, person names
   replaced by "PixelRust team", authorship set to the demo user. `origen_id_medicion` makes re-runs skip copies already made.
Never modifies or deletes anything in the source company, and never copies IDEM rows or measurements without a plate prefix.

Usage (the target is always explicit; the AWS account is verified before reading):
    python scripts/crear_demo.py --profile <profile> --expected-account <id12> \\
        --bucket <bucket> --user-pool-id <pool> [--region us-east-1]        # dry run
    python scripts/crear_demo.py ... --demo-password <password> --aplicar   # apply
Exit codes: 0 = ok (also on dry run), 1 = error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import detectar_huerfanos as det  # noqa: E402

NOMBRE_ANONIMO = "PixelRust team"
GRUPO_DEMO = "demo"
CAMPOS_S3 = ("s3_key_imagen", "s3_key_thumbnail", "s3_key_resultado")
CAMPOS_GPS = ("latitud_real", "longitud_real")
CAMPOS_NOMBRE_PERSONA = ("creado_por_nombre", "tomado_por_nombre")
DESCRIPCION_LAMINA = "Corrida 3 test plate (copy for the public demo)"
LAMINAS_POR_DEFECTO = ["C3-A6", "C3-B2", "C3-C5", "C3-D7"]


# ── Pure helpers ──

def validar_password(password: str) -> str | None:
    """Same policy as the user pool: 8+ characters with upper, lower and digit."""
    if len(password or "") < 8:
        return "La contraseña debe tener al menos 8 caracteres"
    if not re.search(r"[a-z]", password) or not re.search(r"[A-Z]", password) or not re.search(r"\d", password):
        return "La contraseña necesita mayúscula, minúscula y número"
    return None


def nombre_lamina(codigo: str) -> str:
    return f"Lámina {codigo}"


def pertenece_a_lamina(item: dict, codigo: str) -> bool:
    return str(item.get("nombre") or "").upper().startswith(f"{codigo.upper()}_")


def _a_decimal(valor: Any) -> Any:
    if isinstance(valor, float):
        return Decimal(str(valor))
    if isinstance(valor, dict):
        return {k: _a_decimal(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_a_decimal(v) for v in valor]
    return valor


def zonas_validas(zonas: Any) -> bool:
    """Same shape POST /empresas requires: a list of polygons with 3+ numeric lat/lng vertices."""
    if not isinstance(zonas, list) or not zonas:
        return False
    for z in zonas:
        puntos = z.get("puntos") if isinstance(z, dict) else None
        if not isinstance(puntos, list) or len(puntos) < 3:
            return False
        for p in puntos:
            if not isinstance(p, dict) or not all(
                isinstance(p.get(c), (int, float, Decimal)) and not isinstance(p.get(c), bool) for c in ("lat", "lng")
            ):
                return False
    return True


def zona_alrededor(coordenadas: dict, delta: float = 0.002) -> list[dict]:
    """Small square around a point, used when the source company has no valid zone."""
    lat, lng = Decimal(str(coordenadas["lat"])), Decimal(str(coordenadas["lng"]))
    d = Decimal(str(delta))
    return [{"puntos": [{"lat": lat - d, "lng": lng - d}, {"lat": lat - d, "lng": lng + d},
                        {"lat": lat + d, "lng": lng + d}, {"lat": lat + d, "lng": lng - d}]}]


def limpiar_resultado(cuerpo: bytes, id_punto: str, id_medicion: str, claves: dict[str, str], sub: str | None) -> bytes:
    """Rewrite a result JSON for its copy: new ids and keys, no GPS or idem_key, anonymized names. Invalid JSON is copied as is."""
    try:
        datos = json.loads(cuerpo)
    except ValueError:
        return cuerpo
    if not isinstance(datos, dict):
        return cuerpo

    def depurar(obj: Any) -> Any:
        if isinstance(obj, dict):
            salida = {}
            for k, v in obj.items():
                if k in CAMPOS_GPS or k == "idem_key":
                    continue
                salida[k] = NOMBRE_ANONIMO if k in CAMPOS_NOMBRE_PERSONA else depurar(v)
            return salida
        if isinstance(obj, list):
            return [depurar(v) for v in obj]
        return obj

    datos = depurar(datos)
    datos["id_punto"] = id_punto
    datos["id_medicion"] = id_medicion
    for campo, clave in claves.items():
        if campo in datos:
            datos[campo] = clave
    if sub:
        for campo in ("tomado_por_id", "usuario_id"):
            if campo in datos:
                datos[campo] = sub
    return json.dumps(datos, ensure_ascii=False).encode("utf-8")


def copiar_item(item: dict, id_bloque: str, bloque_nombre: str, empresa_id: str, id_medicion: str,
                claves: dict[str, str], sub: str | None) -> dict:
    """The copied DynamoDB item: same data and timestamps, new identity, no real GPS, no idem_key."""
    nuevo = {k: v for k, v in item.items() if k not in CAMPOS_GPS and k != "idem_key"}
    nuevo.update(claves)
    nuevo.update({"id_punto": id_bloque, "bloque_id": id_bloque, "bloque_nombre": bloque_nombre,
                  "empresa_id": empresa_id, "id_medicion": id_medicion,
                  "origen_id_medicion": item["id_medicion"]})
    for campo in CAMPOS_NOMBRE_PERSONA:
        if campo in nuevo:
            nuevo[campo] = NOMBRE_ANONIMO
    nuevo["creado_por_nombre"] = NOMBRE_ANONIMO
    if sub:
        nuevo["tomado_por_id"] = sub
        nuevo["usuario_id"] = sub
    return nuevo


# ── Reading ──

def _consultar_bloque(tabla, id_bloque: str) -> list[dict]:
    items: list[dict] = []
    kwargs: dict[str, Any] = {"KeyConditionExpression": Key("id_punto").eq(id_bloque)}
    while True:
        resp = tabla.query(**kwargs)
        items.extend(i for i in resp.get("Items", []) if str(i.get("sk", "")).startswith("MED#"))
        lek = resp.get("LastEvaluatedKey")
        if not lek:
            return items
        kwargs["ExclusiveStartKey"] = lek


def resolver_bloque_origen(bloques: list[dict], referencia: str, id_empresa_demo: str | None) -> dict:
    """The one source block whose id or `nombre` (case-insensitive) matches; error if none or several."""
    ref = referencia.strip().lower()
    candidatos = [b for b in bloques if b.get("empresa_id") != id_empresa_demo
                  and (str(b.get("id_bloque", "")).lower() == ref or str(b.get("nombre", "")).strip().lower() == ref)]
    if len(candidatos) != 1:
        raise RuntimeError(f"El bloque de origen '{referencia}' debe coincidir con exactamente uno ({len(candidatos)} encontrados)")
    return candidatos[0]


def _tamano(s3_client, bucket: str, clave: str) -> int | None:
    try:
        return int(s3_client.head_object(Bucket=bucket, Key=clave)["ContentLength"])
    except ClientError:
        return None


def planificar(ddb, s3_client, cognito_client, cfg: dict, args) -> dict:
    """Read-only: resolve the source block, the existing Demo objects and what would be copied."""
    empresas = det._scan_all(ddb.Table(cfg["tabla_empresas"]))
    bloques = det._scan_all(ddb.Table(cfg["tabla_bloques"]))
    usuarios = det._scan_all(ddb.Table(cfg["tabla_usuarios"]), ("id_usuario", "email", "rol", "cognito_sub"))
    t_med = ddb.Table(cfg["tabla_mediciones"])

    demo = [e for e in empresas if str(e.get("nombre", "")).strip().lower() == args.empresa_nombre.strip().lower()]
    if len(demo) > 1:
        raise RuntimeError(f"Hay {len(demo)} empresas llamadas '{args.empresa_nombre}'")
    empresa_demo = demo[0] if demo else None
    id_demo = empresa_demo["id_empresa"] if empresa_demo else None

    origen = resolver_bloque_origen(bloques, args.bloque_origen, id_demo)
    empresa_origen = next((e for e in empresas if e.get("id_empresa") == origen.get("empresa_id")), {})
    mediciones = _consultar_bloque(t_med, origen["id_bloque"])

    fila = next((u for u in usuarios if str(u.get("email", "")).lower() == args.demo_email.lower()), None)
    if fila and fila.get("rol") != GRUPO_DEMO:
        raise RuntimeError(f"Ya existe un usuario {args.demo_email} con rol '{fila.get('rol')}': no se toca")
    try:
        usuario_cognito = cognito_client.admin_get_user(UserPoolId=cfg["user_pool_id"], Username=args.demo_email)
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") != "UserNotFoundException":
            raise
        usuario_cognito = None

    laminas = []
    usadas: set[str] = set()
    for codigo in args.laminas:
        nombre = nombre_lamina(codigo)
        existente = next((b for b in bloques if b.get("empresa_id") == id_demo and b.get("nombre") == nombre), None) if id_demo else None
        a_copiar = [m for m in mediciones if pertenece_a_lamina(m, codigo)]
        if not a_copiar:
            raise RuntimeError(f"Ninguna medición del bloque '{origen.get('nombre')}' empieza con '{codigo}_'")
        ya = set()
        if existente:
            ya = {m.get("origen_id_medicion") for m in _consultar_bloque(t_med, existente["id_bloque"])}
        pendientes = [m for m in a_copiar if m["id_medicion"] not in ya]
        usadas.update(m["id_medicion"] for m in a_copiar)
        objetos, tamano, faltantes = 0, 0, 0
        for m in pendientes:
            for campo in CAMPOS_S3:
                if m.get(campo):
                    t = _tamano(s3_client, cfg["bucket_name"], m[campo])
                    if t is None:
                        faltantes += 1
                    else:
                        objetos += 1
                        tamano += t
        laminas.append({"codigo": codigo, "nombre": nombre, "bloque_existente": existente, "total": len(a_copiar),
                        "ya_copiadas": len(a_copiar) - len(pendientes), "pendientes": pendientes,
                        "objetos": objetos, "bytes": tamano, "faltantes": faltantes})

    return {"empresa_demo": empresa_demo, "empresa_origen": empresa_origen, "origen": origen,
            "sin_prefijo": len(mediciones) - len(usadas), "laminas": laminas,
            "fila_usuario": fila, "usuario_cognito": usuario_cognito}


def formatear_plan(plan: dict, args, aplicar: bool) -> str:
    cab = "APLICANDO" if aplicar else "SIMULACIÓN (no se escribe nada; usa --aplicar para ejecutar)"
    o = plan["origen"]
    lineas = [f"=== Crear demo: {cab} ==="]
    lineas.append(f"Bloque de origen: {o.get('nombre')} ({o['id_bloque']}), tipo_estructura={o.get('tipo_estructura') or '-'}")
    lineas.append("Empresa '%s': %s" % (args.empresa_nombre, "ya existe (%s)" % plan["empresa_demo"]["id_empresa"] if plan["empresa_demo"] else "se crearía"))
    lineas.append(f"Usuario demo {args.demo_email}: Cognito {'ya existe' if plan['usuario_cognito'] else 'se crearía'}, "
                  f"fila {'ya existe' if plan['fila_usuario'] else 'se crearía'}")
    total_objetos = total_bytes = total_med = 0
    for lam in plan["laminas"]:
        estado = "ya existe" if lam["bloque_existente"] else "se crearía"
        lineas.append(f"  {lam['nombre']} ({estado}): {lam['total']} mediciones, {lam['ya_copiadas']} ya copiadas, "
                      f"{len(lam['pendientes'])} por copiar, {lam['objetos']} objetos S3, {lam['bytes']} bytes"
                      + (f", {lam['faltantes']} objetos S3 no encontrados" if lam["faltantes"] else ""))
        total_objetos += lam["objetos"]
        total_bytes += lam["bytes"]
        total_med += len(lam["pendientes"])
    lineas.append(f"Mediciones sin prefijo de lámina (no se copian): {plan['sin_prefijo']}")
    lineas.append(f"Total por copiar: {total_med} mediciones, {total_objetos} objetos S3, {total_bytes / 1_048_576:.1f} MiB")
    return "\n".join(lineas)


# ── Writing ──

def asegurar_empresa(ddb, s3_client, cfg: dict, plan: dict, nombre: str) -> str:
    if plan["empresa_demo"]:
        return plan["empresa_demo"]["id_empresa"]
    o, eo = plan["origen"], plan["empresa_origen"]
    zonas = eo.get("zonas") if zonas_validas(eo.get("zonas")) else zona_alrededor(o["coordenadas"])
    id_empresa = f"EMP-{uuid.uuid4()}"
    item = {
        "id_empresa": id_empresa, "nombre": nombre,
        "departamento": eo.get("departamento") or o.get("departamento") or "-",
        "ciudad": eo.get("ciudad") or o.get("ciudad") or "-",
        "activa": True, "fecha_creacion": datetime.now(timezone.utc).isoformat(),
        "creado_por": "crear_demo", "zonas": _a_decimal(zonas),
    }
    if eo.get("tipo_material"):
        item["tipo_material"] = eo["tipo_material"]
    ddb.Table(cfg["tabla_empresas"]).put_item(Item=item)
    s3_client.put_object(Bucket=cfg["bucket_name"], Key=f"empresas/{id_empresa}/", Body=b"")
    return id_empresa


def asegurar_usuario(ddb, cognito_client, cfg: dict, plan: dict, args, id_empresa: str) -> tuple[str, str]:
    """Create or reuse the demo user in Cognito and `usuarios`. Returns (id_usuario, cognito_sub)."""
    pool, email = cfg["user_pool_id"], args.demo_email
    nuevo = plan["usuario_cognito"] is None
    if nuevo:
        creado = cognito_client.admin_create_user(
            UserPoolId=pool, Username=email, MessageAction="SUPPRESS",
            UserAttributes=[{"Name": "email", "Value": email}, {"Name": "email_verified", "Value": "true"},
                            {"Name": "given_name", "Value": "Demo"}],
        )
        atributos = creado["User"].get("Attributes") or creado["User"].get("UserAttributes") or []
    else:
        atributos = plan["usuario_cognito"].get("UserAttributes", [])
    sub = next((a["Value"] for a in atributos if a["Name"] == "sub"), None)
    id_usuario = (plan["fila_usuario"] or {}).get("id_usuario")
    try:
        cognito_client.admin_set_user_password(UserPoolId=pool, Username=email, Password=args.demo_password, Permanent=True)
        cognito_client.admin_add_user_to_group(UserPoolId=pool, Username=email, GroupName=GRUPO_DEMO)
        if not sub:
            raise RuntimeError("Cognito no devolvió el sub del usuario demo")
        fila = plan["fila_usuario"]
        if fila and fila.get("cognito_sub") != sub:
            # The Cognito user was recreated: point the surviving row at the new identity,
            # otherwise the API (which resolves users by cognito_sub) cannot find the visitor.
            ddb.Table(cfg["tabla_usuarios"]).update_item(
                Key={"id_usuario": id_usuario}, UpdateExpression="SET cognito_sub = :sub",
                ExpressionAttributeValues={":sub": sub},
            )
        if not fila:
            id_usuario = f"USR-{uuid.uuid4()}"
            ddb.Table(cfg["tabla_usuarios"]).put_item(Item={
                "id_usuario": id_usuario, "email": email, "nombre": "Demo visitor", "rol": GRUPO_DEMO,
                "empresa_id": id_empresa, "activo": True, "cognito_sub": sub,
                "fecha_creacion": datetime.now(timezone.utc).isoformat(), "creado_por": "crear_demo",
            })
    except Exception:
        if nuevo:
            try:
                cognito_client.admin_delete_user(UserPoolId=pool, Username=email)
            except Exception as e:  # noqa: BLE001 - report, keep the original error
                print(f"AVISO: no se pudo deshacer el usuario Cognito {email}: {e}", file=sys.stderr)
        raise
    return id_usuario, sub


def asegurar_bloque(ddb, s3_client, cfg: dict, plan: dict, lam: dict, id_empresa: str, id_creador: str) -> str:
    if lam["bloque_existente"]:
        return lam["bloque_existente"]["id_bloque"]
    o = plan["origen"]
    id_bloque = f"BLQ-{uuid.uuid4()}"
    item = {
        "id_bloque": id_bloque, "empresa_id": id_empresa, "nombre": lam["nombre"], "descripcion": DESCRIPCION_LAMINA,
        "coordenadas": o["coordenadas"], "ciudad": o.get("ciudad"), "departamento": o.get("departamento"),
        "activo": True, "fecha_creacion": datetime.now(timezone.utc).isoformat(),
        "creado_por_id": id_creador, "creado_por_nombre": NOMBRE_ANONIMO,
    }
    for campo in ("tipo_estructura", "grosor_mm"):
        if o.get(campo) is not None:
            item[campo] = o[campo]
    item = {k: v for k, v in item.items() if v is not None}
    ddb.Table(cfg["tabla_bloques"]).put_item(Item=item)
    bucket = cfg["bucket_name"]
    s3_client.put_object(Bucket=bucket, Key=f"empresas/{id_empresa}/{id_bloque}/", Body=b"")
    portada = o.get("portada_key")
    if portada:
        nueva = f"empresas/{id_empresa}/{id_bloque}/portada/{portada.rsplit('/', 1)[-1]}"
        s3_client.copy_object(Bucket=bucket, Key=nueva, CopySource={"Bucket": bucket, "Key": portada})
        ddb.Table(cfg["tabla_bloques"]).update_item(
            Key={"id_bloque": id_bloque}, UpdateExpression="SET portada_key = :k",
            ExpressionAttributeValues={":k": nueva})
    return id_bloque


def copiar_medicion(ddb, s3_client, cfg: dict, item: dict, id_bloque: str, nombre_bloque: str, id_empresa: str,
                    sub: str) -> None:
    bucket = cfg["bucket_name"]
    id_medicion = f"MED-{uuid.uuid4()}"
    prefijo = f"empresas/{id_empresa}/{id_bloque}"
    sufijos = {"s3_key_imagen": f"{id_medicion}.jpg", "s3_key_thumbnail": f"{id_medicion}_thumb.jpg",
               "s3_key_resultado": f"{id_medicion}.json"}
    claves = {c: f"{prefijo}/{sufijos[c]}" for c in CAMPOS_S3 if item.get(c)}
    escritas: list[str] = []
    try:
        for campo, destino in claves.items():
            if campo == "s3_key_resultado":
                cuerpo = s3_client.get_object(Bucket=bucket, Key=item[campo])["Body"].read()
                s3_client.put_object(Bucket=bucket, Key=destino, ContentType="application/json",
                                     Body=limpiar_resultado(cuerpo, id_bloque, id_medicion, claves, sub))
            else:
                s3_client.copy_object(Bucket=bucket, Key=destino, CopySource={"Bucket": bucket, "Key": item[campo]})
            escritas.append(destino)
        nuevo = copiar_item(item, id_bloque, nombre_bloque, id_empresa, id_medicion, claves, sub)
        ddb.Table(cfg["tabla_mediciones"]).put_item(Item=nuevo, ConditionExpression="attribute_not_exists(sk)")
    except Exception:
        for clave in escritas:
            try:
                s3_client.delete_object(Bucket=bucket, Key=clave)
            except Exception as e:  # noqa: BLE001
                print(f"AVISO: no se pudo borrar la copia parcial {clave}: {e}", file=sys.stderr)
        raise


def aplicar_plan(ddb, s3_client, cognito_client, cfg: dict, plan: dict, args) -> dict[str, int]:
    id_empresa = asegurar_empresa(ddb, s3_client, cfg, plan, args.empresa_nombre)
    id_usuario, sub = asegurar_usuario(ddb, cognito_client, cfg, plan, args, id_empresa)
    hecho = {"bloques": 0, "mediciones": 0, "omitidas": 0}
    for lam in plan["laminas"]:
        existia = bool(lam["bloque_existente"])
        id_bloque = asegurar_bloque(ddb, s3_client, cfg, plan, lam, id_empresa, id_usuario)
        hecho["bloques"] += 0 if existia else 1
        hecho["omitidas"] += lam["ya_copiadas"]
        for item in lam["pendientes"]:
            copiar_medicion(ddb, s3_client, cfg, item, id_bloque, lam["nombre"], id_empresa, sub)
            hecho["mediciones"] += 1
    return hecho


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Crea la empresa y el usuario de la demo pública (simulación por defecto).")
    parser.add_argument("--region", default=det.DEFAULT_CONFIG["region"], help="Región AWS (por defecto REGION o us-east-1).")
    parser.add_argument("--profile", default=None, help="Perfil de AWS CLI a usar.")
    parser.add_argument("--expected-account", required=True, help="ID de cuenta AWS (12 dígitos) que se espera; si difiere, aborta.")
    parser.add_argument("--bucket", required=True, help="Bucket S3 de imágenes.")
    parser.add_argument("--user-pool-id", required=True, help="ID del User Pool de Cognito.")
    parser.add_argument("--bloque-origen", default="Bloque J", help="Nombre o id del bloque que contiene las láminas.")
    parser.add_argument("--laminas", nargs="+", default=LAMINAS_POR_DEFECTO, help="Códigos de lámina (prefijo del nombre de la foto).")
    parser.add_argument("--demo-email", default="demo@example.com", help="Email del usuario demo.")
    parser.add_argument("--demo-password", default=None, help="Contraseña permanente del usuario demo (obligatoria con --aplicar).")
    parser.add_argument("--empresa-nombre", default="Demo", help="Nombre de la empresa de la demo.")
    parser.add_argument("--aplicar", action="store_true", help="Crea los datos (sin esto solo simula).")
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code in (0, None) else 1

    if args.aplicar:
        error = validar_password(args.demo_password or "")
        if error:
            print(f"ERROR: --demo-password inválida: {error}", file=sys.stderr)
            return 1

    cfg = {**det.DEFAULT_CONFIG, "region": args.region, "bucket_name": args.bucket, "user_pool_id": args.user_pool_id}
    try:
        session = boto3.Session(profile_name=args.profile, region_name=cfg["region"])
        det._verificar_cuenta(session, args.expected_account)
        ddb = session.resource("dynamodb", region_name=cfg["region"])
        s3 = session.client("s3", region_name=cfg["region"])
        cognito = session.client("cognito-idp", region_name=cfg["region"])
        plan = planificar(ddb, s3, cognito, cfg, args)
        print(formatear_plan(plan, args, args.aplicar))
        if args.aplicar:
            hecho = aplicar_plan(ddb, s3, cognito, cfg, plan, args)
            print(f"Hecho: {hecho['bloques']} bloques creados, {hecho['mediciones']} mediciones copiadas, "
                  f"{hecho['omitidas']} ya existentes omitidas.")
    except Exception as e:  # noqa: BLE001 - any failure is exit 1
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
