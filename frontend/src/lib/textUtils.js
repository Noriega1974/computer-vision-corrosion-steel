// "atlantico" must find "Atlántico" without typing the accent: both sides are compared
// case- and diacritic-insensitively. NFD splits an accented letter into base + combining
// mark (á -> a + ´) and the regex strips those marks.
export function normalizar(s) {
  return s
    .normalize('NFD')
    .replace(/\p{Diacritic}/gu, '')
    .trim()
    .toLowerCase();
}

// Percentage with decimal comma and no space before the sign: 1.5 -> "1,5%".
export function formatoPct(n) {
  return `${Number(n ?? 0).toFixed(1).replace('.', ',')}%`;
}

// What a measurement's corrosion % was computed over. Measurements from before the
// plate separator have no `area_base` and were computed over the whole photo.
export function baseArea(m) {
  return m?.area_base === 'placa' ? 'placa' : 'foto';
}

export function etiquetaBase(m) {
  return baseArea(m) === 'placa' ? 'sobre la placa' : 'sobre la foto';
}

// "1 imagen" / "3 imágenes": count with its singular or plural noun.
export function plural(n, uno, varios) {
  return `${n} ${n === 1 ? uno : varios}`;
}

// Size in MB with decimal comma: 1536000 -> "1,5 MB".
export function formatoMB(bytes) {
  return `${(Number(bytes ?? 0) / (1024 * 1024)).toFixed(1).replace('.', ',')} MB`;
}
