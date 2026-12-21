"""Clean-room and secret seatbelts shared by CLI, local diff tools, and server endpoints.

Never transmit or store API keys, raw binary byte dumps, or disassembly listings.
"""
import re

SECRET_PATTERNS = (
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\b(?:f4b|odl)_[A-Za-z0-9]{8}_[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)

HEX_DUMP = re.compile(r"(?:\b[0-9A-Fa-f]{2}[ ,]){32,}")
BYTE_STRING = re.compile(r"(?:\\x[0-9A-Fa-f]{2}){24,}")

# Disassembly listing rows with addresses + raw instruction bytes + mnemonic across x86/x64/PPC/MIPS/ARM
LISTING_ROW = re.compile(
    r"^\s*(?:0x)?[0-9A-Fa-f]{6,16}h?:?\s+(?:[0-9A-Fa-f]{2}\s+){1,15}[a-z][a-z0-9.]{1,10}\b",
    re.M,
)

# Bare instruction lines (for words-only fields like tried_notes)
ASM_LINE = re.compile(
    r"^\s*(?:[+-]\s*)?(?:mov[a-z0-9]*|lea|call|jmp|j[a-z]{1,3}|cmp|test|push|pop|add|sub|xor|imul|"
    r"fld|fstp?|faddp?|fmulp?|fcomip?|stw|lwz|mr|blr|b[a-z]{1,4}|rlwinm|lis|ori|addiu|sw|lw|jal|jr|ldr|str|adrp)\s+"
    r"(?:(?:[a-z]+ ptr\s+)?\[|r\d+|e?[a-d]x|[xy]mm\d+|\$[a-z0-9]+|st\(\d\))",
    re.I | re.M,
)


class GuardRefusal(ValueError):
    """Raised when text violates the clean-room or secret seatbelt."""


def check_content(text, field="text"):
    """Refuse keys/tokens, raw hex/byte runs, and disassembly listings (allows clean-room C/C++ prose)."""
    if not text:
        return
    s = str(text)
    for pat in SECRET_PATTERNS:
        if pat.search(s):
            raise GuardRefusal(f"{field} looks like it contains a key or secret token; never share keys.")
    if HEX_DUMP.search(s) or BYTE_STRING.search(s):
        raise GuardRefusal(f"{field} looks like a run of raw bytes; never share binary bytes.")
    if len(LISTING_ROW.findall(s)) >= 4:
        raise GuardRefusal(f"{field} looks like a disassembly listing; describe the shape in words or clean-room C++.")


def check_words_only(text, field="text"):
    """Stricter guard for prose-only fields (such as tried notes): refuses code blocks and instruction runs too."""
    check_content(text, field)
    if not text:
        return
    s = str(text)
    if "```" in s:
        raise GuardRefusal(f"{field} must be words only (no fenced code blocks).")
    if len(ASM_LINE.findall(s)) >= 3 or re.search(r"(?:^|\s)(?:[0-9A-Fa-f]{2}\s+){4,}[a-z][a-z0-9.]{1,10}\b", s, re.I):
        raise GuardRefusal(f"{field} must be words only (looks like assembly lines).")
