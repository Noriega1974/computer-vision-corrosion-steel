import { useState, useEffect, useCallback } from 'react';
import { apiGet } from '../lib/apiClient';
import { useRefreshKey } from './RefreshKeyContext';

const SIN_ENCONTRAR = 'No encontramos esta medición. Puede que se haya eliminado.';

/**
 * Returns a single measurement with all its fields (masks included).
 *
 * With `idPunto` (gallery links carry it in `?punto=`) it is requested from
 * GET /mediciones/{id_punto}?id_medicion=..., which finds photos of any age.
 * Without it, or if that query fails or finds nothing, it is searched among the
 * 100 most recent (older or saved links).
 */
export function useMedicion(idMedicion, idPunto) {
  const { key: globalKey } = useRefreshKey();
  const [localKey, setLocalKey] = useState(0);
  const [estado, setEstado] = useState({ medicion: null, loading: true, error: null, noEncontrada: false });

  useEffect(() => {
    let cancelled = false;
    // Stale-while-revalidate only for the same measurement.
    setEstado(e => (e.medicion?.id_medicion === idMedicion ? e : { medicion: null, loading: true, error: null, noEncontrada: false }));

    async function cargar() {
      let medicion = null;
      let error = null;
      let noEncontrada = false;
      if (idPunto) {
        try {
          const data = await apiGet(
            `/mediciones/${encodeURIComponent(idPunto)}?id_medicion=${encodeURIComponent(idMedicion)}`
          );
          medicion = data?.mediciones?.find(m => m.id_medicion === idMedicion) ?? null;
        } catch { /* fall back to the recent ones */ }
      }
      if (!medicion) {
        try {
          const data = await apiGet('/mediciones/recientes?limit=100');
          medicion = data?.mediciones?.find(m => m.id_medicion === idMedicion) ?? null;
          if (!medicion) { error = SIN_ENCONTRAR; noEncontrada = true; }
        } catch (err) {
          error = err.message;
        }
      }
      if (!cancelled) setEstado({ medicion, loading: false, error: medicion ? null : error, noEncontrada: medicion ? false : noEncontrada });
    }
    cargar();
    return () => { cancelled = true; };
  }, [idMedicion, idPunto, globalKey, localKey]);

  const refetch = useCallback(() => setLocalKey(k => k + 1), []);
  // Replaces the shown measurement with one already fetched (e.g. after re-analysis).
  // sin otra consulta.
  const reemplazar = useCallback(m => setEstado(e => ({ ...e, medicion: m })), []);
  return { ...estado, refetch, reemplazar };
}
