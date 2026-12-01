import { useCallback, useState } from 'react';
import { apiPost } from '../lib/apiClient';
import { useRefreshKey } from './RefreshKeyContext';

// POST /mediciones/lote/eliminar, /mover y /renombrar (api_mediciones).
// The backend accepts up to 100 per request and answers 200 with a per-item result:
// { ok: [id_medicion], error: [{ id_medicion, motivo }] }. Here the selection is split
// into batches of 100 and results are merged; if a whole batch fails (403, network)
// all its measurements are marked as errors.
const TANDA = 100;

async function enTandas(ruta, items, extra) {
  const ok = [];
  const error = [];
  for (let i = 0; i < items.length; i += TANDA) {
    const tanda = items.slice(i, i + TANDA);
    try {
      const data = await apiPost(ruta, { items: tanda, ...extra });
      ok.push(...(data?.ok ?? []));
      error.push(...(data?.error ?? []));
    } catch (err) {
      const motivo = err.message || 'No se pudo completar la acción';
      error.push(...tanda.map(t => ({ id_medicion: t.id_medicion, motivo })));
    }
  }
  return { ok, error };
}

// items: [{ id_punto, id_medicion }]. After each action it invalidates every screen's
// data (RefreshKeyContext) so they reflect the change.
export function useAccionesLote() {
  const { invalidate } = useRefreshKey();
  const [procesando, setProcesando] = useState(false);

  const ejecutar = useCallback(async (ruta, items, extra) => {
    setProcesando(true);
    try {
      return await enTandas(ruta, items, extra);
    } finally {
      setProcesando(false);
      invalidate();
    }
  }, [invalidate]);

  const eliminar = useCallback((items) => ejecutar('/mediciones/lote/eliminar', items), [ejecutar]);
  const mover = useCallback(
    (items, destinoBloqueId) => ejecutar('/mediciones/lote/mover', items, { destino_bloque_id: destinoBloqueId }),
    [ejecutar],
  );

  const renombrar = useCallback(
    (items, nombre) => ejecutar('/mediciones/lote/renombrar', items, { nombre }),
    [ejecutar],
  );

  return { eliminar, mover, renombrar, procesando };
}
