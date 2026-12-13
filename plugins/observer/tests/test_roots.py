"""The three state roots (observer-r1 section 4)."""
import os
import tempfile
import unittest
from unittest import mock

from observer import roots

# (the resolver, its env override, its agentik name, its old name or None)
ROOTS = (
    (roots.session_root, roots.SESSION_ENV, roots.SESSION_NAME, roots.SESSION_OLD),
    (roots.relay_root, roots.RELAY_ENV, roots.RELAY_NAME, roots.RELAY_OLD),
    (roots.harness_root, roots.HARNESS_ENV, roots.HARNESS_NAME, None),
    (roots.observer_root, roots.OBSERVER_ENV, roots.OBSERVER_NAME, None),
)
OVERRIDES = (roots.SESSION_ENV, roots.RELAY_ENV, roots.HARNESS_ENV, roots.OBSERVER_ENV)


class TestRoots(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "state")
        os.makedirs(self.home)
        env = mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.home})
        env.start()
        self.addCleanup(env.stop)
        for name in OVERRIDES:
            os.environ.pop(name, None)

    def make(self, name):
        path = os.path.join(self.home, name)
        os.makedirs(path)
        return path

    def test_the_name_wins_when_both_exist(self):
        for resolver, _env, name, old in ROOTS:
            with self.subTest(name=name):
                new = os.path.join(self.home, name)
                os.makedirs(new, exist_ok=True)
                if old:
                    os.makedirs(os.path.join(self.home, old), exist_ok=True)
                self.assertEqual(resolver(), new)

    def test_the_old_name_when_only_it_exists(self):
        for resolver, _env, name, old in ROOTS:
            if old is None:
                continue
            with self.subTest(name=name):
                old_path = self.make(old)
                self.assertEqual(resolver(), old_path)

    def test_the_override_wins_over_both(self):
        for resolver, env, name, old in ROOTS:
            with self.subTest(name=name):
                os.makedirs(os.path.join(self.home, name), exist_ok=True)
                if old:
                    os.makedirs(os.path.join(self.home, old), exist_ok=True)
                elsewhere = os.path.join(self.tmp.name, "elsewhere-" + name)
                with mock.patch.dict(os.environ, {env: elsewhere}):
                    self.assertEqual(resolver(), elsewhere)

    def test_the_name_absent_when_neither_exists(self):
        for resolver, _env, name, _old in ROOTS:
            with self.subTest(name=name):
                self.assertEqual(resolver(), os.path.join(self.home, name))
                self.assertFalse(os.path.exists(resolver()))

    def test_an_empty_override_is_unset(self):
        for resolver, env, name, _old in ROOTS:
            with self.subTest(name=name):
                with mock.patch.dict(os.environ, {env: ""}):
                    self.assertEqual(resolver(), os.path.join(self.home, name))

    def test_without_xdg_the_home_state_folder(self):
        os.environ.pop("XDG_STATE_HOME")
        with mock.patch.dict(os.environ, {"HOME": self.tmp.name}):
            self.assertEqual(roots.state_home(), os.path.join(self.tmp.name, ".local", "state"))
            self.assertEqual(roots.observer_root(),
                             os.path.join(self.tmp.name, ".local", "state", roots.OBSERVER_NAME))

    def test_agy_data_dir_override_and_default(self):
        with mock.patch.dict(os.environ, {"HOME": self.tmp.name}, clear=False):
            os.environ.pop(roots.AGY_DATA_ENV, None)
            self.assertEqual(roots.agy_data_dir(),
                             os.path.join(self.tmp.name, ".gemini", "antigravity-cli"))
            custom = os.path.join(self.tmp.name, "custom-agy")
            with mock.patch.dict(os.environ, {roots.AGY_DATA_ENV: custom}):
                self.assertEqual(roots.agy_data_dir(), custom)
            with mock.patch.dict(os.environ, {roots.AGY_DATA_ENV: ""}):
                self.assertEqual(roots.agy_data_dir(),
                                 os.path.join(self.tmp.name, ".gemini", "antigravity-cli"))

    def test_resolve_agents_precedence(self):
        arg_dir = os.path.join(self.tmp.name, "arg-agents")
        env_dir = os.path.join(self.tmp.name, "env-agents")
        xdg_dir = os.path.join(self.home, roots.AGENTS_NAME)
        # Explicit arg wins over env and disk
        self.assertEqual(
            roots.resolve_agents(arg=arg_dir, env={roots.AGENTS_ENV: env_dir, "XDG_STATE_HOME": self.home}),
            (arg_dir, roots.BY_ARG),
        )
        # Env wins over disk/default
        os.makedirs(xdg_dir, exist_ok=True)
        self.assertEqual(
            roots.resolve_agents(env={roots.AGENTS_ENV: env_dir, "XDG_STATE_HOME": self.home}),
            (env_dir, roots.BY_ENV),
        )
        # Empty env falls through to existing XDG state dir
        self.assertEqual(
            roots.resolve_agents(env={roots.AGENTS_ENV: "", "XDG_STATE_HOME": self.home}),
            (xdg_dir, roots.BY_NAME),
        )
        # Absent dir returns BY_DEFAULT and creates nothing
        absent_base = os.path.join(self.tmp.name, "absent-base")
        self.assertEqual(
            roots.resolve_agents(env={"XDG_STATE_HOME": absent_base}),
            (os.path.join(absent_base, roots.AGENTS_NAME), roots.BY_DEFAULT),
        )
        self.assertFalse(os.path.exists(absent_base))
        with mock.patch.dict(os.environ, {roots.AGENTS_ENV: env_dir}):
            self.assertEqual(roots.agents_root(), env_dir)

    def test_nothing_is_created(self):
        for resolver, *_ in ROOTS:
            resolver()
        self.assertEqual(os.listdir(self.home), [])


if __name__ == "__main__":
    unittest.main()
