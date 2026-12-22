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
    "zeldaret-botw": "Zelda: Breath of the Wild (Switch)",
    "odyssey": "Super Mario Odyssey (Switch)",
    "sotn-ps1": "Castlevania: SOTN (PS1)",
    "pokeheartgold": "Pokemon HeartGold (NDS)",
    "pokemon-y-3ds": "Pokemon Y (3DS CRO0)",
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
    {"label": "Switch sead::SafeString", "query": "sead::SafeStringBase", "family": "Nintendo Switch sead"},
    {"label": "Switch sead::Heap", "query": "sead::Heap", "family": "Nintendo Switch sead"},
    {"label": "Switch nn::os", "query": "nn::os", "family": "Nintendo Switch SDK"},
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


def decode_itanium_mangled(s: str) -> tuple[str, str]:
    """Decode common Itanium C++ ABI mangled names (`_ZN4sead14SafeStringBaseIcED2Ev`) -> `(clean_name, class_name)`.

    Pure-Python stdlib decoder focused on extracting clean qualified class/method names for
    cross-game twin matching (Switch AArch64, 3DS ARM11, PS2/PS3/Linux GCC & Clang).
    """
    raw = (s or "").strip()
    if not raw.startswith("_Z"):
        return raw, ""
    # Skip vtables, RTTI typeinfo/name, thunks, guard variables
    if raw.startswith(("_ZTV", "_ZTI", "_ZTS", "_ZTT", "_ZGV")):
        return "", ""
    pos = 2
    n = len(raw)
    # Skip virtual thunk prefix `_ZThn..._` / `_ZTv..._`
    if raw.startswith(("_ZTh", "_ZTv")):
        us = raw.find("_", 4)
        if us < 0:
            return "", ""
        pos = us + 1

    # Nested name: `_ZN...E` or `_ZNK...E`
    if pos < n and raw[pos] == "N":
        pos += 1
        while pos < n and raw[pos] in ("K", "V", "r", "R", "O"):
            pos += 1
        parts: list[str] = []
        while pos < n and raw[pos] != "E":
            ch = raw[pos]
            if ch == "S":
                # Standard abbreviations (`St` -> `std`, `Ss` -> `std::string`, `S_` / `S0_` backrefs)
                if pos + 1 < n and raw[pos + 1] == "t":
                    parts.append("std")
                    pos += 2
                    continue
                if pos + 1 < n and raw[pos + 1] == "s":
                    parts.extend(["std", "string"])
                    pos += 2
                    continue
                end_s = raw.find("_", pos + 1)
                if end_s < 0:
                    break
                pos = end_s + 1
                continue
            if ch == "I":
                # Skip balanced template arguments `I...E`
                depth = 1
                pos += 1
                while pos < n and depth > 0:
                    if raw[pos] == "I":
                        depth += 1
                        pos += 1
                    elif raw[pos] == "E":
                        depth -= 1
                        pos += 1
                    elif raw[pos].isdigit():
                        m = re.match(r"(\d+)", raw[pos:])
                        if m:
                            ln = int(m.group(1))
                            pos += len(m.group(1)) + ln
                        else:
                            pos += 1
                    else:
                        pos += 1
                continue
            if ch == "L":
                pos += 1
                continue
            if ch.isdigit():
                m = re.match(r"(\d+)", raw[pos:])
                if not m:
                    break
                ln = int(m.group(1))
                pos += len(m.group(1))
                ident = raw[pos:pos + ln]
                if len(ident) != ln:
                    break
                parts.append(ident)
                pos += ln
                continue
            if ch == "C" and pos + 1 < n and raw[pos + 1] in ("1", "2", "3"):
                if parts:
                    parts.append(parts[-1])
                pos += 2
                continue
            if ch == "D" and pos + 1 < n and raw[pos + 1] in ("0", "1", "2"):
                if parts:
                    parts.append("~" + parts[-1])
                pos += 2
                continue
            # Operator codes (`aS`, `eq`, `ne`, `ix`, `cl`, `nw`, `dl`, etc.)
            _IT_OPS = {
                "nw": "operator new", "na": "operator new[]", "dl": "operator delete", "da": "operator delete[]",
                "aS": "operator=", "eq": "operator==", "ne": "operator!=", "ix": "operator[]", "cl": "operator()",
                "pl": "operator+", "mi": "operator-", "ml": "operator*", "dv": "operator/",
            }
            if pos + 2 <= n and raw[pos:pos + 2] in _IT_OPS:
                parts.append(_IT_OPS[raw[pos:pos + 2]])
                pos += 2
                continue
            break
        if not parts:
            return raw, ""
        cls = "::".join(parts[:-1]) if len(parts) >= 2 else ""
        return "::".join(parts), cls

    # Unscoped top-level function: `_Z<len><name>...`
    if pos < n and raw[pos] == "L":
        pos += 1
    m = re.match(r"(\d+)", raw[pos:])
    if m:
        ln = int(m.group(1))
        ident = raw[pos + len(m.group(1)):pos + len(m.group(1)) + ln]
        if len(ident) == ln:
            return ident, ""
    return raw, ""


def normalize_twin_key(name: str) -> tuple[str, str]:
    """Normalize a demangled, MSVC-mangled, MWCC-mangled, or Itanium-mangled C++/C symbol into (canonical_lower, clean_display)."""
    s = (name or "").strip()
    if not s:
        return "", ""
    if s.startswith("?"):
        s = _decode_msvc_mangled(s)
        if not s:
            return "", ""
    elif s.startswith("_Z"):
        it_clean, _ = decode_itanium_mangled(s)
        if not it_clean:
            return "", ""
        s = it_clean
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


_BASE_OFF_RE = re.compile(r"^(?:virtual\s+)?(.+?)(?:\s*\(\+?(-?(?:0x)?[0-9a-fA-F]+)\))?$")
_ARR_DIM_RE = re.compile(r"^(.+?)\[(\d+)(B)?\]$")

_PRIMITIVE_TYPE_SIZES: dict[str, int] = {
    "bool": 1, "char": 1, "signed char": 1, "unsigned char": 1, "int8_t": 1, "uint8_t": 1, "byte": 1,
    "short": 2, "unsigned short": 2, "wchar_t": 2, "char16_t": 2, "int16_t": 2, "uint16_t": 2, "bool16": 2,
    "int": 4, "unsigned int": 4, "long": 4, "unsigned long": 4, "float": 4, "hresult": 4,
    "int32_t": 4, "uint32_t": 4, "char32_t": 4, "bool32": 4,
    "double": 8, "__int64": 8, "unsigned __int64": 8, "long long": 8, "unsigned long long": 8,
    "int64_t": 8, "uint64_t": 8, "bool64": 8,
}


def _parse_base_entry(raw: str) -> tuple[str, int, bool]:
    """Parse `'NiAVObject'`, `'BaseB (+0x10)'`, or `'virtual BaseC'` -> `(name, offset_int, is_virtual)`."""
    s = (raw or "").strip()
    is_virt = s.lower().startswith("virtual ")
    m = _BASE_OFF_RE.match(s)
    if not m:
        return s, 0, is_virt
    bname = m.group(1).strip()
    boff = _parse_offset_int(m.group(2)) if m.group(2) else 0
    return bname, boff, is_virt


def _infer_ptr_size(project: str, meta: dict[str, str] | None = None) -> int:
    p = (project or "").lower()
    src = ((meta or {}).get("credit") or "") + " " + ((meta or {}).get("source") or "")
    if any(k in p for k in ("f4decomp", "oblivion-remastered", "x64", "arm64", "aarch64")) or "arch=x64" in src.lower() or "win64" in src.lower():
        return 8
    return 4


def _estimate_type_size(type_str: str, ptr_size: int, conn: sqlite3.Connection | None = None, size_memo: dict[str, int] | None = None) -> int:
    """Best-effort byte size of a member type for padding gap calculation."""
    t = _norm_type_str(type_str)
    if not t:
        return 0
    # Strip leading const/volatile qualifiers
    t_clean = re.sub(r"^(?:const|volatile)\s+", "", t).strip()
    # Bitfield like `unsigned int:3 @0` -> 0 (multiple bitfields share the same backing unit)
    if ":" in t_clean and " @" in t_clean:
        return 0
    # Pointer or reference
    if t_clean.endswith(("*", "&", "* const", "& const")) or "(*)" in t_clean:
        return ptr_size
    # Array `elem[N]` or `elem[NB]`
    ma = _ARR_DIM_RE.match(t_clean)
    if ma:
        elem_t, count_s, is_bytes = ma.group(1).strip(), ma.group(2), ma.group(3)
        cnt = int(count_s)
        if is_bytes:
            return cnt
        esz = _estimate_type_size(elem_t, ptr_size, conn, size_memo)
        return esz * cnt if esz > 0 else 0
    low = t_clean.lower()
    if low in _PRIMITIVE_TYPE_SIZES:
        return _PRIMITIVE_TYPE_SIZES[low]
    if size_memo is not None and low in size_memo:
        return size_memo[low]
    if conn is not None:
        r = conn.execute(
            "SELECT size FROM facts_types WHERE name = ? COLLATE NOCASE AND size IS NOT NULL AND size > 0 ORDER BY size DESC LIMIT 1",
            (t_clean,),
        ).fetchone()
        if r and isinstance(r[0], int):
            if size_memo is not None:
                size_memo[low] = r[0]
            return r[0]
    return 0


def _flatten_type_in_conn(
    conn: sqlite3.Connection,
    name: str,
    *,
    project: str,
    ptr_size: int,
    max_depth: int = 12,
) -> dict[str, Any] | None:
    """Recursively flatten a type's inheritance tree inside one open read-only facts DB."""
    cleaned = re.sub(r"^(?:class|struct|union|enum)\s+", "", (name or "").strip(), flags=re.I)
    cleaned = re.sub(r"^::", "", cleaned)
    cleaned = re.sub(r"^(?:RE|Spore)::", "", cleaned)
    row = conn.execute(
        "SELECT * FROM facts_types WHERE name = ? COLLATE NOCASE ORDER BY (CASE WHEN fields != '[]' THEN 0 ELSE 1 END), COALESCE(size, 0) DESC LIMIT 1",
        (cleaned,),
    ).fetchone()
    if not row:
        return None
    root = dict(row)
    root_kind = root.get("kind") or "struct"
    root_size = root.get("size")
    root_bases = [str(b) for b in json.loads(root.get("bases") or "[]")]
    root_fields = json.loads(root.get("fields") or "[]")

    if root_kind == "enum":
        return {
            "name": root["name"],
            "kind": "enum",
            "size": root_size,
            "size_hex": f"0x{int(root_size):x}" if isinstance(root_size, int) else "?",
            "underlying_type": root_bases[0] if root_bases else "int",
            "bases": root_bases,
            "inheritance_chain": [{"name": root["name"], "offset": 0, "offset_hex": "0x0", "size": root_size, "kind": "enum", "field_count": len(root_fields), "resolved": True}],
            "fields": [
                {"offset": str(fl.get("offset", "0")), "offset_int": _parse_offset_int(fl.get("offset")), "type": "enumerator", "name": str(fl.get("name", "")), "owner": root["name"], "size": 0}
                for fl in root_fields if isinstance(fl, dict)
            ],
            "method_count": root.get("method_count"),
            "header": root.get("header") or "",
            "source": root.get("source") or "",
            "ptr_size": ptr_size,
        }

    chain: list[dict[str, Any]] = []
    flat_fields: list[tuple[int, int, int, dict[str, Any]]] = []
    visited: set[tuple[str, int]] = set()
    size_memo: dict[str, int] = {}
    order = 0

    def walk(tname: str, base_off: int, depth: int) -> None:
        nonlocal order
        key = (tname.lower(), base_off)
        if depth > max_depth or key in visited:
            return
        visited.add(key)
        trow = conn.execute(
            "SELECT * FROM facts_types WHERE name = ? COLLATE NOCASE ORDER BY (CASE WHEN fields != '[]' THEN 0 ELSE 1 END), COALESCE(size, 0) DESC LIMIT 1",
            (tname,),
        ).fetchone()
        if not trow:
            chain.append({
                "name": tname,
                "offset": base_off,
                "offset_hex": f"0x{base_off:x}",
                "size": None,
                "kind": "unknown",
                "field_count": 0,
                "resolved": False,
                "depth": depth,
            })
            return
        td = dict(trow)
        tbases = [str(b) for b in json.loads(td.get("bases") or "[]")]
        tfields = json.loads(td.get("fields") or "[]")
        # Walk base classes first so root ancestors appear first in inheritance_chain
        for bstr in tbases:
            bname, boff, is_virt = _parse_base_entry(bstr)
            if not bname or is_virt:
                continue
            walk(bname, base_off + boff, depth + 1)
        chain.append({
            "name": td["name"],
            "offset": base_off,
            "offset_hex": f"0x{base_off:x}",
            "size": td.get("size"),
            "kind": td.get("kind") or "struct",
            "field_count": len(tfields),
            "resolved": True,
            "depth": depth,
        })
        for fl in tfields:
            if not isinstance(fl, dict):
                continue
            rel_oi = _parse_offset_int(fl.get("offset"))
            abs_oi = base_off + rel_oi
            tstr = _norm_type_str(str(fl.get("type") or ""))
            fsz = _estimate_type_size(tstr, ptr_size, conn, size_memo)
            flat_fields.append((
                abs_oi,
                -depth,  # deeper base class comes before derived if tied at same offset
                order,
                {
                    "offset": f"0x{abs_oi:x}",
                    "offset_int": abs_oi,
                    "type": tstr,
                    "name": str(fl.get("name") or "").strip(),
                    "owner": td["name"],
                    "size": fsz,
                },
            ))
            order += 1

    walk(root["name"], 0, 0)
    flat_fields.sort(key=lambda x: (x[0], x[1], x[2]))
    return {
        "name": root["name"],
        "kind": root_kind,
        "size": root_size,
        "size_hex": f"0x{int(root_size):x}" if isinstance(root_size, int) else "?",
        "bases": root_bases,
        "inheritance_chain": chain,
        "fields": [x[3] for x in flat_fields],
        "direct_field_count": len(root_fields),
        "field_count": len(flat_fields),
        "method_count": root.get("method_count"),
        "header": root.get("header") or "",
        "source": root.get("source") or "",
        "ptr_size": ptr_size,
    }


def flatten_type_layout(
    path: str | pathlib.Path,
    name: str,
    *,
    project: str = "",
) -> dict[str, Any]:
    """Return a type's full flattened layout walking `LF_BCLASS` inheritance bases recursively."""
    dbs = _select_dbs(path, project)
    if not dbs:
        raise store.StoreError(404, NOT_LOADED)
    raw = (name or "").strip()
    if not raw:
        raise store.StoreError(400, "type name is required")

    best: dict[str, Any] | None = None
    siblings: list[dict[str, Any]] = []
    for d_info in dbs:
        conn = open_readonly(d_info["path"])
        if conn is None:
            continue
        try:
            meta = {r[0]: r[1] for r in conn.execute("SELECT key, value FROM facts_meta").fetchall()}
            psz = _infer_ptr_size(d_info["project"], meta)
            res = _flatten_type_in_conn(conn, raw, project=d_info["project"], ptr_size=psz)
            if res is not None:
                entry = {"project": d_info["project"], "title": d_info["title"], **res}
                siblings.append({
                    "project": d_info["project"],
                    "title": d_info["title"],
                    "size": res["size"],
                    "size_hex": res["size_hex"],
                    "fields": len(res["fields"]),
                })
                if best is None or (len(res["fields"]) > len(best["fields"])):
                    best = entry
        finally:
            conn.close()
    if best is None:
        raise store.StoreError(404, f"type {raw!r} not found in mounted facts databases")
    best["siblings"] = siblings
    return best


def _sanitize_cpp_ident(name: str, fallback: str = "field") -> str:
    s = re.sub(r"[^A-Za-z0-9_]", "_", (name or "").strip())
    if not s or s[0].isdigit():
        s = f"{fallback}_{s}" if s else fallback
    if s in ("class", "struct", "union", "enum", "template", "operator", "new", "delete", "default", "register", "static", "virtual", "public", "private", "protected", "friend", "namespace", "typename"):
        s += "_"
    return s


def _format_cpp_member(type_str: str, field_name: str) -> str:
    """Format a C++ field declaration cleanly (moving `[N]` array brackets after the field name)."""
    t = _norm_type_str(type_str) or "uint8_t"
    # Bitfield `unsigned int:3 @0` -> `unsigned int name : 3;`
    m_bf = re.match(r"^(.+?):(\d+)\s*@\d+$", t)
    if m_bf:
        return f"{m_bf.group(1).strip()} {field_name} : {m_bf.group(2)};"
    # Array `float[3]` or `NiBound[24B]`
    ma = _ARR_DIM_RE.match(t)
    if ma:
        elem_t, cnt_s, is_bytes = ma.group(1).strip(), ma.group(2), ma.group(3)
        if is_bytes:
            return f"uint8_t {field_name}[{cnt_s}];  /* {elem_t} */"
        return f"{elem_t} {field_name}[{cnt_s}];"
    # Function pointer `void(*)`
    if "(*)" in t:
        return t.replace("(*)", f"(*{field_name})", 1) + ";"
    return f"{t} {field_name};"


def generate_cpp_header(
    path: str | pathlib.Path,
    name: str,
    *,
    project: str = "",
    flatten: bool = True,
) -> dict[str, Any]:
    """Generate a clean-room C++ skeleton header with padding gaps and static_assert(sizeof/offsetof) checks."""
    flat = flatten_type_layout(path, name, project=project)
    tname = flat["name"]
    safe_struct = tname.split("::")[-1]
    safe_ident = _sanitize_cpp_ident(safe_struct, "Type")
    proj = flat["project"]
    title = flat["title"]
    kind = flat["kind"]
    sz = flat.get("size")
    psz = int(flat.get("ptr_size") or 4)
    sibs = flat.get("siblings") or []

    lines: list[str] = [
        f"// Clean-room layout stub generated by The Open Decompilation Library (ODL)",
        f"// Type: {tname} ({kind})  |  Project: {title} ({proj})",
        f"// Source: {flat.get('source') or proj} (read-only PDB TPI metadata; zero game code)",
    ]
    if len(sibs) > 1:
        sib_s = ", ".join(f"{s['project']}={s['size_hex']} ({s['fields']}f)" for s in sibs)
        lines.append(f"// Cross-game sizes: {sib_s}")
    lines.append("#pragma once")
    lines.append("#include <cstddef>")
    lines.append("#include <cstdint>")
    lines.append("")

    if kind == "enum":
        utype = flat.get("underlying_type") or "int"
        lines.append(f"enum {safe_ident} : {utype} {{")
        for fl in flat.get("fields") or []:
            val = fl["offset_int"]
            hex_c = f"  // 0x{val:X}" if val >= 10 else ""
            lines.append(f"    {_sanitize_cpp_ident(fl['name'], 'ENUM')} = {val},{hex_c}")
        lines.append("};")
        if isinstance(sz, int) and sz > 0:
            lines.append(f'static_assert(sizeof({safe_ident}) == 0x{sz:X}, "{safe_ident} size mismatch");')
        return {
            "project": proj,
            "title": title,
            "name": tname,
            "kind": kind,
            "size": sz,
            "size_hex": flat["size_hex"],
            "flatten": flatten,
            "inheritance_chain": flat["inheritance_chain"],
            "field_count": len(flat.get("fields") or []),
            "siblings": sibs,
            "header_cpp": "\n".join(lines) + "\n",
        }

    # Choose flattened vs direct fields
    all_fields = flat.get("fields") or []
    use_fields = all_fields if flatten else [f for f in all_fields if f.get("owner", "").lower() == tname.lower()]
    kw = "union" if kind == "union" else "struct"

    if flatten:
        chain_s = " -> ".join(c["name"] for c in flat["inheritance_chain"])
        if len(flat["inheritance_chain"]) > 1:
            lines.append(f"// Flattened inheritance chain: {chain_s}")
        lines.append(f"{kw} {safe_ident} {{")
    else:
        bases_s = ", ".join(f"public {b.split(' (')[0]}" for b in (flat.get("bases") or []) if not b.startswith("virtual "))
        lines.append(f"{kw} {safe_ident}" + (f" : {bases_s}" if bases_s else "") + " {")

    asserts: list[tuple[str, int]] = []
    seen_names: dict[str, int] = {}
    cur_off = 0
    if not flatten and use_fields:
        # Start cursor at first direct field offset (base subobject occupies 0..cur_off)
        cur_off = use_fields[0]["offset_int"]
    elif flatten and kind != "union" and use_fields and use_fields[0]["offset_int"] > 0:
        first_off = use_fields[0]["offset_int"]
        if first_off == psz and (flat.get("method_count") or len(flat["inheritance_chain"]) > 1):
            lines.append(f"    void* __vfptr;  // +0x0 (vtable pointer, {psz}B)")
            cur_off = psz
        else:
            lines.append(f"    uint8_t pad_0x0[0x{first_off:X}];  // +0x0..+0x{first_off:X}")
            cur_off = first_off

    last_owner = ""
    for idx_f, fl in enumerate(use_fields):
        oi = fl["offset_int"]
        owner = fl.get("owner") or tname
        if flatten and owner != last_owner:
            lines.append(f"    // --- {owner} ---")
            last_owner = owner
        if kind != "union" and oi > cur_off:
            gap = oi - cur_off
            lines.append(f"    uint8_t pad_0x{cur_off:X}[0x{gap:X}];  // +0x{cur_off:X}..+0x{oi:X}")
            cur_off = oi
        base_nm = _sanitize_cpp_ident(fl["name"], f"field_0x{oi:x}")
        cnt = seen_names.get(base_nm, 0) + 1
        seen_names[base_nm] = cnt
        fname = base_nm if cnt == 1 else f"{base_nm}_{cnt}"
        decl = _format_cpp_member(fl["type"], fname)
        lines.append(f"    {decl:<48} // +0x{oi:X}")
        is_bf = ":" in fl["type"] and " @" in fl["type"]
        if not is_bf and len(asserts) < 16 and (idx_f == 0 or idx_f == len(use_fields) - 1 or owner.lower() == tname.lower() or idx_f % 4 == 0):
            asserts.append((fname, oi))

        est_sz = int(fl.get("size") or 0)
        if kind != "union":
            if est_sz > 0:
                cur_off = max(cur_off, oi + est_sz)
            elif idx_f + 1 < len(use_fields) and use_fields[idx_f + 1]["offset_int"] > oi:
                # Unknown nested struct size: advance cursor cleanly to next field without false pad warning
                cur_off = max(cur_off, use_fields[idx_f + 1]["offset_int"])
            elif isinstance(sz, int) and sz > oi:
                cur_off = sz

    if kind != "union" and isinstance(sz, int) and sz > cur_off:
        tail_gap = sz - cur_off
        lines.append(f"    uint8_t pad_0x{cur_off:X}[0x{tail_gap:X}];  // +0x{cur_off:X}..+0x{sz:X} (tail)")

    lines.append("};")
    if isinstance(sz, int) and sz > 0:
        lines.append(f'static_assert(sizeof({safe_ident}) == 0x{sz:X}, "{safe_ident} size mismatch");')
    for aname, aoff in asserts:
        lines.append(f'static_assert(offsetof({safe_ident}, {aname}) == 0x{aoff:X}, "{safe_ident}::{aname} offset mismatch");')

    return {
        "project": proj,
        "title": title,
        "name": tname,
        "kind": kind,
        "size": sz,
        "size_hex": flat["size_hex"],
        "flatten": flatten,
        "inheritance_chain": flat["inheritance_chain"],
        "field_count": len(use_fields),
        "siblings": sibs,
        "header_cpp": "\n".join(lines) + "\n",
    }


def diff_type_layouts(
    path: str | pathlib.Path,
    name: str,
    *,
    flatten: bool = False,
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
                if flatten and (d.get("kind") or "struct") != "enum":
                    meta = {r[0]: r[1] for r in conn.execute("SELECT key, value FROM facts_meta").fetchall()}
                    psz = _infer_ptr_size(d_info["project"], meta)
                    fl_res = _flatten_type_in_conn(conn, d["name"], project=d_info["project"], ptr_size=psz)
                    norm_fields = fl_res["fields"] if fl_res else []
                    chain = fl_res["inheritance_chain"] if fl_res else []
                else:
                    chain = []
                    norm_fields = []
                    for fl in raw_fields:
                        if not isinstance(fl, dict):
                            continue
                        oi = _parse_offset_int(fl.get("offset"))
                        norm_fields.append({
                            "offset": str(fl.get("offset")) if (d.get("kind") == "enum") else f"0x{oi:x}",
                            "offset_int": oi,
                            "type": _norm_type_str(str(fl.get("type") or "")),
                            "name": str(fl.get("name") or "").strip(),
                            "owner": d["name"],
                        })
                matched_projects.append({
                    "project": d_info["project"],
                    "title": d_info["title"],
                    "name": d["name"],
                    "kind": d.get("kind") or "struct",
                    "size": d.get("size"),
                    "size_hex": f"0x{int(d['size']):x}" if isinstance(d.get("size"), int) else "?",
                    "bases": [str(b) for b in bases],
                    "inheritance_chain": chain,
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
                    "owner": fl.get("owner") or mp["name"],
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
            "owner": b.get("owner", ""),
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
        "flatten": flatten,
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
