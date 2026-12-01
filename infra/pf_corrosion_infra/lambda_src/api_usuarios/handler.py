"""pf-corrosion users, companies and collaborators Lambda.

API Gateway routes:
POST   /usuarios                       create user (per the creator's CREATABLE_ROLES)
GET    /usuarios                       list users (admin/super_admin)
GET    /usuarios/me                    own profile, with company name/department/city/zones
PUT    /usuarios/me                    update own profile (photo as base64, max ~150KB)
PUT    /usuarios/{id_usuario}          update a user (admin/super_admin, company scope)
DELETE /usuarios/{id_usuario}/eliminar permanent delete; 409 if the user has points/measurements
                                       (disable instead, or ?forzar=true for super_admin)
DELETE /usuarios/{id_usuario}          disable a user
POST   /colaborador                    create a temporary collaborator with a nickname
GET    /empresas, POST /empresas       list / create companies (super_admin); zonas required
PUT    /empresas/{id_empresa}          edit name, active flag, location, material, zonas
DELETE /empresas/{id_empresa}          delete an empty zone (404 / 409 with counts); no cascade
POST   /empresas/{id}/logo/upload-url  presigned S3 POST for the logo (JPEG/PNG/WebP, max 5 MB)
PUT|DELETE /empresas/{id}/logo         set / remove the logo (super_admin any; admin and tecnico
                                       their own company; cliente 403)

Direct event (daily EventBridge cron): no httpMethod -> expired collaborator cleanup.

RBAC: roles super_admin (cross-company), admin, tecnico, cliente and the read-only demo (never creatable via the API). CREATABLE_ROLES states which
roles each role can create. A new user's `empresa_id` is always forced to the creator's unless
the creator is super_admin. `_usuario_actual` resolves the caller's item through the
`cognito-sub-index` GSI, because `id_usuario` (PK, `USR-<uuid>`) is not `cognito_sub`.
"""
import json
import logging
import os
import re
import uuid
from decimal import Decimal
from datetime import datetime, timezone, timedelta

import boto3
from boto3.dynamodb.conditions import Key, Attr
from botocore.config import Config
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

TABLA_USUARIOS           = os.environ["TABLA_USUARIOS"]
TABLA_EMPRESAS           = os.environ["TABLA_EMPRESAS"]
TABLA_PUNTOS_MEDICIONES  = os.environ["TABLA_PUNTOS_MEDICIONES"]
TABLA_BLOQUES            = os.environ["TABLA_BLOQUES"]
USER_POOL_ID             = os.environ["USER_POOL_ID"]
BUCKET_NAME              = os.environ["BUCKET_NAME"]
REGION                   = os.environ["REGION"]

dynamodb = boto3.resource("dynamodb", region_name=REGION)
tabla    = dynamodb.Table(TABLA_USUARIOS)
tabla_empresas = dynamodb.Table(TABLA_EMPRESAS)
tabla_puntos_mediciones = dynamodb.Table(TABLA_PUNTOS_MEDICIONES)
# Read-only: count the points (blocks) of a zone before deleting it.
tabla_bloques = dynamodb.Table(TABLA_BLOQUES)
cognito  = boto3.client("cognito-idp", region_name=REGION)
# Only to leave the `empresas/{id_empresa}/` marker when creating a company (grant limited to
# PutObject under that prefix, see CorriaComputeStack). Also signs the logo POST/GET
# (`empresas/{id}/logo/*`), hence SigV4.
s3 = boto3.client("s3", region_name=REGION, config=Config(signature_version="s3v4"))

# Company logo: images only, max 5 MB, direct S3 upload (presigned POST).
LOGO_MAX_BYTES = 5 * 1024 * 1024
EXPIRA_SUBIDA_S = 600  # presigned POST validity
EXPIRA_LECTURA_S = 900  # presigned logo GET validity
EXTENSIONES_IMAGEN = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
_EXT_LOGO = "|".join(EXTENSIONES_IMAGEN.values())
_CLAVE_LOGO = re.compile(rf"^empresas/[^/]+/logo/[0-9a-f-]{{36}}\.({_EXT_LOGO})$")

# `demo` is deliberately absent: no API route can create, promote to or edit into it (only scripts/crear_demo.py).
ROLES_VALIDOS = {"super_admin", "admin", "tecnico", "cliente"}
CAMPOS_PROTEGIDOS_ME    = {"email", "rol", "id_usuario", "cognito_sub", "fecha_creacion"}
CAMPOS_PERMITIDOS_ME    = {"nombre", "telefono", "cargo", "avatar_color", "foto_perfil", "fecha_ultimo_login"}
# ~150KB of base64 text: plenty for a small cropped profile photo (200-300px), far below the 400KB DynamoDB item limit.
FOTO_PERFIL_MAX_CHARS   = 150_000
CAMPOS_PERMITIDOS_ADMIN = {"nombre", "rol", "telefono", "cargo"}

# Explicit user creation hierarchy (not by numeric level; super_admin is the only one that can create its own rank).
CREATABLE_ROLES = {
    "super_admin": {"super_admin", "admin", "tecnico", "cliente"},
    "admin": {"tecnico", "cliente"},
    "tecnico": {"cliente"},
    "cliente": set(),
}


# ── Helpers ──

def _json_default(obj):
    """Fallback serializer for json.dumps: Decimal (e.g. `zonas`) becomes a number, everything else falls back to str()."""
    if isinstance(obj, Decimal):
        return float(obj)
    return str(obj)


_NOMBRES_ROL = {
    "super_admin": "superadministrador",
    "admin": "administrador",
    "tecnico": "técnico",
    "cliente": "cliente",
}


def _rol_legible(rol) -> str:
    """Role name to show the user (never the internal code)."""
    return _NOMBRES_ROL.get(rol, "desconocido")


def _respuesta(codigo: int, cuerpo) -> dict:
    return {
        "statusCode": codigo,
        "headers": {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"},
        "body": json.dumps(cuerpo, ensure_ascii=False, default=_json_default),
    }


def floats_to_decimal(obj):
    """Recursively convert floats to Decimal for DynamoDB (used for `zonas`). Same helper as in api_puntos and inference (no shared module between lambdas)."""
    if isinstance(obj, list):
        return [floats_to_decimal(x) for x in obj]
    elif isinstance(obj, dict):
        return {k: floats_to_decimal(v) for k, v in obj.items()}
    elif isinstance(obj, float):
        return Decimal(str(obj))
    return obj


def _validar_zonas(zonas) -> tuple[int, str] | None:
    """Validate `zonas`: list of polygons {puntos: [{lat,lng}, ...]}, 3+ points each, 1+ polygons (several separate patches if the site is split). Required."""
    if not isinstance(zonas, list) or not zonas:
        return 400, "Dibuja al menos una zona en el mapa para continuar"
    for zona in zonas:
        if not isinstance(zona, dict) or not isinstance(zona.get("puntos"), list):
            return 400, "Una de las zonas dibujadas no es válida. Vuelve a dibujarla en el mapa"
        puntos = zona["puntos"]
        if len(puntos) < 3:
            return 400, "Cada zona necesita al menos 3 vértices para cerrar el área. Agrega más vértices en el mapa"
        for p in puntos:
            if not isinstance(p, dict):
                return 400, "Una de las zonas dibujadas tiene un vértice inválido. Vuelve a dibujarla en el mapa"
            for campo in ("lat", "lng"):
                valor = p.get(campo)
                if not isinstance(valor, (int, float)) or isinstance(valor, bool):
                    return 400, "Una de las zonas dibujadas tiene coordenadas inválidas. Vuelve a dibujarla en el mapa"
    return None

def _claims(event: dict) -> dict:
    return event.get("requestContext", {}).get("authorizer", {}).get("claims", {})

def _es_admin(event: dict) -> bool:
    """True if the caller is admin or super_admin. Cheap check (JWT claims only, no DynamoDB): use it when the caller's empresa_id is not needed; otherwise use `_usuario_actual`."""
    grupos = set((_claims(event).get("cognito:groups", "") or "").split(","))
    return bool(grupos & {"admin", "super_admin"})

def _email_usuario(event: dict) -> str:
    return _claims(event).get("email", "")

def _buscar_por_email(email: str) -> dict | None:
    resp = tabla.query(
        IndexName="email-index",
        KeyConditionExpression=Key("email").eq(email),
        Limit=1,
    )
    items = resp.get("Items", [])
    return items[0] if items else None

def _usuario_actual(event: dict) -> dict | None:
    """Full `usuarios` item (role, empresa_id, id_usuario, ...) of the caller, by JWT `sub`, via the
    cognito-sub-index GSI. Needed because `id_usuario` (PK, `USR-<uuid>`) is not `cognito_sub`.
    Returns None without a sub or without an item (accounts are no longer auto-provisioned, see
    _respuesta_sin_registro).
    """
    sub = _claims(event).get("sub", "")
    if not sub:
        return None
    resp = tabla.query(
        IndexName="cognito-sub-index",
        KeyConditionExpression=Key("cognito_sub").eq(sub),
        Limit=1,
    )
    items = resp.get("Items", [])
    return items[0] if items else None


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

def _puede_gestionar_logo(creador: dict | None, id_empresa: str) -> bool:
    """super_admin: any company. admin and tecnico: only their own. cliente (or no record / no company): never."""
    if not creador:
        return False
    rol = creador.get("rol")
    if rol == "super_admin":
        return True
    return rol in ("admin", "tecnico") and bool(creador.get("empresa_id")) and creador.get("empresa_id") == id_empresa

def _url_logo(clave: str | None) -> str | None:
    """Short-lived presigned GET; None if there is no logo or signing fails."""
    if not clave:
        return None
    try:
        return s3.generate_presigned_url(
            "get_object", Params={"Bucket": BUCKET_NAME, "Key": clave}, ExpiresIn=EXPIRA_LECTURA_S
        )
    except Exception as e:
        logger.warning("No se pudo firmar el logo %s: %s", clave, e)
        return None

def _con_logo_url(empresa: dict) -> dict:
    """Copy of the company with `logo_url` (if it has `logo_key`)."""
    out = dict(empresa)
    url = _url_logo(empresa.get("logo_key"))
    if url:
        out["logo_url"] = url
    return out

def _borrar_objeto(clave: str | None) -> None:
    """Best-effort delete of the previous logo: the DynamoDB item governs. One retry; on failure log a greppable ERROR line (ORPHAN_S3)."""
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

def _logo_upload_url(event: dict, id_empresa: str) -> dict:
    """POST /empresas/{id}/logo/upload-url -> presigned POST (key, type and size fixed by the policy; S3 rejects the rest)."""
    try:
        body = json.loads(event.get("body") or "{}")
    except ValueError:
        return _respuesta(400, {"error": "No se pudo leer la solicitud. Recarga la página e inténtalo de nuevo"})
    content_type = str(body.get("content_type") or "").strip().lower()
    extension = EXTENSIONES_IMAGEN.get(content_type)
    if not extension:
        return _respuesta(400, {"error": "Tipo de imagen no soportado. Usa una imagen JPEG, PNG o WebP"})
    clave = f"empresas/{id_empresa}/logo/{uuid.uuid4()}.{extension}"
    post = s3.generate_presigned_post(
        Bucket=BUCKET_NAME,
        Key=clave,
        Fields={"Content-Type": content_type},
        Conditions=[{"Content-Type": content_type}, ["content-length-range", 1, LOGO_MAX_BYTES]],
        ExpiresIn=EXPIRA_SUBIDA_S,
    )
    return _respuesta(200, {
        "url": post["url"],
        "fields": post["fields"],
        "logo_key": clave,
        "max_bytes": LOGO_MAX_BYTES,
        "expira_en_s": EXPIRA_SUBIDA_S,
    })

def _logo_fijar(event: dict, empresa: dict) -> dict:
    """PUT /empresas/{id}/logo: validate the key (own prefix, format, existence), store it and delete the previous logo."""
    try:
        body = json.loads(event.get("body") or "{}")
    except ValueError:
        return _respuesta(400, {"error": "No se pudo leer la solicitud. Recarga la página e inténtalo de nuevo"})
    clave = body.get("logo_key")
    id_empresa = empresa["id_empresa"]
    if not isinstance(clave, str) or not _CLAVE_LOGO.match(clave) or not clave.startswith(f"empresas/{id_empresa}/logo/"):
        return _respuesta(400, {"error": "El logo no es válido. Vuelve a subirlo"})
    try:
        peso = s3.head_object(Bucket=BUCKET_NAME, Key=clave)["ContentLength"]
    except ClientError:
        return _respuesta(400, {"error": "No se encontró la imagen subida. Vuelve a subirla"})
    if peso > LOGO_MAX_BYTES:
        _borrar_objeto(clave)
        return _respuesta(400, {"error": "La imagen supera los 5 MB. Elige una más liviana"})
    anterior = empresa.get("logo_key")
    tabla_empresas.update_item(
        Key={"id_empresa": id_empresa},
        UpdateExpression="SET logo_key = :k",
        ExpressionAttributeValues={":k": clave},
    )
    if anterior and anterior != clave:
        _borrar_objeto(anterior)
    return _respuesta(200, _con_logo_url(tabla_empresas.get_item(Key={"id_empresa": id_empresa}).get("Item", {})))

def _logo_quitar(empresa: dict) -> dict:
    """DELETE /empresas/{id}/logo: remove the attribute and the object."""
    id_empresa = empresa["id_empresa"]
    anterior = empresa.get("logo_key")
    if anterior:
        tabla_empresas.update_item(
            Key={"id_empresa": id_empresa},
            UpdateExpression="REMOVE logo_key",
        )
        _borrar_objeto(anterior)
    return _respuesta(200, _con_logo_url(tabla_empresas.get_item(Key={"id_empresa": id_empresa}).get("Item", {})))

def _contar(tabla_dyn, indice: str, campo: str, valor: str) -> int:
    """Count the items of a GSI (`campo` = `valor`) paging, without fetching them."""
    total = 0
    kwargs = dict(IndexName=indice, KeyConditionExpression=Key(campo).eq(valor), Select="COUNT")
    while True:
        resp = tabla_dyn.query(**kwargs)
        total += resp.get("Count", len(resp.get("Items", [])))
        if "LastEvaluatedKey" not in resp:
            return total
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]

def _plural(n: int, sing: str, plur: str) -> str:
    return f"{n} {sing if n == 1 else plur}"

def _objetos_de_empresa(id_empresa: str) -> list[dict]:
    """All objects under `empresas/{id_empresa}/` (key and size)."""
    objetos = []
    kwargs = dict(Bucket=BUCKET_NAME, Prefix=f"empresas/{id_empresa}/")
    while True:
        resp = s3.list_objects_v2(**kwargs)
        objetos.extend(resp.get("Contents", []))
        if not resp.get("IsTruncated"):
            return objetos
        kwargs["ContinuationToken"] = resp["NextContinuationToken"]

def _eliminar_empresa(empresa: dict) -> dict:
    """DELETE /empresas/{id}: only an empty zone. First decides (counts and S3 listing, nothing touched);
    only if everything is clean it deletes the logo and empty markers and, last, the item. If an S3
    delete fails it aborts before deleting the item: a retry resumes where it stopped.
    """
    id_empresa = empresa["id_empresa"]
    puntos = _contar(tabla_bloques, "empresa_id-index", "empresa_id", id_empresa)
    usuarios = _contar(tabla, "empresa-index", "empresa_id", id_empresa)
    if puntos or usuarios:
        partes = []
        if puntos:
            partes.append(_plural(puntos, "punto", "puntos"))
        if usuarios:
            partes.append(_plural(usuarios, "usuario", "usuarios"))
        return _respuesta(409, {
            "error": f"No se puede eliminar la zona porque aún tiene {' y '.join(partes)}. "
                     "Elimina o mueve los puntos y reasigna o elimina los usuarios, e inténtalo de nuevo",
            "puntos": puntos, "usuarios": usuarios,
        })

    # Only markers (key ending in "/" and 0 bytes) and logo files of this zone are deleted; any other object (photos, results) blocks the delete.
    por_borrar, reales = [], []
    for o in _objetos_de_empresa(id_empresa):
        clave = o["Key"]
        if (clave.endswith("/") and not o.get("Size")) or _CLAVE_LOGO.match(clave) or clave == empresa.get("logo_key"):
            por_borrar.append(clave)
        else:
            reales.append(clave)
    if reales:
        return _respuesta(409, {
            "error": f"No se puede eliminar la zona porque aún guarda {_plural(len(reales), 'archivo', 'archivos')} en el almacenamiento. "
                     "Pide ayuda al equipo técnico para revisarlos antes de eliminarla",
            "archivos": len(reales),
        })

    for clave in por_borrar:
        s3.delete_object(Bucket=BUCKET_NAME, Key=clave)  # not best-effort: on failure the item stays and can be retried
    tabla_empresas.delete_item(Key={"id_empresa": id_empresa})
    return _respuesta(200, {"ok": True, "id_empresa": id_empresa})

def _fuera_de_alcance(creador: dict, usuario_objetivo: dict) -> bool:
    """True if `creador` can NOT operate (edit, change role, disable, reactivate or delete) on `usuario_objetivo`.
    - super_admin: no restriction.
    - admin: only users of THEIR affiliation with a strictly lower role (tecnico or cliente). An admin
      without affiliation manages nobody (otherwise `None == None` would let them touch anyone without
      a company), and never touches other admins or a super_admin.
    - any other role: nobody.
    """
    rol = creador.get("rol")
    if rol == "super_admin":
        return False
    if rol != "admin":
        return True
    empresa_id = creador.get("empresa_id")
    if not empresa_id or usuario_objetivo.get("empresa_id") != empresa_id:
        return True
    return usuario_objetivo.get("rol") not in CREATABLE_ROLES["admin"]


MENSAJE_FUERA_DE_ALCANCE = (
    "Solo puedes {accion} técnicos y clientes de tu afiliación. "
    "Pide ayuda a un superadministrador"
)

def _tiene_historial(cognito_sub: str) -> bool:
    """True if the user (identified by cognito_sub, the value points/measurements store as `usuario_id`)
    created at least one point or measurement. Same criterion api_puntos uses to block deleting a point
    with measurements: never cascade silently and leave `usuario_id` pointing to nobody.
    """
    if not cognito_sub:
        return False
    resp = tabla_puntos_mediciones.query(
        IndexName="usuario-timestamp-index",
        KeyConditionExpression=Key("usuario_id").eq(cognito_sub),
        Limit=1,
    )
    return bool(resp.get("Items"))

def _emails_super_admins_activos() -> list[str]:
    """Emails of the currently active super_admins, for the error message when an authenticated user has
    no registered account (no phantom account is auto-provisioned). "Active" follows _handle_cleanup:
    a missing `activo` (old accounts) counts as active; only `activo=False` excludes.
    """
    resp = tabla.scan(
        FilterExpression=Attr("rol").eq("super_admin")
        & (Attr("activo").not_exists() | Attr("activo").eq(True))
    )
    return [i["email"] for i in resp.get("Items", []) if i.get("email")]

def _contacto_super_admins() -> str:
    """Tail of the block message: names the active super_admins so the person knows whom to contact. If there are none, falls back to a generic text."""
    emails = _emails_super_admins_activos()
    if emails:
        return "Contacta a un administrador para que te dé acceso: " + ", ".join(emails)
    return "Contacta a un administrador del sistema para que te dé acceso."

def _respuesta_sin_registro() -> dict:
    """403 when the authenticated caller (valid JWT) has no row in `usuarios`. A real administrator must create the account with the right company; no phantom `cliente` is auto-provisioned."""
    return _respuesta(403, {"error": "Tu cuenta no está registrada. " + _contacto_super_admins()})

def _respuesta_afiliacion_inactiva(nombre_empresa: str) -> dict:
    """403 when the caller's affiliation was deactivated by a super_admin (PUT /empresas/{id_empresa} with activa=false). Without it, deactivating would only change a badge and its users would keep logging in."""
    return _respuesta(403, {
        "error": f"La afiliación {nombre_empresa} está desactivada. " + _contacto_super_admins()
    })

def _sanitizar_nickname(nickname: str) -> str:
    """Convert a nickname to a string safe to use as an email local part."""
    return re.sub(r"[^a-z0-9]", "", nickname.lower())

def _validar_password(password: str) -> str | None:
    """Validate against the real User Pool password policy (auth_stack.py: min 8, upper, lower, digit). Returns the error message, or None if valid. Runs BEFORE touching Cognito so an invalid attempt never creates the user."""
    faltantes = []
    if len(password) < 8:
        faltantes.append("mínimo 8 caracteres")
    if not re.search(r"[A-Z]", password):
        faltantes.append("al menos una mayúscula")
    if not re.search(r"[a-z]", password):
        faltantes.append("al menos una minúscula")
    if not re.search(r"[0-9]", password):
        faltantes.append("al menos un número")
    if not faltantes:
        return None
    return "La contraseña debe tener: " + ", ".join(faltantes)


def _rollback_usuario_cognito(username: str, motivo: Exception) -> None:
    """Undo the Cognito creation when a later step fails, so the user is never orphaned (in Cognito, invisible in DynamoDB). Best effort: if the rollback itself fails it is logged for manual review."""
    try:
        cognito.admin_delete_user(UserPoolId=USER_POOL_ID, Username=username)
        logger.warning("Rollback OK: usuario Cognito '%s' eliminado tras fallo (%s)", username, motivo)
    except Exception as rollback_err:
        logger.error(
            "Rollback FALLÓ para '%s' (motivo original: %s) — requiere limpieza manual: %s",
            username, motivo, rollback_err,
        )


# ── Cleanup of expired collaborators (EventBridge) ──

def _handle_cleanup() -> dict:
    ahora = datetime.now(timezone.utc).isoformat()
    kwargs = {
        "FilterExpression": Attr("es_colaborador").eq(True)
            & Attr("activo").eq(True)
            & Attr("vence_en").lte(ahora)
    }
    vencidos = []
    while True:
        resp = tabla.scan(**kwargs)
        vencidos.extend(resp.get("Items", []))
        ultima = resp.get("LastEvaluatedKey")
        if not ultima:
            break
        kwargs = {**kwargs, "ExclusiveStartKey": ultima}

    deshabilitados = []
    for item in vencidos:
        cognito_id = item.get("cognito_username") or item.get("email")
        id_usuario = item.get("id_usuario")
        try:
            cognito.admin_disable_user(UserPoolId=USER_POOL_ID, Username=cognito_id)
            # Revoke already-issued refresh tokens: disabling only blocks new logins. If the user no longer exists in Cognito there is nothing to close.
            try:
                cognito.admin_user_global_sign_out(UserPoolId=USER_POOL_ID, Username=cognito_id)
            except cognito.exceptions.UserNotFoundException:
                logger.warning("Colaborador %s no existe en Cognito al cerrar sesiones", id_usuario)
            tabla.update_item(
                Key={"id_usuario": id_usuario},
                UpdateExpression="SET #activo = :f, #fecha_des = :ahora",
                ExpressionAttributeNames={"#activo": "activo", "#fecha_des": "fecha_deshabilitacion"},
                ExpressionAttributeValues={":f": False, ":ahora": ahora},
            )
            deshabilitados.append(id_usuario)
            logger.info("Colaborador vencido deshabilitado: %s (%s)", item.get("nickname"), id_usuario)
        except Exception as e:
            logger.error("Error deshabilitando colaborador %s: %s", id_usuario, e)

    logger.info("Cleanup completado: %d colaboradores vencidos deshabilitados", len(deshabilitados))
    return {"statusCode": 200, "body": json.dumps({"deshabilitados": len(deshabilitados)})}


# ── Demo account backup (daily job) ──

def _verificar_cuenta_demo() -> None:
    """Keep the demo account usable if someone altered it by hand: enabled, in group `demo`, original email (verified) and, when DEMO_PASSWORD is set, its permanent password. No-op without DEMO_EMAIL. Never raises: a failure here must not stop the collaborator cleanup."""
    email = (os.environ.get("DEMO_EMAIL") or "").strip()
    if not email:
        return
    try:
        fila = _buscar_por_email(email)
        # The row's sub still finds the user if its Cognito email was changed.
        username = (fila or {}).get("cognito_sub") or email
        usuario = cognito.admin_get_user(UserPoolId=USER_POOL_ID, Username=username)
        atributos = {a["Name"]: a["Value"] for a in usuario.get("UserAttributes", [])}
        if not usuario.get("Enabled", True):
            cognito.admin_enable_user(UserPoolId=USER_POOL_ID, Username=username)
            logger.warning("Cuenta demo estaba deshabilitada: habilitada")
        grupos = cognito.admin_list_groups_for_user(UserPoolId=USER_POOL_ID, Username=username).get("Groups", [])
        if ROL_DEMO not in {g.get("GroupName") for g in grupos}:
            cognito.admin_add_user_to_group(UserPoolId=USER_POOL_ID, Username=username, GroupName=ROL_DEMO)
            logger.warning("Cuenta demo no estaba en el grupo demo: agregada")
        if atributos.get("email") != email or atributos.get("email_verified") != "true":
            cognito.admin_update_user_attributes(
                UserPoolId=USER_POOL_ID, Username=username,
                UserAttributes=[{"Name": "email", "Value": email}, {"Name": "email_verified", "Value": "true"}],
            )
            logger.warning("Cuenta demo con email alterado: restaurado")
        password = os.environ.get("DEMO_PASSWORD") or ""
        if password:
            cognito.admin_set_user_password(UserPoolId=USER_POOL_ID, Username=username, Password=password, Permanent=True)
    except Exception as e:
        logger.error("No se pudo verificar la cuenta demo: %s", e)


# ── Main handler ──

def lambda_handler(event: dict, context) -> dict:
    # EventBridge scheduled event (no httpMethod)
    if "httpMethod" not in event:
        _verificar_cuenta_demo()
        return _handle_cleanup()

    metodo    = event.get("httpMethod", "")
    resource  = event.get("resource", "")
    path_params = event.get("pathParameters") or {}
    id_usuario  = path_params.get("id_usuario")
    id_empresa  = path_params.get("id_empresa")

    try:
        rechazo_demo = _rechazo_demo(event)
        if rechazo_demo:
            return rechazo_demo

        # ── GET /usuarios/me ──
        if metodo == "GET" and resource == "/usuarios/me":
            email = _email_usuario(event)
            if not email:
                return _respuesta(401, {"error": "No se pudo identificar tu sesión. Cierra sesión y vuelve a ingresar"})
            usuario = _buscar_por_email(email)
            if not usuario:
                return _respuesta_sin_registro()
            # Resolve the readable affiliation data: the frontend only knows empresa_id (opaque) and cannot
            # resolve it itself because GET /empresas is super_admin only; each user may see their OWN
            # affiliation here. admin/tecnico need departamento/ciudad to auto-fill a point's location, and
            # `empresa_zonas` (the drawn polygons) lets the dashboard offer "Center on my zone".
            if usuario.get("empresa_id"):
                empresa = tabla_empresas.get_item(Key={"id_empresa": usuario["empresa_id"]}).get("Item")
                # Deactivated affiliation: the user cannot enter. super_admin never gets here (no empresa_id), so someone can always reactivate it.
                if empresa and empresa.get("activa") is False:
                    return _respuesta_afiliacion_inactiva(empresa.get("nombre", usuario["empresa_id"]))
                usuario = {
                    **usuario,
                    "empresa_nombre": empresa.get("nombre") if empresa else None,
                    "empresa_departamento": empresa.get("departamento") if empresa else None,
                    "empresa_ciudad": empresa.get("ciudad") if empresa else None,
                    "empresa_zonas": empresa.get("zonas") if empresa else None,
                    "empresa_logo_url": _url_logo(empresa.get("logo_key")) if empresa else None,
                }
            return _respuesta(200, usuario)

        # ── PUT /usuarios/me ──
        elif metodo == "PUT" and resource == "/usuarios/me":
            email = _email_usuario(event)
            if not email:
                return _respuesta(401, {"error": "No se pudo identificar tu sesión. Cierra sesión y vuelve a ingresar"})
            usuario = _buscar_por_email(email)
            if not usuario:
                return _respuesta_sin_registro()
            body = json.loads(event.get("body") or "{}")
            campos = {k: v for k, v in body.items() if k in CAMPOS_PERMITIDOS_ME}
            if not campos:
                return _respuesta(400, {"error": "No hay cambios válidos para guardar. Revisa los datos e inténtalo de nuevo"})
            if "foto_perfil" in campos and len(campos["foto_perfil"] or "") > FOTO_PERFIL_MAX_CHARS:
                return _respuesta(400, {"error": "La foto de perfil es demasiado grande. Elige una imagen más liviana"})
            expr    = "SET " + ", ".join(f"#{k} = :{k}" for k in campos)
            nombres = {f"#{k}": k for k in campos}
            valores = {f":{k}": v for k, v in campos.items()}
            tabla.update_item(
                Key={"id_usuario": usuario["id_usuario"]},
                UpdateExpression=expr,
                ExpressionAttributeNames=nombres,
                ExpressionAttributeValues=valores,
            )
            # Return the full updated user (not just a message): the frontend replaces its in-memory profile with it.
            actualizado = tabla.get_item(Key={"id_usuario": usuario["id_usuario"]}).get("Item", {})
            if actualizado.get("empresa_id"):
                empresa = tabla_empresas.get_item(Key={"id_empresa": actualizado["empresa_id"]}).get("Item")
                actualizado = {
                    **actualizado,
                    "empresa_nombre": empresa.get("nombre") if empresa else None,
                    "empresa_zonas": empresa.get("zonas") if empresa else None,
                    "empresa_departamento": empresa.get("departamento") if empresa else None,
                    "empresa_ciudad": empresa.get("ciudad") if empresa else None,
                    "empresa_logo_url": _url_logo(empresa.get("logo_key")) if empresa else None,
                }
            return _respuesta(200, actualizado)

        # ── GET /usuarios ──
        elif metodo == "GET" and resource == "/usuarios":
            creador = _usuario_actual(event)
            if not creador or creador.get("rol") not in ("admin", "super_admin"):
                # tecnico can only create cliente (no list, no edit); cliente has no user management.
                return _respuesta(403, {"error": "No tienes permiso para ver la lista de usuarios. Pide acceso a un administrador"})

            if creador.get("rol") == "super_admin":
                resp = tabla.scan()
                return _respuesta(200, resp.get("Items", []))

            resp = tabla.query(
                IndexName="empresa-index",
                KeyConditionExpression=Key("empresa_id").eq(creador.get("empresa_id")),
            )
            return _respuesta(200, resp.get("Items", []))

        # ── POST /colaborador: create a temporary collaborator ──
        elif metodo == "POST" and resource == "/colaborador":
            if not _es_admin(event):
                return _respuesta(403, {"error": "Solo los administradores pueden crear colaboradores. Pide ayuda a un administrador"})

            body     = json.loads(event.get("body") or "{}")
            nickname = (body.get("nickname") or "").strip()
            password = body.get("password", "")
            dias     = int(body.get("dias", 30))
            rol      = body.get("rol", "tecnico")

            if not nickname:
                return _respuesta(400, {"error": "Escribe un nombre de usuario para el colaborador"})
            error_password = _validar_password(password)
            if error_password:
                return _respuesta(400, {"error": error_password})
            if not 1 <= dias <= 30:
                return _respuesta(400, {"error": "La vigencia debe ser de entre 1 y 30 días. Ajusta el valor e inténtalo de nuevo"})
            if rol not in ROLES_VALIDOS:
                return _respuesta(400, {"error": "Rol no válido. Elige superadministrador, administrador, técnico o cliente"})
            # Same creation hierarchy as POST /usuarios: an admin must not be
            # able to mint an admin/super_admin collaborator with a crafted body.
            creador = _usuario_actual(event)
            if not creador:
                return _respuesta(403, {"error": "No se pudo verificar tu cuenta. Cierra sesión y vuelve a ingresar"})
            rol_creador = creador.get("rol")
            if rol not in CREATABLE_ROLES.get(rol_creador, set()):
                return _respuesta(403, {"error": f"Tu rol ({_rol_legible(rol_creador)}) no puede crear colaboradores con rol {_rol_legible(rol)}. Elige un rol menor o pide ayuda a un administrador"})

            sanitizado = _sanitizar_nickname(nickname)
            if not sanitizado:
                return _respuesta(400, {"error": "El nombre de usuario no es válido. Usa al menos una letra o un número"})

            # Same company scoping as POST /usuarios: without empresa_id the
            # collaborator is invisible in the admin's list (sparse GSI), the
            # admin gets 403 on disable/delete and uploads fail. An admin's
            # collaborator inherits the creator's company; only a super_admin
            # chooses one (validated, must be active). A super_admin
            # collaborator belongs to no company.
            if rol == "super_admin":
                empresa_id = None
            elif rol_creador == "super_admin":
                empresa_id = body.get("empresa_id")
                if not isinstance(empresa_id, str) or not empresa_id.strip():
                    return _respuesta(400, {"error": "Selecciona la afiliación del colaborador"})
                empresa = tabla_empresas.get_item(Key={"id_empresa": empresa_id}).get("Item")
                if not empresa or empresa.get("activa") is False:
                    return _respuesta(400, {"error": "La afiliación seleccionada no existe o está desactivada. Actualiza la lista e inténtalo de nuevo"})
            else:
                empresa_id = creador.get("empresa_id")
                if not empresa_id:
                    return _respuesta(400, {"error": "Tu cuenta no tiene una afiliación asignada, así que no puedes crear colaboradores. Pide ayuda a un administrador"})

            email_interno      = f"{sanitizado}@corria.app"
            cognito_username   = email_interno  # login identifier for the collaborator
            vence_en           = (datetime.now(timezone.utc) + timedelta(days=dias)).isoformat()
            creado_por         = _email_usuario(event)

            resp_cognito = cognito.admin_create_user(
                UserPoolId=USER_POOL_ID,
                Username=cognito_username,
                UserAttributes=[
                    {"Name": "email",          "Value": email_interno},
                    {"Name": "email_verified", "Value": "true"},
                    {"Name": "given_name",     "Value": nickname},
                ],
                MessageAction="SUPPRESS",
            )
            cognito_sub = next(
                (a["Value"] for a in resp_cognito["User"]["Attributes"] if a["Name"] == "sub"),
                None,
            )

            id_nuevo = f"USR-{uuid.uuid4()}"
            item = {
                "id_usuario":      id_nuevo,
                "email":           email_interno,
                "cognito_username": cognito_username,
                "nickname":        nickname,
                "cognito_sub":     cognito_sub,
                "rol":             rol,
                "es_colaborador":  True,
                "dias_max":        dias,
                "vence_en":        vence_en,
                "creado_por":      creado_por,
                "nombre":          nickname,
                "activo":          True,
                "fecha_creacion":  datetime.now(timezone.utc).isoformat(),
            }
            if empresa_id:
                item["empresa_id"] = empresa_id
            # From here on any failure must undo the admin_create_user above, or the user is orphaned in Cognito (exists there, invisible in this table) and blocks the nickname forever.
            try:
                cognito.admin_set_user_password(
                    UserPoolId=USER_POOL_ID,
                    Username=cognito_username,
                    Password=password,
                    Permanent=True,
                )
                cognito.admin_add_user_to_group(
                    UserPoolId=USER_POOL_ID,
                    Username=cognito_username,
                    GroupName=rol,
                )
                tabla.put_item(Item=item)
            except Exception as e:
                _rollback_usuario_cognito(cognito_username, e)
                raise

            logger.info("Colaborador creado: %s → %s (vence %s)", nickname, id_nuevo, vence_en)
            return _respuesta(201, {
                "mensaje":    f"Colaborador '{nickname}' creado correctamente",
                "id_usuario": id_nuevo,
                "nickname":   nickname,
                "vence_en":   vence_en,
                "login":      nickname,
                "password":   password,
            })

        # ── POST /usuarios ──
        elif metodo == "POST" and resource == "/usuarios":
            creador = _usuario_actual(event)
            if not creador:
                return _respuesta(403, {"error": "No se pudo verificar tu cuenta. Cierra sesión y vuelve a ingresar"})
            rol_creador = creador.get("rol")

            body    = json.loads(event.get("body") or "{}")
            email   = body.get("email")
            nombre  = body.get("nombre", "")
            cargo   = body.get("cargo", "")
            rol     = body.get("rol", "cliente")
            if not email:
                return _respuesta(400, {"error": "Escribe el correo electrónico del usuario"})
            if rol not in ROLES_VALIDOS:
                return _respuesta(400, {"error": "Rol no válido. Elige superadministrador, administrador, técnico o cliente"})
            if rol not in CREATABLE_ROLES.get(rol_creador, set()):
                return _respuesta(403, {"error": f"Tu rol ({_rol_legible(rol_creador)}) no puede crear usuarios con rol {_rol_legible(rol)}. Elige un rol menor o pide ayuda a un administrador"})

            # A new user's empresa_id is ALWAYS forced to the creator's, never taken from the body, unless the
            # creator is super_admin (the only role that may pass an explicit one, validated against `empresas`).
            # Exception: a NEW super_admin has no empresa_id (belongs to no affiliation, sees everything), so it
            # is neither required nor validated.
            if rol == "super_admin":
                empresa_id = None
            elif rol_creador == "super_admin":
                empresa_id = body.get("empresa_id")
                if not empresa_id:
                    return _respuesta(400, {"error": "Selecciona la afiliación del usuario"})
                if not tabla_empresas.get_item(Key={"id_empresa": empresa_id}).get("Item"):
                    return _respuesta(404, {"error": "No se encontró la afiliación seleccionada. Actualiza la lista e inténtalo de nuevo"})
            else:
                empresa_id = creador.get("empresa_id")

            resp_cognito = cognito.admin_create_user(
                UserPoolId=USER_POOL_ID,
                Username=email,
                UserAttributes=[
                    {"Name": "email",          "Value": email},
                    {"Name": "email_verified", "Value": "true"},
                    {"Name": "given_name",     "Value": nombre},
                ],
                DesiredDeliveryMediums=["EMAIL"],
            )
            cognito_sub = next(
                (a["Value"] for a in resp_cognito["User"]["Attributes"] if a["Name"] == "sub"),
                None,
            )
            # Same risk as /colaborador: if anything fails from here, undo admin_create_user to avoid an orphan.
            try:
                cognito.admin_add_user_to_group(
                    UserPoolId=USER_POOL_ID, Username=email, GroupName=rol,
                )
                id_nuevo = f"USR-{uuid.uuid4()}"
                item_nuevo = {
                    "id_usuario":    id_nuevo,
                    "email":         email,
                    "cognito_sub":   cognito_sub,
                    "rol":           rol,
                    "nombre":        nombre,
                    "cargo":         cargo,
                    "fecha_creacion": datetime.now(timezone.utc).isoformat(),
                    "activo":        True,
                }
                if empresa_id:
                    item_nuevo["empresa_id"] = empresa_id
                tabla.put_item(Item=item_nuevo)
            except Exception as e:
                _rollback_usuario_cognito(email, e)
                raise
            return _respuesta(201, {"mensaje": f"Usuario creado. Se envió contraseña temporal a {email}"})

        # ── PUT /usuarios/{id_usuario} ──
        elif metodo == "PUT" and resource == "/usuarios/{id_usuario}" and id_usuario:
            creador = _usuario_actual(event)
            if not creador or creador.get("rol") not in ("admin", "super_admin"):
                return _respuesta(403, {"error": "Solo los administradores pueden modificar usuarios. Pide ayuda a un administrador"})
            body = json.loads(event.get("body") or "{}")
            resp = tabla.get_item(Key={"id_usuario": id_usuario})
            usuario = resp.get("Item")
            if not usuario:
                return _respuesta(404, {"error": "No se encontró el usuario. Actualiza la lista e inténtalo de nuevo"})
            # Editing oneself (profile) skips the management scope but only allows non-privileged fields: never one's own role, no reactivation.
            es_propio = bool(creador.get("id_usuario")) and creador.get("id_usuario") == id_usuario
            if es_propio:
                if body.get("reactivar") is True or ("rol" in body and body["rol"] != usuario.get("rol")):
                    return _respuesta(403, {"error": "No puedes cambiar tu propio rol. Pide ayuda a un superadministrador"})
                body = {k: v for k, v in body.items() if k != "rol"}
            elif _fuera_de_alcance(creador, usuario):
                return _respuesta(403, {"error": MENSAJE_FUERA_DE_ALCANCE.format(accion="modificar")})

            if body.get("reactivar") is True:
                email_objetivo = usuario.get("email")
                cognito.admin_enable_user(UserPoolId=USER_POOL_ID, Username=email_objetivo)
                ahora = datetime.now(timezone.utc).isoformat()
                try:
                    tabla.update_item(
                        Key={"id_usuario": id_usuario},
                        UpdateExpression="SET #activo = :verdad, #fecha_reac = :ahora REMOVE #fecha_des",
                        ExpressionAttributeNames={
                            "#activo": "activo",
                            "#fecha_reac": "fecha_reactivacion",
                            "#fecha_des": "fecha_deshabilitacion",
                        },
                        ExpressionAttributeValues={":verdad": True, ":ahora": ahora},
                    )
                except Exception as e:
                    # Without this, Cognito would let the user log in while DynamoDB shows them inactive: undo the enable so both agree.
                    try:
                        cognito.admin_disable_user(UserPoolId=USER_POOL_ID, Username=email_objetivo)
                    except Exception as rollback_err:
                        logger.error("Rollback de reactivación falló para '%s': %s", email_objetivo, rollback_err)
                    raise
                return _respuesta(200, tabla.get_item(Key={"id_usuario": id_usuario}).get("Item", {}))

            campos = {k: v for k, v in body.items() if k in CAMPOS_PERMITIDOS_ADMIN}
            if not campos:
                return _respuesta(400, {"error": "No hay cambios válidos para guardar. Revisa los datos e inténtalo de nuevo"})
            rol_nuevo  = campos.get("rol")
            rol_actual = usuario.get("rol")
            email_usr  = usuario.get("email")
            cambio_rol_aplicado = False
            if rol_nuevo and rol_nuevo != rol_actual:
                if rol_actual == ROL_DEMO:
                    return _respuesta(403, {"error": "La cuenta de demostración no se puede modificar"})
                if rol_nuevo not in ROLES_VALIDOS:
                    return _respuesta(400, {"error": "Rol no válido. Elige superadministrador, administrador, técnico o cliente"})
                # Same limit as creation: a role that cannot CREATE a role cannot grant it by editing either (otherwise an admin could promote themselves or a company user to super_admin).
                if rol_nuevo not in CREATABLE_ROLES.get(creador.get("rol"), set()):
                    return _respuesta(403, {"error": f"Tu rol ({_rol_legible(creador.get('rol'))}) no puede asignar el rol {_rol_legible(rol_nuevo)}. Elige un rol menor o pide ayuda a un administrador"})
                try:
                    if rol_actual in ROLES_VALIDOS:
                        cognito.admin_remove_user_from_group(
                            UserPoolId=USER_POOL_ID, Username=email_usr, GroupName=rol_actual,
                        )
                    cognito.admin_add_user_to_group(
                        UserPoolId=USER_POOL_ID, Username=email_usr, GroupName=rol_nuevo,
                    )
                    cambio_rol_aplicado = True
                except Exception as e:
                    # The remove may have succeeded before the add failed: without this rollback the user has no Cognito group (no role permissions).
                    if rol_actual in ROLES_VALIDOS:
                        try:
                            cognito.admin_add_user_to_group(
                                UserPoolId=USER_POOL_ID, Username=email_usr, GroupName=rol_actual,
                            )
                        except Exception as rollback_err:
                            logger.error("Rollback de cambio de rol falló para '%s': %s", email_usr, rollback_err)
                    raise

            expr    = "SET " + ", ".join(f"#{k} = :{k}" for k in campos)
            nombres = {f"#{k}": k for k in campos}
            valores = {f":{k}": v for k, v in campos.items()}
            try:
                tabla.update_item(
                    Key={"id_usuario": id_usuario},
                    UpdateExpression=expr,
                    ExpressionAttributeNames=nombres,
                    ExpressionAttributeValues=valores,
                )
            except Exception as e:
                if cambio_rol_aplicado:
                    # Cognito already has the new role but DynamoDB failed to update: undo the group change so they do not disagree.
                    try:
                        cognito.admin_remove_user_from_group(
                            UserPoolId=USER_POOL_ID, Username=email_usr, GroupName=rol_nuevo,
                        )
                        if rol_actual in ROLES_VALIDOS:
                            cognito.admin_add_user_to_group(
                                UserPoolId=USER_POOL_ID, Username=email_usr, GroupName=rol_actual,
                            )
                    except Exception as rollback_err:
                        logger.error("Rollback de cambio de rol (post-Dynamo) falló para '%s': %s", email_usr, rollback_err)
                raise
            return _respuesta(200, {"mensaje": "Usuario actualizado", "id_usuario": id_usuario})

        # ── DELETE /usuarios/{id_usuario}/eliminar ──
        elif metodo == "DELETE" and resource == "/usuarios/{id_usuario}/eliminar" and id_usuario:
            creador = _usuario_actual(event)
            if not creador or creador.get("rol") not in ("admin", "super_admin"):
                return _respuesta(403, {"error": "Solo los administradores pueden eliminar usuarios. Pide ayuda a un administrador"})
            email_propio = _email_usuario(event)
            resp    = tabla.get_item(Key={"id_usuario": id_usuario})
            usuario = resp.get("Item")
            if not usuario:
                return _respuesta(404, {"error": "No se encontró el usuario. Actualiza la lista e inténtalo de nuevo"})
            if _fuera_de_alcance(creador, usuario):
                return _respuesta(403, {"error": MENSAJE_FUERA_DE_ALCANCE.format(accion="eliminar")})
            if usuario.get("email") == email_propio:
                return _respuesta(400, {"error": "No puedes eliminar tu propia cuenta. Pide a otro administrador que lo haga"})
            query_params = event.get("queryStringParameters") or {}
            forzar = query_params.get("forzar") == "true" and creador.get("rol") == "super_admin"
            if _tiene_historial(usuario.get("cognito_sub", "")) and not forzar:
                return _respuesta(
                    409,
                    {"error": "Este usuario tiene puntos o mediciones asociados, y eliminarlo dejaría ese "
                              "historial sin responsable. Deshabilítalo en su lugar, "
                              "o pide a un superadministrador que fuerce la eliminación "
                              "(el nombre queda guardado en cada punto y medición, así que el "
                              "historial se sigue viendo aunque la cuenta desaparezca)."},
                )
            email_objetivo = usuario.get("email")
            try:
                cognito.admin_delete_user(UserPoolId=USER_POOL_ID, Username=email_objetivo)
            except cognito.exceptions.UserNotFoundException:
                # Already gone from Cognito (e.g. an earlier attempt deleted Cognito and the DynamoDB delete failed): continue and delete the row.
                logger.warning("Usuario '%s' ya no existe en Cognito; se borra solo la fila %s", email_objetivo, id_usuario)
            try:
                tabla.delete_item(Key={"id_usuario": id_usuario})
            except Exception as e:
                # An admin_delete_user cannot be safely undone (the same user cannot be recreated with its original sub), so leave a strong trace for manual cleanup rather than a silent phantom row.
                logger.error(
                    "INCONSISTENCIA: '%s' (%s) se borró de Cognito pero el delete en DynamoDB falló — "
                    "requiere borrar la fila a mano en pf-corrosion-usuarios: %s",
                    email_objetivo, id_usuario, e,
                )
                raise
            return _respuesta(200, {"mensaje": "Usuario eliminado permanentemente"})

        # ── DELETE /usuarios/{id_usuario}: disable ──
        elif metodo == "DELETE" and resource == "/usuarios/{id_usuario}" and id_usuario:
            creador = _usuario_actual(event)
            if not creador or creador.get("rol") not in ("admin", "super_admin"):
                return _respuesta(403, {"error": "Solo los administradores pueden deshabilitar usuarios. Pide ayuda a un administrador"})
            resp    = tabla.get_item(Key={"id_usuario": id_usuario})
            usuario = resp.get("Item")
            if not usuario:
                return _respuesta(404, {"error": "No se encontró el usuario. Actualiza la lista e inténtalo de nuevo"})
            if _fuera_de_alcance(creador, usuario):
                return _respuesta(403, {"error": MENSAJE_FUERA_DE_ALCANCE.format(accion="deshabilitar")})
            email_objetivo = usuario.get("email")
            cognito.admin_disable_user(UserPoolId=USER_POOL_ID, Username=email_objetivo)
            ahora = datetime.now(timezone.utc).isoformat()
            try:
                tabla.update_item(
                    Key={"id_usuario": id_usuario},
                    UpdateExpression="SET #activo = :falso, #fecha_des = :ahora",
                    ExpressionAttributeNames={"#activo": "activo", "#fecha_des": "fecha_deshabilitacion"},
                    ExpressionAttributeValues={":falso": False, ":ahora": ahora},
                )
            except Exception as e:
                # Without this, Cognito blocks login while DynamoDB shows the user active: undo the disable.
                try:
                    cognito.admin_enable_user(UserPoolId=USER_POOL_ID, Username=email_objetivo)
                except Exception as rollback_err:
                    logger.error("Rollback de deshabilitación falló para '%s': %s", email_objetivo, rollback_err)
                raise
            return _respuesta(200, {"mensaje": "Usuario deshabilitado correctamente"})

        # ── GET /empresas (super_admin) ──
        elif metodo == "GET" and resource == "/empresas":
            creador = _usuario_actual(event)
            if not creador or creador.get("rol") != "super_admin":
                return _respuesta(403, {"error": "Solo un superadministrador puede ver la lista de afiliaciones"})
            resp = tabla_empresas.scan()
            return _respuesta(200, {"empresas": [_con_logo_url(e) for e in resp.get("Items", [])]})

        # ── POST /empresas (super_admin) ──
        elif metodo == "POST" and resource == "/empresas":
            creador = _usuario_actual(event)
            if not creador or creador.get("rol") != "super_admin":
                return _respuesta(403, {"error": "Solo un superadministrador puede crear afiliaciones"})
            body = json.loads(event.get("body") or "{}")
            nombre = (body.get("nombre") or "").strip()
            if not nombre:
                return _respuesta(400, {"error": "Escribe el nombre de la afiliación"})
            # departamento/ciudad: required on creation; they place the company readably before a zone is drawn.
            departamento = body.get("departamento")
            if not isinstance(departamento, str) or not departamento.strip():
                return _respuesta(400, {"error": "Indica el departamento de la afiliación"})
            departamento = departamento.strip()
            ciudad = body.get("ciudad")
            if not isinstance(ciudad, str) or not ciudad.strip():
                return _respuesta(400, {"error": "Indica la ciudad de la afiliación"})
            ciudad = ciudad.strip()
            # tipo_material: optional free text, a property of the whole SITE (points of a zone usually share a material), so it is asked here and not per point.
            tipo_material = body.get("tipo_material")
            if tipo_material is not None and not isinstance(tipo_material, str):
                return _respuesta(400, {"error": "El tipo de material debe ser un texto. Corrígelo e inténtalo de nuevo"})
            # zonas: required, every company needs its drawn area.
            zonas = body.get("zonas")
            error_zonas = _validar_zonas(zonas)
            if error_zonas:
                return _respuesta(error_zonas[0], {"error": error_zonas[1]})
            # Avoid obvious duplicate names (case-insensitive); a scan is fine here: a handful of companies, not thousands.
            existentes = tabla_empresas.scan().get("Items", [])
            if any(e.get("nombre", "").strip().lower() == nombre.lower() for e in existentes):
                return _respuesta(409, {"error": f"Ya existe una afiliación llamada '{nombre}'. Elige otro nombre"})
            id_empresa = f"EMP-{uuid.uuid4()}"
            item = {
                "id_empresa": id_empresa,
                "nombre": nombre,
                "departamento": departamento,
                "ciudad": ciudad,
                "activa": True,
                "fecha_creacion": datetime.now(timezone.utc).isoformat(),
                "creado_por": creador.get("id_usuario", ""),
            }
            if tipo_material is not None:
                item["tipo_material"] = tipo_material
            item["zonas"] = zonas
            # zone lat/lng arrive as float from the frontend; DynamoDB requires Decimal.
            item = floats_to_decimal(item)
            tabla_empresas.put_item(Item=item)
            # Company "folder" marker in S3 (0-byte object). Measurements are stored under empresas/{empresa_id}/{bloque}/... (see lambda_src/inference); the marker only makes the folder visible in the console. Not blocking: the DynamoDB item governs.
            try:
                s3.put_object(Bucket=BUCKET_NAME, Key=f"empresas/{id_empresa}/", Body=b"")
            except Exception as e:
                logger.warning("No se pudo crear el marcador S3 de la empresa %s: %s", id_empresa, e)
            return _respuesta(201, item)

        # ── PUT /empresas/{id_empresa}: edit / activate-deactivate (super_admin) ──
        elif metodo == "PUT" and resource == "/empresas/{id_empresa}" and id_empresa:
            creador = _usuario_actual(event)
            if not creador or creador.get("rol") != "super_admin":
                return _respuesta(403, {"error": "Solo un superadministrador puede editar afiliaciones"})
            resp = tabla_empresas.get_item(Key={"id_empresa": id_empresa})
            empresa = resp.get("Item")
            if not empresa:
                return _respuesta(404, {"error": "No se encontró la afiliación. Actualiza la lista e inténtalo de nuevo"})

            body          = json.loads(event.get("body") or "{}")
            nombre        = body.get("nombre")
            activa        = body.get("activa")
            departamento  = body.get("departamento")
            ciudad        = body.get("ciudad")
            tipo_material = body.get("tipo_material")
            zonas         = body.get("zonas")
            if all(v is None for v in (nombre, activa, departamento, ciudad, tipo_material, zonas)):
                return _respuesta(400, {"error": "No hay cambios para guardar. Modifica al menos un dato"})

            campos = {}
            if nombre is not None:
                if not isinstance(nombre, str):
                    return _respuesta(400, {"error": "El nombre de la afiliación debe ser un texto. Corrígelo e inténtalo de nuevo"})
                nombre = nombre.strip()
                if not nombre:
                    return _respuesta(400, {"error": "El nombre de la afiliación no puede estar vacío. Escribe un nombre"})
                # Same case-insensitive duplicate check as POST /empresas, excluding the company being edited.
                existentes = tabla_empresas.scan().get("Items", [])
                if any(
                    e.get("nombre", "").strip().lower() == nombre.lower() and e.get("id_empresa") != id_empresa
                    for e in existentes
                ):
                    return _respuesta(409, {"error": f"Ya existe una afiliación llamada '{nombre}'. Elige otro nombre"})
                campos["nombre"] = nombre
            if activa is not None:
                if not isinstance(activa, bool):
                    return _respuesta(400, {"error": "No se pudo cambiar el estado de la afiliación. Recarga la página e inténtalo de nuevo"})
                campos["activa"] = activa
            if departamento is not None:
                if not isinstance(departamento, str) or not departamento.strip():
                    return _respuesta(400, {"error": "Indica el departamento de la afiliación"})
                campos["departamento"] = departamento.strip()
            if ciudad is not None:
                if not isinstance(ciudad, str) or not ciudad.strip():
                    return _respuesta(400, {"error": "Indica la ciudad de la afiliación"})
                campos["ciudad"] = ciudad.strip()
            if tipo_material is not None:
                if not isinstance(tipo_material, str):
                    return _respuesta(400, {"error": "El tipo de material debe ser un texto. Corrígelo e inténtalo de nuevo"})
                campos["tipo_material"] = tipo_material
            if zonas is not None:
                error_zonas = _validar_zonas(zonas)
                if error_zonas:
                    return _respuesta(error_zonas[0], {"error": error_zonas[1]})
                campos["zonas"] = zonas

            expr    = "SET " + ", ".join(f"#{k} = :{k}" for k in campos)
            nombres = {f"#{k}": k for k in campos}
            # zone lat/lng arrive as float from the frontend; DynamoDB requires Decimal.
            valores = floats_to_decimal({f":{k}": v for k, v in campos.items()})
            tabla_empresas.update_item(
                Key={"id_empresa": id_empresa},
                UpdateExpression=expr,
                ExpressionAttributeNames=nombres,
                ExpressionAttributeValues=valores,
            )
            return _respuesta(200, _con_logo_url(tabla_empresas.get_item(Key={"id_empresa": id_empresa}).get("Item", {})))

        # ── DELETE /empresas/{id_empresa}: delete an empty zone (super_admin) ──
        elif metodo == "DELETE" and resource == "/empresas/{id_empresa}" and id_empresa:
            creador = _usuario_actual(event)
            if not creador or creador.get("rol") != "super_admin":
                return _respuesta(403, {"error": "Solo un superadministrador puede eliminar zonas"})
            empresa = tabla_empresas.get_item(Key={"id_empresa": id_empresa}).get("Item")
            if not empresa:
                return _respuesta(404, {"error": "No se encontró la zona. Actualiza la lista e inténtalo de nuevo"})
            return _eliminar_empresa(empresa)

        # ── Company logo: super_admin any; admin and tecnico their own; cliente never (see _puede_gestionar_logo) ──
        elif resource in ("/empresas/{id_empresa}/logo/upload-url", "/empresas/{id_empresa}/logo") and id_empresa:
            creador = _usuario_actual(event)
            if not _puede_gestionar_logo(creador, id_empresa):
                return _respuesta(403, {"error": "No tienes permiso para cambiar el logo de esta afiliación"})
            empresa = tabla_empresas.get_item(Key={"id_empresa": id_empresa}).get("Item")
            if not empresa:
                return _respuesta(404, {"error": "No se encontró la afiliación. Actualiza la lista e inténtalo de nuevo"})
            if metodo == "POST" and resource.endswith("/upload-url"):
                return _logo_upload_url(event, id_empresa)
            if metodo == "PUT" and resource.endswith("/logo"):
                return _logo_fijar(event, empresa)
            if metodo == "DELETE" and resource.endswith("/logo"):
                return _logo_quitar(empresa)

        return _respuesta(405, {"error": "Esta acción no está disponible. Recarga la página e inténtalo de nuevo"})

    except cognito.exceptions.UsernameExistsException:
        return _respuesta(409, {"error": "Ya existe un usuario con ese correo electrónico. Usa otro correo"})
    except cognito.exceptions.UserNotFoundException:
        return _respuesta(404, {"error": "No se encontró la cuenta del usuario. Actualiza la lista e inténtalo de nuevo"})
    except Exception as e:
        logger.exception("Error en api_usuarios: %s", e)
        return _respuesta(500, {"error": "Ocurrió un error inesperado. Inténtalo de nuevo; si persiste, contacta a un administrador"})
