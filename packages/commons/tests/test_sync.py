"""scripts/sync <repo> (agentik-r1 7.3): the six vendored copies land
byte-identical and executable under <repo>/scripts/, scripts/vendored.sha256
verifies under `shasum -a 256 -c`, a drifted copy fails it, and usage or a
target that is not a git checkout exits 2. A repo with a plugin/lib/ also gets the
canonical module, its launcher and the door (hq design/04 §7 item 4; packet c1)."""
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SYNC = ROOT / "scripts" / "sync"
COPIES = {"scripts/agentik": "bin/agentik", "scripts/hygiene": "scripts/hygiene",
          "scripts/recordlint": "scripts/recordlint",
          "scripts/readme-top": "scripts/readme-top",
          "scripts/bounded": "scripts/bounded",
          "scripts/plugin-version-check": "scripts/plugin-version-check",
          "scripts/plugin-description-bytes": "scripts/plugin-description-bytes"}


def sync(*args):
    p = subprocess.run([str(SYNC), *args], capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def verify(repo):
    p = subprocess.run(["shasum", "-a", "256", "-c", "scripts/vendored.sha256"],
                       capture_output=True, text=True, cwd=repo)
    return p.returncode, p.stdout


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(self.tmp.name, "tool repo")
        os.mkdir(self.repo)
        subprocess.run(["git", "-C", self.repo, "init", "-q"], check=True)

    def test_stages_removed_on_command_failure(self):
        for command in ("cp", "chmod", "mv", "shasum"):
            with self.subTest(command=command):
                directory = Path(self.tmp.name, command)
                directory.mkdir()
                target = directory / "tool repo"
                subprocess.run(["git", "init", "-q", str(target)], check=True)
                double = directory / command
                double.write_text("#!/bin/sh\nexit 17\n")
                double.chmod(0o755)
                env = dict(os.environ, PATH=str(directory) + os.pathsep + os.environ["PATH"])
                proc = subprocess.run(["sh", str(SYNC), str(target)], env=env, capture_output=True)
                self.assertEqual(proc.returncode, 17, proc.stderr)
                self.assertEqual(list(target.rglob(".*.sync.*")), [])
                self.assertFalse((target / "scripts/vendored.sha256").exists())

    def test_destination_directory_never_receives_a_staging_file(self):
        dest = Path(self.repo, "scripts/agentik")
        dest.mkdir(parents=True)
        code, _, err = sync(self.repo)
        self.assertEqual(list(dest.iterdir()), [])
        self.assertEqual(code, 2, err)
        self.assertFalse(Path(self.repo, "scripts/vendored.sha256").exists())

    def test_copies_and_pin_file(self):
        code, out, err = sync(self.repo)
        self.assertEqual((code, err), (0, ""))
        for copy, source in COPIES.items():
            path = Path(self.repo, copy)
            self.assertEqual(path.read_bytes(), Path(ROOT, source).read_bytes(), copy)
            self.assertTrue(os.access(path, os.X_OK), copy)
        code, out = verify(self.repo)
        self.assertEqual(code, 0)
        self.assertEqual(sorted(out.splitlines()), sorted(c + ": OK" for c in COPIES))
        rows = Path(self.repo, "scripts", "vendored.sha256").read_text().splitlines()
        self.assertEqual([r.split("  ", 1)[1] for r in rows], list(COPIES))
        # nothing else is written, no scratch file is left
        self.assertEqual(sorted(os.listdir(Path(self.repo, "scripts"))),
                         ["agentik", "bounded", "hygiene", "plugin-description-bytes", "plugin-version-check",
                          "readme-top", "recordlint",
                          "vendored.sha256"])

    def test_recordlint_lands_beside_hygiene_at_755_and_is_listed(self):
        # packet c3 act 3 (hq design/05 §4): the records rule is vendored with hygiene
        code, out, err = sync(self.repo)
        self.assertEqual((code, err), (0, ""))
        placed = Path(self.repo, "scripts", "recordlint")
        self.assertEqual(placed.read_bytes(), Path(ROOT, "scripts", "recordlint").read_bytes())
        self.assertEqual(placed.stat().st_mode & 0o777, 0o755)
        rows = Path(self.repo, "scripts", "vendored.sha256").read_text().splitlines()
        digest = hashlib.sha256(placed.read_bytes()).hexdigest()
        self.assertIn("%s  scripts/recordlint" % digest, rows)
        names = [r.split("  ", 1)[1] for r in rows]
        self.assertEqual(names.index("scripts/recordlint"), names.index("scripts/hygiene") + 1)

    def test_readme_top_lands_at_755_and_is_listed(self):
        # packet fh3-top-check R6: the README top check is vendored; no Makefile line is added
        code, out, err = sync(self.repo)
        self.assertEqual((code, err), (0, ""))
        placed = Path(self.repo, "scripts", "readme-top")
        self.assertEqual(placed.read_bytes(), Path(ROOT, "scripts", "readme-top").read_bytes())
        self.assertEqual(placed.stat().st_mode & 0o777, 0o755)
        rows = Path(self.repo, "scripts", "vendored.sha256").read_text().splitlines()
        digest = hashlib.sha256(placed.read_bytes()).hexdigest()
        self.assertIn("%s  scripts/readme-top" % digest, rows)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "Makefile")))

    def test_rerun_refreshes_a_drifted_copy(self):
        sync(self.repo)
        Path(self.repo, "scripts", "hygiene").write_text("drifted\n")
        self.assertNotEqual(verify(self.repo)[0], 0)
        self.assertEqual(sync(self.repo)[0], 0)
        self.assertEqual(verify(self.repo)[0], 0)

    def test_usage_and_missing_target_exit_two(self):
        plain = os.path.join(self.tmp.name, "plain")
        os.mkdir(plain)
        for args in ((), (self.repo, self.repo), ("--help",),
                     (os.path.join(self.tmp.name, "missing"),), (plain,), (str(ROOT),)):
            code, out, err = sync(*args)
            self.assertEqual((code, out), (2, ""), args)
            self.assertIn("nothing written", err)
            self.assertNotIn("  fix", err)
            if not args:
                self.assertIn("  usage       scripts/sync [--check] <repo>", err)
        self.assertEqual(os.listdir(plain), [])

    def test_cdpath_is_never_followed(self):
        # a relative target names the folder under the caller's cwd, never one on CDPATH
        base = self.tmp.name
        subprocess.run(["git", "-C", base, "init", "-q", "r"], check=True)
        os.makedirs(os.path.join(base, "alt"))
        subprocess.run(["git", "-C", os.path.join(base, "alt"), "init", "-q", "r"], check=True)
        env = dict(os.environ, CDPATH=os.path.join(base, "alt"))
        p = subprocess.run([str(SYNC), "r"], capture_output=True, text=True, cwd=base, env=env)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(verify(os.path.join(base, "r"))[0], 0)
        self.assertFalse(os.path.exists(os.path.join(base, "alt", "r", "scripts")))
        self.assertEqual(len(p.stdout.splitlines()), 1)

    def test_shape(self):
        self.assertTrue(SYNC.read_text().startswith("#!/bin/sh\n"))
        self.assertEqual(subprocess.run(["sh", "-n", str(SYNC)]).returncode, 0)

    def test_no_plugin_is_todays_set_byte_for_byte(self):
        code, out, err = sync(self.repo)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "sync: %s/scripts: agentik, hygiene, recordlint, readme-top, bounded, plugin-version-check, "
                         "plugin-description-bytes, vendored.sha256\n" % os.path.realpath(self.repo))
        expected = "".join("%s  %s\n" % (hashlib.sha256(Path(ROOT, COPIES[c]).read_bytes()).hexdigest(), c)
                           for c in COPIES)
        self.assertEqual(Path(self.repo, "scripts", "vendored.sha256").read_text(), expected)
        self.assertEqual(sorted(os.listdir(self.repo)), [".git", "scripts"])

    def test_the_feature_runner_and_its_cases_land_where_the_repo_has_them(self):
        # packet gr1-gherkin-run R6: each at its mode, listed, and read current by --check
        scripts = Path(self.repo, "scripts")
        scripts.mkdir()
        Path(scripts, "gherkin-run").write_text("an older runner\n")
        Path(scripts, "gherkin-lines.json").write_text("{}\n")
        code, out, err = sync(self.repo)
        self.assertEqual((code, err), (0, ""))
        rows = Path(scripts, "vendored.sha256").read_text().splitlines()
        for name, mode in (("gherkin-run", 0o755), ("gherkin-lines.json", 0o644)):
            placed = Path(scripts, name)
            self.assertEqual(placed.read_bytes(), Path(ROOT, "scripts", name).read_bytes(), name)
            self.assertEqual(placed.stat().st_mode & 0o777, mode, name)
            digest = hashlib.sha256(placed.read_bytes()).hexdigest()
            self.assertIn("%s  scripts/%s" % (digest, name), rows)
        self.assertEqual(verify(self.repo)[0], 0)
        self.assertEqual(sync("--check", self.repo)[0], 0)

    def test_a_repo_without_the_feature_runner_gets_neither(self):
        # packet gr1-gherkin-run R6: absent or a link, nothing is placed or listed
        code, out, err = sync(self.repo)
        self.assertEqual((code, err), (0, ""))
        scripts = Path(self.repo, "scripts")
        self.assertFalse(Path(scripts, "gherkin-run").exists())
        self.assertFalse(Path(scripts, "gherkin-lines.json").exists())
        Path(scripts, "gherkin-lines.json").write_text("{}\n")
        os.symlink("elsewhere", str(Path(scripts, "gherkin-run")))
        code, out, err = sync(self.repo)
        self.assertEqual((code, err), (0, ""))
        names = [r.split("  ", 1)[1] for r in Path(scripts, "vendored.sha256").read_text().splitlines()]
        self.assertNotIn("scripts/gherkin-run", names)
        self.assertIn("scripts/gherkin-lines.json", names)
        self.assertTrue(Path(scripts, "gherkin-run").is_symlink())
        self.assertEqual(os.readlink(str(Path(scripts, "gherkin-run"))), "elsewhere")

    def test_the_doc_gate_and_the_hygiene_module_land_where_the_repo_has_them(self):
        # row mr3e-converge R2, R3: each at its mode, listed, and read current by --check
        scripts, lib = Path(self.repo, "scripts"), Path(self.repo, "plugin", "lib")
        scripts.mkdir()
        lib.mkdir(parents=True)
        Path(scripts, "doclint").write_text("an older gate\n")
        Path(lib, "agentik_hygiene.py").write_text("an older scan\n")
        Path(lib, "agentik-tool.conf").write_text("tool_name=agentik-x\nremedy=/x:install-cli\n")
        self.assertEqual(sync("--check", self.repo)[0], 1)
        code, out, err = sync(self.repo)
        self.assertEqual((code, err), (0, ""))
        rows = Path(scripts, "vendored.sha256").read_text().splitlines()
        for placed, source, mode in ((Path(scripts, "doclint"), "scripts/doclint", 0o755),
                                     (Path(lib, "agentik_hygiene.py"), "scripts/hygiene", 0o644)):
            self.assertEqual(placed.read_bytes(), Path(ROOT, source).read_bytes(), placed.name)
            self.assertEqual(placed.stat().st_mode & 0o777, mode, placed.name)
            digest = hashlib.sha256(placed.read_bytes()).hexdigest()
            self.assertIn("%s  %s" % (digest, placed.relative_to(self.repo).as_posix()), rows)
        self.assertEqual(verify(self.repo)[0], 0)
        self.assertEqual(sync("--check", self.repo)[0], 0)
        Path(lib, "agentik_hygiene.py").write_text("drifted\n")
        code, out, err = sync("--check", self.repo)
        self.assertEqual((code, out), (1, "behind plugin/lib/agentik_hygiene.py\n"))

    def test_a_repo_without_the_doc_gate_or_the_hygiene_module_gets_neither(self):
        # row mr3e-converge R2, R3: absent or a link, nothing is placed or listed
        code, out, err = sync(self.repo)
        self.assertEqual((code, err), (0, ""))
        scripts = Path(self.repo, "scripts")
        self.assertFalse(Path(scripts, "doclint").exists())
        os.symlink("elsewhere", str(Path(scripts, "doclint")))
        code, out, err = sync(self.repo)
        self.assertEqual((code, err), (0, ""))
        names = [r.split("  ", 1)[1] for r in Path(scripts, "vendored.sha256").read_text().splitlines()]
        self.assertNotIn("scripts/doclint", names)
        self.assertNotIn("plugin/lib/agentik_hygiene.py", names)
        self.assertEqual(os.readlink(str(Path(scripts, "doclint"))), "elsewhere")


PLACED = {"plugin/lib/agentik_install.py": "scripts/agentik_install.py",
          "plugin/lib/agentik_records.py": "scripts/agentik_records.py",  # packet rr2-records-resolver R7
          "plugin/bin/agentik-x": "scripts/plugin-launcher", "plugin/bin/agentik": "bin/agentik",
          # packet ak10b-term / design/45: the writer, as the package agentik_term
          "plugin/lib/agentik_term/term.py": "lib/agentik_term/term.py",
          "plugin/lib/agentik_term/catalogue.py": "lib/agentik_term/catalogue.py"}
TERM_INIT = "plugin/lib/agentik_term/__init__.py"  # its bytes are sync's own, listed
TERM_OWN = "plugin/lib/agentik_term/messages.md"  # the tool's own, written once, not listed
RUNNER = '''import os, sys
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import agentik_install as a
raise SystemExit(a.install_cli() if sys.argv[1] == "install-cli" else print(a.version()))
'''


class PluginTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(os.path.realpath(self.tmp.name), "tool repo")
        os.mkdir(self.repo)
        subprocess.run(["git", "-C", self.repo, "init", "-q"], check=True)
        self.manifest = Path(self.repo, "plugin", ".claude-plugin", "plugin.json")
        self.manifest.parent.mkdir(parents=True)
        self.lib = Path(self.repo, "plugin", "lib")
        self.lib.mkdir()
        self.manifest.write_text(json.dumps(
            {"author": {"name": "someone"}, "name": "x", "version": "1.2.3"}))

    def snapshot(self):
        return {str(p.relative_to(self.repo)) for p in Path(self.repo).rglob("*")
                if ".git" not in p.parts and p.is_file()}

    def test_places_the_copies_and_the_door(self):
        code, out, err = sync(self.repo)
        self.assertEqual((code, err), (0, ""))
        for copy, source in PLACED.items():
            self.assertEqual(Path(self.repo, copy).read_bytes(), Path(ROOT, source).read_bytes(), copy)
        self.assertFalse(os.access(Path(self.repo, "plugin/lib/agentik_install.py"), os.X_OK))
        for copy in ("plugin/bin/agentik-x", "plugin/bin/agentik"):
            self.assertTrue(os.access(Path(self.repo, copy), os.X_OK), copy)
        code, out = verify(self.repo)
        self.assertEqual(code, 0)
        self.assertEqual(sorted(out.splitlines()), sorted(c + ": OK" for c in [*COPIES, *PLACED, TERM_INIT]))
        # the names are the tool's, written once and listed nowhere
        conf = Path(self.repo, "plugin/lib/agentik-tool.conf").read_text()
        self.assertIn("tool_name=agentik-x\nremedy=/x:install-cli\nrunner=agentik-x\n", conf)
        self.assertNotIn("agentik-tool.conf", Path(self.repo, "scripts/vendored.sha256").read_text())
        self.assertNotIn("messages.md", Path(self.repo, "scripts/vendored.sha256").read_text())
        self.assertEqual(self.snapshot(), {*COPIES, *PLACED, TERM_INIT, TERM_OWN, "scripts/vendored.sha256",
                                           "plugin/.claude-plugin/plugin.json", "plugin/lib/agentik-tool.conf"})

    def test_a_one_byte_change_in_a_placed_copy_fails_the_check(self):
        sync(self.repo)
        for copy in [*PLACED, TERM_INIT]:
            path = Path(self.repo, copy)
            good = path.read_bytes()
            path.write_bytes(good[:-1] + bytes([good[-1] ^ 1]))
            code, out = verify(self.repo)
            self.assertNotEqual(code, 0, copy)
            self.assertIn(copy + ": FAILED", out)
            path.write_bytes(good)
            self.assertEqual(verify(self.repo)[0], 0)

    def test_a_tools_own_conf_is_kept_and_names_the_launcher(self):
        conf = Path(self.repo, "plugin/lib/agentik-tool.conf")
        text = ("tool_name=agentik-other\nremedy=/other:install-cli\nrunner=agentik-other\n"
                "old_name=agentik-old\nold_state=\n")
        conf.write_text(text)
        self.assertEqual(sync(self.repo)[0], 0)
        self.assertEqual(sync(self.repo)[0], 0)
        self.assertEqual(conf.read_text(), text)
        self.assertTrue(Path(self.repo, "plugin/bin/agentik-other").is_file())
        self.assertFalse(Path(self.repo, "plugin/bin/agentik-x").exists())
        self.assertEqual(verify(self.repo)[0], 0)

    def test_a_plugin_with_no_lib_is_todays_set_and_its_bin_stands(self):
        self.lib.rmdir()
        relay = Path(self.repo, "plugin", "bin", "agentik-relay")
        relay.parent.mkdir()
        relay.write_bytes(b"#!/bin/sh\n# the tool's own\n")
        relay.chmod(0o750)
        self.manifest.write_text(json.dumps({"name": "relay", "version": "1.2.3"}))
        code, out, err = sync(self.repo)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "sync: %s/scripts: agentik, hygiene, recordlint, readme-top, bounded, plugin-version-check, "
                         "plugin-description-bytes, vendored.sha256\n" % self.repo)
        expected = "".join("%s  %s\n" % (hashlib.sha256(Path(ROOT, COPIES[c]).read_bytes()).hexdigest(), c)
                           for c in COPIES)
        self.assertEqual(Path(self.repo, "scripts", "vendored.sha256").read_text(), expected)
        self.assertEqual(relay.read_bytes(), b"#!/bin/sh\n# the tool's own\n")
        self.assertEqual(relay.stat().st_mode & 0o777, 0o750)
        self.assertEqual(self.snapshot(), {*COPIES, "scripts/vendored.sha256",
                                           "plugin/.claude-plugin/plugin.json", "plugin/bin/agentik-relay"})

    def sync_in(self, *args, **extra):
        """sync under a temp HOME and XDG_*, with `extra` over a bare environment."""
        home = os.path.join(os.path.realpath(self.tmp.name), "home")
        env = {"HOME": home, "PATH": "/usr/bin:/bin", "XDG_CONFIG_HOME": home + "/.config",
               "XDG_CACHE_HOME": home + "/.cache", "XDG_STATE_HOME": home + "/.local/state",
               "XDG_DATA_HOME": home + "/.local/share"}
        p = subprocess.run([str(SYNC), *args], capture_output=True, text=True, env=dict(env, **extra))
        return p.returncode, p.stdout, p.stderr

    def test_a_conf_with_whitespace_or_a_cr_around_a_line_writes_nothing(self):
        good = "tool_name=agentik-x\nremedy=/x:install-cli\nrunner=agentik-x\nold_name=\nold_state=\n"
        for text in ("  " + good, good.replace("runner", " runner"), good.replace("\n", "\r\n"),
                     good + " \n", good.replace("old_state=\n", "old_state=\t")):
            with self.subTest(text=text):
                (self.lib / "agentik-tool.conf").write_bytes(text.encode())
                before = self.snapshot()
                code, out, err = self.sync_in(self.repo)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("whitespace or a CR", err)
                self.assertEqual(self.snapshot(), before)

    def test_a_name_out_of_range_is_refused_under_a_utf8_locale(self):
        for word in ("Foo", "fé"):
            for where in ("conf", "manifest"):
                with self.subTest(word=word, where=where):
                    conf = self.lib / "agentik-tool.conf"
                    if where == "conf":
                        conf.write_text("tool_name=agentik-%s\n" % word, encoding="utf-8")
                    else:
                        conf.unlink(missing_ok=True)
                        self.manifest.write_text(json.dumps({"name": word}), encoding="utf-8")
                    before = self.snapshot()
                    code, out, err = self.sync_in(self.repo, LC_ALL="en_US.UTF-8", LANG="en_US.UTF-8")
                    self.assertEqual((code, out), (2, ""), err)
                    self.assertIn("names no tool", err)
                    self.assertEqual(self.snapshot(), before)

    def test_a_plugin_that_names_no_tool_writes_nothing(self):
        for text in (None, "not json", '{"version": "1.0.0"}', '{"name": "Bad Name"}', '{"name": "1x"}'):
            with self.subTest(text=text):
                if text is None:
                    self.manifest.unlink()
                else:
                    self.manifest.write_text(text)
                before = self.snapshot()
                code, out, err = sync(self.repo)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("names no tool", err)
                self.assertEqual(self.snapshot(), before)

    @unittest.skipUnless(os.access("/usr/bin/python3", os.X_OK), "no /usr/bin/python3 on this machine")
    def test_the_placed_copy_installs_under_a_bare_path(self):
        sync(self.repo)
        Path(self.repo, "plugin/lib/agentik-x").write_text(RUNNER)
        home = os.path.join(os.path.realpath(self.tmp.name), "home")
        os.mkdir(home)
        env = {"HOME": home, "PATH": "/usr/bin:/bin"}
        launcher = Path(self.repo, "plugin/bin/agentik-x")
        p = subprocess.run([str(launcher), "install-cli"], env=env, capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        p = subprocess.run([os.path.join(home, ".local/bin/agentik-x"), "--version"], env=env,
                           capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout), (0, "1.2.3\n"))


def tree(top, skip=(".git", ".claude", ".venv", "__pycache__")):
    """Every file and folder under top: its bytes (files), mode and mtime."""
    seen = {}
    for base, dirs, files in os.walk(top):
        dirs[:] = [d for d in dirs if d not in skip]
        for name in [*dirs, *files]:
            path = os.path.join(base, name)
            st = os.lstat(path)
            body = Path(path).read_bytes() if name in files and not os.path.islink(path) else None
            seen[os.path.relpath(path, top)] = (st.st_mode, st.st_mtime_ns, body)
    return seen


class CheckTest(unittest.TestCase):
    """scripts/sync --check <repo> (packet sy4-sync-check): which copies are behind, and nothing written."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = os.path.realpath(self.tmp.name)
        self.repo = os.path.join(base, "tool repo")
        self.plain = os.path.join(base, "plain repo")
        for repo in (self.repo, self.plain):
            os.mkdir(repo)
            subprocess.run(["git", "-C", repo, "init", "-q"], check=True)
        manifest = Path(self.repo, "plugin", ".claude-plugin", "plugin.json")
        manifest.parent.mkdir(parents=True)
        Path(self.repo, "plugin", "lib").mkdir()
        manifest.write_text(json.dumps({"name": "x", "version": "1.2.3"}))

    def check(self, repo):
        """sync --check, and the fixture and commons as before the call: nothing written (acceptance 4)."""
        before = (tree(repo), tree(ROOT))
        result = sync("--check", repo)
        self.assertEqual((tree(repo), tree(ROOT)), before, "sync --check wrote")
        return result

    def manifest_rows(self, repo):
        return Path(repo, "scripts", "vendored.sha256").read_text().splitlines(keepends=True)

    def test_check_after_sync_is_clean(self):
        for repo in (self.repo, self.plain):
            self.assertEqual(sync(repo)[0], 0)
            self.assertEqual(self.check(repo), (0, "sync: %s: every copy is commons'\n" % repo, ""))

    def test_check_a_copy_changed_with_its_line(self):
        sync(self.repo)
        copy = Path(self.repo, "scripts", "hygiene")
        copy.write_bytes(copy.read_bytes() + b"# an older scanner\n")
        digest = hashlib.sha256(copy.read_bytes()).hexdigest()
        rows = ["%s  scripts/hygiene\n" % digest if r.endswith("  scripts/hygiene\n") else r
                for r in self.manifest_rows(self.repo)]
        Path(self.repo, "scripts", "vendored.sha256").write_text("".join(rows))
        self.assertEqual(verify(self.repo)[0], 0)
        self.assertEqual(self.check(self.repo), (1, "behind scripts/hygiene\n", ""))

    def test_check_absent_and_unlisted(self):
        sync(self.repo)
        Path(self.repo, "plugin/lib/agentik_term/term.py").unlink()
        door = Path(self.repo, "plugin/bin/agentik")
        door.write_bytes(door.read_bytes()[:-1])
        rows = [r for r in self.manifest_rows(self.repo) if not r.endswith("  scripts/bounded\n")]
        rows.append("%s  scripts/extra\n" % ("0" * 64))
        Path(self.repo, "scripts", "vendored.sha256").write_text("".join(rows))
        self.assertEqual(self.check(self.repo), (1, "behind plugin/bin/agentik\nbehind plugin/lib/agentik_term/term.py\n"
                                                 "unlisted scripts/bounded\nunlisted scripts/extra\n", ""))
        # the mode alone
        sync(self.plain)
        Path(self.plain, "scripts", "agentik").chmod(0o644)
        self.assertEqual(self.check(self.plain), (1, "behind scripts/agentik\n", ""))
        # no manifest: every listed path unlisted
        sync(self.plain)
        Path(self.plain, "scripts", "vendored.sha256").unlink()
        self.assertEqual(self.check(self.plain), (1, "".join("unlisted %s\n" % c for c in sorted(COPIES)), ""))

    def test_check_writes_nothing_on_a_repo_never_synced(self):
        code, out, err = self.check(self.repo)
        self.assertEqual((code, err), (1, ""))
        listed = sorted([*COPIES, *PLACED, TERM_INIT])
        self.assertEqual(out, "".join("behind %s\n" % c for c in listed) + "".join("unlisted %s\n" % c for c in listed))
        self.assertFalse(Path(self.repo, "plugin/lib/agentik-tool.conf").exists())

    def test_check_skips_the_tools_own(self):
        sync(self.repo)
        conf = Path(self.repo, "plugin/lib/agentik-tool.conf")
        conf.write_text(conf.read_text().replace("old_name=\n", "old_name=agentik-old\n"))
        own = Path(self.repo, TERM_OWN)
        own.write_text(own.read_text() + "- `x.made`: a made-up line of the tool's own.\n")
        self.assertEqual(self.check(self.repo), (0, "sync: %s: every copy is commons'\n" % self.repo, ""))

    def test_check_usage(self):
        not_git = os.path.join(os.path.realpath(self.tmp.name), "not a checkout")
        os.mkdir(not_git)
        for args in (("--check",), ("--check", self.repo, self.plain), ("--bogus", self.repo),
                     ("--check", "--check", self.repo), (self.repo, "--check"), ("--check", not_git)):
            with self.subTest(args=args):
                before = tree(self.repo)
                code, out, _ = sync(*args)
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(tree(self.repo), before)
        # each refusal the write path has, the same words on stderr
        Path(self.plain, "plugin", "lib").mkdir(parents=True)
        for target in (not_git, str(ROOT), self.plain):
            with self.subTest(target=target):
                self.assertEqual(self.check(target)[:2], (2, ""))
                self.assertEqual(sync("--check", target)[2], sync(target)[2])


class SyncModeTest(unittest.TestCase):
    """R3 (packet hn1-help-next): `--check` compares only the owner's executable bit."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(os.path.realpath(tmp.name), "tool repo")
        os.mkdir(self.repo)
        subprocess.run(["git", "-C", self.repo, "init", "-q"], check=True)
        manifest = Path(self.repo, "plugin", ".claude-plugin", "plugin.json")
        manifest.parent.mkdir(parents=True)
        Path(self.repo, "plugin", "lib").mkdir()
        manifest.write_text(json.dumps({"name": "x", "version": "1.2.3"}))
        self.assertEqual(sync(self.repo)[0], 0)
        self.exe = Path(self.repo, "scripts", "hygiene")
        self.plain = Path(self.repo, "plugin", "lib", "agentik_install.py")
        self.assertEqual((self.exe.stat().st_mode & 0o777, self.plain.stat().st_mode & 0o777), (0o755, 0o644))

    def test_the_group_bit_is_not_compared(self):
        clean = (0, "sync: %s: every copy is commons'\n" % self.repo, "")
        for exe, plain in ((0o775, 0o664), (0o700, 0o600), (0o755, 0o644)):
            with self.subTest(exe=oct(exe), plain=oct(plain)):
                self.exe.chmod(exe)
                self.plain.chmod(plain)
                self.assertEqual(sync("--check", self.repo), clean)

    def test_the_executable_bit_is_compared(self):
        self.exe.chmod(0o644)
        self.plain.chmod(0o755)
        self.assertEqual(sync("--check", self.repo),
                         (1, "behind plugin/lib/agentik_install.py\nbehind scripts/hygiene\n", ""))
        self.exe.chmod(0o675)
        self.plain.chmod(0o644)
        self.assertEqual(sync("--check", self.repo), (1, "behind scripts/hygiene\n", ""))


if __name__ == "__main__":
    unittest.main()
