// Expired-session handling: pure decision logic plus a tiny flag that survives the
// redirect to /login so the login screen can explain what happened.

export const CLAVE_SESION_EXPIRADA = 'pixelrust:sesionExpirada';

// sessionStorage can throw (blocked storage, private mode): every access is guarded.
function almacenPorDefecto() {
  try {
    return typeof sessionStorage !== 'undefined' ? sessionStorage : null;
  } catch {
    return null;
  }
}

export function marcarSesionExpirada(almacen = almacenPorDefecto()) {
  try { almacen?.setItem(CLAVE_SESION_EXPIRADA, '1'); } catch { /* storage blocked */ }
}

// Read-only check (safe to call from a render or a state initializer).
export function haySesionExpirada(almacen = almacenPorDefecto()) {
  try { return almacen?.getItem(CLAVE_SESION_EXPIRADA) === '1'; } catch { return false; }
}

export function limpiarSesionExpirada(almacen = almacenPorDefecto()) {
  try { almacen?.removeItem(CLAVE_SESION_EXPIRADA); } catch { /* storage blocked */ }
}

// Reads and clears the flag in one step.
export function consumirSesionExpirada(almacen = almacenPorDefecto()) {
  const hay = haySesionExpirada(almacen);
  if (hay) limpiarSesionExpirada(almacen);
  return hay;
}

// Decides whether a failed request means the session is gone.
//  - status 401: the API rejected the token.
//  - network failure (fetch TypeError): API Gateway answers 401/504 without CORS
//    headers, which the browser reports as a network error. It only counts as an
//    expired session when we KNOW there is no valid session (haySesion === false);
//    unknown (undefined) keeps the plain "no connection" path.
export function esSesionExpirada({ status, errorDeRed = false, haySesion } = {}) {
  if (status === 401) return true;
  return Boolean(errorDeRed) && haySesion === false;
}

// Wraps an async action so concurrent calls share one in-flight run (several 401s at
// once must sign out only once). Errors are swallowed: signing out is best effort.
export function crearEjecutorUnico(accion) {
  let enCurso = null;
  return () => {
    if (!enCurso) {
      enCurso = Promise.resolve()
        .then(accion)
        .catch(() => {})
        .finally(() => { enCurso = null; });
    }
    return enCurso;
  };
}
