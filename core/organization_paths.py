"""Conservative Windows lexical rules and no-follow, read-only path probes."""
import ntpath
import os
import re
import stat


_DEVICE = re.compile(r"^(con|prn|aux|nul|conin\$|conout\$|com[1-9¹²³]|lpt[1-9¹²³])$", re.I)
_INVALID = re.compile(r'[<>:"|?*\x00-\x1f]')


def windows_path(value):
    if not isinstance(value, str) or not value:
        raise ValueError("A full local Windows path is required.")
    value = value.replace('/', '\\')
    if value.startswith('\\\\?\\') and re.match(r'^[a-zA-Z]:\\', value[4:]):
        value = value[4:]
    if not re.match(r'^[a-zA-Z]:\\', value):
        raise ValueError("Use a full local drive path; relative, network and device paths are not supported.")
    parts = value[3:].split('\\')
    if parts == ['']:
        return value[0].upper() + ':\\'
    for part in parts:
        if not part or part in ('.', '..') or part[-1:] in (' ', '.') or _INVALID.search(part):
            raise ValueError("Paths cannot contain traversal, streams, empty components, trailing dots/spaces or invalid Windows characters.")
        if _DEVICE.fullmatch(part.split('.')[0].strip()):
            raise ValueError("Reserved Windows device names are not allowed.")
        if len(part) > 255:
            raise ValueError("A path component exceeds the conservative Windows limit.")
    return value[0].upper() + value[1:]


def key(value):
    return ntpath.normcase(windows_path(value))


def parents(value):
    current = ntpath.dirname(value)
    while current:
        yield current
        parent = ntpath.dirname(current)
        if parent == current:
            break
        current = parent


def within(value, root):
    return value == root or value.startswith(root.rstrip('\\') + '\\')


def reparse(metadata):
    return stat.S_ISLNK(metadata.st_mode) or bool(getattr(metadata, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400))


def probe(value, *, file_required=False, allow_missing=False, cancel=None):
    """lstat each component before considering its child; never resolve/follow links.

    Checks are point-in-time observations, not an execution authorization.
    """
    value = windows_path(value)
    paths = list(reversed(tuple(parents(value)))) + [value]
    metadata = None
    for index, path in enumerate(paths):
        if cancel is not None:
            cancel()
        try:
            metadata = os.lstat(path)
        except FileNotFoundError:
            if allow_missing:
                return None
            raise ValueError("Source or ancestor is missing.") from None
        except OSError:
            raise ValueError("Path or ancestor is inaccessible.") from None
        if reparse(metadata):
            raise ValueError("A symlink or reparse-point component prevents validation.")
        if index < len(paths)-1 and not stat.S_ISDIR(metadata.st_mode):
            raise ValueError("A path ancestor is not a directory.")
    if file_required and not stat.S_ISREG(metadata.st_mode):
        raise ValueError("Source is not a regular file.")
    return metadata
