"""The fixture home every steps file of features/ shares, and its steps.

scripts/gherkin-run loads the steps files in name order, so this one loads first, and the
others reach it as `sys.modules["gherkin_steps__fixture"]`. Each scenario gets a temporary
folder holding its `HOME`, `XDG_STATE_HOME`, `XDG_CONFIG_HOME`, `TMPDIR` and repositories
with made-up names; the tool runs as `python -m decisions` in a child, under the runner's
interpreter and the runner's `PYTHONPATH` made absolute, so a scratch copy of the code put
first on `PYTHONPATH` is the code the child runs. No step reads the real home, and no
variable of an agent's session reaches a child.

A prompt at the terminal is driven from a pseudo-terminal by `DRIVER`, a script the fixture
writes under a name of the scenario's choice. It leaves its parent, so its own parent is
the system's first process and no process of the run that started it is an ancestor of the
child; then it starts the child on a new pseudo-terminal (the child's controlling terminal,
`/dev/tty`, held open on descriptor 3, since a terminal no descriptor holds is no longer the
controlling one), with standard input from `/dev/null` and standard output and error in files,
answers the one prompt it reads as the scenario asks, and writes what it saw to a file.
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time

from gherkin_run import step

TOP = os.getcwd()
GIT = ["git", "-c", "user.name=proj", "-c", "user.email=", "-c", "commit.gpgsign=false",
       "-c", "init.defaultBranch=main"]
WALL = 90

DRIVER = r'''import json, os, pty, re, select, signal, sys, time
spec = json.load(open(sys.argv[1]))
if os.fork():
    os._exit(0)
os.setsid()
if os.fork():
    os._exit(0)
deadline = time.time() + 10
while os.getppid() != 1 and time.time() < deadline:
    time.sleep(0.01)
orphan = os.getppid()
pid, fd = pty.fork()
if pid == 0:
    try:
        os.chdir(spec["cwd"])
        null = os.open("/dev/null", os.O_RDONLY)
        out = os.open(spec["stdout"], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        err = os.open(spec["stderr"], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.dup2(0, 3, inheritable=True)  # the terminal stays open, so it stays the child's
        os.dup2(null, 0)
        os.dup2(out, 1)
        os.dup2(err, 2)
        os.execve(spec["argv"][0], spec["argv"], spec["env"])
    finally:
        os._exit(127)
seen, typed, end, status = b"", [], time.time() + spec["wall"], None
while time.time() < end:
    done, found_status = os.waitpid(pid, os.WNOHANG)
    ready, _, _ = select.select([fd], [], [], 0.05)
    data = b""
    if ready:
        try:
            data = os.read(fd, 4096)
        except OSError:
            data = b""
    if data:
        seen += data
    elif not done:
        time.sleep(0.02)
    found = re.search(rb"type the code ([A-Z0-9]+) ", seen)
    if found and not typed and not done:
        code = found.group(1)
        wrong = b"Z" * len(code) if code != b"Z" * len(code) else b"Y" * len(code)
        near = code[:-1] + (b"2" if code[-1:] != b"2" else b"3")
        lines = {"the code": [code], "a wrong code": [wrong, code], "an empty line": [b"", code],
                 "the code with one character changed": [near, code]}[spec["answer"]]
        typed = [line.decode("ascii") for line in lines]
        os.write(fd, b"".join(line + b"\n" for line in lines))
    if done and not data:
        status = found_status
        break
if status is None:
    os.kill(pid, signal.SIGKILL)
    _done, status = os.waitpid(pid, 0)
exit_code = os.waitstatus_to_exitcode(status) if hasattr(os, "waitstatus_to_exitcode") else (
    os.WEXITSTATUS(status) if os.WIFEXITED(status) else -os.WTERMSIG(status))
with open(spec["result"] + ".part", "w") as handle:
    json.dump({"exit": exit_code, "terminal": seen.decode("utf-8", "replace"), "typed": typed,
               "orphan_parent": orphan}, handle)
os.rename(spec["result"] + ".part", spec["result"])
'''

# The child's wrapper, saved as bin/person-session: eg5's check 3 (spec 19.1) refuses the
# driver's pseudo-terminal by design, since the session leader's parent is the driver's Python.
# These features prove the challenge and the batch, not check 3 (19.1's own feature is another
# row's), so in the child alone the wrapper makes `terminal.HOST["exe"]` read the session
# leader's parent as a terminal application's own executable, as tests/test_qa4_direct_check3.py
# fakes it (a login there would lead to process 1, which never vouches); every other lookup,
# check 2's included, stays real. Then it runs `-c CODE`, `-m MODULE` or a script, with its
# arguments, as the interpreter would.
PERSON = r'''import os, runpy, sys
from decisions import terminal
real = terminal.HOST["exe"]
sid = os.getsid(0)
parent = os.getppid() if sid == os.getpid() else next(
    (ppid for pid, ppid, _tty, _cmd in terminal.HOST["procs"]() or () if pid == sid), None)
def exe(pid):
    return terminal.TERMINAL_EXES[0] if parent is not None and pid == parent else real(pid)
terminal.HOST["exe"] = exe
argv = sys.argv[1:]
if argv[0] == "-c":
    sys.argv = ["-c"] + argv[2:]
    exec(compile(argv[1], "<string>", "exec"), {"__name__": "__main__"})
elif argv[0] == "-m":
    sys.argv = [argv[1]] + argv[2:]
    runpy.run_module(argv[1], run_name="__main__", alter_sys=True)
else:
    sys.argv = argv
    runpy.run_path(argv[0], run_name="__main__")
'''


def lib_path():
    """The runner's PYTHONPATH, each entry made absolute against the folder it runs in."""
    return os.pathsep.join(os.path.join(TOP, part) for part in
                           os.environ.get("PYTHONPATH", "").split(os.pathsep) if part)


class Home:
    """One scenario's temporary folder: the home, the state and config folders, TMPDIR and a
    folder for stubs; removed after the scenario."""

    def __init__(self, ctx):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="decisions-feature-"))
        ctx.cleanup(lambda: shutil.rmtree(self.top, True))
        self.home, self.state, self.config, self.tmp, self.bin, self.runs = [
            os.path.join(self.top, name) for name in
            ("home", "state", "config", "tmp", "bin", "runs")]
        for folder in (self.home, self.state, self.config, self.tmp, self.bin, self.runs):
            os.makedirs(folder)
        self.repos = os.path.join(self.top, "repos")
        os.makedirs(self.repos)
        self.env = {"HOME": self.home, "XDG_STATE_HOME": self.state,
                    "XDG_CONFIG_HOME": self.config, "TMPDIR": self.tmp,
                    "AGENTIK_STATE_DB": os.path.join(self.state, "agentik", "state.db"),
                    "PATH": "/usr/bin:/bin", "PYTHONPATH": lib_path(),
                    "PYTHONDONTWRITEBYTECODE": "1", "LANG": "en_US.UTF-8", "TERM": "dumb",
                    "GIT_CONFIG_NOSYSTEM": "1"}
        self.count = 0

    def child_env(self, **extra):
        env = dict(self.env)
        env.update(extra)
        return env

    def git(self, repo, *argv):
        subprocess.run(GIT + ["-C", repo] + list(argv), check=True, env=self.env,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.PIPE, timeout=WALL)

    def run(self, argv, cwd, env=None, python=None):
        """`python -m decisions argv` in `cwd`; the finished process, its output as text."""
        return subprocess.run([python or sys.executable, "-m", "decisions"] + list(argv),
                              cwd=cwd, env=env or self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=WALL)

    def ok(self, argv, cwd, env=None):
        p = self.run(argv, cwd, env)
        assert p.returncode == 0, ("exit", p.returncode, argv, p.stdout[-600:], p.stderr[-600:])
        return p

    def repo(self, name, drafts=None, commit=True):
        """A git repository `name` holding a format-2 ledger made by `init --format 2`, with
        `drafts` ({number: text}) in decisions/proposed/, committed."""
        repo = os.path.join(self.repos, name)
        os.makedirs(repo)
        self.git(repo, "init", "-q", "-b", "main")
        self.ok(["init", "--format", "2"], repo)
        for number, text in sorted((drafts or {}).items()):
            write(os.path.join(repo, "decisions", "proposed", "%04d-draft.md" % number), text)
        if commit:
            self.git(repo, "add", ".")
            self.git(repo, "commit", "-q", "-m", "the ledger")
        return repo

    def at_terminal(self, argv, cwd, parent="typist", answer="the code", env=None):
        """`argv` run by `DRIVER`, saved as bin/`parent`, on a pseudo-terminal; the prompt it
        reads answered with `answer` ("the code"; or "a wrong code", "an empty line" or "the code
        with one character changed", each then the code). A dict: `exit`,
        `terminal` (the bytes the terminal got, typed lines echoed), `typed`, `stdout`,
        `stderr` and `orphan_parent`, the driver's parent once it left its own. `argv` is the
        runner's interpreter and its arguments, run through `PERSON` (bin/person-session)."""
        self.count += 1
        run = os.path.join(self.runs, str(self.count))
        os.makedirs(run)
        driver = os.path.join(self.bin, parent)
        write(driver, DRIVER)
        assert argv[0] == sys.executable, ("not the runner's interpreter", argv[0])
        person = os.path.join(self.bin, "person-session")
        write(person, PERSON)
        argv = [sys.executable, person] + list(argv[1:])
        files = {name: os.path.join(run, name) for name in ("spec", "result", "out", "err")}
        write(files["spec"], json.dumps({
            "argv": list(argv), "cwd": cwd, "env": env or self.env, "answer": answer,
            "wall": WALL - 15, "stdout": files["out"], "stderr": files["err"],
            "result": files["result"]}))
        started = subprocess.Popen([sys.executable, driver, files["spec"]], cwd=self.top,
                                   env=self.env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        started.wait(timeout=WALL)
        deadline = time.time() + WALL
        while not os.path.exists(files["result"]):
            assert time.time() < deadline, "the terminal's driver wrote no result"
            time.sleep(0.05)
        with open(files["result"]) as handle:
            found = json.load(handle)
        for key, name in (("stdout", "out"), ("stderr", "err")):
            with open(files[name], encoding="utf-8", errors="replace") as handle:
                found[key] = handle.read()
        return found

    def tool(self, *argv):
        """The argv of the tool as `at_terminal` runs it."""
        return [sys.executable, "-m", "decisions"] + list(argv)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def read(path):
    with open(path, "rb") as handle:
        return handle.read()


def snapshot(top, skip=()):
    """Each folder's mtime and mode, each file's bytes, mtime and mode, each link's target,
    under `top`; a folder whose name is in `skip` is left out."""
    seen = {}
    for folder, dirs, files in os.walk(top):
        dirs[:] = sorted(d for d in dirs if d not in skip)
        st = os.lstat(folder)
        seen[folder] = ("folder", st.st_mtime_ns, st.st_mode)
        for name in files:
            path = os.path.join(folder, name)
            st = os.lstat(path)
            if stat.S_ISLNK(st.st_mode):
                held = os.readlink(path)
            elif stat.S_ISREG(st.st_mode):
                held = read(path)
            else:
                held = None
            seen[path] = ("file", held, st.st_mtime_ns, st.st_mode)
    return seen


def changed(before, after):
    """The paths written, made or removed between two snapshots."""
    return sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))


def said(p):
    """A finished process's two streams on one line, each run of blanks one space."""
    return " ".join((p.stdout + " " + p.stderr).split())


@step(r"a fixture home")
def fixture_home(ctx):
    ctx.home = Home(ctx)
