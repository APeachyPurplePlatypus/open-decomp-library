"""Tests for synthetic compiler probe validation, ASM extraction, and live MSVC verification."""
import json
import pathlib
import unittest

from odl import diff, isa, probe, toolchains

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
PROBES_DIR = REPO_ROOT / "probes"


class ProbeValidationTests(unittest.TestCase):
    def test_refuses_identical_a_and_b(self):
        bad = {
            "schema": probe.SCHEMA_ID,
            "mode": "synthetic",
            "id": "bad-same",
            "title": "Identical A and B",
            "isa": "x64-msvc",
            "probe": {
                "toolchain": "x64/msvc-17.00",
                "flags": "/O2",
                "symbol": "f",
                "source_a": "extern \"C\" int f(int x) { return x; }",
                "source_b": "extern \"C\" int f(int x) { return x; }",
                "expect": {"asm_differs": True},
            },
        }
        with self.assertRaises(probe.ProbeError):
            probe.validate_probe_doc(bad)

    def test_refuses_unknown_symptom_for_isa(self):
        bad = {
            "schema": probe.SCHEMA_ID,
            "mode": "synthetic",
            "id": "bad-sym",
            "title": "Wrong ISA symptom",
            "isa": "x64-msvc",
            "symptoms": ["x87-fpu-stack"],
            "probe": {
                "toolchain": "x64/msvc-17.00",
                "flags": "/O2",
                "flags_b": "/O1",
                "symbol": "f",
                "source_a": "extern \"C\" int f(int x) { return x; }",
                "expect": {"asm_differs": True},
            },
        }
        with self.assertRaises(probe.ProbeError):
            probe.validate_probe_doc(bad)

    def test_all_shipped_probes_validate_cleanly(self):
        files = probe.load_probe_files(PROBES_DIR)
        self.assertGreaterEqual(len(files), 10)
        for p in files:
            doc = json.loads(p.read_text(encoding="utf-8"))
            probe.validate_probe_doc(doc)


class LiveCompilerProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = toolchains.discover_toolchains()

    def test_verify_all_shipped_probes_against_available_toolchains(self):
        files = probe.load_probe_files(PROBES_DIR)
        verified = 0
        for p in files:
            doc = json.loads(p.read_text(encoding="utf-8"))
            tc = toolchains.resolve_toolchain(doc["probe"]["toolchain"], self.registry)
            if tc is None:
                continue
            with self.subTest(probe=doc["id"], toolchain=tc.id):
                run = probe.verify_probe(doc, self.registry)
                self.assertTrue(run.ok, f"{doc['id']} failed: error={run.error} checks={run.checks}")
                verified += 1
        if self.registry:
            self.assertGreater(verified, 0)

    def test_closed_loop_probe_diff_feeds_local_diff_analyzer(self):
        """End-to-end proof: live x86/x64 compiled probe A-vs-B ASM triggers the expected ISA symptoms."""
        cases = [
            ("probes/x86-msvc-2012/x86_x87_vs_sse2_float.json", "x87-fpu-stack"),
            ("probes/x86-msvc-2012/x86_calling_conv_thiscall.json", "calling-conv"),
            ("probes/x86-msvc-2012/x86_fpo_ebp_frame.json", "ebp-frame"),
            ("probes/x86-msvc-2012/x86_ehsc_fs0_chain.json", "eh-frame"),
            ("probes/x64-msvc-2012/x64_ehsc_unwind_frame.json", "eh-frame"),
            ("probes/x64-msvc-2012/x64_volatile_member_store_order.json", "dead-store"),
            ("probes/x64-msvc-2012/x64_float_literal_vs_extern.json", "constant-load"),
        ]
        for rel, expected_sym in cases:
            doc = json.loads((REPO_ROOT / rel).read_text(encoding="utf-8"))
            if toolchains.resolve_toolchain(doc["probe"]["toolchain"], self.registry) is None:
                continue
            with self.subTest(probe=doc["id"], expected=expected_sym):
                run = probe.verify_probe(doc, self.registry)
                self.assertTrue(run.ok)
                unified = "\n".join(["- " + ln for ln in run.a_instructions] + ["+ " + ln for ln in run.b_instructions])
                pack = isa.load_pack(doc["isa"])
                res = diff.analyse_diff(unified, pack)
                self.assertIn(expected_sym, res["symptoms"],
                              f"expected {expected_sym!r} in {res['symptoms']} for {doc['id']}")


if __name__ == "__main__":
    unittest.main()
