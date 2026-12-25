"""Build and install the freestanding Win32 x86 d3d11.dll proxy and HLSL shader pack.

Stage 1 of the client DLL architecture:
- Replaces PE section hacks with a standard 32-bit Win32 DLL loaded via d3d11.dll
  proxy (zero on-disk modification of wotblitz.exe).
- Provides a reusable in-memory patcher engine (patcher.c) ready to absorb
  sandbox_client.c and legacy byte patches in stages 2-3.
- Ships a live-reloadable DX11 shader pack (ACES Filmic, Dual-Kawase Bloom,
  Depth SSAO, Night Cyber preset, and DXBC pixel shader hash overrides).
"""
from __future__ import annotations

import argparse
from functools import lru_cache
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile


def _atomic_write(path: Path, data: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.tmp-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise

NATIVE_DIR = Path(__file__).resolve().parent / 'native' / 'client_dll'
SHADERS_DIR = NATIVE_DIR / 'shaders'
PREBUILT_DLL = NATIVE_DIR / 'd3d11.dll'
STOCK_UNPATCH_TABLE = NATIVE_DIR / 'stock_unpatch.bin'

C_SOURCES = (
    'dllmain.c',
    'log.c',
    'patcher.c',
    'dx11_hook.c',
    'shader_pack.c',
    'sandbox_bridge.c',
    'core_patches.c',
    'recon_bridge.c',
    'battle_settings_bridge.c',
    'wheel_steer.c',
    'double_recoil.c',
    'flight_hud.c',
    'fps_unlock.c',
)
C_HEADERS = (
    'win32_min.h',
    'log.h',
    'patcher.h',
    'dx11_hook.h',
    'shader_pack.h',
    'sandbox_bridge.h',
    'core_patches.h',
    'recon_bridge.h',
    'battle_settings_bridge.h',
    'wheel_steer.h',
    'double_recoil.h',
    'flight_hud.h',
    'fps_unlock.h',
    'symbols.h',
)
SANDBOX_SOURCE = NATIVE_DIR.parent / 'sandbox_client.c'
RECON_SOURCES = (
    NATIVE_DIR.parent / 'recon_client.c',
    NATIVE_DIR.parent / 'recon_wire.c',
)
RECON_HEADERS = (
    'recon_client.h',
    'recon_wire.h',
)
SANDBOX_INCLUDES = (
    'sense_attachment.inc',
    'sense_audio.inc',
    'sense_item_input.inc',
    'sense_vfx.inc',
)
IMPORT_DEFS = (
    ('kernel32', 'imports_kernel32.def'),
    ('user32', 'imports_user32.def'),
)
EXPORT_DEF = 'd3d11.def'
SHADER_FILES = (
    'post_vs.hlsl',
    'ssao.hlsl',
    'bloom_extract.hlsl',
    'bloom_blur.hlsl',
    'composite.hlsl',
)

EXPECTED_EXPORTS = (
    'D3D11CreateDevice',
    'D3D11CreateDeviceAndSwapChain',
    'D3D11CoreCreateDevice',
    'D3D11CoreCreateLayeredDevice',
    'D3D11CoreGetLayeredDeviceSize',
    'D3D11CoreRegisterLayers',
    'CreateDirect3D11DeviceFromDXGIDevice',
    'CreateDirect3D11SurfaceFromDXGISurface',
)


class _ToolUnavailable(RuntimeError):
    pass


def _find_tool(*candidates: str) -> str:
    for name in candidates:
        found = shutil.which(name)
        if found:
            return found
    raise _ToolUnavailable(f'Required LLVM/Win32 cross-build tool not found (tried {", ".join(candidates)})')


def _source_paths():
    for name in (*C_SOURCES, *C_HEADERS, EXPORT_DEF, *(d for _, d in IMPORT_DEFS)):
        yield NATIVE_DIR / name
    yield from (
        SANDBOX_SOURCE,
        *RECON_SOURCES,
        *(NATIVE_DIR.parent / hdr for hdr in RECON_HEADERS),
        *(NATIVE_DIR.parent / inc for inc in SANDBOX_INCLUDES),
    )


def source_digest() -> str:
    h = hashlib.sha256()
    for path in _source_paths():
        h.update(path.name.encode('ascii') + b'\0')
        h.update(path.read_bytes())
    return h.hexdigest()


def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or '').strip()
        raise RuntimeError(f'Command failed ({proc.returncode}): {cmd[0]}\n{detail}')


@lru_cache(maxsize=2)
def _build_cached(_digest: str) -> tuple[bytes, str]:
    clang = _find_tool('clang-19', 'clang-18', 'clang-17', 'clang')
    lld_link = _find_tool('lld-link-19', 'lld-link-18', 'lld-link-17', 'lld-link')
    dlltool = _find_tool('llvm-dlltool-19', 'llvm-dlltool-18', 'llvm-dlltool-17', 'llvm-dlltool')

    with tempfile.TemporaryDirectory(prefix='solbreaker-d3d11-') as tmp:
        work = Path(tmp)
        libs = []
        for lib_name, def_file in IMPORT_DEFS:
            lib_path = work / f'{lib_name}.lib'
            _run([dlltool, '-k', '-m', 'i386', '-d', str(NATIVE_DIR / def_file), '-l', str(lib_path)])
            libs.append(str(lib_path))

        objs = []
        for src in C_SOURCES:
            obj = work / f'{Path(src).stem}.obj'
            _run([
                clang,
                '--target=i686-pc-windows-msvc',
                '-O2',
                '-Wall',
                '-Wextra',
                '-Werror',
                '-ffreestanding',
                '-fno-stack-protector',
                '-mno-stack-arg-probe',
                '-fno-builtin',
                '-c',
                str(NATIVE_DIR / src),
                '-o',
                str(obj),
            ])
            objs.append(str(obj))

        for native_src in (SANDBOX_SOURCE, *RECON_SOURCES):
            obj = work / f'{native_src.stem}.obj'
            _run([
                clang,
                '--target=i686-pc-windows-msvc',
                '-O2',
                '-std=c11',
                '-Wall',
                '-Wextra',
                '-Werror',
                '-ffreestanding',
                '-fno-stack-protector',
                '-mno-stack-arg-probe',
                '-fno-builtin',
                '-msse2',
                '-mfpmath=sse',
                '-DSOLBREAKER_DLL',
                f'-I{NATIVE_DIR.parent}',
                '-c',
                str(native_src),
                '-o',
                str(obj),
            ])
            objs.append(str(obj))

        out_dll = work / 'd3d11.dll'
        _run([
            lld_link,
            '/DLL',
            '/MACHINE:X86',
            '/NODEFAULTLIB',
            '/ENTRY:DllMain',
            '/Brepro',
            f'/DEF:{NATIVE_DIR / EXPORT_DEF}',
            f'/OUT:{out_dll}',
            *objs,
            *libs,
        ])
        raw = out_dll.read_bytes()
    return raw, hashlib.sha256(raw).hexdigest()


def build_dll(output: Path | None = None) -> tuple[bytes, str]:
    """Compile the Win32 x86 d3d11.dll proxy, or use a bundled prebuilt DLL."""
    try:
        raw, digest = _build_cached(source_digest())
    except _ToolUnavailable:
        if not PREBUILT_DLL.is_file():
            raise
        raw = PREBUILT_DLL.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
    if output is not None:
        _atomic_write(Path(output), raw)
    return raw, digest


def install(lab: Path, *, overwrite_shaders: bool = False) -> dict:
    """Install d3d11.dll and default HLSL shader pack into a client lab."""
    client = Path(lab) / 'client'
    if not client.is_dir():
        raise FileNotFoundError(f'Client directory not found: {client}')
    raw, digest = build_dll()
    dll_path = client / 'd3d11.dll'
    _atomic_write(dll_path, raw)

    shaders_dst = client / 'shaders'
    shaders_dst.mkdir(parents=True, exist_ok=True)
    (shaders_dst / 'overrides').mkdir(exist_ok=True)
    installed_shaders = []
    for name in SHADER_FILES:
        dst = shaders_dst / name
        if overwrite_shaders or not dst.exists():
            _atomic_write(dst, (SHADERS_DIR / name).read_bytes())
        installed_shaders.append(name)
    return dict(dll=str(dll_path), sha256=digest, size=len(raw), shaders=tuple(installed_shaders))


def uninstall(lab: Path) -> bool:
    """Remove d3d11.dll proxy from a client lab (keeps user-edited shaders/)."""
    dll_path = Path(lab) / 'client' / 'd3d11.dll'
    if dll_path.exists():
        dll_path.unlink()
        return True
    return False


def has_dll(lab: Path) -> bool:
    """Return True if the lab has a local d3d11.dll proxy installed."""
    return (Path(lab) / 'client' / 'd3d11.dll').is_file()


def ensure_installed(lab: Path) -> bool:
    """Install or refresh d3d11.dll in a client lab."""
    lab = Path(lab)
    installed = lab / 'client' / 'd3d11.dll'
    if (NATIVE_DIR.parents[2] / '.git').exists() or not PREBUILT_DLL.is_file():
        # A checkout can include yesterday's prebuilt DLL. Copied trees can
        # also preserve old mtimes. Match both source and installed bytes
        # across launcher processes, without recompiling on every launch.
        source = source_digest()
        stamp = lab / 'runtime' / 'client-dll.sha256'
        current = hashlib.sha256(installed.read_bytes()).hexdigest() if installed.is_file() else None
        if current and stamp.is_file() and stamp.read_bytes() == f'{source} {current}\n'.encode():
            return True
        try:
            _, expected = _build_cached(source)
        except _ToolUnavailable:
            if not PREBUILT_DLL.is_file():
                raise
            # Never stamp a fallback as built from the current sources.
        else:
            if current != expected:
                install(lab)
            _atomic_write(stamp, f'{source} {expected}\n'.encode())
            return True
    if not installed.is_file() or installed.read_bytes() != PREBUILT_DLL.read_bytes():
        install(lab)
    return True


def unpatch_to_stock(data: bytes, *, table_path: Path | None = None) -> bytes | None:
    """Try the legacy reverse-diff table and accept only the pinned executable.

    Uses the compact reverse-diff table (stock_unpatch.bin) and verifies the
    resulting SHA-256 against BUILD_SHA256. Returns None if the input cannot be
    reverted cleanly.
    """
    from . import client_patch

    table = (table_path or STOCK_UNPATCH_TABLE).read_bytes()
    if len(table) < 16:
        return None
    magic, version, stock_size, chunk_count = struct.unpack_from('<4sIII', table, 0)
    if magic != b'SBUP' or version != 1 or len(data) < stock_size:
        return None
    buf = bytearray(data[:stock_size])
    pos = 16
    for _ in range(chunk_count):
        if pos + 8 > len(table):
            return None
        offset, length = struct.unpack_from('<II', table, pos)
        pos += 8
        if pos + length > len(table) or offset + length > stock_size:
            return None
        buf[offset:offset + length] = table[pos:pos + length]
        pos += length
    if hashlib.sha256(buf).hexdigest() != client_patch.BUILD_SHA256:
        return None
    return bytes(buf)


class StockExecutableRestoreError(ValueError):
    """Raised when wotblitz.exe cannot be restored to stock 11.22 locally."""


def restore_stock_executable(lab: Path, manifest: dict) -> dict:
    """Restore unmodified stock wotblitz.exe in a client lab.

    Tries, in order:
    1. Already stock (SHA-256 matches BUILD_SHA256) -> sync manifest if needed.
    2. Copy stock wotblitz.exe from manifest['game'] if it is still 11.22.
    3. Revert a legacy 0.1-0.4.x patched wotblitz.exe in-place via stock_unpatch.bin
       and verify the resulting SHA-256 against BUILD_SHA256.
    Raises ValueError if the executable cannot be restored to stock 11.22.
    """
    from . import client_patch

    lab = Path(lab)
    target = lab / 'client' / 'wotblitz.exe'
    if not target.is_file() or target.is_symlink():
        return manifest
    with target.open('rb') as handle:
        current = hashlib.file_digest(handle, 'sha256').hexdigest()
    if current == client_patch.BUILD_SHA256:
        if manifest.get('client_exe_sha256') != client_patch.BUILD_SHA256:
            updated = dict(manifest, client_exe_sha256=client_patch.BUILD_SHA256)
            client_patch._write_manifest(lab / 'manifest.json', updated)
            return updated
        return manifest

    game = manifest.get('game')
    if game:
        stock = Path(game) / 'wotblitz.exe'
        if stock.is_file():
            with stock.open('rb') as handle:
                stock_digest = hashlib.file_digest(handle, 'sha256').hexdigest()
            if stock_digest == client_patch.BUILD_SHA256:
                client_patch._write_client(target, stock.read_bytes())
                updated = dict(manifest, client_exe_sha256=client_patch.BUILD_SHA256)
                client_patch._write_manifest(lab / 'manifest.json', updated)
                return updated

    restored = unpatch_to_stock(target.read_bytes())
    if restored is not None:
        client_patch._write_client(target, restored)
        updated = dict(manifest, client_exe_sha256=client_patch.BUILD_SHA256)
        client_patch._write_manifest(lab / 'manifest.json', updated)
        return updated

    raise StockExecutableRestoreError(
        'wotblitz.exe не совпадает со стоковой сборкой 11.22 и не откатывается локально. '
        'Можно докачать один wotblitz.exe (~74 МБ) через DepotDownloader '
        '(команда restore-stock-exe, вход по QR в приложении Steam) '
        'или пересоздать клиент полностью из депо 11.22.0.1379_7407169.'
    )


def configure_wine_environment(environment: dict, lab: Path) -> dict:
    """Ensure Wine/Proton loads the local d3d11.dll proxy before System32/DXVK."""
    if not (Path(lab) / 'client' / 'd3d11.dll').is_file():
        return environment
    existing = environment.get('WINEDLLOVERRIDES', '')
    parts = [p.strip() for p in existing.split(';') if p.strip()]
    if not any(p.lower().startswith('d3d11=') for p in parts):
        parts.append('d3d11=n,b')
        environment['WINEDLLOVERRIDES'] = ';'.join(parts)
    return environment


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Build/install Solbreaker Win32 d3d11.dll shader pack')
    parser.add_argument('--lab', type=Path, help='Target lab directory containing client/')
    parser.add_argument('--out', type=Path, help='Write compiled d3d11.dll to this path')
    parser.add_argument('--overwrite-shaders', action='store_true', help='Overwrite existing shaders/*.hlsl in lab')
    parser.add_argument('--restore-stock', action='store_true', help='Restore unmodified stock wotblitz.exe in --lab')
    parser.add_argument('--remove', action='store_true', help='Remove d3d11.dll proxy from --lab')
    args = parser.parse_args(argv)
    if args.remove:
        if not args.lab:
            parser.error('--remove requires --lab')
        removed = uninstall(args.lab)
        print('Removed d3d11.dll' if removed else 'd3d11.dll was not installed')
        return 0
    if args.lab:
        info = install(args.lab, overwrite_shaders=args.overwrite_shaders)
        print(f"Installed {info['dll']} ({info['size']} bytes, sha256={info['sha256'][:16]}...)")
        if args.restore_stock:
            from .connection import ensure_lab
            lab_path, manifest = ensure_lab(args.lab)
            updated = restore_stock_executable(lab_path, manifest)
            print(f"Executable sha256={updated.get('client_exe_sha256', 'unknown')[:16]}...")
        return 0
    raw, digest = build_dll(args.out)
    print(f'Built d3d11.dll ({len(raw)} bytes, sha256={digest})')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
