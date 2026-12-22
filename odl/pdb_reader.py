"""Pure-Python zero-dependency Microsoft PDB (MSF 7.0) symbol & unit reader.

Strictly for **Layer 2 local/private** `facts.sqlite3` generation on the user's own
machine (`odl import-facts --format pdb`). Extracts ONLY clean-room symbol metadata
(function names, addresses, byte sizes, `.obj` translation units, and named globals) —
never binary bytes, disassembly, or source text.

Supports Win32 (`i386`), Win64 (`AMD64`), and Xbox 360 Xenon (`0x01F2` / PowerPC) PDBs
using Python's standard library only (`struct`, `pathlib`).
"""
from __future__ import annotations

import array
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

# CodeView TPI (Stream 2) type leaf constants
LF_MODIFIER = 0x1001
LF_POINTER = 0x1002
LF_PROCEDURE = 0x1008
LF_MFUNCTION = 0x1009
LF_FIELDLIST = 0x1203
LF_BITFIELD = 0x1205
LF_BCLASS = 0x1400
LF_VBCLASS = 0x1401
LF_IVBCLASS = 0x1402
LF_INDEX = 0x1404
LF_VFUNCTAB = 0x1409
LF_VFUNCOFF = 0x140C
LF_ENUMERATE = 0x1502
LF_ARRAY = 0x1503
LF_CLASS = 0x1504
LF_STRUCTURE = 0x1505
LF_UNION = 0x1506
LF_ENUM = 0x1507
LF_MEMBER = 0x150D
LF_STMEMBER = 0x150E
LF_METHOD = 0x150F
LF_NESTTYPE = 0x1510
LF_ONEMETHOD = 0x1511
LF_NESTTYPEEX = 0x1512
LF_INTERFACE = 0x1519
LF_CLASS2 = 0x1608
LF_STRUCTURE2 = 0x1609
LF_UNION2 = 0x160A
LF_INTERFACE2 = 0x160B

_CV_SIMPLE_BASE: dict[int, str] = {
    0x00: "",
    0x03: "void",
    0x08: "HRESULT",
    0x10: "signed char",
    0x11: "short",
    0x12: "long",
    0x13: "__int64",
    0x20: "unsigned char",
    0x21: "unsigned short",
    0x22: "unsigned long",
    0x23: "unsigned __int64",
    0x30: "bool",
    0x31: "bool16",
    0x32: "bool32",
    0x33: "bool64",
    0x40: "float",
    0x41: "double",
    0x42: "long double",
    0x70: "char",
    0x71: "wchar_t",
    0x72: "short",
    0x73: "unsigned short",
    0x74: "int",
    0x75: "unsigned int",
    0x76: "__int64",
    0x77: "unsigned __int64",
    0x7A: "char16_t",
    0x7B: "char32_t",
}

_AGGREGATE_LEAVES = frozenset({
    LF_CLASS, LF_STRUCTURE, LF_UNION, LF_INTERFACE,
    LF_CLASS2, LF_STRUCTURE2, LF_UNION2, LF_INTERFACE2,
})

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


_SIMPLE_SIZES: dict[int, int] = {
    0x10: 1, 0x20: 1, 0x30: 1, 0x70: 1,
    0x11: 2, 0x21: 2, 0x31: 2, 0x71: 2, 0x72: 2, 0x73: 2, 0x7A: 2,
    0x08: 4, 0x12: 4, 0x22: 4, 0x32: 4, 0x40: 4, 0x74: 4, 0x75: 4, 0x7B: 4,
    0x13: 8, 0x23: 8, 0x33: 8, 0x41: 8, 0x76: 8, 0x77: 8,
}


def _read_cv_num(buf: bytes, pos: int, end: int) -> tuple[int, int]:
    """Decode a CodeView numeric leaf at `buf[pos:end]`, returning `(value, next_pos)`."""
    if pos + 2 > end:
        return 0, end
    val = struct.unpack_from("<H", buf, pos)[0]
    pos += 2
    if val < 0x8000:
        return val, pos
    if val == 0x8000 and pos + 1 <= end:      # LF_CHAR
        return struct.unpack_from("<b", buf, pos)[0], pos + 1
    if val == 0x8001 and pos + 2 <= end:      # LF_SHORT
        return struct.unpack_from("<h", buf, pos)[0], pos + 2
    if val == 0x8002 and pos + 2 <= end:      # LF_USHORT
        return struct.unpack_from("<H", buf, pos)[0], pos + 2
    if val == 0x8003 and pos + 4 <= end:      # LF_LONG
        return struct.unpack_from("<i", buf, pos)[0], pos + 4
    if val == 0x8004 and pos + 4 <= end:      # LF_ULONG
        return struct.unpack_from("<I", buf, pos)[0], pos + 4
    if val == 0x8009 and pos + 8 <= end:      # LF_QUADWORD
        return struct.unpack_from("<q", buf, pos)[0], pos + 8
    if val == 0x800A and pos + 8 <= end:      # LF_UQUADWORD
        return struct.unpack_from("<Q", buf, pos)[0], pos + 8
    # Float/other numeric leaves (skip known widths safely)
    skip = {0x8005: 4, 0x8006: 8, 0x8007: 10, 0x8008: 16, 0x800B: 6, 0x800C: 8, 0x800D: 16}.get(val, 0)
    return 0, min(end, pos + skip)


def _read_cstr_bounded(buf: bytes, pos: int, end: int) -> tuple[str, int]:
    if pos >= end:
        return "", end
    nul = buf.find(b"\x00", pos, end)
    if nul < 0:
        return buf[pos:end].decode("utf-8", errors="replace"), end
    return buf[pos:nul].decode("utf-8", errors="replace"), nul + 1


def _parse_aggregate_header(
    buf: bytes, leaf: int, p: int, end: int
) -> tuple[int, int, int, str] | None:
    """Parse an LF_CLASS/STRUCTURE/UNION/INTERFACE (v1 or v2) header -> `(props, field_ti, size, name)`."""
    if leaf in (LF_CLASS, LF_STRUCTURE, LF_INTERFACE):
        if p + 16 > end:
            return None
        _cnt, props, field_ti, _drv, _vsh = struct.unpack_from("<HHIII", buf, p)
        sz, np = _read_cv_num(buf, p + 16, end)
        name, _ = _read_cstr_bounded(buf, np, end)
        return props, field_ti, int(sz), name.strip()
    if leaf == LF_UNION:
        if p + 8 > end:
            return None
        _cnt, props, field_ti = struct.unpack_from("<HHI", buf, p)
        sz, np = _read_cv_num(buf, p + 8, end)
        name, _ = _read_cstr_bounded(buf, np, end)
        return props, field_ti, int(sz), name.strip()
    if leaf in (LF_CLASS2, LF_STRUCTURE2, LF_INTERFACE2):
        if p + 16 > end:
            return None
        props, field_ti, _drv, _vsh = struct.unpack_from("<IIII", buf, p)
        _cnt, np = _read_cv_num(buf, p + 16, end)
        sz, np2 = _read_cv_num(buf, np, end)
        name, _ = _read_cstr_bounded(buf, np2, end)
        return props, field_ti, int(sz), name.strip()
    if leaf == LF_UNION2:
        if p + 8 > end:
            return None
        props, field_ti = struct.unpack_from("<II", buf, p)
        _cnt, np = _read_cv_num(buf, p + 8, end)
        sz, np2 = _read_cv_num(buf, np, end)
        name, _ = _read_cstr_bounded(buf, np2, end)
        return props, field_ti, int(sz), name.strip()
    return None


def _is_useful_type_name(name: str) -> bool:
    if not name or len(name) < 2:
        return False
    if name[0] in ("<", "`", "$", "?"):
        return False
    if "<unnamed" in name or "<lambda" in name or "anonymous-namespace" in name or "`anonymous" in name:
        return False
    # Skip deeply nested STL/template boilerplate to keep large UE5/C++20 PDB indexes compact and crisp
    if "<" in name and len(name) > 120:
        return False
    if name.startswith(("std::_", "__std_", "_Detail::", "boost::detail::")):
        return False
    return True


def read_pdb_types(msf: MsfFile, *, ptr_size: int = 4) -> list[dict[str, Any]]:
    """Extract clean-room C++ class/struct/union layouts (sizes, bases, member offsets & types) from TPI Stream 2."""
    tpi = msf.read_stream(2)
    if len(tpi) < 56:
        return []
    _ver, hdr_sz, ti_begin, _ti_end, rec_bytes = struct.unpack_from("<IIIII", tpi, 0)
    if hdr_sz < 56 or hdr_sz >= len(tpi) or rec_bytes <= 0:
        return []
    rec_limit = min(len(tpi), hdr_sz + rec_bytes)

    # Pass 1: compact offset/length/leaf table for all TPI records (low RAM even on 1.8 GB PDBs)
    rec_starts = array.array("I")
    rec_ends = array.array("I")
    rec_leaves = array.array("H")

    # Best complete definition per case-insensitive type name: name_low -> (ti, kind, size, field_ti, name)
    defs: dict[str, tuple[int, str, int, int, str]] = {}
    # Best complete enum definition: name_low -> (ti, utype_ti, field_ti, name)
    enum_defs: dict[str, tuple[int, int, int, str]] = {}

    pos = hdr_sz
    ti_cur = ti_begin
    while pos + 4 <= rec_limit:
        reclen, leaf = struct.unpack_from("<HH", tpi, pos)
        if reclen < 2:
            break
        rec_end = pos + 2 + reclen
        if rec_end > rec_limit:
            break
        pay_start = pos + 4
        rec_starts.append(pay_start)
        rec_ends.append(rec_end)
        rec_leaves.append(leaf)

        if leaf in _AGGREGATE_LEAVES:
            parsed = _parse_aggregate_header(tpi, leaf, pay_start, rec_end)
            if parsed is not None:
                props, field_ti, sz, name = parsed
                is_fwd = bool(props & 0x0080)
                if not is_fwd and _is_useful_type_name(name):
                    kind = (
                        "union" if leaf in (LF_UNION, LF_UNION2)
                        else ("class" if leaf in (LF_CLASS, LF_CLASS2, LF_INTERFACE, LF_INTERFACE2) else "struct")
                    )
                    key = name.lower()
                    prev = defs.get(key)
                    if prev is None or (prev[3] == 0 and field_ti != 0) or (field_ti != 0 and sz > prev[2]):
                        defs[key] = (ti_cur, kind, sz, field_ti, name)
        elif leaf == LF_ENUM and pay_start + 12 <= rec_end:
            _ecnt, eprops, utype_ti, efield_ti = struct.unpack_from("<HHII", tpi, pay_start)
            if not (eprops & 0x0080) and efield_ti:
                ename, _ = _read_cstr_bounded(tpi, pay_start + 12, rec_end)
                ename = ename.strip()
                if _is_useful_type_name(ename):
                    ekey = ename.lower()
                    if ekey not in enum_defs:
                        enum_defs[ekey] = (ti_cur, utype_ti, efield_ti, ename)

        pos = rec_end
        ti_cur += 1

    if not defs and not enum_defs:
        return []

    n_recs = len(rec_starts)
    name_cache: dict[int, str] = {}
    size_cache: dict[int, int] = {}

    def _simple_type_info(ti: int) -> tuple[str, int]:
        base = _CV_SIMPLE_BASE.get(ti & 0xFF, f"type_0x{ti & 0xFF:x}")
        pmode = (ti >> 8) & 0xF
        if pmode:
            ps = 8 if pmode == 6 else (4 if pmode == 4 else ptr_size)
            return (f"{base}*" if base else "void*"), ps
        return (base or "void"), _SIMPLE_SIZES.get(ti & 0xFF, 0)

    def resolve_type(ti: int, depth: int = 0) -> str:
        if ti < ti_begin:
            nm, sz = _simple_type_info(ti)
            size_cache.setdefault(ti, sz)
            return nm
        cached = name_cache.get(ti)
        if cached is not None:
            return cached
        if depth > 7:
            return f"type_0x{ti:x}"
        idx = ti - ti_begin
        if idx < 0 or idx >= n_recs:
            return f"type_0x{ti:x}"
        p = rec_starts[idx]
        end = rec_ends[idx]
        leaf = rec_leaves[idx]

        res = f"type_0x{ti:x}"
        if leaf == LF_MODIFIER and p + 6 <= end:
            mod_ti, attr = struct.unpack_from("<IH", tpi, p)
            inner = resolve_type(mod_ti, depth + 1)
            pfx = ("const " if attr & 1 else "") + ("volatile " if attr & 2 else "")
            res = pfx + inner
            if mod_ti in size_cache:
                size_cache[ti] = size_cache[mod_ti]
        elif leaf == LF_POINTER and p + 8 <= end:
            ref_ti, attrs = struct.unpack_from("<II", tpi, p)
            inner = resolve_type(ref_ti, depth + 1)
            pmode = (attrs >> 5) & 0x7
            sym = "&" if pmode == 1 else ("&&" if pmode == 4 else "*")
            qual = " const" if (attrs & 0x400) else ""
            res = f"{inner}{sym}{qual}"
            size_cache[ti] = ptr_size
        elif leaf == LF_ARRAY and p + 8 <= end:
            elem_ti, _idx_ti = struct.unpack_from("<II", tpi, p)
            byte_sz, _ = _read_cv_num(tpi, p + 8, end)
            elem_nm = resolve_type(elem_ti, depth + 1)
            esz = size_cache.get(elem_ti, 0)
            if esz > 0 and byte_sz > 0 and byte_sz % esz == 0:
                res = f"{elem_nm}[{byte_sz // esz}]"
            elif byte_sz > 0:
                res = f"{elem_nm}[{byte_sz}B]"
            else:
                res = f"{elem_nm}[]"
            size_cache[ti] = int(byte_sz)
        elif leaf == LF_BITFIELD and p + 6 <= end:
            base_ti, blen, bpos = struct.unpack_from("<IBB", tpi, p)
            res = f"{resolve_type(base_ti, depth + 1)}:{blen} @{bpos}"
        elif leaf in (LF_PROCEDURE, LF_MFUNCTION) and p + 4 <= end:
            rv_ti = struct.unpack_from("<I", tpi, p)[0]
            res = f"{resolve_type(rv_ti, depth + 1)}(*)"
        elif leaf == LF_ENUM and p + 12 <= end:
            _cnt, _props, utype, _fl = struct.unpack_from("<HHII", tpi, p)
            ename, _ = _read_cstr_bounded(tpi, p + 12, end)
            res = ename.strip() or f"enum_0x{ti:x}"
            resolve_type(utype, depth + 1)
            if utype in size_cache:
                size_cache[ti] = size_cache[utype]
        elif leaf in _AGGREGATE_LEAVES:
            parsed = _parse_aggregate_header(tpi, leaf, p, end)
            if parsed is not None:
                _props, _fl, sz, nm = parsed
                res = nm or f"struct_0x{ti:x}"
                if sz > 0:
                    size_cache[ti] = sz
        name_cache[ti] = res
        return res

    def parse_fieldlist(root_ti: int) -> tuple[list[str], list[dict[str, Any]], int]:
        bases: list[str] = []
        fields: list[tuple[int, int, dict[str, Any]]] = []
        method_count = 0
        visited: set[int] = set()
        order = 0

        def walk(fl_ti: int) -> None:
            nonlocal method_count, order
            if not fl_ti or fl_ti < ti_begin or fl_ti in visited:
                return
            visited.add(fl_ti)
            idx = fl_ti - ti_begin
            if idx < 0 or idx >= n_recs or rec_leaves[idx] != LF_FIELDLIST:
                return
            p = rec_starts[idx]
            end = rec_ends[idx]
            while p + 2 <= end:
                b = tpi[p]
                if b >= 0xF0:
                    pad = b & 0x0F
                    p += pad if pad > 0 else 1
                    continue
                sub = struct.unpack_from("<H", tpi, p)[0]
                p += 2
                if sub == LF_INDEX and p + 6 <= end:
                    _pad, cont_ti = struct.unpack_from("<HI", tpi, p)
                    p += 6
                    walk(cont_ti)
                elif sub == LF_BCLASS and p + 6 <= end:
                    _attr, base_ti = struct.unpack_from("<HI", tpi, p)
                    off, p = _read_cv_num(tpi, p + 6, end)
                    bnm = resolve_type(base_ti)
                    bases.append(f"{bnm} (+0x{off:x})" if off else bnm)
                elif sub in (LF_VBCLASS, LF_IVBCLASS) and p + 10 <= end:
                    _attr, base_ti, _vbptr = struct.unpack_from("<HII", tpi, p)
                    _vbp, p = _read_cv_num(tpi, p + 10, end)
                    _vbi, p = _read_cv_num(tpi, p, end)
                    bases.append(f"virtual {resolve_type(base_ti)}")
                elif sub == LF_VFUNCTAB and p + 6 <= end:
                    p += 6
                elif sub == LF_VFUNCOFF and p + 10 <= end:
                    p += 10
                elif sub == LF_MEMBER and p + 6 <= end:
                    _attr, mem_ti = struct.unpack_from("<HI", tpi, p)
                    off, p = _read_cv_num(tpi, p + 6, end)
                    mname, p = _read_cstr_bounded(tpi, p, end)
                    mname = mname.strip()
                    if mname:
                        mtype = resolve_type(mem_ti)
                        fields.append((int(off), order, {"offset": f"0x{int(off):x}", "type": mtype, "name": mname}))
                        order += 1
                elif sub == LF_STMEMBER and p + 6 <= end:
                    _, p = _read_cstr_bounded(tpi, p + 6, end)
                elif sub == LF_METHOD and p + 6 <= end:
                    cnt, _mlist = struct.unpack_from("<HI", tpi, p)
                    method_count += int(cnt)
                    _, p = _read_cstr_bounded(tpi, p + 6, end)
                elif sub == LF_ONEMETHOD and p + 6 <= end:
                    attr, _mti = struct.unpack_from("<HI", tpi, p)
                    p += 6
                    if ((attr >> 2) & 0x7) in (4, 6):
                        p += 4  # introducing virtual vbaseoff
                    method_count += 1
                    _, p = _read_cstr_bounded(tpi, p, end)
                elif sub in (LF_NESTTYPE, LF_NESTTYPEEX) and p + 6 <= end:
                    _, p = _read_cstr_bounded(tpi, p + 6, end)
                elif sub == LF_ENUMERATE and p + 2 <= end:
                    _val, p = _read_cv_num(tpi, p + 2, end)
                    _, p = _read_cstr_bounded(tpi, p, end)
                else:
                    # Unknown sub-record: stop safely for this fieldlist chunk
                    break

        walk(root_ti)
        fields.sort(key=lambda item: (item[0], item[1]))
        return bases, [f[2] for f in fields], method_count

    def parse_enum_fieldlist(root_ti: int, *, max_items: int = 512) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        visited: set[int] = set()

        def walk_enum(fl_ti: int) -> None:
            if not fl_ti or fl_ti < ti_begin or fl_ti in visited or len(items) >= max_items:
                return
            visited.add(fl_ti)
            idx = fl_ti - ti_begin
            if idx < 0 or idx >= n_recs or rec_leaves[idx] != LF_FIELDLIST:
                return
            p = rec_starts[idx]
            end = rec_ends[idx]
            while p + 2 <= end and len(items) < max_items:
                b = tpi[p]
                if b >= 0xF0:
                    pad = b & 0x0F
                    p += pad if pad > 0 else 1
                    continue
                sub = struct.unpack_from("<H", tpi, p)[0]
                p += 2
                if sub == LF_INDEX and p + 6 <= end:
                    _pad, cont_ti = struct.unpack_from("<HI", tpi, p)
                    p += 6
                    walk_enum(cont_ti)
                elif sub == LF_ENUMERATE and p + 2 <= end:
                    val, p = _read_cv_num(tpi, p + 2, end)
                    ename, p = _read_cstr_bounded(tpi, p, end)
                    ename = ename.strip()
                    if ename:
                        items.append({"offset": str(int(val)), "type": "enumerator", "name": ename})
                else:
                    break

        walk_enum(root_ti)
        return items

    out: list[dict[str, Any]] = []
    for _ti, kind, sz, field_ti, name in sorted(defs.values(), key=lambda x: x[4].lower()):
        bases, fields, mcnt = parse_fieldlist(field_ti) if field_ti else ([], [], 0)
        # Keep structs/classes that carry real layout info (fields, bases, or non-zero size)
        if not fields and not bases and sz <= 0:
            continue
        out.append({
            "name": name,
            "kind": kind,
            "size": sz,
            "bases": bases,
            "fields": fields,
            "method_count": mcnt or None,
        })
    for _ti, utype_ti, efield_ti, ename in sorted(enum_defs.values(), key=lambda x: x[3].lower()):
        if ename.lower() in defs:
            continue
        enumerators = parse_enum_fieldlist(efield_ti)
        if not enumerators:
            continue
        uname = resolve_type(utype_ti)
        usz = size_cache.get(utype_ti, 4) or 4
        out.append({
            "name": ename,
            "kind": "enum",
            "size": usz,
            "bases": [uname],
            "fields": enumerators,
            "method_count": None,
        })
    return out


def read_pdb_symbols(
    pdb_path: str | pathlib.Path,
    *,
    image_base: int | None = None,
    include_module_procs: bool = True,
    include_types: bool = True,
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

        types_list: list[dict[str, Any]] = []
        if include_types:
            ptr_sz = 8 if arch in ("x64", "arm64") else 4
            types_list = read_pdb_types(msf, ptr_size=ptr_sz)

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
            "types": types_list,
        }
