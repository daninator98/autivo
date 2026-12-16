/* Autivo – Dashboard: ganze Kachel anklickbar (führt zur passenden Liste), „Anpassen“: Kacheln am Griff
   verschieben und per Haken ein-/ausblenden – je Benutzer gespeichert. */
(function () {
  "use strict";
  var raster = document.getElementById("dash-raster");
  if (!raster) return;
  var url = raster.getAttribute("data-url-speichern");
  var knopf = document.getElementById("dash-anpassen"), hinweis = document.getElementById("dash-hinweis");
  var anpassen = false, neuGeladen = false;

  function kacheln() { return Array.prototype.slice.call(raster.querySelectorAll(".dash-kachel")); }

  // Klick auf eine freie Stelle der Kachel öffnet die zugehörige Liste
  raster.addEventListener("click", function (e) {
    if (anpassen) return;
    var k = e.target.closest(".dash-kachel");
    if (!k || !k.getAttribute("data-href")) return;
    if (e.target.closest("a, button, input, label, form, select, textarea, summary")) return;
    if (window.getSelection && String(window.getSelection())) return;   // Text markiert: nicht wegspringen
    window.location.href = k.getAttribute("data-href");
  });

  function speichern() {
    var liste = kacheln();
    return window.AutivoSortieren.senden(url, {
      reihenfolge: liste.map(function (k) { return k.getAttribute("data-kachel"); }),
      aus: liste.filter(function (k) { return k.classList.contains("aus"); }).map(function (k) { return k.getAttribute("data-kachel"); })
    }).catch(function (err) { alert(err.message); });
  }

  window.AutivoSortieren(raster, {
    auswahl: ".dash-kachel", griff: ".dash-griff",
    aktiv: function () { return anpassen; },
    fertig: speichern
  });

  raster.addEventListener("change", function (e) {
    if (!e.target.matches(".dash-schalter input")) return;
    var k = e.target.closest(".dash-kachel");
    k.classList.toggle("aus", !e.target.checked);
    // Eingeblendete Kachel hat noch keine Daten: nach dem Speichern bei „Fertig“ neu laden
    if (e.target.checked && !k.querySelector(".dash-inhalt")) neuGeladen = true;
    speichern();
  });

  function modus(an) {
    anpassen = an;
    raster.classList.toggle("anpassen", an);
    kacheln().forEach(function (k) { if (k.classList.contains("aus")) k.hidden = !an; });
    if (hinweis) hinweis.hidden = !an;
    if (knopf) { knopf.setAttribute("aria-pressed", an ? "true" : "false"); knopf.classList.toggle("primaer", an); }
    if (!an && neuGeladen) window.location.reload();
  }
  if (knopf) knopf.addEventListener("click", function () { modus(!anpassen); });
  var fertig = document.getElementById("dash-fertig");
  if (fertig) fertig.addEventListener("click", function () { modus(false); });
  var standard = document.getElementById("dash-standard");
  if (standard) standard.addEventListener("click", function () {
    if (!confirm("Alle Kacheln einblenden und die Standard-Reihenfolge wiederherstellen?")) return;
    window.AutivoSortieren.senden(url, { standard: true }).then(function () { window.location.reload(); })
      .catch(function (err) { alert(err.message); });
  });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && anpassen) modus(false); });
})();
