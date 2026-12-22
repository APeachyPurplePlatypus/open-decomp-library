"""Tests for Track 3: Cross-Project Middleware Twin Matcher (/facts/twins, API, MCP)."""
from __future__ import annotations

import json
import pathlib
import tempfile
import threading
import unittest
import urllib.request

from odl import facts, importers, profiles, server, store, web_auth


class CrossProjectTwinMatcherTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.td.name)
        self.db_path = self.root / "odl.sqlite3"
        self.facts_dir = self.root / "facts"
        self.facts_dir.mkdir()

        # Build 3 tiny read-only facts DBs representing Fallout 3, FNV, and Fallout 4
        facts.build_facts_db(
            self.facts_dir / "f3decomp.sqlite3",
            meta={"project": "f3decomp", "source": "f3_test"},
            functions=[
                {"target_ref": "0x00a10000", "address": "0x00a10000", "size": 96,
                 "name": "public: virtual void __thiscall NiNode::UpdateDownwardPass(float, bool)",
                 "unit": "NiNode.obj", "toolchain": "x86/msvc-2005", "tier": "high"},
                {"target_ref": "0x00a20000", "address": "0x00a20000", "size": 44,
                 "name": "hkReferencedObject::removeReference",
                 "unit": "hkReferencedObject.obj", "toolchain": "x86/msvc-2005", "tier": "high"},
                {"target_ref": "0x00a30000", "address": "0x00a30000", "size": 32,
                 "name": "F3OnlyHelper::Tick", "unit": "F3Only.obj", "toolchain": "x86/msvc-2005", "tier": "high"},
            ],
        )
        facts.build_facts_db(
            self.facts_dir / "fnvdecomp.sqlite3",
            meta={"project": "fnvdecomp", "source": "fnv_test"},
            functions=[
                {"target_ref": "0x00a50000", "address": "0x00a50000", "size": 100,
                 "name": "NiNode::UpdateDownwardPass(class NiUpdateProcess &)",
                 "unit": "NiNode.obj", "toolchain": "x86/msvc-2008-sp1", "tier": "high"},
                {"target_ref": "0x00a60000", "address": "0x00a60000", "size": 48,
                 "name": "hkReferencedObject::removeReference(void) const",
                 "unit": "hkReferencedObject.obj", "toolchain": "x86/msvc-2008-sp1", "tier": "high"},
            ],
        )
        facts.build_facts_db(
            self.facts_dir / "f4decomp.sqlite3",
            meta={"project": "f4decomp", "source": "f4_test"},
            functions=[
                {"target_ref": "0x141b80000", "address": "0x141b80000", "size": 144,
                 "name": "RE::NiNode::UpdateDownwardPass",
                 "unit": "NiNode.obj", "toolchain": "x64/msvc-17.00", "tier": "high"},
                {"target_ref": "0x141b90000", "address": "0x141b90000", "size": 52,
                 "name": "Scaleform::String::GetLength",
                 "unit": "SF_String.obj", "toolchain": "x64/msvc-17.00", "tier": "high"},
            ],
        )

        self.prof = profiles.load_profile("commons")
        conn = store.connect(self.db_path)
        try:
            store.init_db(conn, self.prof)
            conn.commit()
        finally:
            conn.close()

        auth_cfg = web_auth.AuthConfig(dev_login_requested=True, open_membership=True)
        self.app = server.LibraryApp(self.db_path, self.prof, facts_path=self.facts_dir, auth_cfg=auth_cfg)
        self.httpd = server.create_server(self.app, "127.0.0.1", 0)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.t.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.td.cleanup()

    def test_normalization_and_cross_project_twin_matching(self):
        k1, d1 = facts.normalize_twin_key("public: virtual void __thiscall NiNode::UpdateDownwardPass(float, bool)")
        k2, _ = facts.normalize_twin_key("RE::NiNode::UpdateDownwardPass")
        k3, _ = facts.normalize_twin_key("NiNode::UpdateDownwardPass(class NiUpdateProcess &)")
        self.assertEqual(k1, "ninode::updatedownwardpass")
        self.assertEqual(k1, k2)
        self.assertEqual(k1, k3)
        self.assertEqual(d1, "NiNode::UpdateDownwardPass")

        kt, _ = facts.normalize_twin_key("void __thiscall hkArray<class hkpEntity *>::pushBack(class hkpEntity * const &)")
        self.assertEqual(kt, "hkarray::pushback")

        # MSVC mangled symbols decode cleanly and align with demangled sibling-game symbols
        km1, dm1 = facts.normalize_twin_key("?DetachAllChildren@NiNode@@QAEXXZ")
        self.assertEqual(km1, "ninode::detachallchildren")
        self.assertEqual(dm1, "NiNode::DetachAllChildren")
        km2, _ = facts.normalize_twin_key("??1NiNode@@UAE@XZ")
        self.assertEqual(km2, "ninode::~ninode")
        km3, _ = facts.normalize_twin_key("?removeReference@hkReferencedObject@@QBEXXZ")
        self.assertEqual(km3, "hkreferencedobject::removereference")
        # vftable/RTTI metadata is skipped cleanly
        self.assertEqual(facts.normalize_twin_key("??_7NiNode@@6B@"), ("", ""))

        res = facts.find_twins(self.facts_dir, "NiNode", min_projects=2)
        self.assertEqual(res["twin_count"], 1)
        row = res["twins"][0]
        self.assertEqual(row["project_count"], 3)
        self.assertEqual(set(row["projects"].keys()), {"f3decomp", "fnvdecomp", "f4decomp"})
        self.assertEqual(row["projects"]["f3decomp"]["address"], "0x00a10000")
        self.assertEqual(row["projects"]["fnvdecomp"]["toolchain"], "x86/msvc-2008-sp1")
        self.assertEqual(row["projects"]["f4decomp"]["address"], "0x141b80000")

        # Single-project symbol excluded at min_projects=2, included at min_projects=1
        r_single = facts.find_twins(self.facts_dir, "F3OnlyHelper", min_projects=2)
        self.assertEqual(r_single["twin_count"], 0)
        r_single1 = facts.find_twins(self.facts_dir, "F3OnlyHelper", min_projects=1)
        self.assertEqual(r_single1["twin_count"], 1)

    def test_http_ui_rest_api_and_mcp_facts_twins(self):
        # 1. HTML /facts/twins page renders all 3 games side-by-side
        with urllib.request.urlopen(self.base + "/facts/twins?q=NiNode", timeout=10) as r:
            self.assertEqual(r.status, 200)
            html = r.read().decode("utf-8")
        self.assertIn("Cross-Project Middleware Twin Matcher", html)
        self.assertIn("NiNode::UpdateDownwardPass", html)
        self.assertIn("0x00a10000", html)
        self.assertIn("0x00a50000", html)
        self.assertIn("0x141b80000", html)

        # 2. /fn/<addr> includes one-click Find Cross-Project Twins link
        with urllib.request.urlopen(self.base + "/fn/0x00a10000?project=f3decomp", timeout=10) as r2:
            self.assertEqual(r2.status, 200)
            fn_html = r2.read().decode("utf-8")
        self.assertIn("Find Cross-Project Twins", fn_html)
        self.assertIn("/facts/twins?q=NiNode", fn_html)

        # 3. GET /api/v1/facts/twins REST endpoint
        with urllib.request.urlopen(self.base + "/api/v1/facts/twins?q=hkReferencedObject&min=2", timeout=10) as r3:
            self.assertEqual(r3.status, 200)
            api = json.loads(r3.read().decode("utf-8"))
        self.assertTrue(api["ok"])
        self.assertEqual(api["twin_count"], 1)
        self.assertEqual(api["twins"][0]["project_count"], 2)

        # 4. MCP Streamable HTTP tools/call -> facts_twins
        req = urllib.request.Request(
            self.base + "/mcp",
            data=json.dumps({
                "jsonrpc": "2.0", "id": 7, "method": "tools/call",
                "params": {"name": "facts_twins", "arguments": {"query": "NiNode", "min_projects": 2}},
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as r4:
            self.assertEqual(r4.status, 200)
            rpc = json.loads(r4.read().decode("utf-8"))
        payload = json.loads(rpc["result"]["content"][0]["text"])
        self.assertEqual(payload["twin_count"], 1)
        self.assertEqual(payload["twins"][0]["project_count"], 3)
        hit = payload["twins"][0]["projects"]["f3decomp"]
        self.assertTrue(hit["address"] and hit["toolchain"])
        self.assertNotIn("source", hit)  # short reply; detail="full" keeps provenance per row

    def test_mwcc_demangler_and_dtk_console_twins(self):
        # CodeWarrior C++ mangling decode + normalization
        self.assertEqual(facts.decode_mwcc_mangled("calc__11J3DMaterialFPA4_Cf"), ("J3DMaterial::calc", "J3DMaterial"))
        self.assertEqual(facts.decode_mwcc_mangled("__ct__7JKRHeapFPvUl"), ("JKRHeap::JKRHeap", "JKRHeap"))
        self.assertEqual(facts.decode_mwcc_mangled("__dt__7JKRHeapFv"), ("JKRHeap::~JKRHeap", "JKRHeap"))
        self.assertEqual(facts.decode_mwcc_mangled("alloc__Q27JKernel7JKRHeapFUli"), ("JKernel::JKRHeap::alloc", "JKernel::JKRHeap"))
        self.assertEqual(facts.decode_mwcc_mangled("__vt__11J3DMaterial"), ("", ""))
        self.assertEqual(facts.normalize_twin_key("initialize__11J3DMaterialFv"), ("j3dmaterial::initialize", "J3DMaterial::initialize"))

        # Import two tiny synthetic dtk projects (TP + TWW) and match JSystem + Dolphin twins
        gc_dir = self.root / "gc_facts"
        gc_dir.mkdir()
        tp_sym = self.root / "tp_symbols.txt"
        tp_spl = self.root / "tp_splits.txt"
        tww_sym = self.root / "tww_symbols.txt"
        tp_spl.write_text(
            "Sections:\n\t.text type:code align:8\n\n"
            "JSystem/J3D/J3DMaterial.cpp:\n\t.text start:0x80316000 end:0x80317000\n"
            "dolphin/os/OSThread.c:\n\t.text start:0x80341000 end:0x80342000\n",
            encoding="utf-8",
        )
        tp_sym.write_text(
            "initialize__11J3DMaterialFv = .text:0x80316240; // type:function size:0x50 scope:global\n"
            "OSCreateThread = .text:0x8034128C; // type:function size:0x1E8 scope:global\n"
            "g_osActiveThread = .sdata:0x80450010; // type:object size:0x4 scope:global\n",
            encoding="utf-8",
        )
        tww_sym.write_text(
            "initialize__11J3DMaterialFv = .text:0x802de600; // type:function size:0x50 scope:global\n"
            "OSCreateThread = .text:0x8030803C; // type:function size:0x1E8 scope:global\n",
            encoding="utf-8",
        )
        r_tp = importers.import_dtk_symbols(tp_sym, gc_dir / "zeldaret-tp.sqlite3", splits_path=tp_spl, project_name="zeldaret-tp")
        r_tww = importers.import_dtk_symbols(tww_sym, gc_dir / "zeldaret-tww.sqlite3", project_name="zeldaret-tww")
        self.assertEqual(r_tp["functions"], 2)
        self.assertEqual(r_tp["units"], 2)
        self.assertEqual(r_tp["globals"], 1)
        self.assertEqual(r_tww["functions"], 2)

        tw = facts.find_twins(gc_dir, "J3DMaterial", min_projects=2)
        self.assertEqual(tw["twin_count"], 1)
        self.assertEqual(tw["twins"][0]["display"], "J3DMaterial::initialize")
        self.assertEqual(set(tw["twins"][0]["projects"].keys()), {"zeldaret-tp", "zeldaret-tww"})
        self.assertEqual(tw["twins"][0]["projects"]["zeldaret-tp"]["unit"], "JSystem/J3D/J3DMaterial.cpp")

        # New console project profiles load cleanly
        for pid in ("melee", "zeldaret-tp", "zeldaret-tww"):
            p = profiles.load_profile(pid)
            self.assertEqual(p.default_isa, "ppc-mwcc")

    def test_n64_splat_and_gba_pret_importers_and_console_twins(self):
        con_dir = self.root / "n64_gba_facts"
        con_dir.mkdir()

        # 1. N64 splat: single file + directory with multiple symbol_addrs*.txt
        pm_txt = self.root / "pm_symbol_addrs.txt"
        pm_txt.write_text(
            "osSendMesg = 0x8002A100; // type:func size:0x14C\n"
            "osCreateThread = 0x8002B200; // type:func size:0xC0\n"
            "func_8002C000 = 0x8002C000; // type:func\n"
            "gBattleStatus = 0x800DC070; // type:data size:0x40\n",
            encoding="utf-8",
        )
        ys_dir = self.root / "yoshi_splat"
        ys_dir.mkdir()
        (ys_dir / "symbol_addrs.txt").write_text("Main_ThreadEntry = 0x80069000; // type:func\n", encoding="utf-8")
        (ys_dir / "symbol_addrs_libultra.txt").write_text(
            "osTvType = 0x80000300; // size:0x4\n"
            "osSendMesg = 0x80082210; // size:0x14C defined:true\n"
            "osCreateThread = 0x80083100; // size:0xC0\n",
            encoding="utf-8",
        )
        r_pm = importers.import_splat_symbols(pm_txt, con_dir / "papermario.sqlite3", project_name="papermario", toolchain="mips/gcc")
        r_ys = importers.import_splat_symbols(ys_dir, con_dir / "yoshis-story.sqlite3", project_name="yoshis-story", toolchain="mips/ido-5.3")
        self.assertEqual(r_pm["functions"], 3)
        self.assertEqual(r_pm["globals"], 1)
        self.assertEqual(r_ys["functions"], 3)
        self.assertEqual(r_ys["globals"], 1)

        tw_n64 = facts.find_twins(con_dir, "osSendMesg", min_projects=2)
        self.assertEqual(tw_n64["twin_count"], 1)
        self.assertEqual(set(tw_n64["twins"][0]["projects"].keys()), {"papermario", "yoshis-story"})
        self.assertEqual(tw_n64["twins"][0]["projects"]["yoshis-story"]["address"], "0x80082210")

        # 2. GBA pret: .sym file mode + repo ld_script.ld directory mode
        fr_sym = self.root / "pokefirered.sym"
        fr_sym.write_text(
            "080002ac T AgbMain\n"
            "081dd010 T m4aSoundInit\n"
            "02000000 B gHeap\n",
            encoding="utf-8",
        )
        em_repo = self.root / "pokeemerald_repo"
        (em_repo / "src").mkdir(parents=True)
        (em_repo / "ld_script.ld").write_text(
            "SECTIONS { .text : { src/main.o(.text); src/m4a.o(.text); } }\n",
            encoding="utf-8",
        )
        (em_repo / "src" / "main.c").write_text("void AgbMain(void)\n{\n    return;\n}\n", encoding="utf-8")
        (em_repo / "src" / "m4a.s").write_text("\tthumb_func_start m4aSoundInit\nm4aSoundInit:\n\tbx lr\n", encoding="utf-8")

        r_fr = importers.import_pret_symbols(fr_sym, con_dir / "pokefirered.sqlite3", project_name="pokefirered")
        r_em = importers.import_pret_symbols(em_repo, con_dir / "pokeemerald.sqlite3", project_name="pokeemerald")
        self.assertEqual(r_fr["functions"], 2)
        self.assertEqual(r_fr["globals"], 1)
        self.assertEqual(r_em["functions"], 2)
        self.assertEqual(r_em["units"], 2)

        tw_gba = facts.find_twins(con_dir, "m4aSoundInit", min_projects=2)
        self.assertEqual(tw_gba["twin_count"], 1)
        self.assertEqual(set(tw_gba["twins"][0]["projects"].keys()), {"pokefirered", "pokeemerald"})

        # Verify all 6 new N64 & GBA project profiles load cleanly
        for pid in ("papermario", "sf64", "yoshis-story"):
            self.assertEqual(profiles.load_profile(pid).default_isa, "mips-ido")
        for pid in ("pokeemerald", "pokefirered", "zeldaret-tmc"):
            self.assertEqual(profiles.load_profile(pid).default_isa, "arm-gcc")

    def test_itanium_demangler_switch_csv_yml_and_3ds_cro_importers(self):
        import struct as _struct

        # Itanium C++ ABI demangling for Switch (sead/nn/Havok) & 3DS CRO0
        self.assertEqual(facts.decode_itanium_mangled("_ZN4sead14SafeStringBaseIcED2Ev"), ("sead::SafeStringBase::~SafeStringBase", "sead::SafeStringBase"))
        self.assertEqual(facts.decode_itanium_mangled("_ZN18hkReferencedObject12addReferenceEv"), ("hkReferencedObject::addReference", "hkReferencedObject"))
        self.assertEqual(facts.decode_itanium_mangled("_ZTV18hkReferencedObject"), ("", ""))
        self.assertEqual(facts.normalize_twin_key("_ZN18hkReferencedObject12addReferenceEv"), ("hkreferencedobject::addreference", "hkReferencedObject::addReference"))

        sw_dir = self.root / "sw_facts"
        sw_dir.mkdir()
        # BotW CSV format
        botw_csv = self.root / "uking_functions.csv"
        botw_csv.write_text(
            "Address,Quality,Size,Name\n"
            "0x000000710000274c,O,000064,_ZN4sead14SafeStringBaseIcED2Ev\n"
            "0x0000007100100000,O,000032,_ZN18hkReferencedObject12addReferenceEv\n",
            encoding="utf-8",
        )
        # OdysseyDecomp file_list.yml format
        od_yml = self.root / "file_list.yml"
        od_yml.write_text(
            "lib/sead/SafeString.cpp:\n"
            "  '.text':\n"
            "  - offset: 0x00004000\n"
            "    size: 64\n"
            "    label: _ZN4sead14SafeStringBaseIcED2Ev\n"
            "    status: Matching\n",
            encoding="utf-8",
        )
        r_bw = importers.import_switch_symbols(botw_csv, sw_dir / "zeldaret-botw.sqlite3", project_name="zeldaret-botw")
        r_od = importers.import_switch_symbols(od_yml, sw_dir / "odyssey.sqlite3", project_name="odyssey")
        self.assertEqual(r_bw["functions"], 2)
        self.assertEqual(r_od["functions"], 1)

        tw_sw = facts.find_twins(sw_dir, "sead::SafeStringBase", min_projects=2)
        self.assertEqual(tw_sw["twin_count"], 1)
        self.assertEqual(set(tw_sw["twins"][0]["projects"].keys()), {"zeldaret-botw", "odyssey"})

        # Synthetic minimal 3DS CRO0 binary with 1 exported Itanium symbol
        cro_p = self.root / "sample.cro"
        buf = bytearray(0x200)
        buf[0x80:0x84] = b"CRO0"
        sym_off = 0x160
        sym_bytes = b"_ZN9xy_system2bg6System13SetIsCallDrawEb\x00"
        buf[sym_off:sym_off + len(sym_bytes)] = sym_bytes
        exp_off = 0x140
        _struct.pack_into("<II", buf, 0xD0, exp_off, 1)
        _struct.pack_into("<II", buf, exp_off, sym_off, 0x1234)
        cro_p.write_bytes(bytes(buf))
        r_cro = importers.import_cro_symbols(cro_p, sw_dir / "pokemon-y-3ds.sqlite3", project_name="pokemon-y-3ds")
        self.assertEqual(r_cro["functions"], 1)

        # All 5 new profiles load cleanly
        for pid in ("zeldaret-botw", "odyssey", "sotn-ps1", "pokeheartgold", "pokemon-y-3ds"):
            self.assertIsNotNone(profiles.load_profile(pid))


if __name__ == "__main__":
    unittest.main()
