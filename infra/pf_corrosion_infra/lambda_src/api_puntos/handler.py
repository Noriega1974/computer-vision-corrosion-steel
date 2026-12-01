"""pf-corrosion blocks CRUD Lambda.

Storage: `bloques` table. Measurements live in the merged points+measurements table (sort key
"MED#{timestamp}"); it is only queried here to count them. A block is the monitoring point:
company -> block -> measurement, one level, with coordinates, city, department, structure type.

Routes:
GET    /bloques                    list the caller's company blocks (super_admin: all, or ?empresa_id=),
                                   each with cantidad_mediciones
POST   /bloques                    create (tecnico/admin/super_admin); requires coordinates, city, department
PUT    /bloques/{id_bloque}        edit (super_admin or admin of that company)
DELETE /bloques/{id_bloque}        delete (super_admin or admin of that company; 409 if it has measurements)
POST   /bloques/{id}/portada/upload-url  presigned S3 POST for the cover photo (JPEG/PNG/WebP, max 5 MB)
PUT|DELETE /bloques/{id}/portada   set / remove the cover (super_admin any; admin and tecnico their own company)

Creating a block also leaves an empty `empresas/{empresa_id}/{id_bloque}/` marker in the image
bucket (cosmetic; DynamoDB is the source of truth). `tipo_material` is a company property
(see api_usuarios), not a block one.

RBAC: a new block's `empresa_id` always comes from the authenticated user (`_usuario_actual`,
copied from api_usuarios/handler.py; no shared module between lambdas), never from the body,
except for super_admin, who must send it and it is validated against `empresas`.
"""
import json
import logging
import os
import re
import uuid
from decimal import Decimal
from datetime import datetime, timezone

import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

TABLA_PUNTOS = os.environ["TABLA_PUNTOS"]
TABLA_USUARIOS = os.environ["TABLA_USUARIOS"]
TABLA_EMPRESAS = os.environ["TABLA_EMPRESAS"]
TABLA_BLOQUES = os.environ["TABLA_BLOQUES"]
BUCKET_NAME = os.environ["BUCKET_NAME"]
REGION = os.environ["REGION"]

dynamodb = boto3.resource("dynamodb", region_name=REGION)
tabla = dynamodb.Table(TABLA_PUNTOS)
tabla_usuarios = dynamodb.Table(TABLA_USUARIOS)
tabla_empresas = dynamodb.Table(TABLA_EMPRESAS)
tabla_bloques = dynamodb.Table(TABLA_BLOQUES)
# Only to leave the `empresas/{empresa_id}/{id_bloque}/` marker when creating a block (grant limited to
# PutObject under that prefix, see CorriaComputeStack). Also signs the cover POST/GET
# (`empresas/{e}/{b}/portada/*`): SigV4.
s3 = boto3.client("s3", region_name=REGION, config=Config(signature_version="s3v4"))

# Point cover photo: images only, max 5 MB, direct S3 upload.
PORTADA_MAX_BYTES = 5 * 1024 * 1024
EXPIRA_SUBIDA_S = 600  # presigned POST validity
EXPIRA_LECTURA_S = 900  # presigned cover GET validity
EXTENSIONES_IMAGEN = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
_EXT_PORTADA = "|".join(EXTENSIONES_IMAGEN.values())
_CLAVE_PORTADA = re.compile(rf"^empresas/[^/]+/[^/]+/portada/[0-9a-f-]{{36}}\.({_EXT_PORTADA})$")


# ── Helpers ──

def floats_to_decimal(obj):
    """Recursively convert floats to Decimal for DynamoDB."""
    if isinstance(obj, list):
        return [floats_to_decimal(x) for x in obj]
    elif isinstance(obj, dict):
        return {k: floats_to_decimal(v) for k, v in obj.items()}
    elif isinstance(obj, float):
        return Decimal(str(obj))
    return obj


class DecimalEncoder(json.JSONEncoder):
    """Convert Decimal to float when serializing the JSON response."""
    def default(self, obj):
        if isinstance(obj, Decimal):
            return float(obj)
        return super().default(obj)


def _respuesta(codigo: int, cuerpo) -> dict:
    """`cuerpo=None` -> response without a body (e.g. 204 No Content)."""
    return {
        "statusCode": codigo,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
        },
        "body": "" if cuerpo is None else json.dumps(cuerpo, ensure_ascii=False, cls=DecimalEncoder),
    }


def _claims(event: dict) -> dict:
    """Claims of the JWT from the Cognito authorizer context."""
    return event.get("requestContext", {}).get("authorizer", {}).get("claims", {})


def _resolver_usuario_actual(event: dict) -> dict | None:
    """Full `usuarios` item (role, empresa_id, id_usuario, ...) of the caller, by JWT `sub`, via the
    cognito-sub-index GSI. Needed because `id_usuario` is not `cognito_sub`. Same code as
    api_usuarios/handler.py: each lambda is a standalone CDK asset, so the helper is duplicated.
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


# ── Block helpers ──

def _bloques_de_empresa(empresa_id: str | None) -> list[dict]:
    """All blocks of a company via the empresa_id-index GSI. With empresa_id None (user without company) returns an empty list instead of querying an empty key."""
    if not empresa_id:
        return []
    items: list[dict] = []
    kwargs = dict(
        IndexName="empresa_id-index",
        KeyConditionExpression=Key("empresa_id").eq(empresa_id),
    )
    while True:
        resp = tabla_bloques.query(**kwargs)
        items.extend(resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            return items
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]


def _todos_los_bloques() -> list[dict]:
    """Full scan of the blocks table (super_admin without filter only)."""
    items: list[dict] = []
    kwargs: dict = {}
    while True:
        resp = tabla_bloques.scan(**kwargs)
        items.extend(resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            return items
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]


def _contar_mediciones_de_bloque(id_bloque: str) -> int:
    """Count the measurements of a block. `POST /medicion` writes them with `id_punto = id_bloque` and
    `sk = "MED#{timestamp}"`, i.e. partition key + sk prefix, so this is a direct Query, not a scan.
    """
    total = 0
    kwargs = dict(
        KeyConditionExpression=Key("id_punto").eq(id_bloque) & Key("sk").begins_with("MED#"),
        Select="COUNT",
    )
    while True:
        resp = tabla.query(**kwargs)
        total += resp.get("Count", 0)
        if "LastEvaluatedKey" not in resp:
            return total
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]


def _nombre_bloque_repetido(empresa_id: str | None, nombre: str, excluir_id: str | None = None) -> bool:
    """True if another block with that name (case-insensitive) already exists in the same company. Same rule as POST/PUT /empresas in api_usuarios."""
    objetivo = nombre.strip().lower()
    return any(
        (b.get("nombre") or "").strip().lower() == objetivo and b.get("id_bloque") != excluir_id
        for b in _bloques_de_empresa(empresa_id)
    )


def _validar_coordenadas(coordenadas) -> tuple[int, str] | None:
    """Validate `coordenadas` as `{lat, lng}` with both numeric. Returns (http_code, message) if invalid, else None."""
    if not isinstance(coordenadas, dict):
        return 400, "Marca la ubicación del punto en el mapa"
    lat, lng = coordenadas.get("lat"), coordenadas.get("lng")
    if not isinstance(lat, (int, float)) or isinstance(lat, bool) or not isinstance(lng, (int, float)) or isinstance(lng, bool):
        return 400, "La ubicación del punto no es válida. Márcala de nuevo en el mapa"
    return None


def _crear_marcador_s3_bloque(empresa_id: str, id_bloque: str) -> None:
    """Empty object `empresas/{empresa_id}/{id_bloque}/` so the folder exists in S3 before any measurement. Not blocking: on S3 failure it is logged and the DynamoDB item governs."""
    try:
        s3.put_object(Bucket=BUCKET_NAME, Key=f"empresas/{empresa_id}/{id_bloque}/", Body=b"")
    except Exception as e:
        logger.warning("No se pudo crear el marcador S3 del bloque %s: %s", id_bloque, e)


def _puede_gestionar_portada(creador: dict | None, bloque: dict) -> bool:
    """super_admin: any point. admin and tecnico: only their company. cliente (or no record / no company): never."""
    if not creador:
        return False
    rol = creador.get("rol")
    if rol == "super_admin":
        return True
    empresa = creador.get("empresa_id")
    return rol in ("admin", "tecnico") and bool(empresa) and bloque.get("empresa_id") == empresa


def _url_portada(clave: str | None) -> str | None:
    """Short-lived presigned GET; None if there is no cover or signing fails."""
    if not clave:
        return None
    try:
        return s3.generate_presigned_url(
            "get_object", Params={"Bucket": BUCKET_NAME, "Key": clave}, ExpiresIn=EXPIRA_LECTURA_S
        )
    except Exception as e:
        logger.warning("No se pudo firmar la portada %s: %s", clave, e)
        return None


def _con_portada_url(bloque: dict) -> dict:
    """Copy of the block with `portada_url` (if it has `portada_key`)."""
    out = dict(bloque)
    url = _url_portada(bloque.get("portada_key"))
    if url:
        out["portada_url"] = url
    return out


def _borrar_objeto(clave: str | None) -> None:
    """Best-effort delete of the previous cover: the DynamoDB item governs. One retry; on failure log a greppable ERROR line (ORPHAN_S3)."""
    if not clave:
        return
    error = None
    for _ in range(2):
        try:
            s3.delete_object(Bucket=BUCKET_NAME, Key=clave)
            return
        except Exception as e:
            error = e
    logger.error("ORPHAN_S3 key=%s error=%s", clave, error)


def _portada_upload_url(event: dict, bloque: dict) -> dict:
    """POST /bloques/{id}/portada/upload-url -> presigned POST (key, type and size fixed by the policy; S3 rejects the rest)."""
    try:
        body = json.loads(event.get("body") or "{}")
    except ValueError:
        return _respuesta(400, {"error": "No se pudo leer la solicitud. Recarga la página e inténtalo de nuevo"})
    content_type = str(body.get("content_type") or "").strip().lower()
    extension = EXTENSIONES_IMAGEN.get(content_type)
    if not extension:
        return _respuesta(400, {"error": "Tipo de imagen no soportado. Usa una imagen JPEG, PNG o WebP"})
    clave = f"empresas/{bloque['empresa_id']}/{bloque['id_bloque']}/portada/{uuid.uuid4()}.{extension}"
    post = s3.generate_presigned_post(
        Bucket=BUCKET_NAME,
        Key=clave,
        Fields={"Content-Type": content_type},
        Conditions=[{"Content-Type": content_type}, ["content-length-range", 1, PORTADA_MAX_BYTES]],
        ExpiresIn=EXPIRA_SUBIDA_S,
    )
    return _respuesta(200, {
        "url": post["url"],
        "fields": post["fields"],
        "portada_key": clave,
        "max_bytes": PORTADA_MAX_BYTES,
        "expira_en_s": EXPIRA_SUBIDA_S,
    })


def _portada_fijar(event: dict, bloque: dict) -> dict:
    """PUT /bloques/{id}/portada: validate the key (own prefix, format, existence), store it and delete the previous cover."""
    try:
        body = json.loads(event.get("body") or "{}")
    except ValueError:
        return _respuesta(400, {"error": "No se pudo leer la solicitud. Recarga la página e inténtalo de nuevo"})
    clave = body.get("portada_key")
    prefijo = f"empresas/{bloque['empresa_id']}/{bloque['id_bloque']}/portada/"
    if not isinstance(clave, str) or not _CLAVE_PORTADA.match(clave) or not clave.startswith(prefijo):
        return _respuesta(400, {"error": "La foto de portada no es válida. Vuelve a subirla"})
    try:
        peso = s3.head_object(Bucket=BUCKET_NAME, Key=clave)["ContentLength"]
    except ClientError:
        return _respuesta(400, {"error": "No se encontró la imagen subida. Vuelve a subirla"})
    if peso > PORTADA_MAX_BYTES:
        _borrar_objeto(clave)
        return _respuesta(400, {"error": "La imagen supera los 5 MB. Elige una más liviana"})
    anterior = bloque.get("portada_key")
    tabla_bloques.update_item(
        Key={"id_bloque": bloque["id_bloque"]},
        UpdateExpression="SET portada_key = :k",
        ExpressionAttributeValues={":k": clave},
    )
    if anterior and anterior != clave:
        _borrar_objeto(anterior)
    return _respuesta(200, _con_portada_url(tabla_bloques.get_item(Key={"id_bloque": bloque["id_bloque"]}).get("Item", {})))


def _portada_quitar(bloque: dict) -> dict:
    """DELETE /bloques/{id}/portada: remove the attribute and the object."""
    anterior = bloque.get("portada_key")
    if anterior:
        tabla_bloques.update_item(
            Key={"id_bloque": bloque["id_bloque"]},
            UpdateExpression="REMOVE portada_key",
        )
        _borrar_objeto(anterior)
    return _respuesta(200, _con_portada_url(tabla_bloques.get_item(Key={"id_bloque": bloque["id_bloque"]}).get("Item", {})))


# ── /bloques routes ──

def _handle_bloques(event: dict, metodo: str, id_bloque: str | None) -> dict:
    creador = _usuario_actual(event)
    rol = creador.get("rol") if creador else None

    # ── GET /bloques ──
    if metodo == "GET" and not id_bloque:
        qp = event.get("queryStringParameters") or {}
        if rol == "super_admin":
            filtro_empresa = qp.get("empresa_id")
            bloques = _bloques_de_empresa(filtro_empresa) if filtro_empresa else _todos_los_bloques()
        else:
            # Viewing another company's blocks is super_admin only.
            bloques = _bloques_de_empresa(creador.get("empresa_id") if creador else None)
        for b in bloques:
            b["cantidad_mediciones"] = _contar_mediciones_de_bloque(b["id_bloque"])
            url = _url_portada(b.get("portada_key"))
            if url:
                b["portada_url"] = url
        return _respuesta(200, {"bloques": bloques})

    # Cover photo: super_admin any point; admin and tecnico their company; cliente never (see
    # _puede_gestionar_portada). Before the PUT/DELETE block below, which is for editing/deleting the point.
    if id_bloque and event.get("resource", "").startswith("/bloques/{id_bloque}/portada"):
        bloque = tabla_bloques.get_item(Key={"id_bloque": id_bloque}).get("Item")
        if not bloque:
            return _respuesta(404, {"error": "No se encontró el punto. Actualiza la lista e inténtalo de nuevo"})
        if not _puede_gestionar_portada(creador, bloque):
            return _respuesta(403, {"error": "No tienes permiso para cambiar la foto de este punto"})
        recurso = event["resource"]
        if metodo == "POST" and recurso.endswith("/upload-url"):
            return _portada_upload_url(event, bloque)
        if metodo == "PUT" and recurso.endswith("/portada"):
            return _portada_fijar(event, bloque)
        if metodo == "DELETE" and recurso.endswith("/portada"):
            return _portada_quitar(bloque)
        return _respuesta(405, {"error": "Esta acción no está disponible. Recarga la página e inténtalo de nuevo"})

    # POST (create a point): tecnico too, besides admin/super_admin. tecnico is forced to their own company like admin (see the `else` branch of empresa_id below).
    if metodo == "POST" and not id_bloque and rol not in ("tecnico", "admin", "super_admin"):
        return _respuesta(403, {"error": "No tienes permiso para crear puntos. Pide ayuda a un administrador"})
    # PUT/DELETE (edit/delete an existing point): admin/super_admin only; tecnico can create but not modify or delete.
    if metodo in ("PUT", "DELETE") and rol not in ("admin", "super_admin"):
        return _respuesta(403, {"error": "Solo los administradores pueden editar o eliminar puntos. Pide ayuda a un administrador"})

    # ── POST /bloques ──
    if metodo == "POST" and not id_bloque:
        body = json.loads(event.get("body") or "{}")
        nombre = body.get("nombre")
        if not isinstance(nombre, str) or not nombre.strip():
            return _respuesta(400, {"error": "Escribe el nombre del punto"})
        nombre = nombre.strip()
        descripcion = body.get("descripcion")
        if descripcion is not None and not isinstance(descripcion, str):
            return _respuesta(400, {"error": "La descripción debe ser un texto. Corrígela e inténtalo de nuevo"})

        # coordenadas/ciudad/departamento: required; a monitoring point makes no sense without coordinates.
        error_coords = _validar_coordenadas(body.get("coordenadas"))
        if error_coords:
            return _respuesta(error_coords[0], {"error": error_coords[1]})
        coordenadas = body.get("coordenadas")

        ciudad = body.get("ciudad")
        if not isinstance(ciudad, str) or not ciudad.strip():
            return _respuesta(400, {"error": "Indica la ciudad del punto"})
        ciudad = ciudad.strip()

        departamento = body.get("departamento")
        if not isinstance(departamento, str) or not departamento.strip():
            return _respuesta(400, {"error": "Indica el departamento del punto"})
        departamento = departamento.strip()

        # tipo_estructura: optional free text (not validated against a fixed list). tipo_material is not
        # here: it is a company/zone property (POST /empresas).
        tipo_estructura = body.get("tipo_estructura")
        if tipo_estructura is not None and not isinstance(tipo_estructura, str):
            return _respuesta(400, {"error": "El tipo de estructura debe ser un texto. Corrígelo e inténtalo de nuevo"})

        # grosor_mm: optional, numeric.
        grosor_mm = body.get("grosor_mm")
        if grosor_mm is not None and (not isinstance(grosor_mm, (int, float)) or isinstance(grosor_mm, bool)):
            return _respuesta(400, {"error": "El grosor debe ser un número en milímetros. Corrígelo e inténtalo de nuevo"})

        # empresa_id: ONLY super_admin sends it (and it is required for them), validated against `empresas`,
        # same pattern as POST /usuarios. For admin it is forced to their own, never from the body.
        if rol == "super_admin":
            empresa_id = body.get("empresa_id")
            if not empresa_id:
                return _respuesta(400, {"error": "Selecciona la zona donde quedará el punto"})
            if not tabla_empresas.get_item(Key={"id_empresa": empresa_id}).get("Item"):
                return _respuesta(404, {"error": "No se encontró la zona seleccionada. Actualiza la lista e inténtalo de nuevo"})
        else:
            empresa_id = creador.get("empresa_id")
            if not empresa_id:
                return _respuesta(400, {"error": "Tu usuario no tiene una zona asignada. Contacta a un superadministrador para que te la asigne"})

        if _nombre_bloque_repetido(empresa_id, nombre):
            return _respuesta(409, {"error": f"Ya existe un punto llamado '{nombre}' en esta zona. Elige otro nombre"})

        id_bloque_nuevo = f"BLQ-{uuid.uuid4()}"
        item = {
            "id_bloque": id_bloque_nuevo,
            "empresa_id": empresa_id,
            "nombre": nombre,
            "coordenadas": coordenadas,
            "ciudad": ciudad,
            "departamento": departamento,
            "activo": True,
            "fecha_creacion": datetime.now(timezone.utc).isoformat(),
            "creado_por_id": creador.get("id_usuario", ""),
        }
        if descripcion is not None:
            item["descripcion"] = descripcion
        if tipo_estructura is not None:
            item["tipo_estructura"] = tipo_estructura
        if grosor_mm is not None:
            item["grosor_mm"] = grosor_mm
        # Frozen creator name (stays readable if the account is deleted later).
        if creador.get("nombre"):
            item["creado_por_nombre"] = creador.get("nombre")
        # lat/lng arrive as float from the frontend; DynamoDB requires Decimal.
        item = floats_to_decimal(item)
        tabla_bloques.put_item(Item=item)
        _crear_marcador_s3_bloque(empresa_id, id_bloque_nuevo)
        return _respuesta(201, item)

    # PUT/DELETE need the block and the company-scope check.
    if not id_bloque:
        return _respuesta(405, {"error": "Esta acción no está disponible. Recarga la página e inténtalo de nuevo"})
    bloque = tabla_bloques.get_item(Key={"id_bloque": id_bloque}).get("Item")
    if not bloque:
        return _respuesta(404, {"error": "No se encontró el punto. Actualiza la lista e inténtalo de nuevo"})
    if rol != "super_admin" and bloque.get("empresa_id") != creador.get("empresa_id"):
        return _respuesta(403, {"error": "No puedes modificar puntos de otra zona"})

    # ── PUT /bloques/{id_bloque} ──
    if metodo == "PUT":
        body = json.loads(event.get("body") or "{}")
        nombre = body.get("nombre")
        descripcion = body.get("descripcion")
        activo = body.get("activo")
        coordenadas = body.get("coordenadas")
        ciudad = body.get("ciudad")
        departamento = body.get("departamento")
        tipo_estructura = body.get("tipo_estructura")
        grosor_mm = body.get("grosor_mm")
        if all(
            v is None
            for v in (nombre, descripcion, activo, coordenadas, ciudad, departamento, tipo_estructura, grosor_mm)
        ):
            return _respuesta(400, {"error": "No hay cambios para guardar. Modifica al menos un dato"})

        campos = {}
        if nombre is not None:
            if not isinstance(nombre, str):
                return _respuesta(400, {"error": "El nombre del punto debe ser un texto. Corrígelo e inténtalo de nuevo"})
            nombre = nombre.strip()
            if not nombre:
                return _respuesta(400, {"error": "El nombre del punto no puede estar vacío. Escribe un nombre"})
            if _nombre_bloque_repetido(bloque.get("empresa_id"), nombre, excluir_id=id_bloque):
                return _respuesta(409, {"error": f"Ya existe un punto llamado '{nombre}' en esta zona. Elige otro nombre"})
            campos["nombre"] = nombre
        if descripcion is not None:
            if not isinstance(descripcion, str):
                return _respuesta(400, {"error": "La descripción debe ser un texto. Corrígela e inténtalo de nuevo"})
            campos["descripcion"] = descripcion
        if activo is not None:
            if not isinstance(activo, bool):
                return _respuesta(400, {"error": "No se pudo cambiar el estado del punto. Recarga la página e inténtalo de nuevo"})
            campos["activo"] = activo
        # coordenadas/ciudad/departamento/tipo_estructura are optional in PUT (required in POST): an existing
        # block can be edited field by field. tipo_material is not here (company property).
        if coordenadas is not None:
            error_coords = _validar_coordenadas(coordenadas)
            if error_coords:
                return _respuesta(error_coords[0], {"error": error_coords[1]})
            campos["coordenadas"] = coordenadas
        if ciudad is not None:
            if not isinstance(ciudad, str) or not ciudad.strip():
                return _respuesta(400, {"error": "Indica la ciudad del punto"})
            campos["ciudad"] = ciudad.strip()
        if departamento is not None:
            if not isinstance(departamento, str) or not departamento.strip():
                return _respuesta(400, {"error": "Indica el departamento del punto"})
            campos["departamento"] = departamento.strip()
        if tipo_estructura is not None:
            if not isinstance(tipo_estructura, str):
                return _respuesta(400, {"error": "El tipo de estructura debe ser un texto. Corrígelo e inténtalo de nuevo"})
            campos["tipo_estructura"] = tipo_estructura
        if grosor_mm is not None:
            if not isinstance(grosor_mm, (int, float)) or isinstance(grosor_mm, bool):
                return _respuesta(400, {"error": "El grosor debe ser un número en milímetros. Corrígelo e inténtalo de nuevo"})
            campos["grosor_mm"] = grosor_mm

        expr = "SET " + ", ".join(f"#{k} = :{k}" for k in campos)
        nombres = {f"#{k}": k for k in campos}
        # lat/lng arrive as float from the frontend; DynamoDB requires Decimal.
        valores = floats_to_decimal({f":{k}": v for k, v in campos.items()})
        tabla_bloques.update_item(
            Key={"id_bloque": id_bloque},
            UpdateExpression=expr,
            ExpressionAttributeNames=nombres,
            ExpressionAttributeValues=valores,
        )
        return _respuesta(200, _con_portada_url(tabla_bloques.get_item(Key={"id_bloque": id_bloque}).get("Item", {})))

    # ── DELETE /bloques/{id_bloque} ──
    if metodo == "DELETE":
        # Deleting a block that has measurements would leave them pointing to a missing block_id (orphans). Block instead of cascading.
        if _contar_mediciones_de_bloque(id_bloque) > 0:
            return _respuesta(409, {"error": "No se puede eliminar el punto porque tiene mediciones. Elimina o mueve primero sus mediciones"})
        # The `empresas/{e}/{b}/` marker is deleted BEFORE the item and not best-effort (like zone delete):
        # if S3 fails the response is 500 with the point intact and a retry works; the other way round, a
        # retry would get 404 and the marker would stay orphaned forever.
        empresa_marcador = bloque.get("empresa_id")
        if empresa_marcador:
            s3.delete_object(Bucket=BUCKET_NAME, Key=f"empresas/{empresa_marcador}/{id_bloque}/")
        tabla_bloques.delete_item(Key={"id_bloque": id_bloque})
        # Race: the count above and measurement inserts (another Lambda, another table) are not atomic.
        # Count again once the point is deleted: if one slipped in, restore the point (only if still
        # absent) and return the same 409.
        if _contar_mediciones_de_bloque(id_bloque) > 0:
            try:
                tabla_bloques.put_item(Item=bloque, ConditionExpression="attribute_not_exists(id_bloque)")
            except Exception as e:
                logger.error("RESTAURAR_PUNTO_FALLO id_bloque=%s error=%s", id_bloque, e)
            if empresa_marcador:
                _crear_marcador_s3_bloque(empresa_marcador, id_bloque)
            return _respuesta(409, {"error": "No se puede eliminar el punto porque tiene mediciones. Elimina o mueve primero sus mediciones"})
        _borrar_objeto(bloque.get("portada_key"))
        return _respuesta(204, None)

    return _respuesta(405, {"error": "Esta acción no está disponible. Recarga la página e inténtalo de nuevo"})


# ── Main handler ──

def lambda_handler(event: dict, context) -> dict:
    metodo = event.get("httpMethod", "")
    resource = event.get("resource", "")
    path_params = event.get("pathParameters") or {}

    try:
        rechazo = _rechazo_demo(event)
        if rechazo:
            return rechazo
        rechazo = _rechazo_cuenta_inactiva(_usuario_actual(event))
        if rechazo:
            return rechazo

        # ── /bloques and /bloques/{id_bloque}: same Lambda, separate routes ──
        if resource.startswith("/bloques"):
            return _handle_bloques(event, metodo, path_params.get("id_bloque"))

        return _respuesta(405, {"error": "Esta acción no está disponible. Recarga la página e inténtalo de nuevo"})

    except Exception as e:
        logger.exception("Error en api_puntos (bloques): %s", e)
        return _respuesta(500, {"error": "Ocurrió un error inesperado. Inténtalo de nuevo; si persiste, contacta a un administrador"})
