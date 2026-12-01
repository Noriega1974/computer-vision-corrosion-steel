import React from 'react';
import { Link, useLocation } from 'react-router-dom';

/**
 * 404 real.
 *
 * Shown for an unknown route: says what happened, shows the attempted path and offers the way out.
 */
export default function NotFoundPage() {
  const { pathname } = useLocation();

  return (
    <div
      style={{
        flex: 1,
        minHeight: 320,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'flex-start',
        justifyContent: 'center',
        gap: 'var(--space-4)',
        padding: '48px 20px',
        maxWidth: 560,
      }}
    >
      <span
        style={{
          fontFamily: 'var(--font-data)',
          fontSize: 'var(--text-xs)',
          fontWeight: 600,
          letterSpacing: '0.14em',
          color: 'var(--text-faint)',
        }}
      >
        ERROR 404
      </span>

      {/* h2, not h1: this page mounts inside AppLayout and PageHeader provides the view's h1; two h1s break screen-reader structure navigation. */}
      <h2
        style={{
          fontSize: 26,
          fontWeight: 640,
          letterSpacing: '-0.02em',
          color: 'var(--text-primary)',
          margin: 0,
          lineHeight: 1.2,
        }}
      >
        Esta página no existe
      </h2>

      <p
        style={{
          fontSize: 14,
          color: 'var(--text-muted)',
          margin: 0,
          lineHeight: 1.6,
        }}
      >
        No hay nada en{' '}
        <code
          style={{
            fontFamily: 'var(--font-data)',
            fontSize: 'var(--text-sm)',
            background: 'var(--bg-inset)',
            padding: '2px 6px',
            borderRadius: 4,
            color: 'var(--text-primary)',
          }}
        >
          {pathname}
        </code>
        . Puede que el enlace esté mal escrito o que la sección se haya movido.
      </p>

      <Link
        to="/dashboard"
        style={{
          marginTop: 'var(--space-2)',
          padding: '10px 18px',
          borderRadius: 8,
          background: 'var(--accent-blue)',
          color: '#fff',
          fontSize: 14,
          fontWeight: 550,
          textDecoration: 'none',
        }}
      >
        Volver al dashboard
      </Link>
    </div>
  );
}
