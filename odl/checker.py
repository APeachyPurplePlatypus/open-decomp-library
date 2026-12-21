"""Automated clean-room synthetic compiler probe checker daemon (`odl checker`).

Polls `POST /api/v1/pending_checks` on an ODL server, runs matching synthetic probes locally
against discovered compilers (`cl.exe`, `clang++`, `g++`, or `toolchains.json`), and posts
machine-check verdicts (`POST /api/v1/post_check`) — never printing keys or sending bytes.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

from . import __version__, probe as probem, toolchains as tcm

USER_AGENT = f"odl-checker/{__version__}"


def _api_call(url: str, tool: str, body: dict[str, Any], key: str, opener=None) -> dict[str, Any]:
    opener = opener or urllib.request.urlopen
    headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(
        url.rstrip("/") + "/api/v1/" + tool,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers=headers,
    )
    try:
        with opener(req, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8"))
        except ValueError:
            return {"ok": False, "error": f"HTTP {e.code}"}
    except (urllib.error.URLError, OSError) as e:
        return {"ok": False, "error": f"network error: {getattr(e, 'reason', e)}"}


def run_once(
    url: str,
    key: str,
    registry: dict[str, tcm.Toolchain],
    *,
    dry_run: bool = False,
    toolchain_filter: str = "",
    opener=None,
    out=print,
) -> dict[str, int]:
    """Poll pending synthetic probes once, run those matching local toolchains, and post verdicts."""
    resp = _api_call(url, "pending_checks", {"toolchain": toolchain_filter, "limit": 50}, key, opener=opener)
    if not resp.get("ok"):
        raise RuntimeError(f"pending_checks failed: {resp.get('error')}")
    pending = resp.get("pending") or []
    checked, passed, failed, skipped = 0, 0, 0, 0

    for item in pending:
        cid = item["id"]
        pr = item["probe"]
        want_tc = str(pr.get("toolchain") or "")
        tc = tcm.resolve_toolchain(want_tc, registry)
        if tc is None:
            skipped += 1
            out(f"SKIP  {cid} ({want_tc} not installed locally)")
            continue
        doc = {
            "schema": probem.SCHEMA_ID,
            "mode": "synthetic",
            "id": cid,
            "title": item["title"],
            "isa": item["isa"],
            "symptoms": item.get("symptoms") or [],
            "patterns": item.get("patterns") or [],
            "probe": pr,
        }
        run = probem.verify_probe(doc, registry)
        checked += 1
        if run.ok:
            passed += 1
        else:
            failed += 1
        comp_label = f"{tc.driver} {run.compiler_version}".strip() if run.compiler_version else tc.id
        passed_checks = sum(1 for c in run.checks if c.passed)
        note = (
            f"Compiled clean-room probe on {tc.id} ({comp_label}): A={len(run.a_instructions)} insns, "
            f"B={len(run.b_instructions)} insns, {passed_checks}/{len(run.checks)} assertions passed."
            if run.ok else
            f"Probe verification failed on {tc.id} ({comp_label}): {run.error or 'assertion mismatch'}"
        )
        verdicts = {
            "toolchain": tc.id,
            "compiler_version": run.compiler_version,
            "a_instructions": len(run.a_instructions),
            "b_instructions": len(run.b_instructions),
            "asm_differs": run.asm_differs,
            "checks_passed": passed_checks,
            "checks_total": len(run.checks),
        }
        status_tag = "PASS" if run.ok else "FAIL"
        if dry_run:
            out(f"DRY   {cid} [{tc.id} {run.compiler_version}] -> {status_tag} ({passed_checks}/{len(run.checks)})")
            continue
        post = _api_call(url, "post_check", {
            "id": cid,
            "agrees": run.ok,
            "kit_version": comp_label,
            "verdicts": verdicts,
            "note": note,
            "model": f"odl-checker ({tc.id})",
            "harness": f"odl-checker/{__version__}",
        }, key, opener=opener)
        if post.get("ok"):
            out(f"POST  {cid} [{comp_label}] -> {status_tag} ({passed_checks}/{len(run.checks)})")
        else:
            out(f"ERR   {cid} post_check failed: {post.get('error')}")
    return {"pending": len(pending), "checked": checked, "passed": passed, "failed": failed, "skipped": skipped}


def run_loop(
    url: str,
    key: str,
    registry: dict[str, tcm.Toolchain],
    *,
    interval: int = 60,
    dry_run: bool = False,
    toolchain_filter: str = "",
) -> None:
    while True:
        try:
            res = run_once(url, key, registry, dry_run=dry_run, toolchain_filter=toolchain_filter)
            if res["checked"]:
                print(f"cycle: checked={res['checked']} passed={res['passed']} failed={res['failed']} skipped={res['skipped']}", flush=True)
        except Exception as e:
            print(f"checker error: {e}", flush=True)
        time.sleep(max(10, interval))
