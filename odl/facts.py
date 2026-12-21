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


def get_meta(path: str | pathlib.Path) -> dict[str, str] | None:
    conn = open_readonly(path)
    if conn is None:
        return None
    try:
        return {r[0]: r[1] for r in conn.execute("SELECT key, value FROM facts_meta").fetchall()}
    finally:
        conn.close()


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


def lookup_function(path: str | pathlib.Path, target: str) -> dict[str, Any]:
    conn = open_readonly(path)
    if conn is None:
        raise store.StoreError(404, NOT_LOADED)
    try:
        tref = store.norm_target(target)
        meta = {r[0]: r[1] for r in conn.execute("SELECT key, value FROM facts_meta").fetchall()}
        row = conn.execute(
            "SELECT * FROM facts_functions WHERE target_ref = ? OR address = ? LIMIT 1", (tref, tref)
        ).fetchone()
        if not row:
            inside = _containing_function(conn, tref)
            if inside:
                raise store.StoreError(
                    404,
                    f"no function starts at {tref}; it is inside {inside['name']} ({inside['address']}, {inside['offset']}, {inside['size']} bytes)",
                    {"inside": inside},
                )
            raise store.StoreError(404, f"no symbol facts found for {tref}")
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
            "function": fn,
            "unit": unit,
            "type": cls,
            "provenance": {
                "source": fn["source"] or meta.get("source", ""),
                "credit": meta.get("credit", ""),
                "drop": meta.get("drop_id", ""),
                "tier": fn["tier"],
                "unverified": fn["tier"] in ("medium", "low"),
            },
            "cite": fn["cite"],
        }
    finally:
        conn.close()


def lookup_type(path: str | pathlib.Path, name: str) -> dict[str, Any]:
    conn = open_readonly(path)
    if conn is None:
        raise store.StoreError(404, NOT_LOADED)
    try:
        raw = (name or "").strip()
        cleaned = re.sub(r"^(?:class|struct|union|enum)\s+", "", raw, flags=re.I)
        cleaned = re.sub(r"^::", "", cleaned)
        cleaned = re.sub(r"^(?:RE|Spore)::", "", cleaned)
        row = conn.execute("SELECT * FROM facts_types WHERE name = ? COLLATE NOCASE LIMIT 1", (cleaned,)).fetchone()
        if not row:
            esc = cleaned.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            # Prefer template instantiations (Foo<...>) before general prefix matches
            hints = [
                r[0] for r in conn.execute(
                    "SELECT DISTINCT name FROM facts_types WHERE name LIKE ? ESCAPE '\\' COLLATE NOCASE "
                    "ORDER BY length(name), name LIMIT 10",
                    (esc + "<%",),
                ).fetchall()
            ]
            if len(hints) < 10:
                more = [
                    r[0] for r in conn.execute(
                        "SELECT DISTINCT name FROM facts_types WHERE name LIKE ? ESCAPE '\\' COLLATE NOCASE "
                        "ORDER BY length(name), name LIMIT 10",
                        (esc + "%",),
                    ).fetchall()
                ]
                hints.extend(x for x in more if x not in hints)
                hints = hints[:10]
            raise store.StoreError(404, f"type {raw!r} not found", {"did_you_mean": hints})
        d = dict(row)
        d["bases"] = json.loads(d["bases"] or "[]")
        d["fields"] = json.loads(d["fields"] or "[]")
        if d["name"] != raw:
            d["resolved_from"] = raw
        return {"type": d}
    finally:
        conn.close()


def lookup_unit(path: str | pathlib.Path, unit: str, limit: int = 500) -> dict[str, Any]:
    conn = open_readonly(path)
    if conn is None:
        raise store.StoreError(404, NOT_LOADED)
    try:
        u = (unit or "").strip()
        urow = conn.execute("SELECT * FROM facts_units WHERE unit = ? COLLATE NOCASE", (u,)).fetchone()
        fns = conn.execute(
            "SELECT target_ref, name, size, tier, toolchain FROM facts_functions WHERE unit = ? COLLATE NOCASE ORDER BY target_ref LIMIT ?",
            (u, min(500, max(1, limit))),
        ).fetchall()
        if not urow and not fns:
            raise store.StoreError(404, f"unit {u!r} not found")
        ud = dict(urow) if urow else {"unit": u, "flags": "[]", "defines": "[]"}
        ud["flags"] = json.loads(ud.get("flags") or "[]")
        ud["defines"] = json.loads(ud.get("defines") or "[]")
        return {"unit": ud, "functions": [dict(f) for f in fns]}
    finally:
        conn.close()


def search_facts(path: str | pathlib.Path, text: str, limit: int = 25) -> list[dict[str, Any]]:
    conn = open_readonly(path)
    if conn is None:
        raise store.StoreError(404, NOT_LOADED)
    try:
        words = re.findall(r"[A-Za-z0-9_]{2,}", text or "")
        if not words:
            raise store.StoreError(400, "facts search requires at least one searchable word")
        fts_q = " AND ".join(f'"{w}"*' if i == len(words) - 1 else f'"{w}"' for i, w in enumerate(words))
        rows = conn.execute(
            "SELECT name, kind, ref, tier, source FROM facts_fts WHERE facts_fts MATCH ? LIMIT ?",
            (fts_q, min(50, max(1, int(limit or 25)))),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def summary(path: str | pathlib.Path, unit_limit: int = 100) -> dict[str, Any] | None:
    """Return read-only overview metadata, row counts, and top modules/units for /facts UI."""
    conn = open_readonly(path)
    if conn is None:
        return None
    try:
        meta = {r[0]: r[1] for r in conn.execute("SELECT key, value FROM facts_meta").fetchall()}
        counts = {
            "functions": conn.execute("SELECT COUNT(*) FROM facts_functions").fetchone()[0],
            "types": conn.execute("SELECT COUNT(*) FROM facts_types").fetchone()[0],
            "units": conn.execute("SELECT COUNT(*) FROM facts_units").fetchone()[0],
            "globals": conn.execute("SELECT COUNT(*) FROM facts_globals").fetchone()[0],
        }
        units = []
        for u in conn.execute(
            "SELECT unit, module, source_file, toolchain, flags, function_count "
            "FROM facts_units ORDER BY function_count DESC, unit ASC LIMIT ?",
            (min(500, max(1, unit_limit)),),
        ).fetchall():
            d = dict(u)
            d["flags"] = json.loads(d.get("flags") or "[]")
            units.append(d)
        return {"meta": meta, "counts": counts, "units": units}
    finally:
        conn.close()
