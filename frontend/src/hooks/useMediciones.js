import { useState, useEffect, useCallback } from 'react';
import { apiGet } from '../lib/apiClient';
import { useRefreshKey } from './RefreshKeyContext';

// Dashboard requests the same set as the gallery (1000 most recent, without
// heavy fields) so both count the same measurements. apiGet dedupes identical
// concurrent GETs, so KPIBar, the timeline and ColombiaMap share one request.
export const LIMITE_DASHBOARD = 1000;

// `resumen` asks the backend to omit masks and detections (the gallery does not use
// them, so 1000 measurements fit in one response).
export function useMediciones(limit = 20, { resumen = false } = {}) {
  const { key: globalKey } = useRefreshKey();
  const [localKey, setLocalKey] = useState(0);
  const [mediciones, setMediciones] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    let cancelled = false;
    // Show the loading skeleton only with no cached data (stale-while-revalidate)
    if (mediciones.length === 0) {
      setLoading(true);
    }
    setError(null);
    apiGet(`/mediciones/recientes?limit=${limit}${resumen ? '&resumen=1' : ''}`)
      .then(data => {
        if (!cancelled) {
          setMediciones(data?.mediciones ?? []);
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
  }, [limit, resumen, globalKey, localKey]);

  const refetch = useCallback(() => setLocalKey(k => k + 1), []);
  return { mediciones, loading, error, refetch };
}
