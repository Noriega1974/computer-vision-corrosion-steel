"""pf-corrosion inference Lambda: U-Net (final) or YOLOv8n-seg ONNX, picked by MODEL_TYPE / MODEL_KEY.

No model is packaged in the Lambda: model_store.py downloads the ONNX from the models bucket
to /tmp once per cold start. Both models return the same response contract and the ISO 10289
levels of _calcular_nivel. The area is measured on the whole photo, except for the U-Net with
the plate separator enabled (PLATE_MODEL_KEY), where it is measured on the plate (`area_base`).

Input: an image, either base64 (`imagen_base64`, mobile app) or already uploaded to S3
(`imagen_key`, web), plus the `bloque_id` of an EXISTING block. The image and result go to S3
and the measurement to DynamoDB (merged points+measurements table, `id_punto` = block id,
`sk` = "MED#{timestamp}").

Security: write access to the merged table and the image bucket; read-only on `usuarios` (role
and empresa_id of the uploader) and `bloques`. No Cognito permissions. `empresa_id` always comes
from the validated block, never from the body. Role `cliente` cannot upload (403).

Large photos: Lambda/API Gateway reject ~6 MB bodies, so the web asks POST /medicion/upload-url
for a presigned S3 POST (up to 50 MB), uploads to `uploads/{sub}/{uuid}.{ext}` and then calls
POST /medicion with `imagen_key`. The key is only accepted under the caller's own prefix.
Leftover temporary objects expire through the bucket lifecycle rule.

S3 layout: `empresas/{empresa_id}/{bloque_id}/{id_medicion}[_thumb].jpg|.json`.
"""
import base64
import io
import json
import logging
import math
import os
import re
import time
import uuid
import urllib.request
import urllib.error
from decimal import Decimal
from datetime import date, datetime, timedelta, timezone

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.config import Config
from botocore.exceptions import ClientError
from PIL import Image, ImageOps

import model_store
import placa_model
import unet_model
import yolo_model

logger = logging.getLogger()
logger.setLevel(logging.INFO)

BUCKET_NAME = os.environ["BUCKET_NAME"]
TABLA_MEDICIONES = os.environ["TABLA_MEDICIONES"]
TABLA_USUARIOS = os.environ["TABLA_USUARIOS"]
TABLA_BLOQUES = os.environ["TABLA_BLOQUES"]
TABLA_EMPRESAS = os.environ["TABLA_EMPRESAS"]
REGION = os.environ["REGION"]

_primera_inferencia = True  # True until this container serves its first photo

# Explicit SigV4: a presigned POST signed with the role temporary credentials needs it in us-east-1.
s3 = boto3.client("s3", region_name=REGION, config=Config(signature_version="s3v4"))
dynamodb = boto3.resource("dynamodb", region_name=REGION)
tabla_mediciones = dynamodb.Table(TABLA_MEDICIONES)
tabla_usuarios = dynamodb.Table(TABLA_USUARIOS)
tabla_bloques = dynamodb.Table(TABLA_BLOQUES)
tabla_empresas = dynamodb.Table(TABLA_EMPRESAS)


# Pillow warns above MAX_IMAGE_PIXELS and raises DecompressionBombError above twice that. A 200 MP
# phone photo is legitimate, so the limit is raised (twice 500 MP still blocks decompression bombs).
Image.MAX_IMAGE_PIXELS = 250_000_000
# Above this size a JPEG is decoded at reduced resolution (Image.draft): at 200 MP each copy would
# be ~600 MB and the handler holds 3-4 copies plus the model (~1.2 GB) in 3008 MB. Photos up to
# 100 MP are untouched, so model input matches the offline evaluator.
MAX_PIXELES_SIN_REDUCIR = 100_000_000

MAX_BYTES_FOTO = 50 * 1024 * 1024  # max uploaded photo size (50 MB)
PREFIJO_SUBIDAS = "uploads"
EXPIRA_SUBIDA_S = 600  # presigned POST validity
EXTENSIONES = {  # allowed content-type -> extension
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/bmp": "bmp",
    "image/tiff": "tif",
}
_CLAVE_SUBIDA = re.compile(r"^[A-Za-z0-9._-]+$")


# ── Type helpers ──

def floats_to_decimal(obj):
    if isinstance(obj, list):
        return [floats_to_decimal(x) for x in obj]
    elif isinstance(obj, dict):
        return {k: floats_to_decimal(v) for k, v in obj.items()}
    elif isinstance(obj, float):
        return Decimal(str(obj))
    return obj


class DecimalEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, Decimal):
            return float(obj)
        # NumPy scalars and arrays: NumPy 2 keeps float32 results that NumPy 1 promoted to float64.
        tolist = getattr(obj, "tolist", None)
        if callable(tolist):
            return tolist()
        return super().default(obj)


def _respuesta(codigo: int, cuerpo: dict) -> dict:
    return {
        "statusCode": codigo,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
        },
        "body": json.dumps(cuerpo, ensure_ascii=False, cls=DecimalEncoder),
    }


def _claims(event: dict) -> dict:
    """Claims of the JWT from the Cognito authorizer context."""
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
    """403 for a demo caller on every inference route (all of them write or re-analyze), detected by JWT group or by the `usuarios` row."""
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


ROLES_QUE_SUBEN = ("super_admin", "admin", "tecnico")
MENSAJE_ROL_SIN_SUBIDA = "Tu rol no puede subir mediciones. Pide ayuda a un administrador"


def _rechazo_subida(creador: dict | None) -> dict | None:
    """Only super_admin/admin/tecnico with an active account upload. Allowlist: unknown roles cannot."""
    if not creador or creador.get("rol") not in ROLES_QUE_SUBEN:
        return _respuesta(403, {"error": MENSAJE_ROL_SIN_SUBIDA})
    return _rechazo_cuenta_inactiva(creador)


# ── Block validation ──

def _validar_bloque(bloque_id, empresa_id_creador: str | None, es_super_admin: bool = False) -> dict:
    """Validate the required `bloque_id` of POST /medicion. Raises LookupError (404) if it does not
    exist, ValueError (400) if it belongs to another company (super_admin excepted) or is inactive.
    Returns the block item (the caller denormalizes empresa_id/bloque_nombre and reads coordinates).
    """
    if not isinstance(bloque_id, str) or not bloque_id.strip():
        raise ValueError("Selecciona el punto donde se guardará la medición")
    bloque = tabla_bloques.get_item(Key={"id_bloque": bloque_id}).get("Item")
    if not bloque:
        raise LookupError("No se encontró el punto seleccionado. Actualiza la lista e inténtalo de nuevo")
    if not es_super_admin and bloque.get("empresa_id") != empresa_id_creador:
        raise ValueError("El punto pertenece a otra zona. Elige un punto de tu zona")
    if bloque.get("activo") is False:
        raise ValueError("El punto está inactivo. Actívalo antes de subir mediciones")
    return bloque


# ── ONNX inference ──

IMGSZ = 1024  # input side of BOTH ONNX models (validated on session load)


def _abrir_imagen(datos: bytes) -> Image.Image:
    """Decode the photo and apply EXIF orientation first, so the model, the stored JPEG and the thumbnail see it upright."""
    img = Image.open(io.BytesIO(datos))
    ancho, alto = img.size
    if img.format == "JPEG" and ancho * alto > MAX_PIXELES_SIN_REDUCIR:
        # Giant photos only: the JPEG decoder downscales by 1/2, 1/4 or 1/8 before materializing the full image.
        img.draft("RGB", (ancho // 2, alto // 2))
    return ImageOps.exif_transpose(img).convert("RGB")


def _calcular_nivel(area_pct: float) -> int:
    """ISO 10289 level from `area_corroida_pct`: 0 none (< 0.05 %), 1 mild (< 10 %), 2 moderate (< 25 %), 3 severe (>= 25 %)."""
    if area_pct < 0.05:
        return 0
    elif area_pct < 10:
        return 1
    elif area_pct < 25:
        return 2
    return 3


def _separar_placa(imagen: Image.Image) -> dict:
    """Run the plate separator. NEVER raises: any failure leaves `mascara` as None and the request
    continues with the percentage over the whole photo. Returns:

    mascara    bool (h, w) plate mask, or None if unused (failure, or plate < MIN_PLACA_PCT_FOTO)
    pct_foto   % of the photo covered by the plate, or None on failure
    contorno   normalized {"puntos": [{x,y}]}, or None
    error      True if the separator failed
    descarga_ms, carga_ms, onnx_ms, total_ms
    """
    t0 = time.perf_counter()
    info = {"mascara": None, "pct_foto": None, "contorno": None, "error": False,
            "descarga_ms": 0, "carga_ms": 0, "onnx_ms": 0}
    try:
        sesion, t_placa = model_store.obtener_sesion_placa(s3, placa_model.SIZE)
        info.update(t_placa)
        mascara, info["onnx_ms"] = placa_model.separar(imagen, sesion)
        info["pct_foto"] = round(float(mascara.sum()) / mascara.size * 100.0, 2)
        if info["pct_foto"] >= placa_model.MIN_PLACA_PCT_FOTO:
            info["mascara"] = mascara
            try:
                info["contorno"] = placa_model.contorno(mascara)
            except Exception as exc:  # the outline is decorative: it does not invalidate the plate
                logger.warning("No se pudo calcular el contorno de la placa: %s", exc)
        else:
            logger.warning("Placa descartada: cubre %.2f %% de la foto (< %.1f %%); se usa la foto completa",
                           info["pct_foto"], placa_model.MIN_PLACA_PCT_FOTO)
    except Exception as exc:
        info["error"] = True
        logger.warning("Separador de placa fallo, se usa la foto completa: %s", exc, exc_info=True)
    info["total_ms"] = round((time.perf_counter() - t0) * 1000)
    return info


def _inferir(imagen: Image.Image, tiempos: dict | None = None) -> dict:
    """Dispatch to the model chosen by MODEL_TYPE and always return the same contract:
    nivel_corrosion, area_corroida_pct, confianza_promedio, detecciones, mascaras and `modelo`.

    Only with the U-Net and the plate separator enabled (PLATE_MODEL_KEY or PLATE_MODEL_LOCAL_PATH)
    these additive fields are added: area_base ("placa" | "foto"), area_corroida_pct_foto,
    placa_pct_foto, contorno_placa, modelo_placa. In that case `area_corroida_pct` (and so
    `nivel_corrosion`) is measured on the plate; if the separator fails or the plate covers < 3 % of
    the photo it falls back to the whole photo (`area_base` = "foto").

    Fills `tiempos` (if given) with the TIEMPOS_INFERENCIA fields known here.
    """
    global _primera_inferencia
    tipo = model_store.tipo_modelo()
    frio = _primera_inferencia
    t0 = time.perf_counter()

    sesion, t_modelo = model_store.obtener_sesion(s3, IMGSZ)
    placa = _separar_placa(imagen) if tipo == "unet" and model_store.placa_habilitada() else None
    t1 = time.perf_counter()  # main model inference time excludes the separator
    if tipo == "unet":
        if placa is not None and placa["mascara"] is not None:
            resultado, onnx_ms = unet_model.inferir(imagen, sesion, placa["mascara"])
        else:
            resultado, onnx_ms = unet_model.inferir(imagen, sesion)
    else:
        resultado, onnx_ms = yolo_model.inferir(imagen, sesion)
    if placa is not None:
        usa_placa = placa["mascara"] is not None
        if not usa_placa:
            resultado["area_corroida_pct_foto"] = resultado["area_corroida_pct"]
        resultado.update({
            "area_base": "placa" if usa_placa else "foto",
            "placa_pct_foto": placa["pct_foto"],
            "contorno_placa": placa["contorno"] if usa_placa else None,
            "modelo_placa": None if placa["error"] else model_store.etiqueta_placa(),
        })
    resultado["nivel_corrosion"] = _calcular_nivel(resultado["area_corroida_pct"])
    resultado["modelo"] = model_store.etiqueta_modelo(tipo)

    _primera_inferencia = False
    if tiempos is not None:
        tiempos.update({
            "modelo": resultado["modelo"],
            "arranque_en_frio": frio,
            "descarga_ms": t_modelo["descarga_ms"],
            "carga_ms": t_modelo["carga_ms"],
            "inferencia_ms": round((time.perf_counter() - t1) * 1000),
            "onnx_ms": onnx_ms,
            "modelo_total_ms": round((time.perf_counter() - t0) * 1000),
            "foto_px": list(imagen.size),
        })
        if placa is not None:
            tiempos.update({
                "area_base": resultado["area_base"],
                "placa_descarga_ms": placa["descarga_ms"],
                "placa_carga_ms": placa["carga_ms"],
                "placa_onnx_ms": placa["onnx_ms"],
                "placa_total_ms": placa["total_ms"],
            })
    return resultado


# ── Weather data ──

def _obtener_clima(lat: float, lng: float, fecha: str | None = None) -> dict | None:
    try:
        hoy = datetime.now(timezone.utc).date().isoformat()
        if fecha and fecha < hoy:
            # Historical data via the archive API (hourly -> value at 12:00)
            url = (
                f"https://archive-api.open-meteo.com/v1/archive"
                f"?latitude={lat}&longitude={lng}"
                f"&start_date={fecha}&end_date={fecha}"
                f"&hourly=temperature_2m,relative_humidity_2m,precipitation,windspeed_10m,winddirection_10m"
                f"&timezone=auto"
            )
            with urllib.request.urlopen(url, timeout=8) as resp:
                data = json.loads(resp.read())
            h = data.get("hourly", {})
            idx = 12  # noon value
            return {
                "temperatura_c":    h.get("temperature_2m", [None] * 24)[idx],
                "humedad_pct":      h.get("relative_humidity_2m", [None] * 24)[idx],
                "precipitacion_mm": h.get("precipitation", [None] * 24)[idx],
                "viento_kmh":       h.get("windspeed_10m", [None] * 24)[idx],
                "viento_direccion": h.get("winddirection_10m", [None] * 24)[idx],
            }
        else:
            url = (
                f"https://api.open-meteo.com/v1/forecast"
                f"?latitude={lat}&longitude={lng}"
                f"&current=temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m,wind_direction_10m"
                f"&timezone=auto"
            )
            with urllib.request.urlopen(url, timeout=5) as resp:
                data = json.loads(resp.read())
            current = data.get("current", {})
            return {
                "temperatura_c":    current.get("temperature_2m"),
                "humedad_pct":      current.get("relative_humidity_2m"),
                "precipitacion_mm": current.get("precipitation"),
                "viento_kmh":       current.get("wind_speed_10m"),
                "viento_direccion": current.get("wind_direction_10m"),
            }
    except Exception as exc:
        logger.warning("No se pudo obtener clima: %s", exc)
        return None


# ── Direct S3 upload (large photos) ──

def _prefijo_usuario(sub: str) -> str:
    return f"{PREFIJO_SUBIDAS}/{sub}/"


def _generar_url_subida(event: dict) -> dict:
    """POST /medicion/upload-url: presigned S3 POST for one photo.

    Body: {"content_type": "image/jpeg"}. The policy fixes the exact key, content-type and size
    (1 byte to MAX_BYTES_FOTO). Same role block as POST /medicion: `cliente` cannot upload.
    """
    sub = _claims(event).get("sub", "")
    if not sub:
        return _respuesta(401, {"error": "No se pudo identificar tu sesión. Cierra sesión y vuelve a ingresar"})
    rechazo = _rechazo_subida(_usuario_actual(event))
    if rechazo:
        return rechazo

    try:
        body = json.loads(event.get("body") or "{}")
    except ValueError:
        return _respuesta(400, {"error": "No se pudo leer la solicitud. Recarga la página e inténtalo de nuevo"})
    content_type = str(body.get("content_type") or "image/jpeg").strip().lower()
    extension = EXTENSIONES.get(content_type)
    if not extension:
        return _respuesta(400, {"error": "Tipo de imagen no soportado. Usa una imagen JPEG, PNG o WebP"})

    clave = f"{_prefijo_usuario(sub)}{uuid.uuid4()}.{extension}"
    post = s3.generate_presigned_post(
        Bucket=BUCKET_NAME,
        Key=clave,
        Fields={"Content-Type": content_type},
        Conditions=[
            {"Content-Type": content_type},
            ["content-length-range", 1, MAX_BYTES_FOTO],
        ],
        ExpiresIn=EXPIRA_SUBIDA_S,
    )
    return _respuesta(200, {
        "url": post["url"],
        "fields": post["fields"],
        "imagen_key": clave,
        "max_bytes": MAX_BYTES_FOTO,
        "expira_en_s": EXPIRA_SUBIDA_S,
    })


def _leer_subida(imagen_key, sub: str) -> bytes:
    """Read the photo uploaded with the presigned POST. The key must be under `uploads/{sub}/` (the
    JWT `sub`, never the body), so nobody can analyze another user's photo or read another prefix.
    Raises ValueError (400) if the key is invalid, missing or larger than MAX_BYTES_FOTO.
    """
    if not isinstance(imagen_key, str) or not imagen_key.strip():
        raise ValueError("Falta la imagen. Vuelve a subirla e inténtalo de nuevo")
    prefijo = _prefijo_usuario(sub) if sub else None
    resto = imagen_key[len(prefijo):] if prefijo and imagen_key.startswith(prefijo) else None
    if not resto or not _CLAVE_SUBIDA.match(resto) or resto in (".", ".."):
        raise ValueError("La imagen subida no es válida. Vuelve a subirla")
    try:
        meta = s3.head_object(Bucket=BUCKET_NAME, Key=imagen_key)
        if meta["ContentLength"] > MAX_BYTES_FOTO:
            _borrar_subida(imagen_key)
            raise ValueError(f"La foto supera el máximo de {MAX_BYTES_FOTO // (1024 * 1024)} MB. Elige una foto más liviana")
        return s3.get_object(Bucket=BUCKET_NAME, Key=imagen_key)["Body"].read()
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            raise ValueError("La foto no existe o expiró. Vuelve a subirla") from e
        raise


def _borrar_subida(imagen_key: str) -> None:
    """Delete the temporary object; a failure must not fail the request (the bucket lifecycle rule expires it anyway)."""
    try:
        s3.delete_object(Bucket=BUCKET_NAME, Key=imagen_key)
    except Exception as exc:
        logger.warning("No se pudo borrar la subida temporal %s: %s", imagen_key, exc)


# ── Re-analysis of a stored measurement (temporary tool) ──

CAMPOS_PLACA = ("area_base", "area_corroida_pct_foto", "placa_pct_foto", "contorno_placa", "modelo_placa")
_CAMPOS_BUSQUEDA = ("id_punto", "sk", "id_medicion", "timestamp", "fuente", "notas", "s3_key_imagen",
                    "s3_key_thumbnail", "s3_key_resultado", "area_corroida_pct", "nivel_corrosion",
                    "modelo", "area_base", "analisis_anterior", "lote_id", "lote_nombre")


def _buscar_medicion(id_punto: str, id_medicion: str) -> dict | None:
    """Measurement item with only the fields re-analysis needs (no masks or detections, which are heavy). None if missing."""
    nombres = {f"#c{i}": c for i, c in enumerate(_CAMPOS_BUSQUEDA)}
    kwargs = {
        "KeyConditionExpression": Key("id_punto").eq(id_punto) & Key("sk").begins_with("MED#"),
        "FilterExpression": Attr("id_medicion").eq(id_medicion),
        "ProjectionExpression": ", ".join(nombres),
        "ExpressionAttributeNames": nombres,
    }
    while True:
        resp = tabla_mediciones.query(**kwargs)
        for item in resp.get("Items", []):
            if item.get("id_medicion") == id_medicion:
                return item
        ultima = resp.get("LastEvaluatedKey")
        if not ultima:
            return None
        kwargs["ExclusiveStartKey"] = ultima


def _numero(valor):
    """The percentage is stored as a string in DynamoDB; `analisis_anterior` holds it as a number."""
    try:
        return Decimal(str(valor))
    except Exception:
        return valor


def _analisis_previo(item: dict) -> dict:
    """Snapshot of the analysis being replaced: percentage (area_base tells what it was computed on), level, model and measurement date."""
    previo = {
        "area_corroida_pct": _numero(item.get("area_corroida_pct")),
        "nivel_corrosion": item.get("nivel_corrosion"),
        "modelo": item.get("modelo"),
        "area_base": item.get("area_base"),
        "fecha": item.get("timestamp"),
    }
    return {k: v for k, v in previo.items() if v is not None}


def _reescribir_resultado(item: dict, resultado_ml: dict, extra: dict) -> None:
    """Rewrite the result JSON in S3. Best effort: DynamoDB is the source of truth, so a failure is only logged."""
    clave = item.get("s3_key_resultado")
    if not clave:
        return
    try:
        try:
            datos = json.loads(s3.get_object(Bucket=BUCKET_NAME, Key=clave)["Body"].read())
        except Exception:
            datos = {}
        if not isinstance(datos, dict):
            datos = {}
        for campo in CAMPOS_PLACA:
            datos.pop(campo, None)
        datos.update({
            "id_medicion": item.get("id_medicion"), "id_punto": item.get("id_punto"),
            "timestamp": item.get("timestamp"), "fuente": item.get("fuente"),
            "s3_key_imagen": item.get("s3_key_imagen"), "s3_key_thumbnail": item.get("s3_key_thumbnail"),
            "s3_key_resultado": clave,
            **resultado_ml, **extra,
        })
        s3.put_object(Bucket=BUCKET_NAME, Key=clave, ContentType="application/json",
                      Body=json.dumps(datos, ensure_ascii=False, cls=DecimalEncoder))
    except Exception as exc:
        logger.error("No se pudo reescribir el resultado %s: %s", clave, exc)


def _reanalizar_medicion(event: dict, tiempos: dict) -> dict:
    """POST /mediciones/{id_punto}/reanalizar?id_medicion=MED-... (super_admin only).

    Re-runs `_inferir` on the stored photo and replaces the analysis fields of the SAME item, as a
    new upload would (plate fields are removed if the new result lacks them). Photo, thumbnail,
    name, notes, location, dates and author are untouched. `analisis_anterior` keeps the ORIGINAL
    analysis and is written only once (if_not_exists). `reanalizado_en` is the last re-analysis UTC date.
    """
    t_inicio = time.perf_counter()
    usuario = _usuario_actual(event)
    if not usuario or usuario.get("rol") != "super_admin":
        return _respuesta(403, {"error": "No tienes permiso para reintentar el análisis. Pide ayuda a un administrador"})

    id_punto = (event.get("pathParameters") or {}).get("id_punto")
    id_medicion = (event.get("queryStringParameters") or {}).get("id_medicion")
    if not id_punto or not id_medicion:
        return _respuesta(400, {"error": "No se indicó qué medición usar. Recarga la página e inténtalo de nuevo"})

    item = _buscar_medicion(id_punto, id_medicion)
    if not item:
        return _respuesta(404, {"error": "No se encontró la medición. Actualiza la lista e inténtalo de nuevo"})
    if not item.get("s3_key_imagen"):
        return _respuesta(422, {"error": "Esta medición no tiene foto guardada, así que no se puede analizar de nuevo"})

    try:
        datos = s3.get_object(Bucket=BUCKET_NAME, Key=item["s3_key_imagen"])["Body"].read()
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return _respuesta(404, {"error": "No se encontró la foto guardada de esta medición"})
        raise
    try:
        imagen = _abrir_imagen(datos)
    except Image.DecompressionBombError:
        return _respuesta(400, {"error": "La foto es demasiado grande para analizarla. Usa una imagen de menor resolución"})
    del datos

    resultado_ml = _inferir(imagen, tiempos)
    ahora = datetime.now(timezone.utc).isoformat()
    tiempo_ms = round((time.perf_counter() - t_inicio) * 1000)

    asignaciones = {
        "nivel_corrosion": resultado_ml["nivel_corrosion"],
        "area_corroida_pct": str(resultado_ml["area_corroida_pct"]),
        "confianza_promedio": str(resultado_ml["confianza_promedio"]),
        "detecciones": floats_to_decimal(resultado_ml["detecciones"]),
        "mascaras": floats_to_decimal(resultado_ml["mascaras"]),
        "modelo": resultado_ml["modelo"],
        "tiempo_procesamiento_ms": tiempo_ms,
        "reanalizado_en": ahora,
    }
    quitar = []
    for campo in CAMPOS_PLACA:
        if campo in resultado_ml:  # only with the plate separator enabled
            asignaciones[campo] = floats_to_decimal(resultado_ml[campo])
        else:
            quitar.append(campo)

    nombres, valores, sets = {}, {}, []
    for i, (campo, valor) in enumerate(asignaciones.items()):
        nombres[f"#a{i}"], valores[f":a{i}"] = campo, valor
        sets.append(f"#a{i} = :a{i}")
    nombres["#ant"], valores[":ant"] = "analisis_anterior", _analisis_previo(item)
    sets.append("#ant = if_not_exists(#ant, :ant)")
    expr = "SET " + ", ".join(sets)
    if quitar:
        for j, campo in enumerate(quitar):
            nombres[f"#q{j}"] = campo
        expr += " REMOVE " + ", ".join(f"#q{j}" for j in range(len(quitar)))
    nombres["#id"], valores[":id"] = "id_medicion", id_medicion

    try:
        nuevo = tabla_mediciones.update_item(
            Key={"id_punto": id_punto, "sk": item["sk"]},
            UpdateExpression=expr,
            ConditionExpression="#id = :id",
            ExpressionAttributeNames=nombres,
            ExpressionAttributeValues=valores,
            ReturnValues="ALL_NEW",
        )["Attributes"]
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return _respuesta(404, {"error": "No se encontró la medición. Actualiza la lista e inténtalo de nuevo"})
        raise

    extra = {"tiempo_procesamiento_ms": tiempo_ms, "reanalizado_en": ahora}
    if nuevo.get("analisis_anterior"):
        extra["analisis_anterior"] = nuevo["analisis_anterior"]
    _reescribir_resultado(item, resultado_ml, extra)

    for campo_url, campo_key in (("url_imagen", "s3_key_imagen"), ("url_thumbnail", "s3_key_thumbnail")):
        if nuevo.get(campo_key):
            nuevo[campo_url] = s3.generate_presigned_url(
                "get_object", Params={"Bucket": BUCKET_NAME, "Key": nuevo[campo_key]}, ExpiresIn=3600)
    if "url_thumbnail" not in nuevo:
        nuevo["url_thumbnail"] = nuevo.get("url_imagen")

    logger.info("Medición %s reanalizada: nivel=%d, área=%.1f%%", id_medicion,
                resultado_ml["nivel_corrosion"], resultado_ml["area_corroida_pct"])
    return _respuesta(200, {"ok": True, "medicion": nuevo})


# ── Main handler ──

def lambda_handler(event: dict, context) -> dict:
    """Wrap _procesar_solicitud and emit ONE TIEMPOS_INFERENCIA log line per request (model, cold
    start, download, load, inference, handler total) for the latency study. `total_ms` includes
    validation, weather, S3 and DynamoDB.
    """
    try:
        rechazo_demo = _rechazo_demo(event)
    except Exception as e:
        logger.exception("Error comprobando el rol demo: %s", e)
        return _respuesta(500, {"error": "Ocurrió un error inesperado. Inténtalo de nuevo; si persiste, contacta a un administrador"})
    if rechazo_demo:
        return rechazo_demo
    t0 = time.perf_counter()
    tiempos: dict = {}
    ruta = event.get("resource") or event.get("path") or ""
    if ruta.endswith("/reanalizar"):
        # Temporary tool (super_admin): re-analyze a stored measurement.
        try:
            resp = _reanalizar_medicion(event, tiempos)
        except Exception as e:
            logger.exception("Error reanalizando la medicion: %s", e)
            return _respuesta(500, {"error": "Ocurrió un error inesperado. Inténtalo de nuevo; si persiste, contacta a un administrador"})
        if tiempos:
            tiempos["total_ms"] = round((time.perf_counter() - t0) * 1000)
            tiempos["status"] = resp["statusCode"]
            tiempos["accion"] = "reanalizar"
            logger.info("TIEMPOS_INFERENCIA %s", json.dumps(tiempos))
        return resp
    if ruta.endswith("/upload-url"):
        try:
            return _generar_url_subida(event)
        except Exception as e:
            logger.exception("Error generando la URL de subida: %s", e)
            return _respuesta(500, {"error": "Ocurrió un error inesperado. Inténtalo de nuevo; si persiste, contacta a un administrador"})
    resp = _procesar_solicitud(event, tiempos)
    if tiempos:  # empty if the request failed or was rejected before inference
        tiempos["total_ms"] = round((time.perf_counter() - t0) * 1000)
        tiempos["status"] = resp["statusCode"]
        logger.info("TIEMPOS_INFERENCIA %s", json.dumps(tiempos))
    return resp


def _tiempo_subida(valor) -> float | None:
    """Optional client `tiempo_subida_s`: finite number between 0 and 600; anything else is ignored (None)."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    if not math.isfinite(valor) or not 0 <= valor <= 600:
        return None
    return round(float(valor), 2)


NOMBRE_MAX = 80
LOTE_ID_MAX = 64
MAX_INTENTOS_SK = 5  # conditional-write retries on a measurement sort-key collision
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_LOTE_ID_RE = re.compile(r"[^a-zA-Z0-9_-]")


def _nombre_foto(valor) -> str:
    """Optional photo `nombre`: control characters removed, spaces collapsed, truncated to 80. Empty = not stored."""
    if not isinstance(valor, str):
        return ""
    limpio = " ".join(_CONTROL_RE.sub(" ", valor).split())
    return limpio[:NOMBRE_MAX].rstrip()


def _lote_id(valor) -> str:
    """Optional `lote_id`: alphanumerics, hyphen and underscore, up to 64 characters."""
    if not isinstance(valor, str):
        return ""
    return _LOTE_ID_RE.sub("", valor.strip())[:LOTE_ID_MAX]


def _lote_nombre(valor) -> str:
    """Optional `lote_nombre`: control characters removed, spaces collapsed, up to 80 characters."""
    return _nombre_foto(valor)


# ── Idempotency of POST /medicion with imagen_key ──
# The client retries after a 502/503/504 (the analysis may have finished). A marker item
# {id_punto: "IDEM#<imagen_key>", sk: "IDEM"} (no tipo_registro: it stays out of GSIs and lists)
# holds the state: "procesando" while running (a retry gets 409) and "listo" with a reference to
# the created measurement (a retry gets the same response, no duplicate).
SK_IDEMPOTENCIA = "IDEM"
IDEM_PROCESANDO_MAX_S = 120  # an older claim is considered abandoned


def _pk_idempotencia(imagen_key: str) -> str:
    return f"IDEM#{imagen_key}"


def _marcador_idempotencia(imagen_key: str) -> dict | None:
    try:
        return tabla_mediciones.get_item(Key={"id_punto": _pk_idempotencia(imagen_key), "sk": SK_IDEMPOTENCIA}).get("Item")
    except Exception as exc:
        logger.warning("No se pudo leer el marcador de idempotencia %s: %s", imagen_key, exc)
        return None


def _respuesta_previa(marcador: dict, bloque_id: str, bloque: dict) -> dict | None:
    """Body of the original response if the marker is "listo", same block and the measurement still exists; else None."""
    if marcador.get("estado") != "listo" or marcador.get("bloque_id") != bloque_id:
        return None
    try:
        existe = tabla_mediciones.get_item(Key={"id_punto": bloque_id, "sk": marcador["sk_medicion"]}).get("Item")
        if not existe:
            return None
        cuerpo = json.loads(s3.get_object(Bucket=BUCKET_NAME, Key=marcador["s3_key_resultado"])["Body"].read())
    except Exception as exc:
        logger.warning("No se pudo reconstruir la respuesta previa de %s: %s", marcador.get("id_medicion"), exc)
        return None
    cuerpo["bloque_info"] = {
        "id_bloque": bloque_id, "nombre": bloque.get("nombre", ""), "ciudad": bloque.get("ciudad", ""),
        "coordenadas": bloque.get("coordenadas", {}),
    }
    return cuerpo


MENSAJE_YA_PROCESADA = ("Esta foto ya se procesó antes y no se puede analizar de nuevo. "
                        "Revisa la galería: si no aparece, vuelve a subirla")


def _medicion_previa_existe(marcador: dict, bloque_id: str) -> bool:
    """True if the measurement that closed a "listo" marker is still in its block. A read error propagates (500): better to fail than reprocess and duplicate."""
    if marcador.get("bloque_id") != bloque_id or not marcador.get("sk_medicion"):
        return False
    return bool(tabla_mediciones.get_item(Key={"id_punto": bloque_id, "sk": marcador["sk_medicion"]}).get("Item"))


def _subida_existe(imagen_key: str) -> bool:
    try:
        s3.head_object(Bucket=BUCKET_NAME, Key=imagen_key)
        return True
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


def _reclamar_idempotencia(imagen_key: str, retomar_listo: bool = False) -> bool:
    """Mark the key as "procesando". False if another request holds it (or it finished); an abandoned
    claim (older than IDEM_PROCESANDO_MAX_S) is taken over. With `retomar_listo` a "listo" marker whose
    measurement no longer exists is also taken over (still atomic: only one retry wins).
    """
    ahora = int(time.time())
    condicion = Attr("sk").not_exists() | (Attr("estado").eq("procesando") & Attr("inicio").lt(ahora - IDEM_PROCESANDO_MAX_S))
    if retomar_listo:
        condicion = condicion | Attr("estado").eq("listo")
    try:
        tabla_mediciones.put_item(
            Item={"id_punto": _pk_idempotencia(imagen_key), "sk": SK_IDEMPOTENCIA, "estado": "procesando", "inicio": ahora},
            ConditionExpression=condicion,
        )
        return True
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return False
        raise


def _liberar_idempotencia(imagen_key: str) -> None:
    """Drop the claim after a failure so a retry can process."""
    try:
        tabla_mediciones.delete_item(Key={"id_punto": _pk_idempotencia(imagen_key), "sk": SK_IDEMPOTENCIA})
    except Exception as exc:
        logger.warning("No se pudo liberar el marcador de idempotencia %s: %s", imagen_key, exc)


def _ahora_utc() -> datetime:
    """Current UTC time (single seam so tests can freeze the clock)."""
    return datetime.now(timezone.utc)


# Colombia has no daylight saving time: the local day is always UTC-5. Same rule as `_dia_local`
# in api_mediciones (no shared module, so the helper is copied; keep both in sync).
TZ_COLOMBIA = timezone(timedelta(hours=-5))


def _dia_colombia(ahora: datetime) -> date:
    """Calendar day in Colombia (UTC-5) of an aware instant."""
    return ahora.astimezone(TZ_COLOMBIA).date()


def _timestamp_fecha_pasada(fecha: date, ahora: datetime) -> str:
    """Timestamp for a user-chosen measurement date: 12:00:00 UTC of that day
    plus an offset taken from the current time of day (microsecond precision).
    The offset is below 12 h, so the result always stays on the same UTC date,
    and two uploads for the same point and day get different sort keys."""
    segundos = (ahora.hour * 3600 + ahora.minute * 60 + ahora.second) % 43200
    base = datetime(fecha.year, fecha.month, fecha.day, 12, 0, 0, tzinfo=timezone.utc)
    sintetico = base + timedelta(seconds=segundos, microseconds=ahora.microsecond)
    if fecha == ahora.astimezone(timezone.utc).date():
        # Today before 12:00 UTC the synthesized time would be in the future.
        sintetico = min(sintetico, ahora.astimezone(timezone.utc))
    return sintetico.isoformat(timespec="microseconds")


def _siguiente_timestamp(ts: str) -> str:
    """Bump a timestamp by one microsecond (used after a sort-key collision)."""
    return (datetime.fromisoformat(ts) + timedelta(microseconds=1)).isoformat(timespec="microseconds")


def _procesar_solicitud(event: dict, tiempos: dict) -> dict:
    t_inicio = time.perf_counter()
    clave_reclamada = None  # imagen_key whose idempotency claim must be released on failure
    conservar_subida = False  # marker could not be closed: keep the temp object for a retry
    retomar_listo = False  # 'listo' marker without a rebuildable response and no measurement: reprocess
    try:
        creador = _usuario_actual(event)
        # Upload: only super_admin/admin/tecnico; cliente and users without a record cannot.
        rechazo = _rechazo_subida(creador)
        if rechazo:
            return rechazo
        es_super_admin = creador.get("rol") == "super_admin"
        empresa_id_creador = creador.get("empresa_id")

        body = json.loads(event.get("body", "{}"))

        imagen_b64       = body.get("imagen_base64")
        imagen_key       = body.get("imagen_key")
        fuente           = body.get("fuente", "movil")
        bloque_id_body   = body.get("bloque_id")
        inferencia_local = body.get("inferencia_local", None)
        latitud_real     = body.get("latitud_real")
        longitud_real    = body.get("longitud_real")
        notas            = body.get("notas", "")
        nombre           = _nombre_foto(body.get("nombre"))  # optional
        lote_id          = _lote_id(body.get("lote_id"))  # optional
        # A batch name without a valid batch id would be an orphan attribute: drop it.
        lote_nombre      = _lote_nombre(body.get("lote_nombre")) if lote_id else ""  # optional
        timestamp_custom = body.get("timestamp_medicion")  # YYYY-MM-DD, optional
        tiempo_subida_s  = _tiempo_subida(body.get("tiempo_subida_s"))  # optional

        if not imagen_b64 and imagen_key is None:
            return _respuesta(400, {"error": "Falta la imagen. Selecciona una foto e inténtalo de nuevo"})
        if not bloque_id_body:
            return _respuesta(400, {"error": "Selecciona el punto donde se guardará la medición"})

        if timestamp_custom is not None and timestamp_custom != "":
            if not isinstance(timestamp_custom, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", timestamp_custom):
                return _respuesta(400, {"error": "La fecha de la medición no es válida. Elige una fecha del calendario"})
            try:
                fecha_parsed = date.fromisoformat(timestamp_custom)
            except (ValueError, TypeError):
                return _respuesta(400, {"error": "La fecha de la medición no es válida. Elige una fecha del calendario"})
            # "Future" means after today in Colombia (UTC-5), the same day the
            # app and the daily summaries use; the UTC date can be a day ahead
            # during the evening there.
            ahora = _ahora_utc()
            if fecha_parsed > _dia_colombia(ahora):
                return _respuesta(400, {"error": "La fecha de la medición no puede ser futura. Elige la fecha de hoy o una anterior"})
            ts = _timestamp_fecha_pasada(fecha_parsed, ahora)
        else:
            ts = _ahora_utc().isoformat(timespec="microseconds")

        tomado_por_id = _claims(event).get("sub", "")
        # Snapshot of the name at measurement time: stays readable in history after the account is deleted
        # (unlike tomado_por_id/usuario_id, which stop resolving).
        tomado_por_nombre = creador.get("nombre", "") if creador else ""

        try:
            bloque = _validar_bloque(bloque_id_body, empresa_id_creador, es_super_admin)
        except LookupError as e:
            return _respuesta(404, {"error": str(e)})
        except ValueError as e:
            return _respuesta(400, {"error": str(e)})

        coords = bloque.get("coordenadas", {})
        # Check for None, not truthiness: lat=0.0 (equator) is valid and `if coords.get("lat")` would silently skip the weather.
        fecha_clima = timestamp_custom if timestamp_custom else None
        clima = _obtener_clima(coords.get("lat"), coords.get("lng"), fecha_clima) if coords.get("lat") is not None else None

        usa_clave = not imagen_b64 and isinstance(imagen_key, str)
        if usa_clave and tomado_por_id and imagen_key.startswith(_prefijo_usuario(tomado_por_id)):
            # Retry of a request that already finished (or is still running).
            marcador = _marcador_idempotencia(imagen_key)
            if marcador:
                previa = _respuesta_previa(marcador, bloque_id_body, bloque)
                if previa is not None:
                    return _respuesta(200, previa)
                if marcador.get("estado") == "procesando" and int(marcador.get("inicio", 0)) > time.time() - IDEM_PROCESANDO_MAX_S:
                    return _respuesta(409, {"error": "La foto todavía se está analizando. Espera un momento e inténtalo de nuevo"})
                if marcador.get("estado") == "listo":
                    # The response cannot be rebuilt: never a permanent 409. Reprocess only if the measurement no longer
                    # exists AND the temp object is still there; otherwise report the photo was already processed.
                    if _medicion_previa_existe(marcador, bloque_id_body) or not _subida_existe(imagen_key):
                        return _respuesta(410, {"error": MENSAJE_YA_PROCESADA})
                    retomar_listo = True
        else:
            usa_clave = False

        if imagen_b64:
            datos_imagen = base64.b64decode(imagen_b64)
        else:
            try:
                datos_imagen = _leer_subida(imagen_key, tomado_por_id)
            except ValueError as e:
                return _respuesta(400, {"error": str(e)})
        try:
            imagen = _abrir_imagen(datos_imagen)
        except Image.DecompressionBombError:
            return _respuesta(400, {"error": "La foto es demasiado grande para analizarla. Usa una imagen de menor resolución"})
        del datos_imagen

        if usa_clave:
            if not _reclamar_idempotencia(imagen_key, retomar_listo):
                return _respuesta(409, {"error": "La foto todavía se está analizando. Espera un momento e inténtalo de nuevo"})
            clave_reclamada = imagen_key

        resultado_ml = _inferir(imagen, tiempos)

        id_medicion       = f"MED-{uuid.uuid4()}"
        # S3 layout per company/block, mirroring the app hierarchy so a folder can be scoped per tenant.
        # empresa_id comes from the BLOCK, not the uploader (a super_admin may upload for another company).
        # Legacy `raw/` and `resultados/` keys are not migrated: each measurement stores its own keys in
        # DynamoDB (see api_mediciones/_agregar_url_imagen, which never derives one key from another).
        empresa_key = bloque.get("empresa_id") or "sin-empresa"
        prefijo_s3        = f"empresas/{empresa_key}/{bloque_id_body}"
        s3_key_imagen     = f"{prefijo_s3}/{id_medicion}.jpg"
        s3_key_thumbnail  = f"{prefijo_s3}/{id_medicion}_thumb.jpg"
        s3_key_resultado  = f"{prefijo_s3}/{id_medicion}.json"

        buffer = io.BytesIO()
        imagen.save(buffer, format="JPEG", quality=85)

        # Thumbnail for the gallery cards (170px-high grids). Without it each card downloaded the full
        # original (2-4 MB). `thumbnail()` in place keeps the aspect ratio.
        imagen_thumb = imagen.copy()
        imagen_thumb.thumbnail((400, 400), Image.LANCZOS)
        buffer_thumb = io.BytesIO()
        imagen_thumb.save(buffer_thumb, format="JPEG", quality=80)

        # If the final DynamoDB put_item fails after writing to S3, the images/results would be left in
        # the bucket with no record (no lifecycle rule cleans them). Track what was written to undo it
        # if a later step of the same attempt fails.
        s3_imagen_escrita    = False
        s3_thumb_escrito     = False
        s3_resultado_escrito = False
        try:
            s3.put_object(
                Bucket=BUCKET_NAME,
                Key=s3_key_imagen,
                Body=buffer.getvalue(),
                ContentType="image/jpeg",
            )
            s3_imagen_escrita = True

            s3.put_object(
                Bucket=BUCKET_NAME,
                Key=s3_key_thumbnail,
                Body=buffer_thumb.getvalue(),
                ContentType="image/jpeg",
            )
            s3_thumb_escrito = True

            # Server time from request arrival until just before saving (the client adds its upload time separately).
            tiempo_procesamiento_ms = round((time.perf_counter() - t_inicio) * 1000)

            resultado_completo = {
                "id_medicion":    id_medicion,
                "id_punto":       bloque_id_body,
                "timestamp":      ts,
                "fuente":         fuente,
                **resultado_ml,
                "latitud_real":   latitud_real,
                "longitud_real":  longitud_real,
                "notas":          notas,
                "inferencia_local": inferencia_local,
                "s3_key_imagen":     s3_key_imagen,
                "s3_key_thumbnail":  s3_key_thumbnail,
                "s3_key_resultado":  s3_key_resultado,
                "clima":            clima,
                "tiempo_procesamiento_ms": tiempo_procesamiento_ms,
            }
            if tiempo_subida_s is not None:
                resultado_completo["tiempo_subida_s"] = tiempo_subida_s
            if nombre:
                resultado_completo["nombre"] = nombre
            if lote_id:
                resultado_completo["lote_id"] = lote_id
            if lote_nombre:
                resultado_completo["lote_nombre"] = lote_nombre

            s3.put_object(
                Bucket=BUCKET_NAME,
                Key=s3_key_resultado,
                Body=json.dumps(resultado_completo, ensure_ascii=False, cls=DecimalEncoder),
                ContentType="application/json",
            )
            s3_resultado_escrito = True

            # `id_punto` is the legacy attribute name of this table (schema unchanged); it holds the validated `id_bloque` (`BLQ-...`).
            item_db = {
                "id_punto":         bloque_id_body,
                "sk":               f"MED#{ts}",
                "timestamp":        ts,
                "tipo_registro":    "medicion",
                "id_medicion":      id_medicion,
                "nivel_corrosion":  resultado_ml["nivel_corrosion"],
                "area_corroida_pct": str(resultado_ml["area_corroida_pct"]),
                "confianza_promedio": str(resultado_ml["confianza_promedio"]),
                "s3_key_imagen":    s3_key_imagen,
                "s3_key_thumbnail": s3_key_thumbnail,
                "s3_key_resultado": s3_key_resultado,
                "fuente":           fuente,
                "notas":            notas,
                "inferencia_local": floats_to_decimal(inferencia_local or {}),
                "detecciones":      floats_to_decimal(resultado_ml["detecciones"]),
                "mascaras":         floats_to_decimal(resultado_ml["mascaras"]),
                "modelo":           resultado_ml["modelo"],
                "tiempo_procesamiento_ms": tiempo_procesamiento_ms,
            }
            for campo in ("area_base", "area_corroida_pct_foto", "placa_pct_foto", "contorno_placa", "modelo_placa"):
                if campo in resultado_ml:  # only with the plate separator enabled
                    item_db[campo] = floats_to_decimal(resultado_ml[campo])
            if tiempo_subida_s is not None:
                item_db["tiempo_subida_s"] = Decimal(str(tiempo_subida_s))
            if nombre:
                item_db["nombre"] = nombre
            if lote_id:
                item_db["lote_id"] = lote_id
            if lote_nombre:
                item_db["lote_nombre"] = lote_nombre
            if tomado_por_id:
                # Author identity + GSI attribute (usuario_id/timestamp). DynamoDB rejects empty strings as GSI keys,
                # so "usuario_id" is only added for a real user.
                item_db["tomado_por_id"] = tomado_por_id
                item_db["usuario_id"] = tomado_por_id
                if tomado_por_nombre:
                    item_db["creado_por_nombre"] = tomado_por_nombre
            if latitud_real is not None:
                item_db["latitud_real"] = Decimal(str(latitud_real))
            if longitud_real is not None:
                item_db["longitud_real"] = Decimal(str(longitud_real))
            if clima:
                item_db["clima"] = floats_to_decimal(clima)
            # empresa_id of the measurement: the block's, not the uploader's (a super_admin may upload for another
            # company). Denormalized so api_mediciones/api_alertas can filter without a block lookup.
            if bloque.get("empresa_id"):
                item_db["empresa_id"] = bloque.get("empresa_id")
            # bloque_id + bloque_nombre denormalized in the measurement. `bloque_nombre` is frozen: if the block is
            # renamed later, history keeps the name it had.
            item_db["bloque_id"] = bloque_id_body
            # Idempotency row key (IDEM#<imagen_key>): lets api_mediciones delete it with the measurement (no orphans).
            if clave_reclamada:
                item_db["idem_key"] = clave_reclamada
            if bloque.get("nombre"):
                item_db["bloque_nombre"] = bloque["nombre"]

            # Conditional write: never overwrite a measurement with the same sort key. On collision bump the
            # timestamp by 1 us and retry a few times.
            ts_original = ts
            for intento in range(MAX_INTENTOS_SK):
                item_db["sk"] = f"MED#{ts}"
                item_db["timestamp"] = ts
                try:
                    tabla_mediciones.put_item(
                        Item=item_db,
                        ConditionExpression="attribute_not_exists(sk)",
                    )
                    break
                except ClientError as e:
                    if e.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                        raise
                    if intento == MAX_INTENTOS_SK - 1:
                        raise RuntimeError("No se pudo asignar una marca de tiempo única a la medición") from e
                    ts = _siguiente_timestamp(ts)
            if ts != ts_original:
                # Keep the S3 result document consistent with the stored item.
                resultado_completo["timestamp"] = ts
                try:
                    s3.put_object(
                        Bucket=BUCKET_NAME,
                        Key=s3_key_resultado,
                        Body=json.dumps(resultado_completo, ensure_ascii=False, cls=DecimalEncoder),
                        ContentType="application/json",
                    )
                except Exception as e:
                    logger.warning("No se pudo actualizar el timestamp en %s: %s", s3_key_resultado, e)
        except Exception as e:
            if s3_imagen_escrita:
                try:
                    s3.delete_object(Bucket=BUCKET_NAME, Key=s3_key_imagen)
                except Exception as rb:
                    logger.error("Rollback S3 (imagen) falló para %s: %s", s3_key_imagen, rb)
            if s3_thumb_escrito:
                try:
                    s3.delete_object(Bucket=BUCKET_NAME, Key=s3_key_thumbnail)
                except Exception as rb:
                    logger.error("Rollback S3 (thumbnail) falló para %s: %s", s3_key_thumbnail, rb)
            if s3_resultado_escrito:
                try:
                    s3.delete_object(Bucket=BUCKET_NAME, Key=s3_key_resultado)
                except Exception as rb:
                    logger.error("Rollback S3 (resultado) falló para %s: %s", s3_key_resultado, rb)
            raise

        if clave_reclamada:
            try:
                tabla_mediciones.put_item(Item={
                    "id_punto": _pk_idempotencia(clave_reclamada), "sk": SK_IDEMPOTENCIA, "estado": "listo",
                    "bloque_id": bloque_id_body, "sk_medicion": f"MED#{ts}", "id_medicion": id_medicion,
                    "s3_key_resultado": s3_key_resultado,
                })
                clave_reclamada = None
            except Exception as exc:
                logger.warning("No se pudo cerrar el marcador de idempotencia %s: %s", clave_reclamada, exc)
                # Without a "listo" marker a retry cannot recover this response: release the claim (free to
                # reprocess) and keep the temp object; a "procesando" marker must not stay blocking.
                _liberar_idempotencia(clave_reclamada)
                clave_reclamada = None
                conservar_subida = True

        if not imagen_b64 and not conservar_subida:
            # The final copy is already under empresas/...: the temp object is no longer needed.
            _borrar_subida(imagen_key)

        logger.info(
            "Medición %s registrada: bloque=%s, nivel=%d, área=%.1f%%, detecciones=%d",
            id_medicion, bloque_id_body,
            resultado_ml["nivel_corrosion"],
            resultado_ml["area_corroida_pct"],
            len(resultado_ml["detecciones"]),
        )

        return _respuesta(200, {
            **resultado_completo,
            "bloque_info": {
                "id_bloque":   bloque_id_body,
                "nombre":      bloque.get("nombre", ""),
                "ciudad":      bloque.get("ciudad", ""),
                "coordenadas": bloque.get("coordenadas", {}),
            },
        })

    except Exception as e:
        logger.exception("Error en inferencia: %s", e)
        if clave_reclamada:
            _liberar_idempotencia(clave_reclamada)
        return _respuesta(500, {"error": "Ocurrió un error inesperado. Inténtalo de nuevo; si persiste, contacta a un administrador"})
