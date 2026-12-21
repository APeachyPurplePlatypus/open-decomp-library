/* Progressive enhancement for The Open Decompilation Library (strict CSP: script-src 'self').
   Zero external CDN deps: Pi Hub en-GB count-up, Light/Dark + Density switches, sortable tables,
   and Ctrl+K Quick-Jump palette enhanced with vendored Fuse.js 7.5.0 fuzzy search. */
(function () {
  "use strict";
  var doc = document;
  var root = doc.documentElement;
  var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function setCookie(name, val) {
    doc.cookie = name + "=" + encodeURIComponent(val) + "; path=/; max-age=31536000; SameSite=Lax";
  }

  // ------------------------------------------------------------------ Theme & Density switches (Enclave / RobCo / Daylight)
  function normTheme(t) {
    if (t === "dark") return "enclave";
    return (t === "enclave" || t === "robco" || t === "light") ? t : "enclave";
  }
  function applyTheme(t) {
    var nt = normTheme(t);
    root.setAttribute("data-theme", nt);
    try { localStorage.setItem("odl_theme", nt); } catch (_) {}
    setCookie("odl_theme", nt);
    doc.querySelectorAll("[data-set-theme]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.getAttribute("data-set-theme") === nt));
    });
    try {
      window.dispatchEvent(new CustomEvent("odl-theme-change", { detail: { theme: nt } }));
    } catch (_) {}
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

  // ------------------------------------------------------------------ Ctrl+K / '/' Fuzzy Quick-Jump Palette (Fuse.js 7.5.0)
  var dlg = doc.getElementById("odl-palette");
  var pinput = doc.getElementById("odl-pinput");
  var plist = doc.getElementById("odl-plist");
  var itemsCache = null;
  var fuseInst = null;
  var selIdx = 0;
  var curHits = [];

  function setSelected(n) {
    if (!plist || !curHits.length) return;
    selIdx = Math.max(0, Math.min(curHits.length - 1, n));
    var links = plist.querySelectorAll("a");
    links.forEach(function (a, i) {
      if (i === selIdx) {
        a.classList.add("sel");
        a.scrollIntoView({ block: "nearest" });
      } else {
        a.classList.remove("sel");
      }
    });
  }

  function matchItems(q) {
    var needle = (q || "").trim();
    var out = [];
    var seen = new Set();
    function add(it) {
      if (!it || !it.href || !/^\/[^/]/.test(it.href) || seen.has(it.href)) return;
      seen.add(it.href);
      out.push(it);
    }
    if (!needle) {
      (itemsCache || []).slice(0, 16).forEach(add);
      return out;
    }
    // Shortcut: "42" or "L42" jumps directly to L0042
    var m = /^l?(\d{1,9})$/i.exec(needle);
    if (m && itemsCache) {
      var id = "L" + m[1].padStart(4, "0");
      var exact = itemsCache.find(function (i) { return i.kind === "claim" && i.title.indexOf(id + ":") === 0; });
      if (exact) add(exact);
    }
    if (fuseInst) {
      fuseInst.search(needle, { limit: 24 }).forEach(function (r) { add(r.item); });
    } else if (itemsCache) {
      var low = needle.toLowerCase();
      itemsCache.forEach(function (it) {
        if ((it.title + " " + it.sub + " " + it.kind).toLowerCase().indexOf(low) !== -1) add(it);
      });
    }
    out = out.slice(0, 15);
    out.push({ kind: "search", title: 'Full-text search for "' + needle + '"', sub: "FTS5", href: "/search?q=" + encodeURIComponent(needle) });
    return out;
  }

  function renderPalette(q) {
    if (!plist) return;
    curHits = matchItems(q);
    selIdx = 0;
    plist.textContent = "";
    if (!curHits.length) {
      var li = doc.createElement("li");
      li.className = "empty";
      li.textContent = "No matching volumes, sections, or claims.";
      plist.appendChild(li);
      return;
    }
    curHits.forEach(function (it, i) {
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
      a.addEventListener("mousemove", function () { setSelected(i); });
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
      Promise.all([
        fetch("/jump.json", { credentials: "same-origin" }).then(function (r) { return r.json(); }),
        import("/static/vendor/fuse-7.5.0.mjs").catch(function () { return null; })
      ]).then(function (both) {
        itemsCache = (both[0] && both[0].items) || [];
        var fuseMod = both[1];
        if (fuseMod && fuseMod.default) {
          fuseInst = new fuseMod.default(itemsCache, {
            keys: [{ name: "title", weight: 2 }, { name: "sub", weight: 1 }, { name: "kind", weight: 0.6 }],
            threshold: 0.35, ignoreLocation: true, minMatchCharLength: 2
          });
        }
        renderPalette(pinput ? pinput.value : "");
      }).catch(function () {});
    }
  }

  doc.querySelectorAll("[data-open-palette]").forEach(function (b) {
    b.addEventListener("click", openPalette);
  });
  window.addEventListener("odl-open-palette", openPalette);
  if (pinput) {
    pinput.addEventListener("input", function () { renderPalette(pinput.value); });
    pinput.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { e.preventDefault(); setSelected(selIdx + 1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); setSelected(selIdx - 1); }
      else if (e.key === "Enter") {
        e.preventDefault();
        if (curHits[selIdx]) window.location.href = curHits[selIdx].href;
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
