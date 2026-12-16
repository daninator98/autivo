/* Autivo – App-Rahmen ohne Seitenleiste:
 *  - Tabs der geöffneten Bereiche (je Benutzer im Browser gespeichert, merken sich die letzte Seite des Bereichs)
 *    Alt+Bild↓/↑ bzw. Strg+Tab/Strg+Shift+Tab (PC-Programm) wechseln, Alt+W bzw. Strg+W (PC-Programm) schließen
 *  - Schnellwechsel (Raster-Knopf, Strg+Leertaste): alle erlaubten Apps als Overlay, die Seite bleibt offen
 *  - Schnellsuche (Strg+K / F3): Apps sofort im Browser, Kunden/Artikel/EAN/Kennzeichen/Belege vom Server
 *  - Strg+1–9: die ersten neun Icons der eigenen Startseite (auf der Startseite übernimmt start.js)
 *  - Schutz vor Datenverlust: ungespeicherte Formulare fragen vor dem Wechsel nach
 * Die Belegerfassung speichert jede Zeile sofort – Wechseln mitten in einer Rechnung verliert nichts. */
(function () {
  "use strict";
  if (window.parent !== window) return;
  var body = document.body, benutzer = body.getAttribute("data-benutzer") || "";
  var istPcProgramm = !!(window.AutivoApp && window.AutivoApp.plattform === "desktop") || !!window.__TAURI__;
  var appsEl = document.getElementById("autivo-apps");
  var APPS = appsEl ? JSON.parse(appsEl.textContent) : [];
  var erlaubt = {};
  APPS.forEach(function (a) { erlaubt[a.schluessel] = a; });

  function offenerDialog() { return document.querySelector("dialog[open]"); }
  function imFeld(t) { return /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable; }

  // ---------- Schutz vor Datenverlust ----------
  var ungespeichert = false;
  document.addEventListener("input", function (e) {
    var f = e.target.form || e.target.closest && e.target.closest("form");
    if (f && (f.method || "").toLowerCase() === "post" && !f.closest("dialog, .appkopf") && !f.hasAttribute("data-kein-schutz")) ungespeichert = true;
  }, true);
  document.addEventListener("submit", function () { ungespeichert = false; }, true);
  function gehe(url) {
    if (ungespeichert && !confirm("Auf dieser Seite gibt es ungespeicherte Eingaben. Trotzdem wechseln?")) return;
    window.location.href = url;
  }
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest(".appkopf a, .wechsel-dialog a, .fav-leiste a, .palette-dialog a");
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0 || !a.href) return;
    if (ungespeichert) { e.preventDefault(); gehe(a.href); }
  });

  // ---------- Tabs ----------
  var tabsEl = document.getElementById("appkopf-tabs");
  var SCHLUESSEL = "autivo-tabs:" + benutzer, MAX_TABS = 8;
  function lesen() {
    try { return (JSON.parse(localStorage.getItem(SCHLUESSEL)) || []).filter(function (t) { return t && erlaubt[t.k]; }); }
    catch (e) { return []; }
  }
  function schreiben(liste) { try { localStorage.setItem(SCHLUESSEL, JSON.stringify(liste)); } catch (e) { /* privat-Modus */ } }
  var aktuell = tabsEl && tabsEl.getAttribute("data-app");
  var tabs = lesen();
  if (aktuell) {
    var hier = window.location.pathname + window.location.search;
    var t = tabs.filter(function (x) { return x.k === aktuell; })[0];
    if (t) { t.u = hier; }
    else {
      tabs.push({ k: aktuell, t: tabsEl.getAttribute("data-titel"), i: tabsEl.getAttribute("data-icon"), u: hier });
      while (tabs.length > MAX_TABS) {
        var weg = tabs.findIndex(function (x) { return x.k !== aktuell; });
        tabs.splice(weg, 1);
      }
    }
    schreiben(tabs);
  }
  function zeichnen() {
    if (!tabsEl) return;
    tabsEl.innerHTML = "";
    tabs.forEach(function (t) {
      var a = document.createElement("a");
      a.className = "appkopf-tab" + (t.k === aktuell ? " aktiv" : "");
      a.href = t.u || (erlaubt[t.k] && erlaubt[t.k].url);
      a.setAttribute("data-tab", t.k);
      if (t.k === aktuell) a.setAttribute("aria-current", "page");
      var i = document.createElement("span"); i.className = "tab-icon"; i.setAttribute("aria-hidden", "true"); i.textContent = t.i || "";
      var n = document.createElement("span"); n.className = "tab-text"; n.textContent = t.t;
      var x = document.createElement("button");
      x.type = "button"; x.className = "tab-zu"; x.textContent = "×"; x.title = "Tab schließen (Alt+W)";
      x.setAttribute("aria-label", t.t + " schließen");
      x.addEventListener("click", function (e) { e.preventDefault(); e.stopPropagation(); schliessen(t.k); });
      a.appendChild(i); a.appendChild(n); a.appendChild(x);
      a.title = t.t;
      tabsEl.appendChild(a);
    });
  }
  function schliessen(k) {
    var i = tabs.findIndex(function (x) { return x.k === k; });
    if (i < 0) return;
    tabs.splice(i, 1);
    schreiben(tabs);
    if (k === aktuell) {
      var ziel = tabs[i] || tabs[i - 1];
      gehe(ziel ? ziel.u : body.getAttribute("data-start") || "/");
    } else zeichnen();
  }
  function blaettern(richtung) {
    if (!tabs.length) return;
    var i = tabs.findIndex(function (x) { return x.k === aktuell; });
    var n = i < 0 ? (richtung > 0 ? 0 : tabs.length - 1) : (i + richtung + tabs.length) % tabs.length;
    if (tabs[n].k !== aktuell) gehe(tabs[n].u);
  }
  zeichnen();

  // ---------- Dialoge ----------
  function oeffnen(d) {
    if (!d) return;
    var offen = offenerDialog();
    if (offen && offen !== d) offen.close();
    if (!d.open) d.showModal();
  }
  document.querySelectorAll("dialog.wechsel-dialog, dialog.palette-dialog, dialog.tasten-dialog").forEach(function (d) {
    // Klick auf den abgedunkelten Rand schließt
    d.addEventListener("click", function (e) { if (e.target === d) d.close(); });
    d.querySelectorAll("[data-schliessen]").forEach(function (b) { b.addEventListener("click", function () { d.close(); }); });
  });

  // Schnellwechsel
  var wechsel = document.getElementById("wechsel"), filter = document.getElementById("wechsel-filter");
  function wechselAuf() {
    oeffnen(wechsel);
    if (filter) { filter.value = ""; filtern(); if (window.matchMedia("(pointer:fine)").matches) filter.focus(); }
  }
  function filtern() {
    var q = (filter.value || "").trim().toLowerCase();
    wechsel.querySelectorAll(".wechsel-gruppe").forEach(function (g) {
      var sichtbar = 0;
      g.querySelectorAll(".wechsel-app").forEach(function (a) {
        var ja = !q || a.getAttribute("data-suche").indexOf(q) >= 0;
        a.hidden = !ja; if (ja) sichtbar++;
      });
      g.hidden = !sichtbar;
    });
  }
  if (filter) {
    filter.addEventListener("input", filtern);
    filter.addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        var erste = wechsel.querySelector(".wechsel-gruppe:not([hidden]) .wechsel-app:not([hidden])");
        if (erste) { e.preventDefault(); gehe(erste.href); }
      } else if (e.key === "ArrowDown") {
        var a = wechsel.querySelector(".wechsel-app:not([hidden])"); if (a) { e.preventDefault(); a.focus(); }
      }
    });
  }
  // Pfeiltasten im Raster des Schnellwechsels
  if (wechsel) wechsel.addEventListener("keydown", function (e) {
    var a = e.target.closest(".wechsel-app");
    if (!a || !/^Arrow(Left|Right|Up|Down)$/.test(e.key)) return;
    var liste = Array.prototype.filter.call(wechsel.querySelectorAll(".wechsel-app"), function (x) { return !x.hidden && !x.closest("[hidden]"); });
    var i = liste.indexOf(a), r = a.getBoundingClientRect(), ziel = null;
    if (e.key === "ArrowLeft") ziel = liste[i - 1];
    else if (e.key === "ArrowRight") ziel = liste[i + 1];
    else {
      var best = Infinity;
      liste.forEach(function (k) {
        var q = k.getBoundingClientRect();
        var weiter = e.key === "ArrowDown" ? q.top > r.top + 4 : q.top < r.top - 4;
        if (!weiter) return;
        var abst = Math.abs(q.top - r.top) * 4 + Math.abs(q.left - r.left);
        if (abst < best) { best = abst; ziel = k; }
      });
    }
    if (ziel) { e.preventDefault(); ziel.focus(); }
  });
  var wk = document.getElementById("wechsel-knopf");
  if (wk) wk.addEventListener("click", wechselAuf);
  document.querySelectorAll("[data-wechsel]").forEach(function (b) { b.addEventListener("click", wechselAuf); });
  document.querySelectorAll("[data-dialog]").forEach(function (b) {
    b.addEventListener("click", function () {
      var m = document.getElementById("benutzer-menue"); if (m) m.open = false;
      oeffnen(document.getElementById(b.getAttribute("data-dialog")));
    });
  });

  // Benutzermenü: Klick daneben oder Esc schließt
  var menue = document.getElementById("benutzer-menue");
  document.addEventListener("click", function (e) { if (menue && menue.open && !menue.contains(e.target)) menue.open = false; });

  // ---------- Schnellsuche / Befehlspalette ----------
  var palette = document.getElementById("palette"), eingabe = document.getElementById("palette-eingabe");
  var liste = document.getElementById("palette-liste");
  var timer = null, anfrage = 0, eintraege = [], gewaehlt = 0, serverGruppen = [];
  function normal(s) { return (s || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, ""); }
  function appTreffer(q) {
    if (!q) return [];
    var n = normal(q);
    return APPS.map(function (a) {
      var t = normal(a.titel), rang = t.indexOf(n) === 0 ? 0 : t.indexOf(n) > 0 ? 1 : normal(a.text + " " + a.gruppe).indexOf(n) >= 0 ? 2 : -1;
      return { a: a, rang: rang };
    }).filter(function (x) { return x.rang >= 0; }).sort(function (x, y) { return x.rang - y.rang; }).slice(0, 6)
      .map(function (x) { return { titel: x.a.titel, unter: x.a.gruppe + " · " + x.a.text, icon: x.a.icon, url: x.a.url }; });
  }
  function zeile(e, index) {
    var li = document.createElement("li");
    li.setAttribute("role", "option"); li.id = "palette-t" + index;
    li.className = "palette-eintrag" + (index === gewaehlt ? " aktiv" : "");
    li.setAttribute("aria-selected", index === gewaehlt ? "true" : "false");
    var i = document.createElement("span"); i.className = "palette-icon"; i.textContent = e.icon || "•"; i.setAttribute("aria-hidden", "true");
    var t = document.createElement("span"); t.className = "palette-text";
    var b = document.createElement("strong"); b.textContent = e.titel; t.appendChild(b);
    if (e.unter) { var s = document.createElement("small"); s.textContent = e.unter; t.appendChild(s); }
    li.appendChild(i); li.appendChild(t);
    li.addEventListener("mousedown", function (ev) { ev.preventDefault(); gehe(e.url); });
    li.addEventListener("mousemove", function () { if (gewaehlt !== index) { gewaehlt = index; markieren(); } });
    return li;
  }
  function zeichnePalette() {
    var q = eingabe.value.trim();
    var gruppen = [];
    var apps = appTreffer(q);
    if (apps.length) gruppen.push({ titel: "Apps", eintraege: apps });
    gruppen = gruppen.concat(serverGruppen);
    if (q) gruppen.push({ titel: "", eintraege: [{ titel: "Überall suchen nach „" + q + "“", unter: "Teilesuche mit allen Treffern",
      icon: "🔍", url: palette.getAttribute("data-suche") + "?q=" + encodeURIComponent(q) }] });
    if (!q) gruppen.push({ titel: "Apps", eintraege: APPS.slice(0, 8).map(function (a) { return { titel: a.titel, unter: a.text, icon: a.icon, url: a.url }; }) });
    liste.innerHTML = ""; eintraege = [];
    gruppen.forEach(function (g) {
      if (g.titel) { var h = document.createElement("li"); h.className = "palette-gruppe"; h.setAttribute("role", "presentation"); h.textContent = g.titel; liste.appendChild(h); }
      g.eintraege.forEach(function (e) { liste.appendChild(zeile(e, eintraege.length)); eintraege.push(e); });
    });
    if (gewaehlt >= eintraege.length) gewaehlt = 0;
    markieren();
  }
  function markieren() {
    liste.querySelectorAll(".palette-eintrag").forEach(function (li, i) {
      li.classList.toggle("aktiv", i === gewaehlt); li.setAttribute("aria-selected", i === gewaehlt ? "true" : "false");
      if (i === gewaehlt) { eingabe.setAttribute("aria-activedescendant", li.id); li.scrollIntoView({ block: "nearest" }); }
    });
  }
  function laden() {
    var q = eingabe.value.trim(), nr = ++anfrage;
    if (q.length < 2) { serverGruppen = []; zeichnePalette(); return; }
    fetch(palette.getAttribute("data-url") + "?q=" + encodeURIComponent(q), { credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (r) { return r.ok ? r.json() : { gruppen: [] }; })
      .then(function (d) { if (nr === anfrage) { serverGruppen = d.gruppen || []; zeichnePalette(); } })
      .catch(function () { /* offline: nur Apps */ });
  }
  function paletteAuf() {
    if (!palette) return;
    oeffnen(palette);
    eingabe.value = ""; serverGruppen = []; gewaehlt = 0; zeichnePalette(); eingabe.focus();
  }
  if (palette) {
    eingabe.addEventListener("input", function () { gewaehlt = 0; zeichnePalette(); clearTimeout(timer); timer = setTimeout(laden, 180); });
    eingabe.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { e.preventDefault(); gewaehlt = Math.min(gewaehlt + 1, eintraege.length - 1); markieren(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); gewaehlt = Math.max(gewaehlt - 1, 0); markieren(); }
      else if (e.key === "Enter") { e.preventDefault(); if (eintraege[gewaehlt]) gehe(eintraege[gewaehlt].url); }
    });
    var sk = document.getElementById("such-knopf");
    if (sk) sk.addEventListener("click", paletteAuf);
    document.querySelectorAll("[data-palette]").forEach(function (b) { b.addEventListener("click", paletteAuf); });
  }

  // ---------- Tasten ----------
  document.addEventListener("keydown", function (e) {
    var strg = e.ctrlKey || e.metaKey;
    // Strg+K: Schnellsuche (auch aus Eingabefeldern heraus)
    if (strg && !e.shiftKey && !e.altKey && (e.key === "k" || e.key === "K")) {
      if (palette) { e.preventDefault(); palette.open ? palette.close() : paletteAuf(); }
      return;
    }
    // Strg+Leertaste: Schnellwechsel
    if (strg && !e.altKey && e.key === " " && wechsel) { e.preventDefault(); wechsel.open ? wechsel.close() : wechselAuf(); return; }
    if (offenerDialog()) return;
    // Tabs: Alt+Bild↓/↑ überall, Strg+Tab nur im PC-Programm (im Browser gehört die Taste dem Browser)
    if (e.altKey && !strg && (e.key === "PageDown" || e.key === "PageUp")) { e.preventDefault(); blaettern(e.key === "PageDown" ? 1 : -1); return; }
    if (istPcProgramm && e.ctrlKey && e.key === "Tab") { e.preventDefault(); blaettern(e.shiftKey ? -1 : 1); return; }
    if ((e.altKey && !strg && (e.key === "w" || e.key === "W")) || (istPcProgramm && e.ctrlKey && !e.shiftKey && (e.key === "w" || e.key === "W"))) {
      if (aktuell) { e.preventDefault(); schliessen(aktuell); }
      return;
    }
    // Strg+1–9: die ersten neun Icons der eigenen Startseite (nicht beim Bearbeiten der Startseite)
    if (strg && !e.altKey && !e.shiftKey && /^[1-9]$/.test(e.key) && !document.querySelector(".start-icons.anordnen")) {
      var ziel = document.querySelector('a[data-strg="' + e.key + '"]');
      if (ziel) { e.preventDefault(); gehe(ziel.href); }
    }
  });
})();
