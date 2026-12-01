import { test } from 'node:test';
import assert from 'node:assert/strict';
import { esErrorDeCarga } from './erroresCarga.js';

test('detecta los mensajes de import dinamico de cada navegador', () => {
  const mensajes = [
    'Failed to fetch dynamically imported module: https://x.app/assets/Page-abc.js',
    'Importing a module script failed.',
    'error loading dynamically imported module: https://x.app/a.js',
    'Loading chunk 12 failed.',
  ];
  for (const m of mensajes) assert.equal(esErrorDeCarga(new Error(m)), true, m);
});

test('detecta ChunkLoadError por nombre', () => {
  const e = new Error('boom');
  e.name = 'ChunkLoadError';
  assert.equal(esErrorDeCarga(e), true);
});

test('ignora errores comunes y valores vacios', () => {
  assert.equal(esErrorDeCarga(new Error("Cannot read properties of undefined (reading 'x')")), false);
  assert.equal(esErrorDeCarga(new TypeError('Failed to fetch')), false);
  assert.equal(esErrorDeCarga(null), false);
  assert.equal(esErrorDeCarga(undefined), false);
  assert.equal(esErrorDeCarga({}), false);
});

test('acepta un error en forma de texto', () => {
  assert.equal(esErrorDeCarga('Loading chunk 3 failed'), true);
});
