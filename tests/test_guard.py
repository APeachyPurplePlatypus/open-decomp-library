"""Tests for clean-room and secret seatbelts (odl.guard)."""
import unittest

from odl import guard


class GuardTests(unittest.TestCase):
    def test_allows_clean_room_prose_and_cpp(self):
        guard.check_content("Use a static bool helper to preserve a top-tested loop.", "title")
        guard.check_content("int add(int a, int b) { return a + b; }", "source_a")
        guard.check_words_only("Tried splitting the temporary and reordering member stores; still swaps ebx/esi.", "tried")

    def test_refuses_secrets(self):
        for tok in (
            "ghp_abcdefghijklmnopqrstuvwxyz123456",
            "github_pat_1234567890abcdefghijklmno",
            "sk-1234567890abcdefghijklmnop",
            "odl_12345678_abcdefghijklmnopqrstuvwxyz",
            "f4b_12345678_abcdefghijklmnopqrstuvwxyz",
            "AKIAIOSFODNN7EXAMPLE",
            "-----BEGIN RSA PRIVATE KEY-----",
        ):
            with self.assertRaises(guard.GuardRefusal):
                guard.check_content(f"key is {tok}", "body")

    def test_refuses_raw_byte_dumps_and_listings(self):
        hex_run = " ".join(f"{i:02x}" for i in range(40))
        with self.assertRaises(guard.GuardRefusal):
            guard.check_content(hex_run, "body")
        esc_run = "".join(f"\\x{i:02x}" for i in range(30))
        with self.assertRaises(guard.GuardRefusal):
            guard.check_content(esc_run, "body")
        listing = "\n".join([
            "0x14001000 48 89 5c 24 08 mov qword ptr [rsp+8], rbx",
            "0x14001005 57             push rdi",
            "0x14001006 48 83 ec 20    sub rsp, 0x20",
            "0x1400100a 48 8b f9       mov rdi, rcx",
        ])
        with self.assertRaises(guard.GuardRefusal):
            guard.check_content(listing, "body")

    def test_words_only_refuses_code_blocks_and_asm_lines(self):
        with self.assertRaises(guard.GuardRefusal):
            guard.check_words_only("Tried:\n```cpp\nint x = 1;\n```", "what_tried")
        asm_lines = "\n".join([
            "mov eax, dword ptr [ebp+8]",
            "fld dword ptr [ebp+12]",
            "fstp dword ptr [ecx+4]",
        ])
        with self.assertRaises(guard.GuardRefusal):
            guard.check_words_only(asm_lines, "what_tried")


if __name__ == "__main__":
    unittest.main()
