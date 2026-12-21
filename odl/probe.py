"""Clean-room synthetic compiler probe schema, ASM extractor, and verifier.

A synthetic probe proves a compiler codegen rule using two tiny, self-contained, clean-room
C/C++ sources (or two flag sets on one source) compiled directly against the target compiler.
No copyrighted game binaries or listings are ever needed or allowed.
"""
from __future__ import annotations

import dataclasses
import json
import os
import pathlib
import re
import shlex
import subprocess
import tempfile
from typing import Any

from . import guard, isa as isam, toolchains as tcm

SCHEMA_ID = "odl.probe.v1"
MAX_SOURCE_BYTES = 16 * 1024
COMPILE_TIMEOUT = 30

# MSVC MASM listing parser (/FA)
_MSVC_PROC = re.compile(r"^([^\s;]+)\s+PROC\b")
_MSVC_ENDP = re.compile(r"^([^\s;]+)\s+ENDP\b")
_MSVC_LABEL = re.compile(r"^\$[A-Za-z0-9_@?]+:")
_MSVC_DIRECTIVE = re.compile(
    r"^(?:PUBLIC|EXTRN|INCLUDELIB|TITLE|include|\.model|\.[3456]86|(?:\.xmm)|_TEXT|CONST|_DATA|_BSS|"
    r"pdata|xdata|voltbl|END|ALIGN|NPAD|ORG|SEGMENT|ENDS|FLAT|ASSUME|OPTION|;)\b",
    re.I,
)
_MSVC_DATA = re.compile(r"^(?:DB|DW|DD|DQ|REAL4|REAL8|BYTE|WORD|DWORD|QWORD)\b", re.I)

# GCC/Clang -S parser
_GNU_LABEL = re.compile(r"^([A-Za-z_.$][A-Za-z0-9_.$@]*):\s*$")
# GNU objdump / llvm-objdump `-d -r` parser
_OBJDUMP_FUNC = re.compile(r"^[0-9a-fA-F]+\s+<([^>]+)>:\s*$")
_OBJDUMP_INSN = re.compile(
    r"^\s*[0-9a-fA-F]+:\s+(?:[0-9a-fA-F]{2}(?:\s+[0-9a-fA-F]{2})*|[0-9a-fA-F]{4}(?:\s+[0-9a-fA-F]{4})*|[0-9a-fA-F]{8})\s+([a-zA-Z_.].+?)\s*$"
)
_OBJDUMP_RELOC = re.compile(r"^\s*[0-9a-fA-F]+:\s+(R_[A-Z0-9_]+)\s+(.+?)\s*$")
# CodeWarrior PowerPC (`mwcceppc -S` / `-dis`) parser
_MWCC_FUNC = re.compile(r"^(?:Hunk:\s+Kind=HUNK_GLOBAL_CODE\s+Name=\"([^\"]+)\"|([A-Za-z_.$][A-Za-z0-9_.$@]*):)\s*$")
_MWCC_DIS_INSN = re.compile(r"^[0-9a-fA-F]{8}:\s+[0-9a-fA-F]{8}\s+(.+?)\s*$")


class ProbeError(ValueError):
    """Raised when a synthetic probe JSON fails schema or clean-room validation."""


@dataclasses.dataclass
class CompiledAsm:
    symbol: str
    instructions: list[str]
    raw_listing: str
    full_text: str


@dataclasses.dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str


@dataclasses.dataclass
class ProbeRun:
    ok: bool
    probe_id: str
    title: str
    toolchain: str
    compiler_version: str
    symbol: str
    asm_differs: bool
    a_instructions: list[str]
    b_instructions: list[str]
    checks: list[CheckResult]
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "probe_id": self.probe_id,
            "title": self.title,
            "toolchain": self.toolchain,
            "compiler_version": self.compiler_version,
            "symbol": self.symbol,
            "asm_differs": self.asm_differs,
            "a_count": len(self.a_instructions),
            "b_count": len(self.b_instructions),
            "checks": [dataclasses.asdict(c) for c in self.checks],
            "error": self.error,
        }


def validate_probe_doc(doc: dict[str, Any]) -> dict[str, Any]:
    """Validate probe schema, controlled A/B contrast, ISA vocabulary, and clean-room seatbelts."""
    if not isinstance(doc, dict):
        raise ProbeError("probe document must be a JSON object")
    if doc.get("schema") != SCHEMA_ID:
        raise ProbeError(f"unsupported schema {doc.get('schema')!r}; expected {SCHEMA_ID!r}")
    if doc.get("mode") != "synthetic":
        raise ProbeError("only mode='synthetic' probes are verified by the synthetic probe runner")

    for req in ("id", "title", "isa", "probe"):
        if not doc.get(req):
            raise ProbeError(f"missing required top-level field {req!r}")

    isa_pack = isam.load_pack(doc["isa"])
    valid_syms = set(isa_pack.symptom_ids)
    valid_pats = set(isa_pack.pattern_ids)
    for s in doc.get("symptoms") or []:
        if s not in valid_syms:
            raise ProbeError(f"symptom {s!r} is not in ISA pack {isa_pack.id!r}")
    for p in doc.get("patterns") or []:
        if p not in valid_pats:
            raise ProbeError(f"pattern {p!r} is not in ISA pack {isa_pack.id!r}")

    pr = doc["probe"]
    if not isinstance(pr, dict):
        raise ProbeError("'probe' must be an object")
    for req in ("toolchain", "flags", "symbol", "source_a", "expect"):
        if not pr.get(req):
            raise ProbeError(f"probe missing required field {req!r}")

    src_a = str(pr["source_a"])
    src_b = str(pr.get("source_b") if pr.get("source_b") is not None else src_a)
    flags_a = str(pr["flags"]).strip()
    flags_b = str(pr.get("flags_b") or flags_a).strip()

    if len(src_a.encode("utf-8")) > MAX_SOURCE_BYTES or len(src_b.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise ProbeError(f"probe sources must be at most {MAX_SOURCE_BYTES} bytes each")
    if src_a.strip() == src_b.strip() and flags_a == flags_b:
        raise ProbeError("probe A and B must differ in either source or compiler flags")

    # Clean-room & secret guard on every prose and source field
    for field, val in (
        ("title", doc.get("title")),
        ("fix", doc.get("fix")),
        ("notes", doc.get("notes")),
        ("source_a", src_a),
        ("source_b", src_b),
        ("expect.summary", (pr.get("expect") or {}).get("summary")),
    ):
        try:
            guard.check_content(val, field)
        except guard.GuardRefusal as e:
            raise ProbeError(str(e)) from e

    expect = pr["expect"]
    if not isinstance(expect, dict):
        raise ProbeError("probe.expect must be an object")
    return doc


def _symbol_matches(proc_name: str, wanted: str) -> bool:
    """Match plain C names, x86 `_name` / `@name@N`, and MSVC C++ mangled `?name@@...`."""
    p = proc_name.strip()
    w = wanted.strip()
    if p == w or p == "_" + w or p.startswith("@" + w + "@") or p.startswith("_" + w + "@"):
        return True
    if p.startswith("?"):
        # e.g. ?skip_empty@@... or ?foo@Bar@@...
        head = p[1:].split("@@", 1)[0]
        parts = head.split("@")
        if parts and parts[0] == w:
            return True
        if "::" in w:
            w_parts = list(reversed(w.split("::")))
            if parts[:len(w_parts)] == w_parts:
                return True
    return False


def extract_msvc_proc(asm_text: str, symbol: str) -> CompiledAsm:
    """Extract normalized instructions for `symbol` from an MSVC `/FA` listing."""
    lines = asm_text.replace("\r\n", "\n").splitlines()
    in_proc = False
    found_name = ""
    raw_block: list[str] = []
    instrs: list[str] = []

    for raw in lines:
        stripped = raw.strip()
        if not in_proc:
            m = _MSVC_PROC.match(stripped)
            if m and _symbol_matches(m.group(1), symbol):
                in_proc = True
                found_name = m.group(1)
                raw_block.append(raw)
            continue

        raw_block.append(raw)
        em = _MSVC_ENDP.match(stripped)
        if em or re.match(r"^_TEXT\s+ENDS\b", stripped, re.I):
            break

        # Strip comments
        code = raw.split(";", 1)[0].strip()
        if not code:
            continue
        if _MSVC_LABEL.match(code) or code.endswith(":"):
            continue
        if _MSVC_DIRECTIVE.match(code) or _MSVC_DATA.match(code):
            continue
        if "=" in code and not re.match(r"^[a-z]+\s+", code, re.I):
            continue
        norm = re.sub(r"\s+", " ", code).strip().lower()
        norm = re.sub(r",\s*", ", ", norm)
        instrs.append(norm)

    if not found_name:
        available = [m.group(1) for ln in lines if (m := _MSVC_PROC.match(ln.strip()))]
        raise ProbeError(f"symbol {symbol!r} not found in MSVC /FA listing (found: {available[:10]})")

    return CompiledAsm(found_name, instrs, "\n".join(raw_block), asm_text)


def extract_gnu_proc(asm_text: str, symbol: str) -> CompiledAsm:
    """Extract normalized instructions for `symbol` from a GCC/Clang `-S` listing."""
    lines = asm_text.replace("\r\n", "\n").splitlines()
    in_proc = False
    found_name = ""
    raw_block: list[str] = []
    instrs: list[str] = []

    for raw in lines:
        stripped = raw.strip()
        if not in_proc:
            m = _GNU_LABEL.match(stripped)
            if m and (_symbol_matches(m.group(1), symbol) or symbol in m.group(1)):
                in_proc = True
                found_name = m.group(1)
                raw_block.append(raw)
            continue

        if stripped.startswith(".cfi_endproc") or stripped.startswith(".size "):
            raw_block.append(raw)
            break
        if _GNU_LABEL.match(stripped) and not stripped.startswith("."):
            break
        raw_block.append(raw)
        code = stripped.split("#", 1)[0].split("//", 1)[0].strip()
        if not code or code.startswith(".") or code.endswith(":"):
            continue
        norm = re.sub(r"\s+", " ", code).strip().lower()
        norm = re.sub(r",\s*", ", ", norm)
        instrs.append(norm)

    if not found_name:
        raise ProbeError(f"symbol {symbol!r} not found in GNU/Clang assembly listing")

    return CompiledAsm(found_name, instrs, "\n".join(raw_block), asm_text)


def extract_objdump_proc(asm_text: str, symbol: str) -> CompiledAsm:
    """Extract normalized instructions for `symbol` from GNU `objdump -d -r` or `llvm-objdump -d -r`."""
    lines = asm_text.replace("\r\n", "\n").splitlines()
    in_proc = False
    found_name = ""
    raw_block: list[str] = []
    instrs: list[str] = []

    for raw in lines:
        fm = _OBJDUMP_FUNC.match(raw.strip())
        if fm:
            if in_proc:
                break
            if _symbol_matches(fm.group(1), symbol) or symbol in fm.group(1):
                in_proc = True
                found_name = fm.group(1)
                raw_block.append(raw)
            continue
        if not in_proc:
            continue
        if not raw.strip():
            continue
        raw_block.append(raw)
        rm = _OBJDUMP_RELOC.match(raw)
        if rm and instrs:
            rtype, target = rm.group(1).upper(), rm.group(2).strip()
            if "SDA21" in rtype and "@sda21(r2)" not in instrs[-1]:
                instrs[-1] = f"{instrs[-1]} {target}@sda21(r2)".strip()
            elif "GPREL" in rtype and "$gp" not in instrs[-1]:
                instrs[-1] = f"{instrs[-1]} {target}($gp)".strip()
            elif target and target.lower() not in instrs[-1]:
                instrs[-1] = f"{instrs[-1]} {target.lower()}".strip()
            continue
        im = _OBJDUMP_INSN.match(raw)
        if im:
            body = im.group(1).split(";", 1)[0]
            body = re.sub(r"\s+(?://|@\s|#\s).*$", "", body).strip()
            body = re.sub(r"\s+<[^>]+>$", "", body).strip()
            if not body:
                continue
            norm = re.sub(r"\s+", " ", body).strip().lower()
            norm = re.sub(r",\s*", ", ", norm)
            instrs.append(norm)

    if not found_name:
        available = [m.group(1) for ln in lines if (m := _OBJDUMP_FUNC.match(ln.strip()))]
        raise ProbeError(f"symbol {symbol!r} not found in objdump output (found: {available[:10]})")
    return CompiledAsm(found_name, instrs, "\n".join(raw_block), asm_text)


def extract_mwcc_proc(asm_text: str, symbol: str) -> CompiledAsm:
    """Extract normalized instructions from CodeWarrior PPC (`mwcceppc -S` or `-dis`) output."""
    lines = asm_text.replace("\r\n", "\n").splitlines()
    in_proc = False
    found_name = ""
    raw_block: list[str] = []
    instrs: list[str] = []

    for raw in lines:
        stripped = raw.strip()
        fm = _MWCC_FUNC.match(stripped)
        if fm:
            cand = fm.group(1) or fm.group(2) or ""
            if in_proc and not cand.startswith("."):
                break
            if not in_proc and (_symbol_matches(cand, symbol) or symbol in cand):
                in_proc = True
                found_name = cand
                raw_block.append(raw)
            continue
        if not in_proc:
            continue
        if stripped.startswith(".endfn") or stripped.startswith("Hunk:"):
            break
        raw_block.append(raw)
        dm = _MWCC_DIS_INSN.match(stripped)
        if dm:
            body = dm.group(1).split(";", 1)[0].strip()
        else:
            body = stripped.split("#", 1)[0].split(";", 1)[0].strip()
            if not body or body.startswith(".") or body.endswith(":"):
                continue
        if not body:
            continue
        norm = re.sub(r"\s+", " ", body).strip().lower()
        norm = re.sub(r",\s*", ", ", norm)
        instrs.append(norm)

    if not found_name:
        raise ProbeError(f"symbol {symbol!r} not found in MWCC assembly listing")
    return CompiledAsm(found_name, instrs, "\n".join(raw_block), asm_text)


def _extract_by_parser(parser_name: str, asm_text: str, symbol: str) -> CompiledAsm:
    p = (parser_name or "gnu").lower()
    if p == "msvc":
        return extract_msvc_proc(asm_text, symbol)
    if p == "objdump":
        return extract_objdump_proc(asm_text, symbol)
    if p == "mwcc":
        return extract_mwcc_proc(asm_text, symbol)
    return extract_gnu_proc(asm_text, symbol)


def _find_disassembler(tc: tcm.Toolchain) -> list[str]:
    if tc.disassembler:
        return shlex.split(tc.disassembler, posix=(os.name != "nt"))
    if tc.arch == "mips":
        cands = ("llvm-objdump", "mipsel-linux-gnu-objdump", "mips-linux-gnu-objdump", "objdump")
    elif tc.arch == "arm":
        cands = ("llvm-objdump", "arm-none-eabi-objdump", "objdump")
    elif tc.arch == "ppc":
        cands = ("powerpc-eabi-objdump", "powerpc-linux-gnu-objdump", "llvm-objdump", "objdump")
    else:
        cands = ("llvm-objdump", "x86_64-linux-gnu-objdump", "objdump")
    for exe in cands:
        found = tcm.shutil.which(exe)
        if found:
            return [found]
    return []


def _objdump_extra_args(dis_cmd: list[str], tc: tcm.Toolchain) -> list[str]:
    if tc.arch not in ("x64", "x86"):
        return []
    exe_name = pathlib.Path(dis_cmd[-1]).name.lower() if dis_cmd else ""
    if "llvm-objdump" in exe_name:
        return ["--x86-asm-syntax=intel"]
    return ["-M", "intel"]


def _compile_side(
    tc: tcm.Toolchain,
    source: str,
    flags: str,
    symbol: str,
    tag: str,
    work: pathlib.Path,
    lang: str = "",
) -> CompiledAsm:
    if lang == "c":
        ext = ".c"
    elif lang == "cpp":
        ext = ".cpp"
    elif tc.driver == "ido":
        ext = ".c"
    elif tc.driver in ("gcc", "clang") and not tc.compiler.lower().endswith(("++", "++.exe")):
        ext = ".c"
    else:
        ext = ".cpp"
    src_path = work / f"{tag}{ext}"
    asm_path = work / f"{tag}.asm"
    obj_path = work / f"{tag}.o" if tc.driver != "msvc" else work / f"{tag}.obj"
    src_path.write_text(source, encoding="utf-8", newline="\n")

    flag_tokens = list(tc.extra_flags) + shlex.split(flags, posix=(tc.driver != "msvc"))
    env = os.environ.copy()
    env.update(tc.env)
    wrap = list(tc.wrapper)

    if tc.driver == "msvc":
        if tc.include_dirs:
            prev = env.get("INCLUDE", "")
            env["INCLUDE"] = os.pathsep.join(list(tc.include_dirs) + ([prev] if prev else []))
        cmd = [
            *wrap, tc.compiler, "/nologo", "/c", "/FA",
            f"/Fa{asm_path}", f"/Fo{obj_path}",
            *flag_tokens,
            str(src_path),
        ]
        p = subprocess.run(cmd, cwd=str(work), env=env, capture_output=True, text=True, timeout=COMPILE_TIMEOUT)
        if p.returncode != 0 or not asm_path.is_file():
            msg = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
            raise ProbeError(f"MSVC compile failed for {tag} (exit {p.returncode}): {msg[:600]}")
        return extract_msvc_proc(asm_path.read_text(encoding="utf-8", errors="replace"), symbol)

    if tc.driver in ("gcc", "clang"):
        if tc.parser == "objdump":
            dis = _find_disassembler(tc)
            if dis:
                cmd = [*wrap, tc.compiler, "-c", *flag_tokens, "-o", obj_path.name, src_path.name]
                p = subprocess.run(cmd, cwd=str(work), env=env, capture_output=True, text=True, timeout=COMPILE_TIMEOUT)
                if p.returncode != 0 or not obj_path.is_file():
                    msg = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
                    raise ProbeError(f"{tc.driver} compile failed for {tag} (exit {p.returncode}): {msg[:600]}")
                dargs = _objdump_extra_args(dis, tc)
                dp = subprocess.run([*dis, "-d", "-r", *dargs, obj_path.name], cwd=str(work), env=env, capture_output=True, text=True, timeout=COMPILE_TIMEOUT)
                if dp.returncode != 0 or not dp.stdout.strip():
                    raise ProbeError(f"{tc.driver} disassemble failed for {tag}: {(dp.stderr or dp.stdout)[:400]}")
                return extract_objdump_proc(dp.stdout, symbol)
        cmd = [*wrap, tc.compiler, "-S", "-o", str(asm_path), *flag_tokens, str(src_path)]
        p = subprocess.run(cmd, cwd=str(work), env=env, capture_output=True, text=True, timeout=COMPILE_TIMEOUT)
        if p.returncode != 0 or not asm_path.is_file():
            msg = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
            raise ProbeError(f"{tc.driver} compile failed for {tag} (exit {p.returncode}): {msg[:600]}")
        return extract_gnu_proc(asm_path.read_text(encoding="utf-8", errors="replace"), symbol)

    if tc.driver == "mwcc":
        # CodeWarrior PPC: compile to ELF object + disassemble with `-dis` (or configured objdump)
        cmd = [*wrap, tc.compiler, "-c", "-proc", "gekko", *flag_tokens, "-o", str(obj_path), str(src_path)]
        p = subprocess.run(cmd, cwd=str(work), env=env, capture_output=True, text=True, timeout=COMPILE_TIMEOUT)
        if p.returncode != 0 or not obj_path.is_file():
            msg = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
            raise ProbeError(f"MWCC compile failed for {tag} (exit {p.returncode}): {msg[:600]}")
        dis = _find_disassembler(tc)
        if dis:
            dp = subprocess.run([*dis, "-d", "-r", obj_path.name], cwd=str(work), env=env, capture_output=True, text=True, timeout=COMPILE_TIMEOUT)
            if dp.returncode == 0 and dp.stdout.strip():
                return extract_objdump_proc(dp.stdout, symbol)
        # Fallback: CodeWarrior built-in disassembler `-dis`
        dp = subprocess.run([*wrap, tc.compiler, "-dis", str(obj_path)], cwd=str(work), env=env, capture_output=True, text=True, timeout=COMPILE_TIMEOUT)
        if dp.returncode != 0:
            raise ProbeError(f"MWCC disassemble failed for {tag}: {(dp.stderr or dp.stdout)[:400]}")
        return extract_mwcc_proc(dp.stdout, symbol)

    if tc.driver == "ido":
        # SGI IDO 5.3 MIPS: compile `.c` -> `.o` then disassemble with objdump/llvm-objdump `-d -r`
        cmd = [*wrap, tc.compiler, "-c", *flag_tokens, "-o", obj_path.name, src_path.name]
        p = subprocess.run(cmd, cwd=str(work), env=env, capture_output=True, text=True, timeout=COMPILE_TIMEOUT)
        if p.returncode != 0 or not obj_path.is_file():
            msg = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
            raise ProbeError(f"IDO compile failed for {tag} (exit {p.returncode}): {msg[:600]}")
        dis = _find_disassembler(tc)
        if not dis:
            raise ProbeError("IDO driver requires objdump or llvm-objdump (set toolchain.disassembler or install binutils/llvm)")
        dp = subprocess.run([*dis, "-d", "-r", obj_path.name], cwd=str(work), env=env, capture_output=True, text=True, timeout=COMPILE_TIMEOUT)
        if dp.returncode != 0 or not dp.stdout.strip():
            raise ProbeError(f"IDO disassemble failed for {tag}: {(dp.stderr or dp.stdout)[:400]}")
        return extract_objdump_proc(dp.stdout, symbol)

    if tc.driver == "command":
        if not tc.command_template:
            raise ProbeError(f"toolchain {tc.id!r} uses driver='command' without command_template")
        rendered = tc.command_template.format(
            compiler=tc.compiler,
            src=str(src_path),
            asm=str(asm_path),
            obj=str(obj_path),
            flags=flags,
            symbol=symbol,
        )
        cmd = shlex.split(rendered, posix=(os.name != "nt"))
        p = subprocess.run(cmd, cwd=str(work), env=env, capture_output=True, text=True, timeout=COMPILE_TIMEOUT)
        if p.returncode != 0:
            msg = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
            raise ProbeError(f"command driver failed for {tag} (exit {p.returncode}): {msg[:600]}")
        text = asm_path.read_text(encoding="utf-8", errors="replace") if asm_path.is_file() else (p.stdout or "")
        return _extract_by_parser(tc.parser or "objdump", text, symbol)

    raise ProbeError(f"unsupported toolchain driver {tc.driver!r}")


def _eval_expect(expect: dict[str, Any], a: CompiledAsm, b: CompiledAsm) -> tuple[bool, list[CheckResult]]:
    checks: list[CheckResult] = []
    a_text = "\n".join(a.instructions)
    b_text = "\n".join(b.instructions)
    asm_differs = a.instructions != b.instructions or a.full_text.strip() != b.full_text.strip()

    if expect.get("asm_differs", True):
        passed = a.instructions != b.instructions
        if not passed and expect.get("allow_metadata_diff"):
            passed = asm_differs
        checks.append(CheckResult(
            "asm_differs",
            passed,
            f"A={len(a.instructions)} insns, B={len(b.instructions)} insns",
        ))

    def check_patterns(side_name: str, text: str, patterns: list[str], want_present: bool) -> None:
        for pat in patterns:
            rx = re.compile(pat, re.I | re.M)
            hit = bool(rx.search(text))
            ok = hit if want_present else (not hit)
            op = "contains" if want_present else "absent"
            checks.append(CheckResult(
                f"{side_name}_{op}:{pat}",
                ok,
                f"{'matched' if hit else 'not found'} in {side_name}",
            ))

    check_patterns("a", a_text, expect.get("a_contains") or [], True)
    check_patterns("a", a_text, expect.get("a_absent") or [], False)
    check_patterns("b", b_text, expect.get("b_contains") or [], True)
    check_patterns("b", b_text, expect.get("b_absent") or [], False)

    # Full-file assertions (for unwind / pdata / xdata / EH handler directives outside PROC body)
    check_patterns("a_file", a.full_text, expect.get("a_file_contains") or [], True)
    check_patterns("a_file", a.full_text, expect.get("a_file_absent") or [], False)
    check_patterns("b_file", b.full_text, expect.get("b_file_contains") or [], True)
    check_patterns("b_file", b.full_text, expect.get("b_file_absent") or [], False)

    # Pattern count comparisons (e.g. compare jump/store/instruction counts between A and B)
    for key, text, mode in (
        ("a_min_count", a_text, "min"),
        ("a_max_count", a_text, "max"),
        ("b_min_count", b_text, "min"),
        ("b_max_count", b_text, "max"),
    ):
        for pat, bound in (expect.get(key) or {}).items():
            n = len(re.findall(pat, text, re.I | re.M))
            ok = (n >= bound) if mode == "min" else (n <= bound)
            checks.append(CheckResult(f"{key}:{pat}", ok, f"count={n}, bound={bound}"))

    # Relative pattern order assertion: a_order / b_order = [regex1, regex2, ...]
    for key, text in (("a_order", a_text), ("b_order", b_text)):
        seq = expect.get(key) or []
        if seq:
            pos = -1
            ok = True
            positions = []
            for pat in seq:
                m = re.search(pat, text[pos + 1:], re.I | re.M)
                if not m:
                    ok = False
                    positions.append(-1)
                    break
                pos = pos + 1 + m.start()
                positions.append(pos)
            checks.append(CheckResult(f"{key}", ok, f"offsets={positions}"))

    all_ok = all(c.passed for c in checks) and bool(checks)
    return all_ok, checks


def verify_probe(doc: dict[str, Any], registry: dict[str, tcm.Toolchain]) -> ProbeRun:
    """Validate, compile both A and B sides cleanly in a temp directory, and evaluate assertions."""
    validate_probe_doc(doc)
    pr = doc["probe"]
    tc_name = str(pr["toolchain"])
    tc = tcm.resolve_toolchain(tc_name, registry)
    if tc is None:
        return ProbeRun(
            ok=False,
            probe_id=doc["id"],
            title=doc["title"],
            toolchain=tc_name,
            compiler_version="",
            symbol=pr["symbol"],
            asm_differs=False,
            a_instructions=[],
            b_instructions=[],
            checks=[],
            error=f"toolchain {tc_name!r} not found (available: {sorted(registry)})",
        )

    src_a = str(pr["source_a"])
    src_b = str(pr.get("source_b") if pr.get("source_b") is not None else src_a)
    flags_a = str(pr["flags"]).strip()
    flags_b = str(pr.get("flags_b") or flags_a).strip()
    symbol = str(pr["symbol"]).strip()
    lang = str(pr.get("lang") or "").strip().lower()

    try:
        with tempfile.TemporaryDirectory(prefix="odl_probe_", ignore_cleanup_errors=True) as td:
            work = pathlib.Path(td)
            a_asm = _compile_side(tc, src_a, flags_a, symbol, "side_a", work, lang=lang)
            b_asm = _compile_side(tc, src_b, flags_b, symbol, "side_b", work, lang=lang)
    except ProbeError as e:
        return ProbeRun(
            ok=False,
            probe_id=doc["id"],
            title=doc["title"],
            toolchain=tc.id,
            compiler_version=tc.version,
            symbol=symbol,
            asm_differs=False,
            a_instructions=[],
            b_instructions=[],
            checks=[],
            error=str(e),
        )

    all_ok, checks = _eval_expect(pr["expect"], a_asm, b_asm)
    return ProbeRun(
        ok=all_ok,
        probe_id=doc["id"],
        title=doc["title"],
        toolchain=tc.id,
        compiler_version=tc.version,
        symbol=symbol,
        asm_differs=(a_asm.instructions != b_asm.instructions),
        a_instructions=a_asm.instructions,
        b_instructions=b_asm.instructions,
        checks=checks,
    )


def load_probe_files(target: str | pathlib.Path) -> list[pathlib.Path]:
    p = pathlib.Path(target)
    if p.is_file():
        return [p]
    if p.is_dir():
        return sorted(p.rglob("*.json"))
    raise FileNotFoundError(f"probe path not found: {target}")
