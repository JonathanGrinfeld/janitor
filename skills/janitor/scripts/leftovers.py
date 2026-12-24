#!/usr/bin/env python3
"""Janitor: list what appeared on this computer since an agent started working.

It only looks. It never deletes or changes your files, and needs nothing but Python 3.8+.
"""
import argparse
import datetime as dt
import json
import os
import re
import shutil
import site
import stat
import subprocess
import sys
import time
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor

WINDOWS, MAC = os.name == "nt", sys.platform == "darwin"
HOME = os.path.realpath(os.path.expanduser("~"))
JUNCTION = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1)  # a kind of folder link that only Windows has

# Many tools save a file by replacing it, so an edited file can look new. Only a folder is surely new.
NEW, UNSURE, EDITED, OLDER = "new", "new or edited", "edited", "older folder"
EVERYTHING = 99  # deep enough for any folder
MANY = 20  # more things than this are listed as one

# Settings that agents change. New and edited files are listed.
SETTINGS = ["~", "~/.config", "~/.config/git", "~/.config/systemd/user", "~/.ssh", "~/.aws", "~/.kube", "~/.docker",
            "~/Library/LaunchAgents", "%USERPROFILE%/Documents/PowerShell", "%USERPROFILE%/Documents/WindowsPowerShell",
            "%APPDATA%/Microsoft/Windows/Start Menu/Programs/Startup"]
# Where tools, packages, models and caches go. Only new ones are listed.
INSTALLED = ["~/.local/bin", "~/.local/share", "~/.cargo/bin", "~/.rustup/toolchains", "~/go/bin", "~/.dotnet/tools",
             "~/.bun/bin", "~/.deno/bin", "~/.nvm/versions/node", "~/.pyenv/versions", "~/scoop/apps", "~/.cache",
             "~/.cache/ms-playwright", "~/.cache/huggingface/hub", "~/.ollama/models/manifests/registry.ollama.ai/library",
             "~/Library/Caches", "~/Library/Caches/ms-playwright", "~/Library/Application Support", "/Applications", "/opt",
             "/opt/homebrew/Cellar", "/opt/homebrew/Caskroom", "/usr/local/Cellar", "/usr/local/bin", "%APPDATA%",
             "%APPDATA%/npm/node_modules", "%LOCALAPPDATA%", "%LOCALAPPDATA%/Programs", "%LOCALAPPDATA%/ms-playwright",
             "%LOCALAPPDATA%/Microsoft/WinGet/Packages", "%PROGRAMFILES%", "%PROGRAMFILES(X86)%",
             "%PROGRAMDATA%/chocolatey/lib"]
SECRET = re.compile(r"(?i)((?:token|passw(?:or)?d|secret|credential|api[_-]?key|bearer)[\w-]*[\"']?[=: ]+[\"']?)[^\s\"']+"
                    r"|(://[^/\s:@]*:)[^/\s]+(?=@)")
RUNS_SCRIPTS = re.compile(r"(?i)(^|[\\/-])(python|node|ruby|perl|php|java|deno|bun|pwsh|powershell|cmd|\w*sh)[\d.]*(\.exe)?$")

Item = namedtuple("Item", "status time size path note count", defaults=("", 1))
not_checked = []  # every gap is reported, so that "nothing new" can be trusted


def run(*command):
    """The output of a command. Raises RuntimeError with the reason if it fails."""
    try:
        p = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=60, env=dict(os.environ, LC_ALL="C"))
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(str(e))
    if p.returncode:
        raise RuntimeError(p.stderr.decode(errors="replace").strip() or "%s failed" % command[0])
    return p.stdout.decode("utf-8-sig", errors="surrogateescape")


def entries(folder):
    """What is in a folder, as (path, details) pairs."""
    found = []
    try:
        with os.scandir(folder) as listing:
            for entry in listing:
                try:
                    found.append((entry.path, entry.stat(follow_symlinks=False)))
                except FileNotFoundError:
                    pass  # deleted in the meantime
                except OSError as e:
                    not_checked.append("%s: %s" % (entry.path, e.strerror))
    except OSError as e:
        not_checked.append("%s: %s" % (folder, e.strerror))
    return found


def is_link(s):
    return stat.S_ISLNK(s.st_mode) or getattr(s, "st_reparse_tag", 0) == JUNCTION


def is_folder(s):
    return stat.S_ISDIR(s.st_mode) and not is_link(s)


def size(path, s):
    return sum(size(*entry) for entry in entries(path)) if is_folder(s) else s.st_size


def creation_times(found):
    """When each of these was created, or None where the system doesn't say."""
    if hasattr(os.stat_result, "st_birthtime"):  # macOS, and Windows from Python 3.12
        return [s.st_birthtime for _, s in found]
    if WINDOWS:
        return [s.st_ctime for _, s in found]
    times = []
    for i in range(0, len(found), 500):  # Linux knows it too, but only the stat command can read it
        some = found[i:i + 500]
        try:
            lines = run("stat", "-c", "%W", "--", *[path for path, _ in some]).split()
        except RuntimeError:
            lines = []
        known = len(lines) == len(some) and all(line.isdigit() for line in lines)
        times += [int(line) or None for line in lines] if known else [None] * len(some)
    return times


def created(path):
    return creation_times([(path, os.stat(path))])[0]


def status(path, s, born, since):
    """What happened to it since then, or None for nothing."""
    if born is not None and born >= since:
        return NEW if is_folder(s) else UNSURE
    if max(s.st_mtime, s.st_ctime) < since:
        return None
    if born is None and is_folder(s):  # if something in it is older, the folder is older too
        return None if any(inside.st_ctime < since for _, inside in entries(path)) else UNSURE
    if born is None or MAC and born == s.st_mtime:  # on a Mac, unpacking with old dates also sets back the creation time
        return UNSURE
    return None if is_folder(s) else EDITED


def look(found, since, depth, edited=False, note=""):
    """What is new among these and inside the older folders. A new folder counts as one thing."""
    items = []
    # Only something touched since then can be new, which saves asking for most creation times on Linux.
    recent = [(path, s) for path, s in found if WINDOWS or s.st_ctime >= since]
    born = dict(zip((path for path, _ in recent), creation_times(recent)))
    for path, s in found:
        name, shown = os.path.basename(path), path + (os.sep if is_folder(s) else "")
        what = status(path, s, born.get(path, 0), since)
        if what in (NEW, UNSURE) or what == EDITED and edited:
            when = born[path] if what == NEW else max(s.st_mtime, s.st_ctime)
            link = "link to " + os.readlink(path).replace("\\\\?\\", "") if is_link(s) else ""
            items.append(Item(what, when, size(path, s), shown, link or note))
        elif is_folder(s) and name != ".git" and (depth > 1 or name[0] == "@"):  # npm has folders like @types for packages
            if depth > 2 and os.path.lexists(os.path.join(path, ".git")) and repo_of(path) == path:
                items += project(path, since)
                continue
            packages = name in ("node_modules", "site-packages")  # too many files, so only see which packages are new
            inside = by_name(look(entries(path), since, 1 if packages else depth - 1, edited, note))
            items += [together(OLDER, shown, note, inside)] if len(inside) > MANY else inside
    return items


def together(what, path, note, items):
    return Item(what, max(i.time for i in items), sum(i.size or 0 for i in items), path, note, sum(i.count for i in items))


def by_name(items):
    """The same items, but with many of the same name, like __pycache__ folders, as one."""
    names, result = {}, []
    for i in items:
        names.setdefault((i.status, re.search(r"[^\\/]*[\\/]?$", i.path).group(), i.note), []).append(i)
    for (what, name, note), same in names.items():
        if len(same) > MANY:
            where = os.path.commonpath([i.path[:-len(name)] for i in same])
            same = [together(what, os.path.join(where, "...", name), note, same)]
        result += same
    return result


def folders(names):
    """The folders that exist, each of them once."""
    paths = [os.path.expandvars(os.path.expanduser(name)) for name in names if name]
    return list(dict.fromkeys(os.path.realpath(path) for path in paths if os.path.isdir(path)))


def temporary(since):
    items = []
    for folder in folders(["/tmp", "/var/tmp", "%LOCALAPPDATA%/Temp"]
                          + [os.environ.get(name) for name in ("TMPDIR", "TEMP", "TMP")]):
        found = entries(folder)
        if not WINDOWS:  # other people can use the same folder
            found = [(path, s) for path, s in found
                     if s.st_uid == os.getuid() or s.st_uid == 0 and os.access(path, os.R_OK)]
        items += look(found, since, depth=2)
    return items


def settings(since):
    items = []
    for folder in folders(SETTINGS):
        found = [(path, s) for path, s in entries(folder) if not os.path.basename(path).lower().startswith("ntuser.")]
        items += look(found, since, depth=1, edited=True)
    if WINDOWS:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            when = winreg.QueryInfoKey(key)[2] / 10 ** 7 - 11644473600  # Windows counts from the year 1601
        if when >= since:
            items.append(Item(EDITED, when, None, "HKEY_CURRENT_USER\\Environment", "your environment variables"))
    return items


def installed(since):
    node, items = shutil.which("node"), []
    global_packages = [os.path.join(os.path.dirname(os.path.realpath(node)), "..", "lib", "node_modules")] if node else []
    for folder in folders(INSTALLED + global_packages):
        items += look(entries(folder), since, depth=1)
    python = getattr(site, "getsitepackages", list)() + [site.getusersitepackages()]
    for folder in folders(python + ["/var/lib/dpkg/info"]):  # one of these for each Python and each Debian package
        items += look([(path, s) for path, s in entries(folder) if path.endswith((".dist-info", ".list"))], since, depth=1)
    return items


def git(folder, *args):
    # These options keep Git from writing to the repo and from starting a background program.
    return run("git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", folder, *args)


def repo_of(folder):
    """The Git repo that a folder is in. A home folder kept in Git doesn't count: it's far too big to list."""
    try:
        top = os.path.realpath(git(folder, "rev-parse", "--show-toplevel").strip())
    except RuntimeError as e:
        if "not a git repository" not in str(e):
            not_checked.append("Git in %s: %s" % (folder, e))
        return None
    return None if top == HOME else top


def project(folder, since):
    """What is new in a folder. For a Git repo that's everything Git doesn't track, plus branches, stashes and so on."""
    if repo_of(folder) == folder:
        try:
            return repo(folder, since)
        except (RuntimeError, OSError) as e:
            not_checked.append("Git in %s: %s" % (folder, e))
    has_home = (HOME + os.sep).startswith(os.path.join(folder, ""))
    return by_name(look(entries(folder), since, 1 if has_home else EVERYTHING, edited=True))


def repo(top, since):
    items, files = [], {"??": [], "!!": [], "A": []}
    fields = iter(git(top, "status", "--porcelain", "-z", "--ignored", "--untracked-files=normal").split("\0"))
    for field in fields:
        code, path = field[:2], os.path.normpath(os.path.join(top, field[3:]))
        if "R" in code or "C" in code:
            next(fields)  # a renamed file is followed by its old name
        if "A" in code and not os.path.isdir(path):
            code = "A"
        if code in files and os.path.lexists(path):
            files[code].append((path, os.lstat(path)))
        elif code.strip() and os.path.lexists(os.path.join(path, ".git")) and repo_of(path) == path:
            items += project(path, since)  # a submodule with something new in it
    items += by_name(look(files["??"], since, EVERYTHING, True, "untracked")
                     + look(files["!!"], since, EVERYTHING, True, "ignored by Git")
                     + look(files["A"], since, EVERYTHING, True, "added, not committed"))

    for i, line in enumerate(git(top, "stash", "list", "--format=%ct %gs").splitlines()):
        when, _, text = line.partition(" ")
        if int(when) >= since:
            items.append(Item("stash", int(when), None, "stash@{%d}" % i, text))

    common = os.path.realpath(os.path.join(top, git(top, "rev-parse", "--git-common-dir").strip()))
    items += branches(top, common, since)
    if os.path.isdir(os.path.join(common, "worktrees")):
        for worktree in look(entries(os.path.join(common, "worktrees")), since, depth=1):
            with open(os.path.join(worktree.path, "gitdir"), encoding="utf-8") as f:
                where = os.path.normpath(os.path.join(worktree.path, f.read().strip(), ".."))
            items.append(Item("worktree", worktree.time, None, where))
    if (created(common) or 0) < since:  # a new clone has new settings
        config = os.path.join(common, "config")
        items += look([(config, os.lstat(config))], since, depth=1, edited=True)
    if os.path.isdir(os.path.join(common, "hooks")):
        hooks = [(path, s) for path, s in entries(os.path.join(common, "hooks")) if not path.endswith(".sample")]
        items += look(hooks, since, depth=1, edited=True)
    return items


def branches(top, common, since):
    """Branches that were created since then, and branches that were first pushed from here."""
    if os.path.isdir(os.path.join(common, "reftable")):
        not_checked.append("new branches in %s, because of its reftable format" % top)
    existing = set(git(top, "for-each-ref", "--format=%(refname)").splitlines())
    items = []
    for what, base in ("branch", "refs/heads"), ("remote branch", "refs/remotes"):
        logs = os.path.join(common, "logs", *base.split("/"))
        for parent, _, names in os.walk(logs):
            for path in (os.path.join(parent, name) for name in names):
                branch = os.path.relpath(path, logs).replace(os.sep, "/")
                if os.path.getmtime(path) < since or base + "/" + branch not in existing:
                    continue
                with open(path, encoding="utf-8", errors="replace") as f:
                    first = re.match(r"0+ \w+ .*> (\d+) \S+\t?(.*)", f.readline())  # it started from nothing
                when, how = (int(first.group(1)), first.group(2)) if first else (0, "")
                if when < since or how.startswith("clone:") or what == "remote branch" and how != "update by push":
                    continue
                pushed = git(top, "for-each-ref", "--count=1", "--contains", base + "/" + branch, "refs/remotes")
                items.append(Item(what, when, None, branch, "" if pushed else "has commits that are on no remote"))
    return items


def docker(since):
    if not shutil.which("docker"):
        return []

    def inspect(kind):
        ids = list(dict.fromkeys(run("docker", kind, "ls", "-q", *["--all"] * (kind == "container")).split()))
        with ThreadPoolExecutor() as pool:  # Docker takes its time for each image
            parts = pool.map(lambda i: json.loads(run("docker", kind, "inspect", *ids[i::8])), range(min(8, len(ids))))
            return [thing for part in parts for thing in part]

    def moment(text):
        date, zone = re.match(r"([\d-]+T[\d:]+)(?:\.\d+)?(Z|[+-][\d:]+)", text or "0001-01-01T00:00:00Z").groups()
        return dt.datetime.fromisoformat(date + zone.replace("Z", "+00:00")).timestamp()

    with ThreadPoolExecutor() as pool:
        containers, images, volumes, networks = pool.map(inspect, ("container", "image", "volume", "network"))
    items, unknown = [], []
    for c in containers:
        about = "%s, %s" % (c["Config"]["Image"], c["State"]["Status"])
        items.append(Item("container", moment(c["Created"]), None, c["Name"].lstrip("/"), about))
    for i in images:
        name = ", ".join(i.get("RepoTags") or []) or i["Id"]
        built, tagged = moment(i.get("Created")), moment((i.get("Metadata") or {}).get("LastTagTime"))
        if tagged < 0 and built < since:
            unknown.append(name)
        items.append(Item("image", max(built, tagged), i.get("Size"), name))
    items += [Item("volume", moment(v.get("CreatedAt")), None, v["Name"]) for v in volumes]
    items += [Item("network", moment(n["Created"]), None, n["Name"]) for n in networks
              if n["Name"] not in ("bridge", "host", "none")]
    if unknown:
        not_checked.append("when these Docker images were pulled: " + ", ".join(unknown))
    return [item for item in items if item.time >= since]


def processes(since):
    """This user's programs that started since then, except the ones that this script runs in."""
    found = {}
    if WINDOWS:
        for p in json.loads(run("powershell", "-NoProfile", "-Command",
                                "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-CimInstance Win32_Process | "
                                "Where-Object CreationDate | Select-Object ProcessId, ParentProcessId, Name, CommandLine, "
                                "@{n='Start'; e={([DateTimeOffset]$_.CreationDate).ToUnixTimeSeconds()}} | ConvertTo-Json -Compress")):
            found[p["ProcessId"]] = p["ParentProcessId"], p["Start"], p["Name"], p["CommandLine"]
    else:
        listing = run("ps", "-A", "-o", "pid=", "-o", "ppid=", "-o", "user=", "-o", "etime=", "-o", "args=")
        now = time.time() + 2  # ps counts whole seconds, up to 2 too many
        rows = [(line.split(None, 4) + [""])[:5] for line in listing.splitlines()]
        me = next(user for pid, _, user, _, _ in rows if int(pid) == os.getpid())
        for pid, parent, user, elapsed, command in rows:
            days, _, clock = elapsed.rpartition("-")
            seconds = sum(int(n) * 60 ** i for i, n in enumerate(reversed(clock.split(":")))) + int(days or 0) * 86400
            found[int(pid)] = int(parent), now - seconds, command.split(" ")[0], command if user == me else None

    own, pid = set(), os.getpid()
    while pid in found and pid not in own:
        own.add(pid)
        pid = found[pid][0]
    items = []
    for pid, (parent, start, name, command) in found.items():
        if start < since or not command or pid in own or parent == os.getpid():
            continue
        same = parent in found and found[parent][2] == name and parent not in own
        if same and (found[parent][1] >= since or not RUNS_SCRIPTS.search(name)) or name in ("conhost.exe", "OpenConsole.exe"):
            continue  # part of another program, like the tabs of a browser
        items.append(Item("process", start, None, "PID %d" % pid, SECRET.sub(r"\1\2***", command)[:200]))
    return items


def parse_since(text):
    age, path = re.fullmatch(r"(\d+(?:\.\d+)?)([mhd])", text), os.path.expanduser(text)
    if age:
        moment = time.time() - float(age.group(1)) * {"m": 60, "h": 3600, "d": 86400}[age.group(2)]
    elif os.path.exists(path):
        moment = created(path)
        if moment is None:
            raise argparse.ArgumentTypeError("this system doesn't say when %s was created, so give a time" % text)
    else:
        try:
            moment = dt.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
        except ValueError:
            raise argparse.ArgumentTypeError("%r is not an age (3h), a time (2026-12-23T18:00) or an existing path" % text)
    if moment > time.time() + 1:  # the clock can lag a bit behind the file system
        raise argparse.ArgumentTypeError("%s is in the future" % text)
    return int(moment)  # Linux gives creation times in whole seconds


def human(n):
    for unit in "bytes", "KB", "MB":
        if n < 999.5:
            return "%.3g %s" % (n, unit)
        n /= 1024
    return "%.3g GB" % n


def section(title, find, *args):
    try:
        items = find(*args)
    except Exception as e:
        not_checked.append("%s: %s" % (title, str(e).split("\n")[0] or type(e).__name__))
        return
    print("\n%s%s" % (title, "" if items else ": nothing new"))
    for i in sorted(set(items), key=lambda i: (i.time, i.path)):
        count = "" if i.count == 1 else "%d new or edited things in it" % i.count if i.status == OLDER else "%d of them" % i.count
        notes = ", ".join(filter(None, (i.note, count)))
        print("  %-13s  %s  %10s  %s%s" % (i.status, time.strftime("%m-%d %H:%M", time.localtime(i.time)),
                                           "" if i.size is None else human(i.size), i.path, "  (%s)" % notes if notes else ""))


def main():
    ap = argparse.ArgumentParser(description="List what appeared on this computer since an agent started working. Deletes nothing.")
    ap.add_argument("folders", nargs="*", default=["."], help="the folders you worked in (default: the current one)")
    ap.add_argument("--since", required=True, type=parse_since, metavar="WHEN",
                    help="when the work started: an age (3h), a time (2026-12-23T18:00), or a file or folder that was created then")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

    print("Since %s. New doesn't mean yours: find the command that made something before you delete it."
          % time.strftime("%Y-%m-%d %H:%M", time.localtime(a.since)))
    for name in a.folders:
        if not os.path.isdir(name):
            not_checked.append("%s: no such folder" % name)
    for folder in folders([repo_of(folder) or folder for folder in folders(a.folders)]):
        if folder != HOME:  # that one is listed with the settings
            itself = ", which is new itself" if (created(folder) or 0) >= a.since else ""
            section("Folder " + folder + itself, project, folder, a.since)
    section("Temporary files", temporary, a.since)
    section("Home folder and settings", settings, a.since)
    section("Installed tools and caches", installed, a.since)
    section("Docker", docker, a.since)
    section("Running programs", processes, a.since)
    if not_checked:
        print("\nNot checked")
        for gap in dict.fromkeys(not_checked):
            print("  " + gap)


if __name__ == "__main__":
    main()
