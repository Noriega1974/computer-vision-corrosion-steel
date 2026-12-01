// Who can move, delete or rename a measurement. Mirrors the backend rule (api_mediciones):
// super_admin and admin manage any within their scope; a tecnico only those they took
// (inference stores their Cognito `sub` in `tomado_por_id` and `usuario_id`); cliente none.

const tiene = (grupos, rol) => Array.isArray(grupos) && grupos.includes(rol);

export function esMedicionPropia(medicion, sub) {
  return Boolean(sub) && (medicion?.tomado_por_id === sub || medicion?.usuario_id === sub);
}

// Can the user (Cognito groups + sub) move, delete or rename this measurement?
export function puedeGestionarMedicion(grupos, sub, medicion) {
  if (tiene(grupos, 'super_admin') || tiene(grupos, 'admin')) return true;
  if (tiene(grupos, 'tecnico')) return esMedicionPropia(medicion, sub);
  return false;
}

// A batch is only moved or deleted whole if the user can with ALL its photos.
export function puedeGestionarLote(grupos, sub, medicionesDelLote = []) {
  return medicionesDelLote.length > 0 && medicionesDelLote.every((m) => puedeGestionarMedicion(grupos, sub, m));
}
