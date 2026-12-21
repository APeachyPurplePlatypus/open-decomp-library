"""Tests for declarative ISA packs and claim keyword inference (odl.isa)."""
import json
import tempfile
import pathlib
import unittest

from odl import isa


class IsaPackTests(unittest.TestCase):
    def test_builtin_packs_load_and_inherit_base(self):
        packs = isa.list_packs()
        for expected in ("base", "x64-msvc", "x86-msvc", "ppc-mwcc", "mips-ido"):
            self.assertIn(expected, packs)

        x64 = isa.load_pack("x64-msvc")
        self.assertEqual(x64.chain, ("base", "x64-msvc"))
        self.assertIn("register-swap", x64.symptom_ids)
        self.assertIn("home-slot", x64.symptom_ids)
        self.assertNotIn("x87-fpu-stack", x64.symptom_ids)

        x86 = isa.load_pack("x86-msvc")
        self.assertEqual(x86.chain, ("base", "x86-msvc"))
        self.assertIn("calling-conv", x86.symptom_ids)
        self.assertIn("x87-fpu-stack", x86.symptom_ids)
        self.assertIn("ebp-frame", x86.symptom_ids)
        self.assertNotIn("home-slot", x86.symptom_ids)

        ppc = isa.load_pack("ppc-mwcc")
        self.assertIn("rlwinm-mask", ppc.symptom_ids)
        self.assertIn("paired-singles", ppc.pattern_ids)

        mips = isa.load_pack("mips-ido")
        self.assertIn("delay-slot", mips.symptom_ids)
        self.assertIn("gp-reloc", mips.symptom_ids)

    def test_text_inference_respects_active_isa_pack(self):
        x86 = isa.load_pack("x86-msvc")
        scores = isa.infer_symptom_scores(
            x86,
            title="Use __thiscall instead of __cdecl to emit ret 8 and match x87 fld ordering",
            tags=["x86", "calling-conv"],
            body="Callee cleanup removes add esp, 8 and avoids extra fld/fstp.",
        )
        self.assertIn("calling-conv", scores)
        self.assertIn("x87-fpu-stack", scores)

        ppc = isa.load_pack("ppc-mwcc")
        pscores = isa.infer_symptom_scores(
            ppc,
            title="Bitfield mask emits rlwinm instead of clrlwi with @sda21 constant",
            tags=["ppc"],
        )
        self.assertIn("rlwinm-mask", pscores)
        self.assertIn("sdata2-reloc", pscores)

    def test_custom_external_isa_pack_extends_base(self):
        with tempfile.TemporaryDirectory() as td:
            p = pathlib.Path(td) / "arm64-clang.json"
            p.write_text(json.dumps({
                "id": "arm64-clang",
                "extends": "base",
                "arch": "arm64",
                "description": "ARM64 Clang test overlay",
                "symptoms": [{"id": "adrp-reloc", "help": "adrp page relocation differs", "title_keywords": ["\\badrp\\b"]}],
                "patterns": [{"id": "csel-vs-branch", "help": "csel vs b.cond", "title_keywords": ["\\bcsel\\b"]}],
            }), encoding="utf-8")
            pack = isa.load_pack("arm64-clang", extra_dirs=[td])
            self.assertEqual(pack.chain, ("base", "arm64-clang"))
            self.assertIn("adrp-reloc", pack.symptom_ids)
            self.assertIn("register-swap", pack.symptom_ids)
            self.assertIn("csel-vs-branch", pack.pattern_ids)


if __name__ == "__main__":
    unittest.main()
