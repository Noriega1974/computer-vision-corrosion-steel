"""U-Net path of the inference Lambda (MODEL_TYPE=unet).

Output contract: the SAME one the web and mobile apps consume (`detecciones`, `mascaras`,
`area_corroida_pct`, `confianza_promedio`). The U-Net is SEMANTIC segmentation (no instances, boxes
or per-detection confidence), so they are emulated (see docs/runbook_unet.md):

* one pseudo-detection per connected component of the mask (>= MIN_AREA_PX pixels; the
  UNET_MAX_COMPONENTS largest);
* `detecciones[i]` = bounding box of the component (x, y = center; w, h), `confianza` = mean
  sigmoid probability over its pixels, `clase` = "corrosion";
* `mascaras[i]` = simplified external contour, normalized [0, 1] to the PHOTO (not the 1024 canvas);
* `area_corroida_pct` = pixels of the full mask (threshold 0.5) over the rescaled photo area (no
  canvas padding), counting small blobs that are not drawn. With a plate mask the base becomes
  the plate: see `postprocesar`;
* `confianza_promedio` = mean `confianza` of the pseudo-detections.

Preprocessing matches 4_corrida3/scripts/method_unet.py and the training script train_sem.py:
long side to 1024 with PIL BOX, 1024x1024 canvas with the photo top-left and PAD_RGB padding,
ImageNet normalization. The plate is not cropped (no ROI): production receives the photo as is.

model_store.py downloads the model (MODEL_BUCKET / MODEL_KEY); the session is reused while the
container lives.
"""
from __future__ import annotations

import logging
import os
import time

import numpy as np
from PIL import Image

import mask_polygons as mp
import placa_model

logger = logging.getLogger()

SIZE = 1024  # training canvas (train_sem.py)
PAD_RGB = (124, 116, 104)  # canvas padding (train_sem.py)
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(1, 1, 3)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(1, 1, 3)


def configuracion() -> dict:
    """Parameters from environment variables (read on every call so tests can change them)."""
    e = os.environ
    return {
        "umbral": float(e.get("UNET_THRESHOLD", "0.5")),
        "min_area_px": int(e.get("UNET_MIN_AREA_PX", "25")),
        "max_componentes": int(e.get("UNET_MAX_COMPONENTS", "100")),
        # Vertex cap for the WHOLE response. Each point costs ~30 bytes in DynamoDB (400 KB item limit) and
        # the measurements list returns the full `mascaras` to the client (6 MB limit).
        "max_puntos": int(e.get("UNET_MAX_POINTS", "2000")),
        "eps_px": float(e.get("UNET_SIMPLIFY_EPS_PX", "1.0")),
    }


# ── Pre / post processing ──

def preparar_entrada(imagen: Image.Image) -> tuple[np.ndarray, int, int]:
    """PIL RGB image -> (1,3,SIZE,SIZE) float32 tensor + (w, h) of the photo rescaled inside the canvas. Same as method_unet.unet_mask."""
    W, H = imagen.size
    s = SIZE / max(W, H)
    w, h = max(1, round(W * s)), max(1, round(H * s))
    foto = np.asarray(imagen.convert("RGB").resize((w, h), Image.BOX))
    lienzo = np.empty((SIZE, SIZE, 3), np.uint8)
    lienzo[:] = PAD_RGB
    lienzo[:h, :w] = foto
    x = lienzo.astype(np.float32) / 255.0
    x = (x - MEAN) / STD
    return np.ascontiguousarray(x.transpose(2, 0, 1)[None]), w, h


def sigmoide(logits: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(logits, -30.0, 30.0)))


def _poligono_caja(x0: int, y0: int, x1: int, y1: int, w: int, h: int) -> list[dict]:
    return [
        {"x": round(x0 / w, 4), "y": round(y0 / h, 4)},
        {"x": round(x1 / w, 4), "y": round(y0 / h, 4)},
        {"x": round(x1 / w, 4), "y": round(y1 / h, 4)},
        {"x": round(x0 / w, 4), "y": round(y1 / h, 4)},
    ]


def postprocesar(prob: np.ndarray, w: int, h: int, cfg: dict | None = None,
                 placa: np.ndarray | None = None) -> dict:
    """Probability map (SIZE,SIZE) -> dict with the API contract. `w`, `h`: photo size inside the canvas
    (padding ignored).

    `placa` (optional): bool plate mask (separator, any resolution). With it `area_corroida_pct` =
    corrosion INSIDE the plate / plate pixels, and `area_corroida_pct_foto` carries the usual % over
    the photo. The intersection runs at the U-Net mask resolution (the plate is resampled to (w, h)
    by nearest neighbor): that is where the U-Net decides each pixel, and the plate edges (from a 512
    canvas) gain no precision at photo megapixels. Without `placa` the result is the usual one.
    """
    cfg = cfg or configuracion()
    region = np.ascontiguousarray(prob[:h, :w])
    mascara = region > cfg["umbral"]
    area_pct = float(mascara.sum()) / (w * h) * 100.0
    area_pct_foto = area_pct
    if placa is not None:
        placa_r = placa_model.remuestrear(placa, w, h)
        px_placa = int(placa_r.sum())
        if px_placa == 0:
            raise ValueError("The plate mask is empty")
        area_pct = float((mascara & placa_r).sum()) / px_placa * 100.0

    comps = [c for c in mp.analizar_componentes(mascara, region) if c["area"] >= cfg["min_area_px"]]
    comps = comps[: cfg["max_componentes"]]

    detecciones: list[dict] = []
    mascaras: list[dict] = []
    if comps:
        plano, ancho_p = mp.preparar_plano(mascara)
        contornos = [mp.contorno_externo(plano, ancho_p, c["inicio"]) for c in comps]
        eps = cfg["eps_px"]
        simplificados = contornos
        for _ in range(12):
            simplificados = [mp.simplificar_cerrado(c, eps) for c in contornos]
            if sum(len(s) for s in simplificados) <= cfg["max_puntos"]:
                break
            eps *= 1.5

        for c, poli in zip(comps, simplificados):
            cx = (c["x0"] + c["x1"]) / 2 / w
            cy = (c["y0"] + c["y1"]) / 2 / h
            detecciones.append({
                "x": round(cx, 5),
                "y": round(cy, 5),
                "w": round((c["x1"] - c["x0"]) / w, 5),
                "h": round((c["y1"] - c["y0"]) / h, 5),
                "confianza": round(c["prob_media"], 4),
                "clase": "corrosion",
            })
            if len(poli) >= 3:
                # +0.5: pixel i covers [i, i+1), so its center is i + 0.5.
                puntos = [
                    {"x": round(min(1.0, (float(px) + 0.5) / w), 4),
                     "y": round(min(1.0, (float(py) + 0.5) / h), 4)}
                    for px, py in poli
                ]
            else:
                puntos = _poligono_caja(c["x0"], c["y0"], c["x1"], c["y1"], w, h)
            mascaras.append({"puntos": puntos})

    conf_prom = float(np.mean([d["confianza"] for d in detecciones])) if detecciones else 0.0
    resultado = {
        "area_corroida_pct": round(area_pct, 2),
        "confianza_promedio": round(conf_prom, 4),
        "detecciones": detecciones,
        "mascaras": mascaras,
    }
    if placa is not None:
        resultado["area_corroida_pct_foto"] = round(area_pct_foto, 2)
    return resultado


def inferir(imagen: Image.Image, sesion, placa: np.ndarray | None = None) -> tuple[dict, int]:
    """Photo -> (contract dict without `nivel_corrosion`, onnx_ms). The handler computes the level with the same function as YOLO. `placa`: see `postprocesar`."""
    x, w, h = preparar_entrada(imagen)
    t0 = time.perf_counter()
    logits = sesion.run(None, {sesion.get_inputs()[0].name: x})[0]
    onnx_ms = round((time.perf_counter() - t0) * 1000)
    prob = sigmoide(logits[0, 0].astype(np.float32, copy=False))
    return postprocesar(prob, w, h, placa=placa), onnx_ms
