import React, { useState, useEffect } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from './AuthContext';
import { apiGet } from '../lib/apiClient';

// Full-page centered screen, shared by the verification spinner and the unregistered-account block.
function PantallaCentrada({ children }) {
  return (
    <div style={{
      minHeight: '100vh',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      background: 'var(--bg-page)',
      flexDirection: 'column',
      gap: 'var(--space-4)',
      padding: 'var(--space-6)',
    }}>
      {children}
    </div>
  );
}

// Redirects to /login with no active session; shows a spinner during the initial check.
// Once authenticated in Cognito, confirms against the backend (GET /usuarios/me) that the
// account exists and its affiliation is active: a valid JWT with no row gets 403 with a
// message (and the super_admin emails to ask). It is shown here, before the layout, since
// no inner page would show it.
export default function ProtectedRoute({ children }) {
  const { isAuthenticated, isLoading, user, logout } = useAuth();
  const location = useLocation();
  // null = checking, { ok: true } = passes, { ok: false, mensaje } = blocked
  const [registro, setRegistro] = useState(null);

  useEffect(() => {
    if (!isAuthenticated) {
      setRegistro(null);
      return;
    }
    let cancelled = false;
    setRegistro(null);
    apiGet('/usuarios/me')
      .then(() => { if (!cancelled) setRegistro({ ok: true }); })
      .catch((err) => {
        if (cancelled) return;
        // Only a 403 means "not registered / inactive affiliation". A 500 or network
        // failure must not lock everyone out: let it through and each page shows its own error.
        if (err?.status === 403) {
          setRegistro({ ok: false, mensaje: err.message });
        } else {
          setRegistro({ ok: true });
        }
      });
    return () => { cancelled = true; };
  }, [isAuthenticated, user?.email]);

  if (isLoading || (isAuthenticated && registro === null)) {
    return (
      <PantallaCentrada>
        <div style={{
          width: 40,
          height: 40,
          border: '3px solid var(--border)',
          borderTopColor: 'var(--accent-amber)',
          borderRadius: '50%',
          animation: 'spin 0.8s linear infinite',
        }} />
        <span style={{
          fontFamily: 'var(--font-data)',
          fontSize: 'var(--text-xs)',
          color: 'var(--text-muted)',
          letterSpacing: '0.08em',
        }}>
          Verificando sesión…
        </span>
        <style>{`@keyframes spin { to { transform: rotate(360deg); } }`}</style>
      </PantallaCentrada>
    );
  }

  if (!isAuthenticated) {
    const from = location.pathname !== '/' ? `${location.pathname}${location.search}` : undefined;
    return <Navigate to="/login" state={from ? { from } : undefined} replace />;
  }

  if (!registro.ok) {
    return (
      <PantallaCentrada>
        <div style={{
          maxWidth: 440,
          width: '100%',
          background: 'var(--bg-card-solid)',
          border: '1px solid var(--border)',
          borderRadius: 12,
          padding: '28px 24px',
          display: 'flex',
          flexDirection: 'column',
          gap: 'var(--space-4)',
        }}>
          <div style={{
            fontFamily: 'var(--font-ui)',
            fontWeight: 600,
            fontSize: 'var(--text-md)',
            color: 'var(--text-primary)',
          }}>
            Sin acceso
          </div>
          <div style={{
            fontFamily: 'var(--font-ui)',
            fontSize: 'var(--text-sm)',
            color: 'var(--text-muted)',
            lineHeight: 1.6,
            wordBreak: 'break-word',
          }}>
            {registro.mensaje}
          </div>
          <div style={{
            fontFamily: 'var(--font-data)',
            fontSize: 'var(--text-xs)',
            color: 'var(--text-faint)',
          }}>
            Sesión iniciada como {user?.email}
          </div>
          <button
            onClick={logout}
            style={{
              alignSelf: 'flex-end',
              padding: '7px 16px',
              background: 'var(--accent-amber)',
              border: 'none',
              borderRadius: 8,
              cursor: 'pointer',
              fontFamily: 'var(--font-ui)',
              fontWeight: 600,
              fontSize: 'var(--text-sm)',
              color: 'white',
            }}
          >
            Cerrar sesión
          </button>
        </div>
      </PantallaCentrada>
    );
  }

  return children;
}
