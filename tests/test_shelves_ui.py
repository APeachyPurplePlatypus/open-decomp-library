"""Tests for Tag 14: RobCo / Pip-Boy Terminal OS UI, split-pane archive selector + dossier,
preserved mahogany physical book-spine bookcase, bottom Pip-Boy status HUD, and Amber/Green/Paper themes."""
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


class PipBoyTerminalUITests(unittest.TestCase):
    def test_robco_pipboy_home_directory_bookcase_and_themes(self):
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
                # Default Amber phosphor theme + clean status banner + bottom status HUD bar
                self.assertIn('data-theme="amber"', html)
                self.assertIn("dot-live", html)
                self.assertNotIn("ROBCO ARCHIVE TERMLINK", html)
                self.assertIn('class="pip-status"', html)
                # Split-pane archive directory + live dossier (ZERO SaaS KPI statcards on /!)
                self.assertIn('id="odl-proj-list"', html)
                self.assertIn('id="odl-proj-dossier"', html)
                self.assertNotIn("fluid-stats", html)
                self.assertNotIn("(1.10.163) Shelf", html)
                # Slotted steel Holotape Archive Rack + Tape Deck (no neon spine-pip)
                self.assertIn('id="odl-holotape-rack"', html)
                self.assertIn("tape-tab", html)
                self.assertIn("tape-grip", html)
                self.assertIn("tape-window", html)
                self.assertNotIn("spine-pip", html)
                self.assertIn("shelf-plank", html)
                self.assertIn('class="tape-deck"', html)
                self.assertIn('data-id="L0001"', html)
                # Strict CSP: zero inline styles or scripts
                self.assertNotIn(" style=", html)
                self.assertNotRegex(html, re.compile(r"<script(?![^>]*\bsrc=)", re.I))

                # Themes + legacy cookie mapping
                for ck, want in (
                    ("odl_theme=green", 'data-theme="green"'),
                    ("odl_theme=paper", 'data-theme="paper"'),
                    ("odl_theme=robco", 'data-theme="green"'),
                    ("odl_theme=light", 'data-theme="paper"'),
                    ("odl_theme=enclave", 'data-theme="amber"'),
                    ("odl_theme=dark", 'data-theme="amber"'),
                ):
                    _, _, thtml = _get(f"{base}/", {"Cookie": ck})
                    self.assertIn(want, thtml, ck)

                # /shelves aliases cleanly to /
                st_s, _, sh_html = _get(f"{base}/shelves")
                self.assertEqual(st_s, 200)
                self.assertIn('id="odl-proj-list"', sh_html)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
