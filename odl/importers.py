"""Clean-room importers for seeding the Library and building read-only `facts.sqlite3`.

Includes:
- `seed_synthetic_probes`: imports verified synthetic probes from `probes/` into Layer 1 Sections
- `import_spore_names`: builds read-only `facts.sqlite3` from Spore `symbols/names.txt` (+ optional `objdiff.json`)
- `import_objdiff_report`: builds read-only `facts.sqlite3` from any `objdiff-cli report generate` JSON
"""
from __future__ import annotations

import json
import pathlib
import re
import sqlite3
from typing import Any

from . import facts as factsm, probe as probem, profiles as profm, store

# Flexible parser for symbols/names.txt formats:
#   0x00401230 cCreature::Update // Spore ModAPI
#   cCreature::Update = 0x00401230; // size:0x120 unit:game/Creature.obj
_ADDR_FIRST = re.compile(r"^(0x[0-9a-fA-F]{4,16})\s+([^\s;/#]+)(.*)$")
_NAME_EQ_ADDR = re.compile(r"^([^\s=;/#]+)\s*=\s*(0x[0-9a-fA-F]{4,16})\s*;?(.*)$")
_KV_META = re.compile(r"\b(size|unit|toolchain|tier)\s*[:=]\s*([^\s;,]+)", re.I)


def seed_synthetic_probes(
    conn: sqlite3.Connection,
    profile: profm.ProjectProfile,
    probes_dir: str | pathlib.Path,
    actor: store.Actor,
) -> dict[str, int]:
    """Import clean-room synthetic probe JSONs as `measured` claims (idempotent by label `seed:<id>`)."""
    files = probem.load_probe_files(probes_dir)
    imported, skipped = 0, 0
    for p in files:
        doc = json.loads(p.read_text(encoding="utf-8"))
        probem.validate_probe_doc(doc)
        lbl = doc["id"][:48]
        existing = conn.execute(
            "SELECT claim_id FROM claim_labels WHERE team = 'seed' AND label = ?", (lbl,)
        ).fetchone()
        if existing:
            skipped += 1
            continue
        pr = dict(doc["probe"])
        pr["mode"] = "synthetic"
        body = (doc.get("notes") or "") + "\n\n" + ((pr.get("expect") or {}).get("summary") or "")
        store.post_claim(conn, profile, actor, {
            "title": doc["title"],
            "body": body.strip() or doc["title"],
            "kind": "measured",
            "isa": doc["isa"],
            "sections": doc.get("sections") or [pr["toolchain"]],
            "symptoms": doc.get("symptoms") or [],
            "patterns": doc.get("patterns") or [],
            "fix": doc.get("fix") or "",
            "tags": ["synthetic-probe", doc["isa"]],
            "team": "seed",
            "labels": [lbl],
            "probe": pr,
        })
        imported += 1
    return {"imported": imported, "skipped": skipped, "total": len(files)}


def import_spore_names(
    names_path: str | pathlib.Path,
    dest_facts_db: str | pathlib.Path,
    *,
    profile: profm.ProjectProfile | None = None,
    objdiff_path: str | pathlib.Path | None = None,
    source_name: str = "spore-decomp/symbols/names.txt",
    credit: str = "NoahBPeterson/spore-decomp community symbols",
) -> dict[str, Any]:
    """Build a read-only `facts.sqlite3` from Spore `symbols/names.txt` (and optional `objdiff.json`)."""
    prof = profile or profm.load_profile("spore")
    functions: list[dict[str, Any]] = []
    units_seen: dict[str, dict[str, Any]] = {}

    for raw in pathlib.Path(names_path).read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "//", ";")):
            continue
        addr, name, tail = "", "", ""
        m = _ADDR_FIRST.match(line)
        if m:
            addr, name, tail = m.group(1), m.group(2), m.group(3)
        else:
            m2 = _NAME_EQ_ADDR.match(line)
            if m2:
                name, addr, tail = m2.group(1), m2.group(2), m2.group(3)
            else:
                continue

        kv = {k.lower(): v for k, v in _KV_META.findall(tail)}
        unit = kv.get("unit", "")
        tc = kv.get("toolchain") or prof.suggest_toolchain(unit or name)
        sz = int(kv["size"], 0) if "size" in kv else None
        tier = kv.get("tier", "high").lower()
        if tier not in ("high", "medium", "low"):
            tier = "high"

        functions.append({
            "target_ref": addr,
            "address": addr,
            "size": sz,
            "name": name,
            "unit": unit,
            "toolchain": tc,
            "tier": tier,
            "source": source_name,
            "cite": f"// @ {addr.lower()} ({source_name})",
        })
        if unit:
            u = units_seen.setdefault(unit, {"unit": unit, "toolchain": tc, "flags": [prof.flag_variants.get("default", "")], "function_count": 0})
            u["function_count"] += 1

    if objdiff_path and pathlib.Path(objdiff_path).is_file():
        od = json.loads(pathlib.Path(objdiff_path).read_text(encoding="utf-8"))
        for obj in od.get("objects") or []:
            uname = str(obj.get("name") or "")
            if uname:
                tc = prof.suggest_toolchain(uname)
                u = units_seen.setdefault(uname, {"unit": uname, "toolchain": tc, "flags": [], "function_count": 0})
                if obj.get("source_path"):
                    u["source_file"] = obj["source_path"]

    return factsm.build_facts_db(
        dest_facts_db,
        meta={"source": source_name, "credit": credit, "profile": prof.id},
        functions=functions,
        units=list(units_seen.values()),
    )


def import_objdiff_report(
    report_path: str | pathlib.Path,
    dest_facts_db: str | pathlib.Path,
    *,
    project_name: str = "objdiff-project",
    toolchain: str = "",
) -> dict[str, Any]:
    """Build a read-only `facts.sqlite3` from an `objdiff-cli report generate` JSON file."""
    data = json.loads(pathlib.Path(report_path).read_text(encoding="utf-8"))
    functions: list[dict[str, Any]] = []
    units: list[dict[str, Any]] = []

    for unit in data.get("units") or []:
        uname = str(unit.get("name") or "")
        fns = unit.get("functions") or []
        units.append({
            "unit": uname,
            "source_file": str((unit.get("metadata") or {}).get("source_path") or ""),
            "toolchain": toolchain,
            "function_count": len(fns),
        })
        for f in fns:
            fname = str(f.get("name") or "")
            addr = f.get("address")
            if isinstance(addr, int) and addr > 0:
                tref = f"0x{addr:08x}"
            elif isinstance(addr, str) and addr.startswith("0x"):
                tref = addr.lower()
            else:
                tref = f"unit:{uname}::{fname}"
            functions.append({
                "target_ref": tref,
                "address": tref if tref.startswith("0x") else "",
                "size": f.get("size"),
                "name": fname,
                "unit": uname,
                "toolchain": toolchain,
                "tier": "high",
                "source": f"{project_name}/objdiff-report",
                "cite": f"// src: {project_name} {tref}",
            })

    return factsm.build_facts_db(
        dest_facts_db,
        meta={"source": f"{project_name}/objdiff-report", "credit": project_name},
        functions=functions,
        units=units,
    )
