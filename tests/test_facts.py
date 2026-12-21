"""Tests for generalized read-only facts.sqlite3, Spore & objdiff importers, and brief()."""
import json
import pathlib
import tempfile
import unittest

from odl import brief, facts, importers, profiles, store


class FactsAndBriefTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.td.name)
        self.db_path = self.root / "spore.sqlite3"
        self.facts_path = self.root / "facts.sqlite3"
        self.profile = profiles.load_profile("spore")
        self.conn = store.connect(str(self.db_path))
        store.init_db(self.conn, self.profile)
        m = store.ensure_member(self.conn, "chaosen3", trusted=True, is_admin=True)
        self.actor = store.Actor(member_id=m["id"], login="chaosen3", is_admin=True, model="seed", harness="test")

    def tearDown(self):
        self.conn.close()
        self.td.cleanup()

    def test_spore_names_importer_routes_multi_compiler_units_and_brief(self):
        names_txt = self.root / "names.txt"
        names_txt.write_text(
            "# Spore community names\n"
            "0x00401230 cCreature::Update // size:0x90 unit:game/Creature.obj\n"
            "0x009a1000 hkWorld::stepDeltaTime // size:0x140 unit:havok/hkWorld.obj\n",
            encoding="utf-8",
        )
        res = importers.import_spore_names(names_txt, self.facts_path, profile=self.profile)
        self.assertEqual(res["functions"], 2)
        self.assertEqual(res["units"], 2)

        # Verify multi-compiler routing inside one binary!
        game_fn = facts.lookup_function(self.facts_path, "0x00401230")
        self.assertEqual(game_fn["function"]["toolchain"], "x86/msvc-2008-sp1")
        hk_fn = facts.lookup_function(self.facts_path, "0x009a1000")
        self.assertEqual(hk_fn["function"]["toolchain"], "x86/msvc-2003")

        # Add a roadmap, tried note, and matching section claim, then call brief()
        store.post_claim(self.conn, self.profile, self.actor, {
            "title": "VS2003 Havok uses /arch:IA32 x87 FPU",
            "body": "Havok units in Spore compile under VS2003 with x87.",
            "kind": "inferred",
            "isa": "x86-msvc",
            "sections": ["x86/msvc-2003", "mw/havok"],
            "symptoms": ["x87-fpu-stack"],
            "fix": "Compile with VS2003 /arch:IA32.",
        })
        store.create_roadmap(self.conn, self.actor, {
            "title": "Havok Physics Step Pipeline",
            "section": "x86/msvc-2003",
            "targets": [{"target": "0x009a1000", "size": 320}],
        })
        store.record_tried(self.conn, self.actor, {
            "target": "0x009a1000",
            "what_tried": "Compiled under VS2008 SP1 with /Oy; stack frame and float instructions mismatched.",
            "suspected_cause": "Wrong compiler generation (needs VS2003 Toolkit).",
        })

        b = brief.brief_one(self.conn, self.facts_path, self.profile, "0x009a1000")
        self.assertEqual(b["identity"]["name"], "hkWorld::stepDeltaTime")
        self.assertEqual(b["build"]["toolchain"], "x86/msvc-2003")
        self.assertEqual(b["roadmaps"][0]["id"], "RM001")
        self.assertEqual(b["likely_claims"][0]["id"], "L0001")
        self.assertEqual(len(b["history"]["tried"]), 1)

        bm = brief.brief_many(self.conn, self.facts_path, self.profile, ["0x00401230", "0x009a1000"])
        self.assertEqual(len(bm["items"]), 2)
        self.assertEqual(bm["errors"], [])

        # Takedown removes facts cleanly without affecting claims
        self.assertTrue(facts.takedown(self.facts_path))
        with self.assertRaises(store.StoreError):
            facts.lookup_function(self.facts_path, "0x009a1000")
        self.assertEqual(len(store.list_claims(self.conn)), 1)

    def test_objdiff_report_importer_supports_unit_symbol_targets(self):
        rep = self.root / "report.json"
        rep.write_text(json.dumps({
            "units": [{
                "name": "main/Player.o",
                "metadata": {"source_path": "src/Player.cpp"},
                "functions": [
                    {"name": "Player::Tick", "size": 256},
                    {"name": "Player::Jump", "address": 0x80012340, "size": 96},
                ],
            }]
        }), encoding="utf-8")
        out_db = self.root / "objdiff_facts.sqlite3"
        res = importers.import_objdiff_report(rep, out_db, project_name="gc-demo", toolchain="ppc/mwcc-2.4.7")
        self.assertEqual(res["functions"], 2)

        fn1 = facts.lookup_function(out_db, "unit:main/Player.o::Player::Tick")
        self.assertEqual(fn1["function"]["name"], "Player::Tick")
        fn2 = facts.lookup_function(out_db, "0x80012340")
        self.assertEqual(fn2["function"]["name"], "Player::Jump")

    def test_multi_project_facts_directory_routing_and_search(self):
        fdir = self.root / "facts_dir"
        fdir.mkdir()
        facts.build_facts_db(
            fdir / "f3decomp.sqlite3",
            meta={"source": "f3_decomp/units.json", "credit": "CC0 f3", "profile": "f3decomp"},
            functions=[{"target_ref": "0x00401000", "name": "NiObject::GetRTTI", "unit": "NiObject.cpp", "toolchain": "x86/msvc-2005"}],
            units=[{"unit": "NiObject.cpp", "toolchain": "x86/msvc-2005", "flags": ["/O2"], "function_count": 1}],
        )
        facts.build_facts_db(
            fdir / "fnvdecomp.sqlite3",
            meta={"source": "fnv_decomp/units.json", "credit": "CC0 fnv", "profile": "fnvdecomp"},
            functions=[{"target_ref": "0x00401000", "name": "PlayerCharacter::Update", "unit": "Player.cpp", "toolchain": "x86/msvc-2008-sp1"}],
            units=[{"unit": "Player.cpp", "toolchain": "x86/msvc-2008-sp1", "flags": ["/O2"], "function_count": 1}],
        )
        dbs = facts.list_facts_dbs(fdir)
        self.assertEqual([d["project"] for d in dbs], ["f3decomp", "fnvdecomp"])
        meta = facts.get_meta(fdir)
        self.assertEqual(meta["function_count"], "2")

        # Exact disambiguation by project on colliding address 0x00401000
        r_f3 = facts.lookup_function(fdir, "0x00401000", project="f3decomp")
        r_fnv = facts.lookup_function(fdir, "0x00401000", project="fnvdecomp")
        self.assertEqual(r_f3["function"]["name"], "NiObject::GetRTTI")
        self.assertEqual(r_fnv["function"]["name"], "PlayerCharacter::Update")

        # Cross-project search returns tagged hits from both DBs
        hits = facts.search_facts(fdir, "Update")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["project"], "fnvdecomp")

        # Summary aggregates counts across all projects and filters cleanly per project
        ov_all = facts.summary(fdir)
        self.assertEqual(ov_all["counts"]["functions"], 2)
        self.assertEqual(len(ov_all["projects"]), 2)
        ov_f3 = facts.summary(fdir, project="f3decomp")
        self.assertEqual(ov_f3["counts"]["functions"], 1)

        # Brief falls back to covering roadmap section & project profile when target isn't in facts
        dbp = self.root / "odl_brief.sqlite3"
        prof = profiles.load_profile("commons")
        conn = store.connect(dbp)
        try:
            store.init_db(conn, prof)
            m = store.ensure_member(conn, "tester", trusted=True, is_admin=True)
            actor = store.Actor(member_id=m["id"], login="tester", is_admin=True)
            store.create_roadmap(conn, actor, {
                "id": "RM99",
                "title": "RenderWare VC2003 slice",
                "section": "x86/msvc-2003",
                "targets": [{"target": "0x0112c570", "size": 8, "state": "open"}],
            })
            b = brief.brief_one(conn, fdir, prof, "0x0112c570", project="spore")
            self.assertEqual(b["build"]["toolchain"], "x86/msvc-2003")
            self.assertEqual(b["isa"], "x86-msvc")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
