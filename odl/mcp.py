"""Stateless Streamable HTTP MCP server (JSON-RPC 2.0) for The Open Decompilation Library.

Exposes READ tools only (never write tools). Supports public read-only access when
`profile.public_read` is enabled (Layer 1 Compiler Commons) or Bearer API key auth on private shelves.
"""
from __future__ import annotations

import json
from typing import Any

PROTOCOL = "2025-03-26"
SUPPORTED = ("2025-06-18", "2025-03-26", "2024-11-05")
GENERIC = {"type": "object", "additionalProperties": True}

TOOL_DOCS: dict[str, tuple[str, dict[str, Any]]] = {
    "whoami": ("Return library profile, active ISA packs, sections, and authentication identity.", GENERIC),
    "list_sections": ("List compiler, middleware, and project sections with claim counts.", {
        "type": "object", "properties": {"kind": {"type": "string", "enum": ["toolchain", "middleware", "project"]}},
    }),
    "list_claims": ("List claims filtered by section/toolchain, isa, status, kind, tag, symptom, or sort='results'.", GENERIC),
    "get_claim": ("Get full claim details including clean-room probe, confirmations, challenges, and hit-rate.", {
        "type": "object", "properties": {"id": {"type": "string", "description": "Library ID (L0001) or team:label"}}, "required": ["id"],
    }),
    "find_fix": ("Rank proven compiler/decomp recipes by symptom/pattern overlap, toolchain section, and field hit-rate. Never send binary bytes or disassembly.", {
        "type": "object",
        "properties": {
            "isa": {"type": "string"},
            "toolchain": {"type": "string"},
            "section": {"type": "string"},
            "symptoms": {"type": "array", "items": {"type": "string"}},
            "patterns": {"type": "array", "items": {"type": "string"}},
            "terms": {"type": "array", "items": {"type": "string"}},
            "limit": {"type": "integer"},
        },
    }),
    "search_library": ("Full-text FTS5 search across claims, roadmaps, match records, and sections.", {
        "type": "object", "properties": {"q": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["q"],
    }),
    "search_terms": ("Return vocabulary identifiers present in live claims for local diff term intersection.", GENERIC),
    "brief": ("Single-call token-budgeted briefing for one function target (facts, toolchain/flags, roadmaps, likely claims, tried dead-ends, reviews; never bytes).", {
        "type": "object", "properties": {
            "target": {"type": "string", "description": "0x<hex> address or unit:<obj>::<sym>"},
            "project": {"type": "string", "description": "Optional facts project slug (e.g. spore, f3decomp, fnvdecomp)"},
        }, "required": ["target"],
    }),
    "brief_many": ("Compact briefings for up to 20 targets for wave planning.", {
        "type": "object", "properties": {
            "targets": {"type": "array", "items": {"type": "string"}},
            "project": {"type": "string"},
        }, "required": ["targets"],
    }),
    "facts_function": ("Read-only symbol facts for one function target with explicit provenance and cite tag.", {
        "type": "object", "properties": {"target": {"type": "string"}, "project": {"type": "string"}}, "required": ["target"],
    }),
    "facts_type": ("Read-only class/struct layout lookup (forgiving class/struct/namespace prefixes).", {
        "type": "object", "properties": {"name": {"type": "string"}, "project": {"type": "string"}}, "required": ["name"],
    }),
    "facts_type_diff": ("Compare a C++ class/struct/union/enum layout (size, inheritance bases, member fields, and byte-offset shifts) side-by-side across all mounted PDB/symbol databases. Pass flatten=true to recursively flatten inherited base classes.", {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Class, struct, or enum name such as NiNode, NiAVObject, TESForm, TESObjectREFR, hkReferencedObject, hkpWorld"},
            "flatten": {"type": "boolean", "description": "Recursively flatten LF_BCLASS inheritance chains into absolute byte offsets (default false)"},
        },
        "required": ["name"],
    }),
    "facts_header": ("Generate a clean-room C++ skeleton header (with recursive base flattening, explicit padding gaps, enum tables, and static_assert sizeof/offsetof checks) from read-only PDB TPI metadata.", {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Class, struct, union, or enum name (e.g. NiNode, TESForm, hkReferencedObject)"},
            "project": {"type": "string", "description": "Optional mounted PDB project slug (e.g. fnv-x360, oblivion-remastered, saints-row-4, spore-2008)"},
            "flatten": {"type": "boolean", "description": "Recursively flatten inherited base classes (default true)"},
        },
        "required": ["name"],
    }),
    "facts_unit": ("Read-only translation unit/object file metadata and function list.", {
        "type": "object", "properties": {"unit": {"type": "string"}, "project": {"type": "string"}}, "required": ["unit"],
    }),
    "facts_search": ("Full-text search across symbol, type, unit, and global names in read-only facts DBs.", {
        "type": "object", "properties": {"text": {"type": "string"}, "project": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["text"],
    }),
    "facts_twins": ("Match shared middleware/engine symbols (Gamebryo, Havok, Scaleform, Creation, STL) side-by-side across all mounted project symbol databases.", {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Class or symbol prefix such as NiNode, NiAVObject::Update, hkReferencedObject, TESForm, Scaleform::String"},
            "min_projects": {"type": "integer", "description": "Minimum distinct projects required (default 2)"},
            "limit": {"type": "integer", "description": "Max twin rows returned (default 40)"},
        },
        "required": ["query"],
    }),
    "list_roadmaps": ("List structured project roadmaps with measured target/byte completion progress.", {
        "type": "object", "properties": {"status": {"type": "string"}},
    }),
    "get_roadmap": ("Get full roadmap spec, Suggested.h interface header, and target list.", {
        "type": "object", "properties": {"id": {"type": "string", "description": "Roadmap ID such as RM001"}}, "required": ["id"],
    }),
    "tried_list": ("List prior dead-end tried notes for a target so agents do not repeat failed attempts.", {
        "type": "object", "properties": {"target": {"type": "string"}}, "required": ["target"],
    }),
    "get_rubric": ("Return the project's adversarial quality review rubric checks.", GENERIC),
    "pending_checks": ("List measured synthetic probes awaiting compiler machine verification.", {
        "type": "object", "properties": {"toolchain": {"type": "string"}, "limit": {"type": "integer"}},
    }),
    "list_workers": ("List live air-gapped compiler verification farm nodes, registered toolchains, and recent checks.", GENERIC),
    "list_c2_passes": ("Map verified MSVC x86/x64 claims to Visual C++ 2012 backend (c2.dll 17.00.61030) compiler passes, .obj units, and MS-PDB anchor entry points.", {
        "type": "object",
        "properties": {
            "claim_id": {"type": "string", "description": "Optional claim ID (e.g. L0001) to inspect its matching c2.dll backend passes"},
            "pass_id": {"type": "string", "description": "Optional pass slug (e.g. regalloc-ncolor, eh-unwind, question-cmov)"},
        },
    }),
    "list_compiler_passes": ("Multi-Compiler Pass Atlas mapping verified ODL claims to backend compiler passes across MSVC c2.dll, Xbox 360 Xenon MSVC, CodeWarrior PPC (mwcc), SGI IDO MIPS, GBA agbcc, and modern GCC/LLVM.", {
        "type": "object",
        "properties": {
            "family": {"type": "string", "description": "Optional compiler family filter: msvc, xenon, mwcc, ido, agbcc, gcc-llvm"},
            "claim_id": {"type": "string", "description": "Optional claim ID (e.g. L0012) to inspect its matching backend compiler passes"},
            "pass_id": {"type": "string", "description": "Optional pass slug (e.g. mwcc-fmadd-fp, ido-cfe-promote, agbcc-thumb-ext, gcc-llvm-ifcvt)"},
        },
    }),
}


def _rpc(id_: Any, result: Any = None, error: dict[str, Any] | None = None) -> dict[str, Any]:
    msg: dict[str, Any] = {"jsonrpc": "2.0", "id": id_}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    return msg


def _tools_list(read_tools: set[str]) -> list[dict[str, Any]]:
    out = []
    for name in sorted(read_tools):
        desc, schema = TOOL_DOCS.get(name, (f"Read tool {name}", GENERIC))
        out.append({"name": name, "description": desc, "inputSchema": schema})
    return out


def handle_rpc_message(
    msg: Any,
    *,
    profile_id: str,
    profile_title: str,
    forbidden_note: str,
    read_tools: set[str],
    executor,
) -> dict[str, Any] | None:
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _rpc(msg.get("id") if isinstance(msg, dict) else None, error={"code": -32600, "message": "invalid JSON-RPC request"})
    if "id" not in msg:
        return None
    id_ = msg.get("id")
    method = msg["method"]
    params = msg.get("params") or {}
    if not isinstance(params, dict):
        return _rpc(id_, error={"code": -32602, "message": "params must be an object"})

    if method == "initialize":
        from . import __version__
        want = params.get("protocolVersion")
        return _rpc(id_, {
            "protocolVersion": want if want in SUPPORTED else PROTOCOL,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": f"odl-{profile_id}", "version": __version__},
            "instructions": f"Read-only access to {profile_title} (The Open Decompilation Library). {forbidden_note}",
        })
    if method == "ping":
        return _rpc(id_, {})
    if method == "tools/list":
        return _rpc(id_, {"tools": _tools_list(read_tools)})
    if method == "tools/call":
        tname = params.get("name")
        targs = params.get("arguments")
        targs = {} if targs is None else targs
        if tname not in read_tools or not isinstance(targs, dict):
            return _rpc(id_, error={"code": -32602, "message": f"unknown or non-read tool {tname!r}"})
        status, obj = executor(tname, targs)
        return _rpc(id_, {
            "content": [{"type": "text", "text": json.dumps(obj, ensure_ascii=False)}],
            "isError": status != 200,
        })
    return _rpc(id_, error={"code": -32601, "message": f"method {method!r} not found"})
