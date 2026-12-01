import { test } from 'node:test';
import assert from 'node:assert/strict';
import { getPrimaryRole, esCuentaDemo, esSoloLectura, ROL_LABELS } from './roles.js';
import { puedeGestionarMedicion, puedeGestionarLote } from './permisosMediciones.js';
import { puedeGestionar } from './permisosUsuarios.js';

test('the demo group maps to role demo', () => {
  assert.equal(getPrimaryRole(['demo']), 'demo');
  assert.equal(esCuentaDemo(['demo']), true);
  assert.equal(ROL_LABELS.demo, 'Demo');
});

test('higher roles win over demo and unknown groups give null', () => {
  assert.equal(getPrimaryRole(['demo', 'admin']), 'admin');
  assert.equal(esCuentaDemo(['demo', 'admin']), false);
  assert.equal(getPrimaryRole([]), null);
  assert.equal(getPrimaryRole(undefined), null);
  assert.equal(getPrimaryRole(['otro']), null);
});

test('demo and cliente are read-only; staff roles are not', () => {
  assert.equal(esSoloLectura(['demo']), true);
  assert.equal(esSoloLectura(['cliente']), true);
  assert.equal(esSoloLectura(['tecnico']), false);
});

test('demo cannot manage measurements, batches or users', () => {
  const m = { tomado_por_id: 'u1', usuario_id: 'u1' };
  assert.equal(puedeGestionarMedicion(['demo'], 'u1', m), false);
  assert.equal(puedeGestionarLote(['demo'], 'u1', [m]), false);
  for (const objetivo of ['super_admin', 'admin', 'tecnico', 'cliente', 'demo']) {
    assert.equal(puedeGestionar({ rol: 'demo', empresa_id: 'e' }, { rol: objetivo, empresa_id: 'e' }), false);
  }
});
