"""Packet sq2a-train: `gate train` lands two or more ready branches of one repo as one gate job,
each car readied as a detached copy and merged in a scratch worktree at main's head, one `make
check` of the last merge's tree, then main fast-forwarded to it. Each case is a made-up repo
`crate` in a temp folder (its own HOME, state root and git identity) with cars `b1` and `b2` in
their worktrees, run as `gate train --in-job` with a job's mark and nothing queued, save lines 1
to 3, which the test's own queue takes in this process."""

import io
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from contextlib import redirect_stderr, redirect_stdout

import pytest

from claude_session import cli, gate, resolver
from test_land3_stamp import NICE_HEAD, OVERFLOW_TEXT
from test_land4_ready import (MANIFEST, NICE, OVERFLOW, RUNNER, SIDECAR, SOURCE, STAMPS, STUB,
                              Crate, doc, manifest, row)
from test_land5_publish import HYGIENE

CHECK = ("check:\n\t@echo check >> \"$$LAND_ORDER\"\n\t@eval \"$${CHECK_DO:-:}\"\n"
         "\t@exit $${CHECK_EXIT:-0}\n")
NICE_BASE = NICE_HEAD + "".join(row(n) for n in range(2, 8))


def base_files(stamp=True, hygiene=False):
    files = {".gitignore": ".claude/worktrees/\n", "Makefile": CHECK + (STAMPS if stamp else ""),
             "tools/stamp-stub": STUB, MANIFEST: manifest("1.0.0-alpha.1"),
             "README.md": doc("1.0.0-alpha.1"), SOURCE: doc("1.0.0-alpha.1"),
             SIDECAR: "aaaa  design/readme/source.md\naaaa  README.md\n", NICE: NICE_BASE,
             OVERFLOW: OVERFLOW_TEXT, "shared.txt": "base\n"}
    if hygiene:
        files["scripts/hygiene"] = HYGIENE
    return files


class Train(Crate):
    """`crate` on main, cars `b1` and `b2` each in its worktree, cut from main's first commit."""

    def __init__(self, tmp, stamp=True, hygiene=False):
        super().__init__(tmp, stamp, base_files(stamp, hygiene))
        if hygiene:
            os.chmod(str(self.repo / "scripts" / "hygiene"), 0o755)
            self.commit(self.repo, "the hygiene runs")
        self.root = resolver.state_dir(self.env)
        self.gid = self.env[gate.JOB_MARK]
        gate.entry_dir(self.root, self.gid).mkdir(parents=True)
        self.trees, self.msgs, self.shas = {}, {}, {}
        for b in ("b1", "b2"):
            self.trees[b] = self.repo / ".claude" / "worktrees" / b
            self.git(self.repo, "worktree", "add", "-q", "-b", b, str(self.trees[b]), "main")
            self.msgs[b] = tmp / ("msg-" + b)
            self.msgs[b].write_text("Merge %s: a made-up car\n\nOne line.\n" % b)
        self.m0 = self.main()

    def car(self, b, files):
        self.shas[b] = self.commit(self.trees[b], "the work of " + b, files)
        return self.shas[b]

    def words(self):
        return [str(self.repo)] + [w for b in ("b1", "b2")
                                   for w in (b, self.shas[b], str(self.msgs[b]))]

    def argv(self, words=None):
        return [sys.executable, str(RUNNER), "gate", "train", "--in-job",
                *(words if words is not None else self.words())]

    def train(self, env=None, words=None):
        p = subprocess.run(self.argv(words), env={**self.env, **(env or {})},
                           capture_output=True, text=True, timeout=600, cwd=str(self.tmp))
        return p.returncode, p.stdout, p.stderr

    def scratch(self):
        return self.repo / ".claude" / "worktrees" / ("train-" + self.gid)

    def record(self):
        return json.loads((gate.entry_dir(self.root, self.gid) / "check.json").read_text())

    def branches(self):
        return self.git(self.repo, "for-each-ref", "--format=%(refname:short)",
                        "refs/heads/b1", "refs/heads/b2").split()

    def rev(self, rev):
        return self.git(self.repo, "rev-parse", rev)

    def snap(self):
        g = lambda *a: self.git(self.repo, *a)                       # noqa: E731
        return (g("for-each-ref", "--format=%(refname) %(objectname)"),
                g("worktree", "list", "--porcelain"),
                g("status", "--porcelain", "--untracked-files=all"),
                [self.git(t, "status", "--porcelain", "--untracked-files=all")
                 for t in self.trees.values()], g("symbolic-ref", "-q", "HEAD"))


def stamped_cars(t):
    t.car("b1", {MANIFEST: manifest("1.0.0-alpha.2"), NICE: NICE_BASE + row(8, "car one"),
                 "f1": "one\n"})
    t.car("b2", {MANIFEST: manifest("1.0.0-alpha.2"), NICE: NICE_BASE + row(8, "car two"),
                 "f2": "two\n"})


def plain_cars(t):
    t.car("b1", {"f1": "one\n"})
    t.car("b2", {"f2": "two\n"})


@pytest.fixture
def green(tmp_path):
    t = Train(tmp_path)
    stamped_cars(t)
    seen = tmp_path / "seen"
    t.result = t.train(env={"REPO": str(t.repo), "SEEN": str(seen),
                            "CHECK_DO": "git -C $REPO rev-parse b1 b2 > $SEEN"})
    t.seen = seen.read_text().split() if seen.exists() else []
    return t


def ok_line(sha, copy, version, gid):
    return "land crate: ok %s, main readied, as %s, plugin %s, check %s\n" % (sha, copy, version,
                                                                             gid)


# 1 to 3. The call, through the test's own queue in this process.

def cli_run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = cli.main(list(argv))
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 1
    return rc, out.getvalue(), err.getvalue()


@pytest.fixture
def held(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: False)
    monkeypatch.setattr(gate, "wait", lambda root, gid, **kw: (2, None))
    monkeypatch.delenv(gate.JOB_MARK, raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "crate").mkdir()
    return resolver.state_dir(os.environ)


def test_r1_shape_two_cars_queue_one_train_entry(tmp_path, held):
    repo = str(tmp_path / "crate")
    cli_run("gate", "train", repo, "b1", "a1", "m1", "b2", "a2", "m2")
    (e,) = gate.entries(held)
    assert e["command"] == [*gate.self_argv(), "gate", "train", "--in-job", os.path.realpath(repo),
                            "b1", "a1", str(tmp_path / "m1"), "b2", "a2", str(tmp_path / "m2")]
    assert (e["label"], e.get("priority")) == ("train b1+b2", True)
    assert gate.train_branches(e["command"]) == ["b1", "b2"]


@pytest.mark.parametrize("words", [["b1", "a1", "m1", "b2"], ["b1", "a1", "m1", "b2", "a2", "m2",
                                                                "b3"],
                                   ["b1", "a1", "m1", "b1", "a2", "m2"]])
def test_r1_shape_a_bad_count_or_a_branch_twice_is_usage(tmp_path, held, words):
    rc, out, err = cli_run("gate", "train", str(tmp_path / "crate"), *words)
    assert (rc, out) == (2, "train crate: red usage exit 2\n"), err
    assert gate.entries(held) == []


@pytest.mark.parametrize("flag", ["--push", "--install"])
def test_r1_no_push_and_no_install(tmp_path, held, flag):
    # Amended by sq2b-train-publish R1: the flags are a train's now; with --in-job they are
    # `train ?: red usage exit 2`, before any queue, as gate land's are.
    rc, out, err = cli_run("gate", "train", "--in-job", flag, str(tmp_path / "crate"), "b1",
                           "a1", "m1", "b2", "a2", "m2")
    assert (rc, out) == (2, "train ?: red usage exit 2\n"), err
    rc, out, err = cli_run("gate", "train", "--in-job", flag, "no-such-crate", "b1", "a1", "m1",
                           "b2", "a2", "m2")
    assert (rc, out) == (2, "train ?: red usage exit 2\n"), err
    assert gate.entries(held) == []


def test_r2_one_car_is_gate_land(tmp_path, monkeypatch):
    def serve_now(root, popen=None):
        if not gate.entries(root):
            return False
        gate.serve(root, gate.Fx(idle=0, poll=0.05))
        return True
    monkeypatch.setattr(gate, "spawn_serve", serve_now)
    monkeypatch.delenv(gate.JOB_MARK, raising=False)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    repo, tree = tmp_path / "crate", tmp_path / "crate" / ".claude" / "worktrees" / "b1"
    repo.mkdir()
    git = lambda cwd, *a: subprocess.run(["git", "-C", str(cwd), *a], check=True,  # noqa: E731
                                         capture_output=True, text=True).stdout.strip()
    git(repo, "init", "-q", "-b", "main")
    (repo / ".gitignore").write_text(".claude/worktrees/\n")
    (repo / "Makefile").write_text("check:\n\t@true\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    git(repo, "worktree", "add", "-q", "-b", "b1", str(tree), "main")
    (tree / "f1").write_text("one\n")
    git(tree, "add", "f1")
    git(tree, "commit", "-qm", "work")
    sha = git(tree, "rev-parse", "HEAD")
    (tmp_path / "m1").write_text("Merge b1: a made-up car\n")
    rc, out, err = cli_run("gate", "train", str(repo), "b1", sha, str(tmp_path / "m1"))
    assert (rc, out) == (0, "land crate: ok %s, main readied\n" % sha), err
    root = resolver.state_dir(os.environ)
    (res,) = [json.loads(p.read_text()) for p in gate.gate_dir(root).glob("*/result.json")]
    assert gate.land_branch(res["command"]) == "b1" and gate.train_branches(res["command"]) is None


# 4 to 6. Stamped, green.

def test_r4_green_copies_stacked_and_trailed(green):
    t, (rc, out, err) = green, green.result
    assert rc == 0, (out, err)
    s, c1, c2 = t.main(), t.rev("main^1^2"), t.rev("main^2")
    assert t.rev("main^1^1") == t.m0
    for copy, b, version in ((c1, "b1", "1.0.0-alpha.2"), (c2, "b2", "1.0.0-alpha.3")):
        assert c1 != t.shas["b1"] and c2 != t.shas["b2"]
        assert t.body(copy).splitlines()[-1] == "Gate-Land: " + t.shas[b]
        assert '"version": "%s"' % version in t.show(copy, MANIFEST)
    assert t.git(t.repo, "log", "-1", "--format=%s", c2 + "^") == "b2: merge main"
    assert t.body(c2 + "^").splitlines()[-1] == "Gate-Land: " + t.shas["b2"]
    assert t.git(t.repo, "log", "-1", "--format=%s", c2) == "b2: plugin 1.0.0-alpha.3"
    nice = t.show(s, NICE)
    assert row(8, "car one").strip() in nice and row(9, "car two").strip() in nice
    assert t.seen == [t.shas["b1"], t.shas["b2"]]          # no branch moved before the merge
    assert [t.git(t.repo, "log", "-1", "--format=%s", r) for r in ("main", "main^1")] == [
        "Merge b2: a made-up car", "Merge b1: a made-up car"]


def test_r8_lines_two_land_lines_then_the_train_line(green):
    t, (rc, out, err) = green, green.result
    s, c1, c2 = t.main(), t.rev("main^1^2"), t.rev("main^2")
    assert (rc, out) == (0, ok_line(t.shas["b1"], c1, "1.0.0-alpha.2", t.gid)
                         + ok_line(t.shas["b2"], c2, "1.0.0-alpha.3", t.gid)
                         + "train crate: ok %s, 2 cars, check %s\n" % (s, t.gid)), err
    assert t.ran() == ["stamp", "stamp", "check"]
    assert "train-step: check: runs its own (a train)" in err
    rec = t.record()
    assert (rec["head"], rec["exit"], rec["worktree"]) == (s, 0, os.path.realpath(t.scratch()))


def test_r3_clean_worktrees_branches_and_scratch_gone_links_as_main_holds(tmp_path):
    t = Train(tmp_path)
    (t.repo / ".venv").mkdir()
    (t.repo / ".git" / "info" / "exclude").write_text(".venv\n")
    stamped_cars(t)
    rc, out, err = t.train()
    assert rc == 0, (out, err)
    assert t.branches() == []
    assert not any(p.exists() for p in t.trees.values()) and not t.scratch().exists()
    assert t.git(t.repo, "worktree", "list", "--porcelain").count("worktree ") == 2   # p1-crate
    assert t.record()["links"] == {".venv": True, ".venv-floor": False}
    assert (t.repo / ".venv").is_dir() and not (t.repo / ".venv").is_symlink()


# 7. No stamp target: true merges, no copies.

def test_r5_nostamp_true_merges_and_a_conflict_is_red_merge(tmp_path):
    (tmp_path / "a").mkdir()
    t = Train(tmp_path / "a", stamp=False)
    plain_cars(t)
    rc, out, err = t.train()
    s = t.main()
    assert (rc, out) == (0, "land crate: ok %s, main readied, check %s\n" % (t.shas["b1"], t.gid)
                         + "land crate: ok %s, main readied, check %s\n" % (t.shas["b2"], t.gid)
                         + "train crate: ok %s, 2 cars, check %s\n" % (s, t.gid)), err
    assert (t.rev("main^2"), t.rev("main^1^2"), t.rev("main^1^1")) == (
        t.shas["b2"], t.shas["b1"], t.m0)
    (tmp_path / "b").mkdir()
    t = Train(tmp_path / "b", stamp=False)
    t.car("b1", {"shared.txt": "one\n"})
    t.car("b2", {"shared.txt": "two\n"})
    before = t.snap()
    rc, out, err = t.train()
    assert (rc, out) == (1, "train crate: red merge exit 1, at b2, none landed\n"), err
    assert t.snap() == before and not t.scratch().exists()


# 8 to 11. A red before the fast-forward lands nothing.

def test_r9_red_check_moves_nothing(tmp_path):
    t = Train(tmp_path)
    stamped_cars(t)
    before = t.snap()
    rc, out, err = t.train(env={"CHECK_EXIT": "2"})
    assert (rc, out) == (2, "train crate: red check exit 2, none landed\n"), err
    assert t.snap() == before and not t.scratch().exists()


def bad_merge_file(t):
    t.msgs["b2"].write_text("Merge b9: not this car\n")


def dirty(t):
    (t.trees["b1"] / "loose").write_text("x\n")


def past(t):
    t.commit(t.trees["b2"], "past the sha", {"f3": "three\n"})


def off_main(t):
    t.git(t.repo, "switch", "-q", "-c", "elsewhere")


def beyond(t):
    t.commit(t.trees["b1"], "one edits shared", {"shared.txt": "one\n"})
    t.shas["b1"] = t.git(t.trees["b1"], "rev-parse", "HEAD")
    t.commit(t.trees["b2"], "two edits shared", {"shared.txt": "two\n"})
    t.shas["b2"] = t.git(t.trees["b2"], "rev-parse", "HEAD")


@pytest.mark.parametrize("how, line, hygiene, env", [
    (bad_merge_file, "red merge-file exit 1, at b2", False, {}),
    (dirty, "red worktree exit 1, at b1", False, {}),
    (past, "red sha exit 1, at b2", False, {}),
    (off_main, "red main exit 1", False, {}),
    (beyond, "red behind exit 1, at b2", False, {}),
    (None, "red hygiene exit 3", True, {"HYG_RANGE": "3"}),
])
def test_r9_red_reads_move_nothing(tmp_path, how, line, hygiene, env):
    t = Train(tmp_path, hygiene=hygiene)
    stamped_cars(t)
    if how:
        how(t)
    before = t.snap()
    rc, out, err = t.train(env=env)
    assert out == "train crate: %s, none landed\n" % line, err
    assert rc == int(line.split(" exit ")[1].split(",")[0])
    assert t.snap() == before and not t.scratch().exists()
    assert "check" not in t.ran()                  # T6: a red read is before the check
    if hygiene:
        assert "hygiene --require-private --commits %s.." % t.m0 in t.order.read_text()


@pytest.mark.parametrize("do, line", [
    ("git -C $REPO commit -q --allow-empty -m moved", "red sha exit 1"),
    ("echo x > $REPO/f1", "red main exit 1"),
    ("git -C $B1 commit -q --allow-empty -m more", "red sha exit 1, at b1"),
])
def test_r7_after_check_reads_again(tmp_path, do, line):
    t = Train(tmp_path, stamp=False)
    plain_cars(t)
    rc, out, err = t.train(env={"CHECK_DO": do, "REPO": str(t.repo), "B1": str(t.trees["b1"])})
    assert (rc, out) == (1, "train crate: %s, none landed\n" % line), err
    assert t.branches() == ["b1", "b2"]
    assert all(p.exists() for p in t.trees.values()) and not t.scratch().exists()


def test_r9_cut_in_the_check(tmp_path):
    t = Train(tmp_path, stamp=False)
    plain_cars(t)
    mark = tmp_path / "in-check"
    before = t.snap()
    p = subprocess.Popen(t.argv(), env={**t.env, "CHECK_DO": "touch %s; sleep 30" % mark},
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         cwd=str(t.tmp), start_new_session=True)
    end = time.time() + 60
    while not mark.exists() and time.time() < end and p.poll() is None:
        time.sleep(0.1)
    os.killpg(p.pid, signal.SIGTERM)
    out, err = p.communicate(timeout=60)
    assert (p.returncode, out) == (124, "train crate: red cut exit 124, none landed\n"), err
    assert t.snap() == before and not t.scratch().exists()


# 12. A red after the fast-forward: main stands.

def test_r8_after_ff_a_refused_remove(tmp_path):
    t = Train(tmp_path, stamp=False)
    plain_cars(t)
    stub = tmp_path / "bin"
    stub.mkdir()
    (stub / "git").write_text(
        '#!/bin/sh\n'
        'if [ "$1" = "-c" ] && [ "$2" = "core.fsmonitor=false" ] && '
        '[ "$3" = "-c" ] && [ "$4" = "core.hooksPath=/dev/null" ] && '
        '[ "$5" = "-c" ] && [ "$6" = "safe.bareRepository=explicit" ] && '
        '[ "$7" = worktree ] && [ "$8" = remove ]; then\n'
        '  case "$9" in */worktrees/b2) echo refused >&2; exit 3 ;; esac\n'
        'fi\nexec %s "$@"\n' % shutil.which("git"))
    os.chmod(str(stub / "git"), 0o755)
    rc, out, err = t.train(env={"PATH": "%s:%s" % (stub, t.env["PATH"])})
    s = t.main()
    assert (rc, out) == (3, "land crate: ok %s, main readied, check %s\n" % (t.shas["b1"], t.gid)
                         + "land crate: red remove exit 3\n"
                         + "train crate: red remove exit 3, at b2, main at %s, check %s\n"
                         % (s, t.gid)), err
    assert t.rev("main^2") == t.shas["b2"] and t.rev("main^1^2") == t.shas["b1"]
    assert t.branches() == ["b2"]
    assert not t.trees["b1"].exists() and t.trees["b2"].exists() and not t.scratch().exists()


# 13. A red train voids no car's own kept check.

def test_r10_kept_a_cars_green_record_outlives_a_red_train(tmp_path):
    t = Train(tmp_path, stamp=False)
    plain_cars(t)
    env = {**t.env, "CHECK_DO": 'case "$PWD" in *train-*) exit 2 ;; esac'}
    ids = {"b1": "20261110-000000-2", "b2": "20261110-000000-3"}
    for b, gid in ids.items():
        gate.entry_dir(t.root, gid).mkdir(parents=True)
        cmd = [*gate.self_argv(), *gate.CHECK_JOB, str(t.trees[b])]
        p = subprocess.run(cmd, env={**env, gate.JOB_MARK: gid}, capture_output=True, text=True,
                           timeout=300)
        assert p.returncode == 0, p.stderr
        gate.result_path(t.root, gid).write_text(json.dumps(
            {"id": gid, "command": cmd, "exit": 0, "key": gate.repo_key(str(t.trees[b])),
             "repo": str(t.trees[b])}))
    tid = "20261110-000000-4"
    gate.entry_dir(t.root, tid).mkdir(parents=True)
    p = subprocess.run(t.argv(), env={**env, gate.JOB_MARK: tid}, capture_output=True, text=True,
                       timeout=300, cwd=str(t.tmp))
    assert (p.returncode, p.stdout) == (2, "train crate: red check exit 2, none landed\n"), p.stderr
    gate.result_path(t.root, tid).write_text(json.dumps(
        {"id": tid, "command": [*gate.self_argv(), *gate.TRAIN_JOB, *t.words()], "exit": 2,
         "key": gate.repo_key(str(t.repo)), "repo": str(t.repo)}))
    lid = "20261110-000000-5"
    gate.entry_dir(t.root, lid).mkdir(parents=True)
    p = subprocess.run([sys.executable, str(RUNNER), "gate", "land", "--in-job", str(t.repo),
                        "b1", t.shas["b1"], str(t.msgs["b1"])], env={**env, gate.JOB_MARK: lid},
                       capture_output=True, text=True, timeout=300, cwd=str(t.tmp))
    assert (p.returncode, p.stdout) == (0, "land crate: ok %s, main readied, check %s\n"
                                        % (t.shas["b1"], ids["b1"])), p.stderr


# 14. The gate's reads.

def test_r11_gate_a_train_holds_a_light_entry_and_is_check_like():
    cmd = [*gate.self_argv(), *gate.TRAIN_JOB, "/main", "b1", "a" * 40, "/m1", "b2", "b" * 40,
           "/m2"]
    trn = {"id": "20991231-000000-1", "key": "K", "repo": "/main", "command": cmd}
    li = {"id": "20991231-000000-2", "key": "K", "repo": "/main/.claude/worktrees/b2",
          "light": True}
    assert [why for _, why in gate._holds([li], [trn])] == [("key", "main")]
    got = dict((e["id"], why) for e, why in gate._holds([trn, li], []))
    assert got[li["id"]] == ("key", "main") and got[trn["id"]] is None
    assert gate.train_branches(cmd) == ["b1", "b2"] and gate.land_branch(cmd) is None
    assert gate.train_branches(cmd[:-1]) is None and gate.train_branches(cmd[:-3]) is None
    assert gate._check_like(cmd) and gate.command_kind(cmd) == "gate land"
    assert gate.is_flake({**trn, "may_rerun": None}, 2, None) is None


# Build 2, the fix round after review 1: T1 to T6.

def git_stub(tmp_path, case, keep_hooks=False):
    d = tmp_path / "bin"
    d.mkdir(exist_ok=True)
    flags = "-c core.fsmonitor=false -c safe.bareRepository=explicit" \
        + ("" if keep_hooks else " -c core.hooksPath=/dev/null")
    (d / "git").write_text(
        '#!/bin/sh\n'
        'HAD_SAFE=0\n'
        'if [ "$1" = "-c" ] && [ "$2" = "core.fsmonitor=false" ] && '
        '[ "$3" = "-c" ] && [ "$4" = "core.hooksPath=/dev/null" ] && '
        '[ "$5" = "-c" ] && [ "$6" = "safe.bareRepository=explicit" ]; then\n'
        '  HAD_SAFE=1; shift 6\n'
        'fi\n'
        '%s\n'
        'if [ "$HAD_SAFE" = 1 ]; then set -- %s "$@"; fi\n'
        'exec %s "$@"\n' % (case, flags, shutil.which("git")))
    os.chmod(str(d / "git"), 0o755)
    return {"PATH": "%s:%s" % (d, os.environ["PATH"])}


def post_checkout(t, body):
    h = t.repo / ".git" / "hooks" / "post-checkout"
    h.write_text('#!/bin/sh\ncase "$PWD" in *train-*) %s ;; esac\nexit 0\n' % body)
    os.chmod(str(h), 0o755)
    return git_stub(t.tmp, ":", keep_hooks=True)


def cut_at(t, mark, env=None):
    """The train run until `mark` is there, then the gate's cut: SIGTERM to its group."""
    p = subprocess.Popen(t.argv(), env={**t.env, **(env or {})}, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, cwd=str(t.tmp),
                         start_new_session=True)
    end = time.time() + 40
    while not mark.exists() and time.time() < end and p.poll() is None:
        time.sleep(0.1)
    os.killpg(p.pid, signal.SIGTERM)
    out, err = p.communicate(timeout=60)
    return p.returncode, out, err


def test_t1_a_failing_post_checkout_hook_leaves_no_scratch(tmp_path):
    t = Train(tmp_path, stamp=False)
    plain_cars(t)
    env = post_checkout(t, "exit 1")
    before = t.snap()
    rc, out, err = t.train(env=env)
    assert (rc, out) == (1, "train crate: red worktree exit 1, none landed\n"), err
    assert t.snap() == before and not t.scratch().exists()


def test_t1_a_cut_in_worktree_add_leaves_no_scratch(tmp_path):
    t = Train(tmp_path, stamp=False)
    plain_cars(t)
    mark = tmp_path / "in-add"
    env = post_checkout(t, "touch %s; sleep 30" % mark)
    before = t.snap()
    rc, out, err = cut_at(t, mark, env)
    assert (rc, out) == (124, "train crate: red cut exit 124, none landed\n"), err
    assert t.snap() == before and not t.scratch().exists()


def test_t1_a_link_that_cannot_be_made_leaves_no_scratch(tmp_path):
    t = Train(tmp_path, stamp=False)
    plain_cars(t)
    cfg = tmp_path / ".claude" / "agentik"
    cfg.mkdir(parents=True)
    (cfg / "profiles.yaml").write_text("gate:\n  check_links: [.venv, sub/.venv]\n")
    (t.repo / "sub" / ".venv").mkdir(parents=True)
    (t.repo / ".git" / "info" / "exclude").write_text("sub/\n")
    env = {k: v for k, v in t.env.items() if k != "CLAUDE_CONFIG_DIR"}
    p = subprocess.run(t.argv(), env=env, capture_output=True, text=True, cwd=str(t.tmp),
                       timeout=300)
    assert p.returncode == 0, p.stderr
    assert "sub/.venv" in p.stderr
    assert t.record()["links"] == {".venv": False, "sub/.venv": False}
    assert not t.scratch().exists()


def test_t2_a_cut_on_the_read_after_the_fast_forward_is_r8s_red(tmp_path):
    t = Train(tmp_path, stamp=False)
    plain_cars(t)
    mark = tmp_path / "in-read"
    env = git_stub(tmp_path, 'if [ "$*" = "rev-parse -q --verify refs/heads/main" ] && [ ! -e %s ]'
                   '; then touch %s; sleep 30; fi' % (mark, mark))
    rc, out, err = cut_at(t, mark, env)
    s = t.main()
    assert t.rev("main^2") == t.shas["b2"] and t.rev("main^1^2") == t.shas["b1"]
    assert (rc, out) == (124, "land crate: ok %s, main readied, check %s\n" % (t.shas["b1"], t.gid)
                         + "land crate: ok %s, main readied, check %s\n" % (t.shas["b2"], t.gid)
                         + "train crate: red cut exit 124, at b1, main at %s, check %s\n"
                         % (s, t.gid)), err
    assert "main stands at %s" % s in err
    assert t.branches() == [] and not any(p.exists() for p in t.trees.values())
    assert not t.scratch().exists()


def p10_commands():
    echo = ["echo", *gate.TRAIN_JOB, "/r", "b1", "a", "m", "b2", "b", "m"]
    return {"echo": echo, "gate run": [*gate.self_argv(), "gate", "run", "/r", "--", *echo]}


@pytest.mark.parametrize("form", ["echo", "gate run"])
def test_t3_a_command_that_only_holds_the_words_is_no_train(form):
    cmd = p10_commands()[form]
    assert gate.train_branches(cmd) is None
    assert not gate._check_like(cmd) and gate.command_kind(cmd) != "gate land"
    trn = {"id": "20991231-000000-1", "key": "K", "repo": "/r", "command": cmd}
    li = {"id": "20991231-000000-2", "key": "K", "repo": "/r/.claude/worktrees/b2", "light": True}
    assert [why for _, why in gate._holds([li], [trn])] == [None]


def test_t3_the_command_gate_train_queues_is_one(tmp_path, held):
    repo = str(tmp_path / "crate")
    cli_run("gate", "train", repo, "b1", "a1", "m1", "b2", "a2", "m2")
    (e,) = gate.entries(held)
    assert gate.train_branches(e["command"]) == ["b1", "b2"]
    assert gate._check_like(e["command"]) and gate.command_kind(e["command"]) == "gate land"


def test_t3_a_red_job_of_the_echo_form_voids_a_cars_kept_check(tmp_path):
    t = Train(tmp_path, stamp=False)
    plain_cars(t)
    kid = "20261110-000000-2"
    gate.entry_dir(t.root, kid).mkdir(parents=True)
    cmd = [*gate.self_argv(), *gate.CHECK_JOB, str(t.trees["b1"])]
    p = subprocess.run(cmd, env={**t.env, gate.JOB_MARK: kid}, capture_output=True, text=True,
                       timeout=300)
    assert p.returncode == 0, p.stderr
    gate.result_path(t.root, kid).write_text(json.dumps(
        {"id": kid, "command": cmd, "exit": 0, "key": gate.repo_key(str(t.trees["b1"])),
         "repo": str(t.trees["b1"])}))
    tid = "20261110-000000-4"
    gate.entry_dir(t.root, tid).mkdir(parents=True)
    gate.result_path(t.root, tid).write_text(json.dumps(
        {"id": tid, "command": ["echo", *gate.TRAIN_JOB, *t.words()], "exit": 2,
         "key": gate.repo_key(str(t.repo)), "repo": str(t.repo)}))
    lid = "20261110-000000-5"
    gate.entry_dir(t.root, lid).mkdir(parents=True)
    p = subprocess.run([sys.executable, str(RUNNER), "gate", "land", "--in-job", str(t.repo),
                        "b1", t.shas["b1"], str(t.msgs["b1"])], env={**t.env, gate.JOB_MARK: lid},
                       capture_output=True, text=True, timeout=300, cwd=str(t.tmp))
    assert (p.returncode, p.stdout) == (0, "land crate: ok %s, main readied\n" % t.shas["b1"]), \
        p.stderr
    assert "check: runs its own (%s is red after %s)" % (tid, kid) in p.stderr


def test_t4_a_cut_in_a_cars_step_names_no_car(tmp_path):
    t = Train(tmp_path)
    stamped_cars(t)
    mark = tmp_path / "in-ready"
    env = git_stub(tmp_path, 'if [ "$1 $2 $3" = "checkout -q --detach" ]; then touch %s; sleep 30;'
                   ' fi' % mark)
    before = t.snap()
    rc, out, err = cut_at(t, mark, env)
    assert (rc, out) == (124, "train crate: red cut exit 124, none landed\n"), err
    assert t.snap() == before and not t.scratch().exists()


@pytest.mark.parametrize("stamp", [True, False])
def test_t5_one_sha_under_two_branches_is_red_sha(tmp_path, stamp):
    t = Train(tmp_path, stamp=stamp)
    sha = t.car("b1", {"f1": "one\n"})
    t.git(t.trees["b2"], "reset", "-q", "--hard", sha)
    t.shas["b2"] = sha
    before = t.snap()
    rc, out, err = t.train()
    assert (rc, out) == (1, "train crate: red sha exit 1, at b2, none landed\n"), err
    assert t.snap() == before and not t.scratch().exists() and "check" not in t.ran()


def test_t6_r5_a_merge_that_makes_another_tree_is_red_merge(tmp_path):
    t = Train(tmp_path)
    stamped_cars(t)
    env = git_stub(tmp_path, 'case "$PWD" in *train-*) if [ "$1 $2" = "merge --no-ff" ]; then\n'
                   '  G=%s; "$G" "$@" || exit $?\n  echo extra > extra.txt && "$G" add extra.txt\n'
                   '  N=$("$G" commit-tree "$("$G" write-tree)" -p HEAD^1 -p HEAD^2 -m other)\n'
                   '  exec "$G" update-ref HEAD "$N"\nfi ;; esac' % shutil.which("git"))
    before = t.snap()
    rc, out, err = t.train(env=env)
    assert (rc, out) == (1, "train crate: red merge exit 1, at b1, none landed\n"), err
    assert "makes a tree other than its own" in err
    assert t.snap() == before and not t.scratch().exists() and "check" not in t.ran()
