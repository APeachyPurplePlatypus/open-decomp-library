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


if __name__ == "__main__":
    unittest.main()
