import { CARD_TITULO_STYLE, CARD_SUBTITULO_STYLE, CARD_PILDORA_STYLE } from './cardTextStyles';
import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import NivelIcon from './NivelIcon';
import { nivelColor, nivelLabel } from '../lib/statusUtils';
import { iniciales as calcularIniciales } from '../lib/galeriaCarpetas';

// Folder image. Point: its own cover photo, cropped to cover. Company: its full logo
// (contain) on a white plate. With no loaded image or a failing URL (e.g. expired), a
// neutral circle with its initials shows (never the latest measurement's photo).
function CarpetaMedia({ portada, logo, iniciales, titulo }) {
  const [fallo, setFallo] = useState(false);
  const esEmpresa = logo !== undefined;
  const src = fallo ? null : (esEmpresa ? logo : portada);

  if (src) {
    return (
      <img src={src} alt="" loading="lazy" onError={() => setFallo(true)}
        style={esEmpresa
          // White plate in both themes: logos usually come with their own white
          // background and blend into it instead of looking like a box.
          ? { width: '100%', height: '100%', objectFit: 'contain', display: 'block', padding: 14, boxSizing: 'border-box', background: '#fff' }
          : { width: '100%', height: '100%', objectFit: 'cover', display: 'block' }} />
    );
  }
  return (
    <div aria-hidden="true" style={{
      width: 84, height: 84, borderRadius: '50%', background: 'var(--bg-card-solid)',
      border: '1px solid var(--border-strong)', color: 'var(--text-secondary)',
      display: 'flex', alignItems: 'center', justifyContent: 'center',
      fontFamily: 'var(--font-ui)', fontWeight: 700, fontSize: 28, letterSpacing: '0.02em',
    }}>
      {iniciales || calcularIniciales(titulo)}
    </div>
  );
}

// Folder card (flashcard pattern): image + bold name + soft subtitle (never the image
// alone), footer with detail and a pill button. A defined `logo` (url or null) makes it
// a company card; `iniciales` is its fallback.
function CarpetaCard({ item }) {
  const { to, titulo, subtitulo, portada, logo, iniciales, detalle, nivel } = item;
  return (
    <Link
      to={to}
      className="medicion-card"
      style={{
        display: 'flex', flexDirection: 'column', gap: 10, padding: 14,
        textDecoration: 'none', color: 'inherit',
        background: 'var(--bg-card)', border: '1px solid var(--border)',
        borderRadius: 14, overflow: 'hidden', boxShadow: 'var(--shadow-sm)',
      }}
    >
      <div>
        <div style={{ ...CARD_TITULO_STYLE, color: 'var(--text-primary)' }}>
          {titulo}
        </div>
        <div style={{
          ...CARD_SUBTITULO_STYLE, color: 'var(--text-muted)',
          whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
        }}>
          {subtitulo}
        </div>
      </div>

      <div style={{
        height: 140, background: 'var(--bg-inset)', borderRadius: 10,
        border: '1px solid var(--border)', overflow: 'hidden',
        display: 'flex', alignItems: 'center', justifyContent: 'center',
      }}>
        <CarpetaMedia portada={portada} logo={logo} iniciales={iniciales} titulo={titulo} />
      </div>

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, marginTop: 2 }}>
        <div style={{ minWidth: 0 }}>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)', fontFamily: 'var(--font-ui)', fontWeight: 600 }}>
            {detalle}
          </div>
          {nivel != null && (
            <div style={{
              display: 'flex', alignItems: 'center', gap: 6, marginTop: 4,
              fontSize: 13, color: 'var(--text-secondary)', fontWeight: 600,
              flexWrap: 'wrap', lineHeight: 1.25,
            }}>
              <NivelIcon nivel={nivel} size={20} color={nivelColor(nivel)} />
              <span style={{ fontWeight: 500, fontSize: 11, color: 'var(--text-muted)' }}>
                Nivel de la última foto:
              </span>
              <span>{nivelLabel(nivel)}</span>
            </div>
          )}
        </div>
        <span style={{
          ...CARD_PILDORA_STYLE,
          background: 'var(--text-primary)', color: 'var(--bg-card-solid)',
        }}>
          Abrir
        </span>
      </div>
    </Link>
  );
}

// Folder grid. `items`: [{ key, to, titulo, subtitulo, portada, logo?, iniciales?, detalle, nivel? }]
export default function GaleriaCarpetas({ items }) {
  return (
    <div style={{
      display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))',
      gap: 'var(--space-4)',
    }}>
      {items.map(item => <CarpetaCard key={item.key} item={item} />)}
    </div>
  );
}
