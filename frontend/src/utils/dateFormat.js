import { almacen } from '../lib/almacenSeguro.js';

// Date format chosen in Configuración > Preferencias del sistema. Stored in localStorage
// because each date-showing page mounts on its own and only needs the current value at
// render time; no live sync is needed (unlike dark mode).

const STORAGE_KEY = 'corria-date-format';
const DEFAULT_FORMAT = 'DD/MM/AAAA';

export function getDateFormat() {
  return almacen.leer(STORAGE_KEY) || DEFAULT_FORMAT;
}

export function setDateFormat(formato) {
  almacen.guardar(STORAGE_KEY, formato);
}

// Short HH:mm of a timestamp ('' if the date is invalid). Uses formatFecha, which
// already resolves zone and format, and validates the result: blindly slicing the
// last 5 characters would return garbage ("fecha") for "Sin fecha".
export function horaCorta(timestamp) {
  const t = formatFecha(timestamp, { conHora: true });
  return /\d{2}:\d{2}$/.test(t) ? t.slice(-5) : '';
}

// Formats a timestamp per the saved preference.
// `conHora`: adds HH:mm. `conSegundos`: adds seconds too.
export function formatFecha(timestamp, { conHora = false, conSegundos = false } = {}) {
  if (!timestamp) return 'Sin fecha';
  const d = new Date(timestamp);
  if (Number.isNaN(d.getTime())) return 'Sin fecha';

  const dd = String(d.getDate()).padStart(2, '0');
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const yyyy = d.getFullYear();

  let fecha;
  switch (getDateFormat()) {
    case 'MM/DD/AAAA':
      fecha = `${mm}/${dd}/${yyyy}`;
      break;
    case 'AAAA-MM-DD':
      fecha = `${yyyy}-${mm}-${dd}`;
      break;
    default: // DD/MM/AAAA
      fecha = `${dd}/${mm}/${yyyy}`;
  }

  if (!conHora) return fecha;
  const hh = String(d.getHours()).padStart(2, '0');
  const min = String(d.getMinutes()).padStart(2, '0');
  let hora = `${hh}:${min}`;
  if (conSegundos) hora += `:${String(d.getSeconds()).padStart(2, '0')}`;
  return `${fecha} ${hora}`;
}
