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


def _build_synthetic_msf7_pdb(path: pathlib.Path, *, machine: int = 0x01F2) -> None:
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
    streams = [b"", b"\x00" * 16, b"", dbi_data, sec_stream_data, mod0_syms, sym_rec_data]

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


if __name__ == "__main__":
    unittest.main()
