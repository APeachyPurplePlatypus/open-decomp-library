import json
import pathlib
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from odl import checker, profiles, server, store, web_auth


class WorkersAndLiveUiTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.db_path = pathlib.Path(self.td.name) / "odl.sqlite3"
        self.prof = profiles.load_profile("commons")
        conn = store.connect(self.db_path)
        try:
            store.init_db(conn, self.prof)
            self.author = store.ensure_member(conn, "author", trusted=True, is_admin=True)
            self.plain = store.ensure_member(conn, "contributor", trusted=True, is_admin=False)
            self.chk_key, _ = store.create_api_key(conn, "author", label="relay", is_checker=True)
            self.user_key, _ = store.create_api_key(conn, "contributor", label="user", is_checker=False)
            self.sess_tok, _ = store.create_session(conn, int(self.author["id"]), days=1)
            conn.commit()
        finally:
            conn.close()

        auth_cfg = web_auth.AuthConfig(dev_login_requested=True, open_membership=True)
        self.app = server.LibraryApp(self.db_path, self.prof, auth_cfg=auth_cfg)
        self.httpd = server.create_server(self.app, "127.0.0.1", 0)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.t.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.td.cleanup()

    def _post(self, path, payload, key):
        body = dict(payload)
        body.setdefault("model", "test-model")
        body.setdefault("harness", "unittest")
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def _get(self, path, headers=None):
        req = urllib.request.Request(self.base + path, headers=headers or {})
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode("utf-8")

    def test_worker_heartbeat_page_and_live_claim_status_polling(self):
        # 1. Non-checker key refused on worker_heartbeat
        st, _ = self._post("/api/v1/worker_heartbeat", {"worker_id": "linux", "toolchains": {}}, self.user_key)
        self.assertEqual(st, 403)

        # 2. Checker key registers live air-gapped workers
        st, res = self._post("/api/v1/worker_heartbeat", {
            "worker_id": "linux",
            "label": "Pi 5 air-gapped worker (linux)",
            "airgapped": True,
            "toolchains": {
                "arm/gcc": {"id": "arm/gcc", "driver": "gcc", "arch": "arm", "version": "14.2", "aliases": ["arm/agbcc"]},
                "x64/clang": {"id": "x64/clang", "driver": "clang", "arch": "x64", "version": "19.1.7", "aliases": []},
            },
        }, self.chk_key)
        self.assertEqual(st, 200)
        self.assertEqual(res["worker"]["compiler_count"], 2)

        # 3. GET /api/v1/workers and GET /workers expose online compilers cleanly with zero inline scripts/styles
        st, raw_json = self._get("/api/v1/workers")
        self.assertEqual(st, 200)
        wdoc = json.loads(raw_json)
        self.assertEqual(wdoc["online_workers"], 1)
        self.assertEqual(wdoc["online_compilers"], 2)

        st, html_w = self._get("/workers")
        self.assertEqual(st, 200)
        self.assertIn("Live Compiler Verification Farm", html_w)
        self.assertIn("arm/gcc", html_w)
        self.assertIn("AIR-GAPPED", html_w)
        self.assertNotIn("style=", html_w)

        # 4. Submit a pending synthetic probe -> /claim/<id> renders data-poll-claim & /api/v1/claim_status reports pending
        st, posted = self._post("/api/v1/post_claim", {
            "title": "ARM signed vs unsigned shift test",
            "body": "Signed right shift uses asr while unsigned uses lsr.",
            "kind": "measured",
            "isa_pack": "arm-gcc",
            "sections": ["arm/gcc"],
            "probe": {
                "mode": "synthetic",
                "toolchain": "arm/gcc",
                "flags": "-O2 -mcpu=arm7tdmi -marm",
                "symbol": "shift_fn",
                "source_a": "int shift_fn(int x) { return x >> 2; }\n",
                "source_b": "unsigned int shift_fn(unsigned int x) { return x >> 2; }\n",
                "expect": {"asm_differs": True, "a_contains": ["\\basr\\b"], "b_contains": ["\\blsr\\b"]},
            },
        }, self.user_key)
        self.assertEqual(st, 200)
        cid = posted["claim"]["id"]

        st, cs_raw = self._get(f"/api/v1/claim_status/{cid}")
        self.assertEqual(st, 200)
        cs = json.loads(cs_raw)
        self.assertTrue(cs["pending"])
        self.assertFalse(cs["machine_verified"])

        st, html_c = self._get(f"/claim/{cid}")
        self.assertEqual(st, 200)
        self.assertIn(f'data-poll-claim="{cid}"', html_c)
        self.assertIn("pending-banner", html_c)

        # 5. Checker posts PASS -> claim_status flips to machine_verified=True, pending=False, HTML shows verified-banner
        st, _ = self._post("/api/v1/post_check", {
            "id": cid,
            "agrees": True,
            "kit_version": "gcc 14.2",
            "verdicts": {"a_instructions": 2, "b_instructions": 2, "checks_passed": 3, "checks_total": 3},
            "note": "Compiled cleanly in air-gapped worker.",
        }, self.chk_key)
        self.assertEqual(st, 200)

        st, cs2_raw = self._get(f"/api/v1/claim_status/{cid}")
        cs2 = json.loads(cs2_raw)
        self.assertFalse(cs2["pending"])
        self.assertTrue(cs2["machine_verified"])

        st, html_c2 = self._get(f"/claim/{cid}")
        self.assertNotIn("data-poll-claim=", html_c2)
        self.assertIn("verified-banner", html_c2)

        # 6. /new?tpl=arm/gcc renders starter template buttons + auto-template attribute
        cookie_hdr = {"Cookie": f"{self.app.auth_cfg.session_cookie_name}={self.sess_tok}"}
        st, html_new = self._get("/new?tpl=arm/gcc", headers=cookie_hdr)
        self.assertEqual(st, 200)
        self.assertIn('data-auto-tpl="arm/gcc"', html_new)
        self.assertIn('data-probe-tpl="ppc/mwcc-2.4.7"', html_new)
        self.assertIn('data-probe-tpl="x64/msvc-17.00"', html_new)
        self.assertNotIn("style=", html_new)

        # 7. Real checker.run_relay_once pushes heartbeats from spool/workers/*/capabilities.json cleanly
        spool = pathlib.Path(self.td.name) / "spool"
        win_dir = spool / "workers" / "win"
        win_dir.mkdir(parents=True)
        (win_dir / "capabilities.json").write_text(json.dumps({
            "toolchains": {
                "ppc/mwcc-2.4.7": {"id": "ppc/mwcc-2.4.7", "driver": "mwcc", "arch": "ppc", "version": "2.4.7", "aliases": []},
            },
        }), encoding="utf-8")
        logs = []
        checker.run_relay_once(self.base, self.chk_key, spool, out=lambda *a, **kw: logs.append(" ".join(map(str, a))))
        self.assertFalse(any("WARN  heartbeat" in ln for ln in logs), logs)
        st, raw_json2 = self._get("/api/v1/workers")
        self.assertEqual(st, 200)
        wdoc2 = json.loads(raw_json2)
        self.assertEqual(wdoc2["online_workers"], 2)
        self.assertEqual(wdoc2["online_compilers"], 3)


if __name__ == "__main__":
    unittest.main()
