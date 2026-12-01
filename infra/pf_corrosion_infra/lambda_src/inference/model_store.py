"""Model file access shared by the YOLO and U-Net inference paths.

Models live in the models S3 bucket (never in the Lambda package) and are selected by environment:
MODEL_TYPE ("yolo" | "unet"), MODEL_BUCKET, MODEL_KEY (e.g. unet/unet_final_1024.onnx), optional
MODEL_SHA256 (verified after download) and MODEL_ORT_THREADS (onnxruntime threads, local timing only).

The optional plate separator (placa_model.py) has its own session cache, lives in the same bucket and
is ENABLED only when PLATE_MODEL_KEY (+ optional PLATE_MODEL_SHA256) or PLATE_MODEL_LOCAL_PATH is set.

The file is downloaded to /tmp once per cold start and the onnxruntime session is cached for the
life of the container. The download goes to a `.part` file renamed when complete and verified, so a
container that dies mid-download never leaves a truncated model. MODEL_LOCAL_PATH skips S3 (local development).
"""
from __future__ import annotations

import hashlib
import logging
import os
import time
from pathlib import Path

logger = logging.getLogger()

MODEL_TYPES = ("yolo", "unet")

_PRINCIPAL = "MODEL"
_PLACA = "PLATE_MODEL"

# One cached session per model: {variable prefix: (session, path)}.
_sesiones: dict[str, tuple[object, str]] = {}

# Negative cache for the plate separator ONLY: {prefix: (failure_time, message)}. A misconfigured
# separator (missing key, wrong sha256, corrupt onnx, wrong size) would make every warm request retry
# the download before falling back to the whole photo. The main model does not use it: it keeps raising.
PLATE_FAILURE_TTL_S = 300.0
_fallos: dict[str, tuple[float, str]] = {}


def _ahora() -> float:
    return time.monotonic()


def tipo_modelo() -> str:
    tipo = os.environ.get("MODEL_TYPE", "unet").strip().lower()
    if tipo not in MODEL_TYPES:
        raise ValueError(f"Invalid MODEL_TYPE: {tipo!r} (valid: {', '.join(MODEL_TYPES)})")
    return tipo


def etiqueta_modelo(tipo: str) -> str:
    """Short identifier stored in every measurement (`unet:<file>`), so each
    measurement records which model produced it."""
    origen = os.environ.get("MODEL_LOCAL_PATH") or os.environ.get("MODEL_KEY") or "unknown"
    return f"{tipo}:{Path(origen).name}"


def _ruta(prefijo: str, s3_client=None) -> tuple[Path, int]:
    """Local path of the ONNX file whose settings live in `<prefijo>_KEY`,
    `<prefijo>_SHA256` and `<prefijo>_LOCAL_PATH`, downloading it if needed.
    Returns (path, download_ms); download_ms is 0 when the file was cached."""
    local = os.environ.get(f"{prefijo}_LOCAL_PATH")
    if local:
        return Path(local), 0

    bucket = os.environ.get("MODEL_BUCKET")
    key = os.environ.get(f"{prefijo}_KEY")
    if not bucket or not key:
        raise RuntimeError(f"MODEL_BUCKET and {prefijo}_KEY are required (or {prefijo}_LOCAL_PATH in development)")
    if s3_client is None:
        raise RuntimeError("An S3 client is required to download the model")

    destino = Path(os.environ.get("MODEL_CACHE_DIR", "/tmp/model")) / Path(key).name
    if destino.exists() and destino.stat().st_size > 0:
        return destino, 0

    destino.parent.mkdir(parents=True, exist_ok=True)
    parcial = destino.with_name(destino.name + ".part")
    logger.info("Downloading model s3://%s/%s -> %s", bucket, key, destino)
    t0 = time.perf_counter()
    s3_client.download_file(bucket, key, str(parcial))

    esperado = os.environ.get(f"{prefijo}_SHA256", "").strip().lower()
    if esperado:
        h = hashlib.sha256()
        with open(parcial, "rb") as f:
            for bloque in iter(lambda: f.read(1 << 20), b""):
                h.update(bloque)
        if h.hexdigest() != esperado:
            parcial.unlink(missing_ok=True)
            raise RuntimeError(f"The downloaded model does not match {prefijo}_SHA256")
    os.replace(parcial, destino)
    return destino, round((time.perf_counter() - t0) * 1000)


def ruta_modelo(s3_client=None) -> tuple[Path, int]:
    """Local path of the main model (see `_ruta`)."""
    return _ruta(_PRINCIPAL, s3_client)


def _sesion_cacheada(prefijo: str, s3_client, size: int):
    ruta, descarga_ms = _ruta(prefijo, s3_client)
    carga_ms = 0
    en_cache = _sesiones.get(prefijo)
    if en_cache is None or en_cache[1] != str(ruta):
        import onnxruntime as ort  # lazy: keeps the module importable without onnxruntime

        t0 = time.perf_counter()
        opciones = ort.SessionOptions()
        hilos = os.environ.get("MODEL_ORT_THREADS")
        if hilos:
            opciones.intra_op_num_threads = int(hilos)
        sesion = ort.InferenceSession(str(ruta), opciones, providers=["CPUExecutionProvider"])
        forma = sesion.get_inputs()[0].shape
        if list(forma[2:]) != [size, size]:
            raise RuntimeError(f"The ONNX model expects input {forma}, expected 1x3x{size}x{size}")
        _sesiones[prefijo] = en_cache = (sesion, str(ruta))
        carga_ms = round((time.perf_counter() - t0) * 1000)
    return en_cache[0], {"descarga_ms": descarga_ms, "carga_ms": carga_ms}


def obtener_sesion(s3_client=None, size: int = 1024):
    """onnxruntime (CPU) session cached per container.

    Returns (session, timings) with timings = {"descarga_ms", "carga_ms"};
    both are 0 on warm invocations. `size` is the square input side the
    model must have (validated once, at load time).
    """
    return _sesion_cacheada(_PRINCIPAL, s3_client, size)


def placa_habilitada() -> bool:
    """True when the plate separator is configured (PLATE_MODEL_KEY or
    PLATE_MODEL_LOCAL_PATH). Otherwise the separator is never touched."""
    return bool(os.environ.get("PLATE_MODEL_KEY", "").strip() or os.environ.get("PLATE_MODEL_LOCAL_PATH", "").strip())


def etiqueta_placa() -> str:
    """`placa:<file>` stored with every measurement that used the separator."""
    origen = os.environ.get("PLATE_MODEL_LOCAL_PATH") or os.environ.get("PLATE_MODEL_KEY") or "unknown"
    return f"placa:{Path(origen).name}"


def obtener_sesion_placa(s3_client=None, size: int = 512):
    """Session of the plate separator, cached independently of the main
    model. Same return shape as `obtener_sesion`."""
    previo = _fallos.get(_PLACA)
    if previo is not None:
        if _ahora() - previo[0] < PLATE_FAILURE_TTL_S:
            raise RuntimeError(f"Plate separator unavailable (recent failure, retrying later): {previo[1]}")
        del _fallos[_PLACA]
    try:
        return _sesion_cacheada(_PLACA, s3_client, size)
    except Exception as exc:
        _fallos[_PLACA] = (_ahora(), f"{type(exc).__name__}: {exc}")
        raise


def reiniciar_cache() -> None:
    """Drops the cached sessions (tests and local scripts)."""
    _sesiones.clear()
    _fallos.clear()
