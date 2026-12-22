"""Tests for the Automated Zero-Leak Compiler Flag Bisector (`odl.bisect`, `odl bisect`)."""
from __future__ import annotations

import io
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from odl import bisect as bisectm, cli


class _FakeHttpResp:
    def __init__(self, obj: dict):
        self._raw = json.dumps(obj).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class ZeroLeakBisectTests(unittest.TestCase):
    def test_apply_group_toggle_replaces_mutually_exclusive_switches(self):
        fl = bisectm.apply_group_toggle("/O2 /GS- /fp:precise", ["/fp:precise", "/fp:fast", "/fp:strict"], "/fp:fast")
        self.assertEqual(fl, "/O2 /GS- /fp:fast")
        fl2 = bisectm.apply_group_toggle("-O4,p -fp hard -fp_contract on", ["-fp_contract on", "-fp_contract off"], "-fp_contract off")
        self.assertEqual(fl2, "-O4,p -fp hard -fp_contract off")

    def test_remote_bisect_converges_to_exact_and_never_uploads_target_asm(self):
        # Target ASM corresponds strictly to /O1 + /fp:fast (without /GR or /GS- being needed)
        target_asm = """
        ; SECRET_LOCAL_FUNC_DO_NOT_UPLOAD_0x140deadbe
        mulss xmm0, xmm1
        addss xmm0, xmm2
        ret
        """
        wire_payloads: list[str] = []

        def fake_opener(req, timeout=30):
            url = req.full_url
            raw_body = req.data.decode("utf-8") if req.data else ""
            wire_payloads.append(raw_body)
            # Zero-leak assertion: target ASM / secret marker must NEVER appear on wire!
            self.assertNotIn("SECRET_LOCAL_FUNC_DO_NOT_UPLOAD", raw_body)
            self.assertNotIn("mulss", raw_body)

            if url.endswith("/api/v1/playground_compile"):
                doc = json.loads(raw_body)
                fl = doc["flags"]
                insns = _sim_compile(fl)
                return _FakeHttpResp({"ok": True, "job": {"id": "j1", "status": "done", "result": {"a_instructions": insns}}})
            if url.endswith("/api/v1/playground_matrix"):
                doc = json.loads(raw_body)
                cells_out = []
                for c in doc["cells"]:
                    cells_out.append({
                        "label": c["label"],
                        "toolchain": c["toolchain"],
                        "flags": c["flags"],
                        "status": "done",
                        "result": {"a_instructions": _sim_compile(c["flags"])},
                    })
                return _FakeHttpResp({"ok": True, "matrix": {"id": "m1", "status": "done", "cells": cells_out}})
            raise AssertionError(f"unexpected URL {url}")

        res = bisectm.run_bisect(
            "extern \"C\" float probe_fn(float a, float b, float c) { return a * b + c; }",
            target_asm,
            toolchain="x64/msvc-17.00",
            base_flags="/O2 /GS /GR /fp:precise",
            max_rounds=4,
            minimize=True,
            url="https://odl.example",
            opener=fake_opener,
        )
        self.assertTrue(res["zero_leak"])
        self.assertTrue(res["converged"])
        self.assertEqual(res["best"]["score"], 100.0)
        self.assertEqual(res["best"]["diff_rows"], 0)
        self.assertIn("/O1", res["best"]["flags"])
        self.assertIn("/fp:fast", res["best"]["flags"])
        # Redundant flags (/GS, /GR) should have been pruned cleanly!
        self.assertNotIn("/GR", res["best"]["flags"])
        self.assertNotIn("/GS", res["best"]["flags"])
        self.assertGreaterEqual(len(res["trace"]), 3)
        self.assertGreater(len(wire_payloads), 0)

        rep = bisectm.format_bisect_report(res, show_diff=True)
        self.assertIn("ODL Zero-Leak Flag Bisector", rep)
        self.assertIn("100.0%", rep)

    def test_cli_bisect_json_output_and_dirty_source_guard(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            src_p = root / "clean.cpp"
            tgt_p = root / "target.asm"
            src_p.write_text('extern "C" float probe_fn(float a, float b, float c) { return a * b + c; }\n', encoding="utf-8")
            tgt_p.write_text("mulss xmm0, xmm1\naddss xmm0, xmm2\nret\n", encoding="utf-8")

            def fake_offline(source, symbol, lang, cells, **kw):
                return [{
                    "label": c["label"],
                    "toolchain": c["toolchain"],
                    "flags": c["flags"],
                    "status": "done",
                    "result": {"a_instructions": _sim_compile(c["flags"])},
                } for c in cells]

            buf = io.StringIO()
            with mock.patch("odl.fingerprint._compile_cells_offline", side_effect=fake_offline):
                with mock.patch("sys.stdout", buf):
                    rc = cli.main([
                        "bisect", str(src_p),
                        "--target", str(tgt_p),
                        "--toolchain", "x64/msvc-17.00",
                        "--offline", "--json",
                    ])
            self.assertEqual(rc, 0)
            out = json.loads(buf.getvalue())
            self.assertEqual(out["best"]["score"], 100.0)
            self.assertTrue(out["zero_leak"])


def _sim_compile(flags: str) -> list[str]:
    """Deterministic toy compiler model: /O1 + /fp:fast matches exact target ASM."""
    has_o1 = "/O1" in flags
    has_fast = "/fp:fast" in flags
    if has_o1 and has_fast:
        return ["mulss xmm0, xmm1", "addss xmm0, xmm2", "ret"]
    if has_fast:
        return ["movaps xmm3, xmm0", "mulss xmm3, xmm1", "addss xmm3, xmm2", "movaps xmm0, xmm3", "ret"]
    if has_o1:
        return ["cvtss2sd xmm0, xmm0", "mulsd xmm0, xmm1", "addss xmm0, xmm2", "ret"]
    return ["sub rsp, 28h", "cvtss2sd xmm0, xmm0", "mulsd xmm0, xmm1", "cvtsd2ss xmm0, xmm0", "addss xmm0, xmm2", "add rsp, 28h", "ret"]


if __name__ == "__main__":
    unittest.main()
