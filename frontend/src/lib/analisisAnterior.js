// "Before → now" comparison for the temporary "Reintentar análisis" button.
// The backend stores `analisis_anterior` the first time a measurement is re-analyzed
// (the ORIGINAL analysis; further retries do not replace it).
import { nivelLabel } from './statusUtils.js';
import { baseArea, etiquetaBase, formatoPct } from './textUtils.js';

function describir(pct, nivel, base, modelo) {
  const partes = [];
  if (nivel != null) partes.push(nivelLabel(nivel));
  partes.push(etiquetaBase({ area_base: base }));
  if (modelo) partes.push(`modelo ${modelo}`);
  return `${formatoPct(pct)} (${partes.join(', ')})`;
}

// { anterior, actual } ready to show, or null if the measurement was never re-analyzed.
// The model is only shown for the previous analysis (the current one is visible elsewhere).
export function comparacionAnalisis(medicion) {
  const prev = medicion?.analisis_anterior;
  if (!prev || prev.area_corroida_pct == null) return null;
  return {
    anterior: describir(prev.area_corroida_pct, prev.nivel_corrosion, prev.area_base, prev.modelo),
    actual: describir(medicion.area_corroida_pct, medicion.nivel_corrosion, baseArea(medicion)),
  };
}
