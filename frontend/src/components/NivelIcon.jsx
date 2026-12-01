import React from 'react';

// Corrosion level icon, "signal bars" style: level 0 = check over a baseline; levels
// 1-3 = three growing bars, filled up to the level and outlined beyond it. Decorative:
// the level text sits next to it.
const BARRAS = [
  { x: 5.5, h: 7 },
  { x: 12, h: 12 },
  { x: 18.5, h: 17 },
];

export function NivelIcon({ nivel, size = 24, color = 'currentColor' }) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      style={{ display: 'block', flexShrink: 0 }}
    >
      {nivel === 0 ? (
        <>
          <path d="M3 21h18" />
          <path d="m6.5 11.5 4 4 7-8" />
        </>
      ) : (
        BARRAS.map(({ x, h }, i) => (
          <rect
            key={x}
            x={x - 1.9}
            y={21 - h}
            width="3.8"
            height={h}
            rx="1"
            fill={i < nivel ? color : 'none'}
          />
        ))
      )}
    </svg>
  );
}

export default NivelIcon;
