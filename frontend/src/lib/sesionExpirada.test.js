import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  CLAVE_SESION_EXPIRADA,
  marcarSesionExpirada,
  haySesionExpirada,
  consumirSesionExpirada,
  esSesionExpirada,
  crearEjecutorUnico,
} from './sesionExpirada.js';

function almacenFalso() {
  const datos = new Map();
  return {
    getItem: (k) => (datos.has(k) ? datos.get(k) : null),
    setItem: (k, v) => { datos.set(k, String(v)); },
    removeItem: (k) => { datos.delete(k); },
  };
}

const almacenRoto = {
  getItem() { throw new Error('blocked'); },
  setItem() { throw new Error('blocked'); },
  removeItem() { throw new Error('blocked'); },
};

test('esSesionExpirada: 401 siempre cuenta', () => {
  assert.equal(esSesionExpirada({ status: 401 }), true);
});

test('esSesionExpirada: error de red solo cuenta si se sabe que no hay sesion', () => {
  assert.equal(esSesionExpirada({ errorDeRed: true, haySesion: false }), true);
  assert.equal(esSesionExpirada({ errorDeRed: true, haySesion: true }), false);
  assert.equal(esSesionExpirada({ errorDeRed: true, haySesion: undefined }), false);
});

test('esSesionExpirada: otros estados no cuentan', () => {
  assert.equal(esSesionExpirada({ status: 500 }), false);
  assert.equal(esSesionExpirada({ status: 403 }), false);
  assert.equal(esSesionExpirada({ haySesion: false }), false);
  assert.equal(esSesionExpirada(), false);
});

test('la marca se guarda, se lee y se consume una sola vez', () => {
  const a = almacenFalso();
  assert.equal(haySesionExpirada(a), false);
  marcarSesionExpirada(a);
  assert.equal(a.getItem(CLAVE_SESION_EXPIRADA), '1');
  assert.equal(haySesionExpirada(a), true);
  assert.equal(consumirSesionExpirada(a), true);
  assert.equal(consumirSesionExpirada(a), false);
});

test('un almacenamiento bloqueado no lanza errores', () => {
  assert.doesNotThrow(() => marcarSesionExpirada(almacenRoto));
  assert.equal(haySesionExpirada(almacenRoto), false);
  assert.equal(consumirSesionExpirada(almacenRoto), false);
  assert.equal(haySesionExpirada(null), false);
});

test('crearEjecutorUnico comparte una sola ejecucion entre llamadas simultaneas', async () => {
  let llamadas = 0;
  const ejecutar = crearEjecutorUnico(async () => { llamadas += 1; });
  await Promise.all([ejecutar(), ejecutar(), ejecutar()]);
  assert.equal(llamadas, 1);
  await ejecutar();
  assert.equal(llamadas, 2);
});

test('crearEjecutorUnico traga errores de la accion', async () => {
  const ejecutar = crearEjecutorUnico(async () => { throw new Error('boom'); });
  await assert.doesNotReject(ejecutar());
});
