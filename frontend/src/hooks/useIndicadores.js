import { useState, useEffect, useCallback } from 'react';
import { apiGet } from '../lib/apiClient';
import { useRefreshKey } from './RefreshKeyContext';

// Global indicators computed by the server (GET /indicadores). Only super_admin can
// scope by company (`empresaId`); the backend ignores it for others. Keeps previous data
// while reloading the SAME scope; on company change it discards them (never show another's).
export function useIndicadores(empresaId = null) {
  const { key: globalKey } = useRefreshKey();
  const [localKey, setLocalKey] = useState(0);
  // Data carries the scope it was requested with: if it differs from the current one
  // (company change) it is treated as absent from the first render.
  const [guardado, setGuardado] = useState({ empresaId, datos: null });
  const [loading, setLoading] = useState(true);
  const [errorGuardado, setErrorGuardado] = useState({ empresaId, mensaje: null });
  const vigente = guardado.empresaId === empresaId;
  const datos = vigente ? guardado.datos : null;
  const error = errorGuardado.empresaId === empresaId ? errorGuardado.mensaje : null;

  useEffect(() => {
    let cancelled = false;
    setErrorGuardado({ empresaId, mensaje: null });
    setLoading(true);
    const qs = empresaId ? `?empresa_id=${encodeURIComponent(empresaId)}` : '';
    apiGet(`/indicadores${qs}`)
      .then((data) => {
        if (cancelled) return;
        setGuardado({ empresaId, datos: data ?? null });
        setLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        // A failure never leaves another scope's data visible.
        setGuardado((g) => (g.empresaId === empresaId ? g : { empresaId, datos: null }));
        setErrorGuardado({ empresaId, mensaje: err.message || 'No se pudo cargar' });
        setLoading(false);
      });
    return () => { cancelled = true; };
  }, [empresaId, globalKey, localKey]);

  const refetch = useCallback(() => setLocalKey((k) => k + 1), []);
  return { datos, loading: loading || !vigente, error, refetch };
}
