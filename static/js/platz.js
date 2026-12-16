/* Belegerfassung: Kunden-Tabs, Positionstabelle wie ein Formular, alles per Tastatur.
 * Jede Zelle wird sofort gespeichert (JSON an belege/platz/<id>/…), Summen kommen live vom Server.
 * Interne Spalten (EK, Marge, Rohertrag, Lieferant) liefert der Server nur ohne Kundenansicht.
 */
(function () {
  "use strict";
  var wurzel = document.getElementById("platz");
  if (!wurzel) return;
  var ds = wurzel.dataset;

  // ---------- Hilfen ----------
  function csrf() {
    var f = document.querySelector("input[name=csrfmiddlewaretoken]");
    return f ? f.value : "";
  }
  function senden(url, daten) {
    return fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf(), "X-Requested-With": "fetch" },
      body: JSON.stringify(daten || {})
    }).then(antwort);
  }
  function holen(url) {
    return fetch(url, { credentials: "same-origin", headers: { "X-Requested-With": "fetch" } }).then(antwort);
  }
  function antwort(r) {
    return r.json().catch(function () { return { ok: false, fehler: "Unerwartete Antwort (" + r.status + ")." }; })
      .then(function (j) { if (!j.ok) { var f = new Error(j.fehler || "Fehler"); f.daten = j; throw f; } return j; });
  }
  var meldeTimer;
  function melden(text, art) {
    var m = document.getElementById("platz-meldung");
    if (!m || !text) return;
    m.textContent = text;
    m.className = "platz-meldung " + (art || "ok");
    m.hidden = false;
    clearTimeout(meldeTimer);
    meldeTimer = setTimeout(function () { m.hidden = true; }, art === "fehler" ? 6000 : 3000);
  }
  function el(tag, attrs, text) {
    var e = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) {
      if (k === "class") e.className = attrs[k]; else if (k === "style") e.style.cssText = attrs[k]; else e.setAttribute(k, attrs[k]);
    });
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }

  // ---------- Dialoge ----------
  var dlg = document.getElementById("platz-dialog");
  function dialog(titel, inhalt, aufZu) {
    document.getElementById("platz-dialog-titel").textContent = titel;
    var box = document.getElementById("platz-dialog-inhalt");
    box.innerHTML = "";
    box.appendChild(inhalt);
    dlg.onclose = function () { if (aufZu) aufZu(); tabelleFokus(); };
    if (!dlg.open) dlg.showModal();
  }
  function frage(text) {
    return new Promise(function (ok) {
      var div = el("div");
      div.appendChild(el("p", null, text));
      var ja = el("button", { type: "button", class: "pk primaer" }, "Ja (Enter)");
      var nein = el("button", { type: "button", class: "pk" }, "Nein");
      var antw = false;
      ja.onclick = function () { antw = true; dlg.close(); };
      nein.onclick = function () { dlg.close(); };
      div.appendChild(ja); div.appendChild(document.createTextNode(" ")); div.appendChild(nein);
      dialog("Bitte bestätigen", div, function () { ok(antw); });
      ja.focus();
    });
  }
  // Liste mit Pfeiltasten + Enter (Artikel-Auswahl, Kundenauswahl, Verarbeiten)
  function auswahlListe(liste, eintraege, beiWahl) {
    liste.innerHTML = "";
    eintraege.forEach(function (e, i) {
      var b = el("button", { type: "button", class: "platz-auswahl", role: "option" });
      if (typeof e.html === "string") b.innerHTML = e.html; else b.textContent = e.text;
      b.onclick = function () { beiWahl(e); };
      b.onkeydown = function (ev) {
        if (ev.key === "ArrowDown" && b.nextSibling) { ev.preventDefault(); b.nextSibling.focus(); }
        else if (ev.key === "ArrowUp") { ev.preventDefault(); (b.previousSibling || liste.previousElementSibling || b).focus(); }
      };
      liste.appendChild(b);
    });
  }
  function esc(t) { return String(t == null ? "" : t).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }

  // ---------- Kundenauswahl (F1) ----------
  function kundenauswahl(modus) {
    var div = el("div");
    var q = el("input", { type: "search", placeholder: "Kundennummer, Name, Ort, Telefon …", autocomplete: "off", class: "platz-dialog-suche" });
    var liste = el("div", { class: "platz-auswahl-liste", role: "listbox" });
    div.appendChild(q); div.appendChild(liste);
    if (modus !== "aendern") {
      var lauf = el("a", { class: "pk", href: ds.urlLaufkunde }, "👤 Ohne Kundenkonto (Laufkunde)");
      div.appendChild(el("p")).appendChild(lauf);
    }
    kundenSucheVerbinden(q, liste, function (k) {
      if (modus === "aendern") {
        senden(ds.urlKunde, { kunde: k.pk }).then(function (j) { location.href = j.url; }).catch(function (e) { melden(e.message, "fehler"); });
      } else { location.href = k.url; }
    });
    dialog(modus === "aendern" ? "Beleg auf anderen Kunden umschreiben" : "Kunde öffnen", div);
    q.focus();
  }
  function kundenSucheVerbinden(q, liste, beiWahl) {
    var t;
    q.addEventListener("input", function () {
      clearTimeout(t);
      t = setTimeout(function () {
        if (!q.value.trim()) { liste.innerHTML = ""; return; }
        holen(ds.kundensuche + "?q=" + encodeURIComponent(q.value.trim())).catch(function () { return { treffer: [] }; }).then(function (j) {
          auswahlListe(liste, (j.treffer || []).map(function (k) {
            return { pk: k.pk, url: k.url, html: "<strong>" + esc(k.nummer) + "</strong> " + esc(k.name) + " <span class='gedimmt'>" + esc(k.ort) + "</span>" };
          }), beiWahl);
        });
      }, 180);
    });
    q.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown" && liste.firstChild) { e.preventDefault(); liste.firstChild.focus(); }
      if (e.key === "Enter" && liste.firstChild) { e.preventDefault(); liste.firstChild.click(); }
    });
  }
  var leerSuche = document.getElementById("platz-kunde-q");
  if (leerSuche) kundenSucheVerbinden(leerSuche, document.getElementById("platz-kunde-treffer"), function (k) { location.href = k.url; });

  // ---------- Globale Tasten (auch ohne Beleg) ----------
  var tabs = Array.prototype.slice.call(document.querySelectorAll("[data-kundentab]"));
  function tabWechsel(schritt) {
    if (!tabs.length) return;
    var i = tabs.findIndex(function (t) { return t.classList.contains("aktiv"); });
    var n = tabs[(i + schritt + tabs.length) % tabs.length];
    if (n) location.href = n.href;
  }
  function registerWechsel(nr) {
    var r = document.querySelector('[data-register="' + nr + '"]');
    if (r) location.href = r.href;
  }
  function registerSchritt(schritt) {
    var alle = Array.prototype.slice.call(document.querySelectorAll("[data-register]"));
    var i = alle.findIndex(function (a) { return a.classList.contains("aktiv"); });
    var n = alle[(i + schritt + alle.length) % alle.length];
    if (n) location.href = n.href;
  }
  document.addEventListener("keydown", function (e) {
    if (dlg.open) return;
    var k = e.key;
    if (k === "F1" && !e.ctrlKey && !e.altKey) { e.preventDefault(); kundenauswahl(); return; }
    if (k === "F5" && !e.ctrlKey && !e.altKey && !e.shiftKey) { e.preventDefault(); location.href = ds.urlArtikel; return; }
    if (k === "F6" && !e.ctrlKey && !e.altKey && !e.shiftKey) { e.preventDefault(); verfuegbarkeit(); return; }
    if ((e.ctrlKey && k === "Tab") || (e.altKey && k === "PageDown")) { e.preventDefault(); tabWechsel(e.shiftKey && e.ctrlKey ? -1 : 1); return; }
    if (e.altKey && k === "PageUp") { e.preventDefault(); tabWechsel(-1); return; }
    if ((e.ctrlKey && (k === "w" || k === "W")) || (e.altKey && (k === "w" || k === "W"))) {
      var f = document.getElementById("tab-schliessen");
      if (f) { e.preventDefault(); f.submit(); }
      return;
    }
    if (e.altKey && !e.ctrlKey && /^[1-7]$/.test(k)) { e.preventDefault(); registerWechsel(k); return; }
    if (e.ctrlKey && (k === "PageDown" || k === "PageUp")) { e.preventDefault(); registerSchritt(k === "PageDown" ? 1 : -1); return; }
  }, true);
  document.querySelectorAll('[data-aktion="kundenauswahl"]').forEach(function (b) {
    b.addEventListener("click", function (e) { e.preventDefault(); kundenauswahl(); });
  });

  // Wunschtour, Beleg-Wahl, Kopf-Felder
  var tour = document.getElementById("platz-tour");
  if (tour) tour.addEventListener("change", function () {
    var fd = new FormData(); fd.append("tour", tour.value); fd.append("csrfmiddlewaretoken", csrf());
    fetch(tour.dataset.url, { method: "POST", body: fd, credentials: "same-origin" }).then(antwort)
      .then(function (j) { melden(j.meldung); }).catch(function (e) { melden(e.message, "fehler"); });
  });
  var wahl = document.getElementById("platz-beleg-wahl");
  if (wahl) wahl.addEventListener("change", function () {
    if (wahl.value) location.href = "?reg=" + new URLSearchParams(location.search).get("reg") + "&beleg=" + wahl.value;
  });

  var start = document.getElementById("platz-start");
  if (!start || !ds.beleg) {
    document.querySelectorAll('[data-aktion="hilfe"]').forEach(function (b) { b.onclick = hilfe; });
    return;
  }

  // =================================================================================================
  // Positionstabelle
  // =================================================================================================
  var daten = JSON.parse(start.textContent);
  var entwurf = ds.entwurf === "1";
  var tabelle = document.getElementById("platz-tabelle");
  var tbody = document.getElementById("platz-zeilen");
  var MIN_ZEILEN = 25;

  var SPALTEN = [
    { k: "pos", t: "Pos.", b: 74 },
    { k: "artikelnummer", t: "Artikelnummer", b: 120 },
    { k: "hersteller", t: "Hersteller", b: 92 },
    { k: "bezeichnung", t: "Beschreibung", b: 300 },
    { k: "lp", t: "LP (netto)", b: 78, z: 1 },
    { k: "rabatt", t: "Rabatt", b: 66, z: 1 },
    { k: "menge", t: "Menge", b: 58, z: 1, fett: 1 },
    { k: "aktion", t: "Aktion", b: 104 },
    { k: "status", t: "Status", b: 110 },
    { k: "bestand", t: "Bestand", b: 74, z: 1 },
    { k: "ep_netto", t: "EP (netto)", b: 78, z: 1 },
    { k: "ep_brutto", t: "EP (brutto)", b: 80, z: 1, farbe: "orange" },
    { k: "preis_brutto", t: "Preis (brutto)", b: 88, z: 1, farbe: "orange" },
    { k: "marge", t: "Marge", b: 66, z: 1, intern: 1 },
    { k: "rohertrag", t: "Rohertrag", b: 74, z: 1, intern: 1 },
    { k: "ek", t: "EK", b: 66, z: 1, intern: 1, farbe: "blau" },
    { k: "lieferant", t: "Lieferant", b: 150, intern: 1 },
    { k: "kommission", t: "Auftragskommission", b: 160 }
  ].filter(function (s) { return daten.intern || !s.intern; });
  var IDX = {}; SPALTEN.forEach(function (s, i) { IDX[s.k] = i; });

  var BEARBEITBAR = ["bezeichnung", "rabatt", "menge", "aktion", "ep_netto", "ep_brutto", "preis_brutto", "ek", "kommission"];
  var LEER_BEARBEITBAR = ["pos", "artikelnummer", "bezeichnung", "menge"];

  var aktiv = { z: 0, s: IDX.artikelnummer };
  var anker = null;               // Startzeile für Shift-Markierung
  var markiert = new Set();       // Anzeige-Indizes
  var einfuegNach = null;         // Pos-Nummer, hinter der eine leere Zeile eingeschoben ist
  var puffer = {};                // Eingaben in leeren Zeilen: {index: {art, menge}}
  var editor = null;              // {z, s, input, start}
  var anzeige = [];               // [{zeile}|{leer, nach}]
  var wartet = false;             // Speichern läuft: Tasten puffern, danach abspielen
  var warteschlange = [];

  // ----- Spaltenbreiten (Maus, gespeichert) -----
  var BREITEN_KEY = "autivo-platz-breiten";
  var breiten = {};
  try { breiten = JSON.parse(localStorage.getItem(BREITEN_KEY) || "{}"); } catch (e) { breiten = {}; }
  function spaltenAufbauen() {
    var cg = document.getElementById("platz-spalten");
    var kopf = document.getElementById("platz-kopfzeile");
    cg.innerHTML = ""; kopf.innerHTML = "";
    SPALTEN.forEach(function (s) {
      var c = el("col", { style: "width:" + (breiten[s.k] || s.b) + "px" });
      s.col = c;
      if (s.farbe) c.className = "sp-" + s.farbe;
      cg.appendChild(c);
      var th = el("th", { class: (s.z ? "zahl " : "") + (s.farbe ? "sp-" + s.farbe : ""), scope: "col" }, s.t);
      var griff = el("span", { class: "spalten-griff", title: "Breite ziehen" });
      griff.addEventListener("mousedown", function (e) {
        e.preventDefault();
        var x0 = e.clientX, b0 = c.getBoundingClientRect().width || (breiten[s.k] || s.b);
        gezogen[s.k] = true;
        function zug(ev) { var b = Math.max(36, Math.round(b0 + ev.clientX - x0)); breiten[s.k] = b; tabellenBreite(); }
        function los() {
          document.removeEventListener("mousemove", zug); document.removeEventListener("mouseup", los);
          try { localStorage.setItem(BREITEN_KEY, JSON.stringify(breiten)); } catch (err) { /* privat */ }
        }
        document.addEventListener("mousemove", zug); document.addEventListener("mouseup", los);
      });
      griff.addEventListener("dblclick", function () { delete breiten[s.k]; delete gezogen[s.k]; tabellenBreite(); try { localStorage.setItem(BREITEN_KEY, JSON.stringify(breiten)); } catch (err) { /* */ } });
      th.appendChild(griff);
      kopf.appendChild(th);
    });
    tabellenBreite();
  }
  // Feste Tabellenbreite = Summe der Spalten (sonst zieht eine lange Beschreibung die Tabelle auseinander).
  // Ist das Fenster schmaler als die Tabelle, geben zuerst diese Spalten Platz ab (bis zur Mindestbreite) – Preise,
  // Menge, Rabatt usw. bleiben vollständig sichtbar. Eine in dieser Sitzung von Hand gezogene Spalte schrumpft nicht.
  var SCHRUMPFEN = [["bezeichnung", 120], ["kommission", 60], ["lieferant", 60], ["hersteller", 50], ["artikelnummer", 80],
                   ["status", 70], ["aktion", 70], ["pos", 48], ["bezeichnung", 90]];
  var gezogen = {};
  var tabRahmen = document.getElementById("platz-rahmen");
  function tabellenBreite() {
    var w = {}, summe = 0;
    SPALTEN.forEach(function (s) { w[s.k] = breiten[s.k] || s.b; summe += w[s.k]; });
    var zuViel = summe - (tabRahmen ? tabRahmen.clientWidth : summe);
    SCHRUMPFEN.forEach(function (x) {
      var k = x[0];
      if (zuViel <= 0 || !(k in w) || gezogen[k]) return;
      var weg = Math.min(zuViel, Math.max(0, w[k] - x[1]));
      w[k] -= weg; zuViel -= weg; summe -= weg;
    });
    SPALTEN.forEach(function (s) { if (s.col) s.col.style.width = w[s.k] + "px"; });
    tabelle.style.width = summe + "px";
  }
  if (tabRahmen && window.ResizeObserver) {
    var breiteAlt = 0;
    new ResizeObserver(function () {
      if (tabRahmen.clientWidth === breiteAlt) return;
      breiteAlt = tabRahmen.clientWidth; tabellenBreite();
    }).observe(tabRahmen);
  }

  // ----- Anzeige -----
  function anzeigeBauen() {
    anzeige = [];
    var zeilen = daten.zeilen;
    zeilen.forEach(function (z, i) {
      anzeige.push({ zeile: z });
      if (einfuegNach !== null && z.pos === einfuegNach) anzeige.push({ leer: true, nach: z.pos, eingeschoben: true });
    });
    if (einfuegNach === 0) anzeige.unshift({ leer: true, nach: 0, eingeschoben: true });
    var soll = Math.max(MIN_ZEILEN, anzeige.length + (entwurf ? 10 : 3));
    while (anzeige.length < soll) anzeige.push({ leer: true, nach: null });
  }
  function nummer(i) {
    // Positionsnummer für leere Zeilen fortlaufend weiterzählen
    var letzte = 0;
    for (var j = 0; j <= i && j < anzeige.length; j++) {
      if (anzeige[j].zeile) letzte = anzeige[j].zeile.pos;
      else if (j === i) return letzte + 1 + (anzeige[i].eingeschoben ? 0 : (i - ersteLeere()));
    }
    return letzte;
  }
  function ersteLeere() {
    for (var j = 0; j < anzeige.length; j++) if (anzeige[j].leer && !anzeige[j].eingeschoben) return j;
    return anzeige.length;
  }
  function zellText(eintrag, s, i) {
    if (eintrag.leer) {
      var p = puffer[i] || {};
      if (s.k === "pos") return nummer(i) + "." + (p.art && p.art !== "Artikel" ? " " + p.art : "");
      if (s.k === "menge") return p.menge && p.menge !== "1" ? p.menge : "";
      return "";
    }
    var z = eintrag.zeile;
    if (s.k === "pos") return z.pos + ". " + z.art;
    if (s.k === "aktion") return z.aktion_text;
    return z[s.k] == null ? "" : String(z[s.k]);
  }
  function zeichnen() {
    anzeigeBauen();
    var frag = document.createDocumentFragment();
    anzeige.forEach(function (eintrag, i) {
      var tr = el("tr");
      var z = eintrag.zeile;
      if (z) {
        tr.dataset.pk = z.pk;
        if (z.pfand) tr.classList.add("ist-pfand");
        if (z.text) tr.classList.add("ist-text");
        if (z.warnung) tr.classList.add("warn-" + z.warnung);
      } else { tr.classList.add("leer"); if (eintrag.eingeschoben) tr.classList.add("eingeschoben"); }
      if (markiert.has(i)) tr.classList.add("markiert");
      if (i === aktiv.z) tr.classList.add("aktiv");
      SPALTEN.forEach(function (s, si) {
        var td = el("td", { class: (s.z ? "zahl " : "") + (s.farbe ? "sp-" + s.farbe + " " : "") + (s.fett ? "fett " : "") + "sp-" + s.k });
        td.dataset.z = i; td.dataset.s = si;
        if (z && s.k === "hersteller" && z.hersteller) {
          var h = el("span", { class: "hz", style: "background:" + z.hersteller_farbe, "aria-hidden": "true" }, z.hersteller.charAt(0).toUpperCase());
          td.appendChild(h); td.appendChild(document.createTextNode(" " + z.hersteller.toLowerCase()));
        } else if (z && s.k === "status" && z.status) {
          td.appendChild(el("span", { class: "st st-" + z.status_art, "aria-hidden": "true" }));
          td.appendChild(document.createTextNode(" " + z.status));
        } else if (z && s.k === "bezeichnung") {
          td.textContent = z.bezeichnung;
          if (z.langtext) td.title = z.langtext;
        } else {
          td.textContent = zellText(eintrag, s, i);
        }
        if (i === aktiv.z && si === aktiv.s) td.classList.add("zelle-aktiv");
        tr.appendChild(td);
      });
      frag.appendChild(tr);
    });
    tbody.innerHTML = "";
    tbody.appendChild(frag);
    summenZeichnen();
    statusZeichnen();
    if (handy) handyZeichnen();
  }
  function summenZeichnen() {
    var s = daten.summen, box = document.getElementById("platz-summen");
    var felder = [["Artikel", s.artikel]];
    if (daten.intern) felder.push(["Stammdaten-EK", s.stammdaten_ek + " €"], ["Rohertrag", s.rohertrag + " €"], ["Marge", s.marge]);
    felder.push(["Listenpreis (brutto)", s.listenpreis_brutto + " €"], ["VK-Preis", s.vk_netto + " €"], ["VK-Preis (brutto)", s.vk_brutto + " €"]);
    box.innerHTML = "";
    felder.forEach(function (f, i) {
      // Beschriftung darf mit „…“ gekürzt werden, der Betrag nie (ganzer Text als Tooltip)
      var d = el("div", { class: "summe" + (i === felder.length - 1 ? " sp-orange" : ""), title: f[0] + ": " + f[1] });
      d.appendChild(el("span", { class: "summe-text" }, f[0] + ":"));
      d.appendChild(el("span", { class: "summe-wert" }, String(f[1])));
      box.appendChild(d);
    });
    if (daten.intern && s.ohne_ek) box.title = s.ohne_ek + " Position(en) ohne EK sind im Rohertrag nicht enthalten.";
    dazuZeichnen();
  }
  // „Dazu passt“: Zubehör zu den erfassten Artikeln, Ersatz für Artikel ohne Bestand – ein Klick übernimmt
  function dazuZeichnen() {
    var box = document.getElementById("platz-dazu");
    if (!box) return;
    var liste = entwurf ? (daten.dazu_passt || []) : [];
    box.innerHTML = "";
    box.hidden = !liste.length;
    if (!liste.length) return;
    box.appendChild(el("span", { class: "gedimmt" }, "💡 Dazu passt:"));
    liste.forEach(function (v) {
      var b = el("button", { type: "button", class: "pk", title: (v.hinweis ? v.hinweis + " – " : "") + v.art + " zu " + v.zu },
        (v.ersatz ? "🔁 Ersatz: " : "＋ ") + v.artikelnummer + " " + v.bezeichnung + " · " + v.vk + " €");
      b.addEventListener("click", function () { artikelDirekt(v.pk, "1", null); });
      box.appendChild(b);
    });
  }
  // Artikel per ID als neue Position (Dazu passt, frisch angelegter Artikel)
  function artikelDirekt(pk, menge, nach) {
    if (!entwurf) return;
    wartet = true;
    senden(ds.urlZeile, { artikel: pk, menge: menge || "1", nach: nach }).then(function (j) {
      einfuegNach = null;
      uebernimm(j);
      if (j.meldung) melden(j.meldung, /Kein|nicht/.test(j.meldung) ? "warn" : "ok");
      setze(indexVonPk(j.neu), IDX.menge, false);
      tabelleFokus(); freigeben();
    }).catch(function (err) { melden(err.message, "fehler"); freigeben(true); });
  }
  // Nichts gefunden: neuen Artikel im Seitenfenster anlegen und gleich übernehmen (nur mit Recht „Artikel anlegen“)
  var anlegenFuer = null;
  function vorbelegung(code) {
    if (/\d/.test(code) && code.indexOf(" ") < 0)
      return "artikelnummer=" + encodeURIComponent(code) + "&herstellernummer=" + encodeURIComponent(code);
    return "bezeichnung=" + encodeURIComponent(code);
  }
  function artikelAnlegenFragen(code, d) {
    var div = el("div");
    div.appendChild(el("p", null, "Nichts gefunden zu „" + code + "“."));
    var ja = el("button", { type: "button", class: "pk primaer" }, "＋ Als neuen Artikel anlegen (Enter)");
    ja.onclick = function () {
      dlg.close();
      anlegenFuer = { menge: d.menge || "1", nach: d.nach };
      window.autivoInline.oeffnen(ds.urlArtikelNeu + "?" + vorbelegung(code), "Neuer Artikel");
    };
    div.appendChild(ja);
    dialog("Artikel nicht gefunden", div);
    ja.focus();
  }
  document.addEventListener("autivo:angelegt", function (e) {
    var x = e.detail || {};
    if (x.art !== "artikel" || !entwurf) return;
    var f = anlegenFuer || { menge: "1", nach: einfuegNach };
    anlegenFuer = null;
    artikelDirekt(x.pk, f.menge, f.nach);
  });
  function statusZeichnen() {
    var n = daten.zeilen.length;
    document.getElementById("status-positionen").textContent = n + (n === 1 ? " Position" : " Positionen") + " insgesamt";
    var m = markiert.size || (aktivZeile() ? 1 : 0);
    document.getElementById("status-markiert").textContent = m + (m === 1 ? " Position" : " Positionen") + " markiert";
  }
  function aktivZeile() { var e = anzeige[aktiv.z]; return e && e.zeile ? e.zeile : null; }
  function tabelleFokus() { if (!editor) tabelle.focus({ preventScroll: true }); }
  function sichtbar() {
    var td = tbody.querySelector("td.zelle-aktiv");
    if (td && td.scrollIntoView) td.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  // ----- Bewegen / Markieren -----
  function setze(z, s, mitShift) {
    z = Math.max(0, Math.min(anzeige.length - 1, z));
    s = Math.max(0, Math.min(SPALTEN.length - 1, s));
    if (mitShift) {
      if (anker === null) anker = aktiv.z;
      markiert = new Set();
      for (var i = Math.min(anker, z); i <= Math.max(anker, z); i++) if (anzeige[i] && anzeige[i].zeile) markiert.add(i);
    } else if (mitShift === false) { anker = null; markiert = new Set(); }
    aktiv = { z: z, s: s };
    zeichnen();
    sichtbar();
  }
  function letzteGefuellte() {
    for (var i = anzeige.length - 1; i >= 0; i--) if (anzeige[i].zeile) return i;
    return 0;
  }
  function erstePositionLeer() { return ersteLeere(); }

  // ----- Bearbeiten -----
  function darfBearbeiten(i, s) {
    if (!entwurf) return false;
    var e = anzeige[i], k = SPALTEN[s].k;
    if (!e) return false;
    if (e.leer) return LEER_BEARBEITBAR.indexOf(k) >= 0;
    var z = e.zeile;
    if (z.pfand) return k === "kommission";
    if (z.text) return k === "bezeichnung" || k === "kommission";
    if (k === "aktion") return z.aktionen && z.aktionen.length > 0;
    if (k === "rabatt" || k === "ep_netto" || k === "ep_brutto" || k === "preis_brutto" || k === "ek")
      return z.art !== "Text";
    return BEARBEITBAR.indexOf(k) >= 0;
  }
  function bearbeiten(startText) {
    var i = aktiv.z, s = aktiv.s, k = SPALTEN[s].k, e = anzeige[i];
    if (!darfBearbeiten(i, s)) { if (!entwurf) melden("Abgeschlossener Beleg – nur ansehen. Korrektur per Gutschrift.", "fehler"); return; }
    var td = tbody.querySelector('td[data-z="' + i + '"][data-s="' + s + '"]');
    if (!td) return;
    if (k === "pos") { // Zeilentyp wählen
      var p = puffer[i] = puffer[i] || { art: "Artikel", menge: "1" };
      var arten = ["Artikel", "Text", "Arbeitslohn"];
      var t = (startText || "").toLowerCase();
      p.art = t === "t" ? "Text" : t === "l" ? "Arbeitslohn" : t === "a" ? "Artikel" : arten[(arten.indexOf(p.art) + 1) % 3];
      zeichnen();
      melden("Neue Zeile: " + p.art + (p.art === "Artikel" ? " – Art.-Nr. eingeben" : " – Beschreibung eingeben"));
      return;
    }
    var input;
    if (k === "aktion") {
      input = el("select", { class: "zelle-eingabe" });
      e.zeile.aktionen.forEach(function (a) {
        var o = el("option", { value: a[0] }, a[1]);
        if (a[0] === e.zeile.aktion) o.selected = true;
        input.appendChild(o);
      });
    } else {
      input = el("input", { class: "zelle-eingabe" + (SPALTEN[s].z ? " zahl" : ""), autocomplete: "off", spellcheck: "false" });
      var alt = e.leer ? zellText(e, SPALTEN[s], i) : (k === "rabatt" ? String(e.zeile.rabatt || "").replace("≈", "").replace("%", "").trim()
        : k === "bezeichnung" ? e.zeile.bezeichnung : zellText(e, SPALTEN[s], i));
      input.value = startText !== undefined ? startText : alt;
      input.dataset.alt = alt;
    }
    td.textContent = "";
    td.appendChild(input);
    td.classList.add("in-bearbeitung");
    editor = { z: i, s: s, k: k, input: input, alt: input.dataset.alt !== undefined ? input.dataset.alt : input.value };
    input.focus();
    if (startText === undefined && input.select) input.select();
    else if (input.setSelectionRange) { var n = input.value.length; input.setSelectionRange(n, n); }
    input.addEventListener("keydown", editorTaste);
    input.addEventListener("blur", function () {
      if (editor && editor.input === input && !editor.speichert) uebernehmen(null);
    });
  }
  function editorTaste(e) {
    if (!editor) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); abbrechen(); return; }
    if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); uebernehmen("enter"); return; }
    if (e.key === "Tab") { e.preventDefault(); e.stopPropagation(); uebernehmen(e.shiftKey ? "links" : "rechts"); return; }
    if ((e.key === "ArrowUp" || e.key === "ArrowDown") && editor.input.tagName !== "SELECT" && !e.altKey) {
      e.preventDefault(); e.stopPropagation(); uebernehmen(e.key === "ArrowUp" ? "hoch" : "runter"); return;
    }
    if (e.key === "F9" || e.key === "F12" || e.key === "F2") { uebernehmen(null); }
  }
  function abbrechen() {
    editor = null;
    zeichnen();
    tabelleFokus();
  }
  function weiter(richtung, zielSpalte) {
    var z = aktiv.z, s = aktiv.s;
    if (richtung === "hoch") z--;
    else if (richtung === "runter") z++;
    else if (richtung === "links") s--;
    else if (richtung === "rechts") s++;
    if (zielSpalte !== undefined) s = zielSpalte;
    setze(z, s, false);
    tabelleFokus();
  }
  function enterZiel(k, zeileNachher) {
    // Art.-Nr. -> Menge -> Rabatt -> nächste Zeile (Art.-Nr.)
    if (k === "artikelnummer") return { z: zeileNachher, s: IDX.menge };
    if (k === "menge") return { z: zeileNachher, s: IDX.rabatt };
    if (k === "bezeichnung" && anzeige[zeileNachher] && anzeige[zeileNachher].zeile && !anzeige[zeileNachher].zeile.text)
      return { z: zeileNachher, s: IDX.menge };
    return { z: zeileNachher + 1, s: IDX.artikelnummer };
  }
  function uebernehmen(richtung) {
    var ed = editor;
    if (!ed) return;
    var wert = ed.input.value;
    var e = anzeige[ed.z];
    ed.speichert = true;
    function fertig(neuIndex) {
      editor = null;
      if (richtung === "enter") {
        var ziel = enterZiel(ed.k, neuIndex === undefined ? ed.z : neuIndex);
        if (ziel.s === undefined || !darfBearbeiten(ziel.z, ziel.s)) ziel = { z: ziel.z + 1, s: IDX.artikelnummer };
        setze(ziel.z, ziel.s, false);
      } else if (richtung) { aktiv = { z: neuIndex === undefined ? ed.z : neuIndex, s: ed.s }; weiter(richtung); freigeben(); return; }
      else zeichnen();
      tabelleFokus();
      freigeben();
    }
    // nichts geändert
    if (wert === ed.alt && !(e.leer && ed.k === "artikelnummer" && wert)) { fertig(); return; }
    wartet = true;
    if (e.leer) {
      var p = puffer[ed.z] = puffer[ed.z] || { art: "Artikel", menge: "1" };
      if (ed.k === "menge") {
        if (wert.trim() && !/^\d+([.,]\d+)?$/.test(wert.trim())) {
          melden("„" + wert.trim() + "“ ist keine Menge.", "fehler"); ed.speichert = false; freigeben(true); ed.input.select(); return;
        }
        p.menge = wert.trim() || "1"; editor = null; aktiv = { z: ed.z, s: IDX.artikelnummer }; zeichnen(); tabelleFokus(); freigeben(); return; }
      if (!wert.trim()) { fertig(); return; }
      var nach = e.eingeschoben ? e.nach : null;
      var daten_ = { menge: p.menge || "1", nach: nach };
      if (ed.k === "artikelnummer" && p.art === "Artikel") daten_.code = wert.trim();
      else { daten_.art = p.art === "Artikel" ? "Text" : p.art; daten_.bezeichnung = wert.trim(); }
      neueZeile(daten_, ed, fertig);
      return;
    }
    senden(ds.urlZelle, { pos: e.zeile.pk, feld: ed.k, wert: wert }).then(function (j) {
      uebernimm(j);
      if (j.meldung) melden(j.meldung);
      fertig(indexVonPk(e.zeile.pk));
    }).catch(function (err) {
      melden(err.message, "fehler");
      editor = null; zeichnen(); tabelleFokus(); freigeben(true);
    });
  }
  function neueZeile(d, ed, fertig) {
    senden(ds.urlZeile, d).then(function (j) {
      if (j.auswahl) { freigeben(true); artikelWaehlen(j.auswahl, d, ed, fertig); return; }
      nachNeu(j, ed, fertig);
    }).catch(function (err) {
      editor = null; zeichnen(); tabelleFokus(); freigeben(true);
      if (err.daten && err.daten.nicht_gefunden && ds.urlArtikelNeu && window.autivoInline) {
        artikelAnlegenFragen(err.daten.nicht_gefunden, d); return;
      }
      melden(err.message, "fehler");
    });
  }
  function nachNeu(j, ed, fertig) {
    delete puffer[ed.z];
    einfuegNach = null;
    uebernimm(j);
    if (j.meldung) melden(j.meldung, /Kein|nicht/.test(j.meldung) ? "warn" : "ok");
    fertig(indexVonPk(j.neu));
  }
  function artikelWaehlen(treffer, d, ed, fertig) {
    var div = el("div");
    div.appendChild(el("p", { class: "gedimmt" }, treffer.length + " Treffer – mit ↑/↓ wählen, Enter übernimmt."));
    var liste = el("div", { class: "platz-auswahl-liste", role: "listbox" });
    div.appendChild(liste);
    var gewaehlt = false;
    auswahlListe(liste, treffer.map(function (a) {
      return { pk: a.pk, html: "<strong>" + esc(a.artikelnummer) + "</strong> " + esc(a.bezeichnung) +
        " <span class='gedimmt'>" + esc(a.hersteller) + " · VK " + esc(a.vk) + " € · Bestand " + esc(a.frei) + " (" + esc(a.bestand) + ")" +
        (a.ek ? " · EK " + esc(a.ek) : "") + "</span>" };
    }), function (a) {
      gewaehlt = true;
      dlg.close();
      var d2 = { artikel: a.pk, menge: d.menge, nach: d.nach };
      wartet = true;
      senden(ds.urlZeile, d2).then(function (j) { nachNeu(j, ed, fertig); })
        .catch(function (err) { melden(err.message, "fehler"); editor = null; zeichnen(); freigeben(true); });
    });
    dialog("Artikel auswählen", div, function () { if (!gewaehlt) { editor = null; zeichnen(); } });
    if (liste.firstChild) liste.firstChild.focus();
  }
  function indexVonPk(pk) {
    anzeigeBauen();
    for (var i = 0; i < anzeige.length; i++) if (anzeige[i].zeile && anzeige[i].zeile.pk === pk) return i;
    return aktiv.z;
  }
  function uebernimm(j) {
    daten.zeilen = j.zeilen; daten.summen = j.summen; daten.dazu_passt = j.dazu_passt || [];
    if (j.angezahlt !== undefined && j.angezahlt !== null) angezahltZeigen(j.angezahlt);
  }
  function neuLaden() {
    return holen(ds.urlDaten).then(function (j) { uebernimm(j); zeichnen(); });
  }

  // ----- Aktionen -----
  function gewaehltePks() {
    var pks = [];
    if (markiert.size) markiert.forEach(function (i) { if (anzeige[i] && anzeige[i].zeile && !anzeige[i].zeile.pfand) pks.push(anzeige[i].zeile.pk); });
    else if (aktivZeile() && !aktivZeile().pfand) pks.push(aktivZeile().pk);
    return pks;
  }
  function loeschen() {
    if (!entwurf) { melden("Abgeschlossener Beleg – Löschen nicht möglich.", "fehler"); return; }
    var leer = anzeige[aktiv.z] && anzeige[aktiv.z].eingeschoben;
    if (leer && !markiert.size) { einfuegNach = null; zeichnen(); return; }
    var pks = gewaehltePks();
    if (!pks.length) { melden("Keine Position gewählt.", "fehler"); return; }
    frage(pks.length === 1 ? "Position löschen?" : pks.length + " Positionen löschen?").then(function (ja) {
      if (!ja) return;
      senden(ds.urlLoeschen, { pos: pks }).then(function (j) {
        markiert = new Set(); anker = null; uebernimm(j); melden(j.meldung); setze(aktiv.z, aktiv.s);
      }).catch(function (err) { melden(err.message, "fehler"); });
    });
  }
  function verschieben(richtung) {
    var z = aktivZeile();
    if (!entwurf || !z) return;
    senden(ds.urlVerschieben, { pos: z.pk, richtung: richtung }).then(function (j) {
      uebernimm(j);
      markiert = new Set();
      setze(indexVonPk(z.pk), aktiv.s);
    }).catch(function (err) { melden(err.message, "fehler"); });
  }
  function einfuegen(art) {
    if (!entwurf) return;
    var z = aktivZeile();
    einfuegNach = z ? z.pos : 0;
    anzeigeBauen();
    var idx = 0;
    for (var i = 0; i < anzeige.length; i++) if (anzeige[i].eingeschoben) { idx = i; break; }
    if (art) puffer[idx] = { art: art, menge: "1" };
    setze(idx, art && art !== "Artikel" ? IDX.bezeichnung : IDX.artikelnummer, false);
  }
  function angezahltZeigen(betrag) {
    var a = document.getElementById("platz-angezahlt");
    if (!a) return;
    a.textContent = "Angezahlt: " + betrag + " €";
    a.classList.toggle("ja", betrag !== "0,00");
  }
  function anzahlen() {
    var div = el("div");
    var inp = el("input", { type: "text", inputmode: "decimal", placeholder: "Betrag brutto, z. B. 50,00", class: "platz-dialog-suche" });
    var ok = el("button", { type: "button", class: "pk primaer" }, "Anzahlung buchen");
    div.appendChild(el("p", { class: "gedimmt" }, "Legt eine Anzahlungsrechnung an und schließt sie ab. Die Schlussrechnung zieht sie automatisch ab. " +
      "Bezahlung bar/Karte über die Kasse, Überweisung im Büro (Zahlung erfassen)."));
    div.appendChild(inp); div.appendChild(document.createTextNode(" ")); div.appendChild(ok);
    function los() {
      senden(ds.urlAnzahlen, { betrag: inp.value }).then(function (j) {
        dlg.close(); angezahltZeigen(j.angezahlt); melden(j.meldung);
      }).catch(function (err) { melden(err.message, "fehler"); });
    }
    ok.onclick = los;
    inp.onkeydown = function (e) { if (e.key === "Enter") { e.preventDefault(); los(); } };
    dialog("Anzahlung", div);
    inp.focus();
  }
  function verarbeiten() {
    var menue = document.getElementById("menue-verarbeiten");
    var div = el("div");
    var liste = el("div", { class: "platz-auswahl-liste", role: "listbox" });
    var eintraege = Array.prototype.map.call(menue.querySelectorAll("[data-ziel]"), function (b) { return { ziel: b.dataset.ziel, text: b.textContent }; });
    if (!eintraege.length) { melden("Aus diesem Beleg kann kein Folgebeleg erstellt werden.", "fehler"); return; }
    div.appendChild(el("p", { class: "gedimmt" }, entwurf ? "Beim Abschließen wird die Belegnummer vergeben – danach ist der Beleg unveränderbar (GoBD)."
      : "Folgebeleg anlegen (Entwurf, die Positionen werden übernommen)."));
    div.appendChild(liste);
    function los(ziel, freigabe) {
      senden(ds.urlVerarbeiten, { ziel: ziel, freigabe: freigabe ? "1" : "" }).then(function (j) { melden(j.meldung); location.href = j.url; })
        .catch(function (err) {
          // Kreditlimit: Büro/Chef darf nach Rückfrage freigeben
          if (!freigabe && ds.buero === "1" && /^Kreditlimit/.test(err.message)) {
            frage(err.message + " Trotzdem freigeben?").then(function (ja) { if (ja) los(ziel, true); });
          } else melden(err.message, "fehler");
        });
    }
    auswahlListe(liste, eintraege, function (e) { dlg.close(); los(e.ziel, false); });
    dialog("Verarbeiten", div);
    liste.firstChild.focus();
  }
  function verfuegbarkeit(sortNach) {
    var z = aktivZeile();
    if (!z || !z.artikel) { melden("Bitte eine Artikelzeile wählen.", "fehler"); return; }
    sortNach = sortNach || "bester";
    holen(ds.urlVerfuegbarkeit + "?pos=" + z.pk + "&sort=" + sortNach).then(function (j) {
      var div = el("div", { class: "bestpreis" });
      div.appendChild(el("p", null, j.artikel + " · Menge " + j.menge + " · eigener Bestand: " + j.frei + " frei (" + j.bestand + ")"));
      var leiste = el("div", { class: "filter" });
      [["bester", "★ bester"], ["preis", "€ günstigster"], ["zeit", "⏱ schnellster"]].forEach(function (s) {
        var b = el("button", { type: "button", class: "pk" + (s[0] === sortNach ? " aktiv" : "") }, s[1]);
        b.addEventListener("click", function () { dlg.close(); verfuegbarkeit(s[0]); });
        leiste.appendChild(b);
      });
      var vk = null;
      if (j.intern && j.entwurf) {
        vk = el("label", { class: "gedimmt" });
        vk.innerHTML = "<input type='checkbox' id='bp-vk'> VK neu kalkulieren (sonst bleibt der VK, die Marge ändert sich)";
        leiste.appendChild(vk);
      }
      div.appendChild(leiste);
      var t = el("table", { class: "platz-liste" });
      t.innerHTML = "<thead><tr><th>Lieferant</th>" + (j.intern ? "<th class='zahl'>EK</th>" : "") + "<th class='zahl'>verfügbar</th><th class='zahl'>Lieferzeit</th>" +
        (j.intern ? "<th class='zahl'>Versand</th><th class='zahl'>Marge</th><th></th>" : "") + "</tr></thead>";
      var tb = el("tbody"), zeilen = [];
      j.angebote.forEach(function (a) {
        var tr = el("tr", { tabindex: "0", class: (a.bester ? "bp-bester " : "") + (a.lieferbar ? "" : "bp-nicht ") + (a.gewaehlt ? "bp-gewaehlt" : "") });
        var marken = (a.bester ? " <span class='marke-status abgeschlossen'>bester</span>" : "") + (a.guenstigster ? " €" : "") + (a.schnellster ? " ⏱" : "") +
          (a.haupt ? " ★" : "") + (a.quelle === "live" ? " <span class='gedimmt'>live</span>" : "") + (a.abgelaufen ? " <span class='gedimmt'>Preis abgelaufen</span>" : "");
        tr.innerHTML = "<td>" + esc(a.lieferant) + marken + "<br><span class='gedimmt'>" + esc(a.artnr) + "</span></td>" +
          (j.intern ? "<td class='zahl'>" + esc(a.ek) + "</td>" : "") +
          "<td class='zahl'>" + (a.lieferbar ? "✔ " : "✖ ") + esc(a.verfuegbar) + "</td><td class='zahl'>" + esc(a.lieferzeit) + " Tg.</td>" +
          (j.intern ? "<td class='zahl'>" + esc(a.versand) + (a.mbw ? "<br><span class='gedimmt'>MBW " + esc(a.mbw) + "</span>" : "") + "</td><td class='zahl" + (a.unter_ek ? " warn" : "") + "'>" + esc(a.marge) + "</td><td></td>" : "");
        if (j.intern) {
          var zelle = tr.lastChild;
          if (j.entwurf) {
            var ueb = el("button", { type: "button", class: "pk", title: "Lieferant und EK an die Position (Enter)" }, "Übernehmen");
            ueb.addEventListener("click", function () { bpSenden(j.pos, a.id, "uebernehmen"); });
            zelle.appendChild(ueb);
            tr.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); bpSenden(j.pos, a.id, "uebernehmen"); } });
          }
          var best = el("button", { type: "button", class: "pk", title: "In den Bestell-Entwurf bei diesem Lieferanten (mit Bezug zum Beleg)" }, "Bestellen");
          best.addEventListener("click", function () { bpSenden(j.pos, a.id, "bestellen"); });
          zelle.appendChild(best);
        }
        tr.addEventListener("keydown", function (e) {
          var i = zeilen.indexOf(tr);
          if (e.key === "ArrowDown" && zeilen[i + 1]) { e.preventDefault(); zeilen[i + 1].focus(); }
          if (e.key === "ArrowUp" && zeilen[i - 1]) { e.preventDefault(); zeilen[i - 1].focus(); }
        });
        zeilen.push(tr); tb.appendChild(tr);
      });
      if (!j.angebote.length) tb.innerHTML = "<tr><td colspan='7' class='leer'>Kein Lieferant hat diesen Artikel in der Preisliste.</td></tr>";
      t.appendChild(tb); div.appendChild(t);
      div.appendChild(el("p", { class: "gedimmt" }, j.hinweis + (j.intern && j.entwurf ? " ↑/↓ wählen, Enter übernimmt." : "")));
      dialog("Bestpreis-Vergleich", div);
      if (zeilen[0]) zeilen[0].focus();
    }).catch(function (err) { melden(err.message, "fehler"); });
  }
  function bpSenden(pos, angebot, aktion) {
    var vk = document.getElementById("bp-vk");
    senden(ds.urlBestpreis, { pos: pos, angebot: angebot, aktion: aktion, vk: vk && vk.checked ? "kalkulieren" : "halten" }).then(function (j) {
      dlg.close(); uebernimm(j); melden(j.meldung);
    }).catch(function (err) { melden(err.message, "fehler"); });
  }
  function anfrage(alle) {
    var pks = alle ? [] : gewaehltePks();
    holen(ds.urlAnfrage + "?pos=" + pks.join(",")).then(function (j) {
      var div = el("div");
      div.appendChild(el("p", { class: "gedimmt" }, "Öffnet je Lieferant eine vorbereitete E-Mail in Ihrem Mailprogramm – Sie prüfen und senden selbst."));
      j.mails.forEach(function (m) {
        var a = el("a", { class: "pk", href: m.mailto }, "✉ " + m.lieferant + (m.email ? "" : " (keine E-Mail hinterlegt)"));
        div.appendChild(a); div.appendChild(el("br"));
      });
      dialog("Anfrage an Lieferanten", div);
    }).catch(function (err) { melden(err.message, "fehler"); });
  }
  function belegLoeschen() {
    frage("Den ganzen Entwurf löschen?").then(function (ja) {
      if (!ja) return;
      var f = el("form", { method: "post", action: ds.urlBelegLoeschen });
      f.appendChild(el("input", { type: "hidden", name: "csrfmiddlewaretoken", value: csrf() }));
      document.body.appendChild(f); f.submit();
    });
  }

  var AKTIONEN = {
    "neu-laden": function () { neuLaden().then(function () { melden("Aktualisiert."); }); },
    "loeschen": loeschen, "beleg-loeschen": belegLoeschen, "einfuegen": function () { einfuegen(); },
    "einfuegen-text": function () { einfuegen("Text"); }, "einfuegen-lohn": function () { einfuegen("Arbeitslohn"); },
    "verarbeiten": verarbeiten, "anzahlen": anzahlen, "verfuegbarkeit": function () { verfuegbarkeit(); },
    "anfrage": function () { anfrage(false); }, "anfrage-alle": function () { anfrage(true); },
    "kunde-aendern": function () { kundenauswahl("aendern"); }, "hilfe": hilfe
  };
  document.querySelectorAll("[data-aktion]").forEach(function (b) {
    var f = AKTIONEN[b.dataset.aktion];
    if (!f) return;
    b.addEventListener("click", function (e) { e.preventDefault(); menuesZu(); f(); });
  });
  // Dropdown-Pfeile
  function menuesZu() { document.querySelectorAll(".pk-menue").forEach(function (m) { m.hidden = true; }); }
  document.querySelectorAll("[data-menue]").forEach(function (b) {
    b.addEventListener("click", function (e) {
      e.stopPropagation();
      var m = document.getElementById(b.dataset.menue), war = m.hidden;
      menuesZu(); m.hidden = !war;
      var erstes = m.querySelector("button,a"); if (!m.hidden && erstes) erstes.focus();
    });
  });
  document.querySelectorAll("#menue-verarbeiten [data-ziel]").forEach(function (b) {
    b.addEventListener("click", function () {
      menuesZu();
      senden(ds.urlVerarbeiten, { ziel: b.dataset.ziel }).then(function (j) { location.href = j.url; }).catch(function (err) { melden(err.message, "fehler"); });
    });
  });
  document.addEventListener("click", function (e) { if (!e.target.closest(".pk-gruppe")) menuesZu(); });

  // Kopf-Felder sofort speichern
  [["platz-bemerkung", "bemerkung"], ["platz-laufkunde", "laufkunde"], ["platz-besteller", "besteller"], ["platz-bestellnummer", "bestellnummer"]].forEach(function (p) {
    var f = document.getElementById(p[0]);
    if (!f || f.readOnly) return;
    var alt = f.value;
    f.addEventListener("change", function () {
      senden(ds.urlKopf, { feld: p[1], wert: f.value }).then(function () { alt = f.value; melden("Gespeichert."); })
        .catch(function (err) { melden(err.message, "fehler"); f.value = alt; });
    });
    f.addEventListener("keydown", function (e) {
      if (e.key === "Escape") { f.value = alt; f.blur(); tabelleFokus(); }
      if (e.key === "Enter" && f.tagName === "INPUT") { e.preventDefault(); f.blur(); tabelleFokus(); }
    });
  });

  // ----- Tastatur in der Tabelle -----
  tabelle.addEventListener("keydown", tabelleTaste);
  function tabelleTaste(e) {
    if (editor || dlg.open) return;
    var k = e.key;
    if (e.altKey && (k === "ArrowUp" || k === "ArrowDown")) { e.preventDefault(); verschieben(k === "ArrowUp" ? "hoch" : "runter"); return; }
    if (e.altKey) return;
    if (e.ctrlKey && (k === "s" || k === "S")) { e.preventDefault(); melden("Alles gespeichert – jede Eingabe wird sofort gesichert."); return; }
    if (e.ctrlKey && (k === "p" || k === "P")) { e.preventDefault(); window.open(ds.urlDruck, "_blank"); return; }
    if (e.ctrlKey && (k === "a" || k === "A")) {
      e.preventDefault(); markiert = new Set(); anzeige.forEach(function (x, i) { if (x.zeile) markiert.add(i); }); zeichnen(); return;
    }
    switch (k) {
      case "ArrowUp": e.preventDefault(); setze(aktiv.z - 1, aktiv.s, e.shiftKey ? true : false); return;
      case "ArrowDown": e.preventDefault(); setze(aktiv.z + 1, aktiv.s, e.shiftKey ? true : false); return;
      case "ArrowLeft": e.preventDefault(); setze(aktiv.z, aktiv.s - 1); return;
      case "ArrowRight": e.preventDefault(); setze(aktiv.z, aktiv.s + 1); return;
      case "Tab": e.preventDefault(); setze(aktiv.z, aktiv.s + (e.shiftKey ? -1 : 1)); return;
      case "PageUp": e.preventDefault(); setze(aktiv.z - 10, aktiv.s, e.shiftKey ? true : false); return;
      case "PageDown": e.preventDefault(); setze(aktiv.z + 10, aktiv.s, e.shiftKey ? true : false); return;
      case "Home": e.preventDefault(); setze(e.ctrlKey ? 0 : 0, e.ctrlKey ? 0 : aktiv.s, false); return;
      case "End": e.preventDefault(); setze(e.ctrlKey ? letzteGefuellte() : erstePositionLeer(), e.ctrlKey ? aktiv.s : IDX.artikelnummer, false); return;
      case "Enter": e.preventDefault();
        // Shift+Enter: vorhandenen Wert bearbeiten; Enter: im Ablauf weiter (Art.-Nr. → Menge → Rabatt → nächste Zeile)
        var leerZ = anzeige[aktiv.z] && anzeige[aktiv.z].leer;
        if ((e.shiftKey || (leerZ && SPALTEN[aktiv.s].k !== "menge")) && darfBearbeiten(aktiv.z, aktiv.s)) { bearbeiten(); return; }
        var ziel = enterZiel(SPALTEN[aktiv.s].k, aktiv.z);
        if (!darfBearbeiten(ziel.z, ziel.s)) ziel = { z: ziel.z + 1, s: IDX.artikelnummer };
        setze(ziel.z, ziel.s, false);
        return;
      case "Insert": e.preventDefault(); einfuegen(); return;
      case "Delete": e.preventDefault(); loeschen(); return;
      case "Escape": if (markiert.size || einfuegNach !== null) { e.preventDefault(); markiert = new Set(); einfuegNach = null; zeichnen(); } return;
    }
    // losschreiben = bearbeiten (in leerer Zeile: neue Position)
    if (k.length === 1 && !e.ctrlKey && !e.metaKey) {
      var leer = anzeige[aktiv.z] && anzeige[aktiv.z].leer;
      if (leer && SPALTEN[aktiv.s].k === "pos") { e.preventDefault(); bearbeiten(k); return; }
      if (leer && ["artikelnummer", "bezeichnung", "menge"].indexOf(SPALTEN[aktiv.s].k) < 0) aktiv.s = IDX.artikelnummer;
      if (darfBearbeiten(aktiv.z, aktiv.s)) { e.preventDefault(); zeichnen(); bearbeiten(k); }
    }
  }
  // Während gespeichert wird: Tasten sammeln (schnelles Tippen/Scannen geht nicht verloren)
  document.addEventListener("keydown", function (e) {
    if (!wartet || dlg.open) return;
    e.preventDefault(); e.stopPropagation();
    if (/^F\d+$/.test(e.key)) return;
    warteschlange.push({ key: e.key, shiftKey: e.shiftKey, altKey: e.altKey, ctrlKey: e.ctrlKey, metaKey: e.metaKey });
  }, true);
  function freigeben(verwerfen) {
    wartet = false;
    if (verwerfen) { warteschlange = []; return; }
    abspielen(); // synchron: keine neue Taste kann sich dazwischen drängeln
  }
  function abspielen() {
    while (warteschlange.length && !wartet && !dlg.open) {
      var t = warteschlange.shift();
      var ev = { key: t.key, shiftKey: t.shiftKey, altKey: t.altKey, ctrlKey: t.ctrlKey, metaKey: t.metaKey,
                 preventDefault: function () {}, stopPropagation: function () {} };
      if (editor) {
        if (t.key.length === 1 && !t.ctrlKey && !t.altKey) { editor.input.value += t.key; }
        else editorTaste(ev);
      } else tabelleTaste(ev);
    }
  }
  tbody.addEventListener("mousedown", function (e) {
    var td = e.target.closest("td");
    if (!td || td.classList.contains("in-bearbeitung")) return;
    var z = +td.dataset.z, s = +td.dataset.s;
    if (e.ctrlKey || e.metaKey) {
      if (anzeige[z] && anzeige[z].zeile) { if (markiert.has(z)) markiert.delete(z); else markiert.add(z); }
      aktiv = { z: z, s: s }; zeichnen();
    } else {
      var schonAktiv = aktiv.z === z && aktiv.s === s;
      setze(z, s, e.shiftKey ? true : false);
      if (schonAktiv && darfBearbeiten(z, s)) { e.preventDefault(); bearbeiten(); return; }
    }
    e.preventDefault();
    tabelleFokus();
  });
  tbody.addEventListener("dblclick", function (e) {
    var td = e.target.closest("td");
    if (td && !editor && darfBearbeiten(+td.dataset.z, +td.dataset.s)) bearbeiten();
  });
  // Barcode-Scanner (Kamera) liefert in die aktive Art.-Nr.-Zelle
  function scanUebernehmen(code) {
    if (!entwurf || !code) return;
    if (editor) { editor = null; }
    aktiv = { z: erstePositionLeer(), s: IDX.artikelnummer };
    zeichnen();
    if (wartet) { melden("Bitte kurz warten – vorige Eingabe wird gespeichert.", "warn"); return; }
    wartet = true;
    var ed = { z: aktiv.z, s: aktiv.s, k: "artikelnummer" };
    neueZeile({ code: String(code), menge: "1", scan: 1 }, ed, function (neuIndex) {
      editor = null; setze(neuIndex === undefined ? aktiv.z : neuIndex, IDX.menge, false); tabelleFokus(); freigeben();
    });
  }
  document.addEventListener("autivo:scan", function (e) { scanUebernehmen(e.detail && e.detail.code); });
  var scanFeld = document.getElementById("platz-scan");
  if (scanFeld) scanFeld.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && scanFeld.value.trim()) { e.preventDefault(); var c = scanFeld.value.trim(); scanFeld.value = ""; scanUebernehmen(c); }
  });

  // ----- Hilfe -----
  function hilfe() {
    var div = el("div", { class: "platz-hilfe" });
    div.innerHTML = document.getElementById("platz-tastenhilfe") ? document.getElementById("platz-tastenhilfe").innerHTML : "";
    dialog("Tastenkürzel", div);
  }

  // ----- Handy-Ansicht (schmale Bildschirme): Positionen als Karten, große Knöpfe, unten Summe + Verarbeiten -----
  // Gleiche Daten und Schnittstellen wie die Tabelle; „Volle Ansicht“ schaltet zur Tabelle (wird gemerkt).
  var HANDY_KEY = "autivo-platz-voll";
  var schmal = window.matchMedia("(max-width: 700px)");
  var handy = null;
  function handyAn() {
    var voll = localStorage.getItem(HANDY_KEY) === "1";
    document.body.classList.toggle("platz-handy-an", schmal.matches && !voll);
    if (!schmal.matches || voll || handy) return;
    var rahmen = document.getElementById("platz-rahmen");
    handy = el("div", { class: "platz-handy", id: "platz-handy" });
    if (entwurf) {
      var form = el("form", { class: "ph-neu" });
      var inp = el("input", { type: "text", "data-scan": "absenden", placeholder: "Artikelnummer, EAN oder Suchbegriff",
                              "aria-label": "Artikel hinzufügen", autocomplete: "off", enterkeyhint: "go", inputmode: "text" });
      form.appendChild(inp);
      form.appendChild(el("button", { type: "submit", class: "btn primaer" }, "＋"));
      form.addEventListener("submit", function (e) {
        e.preventDefault();
        var code = inp.value.trim();
        if (!code) return;
        inp.value = "";
        handyNeu({ code: code, menge: "1" });
      });
      handy.appendChild(form);
    }
    handy.appendChild(el("div", { class: "ph-liste", id: "ph-liste" }));
    var leiste = el("div", { class: "ph-leiste" });
    leiste.appendChild(el("div", { class: "ph-summe", id: "ph-summe" }));
    var vb = el("button", { type: "button", class: "btn primaer" }, entwurf ? "Verarbeiten …" : "Weiter …");
    vb.addEventListener("click", verarbeiten);
    leiste.appendChild(vb);
    handy.appendChild(leiste);
    var voll_ = el("button", { type: "button", class: "btn link ph-voll" }, "Volle Ansicht (Tabelle)");
    voll_.addEventListener("click", function () { localStorage.setItem(HANDY_KEY, "1"); location.reload(); });
    handy.appendChild(voll_);
    rahmen.parentNode.insertBefore(handy, rahmen);
    if (window.AutivoScanner) window.AutivoScanner.init();
  }
  function handyNeu(d) {
    senden(ds.urlZeile, d).then(function (j) {
      if (j.auswahl) {
        var div = el("div"), liste = el("div", { class: "platz-auswahl-liste", role: "listbox" });
        div.appendChild(liste);
        auswahlListe(liste, j.auswahl.map(function (a) {
          return { pk: a.pk, html: "<strong>" + esc(a.artikelnummer) + "</strong> " + esc(a.bezeichnung) +
            "<br><span class='gedimmt'>" + esc(a.hersteller) + " · " + esc(a.vk) + " € · Bestand " + esc(a.frei) + "</span>" };
        }), function (a) { dlg.close(); handyNeu({ artikel: a.pk, menge: d.menge }); });
        dialog(j.auswahl.length + " Treffer – bitte wählen", div);
        return;
      }
      uebernimm(j); zeichnen();
      melden(j.meldung || "Hinzugefügt.", j.meldung && /Kein|nicht/.test(j.meldung) ? "warn" : "ok");
    }).catch(function (err) {
      if (err.daten && err.daten.nicht_gefunden && ds.urlArtikelNeu && window.autivoInline) { artikelAnlegenFragen(err.daten.nicht_gefunden, d); return; }
      melden(err.message, "fehler");
    });
  }
  function handyZelle(z, feld, wert) {
    senden(ds.urlZelle, { pos: z.pk, feld: feld, wert: wert }).then(function (j) { uebernimm(j); zeichnen(); if (j.meldung) melden(j.meldung); })
      .catch(function (err) { melden(err.message, "fehler"); });
  }
  function handyZeichnen() {
    var liste = document.getElementById("ph-liste");
    if (!liste) return;
    liste.innerHTML = "";
    var zeilen = daten.zeilen || [];
    if (!zeilen.length) liste.appendChild(el("p", { class: "leer" }, entwurf ? "Noch keine Positionen – Artikel scannen oder eintippen." : "Keine Positionen."));
    zeilen.forEach(function (z) {
      var k = el("div", { class: "ph-karte" + (z.pfand ? " ph-zusatz" : "") + (z.warnung ? " warn-" + z.warnung : "") });
      var kopf = el("div", { class: "ph-kopf" });
      kopf.appendChild(el("strong", null, z.bezeichnung || ""));
      if (z.preis_brutto) kopf.appendChild(el("span", { class: "ph-preis" }, z.preis_brutto + " €"));
      k.appendChild(kopf);
      var unter = [z.artikelnummer, z.hersteller, z.status].filter(Boolean).join(" · ");
      if (unter) k.appendChild(el("div", { class: "gedimmt ph-unter" }, unter));
      if (!z.text && !z.pfand) {
        var reihe = el("div", { class: "ph-reihe" });
        var m = parseFloat(String(z.menge || "1").replace(",", ".")) || 1;
        var minus = el("button", { type: "button", class: "btn", "aria-label": "Menge verringern", title: "Menge −1" }, "−");
        var menge = el("span", { class: "ph-menge" }, (z.menge || "1") + (z.einheit && z.einheit !== "Stk" ? " " + z.einheit : ""));
        var plus = el("button", { type: "button", class: "btn", "aria-label": "Menge erhöhen", title: "Menge +1" }, "+");
        var weg = el("button", { type: "button", class: "btn gefahr", "aria-label": "Position löschen", title: "Position löschen" }, "✕");
        minus.onclick = function () { if (m > 1) handyZelle(z, "menge", String(m - 1).replace(".", ",")); };
        plus.onclick = function () { handyZelle(z, "menge", String(m + 1).replace(".", ",")); };
        weg.onclick = function () {
          frage("„" + z.bezeichnung + "“ löschen?").then(function (ja) {
            if (ja) senden(ds.urlLoeschen, { pos: [z.pk] }).then(function (j) { uebernimm(j); zeichnen(); melden(j.meldung); })
              .catch(function (err) { melden(err.message, "fehler"); });
          });
        };
        if (entwurf) { reihe.appendChild(minus); reihe.appendChild(menge); reihe.appendChild(plus); }
        else reihe.appendChild(el("span", null, "Menge " + menge.textContent));
        if (z.ep_brutto) reihe.appendChild(el("span", { class: "gedimmt ph-ep" }, "je " + z.ep_brutto + " €"));
        if (entwurf) reihe.appendChild(weg);
        k.appendChild(reihe);
      }
      liste.appendChild(k);
    });
    var s = daten.summen || {};
    document.getElementById("ph-summe").innerHTML = "<span class='gedimmt'>" + esc(s.artikel) + " Artikel</span><br><strong>" + esc(s.vk_brutto) + " €</strong>";
  }
  handyAn();
  schmal.addEventListener("change", function () { if (schmal.matches && !handy) { handyAn(); zeichnen(); } else document.body.classList.toggle("platz-handy-an", schmal.matches && !!handy && localStorage.getItem(HANDY_KEY) !== "1"); });

  spaltenAufbauen();
  // Start: erste leere Zeile bei Entwurf, sonst erste Position
  anzeigeBauen();
  aktiv = { z: entwurf ? erstePositionLeer() : 0, s: IDX.artikelnummer };
  zeichnen();
  tabelleFokus();
})();
