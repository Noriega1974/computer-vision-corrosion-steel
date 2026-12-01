import React, { createContext, useContext, useState, useEffect, useCallback, useRef } from 'react';
import {
  signIn,
  signOut,
  confirmSignIn,
  getCurrentUser,
  fetchAuthSession,
} from 'aws-amplify/auth';

import { marcarSesionExpirada, crearEjecutorUnico } from '../lib/sesionExpirada';

const AuthContext = createContext(null);

// Clears Amplify's stored tokens once, even if several 401s arrive together.
const cerrarSesionAmplify = crearEjecutorUnico(() => signOut());

// Readable Spanish messages for Cognito/Amplify error names. The raw English
// `err.message` is never shown: unknown errors get a generic Spanish message.
//   modo:     'email' | 'username' -- the login mode, so the text says "correo"
//             or "usuario" instead of always "email".
//   contexto: 'login' (default) | 'nueva' (new-password challenge) |
//             'cambio' (change password while signed in)
export function parseAuthError(err, { modo = 'email', contexto = 'login' } = {}) {
  const code = err?.name || err?.code || '';
  const identificador = modo === 'username' ? 'usuario' : 'correo';
  switch (code) {
    case 'NotAuthorizedException':
      if (contexto === 'cambio') return 'La contraseña actual no es correcta.';
      if (contexto === 'nueva') return 'La sesión venció. Vuelve a ingresar con tu contraseña temporal.';
      return `Credenciales inválidas. Verifica tu ${identificador} y contraseña.`;
    case 'UserNotFoundException':
      return `Credenciales inválidas. Verifica tu ${identificador} y contraseña.`;
    case 'UserNotConfirmedException':
      return 'Cuenta pendiente de confirmación. Contacta al administrador.';
    case 'PasswordResetRequiredException':
      return 'Se requiere restablecer la contraseña. Contacta al administrador.';
    case 'UserDisabledException':
      return 'Cuenta desactivada. Contacta al administrador.';
    case 'TooManyRequestsException':
    case 'LimitExceededException':
    case 'TooManyFailedAttemptsException':
      return 'Demasiados intentos. Intenta de nuevo en unos minutos.';
    case 'InvalidParameterException':
      if (contexto === 'login') return `Credenciales inválidas. Verifica tu ${identificador} y contraseña.`;
      // falls through
    case 'InvalidPasswordException':
      return 'La contraseña no cumple los requisitos: mínimo 8 caracteres, una mayúscula, una minúscula y un número.';
    case 'NetworkError':
      return 'No hay conexión con el servidor. Revisa tu internet e intenta de nuevo.';
    case 'PasoAdicionalRequerido':
      return 'Se requiere un paso adicional. Contacta al administrador.';
    default:
      return 'No se pudo completar la acción. Intenta de nuevo.';
  }
}

// Extracts sub, email, name and groups from the Cognito idToken
function buildUserFromSession(session) {
  const payload = session.tokens?.idToken?.payload || {};
  const sub = payload.sub || '';
  const groups = payload['cognito:groups'] || [];
  const email = payload.email || '';
  const name = payload.name || payload.given_name || email.split('@')[0];
  return { sub, email, name, groups };
}

// Initial route after authenticating or entering "/": the first time this account
// signs in on the browser (or after the initial password change) it goes to
// /que-es-pixelrust; afterwards straight to /dashboard.
export function obtenerRutaInicial(user, forzarBienvenida = false, marcarVista = true) {
  const id = user?.sub || user?.email || user?.name;
  if (!id) return '/dashboard';
  const key = `pixelrust:welcomed:${id}`;
  try {
    const yaVio = localStorage.getItem(key) === '1';
    if (forzarBienvenida || !yaVio) {
      if (marcarVista) localStorage.setItem(key, '1');
      return '/que-es-pixelrust';
    }
  } catch {
    if (forzarBienvenida) return '/que-es-pixelrust';
  }
  return '/dashboard';
}

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [isLoading, setIsLoading] = useState(true);

  // Check for an existing session on mount
  useEffect(() => {
    (async () => {
      try {
        await getCurrentUser(); // throws if there is no active session
        const session = await fetchAuthSession();
        setUser(buildUserFromSession(session));
      } catch {
        setUser(null);
      } finally {
        setIsLoading(false);
      }
    })();
  }, []);

  const userRef = useRef(null);
  userRef.current = user;

  // Listen for the 401 event emitted by apiClient: the session is gone, so clear the
  // Amplify tokens too and leave a flag so /login can explain what happened.
  useEffect(() => {
    const handler = () => {
      if (userRef.current) marcarSesionExpirada();
      setUser(null);
      cerrarSesionAmplify();
    };
    window.addEventListener('auth:unauthorized', handler);
    return () => window.removeEventListener('auth:unauthorized', handler);
  }, []);

  // `modo` ('email' | 'username') only shapes the error wording.
  const login = useCallback(async (email, password, modo = 'email') => {
    try {
      const result = await signIn({ username: email, password });

      // Cognito requires the user to set a password on first sign-in
      if (result.nextStep?.signInStep === 'CONFIRM_SIGN_IN_WITH_NEW_PASSWORD_REQUIRED') {
        return { needsNewPassword: true };
      }

      // Other unsupported challenges (MFA, etc.)
      if (result.nextStep?.signInStep !== 'DONE' && result.nextStep?.signInStep !== undefined) {
        throw Object.assign(new Error('additional step required'), { name: 'PasoAdicionalRequerido' });
      }

      const session = await fetchAuthSession();
      const userData = buildUserFromSession(session);
      setUser(userData);
      return userData;
    } catch (err) {
      throw new Error(parseAuthError(err, { modo }));
    }
  }, []);

  // Completes the NEW_PASSWORD_REQUIRED challenge with the user's chosen password
  const confirmNewPassword = useCallback(async (nuevaContraseña) => {
    try {
      await confirmSignIn({ challengeResponse: nuevaContraseña });
      const session = await fetchAuthSession();
      const userData = buildUserFromSession(session);
      setUser(userData);
      return userData;
    } catch (err) {
      throw new Error(parseAuthError(err, { contexto: 'nueva' }));
    }
  }, []);

  const logout = useCallback(async () => {
    try {
      await signOut();
    } finally {
      setUser(null);
    }
  }, []);

  return (
    <AuthContext.Provider value={{
      user,
      isAuthenticated: !!user,
      isLoading,
      login,
      logout,
      confirmNewPassword,
    }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth debe usarse dentro de AuthProvider');
  return ctx;
}
