"""Tests for Tag 11: Interactive 3D Enclave Vault-Archive Hall (/), /shelves, /hall.json,
vendored Three.js assets, strict CSP, and Enclave / RobCo / Daylight theme cookies."""
from __future__ import annotations

import json
import pathlib
import re
import tempfile
import threading
import unittest
import urllib.request

from odl import importers, profiles, server, store

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _get(url: str, headers: dict[str, str] | None = None):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, dict(r.headers.items()), r.read().decode("utf-8")


class Hall3DTests(unittest.TestCase):
    def test_hall_3d_home_hall_json_themes_and_vendored_three(self):
        with tempfile.TemporaryDirectory() as td:
            db = pathlib.Path(td) / "odl.sqlite3"
            prof = profiles.load_profile("commons")
            app = server.LibraryApp(db, prof)
            conn = store.connect(str(db))
            try:
                m = store.ensure_member(conn, "seed", trusted=True, is_admin=True)
                actor = store.Actor(member_id=m["id"], login="seed", is_admin=True, model="seed", harness="test")
                importers.seed_synthetic_probes(conn, prof, REPO_ROOT / "probes" / "x64-msvc-2012" / "x64_cmov_vs_branch.json", actor)
                importers.seed_roadmaps(conn, REPO_ROOT / "seeds" / "roadmaps.json", actor)
            finally:
                conn.close()

            srv = server.create_server(app, "127.0.0.1", 0)
            app.base_url = f"http://127.0.0.1:{srv.server_address[1]}"
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                base = app.base_url

                # 1. Home / renders interactive 3D Hall + Enclave default theme + strict CSP
                st, _, html = _get(f"{base}/")
                self.assertEqual(st, 200)
                self.assertIn('data-theme="enclave"', html)
                self.assertIn('id="odl-hall-canvas"', html)
                self.assertIn('type="module"', html)
                self.assertIn("/static/hall3d.js", html)
                self.assertIn("odl-hall-drawer", html)
                self.assertIn("odl-hall-reticle", html)
                self.assertIn('data-set-theme="robco"', html)
                self.assertNotIn(" style=", html)
                self.assertNotRegex(html, re.compile(r"<script(?![^>]*\bsrc=)", re.I))

                # 2. Theme cookies: robco, light, and legacy dark -> enclave
                _, _, robco_html = _get(f"{base}/", {"Cookie": "odl_theme=robco"})
                self.assertIn('data-theme="robco"', robco_html)
                _, _, light_html = _get(f"{base}/", {"Cookie": "odl_theme=light"})
                self.assertIn('data-theme="light"', light_html)
                _, _, legacy_html = _get(f"{base}/", {"Cookie": "odl_theme=dark"})
                self.assertIn('data-theme="enclave"', legacy_html)

                # 3. Dedicated 2D /shelves route works cleanly
                st, _, sh_html = _get(f"{base}/shelves")
                self.assertEqual(st, 200)
                self.assertIn("shelf-plank", sh_html)
                self.assertIn("Compiler &amp; ABI Reference Manuals", sh_html)

                # 4. /hall.json exposes live projects, toolchains, middleware, claims, roadmaps
                st, _, hj_raw = _get(f"{base}/hall.json")
                self.assertEqual(st, 200)
                hj = json.loads(hj_raw)
                self.assertEqual(hj["stats"]["claims"], 1)
                self.assertEqual(hj["stats"]["roadmaps"], 4)
                self.assertGreaterEqual(len(hj["projects"]), 5)
                self.assertEqual(hj["claims"][0]["id"], "L0001")
                self.assertIn("source_a" if False else "// ", hj["claims"][0]["probe_snippet"])

                # 5. Vendored Three.js and hall3d.js serve cleanly; zero innerHTML in hall3d.js
                st, hdrs, _ = _get(f"{base}/static/vendor/three.module.min.js")
                self.assertEqual(st, 200)
                self.assertIn("immutable", hdrs.get("Cache-Control", ""))
                st, _, lic = _get(f"{base}/static/vendor/three-LICENSE.txt")
                self.assertEqual(st, 200)
                self.assertIn("MIT", lic)
                st, _, js = _get(f"{base}/static/hall3d.js")
                self.assertEqual(st, 200)
                self.assertNotIn("innerHTML", js)
                self.assertIn("/static/vendor/three.module.min.js", js)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
