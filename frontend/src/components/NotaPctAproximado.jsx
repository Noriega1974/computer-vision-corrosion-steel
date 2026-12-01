import React from 'react';
import { Link } from 'react-router-dom';
import { IconoInfo } from './Iconos';

// The corroded-area percentage depends on the photo framing even when measured over
// the plate; this short note accompanies the result and links to the worked example in
// "¿Qué es PixelRust?". The only place with this text: Upload, the batch queue and the
// detail card all use this component.
export const TEXTO_PCT_APROXIMADO =
  'Valor aproximado: depende del encuadre de la foto y no reemplaza una inspección en sitio.';

export default function NotaPctAproximado({ align = 'left', mostrarEnlace = true, style }) {
  return (
    <p
      style={{
        margin: 0,
        display: 'flex',
        alignItems: 'flex-start',
        gap: 6,
        justifyContent: align === 'center' ? 'center' : 'flex-start',
        textAlign: align,
        fontSize: 12,
        lineHeight: 1.5,
        color: 'var(--text-secondary)',
        fontFamily: 'var(--font-ui)',
        ...style,
      }}
    >
      <IconoInfo size={14} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
      <span>
        {TEXTO_PCT_APROXIMADO}
        {mostrarEnlace && (
          <>
            {' '}
            <Link
              to="/que-es-pixelrust#como-se-calcula"
              style={{
                color: 'var(--accent-amber)',
                fontWeight: 600,
                textUnderlineOffset: 3,
              }}
            >
              ¿Cómo se calcula?
            </Link>
          </>
        )}
      </span>
    </p>
  );
}
