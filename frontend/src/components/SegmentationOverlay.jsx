import React, { useEffect, useRef } from 'react';

/**
 * Draws a segmentation mask canvas over the measurement image.
 *
 * Props:
 *   @param {string} imagenUrl - base image URL
 *   @param {Array}  mascaras  - polygons of the detected areas:
 *                               [{ puntos: [{x, y}], color?: string, opacidad?: number }]
 *                               with x/y in [0, 1] relative to the image
 *   @param {Object} contorno  - (optional) plate outline { puntos: [{x, y}] } in [0, 1];
 *                               drawn as a green line over the polygons
 *   @param {number} zoom      - (optional) CSS zoom the parent applies to the whole box (ZoomPan);
 *                               the canvas is drawn at higher resolution with constant on-screen
 *                               stroke width, staying aligned with the photo
 *
 * TODO: the backend does not yet return per-pixel/polygon segmentation (only
 * nivel_corrosion, area_corroida_pct and confianza_promedio); wire it here when it does.
 */
export default function SegmentationOverlay({ imagenUrl, mascaras = [], contorno = null, boxStyle, imgStyle, zoom = 1 }) {
  const canvasRef = useRef(null);
  const imgRef = useRef(null);
  const zoomRef = useRef(zoom);
  const dibujarRef = useRef(null);
  zoomRef.current = zoom;

  useEffect(() => {
    const canvas = canvasRef.current;
    const img = imgRef.current;
    if (!canvas || !img) return;
    const puntosPlaca = contorno?.puntos ?? [];
    if (mascaras.length === 0 && puntosPlaca.length < 3) return;

    const draw = () => {
      if (!img.naturalWidth) return;
      // With object-fit: contain the visible image does not fill the box: compute the
      // real rectangle so [0, 1] polygons land on the image, not on the box.
      const boxW = img.clientWidth;
      const boxH = img.clientHeight;
      const escala = Math.min(boxW / img.naturalWidth, boxH / img.naturalHeight);
      const w = img.naturalWidth * escala;
      const h = img.naturalHeight * escala;
      const offX = (boxW - w) / 2;
      const offY = (boxH - h) / 2;

      // Canvas resolution grows with zoom in steps (1x, 2x, 4x, 8x) to avoid resizing
      // on every wheel tick, capped at 4096 px.
      const z = zoomRef.current;
      const escalon = z <= 1 ? 1 : z <= 2 ? 2 : z <= 4 ? 4 : 8;
      const k = Math.max(1, Math.min(escalon * (window.devicePixelRatio || 1), 4096 / Math.max(boxW, boxH)));
      const anchoPx = Math.round(boxW * k), altoPx = Math.round(boxH * k);
      if (canvas.width !== anchoPx || canvas.height !== altoPx) {
        canvas.width = anchoPx;
        canvas.height = altoPx;
      }
      const ctx = canvas.getContext('2d');
      ctx.setTransform(k, 0, 0, k, 0, 0);
      ctx.clearRect(0, 0, boxW, boxH);
      mascaras.forEach(({ puntos = [], color = '#dc2626', opacidad = 0.45 }) => {
        if (puntos.length < 3) return;
        ctx.beginPath();
        ctx.moveTo(offX + puntos[0].x * w, offY + puntos[0].y * h);
        puntos.slice(1).forEach(p => ctx.lineTo(offX + p.x * w, offY + p.y * h));
        ctx.closePath();
        ctx.fillStyle = color + Math.round(opacidad * 255).toString(16).padStart(2, '0');
        ctx.fill();
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.5 / z;
        ctx.stroke();
      });
      if (puntosPlaca.length >= 3) {
        ctx.beginPath();
        ctx.moveTo(offX + puntosPlaca[0].x * w, offY + puntosPlaca[0].y * h);
        puntosPlaca.slice(1).forEach(p => ctx.lineTo(offX + p.x * w, offY + p.y * h));
        ctx.closePath();
        ctx.strokeStyle = '#16a34a';
        ctx.lineWidth = 2.5 / z;
        ctx.stroke();
      }
    };

    dibujarRef.current = draw;
    if (img.complete && img.naturalWidth > 0) draw();
    img.addEventListener('load', draw);
    // The box is responsive: redraw when its size changes.
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(draw) : null;
    ro?.observe(img);
    return () => {
      dibujarRef.current = null;
      img.removeEventListener('load', draw);
      ro?.disconnect();
    };
  }, [mascaras, contorno]);

  // Redraw on zoom change (resolution and stroke width).
  useEffect(() => { dibujarRef.current?.(); }, [zoom]);

  if (!imagenUrl) return null;

  return (
    <div style={boxStyle ?? { position: 'relative', width: '100%' }}>
      <img
        ref={imgRef}
        src={imagenUrl}
        alt="Segmentación"
        draggable={false}
        style={imgStyle ?? { width: '100%', display: 'block', borderRadius: 8 }}
      />
      <canvas
        ref={canvasRef}
        style={{
          position: 'absolute', top: 0, left: 0,
          width: '100%', height: '100%',
          pointerEvents: 'none', borderRadius: 8,
        }}
      />
    </div>
  );
}
