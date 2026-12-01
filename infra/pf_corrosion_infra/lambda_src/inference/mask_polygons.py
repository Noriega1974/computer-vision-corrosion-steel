"""Binary mask -> connected components -> polygons, with numpy only.

The Lambda layer only has numpy, Pillow and onnxruntime. OpenCV does not fit: opencv-python-headless
unzipped is ~136 MB and the layer already takes ~131 MB of Lambda's 250 MB limit. So this module
reimplements the minimum that method_unet.py does with cv2:

* 8-connected components (cv2.connectedComponents) via pixel runs + union-find: O(runs), not O(pixels);
* external contour of each component (cv2.findContours, RETR_EXTERNAL) via Moore boundary tracing;
* Ramer-Douglas-Peucker simplification (cv2.approxPolyDP).

Imports no boto3, PIL or onnxruntime, so it can be tested in isolation.
"""
from __future__ import annotations

import numpy as np

# Clockwise directions (image coordinates, y down): E, SE, S, SW, W, NW, N, NE.
_DX = (1, 1, 0, -1, -1, -1, 0, 1)
_DY = (0, 1, 1, 1, 0, -1, -1, -1)
_INDICE_DIR = {(dx, dy): i for i, (dx, dy) in enumerate(zip(_DX, _DY))}


def _corridas(mascara: np.ndarray):
    """Horizontal runs of True: (y, start, end_exclusive), sorted by row then column."""
    alto, ancho = mascara.shape
    relleno = np.zeros((alto, ancho + 2), dtype=np.int8)
    relleno[:, 1:-1] = mascara
    d = np.diff(relleno, axis=1)
    ys, xs_ini = np.nonzero(d == 1)
    _, xs_fin = np.nonzero(d == -1)
    return ys, xs_ini, xs_fin


def _raiz(padre: list[int], i: int) -> int:
    while padre[i] != i:
        padre[i] = padre[padre[i]]
        i = padre[i]
    return i


def _etiquetar_corridas(mascara: np.ndarray):
    """Join the runs of `mascara` into components (8-connectivity). Returns (ys, ini, fin, etiqueta, primera, ncomp): `etiqueta[k]` is the component of run k and `primera[c]` the index of the first (top-left) run of component c. None if there are no pixels."""
    alto, _ = mascara.shape
    ys, ini, fin = _corridas(mascara)
    n = len(ys)
    if n == 0:
        return None

    # Index of the first run of each row (ys is sorted).
    inicio_fila = np.searchsorted(ys, np.arange(alto + 1)).tolist()
    ini_l, fin_l = ini.tolist(), fin.tolist()

    padre = list(range(n))
    for fila in range(alto - 1):
        i, i_fin = inicio_fila[fila], inicio_fila[fila + 1]
        j, j_fin = inicio_fila[fila + 1], inicio_fila[fila + 2]
        while i < i_fin and j < j_fin:
            # 8-connectivity: [ini_i, fin_i) and [ini_j, fin_j) touch (even diagonally) if ini_i <= fin_j and ini_j <= fin_i.
            if ini_l[i] <= fin_l[j] and ini_l[j] <= fin_l[i]:
                ri, rj = _raiz(padre, i), _raiz(padre, j)
                if ri != rj:
                    padre[rj] = ri
            if fin_l[i] <= fin_l[j]:
                i += 1
            else:
                j += 1

    raices = np.array([_raiz(padre, k) for k in range(n)])
    # np.unique returns (values, first_index, inverse): the first index of each root is the first (top-left) run of its component.
    _, primera, etiqueta = np.unique(raices, return_index=True, return_inverse=True)
    return ys, ini, fin, etiqueta.ravel(), primera, len(primera)


def componente_mayor(mascara: np.ndarray) -> np.ndarray:
    """Mask (bool HxW) with only the largest 8-connected component; empty if `mascara` has no pixels. Ties go to the first one (top-left)."""
    res = _etiquetar_corridas(mascara)
    if res is None:
        return np.zeros_like(mascara, dtype=bool)
    ys, ini, fin, etiqueta, _, ncomp = res
    area = np.bincount(etiqueta, weights=(fin - ini).astype(np.float64), minlength=ncomp)
    sel = etiqueta == int(np.argmax(area))
    alto, ancho = mascara.shape
    # Per-row differences: +1 where a run starts, -1 where it ends.
    d = np.zeros((alto, ancho + 1), dtype=np.int8)
    d[ys[sel], ini[sel]] += 1
    d[ys[sel], fin[sel]] -= 1
    return np.cumsum(d, axis=1)[:, :ancho] > 0


def analizar_componentes(mascara: np.ndarray, probabilidad: np.ndarray) -> list[dict]:
    """8-connected components of `mascara` (bool HxW), largest area first. Per component: area (px),
    x0,y0,x1,y1 (box, exclusive end), prob_media (mean of `probabilidad` over its pixels) and `inicio`
    (x, y) = top-left pixel (always on the border).
    """
    alto, _ = mascara.shape
    res = _etiquetar_corridas(mascara)
    if res is None:
        return []
    ys, ini, fin, etiqueta, primera, ncomp = res

    largo = (fin - ini).astype(np.float64)
    acum = np.zeros((alto, mascara.shape[1] + 1), dtype=np.float64)
    np.cumsum(probabilidad, axis=1, dtype=np.float64, out=acum[:, 1:])
    suma_prob_run = acum[ys, fin] - acum[ys, ini]

    area = np.bincount(etiqueta, weights=largo, minlength=ncomp)
    suma_prob = np.bincount(etiqueta, weights=suma_prob_run, minlength=ncomp)
    x0 = np.full(ncomp, np.iinfo(np.int64).max)
    y0 = np.full(ncomp, np.iinfo(np.int64).max)
    x1 = np.zeros(ncomp, dtype=np.int64)
    y1 = np.zeros(ncomp, dtype=np.int64)
    np.minimum.at(x0, etiqueta, ini)
    np.minimum.at(y0, etiqueta, ys)
    np.maximum.at(x1, etiqueta, fin)
    np.maximum.at(y1, etiqueta, ys + 1)

    comps = []
    for c in range(ncomp):
        k = primera[c]  # first run in row-column order = top-left
        comps.append({
            "area": int(area[c]),
            "x0": int(x0[c]), "y0": int(y0[c]), "x1": int(x1[c]), "y1": int(y1[c]),
            "prob_media": float(suma_prob[c] / area[c]),
            "inicio": (int(ini[k]), int(ys[k])),
        })
    comps.sort(key=lambda d: -d["area"])
    return comps


def preparar_plano(mascara: np.ndarray) -> tuple[bytes, int]:
    """Mask with a 1 px zero border, flattened to bytes (fast access from Python). Returns (bytes, padded_width)."""
    alto, ancho = mascara.shape
    p = np.zeros((alto + 2, ancho + 2), dtype=np.uint8)
    p[1:-1, 1:-1] = mascara
    return p.tobytes(), ancho + 2


def contorno_externo(plano: bytes, ancho_p: int, inicio: tuple[int, int]) -> np.ndarray:
    """Outer boundary (Moore tracing) of the component containing pixel `inicio` = (x, y), which must be its top-left pixel. Returns (K, 2) of (x, y) in pixels, clockwise."""
    sx, sy = inicio[0] + 1, inicio[1] + 1  # coordinates with border
    cx, cy = sx, sy
    b = 4  # the west neighbor is background (it is the leftmost of its row)
    pts = [(cx, cy)]
    primero = None
    limite = 4 * len(plano) + 16
    for _ in range(limite):
        for k in range(1, 9):
            d = (b + k) % 8
            nx, ny = cx + _DX[d], cy + _DY[d]
            if plano[ny * ancho_p + nx]:
                break
        else:
            break  # isolated pixel
        if primero is None:
            primero = (nx, ny)
        elif (cx, cy) == (sx, sy) and (nx, ny) == primero:
            break  # cycle closed (Jacob criterion)
        # new "backtrack": the background neighbor examined just before n.
        d_prev = (d - 1) % 8
        px, py = cx + _DX[d_prev], cy + _DY[d_prev]
        cx, cy = nx, ny
        b = _INDICE_DIR[(px - cx, py - cy)]
        pts.append((cx, cy))
    if len(pts) > 1 and pts[-1] == pts[0]:
        pts.pop()
    return np.array(pts, dtype=np.int64) - 1


def _rdp(pts: np.ndarray, eps: float) -> np.ndarray:
    """Ramer-Douglas-Peucker on an open polyline; returns the mask of kept points."""
    n = len(pts)
    keep = np.zeros(n, dtype=bool)
    keep[0] = keep[-1] = True
    pila = [(0, n - 1)]
    while pila:
        i, j = pila.pop()
        if j <= i + 1:
            continue
        a, b = pts[i], pts[j]
        seg = pts[i + 1:j]
        ab = b - a
        norma = float(np.hypot(ab[0], ab[1]))
        if norma == 0.0:
            dist = np.hypot(seg[:, 0] - a[0], seg[:, 1] - a[1])
        else:
            dist = np.abs(ab[0] * (seg[:, 1] - a[1]) - ab[1] * (seg[:, 0] - a[0])) / norma
        k = int(np.argmax(dist))
        if dist[k] > eps:
            m = i + 1 + k
            keep[m] = True
            pila.append((i, m))
            pila.append((m, j))
    return keep


def simplificar_cerrado(contorno: np.ndarray, eps: float) -> np.ndarray:
    """RDP for a closed contour: split at point 0 and the farthest point from it. Returns (M, 2) with M >= 3 when the original had >= 3 distinct points."""
    n = len(contorno)
    if n <= 3 or eps <= 0:
        return contorno
    pts = contorno.astype(np.float64)
    dist0 = np.hypot(pts[:, 0] - pts[0, 0], pts[:, 1] - pts[0, 1])
    m = int(np.argmax(dist0))
    if m == 0:
        return contorno[:1]
    mitad1 = pts[: m + 1]
    mitad2 = np.vstack([pts[m:], pts[:1]])
    k1 = _rdp(mitad1, eps)
    k2 = _rdp(mitad2, eps)
    # k1 already includes point 0 and m; k2 repeats m at the start and 0 at the end.
    idx = np.concatenate([np.nonzero(k1)[0], m + np.nonzero(k2)[0][1:-1]])
    return contorno[idx]
