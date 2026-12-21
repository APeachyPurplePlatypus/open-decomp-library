/* Interactive Clean-Room A/B Compiler Playground (strict CSP: script-src 'self', zero inline styles). */
(function () {
  "use strict";
  var doc = document;
  var root = doc.getElementById("odl-pg-app");
  if (!root) return;

  var tcSel = doc.getElementById("pg-toolchain");
  var symIn = doc.getElementById("pg-symbol");
  var langSel = doc.getElementById("pg-lang");
  var flagsA = doc.getElementById("pg-flags-a");
  var flagsB = doc.getElementById("pg-flags-b");
  var srcA = doc.getElementById("pg-src-a");
  var srcB = doc.getElementById("pg-src-b");
  var sameChk = doc.getElementById("pg-same-src");
  var runBtn = doc.getElementById("pg-run");
  var statusEl = doc.getElementById("pg-status");
  var outBox = doc.getElementById("pg-output");
  var presetBar = doc.getElementById("pg-presets");

  var presetsByTc = {};
  var currentJob = null;
  var pollTimer = null;
  var diffOnly = false;

  function setStatus(txt, tone) {
    if (!statusEl) return;
    statusEl.textContent = txt;
    statusEl.className = "mono small " + (tone || "muted");
  }

  function syncSameSource() {
    if (!sameChk || !srcB) return;
    var same = sameChk.checked;
    srcB.disabled = same;
    if (same) srcB.placeholder = "Using Side A source (flags-only comparison)";
    else srcB.placeholder = "Leave blank to reuse Side A source, or enter Side B C/C++...";
  }
  if (sameChk) sameChk.addEventListener("change", syncSameSource);

  function enableTabKey(ta) {
    if (!ta) return;
    ta.addEventListener("keydown", function (e) {
      if (e.key === "Tab") {
        e.preventDefault();
        var s = ta.selectionStart, end = ta.selectionEnd;
        ta.value = ta.value.substring(0, s) + "    " + ta.value.substring(end);
        ta.selectionStart = ta.selectionEnd = s + 4;
      } else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        triggerCompile();
      }
    });
  }
  enableTabKey(srcA);
  enableTabKey(srcB);

  function applyPreset(tcId, announce) {
    var p = presetsByTc[tcId];
    if (!p) return;
    if (tcSel) tcSel.value = p.toolchain;
    if (symIn) symIn.value = p.symbol || "probe_fn";
    if (langSel) langSel.value = p.lang || "";
    if (flagsA) flagsA.value = p.flags || "";
    if (flagsB) flagsB.value = p.flags_b || p.flags || "";
    if (srcA) srcA.value = p.source_a || "";
    var hasB = Boolean(p.source_b && p.source_b.trim() && p.source_b !== p.source_a);
    if (sameChk) sameChk.checked = !hasB;
    if (srcB) srcB.value = hasB ? p.source_b : "";
    syncSameSource();
    if (presetBar) {
      presetBar.querySelectorAll("[data-pg-preset]").forEach(function (b) {
        b.setAttribute("aria-pressed", String(b.getAttribute("data-pg-preset") === p.toolchain));
      });
    }
    if (announce) setStatus("Loaded " + p.label + " preset — press Compile A vs B (Ctrl+Enter).", "muted");
  }

  function applyJobRequest(job) {
    if (!job || !job.probe) return;
    var pr = job.probe;
    if (tcSel && pr.toolchain) tcSel.value = pr.toolchain;
    if (symIn && pr.symbol) symIn.value = pr.symbol;
    if (langSel) langSel.value = pr.lang || "";
    if (flagsA) flagsA.value = pr.flags || "";
    if (flagsB) flagsB.value = pr.flags_b || pr.flags || "";
    if (srcA) srcA.value = pr.source_a || "";
    var hasB = Boolean(pr.source_b && pr.source_b.trim() && pr.source_b !== pr.source_a);
    if (sameChk) sameChk.checked = !hasB;
    if (srcB) srcB.value = hasB ? pr.source_b : "";
    syncSameSource();
  }

  function mk(tag, cls, text) {
    var el = doc.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function renderDiffTable(diffObj) {
    var wrap = mk("div", "pg-diff-wrap");
    var tbl = mk("table", "pg-diff");
    var thead = mk("thead");
    var hr = mk("tr");
    hr.appendChild(mk("th", "pg-ln", "#"));
    hr.appendChild(mk("th", "", "Side A Assembly"));
    hr.appendChild(mk("th", "pg-ln", "#"));
    hr.appendChild(mk("th", "", "Side B Assembly"));
    thead.appendChild(hr);
    tbl.appendChild(thead);

    var tb = mk("tbody");
    var rows = (diffObj && diffObj.rows) || [];
    var shown = 0;
    rows.forEach(function (r) {
      if (diffOnly && r.kind === "same") return;
      shown += 1;
      var tr = mk("tr", "pg-row pg-" + r.kind);
      tr.appendChild(mk("td", "pg-ln", r.ai ? String(r.ai) : ""));
      tr.appendChild(mk("td", "pg-code", r.a || ""));
      tr.appendChild(mk("td", "pg-ln", r.bi ? String(r.bi) : ""));
      tr.appendChild(mk("td", "pg-code", r.b || ""));
      tb.appendChild(tr);
    });
    if (!shown) {
      var er = mk("tr");
      var td = mk("td", "muted small", diffOnly ? "No differing instructions (Side A and Side B compiled identically)." : "No instructions returned.");
      td.colSpan = 4;
      er.appendChild(td);
      tb.appendChild(er);
    }
    tbl.appendChild(tb);
    wrap.appendChild(tbl);
    return wrap;
  }

  function promoteCurrentJob() {
    if (!currentJob || !currentJob.probe) return;
    var pr = currentJob.probe;
    var res = currentJob.result || {};
    var ana = currentJob.analysis || {};
    var sug = currentJob.suggested_expect || {};
    var tc = pr.toolchain || currentJob.toolchain || "";
    var preset = presetsByTc[tc];
    var secs = preset ? preset.sections : (tc ? [tc] : []);
    var summary = res.asm_differs
      ? ("Compiled on " + tc + (res.compiler_version ? " (" + res.compiler_version + ")" : "") + ": A=" + (res.a_count || 0) + " insns vs B=" + (res.b_count || 0) + " insns.")
      : "";
    var payload = {
      toolchain: tc,
      isa: currentJob.isa_pack || (preset ? preset.isa : "x64-msvc"),
      sections: secs,
      symbol: pr.symbol || "probe_fn",
      flags: pr.flags || "",
      flags_b: pr.flags_b || pr.flags || "",
      source_a: pr.source_a || "",
      source_b: (pr.source_b && pr.source_b !== pr.source_a) ? pr.source_b : "",
      a_has: (sug.a_contains || []).join("\n"),
      b_has: (sug.b_contains || []).join("\n"),
      a_lacks: (sug.a_absent || []).join("\n"),
      b_lacks: (sug.b_absent || []).join("\n"),
      symptoms: (ana.symptoms || []).join(", "),
      patterns: (ana.patterns || []).join(", "),
      summary: summary
    };
    try {
      sessionStorage.setItem("odl_promote_probe", JSON.stringify(payload));
    } catch (_) {}
    window.location.href = "/new?from=playground";
  }

  function renderJob(job, cached) {
    currentJob = job;
    if (!outBox) return;
    outBox.textContent = "";

    var res = job.result || {};
    if (job.status === "error" || !res.ok) {
      var errBox = mk("div", "notice bad");
      var st = mk("strong", "", "Compilation failed (" + (res.toolchain || job.toolchain) + "): ");
      errBox.appendChild(st);
      errBox.appendChild(doc.createTextNode(res.error || "Unknown compiler sandbox error."));
      outBox.appendChild(errBox);
      return;
    }

    // 1. Summary & Action Bar
    var bar = mk("div", "pg-res-bar");
    var left = mk("div", "pg-res-meta");
    var compLbl = ((res.driver || "") + " " + (res.compiler_version || "")).trim() || res.toolchain || job.toolchain;
    left.appendChild(mk("span", "pill sec", res.toolchain || job.toolchain));
    left.appendChild(mk("span", "pill cert", compLbl));
    left.appendChild(mk("span", "pill", "A=" + (res.a_count || 0) + " · B=" + (res.b_count || 0) + " insns"));
    if (res.asm_differs) {
      var dcnt = (job.diff && job.diff.diff_rows) || 0;
      left.appendChild(mk("span", "pill ok", "ASM DIFFERS (" + dcnt + " diff rows)"));
    } else {
      left.appendChild(mk("span", "pill warn", "IDENTICAL ASM"));
    }
    left.appendChild(mk("span", "pill", cached ? "CACHED" : ((res.elapsed_ms || 0) + "ms · AIR-GAPPED")));

    var right = mk("div", "pg-res-actions");
    var toggleBtn = mk("button", "btn sm", diffOnly ? "Show all lines" : "Diff only");
    toggleBtn.type = "button";
    toggleBtn.addEventListener("click", function () {
      diffOnly = !diffOnly;
      renderJob(job, cached);
    });
    right.appendChild(toggleBtn);

    var shareBtn = mk("button", "btn sm", "Copy share URL");
    shareBtn.type = "button";
    shareBtn.addEventListener("click", function () {
      var u = window.location.origin + "/playground?job=" + encodeURIComponent(job.id);
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(u).then(function () {
          shareBtn.textContent = "Copied!";
          setTimeout(function () { shareBtn.textContent = "Copy share URL"; }, 1800);
        }).catch(function () {});
      }
      if (window.history && window.history.replaceState) {
        window.history.replaceState(null, "", "/playground?job=" + encodeURIComponent(job.id));
      }
    });
    right.appendChild(shareBtn);

    var promBtn = mk("button", "btn primary sm", "Promote to Claim →");
    promBtn.type = "button";
    promBtn.id = "pg-promote";
    if (!res.asm_differs) promBtn.title = "Measured claims require Side A and Side B assembly to differ";
    promBtn.addEventListener("click", promoteCurrentJob);
    right.appendChild(promBtn);

    bar.appendChild(left);
    bar.appendChild(right);
    outBox.appendChild(bar);

    // 2. Side-by-side Assembly Diff Card
    var diffCard = mk("div", "card");
    var dh = mk("header");
    dh.appendChild(mk("h2", "", "Side-by-Side Assembly · " + (res.symbol || job.symbol || "probe_fn")));
    var truncBits = [];
    if (res.a_truncated) truncBits.push("A truncated at 200 insns");
    if (res.b_truncated) truncBits.push("B truncated at 200 insns");
    dh.appendChild(mk("span", "small muted mono", truncBits.join(" · ") || ("ISA " + (job.isa_pack || "base"))));
    diffCard.appendChild(dh);
    var db = mk("div", "body");
    db.appendChild(renderDiffTable(job.diff));
    diffCard.appendChild(db);
    outBox.appendChild(diffCard);

    // 3. Live Analysis Grid (Symptoms/Claims + c2.dll Passes / Suggested Assertions)
    var grid = mk("div", "pg-analysis");

    // Left: Symptoms & Matching Verified ODL Claims
    var c1 = mk("div", "card");
    var c1h = mk("header");
    c1h.appendChild(mk("h3", "", "Detected ISA Symptoms & Matching ODL Claims"));
    c1h.appendChild(mk("span", "pill", job.isa_pack || "base"));
    c1.appendChild(c1h);
    var c1b = mk("div", "body");
    var ana = job.analysis || {};
    var syms = ana.symptoms || [];
    var pats = ana.patterns || [];
    if (syms.length || pats.length) {
      var rack = mk("div", "chips");
      syms.forEach(function (s) { rack.appendChild(mk("span", "pill ok", "symptom: " + s)); });
      pats.forEach(function (p) { rack.appendChild(mk("span", "pill sec", "pattern: " + p)); });
      c1b.appendChild(rack);
    } else {
      c1b.appendChild(mk("p", "small muted", res.asm_differs
        ? "No named symptom rule triggered automatically — this may be a new compiler quirk worth promoting!"
        : "Change a flag or expression on Side B to trigger A-vs-B symptom matching."));
    }
    var rel = job.related_claims || [];
    if (rel.length) {
      var rlist = mk("div", "c2-claims");
      rel.forEach(function (cl) {
        var a = mk("a", "c2-claim");
        a.href = "/claim/" + cl.id;
        var idSp = mk("span", "mono");
        idSp.appendChild(mk("strong", "", cl.id));
        a.appendChild(idSp);
        a.appendChild(mk("span", "c2-claim-title", cl.title));
        var meta = mk("span", "c2-claim-meta");
        if (cl.verified) meta.appendChild(mk("span", "pill cert", "VERIFIED"));
        a.appendChild(meta);
        rlist.appendChild(a);
      });
      c1b.appendChild(rlist);
    }
    c1.appendChild(c1b);
    grid.appendChild(c1);

    // Right: c2.dll Passes (if MSVC) + Suggested Probe Assertions
    var c2 = mk("div", "card");
    var c2h = mk("header");
    var c2Hits = job.c2_passes || [];
    c2h.appendChild(mk("h3", "", c2Hits.length ? "Why Did MSVC Do That? (c2.dll) & Assertions" : "Suggested Probe Assertions"));
    if (c2Hits.length) {
      var allL = mk("a", "btn sm", "All 12 passes →");
      allL.href = "/c2-passes";
      c2h.appendChild(allL);
    }
    c2.appendChild(c2h);
    var c2b = mk("div", "body");

    if (c2Hits.length) {
      c2Hits.forEach(function (hp) {
        var hb = mk("div", "c2-hit");
        var hh = mk("div", "c2-hit-head");
        var pl = mk("a", "", hp.title);
        pl.href = "/c2-passes#" + hp.id;
        var stg = mk("strong");
        stg.appendChild(pl);
        hh.appendChild(stg);
        hh.appendChild(mk("span", "pill sec", hp.stage));
        hb.appendChild(hh);
        var symsRow = mk("div", "c2-syms");
        (hp.anchor_symbols || []).slice(0, 3).forEach(function (s) {
          var sa = mk("a", "c2-sym");
          sa.href = s.href;
          sa.appendChild(mk("span", "mono", s.name));
          sa.appendChild(mk("span", "c2-va", s.va));
          symsRow.appendChild(sa);
        });
        hb.appendChild(symsRow);
        c2b.appendChild(hb);
      });
    }

    var sug = job.suggested_expect || {};
    var aHas = sug.a_contains || [];
    var bHas = sug.b_contains || [];
    if (aHas.length || bHas.length) {
      c2b.appendChild(mk("div", "c2-k", "Auto-generated probe regexes (pre-filled on Promote)"));
      var pre = mk("pre", "small mono",
        "a_contains: " + JSON.stringify(aHas) + "\n" +
        "b_contains: " + JSON.stringify(bHas) + "\n" +
        "a_absent:   " + JSON.stringify(sug.a_absent || []) + "\n" +
        "b_absent:   " + JSON.stringify(sug.b_absent || [])
      );
      c2b.appendChild(pre);
    } else if (!c2Hits.length) {
      c2b.appendChild(mk("p", "small muted", "When Side A and Side B emit distinct mnemonics, clean-room regex assertions will be auto-generated here for one-click promotion to /new."));
    }
    c2.appendChild(c2b);
    grid.appendChild(c2);

    outBox.appendChild(grid);
  }

  function stopPolling() {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    if (runBtn) runBtn.disabled = false;
  }

  function pollJob(jobId, startedAt) {
    stopPolling();
    if (runBtn) runBtn.disabled = true;
    var tries = 0;

    function tick() {
      tries += 1;
      var el = ((Date.now() - startedAt) / 1000).toFixed(1);
      fetch("/api/v1/playground_job/" + encodeURIComponent(jobId), { credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (!d || !d.ok || !d.job) {
            stopPolling();
            setStatus("Error: " + ((d && d.error) || "could not fetch job"), "bad");
            return;
          }
          var j = d.job;
          if (j.status === "queued") {
            setStatus("QUEUED FOR AIR-GAPPED WORKER · " + el + "s", "warn");
          } else if (j.status === "running") {
            setStatus("COMPILING IN SANDBOX · " + el + "s", "warn");
          } else {
            stopPolling();
            setStatus(
              j.status === "done"
                ? ("COMPILED · " + ((j.result && j.result.elapsed_ms) || 0) + "ms in air-gapped sandbox")
                : "COMPILE ERROR",
              j.status === "done" ? "ok" : "bad"
            );
            renderJob(j, false);
          }
          if (tries >= 80) {
            stopPolling();
            setStatus("Timed out waiting for compiler worker.", "bad");
          }
        })
        .catch(function (err) {
          stopPolling();
          setStatus("Network error: " + err, "bad");
        });
    }

    pollTimer = setInterval(tick, 750);
    setTimeout(tick, 350);
  }

  function triggerCompile() {
    if (!tcSel || !srcA) return;
    stopPolling();
    var payload = {
      toolchain: tcSel.value,
      symbol: (symIn && symIn.value.trim()) || "probe_fn",
      lang: (langSel && langSel.value) || "",
      flags: (flagsA && flagsA.value.trim()) || "",
      flags_b: (flagsB && flagsB.value.trim()) || (flagsA && flagsA.value.trim()) || "",
      source_a: srcA.value || "",
      source_b: (sameChk && sameChk.checked) ? "" : (srcB ? srcB.value : "")
    };
    if (runBtn) runBtn.disabled = true;
    var t0 = Date.now();
    setStatus("Submitting clean-room A/B snippet to air-gapped farm...", "warn");

    fetch("/api/v1/playground_compile", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    })
      .then(function (r) { return r.json().then(function (d) { return { status: r.status, data: d }; }); })
      .then(function (resp) {
        var d = resp.data || {};
        if (!d.ok || !d.job) {
          stopPolling();
          setStatus("Rejected: " + (d.error || ("HTTP " + resp.status)), "bad");
          if (outBox) {
            outBox.textContent = "";
            outBox.appendChild(mk("div", "notice bad", d.error || "Compile request rejected."));
          }
          return;
        }
        if (window.history && window.history.replaceState) {
          window.history.replaceState(null, "", "/playground?job=" + encodeURIComponent(d.job.id));
        }
        if (d.cached || d.job.status === "done" || d.job.status === "error") {
          stopPolling();
          setStatus(d.cached ? "CACHED RESULT · <10ms" : "COMPILED", d.job.status === "done" ? "ok" : "bad");
          renderJob(d.job, Boolean(d.cached));
          return;
        }
        pollJob(d.job.id, t0);
      })
      .catch(function (err) {
        stopPolling();
        setStatus("Request failed: " + err, "bad");
      });
  }

  if (runBtn) runBtn.addEventListener("click", triggerCompile);

  // Boot: load presets + live worker availability, then honor ?job=, ?claim=, or ?tpl=
  fetch("/api/v1/playground_presets", { credentials: "same-origin" })
    .then(function (r) { return r.json(); })
    .then(function (d) {
      var presets = (d && d.presets) || [];
      var onlineSet = {};
      ((d && d.online_compilers) || []).forEach(function (id) { onlineSet[id.toLowerCase()] = true; });
      var anyWorkers = Object.keys(onlineSet).length > 0;

      if (tcSel) tcSel.textContent = "";
      if (presetBar) presetBar.textContent = "";

      presets.forEach(function (p) {
        presetsByTc[p.toolchain] = p;
        if (tcSel) {
          var opt = doc.createElement("option");
          opt.value = p.toolchain;
          var isOn = !anyWorkers || Boolean(onlineSet[p.toolchain.toLowerCase()]);
          opt.textContent = p.toolchain + " — " + p.label + (anyWorkers ? (isOn ? " [ONLINE]" : " [OFFLINE]") : "");
          tcSel.appendChild(opt);
        }
        if (presetBar) {
          var b = mk("button", "btn sm", p.label.split(" (")[0]);
          b.type = "button";
          b.setAttribute("data-pg-preset", p.toolchain);
          b.setAttribute("aria-pressed", "false");
          b.addEventListener("click", function () { applyPreset(p.toolchain, true); });
          presetBar.appendChild(b);
        }
      });

      var params = new URLSearchParams(window.location.search);
      var jobQ = params.get("job");
      var claimQ = params.get("claim");
      var tplQ = params.get("tpl");

      if (jobQ) {
        setStatus("Loading shared playground job " + jobQ + "...", "muted");
        fetch("/api/v1/playground_job/" + encodeURIComponent(jobQ), { credentials: "same-origin" })
          .then(function (r) { return r.json(); })
          .then(function (jd) {
            if (jd && jd.ok && jd.job) {
              applyJobRequest(jd.job);
              if (jd.job.status === "done" || jd.job.status === "error") {
                renderJob(jd.job, true);
                setStatus("Loaded shared compile " + jd.job.id, jd.job.status === "done" ? "ok" : "bad");
              } else {
                pollJob(jd.job.id, Date.now());
              }
            } else {
              applyPreset("x64/msvc-17.00", false);
              setStatus("Job not found; loaded default preset.", "warn");
            }
          })
          .catch(function () { applyPreset("x64/msvc-17.00", false); });
      } else if (claimQ) {
        setStatus("Loading synthetic probe from claim " + claimQ + "...", "muted");
        fetch("/api/v1/get_claim", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id: claimQ })
        })
          .then(function (r) { return r.json(); })
          .then(function (cd) {
            var cl = cd && cd.claim;
            var pr = cl && cl.probe;
            if (pr && pr.mode === "synthetic") {
              applyJobRequest({ probe: pr });
              setStatus("Loaded clean-room probe from " + cl.id + " (" + pr.toolchain + ") — edit & click Compile A vs B.", "ok");
            } else {
              applyPreset("x64/msvc-17.00", false);
              setStatus("Claim " + claimQ + " has no synthetic probe; loaded default preset.", "warn");
            }
          })
          .catch(function () { applyPreset("x64/msvc-17.00", false); });
      } else if (tplQ && presetsByTc[tplQ]) {
        applyPreset(tplQ, true);
      } else if (presets.length) {
        applyPreset(presets[0].toolchain, false);
      }
    })
    .catch(function () {
      setStatus("Could not load compiler presets.", "bad");
    });
})();
