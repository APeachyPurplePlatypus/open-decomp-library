"""Tests for Tag 12: Enclave Archive Console, deduplicated Project/Manual/Middleware shelves,
interactive physical book-spine stacks + CRT reading desk, and Enclave / RobCo / Light themes."""
from __future__ import annotations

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


class ShelvesAndStacksUITests(unittest.TestCase):
    def test_enclave_shelves_deduplicated_titles_and_interactive_bookcase(self):
        with tempfile.TemporaryDirectory() as td:
            db = pathlib.Path(td) / "odl.sqlite3"
            prof = profiles.load_profile("commons")
            app = server.LibraryApp(db, prof)
            conn = store.connect(str(db))
            try:
                m = store.ensure_member(conn, "seed", trusted=True, is_admin=True)
                actor = store.Actor(member_id=m["id"], login="seed", is_admin=True, model="seed", harness="test")
                importers.seed_synthetic_probes(conn, prof, REPO_ROOT / "probes" / "x64-msvc-2012" / "x64_cmov_vs_branch.json", actor)
            finally:
                conn.close()

            srv = server.create_server(app, "127.0.0.1", 0)
            app.base_url = f"http://127.0.0.1:{srv.server_address[1]}"
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                base = app.base_url
                st, _, html = _get(f"{base}/")
                self.assertEqual(st, 200)
                self.assertIn('data-theme="enclave"', html)
                self.assertIn('id="odl-bookcase"', html)
                self.assertIn('id="odl-shelf-filter"', html)
                self.assertIn('class="reading-desk"', html)
                self.assertIn('data-id="L0001"', html)
                # Deduplicated card titles: no awkward "(1.10.163) Shelf" duplication!
                self.assertNotIn("(1.10.163) Shelf", html)
                self.assertNotIn("The Open Decompilation Library — Fallout 4", html)
                # Strict CSP: zero inline styles or scripts
                self.assertNotIn(" style=", html)
                self.assertNotRegex(html, re.compile(r"<script(?![^>]*\bsrc=)", re.I))

                # Themes: robco, light, and legacy dark -> enclave
                _, _, robco_html = _get(f"{base}/", {"Cookie": "odl_theme=robco"})
                self.assertIn('data-theme="robco"', robco_html)
                _, _, light_html = _get(f"{base}/", {"Cookie": "odl_theme=light"})
                self.assertIn('data-theme="light"', light_html)
                _, _, legacy_html = _get(f"{base}/", {"Cookie": "odl_theme=dark"})
                self.assertIn('data-theme="enclave"', legacy_html)

                # /shelves aliases cleanly to the same shelf hall
                st_s, _, sh_html = _get(f"{base}/shelves")
                self.assertEqual(st_s, 200)
                self.assertIn('id="odl-bookcase"', sh_html)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
