"""Unified CLI for The Open Decompilation Library (`odl`).

Subcommands:
  odl isa list | show <pack>
  odl diff [--isa PACK] [--symbol NAME] [--explain] [--json] [--query --url URL] [FILE|-]
  odl toolchains [--toolchains FILE] [--json]
  odl probe validate <PATH> | verify <PATH> [--toolchains FILE] [--show-asm] [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__, diff as diffm, isa as isam, probe as probem, toolchains as tcm


def _cmd_isa(args: argparse.Namespace) -> int:
    if args.isa_action == "list":
        for pid in isam.list_packs():
            p = isam.load_pack(pid)
            print(f"{p.id:<14} arch={p.arch:<6} symptoms={len(p.symptoms):<2} patterns={len(p.patterns):<2}  {p.description}")
        return 0
    if args.isa_action == "show":
        p = isam.load_pack(args.pack)
        if args.json:
            print(json.dumps({
                "id": p.id, "arch": p.arch, "chain": list(p.chain), "description": p.description,
                "symptoms": [{"id": s.id, "help": s.help} for s in p.symptoms],
                "patterns": [{"id": x.id, "help": x.help} for x in p.patterns],
                "extra_detectors": list(p.asm.extra_detectors),
            }, indent=2))
            return 0
        print(f"ISA pack: {p.id} (arch={p.arch}, chain={' -> '.join(p.chain)})")
        print(f"  {p.description}")
        print(f"\nSymptoms ({len(p.symptoms)}):")
        for s in p.symptoms:
            print(f"  {s.id:<20} {s.help}")
        print(f"\nPatterns ({len(p.patterns)}):")
        for x in p.patterns:
            print(f"  {x.id:<20} {x.help}")
        return 0
    return 2


def _cmd_toolchains(args: argparse.Namespace) -> int:
    reg = tcm.discover_toolchains(config_path=args.toolchains)
    if args.json:
        print(json.dumps({"toolchains": [tc.to_dict() for tc in reg.values()]}, indent=2))
        return 0
    if not reg:
        print("no local toolchains discovered (pass --toolchains toolchains.json or set ODL_MSVC_ROOTS).")
        return 0
    for tc in reg.values():
        al = f"  aliases={','.join(tc.aliases)}" if tc.aliases else ""
        ver = f" v{tc.version}" if tc.version else ""
        print(f"{tc.id:<20} driver={tc.driver:<6} isa={tc.isa_pack:<10}{ver}  {tc.compiler}{al}")
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    pack = isam.load_pack(args.isa)
    if args.file and args.file != "-":
        with open(args.file, "rb") as fh:
            raw = fh.read(diffm.MAX_INPUT)
    else:
        raw = sys.stdin.buffer.read(diffm.MAX_INPUT)
    text = raw.decode("utf-8", "replace")
    feats = diffm.analyse_diff(text, pack, symbol=args.symbol or "")
    wire = diffm.build_wire_query(feats, pack, toolchain=args.toolchain or "")

    if args.json and not args.query:
        out = {
            "isa": feats["isa"],
            "arch": feats["arch"],
            "format": feats["format"],
            "symbol": feats["symbol"],
            "diff_rows": feats["diff_rows"],
            "symptoms": feats["symptoms"],
            "patterns": feats["patterns"],
            "wire_query": wire,
        }
        if args.explain:
            out["symptom_reasons"] = feats["symptom_reasons"]
            out["pattern_reasons"] = feats["pattern_reasons"]
        print(json.dumps(out, indent=2))
        return 0

    print(f"isa: {feats['isa']} ({feats['arch']})  format: {feats['format']}"
          + (f"  symbol: {feats['symbol']}" if feats["symbol"] else ""))
    print("symptoms: " + (", ".join(feats["symptoms"]) if feats["symptoms"] else "none recognised"))
    if args.explain:
        for s in feats["symptoms"]:
            print(f"  {s}: {feats['symptom_reasons'][s]}")
    print("patterns: " + (", ".join(feats["patterns"]) if feats["patterns"] else "none recognised"))
    if args.explain:
        for p in feats["patterns"]:
            print(f"  {p}: {feats['pattern_reasons'][p]}")

    if not args.query:
        return 0

    url = (args.url or os.environ.get("ODL_URL") or os.environ.get("LIBRARY_URL") or "").strip()
    key = (os.environ.get("ODL_API_KEY") or os.environ.get("LIBRARY_API_KEY") or "").strip()
    if not url:
        print("--query requires --url (or ODL_URL / LIBRARY_URL).", file=sys.stderr)
        return 2
    res, sent = diffm.query_library(feats, pack, url, key=key, toolchain=args.toolchain or "")
    if args.json:
        print(json.dumps({"sent": sent, "response": res}, indent=2))
        return 0 if res.get("ok") else 1
    print("wire query sent: " + json.dumps(sent))
    if not res.get("ok"):
        print("query failed: " + str(res.get("error", "unknown error")), file=sys.stderr)
        return 1
    for c in res.get("results") or []:
        ap_ = c.get("applied") or {}
        print(f"  {c.get('id')}  overlap={c.get('overlap')}  match={ap_.get('match', 0)}  [{c.get('status')}]  {c.get('title')}")
        if c.get("fix"):
            print(f"    fix: {c['fix']}")
    return 0


def _cmd_probe(args: argparse.Namespace) -> int:
    paths = probem.load_probe_files(args.path)
    if not paths:
        print(f"no probe JSON files found under {args.path}", file=sys.stderr)
        return 2

    if args.probe_action == "validate":
        failed = 0
        for p in paths:
            try:
                doc = json.loads(p.read_text(encoding="utf-8"))
                probem.validate_probe_doc(doc)
                print(f"VALID  {doc['id']:<36} ({p.name})")
            except Exception as e:
                failed += 1
                print(f"ERROR  {p.name}: {e}", file=sys.stderr)
        return 1 if failed else 0

    if args.probe_action == "verify":
        reg = tcm.discover_toolchains(config_path=args.toolchains)
        results = []
        failed = 0
        for p in paths:
            doc = json.loads(p.read_text(encoding="utf-8"))
            run = probem.verify_probe(doc, reg)
            results.append(run)
            if not run.ok:
                failed += 1
            if not args.json:
                status = "PASS" if run.ok else "FAIL"
                ver = f" v{run.compiler_version}" if run.compiler_version else ""
                print(f"{status}  {run.probe_id:<36} [{run.toolchain}{ver}]  A={len(run.a_instructions)} B={len(run.b_instructions)}")
                if run.error:
                    print(f"      error: {run.error}")
                for c in run.checks:
                    if not c.passed or args.verbose:
                        mark = "ok" if c.passed else "FAIL"
                        print(f"      [{mark}] {c.name}: {c.detail}")
                if args.show_asm:
                    print("      --- A ---")
                    for ln in run.a_instructions:
                        print("        " + ln)
                    print("      --- B ---")
                    for ln in run.b_instructions:
                        print("        " + ln)
        if args.json:
            print(json.dumps({"passed": len(results) - failed, "failed": failed,
                              "runs": [r.to_dict() for r in results]}, indent=2))
        else:
            print(f"\nVerified {len(results)} probe(s): {len(results) - failed} passed, {failed} failed.")
        return 1 if failed else 0
    return 2


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="odl", description="The Open Decompilation Library CLI")
    ap.add_argument("--version", action="version", version=f"odl {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_isa = sub.add_parser("isa", help="Inspect declarative ISA & compiler profile packs")
    isa_sub = p_isa.add_subparsers(dest="isa_action", required=True)
    isa_sub.add_parser("list", help="List available ISA packs")
    p_isa_show = isa_sub.add_parser("show", help="Show symptoms and patterns for an ISA pack")
    p_isa_show.add_argument("pack")
    p_isa_show.add_argument("--json", action="store_true")

    p_tc = sub.add_parser("toolchains", help="List discovered local compiler toolchains")
    p_tc.add_argument("--toolchains", help="Path to a toolchains.json registry")
    p_tc.add_argument("--json", action="store_true")

    p_diff = sub.add_parser("diff", help="Analyse a diff locally (zero bytes leave the machine)")
    p_diff.add_argument("file", nargs="?", help="Diff file (objdiff JSON, f4check, unified ASM), or '-' for stdin")
    p_diff.add_argument("--isa", default="x64-msvc", help="ISA pack (e.g. x64-msvc, x86-msvc, ppc-mwcc, mips-ido)")
    p_diff.add_argument("--symbol", default="", help="Optional symbol name filter for multi-symbol objdiff JSON")
    p_diff.add_argument("--toolchain", default="", help="Optional toolchain section slug to attach to query")
    p_diff.add_argument("--explain", action="store_true", help="Print local reasons for each symptom and pattern")
    p_diff.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    p_diff.add_argument("--query", action="store_true", help="Send ONLY vocabulary words to a library's find_fix")
    p_diff.add_argument("--url", default="", help="Library base URL (or ODL_URL / LIBRARY_URL)")

    p_pr = sub.add_parser("probe", help="Validate and verify clean-room synthetic compiler probes")
    pr_sub = p_pr.add_subparsers(dest="probe_action", required=True)
    p_val = pr_sub.add_parser("validate", help="Validate probe JSON schema and clean-room seatbelts")
    p_val.add_argument("path", help="Probe JSON file or directory")
    p_ver = pr_sub.add_parser("verify", help="Compile A/B probe sources locally and check ASM contrast assertions")
    p_ver.add_argument("path", help="Probe JSON file or directory")
    p_ver.add_argument("--toolchains", help="Path to a toolchains.json registry")
    p_ver.add_argument("--show-asm", action="store_true", help="Print extracted A and B assembly")
    p_ver.add_argument("-v", "--verbose", action="store_true", help="Print every check result")
    p_ver.add_argument("--json", action="store_true", help="Print machine-readable JSON")

    args = ap.parse_args(argv)
    if args.cmd == "isa":
        return _cmd_isa(args)
    if args.cmd == "toolchains":
        return _cmd_toolchains(args)
    if args.cmd == "diff":
        return _cmd_diff(args)
    if args.cmd == "probe":
        return _cmd_probe(args)
    return 2
