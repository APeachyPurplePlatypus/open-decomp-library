"""Tests for Tag 10 features:
- Spore multi-compiler `import_spore_repo` & `seed_roadmaps`
- Append-only `claim_duplicates` folding (`mark_duplicate`, `list_claims`, `find_fix`, chain resolution)
- Web claim edit (`/claim/<id>/edit`), immutable revision viewer (`/claim/<id>/rev/<n>`), duplicate-of UI
- Vendored Prism 1.30.0 & Fuse.js 7.5.0 assets + strict CSP compliance (zero inline script/style)
- Atom feeds (`/feed.xml`, `/section/<slug>/feed.xml`)
- Read-only `/facts` Symbol & Module Explorer + `/fn/<target>` Symbol Provenance card
- Clean-room `/export/bundle.json` + self-hosted `odl sync` round-trip (idempotent, preserves local state)
"""
from __future__ import annotations

import json
import pathlib
import re
import sqlite3
import tempfile
import threading
import unittest
import urllib.request
import xml.etree.ElementTree as ET

from odl import facts, importers, profiles, server, store, web_auth
from tests.test_auth_and_checker import _BrowserClient


REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


class Tag10FeaturesTests(unittest.TestCase):
    def _make_synthetic_spore_repo(self, root: pathlib.Path) -> pathlib.Path:
        (root / "symbols").mkdir(parents=True, exist_ok=True)
        (root / "tools" / "site").mkdir(parents=True, exist_ok=True)
        (root / "tools" / "site" / "modules.json").write_text(
            json.dumps({
                "modules": ["UTFSpore", "Havok", "RenderWare"],
                "runs": [["008d0000", 0], ["01070000", 1], ["0112c500", 2]],
            }),
            encoding="utf-8",
        )
        (root / "symbols" / "renderware4_core.txt").write_text(
            "# RW4 LTCG ranges\n0112c500 01176a90\n",
            encoding="utf-8",
        )
        (root / "symbols" / "names.txt").write_text(
            "008d9990 Resource::DatabasePackedFile::Open\n",
            encoding="utf-8",
        )
        (root / "symbols" / "havok_names.txt").write_text(
            "0107d740 ?allocate@hkFreeListMemorySystem@@UAEPAXH@Z\n",
            encoding="utf-8",
        )
        (root / "symbols" / "pdb_names.json").write_text(
            json.dumps({
                "0112c600": {"name": "rw::CoreRenderInit", "how": "object-scoped"},
                "008d9990": {"name": "ShouldNotOverwriteHighTier", "how": "heuristic"},
            }),
            encoding="utf-8",
        )
        (root / "symbols" / "pdb_globals.json").write_text(
            json.dumps({"01500000": {"name": "gResourceManager", "votes": 5}}),
            encoding="utf-8",
        )
        return root

    def test_import_spore_repo_and_seed_roadmaps(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = pathlib.Path(td)
            repo = self._make_synthetic_spore_repo(td_p / "spore-repo")
            fdb = td_p / "facts.sqlite3"
            res = importers.import_spore_repo(repo, fdb)
            self.assertEqual(res["functions"], 3)
            self.assertEqual(res["globals"], 1)

            f_utf = facts.lookup_function(fdb, "0x008d9990")
            self.assertEqual(f_utf["function"]["name"], "Resource::DatabasePackedFile::Open")
            self.assertEqual(f_utf["function"]["toolchain"], "x86/msvc-2008-sp1")
            self.assertEqual(f_utf["function"]["module"], "UTFSpore")

            f_hk = facts.lookup_function(fdb, "0x0107d740")
            self.assertEqual(f_hk["function"]["toolchain"], "x86/msvc-2003")
            self.assertEqual(f_hk["function"]["module"], "Havok")

            f_rw = facts.lookup_function(fdb, "0x0112c600")
            self.assertEqual(f_rw["function"]["toolchain"], "x86/msvc-2003")
            self.assertIn("LTCG", " ".join(f_rw["unit"]["flags"]))

            ov = facts.summary(fdb)
            self.assertIsNotNone(ov)
            self.assertEqual(ov["counts"]["functions"], 3)
            self.assertEqual(ov["counts"]["globals"], 1)

            # Seed starter roadmaps idempotently
            db = td_p / "odl.sqlite3"
            prof = profiles.load_profile("commons")
            conn = store.connect(str(db))
            try:
                store.init_db(conn, prof)
                adm = store.ensure_member(conn, "seed", trusted=True, is_admin=True)
                actor = store.Actor(member_id=adm["id"], login="seed", is_admin=True, model="seed", harness="odl init")
                s1 = importers.seed_roadmaps(conn, REPO_ROOT / "seeds" / "roadmaps.json", actor)
                self.assertEqual(s1["imported"], 4)
                self.assertEqual(s1["skipped"], 0)
                s2 = importers.seed_roadmaps(conn, REPO_ROOT / "seeds" / "roadmaps.json", actor)
                self.assertEqual(s2["imported"], 0)
                self.assertEqual(s2["skipped"], 4)
            finally:
                conn.close()

    def test_duplicate_folding_chains_guards_and_triggers(self):
        with tempfile.TemporaryDirectory() as td:
            db = pathlib.Path(td) / "odl.sqlite3"
            prof = profiles.load_profile("commons")
            conn = store.connect(str(db))
            try:
                store.init_db(conn, prof)
                alice = store.ensure_member(conn, "alice", trusted=True, is_admin=False)
                bob = store.ensure_member(conn, "bob", trusted=True, is_admin=False)
                adm = store.ensure_member(conn, "admin", trusted=True, is_admin=True)
                a_alice = store.Actor(member_id=alice["id"], login="alice", is_admin=False, model="m", harness="h")
                a_bob = store.Actor(member_id=bob["id"], login="bob", is_admin=False, model="m", harness="h")
                a_adm = store.Actor(member_id=adm["id"], login="admin", is_admin=True, model="m", harness="h")

                c1 = store.post_claim(conn, prof, a_alice, {
                    "title": "Canonical EH cookie layout",
                    "body": "Canonical claim body.",
                    "symptoms": ["frame-size"],
                    "fix": "Match local destructor scope.",
                })
                c2 = store.post_claim(conn, prof, a_alice, {
                    "title": "Duplicate EH cookie post",
                    "body": "Mentions unique_dup_token for search.",
                    "symptoms": ["frame-size", "stack-layout"],
                    "fix": "Same fix.",
                })
                c3 = store.post_claim(conn, prof, a_bob, {
                    "title": "Third EH cookie post",
                    "body": "Another duplicate.",
                    "symptoms": ["frame-size"],
                })

                # Non-author non-admin cannot mark someone else's claim as duplicate
                with self.assertRaises(store.StoreError) as ctx_forb:
                    store.mark_duplicate(conn, a_bob, {"id": c2["id"], "duplicate_of": c1["id"]})
                self.assertEqual(ctx_forb.exception.status, 403)

                # Self-duplicate refused
                with self.assertRaises(store.StoreError) as ctx_self:
                    store.mark_duplicate(conn, a_alice, {"id": c1["id"], "duplicate_of": c1["id"]})
                self.assertEqual(ctx_self.exception.status, 400)

                # Mark c2 -> c1, then c3 -> c2 (must follow chain to root c1!)
                r1 = store.mark_duplicate(conn, a_alice, {"id": c2["id"], "duplicate_of": c1["id"], "note": "same rule"})
                self.assertEqual(r1["canonical_id"], c1["id"])
                r2 = store.mark_duplicate(conn, a_adm, {"id": c3["id"], "duplicate_of": c2["id"]})
                self.assertEqual(r2["canonical_id"], c1["id"])

                # Double-mark refused
                with self.assertRaises(store.StoreError) as ctx_dup:
                    store.mark_duplicate(conn, a_adm, {"id": c2["id"], "duplicate_of": c1["id"]})
                self.assertEqual(ctx_dup.exception.status, 409)

                # list_claims hides duplicates by default, reveals with include_duplicates
                vis = store.list_claims(conn)
                self.assertEqual([x["id"] for x in vis], [c1["id"]])
                all_c = store.list_claims(conn, {"include_duplicates": True})
                self.assertEqual(len(all_c), 3)

                # find_fix folds hits from c2's unique term onto canonical c1
                hits = store.find_fix(conn, {"terms": ["unique_dup_token"]})
                self.assertEqual([h["id"] for h in hits], [c1["id"]])
                self.assertIn("folded from duplicate", hits[0]["why"])

                # Canonical hydration lists both duplicates
                full_c1 = store.get_claim(conn, c1["id"])
                self.assertEqual({d["id"] for d in full_c1["duplicates"]}, {c2["id"], c3["id"]})

                # Append-only triggers block DELETE & UPDATE on claim_duplicates
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute("DELETE FROM claim_duplicates WHERE claim_id = ?", (c2["id"],))
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute("UPDATE claim_duplicates SET note = 'x' WHERE claim_id = ?", (c2["id"],))
            finally:
                conn.close()

    def test_web_edit_rev_dupes_prism_atom_facts_and_sync_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = pathlib.Path(td)
            repo = self._make_synthetic_spore_repo(td_p / "spore-repo")
            fdb = td_p / "facts.sqlite3"
            importers.import_spore_repo(repo, fdb)

            db = td_p / "upstream.sqlite3"
            prof = profiles.load_profile("commons")
            cfg = web_auth.AuthConfig(dev_login_requested=True, admins=frozenset({"chaosen3"}))
            app = server.LibraryApp(db, prof, facts_path=fdb, auth_cfg=cfg)

            # Seed a synthetic probe and starter roadmaps
            conn = store.connect(str(db))
            try:
                adm = store.ensure_member(conn, "chaosen3", trusted=True, is_admin=True)
                actor = store.Actor(member_id=adm["id"], login="chaosen3", is_admin=True, model="seed", harness="odl init")
                impm_probe = REPO_ROOT / "probes" / "x64-msvc-2012" / "x64_cmov_vs_branch.json"
                importers.seed_synthetic_probes(conn, prof, impm_probe, actor)
                importers.seed_roadmaps(conn, REPO_ROOT / "seeds" / "roadmaps.json", actor)
                # Add a second claim + local tried note (which must NOT be exported in bundle.json)
                c2 = store.post_claim(conn, prof, actor, {
                    "title": "Second claim to fold",
                    "body": "Fold me into L0001.",
                    "sections": ["x64/msvc-17.00"],
                })
                store.record_tried(conn, actor, {
                    "target": "0x0107d740",
                    "what_tried": "Tried switching inline depth without effect.",
                })
            finally:
                conn.close()

            srv = server.create_server(app, host="127.0.0.1", port=0)
            port = srv.server_address[1]
            app.base_url = f"http://127.0.0.1:{port}"
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                base = app.base_url
                br = _BrowserClient(base)

                # 1. Vendored Prism + Fuse assets served with immutable caching
                for rel in (
                    "/static/vendor/fuse-7.5.0.mjs",
                    "/static/vendor/prism-core-1.30.0.min.js",
                    "/static/vendor/prism-cpp-1.30.0.min.js",
                    "/static/highlight.js",
                ):
                    st, hdrs, body = br.get(rel)
                    self.assertEqual(st, 200, rel)
                    self.assertTrue(len(body) > 100)
                    if "/vendor/" in rel:
                        self.assertIn("immutable", hdrs.get("Cache-Control", ""))

                # 2. Claim page includes Prism C++ highlighting & zero inline script/style
                st, hdrs, html = br.get("/claim/L0001")
                self.assertEqual(st, 200)
                self.assertIn('class="lang-cpp"', html)
                self.assertIn("prism-core-1.30.0.min.js", html)
                self.assertIn("data-manual", html)
                self.assertNotIn(" style=", html)
                self.assertNotRegex(html, re.compile(r"<script(?![^>]*\bsrc=)", re.I))

                # 3. Dev-login as chaosen3, edit L0001 via /claim/L0001/edit, inspect /rev/1 and /rev/2
                st, _, _ = br.post_form("/dev-login", {"login": "chaosen3", "next": "/claim/L0001"})
                self.assertEqual(st, 303)
                st, _, edit_html = br.get("/claim/L0001/edit")
                self.assertEqual(st, 200)
                m = re.search(r'name="csrf" value="([^"]+)"', edit_html)
                self.assertIsNotNone(m)
                csrf = m.group(1)

                st, hdrs, _ = br.post_form("/claim/L0001/edit", {
                    "csrf": csrf,
                    "title": "Refined L0001 title via web edit",
                    "fix": "Updated clean-room fix line.",
                    "body": "Updated explanation after review.",
                    "symptoms": "branch-layout",
                    "patterns": "",
                    "reason": "Clarified phrasing",
                })
                self.assertEqual(st, 303)
                self.assertEqual(hdrs.get("Location"), "/claim/L0001")

                st, _, r1_html = br.get("/claim/L0001/rev/1")
                self.assertEqual(st, 200)
                self.assertIn("Revision r1", r1_html)
                st, _, r2_html = br.get("/claim/L0001/rev/2")
                self.assertEqual(st, 200)
                self.assertIn("Refined L0001 title via web edit", r2_html)
                self.assertIn("Clarified phrasing", r2_html)

                # 4. Mark L0002 as duplicate of L0001 via web form
                st, hdrs, _ = br.post_form(f"/claim/{c2['id']}/duplicate", {
                    "csrf": csrf,
                    "duplicate_of": "L0001",
                    "note": "Duplicate finding",
                })
                self.assertEqual(st, 303)
                st, _, dup_html = br.get(f"/claim/{c2['id']}")
                self.assertIn("Folded duplicate", dup_html)
                st, _, canon_html = br.get("/claim/L0001")
                self.assertIn("Also posted as", canon_html)
                self.assertIn(c2["id"], canon_html)

                # 5. Atom feeds (/feed.xml and /section/x64/msvc-17.00/feed.xml) are valid XML
                for fpath in ("/feed.xml", "/section/x64/msvc-17.00/feed.xml"):
                    st, hdrs, xml_s = br.get(fpath)
                    self.assertEqual(st, 200, fpath)
                    self.assertIn("application/atom+xml", hdrs.get("Content-Type", ""))
                    root_el = ET.fromstring(xml_s)
                    self.assertTrue(root_el.tag.endswith("feed"))
                    self.assertGreater(len(list(root_el)), 3)

                # 6. /facts explorer & /fn/<target> Symbol Provenance card
                st, _, facts_html = br.get("/facts")
                self.assertEqual(st, 200)
                self.assertIn("Havok", facts_html)
                self.assertIn("x86/msvc-2003", facts_html)
                self.assertNotIn(" style=", facts_html)

                st, _, q_html = br.get("/facts?q=0x0107d740")
                self.assertEqual(st, 200)
                self.assertIn("Exact address match", q_html)
                self.assertIn("hkFreeListMemorySystem", q_html)

                st, _, fn_html = br.get("/fn/0x0107d740")
                self.assertEqual(st, 200)
                self.assertIn("Symbol Provenance", fn_html)
                self.assertIn("x86/msvc-2003", fn_html)
                self.assertIn("Tried switching inline depth", fn_html)

                # 7. Clean-room /export/bundle.json + self-hosted `sync_from_upstream` round-trip
                st, _, b_raw = br.get("/export/bundle.json")
                self.assertEqual(st, 200)
                bundle = json.loads(b_raw)
                self.assertEqual(bundle["schema"], "odl.bundle.v1")
                # Folded duplicate L0002 is NOT exported, only canonical L0001
                self.assertEqual([x["id"] for x in bundle["claims"]], ["L0001"])
                self.assertEqual(len(bundle["roadmaps"]), 4)
                # No secrets or local tried notes leak into bundle
                self.assertNotIn("Tried switching inline depth", b_raw)
                self.assertNotIn("api_keys", bundle)

                # Sync into a fresh self-hosted mirror that already has a local key + tried note
                mirror_db = td_p / "mirror.sqlite3"
                mconn = store.connect(str(mirror_db))
                try:
                    store.init_db(mconn, prof)
                    loc_adm = store.ensure_member(mconn, "localuser", trusted=True, is_admin=True)
                    raw_key, _ = store.create_api_key(mconn, "localuser", label="my-local-agent")
                    loc_actor = store.Actor(member_id=loc_adm["id"], login="localuser", is_admin=True, model="sync", harness="odl sync")
                    store.record_tried(mconn, loc_actor, {
                        "target": "0x008d9990",
                        "what_tried": "Local private note kept across upstream sync.",
                    })

                    sync1 = importers.sync_from_upstream(mconn, prof, base, loc_actor)
                    self.assertEqual(sync1["claims_imported"], 1)
                    self.assertEqual(sync1["roadmaps_imported"], 4)

                    # Re-sync is 100% idempotent
                    sync2 = importers.sync_from_upstream(mconn, prof, base, loc_actor)
                    self.assertEqual(sync2["claims_imported"], 0)
                    self.assertEqual(sync2["claims_skipped"], 1)
                    self.assertEqual(sync2["roadmaps_imported"], 0)
                    self.assertEqual(sync2["roadmaps_skipped"], 4)

                    # Local API key and local tried note are completely untouched
                    self.assertIsNotNone(store.lookup_api_key(mconn, raw_key))
                    loc_tried = store.list_tried(mconn, "0x008d9990")
                    self.assertEqual(len(loc_tried), 1)
                    self.assertIn("Local private note", loc_tried[0]["what_tried"])
                finally:
                    mconn.close()
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
