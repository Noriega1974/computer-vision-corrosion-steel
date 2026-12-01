import React, { useEffect, useRef, useState } from 'react';
import { useBloques } from '../hooks/useBloques';
import { useMediciones, LIMITE_DASHBOARD } from '../hooks/useMediciones';
import { useEmpresas } from '../hooks/useEmpresas';
import { useUsuarioPerfil } from '../hooks/useUsuario';
import { useAuth } from '../auth/AuthContext';
import Skeleton from './Skeleton';
import { ultimaMedicionPorPunto } from '../lib/mediciones';
import NivelInfo from './NivelInfo';
import {
  NIVELES,
  nivelColor,
  nivelLabel,
} from '../lib/statusUtils';

// Builds {id_bloque → latest corrosion level}; each measurement carries `bloque_id`.
function buildNivelMap(mediciones) {
  const map = {};

  // Latest medicion per punto by timestamp; a null level is left out so the
  // marker falls back to the neutral color instead of reading as "no corrosion".
  ultimaMedicionPorPunto(mediciones).forEach((m, bloqueId) => {
    if (m.nivel_corrosion != null) map[bloqueId] = m.nivel_corrosion;
  });

  return map;
}

// World-fixed pin size: the base size is small and scales geometrically with zoom
// (clamped between MIN/MAX_ESCALA) so pins neither vanish when zoomed out nor
// cover the map when zoomed in.
const ZOOM_BASE = 6; // initial map zoom, where the scale is 1x
const FACTOR_POR_NIVEL = 1.10;
const MIN_ESCALA = 0.6;
const MAX_ESCALA = 1.35;
// Base dot diameter (px) at ZOOM_BASE.
const TAMANO_BASE = 12;
const TAMANO_BASE_SELECCIONADO = 16;

function escalaParaZoom(zoom) {
  const cruda = Math.pow(FACTOR_POR_NIVEL, zoom - ZOOM_BASE);
  return Math.min(MAX_ESCALA, Math.max(MIN_ESCALA, cruda));
}

function escapeHtml(valor) {
  return String(valor ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

// Initial center and zoom (Universidad del Norte, Barranquilla).
const VISTA_INICIAL = { centro: [11.0190, -74.8503], zoom: 17 };

export default function ColombiaMap({
  selectedPunto,
  onSelectPunto,
  selectedZona,
}) {
  const {
    bloques: puntos,
    loading: loadingPuntos
  } = useBloques();

  const { mediciones } = useMediciones(LIMITE_DASHBOARD, { resumen: true });

  // Company zones (polygons outlining their area). super_admin gets all from GET
  // /empresas; other roles cannot call it, so a one-company array is built from the
  // own zone in GET /usuarios/me (`empresa_zonas`), with the same {nombre, zonas}
  // shape so the drawing effect below needs no special case.
  const { user } = useAuth();
  const esSuperAdmin = user?.groups?.includes('super_admin');
  const { empresas: empresasTodas } = useEmpresas(esSuperAdmin);
  const { perfil } = useUsuarioPerfil();

  const empresas = esSuperAdmin
    ? empresasTodas
    : (perfil?.empresa_zonas?.length
        ? [{ id_empresa: 'propia', nombre: perfil.empresa_nombre, zonas: perfil.empresa_zonas }]
        : []);

  const mapRef = useRef(null);
  const mapInstanceRef = useRef(null);
  const markersRef = useRef([]);
  const zonasRef = useRef([]);

  // Current zoom level, used to rescale pins (see escalaParaZoom).
  const [zoom, setZoom] = useState(VISTA_INICIAL.zoom);

  // Initialize the Leaflet map once
  useEffect(() => {
    if (mapInstanceRef.current) return;

    const L = window.L;
    if (!L) return;

    const map = L.map(mapRef.current, {
      // Initial view: Universidad del Norte campus, where the project's points are.
      center: VISTA_INICIAL.centro,
      zoom: VISTA_INICIAL.zoom,
      zoomControl: true,
      attributionControl: true,
      scrollWheelZoom: true,
    });

    L.tileLayer(
      'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
      {
        attribution: '© OpenStreetMap contributors',
        maxZoom: 18,
      }
    ).addTo(map);

    map.on('zoomend', () => setZoom(map.getZoom()));

    mapInstanceRef.current = map;

    // Make Leaflet recalculate the container size to avoid gray areas
    const invalidateTimer = setTimeout(() => {
      map.invalidateSize();
    }, 250);

    let resizeObserver = null;
    if (window.ResizeObserver && mapRef.current) {
      resizeObserver = new ResizeObserver(() => {
        map.invalidateSize();
      });
      resizeObserver.observe(mapRef.current);
    }

    return () => {
      clearTimeout(invalidateTimer);
      if (resizeObserver) resizeObserver.disconnect();
      map.remove();
      mapInstanceRef.current = null;
      markersRef.current = [];
      zonasRef.current = [];
    };
  }, []);

  // Update markers
  useEffect(() => {
    const L = window.L;

    if (!L || !mapInstanceRef.current) return;

    markersRef.current.forEach(marker => marker.remove());
    markersRef.current = [];

    if (puntos.length === 0) return;

    const nivelMap = buildNivelMap(mediciones);

    puntos.forEach(punto => {
      const lat = punto.coordenadas?.lat;
      const lng = punto.coordenadas?.lng;

      if (lat == null || lng == null) return;
      if (!Number.isFinite(Number(lat)) || !Number.isFinite(Number(lng))) return;

      const nivel = nivelMap[punto.id_bloque] ?? -1;

      const color =
        nivel >= 0
          ? nivelColor(nivel)
          : '#64748b';

      const isSelected =
        selectedPunto?.id_bloque === punto.id_bloque;

      const isCritical = nivel === 3;
      // Critical rings pulse 3 times then rest as a static ring; no pulse if reduced motion.
      const reducedMotion =
        typeof window !== 'undefined' &&
        window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

      // Clean geospatial dot marker; size scales with zoom (see escalaParaZoom),
      // clamped by MIN/MAX_ESCALA.
      const escala = escalaParaZoom(zoom);
      const dotSize = Math.round((isSelected ? TAMANO_BASE_SELECCIONADO : TAMANO_BASE) * escala);
      const wrapperSize = dotSize * 2;

      const iconHtml = `
        <div style="
          position:relative;
          width:${wrapperSize}px;
          height:${wrapperSize}px;
          display:flex;
          align-items:center;
          justify-content:center;
          cursor:pointer;
        ">
          ${
            isCritical
              ? `
                <div style="
                  position:absolute;
                  inset:2px;
                  border-radius:50%;
                  border:2px solid ${color};
                  ${reducedMotion ? '' : 'animation:ping-ring 1.4s ease-out 3;'}
                "></div>
              `
              : ''
          }
          <div style="
            width:${dotSize}px;
            height:${dotSize}px;
            border-radius:50%;
            background:${color};
            border:${isSelected ? 3 : 2}px solid #ffffff;
            box-shadow:0 1px 4px rgba(0,0,0,0.4), 0 0 ${isSelected ? 10 : 4}px ${color}80;
            transition:transform var(--dur-fast) var(--ease-out);
          "></div>
        </div>
      `;

      const icon = L.divIcon({
        html: iconHtml,
        className: 'leaflet-dot-marker',
        iconSize: [wrapperSize, wrapperSize],
        iconAnchor: [wrapperSize / 2, wrapperSize / 2],
      });

      const nivelStr =
        nivel >= 0
          ? nivelLabel(nivel)
          : 'Sin mediciones';

      const ciudad =
        punto.ciudad ?? 'Ubicación registrada';

      const tooltipHtml = `
        <div style="
          background:#0d1419;
          border:1px solid ${color}60;
          padding:10px 14px;
          min-width:180px;
          font-family:monospace;
          font-size:11px;
        ">

          <div style="
            color:${color};
            font-weight:700;
            font-size:13px;
            margin-bottom:4px;
          ">
            ${escapeHtml(punto.nombre || 'Punto sin nombre')}
          </div>

          <div style="
            color:#7a9ab5;
            font-size:11px;
            letter-spacing:0.1em;
            margin-bottom:8px;
          ">
            ${escapeHtml(ciudad)}
          </div>

          <div style="
            display:flex;
            justify-content:space-between;
            color:#e2eaf2;
          ">
            <span>Estado:</span>
            <span style="color:${color}">
              ${escapeHtml(nivelStr)}
            </span>
          </div>

          <div style="
            display:flex;
            justify-content:space-between;
            color:#e2eaf2;
            margin-top:4px;
          ">
            <span>Estructura:</span>
            <span>
              ${escapeHtml(punto.tipo_estructura ?? 'Sin dato')}
            </span>
          </div>

        </div>
      `;

      const marker = L.marker(
        [lat, lng],
        { icon }
      )
        .addTo(mapInstanceRef.current)
        .on('click', () => onSelectPunto(punto));

      marker.bindTooltip(
        L.tooltip({
          direction: 'top',
          offset: [0, -24],
          className: 'custom-tooltip',
          permanent: false,
        }).setContent(tooltipHtml)
      );

      markersRef.current.push(marker);
    });

  }, [
    puntos,
    mediciones,
    selectedPunto,
    onSelectPunto,
    zoom
  ]);

  // Company zones: one polygon per {puntos: [{lat,lng}, ...]} in `empresas[].zonas`;
  // no pin, just the area with a tooltip showing the company name on hover.
  useEffect(() => {
    const L = window.L;
    if (!L || !mapInstanceRef.current) return;

    zonasRef.current.forEach(poligono => poligono.remove());
    zonasRef.current = [];

    empresas.forEach(empresa => {
      (empresa.zonas ?? []).forEach(zona => {
        if (!Array.isArray(zona?.puntos) || zona.puntos.length < 3) return;

        const poligono = L.polygon(zona.puntos.map(p => [p.lat, p.lng]), {
          color: '#00b9ff',
          weight: 1.5,
          fillColor: '#00b9ff',
          fillOpacity: 0.06,
        }).addTo(mapInstanceRef.current);

        poligono.bindTooltip(empresa.nombre, { sticky: true });

        zonasRef.current.push(poligono);
      });
    });
  }, [empresas]);

  // Fly to the selected location
  useEffect(() => {
    const lat = selectedPunto?.coordenadas?.lat;
    const lng = selectedPunto?.coordenadas?.lng;

    if (
      !mapInstanceRef.current ||
      lat == null ||
      lng == null
    ) {
      return;
    }

    mapInstanceRef.current.flyTo(
      [lat, lng],
      Math.max(mapInstanceRef.current.getZoom(), 17),
      { duration: 0.8 }
    );
  }, [selectedPunto]);

  // Center on an affiliation picked from the list, framing ALL its zones together.
  useEffect(() => {
    const L = window.L;
    const zonas = selectedZona?.zonas ?? [];
    if (!L || !mapInstanceRef.current || zonas.length === 0) return;
    const poligonos = zonas
      .filter(z => z.puntos?.length >= 3)
      .map(z => L.polygon(z.puntos.map(p => [p.lat, p.lng])));
    if (poligonos.length === 0) return;
    const bounds = L.featureGroup(poligonos).getBounds();
    mapInstanceRef.current.flyToBounds(bounds, { padding: [40, 40], duration: 0.8 });
  }, [selectedZona]);

  const puntosCount = puntos.length;
  // The "no locations" notice only shows when there is also no zone to display.
  const hayZonas = empresas.some(e => (e.zonas ?? []).length > 0);

  return (
    <div
      style={{
        background: 'var(--bg-card)',
        border: '1px solid var(--border)',
        display: 'flex',
        flexDirection: 'column',
        height: '100%',
      }}
    >

      {/* Level legend */}
      <div
        style={{
          padding: '8px 14px',
          borderBottom: '1px solid var(--border)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 'var(--space-2)',
          flexShrink: 0,
        }}
      >
        <div
          style={{
            fontSize: 'var(--text-3xs)',
            color: 'var(--text-muted)',
            fontFamily: 'var(--font-data)',
            letterSpacing: '0.08em',
          }}
        >
          {loadingPuntos
            ? <Skeleton width={110} height="1em" radius={3} />
            : `${puntosCount} ${puntosCount === 1 ? 'PUNTO REGISTRADO' : 'PUNTOS REGISTRADOS'}`
          }
        </div>

        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            gap: 'var(--space-2)',
          }}
        >
          {NIVELES.map((_, n) => ({ color: nivelColor(n), label: nivelLabel(n) })).map(({ color, label }) => (
            <div
              key={label}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 'var(--space-1)',
                fontSize: 11,
                color,
                letterSpacing: '0.1em',
              }}
            >
              <div
                style={{
                  width: 7,
                  height: 7,
                  borderRadius: '50%',
                  background: color,
                  flexShrink: 0,
                }}
              />
              {label.toUpperCase()}
            </div>
          ))}

          <NivelInfo />
        </div>
      </div>

      {/* Map */}
      <div
        style={{
          flex: 1,
          minHeight: 0,
          position: 'relative'
        }}
      >

        <div
          ref={mapRef}
          style={{
            width: '100%',
            height: '100%'
          }}
        />

        {!loadingPuntos && puntosCount === 0 && !hayZonas && (
          <div
            style={{
              position: 'absolute',
              inset: 0,
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              background: 'var(--bg-inset)',
              gap: 'var(--space-2-5)',
              zIndex: 500,
            }}
          >

            <svg
              width="40"
              height="40"
              viewBox="0 0 24 24"
              fill="none"
              opacity="0.3"
            >
              <path
                d="M12 2C8.13 2 5 5.13 5 9c0 5.25 7 13 7 13s7-7.75 7-13c0-3.87-3.13-7-7-7z"
                stroke="var(--text-muted)"
                strokeWidth="1.5"
              />
            </svg>

            <div
              style={{
                fontFamily: 'var(--font-data)',
                fontSize: 'var(--text-2xs)',
                color: 'var(--text-muted)',
                letterSpacing: '0.1em',
                textAlign: 'center'
              }}
            >
              Sin ubicaciones registradas.
              <br />
              Sube tu primera medición.
            </div>

          </div>
        )}

      </div>

    </div>
  );
}