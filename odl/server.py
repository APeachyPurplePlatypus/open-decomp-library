"""Zero-dependency HTTP server, Agent API (/api/v1/*), MCP (/mcp), /start.md, /rubric, and clean HTML UI."""
from __future__ import annotations

import html
import http.server
import json
import pathlib
import threading
import urllib.parse
from typing import Any

from . import brief as briefm, facts as factsm, isa as isam, mcp as mcpm, profiles as profm, store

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

STYLE_CSS = """
:root{--bg:#0d1117;--card:#161b22;--line:#30363d;--fg:#e6edf3;--muted:#8b949e;--accent:#58a6ff;--ok:#3fb950;--warn:#d29922;--bad:#f85149;--code:#0b0f14}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
header{border-bottom:1px solid var(--line);background:var(--card);padding:12px 20px;display:flex;flex-wrap:wrap;gap:14px;align-items:center;justify-content:space-between}
.brand{font-weight:700;font-size:15px;letter-spacing:.01em}.sub{color:var(--muted);font-size:12px}
nav{display:flex;gap:8px;flex-wrap:wrap}
nav a{padding:4px 10px;border:1px solid var(--line);border-radius:6px;color:var(--fg);font-size:13px}
nav a:hover{border-color:var(--accent);text-decoration:none}
main{max-width:1080px;margin:20px auto;padding:0 18px 40px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:18px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin-bottom:14px}
.stat-n{font-size:26px;font-weight:700;line-height:1.1}.stat-l{color:var(--muted);font-size:12px;margin-top:4px}
.pill{display:inline-block;padding:2px 8px;border-radius:5px;font-size:11px;border:1px solid var(--line);color:var(--muted);margin-right:4px}
.pill.ok{color:var(--ok);border-color:var(--ok)}.pill.warn{color:var(--warn);border-color:var(--warn)}.pill.bad{color:var(--bad);border-color:var(--bad)}
.pill.sec{color:var(--accent);border-color:rgba(88,166,255,.4)}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-size:12px;font-weight:600}
pre{background:var(--code);border:1px solid var(--line);border-radius:8px;padding:12px;overflow:auto;font:12.5px/1.45 ui-monospace,SFMono-Regular,Consolas,monospace}
.meta{color:var(--muted);font-size:12px}
.bar{height:8px;background:#21262d;border-radius:4px;overflow:hidden;margin-top:6px}.bar>div{height:100%;background:var(--ok)}
"""


def _esc(s: Any) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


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
    rm_lines = []
    for rm in roadmaps[:10]:
        rm_lines.append(f"- **{rm['id']}** [{rm['status']}] {rm['title']} ({rm['matched_targets']}/{rm['total_targets']} targets, {rm['progress_pct']}%)")
    if not rm_lines:
        rm_lines.append("- No active roadmaps yet; create one via `POST /api/v1/create_roadmap`.")

    rubric_checks = []
    for chk in (profile.rubric or {}).get("checks") or []:
        rubric_checks.append(f"- **{chk['id']}** ({chk.get('severity', 'blocker')}): **{chk['title']}** — {chk['rule']}")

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
{chr(10).join(rubric_checks) if rubric_checks else '- Follow RULES.md clean-room standards.'}
"""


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
        conn = store.connect(self.db_path)
        try:
            store.init_db(conn, profile)
        finally:
            conn.close()

    def _conn(self):
        return store.connect(self.db_path)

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

        # READ tool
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

    # ------------------------------------------------------------------------ HTML rendering

    def _page(self, title: str, body_html: str) -> bytes:
        p = self.profile
        doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(title)} — {_esc(p.title)}</title><style>{STYLE_CSS}</style></head>
<body><header>
<div><div class="brand"><a href="/">{_esc(p.title)}</a></div><div class="sub">{_esc(p.subtitle)}</div></div>
<nav><a href="/">Claims</a><a href="/sections">Sections</a><a href="/roadmaps">Roadmaps</a><a href="/rubric">Rubric</a><a href="/start.md">start.md</a></nav>
</header><main>{body_html}</main></body></html>"""
        return doc.encode("utf-8")

    def render_home(self, query: dict[str, list[str]]) -> bytes:
        conn = self._conn()
        try:
            sec_f = (query.get("section") or [""])[0]
            claims = store.list_claims(conn, {"section": sec_f, "limit": 100})
            secs = store.list_sections(conn)
            rms = store.list_roadmaps(conn)
            synth = sum(1 for c in claims if c["probe_mode"] == "synthetic")
        finally:
            conn.close()
        rows_html = []
        for c in claims:
            st_cls = "ok" if c["status"] == "confirmed" else ("bad" if c["status"] == "disputed" else "warn")
            sec_pills = "".join(f'<a class="pill sec" href="/?section={_esc(s)}">{_esc(s)}</a>' for s in c["sections"])
            sym_pills = "".join(f'<span class="pill">{_esc(s)}</span>' for s in c["symptoms"])
            rows_html.append(
                f"<tr><td><a href='/claim/{_esc(c['id'])}'><strong>{_esc(c['id'])}</strong></a></td>"
                f"<td><a href='/claim/{_esc(c['id'])}'>{_esc(c['title'])}</a>"
                f"<div class='meta'>{sec_pills}{sym_pills} · {_esc(c['results_text'])}</div></td>"
                f"<td><span class='pill {st_cls}'>{_esc(c['status'])}</span><span class='pill'>{_esc(c['kind'])}</span></td></tr>"
            )
        body = (
            f"<div class='stats'>"
            f"<div class='card'><div class='stat-n'>{len(claims)}</div><div class='stat-l'>Claims shown</div></div>"
            f"<div class='card'><div class='stat-n'>{synth}</div><div class='stat-l'>Clean-room synthetic probes</div></div>"
            f"<div class='card'><div class='stat-n'>{len(secs)}</div><div class='stat-l'>Compiler & middleware sections</div></div>"
            f"<div class='card'><div class='stat-n'>{len(rms)}</div><div class='stat-l'>Roadmaps</div></div>"
            f"</div>"
            f"<div class='card'><h2>Catalog" + (f" · Section {_esc(sec_f)}" if sec_f else "") + "</h2>"
            f"<table><thead><tr><th>ID</th><th>Claim</th><th>State</th></tr></thead><tbody>"
            + ("".join(rows_html) or "<tr><td colspan='3' class='meta'>No claims yet.</td></tr>")
            + "</tbody></table></div>"
        )
        return self._page("Catalog", body)

    def render_sections(self) -> bytes:
        conn = self._conn()
        try:
            secs = store.list_sections(conn)
        finally:
            conn.close()
        rows = "".join(
            f"<tr><td><a href='/?section={_esc(s['slug'])}'><strong>{_esc(s['slug'])}</strong></a></td>"
            f"<td><span class='pill'>{_esc(s['kind'])}</span></td><td>{_esc(s['title'])}</td>"
            f"<td>{_esc(s['isa_pack'])}</td><td>{s['claim_count']}</td></tr>"
            for s in secs
        )
        body = f"<div class='card'><h2>Sections</h2><table><thead><tr><th>Slug</th><th>Kind</th><th>Title</th><th>ISA Pack</th><th>Claims</th></tr></thead><tbody>{rows}</tbody></table></div>"
        return self._page("Sections", body)

    def render_claim(self, cid: str) -> tuple[int, bytes]:
        conn = self._conn()
        try:
            c = store.get_claim(conn, cid)
        except store.StoreError as e:
            return e.status, self._page("Not found", f"<div class='card'>{_esc(e.message)}</div>")
        finally:
            conn.close()
        sec_pills = "".join(f'<a class="pill sec" href="/?section={_esc(s)}">{_esc(s)}</a>' for s in c["sections"])
        probe_html = ""
        if c.get("probe"):
            probe_html = f"<div class='card'><h3>Probe ({_esc(c['probe'].get('mode', 'project'))})</h3><pre>{_esc(json.dumps(c['probe'], indent=2))}</pre></div>"
        body = (
            f"<div class='card'><div class='meta'>{_esc(c['id'])} · {_esc(c['status'])} · {_esc(c['kind'])} · by {_esc(c['author'])} ({_esc(c['model'])} / {_esc(c['harness'])})</div>"
            f"<h2>{_esc(c['title'])}</h2><div>{sec_pills}</div>"
            f"<p><strong>Fix:</strong> {_esc(c['fix'] or '—')}</p>"
            f"<p>{_esc(c['body'])}</p>"
            f"<div class='meta'>Results: {_esc(c['results_text'])} · Confirmations: {c['confirmations_count']} · Machine checks: {c['machine_checks']}</div></div>"
            + probe_html
        )
        return 200, self._page(c["id"], body)

    def render_roadmaps(self) -> bytes:
        conn = self._conn()
        try:
            rms = store.list_roadmaps(conn)
        finally:
            conn.close()
        cards = []
        for rm in rms:
            cards.append(
                f"<div class='card'><h3><a href='/roadmap/{_esc(rm['id'])}'>{_esc(rm['id'])}: {_esc(rm['title'])}</a> "
                f"<span class='pill'>{_esc(rm['status'])}</span></h3>"
                f"<div class='meta'>{rm['matched_targets']} / {rm['total_targets']} targets matched ({rm['progress_pct']}%) · owner {_esc(rm['owner'])}</div>"
                f"<div class='bar'><div style='width:{rm['progress_pct']}%'></div></div></div>"
            )
        return self._page("Roadmaps", "".join(cards) or "<div class='card meta'>No roadmaps yet.</div>")

    def render_roadmap(self, rid: str) -> tuple[int, bytes]:
        conn = self._conn()
        try:
            rm = store.get_roadmap(conn, rid)
        except store.StoreError as e:
            return e.status, self._page("Not found", f"<div class='card'>{_esc(e.message)}</div>")
        finally:
            conn.close()
        hdr = f"<div class='card'><h3>Suggested Header</h3><pre>{_esc(rm['suggested_header'])}</pre></div>" if rm["suggested_header"] else ""
        trows = "".join(
            f"<tr><td><a href='/fn/{_esc(t['target'])}'>{_esc(t['target'])}</a></td><td>{t['size']} B</td><td><span class='pill'>{_esc(t['state'])}</span></td></tr>"
            for t in rm["targets"]
        )
        body = (
            f"<div class='card'><h2>{_esc(rm['id'])}: {_esc(rm['title'])}</h2>"
            f"<div class='meta'>{rm['matched_targets']}/{rm['total_targets']} targets ({rm['progress_pct']}%) · owner {_esc(rm['owner'])}</div>"
            f"<p>{_esc(rm['spec_md'])}</p></div>{hdr}"
            f"<div class='card'><h3>Targets</h3><table><thead><tr><th>Target</th><th>Size</th><th>State</th></tr></thead><tbody>{trows}</tbody></table></div>"
        )
        return 200, self._page(rm["id"], body)

    def render_fn(self, target: str) -> tuple[int, bytes]:
        conn = self._conn()
        try:
            b = briefm.brief_one(conn, self.facts_path or None, self.profile, target)
        except store.StoreError as e:
            return e.status, self._page("Invalid target", f"<div class='card'>{_esc(e.message)}</div>")
        finally:
            conn.close()
        body = f"<div class='card'><h2>Briefing: {_esc(b['target'])}</h2><pre>{_esc(json.dumps(b, indent=2))}</pre></div>"
        return 200, self._page(b["target"], body)

    def render_rubric_html(self) -> bytes:
        r = self.profile.rubric or {}
        rows = "".join(
            f"<tr><td><strong>{_esc(c['id'])}</strong></td><td><span class='pill'>{_esc(c.get('severity',''))}</span></td>"
            f"<td><strong>{_esc(c['title'])}</strong><div class='meta'>{_esc(c['rule'])}</div></td></tr>"
            for c in r.get("checks") or []
        )
        body = f"<div class='card'><h2>Adversarial Review Rubric ({_esc(r.get('version','1.0'))})</h2><p class='meta'>{_esc(r.get('summary',''))}</p><table><thead><tr><th>ID</th><th>Severity</th><th>Rule</th></tr></thead><tbody>{rows}</tbody></table></div>"
        return self._page("Rubric", body)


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
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'none'; style-src 'unsafe-inline'")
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
                return self._send(200, app.render_rubric_html(), "text/html; charset=utf-8")

            if not app.profile.public_read and app.authenticate(self.headers) is None:
                return self._send_json(401, {"ok": False, "error": "private shelf: pass Authorization: Bearer <key>"})

            if path == "/":
                return self._send(200, app.render_home(query), "text/html; charset=utf-8")
            if path == "/sections":
                return self._send(200, app.render_sections(), "text/html; charset=utf-8")
            if path.startswith("/claim/"):
                st, body = app.render_claim(path[7:])
                return self._send(st, body, "text/html; charset=utf-8")
            if path == "/roadmaps":
                return self._send(200, app.render_roadmaps(), "text/html; charset=utf-8")
            if path.startswith("/roadmap/"):
                st, body = app.render_roadmap(path[9:])
                return self._send(st, body, "text/html; charset=utf-8")
            if path.startswith("/fn/"):
                st, body = app.render_fn(path[4:])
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
