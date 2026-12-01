import React, { useState, useRef, useEffect, useMemo } from 'react';
import { IconoFlechaAbajo } from './Iconos';

import { normalizar } from '../lib/textUtils';

const inputStyle = {
  width: '100%', padding: '8px 12px', borderRadius: 8,
  border: '1px solid var(--border-strong)', background: 'var(--bg-card-solid)',
  color: 'var(--text-primary)', fontFamily: 'var(--font-ui)', fontSize: 'var(--text-sm)',
  boxSizing: 'border-box',
};

/**
 * Search combobox: the user types to filter a closed list of options but can only
 * select a real option from `options`. Free text matching no option cannot be confirmed.
 */
export default function SearchableSelect({
  id,
  options,
  value,
  onChange,
  placeholder = 'Buscar…',
  disabled = false,
  emptyMessage = 'Sin resultados',
}) {
  // List and active-option ids derive from the combobox id, so two instances on one
  // screen (department and city) do not clash.
  const listboxId = id ? `${id}-listbox` : undefined;
  const optionId = (i) => (id ? `${id}-option-${i}` : undefined);
  const [query, setQuery] = useState(value ?? '');
  const [open, setOpen] = useState(false);
  const [highlight, setHighlight] = useState(0);
  const wrapperRef = useRef(null);

  // Keep the visible text in sync when the value changes from outside (e.g. resetting
  // the department when the available city changes).
  useEffect(() => {
    setQuery(value ?? '');
  }, [value]);

  const filtered = useMemo(() => {
    const q = normalizar(query);
    if (!q) return options;
    return options.filter(o => normalizar(o).includes(q));
  }, [options, query]);

  // Close on outside click
  useEffect(() => {
    function handleClickOutside(e) {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target)) {
        setOpen(false);
        // If the typed text is not a valid option, go back to the last confirmed value
        setQuery(value ?? '');
      }
    }
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [value]);

  const selectOption = (opt) => {
    onChange(opt);
    setQuery(opt);
    setOpen(false);
  };

  const handleKeyDown = (e) => {
    if (!open && (e.key === 'ArrowDown' || e.key === 'Enter')) {
      setOpen(true);
      return;
    }
    if (!open) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setHighlight(h => Math.min(h + 1, filtered.length - 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setHighlight(h => Math.max(h - 1, 0));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (filtered[highlight]) selectOption(filtered[highlight]);
    } else if (e.key === 'Escape') {
      setOpen(false);
      setQuery(value ?? '');
    }
  };

  return (
    <div ref={wrapperRef} style={{ position: 'relative' }}>
      <div style={{ position: 'relative' }}>
        {/* role="combobox" + aria-* make a screen reader announce the list, whether it is open and the active option. */}
        <input
          id={id}
          role="combobox"
          aria-expanded={open && !disabled}
          aria-controls={listboxId}
          aria-autocomplete="list"
          aria-activedescendant={
            open && filtered.length > 0 ? optionId(highlight) : undefined
          }
          value={query}
          disabled={disabled}
          onChange={e => {
            setQuery(e.target.value);
            setHighlight(0);
            setOpen(true);
            // If the text no longer matches the confirmed value, invalidate it
            if (e.target.value !== value) onChange('');
          }}
          onFocus={() => setOpen(true)}
          onKeyDown={handleKeyDown}
          placeholder={disabled ? placeholder : `${placeholder}…`}
          style={{ ...inputStyle, paddingRight: 30, opacity: disabled ? 0.6 : 1, cursor: disabled ? 'not-allowed' : 'text' }}
          autoComplete="off"
        />
        <IconoFlechaAbajo size={14} style={{
          position: 'absolute', right: 10, top: '50%', transform: 'translateY(-50%)',
          color: 'var(--text-faint)', pointerEvents: 'none',
        }} />
      </div>

      {open && !disabled && (
        <div
          id={listboxId}
          role="listbox"
          style={{
            position: 'absolute', top: 'calc(100% + 4px)', left: 0, right: 0, zIndex: 60,
            background: 'var(--bg-card-solid)', border: '1px solid var(--border-strong)', borderRadius: 8,
            maxHeight: 220, overflowY: 'auto', boxShadow: '0 10px 28px rgba(0,0,0,0.22)',
            // Stops the list's scroll from dragging the page behind it at the edge.
            overscrollBehavior: 'contain',
          }}
        >
          {filtered.length === 0 ? (
            <div style={{ padding: '10px 12px', fontSize: 'var(--text-xs)', color: 'var(--text-faint)' }}>{emptyMessage}</div>
          ) : (
            filtered.map((opt, i) => (
              // The keyboard is handled on the input via aria-activedescendant, so the
              // option takes no focus of its own: it only needs a role and identity.
              <div
                key={opt}
                id={optionId(i)}
                role="option"
                aria-selected={i === highlight}
                onMouseDown={(e) => { e.preventDefault(); selectOption(opt); }}
                onMouseEnter={() => setHighlight(i)}
                style={{
                  padding: '9px 12px', fontSize: 'var(--text-sm)', cursor: 'pointer',
                  fontFamily: 'var(--font-ui)', color: 'var(--text-primary)',
                  fontWeight: opt === value ? 600 : 400,
                  background: i === highlight
                    ? 'var(--nav-active-bg, rgba(193,70,11,0.08))'
                    : opt === value
                      ? 'var(--bg-page)'
                      : 'transparent',
                }}
              >
                {opt}
              </div>
            ))
          )}
        </div>
      )}
    </div>
  );
}
