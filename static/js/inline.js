/* Inline-Anlage: Kunde, Fahrzeug, Artikel in einem Seitenfenster anlegen, ohne den offenen Vorgang zu verlassen.
 *
 * Auslöser:  <a href="/kunden/neu/" data-inline data-inline-titel="Neuer Kunde">＋ Neu</a>
 * Ergebnis:  Ereignis "autivo:angelegt" auf document, detail = {art, pk, text, url, …}
 * Im Fenster: Knopf mit data-inline-schliessen schließt es wieder.
 * Nachrichten werden nur von der eigenen Herkunft angenommen.
 */
(function () {
  "use strict";
  var dialog = null, rahmen = null, kopf = null;

  function bauen() {
    dialog = document.createElement("dialog");
    dialog.className = "seitenpanel";
    dialog.setAttribute("aria-label", "Schnell anlegen");
    dialog.innerHTML =
      '<div class="seitenpanel-kopf"><strong></strong>' +
      '<button type="button" class="seitenpanel-zu" aria-label="Schließen">✕</button></div>' +
      '<iframe title="Formular"></iframe>';
    kopf = dialog.querySelector("strong");
    rahmen = dialog.querySelector("iframe");
    dialog.querySelector(".seitenpanel-zu").addEventListener("click", schliessen);
    dialog.addEventListener("click", function (e) { if (e.target === dialog) schliessen(); });  // Klick auf Abdeckung
    document.body.appendChild(dialog);
  }

  function oeffnen(url, titel) {
    if (!dialog) bauen();
    kopf.textContent = titel || "Anlegen";
    rahmen.src = url + (url.indexOf("?") >= 0 ? "&" : "?") + "inline=1";
    if (typeof dialog.showModal === "function") dialog.showModal(); else dialog.setAttribute("open", "");
  }

  function schliessen() {
    if (!dialog) return;
    if (dialog.open && typeof dialog.close === "function") dialog.close(); else dialog.removeAttribute("open");
    rahmen.src = "about:blank";
  }

  document.addEventListener("click", function (e) {
    var a = e.target.closest("[data-inline]");
    if (a) {
      if (a.hasAttribute("disabled") || a.getAttribute("aria-disabled") === "true") { e.preventDefault(); return; }
      if (window.parent !== window) return;  // im Seitenfenster selbst normal navigieren
      e.preventDefault();
      oeffnen(a.getAttribute("data-inline") || a.getAttribute("href"), a.getAttribute("data-inline-titel") || a.textContent.trim());
      return;
    }
    if (e.target.closest("[data-inline-schliessen]") && window.parent !== window) {
      window.parent.postMessage({ autivo: "schliessen" }, window.location.origin);
    }
  });

  window.addEventListener("message", function (e) {
    if (e.origin !== window.location.origin || !e.data || typeof e.data !== "object") return;
    if (e.data.autivo === "schliessen") { schliessen(); return; }
    if (e.data.autivo === "angelegt") {
      schliessen();
      document.dispatchEvent(new CustomEvent("autivo:angelegt", { detail: e.data }));
    }
  });

  window.autivoInline = { oeffnen: oeffnen, schliessen: schliessen };
})();
