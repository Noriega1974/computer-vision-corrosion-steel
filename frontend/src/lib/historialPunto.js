// Label for the days of a point's history (location detail).

import { formatFecha } from '../utils/dateFormat.js';

// 'YYYY-MM-DD' (the server's Colombian day) in the date format the user chose in
// Configuración. Parsed by hand: new Date('YYYY-MM-DD') would read it as UTC and shift the day.
export function formatearFechaDiaPunto(fechaISO) {
  if (!fechaISO || fechaISO === 'sin-fecha' || !/^\d{4}-\d{2}-\d{2}$/.test(fechaISO)) {
    return 'Sin fecha';
  }
  const [y, m, d] = fechaISO.split('-').map(Number);
  if (m < 1 || m > 12 || d < 1 || d > 31) return 'Sin fecha';
  const fecha = new Date(y, m - 1, d);
  // Rejects nonexistent days (31 February would overflow into March).
  if (fecha.getFullYear() !== y || fecha.getMonth() !== m - 1 || fecha.getDate() !== d) {
    return 'Sin fecha';
  }
  return formatFecha(fecha);
}
