/* Autivo – Elemente per Ziehen umsortieren (Maus, Stift und Finger über Pointer-Events).
   AutivoSortieren(behaelter, { auswahl: ".start-icon", griff: null, aktiv: function () { return true; },
                                fertig: function (liste) {} })
   - aktiv(): nur wenn true wird gezogen (z. B. im „Anordnen“-Modus)
   - griff: optionaler Selektor; dann startet das Ziehen nur dort
   - fertig(liste): nach dem Loslassen, mit den Elementen in neuer Reihenfolge (nur wenn sich etwas geändert hat)
   Speichern-Helfer: AutivoSortieren.senden(url, daten) schickt JSON mit CSRF-Token. */
(function () {
  "use strict";

  function AutivoSortieren(behaelter, opt) {
    var gezogen = null, start = null, vorher = "", zeiger = null, gezogenUm = 0;

    // Der Klick direkt nach dem Ziehen öffnet nichts
    behaelter.addEventListener("click", function (e) {
      if (Date.now() - gezogenUm < 400) { e.preventDefault(); e.stopPropagation(); }
    }, true);

    function elemente() { return Array.prototype.slice.call(behaelter.querySelectorAll(opt.auswahl)); }
    function reihe() { return elemente().map(function (e) { return e.getAttribute("data-app") || e.getAttribute("data-kachel") || e.getAttribute("data-sid"); }).join(","); }

    behaelter.addEventListener("pointerdown", function (e) {
      if (!opt.aktiv() || e.button > 0) return;
      if (opt.griff && !e.target.closest(opt.griff)) return;
      if (e.target.closest("input, label, button, select, textarea")) return;
      var el = e.target.closest(opt.auswahl);
      if (!el || !behaelter.contains(el)) return;
      gezogen = el; start = { x: e.clientX, y: e.clientY }; vorher = reihe(); zeiger = e.pointerId;
    });

    document.addEventListener("pointermove", function (e) {
      if (!gezogen || e.pointerId !== zeiger) return;
      if (!gezogen.classList.contains("zieht")) {
        if (Math.abs(e.clientX - start.x) + Math.abs(e.clientY - start.y) < 6) return;
        gezogen.classList.add("zieht");
        try { gezogen.setPointerCapture(zeiger); } catch (err) { /* älterer Browser */ }
      }
      e.preventDefault();
      gezogen.style.transform = "translate(" + (e.clientX - start.x) + "px," + (e.clientY - start.y) + "px)";
      // Element unter dem Finger finden (das gezogene selbst lässt Ereignisse per CSS durch)
      var unter = document.elementFromPoint(e.clientX, e.clientY);
      var ziel = unter && unter.closest(opt.auswahl);
      if (!ziel || ziel === gezogen || !behaelter.contains(ziel)) return;
      var alt = gezogen.getBoundingClientRect();
      var liste = elemente(), vor = liste.indexOf(ziel) < liste.indexOf(gezogen);
      behaelter.insertBefore(gezogen, vor ? ziel : ziel.nextSibling);
      // Versatz an die neue Position anpassen, damit das Element unter dem Finger bleibt
      var neu = gezogen.getBoundingClientRect();
      start.x += neu.left - alt.left; start.y += neu.top - alt.top;
      gezogen.style.transform = "translate(" + (e.clientX - start.x) + "px," + (e.clientY - start.y) + "px)";
    }, { passive: false });

    function los(e) {
      if (!gezogen || (e && e.pointerId !== zeiger)) return;
      var war = gezogen.classList.contains("zieht");
      gezogen.classList.remove("zieht");
      gezogen.style.transform = "";
      if (war) gezogenUm = Date.now();
      gezogen = null;
      if (war && reihe() !== vorher) opt.fertig(elemente());
    }
    document.addEventListener("pointerup", los);
    document.addEventListener("pointercancel", los);

    return {
      // Tastatur: Element um eine Stelle verschieben (richtung -1/+1)
      schieben: function (el, richtung) {
        var liste = elemente(), i = liste.indexOf(el), j = i + richtung;
        if (i < 0 || j < 0 || j >= liste.length) return;
        behaelter.insertBefore(el, richtung < 0 ? liste[j] : liste[j].nextSibling);
        el.focus();
        opt.fertig(elemente());
      }
    };
  }

  AutivoSortieren.senden = function (url, daten) {
    var t = document.querySelector("input[name=csrfmiddlewaretoken]");
    return fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": t ? t.value : "" },
      body: JSON.stringify(daten)
    }).then(function (r) { if (!r.ok) throw new Error("Speichern fehlgeschlagen (" + r.status + ")"); return r; });
  };

  window.AutivoSortieren = AutivoSortieren;
})();
