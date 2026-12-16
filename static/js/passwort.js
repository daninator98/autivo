/* Passwort-Seiten: Auge zum Ein-/Ausblenden, Live-Stärke + Regeln, Kopieren des Startpassworts.
   Die echten Regeln prüft der Server – das hier ist nur die Hilfe beim Tippen. */
(function () {
  "use strict";
  document.querySelectorAll("[data-pw-auge]").forEach(function (knopf) {
    var feld = knopf.parentNode.querySelector("input");
    knopf.addEventListener("click", function () {
      var zeigen = feld.type === "password";
      feld.type = zeigen ? "text" : "password";
      knopf.setAttribute("aria-pressed", zeigen ? "true" : "false");
      knopf.setAttribute("aria-label", zeigen ? "Passwort verbergen" : "Passwort anzeigen");
    });
  });

  document.querySelectorAll("[data-kopieren]").forEach(function (knopf) {
    knopf.addEventListener("click", function () {
      var text = document.getElementById(knopf.getAttribute("data-kopieren")).textContent.trim();
      function fertig() { knopf.textContent = "✓ Kopiert"; setTimeout(function () { knopf.textContent = "📋 Kopieren"; }, 2000); }
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(fertig);
      } else {
        var t = document.createElement("textarea"); t.value = text; document.body.appendChild(t); t.select();
        try { document.execCommand("copy"); fertig(); } finally { t.remove(); }
      }
    });
  });

  var form = document.getElementById("passwort-form");
  if (!form) return;
  var alt = form.querySelector("[name=aktuelles]"), neu1 = form.querySelector("[name=neu1]"), neu2 = form.querySelector("[name=neu2]");
  var balken = document.getElementById("pw-balken"), text = document.getElementById("pw-text"), gleich = document.getElementById("pw-gleich");
  var namen = (form.getAttribute("data-namen") || "").toLowerCase().split(/[\s._@+-]+/).filter(function (n) { return n.length >= 3; });
  var SPERR = ["passwort", "password", "kennwort", "autivo", "geheim", "admin", "qwertz", "qwerty", "asdf", "hallo",
               "willkommen", "test", "start", "sommer", "winter", "abc", "letmein", "werkstatt", "autoteile"];

  function regel(name, ok, leer) {
    var li = document.querySelector('#pw-regeln [data-regel="' + name + '"]');
    if (li) li.className = leer ? "" : (ok ? "ok" : "nein");
  }
  function pruefen() {
    var p = neu1.value, klein = p.toLowerCase(), leer = !p;
    var buchst = klein.replace(/[^a-zäöüß]/g, "");
    var r = {
      laenge: p.length >= 10,
      anders: !alt || p !== alt.value,
      name: !namen.some(function (n) { return klein.indexOf(n) !== -1; }),
      einfach: buchst.length > 0 && SPERR.indexOf(buchst) === -1 && new Set(p).size >= 5
    };
    Object.keys(r).forEach(function (k) { regel(k, r[k], leer); });
    var punkte = 0;
    if (p.length >= 10) punkte++;
    if (p.length >= 14) punkte++;
    if (/[a-zäöüß]/.test(p) && /[A-ZÄÖÜ]/.test(p)) punkte++;
    if (/\d/.test(p)) punkte++;
    if (/[^A-Za-z0-9äöüÄÖÜß]/.test(p)) punkte++;
    if (p.length >= 20) punkte++;
    var alleOk = r.laenge && r.anders && r.name && r.einfach;
    if (!alleOk) punkte = Math.min(punkte, 1);
    var stufen = [["", "#c0392b", "Stärke"], ["sehr schwach", "#c0392b"], ["schwach", "#e67e22"], ["mittel", "#d4ac0d"],
                  ["gut", "#27ae60"], ["stark", "#1e8449"], ["sehr stark", "#145a32"]];
    var s = stufen[leer ? 0 : Math.max(1, Math.min(6, punkte))];
    balken.style.width = leer ? "0" : (Math.max(1, punkte) / 6 * 100) + "%";
    balken.style.background = s[1];
    text.textContent = leer ? "Stärke" : s[0];
    if (gleich) gleich.textContent = neu2.value ? (neu2.value === p ? "✓ stimmt überein" : "✗ stimmt noch nicht überein") : "";
  }
  [alt, neu1, neu2].forEach(function (f) { if (f) f.addEventListener("input", pruefen); });
  pruefen();
})();
