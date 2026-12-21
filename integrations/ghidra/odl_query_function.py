# Query The Open Decompilation Library (zero-leak) for the current Ghidra function.
# @category ODL
# @keybinding ctrl shift O
# @menupath Tools.ODL.Query Current Function (Zero-Leak)
# @toolbar
"""Ghidra Jython / PyGhidra companion for The Open Decompilation Library.

STRICT ZERO-LEAK INVARIANT:
- Inspects instructions strictly locally inside Ghidra.
- Extracts ONLY fixed abstract ISA symptom/pattern vocabulary words (e.g.
  'x87-fpu-stack', 'ebp-frame', 'delay-slot', 'sdata2-reloc') plus optional
  sanitized middleware class prefixes (never FUN_/DAT_/sub_ names, never bytes,
  never disassembly lines).
- Sends only those abstract tokens to ODL_URL (default https://odl.hashemlabs.com).
"""
from __future__ import print_function

import json
import os
import re

try:
    from urllib.request import Request, urlopen
except ImportError:
    from urllib2 import Request, urlopen  # type: ignore  # Jython 2.7 fallback

ODL_URL = os.environ.get("ODL_URL", "https://odl.hashemlabs.com").rstrip("/")
ODL_KEY = os.environ.get("ODL_API_KEY", "").strip()

_RAW_SYM_RE = re.compile(r"^(?:FUN_|DAT_|LAB_|SUB_|thunk_FUN|switchD_|caseD_|sub_|loc_|lbl_|fn_)", re.I)


def detect_isa_from_processor(proc_name, ptr_bits):
    p = (proc_name or "").lower()
    if "x86" in p:
        return "x64-msvc" if int(ptr_bits or 32) >= 64 else "x86-msvc"
    if "powerpc" in p or "ppc" in p:
        return "ppc-mwcc"
    if "mips" in p:
        return "mips-ido"
    if "aarch64" in p or "arm64" in p:
        return "aarch64-gcc"
    if "arm" in p or "thumb" in p:
        return "arm-gcc"
    if "superh" in p or "sh4" in p or "sh-4" in p:
        return "sh4-gcc"
    if "68000" in p or "m68k" in p:
        return "m68k-gcc"
    return "base"


def extract_local_symptoms(isa_id, mnemonics, text_hints):
    """Derive ONLY fixed ODL vocabulary tags locally from instruction mnemonics."""
    mnems = set(m.lower() for m in mnemonics if m)
    hints = " ".join(text_hints).lower()
    symptoms = []
    patterns = []

    def add(lst, tok):
        if tok not in lst:
            lst.append(tok)

    if isa_id in ("x86-msvc", "x64-msvc"):
        if mnems & {"fld", "fstp", "fst", "fmul", "fmulp", "fadd", "faddp", "fxch", "fcomip"}:
            add(symptoms, "x87-fpu-stack")
        if ("push" in mnems and "ebp" in hints) or "leave" in mnems:
            add(symptoms, "ebp-frame")
        if any(m.startswith("cmov") for m in mnems):
            add(patterns, "cmov-vs-branch")
        if "movzx" in mnems or "movsx" in mnems or "cdq" in mnems:
            add(patterns, "width-extend")
        if mnems & {"movaps", "movups", "movss", "movsd", "mulss", "addss"}:
            add(patterns, "simd-move")
        if "lock" in hints or "cmpxchg" in mnems or "xadd" in mnems:
            add(patterns, "lock-prefix")
        if "__cxxframehandler" in hints or "fs:[0" in hints or "__eh_prolog" in hints:
            add(symptoms, "eh-frame")
        if "lea" in mnems:
            add(patterns, "lea-arith")
    elif isa_id == "ppc-mwcc":
        if "stmw" in mnems or "lmw" in mnems or "_savegpr" in hints or "_restgpr" in hints:
            add(patterns, "epilogue-restore")
        if "fmadds" in mnems or "fmadd" in mnems:
            add(symptoms, "float-contract")
        if "rlwinm" in mnems or "extsb" in mnems:
            add(patterns, "rlwinm-mask")
        if "sda21" in hints or "r2" in hints:
            add(symptoms, "sdata2-reloc")
    elif isa_id in ("mips-ido", "mips-gcc"):
        if "nop" in mnems:
            add(symptoms, "delay-slot")
        if "cvt.d.s" in mnems or "add.d" in mnems or "mul.d" in mnems:
            add(symptoms, "float-regalloc")
        if "gp" in hints:
            add(symptoms, "gp-reloc")
    elif isa_id in ("arm-gcc", "aarch64-gcc"):
        if "bx" in mnems or "blx" in mnems:
            add(symptoms, "thumb-mode")
        if "ldrsb" in mnems or "ldrsh" in mnems or "ldrb" in mnems:
            add(patterns, "width-extend")
        if "csel" in mnems:
            add(patterns, "csel-vs-branch")

    return symptoms[:6], patterns[:4]


def sanitize_middleware_query(func_name):
    """Return a clean Class::Method twin query ONLY for named non-auto symbols."""
    name = (func_name or "").strip()
    if not name or _RAW_SYM_RE.match(name) or len(name) < 4:
        return ""
    if "::" in name:
        return re.sub(r"\(.*$", "", name).strip()[:64]
    return ""


def _http_json(url, payload=None):
    hdrs = {"Accept": "application/json", "User-Agent": "odl-ghidra/0.2"}
    if ODL_KEY:
        hdrs["Authorization"] = "Bearer " + ODL_KEY
    data = None
    if payload is not None:
        hdrs["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = Request(url, data=data, headers=hdrs)
    resp = urlopen(req, timeout=15)
    return json.loads(resp.read().decode("utf-8"))


def run_ghidra():
    # Globals injected by Ghidra's script runner
    fm = currentProgram.getFunctionManager()  # noqa: F821
    fn = fm.getFunctionContaining(currentAddress)  # noqa: F821
    if fn is None:
        print("[ODL] Place the cursor inside a function first.")
        return

    lang = currentProgram.getLanguage()  # noqa: F821
    proc = str(lang.getProcessor())
    ptr_bits = currentProgram.getDefaultPointerSize() * 8  # noqa: F821
    isa_id = detect_isa_from_processor(proc, ptr_bits)

    listing = currentProgram.getListing()  # noqa: F821
    mnems = []
    hints = []
    it = listing.getInstructions(fn.getBody(), True)
    count = 0
    while it.hasNext() and count < 400:
        ins = it.next()
        mnems.append(ins.getMnemonicString())
        # Inspect operands ONLY locally for register/frame hints; never transmit
        s = str(ins)
        for token in ("ebp", "fs:[0", "__cxxframehandler", "__eh_prolog", "_savegpr", "_restgpr", "sda21", "lock"):
            if token in s.lower():
                hints.append(token)
        count += 1

    symptoms, patterns = extract_local_symptoms(isa_id, mnems, hints)
    print("[ODL] Local zero-leak analysis (0 bytes/ASM uploaded):")
    print("      ISA=%s  symptoms=%s  patterns=%s" % (isa_id, symptoms, patterns))

    wire = {
        "isa": isa_id,
        "symptoms": symptoms,
        "patterns": patterns,
        "limit": 8,
    }
    try:
        res = _http_json(ODL_URL + "/api/v1/query", wire)
    except Exception as exc:
        print("[ODL] Query failed (%s): %s" % (ODL_URL, exc))
        return

    claims = res.get("results") or res.get("claims") or []
    print("[ODL] Top %d verified compiler/middleware claims:" % len(claims))
    for c in claims:
        badge = "[CERT]" if c.get("machine_checks") else "[%s]" % c.get("status", "claim")
        print("  %s %s %s" % (c["id"], badge, c["title"]))
        if c.get("fix"):
            print("        Fix: %s" % c["fix"])
        print("        URL: %s/claim/%s" % (ODL_URL, c["id"]))

    twin_q = sanitize_middleware_query(fn.getName(True))
    if twin_q:
        try:
            try:
                from urllib.parse import quote
            except ImportError:
                from urllib import quote  # type: ignore
            tw = _http_json("%s/api/v1/facts/twins?q=%s&min=2&limit=5" % (ODL_URL, quote(twin_q)))
            if tw.get("twins"):
                print("[ODL] Cross-project middleware twins for %s:" % twin_q)
                for t in tw["twins"][:5]:
                    locs = ", ".join("%s=%s" % (p, h["address"]) for p, h in t["projects"].items())
                    print("  %s (%d projects): %s" % (t["display"], t["project_count"], locs))
        except Exception:
            pass


if __name__ == "__main__" and "currentProgram" in globals():
    run_ghidra()
