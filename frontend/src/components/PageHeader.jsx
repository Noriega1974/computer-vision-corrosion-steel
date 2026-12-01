import React, { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { IconoLuna, IconoMenu, IconoSol } from './Iconos';
import { EVENTO_TITULO_DETALLE } from '../lib/tituloDetalle';

// Route-to-title map for the breadcrumb
const ROUTE_TITLES = {
  '/que-es-pixelrust': '¿Qué es PixelRust?',
  '/dashboard':    'Dashboard',
  '/upload':       'Nueva medición',
  '/galeria':      'Galería',
  '/puntos':       'Puntos',
  '/zonas':        'Zonas',
  '/usuarios':     'Usuarios',
  '/configuracion':'Configuración',
  '/deteccion-ia': 'Detección IA',
  '/privacidad':   'Privacidad',
};

function buildBreadcrumb(pathname) {
  // Gallery folders (company / point): the name lives in the page itself.
  if (pathname.startsWith('/galeria/zona/')) return { title: 'Galería', sub: null };
  if (pathname.startsWith('/galeria/')) {
    const id = pathname.replace('/galeria/', '');
    // The page publishes a readable name; until then show a neutral label, never the raw id.
    return { title: 'Galería', sub: 'Detalle de la foto', esDetalle: true };
  }
  // An unknown route falls to NotFoundPage: a raw pathname as title would expose the
  // implementation instead of explaining what happened.
  const title = ROUTE_TITLES[pathname];
  if (!title) return { title: 'Página no encontrada', sub: pathname };

  return { title, sub: null };
}

export default function PageHeader({ onMenuToggle, isMobile, darkMode, onToggleDark }) {
  const location = useLocation();
  const { title, sub: subBase, esDetalle } = buildBreadcrumb(location.pathname);
  const [tituloDetalle, setTituloDetalle] = useState('');
  useEffect(() => {
    const alTitulo = (e) => setTituloDetalle(e.detail || '');
    window.addEventListener(EVENTO_TITULO_DETALLE, alTitulo);
    return () => window.removeEventListener(EVENTO_TITULO_DETALLE, alTitulo);
  }, []);
  useEffect(() => { if (!esDetalle) setTituloDetalle(''); }, [esDetalle, location.pathname]);
  const sub = esDetalle && tituloDetalle ? tituloDetalle : subBase;

  // Every screen shared one static <title>, so several open tabs were indistinguishable.
  useEffect(() => {
    document.title = `${title} · PixelRust`;
  }, [title]);

  return (
    <header style={{
      height: 52,
      background: 'var(--bg-card)',
      borderBottom: '1px solid var(--border)',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'space-between',
      padding: '0 20px',
      flexShrink: 0,
      boxShadow: 'var(--shadow-sm)',
      zIndex: 50,
    }}>
      {/* Left: hamburger (mobile) + breadcrumb */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)' }}>
        {isMobile && (
          <button
            onClick={onMenuToggle}
            aria-label="Abrir menú de navegación"
            style={{
              background: 'transparent', border: 'none', cursor: 'pointer',
              color: 'var(--text-secondary)', display: 'flex', alignItems: 'center',
              padding: 'var(--space-1)',
            }}
          >
            <IconoMenu size={20} aria-hidden="true" />
          </button>
        )}
        <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
          {/* Each page's h1 lives here: the header mounts once per route and knows the
              title, guaranteeing exactly one h1 per view. Titles in the content are h2+. */}
          <h1 style={{
            fontFamily: 'var(--font-ui)', fontWeight: 600, fontSize: 'var(--text-md)',
            color: 'var(--text-primary)', margin: 0, lineHeight: 1.2,
          }}>
            {title}
          </h1>
          {sub && (
            <>
              <span style={{ color: 'var(--border-strong)', fontSize: 14 }}>·</span>
              <span style={{
                fontFamily: 'var(--font-data)', fontSize: 'var(--text-xs)',
                color: 'var(--text-muted)', letterSpacing: '0.03em',
              }}>
                {sub}
              </span>
            </>
          )}
        </div>
      </div>

      {/* Right: theme toggle */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
        {/* Light/dark theme toggle */}
        <button
          onClick={onToggleDark}
          title={darkMode ? 'Cambiar a modo claro' : 'Cambiar a modo oscuro'}
          aria-label={darkMode ? 'Cambiar a modo claro' : 'Cambiar a modo oscuro'}
          style={{
            background: 'transparent', border: 'none', cursor: 'pointer',
            color: 'var(--text-muted)', display: 'flex', alignItems: 'center',
            padding: 6, borderRadius: 7, transition: 'background var(--dur-fast) var(--ease-out)',
          }}
          onMouseEnter={e => e.currentTarget.style.background = 'var(--bg-inset)'}
          onMouseLeave={e => e.currentTarget.style.background = 'transparent'}
        >
          {darkMode ? <IconoSol size={18} /> : <IconoLuna size={18} />}
        </button>
      </div>
    </header>
  );
}
