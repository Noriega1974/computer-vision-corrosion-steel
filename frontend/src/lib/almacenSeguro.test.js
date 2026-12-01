import { test } from 'node:test';
import assert from 'node:assert/strict';
import { crearAlmacenSeguro } from './almacenSeguro.js';

function almacenFalso() {
  const datos = new Map();
  return {
    getItem: (k) => (datos.has(k) ? datos.get(k) : null),
    setItem: (k, v) => { datos.set(k, String(v)); },
    removeItem: (k) => { datos.delete(k); },
  };
}

test('guarda, lee y quita valores', () => {
  const a = crearAlmacenSeguro(almacenFalso);
  const base = almacenFalso();
  const s = crearAlmacenSeguro(() => base);
  assert.equal(s.guardar('k', 5), true);
  assert.equal(s.leer('k'), '5');
  assert.equal(s.quitar('k'), true);
  assert.equal(s.leer('k'), null);
  assert.equal(a.leer('x', 'defecto'), 'defecto');
});

test('devuelve el valor por defecto solo cuando la clave no existe', () => {
  const base = almacenFalso();
  const s = crearAlmacenSeguro(() => base);
  assert.equal(s.leer('nada', 'x'), 'x');
  s.guardar('vacio', '');
  assert.equal(s.leer('vacio', 'x'), '');
});

test('un almacenamiento que lanza no rompe nada', () => {
  const roto = {
    getItem() { throw new Error('SecurityError'); },
    setItem() { throw new Error('QuotaExceededError'); },
    removeItem() { throw new Error('SecurityError'); },
  };
  const s = crearAlmacenSeguro(() => roto);
  assert.equal(s.leer('k', 'defecto'), 'defecto');
  assert.equal(s.guardar('k', 'v'), false);
  assert.equal(s.quitar('k'), false);
});

test('si acceder al almacenamiento lanza, tambien es seguro', () => {
  const s = crearAlmacenSeguro(() => { throw new Error('blocked'); });
  assert.equal(s.leer('k'), null);
  assert.equal(s.guardar('k', 1), false);
  assert.equal(s.quitar('k'), false);
});

test('sin almacenamiento disponible usa el valor por defecto', () => {
  const s = crearAlmacenSeguro(() => null);
  assert.equal(s.leer('k', 'd'), 'd');
  assert.equal(s.guardar('k', 1), false);
});
