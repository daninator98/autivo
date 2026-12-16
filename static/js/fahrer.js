/* Fahrer-App: laufende Uhr, Zeiterfassung mit Offline-Warteschlange, Kundensuche für Stopps, Stopps sortieren.
   Zeiten zählt immer der Server. Ohne Netz merkt sich die App die Handyzeit plus den Versatz zur Serverzeit
   und überträgt die Aktion, sobald wieder Netz da ist (der Server prüft sie und markiert sie als „ohne Netz“). */
(function () {
  'use strict';
  var SCHLUESSEL = 'autivo-fahrer-warteschlange';

  function csrf() {
    var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    if (m) return decodeURIComponent(m[1]);
    var f = document.querySelector('input[name=csrfmiddlewaretoken]');
    return f ? f.value : '';
  }
  function laden() { try { return JSON.parse(localStorage.getItem(SCHLUESSEL) || '[]'); } catch (e) { return []; } }
  function speichern(liste) { localStorage.setItem(SCHLUESSEL, JSON.stringify(liste)); }

  // --- Startseite: Uhr + Knöpfe ---------------------------------------------------------------------------
  var app = document.getElementById('fahrer-app');
  if (app && app.dataset.zeitUrl) {
    var versatz = Number(app.dataset.serverzeit) - Date.now();   // Serverzeit - Handyzeit
    var z = {
      laeuft: app.dataset.laeuft === '1', pause: app.dataset.pause === '1',
      beginn: app.dataset.beginn ? Date.parse(app.dataset.beginn) : null,
      pauseSeit: app.dataset.pauseSeit ? Date.parse(app.dataset.pauseSeit) : null,
      pausenSek: Number(app.dataset.pausenSek || 0)
    };
    var uhr = document.getElementById('fahrer-uhr'), status = document.getElementById('fahrer-status');
    var netz = document.getElementById('fahrer-netz');

    function jetzt() { return Date.now() + versatz; }
    function zeichnen() {
      document.querySelectorAll('[data-zeige]').forEach(function (k) {
        var w = k.dataset.zeige, an = false;
        if (w === 'aus') an = !z.laeuft;
        else if (w === 'an') an = z.laeuft;
        else if (w === 'arbeit') an = z.laeuft && !z.pause;
        else if (w === 'pause') an = z.laeuft && z.pause;
        k.hidden = !an;
      });
      if (status) status.textContent = z.pause ? 'Pause' : (z.laeuft ? 'Arbeitszeit läuft' : 'Nicht angemeldet');
      app.classList.toggle('in-pause', z.pause);
      if (netz) netz.hidden = laden().length === 0;
    }
    function ticken() {
      if (!uhr) return;
      if (!z.laeuft || !z.beginn) { uhr.textContent = '0:00:00'; return; }
      var pausen = z.pausenSek * 1000;
      if (z.pause && z.pauseSeit) pausen = pausen + Math.max(0, jetzt() - z.pauseSeit);
      var s = Math.max(0, Math.floor((jetzt() - z.beginn - pausen) / 1000));
      var h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, sek = s % 60;
      uhr.textContent = h + ':' + String(m).padStart(2, '0') + ':' + String(sek).padStart(2, '0');
    }
    function zustandUebernehmen(d) {
      versatz = d.serverzeit_ms - Date.now();
      z.laeuft = d.laeuft; z.pause = d.pause;
      z.beginn = d.beginn ? Date.parse(d.beginn) : null;
      z.pauseSeit = d.pause_seit ? Date.parse(d.pause_seit) : null;
      z.pausenSek = d.pausen_sek || 0;
      zeichnen(); ticken();
    }
    function lokal(aktion) {  // sofort anzeigen, auch ohne Netz
      var t = jetzt();
      if (aktion === 'beginnen') { z.laeuft = true; z.pause = false; z.beginn = t; z.pausenSek = 0; }
      else if (aktion === 'pause') { z.pause = true; z.pauseSeit = t; }
      else if (aktion === 'pause_ende') { if (z.pauseSeit) z.pausenSek += (t - z.pauseSeit) / 1000; z.pause = false; z.pauseSeit = null; }
      zeichnen(); ticken();
    }
    function senden(eintrag) {
      return fetch(app.dataset.zeitUrl, {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() }, body: JSON.stringify(eintrag)
      }).then(function (r) {
        if (r.status === 403 || r.redirected) { location.reload(); throw new Error('abgemeldet'); }
        return r.json();
      });
    }
    function abarbeiten() {
      var liste = laden();
      if (!liste.length || !navigator.onLine) { zeichnen(); return Promise.resolve(); }
      var e = liste[0];
      return senden(e).then(function (d) {
        speichern(laden().slice(1));
        if (d.zustand) zustandUebernehmen(d.zustand);
        if (!d.ok && d.fehler) alert('Nachtrag „' + e.aktion + '“: ' + d.fehler);
        return abarbeiten();
      }, function () { zeichnen(); });
    }

    document.querySelectorAll('#fahrer-zeit-form button[name=aktion]').forEach(function (k) {
      k.addEventListener('click', function (ev) {
        ev.preventDefault();
        var aktion = k.value;
        lokal(aktion);
        if (!navigator.onLine || laden().length) {
          var l = laden(); l.push({ aktion: aktion, offline_ms: Date.now(), versatz_ms: versatz }); speichern(l);
          zeichnen(); abarbeiten();
          return;
        }
        senden({ aktion: aktion }).then(function (d) {
          if (d.zustand) zustandUebernehmen(d.zustand);
          if (!d.ok && d.fehler) alert(d.fehler);
        }, function () {   // Netz weg: merken und später senden
          var l = laden(); l.push({ aktion: aktion, offline_ms: Date.now(), versatz_ms: versatz }); speichern(l);
          zeichnen();
        });
      });
    });
    // „Arbeit beenden“: erst ausstehende Nachträge senden, dann normal absenden (Zusammenfassung)
    document.querySelectorAll('button[value=beenden]').forEach(function (k) {
      k.form.addEventListener('submit', function (ev) {
        if (!laden().length) return;
        ev.preventDefault();
        if (!navigator.onLine) { alert('Ohne Netz – „Arbeit beenden“ bitte wiederholen, sobald wieder Netz da ist.'); return; }
        abarbeiten().then(function () { k.form.submit(); });
      });
    });
    window.addEventListener('online', abarbeiten);
    window.addEventListener('offline', zeichnen);
    zeichnen(); ticken(); setInterval(ticken, 1000); abarbeiten();
  }

  // --- Kundensuche für „Stopp hinzufügen“ ----------------------------------------------------------------
  var suche = document.getElementById('kunde-suche');
  if (suche) {
    var treffer = document.getElementById('kunde-treffer'), warte;
    suche.addEventListener('input', function () {
      clearTimeout(warte);
      warte = setTimeout(function () {
        var q = suche.value.trim();
        if (q.length < 2) { treffer.innerHTML = ''; return; }
        fetch(suche.dataset.url + '?q=' + encodeURIComponent(q), { credentials: 'same-origin' }).then(function (r) { return r.json(); })
          .then(function (d) {
            treffer.innerHTML = '';
            d.treffer.forEach(function (k) {
              var b = document.createElement('button');
              b.type = 'button'; b.className = 'btn kunde-knopf';
              var n = document.createElement('strong'); n.textContent = k.name;
              var o = document.createElement('span'); o.className = 'gedimmt'; o.textContent = k.ort;
              b.appendChild(n); b.appendChild(o);
              b.addEventListener('click', function () { document.getElementById('kunde-id').value = k.id; suche.form.submit(); });
              treffer.appendChild(b);
            });
            if (!d.treffer.length) treffer.textContent = 'Kein Kunde gefunden.';
          });
      }, 250);
    });
  }

  // --- Stopps sortieren: Drag & Drop (Maus) und ▲/▼ (Handy, Handschuhe) ------------------------------------
  var liste = document.getElementById('stoppliste');
  if (liste && liste.dataset.sortierbar) {
    var form = document.getElementById('reihenfolge-form'), gezogen = null;
    function senden() {
      document.getElementById('reihenfolge-ids').value =
        Array.prototype.map.call(liste.querySelectorAll('li[data-id]'), function (li) { return li.dataset.id; }).join(',');
      form.submit();
    }
    liste.addEventListener('dragstart', function (e) {
      gezogen = e.target.closest('li[draggable=true]');
      if (gezogen) { gezogen.classList.add('zieht'); e.dataTransfer.effectAllowed = 'move'; }
    });
    liste.addEventListener('dragover', function (e) {
      if (!gezogen) return;
      e.preventDefault();
      var ziel = e.target.closest('li[draggable=true]');
      if (!ziel || ziel === gezogen) return;
      var r = ziel.getBoundingClientRect();
      liste.insertBefore(gezogen, (e.clientY - r.top) > r.height / 2 ? ziel.nextSibling : ziel);
    });
    liste.addEventListener('dragend', function () {
      if (gezogen) { gezogen.classList.remove('zieht'); gezogen = null; senden(); }
    });
    liste.addEventListener('click', function (e) {
      var k = e.target.closest('[data-hoch],[data-runter]');
      if (!k) return;
      var li = k.closest('li');
      if (k.hasAttribute('data-hoch')) {
        var vor = li.previousElementSibling;
        if (vor && vor.getAttribute('draggable') === 'true') liste.insertBefore(li, vor); else return;
      } else {
        var nach = li.nextElementSibling;
        if (nach) liste.insertBefore(nach, li); else return;
      }
      senden();
    });
  }
})();
