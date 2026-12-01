import { useState, useEffect, useCallback, useRef } from 'react';
import { apiGet, apiPost, apiPut, apiDelete } from '../lib/apiClient';
import { useRefreshKey } from './RefreshKeyContext';

// GET/POST /bloques and PUT/DELETE /bloques/{id_bloque} (same Lambda as /puntos, see
// api_puntos handler.py). GET is open to any authenticated role: super_admin sees all
// (or filters with ?empresa_id=), others only their own company (scoped by the backend).
// POST/PUT/DELETE are admin/super_admin only.
//
// `enabled` skips the fetch for roles/views that do not need it (same pattern as
// useEmpresas). `empresaId` adds ?empresa_id=, which only matters for super_admin;
// used by the affiliation selector of the point form (BloqueForm in BloquesPage).
export function useBloques(enabled = true, empresaId) {
  const { key: globalKey } = useRefreshKey();
  const [localKey, setLocalKey] = useState(0);
  const [bloques, setBloques] = useState([]);
  const [loading, setLoading] = useState(enabled);
  const [error, setError] = useState(null);
  const prevEmpresaRef = useRef(empresaId);

  useEffect(() => {
    if (!enabled) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    // Stale-while-revalidate only for the same scope: a new empresa must not show the previous one's points.
    const scopeChanged = prevEmpresaRef.current !== empresaId;
    prevEmpresaRef.current = empresaId;
    if (scopeChanged) setBloques([]);
    if (scopeChanged || bloques.length === 0) {
      setLoading(true);
    }
    setError(null);
    const query = empresaId ? `?empresa_id=${encodeURIComponent(empresaId)}` : '';
    apiGet(`/bloques${query}`)
      .then(data => {
        if (!cancelled) {
          setBloques(Array.isArray(data) ? data : (data?.bloques ?? []));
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
  }, [enabled, empresaId, globalKey, localKey]);

  const refetch = useCallback(() => setLocalKey(k => k + 1), []);
  return { bloques, loading, error, refetch };
}

// Full CRUD for BloquesPage. Reuses useBloques with no company filter: super_admin
// sees every bloque of every affiliation (with an Empresa column), admin only their own.
export function useGestionBloques(enabled = true) {
  const { bloques, loading, error, refetch } = useBloques(enabled);
  const [mutating, setMutating] = useState(false);
  const [mutError, setMutError] = useState(null);

  const crearBloque = useCallback(async (payload) => {
    setMutating(true);
    setMutError(null);
    try {
      const result = await apiPost('/bloques', payload);
      refetch();
      return result;
    } catch (err) {
      setMutError(err.message);
      throw err;
    } finally {
      setMutating(false);
    }
  }, [refetch]);

  // payload accepts { nombre?, descripcion?, activo? }; the backend
  // (PUT /bloques/{id_bloque}) updates only the fields present.
  const editarBloque = useCallback(async (idBloque, payload) => {
    setMutating(true);
    setMutError(null);
    try {
      const result = await apiPut(`/bloques/${idBloque}`, payload);
      refetch();
      return result;
    } catch (err) {
      setMutError(err.message);
      throw err;
    } finally {
      setMutating(false);
    }
  }, [refetch]);

  // 409 if the bloque (punto) has measurements; the backend's message reaches mutError unchanged.
  const eliminarBloque = useCallback(async (idBloque) => {
    setMutating(true);
    setMutError(null);
    try {
      await apiDelete(`/bloques/${idBloque}`);
      refetch();
    } catch (err) {
      setMutError(err.message);
      throw err;
    } finally {
      setMutating(false);
    }
  }, [refetch]);

  return { bloques, loading, error, mutating, mutError, crearBloque, editarBloque, eliminarBloque, refetch };
}
