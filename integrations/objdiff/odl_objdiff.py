#!/usr/bin/env python3
"""Zero-leak `objdiff` companion bridge for The Open Decompilation Library.

Reads `objdiff-cli diff --format json` (or saved objdiff report JSON) strictly locally,
extracts ONLY abstract ISA symptom/pattern vocabulary tokens, queries ODL (default
https://odl.hashemlabs.com), and prints ranked verified compiler/middleware claims.

Usage:
    objdiff-cli diff --format json target.o base.o MySym | python integrations/objdiff/odl_objdiff.py --isa ppc-mwcc
    python integrations/objdiff/odl_objdiff.py diff.json --isa x86-msvc --toolchain x86/msvc-2008-sp1 --explain
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys

# Allow direct execution from repo checkout without `pip install`
_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from odl import diff as diffm, isa as isam  # noqa: E402


def analyze_objdiff_text(
    raw_text: str,
    *,
    isa: str = "ppc-mwcc",
    toolchain: str = "",
    url: str = "",
    api_key: str = "",
    query_remote: bool = True,
    limit: int = 8,
) -> dict:
    pack = isam.load_pack(isa)
    feats = diffm.analyse_diff(raw_text, pack)
    dr = feats.get("diff_rows")
    diff_cnt = int(dr.get("total") or dr.get("orig") or 0) if isinstance(dr, dict) else int(dr or 0)
    wire = {
        "isa": pack.id,
        "symptoms": list(feats.get("symptoms") or []),
        "patterns": list(feats.get("patterns") or [])[:4],
        "sections": [toolchain] if toolchain else [],
        "limit": limit,
    }
    out = {
        "isa": pack.id,
        "toolchain": toolchain,
        "format": feats.get("format", "objdiff-json"),
        "diff_rows": diff_cnt,
        "symptoms": list(feats.get("symptoms") or []),
        "patterns": list(feats.get("patterns") or []),
        "wire_query": wire,
        "claims": [],
    }
    if query_remote:
        base = (url or os.environ.get("ODL_URL") or "https://odl.hashemlabs.com").rstrip("/")
        key = api_key or os.environ.get("ODL_API_KEY", "").strip()
        res, sent_wire = diffm.query_library(feats, pack, base, key=key, toolchain=toolchain)
        out["wire_query"] = sent_wire
        out["claims"] = list((res.get("results") or res.get("claims") or res.get("matches") or [])[:limit])
        out["url"] = base
    return out


def format_report(res: dict, *, explain: bool = False) -> str:
    lines = [
        f"ODL objdiff zero-leak analysis ({res['format']} · ISA={res['isa']} · {res['diff_rows']} diff rows)",
        f"  symptoms: {', '.join(res['symptoms']) or '(none)'}",
        f"  patterns: {', '.join(res['patterns']) or '(none)'}",
    ]
    if explain:
        lines.append(f"  wire_query (0 bytes ASM sent): {json.dumps(res['wire_query'])}")
    base = res.get("url") or "https://odl.hashemlabs.com"
    claims = res.get("claims") or []
    if claims:
        lines.append(f"\nTop {len(claims)} matching ODL claims:")
        for c in claims:
            badge = "[CERT]" if c.get("machine_checks") else f"[{c.get('status', 'claim')}]"
            lines.append(f"  {c['id']} {badge} {c['title']}")
            if c.get("fix"):
                lines.append(f"        Fix: {c['fix']}")
            lines.append(f"        URL: {base}/claim/{c['id']}")
    else:
        lines.append("\nNo claims returned (offline mode or no matching symptoms).")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Zero-leak objdiff companion for The Open Decompilation Library")
    ap.add_argument("file", nargs="?", help="Path to objdiff JSON file (omit to read stdin)")
    ap.add_argument("--isa", default="ppc-mwcc", help="ISA pack ID (e.g. ppc-mwcc, x86-msvc, x64-msvc, mips-ido, arm-gcc)")
    ap.add_argument("--toolchain", default="", help="Optional toolchain section filter (e.g. ppc/mwcc-2.4.7)")
    ap.add_argument("--url", default=os.environ.get("ODL_URL", "https://odl.hashemlabs.com"))
    ap.add_argument("--no-query", action="store_true", help="Offline mode: extract local symptoms without contacting ODL")
    ap.add_argument("--limit", type=int, default=8)
    ap.add_argument("--explain", action="store_true", help="Show exact zero-leak JSON wire payload")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args(argv)

    raw = pathlib.Path(args.file).read_text(encoding="utf-8", errors="replace") if args.file else sys.stdin.read()
    res = analyze_objdiff_text(
        raw,
        isa=args.isa,
        toolchain=args.toolchain,
        url=args.url,
        query_remote=not args.no_query,
        limit=args.limit,
    )
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(format_report(res, explain=args.explain))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
