"""Tests for v0.5.3 anonymised MCP/API query telemetry, facts MCP compaction, and search/toolchain fixes."""
from __future__ import annotations

import json
import pathlib
import re
import sqlite3
import tempfile
import threading
import unittest
import urllib.request

from odl import facts as factsm, importers, matching as matchm, profiles, server, store

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _build_large_facts_db(path: pathlib.Path, project: str, title: str, shift_tail: int = 0) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(factsm.FACTS_SCHEMA)
        conn.execute("INSERT INTO facts_meta(key, value) VALUES('project', ?)", (project,))
        conn.execute("INSERT INTO facts_meta(key, value) VALUES('title', ?)", (title,))
        conn.execute("INSERT INTO facts_meta(key, value) VALUES('source', 'test_pdb')")
        fields = []
        for i in range(60):
            off = i * 4 + (shift_tail if i >= 50 else 0)
            fields.append({"offset": f"0x{off:x}", "type": "float" if i % 2 else "int", "name": f"m_field_{i:02d}"})
        conn.execute(
            "INSERT INTO facts_types(name, kind, size, bases, fields, method_count, header, source) VALUES(?,?,?,?,?,?,?,?)",
            ("BigActor", "class", 240 + shift_tail, json.dumps(["BaseObj"]), json.dumps(fields), 12, "BigActor.h", "test_pdb"),
        )
        conn.execute(
            "INSERT INTO facts_units(unit, toolchain, flags, defines, function_count) VALUES(?,?,?,?,?)",
            ("BigActor.obj", "x64/msvc-17.00", json.dumps(["/O2", "/GS-"]), "[]", 45),
        )
        for i in range(45):
            addr = f"0x{0x140001000 + i * 0x20:x}"
            conn.execute(
                "INSERT INTO facts_functions(target_ref, address, name, class_name, unit, size, tier, toolchain, decorated, params, locals, inlined, source, cite) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (addr, addr, f"BigActor::Method_{i:02d}", "BigActor", "BigActor.obj", 32, "high", "x64/msvc-17.00",
                 f"?Method_{i:02d}@BigActor@@QEAAXH@Z", "[]", "[]", "[]", "test_pdb", f"// src: TEST {addr}"),
            )
        conn.commit()
    finally:
        conn.close()


class TelemetryAndCompactTests(unittest.TestCase):
    def _post_json(self, url: str, obj: dict, headers: dict[str, str] | None = None):
        h = {"Content-Type": "application/json", **(headers or {})}
        req = urllib.request.Request(url, data=json.dumps(obj).encode("utf-8"), headers=h)
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8"))

    def _get(self, url: str):
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.read().decode("utf-8")

    def test_mcp_telemetry_redaction_facts_compaction_and_search_retired_filter(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = pathlib.Path(td)
            db = td_p / "odl.sqlite3"
            facts_dir = td_p / "facts"
            facts_dir.mkdir()
            _build_large_facts_db(facts_dir / "game-a.sqlite3", "game-a", "Game A", shift_tail=0)
            _build_large_facts_db(facts_dir / "game-b.sqlite3", "game-b", "Game B", shift_tail=8)

            prof = profiles.load_profile("commons")
            app = server.LibraryApp(db, prof, facts_path=str(facts_dir))
            conn = store.connect(str(db))
            try:
                m = store.ensure_member(conn, "seed", trusted=True, is_admin=True)
                actor = store.Actor(member_id=m["id"], login="seed", is_admin=True, model="seed", harness="test")
                importers.seed_synthetic_probes(conn, prof, REPO_ROOT / "probes" / "x64-msvc-2012" / "x64_cmov_vs_branch.json", actor)
                # Post and immediately retire a claim with a unique token to verify strict search skips retired claims
                ret_c = store.post_claim(conn, prof, actor, {
                    "title": "Retired unique_xyzzy_token_claim for test",
                    "body": "Temporary belief that gets retired.",
                    "kind": "belief",
                    "isa": "x64-msvc",
                    "sections": ["x64/msvc-17.00"],
                    "fix": "Do not use.",
                })
                store.retire_claim(conn, actor, {"id": ret_c["id"], "reason": "obsolete"})
                raw_key, _ = store.create_api_key(conn, "seed", label="chk", is_checker=True)
                conn.commit()
            finally:
                conn.close()

            # 1. Verify search_report strict branch skips retired claims & 3ds parses as arm
            conn = store.connect(str(db))
            try:
                rep = store.search_report(conn, "unique_xyzzy_token_claim")
                self.assertEqual(rep["hits"], [])
            finally:
                conn.close()
            self.assertEqual(matchm.parse_toolchain("3ds gcc"), matchm.ToolchainId("arm", "gcc", ""))
            self.assertEqual(matchm.parse_toolchain("arm/gcc 3ds").arch, "arm")

            # 2. Spin up server and exercise MCP telemetry + compact facts replies
            srv = server.create_server(app, "127.0.0.1", 0)
            app.base_url = f"http://127.0.0.1:{srv.server_address[1]}"
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                base = app.base_url

                def mcp_call(tool: str, args: dict):
                    st, res = self._post_json(f"{base}/mcp", {
                        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                        "params": {"name": tool, "arguments": args},
                    })
                    self.assertEqual(st, 200)
                    txt = res["result"]["content"][0]["text"]
                    return txt, json.loads(txt)

                # Hit + miss MCP queries
                _, hit_ff = mcp_call("find_fix", {"toolchain": "x64/msvc-17.00", "symptoms": ["branch-layout"]})
                self.assertGreaterEqual(len(hit_ff["results"]), 1)
                _, miss_ff = mcp_call("find_fix", {"toolchain": "x64/msvc-17.00", "terms": ["unrecorded_quirk_alpha"]})
                self.assertEqual(miss_ff["results"], [])
                # Secret-shaped query must be redacted in telemetry
                mcp_call("search_library", {"q": "ghp_1234567890abcdef1234567890abcdef1234"})

                # Internal checker polling must NOT enter query_telemetry
                self._post_json(f"{base}/api/v1/pending_checks", {}, {"Authorization": f"Bearer {raw_key}"})

                # Compact facts_type_diff prioritizes SHIFTED fields and is much smaller than full
                short_td_txt, short_td = mcp_call("facts_type_diff", {"name": "BigActor"})
                full_td_txt, full_td = mcp_call("facts_type_diff", {"name": "BigActor", "detail": "full"})
                self.assertEqual(len(short_td["field_rows"]), 40)
                self.assertEqual(len(full_td["field_rows"]), 60)
                self.assertLess(len(short_td_txt), len(full_td_txt) * 0.5)
                # All 10 SHIFTED tail fields (m_field_50..59) must appear first in compact diff!
                shifted_in_short = [r for r in short_td["field_rows"] if r["status"] == "SHIFTED"]
                self.assertEqual(len(shifted_in_short), 10)
                self.assertIn("detail='full'", short_td["note"])

                # Compact facts_unit caps to 30 functions while detail=full returns all 45
                short_u_txt, short_u = mcp_call("facts_unit", {"unit": "BigActor.obj"})
                full_u_txt, full_u = mcp_call("facts_unit", {"unit": "BigActor.obj", "detail": "full"})
                self.assertEqual(len(short_u["functions"]), 30)
                self.assertEqual(short_u["total_functions"], 45)
                self.assertEqual(len(full_u["functions"]), 45)
                self.assertLess(len(short_u_txt), len(full_u_txt))

                # Compact facts_function omits the 60-field parent class dump
                short_fn_txt, short_fn = mcp_call("facts_function", {"target": "0x140001000"})
                full_fn_txt, full_fn = mcp_call("facts_function", {"target": "0x140001000", "detail": "full"})
                self.assertNotIn("fields", short_fn["type"])
                self.assertEqual(short_fn["type"]["field_count"], 60)
                self.assertEqual(len(full_fn["type"]["fields"]), 60)
                self.assertLess(len(short_fn_txt), len(full_fn_txt) * 0.35)

                # Compact facts_type caps 60 fields to 50 one-line strings
                short_tp_txt, short_tp = mcp_call("facts_type", {"name": "BigActor"})
                full_tp_txt, full_tp = mcp_call("facts_type", {"name": "BigActor", "detail": "full"})
                self.assertEqual(len(short_tp["type"]["fields"]), 50)
                self.assertEqual(len(full_tp["type"]["fields"]), 60)
                self.assertLess(len(short_tp_txt), len(full_tp_txt))

                # Verify /api/v1/telemetry JSON & /workers HTML render cleanly with strict CSP
                st_t, raw_t = self._get(f"{base}/api/v1/telemetry")
                self.assertEqual(st_t, 200)
                tel = json.loads(raw_t)
                self.assertTrue(tel["ok"])
                self.assertGreaterEqual(tel["mcp_calls"], 8)
                self.assertEqual(tel["api_calls"], 0)  # pending_checks excluded!
                miss_sigs = [m["query_sig"] for m in tel["top_misses"]]
                self.assertIn("unrecorded_quirk_alpha", miss_sigs)
                self.assertNotIn("ghp_1234567890abcdef1234567890abcdef1234", raw_t)
                self.assertTrue(any(r["query_sig"] == "[redacted]" for r in tel["recent"]))

                st_w, html_w = self._get(f"{base}/workers")
                self.assertEqual(st_w, 200)
                self.assertIn('id="mcp-telemetry"', html_w)
                self.assertIn("unrecorded_quirk_alpha", html_w)
                self.assertNotIn(" style=", html_w)
                self.assertNotRegex(html_w, re.compile(r"<script(?![^>]*\bsrc=)", re.I))
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
