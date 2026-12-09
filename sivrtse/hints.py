# -*- coding: utf-8 -*-
"""Small labels ("hints") explaining what a file or folder probably is.

The app never decides for the user: a hint is only a short note shown on a tile,
e.g. "cache, safe to delete" or "leftover of an app that is no longer installed".

Levels:
    safe      - cache / temporary data that is recreated automatically
    review    - often deletable, but look first (downloads, backups, installers)
    leftover  - probably left behind by an app that is no longer installed
    unused    - not touched for a long time
    system    - part of the operating system; deleting is blocked
"""

import calendar
import os
import plistlib
import re
import subprocess
import sys
import time

IS_MAC = sys.platform == "darwin"
IS_WIN = os.name == "nt"
HOME = os.path.expanduser("~")

DAY = 86400.0
# Timestamps before this are fake (many packages ship files dated 1970-01-01).
MIN_VALID_TIME = 631152000  # 1990-01-01

# ---------------------------------------------------------------- file kinds

KIND_EXT = {
    "video": "mp4 mov m4v mkv avi wmv flv webm mpg mpeg 3gp mts m2ts prores braw",
    "image": "jpg jpeg png gif heic heif tif tiff bmp webp raw cr2 cr3 nef arw dng psd svg ico",
    "audio": "mp3 wav aac m4a flac aiff aif ogg wma alac logicx",
    "archive": "zip rar 7z tar gz tgz bz2 xz zst",
    "installer": "dmg pkg mpkg iso img exe msi appimage deb rpm ipsw xip",
    "document": "pdf doc docx xls xlsx ppt pptx pages numbers key txt rtf md epub csv",
    "code": "py js ts tsx jsx c cpp h hpp swift java kt go rs rb php cs json yaml yml",
    "disk": "vmdk vdi qcow2 vhd vhdx hdd raw sparseimage sparsebundle",
    "database": "db sqlite sqlite3 realm",
    "log": "log",
}
EXT_TO_KIND = {}
for _kind, _exts in KIND_EXT.items():
    for _e in _exts.split():
        EXT_TO_KIND[_e] = _kind


def kind_of(name, is_dir):
    lower = name.lower()
    if is_dir:
        if lower.endswith(".app"):
            return "app"
        if lower.endswith((".photoslibrary", ".fcpbundle", ".imovielibrary")):
            return "image" if lower.endswith(".photoslibrary") else "video"
        if lower.endswith((".sparsebundle", ".vmwarevm", ".pvm", ".utm")):
            return "disk"
        return "folder"
    ext = lower.rsplit(".", 1)[-1] if "." in lower else ""
    return EXT_TO_KIND.get(ext, "file")


# ------------------------------------------------------------ path rules

def _h(p):
    return os.path.join(HOME, p)


# Exact folder paths -> (level, text)
EXACT = {}

# Folder names that mean the same thing wherever they are -> (level, text)
NAMED = {
    "node_modules": ("safe", "npm-ის ბიბლიოთეკები — `npm install` თავიდან ჩამოტვირთავს"),
    "__pycache__": ("safe", "Python-ის ქეში — თავისით შეიქმნება"),
    ".pytest_cache": ("safe", "ტესტების ქეში"),
    ".mypy_cache": ("safe", "ქეში — თავისით შეიქმნება"),
    ".gradle": ("safe", "Gradle-ის ქეში — თავიდან ჩამოიტვირთება"),
    ".next": ("safe", "Next.js-ის build ქეში"),
    ".parcel-cache": ("safe", "build ქეში"),
    ".turbo": ("safe", "build ქეში"),
    "DerivedData": ("safe", "Xcode-ის build ფაილები — თავისით შეიქმნება"),
    ".venv": ("review", "Python-ის ვირტუალური გარემო — თავიდან შეიქმნება"),
    "venv": ("review", "Python-ის ვირტუალური გარემო — თავიდან შეიქმნება"),
    ".Trash": ("safe", "ნაგვის ყუთი — დაცალე"),
    "$Recycle.Bin": ("safe", "ნაგვის ყუთი — დაცალე (მარჯვენა კლიკი Recycle Bin-ზე → Empty)"),
}

SYSTEM_PREFIXES = []

if IS_MAC:
    EXACT.update({
        _h("Library/Caches"): ("safe", "აპლიკაციების ქეში — თავისით შეიქმნება"),
        _h("Library/Logs"): ("safe", "ლოგ-ფაილები"),
        _h(".Trash"): ("safe", "ნაგვის ყუთი — დაცალე"),
        _h("Downloads"): ("review", "ჩამოტვირთვები — ხშირად ძველი ფაილები გროვდება"),
        _h("Library/Developer/Xcode/DerivedData"): ("safe", "Xcode-ის build ფაილები — თავისით შეიქმნება"),
        _h("Library/Developer/Xcode/iOS DeviceSupport"): ("safe", "iPhone-ების debug ფაილები — საჭიროებისას თავიდან ჩაიწერება"),
        _h("Library/Developer/Xcode/watchOS DeviceSupport"): ("safe", "Apple Watch debug ფაილები"),
        _h("Library/Developer/Xcode/Archives"): ("review", "Xcode-ის ძველი build-არქივები"),
        _h("Library/Developer/CoreSimulator"): ("review", "iOS სიმულატორები — ძველები: `xcrun simctl delete unavailable`"),
        _h("Library/Developer/CoreSimulator/Caches"): ("safe", "სიმულატორების ქეში"),
        _h("Library/Application Support/MobileSync/Backup"): ("review", "iPhone/iPad-ის ბექაპები"),
        _h("Library/Containers/com.docker.docker"): ("review", "Docker-ის დისკი (images, containers)"),
        _h("Library/Mail"): ("review", "Mail-ის წერილები და დანართები"),
        _h("Library/Messages/Attachments"): ("review", "Messages-ის დანართები (ფოტოები, ვიდეოები)"),
        _h("Library/Group Containers/group.com.apple.CoreSpeech"): ("safe", "Siri-ს ქეში"),
        _h(".npm"): ("safe", "npm-ის ქეში — `npm cache clean --force`"),
        _h(".cache"): ("safe", "სხვადასხვა პროგრამის ქეში"),
        _h(".yarn/cache"): ("safe", "Yarn-ის ქეში"),
        _h("Library/pnpm"): ("safe", "pnpm-ის ქეში"),
        _h(".cargo/registry"): ("safe", "Rust-ის ბიბლიოთეკების ქეში"),
        _h("go/pkg/mod"): ("safe", "Go-ს მოდულების ქეში"),
        _h(".m2/repository"): ("safe", "Maven-ის ქეში"),
        _h(".gradle/caches"): ("safe", "Gradle-ის ქეში"),
        _h(".cocoapods"): ("safe", "CocoaPods-ის ქეში"),
        _h("Library/Caches/Homebrew"): ("safe", "Homebrew-ს ქეში — `brew cleanup`"),
        _h(".android/avd"): ("review", "Android ემულატორები"),
        _h("Library/Android/sdk"): ("review", "Android SDK"),
        _h("Movies/iMovie Library.imovielibrary"): ("review", "iMovie-ს პროექტები"),
        "/Library/Caches": ("safe", "სისტემური ქეში"),
        "/private/var/folders": ("system", "დროებითი ფაილები — სისტემა თვითონ ასუფთავებს"),
        "/private/var/log": ("review", "სისტემური ლოგები"),
        "/Library/Updates": ("safe", "macOS-ის ჩამოტვირთული განახლებები"),
    })
    SYSTEM_PREFIXES = [
        "/System", "/usr", "/bin", "/sbin", "/private/etc", "/private/var/db",
        "/Library/Apple", "/cores", "/dev", "/private/var/vm",
    ]
    # /usr/local and /opt (Homebrew) are user territory
    NOT_SYSTEM = ["/usr/local"]
elif IS_WIN:
    _local = os.environ.get("LOCALAPPDATA", _h("AppData/Local"))
    _windir = os.environ.get("WINDIR", "C:\\Windows")
    EXACT.update({
        os.path.join(_local, "Temp"): ("safe", "დროებითი ფაილები"),
        _h("Downloads"): ("review", "ჩამოტვირთვები — ხშირად ძველი ფაილები გროვდება"),
        os.path.join(_local, "CrashDumps"): ("safe", "crash-ის ფაილები"),
        os.path.join(_windir, "Temp"): ("safe", "დროებითი ფაილები"),
        os.path.join(_windir, "SoftwareDistribution", "Download"): ("safe", "Windows Update-ის ჩამოტვირთვები"),
        _h(".npm"): ("safe", "npm-ის ქეში"),
        _h(".cache"): ("safe", "სხვადასხვა პროგრამის ქეში"),
        os.path.join(_local, "Microsoft", "Windows", "INetCache"): ("safe", "ინტერნეტის ქეში"),
        os.path.join(_local, "Microsoft", "Windows", "Explorer"): ("safe", "სურათების მინიატურების ქეში"),
        os.path.join(_local, "D3DSCache"): ("safe", "გრაფიკის ქეში"),
        os.path.join(_local, "NVIDIA", "DXCache"): ("safe", "NVIDIA-ს შეიდერების ქეში"),
        os.path.join(_local, "npm-cache"): ("safe", "npm-ის ქეში"),
        os.path.join(_local, "pip", "Cache"): ("safe", "pip-ის ქეში"),
        os.path.join(_local, "Package Cache"): ("review", "პროგრამების ინსტალერების ასლები"),
        os.path.join(_windir, "Installer"): ("system", "ინსტალერების ბაზა — ხელით არ წაშალო"),
        "C:\\Windows.old": ("review", "Windows-ის ძველი ვერსია — წაშალე „Disk Cleanup“-ით (ადმინის უფლება სჭირდება)"),
        "C:\\ProgramData\\Package Cache": ("review", "პროგრამების ინსტალერების ასლები"),
    })
    SYSTEM_PREFIXES = [_windir, "C:\\Program Files\\WindowsApps", "C:\\System Volume Information",
                       "C:\\Recovery", "C:\\$WinREAgent", "C:\\$SysReset", "C:\\Boot"]
    NOT_SYSTEM = [os.path.join(_windir, "Temp")]
else:
    EXACT.update({
        _h(".cache"): ("safe", "აპლიკაციების ქეში — თავისით შეიქმნება"),
        _h(".local/share/Trash"): ("safe", "ნაგვის ყუთი — დაცალე"),
        _h("Downloads"): ("review", "ჩამოტვირთვები — ხშირად ძველი ფაილები გროვდება"),
        _h(".npm"): ("safe", "npm-ის ქეში"),
        _h(".cargo/registry"): ("safe", "Rust-ის ბიბლიოთეკების ქეში"),
        _h("go/pkg/mod"): ("safe", "Go-ს მოდულების ქეში"),
        _h(".m2/repository"): ("safe", "Maven-ის ქეში"),
        "/var/cache": ("safe", "სისტემური ქეში (sudo საჭიროა)"),
        "/var/log": ("review", "სისტემური ლოგები"),
        "/var/lib/docker": ("review", "Docker-ის images და containers"),
        "/tmp": ("safe", "დროებითი ფაილები"),
    })
    SYSTEM_PREFIXES = ["/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc", "/boot", "/proc", "/sys", "/dev", "/snap"]
    NOT_SYSTEM = ["/usr/local"]


def key(path):
    """Comparable form of a path (case-insensitive on Windows)."""
    return os.path.normcase(os.path.normpath(path))


EXACT = {key(k): v for k, v in EXACT.items()}
SYSTEM_PREFIXES = [key(p) for p in SYSTEM_PREFIXES]
NOT_SYSTEM = [key(p) for p in NOT_SYSTEM]


def _under(path, prefix):
    return path == prefix or path.startswith(prefix.rstrip(os.sep) + os.sep)


def is_system_path(path):
    path = key(path)
    for keep in NOT_SYSTEM:
        if _under(path, keep):
            return False
    for p in SYSTEM_PREFIXES:
        if _under(path, p):
            return True
    return False


# ----------------------------------------------- installed apps (macOS leftovers)

_LEFTOVER_PARENTS = []
if IS_MAC:
    _LEFTOVER_PARENTS = [
        _h("Library/Application Support"),
        _h("Library/Containers"),
        _h("Library/Group Containers"),
        _h("Library/Caches"),
        _h("Library/Saved Application State"),
        _h("Library/HTTPStorages"),
        _h("Library/WebKit"),
        _h("Library/Logs"),
        "/Library/Application Support",
    ]
elif IS_WIN:
    _LEFTOVER_PARENTS = [
        os.environ.get("APPDATA", _h("AppData/Roaming")),
        os.environ.get("LOCALAPPDATA", _h("AppData/Local")),
        _h("AppData/LocalLow"),
        os.environ.get("PROGRAMDATA", "C:\\ProgramData"),
        os.environ.get("PROGRAMFILES", "C:\\Program Files"),
        os.environ.get("PROGRAMFILES(X86)", "C:\\Program Files (x86)"),
    ]
_LEFTOVER_PARENTS = {key(p) for p in _LEFTOVER_PARENTS}

# Folder names inside the above that are not tied to a single app.
_GENERIC_FOLDERS = {
    "crashreporter", "addressbook", "clouddocs", "icloud", "knowledge", "callhistorydb",
    "callhistorytransactions", "dock", "fileprovider", "networkserviceproxy", "syncservices",
    "cloudkit", "familycircle", "accounts", "diagnosticreports", "homebrew", "pip", "pypoetry",
    "node", "npm", "yarn", "typescript", "virtualbox", "mobilesync", "quicklook", "animoji",
    "contextstoreagent", "identityservices", "locationaccessstored", "dmd", "default", "sharedfilelist",
    "metadata", "cache", "caches", "logs", "tmp", "temp", "backup", "backups", "abnormal",
    "ubiquity", "mds", "coreparsec", "geoservices", "sentry", "squirrel", "shipit",
    # Windows
    "packages", "programs", "crashdumps", "d3dscache", "connecteddevicesplatform", "comms",
    "publishers", "packagecache", "virtualstore", "history", "commonfiles", "dotnet",
    "referenceassemblies", "msbuild", "uninstallinformation", "nvidia", "nvidiacorporation",
    "intel", "amd", "realtek", "ssh", "usoshared", "usoprivate", "desktop", "documents",
    "templates", "startmenu", "favorites", "fontcache", "iconcache", "placeholdertilelogofolder",
    "peerdistrepub", "ssoclient", "regid19910802commicrosoft", "softwaredistribution", "jetbrains",
}


class AppIndex(object):
    """Names and bundle identifiers of installed macOS applications."""

    def __init__(self):
        self.loaded_at = 0.0
        self.ids = set()        # lowercase bundle ids
        self.words = set()      # normalized names and bundle id components

    def ensure(self):
        if not (IS_MAC or IS_WIN) or time.time() - self.loaded_at < 300:
            return
        self.ids = set()
        self.words = set()
        if IS_WIN:
            self._load_windows()
            self.loaded_at = time.time()
            return
        roots = ["/Applications", _h("Applications"), "/System/Applications",
                 "/Applications/Utilities", "/System/Applications/Utilities"]
        for root in roots:
            try:
                names = os.listdir(root)
            except OSError:
                continue
            for name in names:
                if name.endswith(".app"):
                    self._add_app(os.path.join(root, name))
                elif not name.startswith("."):
                    # apps inside vendor folders, e.g. /Applications/Adobe Photoshop 2025/
                    sub = os.path.join(root, name)
                    if os.path.isdir(sub):
                        try:
                            for n2 in os.listdir(sub):
                                if n2.endswith(".app"):
                                    self._add_app(os.path.join(sub, n2))
                        except OSError:
                            pass
        self._add_brew()
        self.loaded_at = time.time()

    def _add_app(self, app_path):
        name = os.path.basename(app_path)[:-4]
        self.words.add(norm(name))
        for w in re.split(r"[\s\-_.]+", name):
            if len(w) > 3:
                self.words.add(norm(w))
        try:
            with open(os.path.join(app_path, "Contents", "Info.plist"), "rb") as f:
                info = plistlib.load(f)
        except Exception:
            return
        for key in ("CFBundleIdentifier", "CFBundleName", "CFBundleExecutable", "CFBundleDisplayName"):
            v = info.get(key)
            if isinstance(v, str) and v:
                if key == "CFBundleIdentifier":
                    bid = v.lower()
                    self.ids.add(bid)
                    parts = bid.split(".")
                    for p in parts[1:]:
                        if len(p) > 2:
                            self.words.add(norm(p))
                else:
                    self.words.add(norm(v))

    def _load_windows(self):
        """Installed programs from the registry's Uninstall keys."""
        try:
            import winreg
        except ImportError:
            return
        path = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
        noise = {"corporation", "corp", "inc", "llc", "ltd", "gmbh", "software", "limited",
                 "company", "technologies", "systems", "team", "the", "and", "for", "version"}
        views = [(winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
                 (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
                 (winreg.HKEY_CURRENT_USER, 0)]
        for hive, flag in views:
            try:
                root = winreg.OpenKey(hive, path, 0, winreg.KEY_READ | flag)
            except OSError:
                continue
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                self.words.add(norm(sub))
                try:
                    k = winreg.OpenKey(root, sub)
                except OSError:
                    continue
                for field in ("DisplayName", "Publisher", "InstallLocation", "DisplayIcon"):
                    try:
                        val = str(winreg.QueryValueEx(k, field)[0])
                    except OSError:
                        continue
                    if field in ("InstallLocation", "DisplayIcon"):
                        val = val.split(",")[0].strip().strip('"')
                        parts = [p for p in re.split(r"[\\/]", val) if p]
                        # e.g. ...\Program Files\Vendor\Product\app.exe -> vendor, product
                        for p in parts[2:]:
                            if not p.lower().endswith((".exe", ".ico", ".dll")):
                                self.words.add(norm(p))
                        continue
                    if field == "DisplayName":
                        self.words.add(norm(val))
                    for w in re.split(r"[\s\-_.,()]+", val):
                        if len(w) > 3 and w.lower() not in noise:
                            self.words.add(norm(w))
                k.Close()
            root.Close()
        self.words.discard("")

    def _add_brew(self):
        for cellar in ("/opt/homebrew/Cellar", "/usr/local/Cellar", "/opt/homebrew/Caskroom", "/usr/local/Caskroom"):
            try:
                for n in os.listdir(cellar):
                    self.words.add(norm(n))
            except OSError:
                pass

    def is_installed(self, folder_name):
        raw = folder_name.lower()
        if raw.endswith(".savedstate"):
            raw = raw[:-11]
        if raw.endswith(".plist"):
            raw = raw[:-6]
        if raw.startswith(("com.apple.", "group.com.apple.", "apple")) or ".apple." in raw:
            return True
        if raw.startswith(("microsoft", "windows", "msedge", "{")) or raw.startswith("$"):
            return True
        # Group containers start with a 10 character team id: "UBF8T346G9.Office"
        m = re.match(r"^[a-z0-9]{10}\.(.+)$", raw)
        if m:
            raw = m.group(1)
        if raw.startswith("group."):
            raw = raw[6:]
        if raw in self.ids:
            return True
        for bid in self.ids:
            if raw.startswith(bid) or bid.startswith(raw + "."):
                return True
        n = norm(raw)
        if not n or n in _GENERIC_FOLDERS or n in self.words:
            return True
        if "." in raw:
            # bundle-id-looking: check vendor/product parts
            parts = [norm(p) for p in raw.split(".")[1:] if len(p) > 2]
            if any(p in self.words for p in parts):
                return True
            return False
        # plain folder name, e.g. "Google", "JetBrains", "Code"
        for w in self.words:
            if len(n) >= 4 and (n in w or w in n) and len(w) >= 4:
                return True
        return False


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


APPS = AppIndex()


# --------------------------------------------------------- macOS "last used"

_last_used_cache = {}


def mac_last_used(path):
    """Spotlight's kMDItemLastUsedDate for an .app bundle (epoch seconds) or None."""
    if not IS_MAC:
        return None
    if path in _last_used_cache:
        return _last_used_cache[path]
    value = None
    try:
        out = subprocess.run(
            ["mdls", "-raw", "-name", "kMDItemLastUsedDate", path],
            capture_output=True, text=True, timeout=3,
        ).stdout.strip()
        if out and out != "(null)":
            value = calendar.timegm(time.strptime(out[:19], "%Y-%m-%d %H:%M:%S"))
    except Exception:
        value = None
    _last_used_cache[path] = value
    return value


# ----------------------------------------------------------------- main API

def age_text(seconds):
    days = seconds / DAY
    if days >= 730:
        return "%d წელზე მეტია" % int(days // 365)
    if days >= 365:
        return "1 წელზე მეტია"
    months = int(days // 30)
    return "%d თვეა" % months


def hint_for(path, name, is_dir, size, last_used, now=None):
    """Return {"level": ..., "text": ...} or None."""
    now = now or time.time()
    if last_used and last_used < MIN_VALID_TIME:
        last_used = None

    if is_system_path(path):
        return {"level": "system", "text": "სისტემური ფაილები — არ წაშალო"}

    k = key(path)
    rule = EXACT.get(k)
    if rule:
        return {"level": rule[0], "text": rule[1]}

    if is_dir and name in NAMED:
        level, text = NAMED[name]
        return {"level": level, "text": text}

    if IS_WIN and not is_dir and name.lower() in ("pagefile.sys", "hiberfil.sys", "swapfile.sys"):
        text = "ჰიბერნაციის ფაილი — გამოირთვება ბრძანებით `powercfg /h off`" if name.lower() == "hiberfil.sys" \
            else "Windows-ის ვირტუალური მეხსიერება — არ წაშალო"
        return {"level": "system", "text": text}

    parent = os.path.dirname(path)
    if (IS_MAC or IS_WIN) and is_dir and key(parent) in _LEFTOVER_PARENTS and size >= 1024 * 1024:
        APPS.ensure()
        if not APPS.is_installed(name):
            return {"level": "leftover",
                    "text": "დარჩენილი ფაილები — „%s“ ალბათ აღარ არის დაყენებული" % _pretty(name)}

    parent_rule = EXACT.get(key(parent))
    if parent_rule and parent_rule[0] == "safe" and parent.endswith(("Caches", ".cache", "Logs", "Temp")):
        return {"level": "safe", "text": "ქეში — თავისით შეიქმნება"}

    lower = name.lower()
    if not is_dir:
        k = kind_of(name, False)
        if k == "installer":
            if lower.endswith(".ipsw"):
                return {"level": "safe", "text": "iPhone/iPad-ის firmware — საჭიროებისას თავიდან ჩამოიტვირთება"}
            return {"level": "review", "text": "ინსტალერი — პროგრამა თუ დაყენებულია, აღარ გჭირდება"}
        if k == "log" and size >= 50 * 1024 * 1024:
            return {"level": "safe", "text": "დიდი ლოგ-ფაილი"}
        if lower.endswith((".crash", ".dmp", ".hprof")) or lower.startswith("core."):
            return {"level": "safe", "text": "crash-ის ფაილი"}

    if is_dir and lower == "target" and os.path.exists(os.path.join(path, "..", "Cargo.toml")):
        return {"level": "safe", "text": "Rust-ის build ფაილები — `cargo clean`"}

    # Long time no use: only for big things, otherwise it is noise.
    if last_used and size >= 100 * 1024 * 1024:
        age = now - last_used
        if age >= 365 * DAY or (age >= 180 * DAY and lower.endswith(".app")):
            prefix = "არ გაგიხსნია" if lower.endswith(".app") else "არ შეცვლილა"
            return {"level": "unused", "text": "%s %s" % (age_text(age), prefix)}

    return None


def _pretty(name):
    n = name
    for suf in (".savedState", ".plist", ".binarycookies"):
        if n.endswith(suf):
            n = n[: -len(suf)]
    m = re.match(r"^[A-Z0-9]{10}\.(.+)$", n)
    if m:
        n = m.group(1)
    if n.count(".") >= 2:
        n = n.split(".")[-1]
    return n
