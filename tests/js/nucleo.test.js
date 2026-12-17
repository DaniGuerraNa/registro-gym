// La lógica del teléfono, ejecutada de verdad en node (la llama test_nucleo_js.py).
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const N = require('../../src/registro_gym/static/nucleo.js');

const prensa = {
  id: 'm1', nombre: 'Prensa', unidad: 'kg', incremento: 2.5,
  ultima: { fecha: '2026-11-03', series: [{ peso: 40, reps: 10 }, { peso: 42.5, reps: 8 }] },
  marca: { peso_max: 42.5, rm_max: 53.8, sesiones: 2 }, peso_inicial: null,
};

test('la primera serie del día propone la primera de la última vez', () => {
  assert.deepEqual(N.propuesta(prensa, []), { peso: 40, reps: 10, origen: 'ultima' });
});

test('con series hoy se propone la última de hoy, porque casi siempre se repite el peso', () => {
  const hoy = [{ maquina_id: 'm1', peso: 45, reps: 6 }, { maquina_id: 'otra', peso: 99, reps: 1 }];
  assert.deepEqual(N.propuesta(prensa, hoy), { peso: 45, reps: 6, origen: 'hoy' });
});

test('una máquina recién dada de alta propone lo que traía la lista', () => {
  const nueva = { id: 'm2', ultima: null, peso_inicial: 60, reps_inicial: 12 };
  assert.deepEqual(N.propuesta(nueva, []), { peso: 60, reps: 12, origen: 'lista' });
});

test('los botones de más y menos no bajan de cero ni acumulan errores de coma flotante', () => {
  assert.equal(N.ajustar(0.1, 0.2, 1), 0.3);
  assert.equal(N.ajustar(2.5, 5, -1), 0);
  assert.equal(N.ajustar(1, 1, -1, 1), 1);
});

test('superar el peso máximo de antes es una marca, igualarlo no', () => {
  assert.equal(N.esMarca(prensa, 45, 5, []), 'peso');
  assert.equal(N.esMarca(prensa, 42.5, 8, []), null);
});

test('más repeticiones con el mismo peso es una marca de 1RM estimado', () => {
  assert.equal(N.esMarca(prensa, 42.5, 10, []), 'rm');
});

test('lo hecho hoy cuenta para la marca de la serie siguiente', () => {
  const hoy = [{ maquina_id: 'm1', peso: 47.5, reps: 5 }];
  assert.equal(N.esMarca(prensa, 45, 5, hoy), null);
});

test('la primera serie de la vida en una máquina no se celebra como marca', () => {
  assert.equal(N.esMarca({ id: 'x', marca: null }, 20, 10, []), null);
});

test('cada operación de la cola se convierte en su petición', () => {
  assert.deepEqual(N.peticion({ tipo: 'serie.crear', datos: { id: 'a' } }), { metodo: 'POST', ruta: '/api/series' });
  assert.deepEqual(N.peticion({ tipo: 'comida.borrar', datos: { id: 'b' } }), { metodo: 'DELETE', ruta: '/api/comidas/b' });
  assert.throws(() => N.peticion({ tipo: 'otra.cosa', datos: {} }));
});

test('al vaciar la cola, lo que el servidor rechaza por su contenido se aparta y lo demás se reintenta', () => {
  assert.equal(N.clasificar(200), 'ok');
  assert.equal(N.clasificar(409), 'apartar');
  assert.equal(N.clasificar(400), 'apartar');
  // Un 403 es la puerta mal configurada, no un dato malo: tirarlo sería perderlo.
  assert.equal(N.clasificar(403), 'reintentar');
  assert.equal(N.clasificar(502), 'reintentar');
});

function estadoBase() {
  return { hoy: '2026-11-06', maquinas: [prensa], series_hoy: [], comidas_hoy: [], ajustes: { descanso: 90 } };
}

test('sin red, una serie encolada ya se ve en la lista de hoy', () => {
  const e = N.aplicar(estadoBase(), { tipo: 'serie.crear',
    datos: { id: 's1', maquina_id: 'm1', fecha: '2026-11-06', peso: 40, reps: 10 } });
  assert.equal(e.series_hoy.length, 1);
  assert.equal(e.series_hoy[0].pendiente, true);
});

test('aplicar la misma operación dos veces no duplica (la cola puede reenviar)', () => {
  const op = { tipo: 'serie.crear', datos: { id: 's1', maquina_id: 'm1', fecha: '2026-11-06', peso: 40, reps: 10 } };
  assert.equal(N.aplicar(N.aplicar(estadoBase(), op), op).series_hoy.length, 1);
});

test('aplicar no toca el estado original: es el del servidor y se reutiliza', () => {
  const base = estadoBase();
  N.aplicar(base, { tipo: 'serie.crear', datos: { id: 's1', maquina_id: 'm1', fecha: '2026-11-06', peso: 1, reps: 1 } });
  assert.equal(base.series_hoy.length, 0);
});

test('crear, editar y borrar una serie sin red deja el estado como quedará en el servidor', () => {
  const ops = [
    { tipo: 'serie.crear', datos: { id: 's1', maquina_id: 'm1', fecha: '2026-11-06', peso: 40, reps: 10 } },
    { tipo: 'serie.crear', datos: { id: 's2', maquina_id: 'm1', fecha: '2026-11-06', peso: 40, reps: 9 } },
    { tipo: 'serie.editar', datos: { id: 's1', peso: 42.5, reps: 10 } },
    { tipo: 'serie.borrar', datos: { id: 's2' } },
  ];
  const e = ops.reduce(N.aplicar, estadoBase());
  assert.deepEqual(e.series_hoy.map(s => [s.id, s.peso]), [['s1', 42.5]]);
});

test('una comida encolada suma en los totales del día', () => {
  const e = N.aplicar(estadoBase(), { tipo: 'comida.crear', datos: {
    id: 'c1', fecha: '2026-11-06', kcal: 300, kcal_min: 250, kcal_max: 360, proteina: 20 } });
  assert.equal(e.totales_hoy.kcal, 300);
  assert.equal(e.totales_hoy.kcal_max, 360);
  assert.equal(e.totales_hoy.proteina, 20);
});

test('una comida pendiente de estimar no suma pero se cuenta', () => {
  const e = N.aplicar(estadoBase(), { tipo: 'comida.crear', datos: { id: 'c1', fecha: '2026-11-06', kcal: null } });
  assert.equal(e.totales_hoy.kcal, 0);
  assert.equal(e.totales_hoy.pendientes, 1);
});

test('archivar una máquina sin red la quita de la lista', () => {
  const e = N.aplicar(estadoBase(), { tipo: 'maquina.editar', datos: { id: 'm1', archivada: true } });
  assert.equal(e.maquinas.length, 0);
});

test('abrir sin red al día siguiente convierte lo de ayer en «la última vez»', () => {
  const ayer = Object.assign(estadoBase(), {
    series_hoy: [{ id: 's1', maquina_id: 'm1', peso: 50, reps: 6 }, { id: 's2', maquina_id: 'm1', peso: 50, reps: 5 }],
    comidas_hoy: [{ id: 'c1', kcal: 500 }],
  });
  const e = N.avanzarDia(ayer, '2026-11-07');
  assert.equal(e.hoy, '2026-11-07');
  assert.deepEqual(e.series_hoy, []);
  assert.deepEqual(e.comidas_hoy, []);
  assert.deepEqual(e.maquinas[0].ultima, { fecha: '2026-11-06', series: [{ peso: 50, reps: 6 }, { peso: 50, reps: 5 }] });
  assert.equal(e.maquinas[0].marca.peso_max, 50);
  assert.equal(e.maquinas[0].marca.sesiones, 3);
});

test('editar ingredientes recalcula el total y mueve el rango en proporción', () => {
  const est = { kcal: 200, kcal_min: 160, kcal_max: 260, items: [
    { nombre: 'Huevo', kcal: 150, proteina: 12, carbohidratos: 1, grasa: 10, factor: 1 },
    { nombre: 'Tortilla', kcal: 50, proteina: 1, carbohidratos: 10, grasa: 1, factor: 1 }] };
  est.items[0].factor = 2;          // eran 4 huevos, no 2
  const r = N.recalcular(est);
  assert.equal(r.kcal, 350);
  assert.equal(r.kcal_min, Math.round(350 * 0.8));
  assert.equal(r.kcal_max, Math.round(350 * 1.3));
  assert.equal(r.proteina, 25);
  est.items[1].quitado = true;
  assert.equal(N.recalcular(est).kcal, 300);
});

test('el detalle que se guarda lleva el factor aplicado', () => {
  const d = N.detalleFinal({ items: [{ nombre: 'Huevo', cantidad: '2 piezas', kcal: 143, proteina: 12.6,
    carbohidratos: 0.7, grasa: 9.5, factor: 1.5 }, { nombre: 'Pan', kcal: 1, quitado: true }] });
  assert.deepEqual(d, [{ nombre: 'Huevo', cantidad: '2 piezas ×1,5', kcal: 215, proteina: 18.9, carbohidratos: 1.1, grasa: 14.3 }]);
});

test('la gráfica no empieza en cero: 40 a 47,5 kg se ve subir, no plano', () => {
  const e = N.escala([{ fecha: 'a', peso_max: 40 }, { fecha: 'b', peso_max: 47.5 }], 'peso_max', 100, 100);
  assert.deepEqual(e.marcas, [40, 45, 50]);
  assert.ok(e.puntos[0].y - e.puntos[1].y > 70);
  assert.equal(e.puntos[0].x, 0);
  assert.equal(e.puntos[1].x, 100);
});

test('las rayas del eje caen en números redondos', () => {
  const e = N.escala([{ p: 54.3 }, { p: 62.5 }].map(x => ({ fecha: 'f', peso_max: x.p })), 'peso_max', 100, 100);
  assert.deepEqual(e.marcas, [50, 55, 60, 65]);
  const v = N.escala([{ fecha: 'a', volumen: 1210 }, { fecha: 'b', volumen: 1813 }], 'volumen', 100, 100);
  assert.deepEqual(v.marcas, [1000, 1500, 2000]);
});

test('una sola sesión se dibuja en el centro sin dividir por cero', () => {
  const e = N.escala([{ fecha: 'a', peso_max: 40 }], 'peso_max', 100, 100);
  assert.equal(e.puntos[0].x, 50);
  assert.ok(isFinite(e.puntos[0].y));
});

test('el momento de la comida se adivina por la hora', () => {
  assert.equal(N.momentoPorHora(8), 'desayuno');
  assert.equal(N.momentoPorHora(14), 'comida');
  assert.equal(N.momentoPorHora(21), 'cena');
  assert.equal(N.momentoPorHora(2), 'cena');
  assert.equal(N.momentoPorHora(11), 'snack');
});

test('fechas y textos en castellano', () => {
  assert.equal(N.sumarDias('2026-03-01', -1), '2026-02-28');
  assert.equal(N.textoFecha('2026-11-05', '2026-11-06'), 'ayer');
  assert.equal(N.textoFecha('2026-11-03', '2026-11-06'), 'mar 3 nov');
  assert.equal(N.haceDias('2026-11-03', '2026-11-06'), 'hace 3 días');
  assert.equal(N.textoSerie({ peso: 42.5, reps: 8 }, 'kg'), '42,5 × 8');
  assert.equal(N.textoSerie({ peso: 7, reps: 12 }, 'placa'), 'P7 × 12');
  assert.equal(N.textoPeso(0, 'corporal'), 'corporal');
  assert.equal(N.miles(12345), '12.345');
  assert.equal(N.reloj(90), '1:30');
});

test('las series con el mismo peso se resumen en una línea corta', () => {
  assert.equal(N.resumenSeries([{ peso: 60, reps: 10 }, { peso: 60, reps: 10 }, { peso: 60, reps: 9 }], 'kg'), '60 kg × 10, 10, 9');
  assert.equal(N.resumenSeries([{ peso: 8, reps: 10 }, { peso: 8, reps: 9 }], 'placa'), 'placa 8 × 10, 9');
  assert.equal(N.resumenSeries([{ peso: 60, reps: 10 }, { peso: 62.5, reps: 8 }], 'kg'), '60 × 10 · 62,5 × 8');
  assert.equal(N.resumenSeries([], 'kg'), '');
});

// ── Cardio ───────────────────────────────────────────────────────────────────

const bici = {
  id: 'c1', nombre: 'Bicicleta', unidad: 'cardio', incremento: 5,
  ultima: { fecha: '2026-11-03', series: [{ peso: 0, reps: 0, minutos: 30, distancia: 9.5, kcal: 210 }] },
  marca: { peso_max: 0, rm_max: 0, sesiones: 2, minutos_max: 30, distancia_max: 9.5 }, peso_inicial: null,
};

test('el cardio se escribe en minutos, kilómetros y calorías, sin lo que no se apuntó', () => {
  assert.equal(N.textoSerie({ minutos: 30, distancia: 9.5, kcal: 210 }, 'cardio'), '30 min · 9,5 km · 210 kcal');
  assert.equal(N.textoSerie({ minutos: 20, distancia: null, kcal: null }, 'cardio'), '20 min');
  assert.equal(N.resumenSeries(bici.ultima.series, 'cardio'), '30 min · 9,5 km · 210 kcal');
});

test('en el cardio se propone lo de la última vez: minutos, distancia y calorías', () => {
  assert.deepEqual(N.propuesta(bici, []), { peso: 0, reps: 0, minutos: 30, distancia: 9.5, kcal: 210, origen: 'ultima' });
  const nueva = { id: 'c2', unidad: 'cardio', ultima: null, peso_inicial: null };
  assert.deepEqual(N.propuesta(nueva, []), { peso: 0, reps: 0, minutos: null, distancia: null, kcal: null, origen: 'nada' });
});

test('en el cardio es marca ir más lejos o aguantar más que nunca', () => {
  assert.equal(N.esMarca(bici, 0, 0, [], { minutos: 30, distancia: 10 }), 'distancia');
  assert.equal(N.esMarca(bici, 0, 0, [], { minutos: 35, distancia: 9 }), 'minutos');
  assert.equal(N.esMarca(bici, 0, 0, [], { minutos: 30, distancia: 9.5 }), null);
});

test('el resumen de hoy no cuenta el cardio como series: suma sus minutos', () => {
  const r = N.resumenHoy({ series_hoy: [{ maquina_id: 'm1', peso: 40, reps: 10 },
    { maquina_id: 'c1', peso: 0, reps: 0, minutos: 20 }] });
  assert.deepEqual(r, { series: 1, maquinas: 2, volumen: 400, cardio: 20 });
});

test('al pasar de día, el cardio de ayer queda como la última vez con sus minutos', () => {
  const ayer = { hoy: '2026-11-06', maquinas: [bici], comidas_hoy: [], ajustes: {},
    series_hoy: [{ id: 's', maquina_id: 'c1', peso: 0, reps: 0, minutos: 40, distancia: 12, kcal: null }] };
  const e = N.avanzarDia(ayer, '2026-11-07');
  assert.deepEqual(e.maquinas[0].ultima.series, [{ peso: 0, reps: 0, minutos: 40, distancia: 12, kcal: null }]);
  assert.equal(e.maquinas[0].marca.distancia_max, 12);
  assert.equal(e.maquinas[0].marca.minutos_max, 40);
});

// ── Rutinas ──────────────────────────────────────────────────────────────────

const prensaR = { id: 'a', nombre: 'Prensa', unidad: 'kg', ultima: { fecha: '2026-11-02', series: [] } };
const femoral = { id: 'b', nombre: 'Femoral', unidad: 'kg', ultima: { fecha: '2026-10-28', series: [] } };
const extension = { id: 'c', nombre: 'Extensión', unidad: 'kg', ultima: null };
const pierna = { id: 'r1', nombre: 'Pierna', maquinas: ['c', 'a', 'x-archivada', 'b'] };

test('una rutina sigue su orden, se salta lo que ya no existe y dice cuántas van', () => {
  const r = N.estadoRutina(pierna, [prensaR, femoral, extension], [{ maquina_id: 'c' }]);
  assert.deepEqual(r.maquinas.map(m => m.id), ['c', 'a', 'b']);
  assert.equal(r.hechas, 1);
  assert.equal(r.total, 3);
  assert.equal(r.siguiente.id, 'a');
  assert.equal(r.ultimaFecha, '2026-11-02');
});

test('la siguiente es la primera sin hacer después de la que tienes abierta, y vuelve al principio', () => {
  const maquinas = [prensaR, femoral, extension];
  assert.equal(N.estadoRutina(pierna, maquinas, [], 'a').siguiente.id, 'b');
  assert.equal(N.estadoRutina(pierna, maquinas, [{ maquina_id: 'c' }], 'b').siguiente.id, 'a');
  const todas = [{ maquina_id: 'a' }, { maquina_id: 'b' }, { maquina_id: 'c' }];
  assert.equal(N.estadoRutina(pierna, maquinas, todas, 'b').siguiente, null);
});

test('crear, editar y borrar una rutina sin red deja el estado como quedará en el servidor', () => {
  const base = { hoy: '2026-11-06', maquinas: [], series_hoy: [], comidas_hoy: [], ajustes: {}, rutinas: [] };
  let e = N.aplicar(base, { tipo: 'rutina.crear', datos: { id: 'r1', nombre: 'Pierna', maquinas: ['a'] } });
  e = N.aplicar(e, { tipo: 'rutina.crear', datos: { id: 'r1', nombre: 'Pierna', maquinas: ['a'] } });
  assert.equal(e.rutinas.length, 1);
  e = N.aplicar(e, { tipo: 'rutina.editar', datos: { id: 'r1', maquinas: ['b', 'a'] } });
  assert.deepEqual(e.rutinas[0].maquinas, ['b', 'a']);
  assert.equal(base.rutinas.length, 0);
  e = N.aplicar(e, { tipo: 'rutina.borrar', datos: { id: 'r1' } });
  assert.deepEqual(e.rutinas, []);
  assert.deepEqual(N.peticion({ tipo: 'rutina.editar', datos: { id: 'r1' } }), { metodo: 'PUT', ruta: '/api/rutinas/r1' });
});

// ── Platillos ────────────────────────────────────────────────────────────────

// Lo que se pesó una vez: huevo con chorizo, dos tortillas y frijoles.
const desayuno = {
  id: 'p1', nombre: 'Desayuno de siempre', ingredientes: [
    { nombre: 'Huevo con chorizo', cantidad: 1, unidad: 'porción', kcal: 310, proteina: 18, carbohidratos: 2, grasa: 25,
      kcal_min: 310, kcal_max: 310 },
    { nombre: 'Tortilla de maíz', cantidad: 2, unidad: 'pieza', kcal: 104, proteina: 2.8, carbohidratos: 21.4, grasa: 1.4,
      kcal_min: 104, kcal_max: 104 },
    { nombre: 'Frijoles de la olla', cantidad: 120, unidad: 'g', kcal: 132, proteina: 8.4, carbohidratos: 23, grasa: 0.6,
      kcal_min: 110, kcal_max: 160 },
  ],
};

test('el total de un platillo es la suma de sus ingredientes, y su margen la de sus márgenes', () => {
  assert.deepEqual(N.totalPlatillo(desayuno.ingredientes),
    { kcal: 546, kcal_min: 524, kcal_max: 574, proteina: 29.2, carbohidratos: 46.4, grasa: 27 });
});

test('de 2 a 3 tortillas recalcula las calorías, los macros y el margen sin el modelo', () => {
  const tortilla = N.conBase(desayuno.ingredientes[1]);
  const tres = N.cambiarCantidad(tortilla, 1);
  assert.equal(tres.cantidad, 3);
  assert.equal(tres.kcal, 156);
  assert.equal(N.r1(tres.carbohidratos), 32.1);
  const items = [N.conBase(desayuno.ingredientes[0]), tres, N.conBase(desayuno.ingredientes[2])];
  assert.deepEqual(N.totalPlatillo(items), { kcal: 598, kcal_min: 576, kcal_max: 626, proteina: 30.6, carbohidratos: 57.1, grasa: 27.7 });
});

test('subir y bajar una cantidad muchas veces vuelve exactamente a lo pesado', () => {
  let f = N.conBase(desayuno.ingredientes[2]);
  for (let i = 0; i < 7; i++) f = N.cambiarCantidad(f, 1);
  assert.equal(f.cantidad, 190);
  for (let i = 0; i < 7; i++) f = N.cambiarCantidad(f, -1);
  assert.deepEqual([f.cantidad, f.kcal, f.kcal_min, f.kcal_max], [120, 132, 110, 160]);
});

test('el paso de más y menos depende de la unidad, y menos nunca llega a cero', () => {
  assert.equal(N.pasoCantidad('pieza', 2), 1);
  assert.equal(N.pasoCantidad('g', 120), 10);
  assert.equal(N.pasoCantidad('g', 15), 5);
  assert.equal(N.pasoCantidad('taza', 1), 0.5);
  const una = N.conBase({ nombre: 'Tortilla', cantidad: 1, unidad: 'pieza', kcal: 52 });
  assert.equal(N.cambiarCantidad(una, -1).cantidad, 1);
});

test('quitar un ingrediente lo saca del total; volver a ponerlo lo devuelve', () => {
  const items = desayuno.ingredientes.map(N.conBase);
  items[0].quitado = true;
  assert.equal(N.totalPlatillo(items).kcal, 236);
  items[0].quitado = false;
  assert.equal(N.totalPlatillo(items).kcal, 546);
});

test('registrar un platillo ajustado da una comida con su detalle y su platillo, sin tocar el platillo', () => {
  const items = desayuno.ingredientes.map(N.conBase);
  items[1] = N.cambiarCantidad(items[1], 1);
  items[2].quitado = true;
  const c = N.comidaDePlatillo(desayuno, items);
  assert.deepEqual([c.descripcion, c.platillo_id, c.estado, c.kcal, c.kcal_min, c.kcal_max, c.proteina],
    ['Desayuno de siempre', 'p1', 'manual', 466, 466, 466, 22.2]);
  assert.deepEqual(c.detalle[1], { nombre: 'Tortilla de maíz', cantidad: '3 piezas', num: 3, unidad: 'pieza', kcal: 156,
    proteina: 4.2, carbohidratos: 32.1, grasa: 2.1, kcal_min: 156, kcal_max: 156 });
  assert.equal(c.detalle.length, 2);
  assert.equal(desayuno.ingredientes[1].cantidad, 2);
  // Lo que se guarda en el platillo al «Actualizar» es la lista ajustada, sin lo quitado ni la base.
  const lista = N.ingredientesParaGuardar(items);
  assert.deepEqual(lista.map(i => [i.nombre, i.cantidad, i.kcal]), [['Huevo con chorizo', 1, 310], ['Tortilla de maíz', 3, 156]]);
  assert.equal(lista[1].base, undefined);
  assert.equal(N.mismosIngredientes(desayuno.ingredientes, lista), false);
  assert.equal(N.mismosIngredientes(desayuno.ingredientes, N.ingredientesParaGuardar(desayuno.ingredientes.map(N.conBase))), true);
});

test('las cantidades se escriben en castellano, en singular o plural', () => {
  assert.equal(N.textoCantidad(1, 'pieza'), '1 pieza');
  assert.equal(N.textoCantidad(3, 'pieza'), '3 piezas');
  assert.equal(N.textoCantidad(1.5, 'porción'), '1,5 porciones');
  assert.equal(N.textoCantidad(120, 'g'), '120 g');
  assert.equal(N.textoCantidad(2, 'cucharada'), '2 cucharadas');
});

test('la cantidad que escribe el modelo se lee como número y unidad', () => {
  assert.deepEqual(N.leerCantidad('2 piezas'), { cantidad: 2, unidad: 'pieza' });
  assert.deepEqual(N.leerCantidad('100 g'), { cantidad: 100, unidad: 'g' });
  assert.deepEqual(N.leerCantidad('30g'), { cantidad: 30, unidad: 'g' });
  assert.deepEqual(N.leerCantidad('1/2 taza'), { cantidad: 0.5, unidad: 'taza' });
  assert.deepEqual(N.leerCantidad('½ taza'), { cantidad: 0.5, unidad: 'taza' });
  assert.deepEqual(N.leerCantidad('media taza'), { cantidad: 0.5, unidad: 'taza' });
  assert.deepEqual(N.leerCantidad('1 cucharadita'), { cantidad: 1, unidad: 'cucharadita' });
  assert.deepEqual(N.leerCantidad('1,5 tazas (360 ml)'), { cantidad: 1.5, unidad: 'taza' });
  assert.deepEqual(N.leerCantidad('2 piezas ×1,5'), { cantidad: 3, unidad: 'pieza' });
  assert.deepEqual(N.leerCantidad('2 medianos'), { cantidad: 2, unidad: 'pieza' });
  assert.deepEqual(N.leerCantidad('al gusto'), { cantidad: 1, unidad: 'porción' });
  assert.deepEqual(N.leerCantidad(''), { cantidad: 1, unidad: 'porción' });
});

test('guardar una estimación como platillo conserva cantidades, factores y el margen del modelo', () => {
  const est = { kcal: 324, kcal_min: 284, kcal_max: 389, items: [
    { nombre: 'Huevo', cantidad: '2 piezas', kcal: 143, proteina: 12.6, carbohidratos: 0.7, grasa: 9.5, factor: 1.5 },
    { nombre: 'Aceite', cantidad: '1 cucharadita', kcal: 44, proteina: 0, carbohidratos: 0, grasa: 5, factor: 1 },
    { nombre: 'Pan', cantidad: '1 pieza', kcal: 80, quitado: true, factor: 1 },
    { nombre: 'Tortilla de maíz', cantidad: '1 pieza', kcal: 65, proteina: 1.7, carbohidratos: 13.6, grasa: 0.9, factor: 1 }] };
  const ing = N.ingredientesDeEstimacion(est);
  assert.deepEqual(ing.map(i => [i.nombre, i.cantidad, i.unidad, Math.round(i.kcal)]),
    [['Huevo', 3, 'pieza', 215], ['Aceite', 1, 'cucharadita', 44], ['Tortilla de maíz', 1, 'pieza', 65]]);
  const t = N.totalPlatillo(ing);
  assert.equal(t.kcal, 324);
  assert.equal(t.kcal_min, 284);
  assert.equal(t.kcal_max, 389);
});

test('una comida ya registrada se convierte en platillo: de su detalle, o entera si no lo tiene', () => {
  const deUnPlatillo = { descripcion: 'Desayuno', kcal: 156, kcal_min: 156, kcal_max: 156, proteina: 4.2, detalle: [
    { nombre: 'Tortilla de maíz', cantidad: '3 piezas', num: 3, unidad: 'pieza', kcal: 156, proteina: 4.2,
      carbohidratos: 32.1, grasa: 2.1, kcal_min: 156, kcal_max: 156 }] };
  assert.deepEqual(N.ingredientesDeComida(deUnPlatillo).map(i => [i.cantidad, i.unidad, i.kcal, i.kcal_max]), [[3, 'pieza', 156, 156]]);
  const estimada = { descripcion: 'Molletes', kcal: 400, kcal_min: 300, kcal_max: 500, detalle: [
    { nombre: 'Bolillo', cantidad: '1 pieza', kcal: 200, proteina: 6, carbohidratos: 38, grasa: 2 },
    { nombre: 'Frijoles', cantidad: '100 g', kcal: 200, proteina: 7, carbohidratos: 20, grasa: 8 }] };
  const ing = N.ingredientesDeComida(estimada);
  assert.deepEqual(ing.map(i => [i.nombre, i.cantidad, i.unidad, i.kcal_min, i.kcal_max]),
    [['Bolillo', 1, 'pieza', 150, 250], ['Frijoles', 100, 'g', 150, 250]]);
  const corregida = Object.assign({}, estimada, { kcal: 480, kcal_min: 360, kcal_max: 600 });
  assert.deepEqual(N.ingredientesDeComida(corregida).map(i => [i.nombre, i.kcal, i.kcal_min, i.kcal_max, i.proteina]),
    [['Bolillo', 240, 180, 300, 6], ['Frijoles', 240, 180, 300, 7]]);
  const aMano = { descripcion: 'Licuado', kcal: 300, kcal_min: 300, kcal_max: 300, proteina: 25, detalle: [] };
  assert.deepEqual(N.ingredientesDeComida(aMano).map(i => [i.nombre, i.cantidad, i.unidad, i.kcal, i.proteina]),
    [['Licuado', 1, 'porción', 300, 25]]);
});

test('crear, editar y borrar un platillo sin red deja el estado como quedará en el servidor', () => {
  const base = { hoy: '2026-11-06', maquinas: [], series_hoy: [], comidas_hoy: [], ajustes: {}, rutinas: [], platillos: [] };
  let e = N.aplicar(base, { tipo: 'platillo.crear', datos: { id: 'p1', nombre: 'Desayuno', ingredientes: desayuno.ingredientes } });
  e = N.aplicar(e, { tipo: 'platillo.crear', datos: { id: 'p1', nombre: 'Desayuno', ingredientes: desayuno.ingredientes } });
  assert.equal(e.platillos.length, 1);
  assert.equal(e.platillos[0].kcal, 546);
  assert.equal(e.platillos[0].pendiente, true);
  e = N.aplicar(e, { tipo: 'platillo.editar', datos: { id: 'p1', ingredientes: desayuno.ingredientes.slice(0, 1) } });
  assert.equal(e.platillos[0].kcal, 310);
  assert.equal(base.platillos.length, 0);
  e = N.aplicar(e, { tipo: 'platillo.borrar', datos: { id: 'p1' } });
  assert.deepEqual(e.platillos, []);
  assert.deepEqual(N.peticion({ tipo: 'platillo.crear', datos: { id: 'p1' } }), { metodo: 'POST', ruta: '/api/platillos' });
  assert.deepEqual(N.peticion({ tipo: 'platillo.editar', datos: { id: 'p1' } }), { metodo: 'PUT', ruta: '/api/platillos/p1' });
  assert.deepEqual(N.peticion({ tipo: 'platillo.borrar', datos: { id: 'p1' } }), { metodo: 'DELETE', ruta: '/api/platillos/p1' });
});

test('abrir sin red al día siguiente conserva los platillos y pasa lo de ayer al historial', () => {
  const ayer = { hoy: '2026-11-06', maquinas: [prensa], ajustes: {}, rutinas: [], platillos: [desayuno],
    series_hoy: [{ id: 's1', maquina_id: 'm1', peso: 50, reps: 6 }, { id: 's2', maquina_id: 'c1', peso: 0, reps: 0, minutos: 20 }],
    comidas_hoy: [{ id: 'c1', kcal: 546, kcal_min: 524, kcal_max: 574, proteina: 29.2 }, { id: 'c2', kcal: null }],
    historial: [{ fecha: '2026-11-05', kcal: 2000, comidas: 3, series: 0 }] };
  const e = N.avanzarDia(ayer, '2026-11-07');
  assert.deepEqual(e.platillos.map(p => p.id), ['p1']);
  assert.deepEqual(e.historial.map(d => d.fecha), ['2026-11-06', '2026-11-05']);
  const d = e.historial[0];
  assert.deepEqual([d.kcal, d.kcal_min, d.kcal_max, d.proteina, d.comidas, d.pendientes, d.series, d.cardio_min, d.maquinas],
    [546, 524, 574, 29.2, 2, 1, 1, 20, 2]);
  // Un día sin nada no ensucia el historial.
  const vacio = N.avanzarDia({ hoy: '2026-11-07', maquinas: [], series_hoy: [], comidas_hoy: [], historial: [] }, '2026-11-08');
  assert.deepEqual(vacio.historial, []);
});

test('en el editor, cambiar la cantidad escala lo que había y escribir las calorías las da por pesadas', () => {
  let f = N.conBase({ nombre: 'Tortilla', cantidad: 1, unidad: 'pieza', kcal: 65, proteina: 1.7, carbohidratos: 13.6,
                      grasa: 0.9, kcal_min: 55, kcal_max: 80 });
  f = N.cambiarCampo(f, 'cantidad', 2);
  assert.deepEqual([f.kcal, f.kcal_min, f.kcal_max, N.r1(f.carbohidratos)], [130, 110, 160, 27.2]);
  // Mientras se teclea, una cantidad vacía no borra lo que había: al escribirla se escala desde lo guardado.
  f = N.cambiarCampo(f, 'cantidad', null);
  f = N.cambiarCampo(f, 'cantidad', 3);
  assert.equal(f.kcal, 195);
  // Las pesó: 3 tortillas, 160 kcal. Ya no hay margen, y eso es lo nuevo desde lo que se escala.
  f = N.cambiarCampo(f, 'kcal', 160);
  assert.deepEqual([f.kcal, f.kcal_min, f.kcal_max], [160, 160, 160]);
  f = N.cambiarCampo(f, 'cantidad', 6);
  assert.equal(f.kcal, 320);
  // Un ingrediente nuevo, aún sin calorías, no se inventa un cero al cambiar la cantidad.
  const nuevo = N.cambiarCampo(N.conBase({ nombre: '', cantidad: 1, unidad: 'porción', kcal: null }), 'cantidad', 2);
  assert.equal(nuevo.kcal, null);
});

// ── Complementos ─────────────────────────────────────────────────────────────

const tortilla = { id: 'c1', nombre: 'Tortilla de maíz', cantidad: 1, unidad: 'pieza', kcal: 60,
                   proteina: 1.5, carbohidratos: 12, grasa: 0.7 };

test('un complemento se escala desde lo guardado: tres tortillas son tres veces una', () => {
  let it = N.conBaseComplemento(tortilla);
  it = N.cambiarCantidad(N.cambiarCantidad(it, 1), 1);
  const r = N.itemDeComplemento(tortilla, it.cantidad, '2026-11-23T20:41:00.000Z');
  assert.deepEqual(r, { nombre: 'Tortilla de maíz', cantidad: '3 piezas', num: 3, unidad: 'pieza', kcal: 180,
    proteina: 4.5, carbohidratos: 36, grasa: 2.1, kcal_min: 180, kcal_max: 180,
    complemento_id: 'c1', hecha: '2026-11-23T20:41:00.000Z' });
  // Bajar y volver a subir da lo mismo, y menos no llega a cero.
  assert.equal(N.cambiarCantidad(N.conBaseComplemento(tortilla), -1).cantidad, 1);
});

test('añadirlo a una comida suma sus calorías y macros y conserva el margen que ya traía', () => {
  const comida = { id: 'x', kcal: 500, kcal_min: 450, kcal_max: 600, proteina: 20, carbohidratos: 40, grasa: null,
                   detalle: [{ nombre: 'Enchiladas', cantidad: '1 porción', kcal: 500 }] };
  const r = N.ponerComplemento(comida, tortilla, 2, 'h');
  assert.deepEqual([r.id, r.kcal, r.kcal_min, r.kcal_max, r.proteina, r.carbohidratos, r.grasa],
    ['x', 620, 570, 720, 23, 64, 1.4]);
  assert.deepEqual(r.detalle.map(d => d.nombre), ['Enchiladas', 'Tortilla de maíz']);
  assert.equal(comida.detalle.length, 1);
  // Sin margen guardado, el de la comida es su propio total.
  const sin = N.ponerComplemento({ id: 'y', kcal: 300, detalle: [] }, tortilla, 1, 'h');
  assert.deepEqual([sin.kcal, sin.kcal_min, sin.kcal_max], [360, 360, 360]);
});

// Lo que pasó de verdad: dos veces «2 tortillas» en el huevito con tocino.
const conDosVeces = {
  id: 'h', kcal: 782, kcal_min: 706, kcal_max: 876, proteina: 30, carbohidratos: 68, grasa: 40,
  detalle: [
    { nombre: 'Huevos', cantidad: '4 piezas', num: 4, unidad: 'pieza', kcal: 288 },
    { nombre: 'Tortilla de maíz', cantidad: '2 piezas', num: 2, unidad: 'pieza', kcal: 128, proteina: 3, carbohidratos: 24,
      grasa: 1.4, complemento_id: 'c1', hecha: '2026-11-23T16:50:17Z' },
    { nombre: 'Frijol', cantidad: '1 porción', num: 1, unidad: 'porción', kcal: 150 },
    { nombre: 'Tortilla de maíz', cantidad: '2 piezas', num: 2, unidad: 'pieza', kcal: 128, proteina: 3, carbohidratos: 24,
      grasa: 1.4, complemento_id: 'c1', hecha: '2026-11-23T16:51:48Z' },
  ],
};

test('una comida enseña cada complemento una vez, con lo que lleva en total y la hora de la primera vez', () => {
  const [g] = N.complementosDeComida(conDosVeces);
  assert.deepEqual([g.complemento_id, g.nombre, g.num, g.cantidad, g.kcal, g.carbohidratos, g.hecha],
    ['c1', 'Tortilla de maíz', 4, '4 piezas', 256, 48, '2026-11-23T16:50:17Z']);
  assert.deepEqual(N.complementosDeComida({ detalle: [{ nombre: 'Huevos', kcal: 1 }] }), []);
});

test('cambiar la cantidad deja un solo renglón donde estaba el primero y la suma bien hecha', () => {
  // De 4 (en dos renglones) a 2: lo de cada tortilla sale de lo que ya llevaba (64), no del complemento.
  const r = N.ponerComplemento(conDosVeces, { id: 'c1', nombre: 'Tortilla de maíz', cantidad: 1, unidad: 'pieza', kcal: 99 }, 2, 'otra');
  assert.deepEqual(r.detalle.map(d => [d.nombre, d.cantidad]),
    [['Huevos', '4 piezas'], ['Tortilla de maíz', '2 piezas'], ['Frijol', '1 porción']]);
  assert.deepEqual([r.kcal, r.kcal_min, r.kcal_max, r.carbohidratos, r.grasa], [654, 578, 748, 44, 38.6]);
  assert.equal(r.detalle[1].hecha, '2026-11-23T16:50:17Z');
  // Sumar dos más a lo que ya lleva: 6, un renglón.
  const mas = N.ponerComplemento(conDosVeces, tortilla, 6, 'h');
  assert.deepEqual(mas.detalle.filter(d => d.complemento_id).map(d => [d.num, d.kcal]), [[6, 384]]);
  assert.equal(mas.kcal, 910);
});

test('quitar un complemento le resta todo lo que sumaba y no deja renglón', () => {
  const r = N.ponerComplemento(conDosVeces, tortilla, 0, 'h');
  assert.deepEqual(r.detalle.map(d => d.nombre), ['Huevos', 'Frijol']);
  assert.deepEqual([r.kcal, r.kcal_min, r.kcal_max, r.carbohidratos], [526, 450, 620, 20]);
});

test('comido aparte es una comida que es sólo él, con su cantidad en el nombre', () => {
  const item = N.itemDeComplemento(tortilla, 2, 'h');
  const c = N.comidaDeComplemento(tortilla, item);
  assert.deepEqual([c.descripcion, c.estado, c.kcal, c.kcal_min, c.kcal_max, c.proteina, c.detalle.length],
    ['Tortilla de maíz (2 piezas)', 'manual', 120, 120, 120, 3, 1]);
});

test('crear, editar y borrar un complemento se ven antes de llegar al servidor y viajan a su ruta', () => {
  let e = N.aplicar({ hoy: '2026-11-23', comidas_hoy: [], complementos: [] }, { tipo: 'complemento.crear', datos: tortilla });
  e = N.aplicar(e, { tipo: 'complemento.crear', datos: tortilla });
  assert.equal(e.complementos.length, 1);
  assert.equal(e.complementos[0].pendiente, true);
  e = N.aplicar(e, { tipo: 'complemento.editar', datos: { id: 'c1', kcal: 52 } });
  assert.equal(e.complementos[0].kcal, 52);
  e = N.aplicar(e, { tipo: 'complemento.borrar', datos: { id: 'c1' } });
  assert.deepEqual(e.complementos, []);
  assert.deepEqual(N.peticion({ tipo: 'complemento.editar', datos: { id: 'c1' } }), { metodo: 'PUT', ruta: '/api/complementos/c1' });
  assert.deepEqual(N.peticion({ tipo: 'complemento.borrar', datos: { id: 'c1' } }), { metodo: 'DELETE', ruta: '/api/complementos/c1' });
});

// ── El plan del nutriólogo ─────────────────────────────────────────────────

const plan = {
  id: 'p1', nombre: 'Plan', comidas: [
    { id: 't1', titulo: 'Desayuno', momento: 'desayuno', dias: [0, 1, 2, 3, 4, 5, 6], opciones: [
      { id: 'o1', texto: '2 huevos', kcal: 250, proteina: 14, carbohidratos: 15, grasa: 13, del_plan: 0 },
      { id: 'o2', texto: 'Avena', kcal: 300, proteina: 10, carbohidratos: 50, grasa: 6, del_plan: 1 }] },
    { id: 't2', titulo: 'Colación', momento: 'snack', dias: [0, 2, 4], opciones: [
      { id: 'o3', texto: 'Manzana', kcal: 95, proteina: 0.5, carbohidratos: 25, grasa: 0.3, del_plan: 1 }] },
  ],
};

test('el 7 de diciembre de 2026 es lunes y el día de la semana no se mueve con la hora', () => {
  assert.equal(N.diaSemana('2026-12-07'), 0);
  assert.equal(N.diaSemana('2026-12-13'), 6);
});

test('lo que toca un día son sólo los tiempos de ese día, y el plan del día es un rango', () => {
  const lunes = N.seguimientoPlan(plan, '2026-12-07', []);
  assert.deepEqual(lunes.tiempos.map(t => t.id), ['t1', 't2']);
  assert.deepEqual(lunes.rango.kcal, [345, 395]);
  const martes = N.seguimientoPlan(plan, '2026-12-08', []);
  assert.deepEqual(martes.tiempos.map(t => t.id), ['t1']);
  assert.equal(martes.pendientes, 1);
});

test('marcar una opción la registra como comida del plan y cuenta para el desvío', () => {
  const tiempo = plan.comidas[0];
  const comida = N.comidaDeOpcion(tiempo, tiempo.opciones[1]);
  assert.equal(comida.plan_opcion_id, 'o2');
  assert.equal(comida.estado, 'manual');
  const extra = { id: 'x', kcal: 400, kcal_min: 400, kcal_max: 400, proteina: 5, carbohidratos: 60, grasa: 15 };
  const s = N.seguimientoPlan(plan, '2026-12-08', [Object.assign({ id: 'c' }, comida), extra]);
  assert.equal(s.completo, true);
  assert.equal(s.tiempos[0].opcionHecha, 'o2');
  // Comido 700; el plan del martes, 250-300: 400 por encima de lo más alto.
  assert.equal(s.desvio.kcal, 400);
});

test('dentro del rango del plan no hay desvío, y por debajo es negativo', () => {
  const huevo = N.comidaDeOpcion(plan.comidas[0], plan.comidas[0].opciones[0]);
  assert.equal(N.seguimientoPlan(plan, '2026-12-08', [huevo]).desvio.kcal, 0);
  assert.equal(N.seguimientoPlan(plan, '2026-12-07', [huevo]).desvio.kcal, -95);
});

test('guardar un plan sin red lo deja como el que se sigue y viaja a su ruta', () => {
  let e = N.aplicar({ hoy: '2026-12-07', comidas_hoy: [], planes: [{ id: 'viejo', nombre: 'V', activo: 1 }] },
                    { tipo: 'plan.crear', datos: plan });
  assert.equal(e.plan.id, 'p1');
  assert.deepEqual(e.planes.map(p => [p.id, p.activo]), [['p1', 1], ['viejo', 0]]);
  e = N.aplicar(e, { tipo: 'plan.borrar', datos: { id: 'p1' } });
  assert.equal(e.plan, null);
  assert.deepEqual(N.peticion({ tipo: 'plan.crear', datos: plan }), { metodo: 'POST', ruta: '/api/planes' });
});

test('los días se dicen en llano', () => {
  assert.equal(N.textoDias([0, 1, 2, 3, 4, 5, 6]), 'todos los días');
  assert.equal(N.textoDias([0, 1, 2, 3, 4]), 'de lunes a viernes');
  assert.equal(N.textoDias([0, 2, 4]), 'lunes, miércoles y viernes');
});

test('descartar lo leído del plan va a su ruta y no cambia lo que se pinta', () => {
  assert.deepEqual(N.peticion({ tipo: 'plan.descartar', datos: { archivo: 'ab12.pdf' } }),
                   { metodo: 'DELETE', ruta: '/api/planes/leidos/ab12.pdf' });
  const base = Object.assign(estadoBase(), { planes: [{ id: 'p', nombre: 'x', activo: 1 }], plan: null });
  const e = N.aplicar(base, { tipo: 'plan.descartar', datos: { archivo: 'ab12.pdf' } });
  assert.deepEqual(e.planes, base.planes);
  assert.equal(e.plan, null);
});

// ── Calentamiento, descanso y ritmo (0.6) ─────────────────────────────────────

test('antes de 100 kg se calienta con 50 × 10 y 70 × 5, redondeados a lo que suma cada toque', () => {
  const m = { unidad: 'kg', incremento: 2.5 };
  assert.deepEqual(N.calentamientos(m, 100), [{ peso: 50, reps: 10, porcentaje: 50 }, { peso: 70, reps: 5, porcentaje: 70 }]);
  // 61 kg: el 50 % (30,5) y el 70 % (42,7) caen en el toque más cercano.
  assert.deepEqual(N.calentamientos(m, 61).map(c => c.peso), [30, 42.5]);
  assert.deepEqual(N.calentamientos({ unidad: 'lb', incremento: 5 }, 135).map(c => c.peso), [70, 95]);
});

test('el aislamiento calienta con una serie y lo que diga la máquina manda', () => {
  assert.equal(N.calentamientos({ unidad: 'kg', incremento: 2.5, tipo: 'aislamiento' }, 40).length, 1);
  assert.deepEqual(N.calentamientos({ unidad: 'kg', incremento: 2.5, calentamientos: 0 }, 100), []);
  assert.deepEqual(N.calentamientos({ unidad: 'kg', incremento: 2.5, calentamientos: 3 }, 100).map(c => [c.peso, c.reps]),
                   [[40, 10], [60, 6], [80, 3]]);
});

test('no hay calentamiento en cardio, con el peso del cuerpo ni con un peso muy bajo', () => {
  assert.deepEqual(N.calentamientos({ unidad: 'cardio', incremento: 5 }, 30), []);
  assert.deepEqual(N.calentamientos({ unidad: 'corporal', incremento: 2.5 }, 20), []);
  assert.deepEqual(N.calentamientos({ unidad: 'kg', incremento: 2.5 }, 7.5), []);
  assert.deepEqual(N.calentamientos({ unidad: 'kg', incremento: 2.5 }, 0), []);
  // En una pila de placas, sin repetir el mismo pasador dos veces.
  assert.deepEqual(N.calentamientos({ unidad: 'placa', incremento: 1 }, 4).map(c => c.peso), [2, 3]);
});

test('el peso de trabajo es la última serie de trabajo de hoy o la más pesada de la última vez', () => {
  assert.equal(N.pesoDeTrabajo(prensa, []), 42.5);
  const hoy = [{ maquina_id: 'm1', peso: 45, reps: 6 }, { maquina_id: 'm1', peso: 20, reps: 10, calentamiento: 1 }];
  assert.equal(N.pesoDeTrabajo(prensa, hoy), 45);
  assert.equal(N.pesoDeTrabajo({ id: 'n', ultima: null, peso_inicial: null }, []), null);
});

test('el calentamiento no es la última serie de hoy, ni una marca, ni hace hecha una máquina de la rutina', () => {
  const cal = [{ maquina_id: 'm1', peso: 20, reps: 10, calentamiento: 1 }];
  assert.deepEqual(N.propuesta(prensa, cal), { peso: 40, reps: 10, origen: 'ultima' });
  const conTrabajo = [{ maquina_id: 'm1', peso: 47.5, reps: 5, calentamiento: 1 }];
  assert.equal(N.esMarca(prensa, 45, 5, conTrabajo), 'peso');
  const er = N.estadoRutina({ maquinas: ['m1'] }, [prensa], cal);
  assert.equal(er.hechas, 0);
  assert.equal(N.resumenHoy({ series_hoy: cal }).series, 0);
  // Al pasar la medianoche, «la última vez» se rehace sin el calentamiento.
  const e = N.avanzarDia({ hoy: '2026-11-05', maquinas: [prensa], series_hoy: cal.concat([{ maquina_id: 'm1', peso: 45, reps: 8 }]),
                           comidas_hoy: [], historial: [] }, '2026-11-06');
  assert.deepEqual(e.maquinas[0].ultima.series, [{ peso: 45, reps: 8 }]);
  assert.equal(e.historial[0].series, 1);
});

test('el descanso sugerido es el de la máquina, si no el de su tipo, si no el general, y dice por qué', () => {
  assert.deepEqual(N.descansoSugerido({ descanso: 100, tipo: 'compuesto' }, { descanso: 90 }), { segundos: 100, motivo: 'el de esta máquina' });
  assert.deepEqual(N.descansoSugerido({ descanso: null, tipo: 'compuesto' }, { descanso: 90 }), { segundos: 150, motivo: 'por ser compuesto' });
  assert.deepEqual(N.descansoSugerido({ descanso: null, tipo: 'aislamiento' }, { descanso: 90 }), { segundos: 75, motivo: 'por ser aislamiento' });
  assert.deepEqual(N.descansoSugerido({ descanso: null, tipo: null }, { descanso: 120 }), { segundos: 120, motivo: 'el general de Ajustes' });
});

test('el ritmo 3-1-1 se explica y da el tiempo del recorrido de una serie', () => {
  assert.deepEqual(N.textoTempo('3-1-1', 10), { porRep: 5, serie: 50, texto: 'Baja en 3 s, pausa 1 s, sube en 1 s' });
  assert.equal(N.textoTempo('2-0-1', 8).texto, 'Baja en 2 s, sin pausa, sube en 1 s');
  assert.equal(N.textoTempo('lento', 8), null);
  assert.equal(N.textoTempo(null, 8), null);
});

// ── Lo que propone el asistente ───────────────────────────────────────────────

test('aplicar la comida que propone el asistente es guardar una comida estimada con su id y su hora', () => {
  const c = N.comidaDePropuesta({ comida_id: 'c1', fecha: '2026-12-16', hora: '14:30', descripcion: 'Tacos',
                                  kcal: 520, proteina: 22, carbohidratos: 68, grasa: 18 });
  assert.equal(c.id, 'c1');
  assert.equal(c.estado, 'estimada');
  assert.equal(c.momento, 'comida');
  assert.equal(new Date(c.hecha).getHours(), 14);
  assert.deepEqual([c.kcal, c.kcal_min, c.kcal_max, c.proteina], [520, 416, 624, 22]);
  assert.deepEqual(N.peticion({ tipo: 'comida.crear', datos: c }), { metodo: 'POST', ruta: '/api/comidas' });
});

test('marcar una propuesta va por la cola y lo aplicado ya no se descarta', () => {
  const base = { hoy: '2026-12-16', maquinas: [], series_hoy: [], comidas_hoy: [],
                 asistente: [{ id: 'r1', rol: 'claude', propuestas: [{ estado: 'pendiente' }, { estado: 'aplicada' }] }] };
  const op = { tipo: 'asistente.propuesta', datos: { id: 'r1', indice: 0, estado: 'aplicada' } };
  assert.deepEqual(N.peticion(op), { metodo: 'PUT', ruta: '/api/asistente/mensajes/r1/propuestas/0' });
  const e = N.aplicar(N.aplicar(base, op), { tipo: 'asistente.propuesta', datos: { id: 'r1', indice: 1, estado: 'descartada' } });
  assert.deepEqual(e.asistente[0].propuestas.map(p => p.estado), ['aplicada', 'aplicada']);
  assert.equal(base.asistente[0].propuestas[0].estado, 'pendiente');
});

test('las negritas del asistente se pintan y una etiqueta que escriba el modelo sigue escapada', () => {
  const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  assert.equal(N.conNegritas(esc('- **Orden:** prensa primero')), '- <b>Orden:</b> prensa primero');
  assert.equal(N.conNegritas(esc('**<img src=x onerror=alert(1)>**')),
               '<b>&lt;img src=x onerror=alert(1)&gt;</b>');
  assert.equal(N.conNegritas('3 * 4 ** sin cerrar'), '3 * 4 ** sin cerrar');
});
