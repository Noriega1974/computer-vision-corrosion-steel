// Pure helpers for local-time dates, ISO validation, inclusive ranges and the
// calendar grid (Monday to Sunday).

export const DIAS_SEMANA_CORTOS = ['Lu', 'Ma', 'Mi', 'Ju', 'Vi', 'Sá', 'Do'];

export const DIAS_SEMANA_ABREV = ['Dom', 'Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb'];

export const MESES_CORTOS = [
  'ene', 'feb', 'mar', 'abr', 'may', 'jun',
  'jul', 'ago', 'sep', 'oct', 'nov', 'dic',
];

export const MESES_LARGOS = [
  'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
  'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre',
];

function pad2(n) {
  return String(n).padStart(2, '0');
}

// 'YYYY-MM-DD' in the device's local date (not UTC).
export function hoyLocalISO(ahora = new Date()) {
  const y = ahora.getFullYear();
  const m = ahora.getMonth() + 1;
  const d = ahora.getDate();
  return `${y}-${pad2(m)}-${pad2(d)}`;
}

// The business day is always Colombia's (fixed UTC-5, no DST), same as the
// server (`_dia_local` in api_mediciones); using the device zone would
// misalign the UI with the backend.
const OFFSET_COLOMBIA_MS = 5 * 3600 * 1000;

// 'YYYY-MM-DD' of the Colombian day of an instant (ISO, Date or ms). '' if invalid.
export function diaColombiaISO(ts) {
  const ms = ts instanceof Date ? ts.getTime() : new Date(ts).getTime();
  if (!Number.isFinite(ms)) return '';
  return new Date(ms - OFFSET_COLOMBIA_MS).toISOString().slice(0, 10);
}

// "Today" for pickers and server comparisons: the Colombian day.
export function hoyColombiaISO(ahora = new Date()) {
  return diaColombiaISO(ahora);
}

// Whether the Colombian day of `ts` falls in [desde, hasta] (optional inclusive
// 'YYYY-MM-DD' bounds). With no bounds everything counts; an invalid instant never does.
export function enRangoDiasColombia(ts, desde = '', hasta = '') {
  if (!desde && !hasta) return true;
  const dia = diaColombiaISO(ts);
  if (!dia) return false;
  if (desde && dia < desde) return false;
  if (hasta && dia > hasta) return false;
  return true;
}

// Current calendar year in Colombia.
export function anioColombia(ahora = new Date()) {
  return Number(diaColombiaISO(ahora).slice(0, 4));
}

// True for a strict YYYY-MM-DD string that is a real calendar date (rejects '2026-02-30').
export function esFechaISOValida(str) {
  if (typeof str !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(str)) return false;
  const [y, m, d] = str.split('-').map(Number);
  if (m < 1 || m > 12 || d < 1 || d > 31) return false;
  const dt = new Date(y, m - 1, d);
  return (
    dt.getFullYear() === y &&
    dt.getMonth() + 1 === m &&
    dt.getDate() === d
  );
}

// True when str is a valid ISO date later than today in Colombia.
export function esFechaFutura(str, ahora = new Date()) {
  if (!esFechaISOValida(str)) return false;
  return str > hoyColombiaISO(ahora);
}

// Start of the local day (00:00:00.000), for filter comparisons.
export function inicioDiaLocal(str) {
  if (!esFechaISOValida(str)) return null;
  const [y, m, d] = str.split('-').map(Number);
  return new Date(y, m - 1, d, 0, 0, 0, 0);
}

// End of the local day (23:59:59.999), for filter comparisons.
export function finDiaLocal(str) {
  if (!esFechaISOValida(str)) return null;
  const [y, m, d] = str.split('-').map(Number);
  return new Date(y, m - 1, d, 23, 59, 59, 999);
}

// Adds or subtracts days from a 'YYYY-MM-DD' date.
export function desplazarDiasISO(str, deltaDias) {
  if (!esFechaISOValida(str)) return '';
  const [y, m, d] = str.split('-').map(Number);
  const dt = new Date(y, m - 1, d + deltaDias);
  return hoyLocalISO(dt);
}

// First day of the month of a 'YYYY-MM-DD' date.
export function inicioMesISO(str) {
  if (!esFechaISOValida(str)) return '';
  const [y, m] = str.split('-').map(Number);
  return `${y}-${pad2(m)}-01`;
}

// Contextual Spanish label for 'YYYY-MM-DD', e.g. "Vie 13 nov" (adds the year
// when it differs from the reference year).
export function formatearFechaAmigable(str, { ahora = new Date(), incluirDiaSemana = true } = {}) {
  if (!esFechaISOValida(str)) return '';
  const [y, m, d] = str.split('-').map(Number);
  const dt = new Date(y, m - 1, d);
  const diaSem = DIAS_SEMANA_ABREV[dt.getDay()];
  const mes = MESES_CORTOS[m - 1];
  const anioActual = ahora.getFullYear();
  const base = incluirDiaSemana ? `${diaSem} ${d} ${mes}` : `${d} ${mes}`;
  return y !== anioActual ? `${base} ${y}` : base;
}

// Local ISO date of the latest measurement (where the calendar opens with no value chosen).
export function fechaUltimaMedicionISO(mediciones) {
  let max = 0;
  for (const m of mediciones ?? []) {
    const t = new Date(m?.timestamp).getTime();
    if (!Number.isNaN(t) && t > max) max = t;
  }
  return max ? diaColombiaISO(max) : '';
}

// Number of inclusive days between two 'YYYY-MM-DD' dates.
export function contarDiasRango(desde, hasta) {
  if (!esFechaISOValida(desde) && !esFechaISOValida(hasta)) return 0;
  if (esFechaISOValida(desde) && !esFechaISOValida(hasta)) return 1;
  if (!esFechaISOValida(desde) && esFechaISOValida(hasta)) return 1;
  const [y1, m1, d1] = desde.split('-').map(Number);
  const [y2, m2, d2] = hasta.split('-').map(Number);
  const utc1 = Date.UTC(y1, m1 - 1, d1);
  const utc2 = Date.UTC(y2, m2 - 1, d2);
  if (utc2 < utc1) return 0;
  return Math.round((utc2 - utc1) / 86400000) + 1;
}

// Title and subtitle for the date picker header.
export function resumenRangoContextual(
  desde,
  hasta,
  { conteoInspecciones = null, ahora = new Date(), modo = 'range' } = {},
) {
  const hoy = hoyColombiaISO(ahora);
  const sufijoInspecciones =
    typeof conteoInspecciones === 'number'
      ? ` · ${conteoInspecciones} ${conteoInspecciones === 1 ? 'foto' : 'fotos'}`
      : '';

  if (modo === 'single') {
    if (!esFechaISOValida(desde)) {
      return {
        titulo: 'Sin fecha seleccionada',
        subtitulo: 'Selecciona un día del calendario',
      };
    }
    const amigable = formatearFechaAmigable(desde, { ahora });
    const esHoy = desde === hoy;
    return {
      titulo: esHoy ? `Hoy · ${amigable}` : amigable,
      subtitulo: `1 día seleccionado${sufijoInspecciones}`,
    };
  }

  if (!esFechaISOValida(desde) && !esFechaISOValida(hasta)) {
    return {
      titulo: 'Todas las fechas',
      subtitulo: `Elige un día o un rango${sufijoInspecciones}`,
    };
  }

  if (esFechaISOValida(desde) && (!esFechaISOValida(hasta) || desde === hasta)) {
    const amigable = formatearFechaAmigable(desde, { ahora });
    const esHoy = desde === hoy;
    if (!esFechaISOValida(hasta)) {
      // Open range: "from X" with no end date.
      return {
        titulo: `Desde ${esHoy ? `hoy · ${amigable}` : amigable}`,
        subtitulo: `Elige el día final o aplica${sufijoInspecciones}`,
      };
    }
    return {
      titulo: esHoy ? `Hoy · ${amigable}` : amigable,
      subtitulo: `1 día seleccionado${sufijoInspecciones}`,
    };
  }

  if (!esFechaISOValida(desde) && esFechaISOValida(hasta)) {
    const amigable = formatearFechaAmigable(hasta, { ahora });
    return {
      titulo: `Hasta ${amigable}`,
      subtitulo: `Filtro hasta esta fecha${sufijoInspecciones}`,
    };
  }

  const dias = contarDiasRango(desde, hasta);
  const txtDesde = formatearFechaAmigable(desde, { ahora });
  const txtHasta = formatearFechaAmigable(hasta, { ahora });
  return {
    titulo: `${txtDesde} → ${txtHasta}`,
    subtitulo: `${dias} ${dias === 1 ? 'día seleccionado' : 'días seleccionados'}${sufijoInspecciones}`,
  };
}

// 6-week grid (42 cells) starting on Monday for (anio, mes 0-11).
export function construirGrillaMes(
  anio,
  mes,
  {
    hoyISO = hoyColombiaISO(),
    maxISO = hoyISO,
    modo = 'range',
    fechaUnica = '',
    desde = '',
    hasta = '',
    hoverFecha = '',
  } = {},
) {
  const primerDia = new Date(anio, mes, 1);
  // getDay(): 0=Sun..6=Sat -> Monday-based index 0..6
  const offsetLunes = (primerDia.getDay() + 6) % 7;

  // In range mode, with `desde` set and no `hasta`, `hoverFecha` previews the range.
  let inicioRango = modo === 'single' ? fechaUnica : desde;
  let finRango = modo === 'single' ? fechaUnica : hasta;

  if (modo === 'range' && inicioRango && !finRango && hoverFecha && (!maxISO || hoverFecha <= maxISO)) {
    if (hoverFecha >= inicioRango) {
      finRango = hoverFecha;
    } else {
      finRango = inicioRango;
      inicioRango = hoverFecha;
    }
  }

  const celdas = [];
  for (let i = 0; i < 42; i++) {
    const dt = new Date(anio, mes, 1 - offsetLunes + i);
    const iso = hoyLocalISO(dt);
    const esMesActual = dt.getMonth() === mes && dt.getFullYear() === anio;
    const esHoy = iso === hoyISO;
    const deshabilitada = Boolean(maxISO && iso > maxISO);

    const esInicioRango = Boolean(inicioRango && iso === inicioRango);
    const esFinRango = Boolean(finRango && iso === finRango);
    const esSeleccionada =
      modo === 'single'
        ? Boolean(fechaUnica && iso === fechaUnica)
        : esInicioRango || esFinRango;
    const enRango =
      modo === 'range' &&
      Boolean(inicioRango && finRango && iso > inicioRango && iso < finRango);

    let posicionBanda = null;
    if (modo === 'range' && inicioRango && finRango) {
      if (inicioRango === finRango && iso === inicioRango) {
        posicionBanda = 'unica';
      } else if (esInicioRango) {
        posicionBanda = 'inicio';
      } else if (esFinRango) {
        posicionBanda = 'fin';
      } else if (enRango) {
        posicionBanda = 'medio';
      }
    } else if (esSeleccionada) {
      posicionBanda = 'unica';
    }

    celdas.push({
      iso,
      dia: dt.getDate(),
      esMesActual,
      esHoy,
      deshabilitada,
      esSeleccionada,
      esInicioRango,
      esFinRango,
      enRango,
      posicionBanda,
    });
  }

  return celdas;
}

// Pure date-picker helpers (keyboard navigation and ranges).

// Adds months to 'YYYY-MM-DD', clamping to the last day of the target month
// (31 Jan + 1 month = 28/29 Feb). Returns '' for an invalid date.
export function sumarMesesISO(str, deltaMeses) {
  if (!esFechaISOValida(str)) return '';
  const [y, m, d] = str.split('-').map(Number);
  const ultimoDia = new Date(y, m - 1 + deltaMeses + 1, 0).getDate();
  const dt = new Date(y, m - 1 + deltaMeses, Math.min(d, ultimoDia));
  return hoyLocalISO(dt);
}

// Day that receives focus when `tecla` is pressed on `iso` (Monday-Sunday weeks).
// Null if the key does not navigate. Never goes past `maxISO`: future days are unreachable.
export function moverFocoGrilla(iso, tecla, { maxISO = '' } = {}) {
  if (!esFechaISOValida(iso)) return null;
  const [y, m, d] = iso.split('-').map(Number);
  const diaSemanaLunes = (new Date(y, m - 1, d).getDay() + 6) % 7;
  let destino;
  switch (tecla) {
    case 'ArrowLeft': destino = desplazarDiasISO(iso, -1); break;
    case 'ArrowRight': destino = desplazarDiasISO(iso, 1); break;
    case 'ArrowUp': destino = desplazarDiasISO(iso, -7); break;
    case 'ArrowDown': destino = desplazarDiasISO(iso, 7); break;
    case 'Home': destino = desplazarDiasISO(iso, -diaSemanaLunes); break;
    case 'End': destino = desplazarDiasISO(iso, 6 - diaSemanaLunes); break;
    case 'PageUp': destino = sumarMesesISO(iso, -1); break;
    case 'PageDown': destino = sumarMesesISO(iso, 1); break;
    default: return null;
  }
  if (esFechaISOValida(maxISO) && destino > maxISO) return maxISO;
  return destino;
}

// Result of clicking `iso` in range mode: first click sets the start, second the
// end (swapping if earlier), third restarts.
export function aplicarClickRango({ desde = '', hasta = '' }, iso) {
  if (!desde || hasta) return { desde: iso, hasta: '' };
  if (iso < desde) return { desde: iso, hasta: desde };
  return { desde, hasta: iso };
}

// Values confirmed on "Aplicar". Open ranges are kept: start only = "from X",
// end only = "until X".
export function rangoAConfirmar({ modo, unica = '', desde = '', hasta = '' }) {
  if (modo === 'single') {
    return esFechaISOValida(unica) ? { desde: unica, hasta: unica } : { desde: '', hasta: '' };
  }
  return {
    desde: esFechaISOValida(desde) ? desde : '',
    hasta: esFechaISOValida(hasta) ? hasta : '',
  };
}

// Trigger button text for the confirmed filter.
export function etiquetaFiltroFechas(desde, hasta, { ahora = new Date(), vacio = 'Filtrar por fecha' } = {}) {
  const hoy = hoyColombiaISO(ahora);
  const hayDesde = esFechaISOValida(desde);
  const hayHasta = esFechaISOValida(hasta);
  if (!hayDesde && !hayHasta) return vacio;
  if (hayDesde && hayHasta && desde !== hasta) {
    return `${formatearFechaAmigable(desde, { ahora })} → ${formatearFechaAmigable(hasta, { ahora })}`;
  }
  if (hayDesde && !hayHasta) return `Desde ${formatearFechaAmigable(desde, { ahora })}`;
  if (!hayDesde && hayHasta) return `Hasta ${formatearFechaAmigable(hasta, { ahora })}`;
  const txt = formatearFechaAmigable(desde, { ahora });
  return desde === hoy ? `Hoy · ${txt}` : txt;
}

// Whether a month after the one being viewed has eligible days.
// `vista` = { anio, mes } (mes 0-11); `tope` = last eligible day (ISO).
export function hayMesSiguiente(vista, tope) {
  if (!esFechaISOValida(tope)) return true;
  const [topeAnio, topeMes] = tope.split('-').map(Number);
  return vista.anio < topeAnio || (vista.anio === topeAnio && vista.mes < topeMes - 1);
}
