/* Autivo – Firmen-Design: Live-Vorschau (Startseite, Belegmaske, Anmeldung, Handy), Kontrastprüfung,
   „Farben aus Logo übernehmen“ (Canvas, nur im Browser), Eingabe zurück, Upload-Vorprüfung (Größe/Typ).
   Gespeichert und endgültig geprüft wird auf dem Server (kern/design.py). */
(function () {
  "use strict";
  var form = document.getElementById("design-form");
  if (!form) return;
  var vorschau = document.getElementById("vorschau");
  var standardName = JSON.parse(document.getElementById("design-standardname").textContent || '""') || "Autivo";
  var verlauf = [], zurueck = document.getElementById("vorschau-zurueck");
  var logoUrl = { hell: (document.getElementById("logo-hell-bild") || {}).src || "", dunkel: (document.getElementById("logo-dunkel-bild") || {}).src || "" };
  var bildUrl = (form.querySelector(".nur-bild img") || {}).src || "";

  // ---- Farbrechnung wie auf dem Server ----
  function rgb(h) { h = h.replace("#", ""); return [0, 2, 4].map(function (i) { return parseInt(h.substr(i, 2), 16); }); }
  function hex(c) { return "#" + c.map(function (x) { return ("0" + Math.max(0, Math.min(255, Math.round(x))).toString(16)).slice(-2); }).join(""); }
  function mischen(a, b, t) { var x = rgb(a), y = rgb(b); return hex(x.map(function (v, i) { return v + (y[i] - v) * t; })); }
  function leucht(h) { return rgb(h).map(function (c) { c /= 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); })
    .reduce(function (s, c, i) { return s + c * [0.2126, 0.7152, 0.0722][i]; }, 0); }
  function kontrast(a, b) { var x = leucht(a), y = leucht(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); }
  function text(h) { return kontrast(h, "#ffffff") >= kontrast(h, "#111827") ? "#ffffff" : "#111827"; }
  function lesbar(f) { for (var i = 0; i < 12 && kontrast(f, "#ffffff") < 4.5; i++) f = mischen(f, "#000000", 0.15); return f; }

  var SCHRIFT = {
    system: '"Segoe UI", system-ui, -apple-system, Roboto, sans-serif',
    rund: '"Nunito", "Varela Round", "Segoe UI", "Trebuchet MS", system-ui, sans-serif',
    schmal: '"Bahnschrift", "DIN Alternate", "Roboto Condensed", "Arial Narrow", system-ui, sans-serif',
    klassisch: 'Georgia, "Cambria", "Times New Roman", serif',
    mono: '"Cascadia Mono", "Consolas", "SF Mono", ui-monospace, monospace'
  };

  function wert(name) {
    var el = form.elements[name];
    if (!el) return "";
    if (el.length && !el.tagName) { for (var i = 0; i < el.length; i++) if (el[i].checked) return el[i].value; return ""; }
    if (el.type === "checkbox") return el.checked;
    return el.value;
  }
  function zustand() {
    var z = {};
    ["firmenname", "slogan", "begruessung", "hauptfarbe", "akzentfarbe", "kopffarbe", "hintergrund", "hintergrund_farbe",
     "hintergrund_farbe2", "abdunkeln", "icon_form", "icon_stil", "schrift"].forEach(function (n) { z[n] = wert(n); });
    return z;
  }
  function setzen(z) {
    Object.keys(z).forEach(function (n) {
      var el = form.elements[n];
      if (!el) return;
      if (el.length && !el.tagName) { for (var i = 0; i < el.length; i++) el[i].checked = el[i].value === z[n]; }
      else el.value = z[n];
    });
  }

  function zeichnen() {
    var z = zustand();
    var haupt = z.hauptfarbe, kopf = z.kopffarbe, akzent = z.akzentfarbe, hg = z.hintergrund_farbe, hg2 = z.hintergrund_farbe2;
    var s = vorschau.style;
    s.setProperty("--v-haupt", lesbar(haupt)); s.setProperty("--v-haupt-text", text(haupt));
    s.setProperty("--v-kopf", kopf); s.setProperty("--v-kopf-text", text(kopf));
    s.setProperty("--v-akzent", akzent);
    s.setProperty("--v-schrift", SCHRIFT[z.schrift] || SCHRIFT.system);
    s.setProperty("--v-start-text", z.hintergrund === "bild" ? "#ffffff" : text(hg));
    var flaeche = hg;
    if (z.hintergrund === "verlauf") flaeche = "linear-gradient(160deg," + hg + "," + hg2 + ")";
    if (z.hintergrund === "bild") {
      var dunkel = (Number(z.abdunkeln) || 0) / 100;
      flaeche = "linear-gradient(rgba(0,0,0," + dunkel + "),rgba(0,0,0," + dunkel + "))" + (bildUrl ? ",url(\"" + bildUrl + "\") center/cover" : "," + hg);
    }
    s.setProperty("--v-flaeche", flaeche);
    vorschau.className = "vorschau icons-" + z.icon_form + " icons-" + z.icon_stil;
    var name = z.firmenname || standardName;
    vorschau.querySelectorAll(".vs-name").forEach(function (el) { el.textContent = name; });
    vorschau.querySelectorAll(".vs-slogan").forEach(function (el) { el.textContent = z.slogan; });
    vorschau.querySelectorAll(".vs-begruessung").forEach(function (el) { el.textContent = z.begruessung; });
    vorschau.querySelectorAll(".vs-logo-hell").forEach(function (el) { el.style.backgroundImage = logoUrl.hell ? "url(\"" + logoUrl.hell + "\")" : ""; el.hidden = !logoUrl.hell; });
    vorschau.querySelectorAll(".vs-logo-dunkel").forEach(function (el) { el.style.backgroundImage = logoUrl.dunkel ? "url(\"" + logoUrl.dunkel + "\")" : ""; el.hidden = !logoUrl.dunkel; });
    form.querySelectorAll(".nur-bild").forEach(function (el) { el.hidden = z.hintergrund !== "bild"; });
    form.querySelectorAll(".nur-verlauf").forEach(function (el) { el.hidden = z.hintergrund !== "verlauf"; });
    var out = document.getElementById("abdunkeln-wert"); if (out) out.textContent = z.abdunkeln;
    pruefen(z);
  }

  function pruefen(z) {
    var hinweise = [];
    var k = kontrast(z.hauptfarbe, "#ffffff");
    if (k < 3) hinweise.push(["warnung", "Hauptfarbe ist auf Weiß schwer lesbar (" + k.toFixed(1) + ":1) – Links werden automatisch abgedunkelt."]);
    k = kontrast(z.kopffarbe, text(z.kopffarbe));
    if (k < 4.5) hinweise.push(["warnung", "Schrift in der Kopfleiste schwach lesbar (" + k.toFixed(1) + ":1)."]);
    if (z.hintergrund !== "bild") {
      k = kontrast(z.hintergrund_farbe, text(z.hintergrund_farbe));
      if (k < 4.5) hinweise.push(["warnung", "Text auf dem Startseiten-Hintergrund schwach lesbar (" + k.toFixed(1) + ":1)."]);
    } else if ((Number(z.abdunkeln) || 0) < 25) {
      hinweise.push(["warnung", "Bei hellen Bildern das Abdunkeln auf mindestens 30 % stellen, damit die Schrift lesbar bleibt."]);
    }
    if (!hinweise.length) hinweise.push(["ok", "Kontrast in Ordnung – alles gut lesbar."]);
    var ul = document.getElementById("kontrast-liste");
    ul.innerHTML = "";
    hinweise.forEach(function (h) { var li = document.createElement("li"); li.className = h[0]; li.textContent = (h[0] === "ok" ? "✓ " : "⚠ ") + h[1]; ul.appendChild(li); });
  }

  // ---- Eingabe zurück (vor dem Speichern) ----
  var letzter = JSON.stringify(zustand());
  form.addEventListener("focusin", function () { letzter = JSON.stringify(zustand()); });
  form.addEventListener("change", function () {
    if (letzter !== JSON.stringify(zustand())) { verlauf.push(letzter); zurueck.disabled = false; letzter = JSON.stringify(zustand()); }
    zeichnen();
  });
  form.addEventListener("input", zeichnen);
  zurueck.addEventListener("click", function () {
    if (!verlauf.length) return;
    setzen(JSON.parse(verlauf.pop())); letzter = JSON.stringify(zustand());
    zurueck.disabled = !verlauf.length; zeichnen();
  });

  // ---- Uploads: Vorprüfung im Browser + Vorschau ----
  function dateiWahl(input, art) {
    input.addEventListener("change", function () {
      var f = input.files[0];
      if (!f) return;
      var max = Number(input.getAttribute("data-max") || 2) * 1024 * 1024;
      if (f.size > max) { alert("Die Datei ist zu groß – höchstens " + input.getAttribute("data-max") + " MB."); input.value = ""; return; }
      if (!/^image\/(png|jpeg|gif|webp|svg\+xml)$/.test(f.type)) { alert("Nur Bilder erlaubt: PNG, JPG, GIF, WebP oder SVG."); input.value = ""; return; }
      var u = URL.createObjectURL(f);
      if (art === "bild") bildUrl = u; else logoUrl[art] = u;
      zeichnen();
    });
  }
  dateiWahl(document.getElementById("logo_hell"), "hell");
  dateiWahl(document.getElementById("logo_dunkel"), "dunkel");
  if (document.getElementById("hintergrund_bild")) dateiWahl(document.getElementById("hintergrund_bild"), "bild");

  // ---- Farben aus Logo ----
  document.getElementById("farben-aus-logo").addEventListener("click", function () {
    var status = document.getElementById("logo-status");
    var quelle = logoUrl.hell || logoUrl.dunkel;
    if (!quelle) { status.textContent = "Bitte zuerst ein Logo wählen."; return; }
    var img = new Image();
    img.onload = function () {
      var c = document.createElement("canvas"), w = 64, h = Math.max(1, Math.round(64 * (img.naturalHeight || 64) / (img.naturalWidth || 64)));
      c.width = w; c.height = h;
      var ctx = c.getContext("2d");
      ctx.drawImage(img, 0, 0, w, h);
      var daten;
      try { daten = ctx.getImageData(0, 0, w, h).data; } catch (e) { status.textContent = "Farben konnten nicht gelesen werden."; return; }
      var eimer = {};
      for (var i = 0; i < daten.length; i += 4) {
        if (daten[i + 3] < 128) continue;
        var r = daten[i], g = daten[i + 1], b = daten[i + 2];
        var max = Math.max(r, g, b), min = Math.min(r, g, b);
        if (max > 235 && min > 235) continue;           // weiß
        if (max < 25) continue;                         // schwarz
        if (max - min < 20) continue;                   // grau
        var key = [r >> 4, g >> 4, b >> 4].join(",");
        eimer[key] = eimer[key] || { n: 0, r: 0, g: 0, b: 0 };
        eimer[key].n++; eimer[key].r += r; eimer[key].g += g; eimer[key].b += b;
      }
      var liste = Object.keys(eimer).map(function (k) { var e = eimer[k]; return { n: e.n, farbe: hex([e.r / e.n, e.g / e.n, e.b / e.n]) }; })
        .sort(function (a, b) { return b.n - a.n; });
      if (!liste.length) { status.textContent = "Im Logo wurden keine kräftigen Farben gefunden."; return; }
      verlauf.push(JSON.stringify(zustand())); zurueck.disabled = false;
      form.elements.hauptfarbe.value = liste[0].farbe;
      var zweite = liste.filter(function (x) { return kontrast(x.farbe, liste[0].farbe) > 1.6; })[0];
      if (zweite) form.elements.akzentfarbe.value = zweite.farbe;
      form.elements.kopffarbe.value = mischen(liste[0].farbe, "#000000", 0.65);
      status.textContent = "Übernommen – vor dem Speichern prüfen.";
      zeichnen();
    };
    img.onerror = function () { status.textContent = "Logo konnte nicht geladen werden."; };
    img.src = quelle;
  });

  // ---- Reiter der Vorschau ----
  document.querySelectorAll("[data-vorschau]").forEach(function (b) {
    b.addEventListener("click", function () {
      document.querySelectorAll("[data-vorschau]").forEach(function (x) { x.classList.toggle("aktiv", x === b); x.setAttribute("aria-selected", x === b ? "true" : "false"); });
      vorschau.querySelectorAll("[data-ansicht]").forEach(function (v) { v.hidden = v.getAttribute("data-ansicht") !== b.getAttribute("data-vorschau"); });
    });
  });
  zeichnen();
})();
