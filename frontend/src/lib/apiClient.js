import { fetchAuthSession } from 'aws-amplify/auth';
import { parseNumericStrings } from './numericStrings.js';
import { esSesionExpirada } from './sesionExpirada.js';

const BASE_URL = import.meta.env.VITE_API_URL || '';

// Current Cognito idToken, injected in every request
async function getIdToken() {
  const session = await fetchAuthSession();
  return session.tokens?.idToken?.toString();
}

const MENSAJE_SESION_EXPIRADA = 'Sesión expirada. Por favor vuelve a iniciar sesión.';

function errorSesionExpirada() {
  window.dispatchEvent(new CustomEvent('auth:unauthorized'));
  const err = new Error(MENSAJE_SESION_EXPIRADA);
  err.status = 401;
  return err;
}

// true / false when Amplify can tell whether a valid idToken exists; undefined when it
// cannot be determined (then the plain network error is kept).
async function hayTokenVigente() {
  try {
    const session = await fetchAuthSession();
    return Boolean(session.tokens?.idToken);
  } catch {
    return undefined;
  }
}

// fetch throws TypeError ("Failed to fetch") when there is no readable response
// (offline, server down, CORS). API Gateway answers 401/504 without CORS headers,
// which the browser also reports this way: if no valid session remains, it is an
// expired session, not a connection problem. Otherwise translated to a friendly message;
// HTTP errors follow the normal path.
async function fetchConRedLegible(url, options) {
  try {
    return await fetch(url, options);
  } catch (e) {
    if (e instanceof TypeError) {
      // Offline: it is a connection problem, never an expired session.
      const sinConexion = typeof navigator !== 'undefined' && navigator.onLine === false;
      if (!sinConexion && esSesionExpirada({ errorDeRed: true, haySesion: await hayTokenVigente() })) {
        throw errorSesionExpirada();
      }
      throw new Error('No se pudo conectar con el servidor. Revisa tu conexión a internet e inténtalo de nuevo.');
    }
    throw e;
  }
}

// User-facing message when the backend sends no `error`/`message`.
function mensajeAmigable(status) {
  if (status === 403) return 'No tienes permiso para hacer esto. Si crees que es un error, contacta a un administrador.';
  if (status === 404) return 'No encontramos lo que buscas. Puede que se haya eliminado.';
  if (status === 413) return 'La foto es demasiado grande. Prueba con una de menor tamaño.';
  if (status === 429) return 'Hay demasiadas solicitudes. Espera unos segundos e inténtalo de nuevo.';
  if (status >= 500 && status <= 503) return 'El servidor tuvo un problema. Inténtalo de nuevo en unos minutos.';
  if (status === 504) return 'El servidor tardó demasiado en responder. Inténtalo de nuevo.';
  return 'Ocurrió un error inesperado. Inténtalo de nuevo.';
}

// In the backend "bloque" always means Punto in the UI. Only the whole word is
// replaced, preserving case.
function bloqueAPunto(texto) {
  return texto.replace(/\bbloque(s?)(?![\p{L}\d_])/giu, (m, plural) => {
    const base = m.slice(0, 6);
    const punto = base === base.toUpperCase() ? 'PUNTO' : base[0] === base[0].toUpperCase() ? 'Punto' : 'punto';
    return plural ? (punto === 'PUNTO' ? 'PUNTOS' : punto + 's') : punto;
  });
}

async function request(method, path, body) {
  const token = await getIdToken();

  const options = {
    method,
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
  };

  if (body !== undefined) {
    options.body = JSON.stringify(body);
  }

  const res = await fetchConRedLegible(`${BASE_URL}${path}`, options);

  // 401 → global event so AuthContext forces logout
  if (esSesionExpirada({ status: res.status })) {
    throw errorSesionExpirada();
  }

  if (!res.ok) {
    // Friendly fallback by status, used only when the backend sends no message.
    let message = mensajeAmigable(res.status);
    try {
      const errBody = await res.json();
      // The backend returns {"error": "..."} on every endpoint; "message" is a fallback.
      if (errBody.error) message = bloqueAPunto(String(errBody.error));
      else if (errBody.message) message = bloqueAPunto(String(errBody.message));
    } catch { /* no JSON body */ }
    // `status` travels in the error so callers can tell a 403 (no permission/record)
    // from a 500 or a network failure without parsing the message.
    const err = new Error(message);
    err.status = res.status;
    throw err;
  }

  // 204 No Content has no body
  if (res.status === 204) return null;

  return res.json().then(parseNumericStrings);
}

// Dedup of concurrent GETs: simultaneous calls for the same URL share ONE promise
// instead of firing new fetches. No TTL or persistent cache: the entry is removed as
// soon as the promise settles, so it never serves stale data. Never applied to
// POST/PUT/PATCH/DELETE (mutations must not be deduplicated).
const getsEnVuelo = new Map();

export const apiGet = (path) => {
  if (getsEnVuelo.has(path)) {
    return getsEnVuelo.get(path);
  }
  const promesa = request('GET', path).finally(() => {
    getsEnVuelo.delete(path);
  });
  getsEnVuelo.set(path, promesa);
  return promesa;
};
export const apiPost = (path, body) => request('POST', path, body);
export const apiPut = (path, body) => request('PUT', path, body);
export const apiPatch = (path, body) => request('PATCH', path, body);
export const apiDelete = (path) => request('DELETE', path);

// Uploads a file to S3 with a presigned POST ({url, fields} from POST
// /medicion/upload-url). S3 requires the fields first and the file LAST; Content-Type
// is not set by hand (the browser builds the multipart). `onProgress(fraction)` is
// optional (0..1): fetch exposes no upload progress, so with a callback XMLHttpRequest
// is used; without it the plain fetch path is unchanged.
export async function apiSubirS3({ url, fields }, file, onProgress, signal) {
  const form = new FormData();
  Object.entries(fields).forEach(([k, v]) => form.append(k, v));
  form.append('file', file);

  const errorHttp = (status) => {
    const err = new Error(`No se pudo subir la foto (error ${status}). Inténtalo de nuevo.`);
    err.status = status;
    return err;
  };

  if (typeof onProgress !== 'function') {
    const res = await fetchConRedLegible(url, { method: 'POST', body: form, signal });
    if (!res.ok) throw errorHttp(res.status);
    return;
  }

  await new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', url);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && e.total > 0) onProgress(e.loaded / e.total);
    };
    xhr.onload = () => {
      // Same success criterion as fetch's `res.ok` (2xx).
      if (xhr.status >= 200 && xhr.status < 300) resolve();
      else reject(errorHttp(xhr.status));
    };
    // Same message fetch produces for unreadable responses (network, CORS).
    xhr.onerror = () => reject(new Error('No se pudo conectar con el servidor. Revisa tu conexión a internet e inténtalo de nuevo.'));
    // Cancelling (logout) aborts the transfer; the caller ignores the outcome.
    xhr.onabort = () => reject(new Error('Subida cancelada.'));
    if (signal?.aborted) { reject(new Error('Subida cancelada.')); return; }
    signal?.addEventListener('abort', () => xhr.abort(), { once: true });
    xhr.send(form);
  });
}
