// Who can edit, deactivate, reactivate or delete another user. Copies the backend rule
// (api_usuarios `_fuera_de_alcance`; only admin and super_admin reach those routes):
//   - super_admin: anyone.
//   - admin: only tecnicos and clientes of THEIR affiliation (never another admin or a
//     super_admin; an admin without affiliation manages nobody).
//   - tecnico and cliente: nobody (a tecnico can only create clientes).

// Roles an admin can manage (same set as CREATABLE_ROLES.admin).
const ROLES_DE_ADMIN = ['tecnico', 'cliente'];

// actor: { rol, empresa_id }  objetivo: { rol, empresa_id }
export function puedeGestionar(actor, objetivo) {
  if (!actor || !objetivo) return false;
  if (actor.rol === 'super_admin') return true;
  if (actor.rol !== 'admin') return false;
  if (!actor.empresa_id || objetivo.empresa_id !== actor.empresa_id) return false;
  return ROLES_DE_ADMIN.includes(objetivo.rol);
}
