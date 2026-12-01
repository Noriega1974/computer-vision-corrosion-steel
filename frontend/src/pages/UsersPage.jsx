import Aviso, { AvisoEnLinea } from '../components/Aviso';
import ErrorEstado from '../components/ErrorEstado';
import React, { useState, useMemo, useEffect } from 'react';
import { useGestionUsuarios } from '../hooks/useUsuarios';
import { useEmpresas } from '../hooks/useEmpresas';
import { useUsuarioPerfil } from '../hooks/useUsuario';
import { puedeGestionar } from '../lib/permisosUsuarios';
import { useAuth } from '../auth/AuthContext';
import { IconoActualizar, IconoAgregar, IconoCerrar, IconoCheck, IconoCopiar, IconoDesactivarUsuario, IconoEditar, IconoEliminar, IconoEmpresa, IconoError, IconoExito, IconoFlechaAbajo, IconoFlechaArriba, IconoReloj } from '../components/Iconos';
import { formatFecha } from '../utils/dateFormat';
import Skeleton, { SkeletonLinea } from '../components/Skeleton';
import { useConteoRecordado } from '../hooks/useConteoRecordado';
import ConfirmDialog from '../components/ConfirmDialog';
import FormModal from '../components/FormModal';
import PasswordChecklist from '../components/PasswordChecklist';
import { isPasswordValid } from '../lib/passwordPolicy';

// Copies `texto` to the clipboard and confirms inline for 2s.
function CopiarBoton({ texto, label = 'Copiar', ariaLabel }) {
  const [copiado, setCopiado] = useState(false);
  useEffect(() => {
    if (!copiado) return undefined;
    const t = setTimeout(() => setCopiado(false), 2000);
    return () => clearTimeout(t);
  }, [copiado]);
  const copiar = async () => {
    try {
      await navigator.clipboard.writeText(texto);
      setCopiado(true);
    } catch {
      // Clipboard can fail outside secure contexts; the text stays selectable.
    }
  };
  const Icono = copiado ? IconoCheck : IconoCopiar;
  return (
    <button
      type="button" onClick={copiar} aria-label={ariaLabel || label}
      style={{
        display: 'inline-flex', alignItems: 'center', gap: 4,
        padding: '4px 8px', minHeight: 28, borderRadius: 6,
        border: '1px solid var(--border)', background: 'transparent',
        color: copiado ? 'var(--accent-green)' : 'var(--text-muted)',
        fontFamily: 'var(--font-ui)', fontSize: 'var(--text-xs)', fontWeight: 600, cursor: 'pointer',
      }}
    >
      <Icono size={14} />
      <span aria-live="polite">{copiado ? 'Copiado' : label}</span>
    </button>
  );
}

// ─── RBAC ───
// Who may create which role; mirrors CREATABLE_ROLES in api_usuarios/handler.py.
// super_admin is the only role that can create its own rank.
const CREATABLE_ROLES = {
  super_admin: ['super_admin', 'admin', 'tecnico', 'cliente'],
  admin: ['tecnico', 'cliente'],
  tecnico: ['cliente'],
  cliente: [],
};

const TODOS_ROLES = [
  { value: 'super_admin', label: 'Superadministrador' },
  { value: 'admin', label: 'Administrador' },
  { value: 'tecnico', label: 'Técnico' },
  { value: 'cliente', label: 'Cliente' },
];

function getRol(groups = []) {
  if (groups.includes('super_admin')) return 'super_admin';
  if (groups.includes('admin')) return 'admin';
  if (groups.includes('tecnico')) return 'tecnico';
  if (groups.includes('cliente')) return 'cliente';
  return null;
}

// ─── Skeleton ───
function SkeletonRow() {
  return (
    <tr aria-busy="true" style={{ borderBottom: '1px solid var(--border)' }}>
      {[70, 85, 55, 60, 50].map((w, i) => (
        <td key={i} style={{ padding: '10px 14px' }}>
          <SkeletonLinea width={`${w}%`} />
        </td>
      ))}
    </tr>
  );
}

// ─── Role badge ───
const ROL_STYLES = {
  super_admin: { bg: 'rgba(124,58,237,0.12)', color: '#7c3aed', label: 'Superadministrador' },
  admin:   { bg: 'rgba(37,99,235,0.12)',  color: '#2563eb',  label: 'Administrador' },
  tecnico: { bg: 'rgba(59,130,246,0.10)', color: '#3b82f6',  label: 'Técnico' },
  cliente: { bg: 'rgba(100,116,139,0.1)', color: '#64748b',  label: 'Cliente' },
};

function RolBadge({ rol }) {
  const s = ROL_STYLES[rol] ?? ROL_STYLES.cliente;
  return (
    <span style={{
      display: 'inline-block', padding: '2px 8px', borderRadius: 5,
      background: s.bg, color: s.color, fontSize: 'var(--text-2xs)', fontWeight: 600,
      fontFamily: 'var(--font-data)',
    }}>
      {s.label}
    </span>
  );
}

// ─── Sortable column header ───
function SortableHeader({ label, col, sortCol, sortDir, onSort }) {
  const active = sortCol === col;
  return (
    <th
      onClick={() => onSort(col)}
      style={{
        padding: '9px 14px', textAlign: 'left',
        fontFamily: 'var(--font-data)', fontSize: 'var(--text-3xs)', fontWeight: 600,
        textTransform: 'uppercase', letterSpacing: '0.1em',
        color: active ? 'var(--accent-amber)' : 'var(--text-faint)',
        borderBottom: '1px solid var(--border)',
        cursor: 'pointer', userSelect: 'none', whiteSpace: 'nowrap',
      }}
    >
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 3 }}>
        {label}
        {active && sortDir === 'asc'  && <IconoFlechaArriba   size={11} />}
        {active && sortDir === 'desc' && <IconoFlechaAbajo  size={11} />}
      </span>
    </th>
  );
}

const inputStyle = {
  width: '100%', padding: '8px 12px', borderRadius: 8,
  border: '1px solid var(--border)', background: 'var(--bg-page)',
  color: 'var(--text-primary)', fontFamily: 'var(--font-ui)', fontSize: 'var(--text-sm)',
  boxSizing: 'border-box',
};

// Shared by every form label on this page.
const labelStyle = {
  display: 'block', fontFamily: 'var(--font-data)', fontSize: 'var(--text-3xs)',
  fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.1em',
  color: 'var(--text-faint)', marginBottom: 5,
};

// Required affiliation selector shared by the user and collaborator forms
// (super_admin only). Deactivated companies are not offered for a new choice
// (the backend rejects them with 400), except the user's current one, which is
// kept as "(inactiva)" so the form can still be saved while editing.
function CampoAfiliacion({ id, value, onChange, empresas }) {
  const opciones = (empresas ?? []).filter(e => e.activa !== false || e.id_empresa === value);
  return (
    <div style={{ marginBottom: 'var(--space-3-5)' }}>
      <label htmlFor={id} style={labelStyle}>
        Afiliación *
      </label>
      <select id={id} name="empresa_id" value={value} onChange={onChange} required style={inputStyle}>
        <option value="">Selecciona una afiliación…</option>
        {opciones.map(e => (
          <option key={e.id_empresa} value={e.id_empresa}>
            {e.activa === false ? `${e.nombre} (inactiva)` : e.nombre}
          </option>
        ))}
      </select>
    </div>
  );
}

// ─── User form ───
// `rolesPermitidos` limits the role selector on create and edit (from the
// logged-in user's CREATABLE_ROLES); the backend enforces the same limit.
// `requiereEmpresa` / `empresasDisponibles`: only on create and only for
// super_admin, who has no company of their own for the backend to force
// (POST /usuarios answers 400 otherwise). If the chosen role is super_admin
// the field is hidden too: super_admin belongs to no company.
function UsuarioForm({ initial = {}, isEdit, onSubmit, saving, error, rolesPermitidos, empresasDisponibles, requiereEmpresa }) {
  // On edit the current role is kept even if the editor could not assign it.
  const rolActual = initial.rol ?? initial.role;
  const opcionesRol = TODOS_ROLES.filter(r => (rolesPermitidos ?? []).includes(r.value) || (isEdit && r.value === rolActual));

  const [form, setForm] = useState({
    email: initial.email ?? '',
    nombre: initial.nombre ?? initial.name ?? '',
    rol: initial.rol ?? initial.role ?? opcionesRol[0]?.value ?? 'cliente',
    empresa_id: initial.empresa_id ?? '',
  });
  const [showOptional, setShowOptional] = useState(() => Boolean(initial.nombre || initial.name));
  const [validationError, setValidationError] = useState(null);

  const mostrarEmpresa = requiereEmpresa && form.rol !== 'super_admin';

  const set = (k) => (e) => setForm(f => ({ ...f, [k]: e.target.value }));

  const handleSubmit = (e) => {
    e.preventDefault();
    if (mostrarEmpresa && !form.empresa_id) {
      setValidationError('Selecciona a qué afiliación pertenece este usuario.');
      return;
    }
    setValidationError(null);
    const payload = { email: form.email, nombre: form.nombre, rol: form.rol };
    if (mostrarEmpresa) payload.empresa_id = form.empresa_id;
    // On create, the backend generates and emails the temporary password.
    onSubmit(payload);
  };

  return (
    <form onSubmit={handleSubmit}>
      <div style={{ marginBottom: 'var(--space-3-5)' }}>
        <label htmlFor="usuario-email" style={labelStyle}>
          Correo electrónico *
        </label>
        <input
          id="usuario-email" name="email" autoComplete="email"
          spellCheck={false} autoCapitalize="none"
          type="email" required value={form.email} onChange={set('email')}
          placeholder={isEdit ? undefined : 'nombre@example.com'}
          disabled={isEdit} style={{ ...inputStyle, opacity: isEdit ? 0.6 : 1, cursor: isEdit ? 'not-allowed' : 'text' }}
        />
      </div>
      {/* ── Optional collapsible info ── */}
      <div style={{ marginBottom: 'var(--space-3-5)' }}>
        <button
          type="button"
          onClick={() => setShowOptional(v => !v)}
          aria-expanded={showOptional}
          style={{
            display: 'flex', alignItems: 'center', justifyContent: 'space-between',
            width: '100%', padding: '9px 12px', borderRadius: 8,
            background: 'var(--bg-inset)', border: '1px solid var(--border)',
            color: 'var(--text-secondary)', fontFamily: 'var(--font-ui)',
            fontSize: 'var(--text-xs)', fontWeight: 600, cursor: 'pointer',
            textAlign: 'left',
          }}
        >
          <span style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <IconoFlechaAbajo size={14} style={{ transform: showOptional ? 'rotate(180deg)' : 'none', transition: 'transform var(--dur-fast) var(--ease-out)' }} />
            <span>Información adicional (opcional)</span>
          </span>
          <span style={{ fontSize: 'var(--text-3xs)', color: 'var(--text-faint)' }}>
            {showOptional ? 'Ocultar' : 'Nombre completo'}
          </span>
        </button>

        {showOptional && (
          <div style={{
            marginTop: 8, padding: '12px 14px', borderRadius: 8,
            background: 'var(--bg-page)', border: '1px solid var(--border)',
          }}>
            <label htmlFor="usuario-nombre" style={labelStyle}>
              Nombre completo (opcional)
            </label>
            <input
              id="usuario-nombre" name="name" autoComplete="name"
              placeholder="ej: Ana Ejemplo"
              value={form.nombre} onChange={set('nombre')} style={inputStyle}
            />
          </div>
        )}
      </div>
      <div style={{ marginBottom: 'var(--space-3-5)' }}>
        <label htmlFor="usuario-rol" style={labelStyle}>
          Rol *
        </label>
        <select id="usuario-rol" name="rol" value={form.rol} onChange={set('rol')} style={inputStyle}>
          {opcionesRol.map(r => (
            <option key={r.value} value={r.value}>{r.label}</option>
          ))}
        </select>
      </div>
      {mostrarEmpresa && (
        <CampoAfiliacion id="usuario-empresa" value={form.empresa_id} onChange={set('empresa_id')} empresas={empresasDisponibles} />
      )}
      {(validationError || error) && (
        <div style={{ padding: '8px 12px', background: 'rgba(220,38,38,0.08)', border: '1px solid rgba(220,38,38,0.2)', borderRadius: 7, color: '#dc2626', fontSize: 'var(--text-xs)', marginBottom: 'var(--space-3-5)', display: 'flex', alignItems: 'center', gap: 6 }}>
          <IconoError size={13} /> {validationError || error}
        </div>
      )}
      <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
        <button type="submit" disabled={saving} style={{
          padding: '8px 20px', background: 'var(--accent-amber)', border: 'none',
          borderRadius: 8, cursor: saving ? 'not-allowed' : 'pointer',
          fontFamily: 'var(--font-ui)', fontWeight: 600, fontSize: 'var(--text-sm)', color: 'white',
          opacity: saving ? 0.6 : 1,
        }}>
          {saving ? 'Guardando…' : isEdit ? 'Guardar cambios' : 'Crear usuario'}
        </button>
      </div>
    </form>
  );
}

// ─── Whether a user is active, from the backend fields ───
// The backend sends activo: false and fecha_deshabilitacion when disabled.
function esActivo(u) {
  if (u.activo === false) return false;
  if (u.fecha_deshabilitacion) return false;
  return true;
}

// ─── Sort cycle: null → asc → desc → null ───
function nextDir(col, sortCol, sortDir) {
  if (sortCol !== col) return 'asc';
  if (sortDir === 'asc') return 'desc';
  return null; // desc → reset
}

// ─── Temporary collaborator form ───
const ROLES_COLABORADOR = [
  { value: 'admin', label: 'Administrador' },
  { value: 'tecnico', label: 'Técnico' },
  { value: 'cliente', label: 'Cliente' },
];

// `rolesPermitidos` = roles the creator may assign (CREATABLE_ROLES): an admin
// cannot offer a collaborator of equal rank.
// `requiereEmpresa`/`empresasDisponibles`: only super_admin has no company of its
// own, so it must pick one (POST /colaborador answers 400 otherwise). An admin's
// collaborator inherits the admin's company on the backend.
function ColaboradorForm({ onSubmit, saving, error, rolesPermitidos, empresasDisponibles, requiereEmpresa }) {
  const opcionesRol = ROLES_COLABORADOR.filter(r => (rolesPermitidos ?? []).includes(r.value));
  const [form, setForm] = useState({
    nickname: '', password: '', dias: 7, empresa_id: '',
    rol: opcionesRol.some(r => r.value === 'tecnico') ? 'tecnico' : (opcionesRol[0]?.value ?? 'cliente'),
  });
  const set = (k) => (e) => setForm(f => ({ ...f, [k]: e.target.value }));

  return (
    <form onSubmit={(e) => {
      e.preventDefault();
      const { empresa_id, ...resto } = form;
      onSubmit({ ...resto, dias: Number(form.dias), ...(requiereEmpresa && { empresa_id }) });
    }}>
      <div style={{ padding: '10px 14px', background: 'rgba(156,54,16,0.08)', border: '1px solid rgba(156,54,16,0.2)', borderRadius: 8, marginBottom: 18, fontSize: 'var(--text-xs)', color: 'var(--text-secondary)', lineHeight: 1.6 }}>
        El acceso del colaborador se revoca automáticamente al vencer el plazo.
      </div>
      <div style={{ marginBottom: 'var(--space-3-5)' }}>
        <label htmlFor="colaborador-nickname" style={labelStyle}>
          Usuario (alias) *
        </label>
        <input
          id="colaborador-nickname" name="nickname" autoComplete="off"
          spellCheck={false} autoCapitalize="none"
          required value={form.nickname} onChange={set('nickname')}
          placeholder="ej: colaborador01" style={inputStyle}
        />
      </div>
      <div style={{ marginBottom: 'var(--space-3-5)' }}>
        <label htmlFor="colaborador-rol" style={labelStyle}>
          Rol *
        </label>
        <select id="colaborador-rol" name="rol" value={form.rol} onChange={set('rol')} style={inputStyle}>
          {opcionesRol.map(r => (
            <option key={r.value} value={r.value}>{r.label}</option>
          ))}
        </select>
      </div>
      {requiereEmpresa && (
        <CampoAfiliacion id="colaborador-empresa" value={form.empresa_id} onChange={set('empresa_id')} empresas={empresasDisponibles} />
      )}
      <div style={{ marginBottom: 'var(--space-3-5)' }}>
        <label htmlFor="colaborador-password" style={labelStyle}>
          Contraseña *
        </label>
        {/* aria-describedby ties the requirements to the field so screen readers announce them on focus. */}
        <input
          id="colaborador-password" name="new-password" autoComplete="new-password"
          aria-describedby="colaborador-password-requisitos"
          required type="password" value={form.password} onChange={set('password')}
          style={inputStyle}
        />
        <PasswordChecklist id="colaborador-password-requisitos" password={form.password} />
      </div>
      <div style={{ marginBottom: 18 }}>
        <label htmlFor="colaborador-dias" style={labelStyle}>
          Duración: <span style={{ color: 'var(--accent-amber)' }}>{form.dias} días</span>
        </label>
        <input
          id="colaborador-dias" name="dias"
          type="range" min={1} max={30} value={form.dias} onChange={set('dias')}
          style={{ width: '100%', accentColor: 'var(--accent-amber)' }}
        />
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 'var(--text-3xs)', color: 'var(--text-faint)', marginTop: 3 }}>
          <span>1 día</span><span>30 días</span>
        </div>
      </div>
      {error && (
        <div style={{ padding: '8px 12px', background: 'rgba(220,38,38,0.08)', border: '1px solid rgba(220,38,38,0.2)', borderRadius: 7, color: '#dc2626', fontSize: 'var(--text-xs)', marginBottom: 'var(--space-3-5)', display: 'flex', alignItems: 'center', gap: 6 }}>
          <IconoError size={13} /> {error}
        </div>
      )}
      <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
        <button type="submit" disabled={saving || !isPasswordValid(form.password)} style={{
          padding: '8px 20px', background: 'var(--accent-amber)', border: 'none',
          borderRadius: 8, cursor: saving || !isPasswordValid(form.password) ? 'not-allowed' : 'pointer',
          fontFamily: 'var(--font-ui)', fontWeight: 600, fontSize: 'var(--text-sm)', color: 'white',
          opacity: saving || !isPasswordValid(form.password) ? 0.6 : 1,
        }}>
          {saving ? 'Creando…' : 'Crear colaborador'}
        </button>
      </div>
    </form>
  );
}

// ─── UsersPage ───
export default function UsersPage() {
  const { user: me } = useAuth();
  const miRol = getRol(me?.groups ?? []);
  // "isAdmin" gates list/edit/disable/delete: admin and super_admin only
  // (tecnico can only create a cliente).
  const isAdmin = miRol === 'admin' || miRol === 'super_admin';
  const rolesCreables = CREATABLE_ROLES[miRol] ?? [];
  const puedeCrear = rolesCreables.length > 0;
  // Company management is super_admin only (the backend answers 403 otherwise).
  const esSuperAdmin = miRol === 'super_admin';

  const { usuarios, loading, error, refetch, mutating, mutError, crearUsuario, crearColaborador, editarUsuario, deshabilitarUsuario, habilitarUsuario, eliminarUsuario } = useGestionUsuarios();
  // Zones/affiliations are managed on /zonas; here the list is only read to
  // resolve names and feed the UsuarioForm selector.
  const { empresas } = useEmpresas(esSuperAdmin);
  // Own profile: the only way to know the logged-in user's empresa_id (it is
  // not in the JWT); used for the client-side filter below.
  const { perfil: miPerfil, loading: perfilCargando } = useUsuarioPerfil();
  // Until the profile loads, actions show a placeholder instead of vanishing.
  const accionesPendientes = perfilCargando && !miPerfil && !esSuperAdmin;

  // Affiliation name per user. super_admin resolves against `empresas`; an
  // admin only sees users of their own company, so it is always theirs.
  const empresaNombrePorId = useMemo(
    () => Object.fromEntries(empresas.map(e => [e.id_empresa, e.nombre])),
    [empresas]
  );
  const nombreAfiliacionDe = (u) => {
    if (!u.empresa_id) return (u.rol ?? u.role) === 'super_admin' ? 'Todas' : 'Sin afiliación';
    if (miRol === 'super_admin') return empresaNombrePorId[u.empresa_id] ?? u.empresa_id;
    return miPerfil?.empresa_nombre ?? 'Sin dato';
  };

  const [search, setSearch] = useState('');
  const [editUsuario, setEditUsuario] = useState(null);
  const [showCreate, setShowCreate] = useState(false);
  const [showColaborador, setShowColaborador] = useState(false);
  const [colaboradorResult, setColaboradorResult] = useState(null);
  const [confirmToggle, setConfirmToggle] = useState(null);   // { usuario, activarDespues }
  const [confirmEliminar, setConfirmEliminar] = useState(null); // { usuario }
  const [eliminarError, setEliminarError] = useState(null);
  const [formError, setFormError] = useState(null);
  const [toast, setToast] = useState(null);

  // Active sort column and direction
  const [sortCol, setSortCol] = useState(null);
  const [sortDir, setSortDir] = useState(null);

  // Client-side filter and sort
  const displayList = useMemo(() => {
    const q = search.toLowerCase();
    let list = usuarios.filter(u =>
      (u.email ?? '').toLowerCase().includes(q) ||
      (u.nombre ?? u.name ?? '').toLowerCase().includes(q)
    );

    // Defense in depth: filter by empresa_id like the backend (super_admin sees all).
    if (miRol !== 'super_admin' && miPerfil?.empresa_id) {
      list = list.filter(u => u.empresa_id === miPerfil.empresa_id);
    }

    if (sortCol && sortDir) {
      list = [...list].sort((a, b) => {
        let va, vb;
        if (sortCol === 'nombre') {
          va = (a.nombre ?? a.name ?? '').toLowerCase();
          vb = (b.nombre ?? b.name ?? '').toLowerCase();
        } else if (sortCol === 'email') {
          va = (a.email ?? '').toLowerCase();
          vb = (b.email ?? '').toLowerCase();
        } else if (sortCol === 'rol') {
          va = (a.rol ?? a.role ?? a.grupos?.[0] ?? '').toLowerCase();
          vb = (b.rol ?? b.role ?? b.grupos?.[0] ?? '').toLowerCase();
        } else if (sortCol === 'estado') {
          // active (0) before disabled (1) in ascending order
          va = esActivo(a) ? 0 : 1;
          vb = esActivo(b) ? 0 : 1;
        }
        if (va < vb) return sortDir === 'asc' ? -1 : 1;
        if (va > vb) return sortDir === 'asc' ?  1 : -1;
        return 0;
      });
    }

    return list;
  }, [usuarios, search, sortCol, sortDir, miRol, miPerfil]);
  // With no filters, the full list is remembered, not the current search.
  const filasSkeleton = useConteoRecordado('usuarios:lista', usuarios, loading, 5);

  function handleSort(col) {
    const dir = nextDir(col, sortCol, sortDir);
    setSortCol(dir ? col : null);
    setSortDir(dir);
  }

  const handleCrearColaborador = async (payload) => {
    setFormError(null);
    try {
      const res = await crearColaborador(payload);
      setColaboradorResult(res);
      setShowColaborador(false);
    } catch (err) {
      setFormError(err.message);
    }
  };

  const handleCreate = async (payload) => {
    setFormError(null);
    try {
      await crearUsuario(payload);
      setShowCreate(false);
    } catch (err) {
      setFormError(err.message);
    }
  };

  const handleEdit = async (payload) => {
    setFormError(null);
    try {
      await editarUsuario(editUsuario.id_usuario ?? editUsuario.email, payload);
      setEditUsuario(null);
    } catch (err) {
      setFormError(err.message);
    }
  };

  const handleToggle = async () => {
    if (!confirmToggle) return;
    const id = confirmToggle.usuario.id_usuario ?? confirmToggle.usuario.email;
    try {
      if (confirmToggle.activarDespues) {
        await habilitarUsuario(id);
        setToast('Usuario activado correctamente.');
      } else {
        await deshabilitarUsuario(id);
        setToast('Usuario desactivado correctamente.');
      }
      setConfirmToggle(null);
    } catch { /* mutError renders the error */ }
  };

  const handleEliminar = async () => {
    if (!confirmEliminar) return;
    setEliminarError(null);
    const id = confirmEliminar.usuario.id_usuario ?? confirmEliminar.usuario.email;
    try {
      await eliminarUsuario(id);
      setConfirmEliminar(null);
      setToast('Usuario eliminado permanentemente.');
    } catch (err) {
      setEliminarError(err.message);
    }
  };

  // Columns with and without sorting
  const thBase = { padding: '9px 14px', textAlign: 'left', fontFamily: 'var(--font-data)', fontSize: 'var(--text-3xs)', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.1em', color: 'var(--text-faint)', borderBottom: '1px solid var(--border)' };
  // Column count for the empty-message colspan
  const colCount = isAdmin ? 6 : 4;

  return (
    <>

      <div style={{ padding: 'var(--space-5)' }}>
        {/* Header */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 20, flexWrap: 'wrap', gap: 'var(--space-3)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2-5)' }}>
            <span style={{ background: 'var(--accent-amber)', width: 3, height: 20, borderRadius: 2, display: 'inline-block' }} />
            <span style={{ fontFamily: 'var(--font-data)', fontSize: 'var(--text-sm)', fontWeight: 700, letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--text-primary)' }}>
              Gestión de usuarios
            </span>
          </div>
          {(isAdmin || puedeCrear) && (
            <div style={{ display: 'flex', gap: 'var(--space-2)' }}>
              {/* Temporary collaborator: admin/super_admin only. */}
              {isAdmin && (
                <button onClick={() => { setShowColaborador(true); setFormError(null); }} style={{
                  display: 'inline-flex', alignItems: 'center', gap: 7,
                  padding: '8px 14px', background: 'transparent',
                  border: '1px solid var(--accent-amber)', borderRadius: 8,
                  cursor: 'pointer', fontFamily: 'var(--font-ui)', fontWeight: 600, fontSize: 'var(--text-xs)',
                  color: 'var(--accent-amber)',
                }}>
                  <IconoReloj size={14} /> Añadir colaborador
                </button>
              )}
              {/* New user: super_admin/admin/tecnico (tecnico can only create a
                  cliente; the role selector is limited to CREATABLE_ROLES[miRol]). */}
              {puedeCrear && (
                <button onClick={() => { setShowCreate(true); setFormError(null); }} style={{
                  display: 'inline-flex', alignItems: 'center', gap: 7,
                  padding: '8px 14px', background: 'var(--accent-amber)', border: 'none',
                  borderRadius: 8, cursor: 'pointer', fontFamily: 'var(--font-ui)', fontWeight: 600, fontSize: 'var(--text-xs)', color: 'white',
                }}>
                  <IconoAgregar size={14} /> Nuevo usuario
                </button>
              )}
            </div>
          )}
        </div>

        {/* admin/tecnico have no affiliations table (super_admin only); this
            shows which company they belong to (GET /usuarios/me). */}
        {!esSuperAdmin && miPerfil?.empresa_nombre && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', padding: '10px 14px', background: 'var(--bg-inset)', border: '1px solid var(--border)', borderRadius: 8, marginBottom: 'var(--space-3-5)', color: 'var(--text-muted)', fontSize: 'var(--text-xs)' }}>
            <IconoEmpresa size={14} />
            Tu afiliación: <strong style={{ color: 'var(--text-primary)' }}>{miPerfil.empresa_nombre}</strong>
          </div>
        )}

        {/* tecnico cannot list users (GET /usuarios answers 403); only the create button applies. */}
        {!isAdmin && (
          <div style={{ padding: '12px 16px', background: 'var(--bg-inset)', border: '1px solid var(--border)', borderRadius: 8, color: 'var(--text-secondary)', fontSize: 'var(--text-xs)', lineHeight: 1.5 }}>
            {puedeCrear
              ? 'Desde aquí puedes crear cuentas de tipo Cliente para tu afiliación usando el botón «Nuevo usuario». El listado general está reservado a administradores.'
              : 'Tu rol no tiene acceso al listado de usuarios.'}
          </div>
        )}

        {isAdmin && (
        <>
        {/* Search */}
        <div style={{ marginBottom: 'var(--space-4)' }}>
          <input
            type="search"
            name="buscar-usuario"
            aria-label="Buscar usuarios por nombre o correo"
            spellCheck={false}
            value={search}
            onChange={e => setSearch(e.target.value)}
            placeholder="Buscar por nombre o correo…"
            style={{
              padding: '8px 14px', borderRadius: 8, border: '1px solid var(--border)',
              background: 'var(--bg-card)', color: 'var(--text-primary)',
              fontFamily: 'var(--font-ui)', fontSize: 'var(--text-sm)', width: '100%',
              maxWidth: 340, boxSizing: 'border-box',
            }}
          />
        </div>

        {/* Mutation error */}
        {mutError && (
          <div style={{ padding: '8px 14px', background: 'rgba(220,38,38,0.08)', border: '1px solid rgba(220,38,38,0.2)', borderRadius: 8, color: '#dc2626', fontSize: 'var(--text-xs)', marginBottom: 'var(--space-3-5)', display: 'flex', alignItems: 'center', gap: 6 }}>
            <IconoError size={13} /> {mutError}
          </div>
        )}

        {/* Table */}
        <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: 10, overflow: 'hidden' }}>
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 'var(--text-sm)', fontFamily: 'var(--font-ui)' }}>
              <thead>
                <tr style={{ background: 'var(--bg-page)' }}>
                  <SortableHeader label="Usuario"  col="nombre" sortCol={sortCol} sortDir={sortDir} onSort={handleSort} />
                  <SortableHeader label="Correo"   col="email"  sortCol={sortCol} sortDir={sortDir} onSort={handleSort} />
                  <SortableHeader label="Rol"      col="rol"    sortCol={sortCol} sortDir={sortDir} onSort={handleSort} />
                  <th style={thBase}>Afiliación</th>
                  <SortableHeader label="Estado"   col="estado" sortCol={sortCol} sortDir={sortDir} onSort={handleSort} />
                  {isAdmin && <th style={thBase}>Acciones</th>}
                </tr>
              </thead>
              <tbody>
                {loading
                  ? Array.from({ length: filasSkeleton }).map((_, i) => <SkeletonRow key={i} />)
                  : displayList.map(u => {
                      const activo = esActivo(u);
                      const rolKey = u.rol ?? u.role ?? u.grupos?.[0] ?? 'cliente';
                      const esSelf = me?.email === u.email;
                      // Same scope as the backend: hide what would answer 403.
                      const gestionable = puedeGestionar(
                        { rol: miRol, empresa_id: miPerfil?.empresa_id },
                        { rol: rolKey, empresa_id: u.empresa_id },
                      );
                      const esColab = !!u.es_colaborador;
                      const diasRestantes = esColab && u.vence_en
                        ? Math.max(0, Math.ceil((new Date(u.vence_en) - Date.now()) / 86400000))
                        : null;
                      return (
                        <tr key={u.id_usuario ?? u.email} style={{ borderBottom: '1px solid var(--border)' }}>
                          <td style={{ padding: '10px 14px' }}>
                            <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
                              {esColab ? u.nickname : (u.nombre ?? u.name ?? 'Sin nombre')}
                            </div>
                            {esColab && (
                              <div style={{ fontSize: 'var(--text-3xs)', color: 'var(--text-faint)', marginTop: 2, fontFamily: 'var(--font-data)' }}>
                                COLABORADOR TEMPORAL
                              </div>
                            )}
                          </td>
                          <td style={{ padding: '10px 14px', color: 'var(--text-muted)' }}>
                            {esColab
                              ? <span style={{ display: 'inline-flex', alignItems: 'center', gap: 'var(--space-1)', fontSize: 'var(--text-2xs)', color: diasRestantes === 0 ? '#dc2626' : diasRestantes <= 3 ? '#d97706' : 'var(--text-muted)' }}>
                                  <IconoReloj size={11} />
                                  {diasRestantes === 0 ? 'Vencido' : `${diasRestantes}d restantes`}
                                </span>
                              : u.email
                            }
                          </td>
                          <td style={{ padding: '10px 14px' }}><RolBadge rol={rolKey} /></td>
                          <td style={{ padding: '10px 14px', color: 'var(--text-muted)' }}>{nombreAfiliacionDe(u)}</td>
                          <td style={{ padding: '10px 14px' }}>
                            <span style={{
                              display: 'inline-flex', alignItems: 'center', gap: 'var(--space-1)',
                              padding: '2px 8px', borderRadius: 5, fontSize: 'var(--text-2xs)', fontWeight: 600,
                              background: activo ? 'rgba(22,163,74,0.08)' : 'rgba(220,38,38,0.08)',
                              color: activo ? '#16a34a' : '#dc2626',
                            }}>
                              {activo ? <IconoCheck size={11} /> : <IconoCerrar size={11} />}
                              {activo ? 'Activo' : 'Inactivo'}
                            </span>
                          </td>
                          {isAdmin && (
                            <td style={{ padding: '10px 14px' }} aria-busy={accionesPendientes || undefined}>
                              {accionesPendientes && (
                                <div aria-hidden="true" style={{ display: 'flex', gap: 6 }}>
                                  <Skeleton width={28} height={28} />
                                  <Skeleton width={28} height={28} />
                                </div>
                              )}
                              {!accionesPendientes && gestionable && (<div style={{ display: 'flex', gap: 6 }}>
                                {/* Edit */}
                                <button
                                  onClick={() => { setEditUsuario(u); setFormError(null); }}
                                  title="Editar"
                                  aria-label="Editar"
                                className="btn-accion btn-accion--plain"
                                >
                                  <IconoEditar size={13} />
                                </button>
                                {/* Disable / Reactivate */}
                                <button
                                  onClick={() => setConfirmToggle({ usuario: u, activarDespues: !activo })}
                                  title={activo ? 'Desactivar' : 'Activar'}
                                  aria-label={activo ? 'Desactivar' : 'Activar'}
                                  className={activo ? 'btn-accion' : 'btn-accion btn-accion--ok'}
                                >
                                  {activo ? <IconoDesactivarUsuario size={13} /> : <IconoActualizar size={13} />}
                                </button>
                                {/* Delete permanently; hidden for the user themself */}
                                {!esSelf && (
                                  <button
                                    onClick={() => { setConfirmEliminar({ usuario: u }); setEliminarError(null); }}
                                    title="Eliminar permanentemente"
                                    aria-label="Eliminar permanentemente"
                                    className="btn-accion btn-accion--danger"
                                  >
                                    <IconoEliminar size={13} />
                                  </button>
                                )}
                              </div>)}
                            </td>
                          )}
                        </tr>
                      );
                    })
                }
                {!loading && displayList.length === 0 && (
                  <tr><td colSpan={colCount} style={{ padding: 'var(--space-6)', textAlign: 'center', color: 'var(--text-faint)', fontSize: 'var(--text-sm)' }}>
                    {error
                      ? <ErrorEstado compacto titulo="No se pudieron cargar los usuarios." detalle={error} onRetry={refetch} />
                      : search ? 'Sin resultados para la búsqueda' : 'No hay usuarios registrados'}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
        </>
        )}
      </div>

      {/* ── Modal: edit user ── */}
      {editUsuario && (
        <FormModal title="Editar usuario" onClose={() => setEditUsuario(null)} saving={mutating}>
          <UsuarioForm initial={editUsuario} isEdit onSubmit={handleEdit} saving={mutating} error={formError} rolesPermitidos={rolesCreables} />
        </FormModal>
      )}

      {/* ── Modal: create user ── */}
      {showCreate && (
        <FormModal title="Nuevo usuario" onClose={() => setShowCreate(false)} saving={mutating}>
          <UsuarioForm
            onSubmit={handleCreate} saving={mutating} error={formError} rolesPermitidos={rolesCreables}
            empresasDisponibles={empresas} requiereEmpresa={esSuperAdmin}
          />
        </FormModal>
      )}

      {/* ── Modal: add collaborator ── */}
      {showColaborador && (
        <FormModal title="Añadir colaborador temporal" onClose={() => setShowColaborador(false)} saving={mutating}>
          <ColaboradorForm
            onSubmit={handleCrearColaborador} saving={mutating} error={formError} rolesPermitidos={rolesCreables}
            empresasDisponibles={empresas} requiereEmpresa={esSuperAdmin}
          />
        </FormModal>
      )}

      {/* ── Modal: collaborator created ── */}
      {colaboradorResult && (
        <FormModal title="Colaborador creado" onClose={() => setColaboradorResult(null)}>
          <div style={{ textAlign: 'center', padding: '8px 0 16px' }}>
            <div style={{ display: 'flex', justifyContent: 'center', color: 'var(--accent-green)', marginBottom: 'var(--space-3)' }}>
              <IconoExito size={36} aria-hidden="true" />
            </div>
            <div style={{ fontFamily: 'var(--font-ui)', fontWeight: 700, fontSize: 16, color: 'var(--text-primary)', marginBottom: 6 }}>
              {colaboradorResult.nickname}
            </div>
            <div style={{ color: 'var(--text-muted)', fontSize: 'var(--text-sm)', marginBottom: 20 }}>
              Vence el {formatFecha(colaboradorResult.vence_en)}
            </div>
            <div style={{ background: 'var(--bg-inset)', borderRadius: 8, padding: '14px 20px', textAlign: 'left', marginBottom: 'var(--space-4)' }}>
              <div style={{ fontSize: 'var(--text-3xs)', color: 'var(--text-faint)', fontFamily: 'var(--font-data)', letterSpacing: '0.1em', marginBottom: 'var(--space-2)' }}>CREDENCIALES DE ACCESO</div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', marginBottom: 6 }}>
                <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>Usuario</span>
                <code style={{ marginLeft: 'auto', fontSize: 'var(--text-sm)', fontWeight: 700, color: 'var(--accent-amber)' }}>{colaboradorResult.nickname}</code>
                <CopiarBoton texto={colaboradorResult.nickname} ariaLabel="Copiar usuario" />
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
                <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>Contraseña</span>
                <code style={{ marginLeft: 'auto', fontSize: 'var(--text-sm)', fontWeight: 700, color: 'var(--accent-amber)' }}>{colaboradorResult.password}</code>
                <CopiarBoton texto={colaboradorResult.password} ariaLabel="Copiar contraseña" />
              </div>
            </div>
            <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 'var(--space-3)' }}>
              <CopiarBoton
                texto={`Usuario: ${colaboradorResult.nickname}\nContraseña: ${colaboradorResult.password}`}
                label="Copiar ambos"
              />
            </div>
            <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-faint)', fontFamily: 'var(--font-ui)' }}>
              <strong style={{ color: 'var(--text-primary)' }}>Guarda estas credenciales ahora: no se vuelven a mostrar.</strong>{' '}
              El acceso se revoca automáticamente al vencer.
            </div>
          </div>
        </FormModal>
      )}

      {/* ── Confirm: disable / reactivate ── */}
      {confirmToggle && (
        <ConfirmDialog
          message={
            confirmToggle.activarDespues
              ? `¿Activar a ${confirmToggle.usuario.email}?`
              : `¿Desactivar a ${confirmToggle.usuario.email}?`
          }
          confirmLabel={confirmToggle.activarDespues ? 'Activar' : 'Desactivar'}
          tone={confirmToggle.activarDespues ? 'default' : 'warning'}
          onConfirm={handleToggle}
          onCancel={() => setConfirmToggle(null)}
          loading={mutating}
        >
          {/* The page-level error banner sits behind the modal, so show it here. */}
          {mutError && <AvisoEnLinea tone="error" style={{ marginTop: 'var(--space-3)' }}>{mutError}</AvisoEnLinea>}
        </ConfirmDialog>
      )}

      {/* ── Confirm: delete permanently ── */}
      {confirmEliminar && (
        <ConfirmDialog
          message={
            <>
              <span>¿Eliminar permanentemente a <strong>{confirmEliminar.usuario.email}</strong>?</span>
              <br /><br />
              <span style={{ color: 'var(--text-muted)', fontSize: 'var(--text-sm)' }}>
                El usuario perderá acceso inmediatamente y todos sus datos serán eliminados. Esta acción no se puede deshacer.
              </span>
              {eliminarError && (
                <div style={{ marginTop: 'var(--space-3)', padding: '8px 12px', background: 'rgba(220,38,38,0.08)', border: '1px solid rgba(220,38,38,0.2)', borderRadius: 7, color: '#dc2626', fontSize: 'var(--text-xs)', display: 'flex', alignItems: 'center', gap: 6 }}>
                  <IconoError size={13} /> {eliminarError}
                </div>
              )}
            </>
          }
          confirmLabel="Eliminar"
          tone="danger"
          onConfirm={handleEliminar}
          onCancel={() => setConfirmEliminar(null)}
          loading={mutating}
        />
      )}

      {/* ── Success toast ── */}
      {toast && <Aviso message={toast} onDismiss={() => setToast(null)} />}
    </>
  );
}
