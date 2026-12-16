/* Autivo – Startseite.
   Bedienen: Pfeiltasten wählen ein Icon (Enter öffnet), Buchstabe tippen = Suche, Ordner öffnen sich als Fenster.
   Bearbeiten („✎ Startseite bearbeiten“ oder lange auf ein Icon drücken): ziehen/Alt+Pfeile sortieren, ✕ entfernen,
   📁 in einen Ordner legen, App aus dem Katalog hinzufügen, eigene Verknüpfung, Icon-Größe, Standard wiederherstellen.
   Jede Änderung wird sofort je Benutzer auf dem Server gespeichert; der Server prüft Rechte und Inhalt. */
(function () {
  "use strict";
  var raster = document.getElementById("start-icons");
  if (!raster) return;
  var knopf = document.getElementById("start-anordnen"), leiste = document.getElementById("start-anordnen-hinweis");
  var suche = document.getElementById("start-suche");
  var url = raster.getAttribute("data-url-speichern");
  var groesse = raster.getAttribute("data-groesse") || "m";
  var anordnen = false, naechsteId = 1;
  var ordnerDialog = document.getElementById("ordner-dialog"), ordnerRaster = document.getElementById("ordner-raster");
  var ordnerInhalt = {};        // data-sid des Ordners -> Array von Icon-Elementen
  var offenerOrdner = null;
  var katalogEl = document.getElementById("start-katalog");
  var KATALOG = katalogEl ? JSON.parse(katalogEl.textContent) : [];

  function icons() { return Array.prototype.filter.call(raster.children, function (el) { return el.classList.contains("start-icon"); }); }
  function kennung(el) { if (!el.getAttribute("data-sid")) el.setAttribute("data-sid", "s" + naechsteId++); return el.getAttribute("data-sid"); }

  // Ordnerinhalte aus den <template>-Blöcken übernehmen
  icons().forEach(function (el) {
    kennung(el);
    if (el.getAttribute("data-typ") === "ordner") {
      var t = document.getElementById("ordner-" + el.getAttribute("data-ordner"));
      ordnerInhalt[el.getAttribute("data-sid")] = t ? Array.prototype.map.call(t.content.querySelectorAll(".start-icon"), function (k) {
        return document.importNode(k, true);
      }) : [];
    }
  });

  // ---------- Bedienen per Tastatur ----------
  function waehle(el) {
    icons().forEach(function (i) { i.tabIndex = i === el ? 0 : -1; });
    if (el) el.focus();
  }
  icons().forEach(function (i, n) { i.tabIndex = n === 0 ? 0 : -1; });

  function nachbar(el, taste) {
    var liste = icons(), i = liste.indexOf(el);
    if (taste === "ArrowLeft") return liste[i - 1];
    if (taste === "ArrowRight") return liste[i + 1];
    if (taste === "Home") return liste[0];
    if (taste === "End") return liste[liste.length - 1];
    var r = el.getBoundingClientRect(), mitte = r.left + r.width / 2, best = null, bestAbst = Infinity, zeileY = null;
    liste.forEach(function (k) {
      var q = k.getBoundingClientRect();
      var weiter = taste === "ArrowDown" ? q.top > r.top + 2 : q.top < r.top - 2;
      if (!weiter) return;
      if (zeileY === null || (taste === "ArrowDown" ? q.top < zeileY - 2 : q.top > zeileY + 2)) { zeileY = q.top; best = null; bestAbst = Infinity; }
      if (Math.abs(q.top - zeileY) > 2) return;
      var abst = Math.abs(q.left + q.width / 2 - mitte);
      if (abst < bestAbst) { best = k; bestAbst = abst; }
    });
    return best;
  }

  raster.addEventListener("keydown", function (e) {
    var el = e.target.closest(".start-icon");
    if (!el) return;
    if (anordnen && e.altKey && /^Arrow(Left|Right|Up|Down)$/.test(e.key)) {
      e.preventDefault();
      sortierer.schieben(el, e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 1);
      return;
    }
    if (anordnen && e.key === "Delete") { e.preventDefault(); entfernen(el); return; }
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    if (/^(Arrow(Left|Right|Up|Down)|Home|End)$/.test(e.key)) {
      var ziel = nachbar(el, e.key);
      e.preventDefault();
      e.stopPropagation();          // Pos1 hier = erstes Icon (sonst globale Taste „zur Startseite“)
      if (ziel) waehle(ziel);
    } else if (e.key === " ") { e.preventDefault(); if (!anordnen) el.click(); }
  });
  raster.addEventListener("focusin", function (e) { var el = e.target.closest(".start-icon"); if (el && el.parentNode === raster) waehle(el); });

  document.addEventListener("keydown", function (e) {
    if (document.querySelector("dialog[open]")) return;
    if (e.key === "Escape" && anordnen) { window.location.reload(); return; }
    var imFeld = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable;
    if (imFeld || e.ctrlKey || e.altKey || e.metaKey) return;
    if (/^Arrow/.test(e.key) && !raster.contains(document.activeElement)) {
      e.preventDefault(); waehle(raster.querySelector('.start-icon[tabindex="0"]') || icons()[0]); return;
    }
    if (suche && e.key.length === 1 && /\S/.test(e.key) && !anordnen) {
      e.preventDefault(); suche.focus(); suche.value += e.key;
    }
  });

  // ---------- Klicks: Ordner, POST-Verknüpfungen, Bearbeiten-Knöpfe ----------
  function klick(e, imOrdner) {
    var el = e.target.closest(".start-icon");
    if (!el) return;
    if (anordnen && e.target.closest(".start-entfernen")) { e.preventDefault(); if (imOrdner) ausOrdner(el); else entfernen(el); return; }
    if (anordnen && e.target.closest(".start-in-ordner")) { e.preventDefault(); if (!imOrdner) inOrdner(el); return; }
    if (el.getAttribute("data-typ") === "ordner") { e.preventDefault(); ordnerOeffnen(el); return; }
    if (anordnen) { e.preventDefault(); return; }
    if (el.hasAttribute("data-post")) {
      e.preventDefault();
      var f = document.getElementById("start-post");
      f.action = el.getAttribute("data-post"); f.submit();
    }
  }
  raster.addEventListener("click", function (e) { klick(e, false); });
  if (ordnerRaster) ordnerRaster.addEventListener("click", function (e) { klick(e, true); });

  // Langes Drücken (Finger oder Maus, ohne Bewegung) startet das Bearbeiten
  var druck = null, langGedrueckt = 0;
  raster.addEventListener("pointerdown", function (e) {
    if (anordnen || !knopf || e.button > 0 || !e.target.closest(".start-icon")) return;
    druck = { x: e.clientX, y: e.clientY, t: setTimeout(function () {
      druck = null; langGedrueckt = Date.now(); modus(true); if (navigator.vibrate) navigator.vibrate(20);
    }, 650) };
  });
  function druckWeg(e) {
    if (!druck) return;
    if (e.type === "pointermove" && Math.abs(e.clientX - druck.x) + Math.abs(e.clientY - druck.y) < 8) return;
    clearTimeout(druck.t); druck = null;
  }
  ["pointerup", "pointercancel", "pointermove"].forEach(function (t) { raster.addEventListener(t, druckWeg); });
  raster.addEventListener("click", function (e) { if (Date.now() - langGedrueckt < 800) { e.preventDefault(); e.stopImmediatePropagation(); } }, true);
  raster.addEventListener("contextmenu", function (e) { if (e.target.closest(".start-icon") && (druck || anordnen)) e.preventDefault(); });

  // ---------- Ordner ----------
  function ordnerOeffnen(el) {
    offenerOrdner = el;
    document.getElementById("ordner-titel").textContent = el.getAttribute("data-name");
    ordnerRaster.innerHTML = "";
    ordnerRaster.className = "start-icons ordner-raster groesse-" + groesse + (anordnen ? " anordnen" : "");
    (ordnerInhalt[el.getAttribute("data-sid")] || []).forEach(function (k) { ordnerRaster.appendChild(k); });
    if (!ordnerRaster.children.length) {
      var p = document.createElement("p"); p.className = "gedimmt";
      p.textContent = "Der Ordner ist leer. Im Bearbeiten-Modus mit 📁 an einem Icon Apps hineinlegen.";
      ordnerRaster.appendChild(p);
    }
    ordnerDialog.classList.toggle("bearbeiten", anordnen);
    ordnerDialog.showModal();
  }
  if (ordnerDialog) ordnerDialog.addEventListener("click", function (e) { if (e.target === ordnerDialog) ordnerDialog.close(); });
  var umbenennen = document.getElementById("ordner-umbenennen");
  if (umbenennen) umbenennen.addEventListener("click", function () {
    if (!offenerOrdner) return;
    var n = prompt("Neuer Name des Ordners:", offenerOrdner.getAttribute("data-name"));
    if (!n || !n.trim()) return;
    n = n.trim().slice(0, 40);
    offenerOrdner.setAttribute("data-name", n);
    offenerOrdner.querySelector(".start-icon-name").textContent = n;
    document.getElementById("ordner-titel").textContent = n;
    speichern();
  });
  function ordnerBildAktualisieren(ordner) {
    var bild = ordner.querySelector(".ordner-bild");
    bild.innerHTML = "";
    (ordnerInhalt[ordner.getAttribute("data-sid")] || []).slice(0, 4).forEach(function (k) {
      var s = document.createElement("span"); s.textContent = k.querySelector(".start-icon-bild").textContent; bild.appendChild(s);
    });
  }
  function ordnerAnlegen(name) {
    var a = document.createElement("a");
    a.href = "#"; a.setAttribute("role", "button"); a.className = "start-icon start-ordner"; a.setAttribute("data-typ", "ordner");
    a.setAttribute("data-name", name); a.title = "Ordner " + name;
    a.innerHTML = '<span class="start-icon-bild ordner-bild" aria-hidden="true"></span><span class="start-icon-name"></span>' +
      '<span class="start-bearb"><span class="start-entfernen" role="button" title="Ordner auflösen" aria-label="Ordner auflösen">✕</span></span>';
    a.querySelector(".start-icon-name").textContent = name;
    raster.appendChild(a);
    ordnerInhalt[kennung(a)] = [];
    a.tabIndex = -1;
    return a;
  }
  function ordnerListe() { return icons().filter(function (el) { return el.getAttribute("data-typ") === "ordner"; }); }
  function inOrdner(el) {
    if (el.getAttribute("data-typ") === "ordner") return;
    var ordner = ordnerListe();
    var namen = ordner.map(function (o) { return o.getAttribute("data-name"); });
    var n = prompt("In welchen Ordner?" + (namen.length ? "\nVorhanden: " + namen.join(", ") : "") +
      "\n(Ein neuer Name legt einen neuen Ordner an.)", namen[0] || "Neuer Ordner");
    if (!n || !n.trim()) return;
    n = n.trim().slice(0, 40);
    var ziel = ordner.filter(function (o) { return o.getAttribute("data-name").toLowerCase() === n.toLowerCase(); })[0] || ordnerAnlegen(n);
    ordnerInhalt[ziel.getAttribute("data-sid")].push(el);
    el.parentNode.removeChild(el);
    ordnerBildAktualisieren(ziel);
    speichern();
  }
  function ausOrdner(el) {
    if (!offenerOrdner) return;
    var liste = ordnerInhalt[offenerOrdner.getAttribute("data-sid")];
    var i = liste.indexOf(el);
    if (i >= 0) liste.splice(i, 1);
    raster.insertBefore(el, offenerOrdner.nextSibling);
    ordnerBildAktualisieren(offenerOrdner);
    speichern();
    if (!liste.length) {
      ordnerDialog.close();
      offenerOrdner.parentNode.removeChild(offenerOrdner);
      speichern();
    } else ordnerOeffnen(offenerOrdner);
  }

  // ---------- Entfernen / Hinzufügen ----------
  function entfernen(el) {
    if (el.hasAttribute("data-immer")) { alert("„" + el.querySelector(".start-icon-name").textContent + "“ bleibt immer auf der Startseite."); return; }
    var naechstes = el.nextElementSibling || el.previousElementSibling;
    if (el.getAttribute("data-typ") === "ordner") {
      (ordnerInhalt[el.getAttribute("data-sid")] || []).forEach(function (k) { raster.insertBefore(k, el); });
      delete ordnerInhalt[el.getAttribute("data-sid")];
    }
    el.parentNode.removeChild(el);
    speichern();
    if (naechstes && naechstes.classList.contains("start-icon")) waehle(naechstes);
  }
  function vorhanden() {
    var da = {};
    icons().forEach(function (el) {
      if (el.getAttribute("data-app")) da[el.getAttribute("data-app")] = true;
      (ordnerInhalt[el.getAttribute("data-sid")] || []).forEach(function (k) { if (k.getAttribute("data-app")) da[k.getAttribute("data-app")] = true; });
    });
    return da;
  }
  function iconBauen(d) {
    var a = document.createElement("a");
    a.className = "start-icon"; a.href = d.url || "#";
    a.setAttribute("data-typ", d.t);
    if (d.t === "app") a.setAttribute("data-app", d.k);
    else { a.setAttribute("data-name", d.titel); a.setAttribute("data-ziel", d.ziel); a.setAttribute("data-icon", d.icon); }
    a.title = d.titel;
    a.innerHTML = '<span class="start-icon-bild" aria-hidden="true"></span><span class="start-icon-name"></span>' +
      '<span class="start-bearb"><span class="start-entfernen" role="button" title="Entfernen">✕</span>' +
      '<span class="start-in-ordner" role="button" title="In einen Ordner legen">📁</span></span>';
    a.querySelector(".start-icon-bild").textContent = d.icon;
    a.querySelector(".start-icon-bild").classList.add("farbe-" + (d.farbe || "grau"));
    a.querySelector(".start-icon-name").textContent = d.titel;
    a.tabIndex = -1;
    kennung(a);
    return a;
  }

  var katalogDialog = document.getElementById("katalog-dialog"), katalogListe = document.getElementById("katalog-liste");
  var katalogFilter = document.getElementById("katalog-filter");
  function katalogZeichnen() {
    var q = (katalogFilter.value || "").trim().toLowerCase(), da = vorhanden();
    var gruppen = JSON.parse(document.getElementById("start-gruppen").textContent);
    katalogListe.innerHTML = "";
    gruppen.forEach(function (g) {
      var apps = KATALOG.filter(function (a) { return a.gruppe === g && (!q || (a.titel + " " + a.text).toLowerCase().indexOf(q) >= 0); });
      if (!apps.length) return;
      var h = document.createElement("h3"); h.textContent = g; katalogListe.appendChild(h);
      var box = document.createElement("div"); box.className = "katalog-raster";
      apps.forEach(function (a) {
        var b = document.createElement("button");
        b.type = "button"; b.className = "katalog-app" + (da[a.k] ? " vorhanden" : "");
        b.disabled = !!da[a.k];
        b.innerHTML = '<span class="wechsel-bild" aria-hidden="true"></span><span class="katalog-text"><strong></strong><small></small></span><span class="katalog-status"></span>';
        b.querySelector(".wechsel-bild").textContent = a.icon;
        b.querySelector(".wechsel-bild").classList.add("farbe-" + a.farbe);
        b.querySelector("strong").textContent = a.titel;
        b.querySelector("small").textContent = a.text;
        b.querySelector(".katalog-status").textContent = da[a.k] ? "✓ schon da" : "＋";
        b.addEventListener("click", function () {
          raster.appendChild(iconBauen({ t: "app", k: a.k, titel: a.titel, icon: a.icon, farbe: a.farbe, url: a.url }));
          speichern(); katalogZeichnen();
        });
        box.appendChild(b);
      });
      katalogListe.appendChild(box);
    });
  }
  var hinzu = document.getElementById("start-hinzufuegen");
  if (hinzu) hinzu.addEventListener("click", function () { katalogFilter.value = ""; katalogZeichnen(); katalogDialog.showModal(); katalogFilter.focus(); });
  if (katalogFilter) katalogFilter.addEventListener("input", katalogZeichnen);
  if (katalogDialog) katalogDialog.addEventListener("click", function (e) { if (e.target === katalogDialog) katalogDialog.close(); });

  var ordnerNeu = document.getElementById("start-ordner-neu");
  if (ordnerNeu) ordnerNeu.addEventListener("click", function () {
    var n = prompt("Name des neuen Ordners:", "Ordner");
    if (!n || !n.trim()) return;
    ordnerAnlegen(n.trim().slice(0, 40));
    alert("Ordner angelegt. Jetzt an einem Icon auf 📁 tippen und diesen Ordner wählen – leere Ordner werden nicht gespeichert.");
  });

  var linkDialog = document.getElementById("link-dialog"), linkForm = document.getElementById("link-form");
  var linkNeu = document.getElementById("start-link-neu");
  function artWechsel() {
    var istUrl = linkForm.art.value === "url";
    linkForm.querySelector(".link-url").hidden = !istUrl;
    linkForm.querySelector(".link-aktion").hidden = istUrl;
  }
  if (linkNeu) linkNeu.addEventListener("click", function () { linkForm.reset(); artWechsel(); linkDialog.returnValue = ""; linkDialog.showModal(); });
  if (linkForm) {
    linkForm.art.addEventListener("change", artWechsel);
    linkDialog.addEventListener("close", function () {
      if (linkDialog.returnValue !== "ok") return;
      var istUrl = linkForm.art.value === "url", ziel, icon = linkForm.icon.value.trim(), name = linkForm.name.value.trim();
      if (istUrl) {
        ziel = linkForm.url.value.trim();
        if (!/^(https?:\/\/\S+|\/[^/\s]\S*)$/.test(ziel)) { alert("Bitte eine Adresse mit https:// oder eine Autivo-Adresse mit / am Anfang angeben."); return; }
      } else {
        var opt = linkForm.aktion.selectedOptions[0];
        if (!opt) return;
        ziel = "aktion:" + opt.value; icon = icon || opt.getAttribute("data-icon");
        name = name || opt.textContent.trim().replace(/^\S+\s+/, "");
      }
      if (!name) { alert("Bitte einen Namen angeben."); return; }
      raster.appendChild(iconBauen({ t: "link", titel: name.slice(0, 40), ziel: ziel, icon: (icon || "🔗").slice(0, 4), url: istUrl ? ziel : "#" }));
      speichern().then(function () { window.location.href = window.location.pathname + "?bearbeiten=1"; });
    });
  }

  // ---------- Größe, Standard, Modus ----------
  document.querySelectorAll("button[data-groesse]").forEach(function (b) {
    b.addEventListener("click", function () {
      groesse = b.getAttribute("data-groesse");
      raster.classList.remove("groesse-s", "groesse-m", "groesse-l");
      raster.classList.add("groesse-" + groesse);
      document.querySelectorAll("button[data-groesse]").forEach(function (x) { x.classList.toggle("primaer", x === b); });
      speichern();
    });
  });

  function elementDaten(el) {
    var t = el.getAttribute("data-typ");
    if (t === "app") return { t: "app", k: el.getAttribute("data-app") };
    if (t === "link") return { t: "link", name: el.getAttribute("data-name"), ziel: el.getAttribute("data-ziel"), icon: el.getAttribute("data-icon") };
    if (t === "ordner") return { t: "ordner", name: el.getAttribute("data-name"),
      kinder: (ordnerInhalt[el.getAttribute("data-sid")] || []).map(elementDaten).filter(Boolean) };
    return null;
  }
  function speichern() {
    var layout = { groesse: groesse, elemente: icons().map(elementDaten).filter(Boolean) };
    return window.AutivoSortieren.senden(url, { layout: layout }).catch(function (err) { alert(err.message); });
  }

  var sortierer = window.AutivoSortieren(raster, {
    auswahl: ".start-icon",
    aktiv: function () { return anordnen; },
    fertig: function () { speichern(); }
  });

  function modus(an) {
    anordnen = an;
    raster.classList.toggle("anordnen", an);
    document.body.classList.toggle("start-bearbeiten", an);
    if (leiste) leiste.hidden = !an;
    if (knopf) { knopf.setAttribute("aria-pressed", an ? "true" : "false"); knopf.classList.toggle("primaer", an); }
    if (an) waehle(raster.querySelector('.start-icon[tabindex="0"]') || icons()[0]);
  }
  // „Fertig“ lädt neu: der Server zeigt dann genau das gespeicherte, rechte-geprüfte Ergebnis
  function fertigMachen() { window.location.href = window.location.pathname; }
  if (knopf) knopf.addEventListener("click", function () { if (anordnen) fertigMachen(); else modus(true); });
  var fertig = document.getElementById("start-fertig");
  if (fertig) fertig.addEventListener("click", fertigMachen);
  var standard = document.getElementById("start-standard");
  if (standard) standard.addEventListener("click", function () {
    if (!confirm("Startseite auf die Vorlage deiner Rolle zurücksetzen? Eigene Ordner und Verknüpfungen gehen verloren.")) return;
    window.AutivoSortieren.senden(url, { standard: true }).then(fertigMachen).catch(function (err) { alert(err.message); });
  });
  if (raster.hasAttribute("data-sofort-bearbeiten") && knopf) modus(true);
})();
