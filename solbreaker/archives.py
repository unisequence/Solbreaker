"""Portable ZIP input validation for downloaded updates and local content packs."""
from contextlib import contextmanager
from pathlib import PurePosixPath
import re
import stat
import struct
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

_RESERVED = re.compile(r'(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])', re.I)
_END = struct.Struct('<4s4H2LH')
_MAX_DIRECTORY = 32 << 20


def _check_directory(stream, max_entries):
    """Bound ZIP metadata before ZipFile eagerly allocates a ZipInfo per entry.

    Packs and releases are single-volume archives. The count in the end
    record is only a hint to zipfile, so also count the actual headers.
    """
    length = stream.seek(0, 2)
    tail_size = 65535 + _END.size + 76
    stream.seek(max(0, length - tail_size))
    tail = stream.read(tail_size)
    at = tail.rfind(b'PK\x05\x06')
    if at < 0 or len(tail) - at < _END.size:
        raise ValueError('Missing ZIP directory')
    _, disk, start, here, count, size, offset, comment = _END.unpack_from(tail, at)
    if at + _END.size + comment != len(tail):
        raise ValueError('Incomplete ZIP directory')
    if at >= 20 and tail[at-20:at-16] == b'PK\x06\x07':
        # Single-volume ZIP64 footer and locator (APPNOTE 4.3.14–15).
        at -= 76
        if at < 0 or tail[at:at+4] != b'PK\x06\x06':
            raise ValueError('Unsupported ZIP64 directory')
        disk, start, here, count, size, offset = struct.unpack_from('<2L4Q', tail, at+16)
    if (disk or start or here != count or not 0 < count <= max_entries
            or size > _MAX_DIRECTORY or offset + size != length - len(tail) + at):
        raise ValueError('Invalid ZIP entry count or directory size')
    stream.seek(offset)
    end = offset + size
    for _ in range(count):
        header = stream.read(46)
        if len(header) != 46 or header[:4] != b'PK\x01\x02':
            raise ValueError('Invalid ZIP directory entry')
        name, extra, comment = struct.unpack_from('<3H', header, 28)
        if not 0 < name <= 4096 or stream.seek(name + extra + comment, 1) > end:
            raise ValueError('Invalid ZIP directory entry size')
    if stream.tell() != end:
        raise ValueError('Inconsistent ZIP directory entry count')


@contextmanager
def checked_zip(path, *, max_total, max_file, max_entries, strict_types=False):
    with path.open('rb') as stream:
        _check_directory(stream, max_entries)
        try:
            with ZipFile(stream) as bundle:
                total = check_members(bundle, max_total=max_total, max_file=max_file,
                                      max_entries=max_entries, strict_types=strict_types)
                yield bundle, total
        except BadZipFile as exc:
            raise ValueError('Damaged ZIP archive') from exc


def portable_name(name):
    if not isinstance(name, str) or not name or len(name) > 1024:
        return False
    path = PurePosixPath(name)
    return (0 < len(path.parts) <= 64 and path.as_posix() == name and not path.is_absolute()
            and all(part != '..' and part[-1] not in '. ' and len(part) <= 255
                    and not re.search(r'[\\:\x00-\x1f<>"|?*]', part)
                    and not _RESERVED.fullmatch(part.split('.')[0].rstrip(' '))
                    for part in path.parts))


def check_members(bundle, *, max_total, max_file, max_entries, strict_types=False):
    """Bound storage and expansion before reading data, including undeclared files."""
    rows = bundle.infolist()
    if not rows or len(rows) > max_entries:
        raise ValueError('Invalid ZIP entry count')
    files, directories = set(), set()
    total = 0
    for member in rows:
        mode = member.external_attr >> 16
        if (len(member.filename) > 1024 or member.filename.count('/') > 64
                or member.orig_filename != member.filename or member.flag_bits & 1
                or member.external_attr & 0x400 or member.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                or (not stat.S_ISREG(mode) and (strict_types or stat.S_IFMT(mode) != 0))):
            raise ValueError('Unexpected ZIP entry type or encoding')
        total += member.file_size
        if (member.file_size > max_file or total > max_total or
                member.file_size > max(16 << 20, 400 * member.compress_size)):
            raise ValueError('Invalid ZIP size or compression ratio')
        name = member.filename.casefold()
        if name in files or name in directories:
            raise ValueError('Duplicate or conflicting ZIP path')
        for parent in PurePosixPath(name).parents:
            if parent.as_posix() in files:
                raise ValueError('Conflicting ZIP paths')
            directories.add(parent.as_posix())
        files.add(name)
    return total
