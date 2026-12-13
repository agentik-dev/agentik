"""Which folders are source checkouts, and how often `update` pulls a repo (row mr2-harness,
review 1: F1 and N3).

F1: a folder is a checkout only where it holds its own `.git`, or where the `components.tsv` at
its work tree's top lists it as a component. A plain folder named for a sibling tool, inside an
outer repo, is not recorded, and `update` never pulls the outer repo for it.

N3: where two tools resolve to one repo, `update` pulls that repo once. A repo is known by its
top folder's identity, not its path's text, so two spellings of one folder on a case-insensitive
volume are one repo.
"""

import json
import os
import shutil
import subprocess
import tempfile
import types
import unittest
from unittest import mock

from agentik_suite import checkouts, update
from agentik_suite.checkouts import (
    detect_checkouts,
    git_clean_and_upstream,
    load_recorded_sources,
    record_sources,
    state_sources_path,
)

GIT_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

COMPONENTS = (
    "# name\tprefix\tsource\n"
    "harness\tplugins/tool-h\tagentik-harness\n"
    "observer\tplugins/tool-o\tagentik-observer\n"
)


def _case_insensitive(folder):
    """True where `folder` lies on a volume that folds case."""
    probe = tempfile.mkdtemp(prefix="caseprobe-", dir=folder)
    try:
        return os.path.isdir(os.path.join(folder, os.path.basename(probe).upper()))
    finally:
        shutil.rmtree(probe, True)


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _git_init(path):
    os.makedirs(path, exist_ok=True)
    subprocess.run(["git", "-C", path, "init", "-q"], env=GIT_ENV, check=True)


class _Base(unittest.TestCase):

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="agentik-harness-mr2-src-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.empty_bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.empty_bin)
        self.env = {"HOME": self.home, "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
                    "XDG_CONFIG_HOME": os.path.join(self.tmp, "config"), "PATH": self.empty_bin}

    def record(self, sources):
        _write(state_sources_path(self.env), json.dumps(sources))


class PlainFolderIsNoCheckoutTest(_Base):
    """F1, from review 1's reproduction: a harness clone and a plain `agentik-observer` folder,
    both inside an unrelated outer work tree."""

    def setUp(self):
        super().setUp()
        self.outer = os.path.join(self.tmp, "outer")
        _git_init(self.outer)
        self.harness = os.path.join(self.outer, "agentik-harness")
        self.lib = os.path.join(self.harness, "plugin", "lib")
        _write(os.path.join(self.lib, "agentik-tool.conf"), "tool_name=agentik-harness\n")
        _git_init(self.harness)
        self.plain = os.path.join(self.outer, "agentik-observer")
        os.makedirs(self.plain)

    def test_the_plain_sibling_is_not_detected(self):
        self.assertEqual(detect_checkouts(self.lib, self.env), {"agentik-harness": self.harness})

    def test_the_plain_sibling_is_not_recorded(self):
        record_sources(self.lib, self.env)
        self.assertEqual(load_recorded_sources(self.env), {"agentik-harness": self.harness})

    def test_a_recorded_plain_folder_is_dropped(self):
        self.record({"agentik-harness": self.harness, "agentik-observer": self.plain})
        self.assertEqual(load_recorded_sources(self.env), {"agentik-harness": self.harness})

    def test_the_outer_repo_is_never_judged_for_it(self):
        env = dict(self.env, PATH=os.path.dirname(shutil.which("git")))
        self.assertEqual(git_clean_and_upstream(self.plain, env),
                         (False, "git or checkout unavailable"))

    def test_a_clone_with_its_own_git_is_still_a_checkout(self):
        _git_init(self.plain)
        self.assertEqual(detect_checkouts(self.lib, self.env),
                         {"agentik-harness": self.harness, "agentik-observer": self.plain})


class ListedComponentIsCheckoutTest(_Base):
    """F1: a folder `components.tsv` lists at its work tree's top is a checkout; one it does not
    list is not, whatever its name."""

    def setUp(self):
        super().setUp()
        self.top = os.path.join(self.tmp, "mono")
        _git_init(self.top)
        _write(os.path.join(self.top, "components.tsv"), COMPONENTS)
        self.harness = os.path.join(self.top, "plugins", "tool-h")
        self.observer = os.path.join(self.top, "plugins", "tool-o")
        _write(os.path.join(self.harness, "plugin", "lib", "agentik-tool.conf"), "tool_name=agentik-harness\n")
        _write(os.path.join(self.observer, "pyproject.toml"), '[project]\nname = "agentik-observer"\n')

    def test_recorded_components_are_kept(self):
        self.record({"agentik-harness": self.harness, "agentik-observer": self.observer})
        self.assertEqual(load_recorded_sources(self.env),
                         {"agentik-harness": self.harness, "agentik-observer": self.observer})

    def test_an_unlisted_folder_named_for_a_tool_is_dropped(self):
        stray = os.path.join(self.top, "plugins", "agentik-observer")
        _write(os.path.join(stray, "pyproject.toml"), '[project]\nname = "agentik-observer"\n')
        self.record({"agentik-harness": self.harness, "agentik-observer": stray})
        self.assertEqual(load_recorded_sources(self.env), {"agentik-harness": self.harness})

    def test_the_repo_top_with_its_git_is_a_checkout(self):
        self.record({"agentik-harness": self.top})
        self.assertEqual(load_recorded_sources(self.env), {"agentik-harness": self.top})

    def test_a_listed_component_is_known_by_identity_not_text(self):
        if not _case_insensitive(self.tmp):
            self.skipTest("the temporary folder's volume is case-sensitive")
        spelled = os.path.join(self.top, "PLUGINS", "Tool-O")
        self.record({"agentik-observer": spelled})
        self.assertEqual(load_recorded_sources(self.env), {"agentik-observer": spelled})


class _Term:
    quiet = True

    def __init__(self):
        self.lines = []

    def line(self, *args, **kw):
        self.lines.append((args, kw))


def _updater(env, sources):
    up = object.__new__(update.Update)
    up.t, up.env, up.o, up.cmd = _Term(), env, {"json": True}, None
    up.sources, up.nouns, up.home = dict(sources), [], env["HOME"]
    return up


class OneRepoPulledOnceTest(_Base):
    """N3: two tools of one repo, one pull; two repos, two pulls."""

    def setUp(self):
        super().setUp()
        self.top = os.path.join(self.tmp, "mono")
        _git_init(self.top)
        _write(os.path.join(self.top, "components.tsv"), COMPONENTS)
        self.harness = os.path.join(self.top, "plugins", "tool-h")
        self.observer = os.path.join(self.top, "plugins", "tool-o")
        os.makedirs(self.harness)
        os.makedirs(self.observer)
        self.pulls = []
        clean = mock.patch.object(checkouts, "git_clean_and_upstream", return_value=(True, None))
        pull = mock.patch.object(checkouts, "pull_ff_only", side_effect=self._pull)
        for p in (clean, pull):
            p.start()
            self.addCleanup(p.stop)

    def _pull(self, repo, env, timeout=30):
        self.pulls.append(repo)
        return 0, ""

    def refresh(self, sources):
        up = _updater(self.env, sources)
        ran = []
        up._refresh_sources(ran, [])
        return [r["command"] for r in ran if "pull --ff-only" in r["command"]]

    def planned(self, sources):
        steps = _updater(self.env, sources).source_steps()
        return [s["command"] for s in steps if "pull --ff-only" in (s["command"] or "")]

    def test_two_components_of_one_repo_pull_it_once(self):
        ran = self.refresh({"agentik-harness": self.harness, "agentik-observer": self.observer})
        self.assertEqual(len(self.pulls), 1, self.pulls)
        self.assertEqual(len(ran), 1, ran)

    def test_the_plan_shows_one_pull_for_one_repo(self):
        planned = self.planned({"agentik-harness": self.harness, "agentik-observer": self.observer})
        self.assertEqual(len(planned), 1, planned)

    def test_two_clones_pull_twice(self):
        other = os.path.join(self.tmp, "agentik-observer")
        _git_init(other)
        self.refresh({"agentik-harness": self.harness, "agentik-observer": other})
        self.assertEqual(sorted(self.pulls), sorted([self.harness, other]))
        self.assertEqual(len(self.planned({"agentik-harness": self.harness, "agentik-observer": other})), 2)

    def test_one_repo_spelled_two_ways_is_pulled_once(self):
        if not _case_insensitive(self.tmp):
            self.skipTest("the temporary folder's volume is case-sensitive")
        spelled = os.path.join(os.path.dirname(self.top), "MONO", "plugins", "tool-o")
        self.refresh({"agentik-harness": self.harness, "agentik-observer": spelled})
        self.assertEqual(len(self.pulls), 1, self.pulls)


if __name__ == "__main__":
    unittest.main()
