"""Tests for daily-driver CLI companions: `odl decompme` and `odl watch`."""
from __future__ import annotations

import io
import json
import pathlib
import sys
import tempfile
import threading
import unittest
import urllib.request

from odl import cli, companion, guard, importers, profiles, server, store, web_auth

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


class _FakeResponse:
    def __init__(self, obj: dict):
        self._data = json.dumps(obj).encode("utf-8")
        self.status = 200

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class CompanionCliTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.db_path = pathlib.Path(self.td.name) / "odl.sqlite3"
        self.prof = profiles.load_profile("commons")
        conn = store.connect(self.db_path)
        try:
            store.init_db(conn, self.prof)
            adm = store.ensure_member(conn, "seed", trusted=True, is_admin=True)
            actor = store.Actor(member_id=adm["id"], login="seed", is_admin=True, model="seed", harness="unittest")
            # Seed a couple of PPC MWCC + x86 MSVC probes so live ODL queries return verified hits
            importers.seed_synthetic_probes(conn, self.prof, REPO_ROOT / "probes" / "ppc-mwcc-2.4.7" / "ppc_use_lmw_stmw.json", actor)
            importers.seed_synthetic_probes(conn, self.prof, REPO_ROOT / "probes" / "ppc-mwcc-2.4.7" / "ppc_sdata2_float.json", actor)
            importers.seed_synthetic_probes(conn, self.prof, REPO_ROOT / "probes" / "x86-msvc-legacy" / "x86_vs2005_fpo.json", actor)
            conn.commit()
        finally:
            conn.close()

        auth_cfg = web_auth.AuthConfig(dev_login_requested=True, open_membership=True)
        self.app = server.LibraryApp(self.db_path, self.prof, auth_cfg=auth_cfg)
        self.httpd = server.create_server(self.app, "127.0.0.1", 0)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.t.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.td.cleanup()

    def test_slug_parsing_and_platform_compiler_mapping(self):
        self.assertEqual(companion.parse_decompme_slug("Ab12_z"), "Ab12_z")
        self.assertEqual(companion.parse_decompme_slug("https://decomp.me/scratch/XyZ99"), "XyZ99")
        self.assertEqual(companion.parse_decompme_slug("https://decomp.me/api/scratch/qW3rT/"), "qW3rT")
        with self.assertRaises(ValueError):
            companion.parse_decompme_slug("https://decomp.me/not-a-scratch")

        self.assertEqual(companion.map_decompme_target("gc_wii", "mwcc_247_108"), ("ppc-mwcc", "ppc/mwcc-2.4.7"))
        self.assertEqual(companion.map_decompme_target("n64", "ido5.3"), ("mips-ido", "mips/ido-5.3"))
        self.assertEqual(companion.map_decompme_target("ps2", "ee-gcc2.96"), ("mips-gcc", "mips/gcc"))
        self.assertEqual(companion.map_decompme_target("gba", "agbcc"), ("arm-gcc", "arm/gcc"))
        self.assertEqual(companion.map_decompme_target("win32", "msvc8.0"), ("x86-msvc", "x86/msvc-2005"))
        self.assertEqual(companion.map_decompme_target("win32", "msvc11.0"), ("x86-msvc", "x86/msvc-17.00"))
        self.assertEqual(companion.map_decompme_target("win32", "vc6"), ("x86-msvc", "x86/msvc-6.0"))
        self.assertEqual(companion.map_decompme_target("win32", "mingw-gcc"), ("x86-msvc", "x86/mingw-gcc"))
        self.assertEqual(companion.map_decompme_target("switch", "clang-8.0"), ("aarch64-gcc", "aarch64/clang"))
        self.assertEqual(companion.map_decompme_target("dreamcast", "sh4-gcc"), ("sh4-gcc", "sh4/gcc"))
        self.assertEqual(companion.map_decompme_target("megadrive", "m68k-gcc"), ("m68k-gcc", "m68k/gcc"))
        self.assertEqual(companion.map_decompme_target("x86_64", "clang19"), ("x64-gcc", "x64/clang"))

    def test_decompme_live_mock_compile_and_offline_file_query_odl(self):
        # Mock decomp.me: GET metadata without diff_output, then POST /compile returning PPC sdata2/lmw diff
        calls = []

        def fake_dm_opener(req, timeout=25):
            calls.append((req.get_method(), req.full_url))
            if req.full_url.endswith("/compile"):
                return _FakeResponse({
                    "diff_output": {
                        "current_score": 250,
                        "max_score": 1000,
                        "rows": [
                            {"base": {"text": [{"text": "  0: stmw r27, 0x10(r1)"}]}, "current": {"text": [{"text": "  0: stw r27, 0x10(r1)"}]}},
                            {"base": {"text": [{"text": "  4: lfs f1, lbl_8000@sda21(r2)"}]}, "current": {"text": [{"text": "  4: lis r4, lbl_8000@ha"}]}},
                            {"base": {"text": [{"text": "  8: lmw r27, 0x10(r1)"}]}, "current": {"text": [{"text": "  8: lwz r27, 0x10(r1)"}]}},
                        ],
                    }
                })
            return _FakeResponse({
                "slug": "pPc77",
                "name": "Player_Update",
                "platform": "gc_wii",
                "compiler": "mwcc_247_108",
                "score": 250,
                "max_score": 1000,
            })

        res = companion.analyze_decompme(
            "https://decomp.me/scratch/pPc77",
            url=self.base,
            opener=fake_dm_opener,
        )
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0], "GET")
        self.assertEqual(calls[1][0], "POST")
        self.assertEqual(res["isa"], "ppc-mwcc")
        self.assertEqual(res["toolchain"], "ppc/mwcc-2.4.7")
        self.assertEqual(res["match_pct"], 75.0)
        self.assertIn("sdata2-reloc", res["symptoms"])
        self.assertIn("epilogue-restore", res["patterns"])
        # Zero-leak wire query carries only vocabulary tokens, never assembly lines
        wire_s = json.dumps(res["wire_query"])
        self.assertNotIn("stmw r27", wire_s)
        self.assertNotIn("lbl_8000", wire_s)
        # Live ODL server returned the seeded PPC claims!
        self.assertGreaterEqual(len(res["matches"]), 1)
        rep = companion.format_decompme_report(res, explain=True)
        self.assertIn("Player_Update", rep)
        self.assertIn("75.00% match", rep)
        self.assertIn("/claim/L000", rep)

        # Offline --file path through CLI main()
        snap_p = pathlib.Path(self.td.name) / "scratch.json"
        snap_p.write_text(json.dumps({
            "slug": "off12",
            "name": "OfflineFn",
            "platform": "gc_wii",
            "compiler": "mwcc_247_108",
            "diff_output": {
                "current_score": 100,
                "max_score": 500,
                "rows": [
                    {"base": {"text": "stmw r28, 0x10(r1)"}, "current": {"text": "stw r28, 0x10(r1)"}},
                ],
            },
        }), encoding="utf-8")
        buf = io.StringIO()
        old_stdout = sys.stdout
        try:
            sys.stdout = buf
            rc = cli.main(["decompme", "--file", str(snap_p), "--url", self.base, "--json"])
        finally:
            sys.stdout = old_stdout
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(parsed["slug"], "off12")
        self.assertEqual(parsed["isa"], "ppc-mwcc")
        self.assertIn("epilogue-restore", parsed["patterns"])

        # Zero-leak decomp.me --bisect feeds target ASM locally without ever uploading it
        snap_bi = pathlib.Path(self.td.name) / "scratch_bi.json"
        snap_bi.write_text(json.dumps({
            "slug": "bi99",
            "name": "probe_fn",
            "platform": "x86_64",
            "compiler": "gcc",
            "source_code": "float probe_fn(float a, float b, float c) { return (a * b) + (a * c); }",
            "diff_output": {
                "rows": [
                    {"base": {"text": "addss xmm1, xmm2"}},
                    {"base": {"text": "mulss xmm0, xmm1"}},
                    {"base": {"text": "ret"}},
                ],
            },
        }), encoding="utf-8")
        from unittest import mock as _mock
        def fake_off(source, symbol, lang, cells, **kw):
            out_c = []
            for c in cells:
                ins = ["addss xmm1, xmm2", "mulss xmm0, xmm1", "ret"] if "-ffast-math" in c["flags"] else ["mulss xmm0, xmm1", "mulss xmm0, xmm2", "addss xmm0, xmm1", "ret"]
                out_c.append({"label": c["label"], "toolchain": c["toolchain"], "flags": c["flags"], "status": "done", "result": {"a_instructions": ins}})
            return out_c
        with _mock.patch("odl.fingerprint._compile_cells_offline", side_effect=fake_off):
            res_bi = companion.analyze_decompme(file_path=str(snap_bi), query=False, run_bisect=True, base_flags="-O1", offline=True)
        self.assertIn("bisect", res_bi)
        self.assertEqual(res_bi["bisect"]["best"]["score"], 100.0)
        self.assertIn("-ffast-math", res_bi["bisect"]["best"]["flags"])

    def test_watch_cmd_delta_cache_and_diff_file_mode(self):
        # Mode A: --cmd with changing diff output, tracking delta + resolved symptoms + ODL query cache
        cand = pathlib.Path(self.td.name) / "cand.cpp"
        cand.write_text("int f(int a) { return a; }\n", encoding="utf-8")
        diff_json = pathlib.Path(self.td.name) / "diff.json"
        diff_json.write_text(json.dumps({
            "symbol": "sum_vs2005",
            "instructions": [
                {"left": {"formatted": "push ebp"}, "right": {"formatted": "sub esp, 4"}},
                {"left": {"formatted": "mov ebp, esp"}, "right": {"formatted": "mov eax, [esp+8]"}},
                {"left": {"formatted": "pop ebp"}, "right": {"formatted": "add esp, 4"}},
            ],
        }), encoding="utf-8")

        py_exe = sys.executable
        sess = companion.WatchSession(
            [cand],
            isa="x86-msvc",
            toolchain="x86/msvc-2005",
            cmd=f'"{py_exe}" -c "import pathlib; print(pathlib.Path(r\'{diff_json}\').read_text())"',
            url=self.base,
        )
        c1 = sess.run_once()
        self.assertEqual(c1["cycle"], 1)
        self.assertEqual(c1["cmd_exit"], 0)
        self.assertIn("ebp-frame", c1["symptoms"])
        self.assertFalse(c1["cache_hit"])
        self.assertGreaterEqual(len(c1["matches"]), 1)

        # Second run with identical diff hits the in-memory ODL cache (zero extra HTTP calls)
        c2 = sess.run_once()
        self.assertTrue(c2["cache_hit"])
        self.assertEqual(c2["row_delta"], 0)

        # Third run resolves the ebp-frame difference -> reported in resolved_symptoms and negative row_delta
        diff_json.write_text(json.dumps({
            "symbol": "sum_vs2005",
            "instructions": [
                {"left": {"formatted": "mov eax, ecx"}, "right": {"formatted": "mov eax, edx"}},
            ],
        }), encoding="utf-8")
        c3 = sess.run_once()
        self.assertIn("ebp-frame", c3["resolved_symptoms"])
        self.assertLess(c3["row_delta"], 0)
        txt3 = sess.format_cycle(c3, explain=True)
        self.assertIn("resolved:", txt3)
        self.assertIn("ebp-frame", txt3)

        # Mode B: CLI `odl watch --diff-file ... --once --json` (no --cmd)
        buf = io.StringIO()
        old_stdout = sys.stdout
        try:
            sys.stdout = buf
            rc = cli.main(["watch", "--diff-file", str(diff_json), "--isa", "x86-msvc", "--no-query", "--once", "--json"])
        finally:
            sys.stdout = old_stdout
        self.assertEqual(rc, 0)
        j = json.loads(buf.getvalue().strip())
        self.assertEqual(j["isa"], "x86-msvc")
        self.assertIn("register-swap", j["symptoms"])

    def test_skill_endpoint_cli_install_and_latest_profiles(self):
        # 1. GET /skill.md serves clean-room YAML-frontmatter Markdown and /start.md links it
        with urllib.request.urlopen(self.base + "/skill.md", timeout=10) as r:
            self.assertEqual(r.status, 200)
            self.assertIn("text/markdown", r.headers.get("Content-Type", ""))
            skill_txt = r.read().decode("utf-8")
        self.assertTrue(skill_txt.startswith("---\nname: odl-decomp\n"))
        self.assertIn("odl watch", skill_txt)
        self.assertIn("odl decompme", skill_txt)
        guard.check_content(skill_txt, "skill.md")

        with urllib.request.urlopen(self.base + "/start.md", timeout=10) as r2:
            start_txt = r2.read().decode("utf-8")
        self.assertIn("/skill.md", start_txt)

        # 2. `odl skill --install <dir>` writes SKILL.md cleanly
        dest_dir = pathlib.Path(self.td.name) / "ws_skills" / "odl-decomp"
        buf = io.StringIO()
        old_stdout = sys.stdout
        try:
            sys.stdout = buf
            rc = cli.main(["skill", "--install", str(dest_dir)])
        finally:
            sys.stdout = old_stdout
        self.assertEqual(rc, 0)
        installed = dest_dir / "SKILL.md"
        self.assertTrue(installed.is_file())
        self.assertEqual(installed.read_text(encoding="utf-8"), skill_txt)

        # 3. Verify latest profiles (saints-row-4 x64, nwn1 Diamond 1.69, Jedi Academy/Outcast official GPLv2 refs)
        sr4 = profiles.load_profile("saints-row-4")
        self.assertEqual(sr4.default_isa, "x86-msvc")
        self.assertIn("x64-msvc", sr4.isa_packs)
        nwn1 = profiles.load_profile("nwn1")
        self.assertIn("Diamond 1.69", nwn1.title)
        jka = profiles.load_profile("jedi-academy")
        jko = profiles.load_profile("jedi-outcast")
        self.assertIn("GPLv2", jka.source_status)
        self.assertIn("GPLv2", jko.source_status)
        self.assertIn("/Ob1", jka.flag_variants["default"])
        self.assertIn("/GA", jka.flag_variants["default"])
        self.assertIn("/ML", jka.flag_variants["default"])
        self.assertTrue(any("/Op" in f for f in jka.flag_variants["accepted"]))
        with urllib.request.urlopen(self.base + "/", timeout=10) as rh:
            home_html = rh.read().decode("utf-8")
        self.assertIn("SOURCE REF", home_html)
        with urllib.request.urlopen(self.base + "/shelf/jedi-academy", timeout=10) as rs:
            shelf_html = rs.read().decode("utf-8")
        self.assertIn("Official GPLv2 source released", shelf_html)
        self.assertIn("/Op", shelf_html)


if __name__ == "__main__":
    unittest.main()
