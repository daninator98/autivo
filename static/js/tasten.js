/* Funktionstasten wie in der alten Warenwirtschaft.
 * Jedes Element mit data-taste="F3" wird per Taste ausgelöst: Formular absenden, Link öffnen,
 * Eingabefeld fokussieren, sonst klicken. Seiteneigene Belegungen (im <main>) gehen vor den globalen.
 * Nicht im Seitenfenster und nicht, wenn gerade ein Dialog offen ist. Pos1 führt zur Startseite.
 */
(function () {
  "use strict";
  if (window.parent !== window) return;
  // Pos1 (ohne Eingabefeld/Tabelle im Fokus): zurück zur Startseite
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Home" || e.defaultPrevented || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
    var t = e.target, start = document.body.getAttribute("data-start");
    if (!start || document.querySelector("dialog[open]")) return;
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable || t.closest("table, [role=grid], .platz")) return;
    e.preventDefault();
    if (window.location.pathname !== start) window.location.href = start;
  });
  document.addEventListener("keydown", function (e) {
    if (!/^F([2-4]|[6-9]|1[0-2])$/.test(e.key) || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
    if (document.querySelector("dialog[open]")) return;
    var alle = document.querySelectorAll('[data-taste="' + e.key + '"]');
    if (!alle.length) return;
    var ziel = null;
    for (var i = 0; i < alle.length; i++) { if (alle[i].closest("main")) { ziel = alle[i]; break; } }
    ziel = ziel || alle[0];
    e.preventDefault();
    if (ziel.tagName === "FORM") { ziel.requestSubmit ? ziel.requestSubmit() : ziel.submit(); }
    else if (ziel.tagName === "A" && ziel.hidden) { window.location.href = ziel.href; }
    else if (/^(INPUT|SELECT|TEXTAREA)$/.test(ziel.tagName)) { ziel.focus(); if (ziel.select) ziel.select(); }
    else { ziel.click(); }
  });
})();
