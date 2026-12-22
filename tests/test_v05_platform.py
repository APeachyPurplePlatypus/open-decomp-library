"""Tests for v0.5.0 platform features: OpenAPI 3.1 spec, /docs UI, odl doctor, odl applied & record-match."""
from __future__ import annotations

import io
import json
import os
import pathlib
import tempfile
import threading
import unittest
import urllib.request
from unittest import mock

from odl import cli, profiles, server, store, web_auth


class V05PlatformTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.db_path = pathlib.Path(self.td.name) / "odl.sqlite3"
        self.prof = profiles.load_profile("commons")
        conn = store.connect(self.db_path)
        try:
            store.init_db(conn, self.prof)
            adm = store.ensure_member(conn, "tester", trusted=True, is_admin=True)
            self.api_key, _ = store.create_api_key(conn, "tester", "cli-test")
            actor = store.Actor(member_id=adm["id"], login="tester", is_admin=True, model="test", harness="unittest")
            c = store.post_claim(conn, self.prof, actor, {
                "title": "Test /fp:fast codegen rule",
                "body": "Clean-room test claim for empirical feedback.",
                "kind": "inferred",
                "isa": "x64-msvc",
                "sections": ["x64/msvc-17.00"],
                "symptoms": ["register-swap"],
                "fix": "Pass /fp:fast.",
            })
            self.claim_id = c["id"]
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

    def test_openapi_spec_and_docs_page(self):
        with urllib.request.urlopen(self.base + "/openapi.json", timeout=10) as r:
            self.assertEqual(r.status, 200)
            spec = json.loads(r.read().decode("utf-8"))
        self.assertEqual(spec["openapi"], "3.1.0")
        self.assertIn("/mcp", spec["paths"])
        self.assertIn("/api/v1/facts/header", spec["paths"])
        self.assertIn("/api/v1/facts/type_diff", spec["paths"])
        self.assertIn("/api/v1/playground_matrix", spec["paths"])
        self.assertIn("/api/v1/applied", spec["paths"])

        with urllib.request.urlopen(self.base + "/docs", timeout=10) as r2:
            self.assertEqual(r2.status, 200)
            html = r2.read().decode("utf-8")
        self.assertIn("REST &amp; Streamable HTTP MCP API Reference", html)
        self.assertIn("/openapi.json", html)
        self.assertIn("/api/v1/facts/header", html)

    def test_cli_doctor_applied_and_record_match_roundtrip(self):
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"ODL_API_KEY": self.api_key}, clear=False):
            with mock.patch("sys.stdout", buf):
                rc = cli.main(["doctor", "--url", self.base, "--json"])
        self.assertEqual(rc, 0)
        doc = json.loads(buf.getvalue())
        self.assertTrue(doc["ok"])
        self.assertTrue(doc["checks"]["healthz"]["ok"])
        self.assertTrue(doc["checks"]["mcp"]["ok"])
        self.assertGreaterEqual(doc["checks"]["mcp"]["tools"], 20)
        self.assertTrue(doc["checks"]["auth"]["ok"])

        buf2 = io.StringIO()
        with mock.patch.dict(os.environ, {"ODL_API_KEY": self.api_key}, clear=False):
            with mock.patch("sys.stdout", buf2):
                rc2 = cli.main([
                    "applied", self.claim_id,
                    "--target", "0x140001000",
                    "--verdict", "MATCH",
                    "--note", "Switched to /fp:fast and matched.",
                    "--model", "claude-sonnet-5-5",
                    "--harness", "claude-code",
                    "--url", self.base,
                ])
        self.assertEqual(rc2, 0)
        res_a = json.loads(buf2.getvalue())
        self.assertTrue(res_a["ok"])

        buf3 = io.StringIO()
        with mock.patch.dict(os.environ, {"ODL_API_KEY": self.api_key}, clear=False):
            with mock.patch("sys.stdout", buf3):
                rc3 = cli.main([
                    "record-match",
                    "--target", "0x140001000",
                    "--technique", "Matched with /fp:fast verified via ODL.",
                    "--claims", self.claim_id,
                    "--model", "claude-sonnet-5-5",
                    "--harness", "claude-code",
                    "--url", self.base,
                ])
        self.assertEqual(rc3, 0)
        res_m = json.loads(buf3.getvalue())
        self.assertTrue(res_m["ok"])


if __name__ == "__main__":
    unittest.main()
