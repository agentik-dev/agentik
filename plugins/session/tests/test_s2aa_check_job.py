"""Row s2aa-gate-checkout, packet 2, part A: the check's job runs in a checkout of the queued
commit where `gate.checkout: commit` stands at main, and its record says so.

Every repository, queue, home, cache and virtualenv is made up, under the test's temp folder. The
runner is the gate's own, in this process, and each job a real one. The recipe writes what it saw
in `out`, outside the tree, and runs `out/hook` there where a test put one."""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from agentik_runner import checkout, land as runner_land
from claude_session import gate, land, publish, unattended, yamlsubset
import test_nw5_check_proof as nw5
from test_nw5_check_proof import Box, git, ok, run

CONFIG = ".claude/agentik/config.yaml"
ON = "gate:\n  checkout: commit\n"
OFF = "gate:\n  other: 1\n"
GID = "20261219-101112-7"
FORM_KEYS = (nw5.KEYS - {"links", "subdirectory"}) | {"checkout"}
SHA = "a" * 40


class Commit(Box):
    """`Box` with a recipe that tells where it ran, and `key` to write main's config."""

    def __init__(self, tmp):
        super().__init__(tmp)
        o = self.out
        (self.tree / ".gitignore").write_text(".claude/worktrees/\n.venv\n.venv-floor\nignored\n")
        (self.tree / "Makefile").write_text(
            "TAKEN ?= own\n"
            "check:\n\t@echo run >> %s/count\n\t@pwd -P > %s/pwd\n\t@env > %s/env\n"
            "\t@git rev-parse HEAD refs/heads/main > %s/revs\n"
            "\t@if [ -e %s/hook ]; then sh %s/hook; fi\n"
            "hygiene:\n\t@test ! -e %s/hyg-red\nhygiene-range:\n\t@true\n" % ((o,) * 7))
        git(self.tree, "add", "Makefile", ".gitignore")
        self.sha = self.commit("more.txt", "more\n")
        self.cache = tmp / "cache"
        self.serve = gate.spawn_serve

    def key(self, text):
        """main's own config: `text`, or None for no such file."""
        path = self.path / CONFIG
        if text is None:
            git(self.path, "rm", "-qf", CONFIG)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            git(self.path, "add", "-f", CONFIG)
        git(self.path, "commit", "-qm", "main: the key")
        return self.main()

    def join_main(self):
        """main merged into the branch, as a landing asks."""
        git(self.tree, "merge", "-q", "-m", "work: main merged", "main")
        self.sha = git(self.tree, "rev-parse", "HEAD")

    def hook(self, *lines):
        (self.out / "hook").write_text("\n".join(lines) + "\n")

    def said(self, name):
        return (self.out / name).read_text().split("\n")[:-1]

    def seen_env(self):
        return dict(ln.split("=", 1) for ln in self.said("env") if "=" in ln)

    def result(self, gid):
        return json.loads(Path(gate.result_path(self.root, gid)).read_text())

    def log(self, gid):
        return (gate.entry_dir(self.root, gid) / "log").read_text()

    def folders(self):
        """Every checkout that stands."""
        top = Path(checkout.root_for(str(self.root), os.environ))
        return sorted(p.name for p in top.iterdir()) if top.is_dir() else []

    def venv(self, name=".venv", at=None):
        """A small made-up virtualenv of a real one's shape, in the main checkout."""
        top = (at or self.path) / name
        (top / "bin").mkdir(parents=True)
        (top / "pyvenv.cfg").write_text("home = /usr/bin\n")
        (top / "bin" / "python3.12").symlink_to("/usr/bin/true")
        (top / "bin" / "python").symlink_to("python3.12")
        return top

    def kept(self, **kw):
        a = {"tree": str(self.tree), "head": git(self.tree, "rev-parse", "HEAD"),
             "ours": self.main(), "main": True, **kw}
        return land.kept_check(self.root, str(self.path), a["tree"], "work", a["head"],
                               a["head"], a["ours"], main=a["main"])


@pytest.fixture
def box(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = t\n\temail = session-test\n[commit]\n\tgpgsign = false\n"
                   "[maintenance]\n\tauto = false\n[gc]\n\tauto = 0\n")  # no background repack while cloned
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in nw5.EIGHT + (nw5.DROP, land.FRESH, "TAKEN"):
        monkeypatch.delenv(name, raising=False)

    def serve_now(root, popen=None):
        if not gate.entries(root):
            return False
        gate.serve(root, gate.Fx(idle=0, poll=0.05))
        return True
    monkeypatch.setattr(gate, "spawn_serve", serve_now)
    return Commit(tmp_path)


@pytest.fixture
def on(box):
    box.key(ON)
    return box


def queued(box, monkeypatch, *extra, rc=0):
    """Queue a check with no runner: (its entry or None, stderr)."""
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: False)
    before = {e["id"] for e in gate.entries(box.root)}
    code, out, err = run("gate", "run", str(box.tree), "--check", *extra)
    monkeypatch.setattr(gate, "spawn_serve", box.serve)
    assert code == rc, (out, err)
    new = [e for e in gate.entries(box.root) if e["id"] not in before]
    return (new[0] if new else None), err


def words(box, sha=None):
    return [*gate.self_argv(), *gate.CHECK_JOB, os.path.realpath(box.tree), sha or box.sha,
            os.path.realpath(box.path / ".git")]


def one_word(box):
    return [*gate.self_argv(), *gate.CHECK_JOB, os.path.realpath(box.tree)]


# B3, P2-1: the key.

def entry_at(box, what):
    """A commit whose entry at the config's path is `what`: (mode, bytes), None for no entry."""
    if what is None:
        tree = git(box.path, "hash-object", "-w", "-t", "tree", "/dev/null")
        return git(box.path, "commit-tree", "-m", "x", tree)
    mode, data = what
    raw = box.tmp / "raw"
    raw.write_bytes(data)
    sha = git(box.path, "hash-object", "-w", "--no-filters", str(raw))
    kind = "blob"
    if mode == "040000":
        raw.write_text("100644 blob %s\tfile\n" % sha)
        sha, kind = _mktree(box, raw), "tree"
    for name in ("config.yaml", "agentik", ".claude"):
        raw.write_text("%s %s %s\t%s\n" % (mode, kind, sha, name))
        mode, kind, sha = "040000", "tree", _mktree(box, raw)
    return git(box.path, "commit-tree", "-m", "x", sha)


def _mktree(box, raw):
    with open(raw) as fh:
        return subprocess.run(["git", "mktree"], cwd=box.path, stdin=fh, check=True,
                              stdout=subprocess.PIPE, text=True).stdout.strip()


# A flow value that session reads, and the gate has no concern with (P2-17).
FLOW = "session:\n  ceilings_1m: {context: 400000, turns: 400}\n"
GOOD = {"a flow value and no key": (FLOW.encode(), False),
        "a flow value and the key off": ((FLOW + OFF).encode(), False),
        "a flow value and the key on": ((FLOW + ON).encode(), True),
        "key on, in a flow mapping": (b"gate: {checkout: commit}\n", True),
        "a flow mapping with no key": (b"gate: {check_drop: A}\n", False),
        "a list of block mappings": (b"made:\n  - a: 1\n    b: 2\n" + ON.encode(), True),
        "key on": (ON.encode(), True), "key on, quoted": (b"gate:\n  checkout: 'commit'\n", True),
        "key on, with comments": (b"# c\nrelay:\n  a: 1\ngate:\n  checkout: commit  # x\n", True),
        "an empty file": (b"", False), "no section": (b"relay:\n  a: 1\n", False),
        "an empty section": (b"gate:\n", False), "no key": (OFF.encode(), False),
        "a key no reader of it judges": (b"made_up: 1\n" + ON.encode(), True)}
BAD = {"another value": ("100644", b"gate:\n  checkout: worktree\n"),
       "the value in another case": ("100644", b"gate:\n  checkout: Commit\n"),
       "no value": ("100644", b"gate:\n  checkout:\n"),
       "true": ("100644", b"gate:\n  checkout: true\n"),
       "a list for gate": ("100644", b"gate:\n  - checkout\n"),
       "a word for gate": ("100644", b"gate: commit\n"),
       "another value, in a flow mapping": ("100644", b"gate: {checkout: other}\n"),
       "does not parse": ("100644", b"gate: {checkout: commit\n"),
       "no reader parses it, the key aside": ("100644", b"made: [1, 2\n" + ON.encode()),
       "the key twice": ("100644", (ON + "  checkout: commit\n").encode()),
       "not UTF-8": ("100644", b"# \xff\n" + ON.encode()),
       "a link": ("120000", b"elsewhere.yaml"),
       "a link whose target parses": ("120000", ON.encode()), "a folder": ("040000", b"x")}


@pytest.mark.parametrize("case", sorted(GOOD))
def test_b3_the_key_is_read(box, case):
    data, want = GOOD[case]
    assert land.commit_form(str(box.tree), entry_at(box, ("100644", data))) is want


def test_b3_no_blob_and_no_main_are_todays_form(box):
    assert land.commit_form(str(box.tree), entry_at(box, None)) is False
    assert land.commit_form(str(box.tree), None) is False


def test_b3_a_file_that_is_executable_is_a_regular_file(box):
    assert land.commit_form(str(box.tree), entry_at(box, ("100755", ON.encode()))) is True


@pytest.mark.parametrize("case", sorted(BAD))
def test_b3_a_bad_key_is_refused_and_queues_nothing(box, monkeypatch, case):
    sha = entry_at(box, BAD[case])
    with pytest.raises(checkout.CheckoutError) as red:
        land.commit_form(str(box.tree), sha)
    assert red.value.code == 2 and CONFIG in red.value.note
    git(box.path, "update-ref", "refs/heads/main", sha)
    entry, err = queued(box, monkeypatch, rc=2)
    assert entry is None and CONFIG in err and box.count() == 0 and not box.folders()


@pytest.mark.parametrize("case", ["does not parse", "no reader parses it, the key aside"])
def test_b3_what_does_not_parse_is_what_session_refuses_too(case):
    with pytest.raises(yamlsubset.YAMLSubsetError):
        yamlsubset.load(BAD[case][1].decode())


def test_b3_a_flow_value_and_no_key_is_todays_job(box):
    """P2-17: `gate run --check` of a main whose file session reads, no key in it."""
    box.key(FLOW)
    gid = box.check()
    assert box.result(gid)["command"] == one_word(box)
    assert set(box.record(gid)) == nw5.KEYS and box.said("pwd") == [os.path.realpath(box.tree)]
    assert not (box.cache / "agentik" / "gate-checkouts").exists()
    assert "gate.checkout" not in box.log(gid)


def test_b3_no_local_main_queues_todays_form(on, monkeypatch):
    git(on.path, "branch", "-m", "main", "trunk")
    assert land.main_commit(str(on.tree)) is None
    assert queued(on, monkeypatch)[0]["command"] == one_word(on)


def test_b3_an_unborn_main_queues_todays_form(on, monkeypatch):
    git(on.path, "update-ref", "-d", "refs/heads/main")
    assert git(on.path, "symbolic-ref", "HEAD") == "refs/heads/main"
    assert land.main_commit(str(on.path)) is None
    assert queued(on, monkeypatch)[0]["command"] == one_word(on)


def test_b3_a_branch_below_the_name_is_not_main(on, monkeypatch):
    git(on.path, "branch", "-m", "main", "trunk")
    git(on.path, "branch", "main/next", "trunk")
    assert land.main_commit(str(on.tree)) is None
    assert queued(on, monkeypatch)[0]["command"] == one_word(on)


UNREAD = {"a missing object": "1" * 40, "garbage": "not a sha"}


@pytest.mark.parametrize("case", sorted(UNREAD))
def test_b3_a_main_that_cannot_be_read_is_refused_and_queues_nothing(on, monkeypatch, case):
    """P2-12: no main is proved, never assumed."""
    (on.path / ".git" / "refs" / "heads" / "main").write_text(UNREAD[case] + "\n")
    with pytest.raises(checkout.CheckoutError) as red:
        land.main_commit(str(on.tree))
    assert red.value.code == 2 and land.MAIN in red.value.note
    entry, err = queued(on, monkeypatch, rc=2)
    assert entry is None and land.MAIN in err and on.count() == 0 and not on.folders()


def other_owner(box, monkeypatch, *allowed, more=""):
    """Every repository is another user's from here: git's own test switch, set by a `git` on
    PATH. The user's configuration allows the folders `allowed`."""
    shim = box.tmp / "shim"
    shim.mkdir()
    (shim / "git").write_text("#!/bin/sh\nGIT_TEST_ASSUME_DIFFERENT_OWNER=1 exec %s \"$@\"\n"
                              % shutil.which("git"))
    (shim / "git").chmod(0o755)
    with open(os.environ["GIT_CONFIG_GLOBAL"], "a") as fh:
        fh.write("[safe]\n" + more)
        fh.writelines("\tdirectory = %s\n" % os.path.realpath(at) for at in allowed)
    monkeypatch.setenv("PATH", "%s:%s" % (shim, os.environ["PATH"]))


def test_b3_another_owners_repository_that_nothing_allows_is_refused(on, monkeypatch):
    other_owner(on, monkeypatch)
    with pytest.raises(checkout.CheckoutError) as red:
        land.main_commit(str(on.tree))
    assert red.value.code == 2 and "ownership" in red.value.note
    entry, _ = queued(on, monkeypatch, rc=2)
    assert entry is None and on.count() == 0


def test_b3_another_owners_repository_that_the_user_allows_is_todays_with_the_key_off(
        box, monkeypatch):
    box.key(OFF)
    other_owner(box, monkeypatch, box.tree, box.path)
    assert land.main_commit(str(box.tree)) == box.main()
    entry, _ = queued(box, monkeypatch)
    assert entry["command"] == one_word(box) and entry["repo"] == os.path.realpath(box.tree)
    gate.serve(box.root, gate.Fx(idle=0, poll=0.05))
    gid = entry["id"]
    rec = box.record(gid)
    assert box.said("pwd") == [os.path.realpath(box.tree)] and box.result(gid)["exit"] == 0
    assert set(rec) == nw5.KEYS and rec["clean"] is True
    assert (rec["head"], rec["main"]) == (box.sha, box.main())
    assert box.kept(main=False) == (gid, "")


@pytest.mark.parametrize("allowed", ["its folders", "every folder"])
def test_b3_another_owners_repository_never_runs_in_place_with_the_key_on(
        on, monkeypatch, allowed):
    """No checkout can be made of it, so it is refused: at the queue, and in a job queued before."""
    sha = on.main()
    if allowed == "its folders":
        other_owner(on, monkeypatch, on.tree, on.path)
    else:
        other_owner(on, monkeypatch, more="\tdirectory = *\n")
    assert land.main_commit(str(on.tree)) == sha and land.commit_form(str(on.tree), sha) is True
    entry, err = queued(on, monkeypatch, rc=2)
    assert entry is None and "another user" in err and on.count() == 0
    e = gate.enqueue(on.root, os.path.realpath(on.tree), words(on), dict(os.environ), [], 600, "",
                     None, time.time())
    gate.serve(on.root, gate.Fx(idle=0, poll=0.05))
    assert on.result(e["id"])["exit"] == 2 and on.count() == 0 and not on.folders()
    assert "check: red checkout exit 2: " in on.log(e["id"])


def test_b3_the_key_is_read_with_the_users_safe_directories_alone(on, monkeypatch):
    """`safe.bareRepository` would refuse the read, and stands in the same section."""
    bare = on.tmp / "b.git"
    git(on.tmp, "clone", "-q", "--bare", str(on.path), str(bare))
    sha = on.main()
    other_owner(on, monkeypatch, bare, more="\tbareRepository = explicit\n")
    assert subprocess.run(["git", "rev-parse", "refs/heads/main"], cwd=bare,
                          capture_output=True).returncode == 128
    assert land.main_commit(str(bare)) == sha and land.commit_form(str(bare), sha) is True


def test_b3_an_empty_safe_directory_takes_back_those_before_it(on, monkeypatch):
    """The values reach git in their order, the empty one that ends a list among them."""
    other_owner(on, monkeypatch, on.tree, more="\tdirectory = *\n\tdirectory =\n")
    assert land.main_commit(str(on.tree)) is not None
    with pytest.raises(checkout.CheckoutError):
        land.main_commit(str(on.path))


def test_b3_the_systems_safe_directory_is_carried_to_the_keys_read(on, monkeypatch):
    """P2-15: git honours the system's as it does the user's, who allows nothing here."""
    sha = on.main()
    other_owner(on, monkeypatch)
    with pytest.raises(checkout.CheckoutError):
        land.main_commit(str(on.tree))
    system = on.tmp / "system"
    system.write_text("[safe]\n\tdirectory = *\n")
    monkeypatch.delenv("GIT_CONFIG_NOSYSTEM")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", str(system))
    assert land.main_commit(str(on.tree)) == sha and land.commit_form(str(on.tree), sha) is True


@pytest.mark.parametrize("at_main", [ON, OFF])
@pytest.mark.parametrize("where", ["branch", "index", "disk"])
def test_b3_main_alone_decides(box, at_main, where):
    box.key(at_main)
    for top in (box.path, box.tree):
        path = top / CONFIG
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(OFF if at_main == ON else ON)
        if where != "disk":
            git(top, "add", "-f", CONFIG)
    if where == "branch":
        git(box.tree, "commit", "-qm", "work: the opposite")
    for top in (box.path, box.tree):
        assert land.commit_form(str(top), land.main_commit(str(top))) is (at_main == ON)


# B4: place().

def test_b4_place_answers_in_place_with_the_key_off(box):
    main = box.key(OFF)
    for checks in (land.SessionChecks(), runner_land.PlainChecks()):
        assert checks.place(str(box.path), box.sha, main, box.root, GID) is None
    box.key(ON)
    assert runner_land.PlainChecks().place(str(box.path), box.sha, box.main(), box.root, GID) \
        is None
    assert not box.folders()


def test_b4_place_makes_the_checkout_at_the_pinned_main(on):
    """The virtualenvs' names come from the commit's own `components.tsv`, not the worktree's."""
    on.venv()
    on.venv(at=on.path / "sub")
    on.venv(at=on.path / "other")
    (on.tree / "sub").mkdir()
    (on.tree / "other").mkdir()
    (on.tree / "other" / "f").write_text("f\n")
    (on.tree / "sub" / "f").write_text("f\n")
    git(on.tree, "add", "sub/f", "other/f")
    on.sha = on.commit("components.tsv", "one\tsub\tx\n")
    (on.tree / "components.tsv").write_text("one\tother\tx\n")
    pinned = on.main()
    on.commit("later", "x\n", cwd=on.path)
    made = land.SessionChecks().place(str(on.tree), on.sha, pinned, on.root, GID)
    try:
        assert (made.name, made.sha, made.main) == (GID, on.sha, pinned)
        assert git(made.tree, "rev-parse", "HEAD", "refs/heads/main").split() == [on.sha, pinned]
        assert sorted(made.venvs) == [".venv", "sub/.venv"]
        assert made.path.startswith(str(on.cache.resolve()))
    finally:
        assert made.remove() is True


def test_b4_the_module_is_imported_where_it_is_used():
    code = ("import sys; import claude_session.land, claude_session.gate; "
            "sys.exit('agentik_runner.checkout' in sys.modules)")
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


# B5: the queue.

def test_b5_the_key_on_queues_the_three_words(on, monkeypatch):
    entry, _ = queued(on, monkeypatch)
    assert entry["command"] == words(on) and entry["repo"] == os.path.realpath(on.tree)
    assert gate.commit_check(entry["command"]) == (os.path.realpath(on.tree), on.sha,
                                                   os.path.realpath(on.path / ".git"))


def test_b5_dirt_and_marks_still_refuse(on, monkeypatch):
    (on.tree / "stray.txt").write_text("stray\n")
    entry, err = queued(on, monkeypatch, rc=2)
    assert entry is None and "is not clean" in err
    (on.tree / "stray.txt").unlink()
    for flag in ("--skip-worktree", "--assume-unchanged"):
        git(on.tree, "update-index", flag, "new.txt")
        entry, err = queued(on, monkeypatch, rc=2)
        assert entry is None and "index entries marked" in err
        git(on.tree, "update-index", "--no" + flag[1:], "new.txt")
    assert queued(on, monkeypatch)[0] is not None


def test_b5_a_folder_below_the_top_is_refused_with_the_key_on(on, monkeypatch):
    (on.tree / "sub").mkdir()
    on.sha = on.commit("sub/Makefile", "check:\n\t@true\n")
    top, on.tree = on.tree, on.tree / "sub"
    entry, err = queued(on, monkeypatch, rc=2)
    assert entry is None and str(top.resolve()) in err


@pytest.mark.parametrize("by", ["another letter case", "a link"])
def test_b5_another_name_of_the_worktree_is_the_worktree(box, by):
    """The record names the folder that today's does."""
    if by == "a link":
        other = box.tmp / "byway"
        other.symlink_to(box.tree)
    else:
        other = box.tree.with_name("WORK")
        if not other.is_dir():
            pytest.skip("this volume does not fold case")
    seen = []
    for key in (OFF, ON):
        box.key(key)
        gid = box.check(other)
        assert box.result(gid)["exit"] == 0, box.log(gid)
        seen.append(box.record(gid))
    assert seen[0]["worktree"] == seen[1]["worktree"] == os.path.realpath(other)
    assert set(seen[0]) == nw5.KEYS and set(seen[1]) == FORM_KEYS


def test_b5_the_key_off_is_todays_job(box, monkeypatch):
    """The command, the folder, the environment and the record, as at the base."""
    box.key(OFF)
    entry, _ = queued(box, monkeypatch)
    assert entry["command"] == one_word(box)
    seen, popen = [], gate.Fx().popen

    def spawn(argv, **kw):
        seen.append((list(argv), kw["cwd"]))
        return popen(argv, **kw)

    gate.serve(box.root, gate.Fx(idle=0, poll=0.05, popen=spawn))
    here = os.path.realpath(box.tree)
    assert seen == [(one_word(box), here)] and box.said("pwd") == [here]
    rec = box.record(entry["id"])
    assert set(rec) == nw5.KEYS
    assert list(rec) == ["id", "key", "started", "ended", "tree", "head", "main", "worktree",
                         "links", "exit", "cut", "clean", "uid", "tools", "env", "subdirectory"]
    assert rec["subdirectory"] is False
    assert rec["env"] == land.env_digest(land.check_env(here, land.check_config()[0]))
    assert rec["links"] == {".venv": False, ".venv-floor": False} and rec["clean"] is True
    result = box.result(entry["id"])
    assert (result["exit"], result["head"], result["dirty"]) == (0, box.sha,
                                                                {"start": 0, "end": 0})
    assert not box.folders()


# B6, P2-3: the form's readers.

def test_b6_one_word_or_three(on):
    base = [*gate.self_argv(), *gate.CHECK_JOB]
    assert gate.check_worktree(base + ["w"]) == "w"
    for sha in (SHA, "0" * 64):
        assert gate.check_worktree(base + ["w", sha, "c"]) == "w"
        assert gate.commit_check(base + ["w", sha, "c"]) == ("w", sha, "c")
    for tail in ([], ["w", SHA], ["w", SHA, "c", "d"], ["w", SHA[:12], "c"], ["w", SHA[1:], "c"],
                 ["w", SHA + "\n", "c"], ["w", "A" * 40, "c"], ["", SHA, "c"], ["w", SHA, ""],
                 ["w", "", "c"], [""], ["w", None, "c"], ["w", SHA, 3]):
        assert gate.check_worktree(base + tail) is None, tail
        assert gate.commit_check(base + tail) is None, tail
    assert gate.commit_check(base + ["w"]) is None
    assert gate.check_worktree(["make", "check"] + ["w", SHA, "c"]) is None
    assert gate.check_worktree(None) is None


def test_b6_the_job_takes_one_word_or_three(on, monkeypatch):
    monkeypatch.setenv(gate.JOB_MARK, GID)
    for tail in (["w", SHA], ["w", SHA[:9], "c"], ["w", SHA, "c", "d"]):
        rc, _, err = run("gate", "run", "--check", "--in-job", *tail)
        assert rc == 2 and "one word or three" in err
    assert on.count() == 0


def test_b6_every_reader_of_the_form(on):
    command = words(on)
    assert gate.command_kind(command) == "make check"
    assert gate._check_form(command) is True and gate._check_like(command) is True
    assert gate.land_branch(command) is None and gate.train_branches(command) is None
    assert not publish.is_check_command(command)
    gate.entry_dir(on.root, GID).mkdir(parents=True)
    Path(gate.result_path(on.root, GID)).write_text(json.dumps({"id": GID, "command": command}))
    assert land.own_job(on.root, GID, str(on.tree), "work") is True
    assert land.own_job(on.root, GID, str(on.path), "other") is False


def test_b6_one_open_job_for_a_worktree_and_a_sha(on, monkeypatch):
    entry, _ = queued(on, monkeypatch)
    tree = entry["tree"]
    assert queued(on, monkeypatch)[0] is None            # the same two: the open job is named

    def open_(command):
        hit = gate.open_entry(on.root, str(on.tree), command, tree)
        return hit and hit[0]["id"]

    assert open_(words(on)) == entry["id"]
    assert open_(words(on, SHA)) is None and open_(one_word(on)) is None
    git(on.tree, "commit", "-q", "--allow-empty", "-m", "the same tree, another commit")
    on.sha = git(on.tree, "rev-parse", "HEAD")
    second, _ = queued(on, monkeypatch)
    assert second["tree"] == tree and second["command"] == words(on)


def test_b6_an_open_job_of_todays_form_is_not_the_new_one(box, monkeypatch):
    old, _ = queued(box, monkeypatch)
    box.key(ON)
    new, _ = queued(box, monkeypatch)
    assert old["command"] == one_word(box) and new["command"] == words(box)


# B7, F5: the runner's start.

@pytest.mark.parametrize("after", ["moved", "changed", "committed", "gone"])
def test_b7_the_job_checks_the_queued_sha(on, monkeypatch, after):
    entry, _ = queued(on, monkeypatch)
    tree = git(on.tree, "rev-parse", "HEAD^{tree}")
    if after == "moved":
        on.tree.rename(on.tmp / "elsewhere")
    elif after == "gone":
        git(on.path, "worktree", "remove", "--force", str(on.tree))
    elif after == "changed":
        (on.tree / "Makefile").write_text("check:\n\t@false\n")
    else:
        on.commit("Makefile", "check:\n\t@false\n")
    seen, popen = [], gate.Fx().popen

    def spawn(argv, **kw):
        seen.append(kw["cwd"])
        return popen(argv, **kw)

    gate.serve(on.root, gate.Fx(idle=0, poll=0.05, popen=spawn))
    result, rec = on.result(entry["id"]), on.record(entry["id"])
    assert seen == [os.path.realpath(on.path / ".git")]
    assert (result["exit"], result["head"], result["tree"]) == (0, on.sha if after != "committed"
                                                                else entry["command"][-2], tree)
    assert result["dirty"] == {"start": None, "end": None}
    assert on.said("revs") == [entry["command"][-2], on.main()]
    assert (rec["head"], rec["tree"], rec["exit"], rec["clean"]) == (entry["command"][-2], tree,
                                                                     0, True)
    assert rec["worktree"] == entry["repo"] and rec["key"] == entry["key"]


# B8: the job.

def test_b8_a_green_job_runs_in_its_checkout_and_removes_it(on):
    gid = on.check()
    place = os.path.join(checkout.root_for(str(on.root), os.environ), gid, "tree")
    assert on.said("pwd") == [place] and on.said("revs") == [on.sha, on.main()]
    assert on.result(gid)["exit"] == 0 and on.record(gid)["exit"] == 0
    assert on.folders() == [] and on.count() == 1


def test_b8_the_environment_is_the_checkouts(on, monkeypatch):
    """Its names, then the push barrier's pairs, then the checkout's four."""
    for name, value in unattended.push_deny(dict(os.environ), ["origin"]).items():
        monkeypatch.setenv(name, value)
    for name, value in (("TAKEN", "the caller's"), ("GOFLAGS", "-run=none"), ("KEPT", "x"),
                        ("INSIDE", str(on.tree / "new.txt")), ("PYTHONPATH", "/x"),
                        (nw5.DROP, "base-x")):
        monkeypatch.setenv(name, value)
    on.check()
    env = on.seen_env()
    assert {n: env.get(n) for n in ("TAKEN", "GOFLAGS", "KEPT", "INSIDE", "PYTHONPATH",
                                    nw5.DROP, "GOENV", "GIT_CONFIG_GLOBAL")} == {
        "TAKEN": None, "GOFLAGS": None, "KEPT": "x", "INSIDE": None, "PYTHONPATH": None,
        nw5.DROP: None, "GOENV": "off", "GIT_CONFIG_GLOBAL": "/dev/null"}
    n = int(env["GIT_CONFIG_COUNT"])
    pairs = [(env["GIT_CONFIG_KEY_%d" % i], env["GIT_CONFIG_VALUE_%d" % i]) for i in range(n)]
    assert pairs == [("remote.origin.pushurl", ""),
                     ("remote.origin.pushurl", unattended.DENIED_PUSH_URL), *checkout.PAIRS]


def test_b8_a_red_job_removes_it(on):
    on.hook("exit 3")
    gid = on.check()
    rec = on.record(gid)
    assert (on.result(gid)["exit"], rec["exit"], rec["cut"], rec["clean"]) == (2, 2, None, True)
    assert set(rec) == FORM_KEYS
    assert on.folders() == []


@pytest.mark.parametrize("line", ["true", "exit 3"])
def test_b8_the_job_removes_it_before_the_runner_looks(on, monkeypatch, line):
    on.hook(line, "ls -d ..")
    seen, drop = [], gate._drop_checkout

    def look(*args):
        seen.append(on.folders())
        return drop(*args)
    monkeypatch.setattr(gate, "_drop_checkout", look)
    on.check()
    assert on.count() == 1 and seen == [[]]


def test_b8_the_record_at_its_start(on):
    on.hook("cp %s/$CLAUDE_SESSION_GATE_JOB/check.json %s/during.json"
            % (gate.gate_dir(on.root), on.out))
    gid = on.check()
    during = json.loads((on.out / "during.json").read_text())
    assert set(during) == FORM_KEYS and during["exit"] is None and during["ended"] is None
    rec = on.record(gid)
    assert {**rec, "exit": None, "ended": None, "clean": None} == during


def test_b8_the_wall_removes_it(on, monkeypatch):
    on.hook("touch %s/started" % on.out, "sleep 30")
    entry, _ = queued(on, monkeypatch, "--wall", "600")
    now, begun = gate.Fx().now, time.monotonic()

    def clock():
        """The wall falls once the recipe runs, and the grace ends once the job is done, whatever
        the load; after a minute of real time, both, so that nothing hangs."""
        late = time.monotonic() - begun > 60
        done = not on.folders() and any(r["exit"] == 124 for _, r in land.check_records(on.root))
        return now() + (1000 if late or (on.out / "started").exists() else 0) \
            + (3000 if late or done else 0)

    gate.serve(on.root, gate.Fx(idle=0, poll=0.05, now=clock, grace=2000))
    result, rec = on.result(entry["id"]), on.record(entry["id"])
    assert (result["exit"], result["cut"]) == (124, gate.CUT_WALL), on.log(entry["id"])
    assert (rec["exit"], rec["cut"], rec["clean"]) == (124, gate.CUT_WALL, True)
    assert set(rec) == FORM_KEYS
    assert on.folders() == []


def test_b8_a_refusal_is_red_checkout_and_runs_no_make(on, monkeypatch):
    """Code 2: a cache inside the repository's own checkout."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(on.path / ".claude" / "worktrees" / "cache"))
    gid = on.check()
    assert on.result(gid)["exit"] == 2 and on.count() == 0
    assert "check: red checkout exit 2: " in on.log(gid)
    assert "set XDG_CACHE_HOME outside it" in on.log(gid)
    assert not (gate.entry_dir(on.root, gid) / "check.json").exists()


def test_b8_a_failure_is_red_checkout_and_runs_no_make(on):
    """Code 1: a virtualenv that holds a link to a folder outside it (P2-5)."""
    (on.tmp / "apart").mkdir()
    (on.venv() / "share").symlink_to(on.tmp / "apart")
    gid = on.check()
    assert on.result(gid)["exit"] == 1 and on.count() == 0 and on.folders() == []
    assert "check: red checkout exit 1: " in on.log(gid) and "share" in on.log(gid)


def test_b8_main_gone_after_the_queue_is_a_refusal(on, monkeypatch):
    entry, _ = queued(on, monkeypatch)
    git(on.path, "branch", "-m", "main", "trunk")
    gate.serve(on.root, gate.Fx(idle=0, poll=0.05))
    assert on.result(entry["id"])["exit"] == 2 and on.count() == 0
    assert "check: red checkout exit 2: " in on.log(entry["id"])


def test_b8_the_job_pins_main_itself(on, monkeypatch):
    """main moves between the queue and the start, and again during the check."""
    entry, _ = queued(on, monkeypatch)
    pinned = on.commit("later", "x\n", cwd=on.path)
    on.hook("git -C %s update-ref refs/heads/main %s" % (on.path, on.sha),
            "git rev-parse refs/heads/main > %s/main-now" % on.out)
    gate.serve(on.root, gate.Fx(idle=0, poll=0.05))
    assert on.said("revs") == [on.sha, pinned] and on.said("main-now") == [pinned]
    assert on.record(entry["id"])["main"] == pinned and on.main() == on.sha


def test_b8_an_entry_of_todays_form_runs_in_place_with_the_key_on(box, monkeypatch):
    entry, _ = queued(box, monkeypatch)
    box.key(ON)
    gate.serve(box.root, gate.Fx(idle=0, poll=0.05))
    assert box.said("pwd") == [os.path.realpath(box.tree)]
    assert set(box.record(entry["id"])) == nw5.KEYS
    assert box.kept()[0] is None


# B9, P2-4: the record.

def test_b9_the_record(on):
    venv = on.venv()
    gid = on.check()
    rec = on.record(gid)
    assert set(rec) == FORM_KEYS and "PWD" not in rec["env"] and "GOENV" in rec["env"]
    assert rec["checkout"] == {"form": 1, "venvs": {".venv": checkout.digest(str(venv))}}
    assert (rec["head"], rec["main"]) == (on.sha, on.main())
    assert rec["worktree"] == os.path.realpath(on.tree) and rec["key"] == gate.repo_key(str(on.tree))
    assert rec["tree"] == git(on.tree, "rev-parse", "HEAD^{tree}")
    assert (rec["exit"], rec["cut"], rec["clean"]) == (0, None, True)
    assert rec["uid"] == os.getuid() and set(rec["tools"]) == set(land.CHECK_TOOLS)


LEFT = {
    "nothing": ("true", True),
    "an ignored file": ("touch ignored", True),
    "a rule of its own": ("mkdir d; echo '*' > d/.gitignore; touch d/f", True),
    "an untracked file": ("touch left", False),
    "one in a new folder": ("mkdir -p a/b; touch a/b/left", False),
    "one that the user's own ignore file names": ("touch user-ignored", False),
    "one that info/exclude names": (
        "d=$(git rev-parse --git-common-dir); mkdir -p $d/info; echo hid >> $d/info/exclude; "
        "touch hid", False),
    "an edit": ("echo more >> new.txt", False),
    "an edit put in the index": ("echo more >> new.txt; git add new.txt", False),
    "an edit under a mark": ("git update-index --assume-unchanged new.txt; echo x >> new.txt",
                             False),
    "a mark alone": ("git update-index --skip-worktree new.txt", False),
    "a file that went": ("rm new.txt", False),
    "another head": ("git checkout -q --detach refs/heads/main", False),
    "no tree at all": ("rm -rf ../tree/.git", False),
}


@pytest.mark.parametrize("case", sorted(LEFT))
def test_b9_clean_is_read_in_the_checkout(on, monkeypatch, case):
    home = on.tmp / "xdg"
    (home / "git").mkdir(parents=True)
    (home / "git" / "ignore").write_text("user-ignored\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home))
    line, clean = LEFT[case]
    on.hook(line)
    rec = on.record(on.check())
    assert (rec["exit"], rec["clean"], set(rec)) == (0, clean, FORM_KEYS)


# B10: the kept check.

@pytest.mark.parametrize("mode", ["worktree", "commit"])
@pytest.mark.parametrize("custom", [False, True], ids=["default", "custom"])
def test_b10_codex_check_inputs(box, monkeypatch, mode, custom):
    """Run the recipe and compare its proof directly, without a queue or landing."""
    monkeypatch.setenv("CODEX_TOOL_CALL_ID", "first")
    monkeypatch.setenv("CODEX_VERSION", "test-version")
    monkeypatch.setenv("CHECK_INPUT", "one")
    if custom:
        profile = Path(os.environ["HOME"]) / ".claude" / "agentik" / "profiles.yaml"
        profile.parent.mkdir(parents=True, exist_ok=True)
        profile.write_text("gate:\n  check_drop: [CHECK_INPUT]\n")

    gate.entry_dir(box.root, GID).mkdir(parents=True)
    if mode == "commit":
        box.key(ON)
        box.join_main()
        command = words(box)
        code, _ = land.check_commit(*command[-3:], box.root, GID)
    else:
        command = one_word(box)
        code, _ = land.run_check(str(box.tree), box.root, GID)
    assert code == 0
    gate.result_path(box.root, GID).write_text(json.dumps(
        {"id": GID, "command": command, "exit": code}))
    names = {"CODEX_TOOL_CALL_ID", "CODEX_VERSION", "CHECK_INPUT"}
    expected = {"CODEX_VERSION": "test-version"}
    expected.update({"CODEX_TOOL_CALL_ID": "first"} if custom else {"CHECK_INPUT": "one"})
    recorded = box.record(GID)["env"]
    assert {k: v for k, v in box.seen_env().items() if k in names} == expected
    assert {k: v for k, v in recorded.items() if k in names} == {
        k: nw5.digest(v) for k, v in expected.items()}
    monkeypatch.setenv("CODEX_TOOL_CALL_ID", "second")
    if custom:
        assert box.kept() == (None, "environment: CODEX_TOOL_CALL_ID differs")
    else:
        assert land.kept_for_run(box.root, str(box.tree)) == (GID, "")
        assert box.kept() == (GID, "")
        monkeypatch.setenv("CHECK_INPUT", "two")
        assert box.kept() == (None, "environment: CHECK_INPUT differs")
        monkeypatch.setenv("CHECK_INPUT", "one")
        # A check made before the new default included the ID, even if its value matches now.
        box.rewrite(GID, env={**recorded, "CODEX_TOOL_CALL_ID": nw5.digest("second")})
        assert box.kept() == (None, "environment: CODEX_TOOL_CALL_ID differs")


def test_b10_a_kept_check_is_taken(on):
    on.join_main()
    on.venv()
    gid = on.check()
    assert on.kept() == (gid, "") and land.kept_for_run(on.root, str(on.tree)) == (gid, "")
    rc, out, _ = run("gate", "run", str(on.tree), "--check")
    assert rc == 0 and out.startswith("kept %s\n" % gid) and on.count() == 1
    assert land.dry_check(on.root, str(on.path), str(on.tree), "work", on.sha, on.sha, False,
                          False) == "check: would take " + gid
    rc, out, err = on.land()
    assert (rc, out) == (0, ok(on, gid)), err
    assert on.count() == 1


def test_b10_a_record_made_in_place_is_refused_with_the_key_on(box, monkeypatch):
    """An entry queued before the key is the only one left: its record says nothing of the
    commit alone."""
    entry, _ = queued(box, monkeypatch)
    box.key(ON)
    gate.serve(box.root, gate.Fx(idle=0, poll=0.05))
    gid = entry["id"]
    why = "%s ran in place, not in a checkout of its commit" % gid
    assert box.record(gid)["exit"] == 0 and box.kept() == (None, why)
    assert land.kept_for_run(box.root, str(box.tree)) == (None, why)
    assert land.dry_check(box.root, str(box.path), str(box.tree), "work", box.sha, box.sha, False,
                          False) == "check: would run its own (%s)" % why


@pytest.mark.parametrize("form", [None, 1, {}, {"venvs": {}}, {"form": 2, "venvs": {}},
                                  {"form": True, "venvs": {}}, {"form": "1", "venvs": {}},
                                  {"form": 1}, {"form": 1, "venvs": []}])
def test_b10_another_form_is_refused(on, form):
    gid = on.check()
    on.rewrite(gid, checkout=form)
    assert on.kept() == (None, "%s ran in place, not in a checkout of its commit" % gid)


def test_b10_the_key_off_refuses_a_checkouts_record(on):
    gid = on.check()
    on.key(OFF)
    why = "%s ran in a checkout, and gate.checkout is not at main" % gid
    assert on.kept() == (None, why) and on.kept(ours=None, main=False) == (None, why)


def test_b10_the_key_is_read_at_the_main_the_landing_read(on):
    gid, main = on.check(), on.main()
    assert set(on.record(gid)) == FORM_KEYS
    on.key(OFF)
    assert on.kept(ours=main) == (gid, "")


def test_b10_a_bad_key_takes_no_record(on):
    on.check()
    main = on.key("gate:\n  checkout: no\n")
    gid, why = on.kept()
    assert gid is None and CONFIG in why and main[:12] in why


def test_b10_the_virtualenvs_digests_stand_for_the_links(on):
    venv = on.venv()
    gid = on.check()
    (on.tree / ".venv").symlink_to(venv)            # the builder's own link says nothing
    assert on.kept() == (gid, "")
    (on.tree / ".venv").unlink()
    extra = venv / "bin" / "extra"
    extra.write_text("x")
    assert on.kept() == (None, "%s's virtualenvs differ now" % gid)
    extra.unlink()
    assert on.kept() == (gid, "")
    floor = on.venv(".venv-floor")
    assert on.kept() == (None, "%s's virtualenvs differ now" % gid)
    shutil.rmtree(floor)
    shutil.rmtree(venv)
    assert on.kept() == (None, "%s's virtualenvs differ now" % gid)


def test_b10_the_environment_is_the_checkouts_now(on, monkeypatch):
    monkeypatch.setenv("KEPT", "x")
    gid = on.check()
    for name, value in (("TAKEN", "y"), ("GOFLAGS", "-run=none"), ("INSIDE", str(on.tree)),
                        ("PWD", "/x"), ("GIT_CONFIG_GLOBAL", os.environ["GIT_CONFIG_GLOBAL"])):
        monkeypatch.setenv(name, value)             # none reaches a check in a checkout
        assert on.kept() == (gid, ""), name
    monkeypatch.setenv("KEPT", "y")
    assert on.kept() == (None, "environment: KEPT differs")
    monkeypatch.setenv("KEPT", "x")
    for name, value in unattended.push_deny(dict(os.environ), ["origin"]).items():
        monkeypatch.setenv(name, value)
    assert on.kept()[1].startswith("environment: GIT_CONFIG_")


def test_b10_a_tools_version_and_a_moved_main_still_refuse(on):
    gid = on.check()
    assert set(on.record(gid)) == FORM_KEYS
    on.rewrite(gid, tools={**on.record(gid)["tools"], "make": "0" * 16})
    assert on.kept() == (None, "tool: make differs")
    gid = on.check()
    on.commit("later", "x\n", cwd=on.path)
    assert on.kept()[1].startswith("%s ran with main at " % gid)
    assert on.kept(ours=None, main=False) == (gid, "")


@pytest.mark.parametrize("recorded", [True, False])
def test_b10_a_newer_red_of_the_new_form_voids_it(on, recorded):
    gid = on.check()
    on.hook("exit 3")
    red = on.check()
    assert gate.commit_check(land.job_command(on.root, red)) is not None
    (on.out / "hook").unlink()
    if not recorded:                # a red checkout has a result and no record
        (gate.entry_dir(on.root, red) / "check.json").unlink()
        assert on.kept() == (None, "%s is red after %s" % (red, gid))
    key, tree = gate.repo_key(str(on.tree)), git(on.tree, "rev-parse", "HEAD^{tree}")
    assert land.newer_red(on.root, gid, key, str(on.tree), tree, "work") == red
    assert land.newer_red(on.root, gid, key, str(on.path), tree, "other") is None
    assert publish.main_red(on.root, gid, str(on.path), on.sha, tree) == red



# Row s1-git-embedded-bare-repository, A5: git takes a bare repository only where it is named.

def bare_of(on, monkeypatch):
    """A bare repository with the box's branches, and `on.tree` a worktree of it from here."""
    bare, linked = on.tmp / "store", on.tmp / "linked"
    git(on.tmp, "clone", "-q", "--bare", str(on.path), str(bare))
    git(on.tmp, "--git-dir", str(bare), "worktree", "add", "-q", str(linked), "work")
    monkeypatch.setattr(on, "tree", linked)
    return bare


def test_s1_the_key_is_read_alike_in_a_checkout_a_linked_worktree_and_a_bare_repository(
        on, monkeypatch):
    sha, folders = on.main(), [on.path, on.tree]
    folders += [bare_of(on, monkeypatch), on.tree]
    for folder in map(str, folders):
        assert land.main_commit(folder) == sha and land.commit_form(folder, sha) is True
        assert land.key_reader(30)(folder) is True
        code, _, err = land._config_read(land.common_dir(folder), "rev-parse", "--git-dir",
                                         safe=False)
        assert (code, err) == (0, "")


def test_s1_a_worktree_of_a_bare_repository_is_checked_in_a_checkout(on, monkeypatch):
    bare = bare_of(on, monkeypatch)
    entry, err = queued(on, monkeypatch)
    assert entry["command"][-2:] == [on.sha, str(bare)], err
    gate.serve(on.root, gate.Fx(idle=0, poll=0.05))
    gid = entry["id"]
    rec = on.record(gid)
    assert on.result(gid)["exit"] == 0 and not on.folders(), on.log(gid)
    assert (rec["head"], rec["main"], rec["clean"]) == (on.sha, on.main(), True)
    assert rec["key"] == entry["key"] == gate.repo_key(str(bare))
    assert git(on.tmp, "--git-dir", str(bare), "for-each-ref", "refs/agentik/") == ""


def test_s1_a_folder_in_a_repositorys_shape_below_a_checkout_holds_no_key(on, monkeypatch):
    """A commit may have brought it: main's own key is read by no call inside it."""
    planted = on.path / "part" / "store"
    planted.parent.mkdir()
    git(on.tmp, "clone", "-q", "--bare", str(on.path), str(planted))
    with pytest.raises(checkout.CheckoutError) as red:
        land.main_commit(str(planted))
    assert red.value.code == 2 and "cannot use bare repository" in red.value.note
    assert land.key_reader(30)(str(planted)) is False


def test_s1_a_bare_repository_of_another_owner_is_not_named(on, monkeypatch):
    """A repository that is named has no owner check of git's."""
    bare = bare_of(on, monkeypatch)
    monkeypatch.setattr(runner_land.os, "getuid", lambda: os.stat(bare).st_uid + 1)
    assert runner_land.own_git_dir(str(bare)) == ()
    assert land._config_read(str(bare), "rev-parse", "--git-dir", safe=False)[0] == 128


@pytest.fixture(params=["sha1", "sha256"])
def home_checkout(request, monkeypatch):
    monkeypatch.setenv("GIT_DEFAULT_HASH", request.param)
    on = request.getfixturevalue("on")
    home = Path.home().resolve()
    git(home, "init", "-q", "-b", "main")
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / "cache"))
    assert home in on.root.resolve().parents
    assert git(on.path, "rev-parse", "--show-object-format") == request.param
    return on, home


def test_s1_enclosing_repository_explains_bare_refusal(home_checkout, monkeypatch):
    on, home = home_checkout
    bare = home / "store"
    git(home, "clone", "-q", "--bare", str(on.path), str(bare))
    on.tree = home / "linked"
    git(home, "--git-dir", str(bare), "worktree", "add", "-q", str(on.tree), "work")
    with pytest.raises(checkout.CheckoutError) as red:
        land.main_commit(str(bare))
    entry, err = queued(on, monkeypatch, rc=2)
    assert entry is None and red.value.code == 2
    for reason in red.value.note, err:
        assert "enclosing repository" in reason and "cannot use bare repository" in reason
    assert not on.folders() and not git(home, "--git-dir", str(bare), "for-each-ref", "refs/agentik/")

    assert runner_land.enclosed_bare_error(str(bare), "unrelated error") == "unrelated error"
    monkeypatch.setattr(runner_land.os, "getuid", lambda: os.stat(bare).st_uid + 1)
    with pytest.raises(checkout.CheckoutError) as other:
        land.main_commit(str(bare))
    assert "enclosing repository" not in other.value.note


@pytest.mark.parametrize("apart,linked", [(False, "top"), (False, "linked"), (True, "top"),
                                          (True, "linked"), (True, "moved"), (True, "removed")])
def test_s1_job_under_a_home_checkout(home_checkout, monkeypatch, apart, linked):
    on, home = home_checkout
    top, common = home / "source", home / "metadata" if apart else home / "source" / ".git"
    args = ["--separate-git-dir", str(common)] if apart else []
    git(home, "clone", "-q", *args, "-b", "work", str(on.path), str(top))
    git(top, "branch", "main", "origin/main")
    on.tree = top
    if linked != "top":
        on.tree = home / "linked"
        git(top, "worktree", "add", "-q", "--detach", str(on.tree), "HEAD")
    key = gate.repo_key(str(on.tree))
    entry, err = queued(on, monkeypatch)
    assert entry["command"][-3:] == [str(on.tree), on.sha, str(common)], err
    assert entry.get("separate_git_dir", False) is apart
    if linked == "moved":
        on.tree.rename(home / "elsewhere")
    if linked == "removed":
        git(top, "worktree", "remove", str(on.tree))
    gate.serve(on.root, gate.Fx(idle=0, poll=0.05))
    gid = entry["id"]
    assert on.result(gid)["exit"] == 0, on.log(gid)
    rec = on.record(gid)
    assert (rec["head"], rec["main"], rec["exit"], rec["clean"]) == (on.sha, on.main(), 0, True)
    assert on.said("revs") == [on.sha, on.main()]
    assert rec["key"] == entry["key"] == key == gate.repo_key(str(common))
    assert not on.folders() and not git(top, "for-each-ref", "refs/agentik/")
