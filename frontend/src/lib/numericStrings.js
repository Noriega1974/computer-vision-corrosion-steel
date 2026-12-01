// Recursively converts purely numeric strings to Number. The regex is strict: it only
// matches clean numbers, never ISO dates or UUIDs. Free-text fields (names, notes) stay
// strings: a batch named "2026" must not become the number 2026.
const CAMPOS_TEXTO = new Set(['nombre', 'notas', 'lote_nombre']);

export const esCampoTexto = (clave) =>
  typeof clave === 'string' && (CAMPOS_TEXTO.has(clave) || clave.endsWith('_nombre'));

export function parseNumericStrings(obj, clave = null) {
  if (obj === null || obj === undefined) return obj;
  if (Array.isArray(obj)) return obj.map((v) => parseNumericStrings(v, clave));
  if (typeof obj === 'object') {
    const result = {};
    for (const [k, v] of Object.entries(obj)) {
      result[k] = parseNumericStrings(v, k);
    }
    return result;
  }
  if (typeof obj === 'string' && !esCampoTexto(clave) && /^-?\d+(\.\d+)?$/.test(obj)) {
    return Number(obj);
  }
  return obj;
}
