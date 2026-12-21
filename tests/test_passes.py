"""Tests for the Multi-Compiler Pass Atlas (odl.passes, /passes, /api/v1/passes, MCP)."""
from __future__ import annotations

import glob
import json
import pathlib
import tempfile
import threading
import unittest
import urllib.request

from odl import passes, profiles, server, store, web_auth

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


class TestMultiCompilerPassAtlas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = pathlib.Path(self.tmp.name) / "odl.db"
        self.prof = profiles.load_profile("commons")
        conn = store.connect(self.db_path)
        try:
            store.init_db(conn, self.prof)
            m = store.ensure_member(conn, "tester", trusted=True, is_admin=True)
            actor = store.Actor(member_id=int(m["id"]), login="tester", is_admin=True, via="api")
            for payload in (
                {
                    "title": "Compiling with /EHsc emits __CxxFrameHandler3 unwind metadata",
                    "body": "Clean-room verification of MSVC /EHsc unwind metadata generation.",
                    "fix": "Omit /EHsc when the target function has no unwind table.",
                    "sections": ["x64/msvc-17.00"],
                    "isa_pack": "x64-msvc",
                    "symptoms": ["eh-frame"],
                },
                {
                    "title": "CodeWarrior -fp fmadd contracts fmul+fadd into fmadds",
                    "body": "Clean-room verification of CodeWarrior PPC fmadds contraction.",
                    "fix": "Pass -fp fmadd on GameCube/Wii targets.",
                    "sections": ["ppc/mwcc-2.4.7"],
                    "isa_pack": "ppc-mwcc",
                    "symptoms": ["constant-load"],
                },
                {
                    "title": "SGI IDO cfe promotes unsuffixed float literals to double cvt.d.s",
                    "body": "Clean-room verification of SGI IDO cfe double promotion.",
                    "fix": "Append the f suffix to float literals.",
                    "sections": ["mips/ido-5.3"],
                    "isa_pack": "mips-ido",
                    "symptoms": ["constant-load"],
                },
                {
                    "title": "GBA agbcc widens s8 via Thumb lsl #24 and asr #24 shifts",
                    "body": "Clean-room verification of GBA agbcc Thumb narrow shift extension.",
                    "fix": "Promote loop counters to s32 when shift-extension is absent.",
                    "sections": ["arm/agbcc"],
                    "isa_pack": "arm-gcc",
                    "patterns": ["width-extend"],
                },
                {
                    "title": "GCC -O2 converts short ternary into branchless cmov / csel",
                    "body": "Clean-room verification of GCC ifcvt branchless select.",
                    "fix": "Match branch vs ternary shape to trigger ifcvt.",
                    "sections": ["x64/gcc"],
                    "isa_pack": "x64-gcc",
                    "patterns": ["cmov-vs-branch"],
                },
                {
                    "title": "Xbox 360 Xenon MSVC lowers float clamp to branchless fsel",
                    "body": "Clean-room verification of Xenon MSVC fsel lowering.",
                    "fix": "Check /fp:fast and clamp operand order for Xenon fsel.",
                    "sections": ["ppc/msvc-x360"],
                    "isa_pack": "ppc-mwcc",
                    "symptoms": ["branch-layout"],
                },
            ):
                store.post_claim(conn, self.prof, actor, payload)
            conn.commit()
        finally:
            conn.close()

        auth_cfg = web_auth.AuthConfig(dev_login_requested=True, open_membership=True)
        self.app = server.LibraryApp(self.db_path, self.prof, auth_cfg=auth_cfg)
        self.httpd = server.create_server(self.app, "127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp.cleanup()

    def _get(self, path: str) -> tuple[int, str]:
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}") as r:
            return r.status, r.read().decode("utf-8")

    def _post_json(self, path: str, body: dict) -> tuple[int, dict]:
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read().decode("utf-8"))

    def test_catalog_integrity_and_family_coverage(self):
        self.assertEqual(len(passes.FAMILIES), 6)
        self.assertEqual(len(passes.ALL_PASSES), 37)
        ids = [p.id for p in passes.ALL_PASSES]
        self.assertEqual(len(ids), len(set(ids)))

        # Verify high coverage across every clean-room probe in probes/
        probe_files = glob.glob(str(REPO_ROOT / "probes" / "**" / "*.json"), recursive=True)
        self.assertGreaterEqual(len(probe_files), 150)
        matched = 0
        fam_detected = 0
        for pf in probe_files:
            doc = json.loads(pathlib.Path(pf).read_text(encoding="utf-8"))
            if passes.detect_claim_family(doc):
                fam_detected += 1
            if passes.match_claim_passes(doc, max_passes=2):
                matched += 1
        self.assertEqual(fam_detected, len(probe_files))
        self.assertGreaterEqual(matched / len(probe_files), 0.90)

    def test_http_pages_api_and_mcp_passes(self):
        st, html = self._get("/passes")
        self.assertEqual(st, 200)
        self.assertIn("Multi-Compiler Backend Pass Atlas", html)
        self.assertIn("mwcc-fmadd-fp", html)
        self.assertIn("ido-cfe-promote", html)
        self.assertIn("agbcc-thumb-ext", html)
        self.assertIn("gcc-llvm-ifcvt", html)
        self.assertIn("xenon-cfg-regalloc", html)
        self.assertNotIn("style=", html)
        self.assertNotRegex(html, r"<script(?![^>]*\bsrc=)")

        st, html_mwcc = self._get("/passes?family=mwcc")
        self.assertEqual(st, 200)
        self.assertIn("CodeWarrior PPC (mwcc)", html_mwcc)
        self.assertIn("L0002", html_mwcc)
        self.assertNotIn("ido-cfe-promote", html_mwcc)

        # Claim pages show compiler-specific "Why Did <Compiler> Do That?" cards
        st, html_c2 = self._get("/claim/L0002")
        self.assertEqual(st, 200)
        self.assertIn("Why Did CodeWarrior Do That?", html_c2)
        self.assertIn("/passes#mwcc-fmadd-fp", html_c2)
        self.assertNotIn("style=", html_c2)

        st, html_c3 = self._get("/claim/L0003")
        self.assertEqual(st, 200)
        self.assertIn("Why Did SGI IDO Do That?", html_c3)
        self.assertIn("/passes#ido-cfe-promote", html_c3)

        st, html_c4 = self._get("/claim/L0004")
        self.assertEqual(st, 200)
        self.assertIn("Why Did agbcc Do That?", html_c4)
        self.assertIn("/passes#agbcc-thumb-ext", html_c4)

        st, html_c6 = self._get("/claim/L0006")
        self.assertEqual(st, 200)
        self.assertIn("Why Did Xenon MSVC Do That?", html_c6)

        # REST JSON API
        st, raw_all = self._get("/api/v1/passes")
        self.assertEqual(st, 200)
        doc_all = json.loads(raw_all)
        self.assertTrue(doc_all["ok"])
        self.assertEqual(doc_all["family_count"], 6)
        self.assertEqual(doc_all["total_passes"], 37)
        self.assertEqual(doc_all["total_linked_claims"], 6)

        st, raw_c4 = self._get("/api/v1/passes?claim_id=L0004")
        self.assertEqual(st, 200)
        doc_c4 = json.loads(raw_c4)
        self.assertEqual(doc_c4["family"], "agbcc")
        self.assertEqual(doc_c4["passes"][0]["id"], "agbcc-thumb-ext")

        st, raw_ido = self._get("/api/v1/passes?family=ido")
        self.assertEqual(st, 200)
        doc_ido = json.loads(raw_ido)
        self.assertEqual(doc_ido["pass_count"], 5)
        self.assertTrue(all(p["family"] == "ido" for p in doc_ido["passes"]))

        # MCP list_compiler_passes
        st, lst = self._post_json("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        self.assertEqual(st, 200)
        names = {t["name"] for t in lst["result"]["tools"]}
        self.assertIn("list_compiler_passes", names)

        st, call = self._post_json("/mcp", {
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "list_compiler_passes", "arguments": {"claim_id": "L0003"}},
        })
        self.assertEqual(st, 200)
        self.assertFalse(call["result"]["isError"])
        res_obj = json.loads(call["result"]["content"][0]["text"])
        self.assertEqual(res_obj["family"], "ido")
        self.assertEqual(res_obj["passes"][0]["id"], "ido-cfe-promote")

        # Jump index contains /passes and non-MSVC passes
        st, jraw = self._get("/jump.json")
        self.assertEqual(st, 200)
        jitems = json.loads(jraw)["items"]
        self.assertTrue(any(it["href"] == "/passes" for it in jitems))
        self.assertTrue(any(it["href"] == "/passes#mwcc-fmadd-fp" for it in jitems))


if __name__ == "__main__":
    unittest.main()
