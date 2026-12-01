// Maps nivel_corrosion (0-3) per ISO 10289. The backend computes the level (single
// source of truth); the frontend only translates it to text/color via the NIVELES
// table. Do not recompute here.
//   0: Sin corrosión   <0.05 % of the area
//   1: Leve            0.05 – <10 %
//   2: Moderada        10 – <25 %
//   3: Severa          ≥25 %

export const NIVELES = [
  { status: 'OK',       label: 'Sin corrosión', range: 'Menor a 0,05%' },
  { status: 'EARLY',    label: 'Leve',          range: '0,05% a 10%' },
  { status: 'MODERATE', label: 'Moderada',      range: '10% a 25%' },
  { status: 'CRITICAL', label: 'Severa',        range: '25% o más' },
];

const byStatus = (status) => NIVELES.find(n => n.status === status);

export function nivelToStatus(nivel) {
  return ['OK', 'EARLY', 'MODERATE', 'CRITICAL'][nivel] ?? 'OK';
}

// Single level palette (chip fills, dots, map, legends and yearly bar): green / amber /
// strong orange / red. Amber is #f59e0b so "leve" stays distinguishable from "moderada"
// in the yearly bar (3 px stripes).
export const COLORES_NIVEL = ['#16a34a', '#f59e0b', '#ea580c', '#dc2626'];
export const COLOR_NIVEL_DESCONOCIDO = '#64748b';

export function getStatusColor(status) {
  const i = NIVELES.findIndex(n => n.status === status);
  return COLORES_NIVEL[i] ?? COLOR_NIVEL_DESCONOCIDO;
}

export function getStatusBg(status) {
  return {
    OK:       'rgba(22,163,74,0.08)',
    EARLY:    'rgba(245,158,11,0.10)',
    MODERATE: 'rgba(234,88,12,0.10)',
    CRITICAL: 'rgba(220,38,38,0.10)',
  }[status] ?? 'transparent';
}

export function getStatusLabel(status) {
  return byStatus(status)?.label ?? status;
}

// Shortcut: level (0-3) straight to color
export function nivelColor(nivel) {
  return getStatusColor(nivelToStatus(nivel));
}

// Single text for chips, filters, map, KPI and charts: "Severa ≥25 %".
export function nivelLabel(nivel) {
  return getStatusLabel(nivelToStatus(nivel));
}

// Color for level TEXT: the amber fill (#f59e0b) falls short of 4.5:1 on a light
// background, so text uses CSS variables with a darker variant in the light theme and
// the light one in the dark theme (defined in index.css).
export function nivelColorTexto(nivel) {
  const i = Math.trunc(Number(nivel));
  return i >= 0 && i < COLORES_NIVEL.length ? `var(--nivel-${i}-texto)` : 'var(--text-muted)';
}

export function nivelBg(nivel) {
  return getStatusBg(nivelToStatus(nivel));
}
