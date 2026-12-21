/* Progressive enhancement for The Open Decompilation Library (strict CSP: script-src 'self').
   Zero external dependencies: Pi Hub en-GB count-up, Light/Dark + Density switches, sortable tables, Ctrl+K palette. */
(function () {
  "use strict";
  var doc = document;
  var root = doc.documentElement;
  var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function setCookie(name, val) {
    doc.cookie = name + "=" + encodeURIComponent(val) + "; path=/; max-age=31536000; SameSite=Lax";
  }

  // ------------------------------------------------------------------ Theme & Density switches
  function applyTheme(t) {
    root.setAttribute("data-theme", t);
    try { localStorage.setItem("odl_theme", t); } catch (_) {}
    setCookie("odl_theme", t);
    doc.querySelectorAll("[data-set-theme]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.getAttribute("data-set-theme") === t));
    });
  }
  function applyDensity(d) {
    root.setAttribute("data-density", d);
    try { localStorage.setItem("odl_density", d); } catch (_) {}
    setCookie("odl_density", d);
    doc.querySelectorAll("[data-set-density]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.getAttribute("data-set-density") === d));
    });
  }
  doc.querySelectorAll("[data-set-theme]").forEach(function (b) {
    b.addEventListener("click", function () { applyTheme(b.getAttribute("data-set-theme")); });
  });
  doc.querySelectorAll("[data-set-density]").forEach(function (b) {
    b.addEventListener("click", function () { applyDensity(b.getAttribute("data-set-density")); });
  });

  // ------------------------------------------------------------------ Pi Hub en-GB animated numerals (620ms cubic ease-out)
  function animateNum(node, target, decimals, suffix, origText) {
    if (!isFinite(target) || target <= 0 || reduced || doc.hidden) return;
    var start = null, ms = 620;
    var fmt = new Intl.NumberFormat("en-GB", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
    function frame(t) {
      if (start === null) start = t;
      var p = Math.min(1, (t - start) / ms);
      var eased = 1 - Math.pow(1 - p, 3);
      var val = target * eased;
      node.textContent = fmt.format(decimals ? val : Math.round(val)) + suffix;
      if (p < 1) requestAnimationFrame(frame);
      else node.textContent = origText;
    }
    node.textContent = fmt.format(0) + suffix;
    requestAnimationFrame(frame);
    setTimeout(function () { node.textContent = origText; }, ms + 150);
  }
  var numRe = /^(\d{1,3}(?:,\d{3})*|\d+)(?:\.(\d+))?(%|\s*(?:[KMGT]?B))?$/;
  doc.querySelectorAll(".statcard .big:not(.long)").forEach(function (node) {
    var text = node.textContent.trim();
    var m = numRe.exec(text);
    if (!m) return;
    var target = parseFloat(m[1].replace(/,/g, "") + (m[2] ? "." + m[2] : ""));
    var decimals = m[2] ? m[2].length : 0;
    animateNum(node, target, decimals, m[3] || "", text);
  });

  // ------------------------------------------------------------------ Sortable tables (table[data-sort])
  doc.querySelectorAll("table[data-sort]").forEach(function (tbl) {
    var ths = tbl.querySelectorAll("thead th");
    ths.forEach(function (th, idx) {
      th.addEventListener("click", function () {
        var asc = th.getAttribute("data-dir") !== "asc";
        ths.forEach(function (x) { x.removeAttribute("data-dir"); });
        th.setAttribute("data-dir", asc ? "asc" : "desc");
        var tb = tbl.querySelector("tbody");
        var rows = Array.prototype.slice.call(tb.querySelectorAll("tr"));
        var kind = th.getAttribute("data-kind") || "text";
        rows.sort(function (a, b) {
          var ca = a.children[idx], cb = b.children[idx];
          var va = (ca && (ca.getAttribute("data-v") || ca.textContent.trim())) || "";
          var vb = (cb && (cb.getAttribute("data-v") || cb.textContent.trim())) || "";
          if (kind === "num") return asc ? (parseFloat(va) || 0) - (parseFloat(vb) || 0) : (parseFloat(vb) || 0) - (parseFloat(va) || 0);
          return asc ? va.localeCompare(vb) : vb.localeCompare(va);
        });
        rows.forEach(function (r) { tb.appendChild(r); });
      });
    });
  });

  // ------------------------------------------------------------------ Ctrl+K / '/' Quick-Jump Palette
  var dlg = doc.getElementById("odl-palette");
  var pinput = doc.getElementById("odl-pinput");
  var plist = doc.getElementById("odl-plist");
  var itemsCache = null;

  function renderPalette(q) {
    if (!plist || !itemsCache) return;
    var needle = (q || "").trim().toLowerCase();
    var hits = itemsCache.filter(function (it) {
      return !needle || (it.title + " " + it.sub + " " + it.kind).toLowerCase().indexOf(needle) !== -1;
    }).slice(0, 18);
    plist.textContent = "";
    if (!hits.length) {
      var li = doc.createElement("li");
      li.className = "empty";
      li.textContent = "No matching volumes, sections, or claims.";
      plist.appendChild(li);
      return;
    }
    hits.forEach(function (it, i) {
      var li = doc.createElement("li");
      var a = doc.createElement("a");
      a.href = it.href;
      if (i === 0) a.className = "sel";
      var left = doc.createElement("span");
      left.textContent = it.title;
      var right = doc.createElement("span");
      right.className = "pill";
      right.textContent = it.sub || it.kind;
      a.appendChild(left);
      a.appendChild(right);
      li.appendChild(a);
      plist.appendChild(li);
    });
  }

  function openPalette() {
    if (!dlg || !dlg.showModal) return;
    dlg.showModal();
    if (pinput) { pinput.value = ""; pinput.focus(); }
    if (itemsCache) {
      renderPalette("");
    } else {
      fetch("/jump.json").then(function (r) { return r.json(); }).then(function (d) {
        itemsCache = d.items || [];
        renderPalette(pinput ? pinput.value : "");
      }).catch(function () {});
    }
  }

  doc.querySelectorAll("[data-open-palette]").forEach(function (b) {
    b.addEventListener("click", openPalette);
  });
  if (pinput) {
    pinput.addEventListener("input", function () { renderPalette(pinput.value); });
    pinput.addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        var first = plist && plist.querySelector("a.sel, a");
        if (first) window.location.href = first.href;
      }
    });
  }
  if (dlg) {
    dlg.addEventListener("click", function (e) { if (e.target === dlg) dlg.close(); });
  }
  doc.addEventListener("keydown", function (e) {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      openPalette();
    } else if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test((doc.activeElement || {}).tagName || "")) {
      e.preventDefault();
      openPalette();
    }
  });
})();
