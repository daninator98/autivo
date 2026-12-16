/* Ladeanzeige für langsame Formulare (KI, Upload):
 * <form data-warten="KI liest … bitte warten">  → beim Absenden wird der Absende-Knopf gesperrt und zeigt den Text.
 * Ein Knopf mit eigenem data-warten zeigt seinen eigenen Text (Formulare mit mehreren Knöpfen).
 * Gesperrt wird erst nach dem Absenden, sonst fehlt der Wert des Knopfs (name/value) im Formular.
 */
(function () {
  "use strict";
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (!f.hasAttribute || !f.hasAttribute("data-warten") || e.defaultPrevented) return;
    var b = e.submitter || f.querySelector("button[type=submit], button:not([type])");
    setTimeout(function () {
      f.querySelectorAll("button").forEach(function (k) { k.disabled = true; });
      if (b) b.textContent = b.getAttribute("data-warten") || f.getAttribute("data-warten");
      f.setAttribute("aria-busy", "true");
    }, 0);
  });
})();
