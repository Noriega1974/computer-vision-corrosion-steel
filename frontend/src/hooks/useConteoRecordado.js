import { useEffect, useRef, useState } from 'react';

const PREFIJO = 'pixelrust:conteo:';
const MAXIMO = 12;

function leer(clave) {
  try {
    const n = parseInt(window.localStorage.getItem(PREFIJO + clave), 10);
    return Number.isFinite(n) && n >= 0 ? n : null;
  } catch {
    return null;
  }
}

function guardar(clave, n) {
  try {
    window.localStorage.setItem(PREFIJO + clave, String(n));
  } catch {
    // No storage (private mode, blocked): use the default value.
  }
}

/**
 * Number of skeletons to show while a list loads. It cannot be known before the
 * request, so the count from the last load of this same list (`clave`) is remembered.
 * First visit: `porDefecto`. Minimum 1, capped at 12 to avoid painting hundreds of blocks.
 */
export function useConteoRecordado(clave, items, loading, porDefecto = 3) {
  const [guardado, setGuardado] = useState(() => leer(clave));
  const largo = Array.isArray(items) ? items.length : 0;

  // Saved only after seeing a complete load of THIS key (loading true -> false), so the
  // previous list's count (on zone/point change) or a 0 from before the request starts
  // is never stored.
  const vioCarga = useRef(false);

  // La clave puede cambiar (otra zona, otro punto): releer.
  useEffect(() => {
    vioCarga.current = false;
    setGuardado(leer(clave));
  }, [clave]);

  useEffect(() => {
    if (loading) {
      vioCarga.current = true;
    } else if (vioCarga.current) {
      guardar(clave, largo);
    }
  }, [clave, loading, largo]);

  const base = guardado ?? porDefecto;
  return Math.min(Math.max(base, 1), MAXIMO);
}
