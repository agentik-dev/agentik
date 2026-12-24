"""Row s2-cutover-ancestry-refusal R5 and R7: `--install` refuses, before it starts `claude` or
queues a gate job, where main's head S holds an `import.lock` and a final tag or an installed
plugin's commit is not in the import, or the root ledger does not resolve. Each case is
in1-install-one-repo's made-up `crate` of two components, with its stubs: a fake `claude` and
`ps`, Claude Code's installed-plugins file under a made-up config folder, and every other path
under the temp HOME. No case starts a real `claude` or reads the real installed-plugins file."""

import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from claude_session import deliver, gate
from test_in1_install_one_repo import jobs, suite
from test_land5_publish import RUNNER, Crate, line
from test_land5b_install import Box, _stop

LEDGER_2 = "---\nformat: 2\n---\n# Decisions\n"
LEDGER_1 = "# Decisions\n\n## 1. A made-up first decision\n"
PARTS = [("murmur", "1.0.1", False, False), ("spool", "1.0.1", False, False)]
UPDATES = ["claude plugin marketplace update acme", "claude plugin update murmur@acme"]
INSTALLED = ("install crate/murmur: ok murmur@acme 1.0.0 to 1.0.1\n"
             "install crate/spool: ok spool@acme 1.0.1, already installed\n"
             "install crate: ok, 2 components\n")
REFUSED = "install crate: red ancestry exit 1\n"


SYSTEM = "/usr/bin:/bin:/usr/sbin:/sbin"


@pytest.fixture
def b(tmp_path):
    """The crate; every call's PATH is its stubs and the system's folders alone, so a case that
    lost its stubs finds no `claude` at all (R18, note 9)."""
    c = Crate(tmp_path.resolve())
    c.env["PATH"] = SYSTEM
    box = Box(c)
    assert box.env["PATH"].split(os.pathsep) == [str(c.tmp / "stubs"), str(c.tmp / "rec"),
                                                 *SYSTEM.split(":")]
    assert shutil.which("claude", path=SYSTEM) is None
    assert shutil.which("claude", path=box.env["PATH"]) == str(c.tmp / "stubs" / "claude")
    yield box
    _stop(c)


def answered(b, *args, wall=20):
    """`gate publish` as `b.publish` runs it, held to `wall` seconds: its process group is stopped
    then and the case fails, so a hang stops no other case."""
    p = subprocess.Popen([sys.executable, str(RUNNER), "gate", "publish", *args],
                         env={**b.c.env, **b.env}, cwd=str(b.c.tmp), stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)
    try:
        out, err = p.communicate(timeout=wall)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        pytest.fail("no answer in %d s" % wall)
    return p.returncode, out, err


def imported(b, ledger=LEDGER_2, lock=True, lag=False):
    """The crate as an import of two components, pushed: their final tags, then `import.lock`.
    `lag`: the installed murmur is at a commit its old repository made after the import."""
    suite(b, PARTS, extra={"DECISIONS.md": ledger, "decisions/log.jsonl": "{}\n"})
    git, repo = b.c.git, b.c.repo
    at = b.c.sha("main")
    for name in ("murmur", "spool"):
        git(repo, "tag", name + "-final", at)
    if lock:
        b.c.commit("the lock", {"import.lock": "# name\tprefix\tcommit\ttree\n" + "".join(
            "%s\tplugins/%s\t%s\t%s\n" % (n, n, at, "cd" * 20) for n in ("murmur", "spool"))})
        git(repo, "push", "-q", "origin", "main")
    later = at
    if lag:
        tree = git(repo, "rev-parse", at + "^{tree}")
        later = git(repo, "commit-tree", tree, "-p", at, "-m", "after the import")
    entry = {"scope": "user", "installPath": "/x/made-up"}
    b.installed({"murmur@acme": [dict(entry, version="1.0.0", gitCommitSha=later)],
                 "spool@acme": [dict(entry, version="1.0.1", gitCommitSha=at)]})
    return at


def pushed(b):
    return line(b.c, "ok %s, already pushed" % b.c.sha("main"))


def snapshot(*folders):
    """Every path below the folders, each with its kind, size and bytes (a link's target)."""
    out = {}
    for folder in folders:
        for p in [folder] + sorted(folder.rglob("*")):
            if p.is_symlink():
                out[str(p)] = ("link", os.readlink(str(p)))
            elif p.is_file():
                out[str(p)] = ("file", p.stat().st_size, p.read_bytes())
            else:
                out[str(p)] = ("folder" if p.is_dir() else "absent",)
    return out


def call_env(b, monkeypatch):
    """The environment `gate publish` hands deliver.turn, for a turn run in this process. It is
    this process's own as well: deliver finds `claude` on the process's PATH, so without it a
    turn that is not refused would start the machine's real one."""
    env = {**b.c.env, **b.env}
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert shutil.which("claude") == str(b.c.tmp / "stubs" / "claude")
    return env


@pytest.mark.parametrize("shape,said", [
    (dict(lag=True), "not-ancestor: murmur@acme"),
    (dict(ledger=LEDGER_1), "root-ledger: DECISIONS.md")])
def test_a_lagging_import_installs_nothing(b, shape, said):
    imported(b, **shape)
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, out) == (1, pushed(b) + REFUSED), err
    assert "install-step: ancestry: refused: " + said in err
    assert b.ran() == []
    assert jobs(b) == [] and not gate.entries(b.c.root)


@pytest.mark.parametrize("shape", [dict(lag=True), dict(ledger=LEDGER_1)])
def test_a_refused_install_writes_nothing(b, shape, capfd, monkeypatch):
    """R7: the install's own turn; the temp HOME holds the config, the state root and the repo.
    The stubs' own argv log of `git` is left out: the recorder writes it, not the verb."""
    imported(b, **shape)
    env, log = call_env(b, monkeypatch), str(b.c.tmp / "git-argv")
    before = snapshot(b.c.tmp)
    got = deliver.turn(str(b.c.repo), b.c.root, env)
    after = snapshot(b.c.tmp)
    assert got == (REFUSED.rstrip("\n"), 1), capfd.readouterr().err
    assert {k: v for k, v in after.items() if k != log} == \
        {k: v for k, v in before.items() if k != log}


def test_dry_run_gives_the_same_red(b):
    imported(b, lag=True)
    rc, out, err = b.publish("--dry-run", str(b.c.repo), "--install")
    assert (rc, out.splitlines()[-1] + "\n") == (1, REFUSED), err
    assert "ancestry: refused: not-ancestor: murmur@acme" in err
    assert b.ran() == []


def test_a_final_tag_outside_its_import_is_red(b):
    imported(b)
    b.c.git(b.c.repo, "tag", "-f", "spool-final", b.c.sha("main"))
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, out) == (1, pushed(b) + REFUSED), err
    assert "ancestry: refused: final-tag-not-in-import: spool-final" in err
    assert b.ran() == []


def test_an_accepted_import_installs_as_before(b):
    at = imported(b)
    entry = {"scope": "user", "installPath": "/x/made-up"}
    b.installed({"murmur@acme": [dict(entry, version="1.0.0", gitCommitSha=at)],
                 "spool@acme": [dict(entry, version="1.0.1")]})
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, out) == (0, pushed(b) + INSTALLED), err
    assert b.ran() == UPDATES
    assert "install-step: ancestry: named: no-commit: spool@acme" in err      # R3, a note alone
    assert "refused" not in err


def test_a_launcher_with_no_plugin_entry_is_a_note(b):
    at = imported(b)
    b.installed({"murmur@acme": [{"scope": "user", "version": "1.0.0", "installPath": "/x/m",
                                  "gitCommitSha": at}]})
    prefix = b.c.tmp / "prefix"
    (prefix / "bin").mkdir(parents=True)
    (prefix / "bin" / "agentik-spool").write_text("#!/bin/sh\n")
    rc, out, err = b.publish("--dry-run", str(b.c.repo), "--install", env={"PREFIX": str(prefix)})
    assert rc == 0, err
    assert "ancestry: named: " in err and str(prefix / "bin" / "agentik-spool") in err


def test_unreadable_record_is_2(b):
    imported(b)
    (Path(b.config) / "plugins" / "installed_plugins.json").write_text("{")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, out) == (2, pushed(b) + "install crate: red ancestry exit 2\n"), err
    assert "install-step: ancestry: error: " in err
    assert b.ran() == []


@pytest.mark.parametrize("flags", [(), ("--dry-run",)])
def test_a_fifo_for_the_installed_file_is_2_and_never_a_hang(b, flags):
    imported(b)                                           # R12
    path = Path(b.config) / "plugins" / "installed_plugins.json"
    path.unlink()
    os.mkfifo(str(path))
    rc, out, err = answered(b, *flags, str(b.c.repo), "--install")
    assert (rc, out.splitlines()[-1]) == (2, "install crate: red ancestry exit 2"), err
    assert "install-step: ancestry: error: " in err
    assert b.ran() == []


@pytest.mark.parametrize("lock,code", [(False, 0), (True, 1)])
def test_a_repo_by_another_spelling_is_the_same_repo(b, lock, code, capfd, monkeypatch):
    imported(b, lock=lock, lag=True)                      # R13
    other = b.c.tmp / "CRATE"
    if not other.exists():
        pytest.skip("this volume does not fold case")
    assert deliver.ancestry(str(other), b.c.sha("main"), call_env(b, monkeypatch)) == code
    err = capfd.readouterr().err
    assert ("ancestry: refused: not-ancestor: murmur@acme" in err) is lock
    assert lock or "ancestry: " not in err


def test_a_check_that_cannot_be_imported_is_red(b, monkeypatch, capfd):
    imported(b)
    monkeypatch.setitem(sys.modules, "agentik_core.ancestry", None)
    monkeypatch.delattr("agentik_core.ancestry", raising=False)
    got = deliver.turn(str(b.c.repo), b.c.root, call_env(b, monkeypatch))
    assert got == ("install crate: red ancestry exit 2", 2), capfd.readouterr().err
    assert b.ran() == []


def test_a_repository_with_no_import_lock_is_not_judged(b):
    imported(b, lock=False, lag=True, ledger=LEDGER_1)
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, out) == (0, pushed(b) + INSTALLED), err
    assert b.ran() == UPDATES
    assert "ancestry: " not in err


@pytest.mark.parametrize("where", ["plain", "gone", "below"])
def test_no_repository_is_exit_1_and_nothing_written(b, where, capfd, monkeypatch):
    """R29: a folder that is no repository's top, by the verb and by the install's own turn."""
    imported(b)
    (b.c.tmp / "plain").mkdir()
    at = b.c.repo / "plugins" if where == "below" else b.c.tmp / where
    env, log = call_env(b, monkeypatch), str(b.c.tmp / "git-argv")
    before = snapshot(b.c.tmp)
    got = deliver.turn(str(at), b.c.root, env)
    after = snapshot(b.c.tmp)
    assert got[1] == 1 and got[0].endswith(" exit 1"), got
    assert {k: v for k, v in after.items() if k != log} == {k: v for k, v in before.items() if k != log}
    capfd.readouterr()
    assert deliver.ancestry(str(at), "HEAD", env) == 1
    assert "ancestry: refused: no-repository: " + str(at) in capfd.readouterr().err
    rc, out, err = b.publish(str(at), "--install")
    assert rc == 1 and b.ran() == [] and not jobs(b), out + err


def test_the_hold_comes_first(b):
    imported(b, lag=True)
    b.ps_text.write_text("4242 /usr/local/bin/relay run --repo x\n")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert rc == 1 and out.splitlines()[-1].startswith("install crate: held install: "), err
    assert "ancestry: " not in err
    assert json.loads((Path(b.config) / "plugins" / "installed_plugins.json").read_text())
