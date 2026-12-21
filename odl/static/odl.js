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

  // ------------------------------------------------------------------ Theme & Density switches (Amber / Green / Paper)
  function normTheme(t) {
    if (t === "dark" || t === "enclave") return "amber";
    if (t === "robco") return "green";
    if (t === "light") return "paper";
    return (t === "amber" || t === "green" || t === "paper") ? t : "amber";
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

  // ------------------------------------------------------------------ Interactive Book-Spine Stacks & CRT Reading Desk
  var bookcase = doc.getElementById("odl-bookcase");
  if (bookcase) {
    var spines = Array.prototype.slice.call(bookcase.querySelectorAll(".spine"));
    var rdEye = doc.getElementById("odl-rd-eyebrow");
    var rdTitle = doc.getElementById("odl-rd-title");
    var rdFix = doc.getElementById("odl-rd-fix");
    var rdOpen = doc.getElementById("odl-rd-open");
    var rdPrev = doc.getElementById("odl-rd-prev");
    var rdNext = doc.getElementById("odl-rd-next");
    var countBadge = doc.getElementById("odl-stack-count");
    var activeSpine = null;
    var activeFilter = "all";

    function visibleSpines() {
      return spines.filter(function (s) { return s.getAttribute("data-hidden") !== "true"; });
    }

    function selectSpine(btn, scrollIt) {
      if (!btn) return;
      if (activeSpine && activeSpine !== btn) activeSpine.setAttribute("aria-selected", "false");
      activeSpine = btn;
      btn.setAttribute("aria-selected", "true");
      if (scrollIt && btn.scrollIntoView) {
        btn.scrollIntoView({ behavior: reduced ? "auto" : "smooth", inline: "nearest", block: "nearest" });
      }
      var cid = btn.getAttribute("data-id") || "";
      var isa = btn.getAttribute("data-isa") || "";
      var ver = btn.getAttribute("data-verified") === "1";
      var kit = btn.getAttribute("data-kit") || "";
      var secs = (btn.getAttribute("data-sections") || "").split(",").filter(Boolean);
      if (rdEye) {
        rdEye.textContent = "";
        var idSpan = doc.createElement("strong");
        idSpan.textContent = cid;
        rdEye.appendChild(idSpan);
        if (isa) {
          var isaPill = doc.createElement("span");
          isaPill.className = "pill";
          isaPill.textContent = isa;
          rdEye.appendChild(isaPill);
        }
        if (ver) {
          var vPill = doc.createElement("span");
          vPill.className = "pill ok";
          vPill.textContent = kit ? ("Verified · " + kit) : "Compiler-verified";
          rdEye.appendChild(vPill);
        }
        secs.slice(0, 3).forEach(function (sc) {
          var sp = doc.createElement("span");
          sp.className = "pill sec";
          sp.textContent = sc;
          rdEye.appendChild(sp);
        });
      }
      if (rdTitle) rdTitle.textContent = btn.getAttribute("data-title") || cid;
      if (rdFix) rdFix.textContent = btn.getAttribute("data-fix") || "Click Open Claim to view the full clean-room A/B compiler probe and verification history.";
      if (rdOpen) rdOpen.setAttribute("href", btn.getAttribute("data-href") || "/catalog");
    }

    function stepSpine(delta) {
      var vis = visibleSpines();
      if (!vis.length) return;
      var idx = vis.indexOf(activeSpine);
      var nextIdx = idx < 0 ? 0 : (idx + delta + vis.length) % vis.length;
      selectSpine(vis[nextIdx], true);
    }

    function applyStackFilter(flt, textNeedle) {
      activeFilter = flt || activeFilter;
      var q = (textNeedle || "").trim().toLowerCase();
      var shown = 0;
      spines.forEach(function (sp) {
        var isa = sp.getAttribute("data-isa") || "";
        var ver = sp.getAttribute("data-verified") === "1";
        var hay = (sp.getAttribute("data-search") || "").toLowerCase();
        var ok = true;
        if (activeFilter === "x64") ok = (isa === "x64-msvc");
        else if (activeFilter === "x86") ok = (isa === "x86-msvc");
        else if (activeFilter === "console") ok = (isa !== "x64-msvc" && isa !== "x86-msvc");
        else if (activeFilter === "verified") ok = ver;
        if (ok && q && hay.indexOf(q) === -1) ok = false;
        sp.setAttribute("data-hidden", ok ? "false" : "true");
        if (ok) shown++;
      });
      if (countBadge) countBadge.textContent = shown + " shown";
      var vis = visibleSpines();
      if (vis.length && (!activeSpine || activeSpine.getAttribute("data-hidden") === "true")) {
        selectSpine(vis[0], false);
      }
    }

    spines.forEach(function (sp) {
      sp.addEventListener("mouseenter", function () { selectSpine(sp, false); });
      sp.addEventListener("focus", function () { selectSpine(sp, false); });
      sp.addEventListener("click", function () { selectSpine(sp, true); });
      sp.addEventListener("dblclick", function () {
        var href = sp.getAttribute("data-href");
        if (href) window.location.href = href;
      });
      sp.addEventListener("keydown", function (e) {
        if (e.key === "ArrowRight") { e.preventDefault(); stepSpine(1); if (activeSpine) activeSpine.focus(); }
        else if (e.key === "ArrowLeft") { e.preventDefault(); stepSpine(-1); if (activeSpine) activeSpine.focus(); }
        else if (e.key === "Enter") {
          var href = sp.getAttribute("data-href");
          if (href) window.location.href = href;
        }
      });
    });

    bookcase.querySelectorAll("[data-stack-filter]").forEach(function (fb) {
      fb.addEventListener("click", function () {
        var flt = fb.getAttribute("data-stack-filter");
        bookcase.querySelectorAll("[data-stack-filter]").forEach(function (x) {
          x.setAttribute("aria-pressed", String(x === fb));
        });
        var sIn = doc.getElementById("odl-shelf-filter");
        applyStackFilter(flt, sIn ? sIn.value : "");
      });
    });

    if (rdPrev) rdPrev.addEventListener("click", function () { stepSpine(-1); });
    if (rdNext) rdNext.addEventListener("click", function () { stepSpine(1); });

    if (spines.length) selectSpine(spines[0], false);
  }

  // ------------------------------------------------------------------ Pip-Boy Split-Pane Project Archive Selector
  var projList = doc.getElementById("odl-proj-list");
  if (projList) {
    var projItems = Array.prototype.slice.call(projList.querySelectorAll("[data-proj-item]"));
    var dTitle = doc.getElementById("odl-dos-title");
    var dVer = doc.getElementById("odl-dos-ver");
    var dAcc = doc.getElementById("odl-dos-access");
    var dTc = doc.getElementById("odl-dos-tc");
    var dIsa = doc.getElementById("odl-dos-isa");
    var dMw = doc.getElementById("odl-dos-mw");
    var dOr = doc.getElementById("odl-dos-oracles");
    var dPid = doc.getElementById("odl-dos-pid");
    var dCl = doc.getElementById("odl-dos-claims");
    var dBar = doc.getElementById("odl-dos-bar");
    var dOpen = doc.getElementById("odl-dos-open");

    function selectProj(el) {
      if (!el) return;
      projItems.forEach(function (x) { x.setAttribute("aria-selected", String(x === el)); });
      var acc = el.getAttribute("data-access") || "OPEN";
      var pct = el.getAttribute("data-pct") || "0";
      var claimsN = el.getAttribute("data-claims") || "0";
      if (dTitle) dTitle.textContent = el.getAttribute("data-name") || "";
      if (dVer) dVer.textContent = el.getAttribute("data-ver") || "PC";
      if (dAcc) {
        dAcc.textContent = acc;
        dAcc.className = "pill " + (acc === "OPEN" ? "ok" : "warn");
      }
      if (dTc) dTc.textContent = el.getAttribute("data-tc") || "";
      if (dIsa) dIsa.textContent = el.getAttribute("data-isa") || "";
      if (dMw) dMw.textContent = el.getAttribute("data-mw") || "";
      if (dOr) dOr.textContent = el.getAttribute("data-oracles") || "";
      if (dPid) dPid.textContent = el.getAttribute("data-pid") || "";
      if (dCl) dCl.textContent = claimsN + " CLAIMS (" + pct + "%)";
      if (dOpen) dOpen.setAttribute("href", el.getAttribute("href") || "/catalog");
      if (dBar) {
        dBar.querySelectorAll("rect.fill, rect.stripes").forEach(function (r) {
          r.setAttribute("width", pct + "%");
        });
      }
    }

    projItems.forEach(function (el, idx) {
      el.addEventListener("mouseenter", function () { selectProj(el); });
      el.addEventListener("focus", function () { selectProj(el); });
      el.addEventListener("keydown", function (e) {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          var vis = projItems.filter(function (x) { return x.getAttribute("data-filtered") !== "hide"; });
          if (!vis.length) return;
          var ci = vis.indexOf(el);
          var ni = (ci + (e.key === "ArrowDown" ? 1 : -1) + vis.length) % vis.length;
          selectProj(vis[ni]);
          vis[ni].focus();
        }
      });
    });
  }

  // ------------------------------------------------------------------ Live RobCo Terminal Archive Filter
  var shelfFilter = doc.getElementById("odl-shelf-filter");
  if (shelfFilter) {
    var filterRows = Array.prototype.slice.call(doc.querySelectorAll("[data-filter]"));
    shelfFilter.addEventListener("input", function () {
      var q = shelfFilter.value.trim().toLowerCase();
      filterRows.forEach(function (row) {
        var hay = (row.getAttribute("data-filter") || "").toLowerCase();
        row.setAttribute("data-filtered", (!q || hay.indexOf(q) !== -1) ? "show" : "hide");
      });
      var bc = doc.getElementById("odl-bookcase");
      if (bc) {
        var curF = bc.querySelector('[data-stack-filter][aria-pressed="true"]');
        var flt = curF ? curF.getAttribute("data-stack-filter") : "all";
        var sps = Array.prototype.slice.call(bc.querySelectorAll(".spine"));
        var shown = 0;
        sps.forEach(function (sp) {
          var isa = sp.getAttribute("data-isa") || "";
          var ver = sp.getAttribute("data-verified") === "1";
          var hay = (sp.getAttribute("data-search") || "").toLowerCase();
          var ok = true;
          if (flt === "x64") ok = (isa === "x64-msvc");
          else if (flt === "x86") ok = (isa === "x86-msvc");
          else if (flt === "console") ok = (isa !== "x64-msvc" && isa !== "x86-msvc");
          else if (flt === "verified") ok = ver;
          if (ok && q && hay.indexOf(q) === -1) ok = false;
          sp.setAttribute("data-hidden", ok ? "false" : "true");
          if (ok) shown++;
        });
        var cb = doc.getElementById("odl-stack-count");
        if (cb) cb.textContent = shown + " shown";
      }
    });
    shelfFilter.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && shelfFilter.value.trim()) {
        window.location.href = "/search?q=" + encodeURIComponent(shelfFilter.value.trim());
      }
    });
  }
})();
