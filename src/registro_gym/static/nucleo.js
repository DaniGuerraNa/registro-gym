/* Lógica pura de la app: sin DOM, sin red, sin almacenamiento.
 *
 * Vive aparte para poder ejecutarse tal cual en node desde los tests
 * (tests/test_nucleo_js.py). Lo que decide qué se ve —qué se propone en una
 * serie, cómo queda el estado con operaciones aún sin enviar, si algo es una
 * marca personal— está aquí; app.js sólo lo pinta.
 */
(function (raiz) {
  'use strict';

  const MACROS = ['proteina', 'carbohidratos', 'grasa'];

  function dosDigitos(n) { return String(n).padStart(2, '0'); }

  /* Redondeo a un decimal sin el tropiezo de la coma flotante: 0,7 × 1,5
     da 1,0499999… y Math.round lo bajaría a 1,0. */
  function r1(x) { return Math.round(x * 10 + 1e-7) / 10; }

  /* El día lo decide el teléfono, en su hora local: a las 23:30 sigue siendo
     «hoy» aunque en UTC ya sea mañana. */
  function fechaLocal(d) {
    d = d || new Date();
    return d.getFullYear() + '-' + dosDigitos(d.getMonth() + 1) + '-' + dosDigitos(d.getDate());
  }

  function sumarDias(fecha, dias) {
    const [a, m, d] = fecha.split('-').map(Number);
    const f = new Date(a, m - 1, d + dias, 12);
    return fechaLocal(f);
  }

  function momentoPorHora(hora) {
    if (hora >= 5 && hora < 11) return 'desayuno';
    if (hora >= 13 && hora < 17) return 'comida';
    if (hora >= 19 || hora < 5) return 'cena';
    return 'snack';
  }

  function numero(n, decimales) {
    if (n === null || n === undefined || n === '' || isNaN(n)) return '';
    const f = Math.pow(10, decimales === undefined ? 1 : decimales);
    const r = Math.round(Number(n) * f) / f;
    return String(r).replace('.', ',');
  }

  function miles(n) {
    if (n === null || n === undefined || isNaN(n)) return '–';
    return Math.round(n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, '.');
  }

  function textoPeso(peso, unidad) {
    if (unidad === 'placa') return 'placa ' + numero(peso);
    if (unidad === 'corporal') return peso ? '+' + numero(peso) + ' kg' : 'corporal';
    return numero(peso) + ' ' + (unidad || 'kg');
  }

  /* Cardio: lo que se apuntó y nada más. «30 min · 9,5 km · 210 kcal». */
  function textoCardio(s) {
    const partes = [];
    if (s.minutos) partes.push(numero(s.minutos, 0) + ' min');
    if (s.distancia) partes.push(numero(s.distancia, 2) + ' km');
    if (s.kcal) partes.push(miles(s.kcal) + ' kcal');
    return partes.join(' · ');
  }

  function textoSerie(s, unidad) {
    if (unidad === 'cardio') return textoCardio(s);
    if (unidad === 'placa') return 'P' + numero(s.peso) + ' × ' + s.reps;
    if (unidad === 'corporal') return (s.peso ? '+' + numero(s.peso) : 'C') + ' × ' + s.reps;
    return numero(s.peso) + ' × ' + s.reps;
  }

  /* Unas series en una línea corta. Si todas llevan el mismo peso —lo
     normal—, el peso una vez y las repeticiones detrás: «60 kg × 10, 10, 9»
     cabe en la fila de un teléfono; «60 × 10 · 60 × 10 · 60 × 9» no. */
  function resumenSeries(series, unidad) {
    if (!series || !series.length) return '';
    if (unidad === 'cardio') return series.map(textoCardio).join(' · ');
    const mismoPeso = series.every(s => s.peso === series[0].peso);
    if (mismoPeso) return textoPeso(series[0].peso, unidad) + ' × ' + series.map(s => s.reps).join(', ');
    return series.map(s => textoSerie(s, unidad)).join(' · ');
  }

  /* 1RM por Epley, la misma fórmula que el servidor (gym.rm_estimado). */
  function rm(peso, reps) {
    return reps <= 1 ? peso : peso * (1 + reps / 30);
  }

  /* Lo que se propone al abrir una máquina, por orden:
     1. la última serie de hoy en esa máquina (casi siempre se repite el peso);
     2. la primera serie de la última vez;
     3. lo que traía la lista de alta;
     4. nada conocido: 0 y 10. */
  function propuesta(maquina, seriesHoy) {
    if (maquina.unidad === 'cardio') return propuestaCardio(maquina, seriesHoy);
    // El calentamiento no es «la última de hoy»: tras 40 × 10 se vuelve a 100.
    const deHoy = trabajo(seriesHoy).filter(s => s.maquina_id === maquina.id);
    if (deHoy.length) {
      const u = deHoy[deHoy.length - 1];
      return { peso: u.peso, reps: u.reps, origen: 'hoy' };
    }
    if (maquina.ultima && maquina.ultima.series && maquina.ultima.series.length) {
      const p = maquina.ultima.series[0];
      return { peso: p.peso, reps: p.reps, origen: 'ultima' };
    }
    if (maquina.peso_inicial !== null && maquina.peso_inicial !== undefined) {
      return { peso: maquina.peso_inicial, reps: maquina.reps_inicial || 10, origen: 'lista' };
    }
    return { peso: 0, reps: maquina.reps_inicial || 10, origen: 'nada' };
  }

  /* En el cardio, lo mismo que la vez anterior (la de hoy si ya hubo, si no la
     última sesión). Sin nada conocido, vacío: unos minutos inventados serían
     una cifra que nadie eligió. */
  function propuestaCardio(maquina, seriesHoy) {
    const deHoy = (seriesHoy || []).filter(s => s.maquina_id === maquina.id);
    const de = (s, origen) => ({ peso: 0, reps: 0, minutos: s.minutos === undefined ? null : s.minutos,
                                 distancia: s.distancia === undefined ? null : s.distancia,
                                 kcal: s.kcal === undefined ? null : s.kcal, origen });
    if (deHoy.length) return de(deHoy[deHoy.length - 1], 'hoy');
    if (maquina.ultima && maquina.ultima.series && maquina.ultima.series.length) return de(maquina.ultima.series[0], 'ultima');
    return de({}, 'nada');
  }

  function ajustar(valor, paso, signo, minimo) {
    const n = Math.round((Number(valor || 0) + signo * paso) * 100) / 100;
    return Math.max(minimo || 0, n);
  }

  /* ¿Esta serie supera lo mejor de esa máquina? Se compara con las sesiones
     anteriores (la `marca` que manda el servidor) y con lo ya hecho hoy. */
  function esMarca(maquina, peso, reps, seriesHoy, cardio) {
    const previas = trabajo(seriesHoy).filter(s => s.maquina_id === maquina.id);
    if (maquina.unidad === 'cardio') {
      if (!maquina.marca && !previas.length) return null;
      const mk = maquina.marca || {};
      let km = mk.distancia_max || 0;
      let min = mk.minutos_max || 0;
      for (const s of previas) { km = Math.max(km, s.distancia || 0); min = Math.max(min, s.minutos || 0); }
      const c = cardio || {};
      if ((c.distancia || 0) > km + 1e-9) return 'distancia';
      if ((c.minutos || 0) > min + 1e-9) return 'minutos';
      return null;
    }
    let pesoMax = maquina.marca ? maquina.marca.peso_max : 0;
    let rmMax = maquina.marca ? maquina.marca.rm_max : 0;
    if (!maquina.marca && !previas.length) return null;  // la primera vez no es una marca
    for (const s of previas) {
      pesoMax = Math.max(pesoMax, s.peso);
      rmMax = Math.max(rmMax, rm(s.peso, s.reps));
    }
    if (peso > pesoMax) return 'peso';
    if (rm(peso, reps) > rmMax + 0.05) return 'rm';
    return null;
  }

  /* El cardio no es una serie: se cuenta aparte, en minutos. */
  function esCardio(s) { return s.minutos !== null && s.minutos !== undefined; }

  /* Las series de calentamiento se guardan para que se vea lo hecho, pero no
     son trabajo: ni la última vez, ni marcas, ni progreso, ni lo que se
     propone, ni «hecha» en una rutina. Igual que en el servidor. */
  function esCalentamiento(s) { return !!(s && s.calentamiento); }
  function trabajo(series) { return (series || []).filter(s => !esCalentamiento(s)); }

  function resumenHoy(estado) {
    const series = trabajo(estado.series_hoy);
    const maquinas = new Set(series.map(s => s.maquina_id));
    const volumen = series.reduce((t, s) => t + s.peso * s.reps, 0);
    const cardio = series.filter(esCardio).reduce((t, s) => t + s.minutos, 0);
    return { series: series.filter(s => !esCardio(s)).length, maquinas: maquinas.size,
             volumen: Math.round(volumen), cardio: Math.round(cardio) };
  }

  function totales(comidas) {
    const contadas = comidas.filter(c => c.kcal !== null && c.kcal !== undefined);
    const t = {
      kcal: Math.round(contadas.reduce((a, c) => a + c.kcal, 0)),
      kcal_min: Math.round(contadas.reduce((a, c) => a + (c.kcal_min || c.kcal), 0)),
      kcal_max: Math.round(contadas.reduce((a, c) => a + (c.kcal_max || c.kcal), 0)),
      pendientes: comidas.length - contadas.length,
    };
    for (const m of MACROS) t[m] = r1(contadas.reduce((a, c) => a + (c[m] || 0), 0));
    return t;
  }

  /* Recalcula una estimación tras editar sus ingredientes. Misma regla que el
     servidor (estimador.normalizar_comida): el total es la suma, y el rango
     conserva la proporción que dio el modelo. */
  function recalcular(est) {
    const items = (est.items || []).filter(i => !i.quitado);
    const factor = i => (i.factor === undefined ? 1 : i.factor);
    const nuevo = Object.assign({}, est);
    const base = est.kcal_base || est.kcal || 0;
    const bajo = base ? (est.kcal_min_base || est.kcal_min || base) / base : 0.85;
    const alto = base ? (est.kcal_max_base || est.kcal_max || base) / base : 1.15;
    nuevo.kcal_base = base;
    nuevo.kcal_min_base = est.kcal_min_base || est.kcal_min;
    nuevo.kcal_max_base = est.kcal_max_base || est.kcal_max;
    if (items.length || (est.items || []).length) {
      nuevo.kcal = Math.round(items.reduce((a, i) => a + i.kcal * factor(i), 0));
      for (const m of MACROS) {
        nuevo[m] = r1(items.reduce((a, i) => a + (i[m] || 0) * factor(i), 0));
      }
    }
    nuevo.kcal_min = Math.round(nuevo.kcal * Math.min(bajo, 1));
    nuevo.kcal_max = Math.round(nuevo.kcal * Math.max(alto, 1));
    return nuevo;
  }

  /* El detalle que se guarda: cada ingrediente ya con su factor aplicado. */
  function detalleFinal(est) {
    return (est.items || []).filter(i => !i.quitado).map(i => {
      const f = i.factor === undefined ? 1 : i.factor;
      const d = { nombre: i.nombre, cantidad: f === 1 ? i.cantidad : i.cantidad + ' ×' + numero(f),
                  kcal: Math.round(i.kcal * f) };
      for (const m of MACROS) d[m] = r1((i[m] || 0) * f);
      return d;
    });
  }

  // ── Platillos ───────────────────────────────────────────────────────────────
  //
  // Un ingrediente lleva su cantidad, su unidad y sus calorías, macros y
  // margen (kcal_min, kcal_max) *por esa cantidad*. Al ajustar se escala
  // siempre desde lo guardado (`base`), nunca desde el último ajuste: subir
  // y bajar veinte veces vuelve exactamente a lo que se pesó.

  function r2(x) { return Math.round(x * 100 + 1e-7) / 100; }

  function conBase(ing) {
    const base = Object.assign({}, ing);
    delete base.base;
    delete base.quitado;
    return Object.assign({}, ing, { base: ing.base || base });
  }

  function vacio(v) { return v === null || v === undefined || v === ''; }

  /* Lo que no se sabía sigue sin saberse: un ingrediente aún sin calorías no
     pasa a tener 0 por cambiarle la cantidad. */
  function escalar(ing, cantidad) {
    const b = ing.base || ing;
    const k = b.cantidad ? cantidad / b.cantidad : 1;
    const por = v => (vacio(v) ? v : v * k);
    const r = Object.assign({}, ing, { cantidad });
    r.kcal = por(b.kcal);
    for (const m of MACROS) r[m] = por(b[m]);
    r.kcal_min = por(vacio(b.kcal_min) ? b.kcal : b.kcal_min);
    r.kcal_max = por(vacio(b.kcal_max) ? b.kcal : b.kcal_max);
    return r;
  }

  /* Un campo del editor de platillos. Cambiar la cantidad escala desde lo
     guardado (2 tortillas → 3 sube las calorías); escribir un número a mano
     lo da por medido: pasa a ser la base, y las calorías escritas no tienen
     margen. Una cantidad vacía o a medio teclear no toca nada más. */
  function cambiarCampo(ing, campo, valor) {
    if (campo === 'cantidad') return valor > 0 ? escalar(ing, valor) : Object.assign({}, ing, { cantidad: valor });
    const nuevo = Object.assign({}, ing, { [campo]: valor });
    if (campo === 'nombre' || campo === 'unidad') {
      nuevo.base = Object.assign({}, ing.base || ing, { [campo]: valor });
      return nuevo;
    }
    if (campo === 'kcal') { nuevo.kcal_min = valor; nuevo.kcal_max = valor; }
    delete nuevo.base;
    return conBase(nuevo);
  }

  /* Lo que suma cada toque de + / −. Depende de lo que se guardó, no de la
     cantidad de ahora, para que bajar y volver a subir dé lo mismo. */
  function pasoCantidad(unidad, cantidad) {
    if (unidad === 'g' || unidad === 'ml') return cantidad < 50 ? 5 : cantidad < 300 ? 10 : 25;
    if (unidad === 'taza' || unidad === 'porción' || unidad === 'kg' || unidad === 'l') return 0.5;
    return 1;
  }

  /* Menos no llega nunca a cero: para no comerlo está «Quitar». */
  function cambiarCantidad(ing, signo) {
    const b = ing.base || ing;
    const nueva = r2(ing.cantidad + signo * pasoCantidad(b.unidad, b.cantidad));
    return nueva > 0 ? escalar(ing, nueva) : ing;
  }

  function totalPlatillo(ingredientes) {
    const vivos = (ingredientes || []).filter(i => !i.quitado);
    const suma = f => vivos.reduce((a, i) => a + (f(i) || 0), 0);
    const t = {
      kcal: Math.round(suma(i => i.kcal)),
      kcal_min: Math.round(suma(i => (i.kcal_min === undefined || i.kcal_min === null ? i.kcal : i.kcal_min))),
      kcal_max: Math.round(suma(i => (i.kcal_max === undefined || i.kcal_max === null ? i.kcal : i.kcal_max))),
    };
    for (const m of MACROS) t[m] = r1(suma(i => i[m]));
    return t;
  }

  /* La lista tal como se guarda en el platillo: sin lo quitado ni la base. */
  function ingredientesParaGuardar(items) {
    return (items || []).filter(i => !i.quitado).map(i => {
      const d = { nombre: String(i.nombre || '').trim(), cantidad: r2(i.cantidad), unidad: i.unidad || 'porción',
                  kcal: r1(i.kcal || 0) };
      for (const m of MACROS) d[m] = r1(i[m] || 0);
      d.kcal_min = r1(i.kcal_min === undefined || i.kcal_min === null ? d.kcal : i.kcal_min);
      d.kcal_max = r1(i.kcal_max === undefined || i.kcal_max === null ? d.kcal : i.kcal_max);
      return d;
    });
  }

  function mismosIngredientes(a, b) {
    const x = ingredientesParaGuardar(a);
    const y = ingredientesParaGuardar(b);
    return x.length === y.length && x.every((i, n) => JSON.stringify(i) === JSON.stringify(y[n]));
  }

  const PLURALES = { 'porción': 'porciones', g: 'g', ml: 'ml', kg: 'kg', l: 'l', oz: 'oz' };
  function textoCantidad(cantidad, unidad) {
    const u = unidad || 'porción';
    const plural = PLURALES[u] || (/[aeiouáéó]$/.test(u) ? u + 's' : u + 'es');
    return numero(cantidad, 2) + ' ' + (Math.abs(cantidad - 1) < 1e-9 ? u : plural);
  }

  /* Lo que escribe el modelo («2 piezas», «1/2 taza», «30g», «media taza»)
     en número y unidad. Sin número, una porción; con número y sin unidad
     conocida («2 medianos»), piezas. */
  const FRACCIONES = { '½': 0.5, '¼': 0.25, '¾': 0.75, '⅓': 1 / 3, '⅔': 2 / 3 };
  const PALABRAS = { un: 1, una: 1, uno: 1, medio: 0.5, media: 0.5, dos: 2, tres: 3, cuatro: 4, cinco: 5 };
  const UNIDADES = [
    [/^(g|gr|grs|gramos?)$/, 'g'], [/^(kg|kilos?|kilogramos?)$/, 'kg'], [/^(ml|mililitros?)$/, 'ml'],
    [/^(l|litros?)$/, 'l'], [/^(piezas?|pzas?|pz|unidad|unidades)$/, 'pieza'], [/^porci[oó]n(es)?$/, 'porción'],
    [/^tazas?$/, 'taza'], [/^(cucharadas?|cdas?)$/, 'cucharada'], [/^(cucharaditas?|cditas?)$/, 'cucharadita'],
    [/^rebanadas?$/, 'rebanada'], [/^vasos?$/, 'vaso'], [/^(oz|onzas?)$/, 'oz'],
  ];
  function leerCantidad(texto) {
    let t = String(texto || '').toLowerCase().trim();
    let factor = 1;
    const f = t.match(/×\s*(\d+(?:[.,]\d+)?)\s*$/);
    if (f) { factor = Number(f[1].replace(',', '.')); t = t.slice(0, f.index).trim(); }
    let cantidad = null;
    const n = t.match(/^(\d+(?:[.,]\d+)?)(?:\s*\/\s*(\d+))?/);
    if (n) {
      cantidad = Number(n[1].replace(',', '.')) / (n[2] ? Number(n[2]) : 1);
      t = t.slice(n[0].length).trim();
    } else if (FRACCIONES[t[0]] !== undefined) {
      cantidad = FRACCIONES[t[0]];
      t = t.slice(1).trim();
    } else {
      const p = t.match(/^([a-záéíóúñ]+)\s*/);
      if (p && PALABRAS[p[1]] !== undefined) { cantidad = PALABRAS[p[1]]; t = t.slice(p[0].length); }
    }
    const palabra = (t.match(/^([a-záéíóúñ]+)/) || [])[1] || '';
    const u = UNIDADES.find(([re]) => re.test(palabra));
    const unidad = u ? u[1] : cantidad === null ? 'porción' : 'pieza';
    return { cantidad: r2((cantidad === null || !(cantidad > 0) ? 1 : cantidad) * factor), unidad };
  }

  /* Una estimación ya corregida (con sus factores y lo quitado) como
     ingredientes de platillo. El margen del modelo se reparte en proporción,
     así que el platillo da exactamente el mismo total y el mismo rango. */
  function ingredientesDeEstimacion(est) {
    const vivos = (est.items || []).filter(i => !i.quitado);
    const fac = i => (i.factor === undefined ? 1 : i.factor);
    const suma = vivos.reduce((a, i) => a + (i.kcal || 0) * fac(i), 0);
    const bajo = suma && est.kcal_min ? est.kcal_min / suma : 1;
    const alto = suma && est.kcal_max ? est.kcal_max / suma : 1;
    return vivos.map(i => {
      const c = leerCantidad(i.cantidad);
      const d = { nombre: i.nombre, cantidad: r2(c.cantidad * fac(i)), unidad: c.unidad, kcal: (i.kcal || 0) * fac(i) };
      for (const m of MACROS) d[m] = (i[m] || 0) * fac(i);
      d.kcal_min = d.kcal * Math.min(bajo, 1);
      d.kcal_max = d.kcal * Math.max(alto, 1);
      return d;
    });
  }

  /* Una comida ya registrada como ingredientes de platillo. Si se corrigió a
     mano después de estimarla, sus ingredientes se escalan para que el
     platillo dé lo registrado y no la estimación vieja. Sin detalle (puesta
     a mano), es un solo ingrediente: la comida entera. */
  function ingredientesDeComida(c) {
    const detalle = c.detalle || [];
    if (!detalle.length) {
      const d = { nombre: c.descripcion || 'Comida', cantidad: 1, unidad: 'porción', kcal: c.kcal || 0 };
      for (const m of MACROS) d[m] = c[m] || 0;
      d.kcal_min = c.kcal_min || d.kcal;
      d.kcal_max = c.kcal_max || d.kcal;
      return [d];
    }
    const k = {};
    for (const campo of ['kcal'].concat(MACROS)) {
      const suma = detalle.reduce((a, i) => a + (i[campo] || 0), 0);
      const total = c[campo];
      k[campo] = total !== null && total !== undefined && suma > 0 && Math.abs(total - suma) > 0.5 ? total / suma : 1;
    }
    const bajo = c.kcal ? (c.kcal_min || c.kcal) / c.kcal : 1;
    const alto = c.kcal ? (c.kcal_max || c.kcal) / c.kcal : 1;
    return detalle.map(i => {
      const q = i.num ? { cantidad: i.num, unidad: i.unidad || 'porción' } : leerCantidad(i.cantidad);
      const d = { nombre: i.nombre, cantidad: q.cantidad, unidad: q.unidad, kcal: (i.kcal || 0) * k.kcal };
      for (const m of MACROS) d[m] = (i[m] || 0) * k[m];
      d.kcal_min = i.kcal_min !== undefined && i.kcal_min !== null ? i.kcal_min * k.kcal : d.kcal * Math.min(bajo, 1);
      d.kcal_max = i.kcal_max !== undefined && i.kcal_max !== null ? i.kcal_max * k.kcal : d.kcal * Math.max(alto, 1);
      return d;
    });
  }

  /* Lo que se guarda al registrar un platillo, tal como quedó ajustado. Es
     una comida normal: el platillo no cambia. */
  function comidaDePlatillo(platillo, items) {
    const vivos = (items || []).filter(i => !i.quitado);
    const t = totalPlatillo(vivos);
    const detalle = vivos.map(i => {
      const d = { nombre: i.nombre, cantidad: textoCantidad(i.cantidad, i.unidad), num: r2(i.cantidad),
                  unidad: i.unidad || 'porción', kcal: Math.round(i.kcal || 0) };
      for (const m of MACROS) d[m] = r1(i[m] || 0);
      d.kcal_min = Math.round(i.kcal_min === undefined || i.kcal_min === null ? i.kcal || 0 : i.kcal_min);
      d.kcal_max = Math.round(i.kcal_max === undefined || i.kcal_max === null ? i.kcal || 0 : i.kcal_max);
      return d;
    });
    return Object.assign({ descripcion: platillo.nombre, platillo_id: platillo.id, estado: 'manual', detalle,
                           supuestos: '' }, t);
  }

  // ── Complementos ────────────────────────────────────────────────────────────
  //
  // Lo que se añade a veces a una comida (tortillas, un refresco): una sola
  // cosa con sus calorías por su cantidad. Se escala como un ingrediente de
  // platillo, siempre desde lo guardado, y se vuelve un renglón más del
  // detalle de una comida, con la hora en que se añadió.

  function conBaseComplemento(c) {
    return conBase({ nombre: c.nombre, cantidad: c.cantidad, unidad: c.unidad || 'pieza', kcal: c.kcal || 0,
                     proteina: c.proteina || 0, carbohidratos: c.carbohidratos || 0, grasa: c.grasa || 0,
                     kcal_min: c.kcal || 0, kcal_max: c.kcal || 0 });
  }

  /* El renglón del detalle de una comida: `cantidad` es cuántas (en su
     unidad), `hecha` el instante ISO en que se añadió. */
  function itemDeComplemento(c, cantidad, hecha) {
    const i = escalar(conBaseComplemento(c), cantidad);
    const d = { nombre: c.nombre, cantidad: textoCantidad(cantidad, i.unidad), num: r2(cantidad),
                unidad: i.unidad, kcal: Math.round(i.kcal || 0) };
    for (const m of MACROS) d[m] = r1(i[m] || 0);
    d.kcal_min = d.kcal;
    d.kcal_max = d.kcal;
    d.complemento_id = c.id;
    d.hecha = hecha;
    return d;
  }

  /* Los complementos de una comida, uno por complemento aunque se añadiera
     en varias veces: cuánto lleva, lo que suma y la hora de la primera vez. */
  function complementosDeComida(comida) {
    const grupos = [];
    for (const d of (comida && comida.detalle) || []) {
      if (!d.complemento_id) continue;
      let g = grupos.find(x => x.complemento_id === d.complemento_id);
      if (!g) {
        g = { complemento_id: d.complemento_id, nombre: d.nombre, unidad: d.unidad || 'pieza', num: 0, kcal: 0, hecha: d.hecha || null };
        for (const m of MACROS) g[m] = 0;
        grupos.push(g);
      }
      g.num = r2(g.num + (d.num || 0));
      g.kcal += d.kcal || 0;
      for (const m of MACROS) g[m] += d[m] || 0;
      if (d.hecha && (!g.hecha || d.hecha < g.hecha)) g.hecha = d.hecha;
    }
    for (const g of grupos) {
      g.cantidad = textoCantidad(g.num, g.unidad);
      g.kcal = Math.round(g.kcal);
      for (const m of MACROS) g[m] = r1(g[m]);
    }
    return grupos;
  }

  /* Lo que cambia de una comida al dejar un complemento en `cantidad` (0 lo
     quita): su detalle, con un solo renglón para él aunque antes hubiera
     varios, y su suma. Lo de cada unidad sale de lo que ya llevaba —lo que se
     apuntó al comerlo, aunque el complemento se editara después—; si no lo
     llevaba, del complemento. El margen que traía la comida se conserva. */
  function ponerComplemento(comida, complemento, cantidad, hecha) {
    const id = complemento.id;
    const detalle = comida.detalle || [];
    const viejos = detalle.filter(d => d.complemento_id === id);
    const suma = f => viejos.reduce((a, d) => a + (f(d) || 0), 0);
    const quita = { kcal: suma(d => d.kcal), kcal_min: suma(d => (vacio(d.kcal_min) ? d.kcal : d.kcal_min)),
                    kcal_max: suma(d => (vacio(d.kcal_max) ? d.kcal : d.kcal_max)) };
    for (const m of MACROS) quita[m] = suma(d => d[m]);
    let nuevo = null;
    if (cantidad > 0) {
      const lleva = suma(d => d.num);
      if (viejos.length && lleva > 0) {
        const k = cantidad / lleva;
        const g = complementosDeComida({ detalle: viejos })[0];
        nuevo = { nombre: g.nombre, cantidad: textoCantidad(cantidad, g.unidad), num: r2(cantidad), unidad: g.unidad,
                  kcal: Math.round(quita.kcal * k) };
        for (const m of MACROS) nuevo[m] = r1(quita[m] * k);
        nuevo.kcal_min = nuevo.kcal;
        nuevo.kcal_max = nuevo.kcal;
        nuevo.complemento_id = id;
        nuevo.hecha = g.hecha || hecha;
      } else {
        nuevo = itemDeComplemento(complemento, cantidad, hecha);
      }
    }
    // Donde estaba el primero, para que no salte de sitio al cambiarle la cantidad.
    const lista = [];
    let puesto = false;
    for (const d of detalle) {
      if (d.complemento_id !== id) lista.push(d);
      else if (!puesto && nuevo) { lista.push(nuevo); puesto = true; }
    }
    if (nuevo && !puesto) lista.push(nuevo);
    const kcal = comida.kcal || 0;
    const pone = nuevo || { kcal: 0, kcal_min: 0, kcal_max: 0, proteina: 0, carbohidratos: 0, grasa: 0 };
    const datos = {
      id: comida.id,
      detalle: lista,
      kcal: Math.max(0, Math.round(kcal - quita.kcal + pone.kcal)),
      kcal_min: Math.max(0, Math.round((vacio(comida.kcal_min) ? kcal : comida.kcal_min) - quita.kcal_min + pone.kcal_min)),
      kcal_max: Math.max(0, Math.round((vacio(comida.kcal_max) ? kcal : comida.kcal_max) - quita.kcal_max + pone.kcal_max)),
    };
    for (const m of MACROS) datos[m] = Math.max(0, r1((comida[m] || 0) - quita[m] + (pone[m] || 0)));
    return datos;
  }

  /* Comido aparte: una comida que es sólo él. */
  function comidaDeComplemento(c, item) {
    const d = { descripcion: c.nombre + ' (' + item.cantidad + ')', estado: 'manual', detalle: [item], supuestos: '',
                kcal: item.kcal, kcal_min: item.kcal_min, kcal_max: item.kcal_max };
    for (const m of MACROS) d[m] = item[m];
    return d;
  }

  // ── El estado con lo que aún no ha llegado al servidor ──────────────────────

  function copia(estado) {
    return Object.assign({}, estado, {
      maquinas: (estado.maquinas || []).slice(),
      series_hoy: (estado.series_hoy || []).slice(),
      comidas_hoy: (estado.comidas_hoy || []).slice(),
      rutinas: (estado.rutinas || []).slice(),
      platillos: (estado.platillos || []).slice(),
      complementos: (estado.complementos || []).slice(),
      historial: (estado.historial || []).slice(),
      planes: (estado.planes || []).slice(),
      asistente: (estado.asistente || []).slice(),
      ajustes: Object.assign({}, estado.ajustes || {}),
    });
  }

  /* Aplica una operación pendiente al estado del servidor. Es la misma
     operación que irá en la cola: lo que se ve sin red es exactamente lo que
     el servidor tendrá al sincronizar. */
  function aplicar(estado, op) {
    const e = copia(estado);
    const d = op.datos || {};
    switch (op.tipo) {
      case 'serie.crear':
        if (d.fecha === e.hoy && !e.series_hoy.some(s => s.id === d.id)) {
          e.series_hoy.push(Object.assign({ notas: '' }, d, { pendiente: true }));
        }
        break;
      case 'serie.editar':
        e.series_hoy = e.series_hoy.map(s => (s.id === d.id ? Object.assign({}, s, d, { pendiente: true }) : s));
        break;
      case 'serie.borrar':
        e.series_hoy = e.series_hoy.filter(s => s.id !== d.id);
        break;
      case 'maquina.crear':
        if (!e.maquinas.some(m => m.id === d.id)) {
          e.maquinas.push(Object.assign({ grupo: '', notas: '', foto: null, unidad: 'kg', incremento: 2.5,
                                          peso_inicial: null, reps_inicial: null, archivada: 0,
                                          ultima: null, marca: null }, d, { pendiente: true }));
        }
        break;
      case 'maquina.editar':
        e.maquinas = e.maquinas
          .map(m => (m.id === d.id ? Object.assign({}, m, d, { pendiente: true }) : m))
          .filter(m => !m.archivada);
        break;
      case 'comida.crear':
        if (d.fecha === e.hoy && !e.comidas_hoy.some(c => c.id === d.id)) {
          e.comidas_hoy.push(Object.assign({ detalle: [], supuestos: '' }, d, { pendiente: true }));
        }
        break;
      case 'comida.editar':
        e.comidas_hoy = e.comidas_hoy.map(c => (c.id === d.id ? Object.assign({}, c, d, { pendiente: true }) : c));
        break;
      case 'comida.borrar':
        e.comidas_hoy = e.comidas_hoy.filter(c => c.id !== d.id);
        break;
      case 'ajustes.guardar':
        Object.assign(e.ajustes, d);
        break;
      case 'rutina.crear':
        if (!e.rutinas.some(r => r.id === d.id)) e.rutinas.push(Object.assign({ orden: 0, maquinas: [] }, d, { pendiente: true }));
        break;
      case 'rutina.editar':
        e.rutinas = e.rutinas.map(r => (r.id === d.id ? Object.assign({}, r, d, { pendiente: true }) : r));
        break;
      case 'rutina.borrar':
        e.rutinas = e.rutinas.filter(r => r.id !== d.id);
        break;
      case 'platillo.crear':
        if (!e.platillos.some(p => p.id === d.id)) {
          e.platillos.push(Object.assign({ orden: 0 }, d, totalPlatillo(d.ingredientes || []), { pendiente: true }));
        }
        break;
      case 'platillo.editar':
        e.platillos = e.platillos.map(p => (p.id !== d.id ? p
          : Object.assign({}, p, d, d.ingredientes ? totalPlatillo(d.ingredientes) : {}, { pendiente: true })));
        break;
      case 'platillo.borrar':
        e.platillos = e.platillos.filter(p => p.id !== d.id);
        break;
      case 'complemento.crear':
        if (!e.complementos.some(c => c.id === d.id)) e.complementos.push(Object.assign({ orden: 0 }, d, { pendiente: true }));
        break;
      case 'complemento.editar':
        e.complementos = e.complementos.map(c => (c.id === d.id ? Object.assign({}, c, d, { pendiente: true }) : c));
        break;
      case 'complemento.borrar':
        e.complementos = e.complementos.filter(c => c.id !== d.id);
        break;
      case 'plan.crear':
        // Guardar un plan es empezar a seguirlo (plan.py).
        if (!e.planes.some(p => p.id === d.id)) {
          e.plan = Object.assign({}, d, { activo: 1, pendiente: true,
            objetivo_kcal: (d.objetivos || {}).kcal === undefined ? null : d.objetivos.kcal });
          e.planes = [{ id: d.id, nombre: d.nombre, activo: 1 }]
            .concat(e.planes.map(p => Object.assign({}, p, { activo: 0 })));
        }
        break;
      case 'plan.editar':
        if ('activo' in d) e.planes = e.planes.map(p => Object.assign({}, p, { activo: p.id === d.id && d.activo ? 1 : 0 }));
        if (d.nombre) e.planes = e.planes.map(p => (p.id === d.id ? Object.assign({}, p, { nombre: d.nombre }) : p));
        if (e.plan && e.plan.id === d.id) {
          if ('activo' in d && !d.activo) e.plan = null;
          else if (d.nombre) e.plan = Object.assign({}, e.plan, { nombre: d.nombre });
        }
        break;
      case 'asistente.propuesta':
        // Lo aplicado se queda aplicado, como en el servidor (asistente.py).
        e.asistente = e.asistente.map(m => (m.id !== d.id ? m : Object.assign({}, m, {
          propuestas: (m.propuestas || []).map((p, i) => (i !== d.indice || p.estado === 'aplicada' ? p
            : Object.assign({}, p, { estado: d.estado, pendiente: true }))),
        })));
        break;
      case 'plan.borrar':
        e.planes = e.planes.filter(p => p.id !== d.id);
        if (e.plan && e.plan.id === d.id) e.plan = null;
        break;
      default:
        break;
    }
    if (op.tipo.indexOf('comida.') === 0) e.totales_hoy = totales(e.comidas_hoy);
    return e;
  }

  /* El estado guardado era de otro día (se abrió la app sin red al día
     siguiente): lo de «hoy» de entonces pasa a ser «la última vez». */
  function avanzarDia(estado, hoy) {
    if (!estado || estado.hoy === hoy) return estado;
    const e = copia(estado);
    const porMaquina = {};
    for (const s of trabajo(e.series_hoy)) (porMaquina[s.maquina_id] = porMaquina[s.maquina_id] || []).push(s);
    e.maquinas = e.maquinas.map(m => {
      const hechas = porMaquina[m.id];
      if (!hechas || estado.hoy > hoy) return m;
      const marca = Object.assign({ peso_max: 0, rm_max: 0, sesiones: 0 }, m.marca || {});
      for (const s of hechas) {
        marca.peso_max = Math.max(marca.peso_max, s.peso);
        marca.rm_max = Math.max(marca.rm_max, Math.round(rm(s.peso, s.reps) * 10) / 10);
        if (esCardio(s)) {
          marca.minutos_max = Math.max(marca.minutos_max || 0, s.minutos);
          marca.distancia_max = Math.max(marca.distancia_max || 0, s.distancia || 0) || null;
        }
      }
      marca.sesiones += 1;
      const ultimaSerie = s => (esCardio(s)
        ? { peso: s.peso, reps: s.reps, minutos: s.minutos, distancia: s.distancia === undefined ? null : s.distancia,
            kcal: s.kcal === undefined ? null : s.kcal }
        : { peso: s.peso, reps: s.reps });
      return Object.assign({}, m, {
        ultima: { fecha: estado.hoy, series: hechas.map(ultimaSerie) },
        marca,
      });
    });
    if (estado.hoy < hoy) {
      const dia = resumenDia(estado.hoy, estado.comidas_hoy || [], estado.series_hoy || []);
      if (dia) e.historial = [dia].concat(e.historial.filter(d => d.fecha !== dia.fecha));
    }
    e.hoy = hoy;
    e.series_hoy = [];
    e.comidas_hoy = [];
    e.totales_hoy = totales([]);
    return e;
  }

  /* Un día del historial, con las mismas cuentas que el servidor
     (historial.historial): null si ese día no se registró nada. */
  function resumenDia(fecha, comidas, series) {
    if (!comidas.length && !series.length) return null;
    const t = totales(comidas);
    return {
      fecha, kcal: t.kcal, kcal_min: t.kcal_min, kcal_max: t.kcal_max,
      proteina: t.proteina, carbohidratos: t.carbohidratos, grasa: t.grasa,
      comidas: comidas.length, pendientes: t.pendientes,
      series: series.filter(s => !esCardio(s) && !esCalentamiento(s)).length,
      cardio_min: Math.round(series.filter(esCardio).reduce((a, s) => a + s.minutos, 0)),
      maquinas: new Set(series.map(s => s.maquina_id)).size,
    };
  }

  /* Qué petición HTTP corresponde a cada operación de la cola. */
  function peticion(op) {
    const d = op.datos || {};
    const tabla = {
      'serie.crear': ['POST', '/api/series'],
      'serie.editar': ['PUT', '/api/series/' + d.id],
      'serie.borrar': ['DELETE', '/api/series/' + d.id],
      'maquina.crear': ['POST', '/api/maquinas'],
      'maquina.editar': ['PUT', '/api/maquinas/' + d.id],
      'comida.crear': ['POST', '/api/comidas'],
      'comida.editar': ['PUT', '/api/comidas/' + d.id],
      'comida.borrar': ['DELETE', '/api/comidas/' + d.id],
      'ajustes.guardar': ['PUT', '/api/ajustes'],
      'rutina.crear': ['POST', '/api/rutinas'],
      'rutina.editar': ['PUT', '/api/rutinas/' + d.id],
      'rutina.borrar': ['DELETE', '/api/rutinas/' + d.id],
      'platillo.crear': ['POST', '/api/platillos'],
      'platillo.editar': ['PUT', '/api/platillos/' + d.id],
      'platillo.borrar': ['DELETE', '/api/platillos/' + d.id],
      'complemento.crear': ['POST', '/api/complementos'],
      'complemento.editar': ['PUT', '/api/complementos/' + d.id],
      'complemento.borrar': ['DELETE', '/api/complementos/' + d.id],
      'plan.crear': ['POST', '/api/planes'],
      'plan.editar': ['PUT', '/api/planes/' + d.id],
      'plan.borrar': ['DELETE', '/api/planes/' + d.id],
      'asistente.propuesta': ['PUT', '/api/asistente/mensajes/' + d.id + '/propuestas/' + d.indice],
      // Lo leído y no confirmado: su original es un dato de salud y no se queda.
      'plan.descartar': ['DELETE', '/api/planes/leidos/' + encodeURIComponent(d.archivo || '')],
    };
    const t = tabla[op.tipo];
    if (!t) throw new Error('operación desconocida: ' + op.tipo);
    return { metodo: t[0], ruta: t[1] };
  }

  /* Qué hacer con una respuesta al vaciar la cola.
     - ok: llegó; se quita de la cola.
     - apartar: el servidor la rechaza por su contenido (400, 404, 409, 422);
       reintentarla daría lo mismo siempre, así que se aparta con su motivo
       para que se vea, en vez de atascar todo lo que viene detrás.
     - reintentar: sin red, servidor caído o un 403 (la puerta mal
       configurada no es culpa del dato: tirarlo sería perderlo). */
  function clasificar(status) {
    if (status >= 200 && status < 300) return 'ok';
    if ([400, 404, 409, 413, 422].indexOf(status) >= 0) return 'apartar';
    return 'reintentar';
  }

  // ── El plan del nutriólogo ─────────────────────────────────────────────────

  const DIAS_PLAN = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo'];
  const MACROS_PLAN = ['kcal', 'proteina', 'carbohidratos', 'grasa'];

  /* 0 = lunes, del día local AAAA-MM-DD (a mediodía, para que ningún cambio
     de horario lo mueva de día). */
  function diaSemana(fecha) {
    return (new Date(fecha + 'T12:00:00').getDay() + 6) % 7;
  }

  /* Lo que toca un día y cómo va: cada tiempo del plan con lo comido de él, el
     plan del día como rango (la opción más ligera y la más pesada de cada
     tiempo, sumadas: con varias opciones no hay una cifra única que defender),
     lo comido (todo lo del día, del plan o no) y cuánto se aparta de ese rango.
     Null sin plan o si ese día el plan no tiene nada. */
  function seguimientoPlan(plan, fecha, comidas) {
    if (!plan || !plan.comidas) return null;
    const wd = diaSemana(fecha);
    const tiempos = plan.comidas.filter(c => (c.dias || []).indexOf(wd) >= 0).map(c => {
      const hechas = (comidas || []).filter(x => x.plan_comida_id === c.id);
      return Object.assign({}, c, { hechas, hecho: hechas.length > 0,
        opcionHecha: hechas.length ? hechas[hechas.length - 1].plan_opcion_id : null });
    });
    if (!tiempos.length) return { dia: DIAS_PLAN[wd], tiempos, vacio: true };
    const rango = {};
    for (const m of MACROS_PLAN) {
      let bajo = 0, alto = 0;
      for (const t of tiempos) {
        const v = t.opciones.map(o => Number(o[m]) || 0);
        bajo += Math.min.apply(null, v);
        alto += Math.max.apply(null, v);
      }
      rango[m] = [Math.round(bajo), Math.round(alto)];
    }
    const t = totales(comidas || []);
    const comido = { kcal: t.kcal, proteina: t.proteina, carbohidratos: t.carbohidratos, grasa: t.grasa };
    const desvio = {};
    for (const m of MACROS_PLAN) {
      const c = comido[m], r = rango[m];
      desvio[m] = c < r[0] ? Math.round(c - r[0]) : c > r[1] ? Math.round(c - r[1]) : 0;
    }
    const pendientes = tiempos.filter(x => !x.hecho).length;
    return { dia: DIAS_PLAN[wd], tiempos, rango, comido, desvio, pendientes, completo: pendientes === 0,
             sinEstimar: t.pendientes };
  }

  /* La comida que se guarda al tocar una opción del plan: una comida normal
     con de qué tiempo y de qué opción salió. */
  function comidaDeOpcion(tiempo, opcion) {
    return {
      descripcion: opcion.texto, momento: tiempo.momento, estado: opcion.del_plan ? 'manual' : 'estimada',
      kcal: Number(opcion.kcal) || 0, kcal_min: Number(opcion.kcal) || 0, kcal_max: Number(opcion.kcal) || 0,
      proteina: Number(opcion.proteina) || 0, carbohidratos: Number(opcion.carbohidratos) || 0,
      grasa: Number(opcion.grasa) || 0, detalle: [], plan_comida_id: tiempo.id, plan_opcion_id: opcion.id,
    };
  }

  /* «lunes, miércoles y viernes», «todos los días», «de lunes a viernes». */
  function textoDias(dias) {
    const d = (dias || []).slice().sort();
    if (d.length === 7) return 'todos los días';
    if (d.length === 5 && d.join() === '0,1,2,3,4') return 'de lunes a viernes';
    if (d.length === 2 && d.join() === '5,6') return 'el fin de semana';
    const n = d.map(i => DIAS_PLAN[i]);
    return n.length > 1 ? n.slice(0, -1).join(', ') + ' y ' + n[n.length - 1] : (n[0] || '');
  }

  // ── Rutinas ─────────────────────────────────────────────────────────────────

  /* Dónde va una rutina hoy: sus máquinas en orden (las archivadas o que ya
     no existen se saltan), cuántas llevan algo hoy y cuál toca. «La siguiente»
     es la primera sin hacer después de la que está abierta, dando la vuelta:
     si te saltaste una porque estaba ocupada, al final vuelve a salir. */
  function estadoRutina(rutina, maquinas, seriesHoy, actual) {
    const porId = {};
    for (const m of maquinas || []) porId[m.id] = m;
    const lista = (rutina.maquinas || []).map(id => porId[id]).filter(Boolean);
    const hechas = new Set(trabajo(seriesHoy).map(s => s.maquina_id));
    const pendiente = m => !hechas.has(m.id) && m.id !== actual;
    const i = actual ? lista.findIndex(m => m.id === actual) : -1;
    const orden = i >= 0 ? lista.slice(i + 1).concat(lista.slice(0, i)) : lista;
    const fechas = lista.map(m => m.ultima && m.ultima.fecha).filter(Boolean).sort();
    return {
      maquinas: lista,
      hechas: lista.filter(m => hechas.has(m.id)).length,
      total: lista.length,
      siguiente: orden.find(pendiente) || null,
      ultimaFecha: fechas.length ? fechas[fechas.length - 1] : null,
    };
  }

  // ── Calentamiento, descanso y ritmo ─────────────────────────────────────────

  /* El peso con el que se va a trabajar: la última serie de trabajo de hoy
     o, si aún no hay, la más pesada de la última vez (el calentamiento se
     prepara para la serie fuerte, no para la de bajada); si no, lo de la
     lista de alta. Null si no se sabe. */
  function pesoDeTrabajo(maquina, seriesHoy) {
    const deHoy = trabajo(seriesHoy).filter(s => s.maquina_id === maquina.id);
    if (deHoy.length) return deHoy[deHoy.length - 1].peso;
    const u = maquina.ultima && maquina.ultima.series;
    if (u && u.length) return Math.max.apply(null, u.map(s => s.peso));
    if (maquina.peso_inicial !== null && maquina.peso_inicial !== undefined) return maquina.peso_inicial;
    return null;
  }

  // Las series de calentamiento según cuántas: [fracción del peso, reps].
  const ESCALERAS = {
    1: [[0.5, 10]],
    2: [[0.5, 10], [0.7, 5]],
    3: [[0.4, 10], [0.6, 6], [0.8, 3]],
  };

  /* Las series de calentamiento antes de `peso`, redondeadas a lo que suma
     cada toque de la máquina. Nada en cardio ni con el peso del cuerpo (el
     número es el lastre: la mitad del lastre no calienta nada), y nada si el
     peso es tan bajo que no hay escalones que subir (menos de 4 toques).
     Cuántas: las que diga la máquina; si no dice, 1 en aislamiento y 2 en lo
     demás. Sin repetir un peso ni llegar al de trabajo. */
  function calentamientos(maquina, peso) {
    if (!maquina || maquina.unidad === 'cardio' || maquina.unidad === 'corporal') return [];
    const paso = Number(maquina.incremento) || (maquina.unidad === 'lb' ? 5 : maquina.unidad === 'placa' ? 1 : 2.5);
    if (!peso || peso < paso * 4) return [];
    const fijadas = maquina.calentamientos;
    const n = fijadas !== null && fijadas !== undefined && fijadas !== '' ? Math.max(0, Math.min(3, Number(fijadas)))
      : maquina.tipo === 'aislamiento' ? 1 : 2;
    const salida = [];
    for (const [fraccion, reps] of ESCALERAS[n] || []) {
      const p = Math.round(Math.round((peso * fraccion) / paso) * paso * 100) / 100;
      if (p <= 0 || p >= peso || salida.some(x => x.peso === p)) continue;
      salida.push({ peso: p, reps, porcentaje: Math.round(fraccion * 100) });
    }
    return salida;
  }

  const DESCANSO_POR_TIPO = { compuesto: 150, aislamiento: 75 };

  /* Cuánto descansar y por qué: lo de la máquina si se puso; si no, según el
     tipo (lo compuesto pide más para rendir en la serie siguiente); si no, el
     general de Ajustes. */
  function descansoSugerido(maquina, ajustes) {
    if (maquina && maquina.descanso) return { segundos: maquina.descanso, motivo: 'el de esta máquina' };
    const tipo = maquina && maquina.tipo;
    if (DESCANSO_POR_TIPO[tipo]) return { segundos: DESCANSO_POR_TIPO[tipo], motivo: 'por ser ' + tipo };
    return { segundos: (ajustes && ajustes.descanso) || 90, motivo: 'el general de Ajustes' };
  }

  /* «3-1-1» explicado y cuánto dura una serie a ese ritmo: el tiempo del
     recorrido. Null sin ritmo o con uno que no se entiende. */
  function textoTempo(tempo, reps) {
    const m = /^(\d{1,2})-(\d{1,2})-(\d{1,2})$/.exec(String(tempo || ''));
    if (!m) return null;
    const [baja, pausa, sube] = m.slice(1).map(Number);
    const porRep = baja + pausa + sube;
    const n = Number(reps) || 0;
    return {
      porRep,
      serie: n ? porRep * n : null,
      texto: 'Baja en ' + baja + ' s' + (pausa ? ', pausa ' + pausa + ' s' : ', sin pausa') + ', sube en ' + sube + ' s',
    };
  }

  // ── Lo que propone el asistente ─────────────────────────────────────────────

  /* La comida que se guarda al aplicar una propuesta del asistente: una
     comida normal, estimada, con el id que puso el servidor (aplicarla dos
     veces es reenviar la misma). Sin hora, la de ahora. */
  function comidaDePropuesta(p, ahora) {
    ahora = ahora || new Date();
    let hecha = ahora;
    if (p.hora && /^\d{2}:\d{2}$/.test(p.hora) && p.fecha) {
      const [a, mes, d] = p.fecha.split('-').map(Number);
      const [h, mi] = p.hora.split(':').map(Number);
      hecha = new Date(a, mes - 1, d, h, mi);
    }
    const kcal = Number(p.kcal) || 0;
    return {
      id: p.comida_id, fecha: p.fecha, hecha: hecha.toISOString(),
      momento: momentoPorHora(hecha.getHours()), descripcion: p.descripcion, estado: 'estimada',
      kcal, kcal_min: Math.round(kcal * 0.8), kcal_max: Math.round(kcal * 1.2),
      proteina: p.proteina === null || p.proteina === undefined ? null : Number(p.proteina),
      carbohidratos: p.carbohidratos === null || p.carbohidratos === undefined ? null : Number(p.carbohidratos),
      grasa: p.grasa === null || p.grasa === undefined ? null : Number(p.grasa),
      detalle: [], supuestos: 'Estimada por el asistente con lo que le dijiste; no es exacta.',
    };
  }

  // ── La gráfica ──────────────────────────────────────────────────────────────

  /* Un paso «redondo» (1, 2, 2,5, 5 × 10^n) para que las rayas del eje caigan
     en 40, 45, 50 y no en 54,3 o 58,8. */
  function pasoRedondo(rango) {
    const bruto = rango / 2;
    const p = Math.pow(10, Math.floor(Math.log10(bruto)));
    for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= bruto - 1e-9) return m * p;
    return 10 * p;
  }

  /* Coordenadas de una línea dentro de un rectángulo. El eje vertical no
     empieza en cero: en una máquina se progresa de 40 a 47,5 kg y, desde
     cero, eso sería una línea plana. Se ajusta a pasos redondos. */
  function escala(puntos, clave, ancho, alto, margen) {
    margen = margen || { izq: 0, der: 0, arr: 0, aba: 0 };
    const valores = puntos.map(p => p[clave]);
    if (!valores.length) return { puntos: [], min: 0, max: 0, marcas: [] };
    let min = Math.min.apply(null, valores);
    let max = Math.max.apply(null, valores);
    if (min === max) { min = min - 1; max = max + 1; }
    const paso = pasoRedondo(max - min);
    min = Math.max(0, Math.floor(min / paso + 1e-9) * paso);
    max = Math.max(min + paso, Math.ceil(max / paso - 1e-9) * paso);
    const marcas = [];
    for (let v = min; v <= max + 1e-9; v += paso) marcas.push(Math.round(v * 1000) / 1000);
    const w = ancho - margen.izq - margen.der;
    const h = alto - margen.arr - margen.aba;
    const n = puntos.length;
    const xy = puntos.map((p, i) => ({
      x: Math.round((margen.izq + (n === 1 ? w / 2 : (i * w) / (n - 1))) * 10) / 10,
      y: Math.round((margen.arr + h - ((p[clave] - min) / (max - min)) * h) * 10) / 10,
      valor: p[clave],
      fecha: p.fecha,
    }));
    return { puntos: xy, min, max, marcas };
  }

  const DIAS = ['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'];
  const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];

  function textoFecha(fecha, hoy) {
    if (fecha === hoy) return 'hoy';
    if (hoy && fecha === sumarDias(hoy, -1)) return 'ayer';
    const [a, m, d] = fecha.split('-').map(Number);
    const f = new Date(a, m - 1, d, 12);
    return DIAS[f.getDay()] + ' ' + d + ' ' + MESES[m - 1];
  }

  function haceDias(fecha, hoy) {
    const [a1, m1, d1] = fecha.split('-').map(Number);
    const [a2, m2, d2] = hoy.split('-').map(Number);
    const dias = Math.round((Date.UTC(a2, m2 - 1, d2) - Date.UTC(a1, m1 - 1, d1)) / 86400000);
    if (dias <= 0) return 'hoy';
    if (dias === 1) return 'ayer';
    if (dias < 14) return 'hace ' + dias + ' días';
    if (dias < 60) return 'hace ' + Math.round(dias / 7) + ' semanas';
    return 'hace ' + Math.round(dias / 30) + ' meses';
  }

  // Las respuestas del asistente traen **negritas** de markdown; sin esto se
  // ven los asteriscos. Recibe texto YA escapado y sólo añade <b>: el modelo
  // no puede colar otra etiqueta porque las suyas llegan como &lt;…&gt;.
  function conNegritas(escapado) {
    return escapado.replace(/\*\*([^*\n]+?)\*\*/g, '<b>$1</b>');
  }

  function reloj(segundos) {
    const s = Math.max(0, Math.round(segundos));
    return Math.floor(s / 60) + ':' + dosDigitos(s % 60);
  }

  const Nucleo = {
    MACROS, fechaLocal, sumarDias, momentoPorHora, numero, miles, textoPeso, textoSerie, textoCardio, resumenSeries, rm,
    propuesta, ajustar, esMarca, esCardio, resumenHoy, totales, recalcular, detalleFinal, aplicar,
    avanzarDia, peticion, clasificar, estadoRutina, escala, textoFecha, haceDias, reloj, r1, resumenDia,
    conBase, escalar, cambiarCampo, pasoCantidad, cambiarCantidad, totalPlatillo, ingredientesParaGuardar, mismosIngredientes,
    textoCantidad, leerCantidad, ingredientesDeEstimacion, ingredientesDeComida, comidaDePlatillo,
    conBaseComplemento, itemDeComplemento, complementosDeComida, ponerComplemento, comidaDeComplemento,
    diaSemana, seguimientoPlan, comidaDeOpcion, textoDias,
    esCalentamiento, trabajo, pesoDeTrabajo, calentamientos, descansoSugerido, textoTempo, comidaDePropuesta, conNegritas,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = Nucleo;
  else raiz.Nucleo = Nucleo;
})(typeof self !== 'undefined' ? self : this);
