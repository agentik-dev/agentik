"""Proof reads in a gate-created checkout. The recipe is always a double."""

import builtins
import json
import os
import signal
import subprocess
from types import SimpleNamespace

import pytest

from agentik_core import gitguard
from agentik_runner import checkout, land as runner
from claude_session import gate, land

GID = "20261218-101112-7"


@pytest.fixture
def source(tmp_path, monkeypatch, request):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache and\nspace"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setattr(land, "tools_of", lambda env: {})
    root, repo = tmp_path / "state", tmp_path / "source"
    gate.entry_dir(root, GID).mkdir(parents=True)
    repo.mkdir()

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()

    git("init", "-q", "--initial-branch=main", "--object-format=" + getattr(request, "param", "sha1"))
    (repo / "file").write_text("tracked\n")
    git("add", "file")
    git("-c", "user.name=test", "-c", "user.email=test", "commit", "-qm", "first")
    git("-c", "user.name=test", "-c", "user.email=test", "commit", "-qm", "second", "--allow-empty")
    return root, str(repo), git("rev-parse", "HEAD")


@pytest.fixture
def placed(source, monkeypatch):
    root, repo, sha = source
    monkeypatch.setattr(land, "commit_form", lambda *args: True)
    made = land.SessionChecks().place(repo, sha, sha, root, GID)
    try:
        yield made
    finally:
        assert made.remove()


def recipe(monkeypatch, run):
    start = subprocess.Popen

    def fake(argv, **kw):
        if argv[0] == "make":
            assert argv == ("make", "check")
            return SimpleNamespace(wait=lambda: run(kw["cwd"], kw["env"]))
        return start(argv, **kw)

    monkeypatch.setattr(subprocess, "Popen", fake)


@pytest.mark.parametrize("source", ["sha1", "sha256"], indirect=True)
@pytest.mark.parametrize("entry", ["commit", "landing"])
def test_explicit_proof_reads(source, monkeypatch, entry):
    root, repo, sha = source
    absent = repo + "-gone"
    checks, seen, ran = land.SessionChecks(), [], []
    discovery = []
    original = land._make_checkout
    start = subprocess.run
    own = runner.own_git_dir

    def factory(*args):
        made = original(*args)
        metadata, top = gitguard.registered_checkout(made.repo, made.tree)
        assert top == made.tree and metadata != made.common
        pair = ("--git-dir=" + metadata, "--work-tree=" + top)

        opened = builtins.open

        def checked_open(path, *args, **kwargs):
            if isinstance(path, (str, bytes, os.PathLike)):
                assert os.fsdecode(path) != os.path.join(top, ".git")
            return opened(path, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", checked_open)

        def observe(argv, **kw):
            if argv[0] == "git" and kw.get("cwd") == top:
                args = argv[1 + len(checkout.GIT_SAFE):]
                if args != ("ls-files", "-z"):   # makefile_names, outside the proof
                    assert argv[1:1 + len(checkout.GIT_SAFE)] == checkout.GIT_SAFE
                    assert args[:2] == pair
                    seen.append(args[2:])
            return start(argv, **kw)

        def discover(cwd):
            if cwd == top:
                # Environment preparation is separate. No proof read can rediscover.
                discovery.append(cwd)
            return own(cwd)

        monkeypatch.setattr(subprocess, "run", observe)
        monkeypatch.setattr(runner, "own_git_dir", discover)
        return made

    def check(tree, env):
        assert "GIT_DIR" not in env and "GIT_WORK_TREE" not in env
        ran.append(tree)
        return 0

    monkeypatch.setattr(land, "_make_checkout", factory)
    monkeypatch.setattr(land, "commit_form", lambda *args: True)
    recipe(monkeypatch, check)
    if entry == "landing":
        made = checks.place(repo, sha, sha, root, GID)
        try:
            assert checks.run(absent, root, GID, placed=made)[0] == 0
            runner.unchanged(made)
        finally:
            assert made.remove()
    else:
        previous = signal.getsignal(signal.SIGTERM)
        try:
            assert land.check_commit(absent, sha, repo, root, GID, main=sha)[0] == 0
        finally:
            signal.signal(signal.SIGTERM, previous)
    assert len(discovery) <= 1
    assert len(ran) == 1 and not os.path.exists(ran[0])
    assert not os.path.exists(absent)
    assert "GIT_DIR" not in os.environ and "GIT_WORK_TREE" not in os.environ
    record = json.loads(land.check_path(root, GID).read_text())
    assert record["clean"] and record["head"] == sha and record["worktree"] == absent
    rev = ("rev-parse", "-q", "--verify")
    status = [rev + ("HEAD^{commit}",), rev + ("refs/heads/main^{commit}",),
              ("diff", "--quiet", "--no-ext-diff", "--no-textconv", "--ignore-submodules=none", "HEAD"),
              ("--no-optional-locks", "status", "--porcelain", "--untracked-files=no", "--ignore-submodules=none"),
              ("ls-files", "--others", "--exclude-per-directory=.gitignore"), ("ls-files", "-v"),
              ("rev-parse", "--is-shallow-repository")]
    assert seen == [rev + ("HEAD^{tree}",)] + status * 2 + [rev + ("HEAD",)] + (
        status if entry == "landing" else [])


@pytest.mark.parametrize("case", ["missing", "replaced", "edited", "nonregular", "top", "common",
                                  "metadata", "ambiguous", "unreadable", "commondir"])
def test_refusal_before_git(placed, monkeypatch, case):
    made = placed
    meta, top = gitguard.registered_checkout(made.repo, made.tree)
    assert made.changed() == []
    pointer = os.path.join(top, ".git")
    original = os.lstat

    def observe(path, *args, **kwargs):
        info = original(path, *args, **kwargs)
        if path == pointer and case == "missing":
            raise FileNotFoundError(path)
        if path == pointer and case == "edited":
            return SimpleNamespace(**{key: getattr(info, key) + (key == "st_size")
                                     for key in dir(info) if key.startswith("st_")})
        if path == pointer and case == "nonregular":
            return original(top)
        if (path, case) in ((pointer, "replaced"), (top, "top"), (made.repo, "common"),
                            (meta, "metadata")):
            return original(os.path.join(meta, "HEAD") if path == pointer else made.path)
        if path == os.path.join(meta, "gitdir") and case == "unreadable":
            raise PermissionError(path)
        return info

    with monkeypatch.context() as fixture:
        if case == "ambiguous":
            entries = os.listdir
            fixture.setattr(os, "listdir", lambda p: entries(p) * (
                2 if p == os.path.dirname(meta) else 1))
        if case == "commondir":
            read = gitguard._registration_path
            fixture.setattr(gitguard, "_registration_path",
                            lambda p, name: made.path if name == "commondir" else read(p, name))
        fixture.setattr(os, "lstat", observe)
        fixture.setattr(checkout, "_git", lambda *a, **k: pytest.fail("unexpected Git call"))
        fixture.setattr(runner, "own_git_dir", lambda *a: pytest.fail("unexpected discovery"))
        assert made.changed()[0].startswith("cannot be read:")
        with pytest.raises(land.Red) as red:
            runner.unchanged(made)
        assert red.value.step == "checkout"
        with pytest.raises(land.Red) as red:
            land.check_in(made, "gone", None, None)
        assert red.value.step == "checkout"


@pytest.mark.parametrize("code", [0, 7])
def test_unreadable_after_run_preserves_result(source, placed, monkeypatch, code):
    root, repo, sha = source

    def run(tree, env):
        def refuse(*args):
            raise gitguard.RegistrationRefused("unreadable")

        monkeypatch.setattr(gitguard, "registered_checkout", refuse)
        return code

    recipe(monkeypatch, run)
    assert land.check_in(placed, repo, root, GID)[0] == code
    record = json.loads(land.check_path(root, GID).read_text())
    assert record["exit"] == code and record["clean"] is False


def test_missing_registration_at_creation_cleans_up(source, monkeypatch):
    root, repo, sha = source

    def refuse(*args):
        raise gitguard.RegistrationRefused("no matching registration")

    monkeypatch.setattr(gitguard, "registered_checkout", refuse)
    with pytest.raises(checkout.CheckoutError, match="no matching registration"):
        land._make_checkout(repo, sha, sha, root, GID)
    assert not os.path.exists(os.path.join(checkout.root_for(root), GID))
    assert subprocess.check_output(["git", "for-each-ref", checkout.HELD], cwd=repo) == b""


def test_refusal_at_final_revision(source, placed, monkeypatch):
    root, repo, sha = source
    changed = placed.changed

    def refuse(*args):
        raise gitguard.RegistrationRefused("no matching registration")

    def run(tree, env):
        def end():
            result = changed()
            assert result == []
            monkeypatch.setattr(gitguard, "registered_checkout", refuse)
            return result

        monkeypatch.setattr(placed, "changed", end)
        return 0

    recipe(monkeypatch, run)
    assert land.check_in(placed, repo, root, GID)[0] == 0
    record = json.loads(land.check_path(root, GID).read_text())
    assert record["exit"] == 0 and record["clean"] is False


@pytest.mark.parametrize("change", ["tracked", "untracked", "marked", "index", "shallow"])
def test_dirty_observations(placed, change):
    meta, top = gitguard.registered_checkout(placed.repo, placed.tree)
    if change == "marked":
        subprocess.run(["git", "update-index", "--skip-worktree", "file"], cwd=top, check=True)
    else:
        target = {"tracked": (top, "file"), "untracked": (top, "other"),
                  "index": (meta, "index"), "shallow": (placed.repo, "shallow")}[change]
        with open(os.path.join(*target), "w") as stream:
            stream.write(placed.sha + "\n")
    assert placed.changed()


def test_cut_preserves_exit_and_cleanup(source, placed, monkeypatch):
    root, repo, sha = source

    def cut(tree, env):
        raise land.Red("cut", land.CUT)

    recipe(monkeypatch, cut)
    monkeypatch.setattr(runner, "settle", lambda child: None)
    with pytest.raises(land.Red) as red:
        land.check_in(placed, repo, root, GID)
    assert red.value.step == "cut"
    record = json.loads(land.check_path(root, GID).read_text())
    assert record["exit"] == land.CUT and record["cut"] == gate.CUT_WALL


def test_refusal_at_start_skips_recipe(source, placed, monkeypatch):
    root, repo, sha = source
    start = land.write_check

    def refuse(*args):
        raise gitguard.RegistrationRefused("registration lost")

    def record(path, rec):
        start(path, rec)
        monkeypatch.setattr(gitguard, "registered_checkout", refuse)

    monkeypatch.setattr(land, "write_check", record)
    recipe(monkeypatch, lambda *args: pytest.fail("recipe must not start"))
    with pytest.raises(land.Red) as red:
        land.check_in(placed, repo, root, GID)
    assert red.value.step == "checkout"
    assert json.loads(land.check_path(root, GID).read_text())["exit"] is None


def test_in_place_check_keeps_its_own_revision_reads(source, monkeypatch):
    root, repo, sha = source
    rev, reads = land._rev, []

    def observe(tree, name):
        assert tree == repo
        reads.append(name)
        return rev(tree, name)

    monkeypatch.setattr(land, "_rev", observe)
    monkeypatch.setattr(gitguard, "registered_checkout",
                        lambda *args: pytest.fail("in-place check has no registration"))
    recipe(monkeypatch, lambda tree, env: 0)
    assert land.run_check(repo, root, GID)[0] == 0
    record = json.loads(land.check_path(root, GID).read_text())
    assert record["clean"] and record["head"] == sha and "checkout" not in record
    assert reads[0] == "HEAD^{tree}" and reads[-1] == "HEAD"
