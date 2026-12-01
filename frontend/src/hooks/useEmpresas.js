import { useState, useEffect, useCallback } from 'react';
import { apiDelete, apiGet, apiPost, apiPut } from '../lib/apiClient';
import { useRefreshKey } from './RefreshKeyContext';

// GET/POST/PUT/DELETE /empresas, super_admin only in the backend (api_usuarios/handler.py).
// DELETE only works on an empty zone (no points or users; otherwise 409 with details);
// otherwise deactivate (PUT { activa: false }).
// `enabled` skips the fetch (and the expected 403) for non-super_admin roles; hooks
// are always called (React rules) but the effect does not fire the request if false.
export function useEmpresas(enabled = true) {
  const { key: globalKey } = useRefreshKey();
  const [localKey, setLocalKey] = useState(0);
  const [empresas, setEmpresas] = useState([]);
  const [loading, setLoading] = useState(enabled);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!enabled) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    apiGet('/empresas')
      .then(data => {
        if (!cancelled) {
          setEmpresas(Array.isArray(data) ? data : (data?.empresas ?? []));
          setLoading(false);
        }
      })
      .catch(err => {
        if (!cancelled) {
          setError(err.message);
          setLoading(false);
        }
      });
    return () => { cancelled = true; };
  }, [enabled, globalKey, localKey]);

  const refetch = useCallback(() => setLocalKey(k => k + 1), []);
  return { empresas, loading, error, refetch };
}

export function useGestionEmpresas(enabled = true) {
  const { empresas, loading, error, refetch } = useEmpresas(enabled);
  const [mutating, setMutating] = useState(false);
  const [mutError, setMutError] = useState(null);

  const crearEmpresa = useCallback(async (payload) => {
    setMutating(true);
    setMutError(null);
    try {
      const result = await apiPost('/empresas', payload);
      refetch();
      return result;
    } catch (err) {
      setMutError(err.message);
      throw err;
    } finally {
      setMutating(false);
    }
  }, [refetch]);

  // payload accepts { nombre } and/or { activa }; the backend (PUT /empresas/{id_empresa})
  // updates only the fields present.
  const editarEmpresa = useCallback(async (idEmpresa, payload) => {
    setMutating(true);
    setMutError(null);
    try {
      const result = await apiPut(`/empresas/${idEmpresa}`, payload);
      refetch();
      return result;
    } catch (err) {
      setMutError(err.message);
      throw err;
    } finally {
      setMutating(false);
    }
  }, [refetch]);

  // Does not store the error in `mutError` (the table banner): the caller shows it in
  // its dialog, where the 409 explains what is missing before deleting.
  const eliminarEmpresa = useCallback(async (idEmpresa) => {
    setMutating(true);
    try {
      const result = await apiDelete(`/empresas/${idEmpresa}`);
      refetch();
      return result;
    } finally {
      setMutating(false);
    }
  }, [refetch]);

  return { empresas, loading, error, mutating, mutError, crearEmpresa, editarEmpresa, eliminarEmpresa, refetch };
}
