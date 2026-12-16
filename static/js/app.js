/* Autivo als App: Web-App (PWA), PC-Programm (Tauri) und Handy-App (Capacitor) – eine Datei für alle.
 *
 * Die Oberfläche ist überall dieselbe Server-Seite. Hier kommen nur die Geräte-Extras dazu:
 *  - Web-App: Service Worker (installierbar, „Keine Verbindung“-Seite)
 *  - Handy-App: Barcode-Scanner des Systems, Push-Benachrichtigungen, Anmeldung per Fingerabdruck/Face ID,
 *    Zurück-Taste (Android)
 *  - PC-Programm: Kassenbons ohne Druckdialog auf den Bondrucker, Strg+P druckt, Strg+Shift+R lädt neu
 *    (F5, Strg+W u. a. gehören Autivo – die Browser-Kürzel sind im Programm abgeschaltet)
 * Das Geräte-Token liegt nur im geschützten Speicher des Telefons (Android Keystore / iOS Keychain), nie im Browser.
 */
(function () {
  "use strict";
  var cap = window.Capacitor && window.Capacitor.isNativePlatform && window.Capacitor.isNativePlatform() ? window.Capacitor : null;
  var tauri = window.__TAURI__ || null;
  var P = cap ? (cap.Plugins || {}) : {};
  var plattform = cap ? cap.getPlatform() : (tauri ? "desktop" : "web");
  var SERVER = location.origin;               // Schlüssel für den geschützten Speicher
  var MERKER = "autivo_app";                   // {benutzer, biometrie: true|false} – kein Geheimnis
  var benutzer = document.body ? document.body.getAttribute("data-benutzer") : null;

  document.documentElement.classList.add("plattform-" + plattform);
  if (cap || tauri) document.documentElement.classList.add("app-nativ");
  if (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches) document.documentElement.classList.add("app-installiert");

  function merker() { try { return JSON.parse(localStorage.getItem(MERKER) || "{}"); } catch (e) { return {}; } }
  function merke(w) { localStorage.setItem(MERKER, JSON.stringify(w)); }
  function csrf() { var m = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/); return m ? decodeURIComponent(m[1]) : ""; }

  function api(pfad, daten, token) {
    var kopf = { "Content-Type": "application/json", "Accept": "application/json" };
    if (token) kopf.Authorization = "Bearer " + token; else kopf["X-CSRFToken"] = csrf();
    return fetch(pfad, { method: "POST", headers: kopf, credentials: token ? "omit" : "same-origin", body: JSON.stringify(daten || {}) })
      .then(function (r) { return r.json().then(function (j) { j.status = r.status; return j; }); });
  }

  // --- Web-App und PC-Programm: Service Worker (Offline-Seite). Handy-Apps haben ihre eigene Startseite dafür. ---------
  if (!cap && "serviceWorker" in navigator && window.isSecureContext) {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function () {});
  }

  window.AutivoApp = {
    plattform: plattform,
    nativ: !!(cap || tauri),
    nativerScanner: !!(cap && P.BarcodeScanner),
    scannen: function () {
      // Scanner des Systems (Android: Google-Code-Scanner, iPhone: ML Kit) – eigenes Kamerabild, schnell und zuverlässig
      var BS = P.BarcodeScanner;
      var bereit = plattform === "android"
        ? BS.isGoogleBarcodeScannerModuleAvailable().then(function (r) {
            if (!r.available) {
              BS.installGoogleBarcodeScannerModule();
              throw new Error("Scanner wird eingerichtet – bitte gleich noch einmal tippen.");
            }
          })
        : BS.requestPermissions().then(function (r) {
            if (r.camera !== "granted" && r.camera !== "limited") throw new Error("Bitte in den Einstellungen die Kamera für Autivo erlauben.");
          });
      return bereit.then(function () { return BS.scan(); }).then(function (r) {
        return r && r.barcodes && r.barcodes.length ? r.barcodes[0].rawValue : "";
      }).catch(function (e) {
        if (e && /cancel/i.test(String(e.message || e))) return "";
        throw e;
      });
    },
  };

  if (cap) handyApp();
  if (tauri) pcProgramm();

  // --- Handy-App ------------------------------------------------------------------------------------------------------
  function handyApp() {
    var Bio = P.NativeBiometric;

    // Foto-Felder (capture): in der App direkt die Kamera öffnen. Android erkennt die Kamera nur bei reinem „image/*“.
    document.querySelectorAll("input[type=file][capture]").forEach(function (f) {
      if (/image\//.test(f.accept || "")) f.accept = "image/*";
    });

    // Android: Scanner-Modul von Google Play gleich beim Start im Hintergrund holen (sonst wartet der erste Scan)
    if (plattform === "android" && P.BarcodeScanner && !sessionStorage.getItem("autivo_scanmodul")) {
      sessionStorage.setItem("autivo_scanmodul", "1");
      P.BarcodeScanner.isGoogleBarcodeScannerModuleAvailable().then(function (r) {
        if (!r.available) return P.BarcodeScanner.installGoogleBarcodeScannerModule();
      }).catch(function () {});
    }

    // Android: Zurück-Taste = eine Seite zurück, auf der Startseite App schließen
    if (P.App) P.App.addListener("backButton", function (e) {
      if (e.canGoBack && location.pathname !== "/") history.back(); else P.App.exitApp();
    });

    // Anmeldeseite: „Mit Fingerabdruck/Face ID anmelden“, wenn dieses Telefon dafür eingerichtet ist
    var anmeldeForm = document.querySelector('form input[name="password"]');
    if (anmeldeForm && Bio && merker().biometrie) {
      var form = anmeldeForm.form;
      var knopf = document.createElement("button");
      knopf.type = "button";
      knopf.className = "btn biometrie-knopf";
      knopf.textContent = plattform === "ios" ? "Mit Face ID / Touch ID anmelden" : "Mit Fingerabdruck anmelden";
      form.appendChild(knopf);
      knopf.addEventListener("click", biometrischAnmelden);
      biometrischAnmelden();                      // gleich beim Öffnen anbieten
    }

    function biometrischAnmelden() {
      Bio.verifyIdentity({ reason: "Bei Autivo anmelden", title: "Autivo", negativeButtonText: "Abbrechen" })
        .then(function () { return Bio.getCredentials({ server: SERVER }); })
        .then(function (z) { return api("/api/app/sitzung/", { weiter: new URLSearchParams(location.search).get("next") || "/" }, z.password); })
        .then(function (r) {
          if (r.ok) { location.href = r.weiter || "/"; return; }
          if (r.status === 401) {                  // abgelaufen oder überall abgemeldet
            Bio.deleteCredentials({ server: SERVER }).catch(function () {});
            merke({});
            alert("Die Anmeldung per Fingerabdruck ist abgelaufen. Bitte einmal mit Passwort anmelden.");
          } else if (r.passwort_aendern) {
            alert("Bitte zuerst mit Passwort anmelden und ein eigenes Passwort festlegen.");
          }
        }).catch(function () { /* abgebrochen: normal mit Passwort anmelden */ });
    }

    // Angemeldet: Gerät einmalig einrichten (Token, Fingerabdruck, Push)
    if (!benutzer) return;
    var m = merker();
    var einrichtung = m.benutzer === benutzer ? Promise.resolve(null) : geraetEinrichten(m);
    einrichtung.then(function () { pushAnmelden(); });

    function geraetEinrichten(alt) {
      var altesToken = Bio ? Bio.getCredentials({ server: SERVER }).then(function (z) { return z.password; }).catch(function () { return ""; })
                           : Promise.resolve("");
      return altesToken.then(function (t) {
        if (t) api("/api/app/abmelden/", {}, t).catch(function () {});   // anderer Benutzer auf diesem Telefon
        var info = P.Device ? P.Device.getInfo() : Promise.resolve({});
        var app = P.App ? P.App.getInfo().catch(function () { return {}; }) : Promise.resolve({});
        return Promise.all([info, app]).then(function (x) {
          var d = x[0], name = [d.manufacturer, d.model].filter(Boolean).join(" ") || (plattform === "ios" ? "iPhone" : "Android-Gerät");
          return api("/api/app/geraet/", { name: name, plattform: plattform, version: x[1].version || "" });
        });
      }).then(function (r) {
        if (!r.ok) return;                         // z. B. Passwort muss erst geändert werden: später erneut
        if (!Bio) { merke({ benutzer: benutzer, biometrie: false }); return; }
        return Bio.setCredentials({ username: benutzer, password: r.token, server: SERVER }).then(function () {
          return Bio.isAvailable().then(function (v) {
            var ja = v.isAvailable && confirm("Nächstes Mal per " + (plattform === "ios" ? "Face ID / Touch ID" : "Fingerabdruck") +
                                          " anmelden statt mit Passwort?");
            merke({ benutzer: benutzer, biometrie: !!ja });
          });
        });
      }).catch(function () { /* nächster Seitenaufruf versucht es erneut */ });
    }

    function pushAnmelden() {
      var FM = P.FirebaseMessaging;
      if (!FM || !Bio || sessionStorage.getItem("autivo_push")) return;
      sessionStorage.setItem("autivo_push", "1");
      if (plattform === "android" && FM.createChannel) {   // Kanal für „Teil eingetroffen“, „Neuer Online-Termin“ …
        FM.createChannel({ id: "autivo", name: "Autivo", description: "Wareneingang, Online-Termine", importance: 4 }).catch(function () {});
      }
      FM.requestPermissions().then(function (r) {
        if (r.receive !== "granted") return;
        return Promise.all([FM.getToken(), Bio.getCredentials({ server: SERVER })]).then(function (x) {
          return api("/api/app/push/", { push_token: x[0].token }, x[1].password);
        });
      }).catch(function () { /* Push nicht eingerichtet (z. B. ohne Firebase) – kein Problem */ });
      // Tipp auf eine Benachrichtigung öffnet die passende Seite
      FM.addListener("notificationActionPerformed", function (e) {
        var url = e && e.notification && e.notification.data && e.notification.data.url;
        if (url && url.charAt(0) === "/") location.href = url;
      });
    }
  }

  // --- PC-Programm -----------------------------------------------------------------------------------------------------
  function pcProgramm() {
    var invoke = tauri.core && tauri.core.invoke;
    var DRUCKER = "autivo_bondrucker";            // gewählter Bondrucker ("" = Windows-Standarddrucker)
    var dialogDruck = window.print.bind(window);

    // Kassenbon, Z-Bon, Gutschein: direkt auf den Bondrucker, ohne Druckdialog
    if (invoke && document.body && document.body.classList.contains("bon-seite")) {
      window.print = function () { bonDrucken(false); };
      var leiste = document.querySelector(".nur-bildschirm");
      if (leiste) {
        var aendern = document.createElement("button");
        aendern.type = "button"; aendern.className = "btn";
        aendern.textContent = "Bondrucker …";
        aendern.title = "Bondrucker wählen (wird auf diesem PC gemerkt)";
        aendern.addEventListener("click", function () { bonDrucken(true); });
        leiste.appendChild(aendern);
      }
    }

    function bonDrucken(neuWaehlen) {
      var gewaehlt = localStorage.getItem(DRUCKER);
      if (gewaehlt === null || neuWaehlen) { druckerWaehlen(); return; }
      invoke("still_drucken", { drucker: gewaehlt }).catch(function (fehler) {
        if (confirm(String(fehler) + "\n\nMit Druckdialog drucken?")) dialogDruck();
      });
    }

    function druckerWaehlen() {
      invoke("drucker_liste").then(function (liste) {
        var alt = localStorage.getItem(DRUCKER) || "";
        var box = document.createElement("div");
        box.className = "nur-bildschirm app-drucker";
        box.innerHTML = "<div class='karte'><h2>Bondrucker wählen</h2>" +
          "<p class='gedimmt'>Kassenbons gehen künftig ohne Rückfrage auf diesen Drucker. Änderbar über „Bondrucker …“.</p>" +
          "<select></select><div class='knoepfe'><button type='button' class='btn primaer' data-ok>Merken und drucken</button>" +
          "<button type='button' class='btn' data-dialog>Mit Druckdialog</button>" +
          "<button type='button' class='btn' data-ab>Abbrechen</button></div></div>";
        var sel = box.querySelector("select");
        [""].concat(liste).forEach(function (n) {
          var o = document.createElement("option");
          o.value = n; o.textContent = n || "Windows-Standarddrucker";
          if (n === alt) o.selected = true;
          sel.appendChild(o);
        });
        document.body.appendChild(box);
        sel.focus();
        box.addEventListener("click", function (e) {
          if (e.target.hasAttribute("data-ok")) { localStorage.setItem(DRUCKER, sel.value); box.remove(); bonDrucken(false); }
          else if (e.target.hasAttribute("data-dialog")) { box.remove(); dialogDruck(); }
          else if (e.target.hasAttribute("data-ab")) box.remove();
        });
      }).catch(function () { dialogDruck(); });
    }

    document.addEventListener("keydown", function (e) {
      var strg = e.ctrlKey || e.metaKey;
      if (strg && !e.shiftKey && (e.key === "p" || e.key === "P")) { e.preventDefault(); window.print(); }
      if (strg && e.shiftKey && (e.key === "r" || e.key === "R")) { e.preventDefault(); location.reload(); }
    });
  }
})();
