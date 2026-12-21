"""Tests for Track 4: One-Command Probe Authoring (`odl prove`)."""
from __future__ import annotations

import json
import pathlib
import tempfile
import threading
import unittest

from odl import cli, probe, profiles, prove, server, store, web_auth


class _FakeResp:
    def __init__(self, obj: dict):
        self._data = json.dumps(obj).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class ProveProbeTests(unittest.TestCase):
    def test_synthesize_and_build_valid_probe_doc_and_reject_identical(self):
        pg_req = {
            "toolchain": "x64/msvc-17.00",
            "isa_pack": "x64-msvc",
            "symbol": "probe_fn",
            "probe": {
                "toolchain": "x64/msvc-17.00",
                "symbol": "probe_fn",
                "flags": "/O2 /GS-",
                "flags_b": "/O2 /GS-",
                "source_a": "int probe_fn(int x) { return x / 4; }\n",
                "source_b": "unsigned int probe_fn(unsigned int x) { return x / 4; }\n",
            },
        }
        res_ok = {
            "ok": True,
            "compiler_version": "MSVC 17.00.61030",
            "a_instructions": ["mov eax, ecx", "cdq", "and edx, 3", "add eax, edx", "sar eax, 2", "ret"],
            "b_instructions": ["mov eax, ecx", "shr eax, 2", "ret"],
        }
        doc, meta = prove.build_probe_document(
            pg_req=pg_req,
            compile_res=res_ok,
            title="Signed x / 4 emits cdq+sar while unsigned x / 4 emits shr",
            fix="Use unsigned integer type when disassembly shows shr without cdq bias.",
        )
        probe.validate_probe_doc(doc)
        self.assertEqual(doc["schema"], "odl.probe.v1")
        self.assertEqual(doc["isa"], "x64-msvc")
        self.assertTrue(doc["probe"]["expect"]["asm_differs"])
        self.assertIn(r"\bcdq\b", doc["probe"]["expect"]["a_contains"])
        self.assertIn(r"\bshr\b", doc["probe"]["expect"]["b_contains"])
        self.assertTrue(meta["passes"])
        self.assertEqual(meta["passes"][0]["family"], "msvc")

        # Identical A and B assembly must be rejected
        res_same = dict(res_ok, b_instructions=list(res_ok["a_instructions"]))
        with self.assertRaises(ValueError):
            prove.build_probe_document(pg_req=pg_req, compile_res=res_same)

    def test_remote_prove_writes_json_and_submits_to_live_server(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            db_path = root / "odl.sqlite3"
            prof = profiles.load_profile("commons")
            conn = store.connect(db_path)
            try:
                store.init_db(conn, prof)
                store.ensure_member(conn, "author", trusted=True, is_admin=True)
                api_key, _ = store.create_api_key(conn, "author", label="prove-test")
                conn.commit()
            finally:
                conn.close()

            auth_cfg = web_auth.AuthConfig(dev_login_requested=True, open_membership=True)
            app = server.LibraryApp(db_path, prof, auth_cfg=auth_cfg)
            httpd = server.create_server(app, "127.0.0.1", 0)
            base = f"http://127.0.0.1:{httpd.server_address[1]}"
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                # Mock only playground_compile/job while letting post_claim hit our real live server!
                import urllib.request as ur

                def hybrid_opener(req, timeout=20):
                    if req.full_url.endswith("/api/v1/playground_compile"):
                        return _FakeResp({
                            "ok": True,
                            "job": {
                                "id": "pg_mock1",
                                "status": "done",
                                "result": {
                                    "ok": True,
                                    "compiler_version": "MWCC 2.4.7",
                                    "a_instructions": ["fmadds f1, f1, f2, f3", "blr"],
                                    "b_instructions": ["fmuls f1, f1, f2", "fadds f1, f1, f3", "blr"],
                                },
                            },
                        })
                    return ur.urlopen(req, timeout=timeout)

                out_json = root / "out_probe.json"
                res = prove.prove_probe(
                    toolchain="ppc/mwcc-2.4.7",
                    source_a="float probe_fn(float a, float b, float c) { return a * b + c; }\n",
                    flags="-O4,p -fp hard -fp_contract on",
                    flags_b="-O4,p -fp hard -fp_contract off",
                    title="CodeWarrior -fp_contract on fuses a*b+c into fmadds",
                    fix="Toggle -fp_contract on/off to match fmadds vs fmuls+fadds.",
                    url=base,
                    out_path=out_json,
                    submit=True,
                    api_key=api_key,
                    opener=hybrid_opener,
                )
                self.assertTrue(res["ok"])
                self.assertTrue(out_json.is_file())
                written = json.loads(out_json.read_text(encoding="utf-8"))
                probe.validate_probe_doc(written)
                self.assertEqual(written["isa"], "ppc-mwcc")
                self.assertIn(r"\bfmadds\b", written["probe"]["expect"]["a_contains"])
                self.assertTrue(res["submitted"]["ok"])
                self.assertEqual(res["submitted"]["claim"]["id"], "L0001")
                report = prove.format_prove_report(res)
                self.assertIn("PROVEN CLEAN-ROOM SYNTHETIC PROBE", report)
                self.assertIn("L0001", report)
            finally:
                httpd.shutdown()
                httpd.server_close()

    def test_prove_blocks_dirty_content_and_bad_flags(self):
        # Unsafe compiler flag rejected before any network or compile call
        with self.assertRaises(Exception):
            prove.prove_probe(
                toolchain="x64/gcc",
                source_a="int probe_fn(int x) { return x + 1; }\n",
                flags="-O2 -fplugin=/tmp/evil.so",
                local=True,
            )
        # CLI parser accepts odl prove arguments cleanly
        rc = cli.main(["prove", "--toolchain", "x64/gcc", "--source-a", "int probe_fn(int x){return x;}", "--flags", "-O2 -fplugin=/tmp/evil.so", "--local"])
        self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
