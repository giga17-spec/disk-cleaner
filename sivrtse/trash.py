"""Move files to the system Trash (or delete permanently)."""

import os
import shutil
import subprocess
import sys
import time
from urllib.parse import quote

IS_MAC = sys.platform == "darwin"
IS_WIN = os.name == "nt"


def delete_permanently(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        os.remove(path)


def move_to_trash(path):
    if IS_MAC:
        return _mac_trash(path)
    if IS_WIN:
        return _win_trash(path)
    return _linux_trash(path)


def _unique(dest_dir, name):
    base, ext = os.path.splitext(name)
    candidate = os.path.join(dest_dir, name)
    i = 2
    while os.path.lexists(candidate):
        candidate = os.path.join(dest_dir, "%s %d%s" % (base, i, ext))
        i += 1
    return candidate


def _mac_trash(path):
    # Finder keeps "Put Back" information; the first time macOS asks for permission.
    script = 'tell application "Finder" to delete (POSIX file "%s" as alias)' % (
        path.replace("\\", "\\\\").replace('"', '\\"'))
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            return
    except Exception:
        pass
    # Fallback: move into ~/.Trash ourselves (same disk only).
    trash = os.path.expanduser("~/.Trash")
    if os.stat(path).st_dev != os.stat(trash).st_dev:
        raise OSError("ნაგვის ყუთში გადატანა ვერ მოხერხდა (სხვა დისკია). სცადე სამუდამოდ წაშლა.")
    shutil.move(path, _unique(trash, os.path.basename(path)))


def _linux_trash(path):
    data = os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share"))
    trash = os.path.join(data, "Trash")
    files = os.path.join(trash, "files")
    info = os.path.join(trash, "info")
    os.makedirs(files, exist_ok=True)
    os.makedirs(info, exist_ok=True)
    if os.stat(path).st_dev != os.stat(files).st_dev:
        raise OSError("ნაგვის ყუთში გადატანა ვერ მოხერხდა (სხვა დისკია). სცადე სამუდამოდ წაშლა.")
    dest = _unique(files, os.path.basename(path))
    name = os.path.basename(dest)
    with open(os.path.join(info, name + ".trashinfo"), "w") as f:
        f.write("[Trash Info]\nPath=%s\nDeletionDate=%s\n" % (
            quote(path), time.strftime("%Y-%m-%dT%H:%M:%S")))
    shutil.move(path, dest)


def _win_trash(path):
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
            ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    FO_DELETE = 3
    FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 0x4, 0x10, 0x40, 0x400
    op = SHFILEOPSTRUCTW()
    op.wFunc = FO_DELETE
    op.pFrom = os.path.abspath(path) + "\0"
    op.fFlags = FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI
    res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if res != 0:
        raise OSError("Recycle Bin-ში გადატანა ვერ მოხერხდა (კოდი %d)" % res)
