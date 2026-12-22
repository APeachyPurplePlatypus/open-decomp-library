"""Short default replies for the MCP tools.

Agents pay for every token of a tool reply, so `/mcp` returns what is needed to choose the next step (id, title, fix,
status, confidence). Any tool below takes `detail="full"` for the complete object, which is what `/api/v1` always returns.
"""
from __future__ import annotations

from typing import Any

from . import matching as matchm

# Rows returned when the caller gives no limit (the HTTP API keeps its own defaults).
DEFAULT_LIMITS = {"find_fix": 5, "search_library": 8, "list_claims": 20, "pending_checks": 20, "facts_twins": 15}
TERMS_SHOWN = 200
PASS_CLAIMS_SHOWN = 15


def _toolchains(sections: list[str]) -> list[str]:
    named = [s for s in sections or [] if not s.startswith("mw/")]
    # "x64/msvc" says nothing beside "x64/msvc-17.00"
    return [s for s in named if not any(o != s and o.startswith(s + "-") for o in named)]


def _card(c: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": c["id"],
        "title": c["title"],
        "fix": c.get("fix", ""),
        "status": c.get("status", ""),
        "confidence": matchm.confidence(c),
        "toolchains": _toolchains(c.get("sections") or []),
    }


def _find_fix(o: dict[str, Any]) -> dict[str, Any]:
    rows = [{**_card(c), "match": c.get("match", ""), "why": c.get("why", "")} for c in o["results"]]
    out: dict[str, Any] = {"results": rows, "total": o.get("total", len(rows))}
    out.update({k: o[k] for k in ("understood", "nothing_for", "other_toolchains", "note") if o.get(k)})
    return out


def _search(o: dict[str, Any]) -> dict[str, Any]:
    rows = []
    for h in o["hits"]:
        row = {"id": h["ref_id"], "kind": h["kind"], "title": h["title"]}
        row.update({k: h[k] for k in ("fix", "status") if h.get(k)})
        rows.append(row)
    out = {"hits": rows, "total": o.get("total", len(rows)), "mode": o.get("mode", "")}
    if o.get("note"):
        out["note"] = o["note"]
    return out


def _claim(o: dict[str, Any]) -> dict[str, Any]:
    c = o["claim"]
    pr = c.get("probe") or {}
    probe = {k: pr[k] for k in ("toolchain", "flags", "flags_b", "source_a", "source_b") if pr.get(k)}
    out = {**_card(c), "body": c.get("body", ""), "symptoms": c.get("symptoms") or [], "patterns": c.get("patterns") or [],
           "probe": probe, "results": c.get("results_text", "")}
    open_ch = [ch for ch in c.get("challenges") or [] if str(ch.get("status") or "open") == "open"]
    if open_ch:
        out["open_challenges"] = [str(ch.get("reason") or "") for ch in open_ch]
    if c.get("canonical"):
        out["duplicate_of"] = c["canonical"]["id"]
    return {"claim": out}


def _pass_list(o: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    one = bool(args.get("claim_id") or args.get("pass_id"))
    rows = []
    for p in o["passes"]:
        row = {"id": p["id"], "title": p["title"]}
        if p.get("family") and not args.get("family"):
            row["family"] = p["family"]
        if "claim_count" in p:
            row["claim_count"] = p["claim_count"]
        if one:
            row["stage"] = p.get("stage", "")
            row["summary"] = p.get("summary", "")
            row["units"] = [u["unit"] if isinstance(u, dict) else u for u in p.get("units") or []]
            row["entry_points"] = [f"{a['name']} {a['va']}".strip() for a in p.get("anchor_symbols") or []]
            if p.get("claims"):
                row["claims"] = [{"id": c["id"], "title": c["title"]} for c in p["claims"][:PASS_CLAIMS_SHOWN]]
        else:
            row["symptoms"] = [*(p.get("symptoms") or []), *(p.get("patterns") or [])]
        rows.append(row)
    out = {k: o[k] for k in ("target", "claim_id", "title", "family") if o.get(k)}
    out["passes"] = rows
    if not one:
        out["note"] = "Pass pass_id for a summary, source units, entry points, and its claims."
    return out


def _whoami(o: dict[str, Any]) -> dict[str, Any]:
    pr = o.get("profile") or {}
    return {
        **{k: o[k] for k in ("login", "authenticated", "limits", "facts_loaded") if k in o},
        "profile": {k: pr[k] for k in ("id", "title", "default_isa") if k in pr},
    }


def _workers(o: dict[str, Any]) -> dict[str, Any]:
    return {
        **{k: o[k] for k in ("online_workers", "online_compilers", "total_compilers", "pending_count") if k in o},
        "compilers": [{"id": c["id"], "version": c["version"], "online": c["online"]} for c in o.get("compilers") or []],
    }


def _twins(o: dict[str, Any]) -> dict[str, Any]:
    keep = ("address", "size", "unit", "toolchain")
    return {
        "query": o["query"],
        "twin_count": o["twin_count"],
        "twins": [{
            "display": t["display"],
            "project_count": t["project_count"],
            "projects": {pid: {k: h[k] for k in keep if h.get(k)} for pid, h in t["projects"].items()},
        } for t in o["twins"]],
    }


def with_default_limit(tool: str, args: dict[str, Any]) -> dict[str, Any]:
    if tool in DEFAULT_LIMITS and not args.get("limit"):
        return {**args, "limit": DEFAULT_LIMITS[tool]}
    return args


def compact(tool: str, args: dict[str, Any], obj: dict[str, Any]) -> dict[str, Any]:
    """Shrink one successful tool reply, unless the caller asked for `detail="full"`."""
    if str(args.get("detail") or "").strip().lower() == "full":
        return obj
    if tool == "find_fix":
        return _find_fix(obj)
    if tool == "search_library":
        return _search(obj)
    if tool == "get_claim":
        return _claim(obj)
    if tool == "list_claims":
        rows = [_card(c) for c in obj["claims"]]
        out: dict[str, Any] = {"claims": rows}
        if len(rows) >= int(args.get("limit") or 0) > 0:
            out["note"] = "List cut at the limit; raise limit or filter by section, symptom, or tag."
        return out
    if tool in ("list_c2_passes", "list_compiler_passes"):
        return _pass_list(obj, args)
    if tool == "list_sections":
        return {"sections": [{k: s[k] for k in ("slug", "title", "kind", "claim_count")} for s in obj["sections"]]}
    if tool == "pending_checks":
        return {"pending": [{"id": p["id"], "title": p["title"], "toolchain": (p.get("probe") or {}).get("toolchain", "")}
                            for p in obj["pending"]]}
    if tool == "search_terms":
        return {"terms": [t["term"] for t in obj["terms"][:TERMS_SHOWN]], "total": len(obj["terms"])}
    if tool == "facts_twins":
        return _twins(obj)
    if tool == "list_workers":
        return _workers(obj)
    if tool == "whoami":
        return _whoami(obj)
    return obj


COMPACT_TOOLS = frozenset({
    "find_fix", "search_library", "get_claim", "list_claims", "list_c2_passes", "list_compiler_passes", "list_sections",
    "pending_checks", "search_terms", "list_workers", "whoami", "facts_twins",
})
