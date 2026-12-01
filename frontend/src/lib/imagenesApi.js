import { apiPost, apiPut, apiDelete, apiSubirS3 } from './apiClient';
import { formatoMB } from './textUtils';

// Company logo and a point's cover photo: images only, max 5 MB (the same cap the
// backend enforces in the presigned POST policy).
export const IMAGEN_MAX_BYTES = 5 * 1024 * 1024;
export const IMAGEN_TIPOS = ['image/jpeg', 'image/png', 'image/webp'];

// Returns the error message (Spanish) or null if the file is valid.
export function validarImagen(file) {
  if (!IMAGEN_TIPOS.includes(file.type)) {
    return 'Usa una imagen JPEG, PNG o WebP.';
  }
  if (file.size > IMAGEN_MAX_BYTES) {
    return `La imagen pesa ${formatoMB(file.size)} y el máximo es 5 MB. Elige una más liviana.`;
  }
  return null;
}

// Applies the form's requested change over `basePath` (`/empresas/{id}/logo` or
// `/bloques/{id}/portada`):
//   archivo -> POST {basePath}/upload-url, direct S3 upload and PUT with the key
//   quitar  -> DELETE {basePath}
// `campoClave` is the key name the backend returns (logo_key / portada_key).
export async function aplicarCambioImagen(basePath, campoClave, { archivo, quitar }) {
  if (archivo) {
    const post = await apiPost(`${basePath}/upload-url`, { content_type: archivo.type });
    await apiSubirS3(post, archivo);
    await apiPut(basePath, { [campoClave]: post[campoClave] });
  } else if (quitar) {
    await apiDelete(basePath);
  }
}
