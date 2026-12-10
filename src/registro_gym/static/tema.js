/* Va en <head> y antes de pintar: aplicar los colores después haría que la
   página parpadeara en los equivocados al abrirla.

   Lo elegido en este aparato (`colores`): «hub» (de fábrica: el juego que
   eligió el hub, recordado en `colores-hub` la última vez que hubo red), la
   clave de un juego del hub, o «claro», el de la app. Los bloques de cada
   juego los trae /colores.css, que el servidor lee del hub. */
(function () {
  var raiz = document.documentElement;
  var eleccion = 'hub', delHub = 'pizarra';
  try {
    eleccion = localStorage.getItem('colores') || '';
    delHub = localStorage.getItem('colores-hub') || 'pizarra';
    if (!eleccion) {
      // La 0.4 tenía «tema»: quien eligió «Claro» lo sigue teniendo.
      eleccion = localStorage.getItem('tema') === 'claro' ? 'claro' : 'hub';
      localStorage.setItem('colores', eleccion);
    }
  } catch (e) { eleccion = eleccion || 'hub'; /* sin almacenamiento: los del hub */ }
  raiz.setAttribute('data-colores', eleccion === 'hub' ? delHub : eleccion);
  var fondo = getComputedStyle(raiz).getPropertyValue('--lienzo').trim();
  var meta = document.querySelector('meta[name="theme-color"]');
  if (meta && fondo) meta.setAttribute('content', fondo);
})();
