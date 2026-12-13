"""agentik_runner.launch: a config turned into a `claude` invocation.

Every test runs under a temp HOME, with PLUGIN_SEARCH patched to temp folders and
`shutil.which` patched, so nothing here reads the account's own folders or PATH. The
config is a stub dataclass with the names LaunchConfig lists; no consumer is imported.
"""

import os
import shutil
import tempfile
import unittest
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from unittest import mock

from agentik_runner import launch


@dataclass
class Cfg:
    name: str = "f"
    description: str = ""
    notes: str = ""
    lane: str = "seat"
    model: Optional[str] = None
    effort: Optional[str] = None
    tools: Optional[str] = None
    permission_mode: Optional[str] = None
    fallback_model: Optional[str] = None
    setting_sources: Optional[str] = None
    add_dirs: list = field(default_factory=list)
    plugins: list = field(default_factory=list)
    settings: dict = field(default_factory=dict)
    env: dict = field(default_factory=dict)
    subagent_model: Optional[str] = None
    posture: str = "signal"
    checkpoint: dict = field(default_factory=dict)

    def validate(self, typed=False):
        return None


# The local lane's two programs, read from the module, and a made-up plugin whose
# aliases are patched in: the new name, then the old.
(NEW_LANE, NEW_VERB), (OLD_LANE, _) = launch.LOCAL_LANE
ALIASES = {"quill": ("tools-quill", "legacy-quill")}
# The module's own search list as imported, before any test patches it.
IMPORTED_SEARCH = launch.PLUGIN_SEARCH


def which_of(*present):
    """A `shutil.which` that finds only the named programs, under /bin-x/."""
    return lambda exe: "/bin-x/" + exe if exe in present else None


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.code = self.tmp / "code"
        self.plugins = self.tmp / "plugins"
        self.code.mkdir()
        self.plugins.mkdir()
        self.patch(mock.patch.dict(os.environ, {"HOME": str(self.home)}))
        self.patch(mock.patch.object(launch, "PLUGIN_SEARCH", [self.code, self.plugins]))
        self.patch(mock.patch.object(shutil, "which", which_of("claude")))
        self.patch(mock.patch.object(launch, "PLUGIN_ALIASES", ALIASES))

    def patch(self, p):
        p.start()
        self.addCleanup(p.stop)

    def checkout(self, path):
        (path / ".git").mkdir(parents=True)
        return path


class SeatLane(Base):
    def test_argv_in_order(self):
        (self.code / "alpha").mkdir()
        cfg = Cfg(name="work", description="d", model="m1", effort="high", tools="Read,Bash",
                  permission_mode="plan", fallback_model="m2", setting_sources="user,project",
                  add_dirs=["~/extra"], plugins=["alpha"], settings={"k": 1},
                  env={"FOO": 3}, subagent_model="m3", notes="be brief")
        l = launch.build(cfg, extra=["--x", "y"])
        self.assertEqual(l.program, "/bin-x/claude")
        note = l.argv[l.argv.index("--append-system-prompt") + 1]
        self.assertEqual(l.argv, [
            "--model", "m1", "--effort", "high", "--tools", "Read,Bash",
            "--permission-mode", "plan", "--fallback-model", "m2",
            "--setting-sources", "user,project", "--add-dir", str(self.home / "extra"),
            "--plugin-dir", str(self.code / "alpha"), "--settings", '{"k": 1}',
            "--append-system-prompt", note, "--system-prompt-snapshot", "on",
            "--name", "work", "--x", "y"])
        self.assertTrue(note.startswith("This session was started with the 'work' configuration: d"))
        self.assertIn("be brief", note)
        self.assertEqual(l.env, {"FOO": "3", "CLAUDE_SESSION_CONFIG": "work",
                                 "CLAUDE_CODE_SUBAGENT_MODEL": "m3"})
        self.assertEqual(l.warnings, [])

    def test_empty_tools_is_kept_and_a_missing_plugin_warns(self):
        l = launch.build(Cfg(tools="", plugins=["nope"]))
        self.assertEqual(l.argv[:2], ["--tools", ""])
        self.assertNotIn("--plugin-dir", l.argv)
        self.assertEqual(l.warnings, ["plugin 'nope' not found; skipping"])

    def test_posture_off_says_so(self):
        note = launch._system_note(Cfg(posture="off"))
        self.assertIn("budget signalling is off", note)


class LocalLane(Base):
    def test_local_lane_runs_the_agents_verb(self):
        with mock.patch.object(shutil, "which", which_of(NEW_LANE, OLD_LANE)):
            l = launch.build(Cfg(lane="local", subagent_model="s", model="local/x"))
        self.assertEqual(l.program, "/bin-x/" + NEW_LANE)
        self.assertEqual(l.argv[:3], NEW_VERB + ["--model", "local/x"])
        self.assertEqual(l.env["CLAUDE_LOCAL_SUBAGENT"], "s")
        self.assertNotIn("CLAUDE_CODE_SUBAGENT_MODEL", l.env)

    def test_local_lane_falls_back_to_the_old_script(self):
        with mock.patch.object(shutil, "which", which_of(OLD_LANE)):
            l = launch.build(Cfg(lane="local-only"))
        self.assertEqual(l.program, "/bin-x/" + OLD_LANE)
        self.assertEqual(l.argv[0], "--append-system-prompt")
        self.assertTrue(any("local-only" in w for w in l.warnings))


class Refusals(Base):
    def refused(self, cfg, text):
        with self.assertRaises(launch.LaunchError) as caught:
            launch.build(cfg)
        self.assertIn(text, str(caught.exception))

    def test_env_by_exact_name(self):
        self.refused(Cfg(env={"PATH": "/x"}), "sets env PATH")

    def test_env_by_prefix(self):
        self.refused(Cfg(env={"DYLD_INSERT_LIBRARIES": "x"}), "sets env DYLD_INSERT_LIBRARIES")

    def test_f11_every_refused_name_still_refused_and_listed_once(self):
        before = {"PATH", "PYTHONPATH", "PYTHONHOME", "AGENTIK_PYTHON", "HOME", "USER", "LOGNAME",
                  "ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
                  "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
                  "CLAUDE_CONFIG_DIR", "CLAUDE_SESSION_DEPTH", "CLAUDE_SESSION_MAX_TURNS",
                  "CLAUDE_SESSION_MODEL"}
        for key in sorted(before):
            with self.subTest(key=key):
                self.assertTrue(launch._env_forbidden(key))
        for prefix in launch._ENV_DENY_PREFIX:
            self.assertTrue(launch._env_forbidden(prefix + "X"))
        self.assertEqual([k for k in launch._ENV_DENY_EXACT if k.startswith(launch._ENV_DENY_PREFIX)], [])
        self.assertFalse(launch._env_forbidden("FOO"))

    def test_setting_sources_without_user(self):
        self.refused(Cfg(setting_sources="project, local"), "drops user settings")

    def test_no_claude(self):
        with mock.patch.object(shutil, "which", which_of()):
            self.refused(Cfg(), "`claude` is not on PATH")

    def test_local_lane_missing_its_program(self):
        with mock.patch.object(shutil, "which", which_of("claude")):
            self.refused(Cfg(lane="local"), "needs `%s` on PATH" % NEW_LANE)


class ResolvePlugin(Base):
    def test_plain_name_first_in_any_folder(self):
        (self.code / "tools-quill").mkdir()
        (self.plugins / "quill").mkdir()
        self.assertEqual(launch.resolve_plugin("quill"), self.plugins / "quill")

    def test_agentik_name_before_the_old(self):
        (self.code / "legacy-quill").mkdir()
        (self.plugins / "tools-quill").mkdir()
        self.assertEqual(launch.resolve_plugin("quill"), self.plugins / "tools-quill")

    def test_the_old_name_serves_alone(self):
        (self.plugins / "legacy-quill").mkdir()
        self.assertEqual(launch.resolve_plugin("quill"), self.plugins / "legacy-quill")

    def test_each_folder_in_turn(self):
        (self.code / "alpha").mkdir()
        (self.plugins / "alpha").mkdir()
        self.assertEqual(launch.resolve_plugin("alpha"), self.code / "alpha")

    def test_one_folder_below_the_first(self):
        self.checkout(self.code / "tree" / "alpha")
        self.checkout(self.plugins / "market" / "beta")
        self.assertEqual(launch.resolve_plugin("alpha"), self.code / "tree" / "alpha")
        self.assertIsNone(launch.resolve_plugin("beta"))

    def test_two_checkouts_raise(self):
        self.checkout(self.code / "tree" / "alpha")
        self.checkout(self.code / "other" / "alpha")
        with self.assertRaises(launch.LaunchError) as caught:
            launch.resolve_plugin("alpha")
        self.assertIn("more than one checkout", str(caught.exception))

    def test_a_path_name_stays_a_path(self):
        elsewhere = self.tmp / "elsewhere" / "alpha"
        elsewhere.mkdir(parents=True)
        self.assertEqual(launch.resolve_plugin(str(elsewhere)), elsewhere)
        (self.home / "mine").mkdir()
        self.assertEqual(launch.resolve_plugin("~/mine"), self.home / "mine")

    def test_f1_the_current_folder_never_supplies_a_bare_name(self):
        work = self.tmp / "work"
        (work / "myplug").mkdir(parents=True)
        here = os.getcwd()
        os.chdir(str(work))
        self.addCleanup(os.chdir, here)
        self.assertIsNone(launch.resolve_plugin("myplug"))
        l = launch.build(Cfg(plugins=["myplug"]))
        self.assertNotIn("--plugin-dir", l.argv)
        self.assertEqual(l.warnings, ["plugin 'myplug' not found; skipping"])
        # a name holding a slash, or opening `~`, is still a path
        self.assertEqual(launch.resolve_plugin("./myplug"), Path("myplug"))
        self.assertEqual(launch.resolve_plugin(str(work / "myplug")), work / "myplug")


    def test_f12_the_search_folders_follow_home_at_call_time(self):
        self.patch(mock.patch.object(launch, "PLUGIN_SEARCH", IMPORTED_SEARCH))
        later = self.tmp / "later"
        (later / "code" / "f12-probe").mkdir(parents=True)
        (later / ".claude" / "plugins" / "f12-other").mkdir(parents=True)
        with mock.patch.dict(os.environ, {"HOME": str(later)}):
            self.assertEqual(launch.resolve_plugin("f12-probe"), later / "code" / "f12-probe")
            self.assertEqual(launch.resolve_plugin("f12-other"),
                             later / ".claude" / "plugins" / "f12-other")
        self.assertIsNone(launch.resolve_plugin("f12-probe"))


    def test_n1_a_relative_home_gives_no_default_folder(self):
        # review 1 of M2, N1: HOME=rel would search rel/code under the current folder
        self.patch(mock.patch.object(launch, "PLUGIN_SEARCH", IMPORTED_SEARCH))
        (self.tmp / "rel" / "code" / "cwdplug").mkdir(parents=True)
        (self.tmp / "rel" / ".claude" / "plugins" / "cwdother").mkdir(parents=True)
        here = os.getcwd()
        os.chdir(str(self.tmp))
        self.addCleanup(os.chdir, here)
        with mock.patch.dict(os.environ, {"HOME": "rel"}):
            self.assertEqual(launch.plugin_search(), [])
            self.assertIsNone(launch.resolve_plugin("cwdplug"))
            self.assertIsNone(launch.resolve_plugin("cwdother"))
            l = launch.build(Cfg(plugins=["cwdplug"]))
            self.assertNotIn("--plugin-dir", l.argv)


    def test_n2_an_unknown_user_is_a_launch_error(self):
        # review 1 of M2, N2: expanduser's RuntimeError reached the CLI as a traceback
        for name in ("~nosuchuser-r1x", "~nosuchuser-r1x/plug"):
            with self.subTest(name=name):
                with self.assertRaises(launch.LaunchError) as cm:
                    launch.build(Cfg(plugins=[name]))
                self.assertIs(type(cm.exception), launch.LaunchError)
                self.assertIn(repr(name), str(cm.exception))


    def test_n3_no_name_dot_or_dotdot(self):
        # review 1 of M2, N3: '' resolved to the first search folder itself, '..' to its parent
        (self.code / "sub").mkdir()
        for name in ("", ".", "..", "sub/.", "sub/..", "~/..", "./", "../"):
            with self.subTest(name=name):
                with self.assertRaises(launch.LaunchError) as cm:
                    launch.resolve_plugin(name)
                self.assertIn(repr(name), str(cm.exception))
                with self.assertRaises(launch.LaunchError):
                    launch.build(Cfg(plugins=[name]))
        # a dot inside a name, or a trailing slash, is still a name
        (self.code / ".hidden").mkdir()
        (self.code / "a..b").mkdir()
        self.assertEqual(launch.resolve_plugin(".hidden"), self.code / ".hidden")
        self.assertEqual(launch.resolve_plugin("a..b"), self.code / "a..b")
        self.assertEqual(launch.resolve_plugin(str(self.code / "sub") + "/"), self.code / "sub")


    def test_fix2_n1_a_tilde_name_under_a_relative_home_is_not_found(self):
        # review 2 of M2, N1: `~` under HOME=rel or HOME='' resolved under the current folder
        self.patch(mock.patch.object(launch, "PLUGIN_SEARCH", IMPORTED_SEARCH))
        (self.tmp / "rel" / "cwdplug").mkdir(parents=True)
        (self.tmp / "cwdplug").mkdir()
        here = os.getcwd()
        os.chdir(str(self.tmp))
        self.addCleanup(os.chdir, here)
        for home, names in (("rel", ("~", "~/", "~/cwdplug")), ("", ("~/cwdplug",))):
            with mock.patch.dict(os.environ, {"HOME": home}):
                for name in names:
                    with self.subTest(home=home, name=name):
                        self.assertIsNone(launch.resolve_plugin(name))
                        l = launch.build(Cfg(plugins=[name]))
                        self.assertNotIn("--plugin-dir", l.argv)
                        self.assertEqual(l.warnings, ["plugin %r not found; skipping" % name])


    def test_fix2_n2_no_home_gives_no_search_folder(self):
        # review 2 of M2, N2: HOME='~' makes Path.home() raise RuntimeError on 3.12
        self.patch(mock.patch.object(launch, "PLUGIN_SEARCH", IMPORTED_SEARCH))
        with mock.patch.object(Path, "home", side_effect=RuntimeError("Could not determine home directory.")):
            self.assertEqual(launch.plugin_search(), [])
            self.assertIsNone(launch.resolve_plugin("p"))
            l = launch.build(Cfg(plugins=["p"]))
            self.assertEqual(l.warnings, ["plugin 'p' not found; skipping"])


    def test_fix2_n3_an_unreadable_search_folder_is_a_launch_error(self):
        # review 2 of M2, N3: is_dir's PermissionError reached the CLI as a traceback
        self.code.chmod(0)
        self.addCleanup(self.code.chmod, 0o755)
        for name in ("p", "quill"):
            with self.subTest(name=name):
                with self.assertRaises(launch.LaunchError) as cm:
                    launch.build(Cfg(plugins=[name]))
                self.assertIn(repr(name), str(cm.exception))


    def test_fix2_n4_a_search_folder_or_its_parent_is_no_plugin(self):
        # review 2 of M2, N4: `~` gave the home folder, the parent of ~/code
        for name in (str(self.code), str(self.plugins), str(self.tmp), str(self.tmp) + "/"):
            with self.subTest(name=name):
                with self.assertRaises(launch.LaunchError) as cm:
                    launch.resolve_plugin(name)
                self.assertIn(repr(name), str(cm.exception))
        self.patch(mock.patch.object(launch, "PLUGIN_SEARCH", IMPORTED_SEARCH))
        (self.home / "code").mkdir()
        (self.home / ".claude" / "plugins").mkdir(parents=True)
        (self.home / "mine").mkdir()
        for name in ("~", "~/", "~/code", "~/.claude", "~/.claude/plugins/", str(self.home)):
            with self.subTest(name=name):
                with self.assertRaises(launch.LaunchError) as cm:
                    launch.build(Cfg(plugins=[name]))
                self.assertIn(repr(name), str(cm.exception))
        self.assertEqual(launch.resolve_plugin("~/mine"), self.home / "mine")


class Process(Base):
    def test_scrub(self):
        env = {k: "1" for k in launch.SCRUB}
        env["KEEP"] = "2"
        self.assertEqual(launch.scrub(env), {"KEEP": "2"})
        self.assertIn("CLAUDECODE", launch.SCRUB)

    def test_depth(self):
        self.assertEqual(launch.depth({}), 0)
        self.assertEqual(launch.depth({launch.DEPTH_VAR: "  "}), 0)
        self.assertEqual(launch.depth({launch.DEPTH_VAR: " 2 "}), 2)
        self.assertIsNone(launch.depth({launch.DEPTH_VAR: "x1"}))
        self.assertIsNone(launch.depth({launch.DEPTH_VAR: "-1"}))
        self.assertIsNone(launch.depth({launch.DEPTH_VAR: "٢"}))   # a digit, not ASCII

    def test_exec_launch(self):
        seen = []
        env = {"CLAUDECODE": "1", "KEEP": "k", "HOME": str(self.home)}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(os, "execvpe", lambda *a: seen.append(a)):
            launch.exec_launch(launch.Launch("/bin-x/claude", ["--name", "f"], {"A": "b"}))
        self.assertEqual(seen, [("/bin-x/claude", ["/bin-x/claude", "--name", "f"],
                                 {"KEEP": "k", "HOME": str(self.home), "A": "b"})])

    def test_shell_preview_quotes(self):
        l = launch.Launch("/bin-x/claude", ["--name", "a b", "it's"], {"Z": "1", "A": "x y"})
        self.assertEqual(l.shell_preview(),
                         "A='x y' Z=1 /bin-x/claude --name 'a b' 'it'\"'\"'s'")
        self.assertEqual(launch.Launch("p").shell_preview(), "p")


class ProtocolNames(unittest.TestCase):
    def test_launch_config_lists_what_build_reads(self):
        import ast
        import inspect
        tree = ast.parse(inspect.getsource(launch))
        read, listed = set(), set()
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in ("build", "_system_note"):
                read |= {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)
                         and isinstance(n.value, ast.Name) and n.value.id == "cfg"}
            if isinstance(node, ast.ClassDef) and node.name == "LaunchConfig":
                listed = {getattr(n, "name", None) or n.target.id for n in node.body
                          if isinstance(n, (ast.AnnAssign, ast.FunctionDef))}
        self.assertEqual(read, listed)
        self.assertEqual({f for f in Cfg.__dataclass_fields__} | {"validate"}, listed)


if __name__ == "__main__":
    unittest.main()
