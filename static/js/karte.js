/* Eigene Kartenanzeige ohne Bibliothek: Rasterkacheln (z. B. OpenStreetMap) auf <canvas>, Verschieben (Maus/Finger),
   Zoom (Mausrad, zwei Finger, Knöpfe). Benutzt von der Fahrer-Navigation (navi.js) und der Streckenansicht (strecke.js).

   var k = new AutivoKarte(canvas, 'https://tile.openstreetmap.org/{z}/{x}/{y}.png');
   k.ebene = function (ctx, bild, z) { ... bild([breite, laenge]) -> [x, y] in Bildschirm-Pixeln ... };
   k.mitte = [47.77, 10.61]; k.zoom = 15; k.planen();   oder   k.zeigen([[b, l], ...]);
   k.beimZiehen = function () { ... }  // z. B. „Karte folgt“ ausschalten
*/
(function () {
  'use strict';
  var KACHEL = 256;

  function welt(b, l, z) {
    var n = KACHEL * Math.pow(2, z), s = Math.sin(b * Math.PI / 180);
    return { x: (l + 180) / 360 * n, y: (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * n };
  }
  function geo(x, y, z) {
    var n = KACHEL * Math.pow(2, z);
    return [Math.atan(Math.sinh(Math.PI * (1 - 2 * y / n))) * 180 / Math.PI, x / n * 360 - 180];
  }

  function AutivoKarte(leinwand, kacheln) {
    var k = this;
    k.leinwand = leinwand; k.ctx = leinwand.getContext('2d'); k.url = kacheln;
    k.zoom = 15; k.min = 4; k.max = 19; k.mitte = null; k.versatzY = 0;
    k.ebene = null; k.beimZiehen = null;
    k._kacheln = {}; k._liste = []; k._geplant = false;
    k._zeiger = {}; k._ziehen = null; k._pinch = null;

    leinwand.addEventListener('pointerdown', function (e) {
      leinwand.setPointerCapture(e.pointerId);
      k._zeiger[e.pointerId] = [e.clientX, e.clientY];
      var ids = Object.keys(k._zeiger);
      if (ids.length === 1) k._ziehen = { x: e.clientX, y: e.clientY };
      if (ids.length === 2) {
        var a = k._zeiger[ids[0]], b = k._zeiger[ids[1]];
        k._pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]), z: k.zoom };
        k._ziehen = null;
      }
    });
    leinwand.addEventListener('pointermove', function (e) {
      if (!k._zeiger[e.pointerId] || !k.mitte) return;
      k._zeiger[e.pointerId] = [e.clientX, e.clientY];
      var ids = Object.keys(k._zeiger);
      if (k._pinch && ids.length === 2) {
        var a = k._zeiger[ids[0]], b = k._zeiger[ids[1]];
        k.setzeZoom(k._pinch.z + Math.round(Math.log(Math.hypot(a[0] - b[0], a[1] - b[1]) / k._pinch.d) / Math.LN2));
      } else if (k._ziehen) {
        var dx = e.clientX - k._ziehen.x, dy = e.clientY - k._ziehen.y;
        if (Math.abs(dx) + Math.abs(dy) < 4) return;
        if (k.beimZiehen) k.beimZiehen();
        var c = welt(k.mitte[0], k.mitte[1], k.zoom);
        k.mitte = geo(c.x - dx, c.y - dy, k.zoom);
        k._ziehen = { x: e.clientX, y: e.clientY };
        k.planen();
      }
    });
    function los(e) {
      delete k._zeiger[e.pointerId];
      if (Object.keys(k._zeiger).length < 2) k._pinch = null;
      if (!Object.keys(k._zeiger).length) k._ziehen = null;
    }
    leinwand.addEventListener('pointerup', los);
    leinwand.addEventListener('pointercancel', los);
    leinwand.addEventListener('wheel', function (e) { e.preventDefault(); k.setzeZoom(k.zoom + (e.deltaY < 0 ? 1 : -1)); }, { passive: false });
    window.addEventListener('resize', function () { k.planen(); });
  }

  AutivoKarte.welt = welt;
  AutivoKarte.geo = geo;

  AutivoKarte.prototype.setzeZoom = function (z) { this.zoom = Math.max(this.min, Math.min(this.max, z)); this.planen(); };

  AutivoKarte.prototype.planen = function () {
    var k = this;
    if (!k._geplant) { k._geplant = true; requestAnimationFrame(function () { k._geplant = false; k.zeichnen(); }); }
  };

  // Mitte, die den Punkt p bei aktuellem Versatz genau in die Bildmitte bringt (für „Karte folgt nicht mehr“)
  AutivoKarte.prototype.mitteOhneVersatz = function (p) {
    var c = welt(p[0], p[1], this.zoom);
    return geo(c.x, c.y + this.versatzY, this.zoom);
  };

  // Alle Punkte ins Bild bringen
  AutivoKarte.prototype.zeigen = function (punkte, rand) {
    if (!punkte.length) return;
    rand = rand || 40;
    var w = this.leinwand.clientWidth || 300, h = this.leinwand.clientHeight || 300;
    var bmin = 90, bmax = -90, lmin = 180, lmax = -180;
    punkte.forEach(function (p) {
      bmin = Math.min(bmin, p[0]); bmax = Math.max(bmax, p[0]); lmin = Math.min(lmin, p[1]); lmax = Math.max(lmax, p[1]);
    });
    var z = this.max;
    while (z > this.min) {
      var a = welt(bmax, lmin, z), b = welt(bmin, lmax, z);
      if (b.x - a.x <= w - 2 * rand && b.y - a.y <= h - 2 * rand) break;
      z--;
    }
    this.zoom = Math.min(z, 17);
    this.mitte = [(bmin + bmax) / 2, (lmin + lmax) / 2];
    this.versatzY = 0;
    this.planen();
  };

  AutivoKarte.prototype._kachel = function (z, x, y) {
    var s = z + '/' + x + '/' + y, k = this;
    if (!k._kacheln[s]) {
      var img = new Image();
      img.onload = function () { k.planen(); };
      img.src = k.url.replace('{z}', z).replace('{x}', x).replace('{y}', y).replace('{s}', 'a');
      k._kacheln[s] = img;
      k._liste.push(s);
      if (k._liste.length > 400) delete k._kacheln[k._liste.shift()];
    }
    return k._kacheln[s];
  };

  AutivoKarte.prototype.zeichnen = function () {
    var k = this, cv = k.leinwand, ctx = k.ctx;
    var w = cv.clientWidth, h = cv.clientHeight, dpr = window.devicePixelRatio || 1;
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
      cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = '#e8e4dc'; ctx.fillRect(0, 0, w, h);
    if (!k.mitte) return;
    var z = k.zoom, c = welt(k.mitte[0], k.mitte[1], z), n = Math.pow(2, z);
    var x0 = c.x - w / 2, y0 = c.y - h / 2 - k.versatzY;
    for (var tx = Math.floor(x0 / KACHEL); tx <= Math.floor((x0 + w) / KACHEL); tx++) {
      for (var ty = Math.floor(y0 / KACHEL); ty <= Math.floor((y0 + h) / KACHEL); ty++) {
        if (ty < 0 || ty >= n) continue;
        var img = k._kachel(z, ((tx % n) + n) % n, ty);
        if (img.complete && img.naturalWidth) ctx.drawImage(img, tx * KACHEL - x0, ty * KACHEL - y0, KACHEL, KACHEL);
      }
    }
    if (k.ebene) {
      k.ebene(ctx, function (p) { var q = welt(p[0], p[1], z); return [q.x - x0, q.y - y0]; }, z);
    }
  };

  // Hilfen für Ebenen
  AutivoKarte.linie = function (ctx, bild, punkte, von, bis, farbe, breite) {
    if (bis <= von) return;
    ctx.beginPath();
    for (var i = von; i <= bis; i++) { var q = bild(punkte[i]); if (i === von) ctx.moveTo(q[0], q[1]); else ctx.lineTo(q[0], q[1]); }
    ctx.strokeStyle = farbe; ctx.lineWidth = breite; ctx.lineJoin = 'round'; ctx.lineCap = 'round'; ctx.stroke();
  };
  AutivoKarte.marke = function (ctx, xy, text, farbe) {
    ctx.beginPath(); ctx.arc(xy[0], xy[1], 15, 0, 2 * Math.PI);
    ctx.fillStyle = farbe || '#b42318'; ctx.fill(); ctx.lineWidth = 3; ctx.strokeStyle = '#fff'; ctx.stroke();
    ctx.fillStyle = '#fff'; ctx.font = 'bold 14px system-ui, sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(text, xy[0], xy[1] + 1);
  };

  window.AutivoKarte = AutivoKarte;
})();
