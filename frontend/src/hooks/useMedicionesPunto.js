import { useState, useEffect, useCallback, useRef } from 'react';
import { apiGet } from '../lib/apiClient';
import { useRefreshKey } from './RefreshKeyContext';

// `completo` returns up to 500 of the point's photos without masks or detections (a
// point's gallery page); by default the backend returns 50. `limite` (1-500) asks only
// for the N most recent (e.g. 1 for the latest measurement).
export function useMedicionesPunto(idPunto, { completo = false, limite = null } = {}) {
  const { key: globalKey } = useRefreshKey();
  const [localKey, setLocalKey] = useState(0);
  const [mediciones, setMediciones] = useState([]);
  const [loading, setLoading] = useState(Boolean(idPunto));
  const [error, setError] = useState(null);
  const idPuntoPrevio = useRef(idPunto);

  useEffect(() => {
    if (!idPunto) {
      idPuntoPrevio.current = idPunto;
      setMediciones([]);
      setLoading(false);
      return;
    }
    let cancelled = false;
    // If the point changed, the previous list belongs to another: clear it so foreign
    // measurements are not shown while the new ones load. A refresh of the same point
    // keeps the list to avoid flicker.
    const cambioDePunto = idPuntoPrevio.current !== idPunto;
    idPuntoPrevio.current = idPunto;
    if (cambioDePunto) {
      setMediciones([]);
      setLoading(true);
    } else if (mediciones.length === 0) {
      setLoading(true);
    }
    setError(null);
    apiGet(`/mediciones/${idPunto}${completo ? '?limite=500&resumen=1' : (limite ? `?limite=${limite}` : '')}`)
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
  }, [idPunto, completo, limite, globalKey, localKey]);

  const refetch = useCallback(() => setLocalKey(k => k + 1), []);
  return { mediciones, loading, error, refetch };
}
