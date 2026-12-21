"""Tests for Track 1 (v0.3.0): Zero-Leak Compiler & Flag Fingerprinter."""
from __future__ import annotations

import io
import json
import pathlib
import sys
import tempfile
import unittest

from odl import cli, fingerprint, playground, toolchains


class ZeroLeakFingerprintTests(unittest.TestCase):
    def test_suites_validate_and_scoring_ranks_exact_and_mnemonic_match(self):
        suites = fingerprint.list_suites()
        self.assertGreaterEqual(len(suites), 7)
        for sid, s in fingerprint.FINGERPRINT_SUITES.items():
            for c in s["cells"]:
                v = playground.validate_playground_request({
                    "toolchain": c["toolchain"], "symbol": "probe_fn",
                    "flags": c["flags"], "flags_b": c["flags"],
                    "source_a": "int probe_fn(int x) { return x + 1; }\n",
                })
                self.assertEqual(v["symbol"], "probe_fn")

        tgt = fingerprint.parse_target_asm(
            "00401000: d9 44 24 04   fld dword ptr [esp+4]\n"
            "00401004: d8 4c 24 08   fmul dword ptr [esp+8]\n"
            "00401008: d9 5c 24 0c   fstp dword ptr [esp+0ch]\n"
            "0040100c: d9 44 24 0c   fld dword ptr [esp+0ch]\n"
            "00401010: c3            ret\n",
            "x86-msvc",
        )
        self.assertEqual(len(tgt), 5)

        exact = fingerprint.score_asm_similarity(tgt, tgt, "x86-msvc")
        self.assertEqual(exact["score"], 100.0)
        self.assertEqual(exact["verdict"], "EXACT MATCH")

        # Same mnemonics with different stack slot names still ranks much higher than SSE
        same_mnem = [
            "fld dword ptr _a$[esp-4]",
            "fmul dword ptr _b$[esp-4]",
            "fstp dword ptr _t$[esp-4]",
            "fld dword ptr _t$[esp-4]",
            "ret 0",
        ]
        sse_alt = ["movss xmm0, dword ptr [esp+4]", "mulss xmm0, dword ptr [esp+8]", "ret 0"]
        s_op = fingerprint.score_asm_similarity(tgt, same_mnem, "x86-msvc")
        s_sse = fingerprint.score_asm_similarity(tgt, sse_alt, "x86-msvc")
        self.assertGreater(s_op["mnemonic_pct"], 80.0)
        self.assertGreater(s_op["score"], s_sse["score"])

    def test_remote_fingerprint_never_uploads_target_asm(self):
        sent_bodies: list[str] = []

        class _Resp:
            def __init__(self, obj):
                self._b = json.dumps(obj).encode("utf-8")

            def read(self):
                return self._b

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_opener(req, timeout=30):
            if req.data:
                sent_bodies.append(req.data.decode("utf-8"))
            return _Resp({
                "ok": True,
                "matrix": {
                    "id": "mx_abcdef123456",
                    "status": "done",
                    "cells": [
                        {"label": "VC 2003 /O2", "toolchain": "x86/msvc-2003", "flags": "/O2 /GS-", "status": "done",
                         "result": {"ok": True, "toolchain": "x86/msvc-13.10", "compiler_version": "13.10.3077",
                                    "a_instructions": ["fld dword ptr _a$[esp-4]", "fmul dword ptr _b$[esp-4]", "ret 0"]}},
                        {"label": "VC 2003 /O2 /Op", "toolchain": "x86/msvc-2003", "flags": "/O2 /Op /GS-", "status": "done",
                         "result": {"ok": True, "toolchain": "x86/msvc-13.10", "compiler_version": "13.10.3077",
                                    "a_instructions": ["fld dword ptr _a$[esp-4]", "fmul dword ptr _b$[esp-4]", "fstp dword ptr _t$[esp-4]", "fld dword ptr _t$[esp-4]", "ret 0"]}},
                    ],
                },
            })

        secret_target = (
            "; SECRET_RETAIL_MARKER_0xDEADBEEF\n"
            "fld dword ptr _a$[esp-4]\n"
            "fmul dword ptr _b$[esp-4]\n"
            "fstp dword ptr _t$[esp-4]\n"
            "fld dword ptr _t$[esp-4]\n"
            "ret 0\n"
        )
        res = fingerprint.run_fingerprint(
            'extern "C" float probe_fn(float a, float b) { float t = a * b; return t; }\n',
            secret_target,
            symbol="probe_fn",
            cells=[
                {"label": "VC 2003 /O2", "toolchain": "x86/msvc-2003", "flags": "/O2 /GS-"},
                {"label": "VC 2003 /O2 /Op", "toolchain": "x86/msvc-2003", "flags": "/O2 /Op /GS-"},
            ],
            url="https://odl.example",
            opener=fake_opener,
        )
        # Strict Zero-Leak Proof: ZERO target ASM or marker ever crossed the wire!
        wire_all = "\n".join(sent_bodies)
        self.assertNotIn("SECRET_RETAIL_MARKER", wire_all)
        self.assertNotIn("fstp dword ptr", wire_all)
        self.assertEqual(res["best"]["label"], "VC 2003 /O2 /Op")
        self.assertEqual(res["best"]["score"], 100.0)
        rep = fingerprint.format_fingerprint_report(res, show_diff=True)
        self.assertIn("EXACT MATCH", rep)
        self.assertIn("Zero target assembly bytes left this machine", rep)

    def test_cli_list_suites_and_offline_fingerprint_if_local_compiler(self):
        buf = io.StringIO()
        old = sys.stdout
        try:
            sys.stdout = buf
            rc = cli.main(["fingerprint", "--list-suites", "--json"])
        finally:
            sys.stdout = old
        self.assertEqual(rc, 0)
        doc = json.loads(buf.getvalue())
        self.assertTrue(any(s["id"] == "x86-msvc" for s in doc["suites"]))

        reg = toolchains.discover_toolchains()
        if toolchains.resolve_toolchain("x86/msvc-2003", reg):
            with tempfile.TemporaryDirectory() as td:
                src_p = pathlib.Path(td) / "cand.cpp"
                tgt_p = pathlib.Path(td) / "target.s"
                src_p.write_text('extern "C" float probe_fn(float a, float b, float c) { float t = a * b; return t + c; }\n', encoding="utf-8")
                tgt_p.write_text(
                    "fld dword ptr _a$[esp-4]\nfmul dword ptr _b$[esp-4]\nfstp dword ptr _t$[esp-4]\nfld dword ptr _t$[esp-4]\nfadd dword ptr _c$[esp-4]\nret 0\n",
                    encoding="utf-8",
                )
                res = fingerprint.run_fingerprint(
                    src_p.read_text(encoding="utf-8"),
                    tgt_p.read_text(encoding="utf-8"),
                    symbol="probe_fn",
                    cells=[
                        {"label": "VC 2003 /O2", "toolchain": "x86/msvc-2003", "flags": "/O2 /GS- /Oy /GR-"},
                        {"label": "VC 2003 /O2 /Op", "toolchain": "x86/msvc-2003", "flags": "/O2 /Op /GS- /Oy /GR-"},
                    ],
                    offline=True,
                )
                self.assertEqual(res["best"]["label"], "VC 2003 /O2 /Op")
                self.assertEqual(res["best"]["score"], 100.0)


if __name__ == "__main__":
    unittest.main()
