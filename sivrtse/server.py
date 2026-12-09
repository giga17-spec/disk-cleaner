# -*- coding: utf-8 -*-
"""Local web server: serves the UI and a small JSON API. Listens on 127.0.0.1 only."""

import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import hints, trash
from .scanner import Scanner

IS_MAC = sys.platform == "darwin"
IS_WIN = os.name == "nt"
HOME = os.path.expanduser("~")
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

TOKEN = secrets.token_urlsafe(24)
SCANNER = Scanner()

# Never deletable even if no other rule matches.
PROTECTED = {
    hints.key(os.path.abspath(p)) for p in [
        "/", HOME, os.path.join(HOME, "Library"), os.path.join(HOME, "Desktop"),
        os.path.join(HOME, "Documents"), os.path.join(HOME, "Downloads"),
        "/Applications", "/Users", "/Library", "/opt", "/usr/local", "/home", "/var",
        "C:\\", "C:\\Users", "C:\\Program Files", "C:\\Program Files (x86)", "C:\\ProgramData",
        os.path.join(HOME, "AppData"), os.path.join(HOME, "AppData", "Local"),
        os.path.join(HOME, "AppData", "Roaming"), os.path.join(HOME, "OneDrive"),
    ]
}
TRASH_NAMES = {".trash", "$recycle.bin", ".trashes"}

CHILDREN_LIMIT = {1: 400, 2: 60}


# ------------------------------------------------------------------- volumes

def list_volumes():
    vols = []
    seen = set()

    def add(path, name):
        try:
            if not os.path.isdir(path):
                return
            real = os.path.realpath(path)
            if real in seen:
                return
            du = os_disk_usage(path)
        except OSError:
            return
        seen.add(real)
        vols.append({"path": path, "name": name, "total": du[0], "used": du[1], "free": du[2]})

    if IS_MAC:
        add("/", _mac_volume_name("/") or "Macintosh HD")
        try:
            for n in sorted(os.listdir("/Volumes")):
                p = os.path.join("/Volumes", n)
                if os.path.islink(p):
                    continue  # "Macintosh HD" -> /
                add(p, n)
        except OSError:
            pass
    elif IS_WIN:
        for p, label in _win_drives():
            add(p, "%s (%s)" % (label, p[:2]) if label else "დისკი %s" % p[:2])
    else:
        add("/", "/ (root)")
        real_fs = {"ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "vfat", "exfat", "ntfs", "ntfs3",
                   "fuseblk", "f2fs", "hfsplus", "apfs"}
        try:
            with open("/proc/mounts") as f:
                for line in f:
                    parts = line.split()
                    if len(parts) > 2 and parts[2] in real_fs and parts[1] != "/":
                        mp = parts[1].replace("\\040", " ")
                        if not mp.startswith(("/boot", "/snap")):
                            add(mp, mp)
        except OSError:
            pass

    # Home folder is the most common thing to look at and scans quickly.
    try:
        du = os_disk_usage(HOME)
        vols.insert(0, {"path": HOME, "name": "ჩემი საქაღალდე (%s)" % os.path.basename(HOME),
                        "total": du[0], "used": du[1], "free": du[2], "home": True})
    except OSError:
        pass
    return vols


def _win_drives():
    """Fixed and removable drives with their labels, e.g. [("C:\\", "Windows")]."""
    import ctypes
    import string
    k32 = ctypes.windll.kernel32
    mask = k32.GetLogicalDrives()
    out = []
    for i, letter in enumerate(string.ascii_uppercase):
        if not mask & (1 << i):
            continue
        root = "%s:\\" % letter
        if k32.GetDriveTypeW(ctypes.c_wchar_p(root)) not in (2, 3):  # removable, fixed
            continue
        buf = ctypes.create_unicode_buffer(261)
        ok = k32.GetVolumeInformationW(ctypes.c_wchar_p(root), buf, 261, None, None, None, None, 0)
        out.append((root, buf.value if ok else ""))
    return out


def os_disk_usage(path):
    import shutil
    du = shutil.disk_usage(path)
    return du.total, du.total - du.free, du.free


def _mac_volume_name(path):
    try:
        out = subprocess.run(["diskutil", "info", path], capture_output=True, text=True, timeout=3).stdout
        for line in out.splitlines():
            if "Volume Name:" in line:
                return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- tree JSON

def node_json(node, depth, now):
    path = node.path()
    last_used = max(node.mtime, node.atime) or None
    if node.is_dir and node.name.endswith(".app") and depth >= 1:
        lu = hints.mac_last_used(path)
        if lu:
            last_used = lu
    if last_used and last_used < hints.MIN_VALID_TIME:
        last_used = None  # unknown, not "50 years ago"
    d = {
        "name": node.name if node.parent is not None else path,
        "path": path,
        "size": node.size,
        "count": node.count,
        "dir": node.is_dir,
        "kind": hints.kind_of(node.name, node.is_dir),
        "lastUsed": last_used,
        "hint": hints.hint_for(path, node.name, node.is_dir, node.size, last_used, now),
    }
    if node.error:
        d["error"] = True
    if node.is_dir and depth > 0:
        kids = sorted(node.children.values(), key=lambda c: c.size, reverse=True)
        limit = CHILDREN_LIMIT.get(depth, 60)
        shown = [k for k in kids[:limit] if k.size > 0]
        rest = kids[limit:]
        out = [node_json(k, depth - 1, now) for k in shown]
        other_size = node.small_size + sum(k.size for k in rest)
        other_count = node.small_count + sum(k.count for k in rest)
        if other_size > 0:
            out.append({
                "name": "სხვა პატარა ფაილები",
                "path": path,
                "size": other_size,
                "count": other_count,
                "dir": False,
                "kind": "other",
                "pseudo": True,
                "lastUsed": None,
                "hint": None,
            })
        out.sort(key=lambda c: c["size"], reverse=True)
        d["children"] = out
    return d


def can_delete(node):
    if node is None or node.parent is None:
        return "სკანირების ძირეულ საქაღალდეს ვერ წაშლი"
    path = os.path.abspath(node.path())
    if hints.key(path) in PROTECTED:
        return "ეს საქაღალდე დაცულია: %s" % path
    if node.name.lower() in TRASH_NAMES:
        return "ნაგვის ყუთი დაცალე პირდაპირ (Finder-ში Empty Trash / Windows-ში Empty Recycle Bin)"
    if hints.is_system_path(path):
        return "სისტემური ფაილებია: %s" % path
    return None


# ------------------------------------------------------------------ handler

class Handler(BaseHTTPRequestHandler):
    server_version = "Sivrtse/1.0"

    def log_message(self, fmt, *args):  # keep the terminal quiet
        pass

    # -- helpers
    def _host_ok(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _api_ok(self):
        if not self._host_ok() or self.headers.get("X-Token") != TOKEN:
            self._send(403, {"error": "forbidden"})
            return False
        return True

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        return json.loads(self.rfile.read(n).decode("utf-8"))

    # -- routes
    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "forbidden"})
        url = urlparse(self.path)
        if url.path in ("/", "/index.html"):
            with open(os.path.join(STATIC, "index.html"), encoding="utf-8") as f:
                html = f.read().replace("__TOKEN__", TOKEN)
            return self._send(200, html, "text/html; charset=utf-8")
        if url.path.startswith("/static/"):
            name = os.path.basename(url.path)
            fp = os.path.join(STATIC, name)
            if not os.path.isfile(fp):
                return self._send(404, {"error": "not found"})
            ctype = {"js": "text/javascript", "css": "text/css", "svg": "image/svg+xml"}.get(
                name.rsplit(".", 1)[-1], "application/octet-stream")
            with open(fp, "rb") as f:
                return self._send(200, f.read(), ctype + "; charset=utf-8")
        if not url.path.startswith("/api/"):
            return self._send(404, {"error": "not found"})
        if not self._api_ok():
            return
        q = parse_qs(url.query)
        if url.path == "/api/volumes":
            return self._send(200, {"volumes": list_volumes(), "home": HOME, "platform": sys.platform})
        if url.path == "/api/progress":
            return self._send(200, SCANNER.progress())
        if url.path == "/api/node":
            if SCANNER.state != "done":
                return self._send(409, {"error": "სკანირება ჯერ არ დასრულებულა"})
            path = q.get("path", [SCANNER.root_path])[0]
            node = SCANNER.find(path)
            if node is None:
                return self._send(404, {"error": "ვერ მოიძებნა: %s" % path})
            with SCANNER.lock:
                data = node_json(node, 2, time.time())
            data["rootPath"] = SCANNER.root_path
            if node.parent is None:
                try:
                    data["volume"] = dict(zip(("total", "used", "free"), os_disk_usage(node.path())))
                except OSError:
                    pass
            return self._send(200, data)
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        url = urlparse(self.path)
        if not self._api_ok():
            return
        try:
            body = self._body()
        except ValueError:
            return self._send(400, {"error": "bad json"})
        if url.path == "/api/scan":
            try:
                SCANNER.start(body.get("path") or HOME)
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(200, SCANNER.progress())
        if url.path == "/api/cancel":
            SCANNER.cancel()
            return self._send(200, SCANNER.progress())
        if url.path == "/api/delete":
            return self._delete(body)
        if url.path == "/api/reveal":
            return self._reveal(body.get("path", ""))
        return self._send(404, {"error": "not found"})

    def _delete(self, body):
        if SCANNER.state != "done":
            return self._send(409, {"error": "სკანირება ჯერ არ დასრულებულა"})
        permanent = bool(body.get("permanent"))
        results = []
        freed = 0
        for path in body.get("paths", []):
            node = SCANNER.find(path)
            reason = can_delete(node) if node else "ვერ მოიძებნა"
            if reason:
                results.append({"path": path, "ok": False, "error": reason})
                continue
            try:
                if permanent:
                    trash.delete_permanently(path)
                else:
                    trash.move_to_trash(path)
            except Exception as exc:
                msg = str(exc)
                if isinstance(exc, PermissionError):
                    msg = "წვდომა არ არის (შეიძლება ადმინისტრატორის უფლება ან Full Disk Access სჭირდება)"
                results.append({"path": path, "ok": False, "error": msg})
                continue
            if os.path.lexists(path):
                results.append({"path": path, "ok": False, "error": "ფაილი ისევ ადგილზეა"})
                continue
            freed += node.size
            SCANNER.remove(node)
            results.append({"path": path, "ok": True, "size": node.size})
        return self._send(200, {"results": results, "freed": freed})

    def _reveal(self, path):
        if not os.path.exists(path):
            return self._send(404, {"error": "ვერ მოიძებნა"})
        try:
            if IS_MAC:
                subprocess.Popen(["open", "-R", path])
            elif IS_WIN:
                subprocess.Popen('explorer /select,"%s"' % path)
            else:
                target = path if os.path.isdir(path) else os.path.dirname(path)
                subprocess.Popen(["xdg-open", target])
        except Exception as exc:
            return self._send(500, {"error": str(exc)})
        return self._send(200, {"ok": True})


def _free_port(preferred):
    for port in [preferred] + list(range(preferred + 1, preferred + 50)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return 0


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="sivrtse", description="დისკის სივრცის ანალიზატორი")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="ბრაუზერი ავტომატურად არ გაიხსნას")
    ap.add_argument("--scan", metavar="PATH", help="გაშვებისთანავე დაასკანეროს ეს საქაღალდე")
    args = ap.parse_args(argv)

    port = _free_port(args.port)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.daemon_threads = True
    url = "http://127.0.0.1:%d/" % httpd.server_address[1]
    if args.scan:
        SCANNER.start(args.scan)
    print("სივრცე გაეშვა: %s" % url)
    print("გასათიშად დააჭირე Ctrl+C")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nნახვამდის!")
    finally:
        httpd.server_close()
