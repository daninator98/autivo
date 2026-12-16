/* Fahrer-Navigation: eigene Karte (OpenStreetMap-Kacheln auf <canvas>), Route + deutsche Abbiegehinweise vom Server
   (OpenRouteService), Sprachansagen (speechSynthesis), Neuberechnung beim Verlassen der Route, Ankunft beim Ziel und
   GPS-Spur während der laufenden Fahrt (gepuffert in localStorage, alle 30 s an den Server). Keine fremde Bibliothek. */
(function () {
  'use strict';
  var D = JSON.parse(document.getElementById('navi-daten').textContent);
  function $(id) { return document.getElementById(id); }

  var karte = new window.AutivoKarte($('navi-karte'), D.kacheln), folgen = true;
  karte.zoom = 17;
  var pos = null, genau = 0, kurs = null, tempo = 0;
  var route = null, idx = 0, abstand = 0, abseits = 0, rest = 0, routeNr = 0;
  var letzteAnfrage = 0, anfrageLaeuft = false, angekommen = false;
  var angesagt = {}, ton = localStorage.getItem('navi-ton') !== '0';
  var gestartet = false;
  var SPUR = 'navi-spur:' + D.spur, puffer = [], sendet = false;
  try { puffer = JSON.parse(localStorage.getItem(SPUR) || '[]'); } catch (e) { puffer = []; }

  // ORS-Schritttypen -> Pfeil
  var PFEILE = ['↰', '↱', '↰', '↱', '↖', '↗', '⬆', '⟳', '⟳', '↶', '🏁', '⬆', '↖', '↗'];

  function csrf() {
    var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    if (m) return decodeURIComponent(m[1]);
    var f = document.querySelector('input[name=csrfmiddlewaretoken]');
    return f ? f.value : '';
  }
  function senden_json(url, daten, keepalive) {
    return fetch(url, { method: 'POST', credentials: 'same-origin', keepalive: !!keepalive,
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() }, body: JSON.stringify(daten) });
  }

  // --- Geometrie ---------------------------------------------------------------------------------------------
  function meter(a, b) {  // Luftlinie (Haversine)
    var r = 6371000, p1 = a[0] * Math.PI / 180, p2 = b[0] * Math.PI / 180;
    var dp = p2 - p1, dl = (b[1] - a[1]) * Math.PI / 180;
    var h = Math.sin(dp / 2) * Math.sin(dp / 2) + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) * Math.sin(dl / 2);
    return 2 * r * Math.asin(Math.min(1, Math.sqrt(h)));
  }
  function peilung(a, b) {
    var p1 = a[0] * Math.PI / 180, p2 = b[0] * Math.PI / 180, dl = (b[1] - a[1]) * Math.PI / 180;
    var y = Math.sin(dl) * Math.cos(p2), x = Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl);
    return (Math.atan2(y, x) * 180 / Math.PI + 360) % 360;
  }
  // Abstand Punkt p zur Strecke a-b in Metern + Anteil t (lokal eben gerechnet)
  function zurStrecke(p, a, b) {
    var k = Math.cos(p[0] * Math.PI / 180) * 111320, m = 110540;
    var ax = (a[1] - p[1]) * k, ay = (a[0] - p[0]) * m, bx = (b[1] - p[1]) * k, by = (b[0] - p[0]) * m;
    var dx = bx - ax, dy = by - ay, l2 = dx * dx + dy * dy;
    var t = l2 ? Math.max(0, Math.min(1, -(ax * dx + ay * dy) / l2)) : 0;
    var x = ax + t * dx, y = ay + t * dy;
    return { d: Math.sqrt(x * x + y * y), t: t };
  }

  // --- Karte -------------------------------------------------------------------------------------------------
  var K = window.AutivoKarte;
  function planen() {
    karte.versatzY = folgen && pos ? karte.leinwand.clientHeight * 0.18 : 0;  // beim Folgen: Standort etwas unter der Mitte
    if (folgen && pos) karte.mitte = pos;
    karte.planen();
  }
  karte.ebene = function (ctx, bild, z) {
    if (route) {
      var pk = route.punkte;
      K.linie(ctx, bild, pk, 0, pk.length - 1, '#ffffff', 11);
      K.linie(ctx, bild, pk, 0, idx, '#9aa4b1', 7);             // schon gefahren
      K.linie(ctx, bild, pk, idx, pk.length - 1, '#1f5fae', 7);  // noch zu fahren
      K.marke(ctx, bild(route.ziel.punkt), route.ziel.nr ? String(route.ziel.nr) : '⌂');
    }
    if (!pos) return;
    var p = bild(pos), mpp = 156543.03 * Math.cos(pos[0] * Math.PI / 180) / Math.pow(2, z);
    if (genau && genau / mpp > 14) {
      ctx.beginPath(); ctx.arc(p[0], p[1], genau / mpp, 0, 2 * Math.PI);
      ctx.fillStyle = 'rgba(31,95,174,.12)'; ctx.fill();
    }
    ctx.save(); ctx.translate(p[0], p[1]);
    if (kurs !== null) {
      ctx.rotate(kurs * Math.PI / 180);
      ctx.beginPath(); ctx.moveTo(0, -18); ctx.lineTo(12, 12); ctx.lineTo(0, 6); ctx.lineTo(-12, 12); ctx.closePath();
    } else {
      ctx.beginPath(); ctx.arc(0, 0, 10, 0, 2 * Math.PI);
    }
    ctx.fillStyle = '#1f5fae'; ctx.fill(); ctx.lineWidth = 3; ctx.strokeStyle = '#fff'; ctx.stroke();
    ctx.restore();
  };
  karte.beimZiehen = function () {
    if (!folgen) return;
    if (pos) karte.mitte = karte.mitteOhneVersatz(pos);
    folgen = false; karte.versatzY = 0; $('navi-folgen').classList.add('aktiv');
  };
  $('navi-plus').addEventListener('click', function () { karte.setzeZoom(karte.zoom + 1); });
  $('navi-minus').addEventListener('click', function () { karte.setzeZoom(karte.zoom - 1); });
  $('navi-folgen').addEventListener('click', function () {
    folgen = true; $('navi-folgen').classList.remove('aktiv');
    if (karte.zoom < 15) karte.zoom = 17;
    planen();
  });
  function tonAnzeigen() { $('navi-ton').textContent = ton ? '🔊' : '🔇'; }
  $('navi-ton').addEventListener('click', function () {
    ton = !ton; localStorage.setItem('navi-ton', ton ? '1' : '0'); tonAnzeigen();
    if (!ton && window.speechSynthesis) speechSynthesis.cancel();
  });
  tonAnzeigen();

  // --- Sprache -----------------------------------------------------------------------------------------------
  var stimme = null;
  function stimmeWaehlen() {
    if (!window.speechSynthesis) return;
    var alle = speechSynthesis.getVoices();
    stimme = alle.filter(function (v) { return /^de(-|_|$)/i.test(v.lang); })[0] || null;
  }
  if (window.speechSynthesis) { stimmeWaehlen(); speechSynthesis.onvoiceschanged = stimmeWaehlen; }
  function sprechen(text, sofort) {  // sofort = laufende Ansage abbrechen (Abbiegen jetzt)
    if (!ton || !window.speechSynthesis || !text) return;
    var u = new SpeechSynthesisUtterance(text);
    u.lang = 'de-DE'; if (stimme) u.voice = stimme;
    if (sofort) speechSynthesis.cancel();
    speechSynthesis.speak(u);
  }
  function entfernungText(m, ansage) {
    if (m >= 1000) {
      var km = (Math.round(m / 100) / 10).toString().replace('.', ',');
      return ansage ? km + ' Kilometern' : km + ' km';
    }
    var r = m > 300 ? Math.round(m / 100) * 100 : Math.max(10, Math.round(m / 10) * 10);
    return ansage ? r + ' Metern' : r + ' m';
  }

  // --- Route ---------------------------------------------------------------------------------------------------
  function meldung(text, fehler) {
    $('navi-pfeil').textContent = fehler ? '⚠' : 'ℹ';
    $('navi-dist').textContent = fehler ? 'Hinweis' : '';
    $('navi-text').textContent = text;
    $('navi-banner').classList.toggle('fehler', !!fehler);
  }

  function routeHolen(neu) {
    if (!pos || anfrageLaeuft) return;
    anfrageLaeuft = true; letzteAnfrage = Date.now();
    if (neu) { meldung('Route wird neu berechnet …'); sprechen('Route wird neu berechnet.'); }
    senden_json(D.route, { breite: pos[0], laenge: pos[1] }).then(function (r) { return r.json(); }).then(function (d) {
      if (!d.ok) { meldung(d.fehler || 'Keine Route.', true); return; }
      if (!route || !route.ziel || route.ziel.adresse !== d.ziel.adresse) {
        sprechen((d.ziel.stopp ? 'Route zu ' + d.ziel.name : 'Rückfahrt zur Firma') + '. ' + entfernungText(d.meter, false).replace(' km', ' Kilometer').replace(' m', ' Meter') + '.');
      }
      setzeRoute(d);
    }).catch(function () {
      meldung('Keine Verbindung – die Route kommt, sobald wieder Netz da ist.', true);
    }).then(function () { anfrageLaeuft = false; });
  }

  function setzeRoute(d) {
    var kum = [0];
    for (var i = 1; i < d.punkte.length; i++) kum.push(kum[i - 1] + meter(d.punkte[i - 1], d.punkte[i]));
    d.kum = kum;
    route = d; idx = 0; abseits = 0; angekommen = false; routeNr++;
    angesagt = {};
    $('navi-banner').classList.remove('fehler');
    $('navi-ziel-name').textContent = d.ziel.name;
    $('navi-nr').textContent = d.ziel.nr ? d.ziel.nr : '⌂';
    var stopp = D.stopps.filter(function (s) { return s.id === d.ziel.stopp; })[0];
    var link = $('navi-abhaken');
    if (stopp) { link.href = stopp.url; link.textContent = '✅ Angekommen'; } else { link.href = D.fahrt + '#ende'; link.textContent = '■ Fahrt beenden'; }
    fortschritt();
  }

  function fortschritt() {
    if (!route || !pos) { planen(); return; }
    var pk = route.punkte, best = null, von = Math.max(0, idx - 3), bis = Math.min(pk.length - 2, idx + 120);
    if (abseits >= 2) { von = 0; bis = pk.length - 2; }
    for (var i = von; i <= bis; i++) {
      var r = zurStrecke(pos, pk[i], pk[i + 1]);
      if (!best || r.d < best.d) best = { i: i, d: r.d, t: r.t };
    }
    if (!best) { best = { i: 0, d: meter(pos, pk[0]), t: 0 }; }
    idx = best.i; abstand = best.d;
    var hier = route.kum[idx] + (route.kum[idx + 1] !== undefined ? (route.kum[idx + 1] - route.kum[idx]) * best.t : 0);
    rest = Math.max(0, route.kum[route.kum.length - 1] - hier);

    // Ankunft
    var zumZiel = meter(pos, route.ziel.punkt);
    if (!angekommen && (zumZiel < 60 || (rest < 40 && zumZiel < 150))) {
      angekommen = true;
      $('navi-pfeil').textContent = '🏁';
      $('navi-dist').textContent = 'Angekommen';
      $('navi-text').textContent = route.ziel.name;
      $('navi-abhaken').classList.add('blinken');
      sprechen(route.ziel.stopp ? 'Sie haben Ihr Ziel erreicht: ' + route.ziel.name + '.' : 'Zurück in der Firma. Bitte die Fahrt beenden.', true);
      infoZeigen();
      planen();
      return;
    }
    if (angekommen) { infoZeigen(); planen(); return; }

    // Von der Route abgekommen? -> neu berechnen (höchstens alle 15 s)
    if (abstand > Math.max(45, Math.min(genau, 80))) abseits++; else abseits = 0;
    if (abseits >= 3 && Date.now() - letzteAnfrage > 15000) { routeHolen(true); }

    // Nächstes Manöver
    var schritt = null, si = -1;
    for (var k = 0; k < route.schritte.length; k++) {
      if (route.schritte[k].ab > idx && route.schritte[k].typ !== 10) { schritt = route.schritte[k]; si = k; break; }
    }
    if (schritt) {
      var bis_m = Math.max(0, route.kum[schritt.ab] - hier);
      $('navi-pfeil').textContent = PFEILE[schritt.typ] || '⬆';
      $('navi-dist').textContent = entfernungText(bis_m, false);
      $('navi-text').textContent = schritt.text;
      var schl = routeNr + ':' + si, fern = Math.min(1000, Math.max(300, tempo * 15)), nah = Math.max(40, tempo * 5);
      if (bis_m <= fern && bis_m > nah + 80 && !angesagt[schl + 'f']) {
        angesagt[schl + 'f'] = 1;
        sprechen('In ' + entfernungText(bis_m, true) + ': ' + schritt.text);
      } else if (bis_m <= nah && !angesagt[schl + 'n']) {
        angesagt[schl + 'n'] = angesagt[schl + 'f'] = 1;
        sprechen(schritt.text, true);
      }
    } else {
      $('navi-pfeil').textContent = '🏁';
      $('navi-dist').textContent = entfernungText(rest, false);
      $('navi-text').textContent = 'Ziel: ' + route.ziel.name;
    }
    infoZeigen();
    planen();
  }

  function infoZeigen() {
    if (!route) return;
    var sek = route.meter ? route.sekunden * rest / route.meter : 0;
    var an = new Date(Date.now() + sek * 1000);
    $('navi-ziel-info').textContent = route.ziel.adresse + ' · noch ' + entfernungText(rest, false) + ' · an ' +
      ('0' + an.getHours()).slice(-2) + ':' + ('0' + an.getMinutes()).slice(-2) + ' Uhr';
  }

  // --- GPS ----------------------------------------------------------------------------------------------------
  function neuePosition(p) {
    var c = p.coords, neu = [c.latitude, c.longitude];
    if (c.heading !== null && !isNaN(c.heading) && (c.speed || 0) > 1.5) kurs = c.heading;
    else if (pos && meter(pos, neu) > 10) kurs = peilung(pos, neu);
    tempo = c.speed || 0; genau = c.accuracy || 0; pos = neu;
    spurMerken(p);
    if (!karte.mitte) karte.mitte = pos;
    if (!route) {
      if (!anfrageLaeuft && Date.now() - letzteAnfrage > 20000) routeHolen(false);
      planen();
    } else {
      fortschritt();
    }
  }
  function gpsFehler(e) {
    meldung(e && e.code === 1 ? 'Ortung nicht erlaubt – bitte in den Einstellungen des Handys die Standortfreigabe erlauben.'
      : 'Kein GPS-Empfang …', true);
  }

  // --- GPS-Spur (nur laufende Fahrt, nur wenn eingeschaltet) -------------------------------------------------
  function spurMerken(p) {
    if (!D.aufzeichnen) return;
    var c = p.coords;
    if (!c || c.accuracy > 80) return;
    var l = puffer[puffer.length - 1], b = Math.round(c.latitude * 1e6) / 1e6, g = Math.round(c.longitude * 1e6) / 1e6;
    if (l && p.timestamp - l.t < 10000 && meter([l.b, l.l], [b, g]) < 25) return;
    puffer.push({ t: Math.round(p.timestamp), b: b, l: g, g: Math.round(c.accuracy) });
    if (puffer.length > 6000) puffer.splice(0, puffer.length - 6000);
    try { localStorage.setItem(SPUR, JSON.stringify(puffer)); } catch (e) { /* Speicher voll – Punkte bleiben im Speicher */ }
  }
  function spurSenden(beimVerlassen) {
    if (!D.aufzeichnen || !puffer.length || sendet) return;
    var teil = puffer.slice(0, 500);
    sendet = true;
    senden_json(D.spur, { punkte: teil }, beimVerlassen).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    }).then(function (d) {
      puffer.splice(0, teil.length);
      try { localStorage.setItem(SPUR, JSON.stringify(puffer)); } catch (e) { /* egal */ }
      if (d.km && $('navi-km')) $('navi-km').textContent = d.km.replace('.', ',');
    }).catch(function () { /* offline – später erneut */ }).then(function () { sendet = false; });
  }
  setInterval(spurSenden, 30000);

  // --- Bildschirm anlassen + Start -----------------------------------------------------------------------------
  var sperre = null;
  function wachHalten() {
    if (!('wakeLock' in navigator)) return;
    navigator.wakeLock.request('screen').then(function (s) { sperre = s; }).catch(function () { sperre = null; });
  }
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible') { if (gestartet) wachHalten(); } else { spurSenden(true); }
  });
  window.addEventListener('pagehide', function () { spurSenden(true); });
  document.addEventListener('click', function (e) {  // vor dem Wechsel zum Stopp: Spur noch schicken
    if (e.target.closest && e.target.closest('.navi-aktionen a')) spurSenden(true);
  });

  var offen = D.stopps.filter(function (s) { return !s.erledigt; });
  $('navi-start-titel').textContent = offen.length ? '🧭 Weiter zu Stopp ' + offen[0].nr + ': ' + offen[0].name : '🧭 Rückfahrt zur Firma';

  $('navi-los').addEventListener('click', function () {
    $('navi-start').hidden = true;
    gestartet = true;
    wachHalten();
    sprechen('Navigation gestartet.');
    if (!navigator.geolocation) { gpsFehler(); return; }
    navigator.geolocation.watchPosition(neuePosition, gpsFehler, { enableHighAccuracy: true, maximumAge: 2000, timeout: 30000 });
    spurSenden();
  });
  planen();
})();
