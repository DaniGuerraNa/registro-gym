/* La app del teléfono.
 *
 * Cómo se reparte el trabajo:
 * - `servidor` es el último estado que mandó /api/estado, guardado en el
 *   teléfono. `cola` son las operaciones que aún no han llegado. Lo que se
 *   pinta es siempre `servidor` + `cola` (Nucleo.aplicar), así que sin red se
 *   ve exactamente lo que habrá cuando vuelva.
 * - Todo cambio pasa por `operar()`: se encola primero y se envía después.
 *   No hay un camino «con red» y otro «sin red»: hay uno, y la red sólo decide
 *   cuándo se vacía la cola.
 * - Las hojas son <dialog> no modales con un velo propio: así el temporizador
 *   de descanso y el aviso de «Deshacer» siguen visibles y pulsables encima.
 */
(function () {
  'use strict';

  const N = window.Nucleo;
  const A = window.Almacen;
  const $ = s => document.querySelector(s);
  const $$ = s => Array.from(document.querySelectorAll(s));

  const GRUPOS = ['pecho', 'espalda', 'piernas', 'glúteos', 'hombros', 'bíceps', 'tríceps',
                  'core', 'pantorrillas', 'antebrazo', 'cardio', 'otro'];
  const MOMENTOS = [['desayuno', 'Desayuno'], ['comida', 'Comida'], ['cena', 'Cena'], ['snack', 'Snack']];
  const DESCANSOS = [60, 90, 120, 150, 180];
  const TOPE_ESTIMAR = 130000;   // el servidor se rinde a los 90 s; esto es por si la red se cuelga

  let servidor = null;
  let cola = [];
  let estado = null;
  let enLinea = true;
  let primeraCarga = true;
  let vista = 'gym';
  let filtroGrupo = '';
  let busqueda = '';
  let diaComida = null;      // null = hoy
  let diaDatos = null;
  const urlsLocales = new Map();

  // ── Utilidades ─────────────────────────────────────────────────────────────

  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function uid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    const b = crypto.getRandomValues(new Uint8Array(16));
    b[6] = (b[6] & 0x0f) | 0x40; b[8] = (b[8] & 0x3f) | 0x80;
    const h = Array.from(b, x => x.toString(16).padStart(2, '0')).join('');
    return h.slice(0, 8) + '-' + h.slice(8, 12) + '-' + h.slice(12, 16) + '-' + h.slice(16, 20) + '-' + h.slice(20);
  }

  function leerNumero(valor) {
    if (valor === null || valor === undefined) return null;
    const t = String(valor).trim().replace(',', '.');
    if (t === '') return null;
    const n = Number(t);
    return isFinite(n) && n >= 0 ? n : NaN;
  }

  function iniciales(nombre) {
    const p = String(nombre || '?').split(/\s+/).filter(x => x.length > 2 || /^\d/.test(x));
    return ((p[0] || nombre || '?')[0] + (p[1] ? p[1][0] : '')).toUpperCase();
  }

  function urlFoto(foto, idLocal) {
    if (idLocal && urlsLocales.has(idLocal)) return urlsLocales.get(idLocal);
    return foto ? '/fotos/' + encodeURIComponent(foto) : null;
  }

  function vibrar(patron) {
    try { if (navigator.vibrate) navigator.vibrate(patron); } catch (e) { /* no hay */ }
  }

  async function pedir(ruta, opciones, tope) {
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), tope || 15000);
    opciones = Object.assign({}, opciones || {});
    // `cancelar`: una señal de quien llama para dejar de esperar (p. ej. «Guardar
    // sin esperar» mientras se estima). El tope propio sigue valiendo.
    const cancelar = opciones.cancelar;
    delete opciones.cancelar;
    if (cancelar) cancelar.addEventListener('abort', () => ctl.abort());
    try {
      const r = await fetch(ruta, Object.assign({ signal: ctl.signal, credentials: 'same-origin' }, opciones));
      let cuerpo = null;
      try { cuerpo = await r.json(); } catch (e) { /* sin cuerpo */ }
      return { status: r.status, cuerpo };
    } catch (e) {
      const cancelada = cancelar && cancelar.aborted;
      return { status: 0, cuerpo: null, cancelada,
               error: cancelada ? 'cancelada' : e && e.name === 'AbortError' ? 'tardó demasiado' : 'sin conexión' };
    } finally {
      clearTimeout(t);
    }
  }

  function motivo(r) {
    const d = r.cuerpo && r.cuerpo.detail;
    if (typeof d === 'string') return d;
    if (Array.isArray(d)) return d.map(x => (x && x.msg) || '').filter(Boolean).join('; ') || 'datos no válidos';
    if (r.status === 413) return 'demasiado grande para enviarlo';
    if (r.status >= 500) return 'el servidor falló (' + r.status + ')';
    return r.error || ('error ' + r.status);
  }

  /* Un toque de más —dedos sudados, la pantalla que rebota— no puede
     registrar dos veces lo mismo. Mientras `fn` corre, y `ms` después, los
     toques sobre la misma `clave` se ignoran. Lo que se registra de verdad dos
     veces seguidas (dos series) está separado por un descanso, no por 1 s.
     Si `fn` devuelve `false` no registró nada (faltaba un dato): el toque
     siguiente, ya corregido, no se ignora. */
  const bloqueos = new Map();
  function unaVez(clave, ms, fn) {
    return async function () {
      if ((bloqueos.get(clave) || 0) > Date.now()) return undefined;
      bloqueos.set(clave, Infinity);
      let hecho;
      try { hecho = await fn.apply(this, arguments); return hecho; }
      finally { bloqueos.set(clave, hecho === false ? 0 : Date.now() + ms); }
    };
  }

  function formulario(datos, foto, campoFoto) {
    const f = new FormData();
    const limpio = {};
    for (const k of Object.keys(datos || {})) if (k[0] !== '_') limpio[k] = datos[k];
    f.append('datos', JSON.stringify(limpio));
    if (foto) f.append(campoFoto || 'foto', foto, 'foto.jpg');
    return f;
  }

  /* El teléfono hace fotos de 4-12 MB: se reducen a 1600 px antes de subirlas.
     Con mala cobertura es la diferencia entre subir y no subir, y el modelo
     no lee mejor una foto más grande. */
  async function decodificar(archivo) {
    try {
      return await createImageBitmap(archivo, { imageOrientation: 'from-image' });
    } catch (e) {
      // Safari antiguo no acepta las opciones de createImageBitmap: se decodifica
      // con un <img>, que también respeta la orientación de la cámara.
      const url = URL.createObjectURL(archivo);
      try {
        const img = new Image();
        img.src = url;
        await img.decode();
        return img;
      } finally {
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    }
  }

  async function reducirFoto(archivo, lado, calidad) {
    lado = lado || 1600;
    try {
      const bmp = await decodificar(archivo);
      const ancho = bmp.naturalWidth || bmp.width;
      const alto = bmp.naturalHeight || bmp.height;
      const k = Math.min(1, lado / Math.max(ancho, alto));
      const lienzo = document.createElement('canvas');
      lienzo.width = Math.round(ancho * k);
      lienzo.height = Math.round(alto * k);
      lienzo.getContext('2d').drawImage(bmp, 0, 0, lienzo.width, lienzo.height);
      const blob = await new Promise(r => lienzo.toBlob(r, 'image/jpeg', calidad || 0.82));
      return blob || archivo;
    } catch (e) {
      return archivo;   // sin poder reducirla, se manda tal cual (el servidor admite hasta 15 MB)
    }
  }

  // ── Avisos y confirmaciones ────────────────────────────────────────────────

  let temporizadorAviso = null;
  function avisar(texto, accion, alPulsar, ms) {
    const caja = $('#aviso');
    $('#aviso-texto').textContent = texto;
    const boton = $('#aviso-accion');
    boton.hidden = !accion;
    boton.textContent = accion || '';
    boton.onclick = accion ? () => { caja.hidden = true; alPulsar(); } : null;
    caja.hidden = false;
    caja.classList.toggle('sin-descanso', $('#descanso').hidden);
    clearTimeout(temporizadorAviso);
    temporizadorAviso = setTimeout(() => { caja.hidden = true; }, ms || (accion ? 6000 : 3500));
  }

  function confirmar(texto, si) {
    const d = $('#dialogo');
    $('#dialogo-texto').textContent = texto;
    $('#dialogo-si').textContent = si || 'Sí';
    return new Promise(resolver => {
      const fin = v => { d.close(); $('#dialogo-si').onclick = null; $('#dialogo-no').onclick = null; resolver(v); };
      $('#dialogo-si').onclick = () => fin(true);
      $('#dialogo-no').onclick = () => fin(false);
      d.onclose = () => resolver(false);
      d.showModal();
    });
  }

  // ── Hojas ──────────────────────────────────────────────────────────────────
  //
  // Abrir una hoja apunta una entrada en el historial: el botón «atrás» de
  // Android la cierra en vez de salir de la app.

  const pila = [];
  let ignorarPop = 0;

  function velo() {
    let v = $('#velo');
    if (!v) {
      v = document.createElement('div');
      v.id = 'velo';
      v.className = 'velo';
      v.addEventListener('click', () => { if (pila.length) cerrarHoja(pila[pila.length - 1]); });
      document.body.appendChild(v);
    }
    v.hidden = !pila.length;
    document.body.classList.toggle('con-hoja', pila.length > 0);
  }

  function abrirHoja(id) {
    const d = document.getElementById(id);
    if (d.open) return;
    d.show();
    d.scrollTop = 0;
    pila.push(id);
    try { history.pushState({ hoja: id }, ''); } catch (e) { /* sin historial */ }
    velo();
  }

  function cerrarHoja(id, desdeHistorial) {
    const d = document.getElementById(id);
    if (!d || !d.open) return;
    d.close();
    const i = pila.lastIndexOf(id);
    if (i >= 0) pila.splice(i, 1);
    velo();
    if (!desdeHistorial) {
      ignorarPop++;
      try { history.back(); } catch (e) { ignorarPop--; }
    }
    if (id === 'hoja-serie') serieAbierta = null;
  }

  window.addEventListener('popstate', () => {
    if (ignorarPop > 0) { ignorarPop--; return; }
    if (pila.length) cerrarHoja(pila[pila.length - 1], true);
  });

  document.addEventListener('click', ev => {
    const cerrar = ev.target.closest('[data-cerrar]');
    if (cerrar) cerrarHoja(cerrar.closest('dialog').id);
  });

  // ── Estado, cola y sincronización ──────────────────────────────────────────

  function vacio(hoy) {
    return { hoy, maquinas: [], series_hoy: [], comidas_hoy: [], totales_hoy: N.totales([]),
             frecuentes: [], rutinas: [], platillos: [], complementos: [], historial: [], ajustes: { descanso: 90 }, semana: null,
             plan: null, planes: [], asistente: [] };
  }

  function recomponer() {
    const hoy = N.fechaLocal();
    const base = servidor ? N.avanzarDia(servidor, hoy) : vacio(hoy);
    estado = cola.filter(c => !c.apartada).reduce((e, c) => N.aplicar(e, c.op), base);
    // Fotos aún sin subir: se ven desde el propio teléfono.
    for (const c of cola) {
      if (c.foto && c.op.datos && c.op.datos.id && !urlsLocales.has(c.op.datos.id)) {
        try { urlsLocales.set(c.op.datos.id, URL.createObjectURL(c.foto)); } catch (e) { /* sin blob */ }
      }
    }
  }

  /* Pasada la medianoche con la app abierta, el día es otro: se rehace el
     estado antes de fechar nada. Sin esto, lo guardado a las 00:01 llevaba la
     fecha de ayer y desaparecía de «Hoy» al repintar. (Una sesión que cruza
     la medianoche queda así repartida en dos días: es lo que dice el reloj.) */
  function alDia() {
    if (estado && estado.hoy !== N.fechaLocal()) { recomponer(); pintar(); }
  }

  async function operar(tipo, datos, foto) {
    const op = { tipo, datos };
    const clave = await A.encolar(op, foto || null);
    cola.push({ clave, op, foto: foto || null, apartada: false, error: '' });
    recomponer();
    pintar();
    sincronizar();
    return clave;
  }

  let sincronizando = null;
  let otraVuelta = false;
  let reintento = null;

  function sincronizar() {
    if (sincronizando) { otraVuelta = true; return sincronizando; }
    sincronizando = (async () => {
      try {
        do {
          otraVuelta = false;
          const pendientes = cola.filter(c => !c.apartada);
          for (const entrada of pendientes) {
            const { metodo, ruta } = N.peticion(entrada.op);
            const cuerpo = metodo === 'DELETE' ? undefined : formulario(entrada.op.datos, entrada.foto);
            const r = await pedir(ruta, { method: metodo, body: cuerpo }, entrada.foto ? 60000 : 15000);
            const que = r.status === 0 ? 'reintentar' : N.clasificar(r.status);
            notarPuerta(r);
            if (que === 'ok') {
              await A.quitar(entrada.clave);
              cola = cola.filter(c => c.clave !== entrada.clave);
              // Ya está en el servidor, pero `servidor` aún es el de antes
              // hasta que llegue /api/estado: sin esto, cualquier cambio
              // hecho mientras tanto repintaba sin él (la propuesta aplicada
              // volvía a ofrecer «Aplicar» un instante).
              if (servidor) servidor = N.aplicar(servidor, entrada.op);
            } else if (que === 'apartar') {
              const m = motivo(r);
              await A.apartar(entrada.clave, m);
              entrada.apartada = true;
              entrada.error = m;
              avisar('No se pudo guardar: ' + m);
            } else {
              enLinea = r.status !== 0;
              programarReintento();
              return;
            }
          }
        } while (otraVuelta);
        await refrescar();
      } finally {
        sincronizando = null;
        pintarRed();
        // Lo encolado mientras se refrescaba (después de la última vuelta) no
        // puede esperar al reintento de 20 s: se manda ya.
        if (otraVuelta) { otraVuelta = false; sincronizar(); }
      }
    })();
    return sincronizando;
  }

  function programarReintento() {
    clearTimeout(reintento);
    reintento = setTimeout(sincronizar, 20000);
  }

  async function refrescar() {
    const r = await pedir('/api/estado?hoy=' + N.fechaLocal());
    notarPuerta(r);
    if (r.status === 200 && r.cuerpo) {
      servidor = r.cuerpo;
      enLinea = true;
      recordarColoresDelHub(servidor.colores);
      try { await A.escribir('estado', servidor); } catch (e) { /* sin almacenamiento */ }
    } else {
      enLinea = false;
      programarReintento();
    }
    primeraCarga = false;
    recomponer();
    pintar();
  }

  function pintarRed() {
    const b = $('#red');
    const n = cola.filter(c => !c.apartada).length;
    let que, texto;
    if (primeraCarga && !servidor) { que = 'cargando'; texto = 'Cargando…'; }
    else if (!enLinea) { que = 'sin-red'; texto = n ? 'Sin red · ' + n + ' por enviar' : 'Sin red'; }
    else if (n) { que = 'pendiente'; texto = n + ' por enviar'; }
    else { que = 'ok'; texto = 'Guardado'; }
    b.dataset.estado = que;
    $('#red-texto').textContent = texto;
    if (editor) pintarEstimarEditor();
  }

  // ── Pintar ─────────────────────────────────────────────────────────────────

  function pintar() {
    if (!estado) return;
    pintarRed();
    pintarPuerta();
    pintarGym();
    pintarComida();
    pintarProgreso();
    pintarAsistente();
    pintarAjustes();
    if (serieAbierta) pintarHojaSerie();
  }

  function cambiarVista(v) {
    vista = v;
    for (const s of $$('.vista')) s.hidden = s.id !== 'vista-' + v;
    for (const b of $$('.pestana')) b.classList.toggle('activa', b.dataset.vista === v);
    $('#titulo').textContent = $('#vista-' + v).dataset.titulo;
    try { localStorage.setItem('vista', v); } catch (e) { /* nada */ }
    // Una conversación se lee desde lo último.
    if (v === 'claude') bajarAlFinal();
    else window.scrollTo(0, 0);
  }

  // ── Gym ────────────────────────────────────────────────────────────────────

  function seriesDe(maquinaId) {
    return estado.series_hoy.filter(s => s.maquina_id === maquinaId);
  }

  /* Las de trabajo: lo que cuenta («serie 3», «hecha», marcas). El
     calentamiento se ve, pero no cuenta (Nucleo.trabajo). */
  function trabajoDe(maquinaId) {
    return N.trabajo(seriesDe(maquinaId));
  }

  function lineaMaquina(m) {
    const hoy = trabajoDe(m.id);
    if (hoy.length) return 'Hoy: ' + N.resumenSeries(hoy, m.unidad);
    if (m.ultima) return N.haceDias(m.ultima.fecha, estado.hoy) + ': ' + N.resumenSeries(m.ultima.series, m.unidad);
    if (m.peso_inicial !== null && m.peso_inicial !== undefined) {
      return 'De tu lista: ' + N.textoPeso(m.peso_inicial, m.unidad) +
        (m.series_inicial && m.reps_inicial ? ' · ' + m.series_inicial + '×' + m.reps_inicial : '');
    }
    return 'Sin registros todavía';
  }

  function miniatura(m) {
    const url = urlFoto(m.foto, m.id);
    return url ? '<img class="miniatura" src="' + esc(url) + '" alt="" loading="lazy">'
               : '<span class="miniatura" aria-hidden="true">' + esc(iniciales(m.nombre)) + '</span>';
  }

  function plano(t) {
    return String(t || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
  }

  function pintarGym() {
    const r = N.resumenHoy(estado);
    const hayHoy = estado.series_hoy.length > 0;
    const caja = $('#hoy-gym');
    caja.hidden = !hayHoy;
    if (hayHoy) {
      const horas = estado.series_hoy.map(s => Date.parse(s.hecha)).filter(x => !isNaN(x));
      const primera = horas.length ? Math.min.apply(null, horas) : Date.now();
      const minutos = Math.round((Date.now() - primera) / 60000);
      const hora = new Date(primera);
      // Cuánto llevas en el gimnasio, contado desde la primera serie; si
      // acabas de empezar, la hora a la que empezaste.
      const tercera = minutos >= 1 && minutos < 300
        ? '<b>' + minutos + ' min</b><span>desde la primera</span>'
        : '<b>' + hora.getHours() + ':' + String(hora.getMinutes()).padStart(2, '0') + '</b><span>primera serie</span>';
      const cifra = (n, etq) => '<div class="cifra"><b>' + n + '</b><span>' + etq + '</span></div>';
      const cardio = cifra(r.cardio, 'min de cardio');
      caja.innerHTML = (r.series ? cifra(r.series, 'series hoy') : cardio) +
        (r.series && r.cardio ? cardio : cifra(r.maquinas, r.maquinas === 1 ? 'máquina' : 'máquinas')) +
        '<div class="cifra">' + tercera + '</div>';
    }

    const rutina = rutinaDeHoy();
    pintarRutinas(rutina);

    const grupos = Array.from(new Set(estado.maquinas.map(m => m.grupo).filter(Boolean)));
    grupos.sort((a, b) => GRUPOS.indexOf(a) - GRUPOS.indexOf(b));
    if (filtroGrupo && filtroGrupo !== 'hoy' && grupos.indexOf(filtroGrupo) < 0) filtroGrupo = '';
    const chips = [['', 'Todas']];
    if (hayHoy) chips.push(['hoy', 'Hechas hoy']);
    for (const g of grupos) chips.push([g, g[0].toUpperCase() + g.slice(1)]);
    $('#grupos').hidden = estado.maquinas.length < 4 || !!rutina;
    $('#grupos').innerHTML = chips.map(([v, t]) =>
      '<button type="button" class="chip' + (v === filtroGrupo ? ' activa' : '') + '" data-grupo="' + esc(v) + '">' + esc(t) + '</button>').join('');

    const q = plano(busqueda);
    let lista = estado.maquinas.filter(m =>
      (!filtroGrupo || (filtroGrupo === 'hoy' ? trabajoDe(m.id).length > 0 : m.grupo === filtroGrupo)) &&
      (!q || plano(m.nombre).indexOf(q) >= 0 || plano(m.notas).indexOf(q) >= 0));
    lista = lista.slice().sort((a, b) =>
      (GRUPOS.indexOf(a.grupo || 'otro') - GRUPOS.indexOf(b.grupo || 'otro')) ||
      a.nombre.localeCompare(b.nombre, 'es'));
    // Siguiendo una rutina, sólo sus máquinas y en su orden: es la lista de hoy.
    if (rutina) lista = N.estadoRutina(rutina, estado.maquinas, estado.series_hoy).maquinas;
    let html = '';
    let grupoActual = null;
    const conTitulos = !rutina && !filtroGrupo && !q && lista.length > 5;
    lista.forEach((m, i) => {
      if (conTitulos && (m.grupo || 'otro') !== grupoActual) {
        grupoActual = m.grupo || 'otro';
        html += '<li class="grupo-titulo">' + esc(grupoActual === 'otro' && !m.grupo ? 'Sin grupo' : grupoActual) + '</li>';
      }
      const n = trabajoDe(m.id).length;
      html += '<li><button type="button" class="maquina' + (n ? ' hecha' : '') + '" data-maquina="' + esc(m.id) + '">' +
        miniatura(m) +
        '<span class="m-texto"><span class="m-nombre">' + (rutina ? (i + 1) + '. ' : '') + esc(m.nombre) + '</span>' +
        '<span class="m-ultima">' + esc(lineaMaquina(m)) + '</span></span>' +
        (n ? '<span class="m-hoy"><svg class="ico"><use href="#i-check"/></svg>' + (m.unidad === 'cardio' ? '' : n) + '</span>' : '') +
        '</button></li>';
    });
    $('#maquinas').innerHTML = html;
    $('#sin-maquinas').hidden = estado.maquinas.length > 0 || primeraCarga;
    $('#botones-maquinas').hidden = !estado.maquinas.length || !!rutina;
    $('.buscador').hidden = !estado.maquinas.length || !!rutina;
  }

  // ── Rutinas ────────────────────────────────────────────────────────────────
  //
  // La rutina que se sigue hoy se recuerda en el teléfono (con su fecha):
  // cerrar la app a mitad no pierde por dónde ibas, y al día siguiente ya no
  // está puesta. Lo hecho no se guarda aparte: es lo registrado hoy.

  const RUTINA = 'rutina-activa';
  let rutinaActiva = null;     // { id, fecha }

  function leerRutinaActiva() {
    try {
      const r = JSON.parse(localStorage.getItem(RUTINA) || 'null');
      return r && r.id ? r : null;
    } catch (e) { return null; }
  }

  function ponerRutinaActiva(id) {
    rutinaActiva = id ? { id, fecha: estado.hoy } : null;
    try {
      if (rutinaActiva) localStorage.setItem(RUTINA, JSON.stringify(rutinaActiva));
      else localStorage.removeItem(RUTINA);
    } catch (e) { /* sin almacenamiento: dura mientras la app esté abierta */ }
  }

  function rutinaDeHoy() {
    // Al día siguiente ya no está puesta, aunque la app se quedara abierta.
    if (!rutinaActiva || rutinaActiva.fecha !== estado.hoy) return null;
    return (estado.rutinas || []).find(r => r.id === rutinaActiva.id) || null;
  }

  function pintarRutinas(rutina) {
    const fila = $('#rutinas');
    const activa = $('#rutina-activa');
    if (rutina) {
      const er = N.estadoRutina(rutina, estado.maquinas, estado.series_hoy);
      fila.hidden = true;
      activa.hidden = false;
      const pct = er.total ? Math.round((er.hechas / er.total) * 100) : 0;
      activa.innerHTML =
        '<div class="ra-cabeza"><div class="ra-titulo"><h2>' + esc(rutina.nombre) + '</h2>' +
        '<span class="nota">' + er.hechas + ' de ' + er.total + ' hechas</span></div>' +
        '<button type="button" class="icono-boton" data-ra-editar aria-label="Editar la rutina"><svg class="ico"><use href="#i-lapiz"/></svg></button>' +
        '<button type="button" class="icono-boton" data-ra-salir aria-label="Dejar la rutina"><svg class="ico"><use href="#i-cerrar"/></svg></button></div>' +
        '<div class="barra"><i style="width:' + pct + '%"></i></div>' +
        (er.siguiente
          ? '<button type="button" class="cta grande" data-ra-siguiente="' + esc(er.siguiente.id) + '">' +
            (er.hechas ? 'Siguiente: ' : 'Empezar: ') + esc(er.siguiente.nombre) + '</button>'
          : '<button type="button" class="boton ancho" data-ra-salir>Rutina completa · terminar</button>');
      return;
    }
    activa.hidden = true;
    fila.hidden = !estado.maquinas.length;
    const rutinas = estado.rutinas || [];
    fila.innerHTML = rutinas.map(r => {
      const er = N.estadoRutina(r, estado.maquinas, estado.series_hoy);
      return '<button type="button" class="rutina" data-rutina="' + esc(r.id) + '"><b>' + esc(r.nombre) + '</b><span>' +
        er.total + (er.total === 1 ? ' máquina' : ' máquinas') +
        (er.ultimaFecha ? ' · ' + esc(N.haceDias(er.ultimaFecha, estado.hoy)) : '') + '</span></button>';
    }).join('') +
      '<button type="button" class="rutina nueva" id="nueva-rutina"><b>+ Rutina</b>' +
      (rutinas.length ? '' : '<span>p. ej. «Pierna»</span>') + '</button>';
  }

  /* Un toque en la rutina y ya estás en la primera máquina que falta. */
  function empezarRutina(id) {
    ponerRutinaActiva(id);
    filtroGrupo = '';
    busqueda = '';
    $('#buscar').value = '';
    pintarGym();
    const r = rutinaDeHoy();
    const er = r && N.estadoRutina(r, estado.maquinas, estado.series_hoy);
    if (er && er.siguiente) abrirSerie(er.siguiente.id);
  }

  function dejarRutina() {
    ponerRutinaActiva(null);
    pintarGym();
  }

  let rutinaEditando = null;
  let eleccion = [];
  let ocultasRutina = [];

  function abrirRutina(id) {
    const r = id ? (estado.rutinas || []).find(x => x.id === id) : null;
    rutinaEditando = r ? r.id : null;
    const activas = new Set(estado.maquinas.map(m => m.id));
    eleccion = r ? r.maquinas.filter(mid => activas.has(mid)) : [];
    // Las archivadas no se ven aquí, pero no se pierden al guardar: si se
    // recuperan, vuelven a estar en su rutina.
    ocultasRutina = r ? r.maquinas.filter(mid => !activas.has(mid)) : [];
    const f = $('#f-rutina');
    f.nombre.value = r ? r.nombre : '';
    $('#ru-titulo').textContent = r ? 'Editar rutina' : 'Nueva rutina';
    $('#ru-borrar').hidden = !r;
    pintarEleccion();
    abrirHoja('hoja-rutina');
  }

  function pintarEleccion() {
    const lista = estado.maquinas.slice().sort((a, b) =>
      (GRUPOS.indexOf(a.grupo || 'otro') - GRUPOS.indexOf(b.grupo || 'otro')) || a.nombre.localeCompare(b.nombre, 'es'));
    let html = '';
    let grupo = null;
    for (const m of lista) {
      if ((m.grupo || '') !== grupo) {
        grupo = m.grupo || '';
        html += '<li class="grupo-titulo fila-grupo"><span>' + esc(grupo || 'Sin grupo') + '</span>' +
          '<button type="button" class="enlace" data-elegir-grupo="' + esc(grupo) + '">Añadir todas</button></li>';
      }
      const i = eleccion.indexOf(m.id);
      html += '<li><button type="button" class="elegible' + (i >= 0 ? ' elegida' : '') + '" data-elegir="' + esc(m.id) + '">' +
        '<span class="orden">' + (i >= 0 ? i + 1 : '') + '</span><span class="e-nombre">' + esc(m.nombre) + '</span></button></li>';
    }
    $('#ru-maquinas').innerHTML = html;
    $('#ru-guardar').textContent = eleccion.length
      ? 'Guardar rutina · ' + eleccion.length + (eleccion.length === 1 ? ' máquina' : ' máquinas') : 'Guardar rutina';
  }

  const guardarRutina = unaVez('rutina', 1500, async () => {
    const nombre = $('#f-rutina').nombre.value.trim();
    if (!nombre) { avisar('Ponle un nombre: «Pierna», «Pecho y tríceps»…'); return false; }
    if (!eleccion.length) { avisar('Elige al menos una máquina'); return false; }
    const nueva = !rutinaEditando;
    const datos = { id: rutinaEditando || uid(), nombre, maquinas: eleccion.concat(ocultasRutina) };
    await operar(nueva ? 'rutina.crear' : 'rutina.editar', datos);
    cerrarHoja('hoja-rutina');
    avisar(nueva ? '«' + nombre + '» creada: tócala al llegar al gimnasio' : 'Rutina guardada');
  });

  async function borrarRutina() {
    const r = (estado.rutinas || []).find(x => x.id === rutinaEditando);
    if (!r) return;
    if (!await confirmar('¿Borrar la rutina «' + r.nombre + '»? Las máquinas y lo que hiciste con ellas se quedan.', 'Borrar')) return;
    if (rutinaActiva && rutinaActiva.id === r.id) ponerRutinaActiva(null);
    await operar('rutina.borrar', { id: r.id });
    cerrarHoja('hoja-rutina');
    avisar('Rutina borrada');
  }

  // ── Registrar una serie ────────────────────────────────────────────────────

  let serieAbierta = null;   // { id: maquina, editando: id de serie | null }

  function maquinaAbierta() {
    return serieAbierta && estado.maquinas.find(m => m.id === serieAbierta.id);
  }

  function ponerValores(v) {
    $('#s-peso').value = N.numero(v.peso);
    $('#s-reps').value = v.reps;
    $('#s-minutos').value = v.minutos ? N.numero(v.minutos) : '';
    $('#s-distancia').value = v.distancia ? N.numero(v.distancia, 2) : '';
    $('#s-kcal').value = v.kcal ? Math.round(v.kcal) : '';
  }

  function abrirSerie(id) {
    const m = estado.maquinas.find(x => x.id === id);
    if (!m) return;
    serieAbierta = { id, editando: null };
    const url = urlFoto(m.foto, m.id);
    $('#s-foto').hidden = !url;
    if (url) $('#s-foto').src = url;
    $('#s-nombre').textContent = m.nombre;
    $('#s-notas').textContent = m.notas || '';
    $('#s-notas').hidden = !m.notas;
    const etiquetas = { kg: ['Peso', 'kg'], lb: ['Peso', 'lb'], placa: ['Placa', 'placa'], corporal: ['Lastre', '+kg'] };
    const [etq, unidad] = etiquetas[m.unidad] || etiquetas.kg;
    $('#s-peso-etq').textContent = etq;
    $('#s-unidad').textContent = unidad;
    $('#s-fuerza').hidden = m.unidad === 'cardio';
    $('#s-cardio').hidden = m.unidad !== 'cardio';
    ponerValores(N.propuesta(m, estado.series_hoy));
    pintarHojaSerie();
    // Desde «Siguiente» la hoja ya está abierta: se rellena con la otra
    // máquina sin cerrarla, y se vuelve arriba.
    $('#hoja-serie').scrollTop = 0;
    abrirHoja('hoja-serie');
  }

  function pintarHojaSerie() {
    const m = maquinaAbierta();
    if (!m) return;
    const todas = seriesDe(m.id);
    const hoy = N.trabajo(todas);
    const u = m.ultima;
    const ultima = $('#s-ultima');
    if (u && u.series.length) {
      ultima.hidden = false;
      ultima.innerHTML = '<span class="ultima-etq">La última vez · ' + esc(N.textoFecha(u.fecha, estado.hoy)) +
        '</span><div class="chips">' +
        u.series.map((s, i) => '<button type="button" class="chip" data-copiar="' + i + '">' +
          esc(N.textoSerie(s, m.unidad)) + '</button>').join('') + '</div>';
    } else if (m.peso_inicial !== null && m.peso_inicial !== undefined) {
      ultima.hidden = false;
      ultima.innerHTML = '<span class="ultima-etq">De tu lista: ' + esc(N.textoPeso(m.peso_inicial, m.unidad) +
        (m.series_inicial && m.reps_inicial ? ' · ' + m.series_inicial + ' × ' + m.reps_inicial : '')) + '</span>';
    } else {
      ultima.hidden = false;
      ultima.innerHTML = '<span class="ultima-etq">Primera vez en esta máquina.</span>';
    }

    const editando = serieAbierta.editando;
    const cardio = m.unidad === 'cardio';
    pintarCalentamiento(m, todas, hoy, editando);
    pintarComoSeHace(m);
    $('#s-guardar').textContent = editando ? 'Guardar cambios'
      : cardio ? (hoy.length ? 'Guardar otra vez' : 'Guardar cardio') : 'Guardar serie ' + (hoy.length + 1);
    $('#s-edicion').hidden = !editando;
    const repetir = $('#s-repetir');
    repetir.hidden = cardio || !!editando || hoy.length > 0 || !u || !u.series.length;
    if (!repetir.hidden) {
      $('#s-repetir-texto').textContent = 'Repetir la última vez · ' + u.series.length +
        (u.series.length === 1 ? ' serie' : ' series');
    }

    const caja = $('#s-hoy');
    if (todas.length) {
      // Numeradas sólo las de trabajo: el calentamiento sale como «Cal.».
      let n = 0;
      caja.innerHTML = '<span class="ultima-etq">Hoy · toca ' + (todas.length === 1 ? 'para corregir' : 'una para corregirla') +
        '</span><div class="chips">' +
        todas.map(s => '<button type="button" class="chip' + (s.id === editando ? ' activa' : '') + '" data-editar-serie="' +
          esc(s.id) + '">' + (cardio ? '' : N.esCalentamiento(s) ? 'Cal. · ' : (++n) + 'ª · ') +
          esc(N.textoSerie(s, m.unidad)) + '</button>').join('') + '</div>';
    } else {
      caja.innerHTML = '';
    }

    // Siguiendo una rutina: de qué va y a cuál toca ir después.
    const rutina = rutinaDeHoy();
    const enRutina = rutina && rutina.maquinas.indexOf(m.id) >= 0;
    const er = enRutina && N.estadoRutina(rutina, estado.maquinas, estado.series_hoy, m.id);
    $('#s-rutina').hidden = !enRutina;
    const siguiente = $('#s-siguiente');
    siguiente.hidden = true;
    if (enRutina) {
      const posicion = er.maquinas.findIndex(x => x.id === m.id) + 1;
      $('#s-rutina').textContent = rutina.nombre + ' · ' + posicion + ' de ' + er.total;
      const todasHechas = er.hechas === er.total;
      if (!editando && (er.siguiente || todasHechas)) {
        siguiente.hidden = false;
        siguiente.dataset.siguiente = er.siguiente ? er.siguiente.id : '';
        $('#s-siguiente-texto').textContent = er.siguiente ? 'Siguiente: ' + er.siguiente.nombre : 'Terminar la rutina';
      }
    }
  }

  /* El calentamiento sugerido, antes de la primera serie de trabajo del día:
     un toque lo apunta, marcado como calentamiento. Con la primera serie de
     trabajo ya no hace falta y se quita. */
  function pintarCalentamiento(m, todas, trabajoHoy, editando) {
    const caja = $('#s-calentar');
    const peso = N.pesoDeTrabajo(m, estado.series_hoy);
    const lista = trabajoHoy.length || editando ? [] : N.calentamientos(m, peso);
    caja.hidden = !lista.length;
    if (!lista.length) { caja.innerHTML = ''; return; }
    const hechas = todas.length - trabajoHoy.length;
    caja.innerHTML = '<span class="ultima-etq">Calentamiento antes de ' + esc(N.textoPeso(peso, m.unidad)) +
      ' · toca para apuntarlo</span><div class="chips">' +
      lista.map((c, i) => '<button type="button" class="chip' + (i < hechas ? ' hecha' : '') + '" data-calentar="' + i + '">' +
        (i < hechas ? '✓ ' : '') + esc(N.textoSerie(c, m.unidad)) + '</button>').join('') + '</div>';
  }

  /* Cuánto se descansará y por qué, y el ritmo con el tiempo de una serie. */
  function pintarComoSeHace(m) {
    const caja = $('#s-como');
    if (m.unidad === 'cardio') { caja.hidden = true; return; }
    const d = N.descansoSugerido(m, estado.ajustes);
    const reps = Math.round(leerNumero($('#s-reps').value) || 0);
    const t = N.textoTempo(m.tempo, reps);
    caja.hidden = false;
    caja.innerHTML = 'Descanso <b>' + esc(N.reloj(d.segundos)) + '</b> · ' + esc(d.motivo) +
      (t ? '<br>Ritmo <b>' + esc(m.tempo) + '</b>: ' + esc(t.texto) +
           (t.serie ? ' · unos ' + t.serie + ' s por serie de ' + reps : '') : '');
  }

  function apuntarCalentamiento(i) {
    const m = maquinaAbierta();
    if (!m) return undefined;
    return unaVez('calentar:' + m.id + ':' + i, 1500, async () => {
      alDia();
      const todas = seriesDe(m.id);
      const trabajoHoy = N.trabajo(todas);
      const c = N.calentamientos(m, N.pesoDeTrabajo(m, estado.series_hoy))[i];
      if (!c || trabajoHoy.length || i < todas.length - trabajoHoy.length) return false;
      const id = uid();
      await operar('serie.crear', { id, maquina_id: m.id, fecha: estado.hoy, hecha: new Date().toISOString(),
                                    peso: c.peso, reps: c.reps, calentamiento: 1 });
      vibrar(15);
      avisar('Calentamiento apuntado · ' + N.textoSerie(c, m.unidad), 'Deshacer', () => operar('serie.borrar', { id }));
      return true;
    })();
  }

  function pasoDe(m, campo) {
    if (campo === 'reps') return 1;
    if (campo === 'distancia') return 0.5;
    if (campo === 'minutos') return Number(m.incremento) || 5;
    return Number(m.incremento) || (m.unidad === 'lb' ? 5 : m.unidad === 'placa' ? 1 : 2.5);
  }

  async function guardarCardio(m) {
    const leidos = {};
    for (const campo of ['minutos', 'distancia', 'kcal']) {
      leidos[campo] = leerNumero($('#s-' + campo).value);
      if (Number.isNaN(leidos[campo])) { avisar('«' + $('#s-' + campo).value + '» no es un número'); return false; }
    }
    if (!leidos.minutos) { avisar('Faltan los minutos'); return false; }
    const datos = { minutos: leidos.minutos, distancia: leidos.distancia || null,
                    kcal: leidos.kcal ? Math.round(leidos.kcal) : null };
    if (serieAbierta.editando) {
      await operar('serie.editar', Object.assign({ id: serieAbierta.editando }, datos));
      serieAbierta.editando = null;
      pintarHojaSerie();
      avisar('Corregido');
      return;
    }
    const marca = N.esMarca(m, 0, 0, estado.series_hoy, datos);
    const id = uid();
    await operar('serie.crear', Object.assign({ id, maquina_id: m.id, fecha: estado.hoy, hecha: new Date().toISOString(),
                                                peso: 0, reps: 0 }, datos));
    vibrar(marca ? [40, 60, 40] : 25);
    // Sin descanso: después del cardio no se cuenta un minuto y medio.
    const texto = marca === 'distancia' ? '¡Marca! Nunca habías llegado tan lejos aquí'
      : marca === 'minutos' ? '¡Marca! Tu sesión más larga aquí'
      : 'Cardio guardado · ' + N.textoCardio(datos);
    avisar(texto, 'Deshacer', () => operar('serie.borrar', { id }));
  }

  /* La clave lleva la máquina: en una rutina, guardar aquí y enseguida en la
     siguiente son dos series de verdad, no un doble toque. */
  function guardarSerie() {
    alDia();
    const m = maquinaAbierta();
    return m ? unaVez('serie:' + m.id, 700, guardarSerieYa)(m) : undefined;
  }

  async function guardarSerieYa(m) {
    if (m.unidad === 'cardio') return guardarCardio(m);
    prepararSonido();
    // Se mira si es un número ANTES de poner el cero por omisión: NaN || 0 es
    // 0, y «8O» (una O por un cero) se guardaba como una serie de 0 kg.
    const pesoLeido = leerNumero($('#s-peso').value);
    const repsLeidas = leerNumero($('#s-reps').value);
    if (Number.isNaN(pesoLeido)) { avisar('«' + $('#s-peso').value + '» no es un número'); return false; }
    if (Number.isNaN(repsLeidas)) { avisar('«' + $('#s-reps').value + '» no es un número de repeticiones'); return false; }
    const peso = pesoLeido || 0;
    const reps = Math.round(repsLeidas || 0);
    if (!reps) { avisar('Faltan las repeticiones'); return false; }
    if (serieAbierta.editando) {
      await operar('serie.editar', { id: serieAbierta.editando, peso, reps });
      serieAbierta.editando = null;
      pintarHojaSerie();
      avisar('Serie corregida');
      return;
    }
    const marca = N.esMarca(m, peso, reps, estado.series_hoy);
    const id = uid();
    const n = trabajoDe(m.id).length + 1;
    await operar('serie.crear', { id, maquina_id: m.id, fecha: estado.hoy, hecha: new Date().toISOString(), peso, reps });
    vibrar(marca ? [40, 60, 40] : 25);
    iniciarDescanso(N.descansoSugerido(m, estado.ajustes).segundos);
    const texto = marca === 'peso' ? '¡Marca! Nunca habías movido tanto aquí'
      : marca === 'rm' ? '¡Marca! Tu mejor serie en esta máquina'
      : 'Serie ' + n + ' guardada';
    avisar(texto, 'Deshacer', () => operar('serie.borrar', { id }));
  }

  const repetirUltima = unaVez('repetir', 1500, async () => {
    alDia();
    const m = maquinaAbierta();
    if (!m || !m.ultima) return;
    const base = Date.now();
    for (let i = 0; i < m.ultima.series.length; i++) {
      const s = m.ultima.series[i];
      await operar('serie.crear', { id: uid(), maquina_id: m.id, fecha: estado.hoy,
                                    hecha: new Date(base + i * 1000).toISOString(), peso: s.peso, reps: s.reps });
    }
    vibrar(25);
    const ids = trabajoDe(m.id).map(s => s.id);
    avisar(m.ultima.series.length + ' series guardadas', 'Deshacer', async () => {
      for (const id of ids) await operar('serie.borrar', { id });
    });
  });

  // ── Descanso ───────────────────────────────────────────────────────────────

  let descanso = null;      // { fin }
  let reloj = null;
  let bloqueo = null;
  let audio = null;

  function prepararSonido() {
    // El navegador sólo deja sonar audio creado tras un toque del usuario.
    try {
      if (!audio) audio = new (window.AudioContext || window.webkitAudioContext)();
      if (audio.state === 'suspended') audio.resume();
    } catch (e) { audio = null; }
  }

  function pitar() {
    if (!audio) return;
    try {
      [0, 0.22].forEach(t => {
        const o = audio.createOscillator();
        const g = audio.createGain();
        o.frequency.value = 880;
        g.gain.setValueAtTime(0.0001, audio.currentTime + t);
        g.gain.exponentialRampToValueAtTime(0.25, audio.currentTime + t + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, audio.currentTime + t + 0.16);
        o.connect(g).connect(audio.destination);
        o.start(audio.currentTime + t);
        o.stop(audio.currentTime + t + 0.18);
      });
    } catch (e) { /* sin sonido */ }
  }

  function iniciarDescanso(segundos) {
    descanso = { fin: Date.now() + segundos * 1000 };
    try { localStorage.setItem('descanso', JSON.stringify(descanso)); } catch (e) { /* nada */ }
    // Que la pantalla no se apague mientras cuenta: con el teléfono bloqueado
    // no se ve cuánto queda.
    try {
      if (navigator.wakeLock && !bloqueo) navigator.wakeLock.request('screen').then(b => { bloqueo = b; }).catch(() => {});
    } catch (e) { /* no hay */ }
    $('#descanso').classList.remove('terminado');
    $('#descanso-etq').textContent = 'Descanso';
    $('#descanso').hidden = false;
    document.body.classList.add('con-descanso');
    clearInterval(reloj);
    reloj = setInterval(latido, 250);
    latido();
  }

  function latido() {
    if (!descanso) return;
    const queda = (descanso.fin - Date.now()) / 1000;
    if (queda <= 0) {
      terminarDescanso(true);
      return;
    }
    $('#descanso-reloj').textContent = N.reloj(queda);
  }

  function terminarDescanso(sonar) {
    clearInterval(reloj);
    descanso = null;
    try { localStorage.removeItem('descanso'); } catch (e) { /* nada */ }
    if (bloqueo) { try { bloqueo.release(); } catch (e) { /* nada */ } bloqueo = null; }
    if (sonar) {
      vibrar([250, 120, 250]);
      pitar();
      $('#descanso').classList.add('terminado');
      $('#descanso-etq').textContent = 'A por la siguiente';
      $('#descanso-reloj').textContent = '';
      setTimeout(() => { if (!descanso) ocultarDescanso(); }, 5000);
    } else {
      ocultarDescanso();
    }
  }

  function ocultarDescanso() {
    $('#descanso').hidden = true;
    document.body.classList.remove('con-descanso');
  }

  function recuperarDescanso() {
    try {
      const d = JSON.parse(localStorage.getItem('descanso') || 'null');
      if (d && d.fin > Date.now()) {
        descanso = d;
        $('#descanso').hidden = false;
        document.body.classList.add('con-descanso');
        clearInterval(reloj);
        reloj = setInterval(latido, 250);
        latido();
      } else if (d) {
        localStorage.removeItem('descanso');
      }
    } catch (e) { /* nada */ }
  }

  // ── Máquina: crear y editar ────────────────────────────────────────────────

  let maquinaEditando = null;
  let fotoMaquina = null;
  let quitarFotoMaquina = false;
  let unidadMaquina = 'kg';
  let tipoMaquina = '';

  const NOTAS_TIPO = {
    '': 'Sin indicar, descansas lo general de Ajustes y calientas con 2 series.',
    compuesto: 'Varias articulaciones y mucho peso (prensa, press, remo): descanso de 2:30 y 2 series de calentamiento.',
    aislamiento: 'Una sola articulación (curl, extensión): descanso de 1:15 y 1 serie de calentamiento.',
  };

  function elegirTipo(t) {
    tipoMaquina = t || '';
    for (const b of $$('#m-tipos .chip')) b.classList.toggle('activa', b.dataset.tipo === tipoMaquina);
    $('#m-tipo-nota').textContent = NOTAS_TIPO[tipoMaquina];
    // Vacío, el descanso es el sugerido: se dice cuál.
    const d = N.descansoSugerido({ tipo: tipoMaquina || null }, estado.ajustes);
    $('#f-maquina').descanso.placeholder = 'auto: ' + N.reloj(d.segundos);
  }

  const NOTAS_UNIDAD = {
    kg: '', lb: '',
    placa: 'Para pilas de placas numeradas: apuntas la posición del pasador.',
    corporal: 'Peso corporal: el número es el lastre que añades (0 = sin lastre).',
    cardio: 'Caminadora, bici, elíptica: apuntas minutos y, si la máquina los marca, kilómetros y calorías.',
  };
  const INCREMENTO_DE = { kg: 2.5, lb: 5, placa: 1, corporal: 2.5, cardio: 5 };

  function elegirUnidad(u, tocarIncremento) {
    unidadMaquina = u;
    for (const b of $$('#m-unidades .chip')) b.classList.toggle('activa', b.dataset.unidad === u);
    $('#m-unidad-nota').textContent = NOTAS_UNIDAD[u];
    if (tocarIncremento) $('#f-maquina').incremento.value = N.numero(INCREMENTO_DE[u] || 2.5);
    $('#m-incremento-etq').textContent = u === 'cardio' ? 'Minutos por toque de ±' : 'Cada toque de ±';
    // Después del cardio no hay descanso que contar; y una caminadora sin
    // grupo es, casi seguro, cardio.
    $('#m-descanso').hidden = u === 'cardio';
    $('#m-como').hidden = u === 'cardio';
    const f = $('#f-maquina');
    if (u === 'cardio' && !f.grupo.value) f.grupo.value = 'cardio';
  }

  function abrirMaquina(id) {
    const m = id ? estado.maquinas.find(x => x.id === id) : null;
    maquinaEditando = m ? m.id : null;
    fotoMaquina = null;
    quitarFotoMaquina = false;
    const f = $('#f-maquina');
    f.reset();
    $('#m-titulo').textContent = m ? 'Editar máquina' : 'Nueva máquina';
    $('#m-grupo').innerHTML = '<option value="">Sin grupo</option>' +
      GRUPOS.map(g => '<option value="' + g + '">' + g[0].toUpperCase() + g.slice(1) + '</option>').join('');
    f.nombre.value = m ? m.nombre : '';
    f.grupo.value = m ? (m.grupo || '') : (filtroGrupo && filtroGrupo !== 'hoy' ? filtroGrupo : '');
    f.notas.value = m ? (m.notas || '') : '';
    f.descanso.value = m && m.descanso ? m.descanso : '';
    f.tempo.value = m && m.tempo ? m.tempo : '';
    f.calentamientos.value = m && m.calentamientos !== null && m.calentamientos !== undefined ? m.calentamientos : '';
    elegirUnidad(m ? m.unidad : 'kg', !m);
    elegirTipo(m ? m.tipo : '');
    if (m) f.incremento.value = N.numero(m.incremento);
    const url = m ? urlFoto(m.foto, m.id) : null;
    $('#m-foto-img').hidden = !url;
    if (url) $('#m-foto-img').src = url;
    $('#m-foto-texto').textContent = url ? 'Cambiar foto' : 'Añadir foto';
    $('#m-foto-quitar').hidden = !url;
    $('#m-archivar').hidden = !m;
    abrirHoja('hoja-maquina');
    if (!m) setTimeout(() => f.nombre.focus(), 50);
  }

  async function guardarMaquina() {
    const f = $('#f-maquina');
    const nombre = f.nombre.value.trim();
    if (!nombre) { avisar('Ponle un nombre'); return false; }
    const incremento = leerNumero(f.incremento.value);
    const descansoM = leerNumero(f.descanso.value);
    // Lo mismo que comprueba el servidor (gym.leer_tempo): mejor decirlo aquí
    // que ver la ficha apartada en la cola.
    const tempo = f.tempo.value.replace(/\s+/g, '');
    if (tempo && (!/^\d{1,2}-\d{1,2}-\d{1,2}$/.test(tempo) || tempo.split('-').some(x => Number(x) > 20))) {
      avisar('El ritmo va como 3-1-1: segundos de bajada, pausa y subida'); return false;
    }
    const calent = leerNumero(f.calentamientos.value);
    if (Number.isNaN(calent) || (calent !== null && (calent > 3 || calent % 1))) {
      avisar('Series de calentamiento: de 0 a 3, o vacío para automático'); return false;
    }
    const datos = {
      id: maquinaEditando || uid(), nombre, grupo: f.grupo.value, unidad: unidadMaquina,
      incremento: incremento && !isNaN(incremento) ? incremento : null,
      descanso: descansoM && !isNaN(descansoM) ? Math.round(descansoM) : null,
      notas: f.notas.value.trim(),
      tempo: tempo ? tempo.split('-').map(Number).join('-') : null,
      tipo: tipoMaquina || null,
      calentamientos: calent,
    };
    if (quitarFotoMaquina && !fotoMaquina) datos.quitar_foto = true;
    const nueva = !maquinaEditando;
    if (fotoMaquina) urlsLocales.set(datos.id, URL.createObjectURL(fotoMaquina));
    else if (quitarFotoMaquina) urlsLocales.delete(datos.id);
    await operar(nueva ? 'maquina.crear' : 'maquina.editar', datos, fotoMaquina);
    cerrarHoja('hoja-maquina');
    if (nueva) {
      avisar('«' + nombre + '» creada');
      setTimeout(() => abrirSerie(datos.id), 150);
    } else {
      avisar('Guardado');
      if (serieAbierta && serieAbierta.id === datos.id) abrirSerieDeNuevo();
    }
  }

  function abrirSerieDeNuevo() {
    const id = serieAbierta.id;
    cerrarHoja('hoja-serie');
    setTimeout(() => abrirSerie(id), 120);
  }

  async function archivarMaquina() {
    const m = estado.maquinas.find(x => x.id === maquinaEditando);
    if (!m) return;
    const si = await confirmar('¿Archivar «' + m.nombre + '»? Deja de salir en la lista; su historial se conserva y la puedes recuperar en Ajustes.', 'Archivar');
    if (!si) return;
    await operar('maquina.editar', { id: m.id, archivada: true });
    cerrarHoja('hoja-maquina');
    if (serieAbierta && serieAbierta.id === m.id) cerrarHoja('hoja-serie');
    avisar('Archivada', 'Deshacer', () => operar('maquina.editar', { id: m.id, archivada: false }).then(refrescar));
  }

  // ── Alta de varias ─────────────────────────────────────────────────────────

  let propuestas = [];
  let fotosAlta = [];

  function modoAlta(modo) {
    for (const x of $$('#alta-modos .chip')) x.classList.toggle('activa', x.dataset.modo === modo);
    $('#alta-catalogo').hidden = modo !== 'catalogo';
    $('#alta-texto').hidden = modo !== 'texto';
    $('#alta-fotos').hidden = modo !== 'fotos';
    if (modo !== 'catalogo') $('#cat-anadir').hidden = true;
    else pintarCatalogo();
  }

  function abrirAlta() {
    modoAlta('catalogo');
    abrirCatalogo();
    propuestas = [];
    fotosAlta = [];
    $('#a-propuestas').innerHTML = '';
    $('#a-crear').hidden = true;
    $('#a-estado').hidden = true;
    $('#a-fotos-texto').textContent = 'Elegir fotos';
    $('#a-leer-fotos').disabled = true;
    abrirHoja('hoja-alta');
  }

  function estadoAlta(texto) {
    $('#a-estado').hidden = !texto;
    $('#a-estado').textContent = texto || '';
  }

  async function leerTexto() {
    const texto = $('#a-texto').value.trim();
    if (!texto) { avisar('Pega primero tu lista'); return; }
    estadoAlta('Leyendo…');
    const r = await pedir('/api/maquinas/lote/texto', { method: 'POST', body: formulario({ texto }) });
    if (r.status !== 200) { estadoAlta(r.status ? motivo(r) : 'Sin conexión: la alta de varias necesita red.'); return; }
    // Cada propuesta lleva ya su id: si «Crear» se corta a medias y se vuelve
    // a tocar, el servidor reconoce las que ya llegaron en vez de duplicarlas.
    propuestas = r.cuerpo.propuestas.map(p => Object.assign({ elegida: true, id: uid() }, p));
    estadoAlta(propuestas.length ? 'Revisa nombre y grupo. Lo que no quieras, desmárcalo.' : 'No encontré ninguna máquina en ese texto.');
    pintarPropuestas();
  }

  async function leerFotos() {
    if (!fotosAlta.length) return;
    const boton = $('#a-leer-fotos');
    boton.disabled = true;
    estadoAlta('Leyendo ' + fotosAlta.length + (fotosAlta.length === 1 ? ' foto' : ' fotos') + '… unos segundos por foto.');
    const f = new FormData();
    f.append('datos', '{}');
    for (const archivo of fotosAlta) f.append('fotos', await reducirFoto(archivo), 'foto.jpg');
    const r = await pedir('/api/maquinas/lote/fotos', { method: 'POST', body: f }, 100000 * fotosAlta.length + 20000);
    boton.disabled = false;
    if (r.status !== 200) { estadoAlta(r.status ? motivo(r) : 'Sin conexión: leer fotos necesita red.'); return; }
    propuestas = propuestas.concat(r.cuerpo.propuestas.map(p => Object.assign({ elegida: true, id: uid() }, p)));
    const avisos = (r.cuerpo.avisos || []).join(' · ');
    estadoAlta((avisos ? avisos + ' — ' : '') + 'Leídas en ' + N.numero(r.cuerpo.segundos, 0) + ' s. Revisa y crea.');
    fotosAlta = [];
    $('#a-fotos-texto').textContent = 'Elegir más fotos';
    boton.disabled = true;
    pintarPropuestas();
  }

  function pintarPropuestas() {
    const opciones = g => '<option value="">Sin grupo</option>' + GRUPOS.map(x =>
      '<option value="' + x + '"' + (x === g ? ' selected' : '') + '>' + x[0].toUpperCase() + x.slice(1) + '</option>').join('');
    $('#a-propuestas').innerHTML = propuestas.map((p, i) => {
      const extra = [];
      if (p.peso_inicial !== null && p.peso_inicial !== undefined) extra.push(N.textoPeso(p.peso_inicial, p.unidad));
      if (p.series_inicial && p.reps_inicial) extra.push(p.series_inicial + '×' + p.reps_inicial);
      if (p.notas) extra.push(p.notas);
      return '<li class="propuesta' + (p.elegida ? '' : ' fuera') + '" data-i="' + i + '">' +
        '<label class="p-marca"><input type="checkbox" aria-label="Crear esta"' + (p.elegida ? ' checked' : '') + ' data-campo="elegida"></label>' +
        '<div class="p-campos"><input value="' + esc(p.nombre) + '" data-campo="nombre" aria-label="Nombre">' +
        '<div class="p-fila"><select data-campo="grupo" aria-label="Grupo">' + opciones(p.grupo) + '</select>' +
        '<div class="p-extra">' + (p.foto ? '<img src="/fotos/' + esc(p.foto) + '" alt="">' : '') +
        '<span>' + esc(extra.join(' · ')) + '</span></div></div></div>' +
        '</li>';
    }).join('');
    const n = propuestas.filter(p => p.elegida).length;
    $('#a-crear').hidden = !propuestas.length;
    $('#a-crear').disabled = !n;
    $('#a-crear').textContent = 'Crear ' + n + (n === 1 ? ' máquina' : ' máquinas');
  }

  async function crearLote() {
    const elegidas = propuestas.filter(p => p.elegida && p.nombre.trim());
    if (!elegidas.length) return;
    const maquinas = elegidas.map(p => ({
      id: p.id, nombre: p.nombre.trim(), grupo: p.grupo, notas: p.notas, unidad: p.unidad,
      peso_inicial: p.peso_inicial, reps_inicial: p.reps_inicial, series_inicial: p.series_inicial, foto: p.foto || null,
    }));
    $('#a-crear').disabled = true;
    const r = await pedir('/api/maquinas/lote', { method: 'POST', body: formulario({ maquinas }) }, 30000);
    $('#a-crear').disabled = false;
    if (r.status !== 200) {
      estadoAlta(r.status ? motivo(r) : 'Se cortó la conexión. Vuelve a tocar «Crear»: las que ya llegaron no se duplican.');
      return;
    }
    cerrarHoja('hoja-alta');
    $('#a-texto').value = '';
    avisar(maquinas.length + (maquinas.length === 1 ? ' máquina creada' : ' máquinas creadas'));
    filtroGrupo = '';
    await refrescar();
  }

  // ── Comida ─────────────────────────────────────────────────────────────────

  let fotoComida = null;
  let momentoElegido = null;
  let estimacion = null;
  let estimando = false;
  let ctlEstimar = null;

  // ── Borrador de la comida ──────────────────────────────────────────────────
  //
  // Lo escrito, la foto y la estimación (que costó 5-20 s y una llamada al
  // modelo) se quedan en el teléfono hasta que la comida se guarda o se
  // descarta: Android cierra la app en segundo plano sin avisar —al abrir la
  // cámara, al contestar un mensaje— y al volver se perdía todo.

  const BORRADOR = 'borrador-comida';
  const BORRADOR_HORAS = 12;

  function guardarBorrador() {
    const texto = $('#c-texto').value;
    const e = estimacion ? Object.assign({}, estimacion, { titulo: leerTitulo() }) : null;
    try {
      if (!texto.trim() && !e && !fotoComida) localStorage.removeItem(BORRADOR);
      else localStorage.setItem(BORRADOR, JSON.stringify({ texto, momento: momentoElegido, estimacion: e, cuando: Date.now() }));
    } catch (err) { /* sin almacenamiento: se pierde al cerrar, como antes */ }
  }

  function borrarBorrador() {
    try { localStorage.removeItem(BORRADOR); } catch (e) { /* nada */ }
    A.escribir(BORRADOR + ':foto', null).catch(() => {});
  }

  function mostrarFotoComida() {
    $('#c-foto-img').src = URL.createObjectURL(fotoComida);
    $('#c-foto-vista').hidden = false;
  }

  async function restaurarBorrador() {
    let b = null;
    try { b = JSON.parse(localStorage.getItem(BORRADOR) || 'null'); } catch (e) { b = null; }
    if (b && !(Date.now() - b.cuando < BORRADOR_HORAS * 3600000)) { borrarBorrador(); b = null; }
    if (!b) return;
    $('#c-texto').value = b.texto || '';
    momentoElegido = b.momento || null;
    estimacion = b.estimacion || null;
    try {
      const foto = await A.leer(BORRADOR + ':foto');
      if (foto) { fotoComida = foto; mostrarFotoComida(); }
    } catch (e) { /* sin la foto */ }
    pintarResultado(true);
    pintarComida();
  }

  function diaVisto() { return diaComida || estado.hoy; }
  function esHoy() { return !diaComida || diaComida === estado.hoy; }

  function momentoActual() {
    return momentoElegido || N.momentoPorHora(new Date().getHours());
  }

  function pintarMomentos(caja, elegido) {
    caja.innerHTML = MOMENTOS.map(([v, t]) =>
      '<button type="button" class="chip' + (v === elegido ? ' activa' : '') + '" data-momento="' + v + '">' + t + '</button>').join('');
  }

  function barra(valor, objetivo) {
    if (!objetivo) return '';
    const pct = Math.min(100, Math.round((valor / objetivo) * 100));
    return '<div class="barra' + (valor > objetivo ? ' pasada' : '') + '"><i style="width:' + pct + '%"></i></div>';
  }

  function pintarComida() {
    const hoy = esHoy();
    const dia = diaVisto();
    const datos = hoy ? { comidas: estado.comidas_hoy, totales: estado.totales_hoy || N.totales(estado.comidas_hoy) }
      : diaDatos && diaDatos.fecha === dia ? diaDatos : null;
    $('#dia-hoy').textContent = hoy ? 'Hoy' : N.textoFecha(dia, estado.hoy);
    $('#vista-comida').classList.toggle('dia-pasado', !hoy);
    $('#dia-despues').disabled = hoy;
    $('#titulo-comidas').textContent = hoy ? 'Hoy' : N.textoFecha(dia, estado.hoy);

    const aj = estado.ajustes || {};
    const caja = $('#totales');
    if (!datos || datos.vacio) {
      caja.innerHTML = '<p class="nota">' + (datos || !enLinea ? 'Sin conexión: este día no está guardado en el teléfono. Se ve con red.' : 'Cargando…') + '</p>';
    } else {
      const t = datos.totales;
      let html = '<div class="total-principal"><b>' + N.miles(t.kcal) + '</b><span>kcal' +
        (t.kcal && t.kcal_max > t.kcal_min ? ' · entre ' + N.miles(t.kcal_min) + ' y ' + N.miles(t.kcal_max) : '') + '</span></div>';
      if (aj.objetivo_kcal) {
        const queda = aj.objetivo_kcal - t.kcal;
        html += barra(t.kcal, aj.objetivo_kcal) + '<p class="nota">Objetivo ' + N.miles(aj.objetivo_kcal) + ' · ' +
          (queda >= 0 ? 'quedan ' + N.miles(queda) : 'te pasas por ' + N.miles(-queda)) + '</p>';
      }
      const macros = [['proteina', 'Proteína'], ['carbohidratos', 'Carbos'], ['grasa', 'Grasa']];
      html += '<div class="macros">' + macros.map(([k, etq]) => {
        const obj = aj['objetivo_' + k];
        return '<div class="macro"><span class="m-cifra">' + N.numero(t[k], 0) + (obj ? '<small class="tenue"> / ' + obj + '</small>' : '') +
          ' g</span><span class="m-etq">' + etq + '</span>' + barra(t[k], obj) + '</div>';
      }).join('') + '</div>';
      if (t.pendientes) {
        html += '<p class="aviso-linea">' + t.pendientes + (t.pendientes === 1 ? ' comida sin estimar no cuenta' : ' comidas sin estimar no cuentan') + ' todavía</p>';
      }
      if (!aj.objetivo_kcal && hoy) html += '<button type="button" class="enlace" data-ir="ajustes">Poner un objetivo diario</button>';
      if (datos.soloResumen) html += '<p class="nota">Sin conexión: de este día sólo está el resumen; el detalle se ve con red.</p>';
      else if (datos.deCache) html += '<p class="nota">Sin conexión: es lo que se vio la última vez.</p>';
      caja.innerHTML = html;
    }
    pintarPlan(datos);
    pintarPlatillos();
    pintarComplementos();

    pintarMomentos($('#c-momentos'), momentoActual());
    $('#c-estimar').textContent = estimando ? 'Estimando…' : (enLinea ? 'Estimar' : 'Guardar sin estimar');
    $('#c-estimar').disabled = estimando;
    $('#c-sin-esperar').hidden = !estimando;

    const frec = hoy ? (estado.frecuentes || []).slice(0, 5) : [];
    $('#bloque-frecuentes').hidden = !frec.length;
    $('#frecuentes').innerHTML = frec.map((f, i) =>
      '<button type="button" class="frecuente" data-frecuente="' + i + '">' +
      '<span class="f-texto"><span class="f-nombre">' + esc(f.descripcion) + '</span>' +
      '<span class="f-sub">' + N.miles(f.kcal) + ' kcal · P ' + N.numero(f.proteina, 0) + ' g' +
      (f.usos > 1 ? ' · ' + f.usos + ' veces' : '') + '</span></span>' +
      '<span class="f-mas"><svg class="ico"><use href="#i-mas"/></svg></span></button>').join('');

    const comidas = datos ? datos.comidas : [];
    const lista = comidas.slice().sort((a, b) => String(a.hecha).localeCompare(String(b.hecha)));
    $('#comidas').innerHTML = lista.map(c => {
      const pendiente = c.estado === 'pendiente' || c.kcal === null || c.kcal === undefined;
      const hora = (() => { const d = new Date(c.hecha); return isNaN(d) ? '' : d.getHours() + ':' + String(d.getMinutes()).padStart(2, '0'); })();
      const url = urlFoto(c.foto, c.id);
      const momento = (MOMENTOS.find(x => x[0] === c.momento) || [null, ''])[1];
      return '<li><button type="button" class="comida' + (pendiente ? ' pendiente' : '') + '" data-comida="' + esc(c.id) + '">' +
        (url ? '<img class="miniatura" src="' + esc(url) + '" alt="" loading="lazy">' : '<span class="miniatura" aria-hidden="true">' + esc(iniciales(c.descripcion || '?')) + '</span>') +
        '<span class="c-texto"><span class="c-nombre">' + esc(c.descripcion || 'Sin descripción') + '</span>' +
        '<span class="c-sub">' + esc([momento, hora].filter(Boolean).join(' · ')) + (c.pendiente ? ' · por enviar' : '') + '</span>' +
        lineaComplementos(c) + '</span>' +
        '<span class="c-kcal">' + (pendiente ? 'Sin estimar<small>toca para estimar</small>'
          : N.miles(c.kcal) + ' kcal' + (c.kcal_max > c.kcal_min ? '<small>' + N.miles(c.kcal_min) + '–' + N.miles(c.kcal_max) + '</small>' : '')) +
        '</span></button></li>';
    }).join('');
    $('#sin-comidas').hidden = !!lista.length || !datos || !!datos.vacio || !!datos.soloResumen;
    pintarSeriesDia(hoy ? null : datos);
    pintarDiasAnteriores(hoy);
  }

  // ── Historial: los días anteriores ─────────────────────────────────────────
  //
  // El resumen de cada día llega con el estado (y se guarda en el teléfono);
  // el detalle de un día se pide al abrirlo y también se guarda, así que sin
  // red se ve lo que ya se vio y, de los demás, el resumen.

  let historialLargo = false;

  function pintarDiasAnteriores(hoy) {
    const dias = hoy ? (estado.historial || []) : [];
    $('#bloque-historial').hidden = !dias.length;
    const vistos = historialLargo ? dias : dias.slice(0, 7);
    $('#historial-dias').innerHTML = vistos.map(d => {
      const partes = [];
      if (d.comidas) partes.push(d.comidas + (d.comidas === 1 ? ' comida' : ' comidas') + (d.pendientes ? ' (' + d.pendientes + ' sin estimar)' : ''));
      if (d.series) partes.push(d.series + (d.series === 1 ? ' serie' : ' series'));
      if (d.cardio_min) partes.push(d.cardio_min + ' min de cardio');
      const kcal = d.comidas ? '<b>' + N.miles(d.kcal) + ' kcal</b> · P ' + N.numero(d.proteina, 0) + ' g' : '<b>Sin comidas</b>';
      return '<li><button type="button" class="dia-historial" data-dia="' + esc(d.fecha) + '">' +
        '<span class="dh-fecha">' + esc(N.textoFecha(d.fecha, estado.hoy)) + '</span>' +
        '<span class="dh-texto"><span>' + kcal + '</span><span class="dh-sub">' + esc(partes.join(' · ')) + '</span></span>' +
        '<svg class="ico"><use href="#i-flecha-der"/></svg></button></li>';
    }).join('');
    $('#historial-mas').hidden = historialLargo || dias.length <= 7;
  }

  function pintarSeriesDia(datos) {
    const caja = $('#series-dia');
    const series = datos && datos.series ? datos.series : [];
    caja.hidden = !series.length;
    if (!series.length) { caja.innerHTML = ''; return; }
    const porMaquina = new Map();
    for (const s of series) {
      if (!porMaquina.has(s.maquina_id)) {
        porMaquina.set(s.maquina_id, { nombre: s.maquina, unidad: s.unidad || (N.esCardio(s) ? 'cardio' : 'kg'), series: [] });
      }
      porMaquina.get(s.maquina_id).series.push(s);
    }
    caja.innerHTML = '<h3>Gym ese día</h3>' + Array.from(porMaquina.values()).map(m => {
      const trabajo = N.trabajo(m.series);
      const cal = m.series.length - trabajo.length;
      const texto = [N.resumenSeries(trabajo, m.unidad), cal ? cal + ' de calentamiento' : ''].filter(Boolean).join(' · ');
      return '<div class="sd-fila"><b>' + esc(m.nombre) + '</b><span>' + esc(texto) + '</span></div>';
    }).join('');
  }

  async function irADia(fecha) {
    diaComida = fecha && fecha < estado.hoy ? fecha : null;
    diaDatos = null;
    pintarComida();
    window.scrollTo(0, 0);
    if (diaComida) await cargarDia();
  }

  async function cambiarDia(delta) {
    const nuevo = N.sumarDias(diaVisto(), delta);
    if (nuevo > estado.hoy) return;
    diaComida = nuevo === estado.hoy ? null : nuevo;
    diaDatos = null;
    pintarComida();
    if (diaComida) await cargarDia();
  }

  async function cargarDia() {
    if (!diaComida) return;
    const fecha = diaComida;
    const r = await pedir('/api/dia/' + fecha);
    if (fecha !== diaComida) return;          // se cambió de día mientras llegaba
    if (r.status === 200 && r.cuerpo && r.cuerpo.fecha === fecha) {
      diaDatos = r.cuerpo;
      A.escribir('dia:' + fecha, r.cuerpo).catch(() => {});
    } else {
      let guardado = null;
      try { guardado = await A.leer('dia:' + fecha); } catch (e) { guardado = null; }
      if (fecha !== diaComida) return;
      const resumen = (estado.historial || []).find(d => d.fecha === fecha);
      if (guardado) diaDatos = Object.assign({}, guardado, { deCache: true });
      else if (resumen) diaDatos = { fecha, comidas: [], series: [], totales: resumen, soloResumen: true };
      else diaDatos = { fecha, comidas: [], series: [], totales: N.totales([]), vacio: true };
    }
    pintarComida();
  }

  function limpiarCaptura() {
    borrarBorrador();
    $('#c-texto').value = '';
    fotoComida = null;
    momentoElegido = null;
    $('#c-foto-vista').hidden = true;
    $('#c-estado').hidden = true;
    estimacion = null;
    $('#resultado').hidden = true;
    pintarComida();
  }

  function estadoCaptura(texto) {
    $('#c-estado').hidden = !texto;
    $('#c-estado').textContent = texto || '';
  }

  async function estimar(ev) {
    if (ev) ev.preventDefault();
    if (estimando) return;
    const texto = $('#c-texto').value.trim();
    if (!texto && !fotoComida) { avisar('Escribe qué comiste o añade una foto'); $('#c-texto').focus(); return; }
    if (!enLinea) { await guardarSinEstimar(); return; }
    estimando = true;
    ctlEstimar = new AbortController();
    pintarComida();
    estadoCaptura('Calculando… suele tardar entre 5 y 20 segundos. Si la señal va mal, guárdala y la estimas luego.');
    const inicio = Date.now();
    const r = await pedir('/api/comidas/estimar', { method: 'POST', body: formulario({ texto }, fotoComida),
                                                   cancelar: ctlEstimar.signal }, TOPE_ESTIMAR);
    if (r.cancelada) return;     // «Guardar sin esperar»: ya está guardada como pendiente
    estimando = false;
    ctlEstimar = null;
    if (r.status === 200) {
      estadoCaptura('');
      estimacion = Object.assign({}, r.cuerpo, {
        texto, kcal_base: r.cuerpo.kcal, kcal_min_base: r.cuerpo.kcal_min, kcal_max_base: r.cuerpo.kcal_max,
        items: r.cuerpo.items.map(i => Object.assign({ factor: 1 }, i)),
        titulo: texto ? texto.slice(0, 120) : r.cuerpo.nombre,
        tardo: Math.round((Date.now() - inicio) / 1000),
      });
      pintarResultado();
      guardarBorrador();
      // El resultado sale debajo del formulario: en el teléfono, fuera de la
      // pantalla. Se lleva a la vista para que no parezca que no pasó nada.
      const caja = $('#resultado');
      if (caja.scrollIntoView) caja.scrollIntoView({ behavior: 'smooth', block: 'start' });
    } else if (r.status === 0) {
      enLinea = r.error === 'tardó demasiado';
      estadoCaptura(r.error === 'tardó demasiado' ? 'No contestó a tiempo. Puedes guardarla sin estimar y estimarla luego.'
        : 'Sin conexión. Puedes guardarla y estimarla cuando vuelva la red.');
      pintarRed();
    } else {
      estadoCaptura(motivo(r) + '. Puedes guardarla sin estimar o poner las calorías a mano.');
    }
    pintarComida();
  }

  const guardarSinEstimar = unaVez('sin-estimar', 1500, async () => {
    alDia();
    const texto = $('#c-texto').value.trim();
    const id = uid();
    if (fotoComida) urlsLocales.set(id, URL.createObjectURL(fotoComida));
    await operar('comida.crear', { id, fecha: diaVisto(), hecha: new Date().toISOString(), momento: momentoActual(),
                                   descripcion: texto || 'Foto sin estimar', estado: 'pendiente' }, fotoComida);
    limpiarCaptura();
    avisar('Guardada sin estimar: tócala en la lista cuando quieras estimarla');
    if (!esHoy()) { await sincronizar(); await cargarDia(); }
  });

  /* Con la señal colgada, la estimación puede no volver en dos minutos: no se
     obliga a esperarla. Se deja de esperar y se guarda pendiente; el servidor
     puede terminar de estimar, pero eso ya no se usa. */
  async function guardarSinEsperar() {
    if (!estimando) return;
    estimando = false;
    if (ctlEstimar) ctlEstimar.abort();
    ctlEstimar = null;
    estadoCaptura('');
    await guardarSinEstimar();
  }

  function aMano() {
    const texto = $('#c-texto').value.trim();
    estimacion = { manual: true, titulo: texto, kcal: null, proteina: null, carbohidratos: null, grasa: null, items: [] };
    pintarResultado();
    guardarBorrador();
  }

  function pintarResultado(sinFoco) {
    const caja = $('#resultado');
    if (!estimacion) { caja.hidden = true; return; }
    caja.hidden = false;
    const e = estimacion;
    if (e.manual) {
      caja.innerHTML =
        '<label class="campo">Qué fue<input id="r-titulo" value="' + esc(e.titulo) + '" maxlength="500"></label>' +
        '<div class="rejilla-2">' +
        '<label class="campo">Calorías<input id="r-kcal" inputmode="numeric"></label>' +
        '<label class="campo">Proteína (g)<input id="r-proteina" inputmode="decimal"></label>' +
        '<label class="campo">Carbohidratos (g)<input id="r-carbohidratos" inputmode="decimal"></label>' +
        '<label class="campo">Grasa (g)<input id="r-grasa" inputmode="decimal"></label></div>' +
        '<div class="fila-botones"><button type="button" class="boton" id="r-descartar">Descartar</button>' +
        '<button type="button" class="cta" id="r-guardar">Guardar</button></div>' + COMO_PLATILLO;
      if (!sinFoco) setTimeout(() => $(e.titulo ? '#r-kcal' : '#r-titulo').focus(), 30);
      return;
    }
    const conf = { alta: 'confianza alta', media: 'confianza media', baja: 'confianza baja' }[e.confianza] || '';
    caja.innerHTML =
      '<input id="r-titulo" value="' + esc(e.titulo) + '" maxlength="500" aria-label="Descripción">' +
      '<div class="r-total"><b>' + N.miles(e.kcal) + ' kcal</b>' +
      '<span>' + (e.kcal_max > e.kcal_min ? 'entre ' + N.miles(e.kcal_min) + ' y ' + N.miles(e.kcal_max) + ' · ' : '') +
      '<span class="confianza ' + esc(e.confianza) + '">' + conf + '</span></span></div>' +
      '<div class="r-macros"><span>Proteína ' + N.numero(e.proteina, 0) + ' g</span><span>Carbos ' + N.numero(e.carbohidratos, 0) +
      ' g</span><span>Grasa ' + N.numero(e.grasa, 0) + ' g</span></div>' +
      '<ul class="items">' + e.items.map((it, i) =>
        '<li class="item' + (it.quitado ? ' quitado' : '') + '">' +
        '<span><span class="i-nombre">' + esc(it.nombre) + '</span><br><span class="i-cantidad">' + esc(it.cantidad) + '</span></span>' +
        '<span class="i-kcal">' + N.miles(it.kcal * (it.quitado ? 0 : it.factor)) + ' kcal</span>' +
        '<span class="i-controles">' +
        '<button type="button" data-item="' + i + '" data-factor="-0.5" aria-label="Menos">−</button>' +
        '<span class="factor">×' + N.numero(it.factor) + '</span>' +
        '<button type="button" data-item="' + i + '" data-factor="0.5" aria-label="Más">+</button>' +
        '<button type="button" class="quitar-item" data-quitar-item="' + i + '">' + (it.quitado ? 'Volver' : 'Quitar') + '</button>' +
        '</span></li>').join('') + '</ul>' +
      (e.supuestos ? '<p class="supuestos">' + esc(e.supuestos) + '</p>' : '') +
      '<div class="anadir"><input id="r-anadir" placeholder="Añadir: 1 cucharada de crema" enterkeyhint="send">' +
      '<button type="button" class="boton" id="r-anadir-boton">Añadir</button></div>' +
      '<div class="fila-botones"><button type="button" class="boton" id="r-descartar">Descartar</button>' +
      '<button type="button" class="cta" id="r-guardar">Guardar</button></div>' + COMO_PLATILLO;
  }

  const COMO_PLATILLO = '<button type="button" class="enlace" id="r-como-platillo"><svg class="ico"><use href="#i-mas"/></svg>' +
    'Guardar como platillo</button>';

  function tocarItem(i, delta) {
    const it = estimacion.items[i];
    if (!it) return;
    it.factor = Math.max(0.5, Math.min(10, Math.round((it.factor + delta) * 2) / 2));
    estimacion = Object.assign(N.recalcular(estimacion), { titulo: leerTitulo() });
    pintarResultado();
    guardarBorrador();
  }

  function leerTitulo() {
    const t = $('#r-titulo');
    return t ? t.value : (estimacion ? estimacion.titulo : '');
  }

  async function anadirIngrediente() {
    const texto = $('#r-anadir').value.trim();
    if (!texto) return;
    const boton = $('#r-anadir-boton');
    boton.disabled = true;
    boton.textContent = '…';
    const r = await pedir('/api/comidas/estimar', { method: 'POST', body: formulario({ texto }) }, TOPE_ESTIMAR);
    if (r.status !== 200) {
      boton.disabled = false;
      boton.textContent = 'Añadir';
      avisar(r.status ? motivo(r) : 'Sin conexión');
      return;
    }
    const titulo = leerTitulo();
    const extra = r.cuerpo.items.map(i => Object.assign({ factor: 1 }, i));
    // El margen del añadido se suma al de lo que ya había.
    const antes = { min: estimacion.kcal_min_base, max: estimacion.kcal_max_base, base: estimacion.kcal_base };
    estimacion.items = estimacion.items.concat(extra);
    estimacion.kcal_base = antes.base + r.cuerpo.kcal;
    estimacion.kcal_min_base = antes.min + r.cuerpo.kcal_min;
    estimacion.kcal_max_base = antes.max + r.cuerpo.kcal_max;
    estimacion = Object.assign(N.recalcular(estimacion), { titulo });
    pintarResultado();
    guardarBorrador();
  }

  const guardarEstimacion = unaVez('guardar-comida', 1500, async () => {
    alDia();
    const e = estimacion;
    if (!e) return;
    const titulo = (leerTitulo() || e.nombre || '').trim();
    const id = uid();
    let datos;
    if (e.manual) {
      const v = k => { const n = leerNumero($('#r-' + k).value); return n === null || isNaN(n) ? null : n; };
      const kcal = v('kcal');
      if (!titulo) { avisar('Ponle un nombre: «Comida» a secas no dice nada al verla luego'); return false; }
      if (kcal === null) { avisar('Pon al menos las calorías'); return false; }
      datos = { id, estado: 'manual', kcal, kcal_min: kcal, kcal_max: kcal,
                proteina: v('proteina'), carbohidratos: v('carbohidratos'), grasa: v('grasa'), detalle: [] };
    } else {
      datos = { id, estado: 'estimada', kcal: e.kcal, kcal_min: e.kcal_min, kcal_max: e.kcal_max,
                proteina: e.proteina, carbohidratos: e.carbohidratos, grasa: e.grasa,
                detalle: N.detalleFinal(e), supuestos: e.supuestos || '', foto: e.foto || null };
    }
    Object.assign(datos, { fecha: diaVisto(), hecha: new Date().toISOString(), momento: momentoActual(),
                           descripcion: titulo || 'Comida' });
    // La foto de una estimación ya está en el servidor (se subió al estimar);
    // la de una comida puesta a mano viaja ahora con ella.
    const fotoLocal = e.manual ? fotoComida : null;
    if (fotoLocal) urlsLocales.set(id, URL.createObjectURL(fotoLocal));
    await operar('comida.crear', datos, fotoLocal);
    limpiarCaptura();
    avisar('Guardada · ' + N.miles(datos.kcal) + ' kcal', 'Deshacer', () => operar('comida.borrar', { id }));
    if (!esHoy()) { await sincronizar(); await cargarDia(); }
  });

  function repetirFrecuente(i) {
    return unaVez('frecuente:' + i, 1500, repetirFrecuenteYa)(i);
  }

  async function repetirFrecuenteYa(i) {
    alDia();
    const f = (estado.frecuentes || [])[i];
    if (!f) return;
    const id = uid();
    await operar('comida.crear', {
      id, fecha: diaVisto(), hecha: new Date().toISOString(), momento: momentoActual(), descripcion: f.descripcion,
      estado: 'estimada', kcal: f.kcal, kcal_min: f.kcal_min, kcal_max: f.kcal_max, proteina: f.proteina,
      carbohidratos: f.carbohidratos, grasa: f.grasa, detalle: f.detalle || [], supuestos: f.supuestos || '', foto: f.foto || null,
    });
    vibrar(25);
    avisar('«' + f.descripcion + '» registrada', 'Deshacer', () => operar('comida.borrar', { id }));
  }

  // ── Editar una comida ya guardada ──────────────────────────────────────────

  let comidaEditando = null;
  let momentoEdicion = null;
  let reestimada = null;

  function comidasVistas() {
    return esHoy() ? estado.comidas_hoy : (diaDatos ? diaDatos.comidas : []);
  }

  function abrirComida(id) {
    const c = comidasVistas().find(x => x.id === id);
    if (!c) return;
    comidaEditando = c;
    reestimada = null;
    momentoEdicion = c.momento || momentoActual();
    const f = $('#f-comida');
    f.descripcion.value = c.descripcion || '';
    for (const k of ['kcal', 'proteina', 'carbohidratos', 'grasa']) f[k].value = c[k] === null || c[k] === undefined ? '' : N.numero(c[k], k === 'kcal' ? 0 : 1);
    pintarMomentos($('#e-momentos'), momentoEdicion);
    const url = urlFoto(c.foto, c.id);
    $('#e-foto').hidden = !url;
    if (url) $('#e-foto').src = url;
    const pendiente = c.estado === 'pendiente';
    const plat = c.platillo_id && (estado.platillos || []).find(x => x.id === c.platillo_id);
    $('#e-sub').textContent = pendiente ? 'Sin estimar' : plat ? 'De tu platillo «' + plat.nombre + '»'
      : c.platillo_id ? 'De un platillo' : c.estado === 'manual' ? 'Puesta a mano'
      : (c.kcal_max > c.kcal_min ? 'Estimada: entre ' + N.miles(c.kcal_min) + ' y ' + N.miles(c.kcal_max) + ' kcal' : 'Estimada');
    $('#e-estimar').textContent = pendiente ? 'Estimar ahora' : 'Estimar de nuevo';
    pintarDetalle(c.detalle, c.supuestos);
    pintarComplementosDeComida();
    abrirHoja('hoja-comida');
    if (pendiente && enLinea) reestimar();
  }

  function pintarDetalle(detalle, supuestos) {
    const d = detalle || [];
    // Los complementos van aparte, en su lista con − / +: aquí sólo lo demás.
    $('#e-detalle').innerHTML = d.filter(i => !i.complemento_id).map(i => '<div class="d-fila"><span>' + esc(i.nombre) +
      ' <span class="tenue">' + esc(i.cantidad) + '</span></span><b>' + N.miles(i.kcal) + '</b></div>').join('') +
      (supuestos ? '<p class="supuestos">' + esc(supuestos) + '</p>' : '');
  }

  async function reestimar() {
    let c = comidaEditando;
    if (!c) return;
    const boton = $('#e-estimar');
    boton.disabled = true;
    boton.textContent = 'Estimando…';
    if (c.pendiente) {
      // Aún en la cola: su foto sólo está en el teléfono. Que llegue primero.
      await sincronizar();
      c = comidasVistas().find(x => x.id === c.id) || c;
      comidaEditando = c;
    }
    const f = $('#f-comida');
    const texto = f.descripcion.value.trim();
    const datos = { texto: texto === 'Foto sin estimar' ? '' : texto };
    if (c.foto) datos.foto = c.foto;
    const r = await pedir('/api/comidas/estimar', { method: 'POST', body: formulario(datos) }, TOPE_ESTIMAR);
    boton.disabled = false;
    boton.textContent = 'Estimar de nuevo';
    if (r.status !== 200) { avisar(r.status ? motivo(r) : 'Sin conexión'); return; }
    reestimada = r.cuerpo;
    f.kcal.value = r.cuerpo.kcal;
    f.proteina.value = N.numero(r.cuerpo.proteina);
    f.carbohidratos.value = N.numero(r.cuerpo.carbohidratos);
    f.grasa.value = N.numero(r.cuerpo.grasa);
    if (!texto || texto === 'Foto sin estimar') f.descripcion.value = r.cuerpo.nombre;
    $('#e-sub').textContent = 'Nueva estimación: entre ' + N.miles(r.cuerpo.kcal_min) + ' y ' + N.miles(r.cuerpo.kcal_max) + ' kcal. Revisa y guarda.';
    pintarDetalle(r.cuerpo.items, r.cuerpo.supuestos);
  }

  async function guardarComida(ev) {
    ev.preventDefault();
    const c = comidaEditando;
    if (!c) return;
    const f = $('#f-comida');
    const v = k => { const n = leerNumero(f[k].value); return n === null || isNaN(n) ? null : n; };
    const kcal = v('kcal');
    const datos = { id: c.id, descripcion: f.descripcion.value.trim(), momento: momentoEdicion,
                    kcal, proteina: v('proteina'), carbohidratos: v('carbohidratos'), grasa: v('grasa') };
    if (reestimada && kcal === reestimada.kcal) {
      Object.assign(datos, { estado: 'estimada', kcal_min: reestimada.kcal_min, kcal_max: reestimada.kcal_max,
                             detalle: reestimada.items, supuestos: reestimada.supuestos });
    } else if (kcal !== null && kcal !== c.kcal) {
      // Corregida a mano: el rango se mueve con ella, en la misma proporción.
      const base = c.kcal || kcal;
      datos.kcal_min = c.kcal_min && base ? Math.round(kcal * c.kcal_min / base) : kcal;
      datos.kcal_max = c.kcal_max && base ? Math.round(kcal * c.kcal_max / base) : kcal;
      if (c.estado === 'pendiente') datos.estado = 'manual';
    }
    if (kcal === null && c.estado !== 'pendiente') { avisar('Faltan las calorías'); return; }
    await operar('comida.editar', datos);
    cerrarHoja('hoja-comida');
    avisar('Guardado');
    if (!esHoy()) { await sincronizar(); await cargarDia(); }
  }

  async function borrarComida() {
    const c = comidaEditando;
    if (!c) return;
    if (!await confirmar('¿Borrar «' + (c.descripcion || 'esta comida') + '»?', 'Borrar')) return;
    await operar('comida.borrar', { id: c.id });
    cerrarHoja('hoja-comida');
    avisar('Borrada');
    if (!esHoy()) { await sincronizar(); await cargarDia(); }
  }

  // ── Platillos ──────────────────────────────────────────────────────────────
  //
  // Lo que se come casi igual, pesado una vez. Un toque registra el platillo
  // tal cual; «Ajustar» deja cambiar cantidades, quitar o añadir antes de
  // registrarlo, y eso es de esa comida: el platillo sólo cambia con
  // «Actualizar el platillo» o editándolo. Todo pasa por la cola, como lo
  // demás: crear, editar y registrar funcionan igual sin red.

  const UNIDADES = ['g', 'ml', 'pieza', 'porción', 'taza', 'cucharada', 'cucharadita', 'rebanada', 'vaso'];

  function opcionesUnidad(actual) {
    const lista = actual && UNIDADES.indexOf(actual) < 0 ? [actual].concat(UNIDADES) : UNIDADES;
    return lista.map(u => '<option value="' + esc(u) + '"' + (u === actual ? ' selected' : '') + '>' + esc(u) + '</option>').join('');
  }

  function sinValor(v) { return v === null || v === undefined || v === ''; }

  function valorCampo(v, decimales) {
    return sinValor(v) || (typeof v === 'number' && isNaN(v)) ? '' : N.numero(v, decimales);
  }

  function pintarPlatillos() {
    const lista = estado.platillos || [];
    $('#platillos').innerHTML = lista.map(p => {
      const n = (p.ingredientes || []).length;
      return '<div class="platillo">' +
        '<button type="button" class="p-registrar" data-registrar-platillo="' + esc(p.id) + '">' +
        '<span class="p-texto"><span class="p-nombre">' + esc(p.nombre) + '</span>' +
        '<span class="p-sub">' + N.miles(p.kcal) + ' kcal · P ' + N.numero(p.proteina, 0) + ' g · ' + n +
        (n === 1 ? ' ingrediente' : ' ingredientes') + (p.pendiente ? ' · por enviar' : '') + '</span></span>' +
        '<span class="p-mas" aria-hidden="true"><svg class="ico"><use href="#i-mas"/></svg></span></button>' +
        '<button type="button" class="p-ajustar" data-ajustar-platillo="' + esc(p.id) + '">Ajustar</button></div>';
    }).join('');
    $('#sin-platillos').hidden = lista.length > 0;
    $('#nuevo-platillo').hidden = !lista.length;
  }

  async function guardarComidaDePlatillo(p, items) {
    const id = uid();
    const datos = Object.assign(N.comidaDePlatillo(p, items),
      { id, fecha: diaVisto(), hecha: new Date().toISOString(), momento: momentoActual() });
    await operar('comida.crear', datos);
    vibrar(25);
    avisar('«' + p.nombre + '» registrado · ' + N.miles(datos.kcal) + ' kcal', 'Deshacer', () => operar('comida.borrar', { id }));
    if (!esHoy()) { await sincronizar(); await cargarDia(); }
  }

  function registrarPlatillo(id) {
    return unaVez('platillo:' + id, 1500, registrarPlatilloYa)(id);
  }

  async function registrarPlatilloYa(id) {
    alDia();
    const p = (estado.platillos || []).find(x => x.id === id);
    if (!p) return;
    await guardarComidaDePlatillo(p, (p.ingredientes || []).map(N.conBase));
  }

  // ── Ajustar antes de registrar ─────────────────────────────────────────────

  let ajuste = null;      // { platillo, items }

  function abrirAjuste(id) {
    const p = (estado.platillos || []).find(x => x.id === id);
    if (!p) return;
    ajuste = { platillo: p, items: (p.ingredientes || []).map(N.conBase) };
    cerrarNuevoIngrediente();
    pintarAjuste();
    abrirHoja('hoja-platillo');
  }

  function htmlTotal(t) {
    return '<b>' + N.miles(t.kcal) + ' kcal</b>' +
      (t.kcal_max > t.kcal_min ? '<span class="nota">entre ' + N.miles(t.kcal_min) + ' y ' + N.miles(t.kcal_max) + ' kcal</span>' : '') +
      '<div class="r-macros"><span>Proteína ' + N.numero(t.proteina, 0) + ' g</span><span>Carbos ' +
      N.numero(t.carbohidratos, 0) + ' g</span><span>Grasa ' + N.numero(t.grasa, 0) + ' g</span></div>';
  }

  function pintarAjuste() {
    if (!ajuste) return;
    const t = N.totalPlatillo(ajuste.items);
    $('#pl-nombre').textContent = ajuste.platillo.nombre;
    $('#pl-total').innerHTML = htmlTotal(t);
    $('#pl-items').innerHTML = ajuste.items.map((it, i) =>
      '<li class="item pl-item' + (it.quitado ? ' quitado' : '') + '">' +
      '<span><span class="i-nombre">' + esc(it.nombre) + '</span><br>' +
      '<span class="i-cantidad pl-cantidad">' + esc(N.textoCantidad(it.cantidad, it.unidad)) + '</span></span>' +
      '<span class="i-kcal">' + N.miles(it.quitado ? 0 : it.kcal) + ' kcal</span>' +
      '<span class="i-controles">' +
      '<button type="button" data-pl-menos="' + i + '" aria-label="Menos ' + esc(it.nombre) + '"' + (it.quitado ? ' disabled' : '') + '>−</button>' +
      '<button type="button" data-pl-mas="' + i + '" aria-label="Más ' + esc(it.nombre) + '"' + (it.quitado ? ' disabled' : '') + '>+</button>' +
      '<button type="button" class="quitar-item" data-pl-quitar="' + i + '">' + (it.quitado ? 'Volver' : 'Quitar') + '</button>' +
      '</span></li>').join('');
    const quedan = ajuste.items.some(i => !i.quitado);
    $('#pl-registrar').textContent = 'Registrar · ' + N.miles(t.kcal) + ' kcal';
    $('#pl-registrar').disabled = !quedan;
    $('#pl-actualizar').hidden = !quedan || N.mismosIngredientes(ajuste.platillo.ingredientes || [], ajuste.items);
  }

  function tocarAjuste(ev) {
    if (!ajuste) return;
    const b = ev.target.closest('[data-pl-menos], [data-pl-mas], [data-pl-quitar]');
    if (!b) return;
    const i = Number(b.dataset.plMenos || b.dataset.plMas || b.dataset.plQuitar);
    const it = ajuste.items[i];
    if (!it) return;
    if (b.dataset.plQuitar !== undefined) ajuste.items[i] = Object.assign({}, it, { quitado: !it.quitado });
    else ajuste.items[i] = N.cambiarCantidad(it, b.dataset.plMas !== undefined ? 1 : -1);
    vibrar(8);
    pintarAjuste();
  }

  const registrarAjuste = unaVez('ajuste-platillo', 1500, async () => {
    if (!ajuste || !ajuste.items.some(i => !i.quitado)) return false;
    alDia();
    const { platillo, items } = ajuste;
    cerrarHoja('hoja-platillo');
    ajuste = null;
    await guardarComidaDePlatillo(platillo, items);
  });

  const actualizarPlatillo = unaVez('actualizar-platillo', 1500, async () => {
    if (!ajuste) return false;
    const ingredientes = N.ingredientesParaGuardar(ajuste.items);
    if (!ingredientes.length) { avisar('Deja al menos un ingrediente'); return false; }
    const id = ajuste.platillo.id;
    await operar('platillo.editar', { id, ingredientes });
    const p = (estado.platillos || []).find(x => x.id === id);
    if (p && ajuste) ajuste = { platillo: p, items: p.ingredientes.map(N.conBase) };
    pintarAjuste();
    avisar('Platillo actualizado: así queda para la próxima');
  });

  function cerrarNuevoIngrediente() {
    $('#pl-nuevo').hidden = true;
    $('#pl-anadir').hidden = false;
    for (const id of ['#pl-n-nombre', '#pl-n-kcal', '#pl-n-proteina', '#pl-n-carbohidratos', '#pl-n-grasa']) $(id).value = '';
    $('#pl-n-cantidad').value = '1';
    $('#pl-n-unidad').innerHTML = opcionesUnidad('porción');
  }

  function anadirAlAjuste() {
    if (!ajuste) return;
    const nombre = $('#pl-n-nombre').value.trim();
    const n = id => leerNumero($(id).value);
    const cantidad = n('#pl-n-cantidad');
    const kcal = n('#pl-n-kcal');
    if (!nombre) { avisar('¿Qué es? Ponle un nombre'); $('#pl-n-nombre').focus(); return; }
    if (!(cantidad > 0)) { avisar('La cantidad no es válida'); return; }
    if (kcal === null || isNaN(kcal)) { avisar('Pon sus calorías'); $('#pl-n-kcal').focus(); return; }
    const ing = { nombre, cantidad, unidad: $('#pl-n-unidad').value, kcal, kcal_min: kcal, kcal_max: kcal };
    for (const m of N.MACROS) {
      const v = n('#pl-n-' + m);
      if (isNaN(v)) { avisar('«' + $('#pl-n-' + m).value + '» no es un número'); return; }
      ing[m] = v || 0;
    }
    ajuste.items.push(N.conBase(ing));
    cerrarNuevoIngrediente();
    pintarAjuste();
  }

  // ── Crear y editar un platillo ─────────────────────────────────────────────

  let editor = null;      // { id: el del platillo que se edita, o null si es nuevo; filas }
  let estimandoEditor = false;

  function filaVacia() {
    return N.conBase({ nombre: '', cantidad: 1, unidad: 'porción', kcal: null, proteina: null, carbohidratos: null, grasa: null });
  }

  /* `o`: { id } para editar uno que existe, o { nombre, ingredientes } para
     empezar uno nuevo con algo ya puesto (una estimación, una comida). */
  function abrirEditorPlatillo(o) {
    o = o || {};
    const p = o.id ? (estado.platillos || []).find(x => x.id === o.id) : null;
    if (o.id && !p) return;
    editor = { id: p ? p.id : null, filas: (p ? p.ingredientes : (o.ingredientes || [])).map(N.conBase) };
    if (!editor.filas.length) editor.filas.push(filaVacia());
    $('#ep-titulo').textContent = p ? 'Editar platillo' : 'Nuevo platillo';
    $('#ep-nombre').value = p ? p.nombre : (o.nombre || '');
    $('#ep-texto').value = '';
    $('#ep-borrar').hidden = !p;
    pintarEditor();
    abrirHoja('hoja-editar-platillo');
    // En el acto y no con un retraso: un foco que llega tarde se lleva lo que
    // ya se estaba tecleando en otra casilla.
    if (!p && !o.ingredientes) $('#ep-nombre').focus();
  }

  function margenDe(f) {
    if (sinValor(f.kcal) || isNaN(f.kcal)) return '';
    const min = sinValor(f.kcal_min) ? f.kcal : f.kcal_min;
    const max = sinValor(f.kcal_max) ? f.kcal : f.kcal_max;
    return Math.round(max) > Math.round(min)
      ? 'Estimado: entre ' + N.miles(min) + ' y ' + N.miles(max) + ' kcal. Si lo pesas, pon tus calorías.' : '';
  }

  function filaHtml(f, i) {
    const num = (campo, etq, dec, ph) => '<label class="mini-campo">' + etq + '<input data-campo="' + campo +
      '" inputmode="decimal" value="' + esc(valorCampo(f[campo], dec)) + '"' + (ph ? ' placeholder="' + ph + '"' : '') + '></label>';
    const margen = margenDe(f);
    return '<div class="ep-fila" data-i="' + i + '">' +
      '<div class="ep-cabeza"><input data-campo="nombre" maxlength="80" placeholder="Ingrediente" aria-label="Ingrediente" value="' +
      esc(f.nombre || '') + '"><button type="button" class="icono-boton" data-ep-quitar="' + i +
      '" aria-label="Quitar ingrediente"><svg class="ico"><use href="#i-cerrar"/></svg></button></div>' +
      '<div class="rejilla-3">' + num('cantidad', 'Cantidad', 2) +
      '<label class="mini-campo">Unidad<select data-campo="unidad">' + opcionesUnidad(f.unidad || 'porción') + '</select></label>' +
      num('kcal', 'kcal', 1) + num('proteina', 'Proteína', 1, 'g') + num('carbohidratos', 'Carbos', 1, 'g') +
      num('grasa', 'Grasa', 1, 'g') + '</div>' +
      '<p class="nota ep-margen"' + (margen ? '' : ' hidden') + '>' + esc(margen) + '</p></div>';
  }

  function pintarEditor() {
    if (!editor) return;
    $('#ep-filas').innerHTML = editor.filas.map(filaHtml).join('');
    pintarTotalEditor();
    pintarEstimarEditor();
  }

  function pintarTotalEditor() {
    const t = N.totalPlatillo(editor.filas);
    $('#ep-total').textContent = 'Total: ' + N.miles(t.kcal) + ' kcal' +
      (t.kcal_max > t.kcal_min ? ' (' + N.miles(t.kcal_min) + '–' + N.miles(t.kcal_max) + ')' : '') +
      ' · P ' + N.numero(t.proteina, 0) + ' · C ' + N.numero(t.carbohidratos, 0) + ' · G ' + N.numero(t.grasa, 0) + ' g';
  }

  /* Estimar necesita red; meter los números a mano, no. Se dice en el sitio
     en vez de dejar un botón que falla. */
  function pintarEstimarEditor() {
    const b = $('#ep-estimar');
    b.disabled = estimandoEditor || !enLinea;
    b.textContent = estimandoEditor ? 'Estimando…' : 'Estimar';
    $('#ep-texto').placeholder = enLinea ? 'huevo con chorizo, 2 tortillas…' : 'Sin red: pon los números a mano';
  }

  function editarFila(ev) {
    const el = ev.target;
    const campo = el.dataset.campo;
    if (!campo || !editor) return;
    const caja = el.closest('.ep-fila');
    const i = Number(caja.dataset.i);
    const texto = campo === 'nombre' || campo === 'unidad';
    editor.filas[i] = N.cambiarCampo(editor.filas[i], campo, texto ? el.value : leerNumero(el.value));
    if (campo === 'cantidad') {
      // 2 tortillas → 3: las calorías y los macros de esa fila se escalan a la vista.
      for (const c of ['kcal'].concat(N.MACROS)) caja.querySelector('[data-campo="' + c + '"]').value = valorCampo(editor.filas[i][c], 1);
    }
    const nota = caja.querySelector('.ep-margen');
    nota.textContent = margenDe(editor.filas[i]);
    nota.hidden = !nota.textContent;
    pintarTotalEditor();
  }

  async function estimarEnEditor() {
    const texto = $('#ep-texto').value.trim();
    if (!texto) { avisar('Escribe qué lleva'); $('#ep-texto').focus(); return; }
    if (!enLinea) { avisar('Estimar necesita red; los números a mano funcionan sin ella'); return; }
    estimandoEditor = true;
    pintarEstimarEditor();
    const r = await pedir('/api/comidas/estimar', { method: 'POST', body: formulario({ texto }) }, TOPE_ESTIMAR);
    estimandoEditor = false;
    if (!editor) return;
    pintarEstimarEditor();
    if (r.status !== 200) { avisar(r.status ? motivo(r) : 'Sin conexión: pon los números a mano'); return; }
    const nuevos = N.ingredientesDeEstimacion(Object.assign({}, r.cuerpo,
      { items: r.cuerpo.items.map(i => Object.assign({ factor: 1 }, i)) }));
    editor.filas = editor.filas.filter(f => String(f.nombre || '').trim() || !sinValor(f.kcal)).concat(nuevos.map(N.conBase));
    if (!editor.filas.length) editor.filas.push(filaVacia());
    if (!$('#ep-nombre').value.trim()) $('#ep-nombre').value = (r.cuerpo.nombre || texto).slice(0, 60);
    $('#ep-texto').value = '';
    pintarEditor();
  }

  const guardarPlatillo = unaVez('guardar-platillo', 1500, async () => {
    if (!editor) return false;
    const nombre = $('#ep-nombre').value.trim();
    if (!nombre) { avisar('Ponle un nombre al platillo'); $('#ep-nombre').focus(); return false; }
    const filas = editor.filas.filter(f => String(f.nombre || '').trim() || !sinValor(f.kcal));
    if (!filas.length) { avisar('Añade al menos un ingrediente'); return false; }
    for (const f of filas) {
      const quien = String(f.nombre || '').trim();
      if (!quien) { avisar('A un ingrediente le falta el nombre'); return false; }
      if (!(f.cantidad > 0)) { avisar('La cantidad de «' + quien + '» no es válida'); return false; }
      if (sinValor(f.kcal)) { avisar('Faltan las calorías de «' + quien + '»'); return false; }
      if (['kcal'].concat(N.MACROS).some(c => typeof f[c] === 'number' && isNaN(f[c]))) {
        avisar('Un número de «' + quien + '» no se entiende');
        return false;
      }
    }
    const ingredientes = N.ingredientesParaGuardar(filas);
    if (editor.id) await operar('platillo.editar', { id: editor.id, nombre, ingredientes });
    else await operar('platillo.crear', { id: uid(), nombre, ingredientes, orden: (estado.platillos || []).length });
    cerrarHoja('hoja-editar-platillo');
    editor = null;
    avisar('«' + nombre + '» guardado' + (enLinea ? '' : ' en el teléfono; se envía al volver la red'));
  });

  async function borrarPlatillo() {
    const p = editor && editor.id ? (estado.platillos || []).find(x => x.id === editor.id) : null;
    if (!p) return;
    if (!await confirmar('¿Borrar el platillo «' + p.nombre + '»? Lo que ya registraste con él se queda como está.', 'Borrar')) return;
    await operar('platillo.borrar', { id: p.id });
    cerrarHoja('hoja-editar-platillo');
    editor = null;
    const copia = { id: p.id, nombre: p.nombre, ingredientes: p.ingredientes, orden: p.orden || 0 };
    avisar('Platillo borrado', 'Deshacer', () => operar('platillo.crear', copia));
  }

  /* «Guardar como platillo» desde lo que se acaba de estimar (ya corregido) o
     desde lo puesto a mano: punto de partida, y en el editor se corrige con
     lo pesado. */
  function estimacionComoPlatillo() {
    const e = estimacion;
    if (!e) return;
    const titulo = (leerTitulo() || e.nombre || '').trim();
    let ingredientes;
    if (e.manual) {
      const v = k => { const n = leerNumero($('#r-' + k).value); return n === null || isNaN(n) ? null : n; };
      const kcal = v('kcal');
      if (kcal === null) { avisar('Pon al menos las calorías'); return; }
      ingredientes = [{ nombre: titulo || 'Comida', cantidad: 1, unidad: 'porción', kcal, kcal_min: kcal, kcal_max: kcal,
                        proteina: v('proteina') || 0, carbohidratos: v('carbohidratos') || 0, grasa: v('grasa') || 0 }];
    } else {
      ingredientes = N.ingredientesDeEstimacion(e);
    }
    abrirEditorPlatillo({ nombre: titulo.slice(0, 60), ingredientes });
  }

  function comidaComoPlatillo() {
    const c = comidaEditando;
    if (!c) return;
    if (c.estado === 'pendiente' || c.kcal === null || c.kcal === undefined) {
      avisar('Primero estímala o pon sus calorías');
      return;
    }
    cerrarHoja('hoja-comida');
    setTimeout(() => abrirEditorPlatillo({ nombre: (c.descripcion || '').slice(0, 60), ingredientes: N.ingredientesDeComida(c) }), 150);
  }

  // ── Complementos ───────────────────────────────────────────────────────────
  //
  // Lo que se añade a veces a una comida y no siempre igual: tortillas, un
  // refresco, pan. Tocar uno pregunta cuántos y con qué comida; se suma a esa
  // comida como un renglón más de su detalle, con la hora en que se añadió, o
  // se registra aparte como una comida propia. Editar o borrar un complemento
  // no toca lo ya comido. Todo pasa por la cola, como lo demás.

  // Una comida de hace menos de esto es «la de ahora»: lo que se añade va con
  // ella sin elegir. Más vieja, lo propuesto es registrarlo aparte.
  const RECIENTE_MIN = 120;

  function horaDe(iso) {
    const d = new Date(iso);
    return isNaN(d) ? '' : d.getHours() + ':' + String(d.getMinutes()).padStart(2, '0');
  }

  function botonComplemento(c, atributo) {
    return '<button type="button" class="complemento" ' + atributo + '="' + esc(c.id) + '">' +
      '<span class="co-nombre">' + esc(c.nombre) + '</span>' +
      '<span class="co-sub">' + esc(N.textoCantidad(c.cantidad, c.unidad)) + ' · ' + N.miles(c.kcal) + ' kcal' +
      (c.pendiente ? ' · por enviar' : '') + '</span></button>';
  }

  /* La línea de la lista de comidas: lo que lleva añadido, cada cosa una vez. */
  function lineaComplementos(c) {
    const grupos = N.complementosDeComida(c);
    return grupos.length ? '<span class="c-extras">+ ' + esc(grupos.map(g => g.nombre + ' · ' + g.cantidad).join(', ')) + '</span>' : '';
  }

  function pintarComplementos() {
    const lista = estado.complementos || [];
    $('#complementos').innerHTML = lista.map(c => botonComplemento(c, 'data-complemento')).join('');
    $('#sin-complementos').hidden = lista.length > 0;
    $('#nuevo-complemento').hidden = !lista.length;
  }

  /* Las comidas a las que se le puede sumar algo: las que ya tienen sus
     calorías (a una sin estimar se las pondría el modelo encima), de la más
     reciente a la más vieja. */
  function destinosPosibles() {
    return comidasVistas().filter(c => c.estado !== 'pendiente' && c.kcal !== null && c.kcal !== undefined)
      .sort((a, b) => String(b.hecha).localeCompare(String(a.hecha)));
  }

  // { complemento, item: escalado desde lo guardado, destino: id de comida o '' (aparte), vez }
  let uso = null;

  function abrirUso(id, comidaId) {
    const c = (estado.complementos || []).find(x => x.id === id);
    if (!c) return;
    let destino = '';
    const destinos = destinosPosibles();
    if (comidaId) destino = comidaId;
    else if (esHoy() && destinos.length && Date.now() - new Date(destinos[0].hecha) < RECIENTE_MIN * 60000) destino = destinos[0].id;
    uso = { complemento: c, item: null, destino, vez: uid() };
    contadorDeUso();
    pintarUso();
    abrirHoja('hoja-complemento');
  }

  /* Lo que lleva ya la comida elegida, o nada. */
  function yaEnDestino() {
    if (!uso || !uso.destino) return null;
    const comida = destinosPosibles().find(d => d.id === uso.destino);
    return (comida && N.complementosDeComida(comida).find(g => g.complemento_id === uso.complemento.id)) || null;
  }

  /* El contador arranca en lo que ya lleva esa comida: tocar otra vez la
     tortilla es cambiar cuántas lleva, nunca un segundo renglón. Si no la
     lleva, en lo que se guardó (1 pieza). */
  function contadorDeUso() {
    const base = N.conBaseComplemento(uso.complemento);
    const ya = yaEnDestino();
    uso.item = ya ? N.escalar(base, ya.num) : base;
  }

  function opcionDestino(id, nombre, sub, activa) {
    return '<button type="button" class="co-destino' + (activa ? ' activa' : '') + '" role="radio" aria-checked="' + activa +
      '" data-destino="' + esc(id) + '"><span class="co-nombre">' + esc(nombre) + '</span>' +
      (sub ? '<span class="co-sub">' + esc(sub) + '</span>' : '') + '</button>';
  }

  function pintarUso() {
    if (!uso) return;
    const { complemento: c, item } = uso;
    $('#co-nombre').textContent = c.nombre;
    $('#co-base').textContent = N.textoCantidad(c.cantidad, c.unidad) + ' = ' + N.miles(c.kcal) + ' kcal';
    $('#co-cuantos').textContent = N.textoCantidad(item.cantidad, item.unidad);
    $('#co-total').innerHTML = htmlTotal(N.totalPlatillo([item]));
    const destinos = destinosPosibles();
    if (uso.destino && !destinos.some(d => d.id === uso.destino)) uso.destino = '';
    $('#co-destinos').innerHTML = destinos.map(d =>
      opcionDestino(d.id, d.descripcion || 'Sin descripción', horaDe(d.hecha) + ' · ' + N.miles(d.kcal) + ' kcal', d.id === uso.destino)).join('') +
      opcionDestino('', esHoy() ? 'Aparte, a esta hora' : 'Aparte, en este día', '', !uso.destino);
    const ya = yaEnDestino();
    $('#co-ya').hidden = !ya;
    if (ya) $('#co-ya').textContent = 'Ya está en esta comida con ' + ya.cantidad + ': cambia cuántas lleva.';
    const igual = ya && Math.abs(ya.num - item.cantidad) < 1e-9;
    $('#co-anadir').disabled = !!igual;
    $('#co-anadir').textContent = igual ? 'Lleva ' + ya.cantidad
      : ya ? 'Dejar en ' + N.textoCantidad(item.cantidad, item.unidad) + ' · ' + N.miles(item.kcal) + ' kcal'
      : (uso.destino ? 'Añadir a la comida · ' : 'Registrar aparte · ') + N.miles(item.kcal) + ' kcal';
  }

  function cambiarUso(signo) {
    if (!uso) return;
    uso.item = N.cambiarCantidad(uso.item, signo);
    vibrar(8);
    pintarUso();
  }

  /* El doble toque se ataja por cada vez que se abre la hoja: abrirla otra
     vez enseguida para sumar más tiene que responder. */
  function anadirComplemento() {
    if (!uso) return undefined;
    return unaVez('anadir-complemento:' + uso.vez, 1500, anadirComplementoYa)();
  }

  async function anadirComplementoYa() {
    if (!uso) return false;
    alDia();
    const { complemento: c, item, destino } = uso;
    const hecha = new Date().toISOString();
    const renglon = N.itemDeComplemento(c, item.cantidad, hecha);
    if (destino) {
      const comida = comidasVistas().find(x => x.id === destino);
      if (!comida) { avisar('Esa comida ya no está'); pintarUso(); return false; }
      const ya = N.complementosDeComida(comida).find(g => g.complemento_id === c.id);
      // Lo del contador es lo que va a llevar, no lo que se suma.
      const total = item.cantidad;
      if (ya && Math.abs(ya.num - total) < 1e-9) return false;
      // Lo de antes, entero, para «Deshacer»: la suma y el detalle vuelven a como estaban.
      const antes = { id: comida.id, detalle: comida.detalle || [], kcal: comida.kcal,
                      kcal_min: comida.kcal_min, kcal_max: comida.kcal_max };
      for (const m of N.MACROS) antes[m] = comida[m];
      cerrarHoja('hoja-complemento');
      uso = null;
      await operar('comida.editar', N.ponerComplemento(comida, c, total, hecha));
      vibrar(25);
      avisar(ya ? '«' + (comida.descripcion || 'La comida') + '» lleva ahora ' + N.textoCantidad(total, renglon.unidad) + ' de ' + c.nombre
                : c.nombre + ' (' + renglon.cantidad + ') añadido a «' + (comida.descripcion || 'la comida') + '»', 'Deshacer',
             () => operar('comida.editar', antes));
    } else {
      const id = uid();
      const datos = Object.assign(N.comidaDeComplemento(c, renglon),
        { id, fecha: diaVisto(), hecha, momento: momentoActual() });
      cerrarHoja('hoja-complemento');
      uso = null;
      await operar('comida.crear', datos);
      vibrar(25);
      avisar('«' + datos.descripcion + '» registrado · ' + N.miles(datos.kcal) + ' kcal', 'Deshacer',
             () => operar('comida.borrar', { id }));
    }
    if (!esHoy()) { await sincronizar(); await cargarDia(); }
    return true;
  }

  // ── Los complementos de una comida, dentro de ella ─────────────────────────
  //
  // En la hoja de la comida, cada complemento que lleva sale una vez con lo
  // que suma, y se cambia ahí mismo: − / + o Quitar se guardan en el acto
  // (sin «Guardar cambios») y la suma de arriba se mueve con ellos.

  function pintarComplementosDeComida() {
    const c = comidaEditando;
    if (!c) return;
    const conCalorias = c.estado !== 'pendiente' && c.kcal !== null && c.kcal !== undefined;
    const grupos = N.complementosDeComida(c);
    const catalogo = estado.complementos || [];
    $('#e-complementos').hidden = !conCalorias || (!grupos.length && !catalogo.length);
    $('#e-con').hidden = !grupos.length;
    $('#e-mis-complementos').innerHTML = grupos.map(g =>
      '<li class="item">' +
      '<span><span class="i-nombre">' + esc(g.nombre) + '</span><br>' +
      '<span class="i-cantidad">' + esc(g.cantidad) + (g.hecha ? ' · desde las ' + esc(horaDe(g.hecha)) : '') + '</span></span>' +
      '<span class="i-kcal">' + N.miles(g.kcal) + ' kcal</span>' +
      '<span class="i-controles">' +
      '<button type="button" data-ec-menos="' + esc(g.complemento_id) + '" aria-label="Menos ' + esc(g.nombre) + '">−</button>' +
      '<button type="button" data-ec-mas="' + esc(g.complemento_id) + '" aria-label="Más ' + esc(g.nombre) + '">+</button>' +
      '<button type="button" class="quitar-item" data-ec-quitar="' + esc(g.complemento_id) + '">Quitar</button>' +
      '</span></li>').join('');
    $('#e-anadir-nota').textContent = grupos.length ? 'Añadirle otro' : 'Añadirle un complemento';
    $('#e-anadir-nota').hidden = !catalogo.length;
    $('#e-complementos-lista').innerHTML = catalogo.map(x => botonComplemento(x, 'data-complemento-comida')).join('');
  }

  /* Lo que suma cada − / +: lo del complemento guardado (1 tortilla), o, si
     ya no existe, una unidad de lo que se comió. */
  function pasoDeComplemento(g) {
    const guardado = (estado.complementos || []).find(x => x.id === g.complemento_id);
    return N.pasoCantidad(g.unidad, guardado ? guardado.cantidad : 1);
  }

  /* Los toques van en fila y no se descartan: dos «−» seguidos son dos, y
     cada uno parte de lo que dejó el anterior (leer la comida antes de que el
     anterior la guarde contaría uno solo). */
  let filaDeToques = Promise.resolve();

  function cambiarComplementoDeComida(ev) {
    const b = ev.target.closest('[data-ec-menos], [data-ec-mas], [data-ec-quitar]');
    if (!b) return;
    const id = b.dataset.ecMenos || b.dataset.ecMas || b.dataset.ecQuitar;
    const que = b.dataset.ecQuitar !== undefined ? 0 : b.dataset.ecMas !== undefined ? 1 : -1;
    filaDeToques = filaDeToques.then(() => aplicarToque(id, que)).catch(e => avisar('No se pudo: ' + e.message));
  }

  async function aplicarToque(id, que) {
    const c = comidaEditando;
    if (!c) return;
    const g = N.complementosDeComida(c).find(x => x.complemento_id === id);
    if (!g) return;
    let cantidad = 0;
    if (que) {
      cantidad = N.r1(g.num + que * pasoDeComplemento(g));
      // Menos no llega a cero: para no comerlo está «Quitar».
      if (cantidad <= 0) return;
    }
    const antes = { id: c.id, detalle: c.detalle || [], kcal: c.kcal, kcal_min: c.kcal_min, kcal_max: c.kcal_max };
    for (const m of N.MACROS) antes[m] = c[m];
    const datos = N.ponerComplemento(c, { id, nombre: g.nombre, unidad: g.unidad, cantidad: 1, kcal: 0 }, cantidad,
                                      new Date().toISOString());
    // Lo que se ve en el formulario se mueve lo mismo que la comida: si había
    // algo tecleado sin guardar, se respeta y se le suma la diferencia.
    const f = $('#f-comida');
    for (const k of ['kcal'].concat(N.MACROS)) {
      const visto = leerNumero(f[k].value);
      if (visto !== null && !isNaN(visto)) f[k].value = N.numero(Math.max(0, visto + (datos[k] - (c[k] || 0))), k === 'kcal' ? 0 : 1);
    }
    await operar('comida.editar', datos);
    vibrar(8);
    if (!esHoy()) { await sincronizar(); await cargarDia(); }
    comidaEditando = comidasVistas().find(x => x.id === c.id) || Object.assign({}, c, datos);
    pintarComplementosDeComida();
    if (cantidad === 0) avisar(g.nombre + ' quitado', 'Deshacer', () => operar('comida.editar', antes).then(() => {
      if (comidaEditando && comidaEditando.id === c.id) {
        comidaEditando = comidasVistas().find(x => x.id === c.id) || comidaEditando;
        pintarComplementosDeComida();
      }
    }));
  }

  // ── Crear y editar un complemento ──────────────────────────────────────────

  let editandoComplemento = null;   // el id del que se edita, o null si es nuevo

  function abrirEditorComplemento(id) {
    const c = id ? (estado.complementos || []).find(x => x.id === id) : null;
    editandoComplemento = c ? c.id : null;
    $('#ec-titulo').textContent = c ? 'Editar complemento' : 'Nuevo complemento';
    $('#ec-nombre').value = c ? c.nombre : '';
    $('#ec-cantidad').value = c ? N.numero(c.cantidad, 2) : '1';
    $('#ec-unidad').innerHTML = opcionesUnidad(c ? c.unidad : 'pieza');
    for (const k of ['kcal'].concat(N.MACROS)) $('#ec-' + k).value = c ? valorCampo(c[k], k === 'kcal' ? 0 : 1) : '';
    $('#ec-borrar').hidden = !c;
    abrirHoja('hoja-editar-complemento');
    if (!c) $('#ec-nombre').focus();
  }

  /* Lo escrito en el editor, o null si falta algo (y ya se dijo qué). */
  function leerEditorComplemento() {
    const nombre = $('#ec-nombre').value.trim();
    const n = id => leerNumero($(id).value);
    const cantidad = n('#ec-cantidad');
    const kcal = n('#ec-kcal');
    if (!nombre) { avisar('¿Qué es? Ponle un nombre'); $('#ec-nombre').focus(); return null; }
    if (!(cantidad > 0)) { avisar('La cantidad no es válida'); $('#ec-cantidad').focus(); return null; }
    if (kcal === null || isNaN(kcal)) { avisar('Pon sus calorías, o «estimarlas»'); $('#ec-kcal').focus(); return null; }
    const datos = { nombre, cantidad, unidad: $('#ec-unidad').value, kcal };
    for (const m of N.MACROS) {
      const v = n('#ec-' + m);
      if (isNaN(v)) { avisar('«' + $('#ec-' + m).value + '» no es un número'); return null; }
      datos[m] = v || 0;
    }
    return datos;
  }

  const guardarComplemento = unaVez('guardar-complemento', 1500, async () => {
    const datos = leerEditorComplemento();
    if (!datos) return false;
    const nuevo = !editandoComplemento;
    datos.id = editandoComplemento || uid();
    await operar(nuevo ? 'complemento.crear' : 'complemento.editar', datos);
    cerrarHoja('hoja-editar-complemento');
    editandoComplemento = null;
    avisar(nuevo ? 'Complemento guardado: tócalo para añadirlo' : 'Complemento guardado');
  });

  async function borrarComplemento() {
    const c = (estado.complementos || []).find(x => x.id === editandoComplemento);
    if (!c) return;
    if (!await confirmar('¿Borrar «' + c.nombre + '»? Lo que ya comiste con él no cambia.', 'Borrar')) return;
    const copia = { id: c.id, nombre: c.nombre, cantidad: c.cantidad, unidad: c.unidad, kcal: c.kcal };
    for (const m of N.MACROS) copia[m] = c[m];
    await operar('complemento.borrar', { id: c.id });
    cerrarHoja('hoja-editar-complemento');
    editandoComplemento = null;
    avisar('Complemento borrado', 'Deshacer', () => operar('complemento.crear', copia));
  }

  /* Un punto de partida para quien no sabe las calorías: el mismo estimador
     que la comida, con «1 pieza de tortilla de maíz». Se corrige antes de guardar. */
  async function estimarComplemento() {
    const nombre = $('#ec-nombre').value.trim();
    if (!nombre) { avisar('Primero ponle un nombre'); $('#ec-nombre').focus(); return; }
    if (!enLinea) { avisar('Sin conexión: pon las calorías a mano'); return; }
    const cantidad = leerNumero($('#ec-cantidad').value);
    const texto = N.textoCantidad(cantidad > 0 ? cantidad : 1, $('#ec-unidad').value) + ' de ' + nombre;
    const boton = $('#ec-estimar');
    boton.disabled = true;
    boton.textContent = 'Estimando…';
    const r = await pedir('/api/comidas/estimar', { method: 'POST', body: formulario({ texto }) }, TOPE_ESTIMAR);
    boton.disabled = false;
    boton.textContent = 'No sé las calorías: estimarlas';
    if (r.status !== 200) { avisar(r.status ? motivo(r) : 'Sin conexión'); return; }
    $('#ec-kcal').value = valorCampo(r.cuerpo.kcal, 0);
    for (const m of N.MACROS) $('#ec-' + m).value = valorCampo(r.cuerpo[m], 1);
    avisar('Estimado: corrígelo si lo sabes mejor');
  }

  // ── Progreso ───────────────────────────────────────────────────────────────

  let progresoId = null;
  let metrica = 'peso_max';
  let historial = null;

  function pintarProgreso() {
    const s = estado.semana;
    $('#semana').innerHTML = s
      ? '<div class="cifra"><b>' + s.sesiones + '</b><span>días de gym<br>(7 días)</span></div>' +
        '<div class="cifra"><b>' + s.series + '</b><span>series<br>' +
        (s.cardio_min ? '+ ' + s.cardio_min + ' min cardio' : '(7 días)') + '</span></div>' +
        '<div class="cifra"><b>' + (s.kcal_media === null ? '–' : N.miles(s.kcal_media)) + '</b><span>kcal de media<br>(' +
        s.dias_con_comida + (s.dias_con_comida === 1 ? ' día)' : ' días)') + '</span></div>'
      : '<p class="nota">Sin conexión: el resumen de la semana se calcula en el servidor.</p>';
    const con = estado.maquinas.filter(m => m.marca || trabajoDe(m.id).length).map(m => {
      // Lo de hoy cuenta ya: la marca de hace un rato tiene que verse aquí.
      const hoy = trabajoDe(m.id);
      const mk = m.marca || {};
      let peso = m.marca ? mk.peso_max : -1;
      let reps = 0;
      let minutos = mk.minutos_max || 0;
      let km = mk.distancia_max || 0;
      for (const s of hoy) {
        if (s.peso > peso || (s.peso === peso && s.reps > reps)) { peso = s.peso; reps = s.reps; }
        minutos = Math.max(minutos, s.minutos || 0);
        km = Math.max(km, s.distancia || 0);
      }
      const sesiones = (m.marca ? mk.sesiones : 0) + (hoy.length ? 1 : 0);
      return { m, peso, reps, minutos, km, sesiones };
    }).sort((a, b) => b.sesiones - a.sesiones);
    $('#progreso-lista').innerHTML = con.length ? con.map(({ m, peso, reps, minutos, km, sesiones }) => {
      const mejor = m.unidad === 'cardio'
        ? 'Hasta ' + [minutos ? N.numero(minutos, 0) + ' min' : '', km ? N.numero(km, 2) + ' km' : ''].filter(Boolean).join(' · ')
        : 'Mejor ' + N.textoPeso(peso, m.unidad) + (reps ? ' × ' + reps : '');
      const sub = mejor + ' · ' + sesiones + (sesiones === 1 ? ' sesión' : ' sesiones');
      return '<li><button type="button" class="maquina" data-progreso="' + esc(m.id) + '">' + miniatura(m) +
        '<span class="m-texto"><span class="m-nombre">' + esc(m.nombre) + '</span><span class="m-ultima">' + esc(sub) + '</span></span>' +
        '<svg class="ico"><use href="#i-flecha-der"/></svg></button></li>';
    }).join('') : '<li class="vacio-corto">Las máquinas aparecen aquí cuando registras su primera serie.</li>';
  }

  async function abrirProgreso(id) {
    const m = estado.maquinas.find(x => x.id === id);
    if (!m) return;
    progresoId = id;
    historial = null;
    $('#p-nombre').textContent = m.nombre;
    $('#p-sub').textContent = 'Cargando…';
    $('#p-grafica').innerHTML = '';
    $('#p-marcas').innerHTML = '';
    $('#p-historial').innerHTML = '';
    abrirHoja('hoja-progreso');
    const r = await pedir('/api/maquinas/' + id + '/historial');
    if (r.status === 200) {
      historial = r.cuerpo;
      try { await A.escribir('historial:' + id, historial); } catch (e) { /* nada */ }
    } else {
      try { historial = await A.leer('historial:' + id); } catch (e) { historial = null; }
    }
    if (progresoId !== id) return;
    pintarHistorial(m, r.status === 200);
  }

  function pintarHistorial(m, fresco) {
    if (!historial) {
      $('#p-sub').textContent = 'Sin conexión, y aún no lo había guardado en el teléfono.';
      return;
    }
    const h = historial;
    $('#p-sub').textContent = h.sesiones.length + (h.sesiones.length === 1 ? ' sesión' : ' sesiones') +
      (fresco ? '' : ' · sin conexión, datos guardados');
    const cardio = m.unidad === 'cardio';
    const metricas = cardio ? [['minutos', 'Minutos'], ['distancia', 'Distancia']]
      : [['peso_max', 'Peso máx'], ['rm', '1RM est.'], ['volumen', 'Volumen']];
    if (!metricas.some(x => x[0] === metrica)) metrica = metricas[0][0];
    $('#p-metricas').innerHTML = metricas.map(([v, t]) =>
      '<button type="button" class="chip' + (v === metrica ? ' activa' : '') + '" data-metrica="' + v + '">' + t + '</button>').join('');
    $('#p-grafica').innerHTML = svgGrafica(h.puntos, metrica, m.unidad);
    const mk = h.marcas || {};
    const celda = (valor, etq) => '<div class="marca-celda"><b>' + valor + '</b><span>' + etq + '</span></div>';
    if (cardio) {
      $('#p-marcas').innerHTML = mk.minutos ? [
        celda(N.numero(mk.minutos.valor, 0) + ' min', 'La sesión más larga · ' + esc(N.textoFecha(mk.minutos.fecha, estado.hoy))),
        celda(mk.distancia.valor ? N.numero(mk.distancia.valor, 2) + ' km' : '–',
              mk.distancia.valor ? 'Más distancia · ' + esc(N.textoFecha(mk.distancia.fecha, estado.hoy)) : 'Sin distancia apuntada'),
      ].join('') : '';
    } else $('#p-marcas').innerHTML = mk.peso_max ? [
      celda(esc(N.textoPeso(mk.peso_max.peso, m.unidad)), 'Más peso · ' + mk.peso_max.reps + ' reps · ' + esc(N.textoFecha(mk.peso_max.fecha, estado.hoy))),
      celda(N.numero(mk.rm.valor, 0), '1RM estimado · ' + esc(N.textoSerie(mk.rm, m.unidad))),
      celda(mk.reps_max.reps + ' reps', 'Más repeticiones · ' + esc(N.textoPeso(mk.reps_max.peso, m.unidad))),
      celda(N.miles(mk.volumen.valor), 'Más volumen en un día · ' + esc(N.textoFecha(mk.volumen.fecha, estado.hoy))),
    ].join('') : '';
    $('#p-historial').innerHTML = h.sesiones.map(s =>
      '<li><span class="h-fecha">' + esc(N.textoFecha(s.fecha, estado.hoy)) + '</span><span class="h-series">' +
      s.series.map(x => esc(N.textoSerie(x, m.unidad))).join(' · ') + '</span></li>').join('');
  }

  /* La gráfica, dibujada a mano en SVG: una línea por sesión, sin librerías. */
  function svgGrafica(puntos, clave, unidad) {
    if (!puntos || !puntos.length) return '<div class="vacia">Todavía no hay series en esta máquina.</div>';
    const W = 340, H = 190;
    const margen = { izq: 38, der: 16, arr: 24, aba: 26 };
    const e = N.escala(puntos, clave, W, H, margen);
    const formato = v => (clave === 'volumen' ? N.miles(v) : N.numero(v, 1));
    const sufijo = { peso_max: unidad === 'placa' ? '' : ' ' + (unidad === 'lb' ? 'lb' : 'kg'), minutos: ' min', distancia: ' km' }[clave] || '';
    let svg = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Progreso">';
    const alto = H - margen.arr - margen.aba;
    for (const v of e.marcas) {
      const y = Math.round((margen.arr + alto - ((v - e.min) / (e.max - e.min)) * alto) * 10) / 10;
      svg += '<line class="eje" x1="' + margen.izq + '" x2="' + (W - margen.der) + '" y1="' + y + '" y2="' + y + '"/>';
      svg += '<text x="' + (margen.izq - 6) + '" y="' + (y + 4) + '" text-anchor="end">' + formato(v) + '</text>';
    }
    const p = e.puntos;
    if (p.length > 1) {
      const d = p.map((q, i) => (i ? 'L' : 'M') + q.x + ' ' + q.y).join(' ');
      const base = H - margen.aba;
      svg += '<path class="area" d="' + d + ' L' + p[p.length - 1].x + ' ' + base + ' L' + p[0].x + ' ' + base + ' Z"/>';
      svg += '<path class="linea" d="' + d + '"/>';
    }
    p.forEach((q, i) => {
      svg += '<circle class="pt' + (i === p.length - 1 ? ' ultimo' : '') + '" cx="' + q.x + '" cy="' + q.y + '" r="' + (i === p.length - 1 ? 4.5 : 3.5) + '"/>';
    });
    const u = p[p.length - 1];
    const ancla = u.x > W - 60 ? 'end' : 'middle';
    svg += '<text class="valor" x="' + u.x + '" y="' + (u.y - 10) + '" text-anchor="' + ancla + '">' + formato(u.valor) +
      sufijo + '</text>';
    svg += '<text x="' + p[0].x + '" y="' + (H - 6) + '" text-anchor="' + (p.length > 1 ? 'start' : 'middle') + '">' + esc(N.textoFecha(p[0].fecha)) + '</text>';
    if (p.length > 1) svg += '<text x="' + u.x + '" y="' + (H - 6) + '" text-anchor="end">' + esc(N.textoFecha(u.fecha)) + '</text>';
    svg += '</svg>';
    if (p.length === 1) svg += '<p class="nota centrada">Con la segunda sesión ya se ve la línea.</p>';
    return svg;
  }

  // ── Ajustes ────────────────────────────────────────────────────────────────

  /* Los colores (tema.js decide al abrir; esto, al elegir y al llegar el
     estado). «Los del hub» siguen el juego que eligió el hub, que el servidor
     lee de su carpeta y viaja en /api/estado. */
  function leerLocal(clave, defecto) {
    try { return localStorage.getItem(clave) || defecto; } catch (e) { return defecto; }
  }

  function aplicarColores() {
    const eleccion = leerLocal('colores', 'hub');
    const juego = eleccion === 'hub' ? leerLocal('colores-hub', 'pizarra') : eleccion;
    const raiz = document.documentElement;
    if (raiz.getAttribute('data-colores') !== juego) raiz.setAttribute('data-colores', juego);
    const fondo = getComputedStyle(raiz).getPropertyValue('--lienzo').trim();
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta && fondo) meta.setAttribute('content', fondo);
  }

  function recordarColoresDelHub(c) {
    if (!c || !c.hub) return;
    try { localStorage.setItem('colores-hub', c.hub); } catch (e) { /* nada */ }
    aplicarColores();
  }

  function pintarColores() {
    const c = (servidor && servidor.colores) || { hub: leerLocal('colores-hub', 'pizarra'), juegos: [] };
    const eleccion = leerLocal('colores', 'hub');
    const nombreHub = (c.juegos.find(j => j.clave === c.hub) || { nombre: c.hub }).nombre;
    const opciones = [{ clave: 'hub', nombre: 'Los del hub (' + nombreHub + ')' },
                      ...c.juegos.map(j => ({ clave: j.clave, nombre: j.nombre })),
                      { clave: 'claro', nombre: 'Claro' }];
    $('#temas').innerHTML = opciones.map(o =>
      '<button type="button" class="chip' + (o.clave === eleccion ? ' activa' : '') + '" data-colores-elegir="' +
      esc(o.clave) + '" aria-pressed="' + (o.clave === eleccion) + '">' + esc(o.nombre) + '</button>').join('');
  }

  function pintarAjustes() {
    const aj = estado.ajustes || {};
    const f = $('#objetivos');
    if (document.activeElement && f.contains(document.activeElement)) {
      // No se pisa lo que se está escribiendo.
    } else {
      for (const k of ['objetivo_kcal', 'objetivo_proteina', 'objetivo_carbohidratos', 'objetivo_grasa']) {
        f[k].value = aj[k] === null || aj[k] === undefined ? '' : aj[k];
      }
    }
    $('#descansos').innerHTML = DESCANSOS.map(s =>
      '<button type="button" class="chip' + (s === aj.descanso ? ' activa' : '') + '" data-descanso-defecto="' + s + '">' +
      N.reloj(s) + '</button>').join('');
    pintarColores();
    pintarAjustesPlan();
    const pendientes = cola.filter(c => !c.apartada).length;
    $('#sync-estado').textContent = pendientes
      ? pendientes + (pendientes === 1 ? ' cambio espera' : ' cambios esperan') + ' a tener red. Se envían solos.'
      : 'Todo lo registrado está guardado en el servidor. Sin cobertura puedes seguir registrando: se envía solo al volver.';
    $('#apartadas').innerHTML = cola.filter(c => c.apartada).map(c =>
      '<li><span>' + esc(c.op.tipo) + '<br><span class="error">' + esc(c.error) + '</span></span>' +
      '<button type="button" class="boton" data-descartar="' + c.clave + '">Descartar</button></li>').join('');
    $('#datos-estado').textContent = servidor && servidor.ultima_copia
      ? 'Copia de seguridad automática cada día. La última: ' + servidor.ultima_copia + '.'
      : 'Copia de seguridad automática cada día.';
    $('#version').textContent = servidor ? 'Versión ' + servidor.version + (servidor.estimador ? '' : ' · ¡no encuentro claude para estimar!') : '';
  }

  async function guardarObjetivos(ev) {
    ev.preventDefault();
    const f = $('#objetivos');
    const datos = {};
    for (const k of ['objetivo_kcal', 'objetivo_proteina', 'objetivo_carbohidratos', 'objetivo_grasa']) {
      const n = leerNumero(f[k].value);
      if (isNaN(n)) { avisar('«' + f[k].value + '» no es un número'); return; }
      datos[k] = n === null ? null : Math.round(n);
    }
    document.activeElement && document.activeElement.blur();
    await operar('ajustes.guardar', datos);
    avisar('Objetivo guardado');
  }

  async function verArchivadas() {
    const lista = $('#archivadas');
    if (!lista.hidden) { lista.hidden = true; return; }
    const r = await pedir('/api/maquinas');
    if (r.status !== 200) { avisar('Sin conexión'); return; }
    const arch = r.cuerpo.filter(m => m.archivada);
    lista.hidden = false;
    lista.innerHTML = arch.length ? arch.map(m => '<li><span>' + esc(m.nombre) + '</span><button type="button" class="boton" data-recuperar="' +
      esc(m.id) + '">Recuperar</button></li>').join('') : '<li>No hay ninguna archivada.</li>';
  }

  // ── Eventos ────────────────────────────────────────────────────────────────

  function enlazar() {
    for (const b of $$('.pestana')) b.addEventListener('click', () => cambiarVista(b.dataset.vista));
    $('#red').addEventListener('click', () => { avisar(enLinea ? 'Comprobando…' : 'Reintentando…', null, null, 1500); sincronizar(); });

    // Gym
    $('#buscar').addEventListener('input', ev => { busqueda = ev.target.value; pintarGym(); });
    $('#grupos').addEventListener('click', ev => {
      const b = ev.target.closest('[data-grupo]');
      if (b) { filtroGrupo = b.dataset.grupo; pintarGym(); }
    });
    $('#maquinas').addEventListener('click', ev => {
      const b = ev.target.closest('[data-maquina]');
      if (b) abrirSerie(b.dataset.maquina);
    });

    // Rutinas
    $('#rutinas').addEventListener('click', ev => {
      if (ev.target.closest('#nueva-rutina')) { abrirRutina(null); return; }
      const b = ev.target.closest('[data-rutina]');
      if (b) empezarRutina(b.dataset.rutina);
    });
    $('#rutina-activa').addEventListener('click', ev => {
      if (ev.target.closest('[data-ra-salir]')) dejarRutina();
      else if (ev.target.closest('[data-ra-editar]')) abrirRutina(rutinaActiva && rutinaActiva.id);
      else {
        const b = ev.target.closest('[data-ra-siguiente]');
        if (b) abrirSerie(b.dataset.raSiguiente);
      }
    });
    $('#f-rutina').addEventListener('submit', ev => { ev.preventDefault(); guardarRutina(); });
    $('#ru-maquinas').addEventListener('click', ev => {
      const grupo = ev.target.closest('[data-elegir-grupo]');
      if (grupo) {
        const g = grupo.dataset.elegirGrupo;
        const delGrupo = estado.maquinas.filter(m => (m.grupo || '') === g)
          .sort((a, b) => a.nombre.localeCompare(b.nombre, 'es')).map(m => m.id);
        for (const id of delGrupo) if (eleccion.indexOf(id) < 0) eleccion.push(id);
        pintarEleccion();
        return;
      }
      const b = ev.target.closest('[data-elegir]');
      if (!b) return;
      const i = eleccion.indexOf(b.dataset.elegir);
      if (i >= 0) eleccion.splice(i, 1);
      else eleccion.push(b.dataset.elegir);
      vibrar(8);
      pintarEleccion();
    });
    $('#ru-borrar').addEventListener('click', borrarRutina);
    for (const b of $$('#nueva-maquina, [data-nueva-maquina]')) b.addEventListener('click', () => abrirMaquina(null));
    for (const b of $$('[data-abrir-alta]')) b.addEventListener('click', abrirAlta);

    // Hoja de serie
    $('#hoja-serie').addEventListener('click', ev => {
      const paso = ev.target.closest('[data-paso]');
      if (paso) {
        const m = maquinaAbierta();
        const campo = paso.dataset.paso;
        const input = $('#s-' + campo);
        const v = N.ajustar(leerNumero(input.value) || 0, pasoDe(m, campo), Number(paso.dataset.signo), campo === 'reps' ? 1 : 0);
        input.value = campo === 'reps' ? v : N.numero(v, campo === 'distancia' ? 2 : 1);
        if (campo === 'reps') pintarComoSeHace(m);
        vibrar(8);
        return;
      }
      const calentar = ev.target.closest('[data-calentar]');
      if (calentar) { apuntarCalentamiento(Number(calentar.dataset.calentar)); return; }
      const copiar = ev.target.closest('[data-copiar]');
      if (copiar) {
        const m = maquinaAbierta();
        const s = m.ultima.series[Number(copiar.dataset.copiar)];
        ponerValores(s);
        vibrar(8);
        return;
      }
      const editar = ev.target.closest('[data-editar-serie]');
      if (editar) {
        const s = estado.series_hoy.find(x => x.id === editar.dataset.editarSerie);
        if (!s) return;
        serieAbierta.editando = serieAbierta.editando === s.id ? null : s.id;
        if (serieAbierta.editando) ponerValores(s);
        pintarHojaSerie();
      }
    });
    for (const id of ['#s-peso', '#s-reps', '#s-minutos', '#s-distancia', '#s-kcal']) {
      $(id).addEventListener('focus', ev => setTimeout(() => ev.target.select(), 0));
      $(id).addEventListener('keydown', ev => { if (ev.key === 'Enter') { ev.preventDefault(); ev.target.blur(); } });
    }
    $('#s-guardar').addEventListener('click', guardarSerie);
    $('#s-repetir').addEventListener('click', repetirUltima);
    $('#s-siguiente').addEventListener('click', ev => {
      const id = ev.currentTarget.dataset.siguiente;
      if (id) { abrirSerie(id); return; }
      const r = rutinaDeHoy();
      dejarRutina();
      cerrarHoja('hoja-serie');
      avisar(r ? '«' + r.nombre + '» terminada. ¡Bien!' : 'Rutina terminada');
    });
    $('#s-cancelar').addEventListener('click', () => {
      serieAbierta.editando = null;
      const m = maquinaAbierta();
      ponerValores(N.propuesta(m, estado.series_hoy));
      pintarHojaSerie();
    });
    $('#s-borrar').addEventListener('click', async () => {
      const id = serieAbierta.editando;
      if (!id) return;
      serieAbierta.editando = null;
      await operar('serie.borrar', { id });
      avisar('Serie borrada');
    });
    $('#s-progreso').addEventListener('click', () => { const id = serieAbierta.id; abrirProgreso(id); });
    $('#s-editar').addEventListener('click', () => abrirMaquina(serieAbierta.id));

    // Descanso
    $('#descanso').addEventListener('click', ev => {
      const b = ev.target.closest('[data-descanso]');
      if (b && descanso) {
        descanso.fin = Math.max(Date.now() + 1000, descanso.fin + Number(b.dataset.descanso) * 1000);
        try { localStorage.setItem('descanso', JSON.stringify(descanso)); } catch (e) { /* nada */ }
        latido();
      }
    });
    $('#descanso-fin').addEventListener('click', () => terminarDescanso(false));

    // Máquina
    const guardarMaquinaUnaVez = unaVez('maquina', 1500, guardarMaquina);
    $('#f-maquina').addEventListener('submit', ev => { ev.preventDefault(); guardarMaquinaUnaVez(); });
    $('#m-unidades').addEventListener('click', ev => {
      const b = ev.target.closest('[data-unidad]');
      if (b) elegirUnidad(b.dataset.unidad, true);
    });
    $('#m-tipos').addEventListener('click', ev => {
      const b = ev.target.closest('[data-tipo]');
      if (b) elegirTipo(b.dataset.tipo);
    });

    // Claude
    $('#cl-form').addEventListener('submit', ev => { ev.preventDefault(); enviarAlAsistente(); });
    $('#cl-texto').addEventListener('input', ev => {
      try { localStorage.setItem(BORRADOR_CLAUDE, ev.target.value); } catch (e) { /* nada */ }
    });
    $('#cl-mensajes').addEventListener('click', ev => {
      const aplicar = ev.target.closest('[data-cl-aplicar]');
      if (aplicar) { aplicarPropuesta(aplicar.dataset.clAplicar); return; }
      const descartar = ev.target.closest('[data-cl-descartar]');
      if (descartar) descartarPropuesta(descartar.dataset.clDescartar);
    });
    $('#cl-objetivo-cambiar').addEventListener('click', () => {
      const form = $('#cl-objetivo-form');
      form.hidden = !form.hidden;
      if (!form.hidden) {
        $('#cl-objetivo').value = (estado.ajustes && estado.ajustes.objetivo_entreno) || '';
        $('#cl-objetivo').focus();
      }
    });
    $('#cl-objetivo-form').addEventListener('submit', async ev => {
      ev.preventDefault();
      await operar('ajustes.guardar', { objetivo_entreno: $('#cl-objetivo').value.trim() || null });
      $('#cl-objetivo-form').hidden = true;
      avisar('Guardado: Claude lo tendrá en cuenta');
    });
    $('#m-foto').addEventListener('change', async ev => {
      const archivo = ev.target.files[0];
      if (!archivo) return;
      fotoMaquina = await reducirFoto(archivo, 1200);
      quitarFotoMaquina = false;
      $('#m-foto-img').src = URL.createObjectURL(fotoMaquina);
      $('#m-foto-img').hidden = false;
      $('#m-foto-texto').textContent = 'Cambiar foto';
      $('#m-foto-quitar').hidden = false;
      ev.target.value = '';
    });
    $('#m-foto-quitar').addEventListener('click', () => {
      fotoMaquina = null;
      quitarFotoMaquina = true;
      $('#m-foto-img').hidden = true;
      $('#m-foto-quitar').hidden = true;
      $('#m-foto-texto').textContent = 'Añadir foto';
    });
    $('#m-archivar').addEventListener('click', archivarMaquina);

    // Alta de varias
    $('#alta-modos').addEventListener('click', ev => {
      const b = ev.target.closest('[data-modo]');
      if (b) modoAlta(b.dataset.modo);
    });
    $('#cat-buscar').addEventListener('input', pintarCatalogo);
    $('#cat-lista').addEventListener('click', ev => {
      const b = ev.target.closest('[data-catalogo]');
      if (!b || b.disabled) return;
      const i = elegidasCatalogo.indexOf(b.dataset.catalogo);
      if (i >= 0) elegidasCatalogo.splice(i, 1);
      else elegidasCatalogo.push(b.dataset.catalogo);
      vibrar(8);
      pintarCatalogo();
    });
    $('#cat-anadir').addEventListener('click', unaVez('catalogo', 1500, anadirDelCatalogo));
    for (const b of $$('[data-creditos]')) b.addEventListener('click', abrirCreditos);

    // El plan del nutriólogo
    for (const b of $$('[data-subir-plan]')) b.addEventListener('click', abrirSubirPlan);
    $('#plan-archivo').addEventListener('change', ev => {
      archivoPlan = (ev.target.files || [])[0] || null;
      $('#plan-archivo-texto').textContent = archivoPlan ? archivoPlan.name : 'Elegir PDF o foto';
      ev.target.value = '';
    });
    $('#plan-leer').addEventListener('click', unaVez('leer-plan', 1500, leerPlan));
    $('#plan-guardar').addEventListener('click', unaVez('guardar-plan', 1500, guardarPlan));
    $('#plan-descartar').addEventListener('click', () => { descartarLeido(); cerrarHoja('hoja-plan'); });
    // Cerrarla de cualquier forma (la X, atrás) sin guardar también descarta lo leído.
    $('#hoja-plan').addEventListener('close', descartarLeido);
    $('#plan-revision').addEventListener('click', ev => { if (ev.target.closest('#plan-otra-vez')) abrirSubirPlanDeNuevo(); });
    $('#plan-que-como').addEventListener('click', unaVez('que-como', 1500, queComo));
    $('#bloque-plan').addEventListener('click', ev => {
      const b = ev.target.closest('[data-plan-opcion]');
      if (b) { unaVez('opcion:' + b.dataset.planOpcion, 1500, marcarOpcion)(b.dataset.planOpcion); return; }
      if (ev.target.closest('[data-plan-cerrar-respuesta]')) { respuestaPlan = null; pintarComida(); }
    });
    $('#ajustes-plan').addEventListener('click', ev => {
      const seguir = ev.target.closest('[data-plan-seguir]');
      if (seguir) { operar('plan.editar', { id: seguir.dataset.planSeguir, activo: true }); return; }
      const borrar = ev.target.closest('[data-plan-borrar]');
      if (borrar) borrarPlan(borrar.dataset.planBorrar);
    });
    $('#a-leer-texto').addEventListener('click', leerTexto);
    $('#a-fotos').addEventListener('change', ev => {
      fotosAlta = Array.from(ev.target.files || []);
      $('#a-fotos-texto').textContent = fotosAlta.length ? fotosAlta.length + (fotosAlta.length === 1 ? ' foto elegida' : ' fotos elegidas') : 'Elegir fotos';
      $('#a-leer-fotos').disabled = !fotosAlta.length;
      ev.target.value = '';
    });
    $('#a-leer-fotos').addEventListener('click', leerFotos);
    $('#a-propuestas').addEventListener('input', ev => {
      const li = ev.target.closest('[data-i]');
      if (!li) return;
      const p = propuestas[Number(li.dataset.i)];
      const campo = ev.target.dataset.campo;
      if (campo === 'elegida') { p.elegida = ev.target.checked; pintarPropuestas(); }
      else if (campo) p[campo] = ev.target.value;
    });
    $('#a-propuestas').addEventListener('change', ev => {
      if (ev.target.dataset.campo === 'grupo') propuestas[Number(ev.target.closest('[data-i]').dataset.i)].grupo = ev.target.value;
    });
    $('#a-crear').addEventListener('click', crearLote);

    // Comida
    $('#captura').addEventListener('submit', estimar);
    $('#c-sin-esperar').addEventListener('click', guardarSinEsperar);
    $('#c-texto').addEventListener('input', guardarBorrador);
    $('#c-texto').addEventListener('keydown', ev => {
      if (ev.key === 'Enter' && !ev.shiftKey) { ev.preventDefault(); estimar(); }
    });
    $('#c-foto').addEventListener('change', async ev => {
      const archivo = ev.target.files[0];
      if (!archivo) return;
      fotoComida = await reducirFoto(archivo);
      mostrarFotoComida();
      ev.target.value = '';
      A.escribir(BORRADOR + ':foto', fotoComida).catch(() => {});
      guardarBorrador();
    });
    $('#c-foto-quitar').addEventListener('click', () => {
      fotoComida = null;
      $('#c-foto-vista').hidden = true;
      A.escribir(BORRADOR + ':foto', null).catch(() => {});
      guardarBorrador();
    });
    $('#c-momentos').addEventListener('click', ev => {
      const b = ev.target.closest('[data-momento]');
      if (b) { momentoElegido = b.dataset.momento; pintarMomentos($('#c-momentos'), momentoElegido); guardarBorrador(); }
    });
    $('#c-a-mano').addEventListener('click', aMano);
    $('#pl-n-unidad').innerHTML = opcionesUnidad('porción');
    $('#resultado').addEventListener('click', ev => {
      const t = ev.target;
      if (t.closest('[data-factor]')) { const b = t.closest('[data-factor]'); tocarItem(Number(b.dataset.item), Number(b.dataset.factor)); }
      else if (t.closest('[data-quitar-item]')) {
        const i = Number(t.closest('[data-quitar-item]').dataset.quitarItem);
        estimacion.items[i].quitado = !estimacion.items[i].quitado;
        estimacion = Object.assign(N.recalcular(estimacion), { titulo: leerTitulo() });
        pintarResultado();
        guardarBorrador();
      }
      else if (t.closest('#r-anadir-boton')) anadirIngrediente();
      else if (t.closest('#r-como-platillo')) estimacionComoPlatillo();
      else if (t.closest('#r-guardar')) guardarEstimacion();
      else if (t.closest('#r-descartar')) { estimacion = null; pintarResultado(); guardarBorrador(); }
    });
    $('#resultado').addEventListener('input', ev => { if (ev.target.id === 'r-titulo') guardarBorrador(); });
    $('#resultado').addEventListener('keydown', ev => {
      if (ev.target.id === 'r-anadir' && ev.key === 'Enter') { ev.preventDefault(); anadirIngrediente(); }
    });
    $('#frecuentes').addEventListener('click', ev => {
      const b = ev.target.closest('[data-frecuente]');
      if (b) repetirFrecuente(Number(b.dataset.frecuente));
    });
    $('#comidas').addEventListener('click', ev => {
      const b = ev.target.closest('[data-comida]');
      if (b) abrirComida(b.dataset.comida);
    });
    $('#dia-antes').addEventListener('click', () => cambiarDia(-1));
    $('#dia-despues').addEventListener('click', () => cambiarDia(1));
    $('#dia-hoy').addEventListener('click', () => { diaComida = null; diaDatos = null; pintarComida(); });
    $('#historial-dias').addEventListener('click', ev => {
      const b = ev.target.closest('[data-dia]');
      if (b) irADia(b.dataset.dia);
    });
    $('#historial-mas').addEventListener('click', () => { historialLargo = true; pintarComida(); });

    // Platillos
    $('#platillos').addEventListener('click', ev => {
      const r = ev.target.closest('[data-registrar-platillo]');
      if (r) { registrarPlatillo(r.dataset.registrarPlatillo); return; }
      const a = ev.target.closest('[data-ajustar-platillo]');
      if (a) abrirAjuste(a.dataset.ajustarPlatillo);
    });
    for (const b of $$('#nuevo-platillo, [data-nuevo-platillo]')) b.addEventListener('click', () => abrirEditorPlatillo({}));
    $('#pl-items').addEventListener('click', tocarAjuste);

    // Complementos
    $('#complementos').addEventListener('click', ev => {
      const b = ev.target.closest('[data-complemento]');
      if (b) abrirUso(b.dataset.complemento);
    });
    $('#e-mis-complementos').addEventListener('click', cambiarComplementoDeComida);
    $('#e-complementos-lista').addEventListener('click', ev => {
      const b = ev.target.closest('[data-complemento-comida]');
      if (!b || !comidaEditando) return;
      const comidaId = comidaEditando.id;
      cerrarHoja('hoja-comida');
      setTimeout(() => abrirUso(b.dataset.complementoComida, comidaId), 150);
    });
    for (const b of $$('#nuevo-complemento, [data-nuevo-complemento]')) b.addEventListener('click', () => abrirEditorComplemento(null));
    $('#co-menos').addEventListener('click', () => cambiarUso(-1));
    $('#co-mas').addEventListener('click', () => cambiarUso(1));
    $('#co-destinos').addEventListener('click', ev => {
      const b = ev.target.closest('[data-destino]');
      if (!b || !uso) return;
      uso.destino = b.dataset.destino;
      contadorDeUso();
      pintarUso();
    });
    $('#co-anadir').addEventListener('click', anadirComplemento);
    $('#co-editar').addEventListener('click', () => {
      const id = uso && uso.complemento.id;
      cerrarHoja('hoja-complemento');
      uso = null;
      if (id) setTimeout(() => abrirEditorComplemento(id), 150);
    });
    $('#ec-guardar').addEventListener('click', guardarComplemento);
    $('#ec-borrar').addEventListener('click', borrarComplemento);
    $('#ec-estimar').addEventListener('click', estimarComplemento);
    $('#pl-registrar').addEventListener('click', registrarAjuste);
    $('#pl-actualizar').addEventListener('click', actualizarPlatillo);
    $('#pl-anadir').addEventListener('click', () => {
      $('#pl-nuevo').hidden = false;
      $('#pl-anadir').hidden = true;
      $('#pl-n-nombre').focus();
    });
    $('#pl-n-anadir').addEventListener('click', anadirAlAjuste);
    $('#pl-editar').addEventListener('click', () => {
      const id = ajuste && ajuste.platillo.id;
      cerrarHoja('hoja-platillo');
      ajuste = null;
      if (id) setTimeout(() => abrirEditorPlatillo({ id }), 150);
    });
    $('#ep-filas').addEventListener('input', editarFila);
    $('#ep-filas').addEventListener('click', ev => {
      const b = ev.target.closest('[data-ep-quitar]');
      if (!b || !editor) return;
      editor.filas.splice(Number(b.dataset.epQuitar), 1);
      if (!editor.filas.length) editor.filas.push(filaVacia());
      pintarEditor();
    });
    $('#ep-anadir').addEventListener('click', () => {
      if (!editor) return;
      editor.filas.push(filaVacia());
      pintarEditor();
      const ultima = $('#ep-filas .ep-fila:last-child [data-campo=nombre]');
      if (ultima) ultima.focus();
    });
    $('#ep-estimar').addEventListener('click', estimarEnEditor);
    $('#ep-texto').addEventListener('keydown', ev => { if (ev.key === 'Enter') { ev.preventDefault(); estimarEnEditor(); } });
    $('#ep-guardar').addEventListener('click', guardarPlatillo);
    $('#ep-borrar').addEventListener('click', borrarPlatillo);
    $('#totales').addEventListener('click', ev => { if (ev.target.closest('[data-ir]')) cambiarVista('ajustes'); });

    // Editar comida
    $('#f-comida').addEventListener('submit', guardarComida);
    $('#e-momentos').addEventListener('click', ev => {
      const b = ev.target.closest('[data-momento]');
      if (b) { momentoEdicion = b.dataset.momento; pintarMomentos($('#e-momentos'), momentoEdicion); }
    });
    $('#e-estimar').addEventListener('click', reestimar);
    $('#e-borrar').addEventListener('click', borrarComida);
    $('#e-como-platillo').addEventListener('click', comidaComoPlatillo);

    // Progreso
    $('#progreso-lista').addEventListener('click', ev => {
      const b = ev.target.closest('[data-progreso]');
      if (b) abrirProgreso(b.dataset.progreso);
    });
    $('#p-metricas').addEventListener('click', ev => {
      const b = ev.target.closest('[data-metrica]');
      if (!b || !historial) return;
      metrica = b.dataset.metrica;
      pintarHistorial(estado.maquinas.find(m => m.id === progresoId) || historial.maquina, true);
    });

    // Ajustes
    $('#objetivos').addEventListener('submit', guardarObjetivos);
    $('#descansos').addEventListener('click', ev => {
      const b = ev.target.closest('[data-descanso-defecto]');
      if (b) operar('ajustes.guardar', { descanso: Number(b.dataset.descansoDefecto) });
    });
    $('#temas').addEventListener('click', ev => {
      const b = ev.target.closest('[data-colores-elegir]');
      if (!b) return;
      try { localStorage.setItem('colores', b.dataset.coloresElegir); } catch (e) { /* nada */ }
      aplicarColores();
      pintarColores();
    pintarAjustesPlan();
    });
    $('#sincronizar').addEventListener('click', () => sincronizar().then(() => avisar(enLinea ? 'Sincronizado' : 'Sigue sin haber red')));
    $('#apartadas').addEventListener('click', async ev => {
      const b = ev.target.closest('[data-descartar]');
      if (!b) return;
      const clave = Number(b.dataset.descartar);
      await A.quitar(clave);
      cola = cola.filter(c => c.clave !== clave);
      recomponer();
      pintar();
    });
    $('#ver-archivadas').addEventListener('click', verArchivadas);
    $('#archivadas').addEventListener('click', async ev => {
      const b = ev.target.closest('[data-recuperar]');
      if (!b) return;
      await operar('maquina.editar', { id: b.dataset.recuperar, archivada: false });
      await sincronizar();
      b.closest('li').remove();
      avisar('Recuperada');
    });

    let instalar = null;
    window.addEventListener('beforeinstallprompt', ev => {
      ev.preventDefault();
      instalar = ev;
      $('#instalar').hidden = false;
    });
    $('#instalar').addEventListener('click', () => { if (instalar) { instalar.prompt(); instalar = null; $('#instalar').hidden = true; } });

    window.addEventListener('online', () => sincronizar());
    window.addEventListener('offline', () => { enLinea = false; pintarRed(); pintarComida(); });
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState !== 'visible') return;
      recuperarDescanso();
      sincronizar();
    });
  }

  // ── La puerta: desde fuera, sólo un teléfono dado de alta en el hub ────────
  //
  // Cuando el servidor dice que no entra (403/503 con `puerta`), no es «sin
  // red»: se dice por qué, y lo registrado sigue en la cola.

  let motivoPuerta = '';

  function notarPuerta(r) {
    motivoPuerta = r && r.cuerpo && r.cuerpo.puerta ? String(r.cuerpo.detail || '') : '';
  }

  function pintarPuerta() {
    $('#puerta').hidden = !motivoPuerta;
    $('#puerta-texto').textContent = motivoPuerta;
  }

  // ── Catálogo genérico de máquinas y ejercicios ─────────────────────────────
  //
  // Se elige en el alta: cada entrada elegida es una «maquina.crear» con su
  // `catalogo_id`, por la cola como todo; el servidor copia nombre, grupo,
  // unidad e imagen. La lista se guarda en el teléfono la primera vez.

  let catalogo = null;
  let elegidasCatalogo = [];

  async function cargarCatalogo() {
    if (catalogo) return catalogo;
    const r = await pedir('/api/catalogo');
    if (r.status === 200 && Array.isArray(r.cuerpo)) {
      catalogo = r.cuerpo;
      try { await A.escribir('catalogo', catalogo); } catch (e) { /* sin almacenamiento */ }
    } else {
      try { catalogo = (await A.leer('catalogo')) || null; } catch (e) { catalogo = null; }
    }
    return catalogo;
  }

  async function abrirCatalogo() {
    elegidasCatalogo = [];
    $('#cat-buscar').value = '';
    $('#cat-estado').hidden = true;
    pintarCatalogo();
    await cargarCatalogo();
    if (!catalogo) {
      $('#cat-estado').hidden = false;
      $('#cat-estado').textContent = 'El catálogo necesita red la primera vez. Mientras, pega tu lista o crea una sola.';
    }
    pintarCatalogo();
  }

  function pintarCatalogo() {
    const q = plano($('#cat-buscar').value.trim());
    const tengo = new Set((estado.maquinas || []).map(m => m.catalogo_id).filter(Boolean));
    const lista = (catalogo || []).filter(e => !q || plano(e.nombre + ' ' + e.grupo).indexOf(q) >= 0);
    $('#cat-lista').innerHTML = lista.map(e => {
      const ya = tengo.has(e.id);
      const elegida = elegidasCatalogo.indexOf(e.id) >= 0;
      return '<button type="button" class="cat-item' + (elegida ? ' elegida' : '') + '" data-catalogo="' + esc(e.id) +
        '" aria-pressed="' + elegida + '"' + (ya ? ' disabled' : '') + '>' +
        '<img src="' + esc(e.imagen) + '" alt="" loading="lazy" width="320" height="320">' +
        '<span class="cat-nombre">' + esc(e.nombre) + '</span>' +
        '<span class="cat-sub">' + esc(ya ? 'Ya la tienes' : e.grupo) + '</span></button>';
    }).join('');
    const n = elegidasCatalogo.length;
    $('#cat-anadir').hidden = !n;
    $('#cat-anadir').textContent = n === 1 ? 'Añadir 1' : 'Añadir ' + n;
  }

  async function anadirDelCatalogo() {
    const elegidas = elegidasCatalogo.map(id => (catalogo || []).find(e => e.id === id)).filter(Boolean);
    if (!elegidas.length) return false;
    for (const e of elegidas) {
      await operar('maquina.crear', { id: uid(), catalogo_id: e.id, nombre: e.nombre, grupo: e.grupo, unidad: e.unidad,
                                      incremento: INCREMENTO_DE[e.unidad] || 2.5, foto: e.foto });
    }
    elegidasCatalogo = [];
    cerrarHoja('hoja-alta');
    vibrar(25);
    avisar(elegidas.length === 1 ? '«' + elegidas[0].nombre + '» añadida' : elegidas.length + ' añadidas');
    return true;
  }

  async function abrirCreditos() {
    abrirHoja('hoja-creditos');
    $('#creditos').innerHTML = '<li class="nota">Cargando…</li>';
    await cargarCatalogo();
    $('#creditos').innerHTML = catalogo ? catalogo.map(e =>
      '<li class="credito"><img src="' + esc(e.imagen) + '" alt="" loading="lazy" width="56" height="56">' +
      '<span><b>' + esc(e.nombre) + '</b><small>' + esc(e.origen === 'ia' ? 'Generada con IA' : 'Imagen libre') + ' · ' +
      esc(e.credito) + '</small>' +
      (e.licencia_url ? '<a href="' + esc(e.licencia_url) + '" target="_blank" rel="noopener">Licencia</a>' : '') +
      (e.fuente.indexOf('https://') === 0 ? ' · <a href="' + esc(e.fuente) + '" target="_blank" rel="noopener">Fuente</a>' : '') +
      '</span></li>').join('') : '<li class="nota">Sin conexión: los créditos se ven con red.</li>';
  }

  // ── El plan del nutriólogo ─────────────────────────────────────────────────
  //
  // Se sube (PDF, foto o texto), el servidor lo transcribe con el modelo y
  // vuelve aquí para revisarlo: guardarlo es empezar a seguirlo. Lo que toca
  // cada día se marca de un toque (una comida normal, con su opción del plan)
  // y la cuenta del día la hace `Nucleo.seguimientoPlan`, también sin red.
  // 🔴 «¿Qué como ahora?» sólo enseña opciones del plan: el servidor descarta
  // lo demás.

  let leidoPlan = null;
  let archivoPlan = null;
  let respuestaPlan = null;
  let preguntandoPlan = false;

  function textoMacros(o) {
    return N.miles(o.kcal) + ' kcal · P ' + N.numero(o.proteina, 0) + ' g';
  }

  function pintarPlan(datos) {
    const hoy = esHoy();
    const plan = estado.plan;
    const comidas = datos && !datos.vacio && !datos.soloResumen ? datos.comidas : null;
    $('#bloque-plan').hidden = !plan && !hoy;
    $('#sin-plan').hidden = !!plan;
    $('#plan-que-como').hidden = !(plan && hoy);
    $('#plan-que-como').textContent = preguntandoPlan ? 'Preguntando…' : '¿Qué como ahora?';
    $('#plan-que-como').disabled = preguntandoPlan;
    if (!plan || !comidas) {
      $('#plan-titulo').textContent = 'Tu plan';
      $('#plan-tiempos').innerHTML = '';
      $('#plan-cuenta').hidden = true;
      $('#plan-respuesta').hidden = true;
      return;
    }
    const s = N.seguimientoPlan(plan, diaVisto(), comidas);
    $('#plan-titulo').textContent = 'Tu plan · ' + s.dia;
    const r = respuestaPlan && respuestaPlan.fecha === diaVisto() ? respuestaPlan : null;
    const sugeridas = new Set(r ? r.opciones.map(o => o.id) : []);
    $('#plan-respuesta').hidden = !r;
    if (r) {
      // La explicación es de Claude; lo que vale es lo marcado, que son
      // opciones de su plan comprobadas por el servidor (plan.py).
      $('#plan-respuesta').innerHTML = '<p>' + esc(r.explicacion) + '</p>' + (r.opciones.length
        ? '<p class="nota">Lo marcado abajo es de tu plan: tócalo para apuntarlo. La explicación la escribe Claude.</p>' : '') +
        '<button type="button" class="enlace" data-plan-cerrar-respuesta>Entendido</button>';
    }
    if (s.vacio) {
      $('#plan-tiempos').innerHTML = '<p class="nota">Tu plan no tiene nada para los ' + esc(s.dia) + '.</p>';
      $('#plan-cuenta').hidden = true;
      return;
    }
    $('#plan-tiempos').innerHTML = s.tiempos.map(t =>
      '<div class="plan-tiempo' + (t.hecho ? ' hecho' : '') + '">' +
      '<div class="pt-cabeza"><b>' + esc(t.titulo) + '</b>' + (t.hecho ? '<span class="pt-hecho">✓ Comido</span>' : '') + '</div>' +
      t.opciones.map(o =>
        '<button type="button" class="pt-opcion' + (o.id === t.opcionHecha ? ' hecha' : '') + (sugeridas.has(o.id) ? ' sugerida' : '') +
        '" data-plan-opcion="' + esc(t.id) + '|' + esc(o.id) + '">' +
        '<span class="pt-texto">' + esc(o.texto) + '</span>' +
        '<span class="pt-kcal">' + N.miles(o.kcal) + ' kcal<small>' + (o.del_plan ? 'del plan' : 'estimadas') + '</small></span>' +
        '</button>').join('') + '</div>').join('');
    const cuenta = $('#plan-cuenta');
    cuenta.hidden = false;
    const rango = v => (v[0] === v[1] ? N.miles(v[0]) : N.miles(v[0]) + '–' + N.miles(v[1]));
    const desvio = (d, u) => (d === 0 ? 'dentro' : (d > 0 ? '+' : '−') + N.miles(Math.abs(d)) + ' ' + u);
    const cerrado = s.completo || !hoy;
    let html = '<p class="pc-linea"><b>' + (cerrado ? 'Cómo te fue' : 'Cómo vas') + '</b> · plan ' + rango(s.rango.kcal) +
      ' kcal · llevas ' + N.miles(s.comido.kcal) + '</p>';
    if (!cerrado) {
      html += '<p class="nota">' + (s.pendientes === 1 ? 'Te falta 1 tiempo del plan' : 'Te faltan ' + s.pendientes + ' tiempos del plan') +
        '. Al terminar el día te digo cuánto te apartaste.</p>';
    } else {
      const k = s.desvio.kcal;
      html += '<p class="pc-desvio ' + (k === 0 ? 'bien' : 'fuera') + '">' + (k === 0 ? 'Dentro de tu plan en calorías'
        : k > 0 ? N.miles(k) + ' kcal por encima de lo más alto del plan' : N.miles(-k) + ' kcal por debajo de lo más bajo del plan') + '</p>' +
        '<table class="pc-macros"><thead><tr><th></th><th>Plan</th><th>Comido</th><th>Te apartaste</th></tr></thead><tbody>' +
        [['proteina', 'Proteína'], ['carbohidratos', 'Carbos'], ['grasa', 'Grasa']].map(([m, etq]) =>
          '<tr><th>' + etq + '</th><td>' + rango(s.rango[m]) + ' g</td><td>' + N.numero(s.comido[m], 0) + ' g</td><td>' +
          desvio(s.desvio[m], 'g') + '</td></tr>').join('') + '</tbody></table>';
    }
    if (s.sinEstimar) html += '<p class="aviso-linea">' + s.sinEstimar + (s.sinEstimar === 1 ? ' comida sin estimar no cuenta' : ' comidas sin estimar no cuentan') + '</p>';
    cuenta.innerHTML = html;
  }

  async function marcarOpcion(valor) {
    alDia();
    const [tid, oid] = String(valor).split('|');
    const t = ((estado.plan || {}).comidas || []).find(x => x.id === tid);
    const o = t && t.opciones.find(x => x.id === oid);
    if (!o) return false;
    const id = uid();
    // Lo propuesto ya se cumplió (o se eligió otra cosa): la respuesta se retira.
    respuestaPlan = null;
    await operar('comida.crear', Object.assign(N.comidaDeOpcion(t, o), { id, fecha: diaVisto(), hecha: new Date().toISOString() }));
    vibrar(25);
    avisar('«' + t.titulo + '» apuntado · ' + N.miles(o.kcal) + ' kcal', 'Deshacer', () => operar('comida.borrar', { id }));
    if (!esHoy()) { await sincronizar(); await cargarDia(); }
    return true;
  }

  async function queComo() {
    if (!enLinea) { avisar('Sin conexión: preguntar necesita red'); return false; }
    preguntandoPlan = true;
    pintarComida();
    const ahora = new Date();
    const r = await pedir('/api/plan/que-como', { method: 'POST', body: formulario({
      fecha: diaVisto(), hora: String(ahora.getHours()).padStart(2, '0') + ':' + String(ahora.getMinutes()).padStart(2, '0') }) },
      TOPE_ESTIMAR);
    preguntandoPlan = false;
    if (r.status === 200 && r.cuerpo) respuestaPlan = Object.assign({ fecha: diaVisto() }, r.cuerpo);
    else avisar(r.status ? motivo(r) : 'Sin conexión: preguntar necesita red');
    pintarComida();
    return true;
  }

  function abrirSubirPlan() {
    leidoPlan = null;
    archivoPlan = null;
    $('#plan-archivo-texto').textContent = 'Elegir PDF o foto';
    $('#plan-texto').value = '';
    $('#plan-subir').hidden = false;
    $('#plan-revision').hidden = true;
    $('#plan-pie').hidden = true;
    estadoPlan('');
    abrirHoja('hoja-plan');
  }

  /* Lo leído que no se guarda: el original (un dato de salud) se borra en el
     servidor, por la cola como todo. Guardado, `leidoPlan` ya es null. */
  function descartarLeido() {
    const p = leidoPlan;
    leidoPlan = null;
    if (p && p.archivo) operar('plan.descartar', { archivo: p.archivo });
  }

  function abrirSubirPlanDeNuevo() {
    descartarLeido();
    $('#plan-subir').hidden = false;
    $('#plan-revision').hidden = true;
    $('#plan-pie').hidden = true;
    estadoPlan('');
  }

  function estadoPlan(texto) {
    $('#plan-estado').hidden = !texto;
    $('#plan-estado').textContent = texto || '';
  }

  async function leerPlan() {
    const texto = $('#plan-texto').value.trim();
    if (!archivoPlan && !texto) { estadoPlan('Elige el PDF o la foto del plan, o pega su texto.'); return false; }
    if (!enLinea) { estadoPlan('Sin conexión: leer el plan necesita red.'); return false; }
    estadoPlan('Leyendo tu plan… suele tardar unos diez segundos.');
    $('#plan-leer').disabled = true;
    let archivo = archivoPlan;
    if (archivo && archivo.type !== 'application/pdf') archivo = await reducirFoto(archivo, 2400, 0.88);
    const r = await pedir('/api/planes/leer', { method: 'POST', body: formulario(archivo ? {} : { texto }, archivo, 'archivo') },
                          TOPE_ESTIMAR);
    $('#plan-leer').disabled = false;
    if (r.status !== 200 || !r.cuerpo) { estadoPlan(r.status ? motivo(r) : 'Se cortó la conexión. Vuelve a intentarlo.'); return true; }
    leidoPlan = r.cuerpo;
    pintarRevisionPlan();
    return true;
  }

  function pintarRevisionPlan() {
    const p = leidoPlan;
    const obj = p.objetivos || {};
    const dice = [obj.kcal ? N.miles(obj.kcal) + ' kcal' : '', obj.proteina ? 'proteína ' + obj.proteina + ' g' : '',
                  obj.carbohidratos ? 'carbos ' + obj.carbohidratos + ' g' : '', obj.grasa ? 'grasa ' + obj.grasa + ' g' : '']
      .filter(Boolean).join(' · ');
    estadoPlan(p.comidas.length ? 'Revísalo: es lo que leí de tu plan. Las calorías «estimadas» no las escribe el plan: las calculé yo.' : '');
    $('#plan-subir').hidden = true;
    $('#plan-revision').hidden = false;
    $('#plan-pie').hidden = !p.comidas.length;
    $('#plan-revision').innerHTML =
      (p.aviso ? '<p class="aviso-linea">' + esc(p.aviso) + '</p>' : '') +
      '<label class="etiqueta" for="plan-nombre">Nombre</label><input id="plan-nombre" value="' + esc(p.nombre) + '" maxlength="80">' +
      (dice ? '<p class="nota">Tu plan dice al día: ' + esc(dice) + '</p>' : '') +
      (p.notas ? '<p class="nota">' + esc(p.notas) + '</p>' : '') +
      p.comidas.map(c => '<div class="plan-tiempo"><div class="pt-cabeza"><b>' + esc(c.titulo) + '</b><span class="pt-dias">' +
        esc(N.textoDias(c.dias)) + '</span></div>' + c.opciones.map(o =>
          '<div class="pt-opcion fija"><span class="pt-texto">' + esc(o.texto) + '</span><span class="pt-kcal">' + N.miles(o.kcal) +
          ' kcal<small>' + (o.del_plan ? 'del plan' : 'estimadas') + '</small></span></div>').join('') + '</div>').join('') +
      (p.comidas.length ? '' : '<p class="nota">No encontré tiempos de comida. Prueba con otra foto o pega el texto.</p>' +
        '<button type="button" class="boton ancho" id="plan-otra-vez">Probar otra vez</button>');
  }

  async function guardarPlan() {
    if (!leidoPlan || !leidoPlan.comidas.length) return false;
    const p = leidoPlan;
    const datos = {
      id: uid(), nombre: ($('#plan-nombre').value || '').trim() || p.nombre, archivo: p.archivo, notas: p.notas,
      objetivos: p.objetivos,
      comidas: p.comidas.map(c => Object.assign({}, c, { id: uid(), opciones: c.opciones.map(o => Object.assign({}, o, { id: uid() })) })),
    };
    await operar('plan.crear', datos);
    leidoPlan = null;
    cerrarHoja('hoja-plan');
    cambiarVista('comida');
    vibrar(25);
    avisar('Plan guardado: desde hoy lo sigues');
    return true;
  }

  function pintarAjustesPlan() {
    const planes = estado.planes || [];
    $('#ajustes-plan').innerHTML = planes.length ? '<ul class="lista-simple">' + planes.map(p =>
      '<li class="plan-fila"><span><b>' + esc(p.nombre) + '</b><small>' + (p.activo ? 'Lo sigues' : 'Guardado') + '</small></span>' +
      (p.pendiente ? '' : '<a class="enlace" href="/api/planes/' + esc(p.id) + '/original" target="_blank" rel="noopener">Original</a>') +
      (p.activo ? '' : '<button type="button" class="enlace" data-plan-seguir="' + esc(p.id) + '">Seguir este</button>') +
      '<button type="button" class="enlace peligro" data-plan-borrar="' + esc(p.id) + '">Borrar</button></li>').join('') + '</ul>'
      : '<p class="nota">Aún no has subido ninguno.</p>';
  }

  async function borrarPlan(id) {
    const p = (estado.planes || []).find(x => x.id === id);
    if (!p) return;
    if (!(await confirmar('¿Borrar «' + p.nombre + '»? Lo que ya comiste con él se queda.', 'Borrar'))) return;
    await operar('plan.borrar', { id });
    avisar('Plan borrado');
  }

  // ── Claude: el asistente ───────────────────────────────────────────────────
  //
  // Hablar con él necesita red, como estimar una comida: la pregunta va
  // directa (con un id del teléfono, así que reenviarla devuelve la respuesta
  // guardada y no pregunta dos veces) y lo escrito no se pierde si falla.
  // 🔴 Lo que propone no cambia nada hasta tocar «Aplicar», y aplicar es una
  // operación normal de la cola (comida.crear, rutina.editar, maquina.editar),
  // igual que si se hiciera a mano; funciona también sin cobertura.

  const BORRADOR_CLAUDE = 'borrador-claude';
  let enviandoAsistente = null;   // { id, texto } mientras contesta
  let ultimoSinRespuesta = null;  // el id de lo que falló, para reenviarlo igual

  function bajarAlFinal() {
    requestAnimationFrame(() => window.scrollTo(0, document.documentElement.scrollHeight));
  }

  function estadoAsistente(texto) {
    $('#cl-estado').hidden = !texto;
    $('#cl-estado').textContent = texto || '';
  }

  function textoValor(clave, v) {
    if (v === null || v === undefined || v === '') {
      return { descanso: 'automático', tempo: 'sin indicar', tipo: 'sin indicar', calentamientos: 'automático',
               notas: 'sin notas' }[clave] || '—';
    }
    if (clave === 'descanso') return N.reloj(v);
    if (clave === 'calentamientos') return v + (v === 1 ? ' serie' : ' series');
    return String(v);
  }

  const ETIQUETAS_CAMBIO = { descanso: 'Descanso', tempo: 'Ritmo', tipo: 'Tipo', calentamientos: 'Calentamiento',
                             notas: 'Notas' };

  function cambio(etq, antes, despues) {
    return '<li><b>' + esc(etq) + ':</b> ' + (antes === null ? '' : '<span class="antes">' + esc(antes) + '</span> → ') +
      esc(despues) + '</li>';
  }

  function htmlPropuesta(m, p, i) {
    let titulo, cambios;
    if (p.tipo === 'comida') {
      titulo = 'Apuntar lo que comiste';
      cambios = cambio('Comida', null, p.descripcion) +
        cambio('Estimado', null, N.miles(p.kcal) + ' kcal' + (p.proteina !== null && p.proteina !== undefined
          ? ' · P ' + N.numero(p.proteina, 0) + ' g · C ' + N.numero(p.carbohidratos, 0) + ' g · G ' + N.numero(p.grasa, 0) + ' g'
          : '')) +
        cambio('Cuándo', null, (p.fecha === estado.hoy ? 'hoy' : N.textoFecha(p.fecha, estado.hoy)) +
          (p.hora ? ' a las ' + p.hora : ' (la hora a la que la apliques)'));
    } else if (p.tipo === 'rutina') {
      const a = p.antes;
      titulo = a ? 'Rutina «' + a.nombre + '»' : 'Rutina nueva';
      cambios = (a && a.nombre !== p.nombre ? cambio('Nombre', a.nombre, p.nombre) : a ? '' : cambio('Nombre', null, p.nombre)) +
        (a && a.nombres.join('|') === p.nombres.join('|') ? ''
          : cambio('Orden', a ? a.nombres.join(', ') : null, p.nombres.map((n, k) => (k + 1) + '. ' + n).join(', ')));
    } else {
      titulo = 'Máquina «' + p.nombre + '»';
      cambios = Object.keys(p.cambios).map(k =>
        cambio(ETIQUETAS_CAMBIO[k] || k, textoValor(k, p.antes[k]), textoValor(k, p.cambios[k]))).join('');
    }
    const clave = esc(m.id) + '|' + i;
    const pie = p.estado === 'aplicada' ? '<p class="cl-hecho">✓ Aplicada</p>'
      : p.estado === 'descartada' ? '<p class="cl-hecho">Descartada</p>'
      : '<div class="fila-botones"><button type="button" class="cta" data-cl-aplicar="' + clave + '">Aplicar</button>' +
        '<button type="button" class="boton" data-cl-descartar="' + clave + '">Descartar</button></div>';
    return '<div class="tarjeta cl-propuesta ' + esc(p.estado) + '"><h3>' + esc(titulo) + '</h3>' +
      '<ul class="cl-cambios">' + cambios + '</ul>' +
      (p.motivo ? '<p class="nota">' + esc(p.motivo) + '</p>' : '') + pie + '</div>';
  }

  function pintarAsistente() {
    const aj = estado.ajustes || {};
    $('#cl-objetivo-texto').textContent = aj.objetivo_entreno ||
      'Sin decir todavía. Dímelo (por ejemplo «hipertrofia; vengo de fuerza») y afino los consejos.';
    const mensajes = (estado.asistente || []).slice();
    if (enviandoAsistente) mensajes.push({ id: enviandoAsistente.id, rol: 'yo', texto: enviandoAsistente.texto },
                                         { id: '', rol: 'pensando', texto: 'Pensando… suele tardar unos segundos.' });
    $('#cl-vacio').hidden = mensajes.length > 0;
    $('#cl-mensajes').innerHTML = mensajes.map(m =>
      '<li class="cl-mensaje ' + esc(m.rol) + '"><p class="cl-burbuja">' + N.conNegritas(esc(m.texto)) + '</p>' +
      (m.propuestas || []).map((p, i) => htmlPropuesta(m, p, i)).join('') + '</li>').join('');
    const b = $('#cl-enviar');
    b.disabled = !!enviandoAsistente;
    b.textContent = enviandoAsistente ? 'Pensando…' : 'Enviar';
  }

  /* Lo que vuelve se añade a lo guardado del servidor (y al teléfono): así se
     ve al momento y sigue ahí sin red. */
  async function recibirMensajes(nuevos) {
    if (!servidor) return;
    const ids = new Set(nuevos.map(m => m.id));
    servidor.asistente = (servidor.asistente || []).filter(m => !ids.has(m.id)).concat(nuevos);
    try { await A.escribir('estado', servidor); } catch (e) { /* sin almacenamiento */ }
    recomponer();
  }

  const enviarAlAsistente = unaVez('asistente', 1500, async () => {
    alDia();
    const caja = $('#cl-texto');
    const texto = caja.value.trim();
    if (!texto) { estadoAsistente('Escribe (o dicta) algo para Claude.'); return false; }
    if (enviandoAsistente) return false;
    if (!enLinea) {
      estadoAsistente('Sin conexión: hablar con Claude necesita red. Tu mensaje se queda aquí escrito; envíalo cuando vuelva la señal.');
      return false;
    }
    // Lo mismo que falló se reenvía con el mismo id: si sí llegó, el
    // servidor devuelve la respuesta guardada en vez de preguntar otra vez.
    const id = ultimoSinRespuesta && ultimoSinRespuesta.texto === texto ? ultimoSinRespuesta.id : uid();
    enviandoAsistente = { id, texto };
    ultimoSinRespuesta = { id, texto };
    estadoAsistente('');
    pintarAsistente();
    bajarAlFinal();
    const ahora = new Date();
    const r = await pedir('/api/asistente/mensajes', { method: 'POST', body: formulario({
      id, texto, fecha: estado.hoy,
      hora: String(ahora.getHours()).padStart(2, '0') + ':' + String(ahora.getMinutes()).padStart(2, '0') }) }, TOPE_ESTIMAR);
    notarPuerta(r);
    enviandoAsistente = null;
    if (r.status === 200 && r.cuerpo && r.cuerpo.respuesta) {
      ultimoSinRespuesta = null;
      caja.value = '';
      try { localStorage.removeItem(BORRADOR_CLAUDE); } catch (e) { /* nada */ }
      await recibirMensajes([r.cuerpo.pregunta, r.cuerpo.respuesta]);
    } else {
      estadoAsistente(r.status ? motivo(r) + '. Tu mensaje sigue aquí: vuelve a enviarlo.'
        : 'Se cortó la conexión. Tu mensaje sigue aquí: vuelve a enviarlo.');
    }
    pintar();
    bajarAlFinal();
    return true;
  });

  function propuestaDe(clave) {
    const [mid, i] = String(clave).split('|');
    const m = (estado.asistente || []).find(x => x.id === mid);
    const p = m && (m.propuestas || [])[Number(i)];
    return p ? { mid, indice: Number(i), p } : null;
  }

  function aplicarPropuesta(clave) {
    return unaVez('propuesta:' + clave, 1500, async () => {
      alDia();
      const x = propuestaDe(clave);
      if (!x || x.p.estado !== 'pendiente') return false;
      const p = x.p;
      let hecho;
      if (p.tipo === 'comida') {
        await operar('comida.crear', N.comidaDePropuesta(p));
        hecho = '«' + p.descripcion + '» apuntada · ' + N.miles(p.kcal) + ' kcal';
      } else if (p.tipo === 'rutina') {
        if (p.rutina_id && !(estado.rutinas || []).some(r => r.id === p.rutina_id)) {
          avisar('Esa rutina ya no existe'); return false;
        }
        await operar(p.rutina_id ? 'rutina.editar' : 'rutina.crear',
                     { id: p.rutina_id || p.nueva_id, nombre: p.nombre, maquinas: p.maquinas });
        hecho = 'Rutina «' + p.nombre + '» guardada';
      } else if (p.tipo === 'maquina') {
        if (!estado.maquinas.some(m => m.id === p.maquina_id)) { avisar('Esa máquina ya no está'); return false; }
        await operar('maquina.editar', Object.assign({ id: p.maquina_id }, p.cambios));
        hecho = '«' + p.nombre + '» cambiada';
      } else {
        return false;
      }
      await operar('asistente.propuesta', { id: x.mid, indice: x.indice, estado: 'aplicada' });
      vibrar(25);
      avisar(hecho);
      return true;
    })();
  }

  function descartarPropuesta(clave) {
    const x = propuestaDe(clave);
    if (!x || x.p.estado !== 'pendiente') return;
    operar('asistente.propuesta', { id: x.mid, indice: x.indice, estado: 'descartada' });
  }

  // ── Arranque ───────────────────────────────────────────────────────────────

  async function arrancar() {
    enlazar();
    let guardada = 'gym';
    try { guardada = localStorage.getItem('vista') || 'gym'; } catch (e) { /* nada */ }
    cambiarVista(['gym', 'comida', 'progreso', 'claude', 'ajustes'].indexOf(guardada) >= 0 ? guardada : 'gym');
    try { $('#cl-texto').value = localStorage.getItem(BORRADOR_CLAUDE) || ''; } catch (e) { /* nada */ }
    try { servidor = (await A.leer('estado')) || null; } catch (e) { servidor = null; }
    try { cola = await A.cola(); } catch (e) { cola = []; }
    rutinaActiva = leerRutinaActiva();
    recomponer();
    pintar();
    recuperarDescanso();
    await restaurarBorrador();
    await sincronizar();
    setInterval(() => {
      if (cola.some(c => !c.apartada) || !enLinea) sincronizar();
    }, 30000);
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/sw.js').catch(() => { /* sin service worker: sólo se pierde lo de sin red al recargar */ });
    }
  }

  window.RegistroApp = { estado: () => estado, cola: () => cola, sincronizar };
  arrancar();
})();
