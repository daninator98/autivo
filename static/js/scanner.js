/* Autivo – Barcode-Scan mit der Handykamera.
   Jedes Eingabefeld mit data-scan bekommt einen 📷-Knopf. Erkannt wird mit der BarcodeDetector-API des Browsers
   (Chrome/Edge auf Android, Desktop). Fehlt sie (z. B. iPhone), wird – falls vorhanden – die mitgelieferte
   Bibliothek /static/js/vendor/zxing.min.js geladen; sonst Hinweis „bitte eintippen oder Hand-Scanner“.
   data-scan="absenden": nach dem Scan Formular abschicken. data-scan="zaehlen": Ereignis "autivo:scan" auslösen,
   Seite zählt selbst (Wareneingang). Hand-Scanner (Tastatur-Emulation mit Enter) funktionieren ohne dies. */
(function () {
  "use strict";
  var FORMATE = ["ean_13", "ean_8", "upc_a", "upc_e", "code_128", "code_39", "code_93", "itf", "codabar", "qr_code"];
  var overlay, video, info, strom, laeuft = false, ziel = null, detektor = null, zxing = null;

  function piep() {
    try {
      var ctx = new (window.AudioContext || window.webkitAudioContext)(), o = ctx.createOscillator();
      o.frequency.value = 1400; o.connect(ctx.destination); o.start(); o.stop(ctx.currentTime + 0.08);
    } catch (e) { /* ohne Ton */ }
    if (navigator.vibrate) navigator.vibrate(60);
  }

  function baueOverlay() {
    if (overlay) return;
    overlay = document.createElement("div");
    overlay.className = "scan-overlay";
    overlay.innerHTML = '<div class="scan-box"><video playsinline muted></video><div class="scan-rahmen"></div>' +
      '<div class="scan-info">Barcode in den Rahmen halten …</div>' +
      '<button type="button" class="btn scan-zu">Schließen</button></div>';
    document.body.appendChild(overlay);
    video = overlay.querySelector("video");
    info = overlay.querySelector(".scan-info");
    overlay.querySelector(".scan-zu").addEventListener("click", stopp);
    overlay.addEventListener("click", function (e) { if (e.target === overlay) stopp(); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && laeuft) stopp(); });
  }

  function ladeZxing() {
    return new Promise(function (ok, fehler) {
      if (window.ZXingBrowser) return ok(window.ZXingBrowser);
      var s = document.createElement("script");
      s.src = (window.AUTIVO_STATIC || "/static/") + "js/vendor/zxing.min.js";
      s.onload = function () { window.ZXingBrowser ? ok(window.ZXingBrowser) : fehler(); };
      s.onerror = fehler;
      document.head.appendChild(s);
    });
  }

  function bereit() {
    if (detektor || zxing) return Promise.resolve();
    if ("BarcodeDetector" in window) {
      return window.BarcodeDetector.getSupportedFormats().then(function (da) {
        var f = FORMATE.filter(function (x) { return da.indexOf(x) >= 0; });
        detektor = new window.BarcodeDetector(f.length ? { formats: f } : undefined);
      });
    }
    return ladeZxing().then(function (Z) { zxing = new Z.BrowserMultiFormatReader(); });
  }

  var letzter = "", letzterZeit = 0, pause = false;

  function treffer(code) {
    code = String(code || "").trim();
    if (!code || !ziel) return;
    if (pause) { if (code === letzter) letzterZeit = Date.now(); return; }
    var feld = ziel, modus = feld.getAttribute("data-scan"), jetzt = Date.now();
    if (modus === "zaehlen") {
      // Derselbe Code zählt erst wieder, wenn er mind. 1,2 s nicht im Bild war (Teil weggelegt, nächstes hingehalten).
      // Solange er sichtbar bleibt, wird nur die „zuletzt gesehen“-Zeit verlängert – kein Mehrfachzählen.
      if (code === letzter && jetzt - letzterZeit < 1200) {
        letzterZeit = jetzt;
        if (laeuft && detektor) setTimeout(schleife, 150);
        return;
      }
      letzter = code; letzterZeit = jetzt; pause = true;
      piep();
      feld.dispatchEvent(new CustomEvent("autivo:scan", { bubbles: true, detail: { code: code } }));
      var m = document.getElementById("we-meldung");
      info.textContent = (m && m.textContent ? m.textContent : "✓ " + code) + " – nächstes Teil …";
      setTimeout(function () { pause = false; letzterZeit = Date.now(); if (laeuft && detektor) schleife(); }, 900);
      return;
    }
    piep();
    if (laeuft || overlay) stopp();
    feld.value = code;
    feld.dispatchEvent(new Event("input", { bubbles: true }));
    if (modus === "absenden" && feld.form) {
      feld.form.requestSubmit ? feld.form.requestSubmit() : feld.form.submit();
    } else {
      feld.focus();
    }
  }

  function schleife() {
    if (!laeuft || !detektor || pause) return;
    detektor.detect(video).then(function (codes) {
      if (codes && codes.length) return treffer(codes[0].rawValue);
      setTimeout(schleife, 120);
    }).catch(function () { setTimeout(schleife, 250); });
  }

  function nativ(feld) {
    // Handy-App: Scanner des Betriebssystems. „zaehlen“: weiter scannen, bis abgebrochen wird.
    var modus = feld.getAttribute("data-scan");
    function einmal() {
      window.AutivoApp.scannen().then(function (code) {
        if (!code) return;                          // abgebrochen
        if (modus === "zaehlen") {
          piep();
          feld.dispatchEvent(new CustomEvent("autivo:scan", { bubbles: true, detail: { code: code } }));
          setTimeout(einmal, 400);
        } else {
          ziel = feld; treffer(code);
        }
      }).catch(function (e) { alert((e && e.message) || "Scanner nicht verfügbar – bitte Nummer eintippen."); });
    }
    einmal();
  }

  function start(feld) {
    if (window.AutivoApp && window.AutivoApp.nativerScanner) return nativ(feld);
    ziel = feld; pause = false; letzter = "";
    baueOverlay();
    overlay.classList.add("offen");
    info.textContent = "Kamera wird gestartet …";
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      info.textContent = "Kamera nicht verfügbar (nur über https). Bitte Nummer eintippen.";
      return;
    }
    bereit().then(function () {
      laeuft = true;
      if (zxing) {
        info.textContent = "Barcode in den Rahmen halten …";
        return zxing.decodeFromConstraints({ video: { facingMode: "environment" } }, video, function (r) {
          if (r && laeuft) treffer(r.getText());
        }).then(function (c) { strom = c; });
      }
      return navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment", width: { ideal: 1280 } }, audio: false })
        .then(function (s) {
          strom = s; video.srcObject = s;
          return video.play();
        }).then(function () { info.textContent = "Barcode in den Rahmen halten …"; schleife(); });
    }).catch(function (e) {
      laeuft = false;
      var name = e && e.name;
      info.textContent = name === "NotAllowedError"
        ? "Kamera-Zugriff wurde abgelehnt. Bitte in den Browser-Einstellungen erlauben (iPhone: Einstellungen › Safari › Kamera)."
        : (name === "NotFoundError" || name === "OverconstrainedError") ? "Keine Kamera gefunden. Bitte Nummer eintippen."
        : name === "NotReadableError" ? "Die Kamera wird gerade von einer anderen App benutzt."
        : "Barcode-Lesen mit der Kamera ist hier nicht möglich. Bitte Nummer eintippen oder Hand-Scanner nutzen.";
    });
  }

  function stopp() {
    laeuft = false;
    if (strom) {
      if (strom.stop) strom.stop();                       // zxing-Steuerung
      if (strom.getTracks) strom.getTracks().forEach(function (t) { t.stop(); });
      strom = null;
    }
    if (video) { video.pause(); video.srcObject = null; }
    if (overlay) overlay.classList.remove("offen");
  }

  function knopfFuer(feld) {
    if (feld.dataset.scanKnopf) return;
    feld.dataset.scanKnopf = "1";
    var k = document.createElement("button");
    k.type = "button";
    k.className = "scan-knopf";
    k.title = "Barcode mit der Kamera scannen";
    k.setAttribute("aria-label", "Barcode mit der Kamera scannen");
    k.textContent = "📷";
    k.addEventListener("click", function () { start(feld); });
    feld.insertAdjacentElement("afterend", k);
  }

  function init() {
    // Knopf nur auf Geräten mit Kamera-Schnittstelle (Handy/Tablet/Laptop über https oder localhost)
    var app = window.AutivoApp && window.AutivoApp.nativerScanner;
    if (!app && (!window.isSecureContext || !navigator.mediaDevices)) return;
    document.querySelectorAll("input[data-scan]").forEach(knopfFuer);
  }
  window.AutivoScanner = { start: start, stopp: stopp, init: init };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
