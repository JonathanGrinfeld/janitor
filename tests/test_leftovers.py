"""Needs only Python and git: python3 -m unittest discover tests"""
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "janitor", "scripts")
sys.path.insert(0, SCRIPTS)
import leftovers  # noqa: E402

SLEEP = [sys.executable, "-c", "import time; time.sleep(100)"]


def write(*path, text="x"):
    path = os.path.join(*path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        f.write(text)
    return path


def link(target, path):
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(target, path)
    else:
        os.symlink(target, path)


def snapshot(folder):
    found = {}
    for parent, names, files in os.walk(folder):
        for path in [os.path.join(parent, name) for name in names + files]:
            s = os.lstat(path)
            found[path] = s.st_mtime_ns, s.st_ctime_ns, s.st_size, s.st_mode
    return found


class ComputerTest(unittest.TestCase):
    """A made-up computer with old and new things on it. The script looks at it once."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        # One folder deeper than needed, because the script also looks into the real temporary folder.
        cls.base = base = os.path.join(os.path.realpath(folder.name), "computer")
        cls.home, cls.temp, cls.repo, cls.plain = (os.path.join(base, name) for name in ("home", "temp", "repo", "plain"))
        roaming, local = (os.path.join(cls.home, "AppData", name) for name in ("Roaming", "Local"))
        for path in roaming, local, cls.temp, cls.repo:
            os.makedirs(path)
        cls.env = dict(os.environ, HOME=cls.home, USERPROFILE=cls.home, TEMP=cls.temp, TMP=cls.temp, TMPDIR=cls.temp,
                       APPDATA=roaming, LOCALAPPDATA=local, GIT_CONFIG_NOSYSTEM="1", DOCKER_HOST="tcp://127.0.0.1:1")
        started = time.time()
        cls.old_process = cls.start()
        cls.make_old_things()
        time.sleep(max(1.1, started + 4.5 - time.time()))  # some systems count in whole seconds
        since = dt.datetime.now().isoformat()
        cls.make_new_things()

        before = snapshot(base)
        p = subprocess.run([sys.executable, os.path.join(SCRIPTS, "leftovers.py"), "--since", since, cls.repo, cls.plain,
                            os.path.join(base, "missing")], cwd=base, env=cls.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        cls.changed = {os.path.relpath(path, base) for path, _ in before.items() ^ snapshot(base).items()}
        cls.output, cls.errors = p.stdout.decode("utf-8"), p.stderr.decode()

    @classmethod
    def start(cls, *args):
        process = subprocess.Popen(SLEEP + list(args))
        cls.addClassCleanup(process.wait)
        cls.addClassCleanup(process.kill)
        return process

    @classmethod
    def git(cls, *args, folder=None):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "protocol.file.allow=always", *args],
                       cwd=folder or cls.repo, env=cls.env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @classmethod
    def new_repo(cls, *path):
        folder = os.path.join(*path)
        write(folder, "README.md")
        cls.git("init", "-q", folder=folder)
        cls.git("checkout", "-q", "-b", "main", folder=folder)
        cls.git("add", ".", folder=folder)
        cls.git("commit", "-q", "-m", "first", folder=folder)

    @classmethod
    def make_old_things(cls):
        for path in ".bashrc", ".cache/old/file":
            write(cls.home, path)
        for path in "old.txt", "earlier/old.txt":
            write(cls.temp, path)
        write(cls.base, "elsewhere", "big", text="x" * 5000)

        write(cls.repo, ".gitignore", text=".env\ncache/\nmany/\nbuild/\n__pycache__/\nnode_modules/\n.venv/\n")
        for i in range(25):
            write(cls.repo, "src", "p%d" % i, "code.py")
        cls.new_repo(cls.repo)
        cls.new_repo(cls.base, "library")
        cls.git("submodule", "add", "-q", os.path.join(cls.base, "library"), "sub")
        cls.git("commit", "-q", "-m", "second")
        cls.git("init", "-q", "--bare", os.path.join(cls.base, "hub.git"))
        cls.git("remote", "add", "origin", os.path.join(cls.base, "hub.git"))
        cls.git("push", "-q", "origin", "main")
        cls.git("branch", "old-branch")
        write(cls.repo, "README.md", text="old stash")
        cls.git("stash", "push", "-q", "-m", "old-stash")
        for path in ("notes.txt", ".env", "cache/old.bin", "many/old", "node_modules/@types/old/file", "node_modules/old/file",
                     ".venv/lib/site-packages/old-1.0.dist-info/file"):
            write(cls.repo, path)

        write(cls.plain, "old.txt")
        write(cls.plain, "src", "old.py")
        cls.new_repo(cls.plain, "inner")

    @classmethod
    def make_new_things(cls):
        for path in ".bashrc", ".newrc", ".cache/new/file", ".cache/old/file2":
            write(cls.home, path)
        for path in "new.txt", "new folder/file", "earlier/new.txt", "שלום.txt":
            write(cls.temp, path)
        link(os.path.join(cls.base, "elsewhere"), os.path.join(cls.temp, "link"))
        for path in write(cls.temp, "unpacked.txt"), write(cls.temp, "unpacked", "file"), os.path.join(cls.temp, "unpacked"):
            os.utime(path, (10 ** 9, 10 ** 9))

        for path in ("debug.py", "staged.py", ".env", "cache/new.bin", "build/a", "build/b/c", "node_modules/@types/new/file", "node_modules/new/file",
                     ".venv/lib/site-packages/new-1.0.dist-info/file", "sub/left.txt"):
            write(cls.repo, path)
        os.replace(write(cls.repo, "notes.txt.tmp"), os.path.join(cls.repo, "notes.txt"))  # how many tools save an edited file
        for i in range(25):
            write(cls.repo, "src", "p%d" % i, "__pycache__", "code.pyc")
            write(cls.repo, "many", "new%d" % i)

        other = os.path.join(cls.base, "colleague")
        cls.git("clone", "-q", "-b", "main", os.path.join(cls.base, "hub.git"), other)
        cls.git("push", "-q", "origin", "main:theirs", folder=other)
        cls.git("fetch", "-q", "origin")
        write(cls.repo, "README.md", text="new stash")
        cls.git("stash", "push", "-q", "-m", "new-stash")
        cls.git("branch", "new-branch")
        cls.git("push", "-q", "origin", "new-branch")
        cls.git("commit", "-q", "--allow-empty", "-m", "third")
        cls.git("push", "-q", "origin", "main")
        cls.git("worktree", "add", "-q", "-b", "tree-branch", os.path.join(cls.base, "tree"))
        cls.git("commit", "-q", "--allow-empty", "-m", "unpushed", folder=os.path.join(cls.base, "tree"))
        cls.git("config", "some.setting", "changed")
        write(cls.repo, ".git", "hooks", "pre-commit")

        cls.git("add", "staged.py")

        write(cls.plain, "new.txt")
        write(cls.plain, "src", "new.py")
        write(cls.plain, "inner", "left.txt")
        cls.new_process = cls.start("--token", "hunter2")

    def line(self, *path):
        """The line about this path, or an empty text."""
        lines = [line.strip() for line in self.output.splitlines()
                 if re.search(r"  " + re.escape(os.path.join(*path)) + r"[\\/]?(  \(.*)?$", line)]
        self.assertLessEqual(len(lines), 1, lines)
        return lines[0] if lines else ""

    def assertListed(self, what, *path):
        self.assertTrue(self.line(*path), "%s is missing in:\n%s%s" % (path[-1], self.output, self.errors))
        self.assertRegex(self.line(*path), "^%s  " % what)

    def test_it_changes_nothing(self):
        self.assertEqual(self.errors, "")
        # Windows PowerShell keeps a cache in AppData, and writes a file to the temporary folder that it deletes again.
        self.assertEqual([path for path in self.changed if path != "temp" and "AppData" not in path], [])

    def test_new_files_and_folders(self):
        folder = "new" if leftovers.created(self.base) else "new or edited"  # some Linux systems don't know when it was created
        self.assertListed("new or edited", self.repo, "debug.py")
        self.assertIn("(untracked)", self.line(self.repo, "debug.py"))
        self.assertListed("new or edited", self.repo, "staged.py")
        self.assertListed("new or edited", self.repo, "cache", "new.bin")
        self.assertListed("new or edited", self.repo, "sub", "left.txt")
        self.assertListed(folder, self.repo, "build")
        self.assertIn(" 2 bytes ", self.line(self.repo, "build"))
        self.assertListed(folder, self.repo, "node_modules", "new")
        self.assertListed(folder, self.repo, "node_modules", "@types", "new")
        self.assertListed(folder, self.repo, ".venv", "lib", "site-packages", "new-1.0.dist-info")
        self.assertListed("new or edited", self.plain, "new.txt")
        self.assertListed("new or edited", self.plain, "src", "new.py")
        self.assertListed("new or edited", self.plain, "inner", "left.txt")
        self.assertListed("new or edited", self.temp, "new.txt")
        self.assertListed("new or edited", self.temp, "earlier", "new.txt")
        self.assertListed("new or edited", self.temp, "שלום.txt")
        self.assertListed(folder, self.temp, "new folder")
        self.assertListed("new or edited", self.home, ".newrc")
        self.assertListed(folder, self.home, ".cache", "new")

    def test_an_edited_file_is_never_called_new(self):
        for path in (self.repo, "notes.txt"), (self.repo, ".env"), (self.home, ".bashrc"):
            self.assertListed("(new or )?edited", *path)

    def test_unpacked_things_with_old_dates(self):
        self.assertListed("new or edited", self.temp, "unpacked.txt")
        self.assertListed("new( or edited)?", self.temp, "unpacked")

    def test_a_link_counts_without_its_target(self):
        self.assertListed("new or edited", self.temp, "link")
        self.assertIn("link to " + os.path.join(self.base, "elsewhere"), self.line(self.temp, "link"))
        self.assertNotIn("KB", self.line(self.temp, "link"))

    def test_many_things_become_one_line(self):
        self.assertListed("older folder", self.repo, "many")
        self.assertIn("25 new or edited things in it", self.line(self.repo, "many"))
        self.assertIn("25 of them", self.line(self.repo, "src", "...", "__pycache__"))
        self.assertEqual(self.output.count("__pycache__"), 1)

    def test_old_things_are_not_listed(self):
        self.assertNotRegex(self.output, r"[\\/]old")
        self.assertNotIn("old-", self.output)
        self.assertNotIn("PID %d " % self.old_process.pid, self.output)

    def test_git(self):
        self.assertListed("stash", "stash@{0}")
        self.assertIn("new-stash", self.line("stash@{0}"))
        self.assertListed("branch", "new-branch")
        self.assertNotIn("no remote", self.line("new-branch"))
        self.assertIn("has commits that are on no remote", self.line("tree-branch"))
        self.assertListed("remote branch", "origin/new-branch")
        self.assertListed("worktree", self.base, "tree")
        self.assertListed("(new or )?edited", self.repo, ".git", "config")
        self.assertListed("new or edited", self.repo, ".git", "hooks", "pre-commit")
        for branch in "main", "origin/main", "origin/theirs":  # not created here
            self.assertEqual(self.line(branch), "")

    def test_running_programs(self):
        line = next(line for line in self.output.splitlines() if "PID %d " % self.new_process.pid in line)
        self.assertIn("--token ***", line)
        self.assertNotIn("hunter2", self.output)

    def test_gaps_are_reported(self):
        self.assertIn("missing: no such folder", self.output.partition("Not checked")[2])


class GapTest(unittest.TestCase):
    @unittest.skipIf(os.name == "nt" or os.getuid() == 0, "needs a folder that this user may not enter")
    def test_a_folder_without_permission_is_a_gap(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(leftovers, "not_checked", []) as gaps:
            write(folder, "file")
            os.chmod(folder, 0o400)
            leftovers.entries(folder)
            os.chmod(folder, 0o700)
            self.assertIn("Permission denied", gaps[0])

    @unittest.skipIf(os.name == "nt", "uses made-up output of ps")
    def test_a_new_worker_of_an_old_program(self):
        me = os.getpid()
        rows = [(me, 1, "00:01", "me"), (900001, 1, "09:00:00", "python3 boss.py"), (900002, 900001, "00:01", "python3 worker.py"),
                (900003, 1, "09:00:00", "/opt/browser"), (900004, 900003, "00:01", "/opt/browser --tab")]
        with mock.patch.object(leftovers, "run", return_value="\n".join("%d %d dana %s %s" % row for row in rows)):
            found = leftovers.processes(time.time() - 60)
        self.assertEqual([i.note for i in found], ["python3 worker.py"])


class DockerTest(unittest.TestCase):
    NEW, OLD, NEVER = "2026-12-23T18:00:00.123456789+02:00", "2020-01-01T00:00:00Z", "0001-01-01T00:00:00Z"

    def setUp(self):
        self.gaps = []
        for patch in mock.patch.object(leftovers, "not_checked", self.gaps), mock.patch("shutil.which", return_value="docker"):
            patch.start()
            self.addCleanup(patch.stop)

    def test_new_things(self):
        def image(name, built, tagged):
            return {"Id": "sha256:" + name, "RepoTags": [name] if name else None, "Created": built, "Size": 5, "Metadata": {"LastTagTime": tagged}}

        def container(name, created):
            return {"Name": "/" + name, "Created": created, "Config": {"Image": "app"}, "State": {"Status": "running"}}
        things = {
            "container": [container("new-container", self.NEW), container("old-container", self.OLD)],
            "image": [image("pulled", self.OLD, self.NEW), image("built", self.NEW, self.NEVER), image("old", self.OLD, self.OLD),
                      image("unknown", self.OLD, self.NEVER), image("", None, self.NEVER)],
            "volume": [{"Name": "new-volume", "CreatedAt": self.NEW}, {"Name": "old-volume", "CreatedAt": self.OLD}],
            "network": [{"Name": "new-network", "Created": self.NEW}, {"Name": "bridge", "Created": self.NEW}]}

        def run(docker, kind, verb, *args):
            if verb == "ls":
                return "\n".join(str(i) for i in range(len(things[kind])))
            return json.dumps([things[kind][int(i)] for i in args])
        with mock.patch.object(leftovers, "run", run):
            found = leftovers.docker(leftovers.parse_since("2026-12-23T15:59+00:00"))
            later = leftovers.docker(leftovers.parse_since("2026-12-23T16:01+00:00"))
        self.assertEqual(sorted(i.path for i in found), ["built", "new-container", "new-network", "new-volume", "pulled"])
        self.assertEqual(later, [])
        self.assertIn("pulled: unknown, sha256:", self.gaps[0])

    def test_a_docker_that_does_not_answer_is_a_gap(self):
        with mock.patch.object(leftovers, "run", side_effect=RuntimeError("Cannot connect\nmore")):
            leftovers.section("Docker", leftovers.docker, 0)
        self.assertEqual(self.gaps, ["Docker: Cannot connect"])


class SinceTest(unittest.TestCase):
    def test_ages_times_and_paths(self):
        self.assertAlmostEqual(leftovers.parse_since("90m"), time.time() - 5400, delta=2)
        self.assertAlmostEqual(leftovers.parse_since("1.5h"), time.time() - 5400, delta=2)
        self.assertEqual(leftovers.parse_since("2026-01-01T00:00:00Z"), 1767225600)
        self.assertEqual(leftovers.parse_since("2026-01-01T02:00+02:00"), 1767225600)
        with tempfile.TemporaryDirectory() as folder:
            if leftovers.created(folder):
                self.assertAlmostEqual(leftovers.parse_since(folder), time.time(), delta=2)

    def test_mistakes(self):
        for text in "yesterday", "3", "2999-01-01":
            with self.assertRaises(leftovers.argparse.ArgumentTypeError):
                leftovers.parse_since(text)


if __name__ == "__main__":
    unittest.main()
