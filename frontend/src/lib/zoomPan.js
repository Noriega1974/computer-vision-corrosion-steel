// Zoom/pan math for the measurement photo. `vista` = { z, x, y }: the content layer
// (photo + masks) is drawn with `translate(x, y) scale(z)` from its top-left origin,
// inside a W x H frame. With z = 1, x = y = 0 the whole photo shows.

export const ZOOM_MIN = 1;
export const ZOOM_MAX = 8;
export const VISTA_INICIAL = { z: 1, x: 0, y: 0 };

const acotar = (v, min, max) => Math.min(max, Math.max(min, v));

// Clamps zoom to [ZOOM_MIN, ZOOM_MAX] and the offset so the layer always covers the frame.
export function limitarVista({ z, x, y }, W, H) {
  const zz = acotar(Number.isFinite(z) ? z : 1, ZOOM_MIN, ZOOM_MAX);
  return {
    z: zz,
    x: acotar(Number.isFinite(x) ? x : 0, W - W * zz, 0),
    y: acotar(Number.isFinite(y) ? y : 0, H - H * zz, 0),
  };
}

// Changes zoom by `factor` keeping the frame point (cx, cy) fixed: the photo pixel
// under the cursor stays under the cursor.
export function zoomEnPunto(vista, factor, cx, cy, W, H) {
  const z = acotar(vista.z * factor, ZOOM_MIN, ZOOM_MAX);
  const k = z / vista.z;
  return limitarVista({ z, x: cx - (cx - vista.x) * k, y: cy - (cy - vista.y) * k }, W, H);
}

export function desplazar(vista, dx, dy, W, H) {
  return limitarVista({ ...vista, x: vista.x + dx, y: vista.y + dy }, W, H);
}

// Zoom factor of one wheel turn (Ctrl + wheel or trackpad pinch).
export function factorRueda(deltaY, deltaMode = 0) {
  const px = deltaMode === 1 ? deltaY * 16 : deltaMode === 2 ? deltaY * 400 : deltaY;
  return Math.exp(-acotar(px, -120, 120) * 0.0022);
}
