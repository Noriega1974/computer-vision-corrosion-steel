import React, { useCallback, useEffect, useRef, useState } from 'react';
import { IconoAgregar, IconoEnfocar, IconoQuitar } from './Iconos';
import { ZOOM_MAX, ZOOM_MIN, VISTA_INICIAL, desplazar, factorRueda, limitarVista, zoomEnPunto } from '../lib/zoomPan';

const PASO_BOTON = 1.5;

const botonStyle = {
  width: 30, height: 30, display: 'flex', alignItems: 'center', justifyContent: 'center',
  background: 'var(--bg-card-solid)', color: 'var(--text-secondary)',
  border: '1px solid var(--border)', cursor: 'pointer', padding: 0,
};

/**
 * Zoom and pan frame for the measurement photo.
 *
 * Content (photo + masks + plate outline) lives in ONE layer that receives the
 * `transform`, so everything zooms together and never misaligns.
 *  - + / − / reset buttons (same look as the map controls).
 *  - Ctrl + wheel (or trackpad pinch) zooms toward the cursor; the wheel alone keeps
 *    scrolling the page. With `ruedaSinCtrl` (modal viewers, no page to scroll) the
 *    wheel alone zooms.
 *  - When zoomed, dragging with mouse or finger pans; two fingers pinch.
 *
 * Controlled: `vista` and `onVista` are held by the caller so the zoom level survives
 * switching between the Original and Segmentación tabs.
 * `children` receives the current zoom (function) or is passed as is.
 */
export default function ZoomPan({ vista, onVista, style, children, ruedaSinCtrl = false }) {
  const marcoRef = useRef(null);
  const [tam, setTam] = useState({ W: 0, H: 0 });
  const [arrastrando, setArrastrando] = useState(false);
  const punteros = useRef(new Map());   // pointerId -> {x, y} (screen coordinates)
  const gesto = useRef(null);           // pinch: initial distance
  const vistaRef = useRef(vista);
  const v = tam.W ? limitarVista(vista, tam.W, tam.H) : vista;
  vistaRef.current = v;

  useEffect(() => {
    const el = marcoRef.current;
    if (!el) return undefined;
    const medir = () => setTam({ W: el.clientWidth, H: el.clientHeight });
    medir();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(medir) : null;
    ro?.observe(el);
    return () => ro?.disconnect();
  }, []);

  const aplicar = useCallback((fn) => onVista(fn(vistaRef.current)), [onVista]);

  // Ctrl + wheel: NON-passive listener so the page zoom can be cancelled.
  // Without Ctrl nothing happens and the page keeps scrolling (except `ruedaSinCtrl`).
  useEffect(() => {
    const el = marcoRef.current;
    if (!el) return undefined;
    const onWheel = (e) => {
      if (!ruedaSinCtrl && !e.ctrlKey) return;
      e.preventDefault();
      const r = el.getBoundingClientRect();
      aplicar(a => zoomEnPunto(a, factorRueda(e.deltaY, e.deltaMode), e.clientX - r.left, e.clientY - r.top, el.clientWidth, el.clientHeight));
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, [aplicar, ruedaSinCtrl]);

  const centro = () => ({ x: tam.W / 2, y: tam.H / 2 });
  const zoomBoton = (factor) => {
    const c = centro();
    aplicar(a => zoomEnPunto(a, factor, c.x, c.y, tam.W, tam.H));
  };

  const onPointerDown = (e) => {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    punteros.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    e.currentTarget.setPointerCapture?.(e.pointerId);
    if (punteros.current.size === 2) {
      const [a, b] = [...punteros.current.values()];
      gesto.current = Math.hypot(a.x - b.x, a.y - b.y) || 1;
    }
    if (vistaRef.current.z > ZOOM_MIN) setArrastrando(true);
  };

  const onPointerMove = (e) => {
    const previo = punteros.current.get(e.pointerId);
    if (!previo) return;
    const actual = { x: e.clientX, y: e.clientY };
    punteros.current.set(e.pointerId, actual);
    const r = marcoRef.current.getBoundingClientRect();
    if (punteros.current.size >= 2) {
      const [a, b] = [...punteros.current.values()];
      const dist = Math.hypot(a.x - b.x, a.y - b.y) || 1;
      // With no reference (e.g. after lifting a third finger) only the base is taken.
      const factor = gesto.current ? dist / gesto.current : 1;
      gesto.current = dist;
      const cx = (a.x + b.x) / 2 - r.left, cy = (a.y + b.y) / 2 - r.top;
      aplicar(s => zoomEnPunto(s, factor, cx, cy, tam.W, tam.H));
    } else if (vistaRef.current.z > ZOOM_MIN) {
      aplicar(s => desplazar(s, actual.x - previo.x, actual.y - previo.y, tam.W, tam.H));
    }
  };

  const soltar = (e) => {
    punteros.current.delete(e.pointerId);
    // If two or more fingers remain, the reference distance is taken from them.
    const quedan = [...punteros.current.values()];
    gesto.current = quedan.length >= 2
      ? Math.hypot(quedan[0].x - quedan[1].x, quedan[0].y - quedan[1].y) || 1
      : null;
    if (punteros.current.size === 0) setArrastrando(false);
  };

  const sinGesto = (e) => e.stopPropagation();  // buttons do not start a drag
  const puedeAcercar = v.z < ZOOM_MAX - 1e-6;
  const puedeAlejar = v.z > ZOOM_MIN + 1e-6;

  return (
    <div
      ref={marcoRef}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={soltar}
      onPointerCancel={soltar}
      style={{
        ...style,
        // When zoomed a finger drags the photo; unzoomed the page keeps scrolling.
        touchAction: v.z > ZOOM_MIN ? 'none' : 'pan-y',
        cursor: v.z > ZOOM_MIN ? (arrastrando ? 'grabbing' : 'grab') : 'default',
        userSelect: 'none',
      }}
    >
      <div style={{
        position: 'absolute', inset: 0, transformOrigin: '0 0',
        transform: `translate(${v.x}px, ${v.y}px) scale(${v.z})`,
        willChange: v.z > 1 ? 'transform' : undefined,
      }}>
        {typeof children === 'function' ? children(v.z) : children}
      </div>

      <div
        onPointerDown={sinGesto}
        style={{ position: 'absolute', top: 8, right: 8, display: 'flex', flexDirection: 'column', borderRadius: 6, overflow: 'hidden', boxShadow: 'var(--shadow-md)' }}
      >
        <button type="button" aria-label="Acercar" title={ruedaSinCtrl ? 'Acercar (rueda del mouse)' : 'Acercar (Ctrl + rueda)'} disabled={!puedeAcercar}
          onClick={() => zoomBoton(PASO_BOTON)} style={{ ...botonStyle, opacity: puedeAcercar ? 1 : 0.5, cursor: puedeAcercar ? 'pointer' : 'not-allowed' }}>
          <IconoAgregar size={16} />
        </button>
        <button type="button" aria-label="Alejar" title="Alejar" disabled={!puedeAlejar}
          onClick={() => zoomBoton(1 / PASO_BOTON)} style={{ ...botonStyle, borderTop: 'none', opacity: puedeAlejar ? 1 : 0.5, cursor: puedeAlejar ? 'pointer' : 'not-allowed' }}>
          <IconoQuitar size={16} />
        </button>
        <button type="button" aria-label="Restablecer zoom" title="Restablecer zoom" disabled={!puedeAlejar}
          onClick={() => onVista(VISTA_INICIAL)} style={{ ...botonStyle, borderTop: 'none', opacity: puedeAlejar ? 1 : 0.5, cursor: puedeAlejar ? 'pointer' : 'not-allowed' }}>
          <IconoEnfocar size={16} />
        </button>
      </div>

      {v.z === ZOOM_MIN && (
        <div aria-hidden="true" style={{
          position: 'absolute', left: 8, bottom: 8, pointerEvents: 'none',
          padding: '3px 8px', borderRadius: 999, fontFamily: 'var(--font-ui)', fontSize: 11,
          background: 'var(--bg-card-solid)', color: 'var(--text-muted)', border: '1px solid var(--border)',
        }}>
          {ruedaSinCtrl ? 'Rueda para acercar' : 'Ctrl + rueda para acercar'}
        </div>
      )}
    </div>
  );
}
