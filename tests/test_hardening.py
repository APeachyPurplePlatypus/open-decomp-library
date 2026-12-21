"""Tests for production hardening features learned from f4decomp/board's real operational bug fixes:
- Admin retire_claim + amend_claim + resolve_challenge + duplicate/placeholder post guards (88c48d5)
- Transparent named 429 rate limits + remaining quota in whoami (88f5862)
- Forgiving facts_function containing-address + template-first did_you_mean (ef7dac4)
- OAuth ?next= redirect preservation + safe_next open-redirect guard + admin /audit + My claims
- HTTP hardening: 405 on GET /api/v1/*, cache-busting ?v= on CSS/JS, Cache-Control: no-store, daemon_threads
"""
import json
import pathlib
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request

from odl import facts, profiles, server, store, web_auth
from tests.test_auth_and_checker import _BrowserClient, _start_stub_github


def _api(url: str, *, method: str = "POST", body: dict | None = None, headers: dict[str, str] | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = dict(headers or {})
    if data is not None:
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, dict(r.headers.items()), r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers.items()), e.read().decode("utf-8")


class ProductionHardeningTests(unittest.TestCase):
    def test_safe_next_blocks_open_redirects(self):
        self.assertEqual(server.safe_next("/keys"), "/keys")
        self.assertEqual(server.safe_next("/claim/L0001"), "/claim/L0001")
        self.assertEqual(server.safe_next("//evil.com/phish"), "/")
        self.assertEqual(server.safe_next("https://evil.com"), "/")
        self.assertEqual(server.safe_next("/foo\\bar"), "/")
        self.assertEqual(server.safe_next("/foo\r\nSet-Cookie: x=1"), "/")

    def test_retire_amend_placeholder_and_duplicate_guards(self):
        with tempfile.TemporaryDirectory() as td:
            db = pathlib.Path(td) / "odl.sqlite3"
            prof = profiles.load_profile("commons")
            conn = store.connect(str(db))
            try:
                store.init_db(conn, prof)
                adm = store.ensure_member(conn, "chaosen3", trusted=True, is_admin=True)
                usr = store.ensure_member(conn, "alice", trusted=True, is_admin=False)
                a_adm = store.Actor(member_id=adm["id"], login="chaosen3", is_admin=True, model="m", harness="h")
                a_usr = store.Actor(member_id=usr["id"], login="alice", is_admin=False, model="m", harness="h")

                # 1. Placeholder test titles refused for non-admins
                with self.assertRaises(store.StoreError) as ctx:
                    store.post_claim(conn, prof, a_usr, {
                        "title": "TEST_FUN_12345 dummy test",
                        "body": "Placeholder body.",
                    })
                self.assertEqual(ctx.exception.status, 400)

                # 2. Duplicate exact title >= 2 active today refused with 409
                c1 = store.post_claim(conn, prof, a_usr, {"title": "Real compiler quirk", "body": "Body 1"})
                store.post_claim(conn, prof, a_usr, {"title": "Real compiler quirk", "body": "Body 2"})
                with self.assertRaises(store.StoreError) as ctx2:
                    store.post_claim(conn, prof, a_usr, {"title": "Real compiler quirk", "body": "Body 3"})
                self.assertEqual(ctx2.exception.status, 409)

                # 3. Author amends claim -> bumps revision
                c1_am = store.amend_claim(conn, a_usr, {
                    "id": c1["id"], "fix": "Use const reference.", "reason": "Clarify fix"
                })
                self.assertEqual(c1_am["revision"], 2)
                self.assertEqual(c1_am["fix"], "Use const reference.")

                # 4. Non-admin cannot retire; admin retires and upholds open challenges without deleting rows
                store.challenge_claim(conn, a_adm, {"id": c1["id"], "reason": "Superseded by better probe"})
                with self.assertRaises(store.StoreError) as ctx3:
                    store.retire_claim(conn, a_usr, {"id": c1["id"], "reason": "trying"})
                self.assertEqual(ctx3.exception.status, 403)

                retired = store.retire_claim(conn, a_adm, {"id": c1["id"], "reason": "Duplicate entry"})
                self.assertEqual(retired["status"], "retired")
                self.assertEqual(retired["challenges"][0]["status"], "upheld")
            finally:
                conn.close()

    def test_forgiving_facts_containing_function_and_template_hints(self):
        with tempfile.TemporaryDirectory() as td:
            fp = pathlib.Path(td) / "facts.sqlite3"
            facts.build_facts_db(
                fp,
                meta={"source": "test-pdb"},
                functions=[
                    {"target_ref": "0x00401000", "size": 0x40, "name": "cCreature::Update", "unit": "Creature.obj"},
                ],
                types=[
                    {"name": "BSTArray<int>", "size": 24},
                    {"name": "BSTArrayBase", "size": 8},
                    {"name": "hkVector4", "size": 16},
                ],
            )
            # Address inside function body gives helpful `inside` offset
            with self.assertRaises(store.StoreError) as ctx:
                facts.lookup_function(fp, "0x00401018")
            self.assertEqual(ctx.exception.status, 404)
            self.assertEqual(ctx.exception.extra["inside"]["name"], "cCreature::Update")
            self.assertEqual(ctx.exception.extra["inside"]["offset"], "+0x18")

            # Forgiving prefix & case lookup
            t = facts.lookup_type(fp, "class RE::HKVECTOR4")
            self.assertEqual(t["type"]["name"], "hkVector4")
            self.assertEqual(t["type"]["resolved_from"], "class RE::HKVECTOR4")

            # Template instantiations prioritized in did_you_mean
            with self.assertRaises(store.StoreError) as ctx2:
                facts.lookup_type(fp, "BSTArray")
            self.assertEqual(ctx2.exception.extra["did_you_mean"][0], "BSTArray<int>")

    def test_rate_limits_429_whoami_oauth_next_audit_and_http_hardening(self):
        gh_srv, gh_url = _start_stub_github(gid=777, login="chaosen3")
        with tempfile.TemporaryDirectory() as td:
            db = pathlib.Path(td) / "odl.sqlite3"
            prof = profiles.load_profile("commons")
            cfg = web_auth.AuthConfig(
                host="127.0.0.1",
                github_client_id="cid",
                github_client_secret="csec",
                github_url=gh_url,
                github_api_url=gh_url,
                admins=frozenset({"chaosen3"}),
                rate_per_min=3,
                writes_per_min=2,
            )
            app = server.LibraryApp(db, prof, auth_cfg=cfg)
            conn = store.connect(str(db))
            try:
                raw_key, _ = store.create_api_key(conn, "chaosen3", label="swarm-1")
            finally:
                conn.close()

            srv = server.create_server(app, "127.0.0.1", 0)
            app.base_url = f"http://127.0.0.1:{srv.server_address[1]}"
            self.assertTrue(srv.daemon_threads)
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                base = app.base_url
                # 1. GET /api/v1/whoami returns clean 405 Allow: POST
                st, hdrs, _ = _api(f"{base}/api/v1/whoami", method="GET")
                self.assertEqual(st, 405)
                self.assertEqual(hdrs.get("Allow"), "POST")

                # 2. Named rate limits + remaining quota in whoami
                hdr = {"Authorization": f"Bearer {raw_key}"}
                st1, _, b1 = _api(f"{base}/api/v1/whoami", headers=hdr, body={})
                self.assertEqual(st1, 200)
                w = json.loads(b1)
                self.assertEqual(w["limits"]["requests_per_min"], 3)
                self.assertEqual(w["limits"]["remaining"]["requests_this_minute"], 2)
                self.assertEqual(_api(f"{base}/api/v1/whoami", headers=hdr, body={})[0], 200)
                self.assertEqual(_api(f"{base}/api/v1/whoami", headers=hdr, body={})[0], 200)
                st4, hdrs4, b4 = _api(f"{base}/api/v1/whoami", headers=hdr, body={})
                self.assertEqual(st4, 429)
                self.assertIn("Retry-After", hdrs4)
                err4 = json.loads(b4)
                self.assertEqual(err4["limit"], "requests")
                self.assertGreaterEqual(err4["retry_after"], 1)

                # 3. OAuth ?next=/keys flow + cache-busting ?v= + /audit admin page + My claims
                br = _BrowserClient(base)
                st, hdrs, _ = br.get("/keys")
                self.assertEqual(st, 303)
                self.assertEqual(hdrs["Location"], "/login?next=/keys")

                st, hdrs, _ = br.get("/auth/github?next=/keys")
                self.assertEqual(st, 302)
                state = urllib.parse.parse_qs(urllib.parse.urlsplit(hdrs["Location"]).query)["state"][0]
                st, hdrs, _ = br.get(f"/auth/callback?code=ok&state={state}")
                self.assertEqual(st, 303)
                self.assertEqual(hdrs["Location"], "/keys")

                # Cache-busting ?v= and strict headers
                st, hdrs, home = br.get("/")
                self.assertEqual(st, 200)
                self.assertRegex(home, r'/static/style\.css\?v=[0-9a-f]{12}')
                self.assertEqual(hdrs.get("Cache-Control"), "no-store")
                self.assertEqual(hdrs.get("Cross-Origin-Opener-Policy"), "same-origin")
                self.assertIn("My claims", home)
                self.assertIn("/audit", home)

                # Admin /audit renders login.github audit record
                st, _, audit_html = br.get("/audit")
                self.assertEqual(st, 200)
                self.assertIn("login.github", audit_html)

                # My claims filter works
                st, _, my_html = br.get("/catalog?author=chaosen3")
                self.assertEqual(st, 200)
                self.assertIn("Your Claims", my_html)
            finally:
                srv.shutdown()
                srv.server_close()
                gh_srv.shutdown()
                gh_srv.server_close()

    def test_online_sqlite_backup_retention_and_healthz(self):
        from odl import backup as backupm
        with tempfile.TemporaryDirectory() as td:
            db = pathlib.Path(td) / "odl.sqlite3"
            bdir = pathlib.Path(td) / "backups"
            prof = profiles.load_profile("commons")
            app = server.LibraryApp(db, prof)
            r1 = backupm.backup_sqlite(db, bdir, keep=2)
            r2 = backupm.backup_sqlite(db, bdir, keep=2)
            r3 = backupm.backup_sqlite(db, bdir, keep=2)
            self.assertTrue(r1["ok"] and r2["ok"] and r3["ok"])
            self.assertEqual(r3["kept"], 2)
            self.assertEqual(len(backupm.list_backups(bdir)), 2)

            sched = backupm.BackupScheduler(db, bdir, interval_hours=24, keep=2)
            app.backup_scheduler = sched
            st_d = sched.status()
            self.assertTrue(st_d["enabled"])
            self.assertEqual(st_d["count"], 2)
            self.assertIsNotNone(st_d["last_at"])


if __name__ == "__main__":
    unittest.main()
