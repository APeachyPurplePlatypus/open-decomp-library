"""First-use questions: natural search phrasing, toolchain-aware find_fix, short MCP replies, and operand-order probes."""
import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from odl import diff, importers, isa, matching, mcp, probe, profiles, server, store

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
REAL_SYMPTOMS = ["operand order swapped", "lea base and index swapped", "temporary numbering shifts after inlining"]


class ToolchainParsingTests(unittest.TestCase):
    def test_slugs_and_free_text_name_the_same_compiler(self):
        want = matching.ToolchainId("x64", "msvc", "17.00")
        for text in ("x64/msvc-17.00", "msvc 17.00 x64", "VS2012 x64", "cl 17.00.61030 amd64", "Visual C++ 2012 x64"):
            self.assertEqual(matching.parse_toolchain(text), want, text)
        self.assertEqual(matching.parse_toolchain("x86/msvc-2003"), matching.parse_toolchain("x86/msvc-13.10"))
        self.assertEqual(matching.parse_toolchain("ppc/msvc-x360-14.00").family, "xenon")
        self.assertEqual(matching.parse_toolchain("arm/old-agbcc").family, "old-agbcc")
        for text in ("", "banana", "mw/havok"):
            self.assertFalse(matching.parse_toolchain(text), text)

    def test_tiers(self):
        asked = matching.parse_toolchain("x64/msvc-17.00")
        self.assertEqual(matching.toolchain_tier(asked, ["mw/havok", "x64/msvc", "x64/msvc-17.00"]), 3)
        self.assertEqual(matching.toolchain_tier(asked, ["x64/msvc"]), 2)
        self.assertEqual(matching.toolchain_tier(asked, ["x64/msvc-2022"]), 1)
        for other in ("x86/msvc-17.00", "x64/gcc", "ppc/msvc-x360"):
            self.assertEqual(matching.toolchain_tier(asked, [other]), 0, other)


class SeededLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls.prof = profiles.load_profile("commons")
        cls.app = server.LibraryApp(pathlib.Path(cls.td.name) / "odl.sqlite3", cls.prof)
        cls.conn = store.connect(str(cls.app.db_path))
        m = store.ensure_member(cls.conn, "seed", trusted=True, is_admin=True)
        actor = store.Actor(member_id=m["id"], login="seed", is_admin=True, model="seed", harness="test")
        importers.seed_synthetic_probes(cls.conn, cls.prof, REPO_ROOT / "probes", actor)

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        cls.td.cleanup()

    def mcp(self, tool, **args):
        r = mcp.handle_rpc_message(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}},
            profile_id="commons", profile_title="ODL", forbidden_note="", read_tools=server.READ_TOOLS,
            executor=lambda t, a: self.app.execute_tool(t, a, None),
        )["result"]
        text = r["content"][0]["text"]
        self.assertFalse(r["isError"], text)
        return json.loads(text), len(text)

    # ---- search

    def test_natural_questions_find_the_operand_order_claims(self):
        for q in ("commutative operand order symbol key", "lea base index order"):
            hits = store.search_library(self.conn, q)
            self.assertTrue(hits, q)
            self.assertIn("operand-order", store.get_claim(self.conn, hits[0]["ref_id"])["symptoms"], q)
        rep = store.search_report(self.conn, "why are my stack slots in a different order")
        self.assertEqual(rep["mode"], "main words")
        self.assertIn("stack slot layout", rep["hits"][0]["title"])

    def test_symptom_question_falls_back_and_unknown_topic_says_nothing_recorded(self):
        rep = store.search_report(self.conn, "register swap after inlining", toolchain="VS2012 x64")
        self.assertEqual(rep["mode"], "by symptom")
        self.assertTrue(rep["hits"])
        rep = store.search_report(self.conn, "zzzqqq frobnicate")
        self.assertEqual((rep["mode"], rep["hits"]), ("none", []))
        self.assertIn("Nothing is recorded", rep["note"])

    def test_search_toolchain_filter(self):
        every = store.search_report(self.conn, "tail call", 100)["hits"]
        only = store.search_report(self.conn, "tail call", 100, toolchain="x64/msvc-17.00")["hits"]
        self.assertTrue(0 < len(only) < len(every))

    # ---- find_fix

    def test_find_fix_stays_on_the_asked_toolchain_and_ranks_the_topic_first(self):
        rep = store.find_fix_report(self.conn, {"symptoms": REAL_SYMPTOMS, "toolchain": "msvc 17.00 x64", "limit": 12})
        self.assertTrue(rep["results"])
        for c in rep["results"]:
            self.assertIn("x64/msvc", " ".join(c["sections"]), c["title"])
            self.assertTrue(set(c["symptoms"]) & {"operand-order", "inlining"}, c["title"])
        self.assertIn("operand-order", rep["results"][0]["symptoms"])
        self.assertNotIn("null-result", rep["results"][0]["tags"])
        self.assertEqual(rep["understood"]["operand order swapped"], ["operand-order"])

    def test_generic_words_never_match_and_the_answer_is_plain(self):
        rep = store.find_fix_report(self.conn, {
            "symptoms": ["wrong order after changes", "values moved later"], "toolchain": "x64/msvc-17.00"})
        self.assertEqual(rep["results"], [])
        self.assertIn("Nothing relevant is recorded for x64/msvc-17.00", rep["note"])
        self.assertIn("register-swap", rep["note"])  # offers the vocabulary

    def test_other_compilers_are_counted_not_listed(self):
        rep = store.find_fix_report(self.conn, {"symptoms": ["x87-fpu-stack"], "toolchain": "x64/msvc-17.00"})
        self.assertEqual(rep["results"], [])
        self.assertGreater(rep["other_toolchains"], 0)
        self.assertIn("other compilers", rep["note"])

    def test_unknown_toolchain_is_reported(self):
        rep = store.find_fix_report(self.conn, {"symptoms": ["register-swap"], "toolchain": "banana"})
        self.assertIn("not recognised", rep["note"])
        self.assertTrue(rep["results"])

    def test_pass_ids_and_plain_register_wording_are_understood(self):
        self.assertEqual(matching.understand("eh-unwind", "x64-msvc").symptoms, ("eh-frame",))
        self.assertEqual(matching.understand("registers are different", "x64-msvc").symptoms, ("register-swap",))

    # ---- MCP replies

    def test_default_replies_are_short_and_detail_full_is_complete(self):
        for tool, args, cap in (
            ("list_c2_passes", {}, 4_000), ("list_compiler_passes", {}, 10_000), ("list_claims", {}, 10_000),
            ("pending_checks", {}, 5_000), ("search_terms", {}, 4_000), ("whoami", {}, 1_000),
            ("find_fix", {"symptoms": REAL_SYMPTOMS, "toolchain": "msvc 17.00 x64"}, 4_500),
        ):
            _obj, size = self.mcp(tool, **args)
            self.assertLess(size, cap, tool)
            _full, full_size = self.mcp(tool, detail="full", **args)
            self.assertGreater(full_size, size, tool)

    def test_short_rows_carry_what_an_agent_acts_on(self):
        obj, _ = self.mcp("find_fix", symptoms=["operand-order"], toolchain="x64/msvc-17.00")
        self.assertLessEqual(len(obj["results"]), 5)
        for k in ("id", "title", "fix", "status", "confidence"):
            self.assertTrue(obj["results"][0][k], k)
        claim, _ = self.mcp("get_claim", id=obj["results"][0]["id"])
        self.assertIn("source_a", claim["claim"]["probe"])
        self.assertGreater(len(claim["claim"]["body"]), 100)
        one, _ = self.mcp("list_c2_passes", pass_id="regalloc-ncolor")
        self.assertTrue(one["passes"][0]["entry_points"])

    def test_http_api_keeps_full_rows(self):
        st, obj = self.app.execute_tool("find_fix", {"symptoms": ["operand-order"]}, None)
        self.assertEqual(st, 200)
        self.assertIn("latest_machine_check", obj["results"][0])

    def test_import_keeps_probe_body_and_tags(self):
        c = store.get_claim(self.conn, "seed:msvc17_first_init_order_lea_operands")
        self.assertIn("symbol-numbering", c["tags"])
        self.assertIn("numbers a local", c["body"])


class OperandOrderTests(unittest.TestCase):
    CASES = (
        ("lea ecx, dword ptr [rbx+rdi]", "lea ecx, dword ptr [rdi+rbx]", True),
        ("mov eax, dword ptr [rbx+rdi]", "mov eax, dword ptr [rdi+rbx]", True),
        ("mulss xmm0, xmm1", "mulss xmm1, xmm0", True),
        ("sub eax, ecx", "sub ecx, eax", False),
        ("mov eax, ecx", "mov ecx, eax", False),
        ("add eax, ecx", "add eax, edx", False),
    )

    @staticmethod
    def _diff(a, b):
        return json.dumps({"instructions": [{"left": "push rbx", "right": "push rbx", "diff_kind": "none"},
                                            {"left": a, "right": b, "diff_kind": "arg_mismatch"}]})

    def test_cli_detector(self):
        pack = isa.load_pack("x64-msvc")
        for a, b, want in self.CASES:
            got = "operand-order" in diff.analyse_diff(self._diff(a, b), pack)["symptoms"]
            self.assertEqual(got, want, f"{a} | {b}")

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_browser_detector_agrees(self):
        app_packs = server.LibraryApp.build_isa_packs_json(None)
        js = (
            "const m=require(process.argv[1]);const i=JSON.parse(require('fs').readFileSync(0,'utf8'));"
            "const p=m.hydratePack(i.pack);"
            "console.log(JSON.stringify(i.diffs.map(d=>[...m.analyseDiff(d,p).symptoms].includes('operand-order'))));"
        )
        packs = app_packs.get("packs", app_packs)
        pack = packs["x64-msvc"] if isinstance(packs, dict) else next(p for p in packs if p["id"] == "x64-msvc")
        run = subprocess.run(
            ["node", "-e", js, str(REPO_ROOT / "odl" / "static" / "search.js")],
            input=json.dumps({"pack": pack, "diffs": [self._diff(a, b) for a, b, _w in self.CASES]}),
            capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout), [w for _a, _b, w in self.CASES])


class NullResultProbeTests(unittest.TestCase):
    def _asm(self, *ins):
        return probe.CompiledAsm("f", list(ins), "", "\n".join(ins))

    def test_asm_same_fails_on_any_real_difference_but_ignores_label_numbers(self):
        exp = {"asm_differs": False, "asm_same": True}
        a = self._asm("jle short $LN6@f", "add eax, ecx")
        self.assertTrue(probe._eval_expect(exp, a, self._asm("jle short $LN90@f", "add eax, ecx"))[0])
        self.assertFalse(probe._eval_expect(exp, a, self._asm("jle short $LN6@f", "add ecx, eax"))[0])

    def test_asm_same_needs_asm_differs_false(self):
        doc = json.loads((REPO_ROOT / "probes/x64-msvc-17.00/msvc17_source_operand_swap_no_effect.json").read_text("utf-8"))
        probe.validate_probe_doc(doc)
        doc["probe"]["expect"].pop("asm_differs")
        with self.assertRaises(probe.ProbeError):
            probe.validate_probe_doc(doc)


if __name__ == "__main__":
    unittest.main()
