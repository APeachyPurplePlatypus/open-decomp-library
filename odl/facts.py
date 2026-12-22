"""Generalized read-only symbol & type facts database (`facts.sqlite3`).

Preserves the security architecture of boardapp/pdb.py:
- Lives in a SEPARATE SQLite file from the main library DB, opened strictly read-only
  (`mode=ro` + `PRAGMA query_only=ON`) per request so writes can never touch it.
- Built atomically into `*.new`, verified, VACUUMed, and atomically swapped in place.
- Instant clean takedown deletes only the facts file without touching claims or history.
- Every answer carries explicit provenance (`source`, `credit`, `cite`, `tier`).
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import sqlite3
from typing import Any

from . import store

NOT_LOADED = "Symbol facts database is not loaded yet."

FACTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS facts_meta(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS facts_functions(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_ref TEXT NOT NULL,
    address TEXT NOT NULL DEFAULT '',
    size INTEGER,
    name TEXT NOT NULL,
    decorated TEXT NOT NULL DEFAULT '',
    unit TEXT NOT NULL DEFAULT '',
    module TEXT NOT NULL DEFAULT '',
    toolchain TEXT NOT NULL DEFAULT '',
    class_name TEXT NOT NULL DEFAULT '',
    tier TEXT NOT NULL DEFAULT 'high',
    source TEXT NOT NULL DEFAULT '',
    cite TEXT NOT NULL DEFAULT '',
    params TEXT NOT NULL DEFAULT '[]',
    locals TEXT NOT NULL DEFAULT '[]',
    inlined TEXT NOT NULL DEFAULT '[]');
CREATE INDEX IF NOT EXISTS ff_target ON facts_functions(target_ref);
CREATE INDEX IF NOT EXISTS ff_address ON facts_functions(address);
CREATE INDEX IF NOT EXISTS ff_unit ON facts_functions(unit);
CREATE INDEX IF NOT EXISTS ff_class ON facts_functions(class_name);

CREATE TABLE IF NOT EXISTS facts_types(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'struct',
    size INTEGER,
    bases TEXT NOT NULL DEFAULT '[]',
    fields TEXT NOT NULL DEFAULT '[]',
    header TEXT NOT NULL DEFAULT '',
    method_count INTEGER,
    source TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS ft_name ON facts_types(name COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS facts_units(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    unit TEXT NOT NULL UNIQUE,
    module TEXT NOT NULL DEFAULT '',
    source_file TEXT NOT NULL DEFAULT '',
    toolchain TEXT NOT NULL DEFAULT '',
    flags TEXT NOT NULL DEFAULT '[]',
    defines TEXT NOT NULL DEFAULT '[]',
    function_count INTEGER NOT NULL DEFAULT 0);

CREATE TABLE IF NOT EXISTS facts_globals(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_ref TEXT NOT NULL,
    name TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT '',
    section TEXT NOT NULL DEFAULT '',
    unit TEXT NOT NULL DEFAULT '',
    tier TEXT NOT NULL DEFAULT 'high',
    source TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS fg_target ON facts_globals(target_ref);

CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts USING fts5(
    name,
    kind UNINDEXED,
    ref UNINDEXED,
    tier UNINDEXED,
    source UNINDEXED
);
"""


_PROJECT_TITLES = {
    "spore": "Spore",
    "f3decomp": "Fallout 3",
    "fnvdecomp": "Fallout: New Vegas",
    "fnv-sugarbombs": "FNV SugarBombs Portboard",
    "f4decomp": "Fallout 4",
    "oblivion": "Oblivion",
    "nwn2-aesir": "Neverwinter Nights 2",
    "nwn1": "Neverwinter Nights 1",
    "msvc2012-c2": "MSVC 2012 c2.dll",
    "saints-row-4": "Saints Row IV",
    "jedi-outcast": "Jedi Outcast",
    "jedi-academy": "Jedi Academy",
    "melee": "Super Smash Bros. Melee",
    "zeldaret-tp": "Zelda: Twilight Princess",
    "zeldaret-tww": "Zelda: The Wind Waker",
    "gta4-libertyrecomp": "GTA IV (LibertyRecomp X360)",
    "fnv-x360": "Fallout: New Vegas (Xbox 360)",
    "oblivion-remastered": "Oblivion Remastered (2025 x64)",
    "spore-2008": "Spore (2008-02 VC7.1)",
    "papermario": "Paper Mario (N64)",
    "sf64": "Star Fox 64 (N64)",
    "yoshis-story": "Yoshi's Story (N64)",
    "pokeemerald": "Pokemon Emerald (GBA)",
    "pokefirered": "Pokemon FireRed (GBA)",
    "zeldaret-tmc": "Zelda: The Minish Cap (GBA)",
}


def list_facts_dbs(path: str | pathlib.Path | None) -> list[dict[str, Any]]:
    """Discover one or more read-only facts SQLite databases from a file path or directory."""
    if not path:
        return []
    p = pathlib.Path(path)
    files: list[pathlib.Path] = []
    if p.is_dir():
        files = sorted(fp for fp in p.glob("*.sqlite3") if fp.is_file() and not fp.name.endswith(".new"))
    elif p.is_file():
        files = [p]
    else:
        # Seamless upgrade: if ODL_FACTS=/data/facts.sqlite3 is unset/moved into /data/facts/
        alt = p.with_suffix("")
        if alt.is_dir():
            files = sorted(fp for fp in alt.glob("*.sqlite3") if fp.is_file() and not fp.name.endswith(".new"))
    out: list[dict[str, Any]] = []
    order = ("spore", "f3decomp", "fnvdecomp", "f4decomp", "oblivion", "nwn2-aesir", "nwn1", "msvc2012-c2", "saints-row-4")
    for fp in files:
        conn = open_readonly(fp)
        if conn is None:
            continue
        try:
            meta = {r[0]: r[1] for r in conn.execute("SELECT key, value FROM facts_meta").fetchall()}
            fn_raw = meta.get("function_count", "")
            fn_cnt = int(fn_raw) if str(fn_raw).isdigit() else conn.execute("SELECT COUNT(*) FROM facts_functions").fetchone()[0]
        except sqlite3.Error:
            continue
        finally:
            conn.close()
        pid = (meta.get("profile") or fp.stem).strip().lower()
        out.append({
            "project": pid,
            "title": _PROJECT_TITLES.get(pid, pid),
            "path": str(fp),
            "functions": fn_cnt,
            "source": meta.get("source", fp.name),
            "credit": meta.get("credit", ""),
            "built_at": meta.get("built_at", ""),
        })
    out.sort(key=lambda d: (order.index(d["project"]) if d["project"] in order else 99, d["project"]))
    return out


def _select_dbs(path: str | pathlib.Path | None, project: str = "") -> list[dict[str, Any]]:
    dbs = list_facts_dbs(path)
    want = (project or "").strip().lower()
    if want:
        matched = [d for d in dbs if d["project"] == want or pathlib.Path(d["path"]).stem.lower() == want]
        if not matched:
            raise store.StoreError(404, f"no symbol facts mounted for project {project!r}")
        return matched
    return dbs


def open_readonly(path: str | pathlib.Path) -> sqlite3.Connection | None:
    if not path or not os.path.isfile(path):
        return None
    try:
        uri = pathlib.Path(path).resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        return conn
    except sqlite3.Error:
        return None


def get_meta(path: str | pathlib.Path, *, project: str = "") -> dict[str, str] | None:
    dbs = list_facts_dbs(path)
    if not dbs:
        return None
    want = (project or "").strip().lower()
    if want:
        dbs = [d for d in dbs if d["project"] == want]
        if not dbs:
            return None
    if len(dbs) == 1:
        conn = open_readonly(dbs[0]["path"])
        if conn is None:
            return None
        try:
            m = {r[0]: r[1] for r in conn.execute("SELECT key, value FROM facts_meta").fetchall()}
            m.setdefault("profile", dbs[0]["project"])
            return m
        finally:
            conn.close()
    total_fns = sum(d["functions"] for d in dbs)
    return {
        "source": f"{len(dbs)} project symbol databases",
        "projects": ",".join(d["project"] for d in dbs),
        "function_count": str(total_fns),
    }


def build_facts_db(
    dest_path: str | pathlib.Path,
    *,
    meta: dict[str, str],
    functions: list[dict[str, Any]],
    types: list[dict[str, Any]] | None = None,
    units: list[dict[str, Any]] | None = None,
    globals_: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a fresh read-only facts SQLite database atomically (`*.new` -> `os.replace`)."""
    dest = pathlib.Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".new")
    if tmp.exists():
        tmp.unlink()

    conn = sqlite3.connect(str(tmp))
    try:
        conn.executescript(FACTS_SCHEMA)
        default_source = meta.get("source", "project-symbols")
        for k, v in meta.items():
            conn.execute("INSERT OR REPLACE INTO facts_meta(key, value) VALUES(?,?)", (str(k), str(v)))

        fn_count = 0
        for f in functions:
            tref = store.norm_target(f.get("target_ref") or f.get("address"))
            addr = tref if tref.startswith("0x") else str(f.get("address") or "")
            name = str(f.get("name") or tref)
            cls_name = str(f.get("class_name") or "")
            if not cls_name and "::" in name:
                cls_name = name.rsplit("::", 1)[0]
            src = str(f.get("source") or default_source)
            tier = str(f.get("tier") or "high")
            cite = str(f.get("cite") or f"// src: {src} {tref}")
            conn.execute(
                "INSERT INTO facts_functions(target_ref, address, size, name, decorated, unit, module, toolchain, "
                "class_name, tier, source, cite, params, locals, inlined) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    tref, addr, f.get("size"), name, str(f.get("decorated") or ""),
                    str(f.get("unit") or ""), str(f.get("module") or ""), str(f.get("toolchain") or ""),
                    cls_name, tier, src, cite,
                    json.dumps(f.get("params") or []),
                    json.dumps(f.get("locals") or []),
                    json.dumps(f.get("inlined") or []),
                ),
            )
            conn.execute(
                "INSERT INTO facts_fts(name, kind, ref, tier, source) VALUES(?,?,?,?,?)",
                (name, "function", tref, tier, src),
            )
            fn_count += 1

        ty_count = 0
        for t in types or []:
            name = str(t["name"])
            src = str(t.get("source") or default_source)
            conn.execute(
                "INSERT INTO facts_types(name, kind, size, bases, fields, header, method_count, source) VALUES(?,?,?,?,?,?,?,?)",
                (
                    name, str(t.get("kind") or "struct"), t.get("size"),
                    json.dumps(t.get("bases") or []), json.dumps(t.get("fields") or []),
                    str(t.get("header") or ""), t.get("method_count"), src,
                ),
            )
            conn.execute(
                "INSERT INTO facts_fts(name, kind, ref, tier, source) VALUES(?,?,?,?,?)",
                (name, "type", name, "high", src),
            )
            ty_count += 1

        un_count = 0
        for u in units or []:
            uname = str(u["unit"])
            conn.execute(
                "INSERT OR REPLACE INTO facts_units(unit, module, source_file, toolchain, flags, defines, function_count) "
                "VALUES(?,?,?,?,?,?,?)",
                (
                    uname, str(u.get("module") or ""), str(u.get("source_file") or ""),
                    str(u.get("toolchain") or ""), json.dumps(u.get("flags") or []),
                    json.dumps(u.get("defines") or []), int(u.get("function_count") or 0),
                ),
            )
            conn.execute(
                "INSERT INTO facts_fts(name, kind, ref, tier, source) VALUES(?,?,?,?,?)",
                (uname, "unit", uname, "high", default_source),
            )
            un_count += 1

        gl_count = 0
        for g in globals_ or []:
            tref = store.norm_target(g.get("target_ref") or g.get("address"))
            name = str(g["name"])
            src = str(g.get("source") or default_source)
            tier = str(g.get("tier") or "high")
            conn.execute(
                "INSERT INTO facts_globals(target_ref, name, type, section, unit, tier, source) VALUES(?,?,?,?,?,?,?)",
                (tref, name, str(g.get("type") or ""), str(g.get("section") or ""), str(g.get("unit") or ""), tier, src),
            )
            conn.execute(
                "INSERT INTO facts_fts(name, kind, ref, tier, source) VALUES(?,?,?,?,?)",
                (name, "global", tref, tier, src),
            )
            gl_count += 1

        conn.execute("INSERT OR REPLACE INTO facts_meta(key, value) VALUES('built_at', ?)", (store.utc_now(),))
        conn.execute("INSERT OR REPLACE INTO facts_meta(key, value) VALUES('function_count', ?)", (str(fn_count),))
        conn.commit()
        conn.execute("VACUUM")
    finally:
        conn.close()

    os.replace(str(tmp), str(dest))
    return {"path": str(dest), "functions": fn_count, "types": ty_count, "units": un_count, "globals": gl_count}


def takedown(path: str | pathlib.Path) -> bool:
    p = pathlib.Path(path)
    if p.is_file():
        p.unlink()
        return True
    return False


def _containing_function(conn: sqlite3.Connection, addr: str) -> dict[str, Any] | None:
    """If `addr` falls inside a known function body [start, start + size), return its info."""
    if not addr.startswith("0x"):
        return None
    try:
        a = int(addr, 16)
    except ValueError:
        return None
    for r in conn.execute(
        "SELECT target_ref, address, name, size FROM facts_functions "
        "WHERE length(address) = ? AND address < ? ORDER BY address DESC LIMIT 4",
        (len(addr), addr),
    ).fetchall():
        sz = r["size"] or 0
        if sz <= 0:
            continue
        try:
            start = int(r["address"], 16)
        except ValueError:
            continue
        if start < a < start + sz:
            return {"target": r["target_ref"], "address": r["address"], "name": r["name"], "size": sz, "offset": f"+0x{a - start:x}"}
    return None


def _lookup_function_single(db_path: str, proj: str, tref: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    conn = open_readonly(db_path)
    if conn is None:
        return None, None
    try:
        meta = {r[0]: r[1] for r in conn.execute("SELECT key, value FROM facts_meta").fetchall()}
        row = conn.execute(
            "SELECT * FROM facts_functions WHERE target_ref = ? OR address = ? LIMIT 1", (tref, tref)
        ).fetchone()
        if not row:
            return None, _containing_function(conn, tref)
        fn = dict(row)
        for k in ("params", "locals", "inlined"):
            fn[k] = json.loads(fn[k] or "[]")
        unit = None
        if fn["unit"]:
            urow = conn.execute("SELECT * FROM facts_units WHERE unit = ?", (fn["unit"],)).fetchone()
            if urow:
                unit = dict(urow)
                unit["flags"] = json.loads(unit["flags"] or "[]")
                unit["defines"] = json.loads(unit["defines"] or "[]")
        cls = None
        if fn["class_name"]:
            crow = conn.execute("SELECT * FROM facts_types WHERE name = ? COLLATE NOCASE LIMIT 1", (fn["class_name"],)).fetchone()
            if crow:
                cls = dict(crow)
                cls["bases"] = json.loads(cls["bases"] or "[]")
                cls["fields"] = json.loads(cls["fields"] or "[]")
        return {
            "target": tref,
            "project": proj,
            "function": fn,
            "unit": unit,
            "type": cls,
            "provenance": {
                "source": fn["source"] or meta.get("source", ""),
                "credit": meta.get("credit", ""),
                "drop": meta.get("drop_id", ""),
                "project": proj,
                "tier": fn["tier"],
                "unverified": fn["tier"] in ("medium", "low"),
            },
            "cite": fn["cite"],
        }, None
    finally:
        conn.close()


def lookup_function(path: str | pathlib.Path, target: str, *, project: str = "") -> dict[str, Any]:
    dbs = _select_dbs(path, project)
    if not dbs:
        raise store.StoreError(404, NOT_LOADED)
    tref = store.norm_target(target)
    first_inside: tuple[str, dict[str, Any]] | None = None
    for d in dbs:
        res, inside = _lookup_function_single(d["path"], d["project"], tref)
        if res is not None:
            return res
        if inside and first_inside is None:
            first_inside = (d["project"], inside)
    if first_inside:
        proj, inside = first_inside
        inside_out = {**inside, "project": proj}
        raise store.StoreError(
            404,
            f"no function starts at {tref}; it is inside {inside['name']} ({inside['address']}, {inside['offset']}, {inside['size']} bytes)",
            {"inside": inside_out},
        )
    raise store.StoreError(404, f"no symbol facts found for {tref}")


def lookup_type(path: str | pathlib.Path, name: str, *, project: str = "") -> dict[str, Any]:
    dbs = _select_dbs(path, project)
    if not dbs:
        raise store.StoreError(404, NOT_LOADED)
    raw = (name or "").strip()
    cleaned = re.sub(r"^(?:class|struct|union|enum)\s+", "", raw, flags=re.I)
    cleaned = re.sub(r"^::", "", cleaned)
    cleaned = re.sub(r"^(?:RE|Spore)::", "", cleaned)
    all_hints: list[str] = []
    for d_info in dbs:
        conn = open_readonly(d_info["path"])
        if conn is None:
            continue
        try:
            row = conn.execute("SELECT * FROM facts_types WHERE name = ? COLLATE NOCASE LIMIT 1", (cleaned,)).fetchone()
            if row:
                d = dict(row)
                d["bases"] = json.loads(d["bases"] or "[]")
                d["fields"] = json.loads(d["fields"] or "[]")
                if d["name"] != raw:
                    d["resolved_from"] = raw
                return {"type": d, "project": d_info["project"]}
            esc = cleaned.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            for pat in (esc + "<%", esc + "%"):
                for r in conn.execute(
                    "SELECT DISTINCT name FROM facts_types WHERE name LIKE ? ESCAPE '\\' COLLATE NOCASE ORDER BY length(name), name LIMIT 10",
                    (pat,),
                ).fetchall():
                    if r[0] not in all_hints and len(all_hints) < 10:
                        all_hints.append(r[0])
        finally:
            conn.close()
    raise store.StoreError(404, f"type {raw!r} not found", {"did_you_mean": all_hints})


def lookup_unit(path: str | pathlib.Path, unit: str, limit: int = 500, *, project: str = "") -> dict[str, Any]:
    dbs = _select_dbs(path, project)
    if not dbs:
        raise store.StoreError(404, NOT_LOADED)
    u = (unit or "").strip()
    for d_info in dbs:
        conn = open_readonly(d_info["path"])
        if conn is None:
            continue
        try:
            urow = conn.execute("SELECT * FROM facts_units WHERE unit = ? COLLATE NOCASE", (u,)).fetchone()
            fns = conn.execute(
                "SELECT target_ref, name, size, tier, toolchain FROM facts_functions WHERE unit = ? COLLATE NOCASE ORDER BY target_ref LIMIT ?",
                (u, min(500, max(1, limit))),
            ).fetchall()
            if urow or fns:
                ud = dict(urow) if urow else {"unit": u, "flags": "[]", "defines": "[]"}
                ud["flags"] = json.loads(ud.get("flags") or "[]")
                ud["defines"] = json.loads(ud.get("defines") or "[]")
                return {"unit": ud, "project": d_info["project"], "functions": [dict(f) for f in fns]}
        finally:
            conn.close()
    raise store.StoreError(404, f"unit {u!r} not found")


def search_facts(path: str | pathlib.Path, text: str, limit: int = 25, *, project: str = "") -> list[dict[str, Any]]:
    dbs = _select_dbs(path, project)
    if not dbs:
        raise store.StoreError(404, NOT_LOADED)
    words = re.findall(r"[A-Za-z0-9_]{2,}", text or "")
    if not words:
        raise store.StoreError(400, "facts search requires at least one searchable word")
    fts_q = " AND ".join(f'"{w}"*' if i == len(words) - 1 else f'"{w}"' for i, w in enumerate(words))
    cap = min(60, max(1, int(limit or 25)))
    per_db = max(10, (cap + len(dbs) - 1) // len(dbs)) if len(dbs) > 1 else cap
    out: list[dict[str, Any]] = []
    for d_info in dbs:
        conn = open_readonly(d_info["path"])
        if conn is None:
            continue
        try:
            rows = conn.execute(
                "SELECT name, kind, ref, tier, source FROM facts_fts WHERE facts_fts MATCH ? LIMIT ?",
                (fts_q, per_db),
            ).fetchall()
            for r in rows:
                item = dict(r)
                item["project"] = d_info["project"]
                out.append(item)
        finally:
            conn.close()
    return out[:cap]


def summary(path: str | pathlib.Path, unit_limit: int = 100, *, project: str = "") -> dict[str, Any] | None:
    """Return read-only overview metadata, row counts, project list, and top modules/units for /facts UI."""
    all_dbs = list_facts_dbs(path)
    if not all_dbs:
        return None
    want = (project or "").strip().lower()
    if want:
        sel = [d for d in all_dbs if d["project"] == want]
        if not sel:
            return None
    else:
        sel = all_dbs

    counts = {"functions": 0, "types": 0, "units": 0, "globals": 0}
    units: list[dict[str, Any]] = []
    meta: dict[str, str] = {}
    per_u = max(20, unit_limit // len(sel)) if len(sel) > 1 else unit_limit
    for d_info in sel:
        conn = open_readonly(d_info["path"])
        if conn is None:
            continue
        try:
            m = {r[0]: r[1] for r in conn.execute("SELECT key, value FROM facts_meta").fetchall()}
            if len(sel) == 1:
                meta = m
            counts["functions"] += conn.execute("SELECT COUNT(*) FROM facts_functions").fetchone()[0]
            counts["types"] += conn.execute("SELECT COUNT(*) FROM facts_types").fetchone()[0]
            counts["units"] += conn.execute("SELECT COUNT(*) FROM facts_units").fetchone()[0]
            counts["globals"] += conn.execute("SELECT COUNT(*) FROM facts_globals").fetchone()[0]
            for u in conn.execute(
                "SELECT unit, module, source_file, toolchain, flags, function_count "
                "FROM facts_units ORDER BY function_count DESC, unit ASC LIMIT ?",
                (min(500, max(1, per_u)),),
            ).fetchall():
                ud = dict(u)
                ud["flags"] = json.loads(ud.get("flags") or "[]")
                ud["project"] = d_info["project"]
                units.append(ud)
        finally:
            conn.close()

    if len(sel) > 1:
        units.sort(key=lambda u: (-int(u.get("function_count") or 0), u["unit"]))
        units = units[:unit_limit]
        meta = {
            "source": f"{len(sel)} read-only project symbol databases",
            "credit": " · ".join(f"{d['title']} ({d['source']})" for d in sel),
            "built_at": max((d["built_at"] for d in sel if d["built_at"]), default=""),
        }
    return {
        "meta": meta,
        "counts": counts,
        "units": units,
        "projects": all_dbs,
        "active_project": want if want else ("all" if len(all_dbs) > 1 else all_dbs[0]["project"]),
    }


# ---------------------------------------------------------------------------
# Cross-Project Middleware Twin Matcher (v0.2.0)
# ---------------------------------------------------------------------------

TWIN_PRESETS: tuple[dict[str, str], ...] = (
    {"label": "Gamebryo NiNode", "query": "NiNode", "family": "Gamebryo"},
    {"label": "Gamebryo NiAVObject", "query": "NiAVObject", "family": "Gamebryo"},
    {"label": "Gamebryo NiStream", "query": "NiStream", "family": "Gamebryo"},
    {"label": "Bethesda TESForm", "query": "TESForm", "family": "Creation / Gamebryo"},
    {"label": "Bethesda TESObjectREFR", "query": "TESObjectREFR", "family": "Creation / Gamebryo"},
    {"label": "Bethesda BSFadeNode", "query": "BSFadeNode", "family": "Creation / Gamebryo"},
    {"label": "Havok hkReferencedObject", "query": "hkReferencedObject", "family": "Havok"},
    {"label": "Havok hkpWorld", "query": "hkpWorld", "family": "Havok"},
    {"label": "Scaleform String", "query": "Scaleform::String", "family": "Scaleform"},
    {"label": "JSystem J3DMaterial", "query": "J3DMaterial", "family": "Nintendo JSystem"},
    {"label": "JSystem JKRHeap", "query": "JKRHeap", "family": "Nintendo JSystem"},
    {"label": "Dolphin GXSet", "query": "GXSet", "family": "Dolphin SDK"},
    {"label": "Dolphin OSCreateThread", "query": "OSCreateThread", "family": "Dolphin SDK"},
    {"label": "N64 libultra osSendMesg", "query": "osSendMesg", "family": "N64 libultra"},
    {"label": "N64 libultra osCreateThread", "query": "osCreateThread", "family": "N64 libultra"},
    {"label": "GBA m4aSound", "query": "m4aSound", "family": "GBA Audio / pret"},
    {"label": "GBA AgbMain", "query": "AgbMain", "family": "GBA / pret"},
)

_CALL_CONV_RE = re.compile(
    r"\b(?:public|private|protected)\s*:|\b(?:virtual|static|inline|explicit|friend|__thiscall|__cdecl|__stdcall|__fastcall|__vectorcall|__ptr64|__unaligned)\b",
    re.I,
)
_QUAL_IDENT_RE = re.compile(
    r"([A-Za-z_~][A-Za-z0-9_~]*(?:::[A-Za-z_~][A-Za-z0-9_~]*|::operator\s*(?:\(\)|\[\]|new\[\]|delete\[\]|[+\-*/%=!<>&|^~]+))+|[A-Za-z_~][A-Za-z0-9_~]*)$"
)
_TIER_RANK = {"high": 0, "medium": 1, "low": 2}


def _strip_balanced_templates(s: str) -> str:
    """Remove <...> template parameter lists while leaving operator</operator> intact."""
    out: list[str] = []
    depth = 0
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "<" and not s[max(0, i - 8):i].endswith("operator"):
            depth += 1
        elif ch == ">" and depth > 0:
            depth -= 1
        elif depth == 0:
            out.append(ch)
        i += 1
    return "".join(out)


_MSVC_SPECIAL_OPS = {
    "?2": "operator new",
    "?3": "operator delete",
    "?4": "operator=",
    "?8": "operator==",
    "?9": "operator!=",
    "?A": "operator[]",
    "?R": "operator()",
    "?_U": "operator new[]",
    "?_V": "operator delete[]",
}


def _decode_msvc_mangled(s: str) -> str:
    """Decode common MSVC decorated function names (`?Method@Class@Ns@@...`) into `Ns::Class::Method`."""
    if not s.startswith("?"):
        return s
    # Ignore pure vftable / RTTI metadata entries (??_7, ??_R, ??_C, ??_G, ??_E)
    if re.match(r"^\?\?_[0-9A-Za-z]", s):
        return ""
    body = s[1:].split("@@", 1)[0]
    if not body:
        return ""
    if body.startswith(("?0", "?1")):
        kind = body[:2]
        rest_parts = [p for p in body[2:].split("@") if p]
        if not rest_parts:
            return ""
        scope = [p[2:] if p.startswith("?$") else p for p in reversed(rest_parts) if p and (not p.startswith("?") or p.startswith("?$"))]
        if not scope:
            return ""
        leaf = scope[-1] if kind == "?0" else ("~" + scope[-1])
        return "::".join([*scope, leaf])
    parts = [p for p in body.split("@") if p]
    if not parts:
        return ""
    head = parts[0]
    clean_scope: list[str] = []
    for p in reversed(parts[1:]):
        if p.startswith("?$"):
            clean_scope.append(p[2:])
        elif p and not p.startswith("?"):
            clean_scope.append(p)
    scope = clean_scope
    if head in _MSVC_SPECIAL_OPS:
        leaf = _MSVC_SPECIAL_OPS[head]
    elif head.startswith("?$"):
        leaf = head[2:]
    elif head.startswith("?"):
        return ""
    else:
        leaf = head
    if not leaf:
        return ""
    return "::".join([*scope, leaf]) if scope else leaf


_MWCC_SPECIAL_OPS = {
    "__nw": "operator new",
    "__dl": "operator delete",
    "__nwa": "operator new[]",
    "__dla": "operator delete[]",
    "__as": "operator=",
    "__eq": "operator==",
    "__ne": "operator!=",
    "__pl": "operator+",
    "__mi": "operator-",
    "__ml": "operator*",
    "__dv": "operator/",
    "__vc": "operator[]",
    "__cl": "operator()",
}


def decode_mwcc_mangled(s: str) -> tuple[str, str]:
    """Decode Metrowerks CodeWarrior C++ mangled names (`foo__11J3DMaterialFv`) -> `(clean_name, class_name)`."""
    raw = (s or "").strip()
    if not raw or raw.startswith("?"):
        return raw, ""
    if raw.startswith("__vt__") or raw.startswith("@"):
        return "", ""
    idx = raw.find("__", 1)
    if idx < 0:
        return raw, ""
    # Handle __ct__ / __dt__ / __nw__ prefixes where '__' begins at index 0
    if raw.startswith(("__ct__", "__dt__")):
        prefix = raw[:4]
        rest = raw[6:]
    elif raw.startswith("__") and raw[2:].find("__") > 0:
        end_op = raw.find("__", 2)
        op_tok = raw[:end_op]
        if op_tok in _MWCC_SPECIAL_OPS:
            prefix = op_tok
            rest = raw[end_op + 2:]
        else:
            return raw, ""
    else:
        prefix = raw[:idx]
        rest = raw[idx + 2:]

    if not rest:
        return raw, ""
    # Free function: func__F...
    if rest.startswith("F"):
        leaf = _MWCC_SPECIAL_OPS.get(prefix, prefix)
        return leaf, ""

    # Qualified class scope: Q<count><len><part>... or <len><Class>
    scope: list[str] = []
    pos = 0
    if rest.startswith("Q") and len(rest) >= 3 and rest[1].isdigit():
        cnt = int(rest[1])
        pos = 2
        for _ in range(cnt):
            m = re.match(r"(\d+)", rest[pos:])
            if not m:
                return raw, ""
            nlen = int(m.group(1))
            pos += len(m.group(1))
            part = rest[pos:pos + nlen]
            if len(part) != nlen:
                return raw, ""
            scope.append(part)
            pos += nlen
    elif rest[0].isdigit():
        m = re.match(r"(\d+)", rest)
        if not m:
            return raw, ""
        nlen = int(m.group(1))
        pos = len(m.group(1))
        part = rest[pos:pos + nlen]
        if len(part) != nlen:
            return raw, ""
        scope.append(part)
        pos += nlen
    else:
        return raw, ""

    # Remaining suffix should be a function signature (F/CF) or end of static member
    tail = rest[pos:]
    if tail and not tail.startswith(("F", "CF", "VF", "CVF")):
        return raw, ""

    cls = "::".join(scope)
    if prefix == "__ct":
        leaf = scope[-1]
    elif prefix == "__dt":
        leaf = "~" + scope[-1]
    else:
        leaf = _MWCC_SPECIAL_OPS.get(prefix, prefix)
    return f"{cls}::{leaf}", cls


def normalize_twin_key(name: str) -> tuple[str, str]:
    """Normalize a demangled, MSVC-mangled, or MWCC-mangled C++/C symbol into (canonical_lower, clean_display)."""
    s = (name or "").strip()
    if not s:
        return "", ""
    if s.startswith("?"):
        s = _decode_msvc_mangled(s)
        if not s:
            return "", ""
    elif "__" in s and "::" not in s and "(" not in s:
        mw_clean, _ = decode_mwcc_mangled(s)
        if not mw_clean:
            return "", ""
        s = mw_clean
    # Strip parameter list starting at the first '(' not belonging to operator()
    op_paren = s.find("operator()")
    if op_paren >= 0:
        cut = s.find("(", op_paren + len("operator()"))
    else:
        cut = s.find("(")
    if cut >= 0:
        s = s[:cut].strip()
    s = _CALL_CONV_RE.sub(" ", s)
    s = _strip_balanced_templates(s)
    s = re.sub(r"\s+", " ", s).strip()
    # Keep the qualified function/method identifier (dropping leading return type)
    m = _QUAL_IDENT_RE.search(s)
    if m:
        s = m.group(1).strip()
    s = re.sub(r"^::", "", s)
    s = re.sub(r"^(?:RE|Spore|App)::", "", s)
    s = re.sub(r"\s+", "", s)
    if len(s) < 3:
        return "", ""
    return s.lower(), s


def find_twins(
    path: str | pathlib.Path,
    query: str,
    *,
    min_projects: int = 2,
    limit: int = 40,
) -> dict[str, Any]:
    """Match shared middleware/engine symbols side-by-side across all mounted read-only facts DBs."""
    dbs = list_facts_dbs(path)
    if not dbs:
        raise store.StoreError(404, NOT_LOADED)
    raw_q = (query or "").strip()
    words = re.findall(r"[A-Za-z0-9_]{2,}", raw_q)
    if not words:
        raise store.StoreError(400, "twin matcher requires at least one searchable symbol token (e.g. NiNode, hkWorld)")
    fts_q = " AND ".join(f'"{w}"*' if i == len(words) - 1 else f'"{w}"' for i, w in enumerate(words))
    min_p = max(1, min(len(dbs), int(min_projects or 2)))
    cap = max(1, min(80, int(limit or 40)))
    q_norm, _ = normalize_twin_key(raw_q)

    # Group normalized symbol keys -> per-project best hit
    buckets: dict[str, dict[str, Any]] = {}
    scanned_rows = 0
    per_db_limit = 220

    for d_info in dbs:
        conn = open_readonly(d_info["path"])
        if conn is None:
            continue
        proj = d_info["project"]
        try:
            fts_rows = conn.execute(
                "SELECT ref, name FROM facts_fts WHERE kind = 'function' AND facts_fts MATCH ? LIMIT ?",
                (fts_q, per_db_limit),
            ).fetchall()
            if not fts_rows:
                continue
            refs = list(dict.fromkeys(r["ref"] for r in fts_rows if r["ref"]))
            # Fetch full function metadata in one batched IN query
            placeholders = ",".join("?" for _ in refs)
            fn_rows = conn.execute(
                f"SELECT target_ref, address, size, name, unit, toolchain, class_name, tier, source "
                f"FROM facts_functions WHERE target_ref IN ({placeholders})",
                refs,
            ).fetchall()
            scanned_rows += len(fn_rows)
            for fn in fn_rows:
                ckey, disp = normalize_twin_key(fn["name"])
                if not ckey:
                    continue
                b = buckets.get(ckey)
                if b is None:
                    cls_n = fn["class_name"] or (disp.rsplit("::", 1)[0] if "::" in disp else "")
                    b = {
                        "canonical": ckey,
                        "display": disp,
                        "class_name": cls_n,
                        "projects": {},
                    }
                    buckets[ckey] = b
                elif len(disp) > len(b["display"]) and "::" in disp:
                    b["display"] = disp
                hit = {
                    "project": proj,
                    "target_ref": fn["target_ref"],
                    "address": fn["address"] or fn["target_ref"],
                    "size": fn["size"],
                    "name": fn["name"],
                    "unit": fn["unit"],
                    "toolchain": fn["toolchain"],
                    "tier": fn["tier"],
                    "source": fn["source"],
                    "overloads": 1,
                }
                prev = b["projects"].get(proj)
                if prev is None:
                    b["projects"][proj] = hit
                else:
                    ov = int(prev.get("overloads") or 1) + 1
                    if _TIER_RANK.get(hit["tier"], 9) < _TIER_RANK.get(prev["tier"], 9):
                        hit["overloads"] = ov
                        b["projects"][proj] = hit
                    else:
                        prev["overloads"] = ov
        finally:
            conn.close()

    twins: list[dict[str, Any]] = []
    for b in buckets.values():
        pcnt = len(b["projects"])
        if pcnt < min_p:
            continue
        exact_rank = 0 if (q_norm and b["canonical"] == q_norm) else (1 if (q_norm and b["canonical"].startswith(q_norm)) else 2)
        twins.append({
            "canonical": b["canonical"],
            "display": b["display"],
            "class_name": b["class_name"],
            "project_count": pcnt,
            "projects": b["projects"],
            "_sort": (-pcnt, exact_rank, b["display"].lower()),
        })

    twins.sort(key=lambda x: x["_sort"])
    twins = twins[:cap]
    for t in twins:
        t.pop("_sort", None)

    active_projs = [
        {"project": d["project"], "title": d["title"], "functions": d["functions"]}
        for d in dbs
    ]
    return {
        "query": raw_q,
        "min_projects": min_p,
        "projects": active_projs,
        "scanned_functions": scanned_rows,
        "twin_count": len(twins),
        "twins": twins,
    }


# ---------------------------------------------------------------------------
# Cross-Game Struct / Class Layout Diff (v0.4.0)
# ---------------------------------------------------------------------------

TYPE_DIFF_PRESETS: tuple[dict[str, str], ...] = (
    {"label": "NiNode", "name": "NiNode", "family": "Gamebryo"},
    {"label": "NiAVObject", "name": "NiAVObject", "family": "Gamebryo"},
    {"label": "NiObjectNET", "name": "NiObjectNET", "family": "Gamebryo"},
    {"label": "NiMatrix3", "name": "NiMatrix3", "family": "Gamebryo"},
    {"label": "TESForm", "name": "TESForm", "family": "Bethesda"},
    {"label": "TESObjectREFR", "name": "TESObjectREFR", "family": "Bethesda"},
    {"label": "BSFadeNode", "name": "BSFadeNode", "family": "Bethesda"},
    {"label": "hkReferencedObject", "name": "hkReferencedObject", "family": "Havok"},
    {"label": "hkpWorld", "name": "hkpWorld", "family": "Havok"},
    {"label": "hkpRigidBody", "name": "hkpRigidBody", "family": "Havok"},
    {"label": "hkVector4f", "name": "hkVector4f", "family": "Havok"},
)


def _parse_offset_int(raw: Any) -> int:
    if isinstance(raw, int):
        return raw
    s = str(raw or "0").strip().lower()
    if s.startswith("+"):
        s = s[1:].strip()
    try:
        return int(s, 0)
    except ValueError:
        try:
            return int(s, 16)
        except ValueError:
            return 0


def _norm_type_str(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "").strip())


def diff_type_layouts(
    path: str | pathlib.Path,
    name: str,
) -> dict[str, Any]:
    """Compare a C++ class/struct/union layout (size, bases, member fields & byte offsets) across all mounted facts DBs."""
    dbs = list_facts_dbs(path)
    if not dbs:
        raise store.StoreError(404, NOT_LOADED)
    raw = (name or "").strip()
    if not raw:
        raise store.StoreError(400, "type name is required (e.g. NiNode, TESForm, hkReferencedObject)")
    cleaned = re.sub(r"^(?:class|struct|union|enum)\s+", "", raw, flags=re.I)
    cleaned = re.sub(r"^::", "", cleaned)
    cleaned = re.sub(r"^(?:RE|Spore)::", "", cleaned)

    matched_projects: list[dict[str, Any]] = []
    type_projects: list[dict[str, Any]] = []
    all_hints: list[str] = []

    for d_info in dbs:
        conn = open_readonly(d_info["path"])
        if conn is None:
            continue
        try:
            ty_cnt = conn.execute("SELECT COUNT(*) FROM facts_types").fetchone()[0]
            if ty_cnt > 0:
                type_projects.append({
                    "project": d_info["project"],
                    "title": d_info["title"],
                    "types": ty_cnt,
                })
            else:
                continue
            row = conn.execute(
                "SELECT * FROM facts_types WHERE name = ? COLLATE NOCASE ORDER BY (CASE WHEN fields != '[]' THEN 0 ELSE 1 END), COALESCE(size, 0) DESC LIMIT 1",
                (cleaned,),
            ).fetchone()
            if row:
                d = dict(row)
                bases = json.loads(d.get("bases") or "[]")
                raw_fields = json.loads(d.get("fields") or "[]")
                norm_fields: list[dict[str, Any]] = []
                for fl in raw_fields:
                    if not isinstance(fl, dict):
                        continue
                    oi = _parse_offset_int(fl.get("offset"))
                    norm_fields.append({
                        "offset": f"0x{oi:x}",
                        "offset_int": oi,
                        "type": _norm_type_str(str(fl.get("type") or "")),
                        "name": str(fl.get("name") or "").strip(),
                    })
                matched_projects.append({
                    "project": d_info["project"],
                    "title": d_info["title"],
                    "name": d["name"],
                    "kind": d.get("kind") or "struct",
                    "size": d.get("size"),
                    "size_hex": f"0x{int(d['size']):x}" if isinstance(d.get("size"), int) else "?",
                    "bases": [str(b) for b in bases],
                    "fields": norm_fields,
                    "field_count": len(norm_fields),
                    "method_count": d.get("method_count"),
                    "header": d.get("header") or "",
                    "source": d.get("source") or d_info["source"],
                })
            else:
                esc = cleaned.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                for pat in (esc + "%", "%" + esc + "%"):
                    for r in conn.execute(
                        "SELECT DISTINCT name FROM facts_types WHERE name LIKE ? ESCAPE '\\' COLLATE NOCASE ORDER BY length(name), name LIMIT 8",
                        (pat,),
                    ).fetchall():
                        if r[0] not in all_hints and len(all_hints) < 12:
                            all_hints.append(r[0])
                    if len(all_hints) >= 8:
                        break
        finally:
            conn.close()

    # Align member fields across matched projects by field name (preserving offset order)
    buckets: dict[str, dict[str, Any]] = {}
    for p_idx, mp in enumerate(matched_projects):
        pid = mp["project"]
        seen_in_proj: dict[str, int] = {}
        for f_idx, fl in enumerate(mp["fields"]):
            fname = fl["name"] or f"field_{fl['offset']}"
            base_key = fname.lower()
            occ = seen_in_proj.get(base_key, 0) + 1
            seen_in_proj[base_key] = occ
            key = base_key if occ == 1 else f"{base_key}#{occ}"
            b = buckets.get(key)
            if b is None:
                b = {
                    "field": fname if occ == 1 else f"{fname} #{occ}",
                    "min_offset": fl["offset_int"],
                    "first_order": (p_idx, f_idx),
                    "projects": {},
                }
                buckets[key] = b
            else:
                if fl["offset_int"] < b["min_offset"]:
                    b["min_offset"] = fl["offset_int"]
            b["projects"][pid] = {
                "offset": fl["offset"],
                "offset_int": fl["offset_int"],
                "type": fl["type"],
                "name": fl["name"],
            }

    n_matched = len(matched_projects)
    baseline_pid = matched_projects[0]["project"] if matched_projects else ""
    status_counts = {"MATCH": 0, "SHIFTED": 0, "TYPE_DIFF": 0, "ONLY_IN": 0, "SINGLE": 0}
    aligned_rows: list[dict[str, Any]] = []

    for b in buckets.values():
        pmap = b["projects"]
        offs = {v["offset_int"] for v in pmap.values()}
        types_set = {v["type"].lower() for v in pmap.values()}
        if n_matched <= 1:
            st = "SINGLE"
            delta = 0
        elif len(pmap) < n_matched and len(pmap) == 1:
            st = "ONLY_IN"
            delta = 0
        elif len(offs) > 1:
            st = "SHIFTED"
            delta = max(offs) - min(offs)
        elif len(types_set) > 1:
            st = "TYPE_DIFF"
            delta = 0
        elif len(pmap) < n_matched:
            st = "ONLY_IN"
            delta = 0
        else:
            st = "MATCH"
            delta = 0
        status_counts[st] = status_counts.get(st, 0) + 1

        # Compute signed offset delta vs first present project (prefer baseline_pid if present)
        ref_off = pmap[baseline_pid]["offset_int"] if baseline_pid in pmap else min(offs)
        proj_cells: dict[str, dict[str, Any]] = {}
        for pid, cell in pmap.items():
            d_off = cell["offset_int"] - ref_off
            proj_cells[pid] = {
                **cell,
                "delta": d_off,
                "delta_hex": (f"+0x{d_off:x}" if d_off > 0 else (f"-0x{-d_off:x}" if d_off < 0 else "0")),
            }

        aligned_rows.append({
            "field": b["field"],
            "status": st,
            "min_offset": b["min_offset"],
            "max_shift": delta,
            "present_count": len(pmap),
            "projects": proj_cells,
            "_sort": (b["min_offset"], b["first_order"][0], b["first_order"][1], b["field"].lower()),
        })

    aligned_rows.sort(key=lambda r: r["_sort"])
    for r in aligned_rows:
        r.pop("_sort", None)

    sizes = [int(mp["size"]) for mp in matched_projects if isinstance(mp.get("size"), int)]
    return {
        "query": raw,
        "resolved_name": cleaned,
        "matched_count": n_matched,
        "projects": [
            {
                "project": mp["project"],
                "title": mp["title"],
                "name": mp["name"],
                "kind": mp["kind"],
                "size": mp["size"],
                "size_hex": mp["size_hex"],
                "bases": mp["bases"],
                "field_count": mp["field_count"],
                "method_count": mp["method_count"],
                "header": mp["header"],
                "source": mp["source"],
            }
            for mp in matched_projects
        ],
        "available_type_projects": type_projects,
        "size_min": min(sizes) if sizes else None,
        "size_max": max(sizes) if sizes else None,
        "size_delta": (max(sizes) - min(sizes)) if len(sizes) >= 2 else 0,
        "status_counts": status_counts,
        "field_rows": aligned_rows,
        "did_you_mean": all_hints if not matched_projects else [],
    }
