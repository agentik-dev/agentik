"""Hermetic multi-host suite control-plane tests for `agentik-harness` (`design/45`)."""

import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentik_harness import VERSION
from agentik_harness.cli import main as cli_main
from agentik_suite.plan import resolve_hosts
from tests._timing import scaled

REPO_ROOT = Path(__file__).resolve().parents[1]
SETUP_SH = REPO_ROOT / "setup"
LAUNCHER_SH = REPO_ROOT / "plugin" / "bin" / "agentik-harness"
DOOR_SH = REPO_ROOT / "plugin" / "bin" / "agentik"
SYSTEM_PATH = "/usr/bin:/bin"

CLAUDE_STUB = r'''#!/usr/bin/python3
import json, os, sys
home = os.environ["HOME"]
args = sys.argv[1:]
with open(os.path.join(home, "claude_calls.log"), "a", encoding="utf-8") as fh:
    fh.write(" ".join(args) + "\n")
pdir = os.path.join(home, ".claude", "plugins")
os.makedirs(pdir, exist_ok=True)
mk_path = os.path.join(pdir, "known_marketplaces.json")
ip_path = os.path.join(pdir, "installed_plugins.json")

if args[:3] == ["plugin", "marketplace", "add"] and len(args) == 4:
    mk = json.load(open(mk_path, encoding="utf-8")) if os.path.isfile(mk_path) else {}
    loc = os.path.join(pdir, "marketplaces", "agentik")
    os.makedirs(os.path.join(loc, ".claude-plugin"), exist_ok=True)
    with open(os.path.join(loc, ".claude-plugin", "marketplace.json"), "w", encoding="utf-8") as mf:
        json.dump({
            "name": "agentik",
            "plugins": [
                {"name": "session", "description": "Session budget and gate.", "source": "./plugins/session"},
                {"name": "decisions", "description": "Decision ledger.", "source": "./plugins/decisions"},
                {"name": "agents", "description": "Subagent router.", "source": "./plugins/agents"},
                {"name": "suite", "description": "Compatibility suite plugin.", "source": "./plugins/suite"},
            ],
        }, mf)
    mk["agentik"] = {"source": {"source": "github", "repo": args[3]}, "installLocation": loc}
    with open(mk_path, "w", encoding="utf-8") as fh:
        json.dump(mk, fh)
    sys.exit(0)

if args[:3] == ["plugin", "marketplace", "update"] and len(args) == 4:
    sys.exit(0)

if args[:3] == ["plugin", "marketplace", "remove"] and len(args) == 4:
    if os.path.isfile(mk_path):
        mk = json.load(open(mk_path, encoding="utf-8"))
        mk.pop(args[3], None)
        json.dump(mk, open(mk_path, "w", encoding="utf-8"))
    loc = os.path.join(pdir, "marketplaces", args[3])
    if os.path.isdir(loc):
        import shutil
        shutil.rmtree(loc)
    sys.exit(0)

if args[:2] in (["plugin", "install"], ["plugin", "update"]) and len(args) == 3:
    pid = args[2]
    name, _, market = pid.partition("@")
    ver_map = {}
    vfile = os.path.join(home, "versions.json")
    if os.path.isfile(vfile):
        ver_map = json.load(open(vfile, encoding="utf-8"))
    ver = ver_map.get(pid, "1.0.0")
    root = os.path.join(pdir, "cache", market, name, ver)
    os.makedirs(os.path.join(root, ".claude-plugin"), exist_ok=True)
    os.makedirs(os.path.join(root, "bin"), exist_ok=True)
    with open(os.path.join(root, ".claude-plugin", "plugin.json"), "w", encoding="utf-8") as pf:
        json.dump({"name": name, "version": ver}, pf)
    exe = os.path.join(root, "bin", "agentik-" + name)
    with open(exe, "w", encoding="utf-8") as ef:
        ef.write(
            "#!/usr/bin/python3\n"
            "import os, shlex, sys\n"
            "home = os.environ['HOME']\n"
            "name, ver = %r, %r\n"
            "if sys.argv[1:2] == ['install-cli']:\n"
            "    bdir = os.path.join(home, '.local', 'bin')\n"
            "    sdir = os.path.join(home, '.local', 'share', 'agentik-' + name, 'a' * 40)\n"
            "    os.makedirs(bdir, exist_ok=True)\n"
            "    os.makedirs(sdir, exist_ok=True)\n"
            "    open(os.path.join(sdir, 'agentik-' + name), 'w').write('# runner\\n')\n"
            "    body = (\n"
            "        '#!/bin/sh\\n'\n"
            "        '# agentik-' + name + ' launcher, written by `agentik-' + name + ' install-cli` (hq design/04 §2, §3).\\n'\n"
            "        'VERSION=' + shlex.quote(ver) + '\\n'\n"
            "        'TREE=' + shlex.quote(sdir) + '\\n'\n"
            "        '[ -f \"$TREE/agentik-' + name + '\" ] || exit 3\\n'\n"
            "        'if [ \"$1\" = describe ]; then\\n'\n"
            "        '  printf \\x27{\"schema\":\"agentik.describe/1\",\"ok\":true,\"tool\":\"' + name + '\",'\n"
            "        '\"version\":\"' + ver + '\",\"summary\":\"Stub tool.\",\"repo\":\"agentik-dev/agentik-' + name + '\",'\n"
            "        '\"plugin\":\"' + name + '@agentik\",\"needs\":[],\"verbs\":[{\"name\":\"doctor\",\"summary\":\"Check.\",\"top\":false}],'\n"
            "        '\"reads\":[{\"kind\":\"doctor\",\"name\":\"doctor\",\"argv\":[\"doctor\",\"--json\"]}]}\\\\n\\x27\\n'\n"
            "        '  exit 0\\n'\n"
            "        'fi\\n'\n"
            "        'if [ \"$1\" = doctor ]; then\\n'\n"
            "        '  printf \\x27{\"schema\":\"agentik.doctor/1\",\"ok\":true,\"tool\":\"' + name + '\",'\n"
            "        '\"failed\":0,\"warned\":0,\"checks\":[{\"name\":\"stub\",\"status\":\"ok\",\"detail\":\"ready\",\"remedy\":null}]}\\\\n\\x27\\n'\n"
            "        '  exit 0\\n'\n"
            "        'fi\\n'\n"
            "        'exit 0\\n'\n"
            "    )\n"
            "    dst = os.path.join(bdir, 'agentik-' + name)\n"
            "    open(dst, 'w').write(body)\n"
            "    os.chmod(dst, 0o755)\n"
            "    sys.exit(0)\n"
            "sys.exit(0)\n" % (name, ver)
        )
    os.chmod(exe, 0o755)
    ip = json.load(open(ip_path, encoding="utf-8")) if os.path.isfile(ip_path) else {"version": 2, "plugins": {}}
    ip.setdefault("plugins", {})[pid] = [{"scope": "user", "version": ver, "installPath": root}]
    with open(ip_path, "w", encoding="utf-8") as fh:
        json.dump(ip, fh)
    sys.exit(0)

if args[:2] == ["plugin", "uninstall"] and len(args) >= 3:
    pid = args[2]
    if os.path.isfile(ip_path):
        ip = json.load(open(ip_path, encoding="utf-8"))
        ip.get("plugins", {}).pop(pid, None)
        json.dump(ip, open(ip_path, "w", encoding="utf-8"))
    sys.exit(0)

sys.exit(2)
'''


class SuitePlaneBase(unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hs1-plane-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.stubs = os.path.join(self.tmp, "stubs")
        self.cache = os.path.join(self.tmp, "cache")
        self.state = os.path.join(self.tmp, "state")
        self.config = os.path.join(self.tmp, "config")
        self.work = os.path.join(self.tmp, "work")
        for d in (self.home, self.stubs, self.cache, self.state, self.config, self.work):
            os.makedirs(d, exist_ok=True)
        git_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        subprocess.run(["git", "-C", self.work, "init", "-q"], env=git_env, check=True)

    @property
    def bindir(self):
        return os.path.join(self.home, ".local", "bin")

    def make_stub(self, name, body="#!/bin/sh\nexit 0\n", folder=None):
        target = os.path.join(folder or self.stubs, name)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(body)
        os.chmod(target, 0o755)
        return target

    def observer_receipt(self):
        """The receipt uv writes beside an observer it placed from GitHub (hq ADR 163)."""
        path = os.path.join(self.home, ".local", "share", "uv", "tools", "agentik-observer", "uv-receipt.toml")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write('[tool]\nrequirements = [{ name = "agentik-observer", '
                     'git = "https://github.com/agentik-dev/agentik-observer.git" }]\n')

    def plugin_copy(self):
        """The launcher of a copy of plugin/ in the temp folder, which is no git checkout: run from
        the repo's own plugin/, an update records the checkout and its sibling agentik-observer."""
        dest = os.path.join(self.tmp, "plugin")
        if not os.path.isdir(dest):
            shutil.copytree(str(REPO_ROOT / "plugin"), dest, ignore=shutil.ignore_patterns("__pycache__"))
        return os.path.join(dest, "bin", "agentik-harness")

    def make_env(self, include_bindir=True, **extra):
        parts = ([self.bindir] if include_bindir else []) + [self.stubs, SYSTEM_PATH]
        env = {
            "HOME": self.home,
            "PATH": ":".join(parts),
            "XDG_CACHE_HOME": self.cache,
            "XDG_STATE_HOME": self.state,
            "XDG_CONFIG_HOME": self.config,
            "AGENTIK_SKIP_SOURCE_PULL": "1",
        }
        env.update(extra)
        return env

    def run_exec(self, exe, *args, cwd=None, **env_extra):
        proc = subprocess.run(
            [str(exe), *args],
            cwd=cwd or self.work,
            env=self.make_env(**env_extra),
            capture_output=True,
            text=True,
            timeout=scaled(60),
        )
        return proc.returncode, proc.stdout, proc.stderr

    def run_inproc(self, *args, **env_extra):
        out, err = io.StringIO(), io.StringIO()
        rc = cli_main(list(args), out=out, err=err, env=self.make_env(**env_extra))
        return rc, out.getvalue(), err.getvalue()


class InstallCliTest(SuitePlaneBase):
    """The shared launcher and the tool can have different install outcomes."""

    def setUp(self):
        super().setUp()
        self.prefix = Path(self.home, "test prefix")
        self.door = self.prefix / "bin" / DOOR_SH.name
        self.tool = self.prefix / "bin" / LAUNCHER_SH.name
        self.placed = f"Placed ~/test prefix/bin/{self.tool.name} {VERSION}"
        self.make_stub("ps", '#!/bin/sh\necho "1 ps AGENTIK_PRUNE_PROBE=$AGENTIK_PRUNE_PROBE"\n')

    def install(self, *args, on_path=False):
        path = [self.stubs, SYSTEM_PATH]
        if on_path:
            path.insert(0, str(self.tool.parent))
        code, out, err = self.run_exec(self.plugin_copy(), "install-cli", "--prefix", str(self.prefix),
                                       *args, PATH=os.pathsep.join(path), AGENTIK_PYTHON=sys.executable)
        hint = ('next: add export PATH="%s:$PATH" to your shell profile, then open a new terminal.\n'
                % self.tool.parent)
        silent = on_path or "--json" in args or "--quiet" in args
        self.assertEqual((code, err), (0, "" if silent else hint), out)
        return json.loads(out) if "--json" in args else out.splitlines()

    def test_placed_then_kept_on_repeat_and_over_a_newer_version(self):
        self.assertEqual(self.install(), [self.placed + " and ~/test prefix/bin/agentik."])
        self.assertEqual(self.door.read_bytes(), DOOR_SH.read_bytes())
        for version in ("equal", "newer"):
            with self.subTest(version=version):
                if version == "newer":
                    self.door.write_bytes(b"#!/bin/sh\nVERSION=99.0.0\n")
                data = self.door.read_bytes()
                inode = self.door.stat().st_ino
                self.assertEqual(self.install(on_path=True), [
                    self.placed + ".",
                    "The agentik command ~/test prefix/bin/agentik is current or newer, so it stays as it is.",
                ])
                self.assertEqual((self.door.stat().st_ino, self.door.read_bytes()), (inode, data))

    def test_link_stays_once_alongside_a_real_prune(self):
        target = Path(self.tmp, "target")
        target.write_bytes(b"untouched")
        self.door.parent.mkdir(parents=True)
        self.door.symlink_to(target)
        share = self.prefix / "share" / self.tool.name
        for i in range(3):
            tree = share / str(i)
            tree.mkdir(parents=True)
            os.utime(tree, (100 + i, 100 + i))
        self.assertEqual(self.install(), [
            self.placed + ".",
            "The agentik command ~/test prefix/bin/agentik is a link, so it stays as it is.",
            "prune-trees: removed 1, kept 3 (0 live, the newest 3)",
        ])
        self.assertFalse((share / "0").exists())
        self.assertEqual((os.readlink(self.door), target.read_bytes()), (str(target), b"untouched"))
        self.assertIn(f"\nVERSION={VERSION}\n", self.tool.read_text())

    def test_unversioned_launcher_stays_once_and_json_keeps_its_schema(self):
        self.door.parent.mkdir(parents=True)
        self.door.write_bytes(b"unknown")
        inode = self.door.stat().st_ino
        self.assertEqual(self.install(), [
            self.placed + ".",
            "The agentik command ~/test prefix/bin/agentik holds no version to compare, so it stays.",
        ])
        self.assertEqual(self.install("--quiet"), [
            self.placed + ".",
            "The agentik command ~/test prefix/bin/agentik holds no version to compare, so it stays.",
        ])
        obj = self.install("--json")
        self.assertEqual(Path(obj["tree"]).parent, self.prefix / "share" / self.tool.name)
        self.assertTrue(Path(obj["tree"]).is_dir())
        self.assertEqual(obj, {
            "schema": "agentik.install-cli/1", "ok": True, "launcher": str(self.tool),
            "version": VERSION, "tree": obj["tree"], "on_path": False, "dry_run": False,
            "door": str(self.door), "door_fate": "unversioned",
        })
        self.assertEqual((self.door.stat().st_ino, self.door.read_bytes()), (inode, b"unknown"))

    def test_newer_tool_keeps_both_paths_untouched(self):
        self.install()
        newer = self.tool.read_text().replace(f"\nVERSION={VERSION}\n", "\nVERSION=99.0.0\n")
        self.tool.write_text(newer)
        self.door.unlink()
        self.assertEqual(self.install(on_path=True), [
            f"Left ~/test prefix/bin/{self.tool.name} at 99.0.0, newer than this command's {VERSION}; "
            "--force places it.",
        ])
        self.assertEqual(self.install("--json")["kept"], "99.0.0")
        self.assertEqual(self.tool.read_text(), newer)
        self.assertFalse(self.door.exists())

    def test_dry_run_never_claims_placement_or_writes(self):
        self.assertEqual(self.install("--dry-run"), [
            f"Plan: place {self.tool} at version {VERSION} and {self.door}. Nothing is written.",
        ])
        obj = self.install("--dry-run", "--json")
        self.assertEqual((obj["door_fate"], obj["dry_run"], obj["tree"]), ("write", True, None))
        self.assertFalse(self.prefix.exists())
        self.door.parent.mkdir(parents=True)
        self.door.write_bytes(b"unknown")
        self.assertEqual(self.install("--dry-run"), [
            f"Plan: place {self.tool} at version {VERSION}. Nothing is written.",
            "The agentik command ~/test prefix/bin/agentik holds no version to compare, so it stays.",
        ])
        self.assertEqual(self.door.read_bytes(), b"unknown")
        self.assertFalse(self.tool.exists())


class HostDetectionAndSetupTest(SuitePlaneBase):

    def test_doctor_setup_remedies_keep_host_and_installed_selection(self):
        for name in ("claude", "agy", "auggie"):
            self.make_stub(name, '#!/bin/sh\ntouch "$HOME/started"\nexit 98\n')
        with mock.patch.dict(os.environ, self.make_env(), clear=True), \
                mock.patch("agentik_suite.doctor.tools.installed", return_value=["session"]):
            for host in ("claude", "agy", "auggie", "all", None):
                with self.subTest(host=host):
                    args = ["--host", host] if host else []
                    plugins = [] if host in ("agy", "auggie") else ["session"]
                    expected = " ".join(["setup", *args, *plugins])
                    _, out, _ = self.run_inproc("doctor", *args, "--json")
                    checks = json.loads(out)["checks"]
                    fixes = [c["remedy"] for c in checks if " setup" in (c["remedy"] or "")]
                    self.assertTrue(fixes)
                    for fix in fixes:
                        self.assertTrue(fix.endswith(" " + expected), fix)
                    _, _, err = self.run_inproc("doctor", *args, "--plain")
                    self.assertTrue(any(line.startswith("next: ") and line.endswith(" " + expected)
                                        for line in err.splitlines()), err)
        self.assertFalse(Path(self.home, "started").exists())

    def test_doctor_for_two_detected_hosts_does_not_add_claude(self):
        self.make_stub("agy")
        self.make_stub("auggie")
        with mock.patch.dict(os.environ, self.make_env(), clear=True):
            _, out, _ = self.run_inproc("doctor", "--json")
        report = json.loads(out)
        self.assertEqual(report["hosts"], ["agy", "auggie"])
        fixes = [c["remedy"] for c in report["checks"] if " setup" in (c["remedy"] or "")]
        self.assertTrue(fixes)
        for fix in fixes:
            self.assertTrue(fix.endswith(" setup"), fix)

    def test_update_confirmation_keeps_host_and_tool_selection(self):
        self.make_stub("agy")
        self.make_stub("auggie")
        self.make_stub("claude", CLAUDE_STUB)
        rc, out, err = self.run_exec(SETUP_SH, "--host", "claude", "--yes", "--json")
        self.assertEqual(rc, 0, out + err)
        with mock.patch.dict(os.environ, self.make_env(), clear=True), \
                mock.patch("agentik_suite.update.holding", return_value=(None, False)):
            for selection in (["--host", "claude", "session"], ["--host", "agy"],
                              ["--host", "auggie"], ["--host", "all", "session"], ["session"]):
                with self.subTest(selection=selection):
                    rc, out, err = self.run_inproc("update", *selection, "--json")
                    self.assertEqual(rc, 2, out + err)
                    error = json.loads(out)["error"]
                    self.assertEqual(error["code"], "needs_yes")
                    expected = " ".join(["agentik", "update", *selection, "--yes"])
                    self.assertEqual(error["remedy"], expected)
                    self.assertIn(expected, error["message"])

    def test_update_retries_keep_host_without_carrying_approval(self):
        with mock.patch.dict(os.environ, self.make_env(), clear=True), \
                mock.patch("agentik_suite.update.holding", return_value=(None, False)) as holding:
            args = ("update", "--host", "claude", "session", "session")
            rc, out, err = self.run_inproc(*args, "--yes", "--json")
            self.assertEqual(rc, 2, out + err)
            error = json.loads(out)["error"]
            self.assertEqual(error["code"], "blocked")
            self.assertTrue(error["remedy"].endswith(" update --host claude session --dry-run"), error)
            self.assertIn("update --host claude session", error["message"])
            for mode in ("--yes", "--dry-run"):
                if mode == "--dry-run":
                    holding.return_value = ("busy", False)
                rc, out, err = self.run_inproc(*args, mode, "--plain")
                self.assertEqual(rc, 2, out + err)
                expected = "update --host claude session" + (" --dry-run" if mode == "--dry-run" else "")
                self.assertIn(expected, err)
                self.assertNotIn("--yes", err)

    def test_setup_undo_does_not_target_an_unselected_host(self):
        self.make_stub("auggie")
        self.make_stub("agy")
        self.make_stub("claude")
        plugin = Path(self.home, ".gemini/config/plugins/agentik-agy")
        plugin.mkdir(parents=True)
        (plugin / "plugin.json").write_text('{"name":"agentik-agy"}', encoding="utf-8")
        for host in ("claude", "agy", "all", None):
            with self.subTest(host=host):
                selection = ["--host", host] if host else []
                rc, out, err = self.run_exec(SETUP_SH, "--check", "--plain", *selection)
                self.assertEqual(rc, 0, out + err)
                undo = next(line for line in out.splitlines() if line.strip().startswith("undo "))
                words = shlex.split(undo)[2:]
                self.assertEqual(words[:2], ["remove", "--all"])
                self.assertNotIn("--yes", words)
                with mock.patch.dict(os.environ, self.make_env(), clear=True), \
                        mock.patch("agentik_suite.update.holding", return_value=(None, False)):
                    rc, plan, err = self.run_inproc(*words, "--dry-run", "--json")
                self.assertEqual(rc, 0, plan + err)
                targets = [s["subject"] for s in json.loads(plan)["steps"] if s["state"] == "todo"]
                self.assertEqual(any(p.endswith("/agentik-agy") for p in targets), host != "claude")
                self.assertEqual(words[2:], selection)
                self.assertIn(" " + " ".join(["doctor", *selection]) + "\n", out)
        self.assertTrue(plugin.is_dir())

    def test_remove_confirmation_and_hold_keep_the_selection(self):
        plugin = Path(self.home, ".gemini/config/plugins/agentik-agy")
        plugin.mkdir(parents=True)
        (plugin / "plugin.json").write_text('{"name":"agentik-agy"}', encoding="utf-8")
        with mock.patch.dict(os.environ, self.make_env(), clear=True), \
                mock.patch("agentik_suite.update.holding", return_value=(None, False)) as holding:
            rc, out, err = self.run_inproc("remove", "--all", "--host", "agy", "--json")
            self.assertEqual(rc, 2, out + err)
            error = json.loads(out)["error"]
            self.assertEqual(error["code"], "needs_yes")
            self.assertTrue(error["remedy"].endswith(" remove --host agy --all --yes"), error)
            self.assertIn(error["remedy"], error["message"])
            holding.return_value = ("busy", False)
            for mode in ("--dry-run", "--yes"):
                rc, out, err = self.run_inproc("remove", "session", "--host", "claude", mode, "--plain")
                self.assertEqual(rc, 2, out + err)
                self.assertIn("remove --host claude session" + (" --dry-run" if mode == "--dry-run" else ""), err)
                self.assertNotIn("--yes", err)
        self.assertTrue(plugin.is_dir())

    def test_setup_next_command_keeps_the_previewed_host_and_plugins(self):
        for name in ("claude", "agy", "auggie"):
            self.make_stub(name, '#!/bin/sh\ntouch "$HOME/started"\nexit 98\n')
        for host in ("claude", "agy", "auggie", "all", None):
            selection = ["--host", host] if host else []
            names = ["session"] if host in ("claude", "all") else []
            for mode in ("--check", "--dry-run"):
                with self.subTest(host=host, mode=mode):
                    rc, out, err = self.run_exec("./setup", mode, "--plain", *selection, *names,
                                                 cwd=str(REPO_ROOT), AGENTIK_PYTHON=sys.executable)
                    self.assertEqual(rc, 0, out + err)
                    expected = " ".join(["./setup", *selection, *names])
                    self.assertIn("next: " + expected, err.splitlines())
        self.assertFalse(Path(self.home, "started").exists())

    def test_setup_confirmation_remedy_does_not_expand_the_plan(self):
        for name in ("claude", "agy", "auggie"):
            self.make_stub(name, '#!/bin/sh\ntouch "$HOME/started"\nexit 98\n')
        for host, names in (("claude", ["session"]), ("agy", []), ("auggie", [])):
            with self.subTest(host=host):
                rc, out, err = self.run_exec("./setup", "--host", host, "--json", *names,
                                             cwd=str(REPO_ROOT), AGENTIK_PYTHON=sys.executable)
                self.assertEqual(rc, 2, out + err)
                error = json.loads(out)["error"]
                self.assertEqual(error["code"], "needs_yes")
                self.assertEqual(error["remedy"], " ".join(["./setup", "--host", host, *names, "--yes"]))
        self.assertFalse(Path(self.home, "started").exists())

    def test_blocked_setup_retry_keeps_selection_without_approval(self):
        for mode in ("--json", "--plain"):
            with self.subTest(mode=mode):
                rc, out, err = self.run_exec("./setup", "--host", "claude", "session", "--yes", mode,
                                             cwd=str(REPO_ROOT), AGENTIK_PYTHON=sys.executable)
                self.assertEqual(rc, 2, out + err)
                if mode == "--json":
                    self.assertEqual(json.loads(out)["error"]["remedy"],
                                     "./setup --host claude session --dry-run")
                else:
                    self.assertIn("next: ./setup --host claude session", err.splitlines())

    def test_resolve_hosts_auto_detection_and_explicit_flags(self):
        # Empty PATH defaults to ('claude',) for setup, () for doctor
        bare = self.make_env(include_bindir=False)
        self.assertEqual(resolve_hosts(None, bare, for_doctor=False), ("claude",))
        self.assertEqual(resolve_hosts(None, bare, for_doctor=True), ())

        # Antigravity-only PATH auto-detects ('agy',) without claude
        self.make_stub("agy")
        self.assertEqual(resolve_hosts(None, bare), ("agy",))

        # Dual claude + agy PATH auto-detects ('claude', 'agy')
        self.make_stub("claude")
        self.assertEqual(resolve_hosts(None, bare), ("claude", "agy"))

        # Explicit --host overrides PATH
        self.assertEqual(resolve_hosts("auggie", bare), ("auggie",))
        self.assertEqual(resolve_hosts("all", bare), ("claude", "agy", "auggie"))

    def test_setup_dry_run_and_apply_on_agy_only_machine_without_claude(self):
        self.make_stub("agy")
        # 1. ./setup --dry-run preserves ./setup in printed command and requires no claude
        rc, out, err = self.run_exec("./setup", "--dry-run", cwd=str(REPO_ROOT), include_bindir=False)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("Setup for hosts agy (dry run)", out)
        self.assertIn("./setup", err)
        self.assertNotIn("claude", out.lower().replace(str(REPO_ROOT).lower(), ""))

        # 2. ./setup --dry-run --json reports hosts=['agy'] and zero blocked steps
        rc_j, out_j, err_j = self.run_exec(SETUP_SH, "--dry-run", "--json")
        self.assertEqual(rc_j, 0, err_j)
        plan_obj = json.loads(out_j)
        self.assertEqual(plan_obj["schema"], "agentik.setup/1")
        self.assertEqual(plan_obj["hosts"], ["agy"])
        self.assertFalse(any(s["state"] == "blocked" for s in plan_obj["steps"]))

        # 3. ./setup --yes bootstraps frozen CLI + agentik door + agentik-agy plugin
        rc_a, out_a, err_a = self.run_exec(SETUP_SH, "--yes", "--json")
        self.assertEqual(rc_a, 0, out_a + err_a)
        applied = json.loads(out_a)
        self.assertTrue(applied["ok"])
        self.assertFalse(applied["nothing"])
        self.assertTrue(os.path.isfile(os.path.join(self.bindir, "agentik-harness")))
        self.assertTrue(os.path.isfile(os.path.join(self.bindir, "agentik")))
        pdir = os.path.join(self.home, ".gemini", "config", "plugins", "agentik-agy")
        self.assertTrue(os.path.isfile(os.path.join(pdir, "plugin.json")))
        self.assertTrue(os.path.isfile(os.path.join(pdir, "hooks.json")))

        # 4. Re-running ./setup --yes is a clean no-op
        rc_a2, out_a2, err_a2 = self.run_exec(SETUP_SH, "--yes", "--json")
        self.assertEqual(rc_a2, 0, err_a2)
        self.assertTrue(json.loads(out_a2)["nothing"])

        # 5. Installed ~/.local/bin/agentik-harness runs from frozen share tree
        frozen_exe = os.path.join(self.bindir, "agentik-harness")
        rc_v, out_v, err_v = self.run_exec(frozen_exe, "--version")
        self.assertEqual(rc_v, 0, err_v)
        self.assertIn(VERSION, out_v)

        rc_d, out_d, err_d = self.run_exec(frozen_exe, "doctor", "--json")
        self.assertEqual(rc_d, 0, out_d + err_d)
        doc = json.loads(out_d)
        self.assertEqual(doc["failed"], 0)
        self.assertEqual(doc["hosts"], ["agy"])

    def test_remove_from_frozen_tree_finishes_after_removing_its_launcher(self):
        self.make_stub("agy")
        rc, out, err = self.run_exec(self.plugin_copy(), "setup", "--host", "agy", "--yes", "--json")
        self.assertEqual(rc, 0, out + err)
        frozen = Path(self.bindir, "agentik-harness")
        tree = Path(self.home, ".local/share/agentik-harness")
        plugin = Path(self.home, ".gemini/config/plugins/agentik-agy")
        self.assertTrue(tree.is_dir() and plugin.is_dir())
        rc, out, err = self.run_exec(frozen, "remove", "--all", "--host", "agy", "--yes", "--json")
        self.assertEqual(rc, 0, out + err)
        self.assertIn(str(plugin), json.loads(out)["removed"])
        for path in (plugin, frozen, tree):
            self.assertFalse(path.exists(), path)

    def test_remove_reports_failed_plugin_cleanup(self):
        plugin = Path(self.home, ".gemini/config/plugins/agentik-agy")
        plugin.mkdir(parents=True)
        (plugin / "plugin.json").write_text('{"name":"agentik-agy"}', encoding="utf-8")
        with mock.patch.dict(os.environ, self.make_env(), clear=True), \
                mock.patch("agentik_suite.remove.os.unlink", side_effect=PermissionError("read only")) as remove:
            rc, out, err = self.run_inproc("remove", "--all", "--host", "agy", "--yes", "--json")
        self.assertEqual(rc, 1, out + err)
        remove.assert_called_once_with("plugin.json", dir_fd=mock.ANY)
        report = json.loads(out)
        self.assertFalse(report["ok"])
        self.assertNotIn(str(plugin), report["removed"])
        self.assertIn("read only", report["error"]["message"])
        self.assertTrue(report["error"]["remedy"].endswith(" remove --host agy --all"))
        self.assertTrue(plugin.is_dir())

    def test_unrecognized_override_is_kept(self):
        plugin = Path(self.tmp, "unrelated")
        plugin.mkdir()
        with mock.patch.dict(os.environ, self.make_env(), clear=True):
            rc, out, err = self.run_inproc("remove", "--all", "--host", "agy", "--yes", "--json",
                                          AGENTIK_AGY_PLUGIN_DIR=str(plugin))
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(plugin.is_dir())

    def test_plugin_removal_requires_own_manifest_and_exclusively_managed_files(self):
        from agentik_suite import remove

        plugin = Path(self.tmp, "plugin")
        plugin.mkdir()
        manifest = plugin / "plugin.json"
        other = Path(self.tmp, "outside")
        other.write_text('{"name":"agentik-agy"}', encoding="utf-8")
        manifest.symlink_to(other)
        self.assertIsNone(remove._agy_inventory(str(plugin)))
        manifest.unlink()
        manifest.write_bytes(other.read_bytes())
        (plugin / "rules").mkdir()
        (plugin / "rules/notes").write_text("keep", encoding="utf-8")
        self.assertIsNone(remove._agy_inventory(str(plugin)))

    def test_plugin_removal_refuses_replacement_after_preview(self):
        from agentik_suite import remove

        plugin = Path(self.tmp, "plugin")
        plugin.mkdir()
        manifest = plugin / "plugin.json"
        manifest.write_text('{"name":"agentik-agy"}', encoding="utf-8")
        inventory = remove._agy_inventory(str(plugin))
        self.assertIsNotNone(inventory)
        plugin.rename(plugin.with_name("old"))
        plugin.mkdir()
        manifest.write_text('{"name":"agentik-agy"}', encoding="utf-8")
        result = remove._remove_agy(str(plugin), inventory)
        self.assertIn("changed since planning", result[2])
        self.assertTrue(manifest.is_file())

    def test_plugin_removal_preserves_file_added_during_cleanup(self):
        from agentik_suite import remove

        plugin = Path(self.tmp, "plugin")
        plugin.mkdir()
        (plugin / "plugin.json").write_text('{"name":"agentik-agy"}', encoding="utf-8")
        inventory = remove._agy_inventory(str(plugin))
        late = plugin / "late"
        unlink = os.unlink

        def add_file(*args, **kwargs):
            late.write_text("keep", encoding="utf-8")
            unlink(*args, **kwargs)

        with mock.patch.object(os, "unlink", side_effect=add_file):
            result = remove._remove_agy(str(plugin), inventory)
        self.assertTrue(result[2].startswith("kept: partly removed"))
        self.assertEqual(late.read_text(encoding="utf-8"), "keep")

    def test_setup_host_auggie_without_claude_writes_augment_rules(self):
        rc, out, err = self.run_exec(SETUP_SH, "--host", "auggie", "--yes", "--json", cwd=self.work)
        self.assertEqual(rc, 0, out + err)
        res = json.loads(out)
        self.assertTrue(res["ok"])
        self.assertFalse(os.path.exists(os.path.join(self.work, ".augment")))
        self.assertTrue(os.path.isfile(os.path.join(self.home, ".augment", "settings.json")))
        self.assertTrue(os.path.isfile(os.path.join(self.bindir, "agentik-harness")))

    def test_setup_update_and_remove_host_claude_preserves_marketplace_flow(self):
        self.make_stub("claude", CLAUDE_STUB)
        self.make_stub(
            "ps",
            "#!/bin/sh\necho \"1 /sbin/launchd\"\n"
            "echo \"2 /bin/sh AGENTIK_PRUNE_PROBE=$AGENTIK_PRUNE_PROBE\"\n",
        )
        rc, out, err = self.run_exec(SETUP_SH, "--host", "claude", "--yes", "--json")
        self.assertEqual(rc, 0, out + err)
        res = json.loads(out)
        self.assertTrue(res["ok"])
        self.assertEqual(res["plugins"], ["session", "decisions", "agents"])
        for tool in ("session", "decisions", "agents", "harness"):
            self.assertTrue(
                os.path.isfile(os.path.join(self.bindir, "agentik-" + tool)),
                "missing launcher for %s" % tool,
            )

        # Bump stub plugin version and run `update --host claude --yes --json`
        with open(os.path.join(self.home, "versions.json"), "w", encoding="utf-8") as vf:
            json.dump({"session@agentik": "1.1.0", "decisions@agentik": "1.0.0", "agents@agentik": "1.0.0"}, vf)
        rc_u, out_u, err_u = self.run_exec(LAUNCHER_SH, "update", "--host", "claude", "--yes", "--json")
        self.assertEqual(rc_u, 0, out_u + err_u)
        upd = json.loads(out_u)
        self.assertTrue(upd["ok"])
        sess_row = [t for t in upd["tools"] if t["name"] == "session"][0]
        self.assertEqual((sess_row["from"], sess_row["to"], sess_row["launcher"]), ("1.0.0", "1.1.0", "1.1.0"))

        # `suite@agentik` compatibility remains accepted through 2026-12-31
        rc_s, out_s, err_s = self.run_exec(LAUNCHER_SH, "setup", "suite", "--host", "claude", "--dry-run", "--json")
        self.assertEqual(rc_s, 0, err_s)
        self.assertEqual(json.loads(out_s)["plugins"], ["suite"])

        # `remove --all --host claude --yes --json` cleans up plugins, marketplace, and launchers
        rc_r, out_r, err_r = self.run_exec(LAUNCHER_SH, "remove", "--all", "--host", "claude", "--yes", "--json")
        self.assertEqual(rc_r, 0, out_r + err_r)
        self.assertTrue(json.loads(out_r)["ok"])
        self.assertFalse(os.path.exists(os.path.join(self.bindir, "agentik-session")))
        self.assertFalse(os.path.exists(os.path.join(self.bindir, "agentik-harness")))

    def test_invalid_host_flag_refused_cleanly(self):
        rc, out, err = self.run_inproc("setup", "--host", "bogus", "--dry-run")
        self.assertEqual(rc, 2)
        self.assertIn("bogus", err)


class StatusConfigDoctorInboxAndVerbsTest(SuitePlaneBase):

    def test_unified_status_joins_sibling_reads_and_antigravity_sessions(self):
        # Backlog reads require a checkout, even when the tool itself is a stub.
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.work)
        # Seed a metered Antigravity session
        sdir = os.path.join(self.state, "agentik-harness", "sessions", "conv-agy-42")
        os.makedirs(sdir, exist_ok=True)
        with open(os.path.join(sdir, "meter.json"), "w", encoding="utf-8") as mf:
            json.dump({
                "conversation_id": "conv-agy-42",
                "band": "steady",
                "estimated_tokens": 92000,
                "ceiling_tokens": 350000,
                "mark": "OK",
                "workspace": self.work,
            }, mf)

        # Seed a fake `ps` file showing a live `agy` process and current PID
        ps_file = os.path.join(self.tmp, "ps.txt")
        uid = os.getuid()
        with open(ps_file, "w", encoding="utf-8") as pf:
            pf.write("  PID  PPID   UID ELAPSED COMMAND\n")
            pf.write("%5d     1 %5d   00:05 python3 status\n" % (os.getpid(), uid))
            pf.write(" 4242     1 %5d   01:10 /opt/bin/agy -r conv-agy-42\n" % uid)

        # Seed a stub `agentik-decisions` providing a `backlog` status read
        self.make_stub(
            "agentik-decisions",
            "#!/bin/sh\n"
            "if [ \"$1\" = describe ]; then\n"
            "  printf '{\"schema\":\"agentik.describe/1\",\"ok\":true,\"tool\":\"decisions\","
            "\"version\":\"0.25.0\",\"summary\":\"Decision ledger.\",\"repo\":\"agentik-dev/agentik-decisions\","
            "\"plugin\":\"decisions@agentik\",\"needs\":[],\"verbs\":[],"
            "\"reads\":[{\"kind\":\"status\",\"name\":\"backlog\",\"argv\":[\"backlog\",\"--json\"]}]}\\n'\n"
            "  exit 0\n"
            "fi\n"
            "if [ \"$1\" = backlog ]; then\n"
            "  printf '{\"schema\":\"agentik.decisions.backlog/1\",\"ok\":true,\"repos\":[{\"handoff\":\"HANDOFF.md\","
            "\"steps\":[{\"n\":176,\"line\":5,\"title\":\"Split harness entry point\",\"done\":false,\"state\":{\"word\":\"open\"}}],"
            "\"items\":[]}],\"skipped\":[]}\\n'\n"
            "  exit 0\n"
            "fi\n"
            "exit 0\n",
        )

        rc_j, out_j, err_j = self.run_inproc("status", "--ps", ps_file, "--json")
        self.assertEqual(rc_j, 0, err_j)
        st = json.loads(out_j)
        self.assertEqual(st["schema"], "agentik.status/1")
        self.assertEqual(st["backlog"]["open"], 1)
        self.assertEqual(len(st["antigravity"]["metered_sessions"]), 1)
        self.assertEqual(st["antigravity"]["metered_sessions"][0]["conversation_id"], "conv-agy-42")
        self.assertIn(4242, st["antigravity"]["live_pids"])

        # Text screen draws both backlog and antigravity parts
        rc_t, out_t, err_t = self.run_inproc("status", "--ps", ps_file)
        self.assertEqual(rc_t, 0, err_t)
        self.assertIn("backlog", out_t)
        self.assertIn("antigravity", out_t)
        self.assertIn("conv-agy-42", out_t)

    def test_config_and_plug_contracts(self):
        # Write a user preference override
        pref_path = os.path.join(self.config, "agentik", "preferences.yaml")
        os.makedirs(os.path.dirname(pref_path), exist_ok=True)
        with open(pref_path, "w", encoding="utf-8") as pf:
            pf.write("context:\n  ceiling_tokens: 320000\n")

        # Top-level `config --json` lists harness with changed count = 1
        rc, out, err = self.run_inproc("config", "--json")
        self.assertEqual(rc, 0, err)
        cfg_list = json.loads(out)
        self.assertEqual(cfg_list["schema"], "agentik.config/1")
        h_row = [t for t in cfg_list["tools"] if t["name"] == "harness"][0]
        self.assertEqual(h_row["differ"], 1)

        # `config harness.context.ceiling_tokens` renders card
        rc_k, out_k, err_k = self.run_inproc("config", "harness.context.ceiling_tokens")
        self.assertEqual(rc_k, 0, err_k)
        self.assertIn("320000", out_k)

        # `describe config --json` and keyed / unknown-key reads follow GUIDE section 11.4
        rc_dc, out_dc, err_dc = self.run_inproc("describe", "config", "--json", "context.ceiling_tokens")
        self.assertEqual(rc_dc, 0, err_dc)
        dc_obj = json.loads(out_dc)
        self.assertEqual(len(dc_obj["settings"]), 1)
        self.assertEqual(dc_obj["settings"][0]["value"], 320000)

        rc_unk, out_unk, err_unk = self.run_inproc("describe", "config", "--json", "no.such.key")
        self.assertEqual(rc_unk, 0, err_unk)
        self.assertEqual(json.loads(out_unk)["settings"], [])

    def test_inbox_init_records_scrub_and_completion(self):
        # 1. `inbox --json` reads open questions from a stub `questions` provider
        q_payload = json.dumps({
            "schema": "agentik.questions/1",
            "ok": True,
            "repos": [{
                "repo": self.work,
                "file": "OPEN-QUESTIONS.md",
                "answered": 0,
                "decided": {"count": 1, "newest": "2026-12-05"},
                "questions": [{
                    "n": 3,
                    "title": "Pick host",
                    "line": 4,
                    "state": "open",
                    "why": "Needed",
                    "proposed": "2026-12-05",
                    "recommended": "agy",
                    "text": "## 3. Pick host",
                }],
            }],
            "skipped": [],
        })
        self.make_stub(
            "agentik-decisions",
            "#!/usr/bin/python3\nimport sys\n"
            "if sys.argv[1:2] == ['describe']:\n"
            "    print(%r)\n"
            "elif sys.argv[1:2] == ['questions']:\n"
            "    print(%r)\n"
            % (
                json.dumps({
                    "schema": "agentik.describe/1",
                    "ok": True,
                    "tool": "decisions",
                    "version": "0.25.0",
                    "summary": "Ledger.",
                    "repo": "agentik-dev/agentik-decisions",
                    "plugin": "decisions@agentik",
                    "needs": [],
                    "verbs": [{"name": "reply", "summary": "Reply.", "top": False}],
                    "reads": [{"kind": "status", "name": "questions", "argv": ["questions", "--json"]}],
                }),
                q_payload,
            ),
        )
        rc_in, out_in, err_in = self.run_inproc("inbox", self.work, "--json")
        self.assertEqual(rc_in, 0, err_in)
        in_obj = json.loads(out_in)
        self.assertEqual(in_obj["schema"], "agentik.inbox/1")
        self.assertEqual(len(in_obj["checkouts"][0]["questions"]), 1)
        self.assertEqual(in_obj["checkouts"][0]["questions"][0]["title"], "Pick host")

        # 2. `init --kind hq <dir>` scaffolds a fresh coordinating repo
        hq_dir = os.path.join(self.tmp, "fresh-hq")
        rc_init, out_init, err_init = self.run_inproc("init", "--kind", "hq", hq_dir, "--yes", "--json")
        self.assertEqual(rc_init, 0, err_init)
        self.assertTrue(os.path.isfile(os.path.join(hq_dir, "DECISIONS.md")))
        self.assertTrue(os.path.isfile(os.path.join(hq_dir, "HANDOFF.md")))

        # 3. `records --json` resolves state='own'
        rc_rec, out_rec, err_rec = self.run_inproc("records", hq_dir, "--json")
        self.assertEqual(rc_rec, 0, err_rec)
        self.assertEqual(json.loads(out_rec)["state"], "own")

        # 4. `scrub` redacts private email and home path and `--check` exits 1 when dirty
        dirty_file = os.path.join(self.tmp, "note.txt")
        fake_addr = "owner" + "@" + "example.org"
        with open(dirty_file, "w", encoding="utf-8") as df:
            df.write("Contact %s regarding %s/secret.yaml\n" % (fake_addr, self.home))
        rc_sc_chk, _, _ = self.run_inproc("scrub", dirty_file, "--check")
        self.assertEqual(rc_sc_chk, 1)
        rc_sc, out_sc, err_sc = self.run_inproc("scrub", dirty_file)
        self.assertEqual(rc_sc, 0, err_sc)
        self.assertNotIn(fake_addr, out_sc)
        self.assertNotIn(self.home, out_sc)
        self.assertIn("<email-1>", out_sc)

        # 5. `completion zsh`, `completion bash`, and `completion words`
        rc_cz, out_cz, err_cz = self.run_inproc("completion", "zsh")
        self.assertEqual(rc_cz, 0, err_cz)
        self.assertIn("agentik-harness", out_cz)
        rc_cw, out_cw, err_cw = self.run_inproc("completion", "words", "--", "harness", "")
        self.assertEqual(rc_cw, 0, err_cw)
        offered = {line.split("\t")[0] for line in out_cw.splitlines() if line}
        self.assertIn("sync", offered)
        self.assertIn("setup", offered)
        self.assertIn("status", offered)

        # 6. Zero-arg overview and `help sync`
        rc_zero, out_zero, err_zero = self.run_inproc()
        self.assertEqual(rc_zero, 0, err_zero)
        self.assertIn("setup", out_zero)
        self.assertIn("status", out_zero)

        rc_hs, out_hs, err_hs = self.run_inproc("help", "sync")
        self.assertEqual(rc_hs, 0, err_hs)
        self.assertIn("--host", out_hs)

    def test_both_top_level_and_harness_prefixed_invocations_work(self):
        # Bootstrap frozen `agentik` + `agentik-harness` on a clean agy-only PATH
        self.make_stub("agy")
        rc, out, err = self.run_exec(SETUP_SH, "--yes", "--json")
        self.assertEqual(rc, 0, out + err)
        door = os.path.join(self.bindir, "agentik")
        # Both top-level `agentik <verb>` (routed via `plane()`) and `agentik harness <verb>` work
        for args in (
            ("status", "--json"),
            ("doctor", "--json"),
            ("config", "--json"),
            ("setup", "--dry-run", "--json"),
            ("update", "--dry-run", "--json"),
            ("harness", "status", "--json"),
            ("harness", "doctor", "--json"),
            ("harness", "config", "--json"),
            ("harness", "setup", "--dry-run", "--json"),
            ("harness", "update", "--dry-run", "--json"),
            ("harness", "sync", "--host", "agy", "--dry-run", "--json"),
        ):
            rc_c, out_c, err_c = self.run_exec(door, *args)
            self.assertEqual(rc_c, 0, "%s: %s %s" % (args, out_c, err_c))
            self.assertTrue(json.loads(out_c)["ok"])

    def test_setup_update_and_doctor_emit_copy_safe_workflow_guidance(self):
        self.make_stub("agy")
        self.make_stub(
            "ps",
            "#!/bin/sh\necho \"1 /sbin/launchd\"\n"
            "echo \"2 /bin/sh AGENTIK_PRUNE_PROBE=$AGENTIK_PRUNE_PROBE\"\n",
        )
        rc_s, out_s, err_s = self.run_exec(SETUP_SH, "--host", "agy", "--yes")
        self.assertEqual(rc_s, 0, out_s + err_s)
        for followup in ("agentik doctor --host agy", "agentik remove --all --host agy"):
            self.assertEqual(out_s.count(followup), 1, out_s)
        for expected in (
            "    agentik harness session",
            "    agentik harness session --host claude --profile orchestrator-opus --park",
            '    agentik harness exec --host claude --model opus -- "<prompt>"',
            "    agentik observer watch",
        ):
            self.assertIn(expected, out_s)
        self.assertIn("next: agentik harness session", err_s)

        door = os.path.join(self.bindir, "agentik")
        rc_d, out_d, err_d = self.run_exec(door, "doctor")
        self.assertEqual(rc_d, 0, out_d + err_d)
        self.assertIn("    agentik harness session --host claude --profile orchestrator-opus --park", out_d)
        self.assertIn("    agentik observer watch", out_d)

        rc_u, out_u, err_u = self.run_exec(door, "update", "--host", "agy", "--yes")
        self.assertEqual(rc_u, 0, out_u + err_u)
        self.assertIn("    agentik harness session", out_u)
        self.assertIn('    agentik harness exec --host claude --model opus -- "<prompt>"', out_u)
        self.assertIn("    agentik observer watch", out_u)

    def test_update_refreshes_agentik_harness_and_skips_legacy_suite_plugin(self):
        self.make_stub(
            "claude",
            "#!/usr/bin/python3\nimport os, sys\n"
            "if sys.argv[1:3] == ['plugin', 'update'] and len(sys.argv) >= 4 and sys.argv[3] == 'suite@agentik':\n"
            "    sys.stderr.write('suite@agentik is removed\\n')\n"
            "    sys.exit(1)\n"
            + CLAUDE_STUB.split("\n", 1)[1],
        )
        self.make_stub(
            "ps",
            "#!/bin/sh\necho \"1 /sbin/launchd\"\n"
            "echo \"2 /bin/sh AGENTIK_PRUNE_PROBE=$AGENTIK_PRUNE_PROBE\"\n",
        )
        # Seed marketplace and installed plugins including legacy suite@agentik and harness@agentik 0.2.8
        pdir = os.path.join(self.home, ".claude", "plugins")
        mk_loc = os.path.join(pdir, "marketplaces", "agentik")
        os.makedirs(os.path.join(mk_loc, ".claude-plugin"), exist_ok=True)
        with open(os.path.join(mk_loc, ".claude-plugin", "marketplace.json"), "w", encoding="utf-8") as mf:
            json.dump({
                "name": "agentik",
                "plugins": [
                    {"name": "session", "description": "Session budget.", "source": "./plugins/session"},
                    {"name": "harness", "description": "Harness driver.", "source": "./plugins/harness"},
                ],
            }, mf)
        with open(os.path.join(pdir, "known_marketplaces.json"), "w", encoding="utf-8") as mkf:
            json.dump({"agentik": {"source": {"source": "github", "repo": "agentik-dev/agentik"},
                                   "installLocation": mk_loc}}, mkf)
        with open(os.path.join(self.home, "versions.json"), "w", encoding="utf-8") as vf:
            json.dump({"session@agentik": "1.0.0", "harness@agentik": "0.2.8"}, vf)

        # Install session and harness@0.2.8 via stub claude, then inject stale suite@agentik
        subprocess.run([os.path.join(self.stubs, "claude"), "plugin", "install", "session@agentik"],
                       env=self.make_env(), check=True)
        subprocess.run([os.path.join(self.stubs, "claude"), "plugin", "install", "harness@agentik"],
                       env=self.make_env(), check=True)
        h_exe = os.path.join(pdir, "cache", "agentik", "harness", "0.2.8", "bin", "agentik-harness")
        subprocess.run([h_exe, "install-cli"], env=self.make_env(), check=True)
        shutil.copy2(DOOR_SH, os.path.join(self.bindir, "agentik"))
        os.chmod(os.path.join(self.bindir, "agentik"), 0o755)
        self.assertEqual(self.run_inproc("sync", "--host", "claude")[0], 0)
        ip_path = os.path.join(pdir, "installed_plugins.json")
        with open(ip_path, encoding="utf-8") as ipf:
            ip_doc = json.load(ipf)
        ip_doc["plugins"]["suite@agentik"] = [{"scope": "user", "version": "0.2.7", "installPath": "/nonexistent"}]
        with open(ip_path, "w", encoding="utf-8") as ipf:
            json.dump(ip_doc, ipf)

        # Bump available versions in stub marketplace and run update
        with open(os.path.join(self.home, "versions.json"), "w", encoding="utf-8") as vf:
            json.dump({"session@agentik": "1.1.0", "harness@agentik": "0.2.9"}, vf)
        rc, out, err = self.run_exec(LAUNCHER_SH, "update", "--host", "claude", "--yes", "--json")
        self.assertEqual(rc, 0, out + err)
        upd = json.loads(out)
        self.assertTrue(upd["ok"])
        harness_row = [t for t in upd["tools"] if t["name"] == "harness"][0]
        self.assertEqual((harness_row["from"], harness_row["to"], harness_row["launcher"]),
                         ("0.2.8", "0.2.9", "0.2.9"))
        self.assertTrue(any(s["name"] == "suite" for s in upd["skipped"]))
        with open(os.path.join(self.home, "claude_calls.log"), encoding="utf-8") as cf:
            calls = cf.read()
        self.assertIn("plugin update harness@agentik", calls)
        self.assertNotIn("plugin update suite@agentik", calls)

    def test_claude_only_box_runs_sync_in_setup_update_and_sync_cli(self):
        # Claude-only box: claude present, agy and auggie absent, no ~/.gemini
        self.make_stub("claude", CLAUDE_STUB)
        self.make_stub(
            "ps",
            "#!/bin/sh\necho \"1 /sbin/launchd\"\n"
            "echo \"2 /bin/sh AGENTIK_PRUNE_PROBE=$AGENTIK_PRUNE_PROBE\"\n",
        )
        self.assertEqual(resolve_hosts(None, self.make_env(include_bindir=False)), ("claude",))

        # 1. `sync --host claude` and `sync --host all` exit 0 when ~/.gemini and agy are absent
        rc_sc, out_sc, err_sc = self.run_inproc("sync", "--host", "claude", "--json")
        self.assertEqual(rc_sc, 0, err_sc)
        self.assertTrue(json.loads(out_sc)["ok"])
        cset = os.path.join(self.home, ".claude", "settings.json")
        self.assertTrue(os.path.isfile(cset))
        with open(cset, encoding="utf-8") as cf:
            self.assertIn("statusline --host claude", json.load(cf)["statusLine"]["command"])
        os.unlink(cset)

        rc_sa, out_sa, err_sa = self.run_inproc("sync", "--host", "all", self.work, "--json")
        self.assertEqual(rc_sa, 0, err_sa)
        self.assertTrue(json.loads(out_sa)["ok"])
        shutil.rmtree(os.path.join(self.home, ".gemini"), ignore_errors=True)
        if os.path.isfile(cset):
            os.unlink(cset)

        # 2. `setup --dry-run --json` auto-detects claude-only and plans `sync --host claude`
        rc_d, out_d, err_d = self.run_exec(SETUP_SH, "--dry-run", "--json")
        self.assertEqual(rc_d, 0, err_d)
        dry = json.loads(out_d)
        self.assertEqual(dry["hosts"], ["claude"])
        self.assertTrue(any(s["id"] == "host" and s["state"] == "todo" and "sync --host claude" in (s["command"] or "")
                            for s in dry["steps"]))

        # 3. `setup --yes --json` applies sync and writes Claude statusLine without ~/.gemini
        rc_a, out_a, err_a = self.run_exec(SETUP_SH, "--yes", "--json")
        self.assertEqual(rc_a, 0, out_a + err_a)
        applied = json.loads(out_a)
        self.assertTrue(applied["ok"])
        self.assertFalse(os.path.exists(os.path.join(self.home, ".gemini")))
        with open(cset, encoding="utf-8") as cf:
            self.assertIn("statusline --host claude", json.load(cf)["statusLine"]["command"])

        # 4. If Claude settings lose statusLine, `update --yes --json` re-syncs claude cleanly
        with open(cset, "w", encoding="utf-8") as cf:
            json.dump({"model": "opus"}, cf)
        door = os.path.join(self.bindir, "agentik")
        rc_u, out_u, err_u = self.run_exec(door, "update", "--yes", "--json")
        self.assertEqual(rc_u, 0, out_u + err_u)
        upd = json.loads(out_u)
        self.assertTrue(upd["ok"])
        self.assertTrue(any("sync --host claude" in c for c in upd["ran"]))
        with open(cset, encoding="utf-8") as cf:
            self.assertIn("statusline --host claude", json.load(cf)["statusLine"]["command"])

    def test_source_checkout_refresh_via_sources_json_and_config_yaml(self):
        from agentik_suite.checkouts import record_sources, state_sources_path
        launcher = self.plugin_copy()  # the repo's checkout and its siblings stay unread

        self.make_stub("claude", CLAUDE_STUB)
        self.make_stub(
            "ps",
            "#!/bin/sh\necho \"1 /sbin/launchd\"\n"
            "echo \"2 /bin/sh AGENTIK_PRUNE_PROBE=$AGENTIK_PRUNE_PROBE\"\n",
        )
        # 1. With no sources.json and no config.yaml sources:, update pulls zero git checkouts
        rc_0, out_0, err_0 = self.run_exec(
            launcher, "update", "--host", "claude", "--yes", "--json", AGENTIK_SKIP_SOURCE_PULL=""
        )
        self.assertEqual(rc_0, 0, out_0 + err_0)
        upd_0 = json.loads(out_0)
        self.assertTrue(upd_0["ok"])
        self.assertFalse(any("pull --ff-only" in c for c in upd_0["ran"]))

        # 2. Build local bare remotes and clean clones for agentik-harness + sibling agentik-observer
        git_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        git_env["GIT_AUTHOR_NAME"] = "Test"
        git_env["GIT_COMMITTER_NAME"] = "Test"
        git_env["GIT_AUTHOR_EMAIL"] = "test" + "@example.invalid"
        git_env["GIT_COMMITTER_EMAIL"] = "test" + "@example.invalid"
        # each repository below, the bare ones as they receive too, starts no background repack
        git_env.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="maintenance.auto", GIT_CONFIG_VALUE_0="false",
                       GIT_CONFIG_KEY_1="gc.auto", GIT_CONFIG_VALUE_1="0")

        remotes = os.path.join(self.tmp, "remotes")
        src_root = os.path.join(self.tmp, "src")
        h_remote = os.path.join(remotes, "agentik-harness.git")
        o_remote = os.path.join(remotes, "agentik-observer.git")
        h_local = os.path.join(src_root, "agentik-harness")
        o_local = os.path.join(src_root, "agentik-observer")
        for r in (h_remote, o_remote):
            os.makedirs(r, exist_ok=True)
            subprocess.run(["git", "init", "--bare", "-q", r], env=git_env, check=True)

        # Seed harness remote + clone
        h_seed = os.path.join(self.tmp, "seed-h")
        subprocess.run(["git", "clone", "-q", h_remote, h_seed], env=git_env, capture_output=True, check=True)
        os.makedirs(os.path.join(h_seed, "plugin", "lib"), exist_ok=True)
        os.makedirs(os.path.join(h_seed, "plugin", "bin"), exist_ok=True)
        os.makedirs(os.path.join(h_seed, "plugin", ".claude-plugin"), exist_ok=True)
        with open(os.path.join(h_seed, "plugin", "lib", "agentik-tool.conf"), "w", encoding="utf-8") as fh:
            fh.write("tool_name=agentik-harness\nremedy=agentik-harness\nrunner=agentik-harness\nold_name=\nold_state=\n")
        with open(os.path.join(h_seed, "plugin", ".claude-plugin", "plugin.json"), "w", encoding="utf-8") as fh:
            json.dump({"name": "harness", "version": "0.2.8"}, fh)
        h_inst = os.path.join(h_seed, "plugin", "bin", "agentik-harness")
        with open(h_inst, "w", encoding="utf-8") as fh:
            fh.write(
                "#!/bin/sh\n"
                "echo \"$*\" >> \"$HOME/harness_install.log\"\n"
                "exit 0\n"
            )
        os.chmod(h_inst, 0o755)
        subprocess.run(["git", "-C", h_seed, "add", "."], env=git_env, check=True)
        subprocess.run(["git", "-C", h_seed, "commit", "-q", "-m", "init"], env=git_env, check=True)
        subprocess.run(["git", "-C", h_seed, "push", "-q", "origin", "HEAD"], env=git_env, check=True)
        subprocess.run(["git", "clone", "-q", h_remote, h_local], env=git_env, check=True)

        # Seed observer remote + clone
        o_seed = os.path.join(self.tmp, "seed-o")
        subprocess.run(["git", "clone", "-q", o_remote, o_seed], env=git_env, capture_output=True, check=True)
        with open(os.path.join(o_seed, "pyproject.toml"), "w", encoding="utf-8") as fh:
            fh.write('[project]\nname = "agentik-observer"\nversion = "0.1.0"\n')
        subprocess.run(["git", "-C", o_seed, "add", "."], env=git_env, check=True)
        subprocess.run(["git", "-C", o_seed, "commit", "-q", "-m", "init"], env=git_env, check=True)
        subprocess.run(["git", "-C", o_seed, "push", "-q", "origin", "HEAD"], env=git_env, check=True)
        subprocess.run(["git", "clone", "-q", o_remote, o_local], env=git_env, check=True)

        # Record sources.json from fake harness checkout (detecting sibling observer)
        env = self.make_env(AGENTIK_SKIP_SOURCE_PULL="")
        recorded_path = record_sources(os.path.join(h_local, "plugin", "lib"), env)
        self.assertEqual(recorded_path, state_sources_path(env))
        with open(recorded_path, encoding="utf-8") as rfh:
            recorded = json.load(rfh)
        self.assertEqual(recorded["agentik-harness"], os.path.realpath(h_local))
        self.assertEqual(recorded["agentik-observer"], os.path.realpath(o_local))

        # Push upstream updates to both remotes
        with open(os.path.join(h_seed, "plugin", ".claude-plugin", "plugin.json"), "w", encoding="utf-8") as fh:
            json.dump({"name": "harness", "version": "0.2.9"}, fh)
        subprocess.run(["git", "-C", h_seed, "commit", "-qam", "bump"], env=git_env, check=True)
        subprocess.run(["git", "-C", h_seed, "push", "-q", "origin", "HEAD"], env=git_env, check=True)

        with open(os.path.join(o_seed, "VERSION.txt"), "w", encoding="utf-8") as fh:
            fh.write("0.2.0\n")
        subprocess.run(["git", "-C", o_seed, "add", "VERSION.txt"], env=git_env, check=True)
        subprocess.run(["git", "-C", o_seed, "commit", "-qm", "bump"], env=git_env, check=True)
        subprocess.run(["git", "-C", o_seed, "push", "-q", "origin", "HEAD"], env=git_env, check=True)

        # Stub uv and installed agentik-observer binary
        self.make_stub("agentik-observer")
        self.observer_receipt()
        self.make_stub("uv", "#!/bin/sh\necho \"$*\" >> \"$HOME/uv_calls.log\"\nexit 0\n")

        # Dry run shows source pull + reinstall plan
        rc_dry, out_dry, err_dry = self.run_exec(
            launcher, "update", "--host", "claude", "--dry-run", "--json", AGENTIK_SKIP_SOURCE_PULL=""
        )
        self.assertEqual(rc_dry, 0, err_dry)
        dry_steps = json.loads(out_dry)["steps"]
        self.assertTrue(any(s["id"] == "source" and "pull --ff-only" in (s["command"] or "") for s in dry_steps))

        # Real update pulls both clean checkouts and reinstalls observer + harness
        rc_u, out_u, err_u = self.run_exec(
            launcher, "update", "--host", "claude", "--yes", "--json", AGENTIK_SKIP_SOURCE_PULL=""
        )
        self.assertEqual(rc_u, 0, out_u + err_u)
        upd = json.loads(out_u)
        self.assertTrue(upd["ok"])
        self.assertTrue(os.path.isfile(os.path.join(o_local, "VERSION.txt")))
        with open(os.path.join(h_local, "plugin", ".claude-plugin", "plugin.json"), encoding="utf-8") as pf:
            self.assertEqual(json.load(pf)["version"], "0.2.9")
        with open(os.path.join(self.home, "uv_calls.log"), encoding="utf-8") as uvf:
            self.assertIn("tool install --force " + os.path.realpath(o_local), uvf.read())
        with open(os.path.join(self.home, "harness_install.log"), encoding="utf-8") as hlf:
            self.assertIn("install-cli", hlf.read())

        # Also verify config.yaml `sources:` is honored when sources.json is absent
        os.unlink(recorded_path)
        cfg_file = os.path.join(self.config, "agentik", "config.yaml")
        os.makedirs(os.path.dirname(cfg_file), exist_ok=True)
        with open(cfg_file, "w", encoding="utf-8") as cf:
            cf.write("sources:\n  agentik-harness: %s\n" % h_local)
        rc_c, out_c, err_c = self.run_exec(
            launcher, "update", "--host", "claude", "--dry-run", "--json", AGENTIK_SKIP_SOURCE_PULL=""
        )
        self.assertEqual(rc_c, 0, err_c)
        self.assertTrue(any(s["id"] == "source" and h_local in (s["command"] or "")
                            for s in json.loads(out_c)["steps"]))

        # Dirty working tree skips pull cleanly; missing/offline remote is a non-fatal warning
        with open(os.path.join(h_local, "DIRTY.txt"), "w", encoding="utf-8") as df:
            df.write("untracked\n")
        rc_dirty, out_dirty, err_dirty = self.run_exec(
            launcher, "update", "--host", "claude", "--dry-run", "--json", AGENTIK_SKIP_SOURCE_PULL=""
        )
        self.assertEqual(rc_dirty, 0, err_dirty)
        self.assertFalse(any(s["id"] == "source" and "pull --ff-only" in (s["command"] or "")
                             for s in json.loads(out_dirty)["steps"]))
        os.unlink(os.path.join(h_local, "DIRTY.txt"))

        shutil.rmtree(h_remote)
        rc_off, out_off, err_off = self.run_exec(
            launcher, "update", "--host", "claude", "--yes", "--json", AGENTIK_SKIP_SOURCE_PULL=""
        )
        self.assertEqual(rc_off, 0, out_off + err_off)
        self.assertTrue(json.loads(out_off)["ok"])

    def test_public_consult_registration(self):
        from agentik_suite import tools

        lib_dir = str(REPO_ROOT / "plugin" / "lib")
        pub = tools.public(lib_dir)
        self.assertEqual(pub["tools"]["consult"], "agentik-dev/agentik-consult")
        self.assertNotIn("consult", pub["needs"])
        self.assertNotIn("consult", pub["own_command"])
        self.assertNotIn("consult", pub["reads"])
        # page() names only a tool that installs its own command, so consult has none
        self.assertIsNone(tools.page(lib_dir, "consult"))

    def test_public_spec_registration(self):
        from agentik_suite import tools

        lib_dir = str(REPO_ROOT / "plugin" / "lib")
        pub = tools.public(lib_dir)
        self.assertEqual(pub["tools"]["spec"], "agentik-dev/agentik-spec")
        # stdlib only, and its command is agentik-spec: no need and no own command
        self.assertNotIn("spec", pub["needs"])
        self.assertNotIn("spec", pub["own_command"])
        # its status read, the revisions waiting for their intake (row hr1-spec-revisions R1)
        self.assertEqual(pub["reads"]["spec"], ["revisions"])
        self.assertIsNone(tools.page(lib_dir, "spec"))

    def test_public_observer_registration_and_workbox_https_uv_update(self):
        from agentik_suite import plan, tools
        launcher = self.plugin_copy()  # the repo's checkout and its siblings stay unread

        lib_dir = str(REPO_ROOT / "plugin" / "lib")
        pub = tools.public(lib_dir)
        self.assertEqual(pub["tools"]["observer"], "agentik-dev/agentik-observer")
        self.assertEqual(pub["needs"]["observer"], ["uv"])
        self.assertIn("observer", pub["own_command"])
        self.assertEqual(plan.NEEDS["uv"], ("uv", None))
        self.assertEqual(
            tools.page(lib_dir, "observer"),
            "https://github.com/agentik-dev/agentik-observer#install",
        )

        self.make_stub("claude", CLAUDE_STUB)
        self.make_stub("agy")
        self.make_stub(
            "ps",
            "#!/bin/sh\necho \"1 /sbin/launchd\"\n"
            "echo \"2 /bin/sh AGENTIK_PRUNE_PROBE=$AGENTIK_PRUNE_PROBE\"\n",
        )

        # 1. With uv present and observer not installed, zero-noun update does not install observer
        self.make_stub("uv", "#!/bin/sh\necho \"$*\" >> \"$HOME/uv_calls.log\"\nexit 0\n")
        rc_0, out_0, err_0 = self.run_exec(
            launcher, "update", "--host", "claude", "--dry-run", "--json", AGENTIK_SKIP_SOURCE_PULL=""
        )
        self.assertEqual(rc_0, 0, err_0)
        https_cmd = "uv tool install --force git+https://github.com/agentik-dev/agentik-observer.git"
        self.assertFalse(any(s.get("command") == https_cmd for s in json.loads(out_0)["steps"]))

        # 2. Explicit noun `update observer` and `update agentik-observer` work even before observer is installed
        for noun in ("observer", "agentik-observer"):
            rc_n, out_n, err_n = self.run_exec(
                launcher, "update", noun, "--host", "claude", "--dry-run", "--json", AGENTIK_SKIP_SOURCE_PULL=""
            )
            self.assertEqual(rc_n, 0, err_n)
            steps_n = json.loads(out_n)["steps"]
            self.assertTrue(any(s["id"] == "source" and s.get("command") == https_cmd for s in steps_n),
                            "%s missing HTTPS uv step: %s" % (noun, steps_n))

        # 3. Real `update observer --host agy --yes --json` executes anonymous HTTPS uv install
        rc_agy, out_agy, err_agy = self.run_exec(
            launcher, "update", "observer", "--host", "agy", "--yes", "--json", AGENTIK_SKIP_SOURCE_PULL=""
        )
        self.assertEqual(rc_agy, 0, out_agy + err_agy)
        upd_agy = json.loads(out_agy)
        self.assertTrue(upd_agy["ok"])
        self.assertIn(https_cmd, upd_agy["ran"])

        # 4. When agentik-observer is already installed on PATH with no local checkout, zero-noun update refreshes it
        self.make_stub("agentik-observer")
        self.observer_receipt()
        uv_log = os.path.join(self.home, "uv_calls.log")
        if os.path.exists(uv_log):
            os.unlink(uv_log)
        rc_all, out_all, err_all = self.run_exec(
            launcher, "update", "--host", "claude", "--yes", "--json", AGENTIK_SKIP_SOURCE_PULL=""
        )
        self.assertEqual(rc_all, 0, out_all + err_all)
        upd_all = json.loads(out_all)
        self.assertTrue(upd_all["ok"])
        self.assertIn(https_cmd, upd_all["ran"])
        with open(uv_log, encoding="utf-8") as uvf:
            self.assertIn(
                "tool install --force git+https://github.com/agentik-dev/agentik-observer.git",
                uvf.read(),
            )


if __name__ == "__main__":
    unittest.main()
