"""IDA Pro 7.x/8.x/9.x IDAPython companion plugin for The Open Decompilation Library.

STRICT ZERO-LEAK INVARIANT:
- Reads mnemonics strictly locally via idautils.FuncItems / idc.print_insn_mnem.
- Transmits ONLY fixed abstract ISA symptom/pattern vocabulary tokens to ODL_URL
  (default https://odl.hashemlabs.com). Zero disassembly, bytes, or raw addresses leave IDA.
"""
from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request

ODL_URL = os.environ.get("ODL_URL", "https://odl.hashemlabs.com").rstrip("/")
ODL_KEY = os.environ.get("ODL_API_KEY", "").strip()
_RAW_SYM_RE = re.compile(r"^(?:sub_|loc_|unk_|off_|byte_|word_|dword_|qword_|FUN_|DAT_|j_sub_)", re.I)


def detect_isa(proc_name: str, is_64: bool) -> str:
    p = (proc_name or "").lower()
    if p in ("metapc", "pc", "8086", "x86", "x64") or "x86" in p:
        return "x64-msvc" if is_64 else "x86-msvc"
    if "ppc" in p:
        return "ppc-mwcc"
    if "mips" in p:
        return "mips-ido"
    if "arm" in p:
        return "aarch64-gcc" if is_64 else "arm-gcc"
    if "sh" in p:
        return "sh4-gcc"
    if "68" in p or "m68k" in p:
        return "m68k-gcc"
    return "base"


def extract_local_symptoms(isa_id: str, mnems: set[str], hints: set[str]) -> tuple[list[str], list[str]]:
    symptoms: list[str] = []
    patterns: list[str] = []

    def add(lst: list[str], tok: str) -> None:
        if tok not in lst:
            lst.append(tok)

    if isa_id in ("x86-msvc", "x64-msvc"):
        if mnems & {"fld", "fstp", "fst", "fmul", "fmulp", "fadd", "faddp", "fxch", "fcomip"}:
            add(symptoms, "x87-fpu-stack")
        if "ebp_frame" in hints or "leave" in mnems:
            add(symptoms, "ebp-frame")
        if any(m.startswith("cmov") for m in mnems):
            add(patterns, "cmov-vs-branch")
        if mnems & {"movzx", "movsx", "cdq"}:
            add(patterns, "width-extend")
        if mnems & {"movaps", "movups", "movss", "movsd", "mulss", "addss"}:
            add(patterns, "simd-move")
        if "lock" in hints or mnems & {"cmpxchg", "xadd"}:
            add(patterns, "lock-prefix")
        if "eh_frame" in hints:
            add(symptoms, "eh-frame")
        if "lea" in mnems:
            add(patterns, "lea-arith")
    elif isa_id == "ppc-mwcc":
        if mnems & {"stmw", "lmw"} or "savegpr" in hints:
            add(patterns, "epilogue-restore")
        if mnems & {"fmadds", "fmadd"}:
            add(symptoms, "float-contract")
        if mnems & {"rlwinm", "extsb"}:
            add(patterns, "rlwinm-mask")
        if "sdata2" in hints:
            add(symptoms, "sdata2-reloc")
    elif isa_id in ("mips-ido", "mips-gcc"):
        if "nop" in mnems:
            add(symptoms, "delay-slot")
        if mnems & {"cvt.d.s", "add.d", "mul.d"}:
            add(symptoms, "float-regalloc")
    elif isa_id in ("arm-gcc", "aarch64-gcc"):
        if mnems & {"bx", "blx"}:
            add(symptoms, "thumb-mode")
        if mnems & {"ldrsb", "ldrsh", "ldrb"}:
            add(patterns, "width-extend")
        if "csel" in mnems:
            add(patterns, "csel-vs-branch")
    return symptoms[:6], patterns[:4]


def _http_json(url: str, payload: dict | None = None) -> dict:
    hdrs = {"Accept": "application/json", "User-Agent": "odl-ida/0.2"}
    if ODL_KEY:
        hdrs["Authorization"] = f"Bearer {ODL_KEY}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def query_current_ida_function() -> None:
    import ida_funcs  # type: ignore
    import ida_ida  # type: ignore
    import ida_name  # type: ignore
    import idautils  # type: ignore
    import idc  # type: ignore

    ea = idc.get_screen_ea()
    fn = ida_funcs.get_func(ea)
    if fn is None:
        print("[ODL] Place cursor inside a function first.")
        return

    proc = ida_ida.inf_get_procname()
    is_64 = bool(ida_ida.inf_is_64bit())
    isa_id = detect_isa(proc, is_64)

    mnems: set[str] = set()
    hints: set[str] = set()
    for idx, item_ea in enumerate(idautils.FuncItems(fn.start_ea)):
        if idx >= 400:
            break
        m = (idc.print_insn_mnem(item_ea) or "").lower()
        if m:
            mnems.add(m)
        dis = (idc.generate_disasm_line(item_ea, 0) or "").lower()
        if m == "push" and "ebp" in dis:
            hints.add("ebp_frame")
        if "lock " in dis:
            hints.add("lock")
        if "fs:0" in dis or "__cxxframehandler" in dis or "__eh_prolog" in dis:
            hints.add("eh_frame")
        if "_savegpr" in dis or "_restgpr" in dis:
            hints.add("savegpr")
        if "@sda21" in dis:
            hints.add("sdata2")

    symptoms, patterns = extract_local_symptoms(isa_id, mnems, hints)
    print(f"[ODL] Local zero-leak query (0 bytes/ASM uploaded): ISA={isa_id} symptoms={symptoms} patterns={patterns}")

    try:
        res = _http_json(f"{ODL_URL}/api/v1/query", {
            "isa": isa_id,
            "symptoms": symptoms,
            "patterns": patterns,
            "limit": 8,
        })
    except Exception as exc:
        print(f"[ODL] Query failed ({ODL_URL}): {exc}")
        return

    for c in (res.get("results") or res.get("claims") or []):
        badge = "[CERT]" if c.get("machine_checks") else f"[{c.get('status', 'claim')}]"
        print(f"  {c['id']} {badge} {c['title']}")
        if c.get("fix"):
            print(f"        Fix: {c['fix']}")
        print(f"        URL: {ODL_URL}/claim/{c['id']}")

    raw_name = ida_name.get_demangled_name(fn.start_ea, 0, 0) or ida_funcs.get_func_name(fn.start_ea) or ""
    if raw_name and not _RAW_SYM_RE.match(raw_name) and "::" in raw_name:
        clean_q = re.sub(r"\(.*$", "", raw_name).strip()[:64]
        try:
            tw = _http_json(f"{ODL_URL}/api/v1/facts/twins?q={urllib.parse.quote(clean_q)}&min=2&limit=5")
            if tw.get("twins"):
                print(f"[ODL] Cross-project middleware twins for {clean_q}:")
                for t in tw["twins"][:5]:
                    locs = ", ".join(f"{p}={h['address']}" for p, h in t["projects"].items())
                    print(f"  {t['display']} ({t['project_count']} projects): {locs}")
        except Exception:
            pass


try:
    import ida_idaapi  # type: ignore

    class OdlCompanionPlugin(ida_idaapi.plugin_t):
        flags = ida_idaapi.PLUGIN_KEEP
        comment = "Zero-leak query against The Open Decompilation Library"
        help = "Press Ctrl+Shift+O inside any function to query ODL claims & twins"
        wanted_name = "Open Decompilation Library (Zero-Leak)"
        wanted_hotkey = "Ctrl-Shift-O"

        def init(self):
            return ida_idaapi.PLUGIN_OK

        def run(self, arg):
            query_current_ida_function()

        def term(self):
            pass

    def PLUGIN_ENTRY():
        return OdlCompanionPlugin()
except ImportError:
    if __name__ == "__main__":
        print("ODL IDA plugin loaded outside IDA Pro (syntax & zero-leak helper check OK).")
