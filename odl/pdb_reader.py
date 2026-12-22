"""Pure-Python zero-dependency Microsoft PDB (MSF 7.0) symbol & unit reader.

Strictly for **Layer 2 local/private** `facts.sqlite3` generation on the user's own
machine (`odl import-facts --format pdb`). Extracts ONLY clean-room symbol metadata
(function names, addresses, byte sizes, `.obj` translation units, and named globals) —
never binary bytes, disassembly, or source text.

Supports Win32 (`i386`), Win64 (`AMD64`), and Xbox 360 Xenon (`0x01F2` / PowerPC) PDBs
using Python's standard library only (`struct`, `pathlib`).
"""
from __future__ import annotations

import pathlib
import struct
from typing import Any

MSF7_MAGIC = b"Microsoft C/C++ MSF 7.00\r\n\x1aDS\x00\x00\x00"

# CodeView symbol record type constants (Microsoft CV / LLVM PDB specification)
S_LDATA32 = 0x110C
S_GDATA32 = 0x110D
S_PUB32 = 0x110E
S_LPROC32 = 0x110F
S_GPROC32 = 0x1110
S_LPROC32_ID = 0x1146
S_GPROC32_ID = 0x1147
S_LPROC32_DPC = 0x1155
S_LPROC32_DPC_ID = 0x1156

_PROC_RECTYPS = frozenset({S_LPROC32, S_GPROC32, S_LPROC32_ID, S_GPROC32_ID, S_LPROC32_DPC, S_LPROC32_DPC_ID})
_DATA_RECTYPS = frozenset({S_LDATA32, S_GDATA32})

# PE COFF Machine IDs -> (default_image_base, default_toolchain, arch_name)
MACHINE_DEFAULTS: dict[int, tuple[int, str, str]] = {
    0x014C: (0x00400000, "x86/msvc", "x86"),
    0x8664: (0x140000000, "x64/msvc", "x64"),
    0x01F2: (0x82000000, "ppc/msvc-x360", "ppc"),     # Xbox 360 Xenon PowerPC
    0x01F0: (0x82000000, "ppc/msvc-x360", "ppc"),     # PowerPC LE
    0x01C0: (0x00400000, "arm/msvc", "arm"),
    0xAA64: (0x140000000, "aarch64/msvc", "arm64"),
}


class PdbError(ValueError):
    """Raised when a file is not a valid MSF 7.0 PDB or cannot be parsed."""


def _align4(n: int) -> int:
    return (n + 3) & ~3


def _read_cstr(buf: bytes | memoryview, offset: int) -> tuple[str, int]:
    """Read a NUL-terminated UTF-8/latin-1 string starting at `offset`, returning `(text, next_offset)`."""
    raw = bytes(buf) if isinstance(buf, memoryview) else buf
    end = raw.find(b"\x00", offset)
    if end < 0:
        return raw[offset:].decode("utf-8", errors="replace"), len(raw)
    return raw[offset:end].decode("utf-8", errors="replace"), end + 1


class MsfFile:
    """Lazy random-access reader for Microsoft MSF 7.0 container streams (PDB files)."""

    def __init__(self, path: str | pathlib.Path):
        self.path = pathlib.Path(path)
        self._fp = self.path.open("rb")
        try:
            self._init_directory()
        except Exception:
            self._fp.close()
            raise

    def close(self) -> None:
        self._fp.close()

    def __enter__(self) -> "MsfFile":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _read_blocks(self, block_indices: list[int], total_size: int) -> bytes:
        if total_size <= 0 or not block_indices:
            return b""
        bs = self.block_size
        out = bytearray()
        rem = total_size
        for blk in block_indices:
            if rem <= 0:
                break
            self._fp.seek(blk * bs)
            take = bs if rem >= bs else rem
            chunk = self._fp.read(take)
            if len(chunk) < take:
                chunk += b"\x00" * (take - len(chunk))
            out.extend(chunk)
            rem -= take
        return bytes(out)

    def _init_directory(self) -> None:
        hdr = self._fp.read(56)
        if len(hdr) < 56 or hdr[:32] != MSF7_MAGIC:
            raise PdbError(f"{self.path.name}: not a Microsoft MSF 7.00 PDB file")
        bs, _fpm, num_blocks, dir_bytes, _unk, block_map_addr = struct.unpack_from("<IIIIII", hdr, 32)
        if bs < 512 or bs > 65536 or (bs & (bs - 1)) != 0:
            raise PdbError(f"{self.path.name}: invalid MSF block size {bs}")
        self.block_size = bs
        self.num_blocks = num_blocks

        num_dir_blocks = (dir_bytes + bs - 1) // bs
        self._fp.seek(block_map_addr * bs)
        map_raw = self._fp.read(num_dir_blocks * 4)
        if len(map_raw) < num_dir_blocks * 4:
            raise PdbError(f"{self.path.name}: truncated MSF directory block map")
        dir_blocks = list(struct.unpack(f"<{num_dir_blocks}I", map_raw))
        dir_data = self._read_blocks(dir_blocks, dir_bytes)
        if len(dir_data) < 4:
            raise PdbError(f"{self.path.name}: empty MSF stream directory")

        (num_streams,) = struct.unpack_from("<I", dir_data, 0)
        off = 4
        if off + num_streams * 4 > len(dir_data):
            raise PdbError(f"{self.path.name}: truncated stream size table")
        sizes = list(struct.unpack_from(f"<{num_streams}I", dir_data, off))
        off += num_streams * 4

        self.stream_sizes: list[int] = sizes
        self.stream_blocks: list[list[int]] = []
        for sz in sizes:
            if sz == 0 or sz == 0xFFFFFFFF:
                self.stream_blocks.append([])
                continue
            nb = (sz + bs - 1) // bs
            if off + nb * 4 > len(dir_data):
                raise PdbError(f"{self.path.name}: truncated stream block list")
            blks = list(struct.unpack_from(f"<{nb}I", dir_data, off))
            off += nb * 4
            self.stream_blocks.append(blks)

    def stream_size(self, idx: int) -> int:
        if idx < 0 or idx >= len(self.stream_sizes):
            return 0
        sz = self.stream_sizes[idx]
        return 0 if sz == 0xFFFFFFFF else sz

    def read_stream(self, idx: int, max_bytes: int | None = None) -> bytes:
        sz = self.stream_size(idx)
        if sz <= 0:
            return b""
        want = min(sz, max_bytes) if max_bytes is not None else sz
        return self._read_blocks(self.stream_blocks[idx], want)


def _parse_section_headers(raw: bytes) -> list[dict[str, Any]]:
    """Parse COFF 40-byte IMAGE_SECTION_HEADER entries (1-based segment index = list index + 1)."""
    out: list[dict[str, Any]] = []
    n = len(raw) // 40
    for i in range(n):
        base = i * 40
        name = raw[base:base + 8].split(b"\x00", 1)[0].decode("ascii", errors="replace").strip()
        vsize, vaddr, _rsize, _rptr = struct.unpack_from("<IIII", raw, base + 8)
        (chars,) = struct.unpack_from("<I", raw, base + 36)
        is_code = bool(chars & 0x20000020) or name.lower() in (".text", "text", ".code", ".init")
        out.append({"name": name, "vsize": vsize, "vaddr": vaddr, "chars": chars, "is_code": is_code})
    return out


def _short_unit_name(mod_name: str) -> str:
    """Turn `D:\\build\\release\\obj\\NiNode.obj` into a clean portable `NiNode.obj`."""
    s = (mod_name or "").replace("\\", "/").strip()
    if not s:
        return ""
    if "/" in s:
        return s.rsplit("/", 1)[-1]
    return s


def _iter_cv_records(buf: bytes, start: int = 0, limit: int | None = None):
    """Yield `(rectyp, payload_bytes)` for CodeView records in `buf[start:limit]`."""
    end = min(len(buf), limit) if limit is not None else len(buf)
    pos = start
    while pos + 4 <= end:
        reclen, rectyp = struct.unpack_from("<HH", buf, pos)
        if reclen < 2:
            break
        rec_end = pos + 2 + reclen
        if rec_end > end:
            break
        yield rectyp, buf[pos + 4:rec_end]
        pos = rec_end


def read_pdb_symbols(
    pdb_path: str | pathlib.Path,
    *,
    image_base: int | None = None,
    include_module_procs: bool = True,
) -> dict[str, Any]:
    """Extract clean-room function, unit, and global symbol metadata from an MSF 7.0 PDB file."""
    with MsfFile(pdb_path) as msf:
        dbi = msf.read_stream(3)
        if len(dbi) < 64:
            raise PdbError(f"{pathlib.Path(pdb_path).name}: missing or truncated DBI stream (stream 3)")

        (
            _ver_sig, _ver_hdr, _age, _global_idx, _build_no, _pub_idx,
            _pdb_dll_ver, sym_rec_stream, _pdb_dll_rbld,
            mod_info_sz, sec_con_sz, sec_map_sz, src_info_sz,
            type_srv_sz, _mfc_idx, opt_dbg_sz, ec_sz,
            _flags, machine, _pad,
        ) = struct.unpack_from("<iIIHHHHHHiiiiiIiiHHI", dbi, 0)

        def_base, def_tc, arch = MACHINE_DEFAULTS.get(machine, (0x00400000, "x86/msvc", "x86"))
        base_va = def_base if image_base is None else int(image_base)

        # Optional Debug Header -> Section Headers (0-based index 5 = SectionHdr, index 10 = SectionHdrOrig)
        opt_off = 64 + mod_info_sz + sec_con_sz + sec_map_sz + src_info_sz + type_srv_sz + ec_sz
        sections: list[dict[str, Any]] = []
        if opt_dbg_sz >= 12 and opt_off + opt_dbg_sz <= len(dbi):
            cnt = opt_dbg_sz // 2
            dbg_streams = struct.unpack_from(f"<{cnt}H", dbi, opt_off)
            sec_stream = dbg_streams[5] if len(dbg_streams) > 5 else 0xFFFF
            if sec_stream == 0xFFFF and len(dbg_streams) > 10:
                sec_stream = dbg_streams[10]
            if sec_stream != 0xFFFF and sec_stream < len(msf.stream_sizes):
                sections = _parse_section_headers(msf.read_stream(sec_stream))

        def seg_off_to_va(seg: int, off: int) -> tuple[int, str, bool]:
            if 1 <= seg <= len(sections):
                sc = sections[seg - 1]
                return base_va + sc["vaddr"] + off, sc["name"], sc["is_code"]
            # Fallback when no PE section headers exist in PDB
            return base_va + (seg << 16) + off, f"seg{seg}", (seg == 1)

        # Parse Module Info substream -> .obj compilands + per-module S_GPROC32/S_LPROC32 (exact sizes & units!)
        fn_by_va: dict[int, dict[str, Any]] = {}
        glob_by_va: dict[int, dict[str, Any]] = {}
        units_map: dict[str, dict[str, Any]] = {}

        pos = 64
        mod_end = min(len(dbi), 64 + mod_info_sz)
        while pos + 64 <= mod_end:
            mod_sym_stream = struct.unpack_from("<H", dbi, pos + 34)[0]
            sym_byte_size = struct.unpack_from("<I", dbi, pos + 36)[0]
            mod_name, next_p = _read_cstr(dbi, pos + 64)
            obj_name, next_p = _read_cstr(dbi, next_p)
            pos = _align4(next_p)

            unit_short = _short_unit_name(mod_name) or _short_unit_name(obj_name) or "unknown.obj"
            if unit_short not in units_map:
                units_map[unit_short] = {
                    "unit": unit_short,
                    "module": _short_unit_name(obj_name) or unit_short,
                    "source_file": mod_name if mod_name else "",
                    "function_count": 0,
                }

            if include_module_procs and mod_sym_stream != 0xFFFF and sym_byte_size > 4:
                mraw = msf.read_stream(mod_sym_stream, max_bytes=sym_byte_size)
                if len(mraw) > 4:
                    for rectyp, pay in _iter_cv_records(mraw, start=4, limit=sym_byte_size):
                        if rectyp in _PROC_RECTYPS and len(pay) >= 36:
                            # pParent(4), pEnd(4), pNext(4), len(4), dbgStart(4), dbgEnd(4), type(4), off(4), seg(2), flags(1), name...
                            code_len = struct.unpack_from("<I", pay, 12)[0]
                            off_val, seg_val = struct.unpack_from("<IH", pay, 28)
                            nm, _ = _read_cstr(pay, 35)
                            nm = nm.strip()
                            if not nm or seg_val == 0:
                                continue
                            va, sec_name, _is_code = seg_off_to_va(seg_val, off_val)
                            prev = fn_by_va.get(va)
                            if prev is None or (not prev["size"] and code_len):
                                fn_by_va[va] = {
                                    "va": va,
                                    "size": int(code_len),
                                    "raw_name": nm,
                                    "unit": unit_short,
                                    "section": sec_name,
                                    "is_global": rectyp in (S_GPROC32, S_GPROC32_ID),
                                }
                                if prev is None:
                                    units_map[unit_short]["function_count"] += 1
                        elif rectyp in _DATA_RECTYPS and len(pay) >= 11:
                            off_val, seg_val = struct.unpack_from("<IH", pay, 4)
                            nm, _ = _read_cstr(pay, 10)
                            nm = nm.strip()
                            if nm and seg_val > 0:
                                va, sec_name, is_code = seg_off_to_va(seg_val, off_val)
                                if not is_code and va not in glob_by_va:
                                    glob_by_va[va] = {
                                        "va": va,
                                        "raw_name": nm,
                                        "section": sec_name,
                                        "unit": unit_short,
                                    }

        # Parse Global Symbol Record Stream (S_PUB32 + S_GDATA32/S_LDATA32) to fill any public functions/globals
        if sym_rec_stream != 0xFFFF and sym_rec_stream < len(msf.stream_sizes):
            sraw = msf.read_stream(sym_rec_stream)
            for rectyp, pay in _iter_cv_records(sraw, start=0):
                if rectyp == S_PUB32 and len(pay) >= 11:
                    pub_flags, off_val, seg_val = struct.unpack_from("<IIH", pay, 0)
                    nm, _ = _read_cstr(pay, 10)
                    nm = nm.strip()
                    if not nm or seg_val == 0:
                        continue
                    va, sec_name, is_code = seg_off_to_va(seg_val, off_val)
                    is_fn = bool(pub_flags & 0x00000002) or bool(pub_flags & 0x00000001) or is_code
                    if is_fn:
                        if va not in fn_by_va:
                            fn_by_va[va] = {
                                "va": va,
                                "size": 0,
                                "raw_name": nm,
                                "unit": sec_name or "public",
                                "section": sec_name,
                                "is_global": True,
                            }
                        elif not fn_by_va[va]["raw_name"].startswith("?") and nm.startswith("?"):
                            # Keep decorated name as extra metadata when module proc gave plain name
                            fn_by_va[va]["decorated_hint"] = nm
                    elif va not in glob_by_va:
                        glob_by_va[va] = {
                            "va": va,
                            "raw_name": nm,
                            "section": sec_name,
                            "unit": sec_name or "public",
                        }
                elif rectyp in _DATA_RECTYPS and len(pay) >= 11:
                    off_val, seg_val = struct.unpack_from("<IH", pay, 4)
                    nm, _ = _read_cstr(pay, 10)
                    nm = nm.strip()
                    if nm and seg_val > 0:
                        va, sec_name, is_code = seg_off_to_va(seg_val, off_val)
                        if not is_code and va not in glob_by_va:
                            glob_by_va[va] = {
                                "va": va,
                                "raw_name": nm,
                                "section": sec_name,
                                "unit": sec_name or "data",
                            }

        return {
            "path": str(pdb_path),
            "machine": machine,
            "arch": arch,
            "default_toolchain": def_tc,
            "image_base": base_va,
            "sections": sections,
            "functions": sorted(fn_by_va.values(), key=lambda r: r["va"]),
            "globals": sorted(glob_by_va.values(), key=lambda r: r["va"]),
            "units": [u for u in sorted(units_map.values(), key=lambda x: x["unit"]) if u["function_count"] > 0],
        }
