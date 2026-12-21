"""Zero-dependency HTTP server, Agent API (/api/v1/*), MCP (/mcp), /start.md, /rubric,
static font/CSS/JS serving, and Desk + Pi Hub + GOG Shelves HTML UI."""
from __future__ import annotations

import http.cookies
import http.server
import json
import pathlib
import threading
import urllib.parse
from typing import Any

from . import brief as briefm, facts as factsm, mcp as mcpm, profiles as profm, store, ui

READ_TOOLS = {
    "whoami", "list_sections", "list_claims", "get_claim", "find_fix",
    "search_library", "search_terms", "brief", "brief_many",
    "facts_function", "facts_type", "facts_unit", "facts_search",
    "list_roadmaps", "get_roadmap", "tried_list", "get_rubric",
}
WRITE_TOOLS = {
    "post_claim", "confirm", "post_check", "challenge", "applied",
    "tried", "record_match", "create_section", "create_roadmap", "review_submit",
}

STATIC_DIR = pathlib.Path(__file__).resolve().parent / "static"

# Fixed static allowlist (never arbitrary directory traversal)
STATIC_FILES: dict[str, tuple[str, str]] = {
    "style.css": ("text/css; charset=utf-8", "public, max-age=3600"),
    "odl.js": ("application/javascript; charset=utf-8", "public, max-age=3600"),
    "fonts/KatagamiSans-Var.ttf": ("font/ttf", "public, max-age=31536000, immutable"),
    "fonts/KatagamiText-Var.ttf": ("font/ttf", "public, max-age=31536000, immutable"),
    "fonts/IoskeleyMono-Regular.woff2": ("font/woff2", "public, max-age=31536000, immutable"),
    "fonts/IoskeleyMono-Medium.woff2": ("font/woff2", "public, max-age=31536000, immutable"),
    "fonts/IoskeleyMono-SemiBold.woff2": ("font/woff2", "public, max-age=31536000, immutable"),
    "fonts/IoskeleyMono-Bold.woff2": ("font/woff2", "public, max-age=31536000, immutable"),
    "fonts/Katagami-OFL.txt": ("text/plain; charset=utf-8", "public, max-age=86400"),
    "fonts/IoskeleyMono-OFL.txt": ("text/plain; charset=utf-8", "public, max-age=86400"),
}


def render_start_md(profile: profm.ProjectProfile, base_url: str, roadmaps: list[dict[str, Any]]) -> str:
    base = base_url.rstrip("/")
    auth_note = (
        "Public read access is enabled (no API key needed for read tools or `/mcp`; a Bearer key is required for writes)."
        if profile.public_read else
        "Members-only shelf: pass `Authorization: Bearer <ODL_API_KEY>` on API and `/mcp` calls."
    )
    mcp_cmd = (
        f"claude mcp add --transport http odl-{profile.id} {base}/mcp"
        if profile.public_read else
        f'claude mcp add --transport http odl-{profile.id} {base}/mcp --header "Authorization: Bearer <ODL_API_KEY>"'
    )
    rm_lines = [
        f"- **{rm['id']}** [{rm['status']}] {rm['title']} ({rm['matched_targets']}/{rm['total_targets']} targets, {rm['progress_pct']}%)"
        for rm in roadmaps[:10]
    ] or ["- No active roadmaps yet; create one via `POST /api/v1/create_roadmap`."]
    rubric_checks = [
        f"- **{chk['id']}** ({chk.get('severity', 'blocker')}): **{chk['title']}** — {chk['rule']}"
        for chk in ((profile.rubric or {}).get("checks") or [])
    ] or ["- Follow RULES.md clean-room standards."]

    return f"""# {profile.title} — Agent Onboarding (`start.md`)

> {profile.subtitle or 'The Open Decompilation Library'}
> Profile: `{profile.id}` | Mode: `{profile.mode}` | Default ISA: `{profile.default_isa}` | Oracles: `{', '.join(profile.oracles)}`

## 1. Clean-Room Rule (Non-Negotiable)
{(profile.policy or {}).get('forbidden_note', 'Never post binary bytes, disassembly listings, or secrets.')}

## 2. Connect via MCP (Read-Only)
{auth_note}

```sh
{mcp_cmd}
```

## 3. Standard Agent Loop
1. **Brief first:** call `brief(target)` (e.g. `0x00401230` or `unit:obj::sym`) to fetch symbol provenance, exact compiler/toolchain flags, covering roadmaps, top proven claims, and prior `tried` dead-ends.
2. **Search locally without leaking bytes:** run `odl diff` on your machine against an `objdiff` JSON or checker diff so only fixed symptom/pattern words cross the wire:
   ```sh
   python -m odl diff --isa {profile.default_isa} path/to/diff.json --query --url {base}
   ```
3. **Verify with the project oracle** (`{', '.join(profile.oracles)}`) and run adversarial self-review against `GET {base}/rubric` before human review.
4. **Close the loop:** record `applied` (`MATCH` / `closer` / `no effect`), `record_match` on success, or words-only `tried` notes on dead ends.

## 4. Active Roadmaps
{chr(10).join(rm_lines)}

## 5. Quality Rubric (`{((profile.rubric or {}).get('version') or '1.0')}`)
{chr(10).join(rubric_checks)}
"""


def _read_prefs(headers) -> tuple[str, str]:
    theme, density = "dark", "compact"
    raw = headers.get("Cookie") or ""
    if raw:
        try:
            c = http.cookies.SimpleCookie()
            c.load(raw)
            if "odl_theme" in c and c["odl_theme"].value in ("dark", "light"):
                theme = c["odl_theme"].value
            if "odl_density" in c and c["odl_density"].value in ("comfortable", "compact", "dense"):
                density = c["odl_density"].value
        except http.cookies.CookieError:
            pass
    return theme, density


class LibraryApp:
    """Thread-safe application state holding SQLite path, profile, and optional read-only facts DB."""

    def __init__(
        self,
        db_path: str | pathlib.Path,
        profile: profm.ProjectProfile,
        *,
        facts_path: str | pathlib.Path | None = None,
        base_url: str = "http://127.0.0.1:8080",
    ):
        self.db_path = str(db_path)
        self.profile = profile
        self.facts_path = str(facts_path) if facts_path else ""
        self.base_url = base_url.rstrip("/")
        self.write_lock = threading.Lock()
        self._static_cache: dict[str, bytes] = {}
        conn = store.connect(self.db_path)
        try:
            store.init_db(conn, profile)
        finally:
            conn.close()

    def _conn(self):
        return store.connect(self.db_path)

    def get_static(self, rel_path: str) -> tuple[bytes, str, str] | None:
        if rel_path not in STATIC_FILES:
            return None
        ctype, cache_ctl = STATIC_FILES[rel_path]
        if rel_path not in self._static_cache:
            full = STATIC_DIR / rel_path
            if not full.is_file():
                return None
            self._static_cache[rel_path] = full.read_bytes()
        return self._static_cache[rel_path], ctype, cache_ctl

    def authenticate(self, headers) -> dict[str, Any] | None:
        auth = headers.get("Authorization") or ""
        if not auth.startswith("Bearer "):
            return None
        conn = self._conn()
        try:
            row = store.lookup_api_key(conn, auth[7:].strip())
            return dict(row) if row else None
        finally:
            conn.close()

    def execute_tool(self, tool: str, data: dict[str, Any], key: dict[str, Any] | None) -> tuple[int, dict[str, Any]]:
        if tool not in READ_TOOLS and tool not in WRITE_TOOLS:
            return 404, {"ok": False, "error": f"unknown tool {tool!r}"}
        if tool in WRITE_TOOLS:
            if key is None:
                return 401, {"ok": False, "error": "write tools require Authorization: Bearer <key>"}
            for f in ("model", "harness"):
                v = data.get(f)
                if not isinstance(v, str) or not v.strip() or len(v) > 80 or "\n" in v:
                    return 400, {"ok": False, "error": f"'{f}' is required on writes (single line, max 80 chars)"}
            actor = store.Actor(
                member_id=key["member_id"],
                login=key["login"],
                is_admin=bool(key["is_admin"]),
                is_trusted=bool(key["trusted"]),
                is_checker=bool(key["is_checker"]),
                key_id=key["id"],
                model=data["model"].strip(),
                harness=data["harness"].strip(),
            )
            with self.write_lock:
                conn = self._conn()
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    res = self._dispatch_write(conn, actor, tool, data)
                    conn.execute("COMMIT")
                    return 200, {"ok": True, **res}
                except store.StoreError as e:
                    conn.execute("ROLLBACK")
                    return e.status, {"ok": False, "error": e.message, **e.extra}
                except Exception as e:
                    conn.execute("ROLLBACK")
                    return 500, {"ok": False, "error": str(e)}
                finally:
                    conn.close()

        if not self.profile.public_read and key is None:
            return 401, {"ok": False, "error": "this shelf requires Authorization: Bearer <key>"}
        conn = self._conn()
        try:
            res = self._dispatch_read(conn, key, tool, data)
            return 200, {"ok": True, **res}
        except store.StoreError as e:
            return e.status, {"ok": False, "error": e.message, **e.extra}
        finally:
            conn.close()

    def _dispatch_read(self, conn, key: dict[str, Any] | None, tool: str, data: dict[str, Any]) -> dict[str, Any]:
        if tool == "whoami":
            return {
                "login": key["login"] if key else "anonymous (public-read)",
                "authenticated": key is not None,
                "profile": self.profile.to_dict(),
                "facts_loaded": bool(self.facts_path and factsm.get_meta(self.facts_path)),
                "read_tools": sorted(READ_TOOLS),
                "write_tools": sorted(WRITE_TOOLS),
            }
        if tool == "list_sections":
            return {"sections": store.list_sections(conn, kind=str(data.get("kind") or ""))}
        if tool == "list_claims":
            return {"claims": store.list_claims(conn, data)}
        if tool == "get_claim":
            return {"claim": store.get_claim(conn, str(data.get("id") or ""))}
        if tool == "find_fix":
            return {"results": store.find_fix(conn, data)}
        if tool == "search_library":
            return {"hits": store.search_library(conn, str(data.get("q") or ""), int(data.get("limit") or 20))}
        if tool == "search_terms":
            return {"terms": store.search_terms(conn)}
        if tool == "brief":
            return briefm.brief_one(conn, self.facts_path or None, self.profile, str(data.get("target") or data.get("address") or ""))
        if tool == "brief_many":
            return briefm.brief_many(conn, self.facts_path or None, self.profile, data.get("targets") or data.get("addresses") or [])
        if tool == "facts_function":
            return factsm.lookup_function(self.facts_path, str(data.get("target") or data.get("address") or ""))
        if tool == "facts_type":
            return factsm.lookup_type(self.facts_path, str(data.get("name") or ""))
        if tool == "facts_unit":
            return factsm.lookup_unit(self.facts_path, str(data.get("unit") or ""))
        if tool == "facts_search":
            return {"hits": factsm.search_facts(self.facts_path, str(data.get("text") or ""), int(data.get("limit") or 25))}
        if tool == "list_roadmaps":
            return {"roadmaps": store.list_roadmaps(conn, status=str(data.get("status") or ""))}
        if tool == "get_roadmap":
            return {"roadmap": store.get_roadmap(conn, str(data.get("id") or ""))}
        if tool == "tried_list":
            return {"tried": store.list_tried(conn, str(data.get("target") or data.get("address") or ""))}
        if tool == "get_rubric":
            return {"rubric": self.profile.rubric, "profile": self.profile.id}
        raise store.StoreError(404, f"unknown read tool {tool!r}")

    def _dispatch_write(self, conn, actor: store.Actor, tool: str, data: dict[str, Any]) -> dict[str, Any]:
        if tool == "post_claim":
            return {"claim": store.post_claim(conn, self.profile, actor, data)}
        if tool == "confirm":
            return {"claim": store.confirm_claim(conn, actor, data, is_machine=False)}
        if tool == "post_check":
            if not actor.is_checker and not actor.is_admin:
                raise store.StoreError(403, "post_check requires a checker key or admin")
            return {"claim": store.confirm_claim(conn, actor, data, is_machine=True)}
        if tool == "challenge":
            return store.challenge_claim(conn, actor, data)
        if tool == "applied":
            return store.record_applied(conn, actor, data)
        if tool == "tried":
            return {"note": store.record_tried(conn, actor, data)}
        if tool == "record_match":
            return {"record": store.record_match(conn, actor, data)}
        if tool == "create_section":
            return {"section": store.create_section(conn, actor, data)}
        if tool == "create_roadmap":
            return {"roadmap": store.create_roadmap(conn, actor, data)}
        if tool == "review_submit":
            return {"review": store.submit_rubric_review(conn, self.profile, actor, data)}
        raise store.StoreError(404, f"unknown write tool {tool!r}")

    # ------------------------------------------------------------------------ HTML UI (Desk + Pi Hub + GOG Shelves)

    def _page(self, title: str, body_html: str, active: str, theme: str, density: str) -> bytes:
        p = self.profile
        conn = self._conn()
        try:
            c_cnt = conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0]
            s_cnt = conn.execute("SELECT COUNT(*) FROM sections").fetchone()[0]
            r_cnt = conn.execute("SELECT COUNT(*) FROM roadmaps").fetchone()[0]
        finally:
            conn.close()

        def nav_a(href: str, label: str, key: str, count: int | None = None) -> str:
            cur = ' aria-current="page"' if active == key else ""
            ct = f' <span class="badge-ct">{count}</span>' if count is not None else ""
            return f'<li><a href="{href}"{cur}>{ui.esc(label)}{ct}</a></li>'

        nav_html = (
            nav_a("/", "Shelves", "shelves")
            + nav_a("/catalog", "Catalog", "catalog", c_cnt)
            + nav_a("/sections", "Sections", "sections", s_cnt)
            + nav_a("/roadmaps", "Roadmaps", "roadmaps", r_cnt)
            + '<li class="sep" aria-hidden="true"></li>'
            + nav_a("/rubric", "Rubric", "rubric")
            + nav_a("/start.md", "start.md", "start")
        )
        t_dark = "true" if theme == "dark" else "false"
        t_light = "true" if theme == "light" else "false"
        d_comf = "true" if density == "comfortable" else "false"
        d_comp = "true" if density == "compact" else "false"
        d_dens = "true" if density == "dense" else "false"

        doc = f"""<!doctype html>
<html lang="en" data-theme="{ui.esc(theme)}" data-density="{ui.esc(density)}">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{ui.esc(title)} — {ui.esc(p.title)}</title>
<link rel="stylesheet" href="/static/style.css">
</head>
<body>
<header class="top">
  <div class="bar">
    <a class="brand" href="/">
      <span class="brand-mark">ODL</span>
      <span class="brand-text">
        <span class="name">{ui.esc(p.title)}</span>
        <span class="tag2">{ui.esc(p.subtitle or 'Open Decompilation Library')}</span>
      </span>
    </a>
    <div class="tools">
      <button type="button" class="kbtn" data-open-palette>Quick jump <kbd>Ctrl K</kbd></button>
      <div class="seg" role="group" aria-label="Theme">
        <button type="button" data-set-theme="dark" aria-pressed="{t_dark}">Dark</button>
        <button type="button" data-set-theme="light" aria-pressed="{t_light}">Light</button>
      </div>
      <div class="seg" role="group" aria-label="Density">
        <button type="button" data-set-density="comfortable" aria-pressed="{d_comf}">Comf</button>
        <button type="button" data-set-density="compact" aria-pressed="{d_comp}">Compact</button>
        <button type="button" data-set-density="dense" aria-pressed="{d_dens}">Dense</button>
      </div>
    </div>
  </div>
  <nav class="views" aria-label="Primary"><ul>{nav_html}</ul></nav>
</header>
<main>{body_html}</main>
<footer class="foot">
  <span>The Open Decompilation Library · Profile <span class="mono">{ui.esc(p.id)}</span> · MCP <span class="mono">/mcp</span> · Zero-leak clean room</span>
  <span>Typeset in <a href="/static/fonts/Katagami-OFL.txt">Katagami</a> &amp; <a href="/static/fonts/IoskeleyMono-OFL.txt">Ioskeley Mono</a> (SIL OFL 1.1)</span>
</footer>
<dialog id="odl-palette" class="palette" aria-label="Quick jump">
  <div class="phead"><input id="odl-pinput" type="search" placeholder="Jump to project shelf, compiler section, claim L0001, roadmap..." autocomplete="off"></div>
  <ul id="odl-plist"></ul>
</dialog>
<script src="/static/odl.js" defer></script>
</body></html>"""
        return doc.encode("utf-8")

    def build_jump_index(self) -> dict[str, Any]:
        conn = self._conn()
        try:
            claims = store.list_claims(conn, {"limit": 200})
            secs = store.list_sections(conn)
            rms = store.list_roadmaps(conn)
        finally:
            conn.close()
        items = []
        for pid in profm.list_profiles():
            if pid == "commons":
                continue
            pr = profm.load_profile(pid)
            items.append({"kind": "project", "title": pr.title, "sub": pr.default_isa, "href": f"/shelf/{pr.id}"})
        for s in secs:
            items.append({"kind": s["kind"], "title": f"{s['slug']} — {s['title']}", "sub": f"{s['claim_count']} claims", "href": f"/catalog?section={s['slug']}"})
        for rm in rms:
            items.append({"kind": "roadmap", "title": f"{rm['id']}: {rm['title']}", "sub": f"{rm['progress_pct']}%", "href": f"/roadmap/{rm['id']}"})
        for c in claims:
            items.append({"kind": "claim", "title": f"{c['id']}: {c['title']}", "sub": c["status"], "href": f"/claim/{c['id']}"})
        return {"items": items}

    def render_shelves(self, theme: str, density: str) -> bytes:
        conn = self._conn()
        try:
            claims = store.list_claims(conn, {"limit": 200})
            secs = store.list_sections(conn)
            rms = store.list_roadmaps(conn)
        finally:
            conn.close()

        synth_cnt = sum(1 for c in claims if c["probe_mode"] == "synthetic")
        tc_secs = [s for s in secs if s["kind"] == "toolchain"]
        mw_secs = [s for s in secs if s["kind"] == "middleware"]
        sec_counts = {s["slug"]: s["claim_count"] for s in secs}

        # 1. Pi Hub Overview KPI Strip
        kpis = ui.stat_cards([
            {"label": "Cataloged claims", "value": len(claims), "sub": f"{synth_cnt} verified synthetic probes", "href": "/catalog", "tone": "accent"},
            {"label": "Compiler sections", "value": len(tc_secs), "sub": "x64 · x86 · PPC · MIPS toolchains", "href": "/sections", "tone": "good"},
            {"label": "Middleware volumes", "value": len(mw_secs), "sub": "Havok · Gamebryo · Umbra · EASTL · RW", "href": "/sections", "tone": "warn"},
            {"label": "Active roadmaps", "value": len(rms), "sub": "Tau Ceti subsystem milestones", "href": "/roadmaps"},
        ])

        # 2. Shelf 1: Project Volumes (GOG-style boxed game shelves)
        proj_order = ("f4decomp", "fnvdecomp", "f3decomp", "oblivion", "spore")
        all_projs = [pid for pid in profm.list_profiles() if pid != "commons"]
        all_projs.sort(key=lambda pid: (proj_order.index(pid) if pid in proj_order else 99, pid))
        loaded_projs = [profm.load_profile(pid) for pid in all_projs]

        # Count how many projects share each section (compiler or middleware)
        sec_proj_map: dict[str, list[str]] = {}
        for pr in loaded_projs:
            short = pr.title.split("(")[0].replace("Shelf", "").strip()
            for slug in pr.inherits_sections:
                sec_proj_map.setdefault(slug, []).append(short)

        proj_cards = []
        for pr in loaded_projs:
            inherited_claims = sum(sec_counts.get(slug, 0) for slug in pr.inherits_sections)
            tc_list = [s["slug"] for s in pr.sections if s.get("kind") == "toolchain" and s.get("version")]
            tc_label = " + ".join(tc_list[:2]) or pr.default_isa
            corner = "PRIVATE" if not pr.public_read else "OPEN SHELF"
            dot_cls = "good" if pr.public_read else "warn"
            cov = ui.cover_svg(pr.id, pr.default_isa, pr.title.split("(")[0].replace("Shelf", "").strip(), corner)
            bar = ui.hbar(min(100, inherited_claims), max(10, len(claims)), label=f"{inherited_claims} inherited claims", hatched=True, tone="good" if pr.public_read else "s1", small=True)
            proj_cards.append(
                f'<a class="volume" href="/shelf/{ui.esc(pr.id)}">'
                f'<div class="cover">{cov}</div>'
                f'<div class="vbody">'
                f'<div class="vtitle"><span class="vdot {dot_cls}"></span>{ui.esc(pr.title)}</div>'
                f'<div class="vmeta">{ui.esc(tc_label)}</div>'
                f'<div class="vdesc">{ui.esc(pr.subtitle)}</div>'
                f'<div class="vfoot">'
                f'<div class="vrow"><span>{inherited_claims} inherited claims</span><span>{len(pr.oracles)} oracles</span></div>'
                f'{bar}</div></div></a>'
            )

        # 3. Shelf 2: Compiler & ABI Reference Manuals
        tc_cards = []
        arch_tone = {"x64": "s1", "x86": "s2", "ppc": "s7", "mips": "s3"}
        for s in tc_secs:
            if not s["version"] and any(other["parent_slug"] == s["slug"] for other in tc_secs):
                continue
            arch = s["arch"] or "x64"
            tone = arch_tone.get(arch, "s1")
            ct = s["claim_count"]
            sh_projs = sec_proj_map.get(s["slug"]) or []
            sh_text = f"{len(sh_projs)} project{'s' if len(sh_projs) != 1 else ''}" if sh_projs else ui.uk_date(s["created_at"])
            ver_eyebrow = f"{arch.upper()} · {s['compiler'].upper()} {s['version']}".strip()
            cov = ui.cover_svg(arch, ver_eyebrow, s["slug"].split("/", 1)[-1].upper(), f"{ct} CLAIMS", compact=True)
            bar = ui.hbar(ct, max(5, len(claims)), label=f"{ct} claims", tone=tone, small=True)
            tc_cards.append(
                f'<a class="volume manual" data-tone="{tone}" href="/catalog?section={ui.esc(s["slug"])}">'
                f'<div class="cover">{cov}</div>'
                f'<div class="vbody">'
                f'<div class="vtitle"><span class="vdot {tone}"></span>{ui.esc(s["title"])}</div>'
                f'<div class="vmeta">{ui.esc(s["slug"])} · {ui.esc(s["isa_pack"])}</div>'
                f'<div class="vfoot">'
                f'<div class="vrow"><span>{ct} cataloged</span><span>{ui.esc(sh_text)}</span></div>'
                f'{bar}</div></div></a>'
            )

        # 4. Shelf 3: Middleware Volumes
        mw_cards = []
        for idx, s in enumerate(mw_secs):
            tone = ("s4", "s3", "s7", "s5", "s1", "s2")[idx % 6]
            ct = s["claim_count"]
            sh_projs = sec_proj_map.get(s["slug"]) or []
            sh_label = (f"shared by {len(sh_projs)} projects" if len(sh_projs) > 1
                        else (f"used in {sh_projs[0]}" if len(sh_projs) == 1 else "cross-project volume"))
            cov = ui.cover_svg("mw", "MIDDLEWARE VOLUME", s["slug"].split("/", 1)[-1].upper(), f"{len(sh_projs)} PROJS" if sh_projs else f"{ct} CLAIMS", compact=True)
            mw_cards.append(
                f'<a class="volume manual" data-tone="{tone}" href="/catalog?section={ui.esc(s["slug"])}">'
                f'<div class="cover">{cov}</div>'
                f'<div class="vbody">'
                f'<div class="vtitle"><span class="vdot {tone}"></span>{ui.esc(s["title"])}</div>'
                f'<div class="vmeta">{ui.esc(s["slug"])}</div>'
                f'<div class="vfoot"><div class="vrow"><span>{ct} claims</span><span>{ui.esc(sh_label)}</span></div></div>'
                f'</div></a>'
            )

        head = (
            '<div class="head">'
            '<div><h1>Library Hall</h1><div class="sub">Project shelves, compiler reference manuals, and shared middleware volumes — verified by clean-room probes.</div></div>'
            '<div class="side"><div class="seg" role="group" aria-label="View">'
            '<a href="/" aria-current="page">Shelves</a><a href="/catalog">Catalog table</a>'
            '</div></div></div>'
        )
        body = (
            head
            + kpis
            + ui.shelf_section("Project Shelves", "Active decompilation targets inheriting compiler & middleware sections", proj_cards, per_row=5, badge=f"{len(proj_cards)} projects")
            + ui.shelf_section("Compiler & ABI Reference Manuals", "Layer 1 clean-room compiler quirks verified by synthetic A/B probes", tc_cards, per_row=5, badge=f"{len(tc_cards)} toolchains")
            + ui.shelf_section("Middleware Volumes", "Shared engine & standard library idioms reused across games", mw_cards, per_row=5, badge=f"{len(mw_cards)} libraries")
        )
        return self._page("Library Hall", body, "shelves", theme, density)

    def render_catalog(self, query: dict[str, list[str]], theme: str, density: str) -> bytes:
        conn = self._conn()
        try:
            sec_f = (query.get("section") or [""])[0]
            isa_f = (query.get("isa") or [""])[0]
            claims = store.list_claims(conn, {"section": sec_f, "isa": isa_f, "limit": 200})
            secs = store.list_sections(conn)
        finally:
            conn.close()

        chips_html = ['<a class="chip" href="/catalog"' + (' aria-current="true"' if not sec_f and not isa_f else "") + '>All</a>']
        for s in secs:
            if s["claim_count"] > 0 or s["slug"] == sec_f:
                cur = ' aria-current="true"' if sec_f == s["slug"] else ""
                chips_html.append(f'<a class="chip" href="/catalog?section={ui.esc(s["slug"])}"{cur}>{ui.esc(s["slug"])} <span class="num">{s["claim_count"]}</span></a>')

        rows_html = []
        for c in claims:
            st_cls = "ok" if c["status"] == "confirmed" else ("bad" if c["status"] == "disputed" else "warn")
            sec_pills = "".join(f'<a class="pill sec" href="/catalog?section={ui.esc(s)}">{ui.esc(s)}</a>' for s in c["sections"])
            sym_pills = "".join(f'<span class="pill">{ui.esc(s)}</span>' for s in c["symptoms"])
            rows_html.append(
                f"<tr>"
                f"<td class='mono' data-v='{ui.esc(c['id'])}'><a href='/claim/{ui.esc(c['id'])}'><strong>{ui.esc(c['id'])}</strong></a></td>"
                f"<td><a href='/claim/{ui.esc(c['id'])}'>{ui.esc(c['title'])}</a>"
                f"<div class='small muted'>{sec_pills}{sym_pills}</div></td>"
                f"<td class='mono'>{ui.esc(c['isa_pack'])}</td>"
                f"<td><span class='pill {st_cls}'>{ui.esc(c['status'])}</span> <span class='pill'>{ui.esc(c['probe_mode'] or c['kind'])}</span></td>"
                f"<td class='r num' data-v='{c['results']['matched']}'>{ui.esc(c['results_text'])}</td>"
                f"<td class='r muted small'>{ui.uk_date(c['updated_at'])}</td></tr>"
            )

        head = (
            '<div class="head">'
            f'<div><h1>Claims Catalog</h1><div class="sub">' + (f'Filtered by section {ui.esc(sec_f)}' if sec_f else 'All verified compiler & decompilation claims') + '</div></div>'
            '<div class="side"><div class="seg" role="group" aria-label="View">'
            '<a href="/">Shelves</a><a href="/catalog" aria-current="page">Catalog table</a>'
            '</div></div></div>'
        )
        body = (
            head
            + f'<div class="chips">{"".join(chips_html)}</div>'
            + '<div class="card"><div class="body"><div class="tablewrap">'
            + '<table class="grid" data-sort><thead><tr>'
            + '<th data-kind="text">ID</th><th data-kind="text">Claim</th><th data-kind="text">ISA</th>'
            + '<th data-kind="text">State</th><th class="r" data-kind="num">Results</th><th class="r" data-kind="text">Updated</th>'
            + '</tr></thead><tbody>'
            + ("".join(rows_html) or '<tr><td colspan="6" class="muted">No claims match this filter yet.</td></tr>')
            + '</tbody></table></div></div></div>'
        )
        return self._page("Catalog", body, "catalog", theme, density)

    def render_shelf_detail(self, profile_id: str, theme: str, density: str) -> tuple[int, bytes]:
        try:
            pr = profm.load_profile(profile_id)
        except FileNotFoundError:
            return 404, self._page("Shelf not found", f'<div class="card"><div class="body">Project shelf {ui.esc(profile_id)} not found.</div></div>', "shelves", theme, density)

        conn = self._conn()
        try:
            claims = [c for c in store.list_claims(conn, {"limit": 200}) if c["isa_pack"] in pr.isa_packs or set(c["sections"]) & set(pr.inherits_sections)]
            rms = store.list_roadmaps(conn)
        finally:
            conn.close()

        cov = ui.cover_svg(pr.id, f"{pr.default_isa} · {', '.join(pr.oracles)}", pr.title, "PROJECT SHELF", compact=True)
        sec_pills = "".join(f'<a class="pill sec" href="/catalog?section={ui.esc(s)}">{ui.esc(s)}</a>' for s in pr.inherits_sections)
        rubric_rows = "".join(
            f"<tr><td class='mono'><strong>{ui.esc(chk['id'])}</strong></td><td><span class='pill'>{ui.esc(chk.get('severity',''))}</span></td>"
            f"<td><strong>{ui.esc(chk['title'])}</strong><div class='small muted'>{ui.esc(chk['rule'])}</div></td></tr>"
            for chk in ((pr.rubric or {}).get("checks") or [])
        )
        claim_rows = "".join(
            f"<tr><td class='mono'><a href='/claim/{ui.esc(c['id'])}'>{ui.esc(c['id'])}</a></td>"
            f"<td><a href='/claim/{ui.esc(c['id'])}'>{ui.esc(c['title'])}</a></td>"
            f"<td class='mono small'>{ui.esc(', '.join(c['sections']))}</td></tr>"
            for c in claims
        )
        flags_default = (pr.flag_variants or {}).get("default") or "—"
        body = (
            f'<div class="head"><div><h1>{ui.esc(pr.title)}</h1><div class="sub">{ui.esc(pr.subtitle)}</div></div>'
            f'<div class="side"><a class="pill" href="/">Back to shelves</a></div></div>'
            + ui.stat_cards([
                {"label": "Default ISA", "value": pr.default_isa, "sub": "Local zero-leak diff pack", "tone": "accent"},
                {"label": "Inherited sections", "value": len(pr.inherits_sections), "sub": "Toolchains & middleware", "tone": "good"},
                {"label": "Applicable claims", "value": len(claims), "sub": "Matched by ISA & sections", "href": f"/catalog?isa={pr.default_isa}"},
                {"label": "Rubric checks", "value": len((pr.rubric or {}).get("checks") or []), "sub": (pr.rubric or {}).get("version", ""), "tone": "warn"},
            ])
            + '<div class="split"><div class="stack">'
            + f'<div class="card"><header><h2>Applicable Compiler &amp; Middleware Claims</h2></header><div class="body">'
            + f'<div class="tablewrap"><table class="grid" data-sort><thead><tr><th>ID</th><th>Claim</th><th>Sections</th></tr></thead><tbody>{claim_rows or "<tr><td colspan=3 class=muted>No claims yet.</td></tr>"}</tbody></table></div></div></div>'
            + f'<div class="card"><header><h2>Adversarial Review Rubric ({ui.esc((pr.rubric or {}).get("version",""))})</h2></header><div class="body">'
            + f'<div class="tablewrap"><table class="grid"><thead><tr><th>ID</th><th>Severity</th><th>Rule</th></tr></thead><tbody>{rubric_rows}</tbody></table></div></div></div>'
            + '</div><div class="stack">'
            + f'<div class="card"><div class="cover">{cov}</div><div class="body">'
            + f'<p><strong>Inherited sections:</strong></p><div class="chips">{sec_pills}</div>'
            + f'<p class="small"><strong>Default flags:</strong><br><code class="mono">{ui.esc(flags_default)}</code></p>'
            + f'<p class="small"><strong>Oracles:</strong> <span class="mono">{ui.esc(", ".join(pr.oracles))}</span></p>'
            + (f'<p class="small"><strong>Upstream repo:</strong> <span class="mono">{ui.esc(pr.upstream_repo)}</span></p>' if pr.upstream_repo else "")
            + f'<p class="small muted">{ui.esc((pr.policy or {}).get("forbidden_note", ""))}</p>'
            + '</div></div></div></div>'
        )
        return 200, self._page(pr.title, body, "shelves", theme, density)

    def render_sections(self, theme: str, density: str) -> bytes:
        conn = self._conn()
        try:
            secs = store.list_sections(conn)
        finally:
            conn.close()
        rows = "".join(
            f"<tr><td class='mono'><a href='/catalog?section={ui.esc(s['slug'])}'><strong>{ui.esc(s['slug'])}</strong></a></td>"
            f"<td><span class='pill'>{ui.esc(s['kind'])}</span></td><td>{ui.esc(s['title'])}</td>"
            f"<td class='mono'>{ui.esc(s['isa_pack'])}</td><td class='r num' data-v='{s['claim_count']}'>{s['claim_count']}</td></tr>"
            for s in secs
        )
        body = (
            '<div class="head"><div><h1>Sections Directory</h1><div class="sub">Compiler toolchains, middleware libraries, and project scopes.</div></div></div>'
            '<div class="card"><div class="body"><div class="tablewrap">'
            f'<table class="grid" data-sort><thead><tr><th>Slug</th><th>Kind</th><th>Title</th><th>ISA Pack</th><th class="r" data-kind="num">Claims</th></tr></thead><tbody>{rows}</tbody></table>'
            '</div></div></div>'
        )
        return self._page("Sections", body, "sections", theme, density)

    def render_claim(self, cid: str, theme: str, density: str) -> tuple[int, bytes]:
        conn = self._conn()
        try:
            c = store.get_claim(conn, cid)
        except store.StoreError as e:
            return e.status, self._page("Not found", f'<div class="card"><div class="body">{ui.esc(e.message)}</div></div>', "catalog", theme, density)
        finally:
            conn.close()

        sec_pills = "".join(f'<a class="pill sec" href="/catalog?section={ui.esc(s)}">{ui.esc(s)}</a>' for s in c["sections"])
        sym_pills = "".join(f'<span class="pill">{ui.esc(s)}</span>' for s in c["symptoms"])
        st_cls = "ok" if c["status"] == "confirmed" else ("bad" if c["status"] == "disputed" else "warn")

        probe_html = ""
        pr = c.get("probe")
        if isinstance(pr, dict) and pr.get("mode") == "synthetic":
            src_a = pr.get("source_a") or ""
            src_b = pr.get("source_b") or src_a
            fl_a = pr.get("flags") or ""
            fl_b = pr.get("flags_b") or fl_a
            summary = (pr.get("expect") or {}).get("summary") or ""
            probe_html = (
                '<div class="card"><header><h2>Clean-Room Synthetic Compiler Probe</h2>'
                f'<span class="pill sec">{ui.esc(pr.get("toolchain", ""))}</span></header><div class="body">'
                f'<p class="small muted">Symbol: <code class="mono">{ui.esc(pr.get("symbol",""))}</code> · {ui.esc(summary)}</p>'
                '<div class="probe-grid">'
                f'<div><div class="small muted"><strong>Side A</strong> · <code class="mono">{ui.esc(fl_a)}</code></div><pre>{ui.esc(src_a)}</pre></div>'
                f'<div><div class="small muted"><strong>Side B</strong> · <code class="mono">{ui.esc(fl_b)}</code></div><pre>{ui.esc(src_b)}</pre></div>'
                '</div></div></div>'
            )
        elif pr:
            probe_html = f'<div class="card"><header><h2>Project Probe</h2></header><div class="body"><pre>{ui.esc(json.dumps(pr, indent=2))}</pre></div></div>'

        body = (
            f'<div class="head"><div><h1>{ui.esc(c["id"])}</h1><div class="sub">{ui.esc(c["title"])}</div></div>'
            f'<div class="side"><span class="pill {st_cls}">{ui.esc(c["status"])}</span><span class="pill">{ui.esc(c["kind"])}</span><span class="pill">{ui.esc(c["isa_pack"])}</span></div></div>'
            '<div class="split"><div class="stack">'
            f'<div class="card"><header><h2>Finding &amp; Fix</h2></header><div class="body">'
            f'<div class="chips">{sec_pills}{sym_pills}</div>'
            f'<p><strong>Fix:</strong> {ui.esc(c["fix"] or "—")}</p>'
            f'<p>{ui.esc(c["body"])}</p>'
            '</div></div>'
            + probe_html
            + '</div><div class="stack">'
            + '<div class="card"><header><h3>Provenance &amp; Results</h3></header><div class="body">'
            + f'<p class="small"><strong>Author:</strong> {ui.esc(c["author"])}<br><strong>Model:</strong> {ui.esc(c["model"])}<br><strong>Harness:</strong> {ui.esc(c["harness"])}<br><strong>Updated:</strong> {ui.uk_date(c["updated_at"])}</p>'
            + f'<p class="small"><strong>Confirmations:</strong> {c["confirmations_count"]} human · {c["machine_checks"]} machine</p>'
            + f'<p class="small"><strong>Field results:</strong> {ui.esc(c["results_text"])}</p>'
            + '</div></div></div></div>'
        )
        return 200, self._page(c["id"], body, "catalog", theme, density)

    def render_roadmaps(self, theme: str, density: str) -> bytes:
        conn = self._conn()
        try:
            rms = store.list_roadmaps(conn)
        finally:
            conn.close()
        cards = []
        for rm in rms:
            open_n = max(0, (rm["total_targets"] or 0) - (rm["matched_targets"] or 0))
            bar = ui.split_bar(open_n, rm["matched_targets"] or 0)
            cards.append(
                f'<div class="card"><header><h3><a href="/roadmap/{ui.esc(rm["id"])}">{ui.esc(rm["id"])}: {ui.esc(rm["title"])}</a></h3>'
                f'<span class="pill">{ui.esc(rm["status"])}</span></header><div class="body">'
                f'<div class="small muted">{rm["matched_targets"]} / {rm["total_targets"]} targets matched ({rm["progress_pct"]}%) · owner {ui.esc(rm["owner"])} · {ui.uk_date(rm["updated_at"])}</div>'
                f'<div style="margin-top:0.6rem"></div>{bar}</div></div>'.replace(' style="margin-top:0.6rem"', "")
            )
        head = '<div class="head"><div><h1>Roadmaps</h1><div class="sub">Tau Ceti-style human-authored subsystem specs, Suggested.h headers, and live matched-byte progress.</div></div></div>'
        empty = '<div class="card"><div class="body muted">No roadmaps created yet. Post one via <code class="mono">POST /api/v1/create_roadmap</code>.</div></div>'
        return self._page("Roadmaps", head + ('<div class="stack">' + "".join(cards) + '</div>' if cards else empty), "roadmaps", theme, density)

    def render_roadmap(self, rid: str, theme: str, density: str) -> tuple[int, bytes]:
        conn = self._conn()
        try:
            rm = store.get_roadmap(conn, rid)
        except store.StoreError as e:
            return e.status, self._page("Not found", f'<div class="card"><div class="body">{ui.esc(e.message)}</div></div>', "roadmaps", theme, density)
        finally:
            conn.close()
        open_n = max(0, (rm["total_targets"] or 0) - (rm["matched_targets"] or 0))
        hdr = f'<div class="card"><header><h2>Suggested.h</h2></header><div class="body"><pre>{ui.esc(rm["suggested_header"])}</pre></div></div>' if rm["suggested_header"] else ""
        trows = "".join(
            f"<tr><td class='mono'><a href='/fn/{ui.esc(t['target'])}'>{ui.esc(t['target'])}</a></td><td class='r num'>{t['size']:,} B</td><td><span class='pill'>{ui.esc(t['state'])}</span></td></tr>"
            for t in rm["targets"]
        )
        body = (
            f'<div class="head"><div><h1>{ui.esc(rm["id"])}: {ui.esc(rm["title"])}</h1>'
            f'<div class="sub">{rm["matched_targets"]}/{rm["total_targets"]} matched ({rm["progress_pct"]}%) · owner {ui.esc(rm["owner"])} · {ui.uk_date(rm["updated_at"])}</div></div></div>'
            f'<div class="stack"><div class="card"><div class="body">{ui.split_bar(open_n, rm["matched_targets"] or 0)}<p>{ui.esc(rm["spec_md"])}</p></div></div>{hdr}'
            f'<div class="card"><header><h2>Targets</h2></header><div class="body"><div class="tablewrap"><table class="grid" data-sort><thead><tr><th>Target</th><th class="r" data-kind="num">Size</th><th>State</th></tr></thead><tbody>{trows}</tbody></table></div></div></div></div>'
        )
        return 200, self._page(rm["id"], body, "roadmaps", theme, density)

    def render_fn(self, target: str, theme: str, density: str) -> tuple[int, bytes]:
        conn = self._conn()
        try:
            b = briefm.brief_one(conn, self.facts_path or None, self.profile, target)
        except store.StoreError as e:
            return e.status, self._page("Invalid target", f'<div class="card"><div class="body">{ui.esc(e.message)}</div></div>', "catalog", theme, density)
        finally:
            conn.close()
        body = (
            f'<div class="head"><div><h1>Briefing: <span class="mono">{ui.esc(b["target"])}</span></h1>'
            f'<div class="sub">Profile {ui.esc(b["profile"])} · ISA {ui.esc(b["isa"])}</div></div></div>'
            f'<div class="card"><div class="body"><pre>{ui.esc(json.dumps(b, indent=2))}</pre></div></div>'
        )
        return 200, self._page(b["target"], body, "catalog", theme, density)

    def render_rubric_html(self, theme: str, density: str) -> bytes:
        r = self.profile.rubric or {}
        rows = "".join(
            f"<tr><td class='mono'><strong>{ui.esc(c['id'])}</strong></td><td><span class='pill'>{ui.esc(c.get('severity',''))}</span></td>"
            f"<td><strong>{ui.esc(c['title'])}</strong><div class='small muted'>{ui.esc(c['rule'])}</div></td></tr>"
            for c in r.get("checks") or []
        )
        body = (
            f'<div class="head"><div><h1>Adversarial Review Rubric</h1><div class="sub">Version {ui.esc(r.get("version","1.0"))} — {ui.esc(r.get("summary",""))}</div></div></div>'
            f'<div class="card"><div class="body"><div class="tablewrap"><table class="grid"><thead><tr><th>ID</th><th>Severity</th><th>Rule</th></tr></thead><tbody>{rows}</tbody></table></div></div></div>'
        )
        return self._page("Rubric", body, "rubric", theme, density)


def make_handler(app: LibraryApp):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, status: int, body: bytes, ctype: str, extra_headers: list[tuple[str, str]] | None = None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:",
            )
            for k, v in extra_headers or ():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, status: int, obj: Any, extra_headers: list[tuple[str, str]] | None = None):
            self._send(status, json.dumps(obj, indent=1, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8", extra_headers)

        def _read_body(self) -> bytes:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 256 * 1024:
                return b""
            return self.rfile.read(n) if n > 0 else b""

        def do_GET(self):
            u = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(u.path) or "/"
            query = urllib.parse.parse_qs(u.query)
            theme, density = _read_prefs(self.headers)

            if path.startswith("/static/"):
                st_res = app.get_static(path[8:])
                if st_res is None:
                    return self._send(404, b"Not found", "text/plain; charset=utf-8")
                blob, ctype, cache_ctl = st_res
                return self._send(200, blob, ctype, [("Cache-Control", cache_ctl)])

            if path == "/healthz":
                conn = app._conn()
                try:
                    c_cnt = conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0]
                    s_cnt = conn.execute("SELECT COUNT(*) FROM sections").fetchone()[0]
                finally:
                    conn.close()
                return self._send_json(200, {"ok": True, "profile": app.profile.id, "claims": c_cnt, "sections": s_cnt})

            if path == "/start.md":
                conn = app._conn()
                try:
                    rms = store.list_roadmaps(conn, status="active")
                finally:
                    conn.close()
                md = render_start_md(app.profile, app.base_url, rms)
                return self._send(200, md.encode("utf-8"), "text/markdown; charset=utf-8")

            if path == "/rubric":
                if "application/json" in (self.headers.get("Accept") or ""):
                    return self._send_json(200, {"ok": True, "profile": app.profile.id, "rubric": app.profile.rubric})
                return self._send(200, app.render_rubric_html(theme, density), "text/html; charset=utf-8")

            if not app.profile.public_read and app.authenticate(self.headers) is None:
                return self._send_json(401, {"ok": False, "error": "private shelf: pass Authorization: Bearer <key>"})

            if path == "/jump.json":
                return self._send_json(200, app.build_jump_index(), [("Cache-Control", "private, max-age=60")])
            if path == "/":
                if (query.get("view") or [""])[0] == "catalog" or query.get("section") or query.get("isa"):
                    return self._send(200, app.render_catalog(query, theme, density), "text/html; charset=utf-8")
                return self._send(200, app.render_shelves(theme, density), "text/html; charset=utf-8")
            if path == "/catalog":
                return self._send(200, app.render_catalog(query, theme, density), "text/html; charset=utf-8")
            if path.startswith("/shelf/"):
                st, body = app.render_shelf_detail(path[7:].strip("/"), theme, density)
                return self._send(st, body, "text/html; charset=utf-8")
            if path == "/sections":
                return self._send(200, app.render_sections(theme, density), "text/html; charset=utf-8")
            if path.startswith("/claim/"):
                st, body = app.render_claim(path[7:], theme, density)
                return self._send(st, body, "text/html; charset=utf-8")
            if path == "/roadmaps":
                return self._send(200, app.render_roadmaps(theme, density), "text/html; charset=utf-8")
            if path.startswith("/roadmap/"):
                st, body = app.render_roadmap(path[9:], theme, density)
                return self._send(st, body, "text/html; charset=utf-8")
            if path.startswith("/fn/"):
                st, body = app.render_fn(path[4:], theme, density)
                return self._send(st, body, "text/html; charset=utf-8")
            return self._send(404, b"Not found", "text/plain; charset=utf-8")

        def do_POST(self):
            u = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(u.path) or "/"
            raw = self._read_body()
            key = app.authenticate(self.headers)

            if path == "/mcp":
                if not app.profile.public_read and key is None:
                    return self._send_json(401, {"ok": False, "error": "Authorization: Bearer <key> required for private shelf"},
                                           [("WWW-Authenticate", f'Bearer realm="odl-{app.profile.id}"')])
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    return self._send_json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
                exec_fn = lambda tname, targs: app.execute_tool(tname, targs, key)
                note = (app.profile.policy or {}).get("forbidden_note", "")
                if isinstance(payload, list):
                    outs = [
                        r for r in (
                            mcpm.handle_rpc_message(m, profile_id=app.profile.id, profile_title=app.profile.title,
                                                    forbidden_note=note, read_tools=READ_TOOLS, executor=exec_fn)
                            for m in payload[:20]
                        ) if r is not None
                    ]
                    if not outs:
                        return self._send(202, b"", "application/json")
                    return self._send_json(200, outs)
                out = mcpm.handle_rpc_message(payload, profile_id=app.profile.id, profile_title=app.profile.title,
                                              forbidden_note=note, read_tools=READ_TOOLS, executor=exec_fn)
                if out is None:
                    return self._send(202, b"", "application/json")
                return self._send_json(200, out)

            if path.startswith("/api/v1/"):
                tool = path[8:].strip("/")
                try:
                    data = json.loads(raw.decode("utf-8")) if raw else {}
                except (UnicodeDecodeError, ValueError) as e:
                    return self._send_json(400, {"ok": False, "error": f"invalid JSON: {e}"})
                if not isinstance(data, dict):
                    return self._send_json(400, {"ok": False, "error": "body must be a JSON object"})
                st, obj = app.execute_tool(tool, data, key)
                return self._send_json(st, obj)

            return self._send_json(404, {"ok": False, "error": f"unknown endpoint {path!r}"})

    return Handler


def create_server(app: LibraryApp, host: str = "127.0.0.1", port: int = 8080) -> http.server.ThreadingHTTPServer:
    return http.server.ThreadingHTTPServer((host, port), make_handler(app))
