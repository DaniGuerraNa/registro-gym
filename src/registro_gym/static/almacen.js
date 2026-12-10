/* Lo que el teléfono guarda para funcionar sin cobertura: el último estado que
 * mandó el servidor y la cola de operaciones aún sin enviar (con sus fotos).
 *
 * IndexedDB y no localStorage porque la cola lleva fotos (Blobs) y
 * localStorage sólo guarda texto y se queda corto enseguida. Si IndexedDB no
 * está (modo privado de algunos navegadores), todo sigue funcionando en
 * memoria: sin red se pierde al cerrar, pero la app no se rompe.
 */
(function (raiz) {
  'use strict';

  const NOMBRE = 'registro-gym';
  let promesaBase = null;
  const memoria = { kv: new Map(), cola: new Map(), siguiente: 1 };

  function abrir() {
    if (promesaBase) return promesaBase;
    promesaBase = new Promise(resolver => {
      let peticion;
      try {
        peticion = raiz.indexedDB.open(NOMBRE, 1);
      } catch (e) {
        resolver(null);
        return;
      }
      peticion.onupgradeneeded = () => {
        const base = peticion.result;
        if (!base.objectStoreNames.contains('kv')) base.createObjectStore('kv');
        if (!base.objectStoreNames.contains('cola')) base.createObjectStore('cola', { autoIncrement: true });
      };
      peticion.onsuccess = () => resolver(peticion.result);
      peticion.onerror = () => resolver(null);
      peticion.onblocked = () => resolver(null);
    });
    return promesaBase;
  }

  /* `fn` recibe la tienda (o null si se trabaja en memoria) y puede devolver
     una petición de IndexedDB —o un `{result}` en memoria— cuyo resultado se
     entrega al terminar la transacción. */
  function operar(almacen, modo, fn) {
    const valor = r => (r && r.result !== undefined ? r.result : undefined);
    return abrir().then(base => {
      if (!base) return valor(fn(null));
      return new Promise((resolver, rechazar) => {
        const tx = base.transaction(almacen, modo);
        const peticion = fn(tx.objectStore(almacen));
        tx.oncomplete = () => resolver(valor(peticion));
        tx.onerror = () => rechazar(tx.error);
        tx.onabort = () => rechazar(tx.error);
      });
    });
  }

  function leer(clave) {
    return operar('kv', 'readonly', t => (t ? t.get(clave) : { result: memoria.kv.get(clave) }));
  }

  function escribir(clave, valor) {
    return operar('kv', 'readwrite', t => {
      if (t) t.put(valor, clave);
      else memoria.kv.set(clave, valor);
    });
  }

  /* Encola una operación. Devuelve su clave en la cola. */
  function encolar(op, foto) {
    const entrada = { op, foto: foto || null, apartada: false, error: '', creada: Date.now() };
    return operar('cola', 'readwrite', t => {
      if (t) return t.add(entrada);
      const clave = memoria.siguiente++;
      memoria.cola.set(clave, entrada);
      return { result: clave };
    });
  }

  /* Toda la cola, en orden de llegada, con su clave. */
  function cola() {
    return abrir().then(base => {
      if (!base) return Array.from(memoria.cola.entries()).map(([clave, v]) => Object.assign({ clave }, v));
      return new Promise((resolver, rechazar) => {
        const lista = [];
        const tx = base.transaction('cola', 'readonly');
        const cursor = tx.objectStore('cola').openCursor();
        cursor.onsuccess = () => {
          const c = cursor.result;
          if (c) { lista.push(Object.assign({ clave: c.key }, c.value)); c.continue(); }
        };
        tx.oncomplete = () => resolver(lista);
        tx.onerror = () => rechazar(tx.error);
      });
    });
  }

  function quitar(clave) {
    return operar('cola', 'readwrite', t => {
      if (t) t.delete(clave);
      else memoria.cola.delete(clave);
    });
  }

  function apartar(clave, error) {
    return operar('cola', 'readwrite', t => {
      if (!t) {
        const e = memoria.cola.get(clave);
        if (e) Object.assign(e, { apartada: true, error });
        return null;
      }
      const g = t.get(clave);
      g.onsuccess = () => {
        if (g.result) t.put(Object.assign(g.result, { apartada: true, error }), clave);
      };
      return null;
    });
  }

  raiz.Almacen = { leer, escribir, encolar, cola, quitar, apartar };
})(typeof self !== 'undefined' ? self : this);
