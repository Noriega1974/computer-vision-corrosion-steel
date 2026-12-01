// localStorage can throw (blocked site data, private mode, quota exceeded) and an
// unhandled throw inside a component renders a blank page. These helpers never throw:
// reads fall back to a default and writes report whether they worked.

function almacenLocal() {
  try {
    return typeof localStorage !== 'undefined' ? localStorage : null;
  } catch {
    return null;
  }
}

// `obtenerAlmacen` is injectable so tests can simulate a broken storage.
export function crearAlmacenSeguro(obtenerAlmacen = almacenLocal) {
  const acceder = (accion, porDefecto) => {
    try {
      const almacen = obtenerAlmacen();
      return almacen ? accion(almacen) : porDefecto;
    } catch {
      return porDefecto;
    }
  };
  return {
    leer: (clave, porDefecto = null) => acceder((a) => {
      const valor = a.getItem(clave);
      return valor === null || valor === undefined ? porDefecto : valor;
    }, porDefecto),
    guardar: (clave, valor) => acceder((a) => { a.setItem(clave, String(valor)); return true; }, false),
    quitar: (clave) => acceder((a) => { a.removeItem(clave); return true; }, false),
  };
}

export const almacen = crearAlmacenSeguro();
