"""Disk scanner: walks a directory tree in parallel and builds an in-memory size tree.

Only directories and "large" files are kept as individual nodes; small files are
aggregated per directory to keep memory usage reasonable on full-disk scans.
"""

import os
import queue
import stat
import sys
import threading
import time

IS_MAC = sys.platform == "darwin"
IS_WIN = os.name == "nt"

# Files smaller than this are grouped into one "small files" entry per folder.
SMALL_FILE_LIMIT = 1024 * 1024

# Paths never descended into (virtual file systems, other mounted volumes, etc.).
SKIP_PATHS = {
    "/proc", "/sys", "/dev", "/run",
    "/System/Volumes",  # macOS: data volume is reached through firmlinks (/Users, /Applications...)
    "/Volumes",         # macOS: other disks are scanned separately
    "/private/var/vm",  # macOS swap
}


class Node(object):
    __slots__ = (
        "name", "parent", "is_dir", "size", "count",
        "mtime", "atime", "children", "small_size", "small_count", "error",
    )

    def __init__(self, name, parent, is_dir):
        self.name = name
        self.parent = parent
        self.is_dir = is_dir
        self.size = 0
        self.count = 0          # number of files in subtree
        self.mtime = 0.0        # latest modification time in subtree
        self.atime = 0.0        # latest access time in subtree
        self.children = {} if is_dir else None
        self.small_size = 0
        self.small_count = 0
        self.error = False

    def path(self):
        parts = []
        node = self
        while node.parent is not None:
            parts.append(node.name)
            node = node.parent
        root = node.name
        if not parts:
            return root
        return os.path.join(root, *reversed(parts))


# Windows file attributes
_REPARSE_POINT = 0x400        # junctions / symlinks ("Application Data" loops etc.)
_CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000  # OFFLINE, RECALL_ON_OPEN, RECALL_ON_DATA_ACCESS


def _is_link_like(entry, st):
    """Windows: True for junctions and symlinks, False for normal and cloud (OneDrive) items."""
    if not getattr(st, "st_file_attributes", 0) & _REPARSE_POINT:
        return False
    tag = getattr(st, "st_reparse_tag", 0)
    if tag:
        return bool(tag & 0x20000000)  # "name surrogate" bit: mount points and symlinks
    try:
        if entry.is_symlink():
            return True
        is_junction = getattr(entry, "is_junction", None)  # Python 3.12+
        return bool(is_junction and is_junction())
    except OSError:
        return True


def _file_size(st):
    blocks = getattr(st, "st_blocks", None)
    if blocks is not None:
        return blocks * 512  # space actually allocated on disk
    if getattr(st, "st_file_attributes", 0) & _CLOUD_ONLY:
        return 0  # OneDrive / iCloud "online-only" file: takes no space on this disk
    return st.st_size


class Scanner(object):
    def __init__(self):
        self.lock = threading.Lock()
        self.root = None
        self.state = "idle"     # idle | scanning | done | error | cancelled
        self.root_path = None
        self.files = 0
        self.dirs = 0
        self.bytes = 0
        self.errors = 0
        self.current = ""
        self.started = 0.0
        self.finished = 0.0
        self.message = ""
        self._cancel = threading.Event()
        self._thread = None
        self._seen_inodes = set()

    # ------------------------------------------------------------------ public

    def start(self, path):
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isdir(path):
            raise ValueError("საქაღალდე ვერ მოიძებნა: %s" % path)
        self.cancel()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._cancel = threading.Event()
        self.root = Node(path, None, True)
        self.root_path = path
        self.state = "scanning"
        self.files = self.dirs = self.bytes = self.errors = 0
        self.current = path
        self.message = ""
        self.started = time.time()
        self.finished = 0.0
        self._seen_inodes = set()
        self._thread = threading.Thread(target=self._run, name="scan", daemon=True)
        self._thread.start()

    def cancel(self):
        if self.state == "scanning":
            self._cancel.set()

    def progress(self):
        end = self.finished or time.time()
        return {
            "state": self.state,
            "root": self.root_path,
            "files": self.files,
            "dirs": self.dirs,
            "bytes": self.bytes,
            "errors": self.errors,
            "current": self.current,
            "elapsed": round(end - self.started, 1) if self.started else 0,
            "message": self.message,
        }

    def find(self, path):
        """Return the node for an absolute path inside the scanned tree."""
        if self.root is None:
            return None
        path = os.path.abspath(path)
        root = self.root_path
        if path == root:
            return self.root
        rel = os.path.relpath(path, root)
        if rel.startswith(".."):
            return None
        node = self.root
        for part in rel.split(os.sep):
            if not node.is_dir:
                return None
            node = node.children.get(part)
            if node is None:
                return None
        return node

    def remove(self, node):
        """Detach a deleted node and subtract its size from all ancestors."""
        parent = node.parent
        if parent is None:
            return
        with self.lock:
            parent.children.pop(node.name, None)
            p = parent
            while p is not None:
                p.size -= node.size
                p.count -= node.count
                p = p.parent

    # ---------------------------------------------------------------- scanning

    def _run(self):
        try:
            root_dev = os.stat(self.root_path).st_dev
            allowed_devs = {root_dev}
            if IS_MAC and self.root_path == "/":
                # On macOS the system volume and the data volume are two devices joined
                # by firmlinks; both belong to the startup disk.
                try:
                    allowed_devs.add(os.stat("/System/Volumes/Data").st_dev)
                except OSError:
                    pass
            self._allowed_devs = allowed_devs
            self._walk_parallel()
            if self._cancel.is_set():
                self.state = "cancelled"
                self.message = "სკანირება შეწყდა"
            else:
                self._aggregate(self.root)
                self.state = "done"
        except Exception as exc:  # pragma: no cover - defensive
            self.state = "error"
            self.message = str(exc)
        finally:
            self.finished = time.time()

    def _walk_parallel(self):
        q = queue.Queue()
        q.put(self.root)
        workers = []
        n = min(16, (os.cpu_count() or 4) * 2)

        def worker():
            while True:
                node = q.get()
                if node is None:
                    q.task_done()
                    return
                try:
                    if not self._cancel.is_set():
                        for sub in self._scan_dir(node):
                            q.put(sub)
                finally:
                    q.task_done()

        for _ in range(n):
            t = threading.Thread(target=worker, daemon=True)
            t.start()
            workers.append(t)
        q.join()
        for _ in workers:
            q.put(None)
        for t in workers:
            t.join()

    def _scan_dir(self, node):
        path = node.path()
        self.current = path
        subdirs = []
        try:
            it = os.scandir(path)
        except OSError:
            node.error = True
            with self.lock:
                self.errors += 1
            return subdirs
        files = 0
        dirs = 0
        nbytes = 0
        with it:
            for entry in it:
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    with self.lock:
                        self.errors += 1
                    continue
                mode = st.st_mode
                if IS_WIN and _is_link_like(entry, st):
                    continue  # junction or symlink: its target is counted where it really lives
                if stat.S_ISDIR(mode):
                    full = entry.path
                    if full in SKIP_PATHS:
                        continue
                    # On Windows DirEntry.stat() reports st_dev = 0, and other drives
                    # are separate letters anyway, so the device check is POSIX only.
                    if not IS_WIN and st.st_dev not in self._allowed_devs:
                        continue  # another mounted volume
                    child = Node(entry.name, node, True)
                    child.mtime = st.st_mtime
                    node.children[entry.name] = child
                    subdirs.append(child)
                    dirs += 1
                    continue
                if stat.S_ISLNK(mode):
                    continue
                if not stat.S_ISREG(mode):
                    continue
                if st.st_nlink > 1:
                    key = (st.st_dev, st.st_ino)
                    with self.lock:
                        if key in self._seen_inodes:
                            continue
                        self._seen_inodes.add(key)
                size = _file_size(st)
                files += 1
                nbytes += size
                if size >= SMALL_FILE_LIMIT:
                    f = Node(entry.name, node, False)
                    f.size = size
                    f.count = 1
                    f.mtime = st.st_mtime
                    f.atime = st.st_atime
                    node.children[entry.name] = f
                else:
                    node.small_size += size
                    node.small_count += 1
                    if st.st_mtime > node.mtime:
                        node.mtime = st.st_mtime
                    if st.st_atime > node.atime:
                        node.atime = st.st_atime
        with self.lock:
            self.files += files
            self.dirs += dirs
            self.bytes += nbytes
        return subdirs

    @staticmethod
    def _aggregate(root):
        """Post-order pass computing subtree sizes, counts and latest times."""
        stack = [(root, False)]
        while stack:
            node, done = stack.pop()
            if not node.is_dir:
                continue
            if not done:
                stack.append((node, True))
                for c in node.children.values():
                    if c.is_dir:
                        stack.append((c, False))
                continue
            size = node.small_size
            count = node.small_count
            mtime = node.mtime
            atime = node.atime
            for c in node.children.values():
                size += c.size
                count += c.count
                if c.mtime > mtime:
                    mtime = c.mtime
                if c.atime > atime:
                    atime = c.atime
            node.size = size
            node.count = count
            node.mtime = mtime
            node.atime = atime
