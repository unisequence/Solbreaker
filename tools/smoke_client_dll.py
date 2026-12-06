"""Smoke check for the Win32 x86 d3d11.dll client proxy and stock_unpatch.bin."""
from __future__ import annotations

import ctypes
from pathlib import Path
import struct
import sys

from solbreaker import client_dll


def _pe_exports(raw: bytes) -> tuple[int, list[str]]:
    if raw[:2] != b'MZ':
        raise ValueError('Missing MZ header')
    pe_off = struct.unpack_from('<I', raw, 0x3C)[0]
    if raw[pe_off:pe_off + 4] != b'PE\0\0':
        raise ValueError('Missing PE signature')
    machine, nsec = struct.unpack_from('<HH', raw, pe_off + 4)
    opt_size = struct.unpack_from('<H', raw, pe_off + 20)[0]
    opt_off = pe_off + 24
    magic = struct.unpack_from('<H', raw, opt_off)[0]
    if magic != 0x10B:
        raise ValueError(f'Expected PE32 optional header (0x10B), got {magic:#x}')
    exp_rva, exp_size = struct.unpack_from('<II', raw, opt_off + 96)
    sec_off = opt_off + opt_size
    sections = []
    for i in range(nsec):
        s = sec_off + i * 40
        vsize, va, rsize, raw_ptr = struct.unpack_from('<IIII', raw, s + 8)
        sections.append((va, max(vsize, rsize), raw_ptr))

    def rva_to_off(rva: int) -> int:
        for va, span, raw_ptr in sections:
            if va <= rva < va + span:
                return raw_ptr + (rva - va)
        raise ValueError(f'Unmapped RVA {rva:#x}')

    if not exp_rva or not exp_size:
        return machine, []
    exp_off = rva_to_off(exp_rva)
    num_names = struct.unpack_from('<I', raw, exp_off + 24)[0]
    names_rva = struct.unpack_from('<I', raw, exp_off + 32)[0]
    names_off = rva_to_off(names_rva)
    exports = []
    for i in range(num_names):
        name_rva = struct.unpack_from('<I', raw, names_off + i * 4)[0]
        start = rva_to_off(name_rva)
        end = raw.index(b'\0', start)
        exports.append(raw[start:end].decode('ascii'))
    return machine, exports


def verify_unpatch_table(path: Path = client_dll.STOCK_UNPATCH_TABLE) -> int:
    table = path.read_bytes()
    if len(table) < 16:
        raise ValueError('stock_unpatch.bin is truncated')
    magic, version, stock_size, chunk_count = struct.unpack_from('<4sIII', table, 0)
    if magic != b'SBUP' or version != 1 or stock_size != 73_841_664:
        raise ValueError(f'Unexpected stock_unpatch.bin header: {magic!r} v{version} size={stock_size}')
    pos = 16
    restored = 0
    for _ in range(chunk_count):
        offset, length = struct.unpack_from('<II', table, pos)
        pos += 8
        if offset + length > stock_size or pos + length > len(table):
            raise ValueError('Out-of-bounds chunk in stock_unpatch.bin')
        pos += length
        restored += length
    if pos != len(table):
        raise ValueError('Trailing bytes in stock_unpatch.bin')
    return restored


def verify_dll(path: Path = client_dll.PREBUILT_DLL) -> None:
    raw = path.read_bytes()
    machine, exports = _pe_exports(raw)
    if machine != 0x14C:
        raise ValueError(f'Expected x86 (0x14C) DLL, got {machine:#x}')
    missing = [name for name in client_dll.EXPECTED_EXPORTS if name not in exports]
    if missing:
        raise ValueError(f'Missing D3D11 exports: {", ".join(missing)}')
    if sys.platform == 'win32':
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        # 64-bit Python cannot load a 32-bit DLL as executable code (error 193),
        # so map it as an image resource/datafile to verify Windows loader parsing.
        LOAD_LIBRARY_AS_IMAGE_RESOURCE = 0x00000020
        LOAD_LIBRARY_AS_DATAFILE = 0x00000002
        handle = kernel32.LoadLibraryExW(
            str(path.resolve()), None, LOAD_LIBRARY_AS_IMAGE_RESOURCE | LOAD_LIBRARY_AS_DATAFILE
        )
        if not handle:
            raise OSError(f'LoadLibraryExW failed with error {ctypes.get_last_error()}')
        kernel32.FreeLibrary(handle)


def main() -> int:
    dll_path = Path(sys.argv[1]) if len(sys.argv) > 1 else client_dll.PREBUILT_DLL
    if not dll_path.is_file():
        client_dll.build_dll(dll_path)
    verify_dll(dll_path)
    restored = verify_unpatch_table()
    print(f'd3d11.dll smoke check OK ({dll_path.stat().st_size} bytes, stock_unpatch={restored} bytes)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
