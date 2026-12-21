"""Tests for multi-ISA zero-leak diff analysis (odl.diff)."""
import json
import unittest

from odl import diff, isa


class DiffAnalyzerTests(unittest.TestCase):
    def test_f4check_aligned_x64_home_slot_and_register_swap(self):
        pack = isa.load_pack("x64-msvc")
        listing = """
        original                              | yours
        ! +0x00  mov qword ptr [rsp+8], rbx   | mov qword ptr [rsp+16], rbx
          +0x05  push rdi                     | push rdi
        ! +0x06  mov rdi, rcx                 | mov rsi, rcx
        ! +0x09  xor eax, eax                 | mov eax, 0
        """
        res = diff.analyse_diff(listing, pack)
        self.assertEqual(res["format"], "aligned")
        self.assertIn("home-slot", res["symptoms"])
        self.assertIn("register-swap", res["symptoms"])
        self.assertIn("zero-idiom", res["patterns"])

        wire = diff.build_wire_query(res, pack, known_terms={"bstarray"}, toolchain="x64/msvc-17.00")
        wire_s = json.dumps(wire)
        # Strict zero-leak check: no instructions, registers, or offsets on the wire
        self.assertNotIn("mov", wire_s)
        self.assertNotIn("rsp", wire_s)
        self.assertNotIn("0x00", wire_s)
        self.assertEqual(wire["toolchain"], "x64/msvc-17.00")

    def test_objdiff_json_x86_spore_calling_conv_x87_and_ebp(self):
        pack = isa.load_pack("x86-msvc")
        objdiff_doc = {
            "sections": [{
                "name": ".text",
                "symbols": [{
                    "name": "?Update@cCreature@@QAEXMM@Z",
                    "instructions": [
                        {"left": {"offset": 0, "formatted": "push ebp"}, "right": None, "diff_kind": "delete"},
                        {"left": {"offset": 1, "formatted": "mov ebp, esp"}, "right": None, "diff_kind": "delete"},
                        {"left": {"offset": 3, "formatted": "fld dword ptr [ebp+8]"},
                         "right": {"offset": 0, "formatted": "movss xmm0, dword ptr [esp+4]"}, "diff_kind": "replace"},
                        {"left": {"offset": 6, "formatted": "fmulp st(1), st(0)"},
                         "right": {"offset": 5, "formatted": "mulss xmm0, xmm1"}, "diff_kind": "replace"},
                        {"left": {"offset": 8, "formatted": "call 0x00412340"},
                         "right": {"offset": 9, "formatted": "call 0x00412340"}, "diff_kind": "reloc_mismatch"},
                        {"left": {"offset": 13, "formatted": "ret 8"},
                         "right": {"offset": 14, "formatted": "ret 0"}, "diff_kind": "arg_mismatch"},
                    ],
                }],
            }]
        }
        res = diff.analyse_diff(json.dumps(objdiff_doc), pack, symbol="cCreature")
        self.assertEqual(res["format"], "objdiff-json")
        self.assertIn("cCreature", res["symbol"])
        self.assertIn("x87-fpu-stack", res["symptoms"])
        self.assertIn("calling-conv", res["symptoms"])
        self.assertIn("ebp-frame", res["symptoms"])
        self.assertIn("unresolved-symbol", res["symptoms"])

        # Identifier intersection only sends terms already known to the library
        wire = diff.build_wire_query(res, pack, known_terms={"ccreature", "eastl"}, toolchain="x86/msvc-2008-sp1")
        self.assertEqual(wire["terms"], ["ccreature"])
        self.assertNotIn("fld", json.dumps(wire))

    def test_objdiff_json_ppc_mwcc(self):
        pack = isa.load_pack("ppc-mwcc")
        objdiff_doc = {
            "left": {
                "instructions": [
                    {"offset": 0, "mnemonic": "lfs", "args": ["f1", "@sda21(r2)"]},
                    {"offset": 4, "mnemonic": "rlwinm", "args": ["r3", "r4", "0", "24", "31"]},
                    {"offset": 8, "mnemonic": "mr", "args": ["r5", "r3"]},
                    {"offset": 12, "mnemonic": "blr", "args": []},
                ]
            },
            "right": {
                "instructions": [
                    {"offset": 0, "mnemonic": "lis", "args": ["r4", "0x8040"]},
                    {"offset": 4, "mnemonic": "clrlwi", "args": ["r3", "r4", "24"]},
                    {"offset": 8, "mnemonic": "mr", "args": ["r6", "r3"]},
                    {"offset": 12, "mnemonic": "blr", "args": []},
                ]
            },
        }
        res = diff.analyse_diff(json.dumps(objdiff_doc), pack)
        self.assertEqual(res["format"], "objdiff-json")
        self.assertIn("sdata2-reloc", res["symptoms"])
        self.assertIn("rlwinm-mask", res["symptoms"])
        self.assertIn("register-swap", res["symptoms"])

    def test_objdiff_json_mips_ido_delay_slot_and_gp(self):
        pack = isa.load_pack("mips-ido")
        objdiff_doc = {
            "instructions": [
                {"left": "lw $v0, 0x10($gp)", "right": "lui $at, %hi(g_val)", "diff_kind": "replace"},
                {"left": "beq $v0, $zero, 0x20", "right": "beq $v0, $zero, 0x20", "diff_kind": "equal"},
                {"left": "nop", "right": "addiu $a0, $a0, 1", "diff_kind": "replace"},
                {"left": "mtc1 $v0, $f0", "right": "mtc1 $v0, $f2", "diff_kind": "arg_mismatch"},
            ]
        }
        res = diff.analyse_diff(json.dumps(objdiff_doc), pack)
        self.assertIn("gp-reloc", res["symptoms"])
        self.assertIn("delay-slot", res["symptoms"])
        self.assertIn("float-regalloc", res["symptoms"])
        self.assertIn("register-swap", res["symptoms"])

    def test_decompme_json_diff_ppc_and_mips(self):
        pack = isa.load_pack("ppc-mwcc")
        decompme_doc = {
            "diff_output": {
                "rows": [
                    {
                        "base": {"text": [{"text": "  0: "}, {"text": "lfs"}, {"text": " f1, @sda21(r2)"}]},
                        "current": {"text": [{"text": "  0: "}, {"text": "lis"}, {"text": " r4, 0x8040"}]},
                    },
                    {
                        "base": {"text": [{"text": "  4: "}, {"text": "clrlwi"}, {"text": " r3, r3, 24"}]},
                        "current": {"text": [{"text": "  4: "}, {"text": "extsb"}, {"text": " r3, r3"}]},
                    },
                    {
                        "base": {"text": [{"text": "  8: "}, {"text": "blr"}]},
                        "current": {"text": [{"text": "  8: "}, {"text": "blr"}]},
                    },
                ]
            }
        }
        res = diff.analyse_diff(json.dumps(decompme_doc), pack)
        self.assertEqual(res["format"], "decompme-json")
        self.assertIn("sdata2-reloc", res["symptoms"])
        self.assertIn("rlwinm-mask", res["symptoms"])


if __name__ == "__main__":
    unittest.main()
