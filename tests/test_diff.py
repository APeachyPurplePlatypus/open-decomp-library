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

    def test_arm_mips_gcc_and_x64_gcc_packs_and_x86_width_load_detectors(self):
        arm_pack = isa.load_pack("arm-gcc")
        arm_diff = json.dumps({
            "instructions": [
                {"left": "push {r4, lr}", "right": "stmfd sp!, {r4, lr}", "diff_kind": "replace"},
                {"left": "ldr r0, [pc, #0x10]", "right": "mov r0, #0x1200", "diff_kind": "replace"},
                {"left": "adds r0, r0, #1", "right": "addgt r0, r0, #1", "diff_kind": "replace"},
                {"left": "ldrsb r0, [r1, #3]", "right": "ldrb r0, [r1, #3]", "diff_kind": "replace"},
            ]
        })
        ra = diff.analyse_diff(arm_diff, arm_pack)
        self.assertIn("thumb-mode", ra["symptoms"])
        self.assertIn("literal-pool", ra["symptoms"])
        self.assertIn("arm-cond-exec", ra["symptoms"])
        self.assertIn("width-extend", ra["patterns"])

        mg_pack = isa.load_pack("mips-gcc")
        mg_diff = json.dumps({
            "instructions": [
                {"left": "sll $v0, $a0, 3", "right": "mult $a0, $a1", "diff_kind": "replace"},
                {"left": "jr $ra", "right": "mflo $v0", "diff_kind": "replace"},
            ]
        })
        rm = diff.analyse_diff(mg_diff, mg_pack)
        self.assertIn("hi-lo-mul", rm["symptoms"])

        xg_pack = isa.load_pack("x64-gcc")
        xg_diff = json.dumps({
            "instructions": [
                {"left": "push rbp", "right": "sub rsp, 0x10", "diff_kind": "replace"},
                {"left": "mov dword ptr [rsp-4], edi", "right": "mov dword ptr [rsp+4], edi", "diff_kind": "replace"},
            ]
        })
        rx = diff.analyse_diff(xg_diff, xg_pack)
        self.assertIn("rbp-frame", rx["symptoms"])
        self.assertIn("red-zone", rx["symptoms"])

        # Regression: matching `ret 0` on both sides must NOT false-positive calling-conv,
        # while word ptr vs dword ptr + load moved across call must fire width-extend & load-order.
        x86_pack = isa.load_pack("x86-msvc")
        x86_txt = "\n".join([
            "--- target",
            "+++ candidate",
            "-cmp word ptr [esi+240], 0",
            "-mov esi, dword ptr [esi]",
            "-call Release",
            "-ret 0",
            "+cmp dword ptr [esi+240], 0",
            "+call Release",
            "+mov esi, dword ptr [esi]",
            "+ret 0",
        ])
        r86 = diff.analyse_diff(x86_txt, x86_pack)
        self.assertNotIn("calling-conv", r86["symptoms"])
        self.assertIn("load-order", r86["symptoms"])
        self.assertIn("width-extend", r86["patterns"])

    def test_aarch64_sh4_and_m68k_isa_packs(self):
        # AArch64 (Nintendo Switch / ARM64)
        a64 = isa.load_pack("aarch64-gcc")
        r_a64 = diff.analyse_diff(
            "--- target\n+++ cand\n-stp x29, x30, [sp, #-16]!\n-mov x29, sp\n-csel w0, w1, w2, gt\n-fmadd s0, s1, s2, s3\n+fmul s0, s1, s2\n+fadd s0, s0, s3\n",
            a64,
        )
        self.assertIn("stp-ldp-frame", r_a64["symptoms"])
        self.assertIn("csel-vs-branch", r_a64["symptoms"])
        self.assertIn("simd-neon", r_a64["patterns"])

        # SuperH SH-4 (Sega Dreamcast)
        sh4 = isa.load_pack("sh4-gcc")
        r_sh4 = diff.analyse_diff(
            "--- target\n+++ cand\n-extu.b r4, r0\n-fmac fr0, fr5, fr6\n-bf/s 10\n-nop\n+exts.b r4, r0\n+fmul fr5, fr6\n+fadd fr0, fr6\n",
            sh4,
        )
        self.assertIn("delay-slot", r_sh4["symptoms"])
        self.assertIn("width-extend", r_sh4["patterns"])
        self.assertIn("fpu-fpscr", r_sh4["patterns"])

        # Motorola 68000 (Sega Mega Drive / Genesis)
        m68k = isa.load_pack("m68k-gcc")
        r_m68k = diff.analyse_diff(
            "--- target\n+++ cand\n-linkw %fp,#0\n-asrl #2,%d0\n-extl %d0\n-unlk %fp\n+lsrl #2,%d0\n",
            m68k,
        )
        self.assertIn("link-frame", r_m68k["symptoms"])
        self.assertIn("shift-mul", r_m68k["patterns"])
        self.assertIn("width-extend", r_m68k["patterns"])


if __name__ == "__main__":
    unittest.main()
