"""Plate separator (optional secondary model) of the inference Lambda.

Segments the metal surface (the plate) so the corrosion % is computed over the plate and not the whole
photo (background such as floor, wall or sky diluted it). smp U-Net with a MobileNetV2 encoder, input
`images` 1x3x512x512, output `logits` 1x1x512x512 (logit > 0 = plate).

Preprocessing matches the validated evaluation script: long side to 512 with PIL BILINEAR, 512x512
canvas with the photo top-left and BLACK padding (training pads with black BEFORE normalizing), ImageNet
normalization. Postprocessing: logits > 0 inside the photo region, largest connected component only.
numpy and Pillow only (the layer has no OpenCV or scipy); imports no onnxruntime, so it can be tested
in isolation. model_store.py downloads the model (PLATE_MODEL_KEY / PLATE_MODEL_LOCAL_PATH).
"""
from __future__ import annotations

import time

import numpy as np
from PIL import Image

import mask_polygons as mp

SIZE = 512  # separator training canvas
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(1, 1, 3)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(1, 1, 3)

# Below this % of the photo the plate mask is considered invalid (failed separator) and the handler
# falls back to the % over the whole photo.
MIN_PLACA_PCT_FOTO = 3.0
# Plate outline: RDP tolerance in pixels of the 512 canvas and vertex cap (~30 bytes each in
# DynamoDB; a plate needs very few).
EPS_PX = 1.5
MAX_PUNTOS = 200


def preparar_entrada(imagen: Image.Image) -> tuple[np.ndarray, int, int]:
    """PIL RGB image -> (1,3,512,512) float32 tensor + (w, h) of the photo rescaled inside the canvas."""
    W, H = imagen.size
    s = SIZE / max(W, H)
    w, h = max(1, round(W * s)), max(1, round(H * s))
    foto = np.asarray(imagen.convert("RGB").resize((w, h), Image.BILINEAR))
    lienzo = np.zeros((SIZE, SIZE, 3), np.uint8)  # black padding
    lienzo[:h, :w] = foto
    x = (lienzo.astype(np.float32) / 255.0 - MEAN) / STD
    return np.ascontiguousarray(x.transpose(2, 0, 1)[None]), w, h


def postprocesar(logits: np.ndarray, w: int, h: int) -> np.ndarray:
    """Logits (512,512) -> bool plate mask (h, w): only the largest connected component of `logits > 0` inside the photo."""
    return mp.componente_mayor(logits[:h, :w] > 0)


def contorno(mascara: np.ndarray) -> dict | None:
    """Simplified external contour of the mask (the single component of `postprocesar`) as {"puntos": [{x, y}]} normalized to the photo [0, 1]. None if the mask is empty or degenerate."""
    h, w = mascara.shape
    comps = mp.analizar_componentes(mascara, mascara.astype(np.float32))
    if not comps:
        return None
    plano, ancho_p = mp.preparar_plano(mascara)
    crudo = mp.contorno_externo(plano, ancho_p, comps[0]["inicio"])
    eps = EPS_PX
    for _ in range(12):
        poli = mp.simplificar_cerrado(crudo, eps)
        if len(poli) <= MAX_PUNTOS:
            break
        eps *= 1.5
    if len(poli) < 3:
        return None
    # +0.5: pixel i covers [i, i+1), so its center is i + 0.5.
    return {"puntos": [
        {"x": round(min(1.0, (float(px) + 0.5) / w), 4),
         "y": round(min(1.0, (float(py) + 0.5) / h), 4)}
        for px, py in poli
    ]}


def separar(imagen: Image.Image, sesion) -> tuple[np.ndarray, int]:
    """PIL photo -> (bool plate mask (h, w) at the 512 canvas resolution, onnx_ms)."""
    x, w, h = preparar_entrada(imagen)
    t0 = time.perf_counter()
    logits = sesion.run(None, {sesion.get_inputs()[0].name: x})[0]
    onnx_ms = round((time.perf_counter() - t0) * 1000)
    return postprocesar(logits[0, 0].astype(np.float32, copy=False), w, h), onnx_ms


def remuestrear(mascara: np.ndarray, ancho: int, alto: int) -> np.ndarray:
    """Bool mask resized to (width, height) by nearest neighbor."""
    if mascara.shape == (alto, ancho):
        return mascara
    img = Image.fromarray(mascara.astype(np.uint8) * 255)
    return np.asarray(img.resize((ancho, alto), Image.NEAREST)) > 0
