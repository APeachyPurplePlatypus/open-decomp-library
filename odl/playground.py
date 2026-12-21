"""Clean-room Interactive A/B Compiler Playground engine.

Handles strictly clean-room A/B compiler experiments routed over the air-gapped `/spool`
farm: curated presets for all 16 live compilers, SHA-256 compile cache keys, aligned
side-by-side assembly diffing, automatic ISA symptom/pattern detection, and one-click
assertion synthesis for promoting experiments into verified ODL claims.

SECURITY INVARIANT: Zero network imports, zero compiler execution here; all compilation
runs strictly inside air-gapped `odl-compiler` / `odl-compiler-win` containers.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
from typing import Any

from . import diff as diffm, guard, isa as isam, probe as probem

PLAYGROUND_MAX_SOURCE = 4096
PLAYGROUND_MAX_INSTRUCTIONS = 200

TOOLCHAIN_ISA_MAP: dict[str, str] = {
    "x64/msvc-17.00": "x64-msvc",
    "x64/msvc": "x64-msvc",
    "x86/msvc-17.00": "x86-msvc",
    "x86/msvc-2008-sp1": "x86-msvc",
    "x86/msvc-15.00": "x86-msvc",
    "x86/msvc-2005": "x86-msvc",
    "x86/msvc-14.00": "x86-msvc",
    "x86/msvc-2003": "x86-msvc",
    "x86/msvc-13.10": "x86-msvc",
    "x86/msvc-6.0": "x86-msvc",
    "x86/msvc-12.00": "x86-msvc",
    "x86/mingw-gcc": "x86-msvc",
    "ppc/mwcc-1.2.5n": "ppc-mwcc",
    "ppc/mwcc-2.4.7": "ppc-mwcc",
    "ppc/mwcc-wii-1.7": "ppc-mwcc",
    "ppc/mwcc-4.3": "ppc-mwcc",
    "ppc/mwcc": "ppc-mwcc",
    "ppc/msvc-x360": "ppc-mwcc",
    "ppc/msvc-16.00": "ppc-mwcc",
    "x360/msvc-16.00": "ppc-mwcc",
    "ppc/msvc-x360-14.00": "ppc-mwcc",
    "x360/msvc-14.00": "ppc-mwcc",
    "mips/ido-5.3": "mips-ido",
    "mips/ido": "mips-ido",
    "arm/gcc": "arm-gcc",
    "arm/agbcc": "arm-gcc",
    "aarch64/clang": "aarch64-gcc",
    "aarch64/gcc": "aarch64-gcc",
    "mips/gcc": "mips-gcc",
    "mips/ee-gcc": "mips-gcc",
    "sh4/gcc": "sh4-gcc",
    "m68k/gcc": "m68k-gcc",
    "x64/gcc": "x64-gcc",
    "x64/clang": "x64-gcc",
}

TOOLCHAIN_ALIASES: dict[str, str] = {
    "x86/msvc-13.10": "x86/msvc-2003",
    "x86/msvc-14.00": "x86/msvc-2005",
    "x86/msvc-15.00": "x86/msvc-2008-sp1",
    "x86/msvc-12.00": "x86/msvc-6.0",
    "ppc/mwcc-4.3": "ppc/mwcc-wii-1.7",
    "ppc/mwcc-wii": "ppc/mwcc-wii-1.7",
    "ppc/mwcc-2.3.3": "ppc/mwcc-1.2.5n",
    "x360/msvc-16.00": "ppc/msvc-x360",
    "ppc/msvc-16.00": "ppc/msvc-x360",
    "x360/msvc-14.00": "ppc/msvc-x360-14.00",
}

# Verified clean-room starter presets covering all 20 live air-gapped compilers on the Pi 5 farm
PLAYGROUND_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "toolchain": "x64/msvc-17.00",
        "label": "MSVC 2012 x64 (Fallout 4)",
        "group": "Windows MSVC",
        "isa": "x64-msvc",
        "sections": ["x64/msvc-17.00", "x64/msvc"],
        "symbol": "probe_fn",
        "flags": "/O2 /GS- /GR /fp:fast",
        "flags_b": "/O2 /GS- /GR /fp:fast",
        "summary": "Signed x / 4 emits cdq/sar bias sequence whereas unsigned x / 4 emits a single shr.",
        "source_a": "int probe_fn(int x) {\n    return x / 4;\n}\n",
        "source_b": "unsigned int probe_fn(unsigned int x) {\n    return x / 4;\n}\n",
    },
    {
        "toolchain": "x86/msvc-17.00",
        "label": "MSVC 2012 x86 (c2.dll)",
        "group": "Windows MSVC",
        "isa": "x86-msvc",
        "sections": ["x86/msvc-17.00", "x86/msvc"],
        "symbol": "probe_fn",
        "flags": "/O2 /GS- /Oy",
        "flags_b": "/O2 /GS- /Oy-",
        "summary": "/Oy omits the ebp frame pointer whereas /Oy- emits push ebp; mov ebp, esp.",
        "source_a": "extern int ext_call(int x);\nint probe_fn(int x) {\n    return ext_call(x + 1) + 2;\n}\n",
        "source_b": "",
    },
    {
        "toolchain": "x86/msvc-2008-sp1",
        "label": "MSVC 2008 SP1 (Spore / FNV)",
        "group": "Windows MSVC",
        "isa": "x86-msvc",
        "sections": ["x86/msvc-2008-sp1", "x86/msvc"],
        "symbol": "probe_fn",
        "flags": "/O2 /GS- /Oy /fp:fast",
        "flags_b": "/O2 /GS- /Oy /fp:precise",
        "summary": "/fp:fast folds chained float multiplies into one fmul while /fp:precise keeps two.",
        "source_a": "float probe_fn(float x) {\n    return x * 2.0f * 3.0f;\n}\n",
        "source_b": "",
    },
    {
        "toolchain": "x86/msvc-2005",
        "label": "MSVC 2005 SP1 (Fallout 3 / NWN2)",
        "group": "Windows MSVC",
        "isa": "x86-msvc",
        "sections": ["x86/msvc-2005", "x86/msvc"],
        "symbol": "probe_fn",
        "flags": "/O2 /GS- /Oy",
        "flags_b": "/O2 /GS- /Oy /arch:SSE2",
        "summary": "Default x87 fld/fmul/fadd vs /arch:SSE2 scalar mulss/addss on MSVC 2005.",
        "source_a": "float probe_fn(float a, float b) {\n    return a * b + 1.0f;\n}\n",
        "source_b": "",
    },
    {
        "toolchain": "x86/msvc-2003",
        "label": "VC .NET 2003 (Oblivion / RW4)",
        "group": "Windows MSVC",
        "isa": "x86-msvc",
        "sections": ["x86/msvc-2003", "x86/msvc"],
        "symbol": "probe_fn",
        "flags": "/O2 /GS- /Oy /arch:SSE",
        "flags_b": "/O2 /GS- /Oy",
        "summary": "/arch:SSE emits scalar mulss into float* out while default uses x87 fld/fmul.",
        "source_a": "void probe_fn(float* out, float a, float b) {\n    *out = a * b;\n}\n",
        "source_b": "",
    },
    {
        "toolchain": "x86/mingw-gcc",
        "label": "MinGW Win32 x86 GCC",
        "group": "Windows GCC",
        "isa": "x86-msvc",
        "sections": ["x86/mingw-gcc", "x86/msvc"],
        "symbol": "probe_fn",
        "flags": "-O2 -fno-omit-frame-pointer",
        "flags_b": "-O2 -fomit-frame-pointer",
        "summary": "-fno-omit-frame-pointer emits push ebp / mov ebp, esp on Win32 MinGW.",
        "source_a": "extern int ext_fn(int x);\nint probe_fn(int x) {\n    return ext_fn(x + 1) + 2;\n}\n",
        "source_b": "",
    },
    {
        "toolchain": "ppc/mwcc-1.2.5n",
        "label": "CodeWarrior GC 1.2.5n (Melee / Pikmin)",
        "group": "Console",
        "isa": "ppc-mwcc",
        "sections": ["ppc/mwcc-1.2.5n"],
        "symbol": "probe_fn",
        "flags": "-O4,p -fp hard",
        "flags_b": "-O4,p -fp hard",
        "summary": "Signed x / 4 emits srawi + addze whereas unsigned x / 4 emits rlwinm on GC MWCC 1.2.5n.",
        "source_a": "int probe_fn(int x) {\n    return x / 4;\n}\n",
        "source_b": "unsigned int probe_fn(unsigned int x) {\n    return x / 4;\n}\n",
    },
    {
        "toolchain": "ppc/mwcc-2.4.7",
        "label": "CodeWarrior PPC 2.4.7 (GameCube)",
        "group": "Console",
        "isa": "ppc-mwcc",
        "sections": ["ppc/mwcc-2.4.7"],
        "symbol": "probe_fn",
        "flags": "-O4,p -fp hard -fp_contract on",
        "flags_b": "-O4,p -fp hard -fp_contract off",
        "summary": "-fp_contract on fuses fmadds while -fp_contract off emits fmuls + fadds.",
        "source_a": "float probe_fn(float a, float b, float c) {\n    return a * b + c;\n}\n",
        "source_b": "",
    },
    {
        "toolchain": "ppc/mwcc-wii-1.7",
        "label": "CodeWarrior Wii 1.7 (Mario Galaxy / MKWii)",
        "group": "Console",
        "isa": "ppc-mwcc",
        "sections": ["ppc/mwcc-wii-1.7"],
        "symbol": "probe_fn",
        "flags": "-O4,p -fp hard -fp_contract on",
        "flags_b": "-O4,p -fp hard -fp_contract off",
        "summary": "-fp_contract on fuses fmadds while -fp_contract off keeps separate fmuls + fadds on Wii MWCC 1.7.",
        "source_a": "float probe_fn(float a, float b, float c) {\n    return a * b + c;\n}\n",
        "source_b": "",
    },
    {
        "toolchain": "ppc/msvc-x360",
        "label": "Xbox 360 Xenon MSVC 16.00 (F3 / FNV / Halo)",
        "group": "Console",
        "isa": "ppc-mwcc",
        "sections": ["ppc/msvc-x360"],
        "symbol": "probe_fn",
        "flags": "/O2 /fp:fast",
        "flags_b": "/O2 /fp:precise",
        "summary": "/fp:fast fuses a*b+c into a single fmadds while /fp:precise emits separate fmuls + fadds on Xenon MSVC 16.00.",
        "source_a": "float probe_fn(float a, float b, float c) {\n    return a * b + c;\n}\n",
        "source_b": "",
    },
    {
        "toolchain": "ppc/msvc-x360-14.00",
        "label": "Xbox 360 Xenon MSVC 14.00 (Oblivion X360)",
        "group": "Console",
        "isa": "ppc-mwcc",
        "sections": ["ppc/msvc-x360-14.00"],
        "symbol": "probe_fn",
        "flags": "/O2 /fp:fast",
        "flags_b": "/O2 /fp:precise",
        "summary": "/fp:fast fuses a*b+c into fmadds while /fp:precise emits fmuls + fadds on Launch X360 MSVC 14.00.",
        "source_a": "float probe_fn(float a, float b, float c) {\n    return a * b + c;\n}\n",
        "source_b": "",
    },
    {
        "toolchain": "mips/ido-5.3",
        "label": "SGI IDO 5.3 MIPS (N64)",
        "group": "Console",
        "isa": "mips-ido",
        "sections": ["mips/ido-5.3"],
        "symbol": "probe_fn",
        "flags": "-O2 -mips2 -non_shared",
        "flags_b": "-O2 -mips2 -non_shared",
        "summary": "unsigned char emits lbu while signed char emits lb on SGI IDO 5.3.",
        "source_a": "int probe_fn(const unsigned char* p) {\n    return p[2];\n}\n",
        "source_b": "int probe_fn(const signed char* p) {\n    return p[2];\n}\n",
    },
    {
        "toolchain": "arm/gcc",
        "label": "ARM / Thumb GCC (GBA / NDS)",
        "group": "Console",
        "isa": "arm-gcc",
        "sections": ["arm/gcc"],
        "symbol": "probe_fn",
        "flags": "-O2 -mcpu=arm7tdmi -mthumb",
        "flags_b": "-O2 -mcpu=arm7tdmi -marm",
        "summary": "-mthumb emits 16-bit flag-setting adds/lsls while -marm emits barrel-shifted add.",
        "source_a": "int probe_fn(int x, int y) {\n    return (x << 2) + y;\n}\n",
        "source_b": "",
    },
    {
        "toolchain": "aarch64/clang",
        "label": "AArch64 Clang / LLVM (Switch)",
        "group": "Console",
        "isa": "aarch64-gcc",
        "sections": ["aarch64/clang"],
        "symbol": "probe_fn",
        "flags": "-O2 -fno-omit-frame-pointer",
        "flags_b": "-O2 -fomit-frame-pointer",
        "summary": "-fno-omit-frame-pointer emits stp x29, x30 frame setup on AArch64 Clang.",
        "source_a": "extern int ext_fn(int x);\nint probe_fn(int x) {\n    return ext_fn(x + 1) + 2;\n}\n",
        "source_b": "",
    },
    {
        "toolchain": "aarch64/gcc",
        "label": "AArch64 GCC (ARM64)",
        "group": "Console",
        "isa": "aarch64-gcc",
        "sections": ["aarch64/gcc"],
        "symbol": "probe_fn",
        "flags": "-O2",
        "flags_b": "-O2",
        "summary": "Signed right shift emits asr while unsigned right shift emits lsr on AArch64.",
        "source_a": "int probe_fn(int x) {\n    return x >> 3;\n}\n",
        "source_b": "unsigned int probe_fn(unsigned int x) {\n    return x >> 3;\n}\n",
    },
    {
        "toolchain": "mips/gcc",
        "label": "MIPS32 LE GCC (PS1 / PS2)",
        "group": "Console",
        "isa": "mips-gcc",
        "sections": ["mips/gcc"],
        "symbol": "probe_fn",
        "flags": "-O2 -mno-abicalls -fno-pic",
        "flags_b": "-O2 -mno-abicalls -fno-pic",
        "summary": "Signed right shift emits sra while unsigned right shift emits srl on MIPS32.",
        "source_a": "int probe_fn(int x) {\n    return x >> 3;\n}\n",
        "source_b": "unsigned int probe_fn(unsigned int x) {\n    return x >> 3;\n}\n",
    },
    {
        "toolchain": "sh4/gcc",
        "label": "SuperH SH-4 GCC (Dreamcast)",
        "group": "Console",
        "isa": "sh4-gcc",
        "sections": ["sh4/gcc"],
        "symbol": "probe_fn",
        "flags": "-O2 -m4",
        "flags_b": "-O2 -m4",
        "summary": "Unsigned char widens with extu.b while signed char sign-extends with exts.b.",
        "source_a": "int probe_fn(unsigned char x) {\n    return x + 1;\n}\n",
        "source_b": "int probe_fn(signed char x) {\n    return x + 1;\n}\n",
    },
    {
        "toolchain": "m68k/gcc",
        "label": "Motorola 68000 GCC (Mega Drive)",
        "group": "Console",
        "isa": "m68k-gcc",
        "sections": ["m68k/gcc"],
        "symbol": "probe_fn",
        "flags": "-O2 -m68000 -fno-omit-frame-pointer",
        "flags_b": "-O2 -m68000 -fomit-frame-pointer",
        "summary": "-fno-omit-frame-pointer emits linkw %fp / unlk %fp on M68k.",
        "source_a": "extern int ext_fn(int x);\nint probe_fn(int x) {\n    return ext_fn(x + 1) + 2;\n}\n",
        "source_b": "",
    },
    {
        "toolchain": "x64/gcc",
        "label": "SysV AMD64 GCC",
        "group": "Desktop GCC/Clang",
        "isa": "x64-gcc",
        "sections": ["x64/gcc"],
        "symbol": "probe_fn",
        "flags": "-O2 -fno-omit-frame-pointer",
        "flags_b": "-O2 -fomit-frame-pointer",
        "summary": "-fno-omit-frame-pointer emits push rbp / mov rbp, rsp on x64 GCC.",
        "source_a": "extern int ext_fn(int x);\nint probe_fn(int x) {\n    return ext_fn(x + 1) + 2;\n}\n",
        "source_b": "",
    },
    {
        "toolchain": "x64/clang",
        "label": "SysV AMD64 Clang / LLVM",
        "group": "Desktop GCC/Clang",
        "isa": "x64-gcc",
        "sections": ["x64/clang"],
        "symbol": "probe_fn",
        "flags": "-O2 -ffast-math",
        "flags_b": "-O2 -fno-fast-math",
        "summary": "-ffast-math folds x / 3.0f to mulss while default math emits divss.",
        "source_a": "float probe_fn(float x) {\n    return x / 3.0f;\n}\n",
        "source_b": "",
    },
)

_MNEM_RE = re.compile(r"^\s*(?:lock\s+|rep[a-z]*\s+)?([a-z][a-z0-9._]*)", re.I)


def isa_for_toolchain(toolchain: str) -> str:
    low = (toolchain or "").strip().lower()
    if low in TOOLCHAIN_ISA_MAP:
        return TOOLCHAIN_ISA_MAP[low]
    if low.startswith("x64/msvc"):
        return "x64-msvc"
    if low.startswith("x86/"):
        return "x86-msvc"
    if low.startswith("ppc/"):
        return "ppc-mwcc"
    if low.startswith("mips/ido"):
        return "mips-ido"
    if low.startswith("mips/"):
        return "mips-gcc"
    if low.startswith("aarch64/"):
        return "aarch64-gcc"
    if low.startswith("arm/"):
        return "arm-gcc"
    if low.startswith("sh4/"):
        return "sh4-gcc"
    if low.startswith("m68k/"):
        return "m68k-gcc"
    if low.startswith("x64/"):
        return "x64-gcc"
    return "base"


def validate_playground_request(data: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a clean-room Playground A/B compile request."""
    if not isinstance(data, dict):
        raise ValueError("request must be a JSON object")

    raw_tc = str(data.get("toolchain") or "").strip().lower()
    toolchain = TOOLCHAIN_ALIASES.get(raw_tc, raw_tc)
    if not toolchain or len(toolchain) > 64 or not re.match(r"^[a-z0-9][a-z0-9._/-]{1,63}$", toolchain):
        raise ValueError("invalid or missing toolchain slug")

    symbol = str(data.get("symbol") or "probe_fn").strip()
    lang = str(data.get("lang") or "").strip().lower()
    if lang not in ("", "c", "cpp"):
        raise ValueError("lang must be '', 'c', or 'cpp'")

    flags = str(data.get("flags") or "").strip()
    flags_b = str(data.get("flags_b") or "").strip() or flags
    source_a = str(data.get("source_a") or "")
    source_b_raw = str(data.get("source_b") or "")
    source_b = source_b_raw if source_b_raw.strip() else source_a

    if not source_a.strip():
        raise ValueError("source_a must not be empty")
    if len(source_a.encode("utf-8")) > PLAYGROUND_MAX_SOURCE:
        raise ValueError(f"source_a exceeds playground limit ({PLAYGROUND_MAX_SOURCE} bytes)")
    if len(source_b.encode("utf-8")) > PLAYGROUND_MAX_SOURCE:
        raise ValueError(f"source_b exceeds playground limit ({PLAYGROUND_MAX_SOURCE} bytes)")

    # Clean-room content guard (blocks secrets, hex dumps, pasted retail disassembly)
    for fname, val in (
        ("symbol", symbol),
        ("flags", flags),
        ("flags_b", flags_b),
        ("source_a", source_a),
        ("source_b", source_b),
    ):
        guard.check_content(val, field=fname)

    probe_payload: dict[str, Any] = {
        "toolchain": toolchain,
        "symbol": symbol,
        "flags": flags,
        "flags_b": flags_b,
        "source_a": source_a,
        "source_b": source_b,
    }
    if lang:
        probe_payload["lang"] = lang

    # Strict compiler sandbox validation (allowlisted headers, flags, symbol)
    probem.validate_probe_sandbox(probe_payload)

    isa_req = str(data.get("isa") or "").strip().lower()
    isa_id = isa_req if (isa_req and isa_req in isam.list_packs()) else isa_for_toolchain(toolchain)

    canon = json.dumps(probe_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    cache_key = hashlib.sha256(canon).hexdigest()[:32]
    return {
        "toolchain": toolchain,
        "isa_pack": isa_id,
        "symbol": symbol,
        "cache_key": cache_key,
        "probe": probe_payload,
    }


def align_asm_diff(a_insns: list[str], b_insns: list[str]) -> dict[str, Any]:
    """Compute a side-by-side aligned A vs B instruction diff using difflib."""
    rows: list[dict[str, Any]] = []
    sm = difflib.SequenceMatcher(None, a_insns, b_insns, autojunk=False)
    same_n = 0
    diff_n = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                rows.append({"kind": "same", "ai": i1 + k + 1, "a": a_insns[i1 + k], "bi": j1 + k + 1, "b": b_insns[j1 + k]})
                same_n += 1
        elif tag == "replace":
            span = max(i2 - i1, j2 - j1)
            for k in range(span):
                ai = (i1 + k + 1) if (i1 + k < i2) else None
                bi = (j1 + k + 1) if (j1 + k < j2) else None
                la = a_insns[i1 + k] if ai is not None else ""
                lb = b_insns[j1 + k] if bi is not None else ""
                kind = "changed" if (ai is not None and bi is not None) else ("only_a" if ai is not None else "only_b")
                rows.append({"kind": kind, "ai": ai, "a": la, "bi": bi, "b": lb})
                diff_n += 1
        elif tag == "delete":
            for k in range(i1, i2):
                rows.append({"kind": "only_a", "ai": k + 1, "a": a_insns[k], "bi": None, "b": ""})
                diff_n += 1
        elif tag == "insert":
            for k in range(j1, j2):
                rows.append({"kind": "only_b", "ai": None, "a": "", "bi": k + 1, "b": b_insns[k]})
                diff_n += 1
    return {"rows": rows, "same_rows": same_n, "diff_rows": diff_n}


def _extract_mnemonics(insns: list[str]) -> list[str]:
    out: list[str] = []
    for ln in insns:
        m = _MNEM_RE.match(ln)
        if m:
            tok = m.group(1).lower()
            if tok not in out:
                out.append(tok)
    return out


def suggest_assertions(a_insns: list[str], b_insns: list[str]) -> dict[str, list[str]]:
    """Suggest crisp clean-room probe regex assertions from A-vs-B mnemonic differences."""
    if not a_insns or not b_insns or a_insns == b_insns:
        return {"a_contains": [], "b_contains": [], "a_absent": [], "b_absent": []}
    ma = _extract_mnemonics(a_insns)
    mb = _extract_mnemonics(b_insns)
    set_a, set_b = set(ma), set(mb)
    only_a = [m for m in ma if m not in set_b]
    only_b = [m for m in mb if m not in set_a]

    def _rx(mnem: str) -> str:
        esc = re.escape(mnem)
        return rf"\b{esc}\b" if re.match(r"^[a-z0-9_]+$", mnem) else esc

    a_has = [_rx(m) for m in only_a[:2]]
    b_has = [_rx(m) for m in only_b[:2]]
    a_lacks = [_rx(m) for m in only_b[:1]] if only_b else []
    b_lacks = [_rx(m) for m in only_a[:1]] if only_a else []
    return {
        "a_contains": a_has,
        "b_contains": b_has,
        "a_absent": a_lacks,
        "b_absent": b_lacks,
    }


def analyze_playground_asm(isa_id: str, a_insns: list[str], b_insns: list[str]) -> dict[str, Any]:
    """Run local zero-leak ISA symptom/pattern detection on the compiled A-vs-B diff."""
    if not a_insns and not b_insns:
        return {"symptoms": [], "patterns": [], "reasons": []}
    try:
        pack = isam.load_pack(isa_id)
    except FileNotFoundError:
        pack = isam.load_pack("base")
    diff_lines = ["--- side_a", "+++ side_b"]
    diff_lines.extend(f"- {ln}" for ln in a_insns)
    diff_lines.extend(f"+ {ln}" for ln in b_insns)
    feats = diffm.analyse_diff("\n".join(diff_lines), pack)
    reasons = [f"{k}: {v}" for k, v in (feats.get("symptom_reasons") or {}).items()]
    reasons.extend(f"{k}: {v}" for k, v in (feats.get("pattern_reasons") or {}).items())
    return {
        "symptoms": list(feats.get("symptoms") or []),
        "patterns": list(feats.get("patterns") or []),
        "reasons": reasons[:8],
    }
