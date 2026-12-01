// Math for the profile photo cropper (AvatarCropper).
//
// The viewer is CONTENEDOR (256 px) with a rounded square guide of MARCO_RECORTE
// (224 px) and radius RADIO_RECORTE (56 px = 25 %). The same ratio
// (RATIO_RADIO_AVATAR) is used wherever the avatar is drawn. Every function here
// works relative to MARCO_RECORTE so what is framed in the guide is identical to
// the exported 320x320 image.

export const CONTENEDOR_VISOR = 256;
export const MARCO_RECORTE = 224;

// Single source of truth for the avatar shape: radius = 25 % of the side.
export const RATIO_RADIO_AVATAR = 0.25;
export const RADIO_AVATAR_PORCENTAJE = `${RATIO_RADIO_AVATAR * 100}%`;
// Radius in px for a fixed-size avatar (56 -> 14, 35 -> 9).
export const radioAvatarPx = (lado) => Math.round(lado * RATIO_RADIO_AVATAR);

export const RADIO_RECORTE = MARCO_RECORTE * RATIO_RADIO_AVATAR; // 56 px
export const SALIDA_AVATAR = 320;
export const ZOOM_MIN_AVATAR = 1;
export const ZOOM_MAX_AVATAR = 4;

const acotar = (val, min, max) => {
  const res = Math.min(max, Math.max(min, val));
  return Object.is(res, -0) ? 0 : res;
};

// Base scale so the image's shorter side exactly covers MARCO_RECORTE.
export function calcularEscalaBase(naturalWidth, naturalHeight, marco = MARCO_RECORTE) {
  if (!naturalWidth || !naturalHeight || naturalWidth <= 0 || naturalHeight <= 0) return 1;
  return Math.max(marco / naturalWidth, marco / naturalHeight);
}

// Clamps zoom to the allowed range [1, 4].
export function acotarZoomAvatar(z) {
  const num = Number.isFinite(z) ? z : ZOOM_MIN_AVATAR;
  return acotar(num, ZOOM_MIN_AVATAR, ZOOM_MAX_AVATAR);
}

// Clamps the offset (from the viewer center) so the image never leaves gaps inside the crop frame.
export function limitarOffsetRecorte(offset, escala, naturalWidth, naturalHeight, marco = MARCO_RECORTE) {
  if (!naturalWidth || !naturalHeight) return { x: 0, y: 0 };
  const w = naturalWidth * escala;
  const h = naturalHeight * escala;
  const maxX = Math.max(0, (w - marco) / 2);
  const maxY = Math.max(0, (h - marco) / 2);
  return {
    x: acotar(Number.isFinite(offset?.x) ? offset.x : 0, -maxX, maxX),
    y: acotar(Number.isFinite(offset?.y) ? offset.y : 0, -maxY, maxY),
  };
}

// Applies a zoom factor keeping (cursorX, cursorY) fixed, measured from the viewer center.
export function zoomAvatarEnPunto(
  { zoom, offset },
  factor,
  cursorXDesdeCentro,
  cursorYDesdeCentro,
  baseScale,
  naturalWidth,
  naturalHeight,
  marco = MARCO_RECORTE,
) {
  const nuevoZoom = acotarZoomAvatar(zoom * factor);
  const k = nuevoZoom / zoom;
  const nuevoOffset = {
    x: cursorXDesdeCentro - (cursorXDesdeCentro - offset.x) * k,
    y: cursorYDesdeCentro - (cursorYDesdeCentro - offset.y) * k,
  };
  return {
    zoom: nuevoZoom,
    offset: limitarOffsetRecorte(nuevoOffset, baseScale * nuevoZoom, naturalWidth, naturalHeight, marco),
  };
}

// Export scale mapping the content inside MARCO_RECORTE onto the SALIDA_AVATAR canvas (320x320).
export function escalaExportacionRecorte(marco = MARCO_RECORTE, salida = SALIDA_AVATAR) {
  return salida / marco;
}
