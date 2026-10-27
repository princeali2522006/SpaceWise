"""Read-only Win32 metadata queries for allowlisted, temporary fixture paths only."""

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import tempfile

from core.experimental.metadata import (
    FileIdentity, FixturePaths, MetadataError, MetadataSnapshot, require_plain_ancestors,
)


class _StandardInfo(ctypes.Structure):
    _fields_ = [("allocation", ctypes.c_int64), ("eof", ctypes.c_int64),
                ("links", wintypes.DWORD), ("deleting", ctypes.c_ubyte),
                ("directory", ctypes.c_ubyte)]


class _AttributeInfo(ctypes.Structure):
    _fields_ = [("attributes", wintypes.DWORD), ("tag", wintypes.DWORD)]


class _IdInfo(ctypes.Structure):
    _fields_ = [("volume", ctypes.c_uint64), ("identifier", ctypes.c_ubyte * 16)]


class _LegacyInfo(ctypes.Structure):
    _fields_ = [("attributes", wintypes.DWORD), ("created", wintypes.FILETIME),
                ("accessed", wintypes.FILETIME), ("written", wintypes.FILETIME),
                ("volume", wintypes.DWORD), ("size_high", wintypes.DWORD),
                ("size_low", wintypes.DWORD), ("links", wintypes.DWORD),
                ("id_high", wintypes.DWORD), ("id_low", wintypes.DWORD)]


class WindowsFixtureAccess:
    """No volume handles, enumeration, privilege changes, or content reads.

    Callers must own the fixture and prevent concurrent ancestor replacement.
    Open handles are tracked and rejected if not owned by this provider.
    """

    def __init__(self, paths: FixturePaths) -> None:
        if os.name != "nt":
            raise MetadataError("Native fixture metadata requires Windows.")
        temporary_root = Path(os.path.abspath(tempfile.gettempdir()))
        if paths.root == temporary_root or not paths.root.is_relative_to(temporary_root):
            raise MetadataError("Native access requires an isolated directory under the OS temporary root.")
        self.paths = paths
        self._boundary = temporary_root
        self._handles: set[int] = set()
        self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                           ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        self._kernel.CreateFileW.restype = wintypes.HANDLE
        self._kernel.GetFileInformationByHandleEx.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                            ctypes.c_void_p, wintypes.DWORD]
        self._kernel.GetFileInformationByHandleEx.restype = wintypes.BOOL
        self._kernel.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.POINTER(_LegacyInfo)]
        self._kernel.GetFileInformationByHandle.restype = wintypes.BOOL
        self._kernel.GetFileType.argtypes = [wintypes.HANDLE]
        self._kernel.GetFileType.restype = wintypes.DWORD
        self._kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self._kernel.CloseHandle.restype = wintypes.BOOL

    def open_metadata(self, path: str) -> int:
        filename = self.paths.require(Path(path))
        if filename.startswith("\\\\"):
            raise MetadataError("Network/device namespaces are not supported.")
        require_plain_ancestors(filename, self._boundary)
        # FILE_READ_ATTRIBUTES; share read/write/delete; OPEN_EXISTING;
        # directory-handle flag plus OPEN_REPARSE_POINT, without backup privileges.
        handle = self._kernel.CreateFileW("\\\\?\\" + filename, 0x80, 7, None, 3,
                                          0x02000000 | 0x00200000, None)
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        self._handles.add(handle)
        return handle

    def _require_handle(self, handle: object) -> None:
        if type(handle) is not int or handle not in self._handles:
            raise MetadataError("Handle is not owned by this fixture provider.")

    def query(self, handle: object, identifier_bytes: int) -> MetadataSnapshot:
        self._require_handle(handle)
        if identifier_bytes not in (8, 16):
            raise MetadataError("Unsupported identifier width.")
        if self._kernel.GetFileType(handle) != 1:  # FILE_TYPE_DISK
            raise MetadataError("Only filesystem file/directory handles are supported.")

        def query_info(kind, info):
            if not self._kernel.GetFileInformationByHandleEx(handle, kind, ctypes.byref(info), ctypes.sizeof(info)):
                raise ctypes.WinError(ctypes.get_last_error())
            return info

        standard = query_info(1, _StandardInfo())
        attributes = query_info(9, _AttributeInfo())
        identity = query_info(18, _IdInfo())
        if identifier_bytes == 16:
            file_identity = FileIdentity(identity.volume, bytes(identity.identifier))
        else:
            legacy = _LegacyInfo()
            if not self._kernel.GetFileInformationByHandle(handle, ctypes.byref(legacy)):
                raise ctypes.WinError(ctypes.get_last_error())
            if legacy.volume != identity.volume & 0xffffffff:
                raise MetadataError("Inconsistent volume identity responses.")
            file_identity = FileIdentity(identity.volume,
                                         ((legacy.id_high << 32) | legacy.id_low).to_bytes(8, "little"))
        return MetadataSnapshot(file_identity, standard.eof, standard.allocation, standard.links,
                                attributes.attributes, attributes.tag,
                                bool(standard.directory), bool(standard.deleting))

    def close(self, handle: object) -> None:
        self._require_handle(handle)
        if not self._kernel.CloseHandle(handle):
            raise ctypes.WinError(ctypes.get_last_error())
        self._handles.remove(handle)
