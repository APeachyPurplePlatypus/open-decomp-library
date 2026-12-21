"""Tests for Track 5: Ghidra/IDA/objdiff zero-leak plugins & PyPI package layout."""
from __future__ import annotations

import importlib.util
import json
import pathlib
import tempfile
import threading
import unittest

from odl import importers, profiles, server, store, web_auth

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load_module(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class IntegrationsAndPackagingTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.db_path = pathlib.Path(self.td.name) / "odl.sqlite3"
        self.prof = profiles.load_profile("commons")
        conn = store.connect(self.db_path)
        try:
            store.init_db(conn, self.prof)
            adm = store.ensure_member(conn, "seed", trusted=True, is_admin=True)
            actor = store.Actor(member_id=adm["id"], login="seed", is_admin=True, model="seed", harness="unittest")
            importers.seed_synthetic_probes(conn, self.prof, REPO_ROOT / "probes" / "ppc-mwcc-2.4.7" / "ppc_use_lmw_stmw.json", actor)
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

    def test_ghidra_and_ida_zero_leak_helpers(self):
        gh = _load_module("odl_ghidra", REPO_ROOT / "integrations" / "ghidra" / "odl_query_function.py")
        self.assertEqual(gh.detect_isa_from_processor("x86", 64), "x64-msvc")
        self.assertEqual(gh.detect_isa_from_processor("PowerPC", 32), "ppc-mwcc")
        self.assertEqual(gh.detect_isa_from_processor("MIPS", 32), "mips-ido")
        syms, pats = gh.extract_local_symptoms("x86-msvc", ["push", "fld", "fmulp", "cmovg", "movzx"], ["ebp"])
        self.assertIn("x87-fpu-stack", syms)
        self.assertIn("ebp-frame", syms)
        self.assertIn("cmov-vs-branch", pats)
        self.assertIn("width-extend", pats)
        # Never leaks auto-generated FUN_ symbols to twin lookup
        self.assertEqual(gh.sanitize_middleware_query("FUN_140012340"), "")
        self.assertEqual(gh.sanitize_middleware_query("NiNode::Update(float)"), "NiNode::Update")

        ida = _load_module("odl_ida", REPO_ROOT / "integrations" / "ida" / "odl_query_ida.py")
        self.assertEqual(ida.detect_isa("metapc", True), "x64-msvc")
        self.assertEqual(ida.detect_isa("ppc", False), "ppc-mwcc")
        isyms, ipats = ida.extract_local_symptoms("ppc-mwcc", {"stmw", "fmadds", "rlwinm"}, {"sdata2"})
        self.assertIn("float-contract", isyms)
        self.assertIn("sdata2-reloc", isyms)
        self.assertIn("epilogue-restore", ipats)

    def test_objdiff_bridge_end_to_end_zero_leak(self):
        ob = _load_module("odl_objdiff", REPO_ROOT / "integrations" / "objdiff" / "odl_objdiff.py")
        sample = json.dumps({
            "symbol": "Player_Step",
            "instructions": [
                {"left": {"formatted": "stmw r27, 0x10(r1)"}, "right": {"formatted": "stw r27, 0x10(r1)"}},
                {"left": {"formatted": "lmw r27, 0x10(r1)"}, "right": {"formatted": "lwz r27, 0x10(r1)"}},
            ],
        })
        res = ob.analyze_objdiff_text(sample, isa="ppc-mwcc", toolchain="ppc/mwcc-2.4.7", url=self.base)
        self.assertIn("epilogue-restore", res["patterns"])
        wire_s = json.dumps(res["wire_query"])
        self.assertNotIn("stmw", wire_s)
        self.assertNotIn("Player_Step", wire_s)
        self.assertGreaterEqual(len(res["claims"]), 1)
        rep = ob.format_report(res, explain=True)
        self.assertIn("/claim/L000", rep)
        self.assertIn("0 bytes ASM sent", rep)

    def test_pyproject_and_github_workflows_exist(self):
        pp = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("share/open-decomp-library/profiles/isa", pp)
        self.assertIn("static/*.js", pp)
        self.assertTrue((REPO_ROOT / ".github" / "workflows" / "pypi.yml").is_file())
        self.assertTrue((REPO_ROOT / ".github" / "workflows" / "pr-probe-preview.yml").is_file())

        # Also verify /catalog?sort=impact empirical hit-rate ranking renders cleanly
        import urllib.request
        with urllib.request.urlopen(self.base + "/catalog?sort=impact", timeout=10) as r:
            self.assertEqual(r.status, 200)
            html = r.read().decode("utf-8")
        self.assertIn("Empirical Impact Ranking", html)


if __name__ == "__main__":
    unittest.main()
