import json
import pathlib
import re
import tempfile
import threading
import unittest
import urllib.request

from odl import c2_passes, profiles, server, store, web_auth


class C2PassesTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.db_path = pathlib.Path(self.td.name) / "odl.sqlite3"
        self.prof = profiles.load_profile("commons")
        conn = store.connect(self.db_path)
        try:
            store.init_db(conn, self.prof)
            store.ensure_member(conn, "author", trusted=True, is_admin=True)
            self.key, _ = store.create_api_key(conn, "author", label="test", is_checker=True)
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

    def _get(self, path: str) -> tuple[int, str]:
        with urllib.request.urlopen(self.base + path, timeout=10) as r:
            return r.status, r.read().decode("utf-8")

    def _post(self, path: str, payload: dict, key: str | None = None) -> tuple[int, dict]:
        hdrs = {"Content-Type": "application/json"}
        if key:
            hdrs["Authorization"] = f"Bearer {key}"
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode("utf-8"),
            headers=hdrs,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8"))

    def test_pass_catalog_integrity_and_matching(self):
        ids = [p.id for p in c2_passes.C2_PASSES]
        self.assertEqual(len(ids), 12)
        self.assertEqual(len(set(ids)), 12)
        for p in c2_passes.C2_PASSES:
            self.assertTrue(p.units)
            self.assertTrue(p.anchor_symbols)
            for va, nm, unit in p.anchor_symbols:
                self.assertRegex(va, r"^0x10[0-9a-f]{6}$")
                self.assertTrue(nm)
                self.assertTrue(unit.endswith(".obj"))

        # MSVC claims route to the right c2.dll passes
        eh_hits = c2_passes.match_claim_passes({
            "isa_pack": "x64-msvc",
            "sections": ["x64/msvc-17.00"],
            "symptoms": ["eh-frame"],
            "title": "Compiling with /EHsc emits __CxxFrameHandler3 unwind metadata",
            "fix": "Omit /EHsc if no unwind table exists",
        })
        self.assertTrue(eh_hits)
        self.assertEqual(eh_hits[0]["id"], "eh-unwind")

        cmov_hits = c2_passes.match_claim_passes({
            "isa_pack": "x64-msvc",
            "sections": ["x64/msvc-17.00"],
            "patterns": ["cmov-vs-branch"],
            "title": "Pure ternary select compiles to cmovg instead of a conditional branch",
            "fix": "Use ternary ?: for branchless cmov",
        })
        self.assertEqual(cmov_hits[0]["id"], "question-cmov")

        oy_hits = c2_passes.match_claim_passes({
            "isa_pack": "x86-msvc",
            "sections": ["x86/msvc-2005"],
            "symptoms": ["ebp-frame"],
            "title": "On MSVC 2005, /Oy omits ebp frame pointer while /Oy- emits push ebp",
            "fix": "Toggle /Oy-",
        })
        self.assertEqual(oy_hits[0]["id"], "stackpack-frame")

        div_hits = c2_passes.match_claim_passes({
            "isa_pack": "x86-msvc",
            "sections": ["x86/msvc-17.00"],
            "title": "Signed x / 4 emits cdq + and + add + sar while unsigned emits shr",
            "fix": "Check signedness of power-of-two divisor",
        })
        self.assertEqual(div_hits[0]["id"], "lowering-intrinsics")

        # Non-MSVC claims (including MinGW sharing mw/havok and Xbox 360 PPC MSVC) never match x86 c2.dll
        for non_msvc in (
            {"isa_pack": "ppc-mwcc", "sections": ["ppc/mwcc-2.4.7"], "symptoms": ["register-swap"], "title": "PPC MWCC regalloc"},
            {"isa_pack": "ppc-mwcc", "sections": ["ppc/msvc-x360"], "symptoms": ["flags"], "title": "Xbox 360 Xenon MSVC /fp:fast"},
            {"isa_pack": "sh4-gcc", "sections": ["sh4/gcc"], "symptoms": ["loop-rotation"], "title": "SH-4 loop"},
            {"isa_pack": "x86-msvc", "sections": ["x86/mingw-gcc", "mw/havok"], "symptoms": ["ebp-frame"], "title": "MinGW ebp frame"},
        ):
            self.assertFalse(c2_passes.is_msvc_claim(non_msvc))
            self.assertEqual(c2_passes.match_claim_passes(non_msvc), [])

    def test_http_pages_api_and_mcp_c2_passes(self):
        # Seed 2 MSVC claims and 1 PPC claim
        for payload in (
            {
                "title": "Compiling with /EHsc emits __CxxFrameHandler3 unwind metadata",
                "body": "Without /EHsc MSVC omits the C++ EH state slot.",
                "fix": "Omit /EHsc when target has no __CxxFrameHandler3.",
                "kind": "inferred",
                "isa_pack": "x64-msvc",
                "sections": ["x64/msvc-17.00"],
                "symptoms": ["eh-frame"],
                "model": "test-model",
                "harness": "unittest",
            },
            {
                "title": "Ternary conditional select lowers to branchless cmov",
                "body": "Simple ternary expressions become cmov via question.obj.",
                "fix": "Rewrite simple if/else value selection as ?:",
                "kind": "inferred",
                "isa_pack": "x86-msvc",
                "sections": ["x86/msvc-17.00"],
                "patterns": ["cmov-vs-branch"],
                "model": "test-model",
                "harness": "unittest",
            },
            {
                "title": "CodeWarrior PPC loop strength reduction uses lwzu",
                "body": "Pre-incrementing pointer uses update-form load.",
                "fix": "Walk pointer with *++p.",
                "kind": "inferred",
                "isa_pack": "ppc-mwcc",
                "sections": ["ppc/mwcc-2.4.7"],
                "symptoms": ["loop-rotation"],
                "model": "test-model",
                "harness": "unittest",
            },
        ):
            st, _ = self._post("/api/v1/post_claim", payload, key=self.key)
            self.assertEqual(st, 200)

        # 1. GET /c2-passes HTML page
        st, html_p = self._get("/c2-passes")
        self.assertEqual(st, 200)
        self.assertIn("c2.dll Backend Passes", html_p)
        self.assertIn("EhStateNumbering", html_p)
        self.assertIn("/fn/0x1010a020?project=msvc2012-c2", html_p)
        self.assertIn("/facts?project=msvc2012-c2&amp;unit=ehexcept.obj", html_p)
        self.assertIn("L0001", html_p)
        self.assertIn("L0002", html_p)
        self.assertNotIn("L0003", html_p)
        self.assertNotIn("style=", html_p)
        self.assertNotRegex(html_p, r"<script(?![^>]*\bsrc=)")

        # 2. GET /claim/L0001 shows the "Why Did MSVC Do That?" c2.dll insight card
        st, html_c1 = self._get("/claim/L0001")
        self.assertEqual(st, 200)
        self.assertIn("Why Did MSVC Do That?", html_c1)
        self.assertIn("EhStateNumbering", html_c1)
        self.assertIn("/c2-passes#eh-unwind", html_c1)
        self.assertNotIn("style=", html_c1)

        # 3. GET /claim/L0003 (PPC MWCC) omits the MSVC c2.dll card
        st, html_c3 = self._get("/claim/L0003")
        self.assertEqual(st, 200)
        self.assertNotIn("Why Did MSVC Do That?", html_c3)

        # 4. GET /api/v1/c2_passes (global, claim_id, pass_id)
        st, raw_api = self._get("/api/v1/c2_passes")
        self.assertEqual(st, 200)
        doc = json.loads(raw_api)
        self.assertTrue(doc["ok"])
        self.assertEqual(doc["pass_count"], 12)
        self.assertEqual(doc["linked_claims"], 2)

        st, raw_c1 = self._get("/api/v1/c2_passes?claim_id=L0001")
        self.assertEqual(st, 200)
        c1_doc = json.loads(raw_c1)
        self.assertEqual(c1_doc["passes"][0]["id"], "eh-unwind")

        st, raw_q = self._get("/api/v1/c2_passes?pass_id=question-cmov")
        self.assertEqual(st, 200)
        q_doc = json.loads(raw_q)
        self.assertEqual(q_doc["pass_count"], 1)
        self.assertEqual(q_doc["passes"][0]["id"], "question-cmov")
        self.assertEqual(q_doc["passes"][0]["claim_count"], 1)

        # 5. MCP /mcp exposes list_c2_passes & list_workers and executes list_c2_passes
        st, mlist = self._post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual(st, 200)
        tool_names = {t["name"] for t in mlist["result"]["tools"]}
        self.assertIn("list_c2_passes", tool_names)
        self.assertIn("list_workers", tool_names)

        st, mcall = self._post("/mcp", {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "list_c2_passes", "arguments": {"claim_id": "L0002"}},
        })
        self.assertEqual(st, 200)
        self.assertFalse(mcall["result"]["isError"])
        mcp_body = json.loads(mcall["result"]["content"][0]["text"])
        self.assertEqual(mcp_body["passes"][0]["id"], "question-cmov")

        # 6. /jump.json & /shelf/msvc2012-c2 link to /c2-passes
        st, jraw = self._get("/jump.json")
        self.assertEqual(st, 200)
        jitems = json.loads(jraw)["items"]
        self.assertTrue(any(it["href"] == "/c2-passes" for it in jitems))
        self.assertTrue(any(it["href"] == "/c2-passes#regalloc-ncolor" for it in jitems))
        self.assertTrue(any("20 air-gapped compilers" in it.get("sub", "") for it in jitems))

        st, sh_html = self._get("/shelf/msvc2012-c2")
        self.assertEqual(st, 200)
        self.assertIn("/c2-passes", sh_html)


if __name__ == "__main__":
    unittest.main()
