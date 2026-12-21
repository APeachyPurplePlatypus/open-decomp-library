"""End-to-end tests for GitHub OAuth, dev-login guard, CSRF, PRG /keys, web contribution forms,
verified machine-check badges, and the automated `odl.checker` daemon."""
import http.cookiejar
import http.server
import json
import pathlib
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request

from odl import checker, importers, profiles, server, store, toolchains, web_auth

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _BrowserClient:
    """Tiny stateful cookie-jar HTTP client for testing HTML forms, redirects, and CSRF."""

    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar),
            _NoRedirect(),
        )

    def get(self, path: str, *, follow: bool = False):
        return self._do("GET", path, None, follow=follow)

    def post_form(self, path: str, data: dict[str, str | list[str]], *, follow: bool = False):
        enc = urllib.parse.urlencode(data, doseq=True).encode("utf-8")
        return self._do("POST", path, enc, follow=follow)

    def _do(self, method: str, path: str, data: bytes | None, *, follow: bool):
        url = path if path.startswith("http") else self.base + path
        for _ in range(5):
            hdrs = {"Accept": "text/html"}
            if data is not None:
                hdrs["Content-Type"] = "application/x-www-form-urlencoded"
            req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
            try:
                with self.opener.open(req, timeout=10) as r:
                    return r.status, dict(r.headers.items()), r.read().decode("utf-8")
            except urllib.error.HTTPError as e:
                hdr_map = dict(e.headers.items())
                body = e.read().decode("utf-8", "replace")
                if follow and e.code in (301, 302, 303, 307, 308) and hdr_map.get("Location"):
                    loc = hdr_map["Location"]
                    url = loc if loc.startswith("http") else self.base + loc
                    method, data = "GET", None
                    continue
                return e.code, hdr_map, body
        raise AssertionError("too many redirects")

    def csrf_from(self, html: str) -> str:
        m = re.search(r'name="csrf"\s+value="([^"]+)"', html)
        assert m, "CSRF hidden input not found in HTML"
        return m.group(1)


def _start_stub_github(gid: int = 4242, login: str = "octocat"):
    """Local stub GitHub OAuth + API server for completely offline OAuth flow tests."""
    class StubGH(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            _ = self.rfile.read(n)
            if self.path == "/login/oauth/access_token":
                body = json.dumps({"access_token": "gho_stub_discard_me", "token_type": "bearer"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_GET(self):
            if self.path == "/user" and self.headers.get("Authorization") == "Bearer gho_stub_discard_me":
                body = json.dumps({"id": gid, "login": login, "created_at": "2020-01-01T00:00:00Z"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(401)
            self.end_headers()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StubGH)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


class AuthFormsAndCheckerTests(unittest.TestCase):
    def test_dev_login_refused_off_loopback(self):
        cfg_pub = web_auth.AuthConfig(host="0.0.0.0", base_url="https://odl.hashemlabs.com", dev_login_requested=True)
        self.assertFalse(cfg_pub.dev_login)
        self.assertTrue(cfg_pub.secure_cookies)
        self.assertEqual(cfg_pub.session_cookie_name, "__Host-odl_session")

        cfg_loc = web_auth.AuthConfig(host="127.0.0.1", base_url="http://127.0.0.1:8080", dev_login_requested=True)
        self.assertTrue(cfg_loc.dev_login)
        self.assertFalse(cfg_loc.secure_cookies)
        self.assertEqual(cfg_loc.session_cookie_name, "odl_session")

    def test_github_oauth_flow_prg_keys_and_csrf_guards(self):
        gh_srv, gh_url = _start_stub_github(gid=9001, login="chaosen3")
        with tempfile.TemporaryDirectory() as td:
            db = pathlib.Path(td) / "odl.sqlite3"
            prof = profiles.load_profile("commons")
            cfg = web_auth.AuthConfig(
                host="127.0.0.1",
                github_client_id="cid_test",
                github_client_secret="csec_test",
                github_url=gh_url,
                github_api_url=gh_url,
                admins=frozenset({"chaosen3"}),
                open_membership=True,
            )
            app = server.LibraryApp(db, prof, auth_cfg=cfg)
            srv = server.create_server(app, "127.0.0.1", 0)
            app.base_url = f"http://127.0.0.1:{srv.server_address[1]}"
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                br = _BrowserClient(app.base_url)
                # /dev-login disabled
                st, _, _ = br.post_form("/dev-login", {"login": "hacker"})
                self.assertEqual(st, 404)

                # /keys redirects to /login?next=/keys when signed out
                st, hdrs, _ = br.get("/keys")
                self.assertEqual(st, 303)
                self.assertEqual(hdrs.get("Location"), "/login?next=/keys")

                # Start OAuth -> 302 to stub GitHub with state cookie
                st, hdrs, _ = br.get("/auth/github")
                self.assertEqual(st, 302)
                loc = hdrs["Location"]
                self.assertTrue(loc.startswith(f"{gh_url}/login/oauth/authorize?"))
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(loc).query)
                state = q["state"][0]
                self.assertEqual(q["scope"][0], "read:user")

                # Bad state rejected
                st, _, bad_body = br.get("/auth/callback?code=abc&state=wrong_state")
                self.assertEqual(st, 400)
                self.assertIn("Invalid or expired OAuth state", bad_body)

                # Fresh OAuth state -> callback signs in as admin chaosen3
                st, hdrs, _ = br.get("/auth/github")
                state2 = urllib.parse.parse_qs(urllib.parse.urlsplit(hdrs["Location"]).query)["state"][0]
                st, hdrs, _ = br.get(f"/auth/callback?code=goodcode&state={state2}")
                self.assertEqual(st, 303)
                self.assertEqual(hdrs["Location"], "/")

                st, _, home = br.get("/")
                self.assertEqual(st, 200)
                self.assertIn("chaosen3", home)
                self.assertIn("+ New claim", home)
                csrf = br.csrf_from(home)

                # CSRF missing/wrong rejected on /keys/create
                st, _, _ = br.post_form("/keys/create", {"label": "bad", "csrf": "wrong"})
                self.assertEqual(st, 403)

                # PRG /keys/create -> 303 -> /keys reveals secret ONCE
                st, hdrs, _ = br.post_form("/keys/create", {"label": "my-agent", "is_checker": "1", "csrf": csrf})
                self.assertEqual(st, 303)
                self.assertEqual(hdrs["Location"], "/keys")

                st, hdrs, keys_page_1 = br.get("/keys")
                self.assertEqual(st, 200)
                self.assertEqual(hdrs.get("Cache-Control"), "no-store")
                m_key = re.search(r"odl_([0-9a-f]{8})_[A-Za-z0-9_-]+", keys_page_1)
                self.assertIsNotNone(m_key, "new API key should appear once on PRG /keys")
                key_id = m_key.group(1)
                self.assertIn("checker", keys_page_1)

                # Reloading /keys MUST NOT reveal the secret again
                st, _, keys_page_2 = br.get("/keys")
                self.assertEqual(st, 200)
                self.assertNotIn(m_key.group(0), keys_page_2)

                # Revoking key works via PRG
                st, hdrs, _ = br.post_form("/keys/revoke", {"key_id": key_id, "csrf": csrf})
                self.assertEqual(st, 303)
                st, _, keys_page_3 = br.get("/keys")
                self.assertIn("revoked", keys_page_3)

                # Logout clears session
                st, _, _ = br.post_form("/logout", {"csrf": csrf})
                self.assertEqual(st, 303)
                st, _, _ = br.get("/keys")
                self.assertEqual(st, 303)
            finally:
                srv.shutdown()
                srv.server_close()
                gh_srv.shutdown()
                gh_srv.server_close()

    def test_web_contribution_forms_and_live_checker_badges(self):
        with tempfile.TemporaryDirectory() as td:
            db = pathlib.Path(td) / "odl.sqlite3"
            prof = profiles.load_profile("commons")
            cfg = web_auth.AuthConfig(host="127.0.0.1", dev_login_requested=True, admins=frozenset({"alice"}))
            app = server.LibraryApp(db, prof, auth_cfg=cfg)
            conn = store.connect(str(db))
            try:
                m = store.ensure_member(conn, "seed", trusted=True, is_admin=True)
                actor = store.Actor(member_id=m["id"], login="seed", is_admin=True, model="seed", harness="test")
                importers.seed_synthetic_probes(conn, prof, REPO_ROOT / "probes" / "x64-msvc-2012", actor)
                chk_key, _ = store.create_api_key(conn, "bot", label="msvc-checker", is_checker=True)
            finally:
                conn.close()

            srv = server.create_server(app, "127.0.0.1", 0)
            app.base_url = f"http://127.0.0.1:{srv.server_address[1]}"
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                alice = _BrowserClient(app.base_url)
                bob = _BrowserClient(app.base_url)
                self.assertEqual(alice.post_form("/dev-login", {"login": "alice"})[0], 303)
                self.assertEqual(bob.post_form("/dev-login", {"login": "bob"})[0], 303)
                csrf_a = alice.csrf_from(alice.get("/")[2])
                csrf_b = bob.csrf_from(bob.get("/")[2])

                # 1. Alice posts a new claim via /new
                st, hdrs, _ = alice.post_form("/new", {
                    "csrf": csrf_a,
                    "title": "Clean-room web claim test",
                    "kind": "inferred",
                    "isa": "x64-msvc",
                    "fix": "Declare the loop counter before the condition.",
                    "body": "Separating loop state removes a redundant spill in the header.",
                    "section_cb": ["x64/msvc-17.00"],
                })
                self.assertEqual(st, 303)
                cid = hdrs["Location"].rsplit("/", 1)[-1]
                self.assertTrue(cid.startswith("L"))

                # 2. Alice cannot self-confirm (403); Bob confirms -> status confirmed!
                st, _, _ = alice.post_form(f"/claim/{cid}/confirm", {"csrf": csrf_a, "note": "self"})
                self.assertEqual(st, 403)
                st, _, _ = bob.post_form(f"/claim/{cid}/confirm", {"csrf": csrf_b, "note": "Verified on a second function."})
                self.assertEqual(st, 303)
                st, _, claim_html = bob.get(f"/claim/{cid}")
                self.assertIn("confirmed", claim_html)
                self.assertIn("Verified on a second function.", claim_html)

                # 3. Bob records applied result
                st, _, _ = bob.post_form(f"/claim/{cid}/applied", {
                    "csrf": csrf_b, "target": "0x140acba90", "verdict": "MATCH", "note": "Matched!"
                })
                self.assertEqual(st, 303)

                # 4. Alice creates a roadmap via /roadmaps/new and records tried/match on /fn/<target>
                st, hdrs, _ = alice.post_form("/roadmaps/new", {
                    "csrf": csrf_a,
                    "title": "Spore Graphics Core",
                    "section": "spore",
                    "status": "active",
                    "spec_md": "Clean-room RenderWare pipeline milestone.",
                    "suggested_header": "struct RwFrame { int flags; };",
                    "targets": "0x00401230 256\nunit:rwcore.obj::RwInit 128",
                })
                self.assertEqual(st, 303)
                self.assertEqual(hdrs["Location"], "/roadmap/RM001")

                # Tried refuses raw ASM / hex dumps
                st, _, bad_fn = alice.post_form("/fn/0x00401230/tried", {
                    "csrf": csrf_a,
                    "what_tried": "48 89 5c 24 08 mov [rsp+8], rbx",
                })
                self.assertEqual(st, 400)
                self.assertIn("notice bad", bad_fn)

                # Clean prose tried note & match succeed and update roadmap progress
                st, _, _ = alice.post_form("/fn/0x00401230/tried", {
                    "csrf": csrf_a,
                    "what_tried": "Tried reordering local temporaries around the virtual call.",
                    "still_differs": "One callee-saved push still swaps order.",
                })
                self.assertEqual(st, 303)
                st, _, _ = alice.post_form("/fn/0x00401230/match", {
                    "csrf": csrf_a,
                    "technique": "Matched using local const reference parameter.",
                    "verdict": "MATCH",
                    "claims": cid,
                })
                self.assertEqual(st, 303)
                st, _, rm_html = alice.get("/roadmap/RM001")
                self.assertIn("1/2 matched", rm_html)

                # 5. Live `odl.checker.run_once` against local vs2012 compiler (if installed)
                reg = toolchains.discover_toolchains()
                if "x64/msvc-17.00" in reg:
                    logs = []
                    res = checker.run_once(app.base_url, chk_key, reg, toolchain_filter="x64/msvc-17.00", out=logs.append)
                    self.assertGreaterEqual(res["pending"], 15)
                    self.assertEqual(res["checked"], res["pending"])
                    self.assertEqual(res["passed"], res["checked"])
                    self.assertEqual(res["failed"], 0)
                    # Second pass sees 0 pending!
                    res2 = checker.run_once(app.base_url, chk_key, reg, toolchain_filter="x64/msvc-17.00", out=logs.append)
                    self.assertEqual(res2["pending"], 0)

                    # Verified banner & catalog pill appear with zero inline styles!
                    st, _, c1_html = alice.get("/claim/L0001")
                    self.assertIn("verified-banner", c1_html)
                    self.assertIn("Verified by compiler", c1_html)
                    self.assertNotIn("style=", c1_html)

                    st, _, cat_html = alice.get("/catalog")
                    self.assertIn("Verified ·", cat_html)
                    self.assertNotIn("style=", cat_html)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
