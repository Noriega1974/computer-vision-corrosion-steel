"""pf-corrosion measurements Lambda.

Storage: merged points+measurements table; measurement records use sort key "MED#{timestamp}".
`id_punto` is opaque here (today it holds the block id, BLQ-...). No POST: measurements are
created by lambda_src/inference. Every read is filtered by the caller's empresa_id unless the
caller is super_admin.

Routes:
GET    /mediciones/{id_punto}      history of one point (?limite, ?resumen=1, ?id_medicion, ?desde/?hasta)
GET    /mediciones/resumen-diario  per-day aggregates (UTC-5) for ?anio=YYYY
GET    /indicadores                global indicators (see `_indicadores`)
GET    /mediciones/recientes       latest N measurements (?limit, ?resumen=1, ?desde/?hasta)
DELETE /mediciones/{id_punto}      delete one (?id_medicion=MED-...; tecnico only their own)
POST   /mediciones/lote/{eliminar,mover,renombrar}  batch actions (max 100 items)
PATCH  /mediciones/{id_punto}      rename a photo (admin/super_admin)
"""
import json
import math
import logging
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Attr, Key

logger = logging.getLogger()
logger.setLevel(logging.INFO)

TABLA_MEDICIONES = os.environ["TABLA_MEDICIONES"]
TABLA_USUARIOS = os.environ["TABLA_USUARIOS"]
TABLA_BLOQUES = os.environ["TABLA_BLOQUES"]
TABLA_EMPRESAS = os.environ["TABLA_EMPRESAS"]
BUCKET_NAME = os.environ["BUCKET_NAME"]
REGION = os.environ["REGION"]

SK_MEDICION_PREFIJO = "MED#"

# Roles that can delete, move and rename measurements (cliente is read-only).
ROLES_GESTION = ("super_admin", "admin", "tecnico")
CAMPOS_S3 = ("s3_key_imagen", "s3_key_thumbnail", "s3_key_resultado")
LOTE_MAX = 100

LIMITE_RECIENTES_MAX = 1000
LIMITE_PUNTO_MAX = 500
# Page cap per query: bounds the cost when the company filter drops almost everything
# (the DynamoDB Limit counts items BEFORE the filter).
MAX_PAGINAS = 40
# Heavy fields (masks, detections, ...) the gallery does not use: omitted with ?resumen=1 so 1000
# measurements fit the 6 MB response. `area_base` is kept (the gallery shows what the % was
# computed on); the plate outline is dropped like the masks.
CAMPOS_PESADOS = ("mascaras", "detecciones", "inferencia_local", "clima", "contorno_placa")

# Same rule as lambda_src/inference (_nombre_foto); copied because no module is shared between lambdas.
NOMBRE_MAX = 80
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")

# Colombia has no daylight saving time: the local day is always UTC-5.
TZ_LOCAL = timezone(timedelta(hours=-5))
_FECHA_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
# First year with data, and page cap of the daily summary (each page reads up to 1 MB; bounds the
# cost when the filter drops almost everything).
ANIO_MIN = 2026
MAX_PAGINAS_RESUMEN = 200

dynamodb = boto3.resource("dynamodb", region_name=REGION)
tabla = dynamodb.Table(TABLA_MEDICIONES)
tabla_usuarios = dynamodb.Table(TABLA_USUARIOS)
tabla_bloques = dynamodb.Table(TABLA_BLOQUES)
tabla_empresas = dynamodb.Table(TABLA_EMPRESAS)
# Low-level client (with boto3 type conversion) for TransactWriteItems.
cliente_ddb = dynamodb.meta.client
s3 = boto3.client("s3", region_name=REGION)


class DecimalEncoder(json.JSONEncoder):
    """Convert Decimal to float when serializing the JSON response."""
    def default(self, obj):
        if isinstance(obj, Decimal):
            return float(obj)
        return super().default(obj)


def _respuesta(codigo: int, cuerpo) -> dict:
    return {
        "statusCode": codigo,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
        },
        "body": json.dumps(cuerpo, ensure_ascii=False, cls=DecimalEncoder),
    }


def _claims(event: dict) -> dict:
    return event.get("requestContext", {}).get("authorizer", {}).get("claims", {})


def _resolver_usuario_actual(event: dict) -> dict | None:
    """Full `usuarios` item (role, empresa_id, id_usuario, ...) of the caller, by JWT `sub`, via the
    cognito-sub-index GSI. Same code as api_usuarios/handler.py (no shared module between lambdas).
    """
    sub = _claims(event).get("sub", "")
    if not sub:
        return None
    resp = tabla_usuarios.query(
        IndexName="cognito-sub-index",
        KeyConditionExpression=Key("cognito_sub").eq(sub),
        Limit=1,
    )
    items = resp.get("Items", [])
    return items[0] if items else None


def _usuario_actual(event: dict) -> dict | None:
    """Memoize `_resolver_usuario_actual` per invocation (on the event) so `usuarios` is read once."""
    if not isinstance(event, dict):
        return _resolver_usuario_actual(event)
    if "_usuario_actual_cache" not in event:
        event["_usuario_actual_cache"] = _resolver_usuario_actual(event)
    return event["_usuario_actual_cache"]


# ── Read-only demo role ──
# Same code in api_usuarios, api_puntos, api_mediciones and inference (no shared module): keep the four in sync.

ROL_DEMO = "demo"
MENSAJE_DEMO_SOLO_LECTURA = "La cuenta de demostración es de solo lectura"
METODOS_LECTURA = ("GET", "HEAD", "OPTIONS")


def _es_demo_por_claims(event: dict) -> bool:
    """True if the JWT `cognito:groups` claim lists `demo` (string "demo", "[a demo]", "a,demo" or a list)."""
    try:
        grupos = _claims(event).get("cognito:groups", "")
    except Exception:
        return True  # unreadable claims on a write: fail closed
    if isinstance(grupos, (list, tuple, set)):
        nombres = [str(g) for g in grupos]
    else:
        nombres = re.split(r"[\s,\[\]]+", str(grupos or ""))
    return ROL_DEMO in {n.strip("\"'") for n in nombres}


def _rechazo_demo(event: dict) -> dict | None:
    """403 for any non-read request of a demo caller, detected by JWT group or by the `usuarios` row.
    Server-side enforcement: hiding buttons in the web is not a control.
    """
    if str(event.get("httpMethod") or "").upper() in METODOS_LECTURA:
        return None
    if _es_demo_por_claims(event):
        return _respuesta(403, {"error": MENSAJE_DEMO_SOLO_LECTURA})
    usuario = _usuario_actual(event)
    if usuario and usuario.get("rol") == ROL_DEMO:
        return _respuesta(403, {"error": MENSAJE_DEMO_SOLO_LECTURA})
    return None


# ── Deactivated account or affiliation ──
# Same code in api_mediciones, api_puntos and inference (no shared module): keep the three in sync.

MENSAJE_CUENTA_DESACTIVADA = "Tu cuenta está desactivada. Pide ayuda a un administrador"
MENSAJE_AFILIACION_DESACTIVADA = "Tu afiliación está desactivada. Pide ayuda a un administrador"


def _rechazo_cuenta_inactiva(creador: dict | None) -> dict | None:
    """403 if the user (`activo=false`) or their affiliation (`activa=false`) was deactivated, else
    None. super_admin and users without a record are skipped (each route checks the role itself).
    Without this, a still-valid token would keep working until Cognito expires it.
    """
    if not creador or creador.get("rol") == "super_admin":
        return None
    if creador.get("activo") is False:
        return _respuesta(403, {"error": MENSAJE_CUENTA_DESACTIVADA})
    empresa_id = creador.get("empresa_id")
    if empresa_id:
        empresa = tabla_empresas.get_item(Key={"id_empresa": empresa_id}).get("Item")
        if empresa and empresa.get("activa") is False:
            return _respuesta(403, {"error": MENSAJE_AFILIACION_DESACTIVADA})
    return None


def _agregar_url_imagen(items: list) -> list:
    """Add presigned S3 URLs (valid 1 hour) to each measurement.

    `url_thumbnail` points to the ~400px thumbnail used by gallery cards. Measurements created before
    2026-08-18 have no `s3_key_thumbnail`; for those it falls back to the original image, so the
    frontend can always use url_thumbnail when present.
    """
    for item in items:
        if item.get("s3_key_imagen"):
            try:
                item["url_imagen"] = s3.generate_presigned_url(
                    "get_object",
                    Params={"Bucket": BUCKET_NAME, "Key": item["s3_key_imagen"]},
                    ExpiresIn=3600,
                )
            except Exception as e:
                logger.warning("No se pudo generar URL prefirmada para %s: %s", item["s3_key_imagen"], e)
                item["url_imagen"] = None

        clave_thumb = item.get("s3_key_thumbnail")
        if clave_thumb:
            try:
                item["url_thumbnail"] = s3.generate_presigned_url(
                    "get_object",
                    Params={"Bucket": BUCKET_NAME, "Key": clave_thumb},
                    ExpiresIn=3600,
                )
            except Exception as e:
                logger.warning("No se pudo generar URL prefirmada para %s: %s", clave_thumb, e)
                item["url_thumbnail"] = item.get("url_imagen")
        else:
            item["url_thumbnail"] = item.get("url_imagen")
    return items


def _consultar(kwargs: dict, limite: int) -> list:
    """Run `tabla.query` page by page until `limite` items pass the FilterExpression (or pages / MAX_PAGINAS run out)."""
    items = []
    for _ in range(MAX_PAGINAS):
        resp = tabla.query(**kwargs)
        items.extend(resp.get("Items", []))
        ultima = resp.get("LastEvaluatedKey")
        if len(items) >= limite or not ultima:
            break
        kwargs = {**kwargs, "ExclusiveStartKey": ultima}
    return items[:limite]


def _mediciones_de_punto(id_punto: str) -> list:
    """All measurements of a point (no company filter)."""
    return _consultar(
        {"KeyConditionExpression": Key("id_punto").eq(id_punto) & Key("sk").begins_with(SK_MEDICION_PREFIJO)},
        sys.maxsize,
    )


def _puede_gestionar(usuario: dict | None) -> bool:
    return bool(usuario) and usuario.get("rol") in ROLES_GESTION


def _item_permitido(usuario: dict, item: dict) -> bool:
    """super_admin sees everything; others only their own company (a user without company sees none)."""
    if usuario.get("rol") == "super_admin":
        return True
    empresa = usuario.get("empresa_id")
    return bool(empresa) and item.get("empresa_id") == empresa


def _sub(event: dict) -> str:
    return _claims(event).get("sub", "") or ""


def _es_del_usuario(item: dict, sub: str) -> bool:
    """The measurement was taken by `sub` (inference stores the Cognito `sub` in `tomado_por_id` and `usuario_id`)."""
    return bool(sub) and sub in (item.get("tomado_por_id"), item.get("usuario_id"))


def _ajenas_para_tecnico(creador: dict, sub: str, items: list) -> list:
    """Technician rule: only moves, deletes and renames what they took themselves. Returns [] for other roles."""
    if creador.get("rol") != "tecnico":
        return []
    return [i for i in items if not _es_del_usuario(i, sub)]


def _rechazo_ajenas(n: int, accion: str) -> dict:
    if n == 1:
        msg = f"Solo puedes {accion} las mediciones que tomaste tú. Quita la medición ajena e inténtalo de nuevo"
    else:
        msg = f"Solo puedes {accion} las mediciones que tomaste tú. {n} de la selección son de otra persona; quítalas e inténtalo de nuevo"
    return _respuesta(403, {"error": msg, "cantidad_ajenas": n})


# Light attributes read with ?resumen=1. Reading the full item and dropping CAMPOS_PESADOS
# afterwards still pays to deserialize every mask polygon (~8 s for 49 items on a 128 MB Lambda).
CAMPOS_LIVIANOS = (
    "id_punto", "sk", "id_medicion", "tipo_registro", "timestamp", "nombre", "notas",
    "lote_id", "lote_nombre",
    "area_corroida_pct", "area_base", "area_corroida_pct_foto", "nivel_corrosion",
    "confianza_promedio", "modelo", "fuente",
    "bloque_id", "bloque_nombre", "empresa_id", "usuario_id", "tomado_por_id",
    "creado_por_nombre", "latitud_real", "longitud_real", "tiempo_procesamiento_ms",
    "tiempo_subida_s", "s3_key_imagen", "s3_key_thumbnail", "s3_key_resultado",
    "reanalizado_en", "analisis_anterior",
)


def _proyeccion_liviana(kwargs: dict) -> dict:
    """Add a ProjectionExpression with only CAMPOS_LIVIANOS (keeps any ExpressionAttributeNames already present)."""
    nombres = {f"#c{i}": c for i, c in enumerate(CAMPOS_LIVIANOS)}
    return {
        **kwargs,
        "ProjectionExpression": ", ".join(nombres),
        "ExpressionAttributeNames": {**kwargs.get("ExpressionAttributeNames", {}), **nombres},
    }


def _sin_campos_pesados(items: list) -> list:
    for item in items:
        for campo in CAMPOS_PESADOS:
            item.pop(campo, None)
    return items


# ── Local days (UTC-5) ──

def _fecha_estricta(valor) -> date | None:
    """Valid YYYY-MM-DD or None."""
    if not isinstance(valor, str) or not _FECHA_RE.fullmatch(valor):
        return None
    try:
        return date.fromisoformat(valor)
    except ValueError:
        return None


def _inicio_dia_utc(dia: date) -> str:
    """First instant (UTC, ISO without zone: sorts like the stored timestamps) of local day `dia`."""
    return datetime(dia.year, dia.month, dia.day, tzinfo=TZ_LOCAL).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def _fin_dia_utc(dia: date) -> str:
    """Last instant of local day `dia` (inclusive upper bound for BETWEEN)."""
    siguiente = datetime(dia.year, dia.month, dia.day, tzinfo=TZ_LOCAL) + timedelta(days=1)
    return (siguiente.astimezone(timezone.utc) - timedelta(microseconds=1)).strftime("%Y-%m-%dT%H:%M:%S.%f") + "+00:00"


def _dia_local(timestamp) -> str | None:
    """'YYYY-MM-DD' of the local day (UTC-5) of an ISO timestamp; None if unparseable. Without a zone UTC is assumed (as stored)."""
    if not isinstance(timestamp, str):
        return None
    try:
        dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TZ_LOCAL).date().isoformat()


def _limite(valor, defecto: int, maximo: int) -> int | None:
    """Integer clamped to 1..maximo; `defecto` if missing; None if not numeric."""
    if valor is None or valor == "":
        return defecto
    try:
        return max(1, min(int(str(valor).strip()), maximo))
    except ValueError:
        return None


def _limite_pedido(qp: dict):
    """Raw limit value: `limit` and `limite` are both accepted (first one with a value; `limit` wins)."""
    for nombre in ("limit", "limite"):
        valor = qp.get(nombre)
        if valor is not None and valor != "":
            return valor
    return None


ERROR_LIMITE = {"error": "El límite debe ser un número entero. Corrígelo e inténtalo de nuevo"}
ERROR_RANGO = {"error": "El rango de fechas no es válido. Elige fechas del calendario e inténtalo de nuevo"}


def _numero(valor) -> float | None:
    """Finite float or None (percentages are stored as str in DynamoDB)."""
    try:
        n = float(valor)
    except (TypeError, ValueError):
        return None
    return n if n == n and n not in (float("inf"), float("-inf")) else None


def _nivel(valor) -> int | None:
    n = _numero(valor)
    return int(n) if n is not None and n in (0, 1, 2, 3) else None


CAMPOS_RESUMEN = ("id_punto", "sk", "timestamp", "nivel_corrosion", "area_corroida_pct", "lote_id", "empresa_id")


def _resumen_diario(event: dict) -> dict:
    """GET /mediciones/resumen-diario?anio=YYYY[&id_punto=...]: per-local-day aggregates for the yearly
    bar and day boxes. Read-only. With id_punto it queries the primary key (sk range); otherwise the
    tipo-timestamp-index GSI. Same company rule as the other listings.
    """
    qp = event.get("queryStringParameters") or {}
    try:
        anio = int(qp.get("anio", ""))
    except (TypeError, ValueError):
        anio = 0
    if not (ANIO_MIN <= anio <= 9999):
        return _respuesta(400, {"error": f"Elige un año válido (desde {ANIO_MIN}) e inténtalo de nuevo"})
    id_punto = (qp.get("id_punto") or "").strip() or None

    creador = _usuario_actual(event)
    es_super = bool(creador) and creador.get("rol") == "super_admin"

    inicio = _inicio_dia_utc(date(anio, 1, 1))
    fin = _fin_dia_utc(date(anio, 12, 31))
    nombres = {f"#c{i}": c for i, c in enumerate(CAMPOS_RESUMEN)}
    kwargs = {
        "ProjectionExpression": ", ".join(nombres),
        "ExpressionAttributeNames": nombres,
    }
    if id_punto:
        kwargs["KeyConditionExpression"] = Key("id_punto").eq(id_punto) & Key("sk").between(f"{SK_MEDICION_PREFIJO}{inicio}", f"{SK_MEDICION_PREFIJO}{fin}")
    else:
        kwargs["IndexName"] = "tipo-timestamp-index"
        kwargs["KeyConditionExpression"] = Key("tipo_registro").eq("medicion") & Key("timestamp").between(inicio, fin)
    if not es_super:
        # Viewing another company is super_admin only.
        kwargs["FilterExpression"] = Attr("empresa_id").eq(creador.get("empresa_id") if creador else None)
    elif (qp.get("empresa_id") or "").strip():
        # super_admin sees all, and may narrow to one company (?empresa_id=EMP-...).
        kwargs["FilterExpression"] = Attr("empresa_id").eq(qp["empresa_id"].strip())

    items, truncado = [], False
    for pagina in range(MAX_PAGINAS_RESUMEN):
        resp = tabla.query(**kwargs)
        items.extend(resp.get("Items", []))
        ultima = resp.get("LastEvaluatedKey")
        if not ultima:
            break
        if pagina == MAX_PAGINAS_RESUMEN - 1:
            truncado = True
        kwargs = {**kwargs, "ExclusiveStartKey": ultima}

    dias: dict = {}
    lotes_total, imagenes, en_lotes = set(), 0, 0
    for it in items:
        dia = _dia_local(it.get("timestamp"))
        if not dia or not dia.startswith(f"{anio:04d}-"):
            continue
        d = dias.setdefault(dia, {"fecha": dia, "total": 0, "por_nivel": [0, 0, 0, 0], "_lotes": {}, "peor_nivel": None, "max_pct": None, "min_pct": None,
                                                "_sum_pct": 0.0, "_n_pct": 0, "_sum_niv": 0, "_n_niv": 0})
        d["total"] += 1
        imagenes += 1
        nivel = _nivel(it.get("nivel_corrosion"))
        if nivel is not None:
            d["por_nivel"][nivel] += 1
            d["_sum_niv"] += nivel
            d["_n_niv"] += 1
            d["peor_nivel"] = nivel if d["peor_nivel"] is None else max(d["peor_nivel"], nivel)
        pct = _numero(it.get("area_corroida_pct"))
        if pct is not None:
            d["max_pct"] = pct if d["max_pct"] is None else max(d["max_pct"], pct)
            d["min_pct"] = pct if d["min_pct"] is None else min(d["min_pct"], pct)
            d["_sum_pct"] += pct
            d["_n_pct"] += 1
        lote = it.get("lote_id")
        if lote:
            d["_lotes"][lote] = d["_lotes"].get(lote, 0) + 1
            lotes_total.add(lote)
            en_lotes += 1

    salida = []
    for dia in sorted(dias):
        d = dias[dia]
        lotes = d.pop("_lotes")
        # Daily averages (over measurements that have the value): feed the panel trend. nivel_ponderado = mean level rounded to nearest.
        n_pct, n_niv = d.pop("_n_pct"), d.pop("_n_niv")
        suma_pct, suma_niv = d.pop("_sum_pct"), d.pop("_sum_niv")
        d["promedio_pct"] = suma_pct / n_pct if n_pct else None
        d["nivel_promedio"] = round(suma_niv / n_niv, 2) if n_niv else None
        d["nivel_ponderado"] = int(math.floor(suma_niv / n_niv + 0.5)) if n_niv else None
        d["lotes"] = {"count": len(lotes), "imagenes": sum(lotes.values())}
        salida.append(d)
    return _respuesta(200, {
        "anio": anio,
        "id_punto": id_punto,
        "dias": salida,
        "totales": {"imagenes": imagenes, "lotes": len(lotes_total), "imagenes_en_lotes": en_lotes},
        "truncado": truncado,
    })


# ── Global indicators (GET /indicadores) ──

VENTANA_DIAS = 30
LISTA_SUBIERON_MAX = 10
PAGINA_ESTADO = 100  # items per page when looking for the last two days of a point
MAX_PAGINAS_ESTADO = 10  # page cap per point (bounds the cost of a huge point)


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _nivel_ponderado(suma_niveles: int, n: int) -> int | None:
    """Mean of levels, rounded half-up (same as resumen-diario)."""
    return int(math.floor(suma_niveles / n + 0.5)) if n else None


def _puntos_en_alcance(creador: dict, empresa_filtro: str | None) -> list:
    """Active points (blocks) in the caller scope: super_admin all or `empresa_filtro`; others their company.
    Reads `bloques` with a projection (same source as GET /bloques).
    """
    nombres = {"#i": "id_bloque", "#n": "nombre", "#a": "activo", "#e": "empresa_id"}
    kwargs: dict = {"ProjectionExpression": "#i, #n, #a, #e", "ExpressionAttributeNames": nombres}
    if creador.get("rol") == "super_admin":
        empresa = empresa_filtro
    else:
        empresa = creador.get("empresa_id")
        if not empresa:
            return []  # no company: sees no point
    if empresa:
        operacion = tabla_bloques.query
        kwargs["IndexName"] = "empresa_id-index"
        kwargs["KeyConditionExpression"] = Key("empresa_id").eq(empresa)
    else:
        operacion = tabla_bloques.scan
    items: list = []
    for _ in range(MAX_PAGINAS_RESUMEN):
        resp = operacion(**kwargs)
        items.extend(resp.get("Items", []))
        ultima = resp.get("LastEvaluatedKey")
        if not ultima:
            break
        kwargs = {**kwargs, "ExclusiveStartKey": ultima}
    return [b for b in items if b.get("activo") is not False and b.get("id_bloque")]


def _estado_actual(id_punto: str, truncado: list | None = None) -> dict | None:
    """State of a point on its last measured local day and the previous one.

    One Query per point (ScanIndexForward=False, minimal projection) paging only until 3 distinct
    local days are seen (the third confirms the second is complete) or the partition ends, capped
    by MAX_PAGINAS_ESTADO. Cost: O(P) sequential queries, P < 200. Returns None if the point has
    no measurements. If the cap is hit with the partition unfinished, the id goes to `truncado`
    (the state may be incomplete).
    """
    nombres = {"#t": "timestamp", "#n": "nivel_corrosion", "#p": "area_corroida_pct"}
    kwargs = {
        "KeyConditionExpression": Key("id_punto").eq(id_punto) & Key("sk").begins_with(SK_MEDICION_PREFIJO),
        "ScanIndexForward": False,
        "Limit": PAGINA_ESTADO,
        "ProjectionExpression": "#t, #n, #p",
        "ExpressionAttributeNames": nombres,
    }
    dias: dict = {}  # dia -> [sum_pct, n_pct, sum_niv, n_niv]; dict keeps order (most recent first)
    for _ in range(MAX_PAGINAS_ESTADO):
        resp = tabla.query(**kwargs)
        for it in resp.get("Items", []):
            dia = _dia_local(it.get("timestamp"))
            if not dia:
                continue
            if dia not in dias and len(dias) >= 3:
                continue
            acc = dias.setdefault(dia, [0.0, 0, 0, 0])
            pct = _numero(it.get("area_corroida_pct"))
            if pct is not None:
                acc[0] += pct
                acc[1] += 1
            nivel = _nivel(it.get("nivel_corrosion"))
            if nivel is not None:
                acc[2] += nivel
                acc[3] += 1
        ultima = resp.get("LastEvaluatedKey")
        if not ultima or len(dias) >= 3:
            break
        kwargs = {**kwargs, "ExclusiveStartKey": ultima}
    else:
        logger.warning("indicadores: punto %s truncado tras %d páginas; estado parcial", id_punto, MAX_PAGINAS_ESTADO)
        if truncado is not None:
            truncado.append(id_punto)
    if not dias:
        return None
    # Items arrive by sk (~ timestamp) desc, but are sorted by day in case sk differs.
    ordenados = sorted(dias, reverse=True)

    def resumen(dia):
        sp, npct, sn, nn = dias[dia]
        return {"fecha": dia, "promedio_pct": sp / npct if npct else None, "nivel": _nivel_ponderado(sn, nn)}

    actual = resumen(ordenados[0])
    actual["anterior_nivel"] = resumen(ordenados[1])["nivel"] if len(ordenados) > 1 else None
    return actual


def _contar_mediciones(desde_ts: str, empresa: str | None, filtrar: bool, truncado: list | None = None) -> int:
    """Count measurements since `desde_ts`. If MAX_PAGINAS_RESUMEN runs out with pages left, `truncado` gets one element (the count is partial)."""
    kwargs = {
        "IndexName": "tipo-timestamp-index",
        "KeyConditionExpression": Key("tipo_registro").eq("medicion") & Key("timestamp").gte(desde_ts),
        "Select": "COUNT",
    }
    if filtrar:
        kwargs["FilterExpression"] = Attr("empresa_id").eq(empresa)
    total = 0
    for _ in range(MAX_PAGINAS_RESUMEN):
        resp = tabla.query(**kwargs)
        total += resp.get("Count", 0)
        ultima = resp.get("LastEvaluatedKey")
        if not ultima:
            break
        kwargs = {**kwargs, "ExclusiveStartKey": ultima}
    else:
        logger.warning("indicadores: conteo de mediciones truncado tras %d páginas", MAX_PAGINAS_RESUMEN)
        if truncado is not None:
            truncado.append(True)
    return total


def _indicadores(event: dict) -> dict:
    """GET /indicadores[?empresa_id=]: current state of each active point in scope (super_admin: all or `empresa_id`; others: their company), computed server-side. Read-only."""
    creador = _usuario_actual(event)
    if not creador:
        return _respuesta(403, {"error": "No tienes permiso para ver los indicadores. Pide ayuda a un administrador"})
    es_super = creador.get("rol") == "super_admin"
    qp = event.get("queryStringParameters") or {}
    empresa_filtro = (qp.get("empresa_id") or "").strip() or None if es_super else None

    ahora = _ahora()
    hoy = ahora.astimezone(TZ_LOCAL).date()
    inicio = hoy - timedelta(days=VENTANA_DIAS - 1)  # window: today and the previous 29 local days
    inicio_iso = inicio.isoformat()

    puntos = sorted(_puntos_en_alcance(creador, empresa_filtro), key=lambda b: (str(b.get("nombre") or ""), b["id_bloque"]))
    por_nivel = [0, 0, 0, 0]
    sin_mediciones = 0
    criticos, subieron, con_30d, atrasados = [], [], 0, []
    puntos_truncados: list = []
    for b in puntos:
        nombre = b.get("nombre") or b["id_bloque"]
        est = _estado_actual(b["id_bloque"], puntos_truncados)
        if est is None:
            sin_mediciones += 1
            atrasados.append((0, None, nombre, b["id_bloque"]))
            continue
        fecha = est["fecha"]
        dentro = fecha >= inicio_iso
        if est["nivel"] is not None:
            por_nivel[est["nivel"]] += 1
        else:
            sin_mediciones += 1  # measured but no valid level: counts in no level
        if dentro:
            con_30d += 1
        if est["promedio_pct"] is not None:
            criticos.append((est["promedio_pct"], est["nivel"] if est["nivel"] is not None else -1, fecha, b["id_bloque"], nombre))
        if dentro and est["nivel"] is not None and est["anterior_nivel"] is not None and est["nivel"] > est["anterior_nivel"]:
            subieron.append({"id_punto": b["id_bloque"], "nombre": nombre, "de": est["anterior_nivel"], "a": est["nivel"], "fecha": fecha})
        atrasados.append((1, fecha, nombre, b["id_bloque"]))

    mas_critico = None
    if criticos:
        pct, nivel, fecha, idp, nombre = max(criticos, key=lambda c: (c[0], c[1], c[2]))
        mas_critico = {"id_punto": idp, "nombre": nombre, "promedio_pct": pct, "nivel": nivel if nivel >= 0 else None, "fecha": fecha}

    mas_atrasado = None
    if atrasados:
        # Without measurements first; then the oldest measurement.
        _, fecha, nombre, idp = min(atrasados, key=lambda a: (a[0], a[1] or "", a[2]))
        dias = (hoy - date.fromisoformat(fecha)).days if fecha else None
        mas_atrasado = {"id_punto": idp, "nombre": nombre, "dias": dias, "fecha": fecha}

    subieron.sort(key=lambda s: (-(s["a"] - s["de"]), -s["a"], s["nombre"]))
    empresa_conteo = empresa_filtro if es_super else creador.get("empresa_id")
    conteo_truncado: list = []
    if not es_super and not empresa_conteo:
        mediciones_30d = 0
    else:
        mediciones_30d = _contar_mediciones(_inicio_dia_utc(inicio), empresa_conteo, bool(empresa_conteo), conteo_truncado)

    return _respuesta(200, {
        "total_puntos": len(puntos),
        "por_nivel": por_nivel,
        "sin_mediciones": sin_mediciones,
        "mas_critico": mas_critico,
        "subieron_nivel": {"cantidad": len(subieron), "puntos": subieron[:LISTA_SUBIERON_MAX]},
        "cobertura": {"con_medicion_30d": con_30d, "total_puntos": len(puntos), "mas_atrasado": mas_atrasado},
        "mediciones_30d": mediciones_30d,
        "mediciones_30d_truncado": bool(conteo_truncado),
        "puntos_truncados": len(puntos_truncados),
        "parcial": bool(conteo_truncado or puntos_truncados),
        "generado_en": ahora.strftime("%Y-%m-%dT%H:%M:%SZ"),
    })


ADVERTENCIA_S3 = "La medición se eliminó, pero una de sus imágenes no se pudo borrar del almacenamiento."


def _borrar_objeto_s3(key: str, contexto: str) -> bool:
    """Delete an S3 object with one retry. If it still fails, log a greppable ERROR line (`ORPHAN_S3 key=...`) and return False; never raises: the DynamoDB item already governs and an orphan object breaks nothing."""
    error = None
    for _ in range(2):
        try:
            s3.delete_object(Bucket=BUCKET_NAME, Key=key)
            return True
        except Exception as e:
            error = e
    logger.error("ORPHAN_S3 key=%s contexto=%s error=%s", key, contexto, error)
    return False


def _borrar_idem(item: dict, contexto: str) -> None:
    """Delete the idempotency row (`IDEM#<idem_key>`) of the measurement, with one retry. Older
    measurements have no `idem_key`; infra/scripts/limpiar_huerfanos.py cleans their row. On failure
    log `ORPHAN_IDEM` and do not raise (the measurement is already gone).
    """
    clave = item.get("idem_key")
    if not clave:
        return
    error = None
    for _ in range(2):
        try:
            tabla.delete_item(Key={"id_punto": f"IDEM#{clave}", "sk": "IDEM"})
            return
        except Exception as e:
            error = e
    logger.error("ORPHAN_IDEM key=%s contexto=%s error=%s", clave, contexto, error)


def _borrar_medicion(item: dict) -> list:
    """Delete the DynamoDB item and its S3 objects. Returns the S3 keys that could not be deleted
    (after one retry): the item is gone so it does not fail, but they are logged as ORPHAN_S3.
    """
    tabla.delete_item(Key={"id_punto": item["id_punto"], "sk": item["sk"]})
    _borrar_idem(item, "borrar_medicion")
    huerfanas = []
    for campo in CAMPOS_S3:
        key = item.get(campo)
        if key and not _borrar_objeto_s3(key, "borrar_medicion"):
            huerfanas.append(key)
    return huerfanas


def _eliminar_medicion(event: dict, id_punto: str) -> dict:
    creador = _usuario_actual(event)
    if not _puede_gestionar(creador):
        return _respuesta(403, {"error": "No tienes permiso para eliminar mediciones. Pide ayuda a un administrador"})

    qp = event.get("queryStringParameters") or {}
    id_medicion = qp.get("id_medicion")
    if not id_medicion:
        return _respuesta(400, {"error": "No se indicó qué medición usar. Recarga la página e inténtalo de nuevo"})

    item = next((i for i in _mediciones_de_punto(id_punto) if i.get("id_medicion") == id_medicion), None)
    if not item or not _item_permitido(creador, item):
        return _respuesta(404, {"error": "No se encontró la medición. Actualiza la lista e inténtalo de nuevo"})
    if _ajenas_para_tecnico(creador, _sub(event), [item]):
        return _rechazo_ajenas(1, "eliminar")

    huerfanas = _borrar_medicion(item)
    cuerpo = {"ok": True, "id_medicion": id_medicion}
    if huerfanas:
        cuerpo["advertencias"] = [{"id_medicion": id_medicion, "motivo": ADVERTENCIA_S3}]
    return _respuesta(200, cuerpo)


# ── Batch actions ──

def _leer_lote(event: dict) -> tuple[list, dict]:
    """Validate the body of POST /mediciones/lote/*. Returns (items without duplicates, body). Raises ValueError with the 400 message."""
    try:
        body = json.loads(event.get("body") or "{}")
    except (TypeError, ValueError):
        raise ValueError("No se pudo leer la solicitud. Recarga la página e inténtalo de nuevo")
    items = body.get("items") if isinstance(body, dict) else None
    if not isinstance(items, list) or not items:
        raise ValueError("Selecciona al menos una medición e inténtalo de nuevo")
    if len(items) > LOTE_MAX:
        raise ValueError(f"Puedes seleccionar máximo {LOTE_MAX} mediciones a la vez. Reduce la selección e inténtalo de nuevo")
    vistos, unicos = set(), []
    for it in items:
        if not isinstance(it, dict):
            raise ValueError("La selección de mediciones no es válida. Recarga la página e inténtalo de nuevo")
        par = (it.get("id_punto"), it.get("id_medicion"))
        if not all(isinstance(v, str) and v.strip() for v in par):
            raise ValueError("La selección de mediciones no es válida. Recarga la página e inténtalo de nuevo")
        if par not in vistos:
            vistos.add(par)
            unicos.append({"id_punto": par[0], "id_medicion": par[1]})
    return unicos, body


def _resolver_lote(creador: dict, pedidos: list) -> tuple[list, list]:
    """Look up each requested measurement (one query per point) and apply the company authorization. Returns (found items, errors)."""
    por_punto: dict = {}
    encontrados, errores = [], []
    for p in pedidos:
        if p["id_punto"] not in por_punto:
            por_punto[p["id_punto"]] = {i.get("id_medicion"): i for i in _mediciones_de_punto(p["id_punto"])}
        item = por_punto[p["id_punto"]].get(p["id_medicion"])
        if item and _item_permitido(creador, item):
            encontrados.append(item)
        else:
            # Same message for "does not exist" and "belongs to another company": reveals nothing.
            errores.append({"id_medicion": p["id_medicion"], "motivo": "No se encontró la medición. Actualiza la lista e inténtalo de nuevo"})
    return encontrados, errores


def _lote_eliminar(event: dict) -> dict:
    creador = _usuario_actual(event)
    if not _puede_gestionar(creador):
        return _respuesta(403, {"error": "No tienes permiso para eliminar mediciones. Pide ayuda a un administrador"})
    try:
        pedidos, _ = _leer_lote(event)
    except ValueError as e:
        return _respuesta(400, {"error": str(e)})

    encontrados, errores = _resolver_lote(creador, pedidos)
    ajenas = _ajenas_para_tecnico(creador, _sub(event), encontrados)
    if ajenas:
        return _rechazo_ajenas(len(ajenas), "eliminar")
    ok, advertencias = [], []
    for item in encontrados:
        try:
            huerfanas = _borrar_medicion(item)
            ok.append(item["id_medicion"])
            if huerfanas:
                advertencias.append({"id_medicion": item["id_medicion"], "motivo": ADVERTENCIA_S3})
        except Exception as e:
            logger.exception("No se pudo eliminar %s: %s", item.get("id_medicion"), e)
            errores.append({"id_medicion": item["id_medicion"], "motivo": "No se pudo eliminar. Inténtalo de nuevo"})
    cuerpo = {"ok": ok, "error": errores}
    if advertencias:
        cuerpo["advertencias"] = advertencias
    return _respuesta(200, cuerpo)


def _copiar_resultado(origen: str, destino: str, id_punto: str, claves_nuevas: dict) -> None:
    """Copy the result JSON updating its id_punto and S3 keys, so it does not point to the old point. If it is not valid JSON it is copied as is."""
    cuerpo = s3.get_object(Bucket=BUCKET_NAME, Key=origen)["Body"].read()
    try:
        datos = json.loads(cuerpo)
        if isinstance(datos, dict):
            datos["id_punto"] = id_punto
            for campo, key in claves_nuevas.items():
                if campo in datos:
                    datos[campo] = key
            cuerpo = json.dumps(datos, ensure_ascii=False).encode("utf-8")
    except ValueError:
        pass
    s3.put_object(Bucket=BUCKET_NAME, Key=destino, Body=cuerpo, ContentType="application/json")


def _mover_medicion(item: dict, bloque: dict) -> None:
    """Move a measurement to the destination block.

    `id_punto` is the partition key, so moving = writing the item under the destination and deleting
    the old one in a single TransactWriteItems (Put with attribute_not_exists + Delete with
    attribute_exists). S3: objects are copied to the destination prefix BEFORE the transaction and
    the old ones deleted only AFTER it commits; on failure the copies are removed.
    """
    destino = bloque["id_bloque"]
    prefijo = f"empresas/{bloque.get('empresa_id') or 'sin-empresa'}/{destino}"
    viejas = {c: item[c] for c in CAMPOS_S3 if item.get(c)}
    nuevas = {c: f"{prefijo}/{k.rsplit('/', 1)[-1]}" for c, k in viejas.items()}

    nuevo = dict(item)
    nuevo["id_punto"] = destino
    nuevo["bloque_id"] = destino
    nuevo.update(nuevas)
    if bloque.get("nombre"):
        nuevo["bloque_nombre"] = bloque["nombre"]
    else:
        nuevo.pop("bloque_nombre", None)
    if bloque.get("empresa_id"):
        nuevo["empresa_id"] = bloque["empresa_id"]
    else:
        nuevo.pop("empresa_id", None)

    copiadas = []
    try:
        for campo, vieja in viejas.items():
            if campo == "s3_key_resultado":
                _copiar_resultado(vieja, nuevas[campo], destino, nuevas)
            else:
                s3.copy_object(Bucket=BUCKET_NAME, Key=nuevas[campo], CopySource={"Bucket": BUCKET_NAME, "Key": vieja})
            copiadas.append(nuevas[campo])
        cliente_ddb.transact_write_items(TransactItems=[
            {"Put": {
                "TableName": TABLA_MEDICIONES, "Item": nuevo,
                "ConditionExpression": "attribute_not_exists(id_punto)",
            }},
            {"Delete": {
                "TableName": TABLA_MEDICIONES, "Key": {"id_punto": item["id_punto"], "sk": item["sk"]},
                "ConditionExpression": "attribute_exists(id_punto)",
            }},
        ])
    except Exception:
        for key in copiadas:
            _borrar_objeto_s3(key, "mover_rollback_copia")
        raise

    # The idempotency row pointed to the measurement in its old block.
    _borrar_idem(item, "mover_medicion")
    for key in viejas.values():
        _borrar_objeto_s3(key, "mover_borrar_original")


def _lote_mover(event: dict) -> dict:
    creador = _usuario_actual(event)
    if not _puede_gestionar(creador):
        return _respuesta(403, {"error": "No tienes permiso para mover mediciones. Pide ayuda a un administrador"})
    try:
        pedidos, body = _leer_lote(event)
        destino = body.get("destino_bloque_id")
        if not isinstance(destino, str) or not destino.strip():
            raise ValueError("Elige el punto de destino")
    except ValueError as e:
        return _respuesta(400, {"error": str(e)})

    bloque = tabla_bloques.get_item(Key={"id_bloque": destino}).get("Item")
    if not bloque:
        return _respuesta(404, {"error": "No se encontró el punto de destino. Actualiza la lista e inténtalo de nuevo"})
    if creador.get("rol") != "super_admin" and (
        not creador.get("empresa_id") or bloque.get("empresa_id") != creador.get("empresa_id")
    ):
        return _respuesta(403, {"error": "El punto de destino pertenece a otra zona. Elige un punto de tu zona"})
    if bloque.get("activo") is False:
        return _respuesta(400, {"error": "El punto de destino está inactivo. Actívalo o elige otro punto"})

    encontrados, errores = _resolver_lote(creador, pedidos)
    ajenas = _ajenas_para_tecnico(creador, _sub(event), encontrados)
    if ajenas:
        return _rechazo_ajenas(len(ajenas), "mover")
    ok = []
    for item in encontrados:
        if item["id_punto"] == destino:
            ok.append(item["id_medicion"])  # already there: nothing to do
            continue
        try:
            _mover_medicion(item, bloque)
            ok.append(item["id_medicion"])
        except Exception as e:
            logger.exception("No se pudo mover %s: %s", item.get("id_medicion"), e)
            errores.append({"id_medicion": item["id_medicion"], "motivo": "No se pudo mover. Inténtalo de nuevo"})
    return _respuesta(200, {"ok": ok, "error": errores})


def _nombre_foto(valor) -> str:
    """No control characters, spaces collapsed, trimmed and truncated to 80."""
    limpio = " ".join(_CONTROL_RE.sub(" ", valor).split())
    return limpio[:NOMBRE_MAX].rstrip()


def _lote_renombrar(event: dict) -> dict:
    """POST /mediciones/lote/renombrar: set `lote_nombre` on each requested measurement (a batch is not
    an entity: the name lives on each item). Same input and resolution as delete/move; a technician
    only if ALL measurements are theirs. The name cannot be empty.
    """
    creador = _usuario_actual(event)
    if not _puede_gestionar(creador):
        return _respuesta(403, {"error": "No tienes permiso para renombrar lotes. Pide ayuda a un administrador"})
    try:
        pedidos, body = _leer_lote(event)
        valor = body.get("nombre")
        if not isinstance(valor, str):
            raise ValueError("Escribe el nombre nuevo del lote e inténtalo de nuevo")
        nombre = _nombre_foto(valor)  # same rules as `lote_nombre` at upload: no control characters, spaces collapsed, 80
        if not nombre:
            raise ValueError("El nombre del lote no puede quedar vacío")
    except ValueError as e:
        return _respuesta(400, {"error": str(e)})

    encontrados, errores = _resolver_lote(creador, pedidos)
    ajenas = _ajenas_para_tecnico(creador, _sub(event), encontrados)
    if ajenas:
        return _rechazo_ajenas(len(ajenas), "renombrar")
    ok = []
    for item in encontrados:
        try:
            tabla.update_item(
                Key={"id_punto": item["id_punto"], "sk": item["sk"]},
                UpdateExpression="SET #ln = :n",
                ExpressionAttributeNames={"#ln": "lote_nombre"},
                ExpressionAttributeValues={":n": nombre},
                ConditionExpression=Attr("id_medicion").eq(item["id_medicion"]),
            )
            ok.append(item["id_medicion"])
        except Exception as e:
            logger.exception("No se pudo renombrar el lote de %s: %s", item.get("id_medicion"), e)
            errores.append({"id_medicion": item["id_medicion"], "motivo": "No se pudo renombrar. Inténtalo de nuevo"})
    return _respuesta(200, {"ok": ok, "error": errores, "nombre": nombre, "actualizadas": len(ok)})


def _renombrar_medicion(event: dict, id_punto: str) -> dict:
    """Same identification and company authorization as `_eliminar_medicion`: admin and super_admin
    rename any photo in scope; a technician only their own; cliente cannot. DynamoDB is the source
    of truth for the name; the result JSON in S3 is an analysis snapshot and is not rewritten.
    """
    creador = _usuario_actual(event)
    if not _puede_gestionar(creador):
        return _respuesta(403, {"error": "No tienes permiso para renombrar mediciones. Pide ayuda a un administrador"})

    qp = event.get("queryStringParameters") or {}
    id_medicion = qp.get("id_medicion")
    if not id_medicion:
        return _respuesta(400, {"error": "No se indicó qué medición usar. Recarga la página e inténtalo de nuevo"})

    try:
        body = json.loads(event.get("body") or "{}")
    except (TypeError, ValueError):
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("nombre"), str):
        return _respuesta(400, {"error": "No se pudo leer el nombre nuevo. Escríbelo de nuevo e inténtalo otra vez"})
    nombre = _nombre_foto(body["nombre"])

    item = next((i for i in _mediciones_de_punto(id_punto) if i.get("id_medicion") == id_medicion), None)
    if not item or not _item_permitido(creador, item):
        return _respuesta(404, {"error": "No se encontró la medición. Actualiza la lista e inténtalo de nuevo"})
    if _ajenas_para_tecnico(creador, _sub(event), [item]):
        return _rechazo_ajenas(1, "renombrar")

    # "name" is a DynamoDB reserved word: use an alias.
    if nombre:
        expr, valores = "SET #n = :n", {":n": nombre}
    else:
        expr, valores = "REMOVE #n", None
    kwargs = dict(
        Key={"id_punto": id_punto, "sk": item["sk"]},
        UpdateExpression=expr,
        ExpressionAttributeNames={"#n": "nombre"},
        ConditionExpression=Attr("id_medicion").eq(id_medicion),
    )
    if valores:
        kwargs["ExpressionAttributeValues"] = valores
    tabla.update_item(**kwargs)

    return _respuesta(200, {"ok": True, "id_medicion": id_medicion, "nombre": nombre})


def lambda_handler(event: dict, context) -> dict:
    resource = event.get("resource", "")
    http_method = event.get("httpMethod", "GET")
    path_params = event.get("pathParameters") or {}
    id_punto = path_params.get("id_punto")

    try:
        rechazo = _rechazo_demo(event)
        if rechazo:
            return rechazo
        rechazo = _rechazo_cuenta_inactiva(_usuario_actual(event))
        if rechazo:
            return rechazo

        # ── POST /mediciones/lote/eliminar | mover | renombrar ──
        if http_method == "POST" and resource == "/mediciones/lote/eliminar":
            return _lote_eliminar(event)
        if http_method == "POST" and resource == "/mediciones/lote/mover":
            return _lote_mover(event)
        if http_method == "POST" and resource == "/mediciones/lote/renombrar":
            return _lote_renombrar(event)

        # ── DELETE /mediciones/{id_punto} ──
        if http_method == "DELETE" and id_punto:
            return _eliminar_medicion(event, id_punto)

        # ── PATCH /mediciones/{id_punto} ──
        if http_method == "PATCH" and id_punto:
            return _renombrar_medicion(event, id_punto)

        # ── GET /indicadores ──
        if http_method == "GET" and resource == "/indicadores":
            return _indicadores(event)

        # ── GET /mediciones/resumen-diario ──
        if resource == "/mediciones/resumen-diario":
            return _resumen_diario(event)

        # ── GET /mediciones/recientes ──
        if resource == "/mediciones/recientes":
            qp = event.get("queryStringParameters") or {}
            desde, hasta = qp.get("desde"), qp.get("hasta")
            con_rango = bool(desde or hasta)
            # With a range the default limit is the maximum (`truncado` flags overflow).
            limite = _limite(_limite_pedido(qp), LIMITE_RECIENTES_MAX if con_rango else 20, LIMITE_RECIENTES_MAX)
            if limite is None:
                return _respuesta(400, ERROR_LIMITE)
            condicion = Key("tipo_registro").eq("medicion")
            if con_rango:
                dia_desde = _fecha_estricta(desde) if desde else None
                dia_hasta = _fecha_estricta(hasta) if hasta else None
                if (desde and not dia_desde) or (hasta and not dia_hasta) or (dia_desde and dia_hasta and dia_desde > dia_hasta):
                    return _respuesta(400, ERROR_RANGO)
                # DynamoDB rejects empty strings as key values, so an open end uses a one-sided condition instead of BETWEEN with "".
                if dia_desde and dia_hasta:
                    rango_ts = Key("timestamp").between(_inicio_dia_utc(dia_desde), _fin_dia_utc(dia_hasta))
                elif dia_desde:
                    rango_ts = Key("timestamp").gte(_inicio_dia_utc(dia_desde))
                else:
                    rango_ts = Key("timestamp").lte(_fin_dia_utc(dia_hasta))
                condicion = condicion & rango_ts
            creador = _usuario_actual(event)

            # tipo-timestamp-index GSI: constant PK="medicion", SK=timestamp DESC
            kwargs = dict(
                IndexName="tipo-timestamp-index",
                KeyConditionExpression=condicion,
                ScanIndexForward=False,  # most recent first
                Limit=limite + 1 if con_rango else limite,
            )
            if not creador or creador.get("rol") != "super_admin":
                # Viewing another company is super_admin only.
                empresa_id = creador.get("empresa_id") if creador else None
                kwargs["FilterExpression"] = Attr("empresa_id").eq(empresa_id)
            if qp.get("resumen") == "1":
                kwargs = _proyeccion_liviana(kwargs)
            # Limit counts items before the filter: page until `limite` is reached (with a range, one more to detect overflow).
            items = _consultar(kwargs, limite + 1 if con_rango else limite)
            truncado = con_rango and len(items) > limite
            items = items[:limite]
            if qp.get("resumen") == "1":
                _sin_campos_pesados(items)
            items = _agregar_url_imagen(items)
            cuerpo = {
                "total": len(items),
                "mediciones": items,
            }
            if con_rango:
                cuerpo["truncado"] = truncado
            return _respuesta(200, cuerpo)

        # ── GET /mediciones/{id_punto} ──
        elif id_punto:
            qp = event.get("queryStringParameters") or {}
            desde, hasta = qp.get("desde"), qp.get("hasta")
            con_rango = bool(desde or hasta)
            # With a range the default limit is the maximum and overflow is flagged.
            limite = _limite(_limite_pedido(qp), LIMITE_PUNTO_MAX if con_rango else 50, LIMITE_PUNTO_MAX)
            if limite is None:
                return _respuesta(400, ERROR_LIMITE)
            creador = _usuario_actual(event)
            # Defense in depth: besides the per-item company filter, a point of another company is treated as missing.
            if not creador or creador.get("rol") != "super_admin":
                bloque = tabla_bloques.get_item(Key={"id_bloque": id_punto}).get("Item")
                if bloque and bloque.get("empresa_id") != (creador or {}).get("empresa_id"):
                    return _respuesta(404, {"error": "No se encontró el punto. Actualiza la lista e inténtalo de nuevo"})
            # ?id_medicion=X: the detail page requests ONE measurement (all fields) even if old. Filtered in
            # DynamoDB and paged until found; each page Limit stays at the maximum.
            id_medicion = qp.get("id_medicion")
            # ?desde / ?hasta (local day, UTC-5): a range key condition on sk.
            if con_rango:
                dia_desde = _fecha_estricta(desde) if desde else None
                dia_hasta = _fecha_estricta(hasta) if hasta else None
                if (desde and not dia_desde) or (hasta and not dia_hasta) or (dia_desde and dia_hasta and dia_desde > dia_hasta):
                    return _respuesta(400, ERROR_RANGO)
            if id_medicion:
                limite_paginas, limite = LIMITE_PUNTO_MAX, 1
            else:
                limite_paginas = limite + 1 if con_rango else limite

            condicion_sk = Key("sk").begins_with(SK_MEDICION_PREFIJO)
            if con_rango:
                inferior = f"{SK_MEDICION_PREFIJO}{_inicio_dia_utc(dia_desde)}" if dia_desde else SK_MEDICION_PREFIJO
                superior = f"{SK_MEDICION_PREFIJO}{_fin_dia_utc(dia_hasta)}" if dia_hasta else f"{SK_MEDICION_PREFIJO}~"
                condicion_sk = Key("sk").between(inferior, superior)
            kwargs = dict(
                KeyConditionExpression=Key("id_punto").eq(id_punto) & condicion_sk,
                ScanIndexForward=False,  # most recent first
                Limit=limite_paginas,
            )
            filtro = None
            if id_medicion:
                filtro = Attr("id_medicion").eq(id_medicion)
            if not creador or creador.get("rol") != "super_admin":
                empresa_id = creador.get("empresa_id") if creador else None
                filtro_empresa = Attr("empresa_id").eq(empresa_id)
                filtro = filtro_empresa if filtro is None else filtro & filtro_empresa
            if filtro is not None:
                kwargs["FilterExpression"] = filtro
            if qp.get("resumen") == "1":
                kwargs = _proyeccion_liviana(kwargs)
            # With a range one extra item is requested to detect overflow.
            items = _consultar(kwargs, limite + 1 if con_rango and not id_medicion else limite)
            truncado = con_rango and len(items) > limite
            items = items[:limite]
            if qp.get("resumen") == "1":
                _sin_campos_pesados(items)
            items = _agregar_url_imagen(items)
            cuerpo = {
                "id_punto": id_punto,
                "total": len(items),
                "mediciones": items,
            }
            if con_rango:
                cuerpo["truncado"] = truncado
            return _respuesta(200, cuerpo)

        return _respuesta(400, {"error": "Esta acción no está disponible. Recarga la página e inténtalo de nuevo"})

    except Exception as e:
        logger.exception("Error en api_mediciones: %s", e)
        return _respuesta(500, {"error": "Ocurrió un error inesperado. Inténtalo de nuevo; si persiste, contacta a un administrador"})
