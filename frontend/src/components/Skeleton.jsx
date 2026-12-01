import React from 'react';

/**
 * Loading block shaped like the content that will appear.
 *
 * Decorative (aria-hidden); the grouping container must have aria-busy="true".
 * Shimmer and color live in .skeleton (index.css) to follow the light/dark theme and
 * respect prefers-reduced-motion.
 *
 * For IMAGES, charts and maps: fixed height equal to the real container.
 * For TEXT use SkeletonLinea (typography sets the height, not the block).
 */
export default function Skeleton({
  width = '100%',
  height = 14,
  radius = 6,
  style,
  className = '',
}) {
  return (
    <span
      aria-hidden="true"
      className={`skeleton ${className}`.trim()}
      style={{
        display: 'block',
        width,
        height,
        borderRadius: radius,
        flexShrink: 0,
        ...style,
      }}
    />
  );
}

/**
 * Bar replacing a text line WITHOUT changing the line height.
 *
 * Goes INSIDE the same element (same font, line-height, margins) the real text will
 * have: an inline-block of ~0.75em, vertically centered, so the real line-height sets
 * the height. Width is approximate; height exact.
 *
 *   <div style={estiloDelTitulo}><SkeletonLinea width="60%" /></div>
 */
export function SkeletonLinea({ width = '60%', style }) {
  return (
    <span
      aria-hidden="true"
      className="skeleton"
      style={{
        display: 'inline-block',
        width,
        maxWidth: '100%',
        height: '0.75em',
        verticalAlign: 'middle',
        borderRadius: 999,
        ...style,
      }}
    />
  );
}

/**
 * Painted box (button, pill) whose height comes from its padding + typography, like
 * the real one: pass the same padding/fontSize/lineHeight/radius in `style`.
 */
export function SkeletonCaja({ width = 40, style }) {
  return (
    <span
      aria-hidden="true"
      className="skeleton"
      style={{ display: 'inline-block', flexShrink: 0, ...style }}
    >
      <span style={{ display: 'inline-block', width, height: '0.75em', verticalAlign: 'middle' }} />
    </span>
  );
}
