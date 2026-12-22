"""Tests for the pure-Python MSF 7.0 local PDB reader & importer (`odl.pdb_reader`, `--format pdb`)."""
from __future__ import annotations

import pathlib
import struct
import tempfile
import unittest

from odl import cli, facts, importers, pdb_reader, profiles


def _pack_cv_rec(rectyp: int, payload: bytes) -> bytes:
    # Pad record payload to 4-byte boundary as CodeView does
    pad = (-len(payload)) % 4
    body = payload + (b"\x00" * pad)
    return struct.pack("<HH", len(body) + 2, rectyp) + body


def _build_synthetic_tpi(*, use_v2: bool = False, ptr_shift: int = 0) -> bytes:
    """Build a minimal 100% synthetic CodeView TPI Stream 2 with LF_CLASS/LF_STRUCTURE (v1 or v2),
    LF_FIELDLIST, LF_INDEX continuation, LF_BCLASS, LF_MEMBER, LF_POINTER, and LF_ARRAY."""
    recs: list[bytes] = []

    def add(leaf: int, payload: bytes) -> int:
        ti = 0x1000 + len(recs)
        recs.append(_pack_cv_rec(leaf, payload))
        return ti

    # 0x1000: LF_FIELDLIST for base class NiObject (m_uiRefCount @ 0x4)
    fl_base = struct.pack("<HHIH", pdb_reader.LF_MEMBER, 3, 0x0075, 4) + b"m_uiRefCount\x00"
    fl_base += b"\xf2\xf1"[:(-len(fl_base)) % 4]
    ti_fl_base = add(pdb_reader.LF_FIELDLIST, fl_base)

    # 0x1001: NiObject struct (v1 or v2)
    if use_v2:
        # LF_STRUCTURE2: property(u32), field(u32), derived(u32), vshape(u32), num_count, num_size, name
        base_pay = struct.pack("<IIIIHH", 0, ti_fl_base, 0, 0, 1, 8 + ptr_shift) + b"NiObject\x00"
        ti_base = add(pdb_reader.LF_STRUCTURE2, base_pay)
    else:
        base_pay = struct.pack("<HHIIIH", 1, 0, ti_fl_base, 0, 0, 8 + ptr_shift) + b"NiObject\x00"
        ti_base = add(pdb_reader.LF_STRUCTURE, base_pay)

    # 0x1002: LF_POINTER -> NiObject*
    ti_ptr_base = add(pdb_reader.LF_POINTER, struct.pack("<II", ti_base, 0x0000000A))

    # 0x1003: LF_ARRAY -> float[3] (12 bytes)
    ti_arr_f3 = add(pdb_reader.LF_ARRAY, struct.pack("<IIH", 0x0040, 0x0075, 12) + b"\x00")

    # 0x1004: Continuation LF_FIELDLIST chunk (LF_BCLASS NiObject @ 0 + LF_MEMBER m_pkParent)
    fl_part1 = bytearray()
    fl_part1 += struct.pack("<HHIH", pdb_reader.LF_BCLASS, 3, ti_base, 0)
    m1 = struct.pack("<HHIH", pdb_reader.LF_MEMBER, 3, ti_ptr_base, 8 + ptr_shift) + b"m_pkParent\x00"
    if len(m1) % 4:
        pad = 4 - (len(m1) % 4)
        m1 += bytes([0xF0 + pad]) + b"\x00" * (pad - 1)
    fl_part1 += m1
    ti_fl_part1 = add(pdb_reader.LF_FIELDLIST, bytes(fl_part1))

    # 0x1005: Primary LF_FIELDLIST referencing continuation via LF_INDEX + m_vPos + m_uFlags
    fl_main = bytearray()
    fl_main += struct.pack("<HHI", pdb_reader.LF_INDEX, 0, ti_fl_part1)
    m2 = struct.pack("<HHIH", pdb_reader.LF_MEMBER, 3, ti_arr_f3, 0x10 + ptr_shift * 2) + b"m_vPos\x00"
    if len(m2) % 4:
        pad = 4 - (len(m2) % 4)
        m2 += bytes([0xF0 + pad]) + b"\x00" * (pad - 1)
    fl_main += m2
    if ptr_shift > 0:
        # Extra field unique to the 64-bit build
        m3 = struct.pack("<HHIH", pdb_reader.LF_MEMBER, 3, 0x0075, 0x24 + ptr_shift * 2) + b"m_uRemasteredFlags\x00"
        if len(m3) % 4:
            pad = 4 - (len(m3) % 4)
            m3 += bytes([0xF0 + pad]) + b"\x00" * (pad - 1)
        fl_main += m3
    ti_fl_main = add(pdb_reader.LF_FIELDLIST, bytes(fl_main))

    # 0x1006: Forward-ref stub for NiNode (props & 0x0080 -> must be skipped!)
    fwd_pay = struct.pack("<HHIIIH", 0, 0x0080, 0, 0, 0, 0) + b"NiNode\x00"
    add(pdb_reader.LF_CLASS, fwd_pay)

    # 0x1007: Complete NiNode definition
    node_sz = 0x20 + ptr_shift * 3
    if use_v2:
        node_pay = struct.pack("<IIIIHH", 0, ti_fl_main, 0, 0, 3, node_sz) + b"NiNode\x00"
        add(pdb_reader.LF_CLASS2, node_pay)
    else:
        node_pay = struct.pack("<HHIIIH", 3, 0, ti_fl_main, 0, 0, node_sz) + b"NiNode\x00"
        add(pdb_reader.LF_CLASS, node_pay)

    # 0x1008 + 0x1009: LF_FIELDLIST (LF_ENUMERATE) + LF_ENUM FormType
    fl_enum = bytearray()
    e1 = struct.pack("<HHH", pdb_reader.LF_ENUMERATE, 3, 0) + b"kFormType_None\x00"
    if len(e1) % 4:
        pad = 4 - (len(e1) % 4)
        e1 += bytes([0xF0 + pad]) + b"\x00" * (pad - 1)
    fl_enum += e1
    e2 = struct.pack("<HHH", pdb_reader.LF_ENUMERATE, 3, 42) + b"kFormType_NPC\x00"
    if len(e2) % 4:
        pad = 4 - (len(e2) % 4)
        e2 += bytes([0xF0 + pad]) + b"\x00" * (pad - 1)
    fl_enum += e2
    ti_fl_enum = add(pdb_reader.LF_FIELDLIST, bytes(fl_enum))
    add(pdb_reader.LF_ENUM, struct.pack("<HHII", 2, 0, 0x0074, ti_fl_enum) + b"FormType\x00")

    body = b"".join(recs)
    hdr = struct.pack("<IIIII", 20040203, 56, 0x1000, 0x1000 + len(recs), len(body)) + (b"\x00" * 36)
    return hdr + body


def _build_synthetic_msf7_pdb(
    path: pathlib.Path, *, machine: int = 0x01F2, tpi_data: bytes = b""
) -> None:
    """Build a minimal 100% synthetic clean-room MSF 7.0 PDB in memory (zero proprietary data)."""
    bs = 4096

    # Stream 4: PE COFF section headers (.text at RVA 0x10000, .data at RVA 0x50000)
    sec1 = b".text\x00\x00\x00" + struct.pack("<IIIIIIHHI", 0x40000, 0x10000, 0x40000, 0x400, 0, 0, 0, 0, 0x60000020)
    sec2 = b".data\x00\x00\x00" + struct.pack("<IIIIIIHHI", 0x10000, 0x50000, 0x10000, 0x40400, 0, 0, 0, 0, 0xC0000040)
    sec_stream_data = sec1 + sec2

    # Stream 5: Module 0 symbol stream (C13 sig + S_GPROC32 + S_LPROC32)
    proc1_pay = struct.pack("<IIIIIIIHI", 0, 0, 0, 0x80, 0, 0, 0, 0, 0)  # placeholder layout fix below
    proc1_pay = struct.pack("<IIIIIIIIHB", 0, 0, 0, 0x80, 0, 0, 0x1001, 0x120, 1, 0) + b"rage::phBoundBox::CalcExtent\x00"
    proc2_pay = struct.pack("<IIIIIIIIHB", 0, 0, 0, 0x44, 0, 0, 0x1002, 0x200, 1, 0) + b"?Update@NiNode@@QAEXXZ\x00"
    mod0_syms = struct.pack("<I", 4) + _pack_cv_rec(pdb_reader.S_GPROC32, proc1_pay) + _pack_cv_rec(pdb_reader.S_LPROC32, proc2_pay)

    # Stream 6: Global Symbol Record stream (S_PUB32 function + S_PUB32 data)
    pub_fn = struct.pack("<IIH", 0x00000002, 0x340, 1) + b"__savegprlr_14\x00"
    pub_dat = struct.pack("<IIH", 0x00000000, 0x080, 2) + b"g_pGlobalWorld\x00"
    sym_rec_data = _pack_cv_rec(pdb_reader.S_PUB32, pub_fn) + _pack_cv_rec(pdb_reader.S_PUB32, pub_dat)

    # Stream 3: DBI stream
    # Module Info entry: 64-byte header (mod_sym_stream at +34, sym_byte_size at +36) + mod_name + obj_name + align4
    mod_hdr = bytearray(64)
    struct.pack_into("<H", mod_hdr, 34, 5)
    struct.pack_into("<I", mod_hdr, 36, len(mod0_syms))
    mod_str = b"C:\\build\\rage\\phBoundBox.obj\x00C:\\build\\rage\\physics.lib\x00"
    mod_entry = bytes(mod_hdr) + mod_str
    mod_entry += b"\x00" * ((-len(mod_entry)) % 4)

    # Optional debug header: 11 uint16 entries with 0-based index 5 = stream 4 (SectionHdr)
    opt_dbg = struct.pack("<11H", 0xFFFF, 0xFFFF, 0xFFFF, 0xFFFF, 0xFFFF, 4, 0xFFFF, 0xFFFF, 0xFFFF, 0xFFFF, 0xFFFF)

    dbi_hdr = struct.pack(
        "<iIIHHHHHHiiiiiIiiHHI",
        -1, 19990903, 1, 0xFFFF, 0, 0xFFFF,
        0, 6, 0,                      # sym_record_stream = 6
        len(mod_entry), 0, 0, 0,
        0, 0, len(opt_dbg), 0,
        0, machine, 0,
    )
    dbi_data = dbi_hdr + mod_entry + opt_dbg

    # Streams 0..6: 0=olddir, 1=PDB, 2=TPI, 3=DBI, 4=SectionHdr, 5=Mod0, 6=SymRecs
    streams = [b"", b"\x00" * 16, tpi_data, dbi_data, sec_stream_data, mod0_syms, sym_rec_data]

    # Allocate blocks starting at block 3 (block 0=superblock, 1=FPM1, 2=FPM2)
    next_blk = 3
    stream_blocks: list[list[int]] = []
    block_payloads: dict[int, bytes] = {}
    for data in streams:
        if not data:
            stream_blocks.append([])
            continue
        nb = (len(data) + bs - 1) // bs
        blks = list(range(next_blk, next_blk + nb))
        next_blk += nb
        stream_blocks.append(blks)
        for i, blk in enumerate(blks):
            chunk = data[i * bs:(i + 1) * bs]
            block_payloads[blk] = chunk + b"\x00" * (bs - len(chunk))

    # Build Stream Directory
    dir_buf = bytearray(struct.pack("<I", len(streams)))
    for data in streams:
        dir_buf.extend(struct.pack("<I", len(data)))
    for blks in stream_blocks:
        for b in blks:
            dir_buf.extend(struct.pack("<I", b))
    dir_bytes = bytes(dir_buf)
    dir_blk = next_blk
    next_blk += 1
    block_payloads[dir_blk] = dir_bytes + b"\x00" * (bs - len(dir_bytes))

    # Block Map block pointing to dir_blk
    bmap_blk = next_blk
    next_blk += 1
    bmap_raw = struct.pack("<I", dir_blk)
    block_payloads[bmap_blk] = bmap_raw + b"\x00" * (bs - len(bmap_raw))

    # Superblock at block 0
    super_raw = pdb_reader.MSF7_MAGIC + struct.pack("<IIIIII", bs, 1, next_blk, len(dir_bytes), 0, bmap_blk)
    block_payloads[0] = super_raw + b"\x00" * (bs - len(super_raw))

    out = bytearray(next_blk * bs)
    for blk, chunk in block_payloads.items():
        out[blk * bs:(blk + 1) * bs] = chunk
    path.write_bytes(bytes(out))


class PdbImporterTests(unittest.TestCase):
    def test_synthetic_x360_pdb_import_and_facts_query(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            pdb_p = root / "sample_x360.pdb"
            db_p = root / "sample_x360.sqlite3"
            _build_synthetic_msf7_pdb(pdb_p, machine=0x01F2)

            res = importers.import_pdb(pdb_p, db_p, project_name="gta4-local")
            self.assertEqual(res["arch"], "ppc")
            self.assertEqual(res["toolchain"], "ppc/msvc-x360")
            self.assertEqual(res["image_base"], "0x82000000")
            self.assertEqual(res["functions"], 3)
            self.assertEqual(res["globals"], 1)
            self.assertEqual(res["units"], 1)

            # Query read-only facts DB for exact VA (0x82000000 + 0x10000 + 0x120 = 0x82010120)
            fn1 = facts.lookup_function(db_p, "0x82010120")
            self.assertIsNotNone(fn1.get("function"))
            self.assertEqual(fn1["function"]["name"], "rage::phBoundBox::CalcExtent")
            self.assertEqual(fn1["function"]["size"], 0x80)
            self.assertEqual(fn1["function"]["unit"], "phBoundBox.obj")

            # Verify MSVC mangled symbol decoded cleanly
            fn2 = facts.lookup_function(db_p, "0x82010200")
            self.assertIsNotNone(fn2.get("function"))
            self.assertEqual(fn2["function"]["name"], "NiNode::Update")
            self.assertEqual(fn2["function"]["class_name"], "NiNode")
            self.assertEqual(fn2["function"]["decorated"], "?Update@NiNode@@QAEXXZ")

            # Verify S_PUB32 function captured
            fn3 = facts.lookup_function(db_p, "0x82010340")
            self.assertIsNotNone(fn3.get("function"))
            self.assertEqual(fn3["function"]["name"], "__savegprlr_14")

            # Verify CLI import-facts --format pdb + --image-base override works end-to-end
            db_cli = root / "cli_out.sqlite3"
            rc = cli.main([
                "import-facts", "--format", "pdb",
                "--input", str(pdb_p), "--out", str(db_cli),
                "--profile", "gta4-local", "--image-base", "0x83000000",
            ])
            self.assertEqual(rc, 0)
            fn_ov = facts.lookup_function(db_cli, "0x83010120")
            self.assertIsNotNone(fn_ov.get("function"))

    def test_gta4_libertyrecomp_profile_loads(self):
        pr = profiles.load_profile("gta4-libertyrecomp")
        self.assertEqual(pr.default_isa, "ppc-mwcc")
        self.assertIn("Static Recompilation", pr.source_status)
        self.assertIn("ppc/msvc-x360", pr.inherits_sections)

    def test_tpi_struct_layout_v1_v2_and_cross_game_type_diff(self):
        from odl import server as srvm

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            facts_dir = root / "facts"
            facts_dir.mkdir()

            # Build 32-bit X360 (v1 LF_CLASS) and 64-bit MSVC 2022 (v2 LF_CLASS2) synthetic PDBs
            pdb_32 = root / "fnv_x360.pdb"
            pdb_64 = root / "oblivion_rem.pdb"
            _build_synthetic_msf7_pdb(pdb_32, machine=0x01F2, tpi_data=_build_synthetic_tpi(use_v2=False, ptr_shift=0))
            _build_synthetic_msf7_pdb(pdb_64, machine=0x8664, tpi_data=_build_synthetic_tpi(use_v2=True, ptr_shift=4))

            r32 = importers.import_pdb(pdb_32, facts_dir / "fnv-x360.sqlite3", project_name="fnv-x360")
            r64 = importers.import_pdb(pdb_64, facts_dir / "oblivion-remastered.sqlite3", project_name="oblivion-remastered")
            self.assertEqual(r32["types"], 3)
            self.assertEqual(r64["types"], 3)

            # Enum extraction verified (LF_ENUM + LF_ENUMERATE)
            en = facts.lookup_type(facts_dir, "FormType", project="fnv-x360")["type"]
            self.assertEqual(en["kind"], "enum")
            self.assertEqual([(f["name"], f["offset"]) for f in en["fields"]], [("kFormType_None", "0"), ("kFormType_NPC", "42")])

            # Single-type lookup confirms base inheritance, array count, and LF_INDEX continuation fields
            t32 = facts.lookup_type(facts_dir, "NiNode", project="fnv-x360")["type"]
            self.assertEqual(t32["size"], 0x20)
            self.assertEqual(t32["bases"], ["NiObject"])
            self.assertEqual([f["name"] for f in t32["fields"]], ["m_pkParent", "m_vPos"])
            self.assertEqual(t32["fields"][0]["type"], "NiObject*")
            self.assertEqual(t32["fields"][1]["type"], "float[3]")

            # Cross-game struct layout diff aligns shifted offsets + unique 64-bit fields
            diff = facts.diff_type_layouts(facts_dir, "class NiNode")
            self.assertEqual(diff["matched_count"], 2)
            self.assertEqual(diff["size_min"], 0x20)
            self.assertEqual(diff["size_max"], 0x2C)
            self.assertEqual(diff["size_delta"], 0x0C)
            by_fld = {r["field"]: r for r in diff["field_rows"]}
            self.assertEqual(by_fld["m_pkParent"]["status"], "SHIFTED")
            self.assertEqual(by_fld["m_pkParent"]["max_shift"], 4)
            self.assertEqual(by_fld["m_vPos"]["status"], "SHIFTED")
            self.assertEqual(by_fld["m_vPos"]["max_shift"], 8)
            self.assertEqual(by_fld["m_uRemasteredFlags"]["status"], "ONLY_IN")

            # Verify HTTP UI, JSON API, and MCP facts_type_diff tool end-to-end
            app = srvm.LibraryApp(
                db_path=str(root / "lib.sqlite3"),
                profile=profiles.load_profile("commons"),
                facts_path=str(facts_dir),
            )
            html = app.render_facts_type_diff({"name": ["NiNode"]}, "blue", "cozy").decode("utf-8")
            self.assertIn("Cross-Game Struct Layout Diff", html)
            self.assertIn("m_pkParent", html)
            self.assertIn("m_uRemasteredFlags", html)
            self.assertIn("SHIFT +0x8", html)
            self.assertIn('data-copy-table-md="type-diff-grid"', html)

            st, mcp_out = app.execute_tool("facts_type_diff", {"name": "NiNode", "flatten": True}, None)
            self.assertEqual(st, 200)
            self.assertEqual(mcp_out["matched_count"], 2)
            self.assertTrue(mcp_out["flatten"])
            flat_names = [r["field"] for r in mcp_out["field_rows"]]
            self.assertIn("m_uiRefCount", flat_names)
            self.assertIn("m_pkParent", flat_names)

            # C++ header generator (MCP + CLI) emits flattened bases, padding gaps, and static_asserts
            st_h, hdr_out = app.execute_tool("facts_header", {"name": "NiNode", "project": "fnv-x360", "flatten": True}, None)
            self.assertEqual(st_h, 200)
            cpp = hdr_out["header_cpp"]
            self.assertIn("struct NiNode {", cpp)
            self.assertIn("// --- NiObject ---", cpp)
            self.assertIn("m_uiRefCount;", cpp)
            self.assertIn("float m_vPos[3];", cpp)
            self.assertIn('static_assert(sizeof(NiNode) == 0x20', cpp)
            self.assertIn('static_assert(offsetof(NiNode, m_uiRefCount) == 0x4', cpp)

            # Enum header generation
            st_e, ehdr = app.execute_tool("facts_header", {"name": "FormType", "project": "fnv-x360"}, None)
            self.assertEqual(st_e, 200)
            self.assertIn("enum FormType : int", ehdr["header_cpp"])
            self.assertIn("kFormType_NPC = 42,", ehdr["header_cpp"])

            # CLI odl header --facts writes .h cleanly
            out_h = root / "NiNode.h"
            self.assertEqual(cli.main(["header", "NiNode", "--project", "fnv-x360", "--facts", str(facts_dir), "--out", str(out_h)]), 0)
            self.assertIn("static_assert(sizeof(NiNode) == 0x20", out_h.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
