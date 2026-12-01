// Role helpers shared by the sidebar, settings page and layout.
// Highest-privilege role wins; `demo` is the public read-only account.

export const ROL_LABELS = {
  super_admin: 'Superadministrador',
  admin: 'Administrador',
  tecnico: 'Técnico',
  cliente: 'Cliente',
  demo: 'Demo',
};

const ORDEN = ['super_admin', 'admin', 'tecnico', 'cliente', 'demo'];

// Primary role from the Cognito groups, or null when none is recognized.
export function getPrimaryRole(groups = []) {
  if (!Array.isArray(groups)) return null;
  return ORDEN.find((r) => groups.includes(r)) ?? null;
}

// True only for the demo account (a demo group never combines with a higher role).
export function esCuentaDemo(groups = []) {
  return getPrimaryRole(groups) === 'demo';
}

// Read-only roles: no create/edit/delete/upload actions anywhere.
export function esSoloLectura(groups = []) {
  const rol = getPrimaryRole(groups);
  return rol === 'cliente' || rol === 'demo';
}
