/* Unterschriftenfeld: <canvas class="unterschrift-feld" data-ziel="id-des-hidden-feldes">, Knopf [data-unterschrift-weg].
   Beim Absenden des Formulars landet das Bild als data:image/png im versteckten Feld (leer, wenn nicht unterschrieben). */
(function () {
  document.querySelectorAll('canvas.unterschrift-feld[data-ziel]').forEach(function (c) {
    var ctx = c.getContext('2d'), leer = true, malt = false, form = c.closest('form');
    function groesse() {               // Auflösung an die angezeigte Breite anpassen (scharf auf Tablet/Handy)
      var r = c.getBoundingClientRect(), f = window.devicePixelRatio || 1;
      if (!r.width) return;
      c.width = Math.round(r.width * f); c.height = Math.round(r.height * f);
      ctx.lineWidth = 2.5 * f; ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.strokeStyle = '#111'; leer = true;
    }
    groesse();
    window.addEventListener('resize', function () { if (leer) groesse(); });
    function punkt(e) { var r = c.getBoundingClientRect(); return [(e.clientX - r.left) * c.width / r.width, (e.clientY - r.top) * c.height / r.height]; }
    c.addEventListener('pointerdown', function (e) { malt = true; leer = false; c.setPointerCapture(e.pointerId); var p = punkt(e); ctx.beginPath(); ctx.moveTo(p[0], p[1]); ctx.lineTo(p[0] + 0.1, p[1]); ctx.stroke(); e.preventDefault(); });
    c.addEventListener('pointermove', function (e) { if (!malt) return; var p = punkt(e); ctx.lineTo(p[0], p[1]); ctx.stroke(); e.preventDefault(); });
    ['pointerup', 'pointercancel'].forEach(function (n) { c.addEventListener(n, function () { malt = false; }); });
    var weg = form && form.querySelector('[data-unterschrift-weg]');
    if (weg) weg.addEventListener('click', function () { ctx.clearRect(0, 0, c.width, c.height); leer = true; });
    if (form) form.addEventListener('submit', function (e) {
      if (leer) { e.preventDefault(); alert('Bitte im Feld unterschreiben.'); return; }
      document.getElementById(c.dataset.ziel).value = c.toDataURL('image/png');
    });
  });
})();
