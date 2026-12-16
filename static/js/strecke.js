/* Streckenansicht (App Mitarbeiter): aufgezeichnete GPS-Spur einer Fahrt mit Stopps, Start und Ziel. */
(function () {
  'use strict';
  var D = JSON.parse(document.getElementById('strecke-daten').textContent);
  var K = window.AutivoKarte, karte = new K(document.getElementById('strecke-karte'), D.kacheln);
  var spur = D.spur.map(function (p) { return [p[0], p[1]]; });
  var alle = spur.slice();
  D.stopps.forEach(function (s) { if (s.punkt) alle.push(s.punkt); });
  if (D.start) alle.push(D.start);

  karte.ebene = function (ctx, bild) {
    if (spur.length > 1) {
      K.linie(ctx, bild, spur, 0, spur.length - 1, '#ffffff', 9);
      K.linie(ctx, bild, spur, 0, spur.length - 1, '#1f5fae', 5);
    }
    if (D.start) K.marke(ctx, bild(D.start), '⌂', '#1d7a46');
    D.stopps.forEach(function (s) {
      if (s.punkt) K.marke(ctx, bild(s.punkt), String(s.nr), s.erledigt ? '#b42318' : '#8a94a3');
    });
    if (spur.length) {  // Anfang/Ende der Aufzeichnung
      [[spur[0], '#1d7a46'], [spur[spur.length - 1], '#174a88']].forEach(function (e) {
        var q = bild(e[0]);
        ctx.beginPath(); ctx.arc(q[0], q[1], 6, 0, 2 * Math.PI);
        ctx.fillStyle = e[1]; ctx.fill(); ctx.lineWidth = 2; ctx.strokeStyle = '#fff'; ctx.stroke();
      });
    }
  };
  function alles() {
    if (alle.length) karte.zeigen(alle, 40);
    else { karte.mitte = [51.16, 10.45]; karte.zoom = 6; karte.planen(); }
  }
  document.getElementById('strecke-alles').addEventListener('click', alles);
  document.getElementById('strecke-plus').addEventListener('click', function () { karte.setzeZoom(karte.zoom + 1); });
  document.getElementById('strecke-minus').addEventListener('click', function () { karte.setzeZoom(karte.zoom - 1); });
  alles();
})();
