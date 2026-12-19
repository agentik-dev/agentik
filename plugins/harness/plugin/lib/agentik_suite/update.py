"""`update` (row ak4a-update): every installed tool and its command brought current in one call.

The hold comes first, before any other read or write (R3). The tools it asks of are found from
each tool's describe, never named here (row ak10c5-table-gone R5): every runner, a tool whose
status reads hold one named `run`, and every tool whose status reads hold one named `unattended`,
in name order. A runner's `run`, `gate` or `plan` in the
process list, read by the program's name and never by a path's or a value's text, or an
`unattended` read that answers other than `null` inside SESSION_WALL, holds the update, as does a
process list that cannot be read; then nothing runs and nothing is written. Next the ancestry
(hq ADR 146; row s2-cutover-ancestry-refusal R6): each repository on this machine that the update
would install from is judged at its HEAD, and a refusal runs nothing, exit 1, or 2 where something
it reads cannot be read, under --dry-run too. Each `file://` url of a marketplace file with no
repository behind it is said to be unjudged (R17). A source checkout is judged again at the HEAD
its pull brought, before any install from it: a refusal there ends the run, the checkout pulled
and nothing installed from it, with the same exits (R14). Then the plan of five
steps (R4): each marketplace once, `agentik` first; `claude plugin update T@M` for each tool the
finder gives a standing source of the user's (`own` or `plugin`), the suite last; setup's step 4
rows; setup's step 5 rows for the suite's own command and the door, where the suite stands, else
one note row and nothing written for it (R6); the doctor. Steps 1 and 2 always run, through
apply.execute; then the finder is read again and steps 3 and 4 are built from that read by
plan.build (R5). A failed command stops the run, exit 1, with no rollback. The doctor's read runs
once after step 4 and its rows close the screen; the exit is the update's (R7). It writes no gate
list's settings file itself: a plugin update moves installed_plugins.json alone (R9, hq measured).
"""
import datetime
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import urllib.parse

import agentik_install

from agentik_harness.yaml_lite import find_git_top

from . import apply, checkouts, doctor, plan, prog, term, tools

SCHEMA = "agentik.update/1"
SESSION_WALL = 10
PS_WALL = 10
SUITE = "harness"
LEGACY_SUITE = "suite"
SUITE_TOOLS = ("agentik-harness", "agentik-suite")
OBSERVER_HTTPS_INSTALL = "uv tool install --force git+https://github.com/agentik-dev/agentik-observer.git"
HOLDS = ("run", "gate", "plan")
ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")  # where `ps -E` starts a process's environment
# setup's failure and ran-nothing lines, as update's own, so update's screen names the verb that
# ran (review 1 lead a); setup's own lines stay as they are
FAILS = {"err.setup.step": "err.update.step", "err.setup.step.silent": "err.update.step.silent",
         "err.setup.wall": "err.update.wall", "err.setup.wall.silent": "err.update.wall.silent",
         "err.setup.start": "err.update.start", "err.setup.todo": "err.update.todo",
         "err.setup.interrupted.idle": "err.update.interrupted.idle"}
# a stopped run's cause alone (row sc18-exit-words R1, R3): the child's last line goes whole under
# it, the command to run again is the `next:` line, and --json keeps the code the message held
SAID = {"err.update.step", "err.update.wall", "err.update.start"}
AGAIN = SAID | {"err.update.step.silent", "err.update.wall.silent", "err.update.interrupted"}
CODED = {"err.update.step", "err.update.step.silent", "err.update.todo"}
# setup's step 1, 3, 4 and 5 rows that name setup, in update's own words where update shows them
# (row up4-update-close R4, review 1 L1); the step's `mid` stays setup's, so the plan's logic reads
# it as before
SAYS = {"setup." + k: "update.say." + k for k in (
    "cmd.missing", "python.low", "plugin.missing", "plugin.broken",
    "launcher.missing", "launcher.behind", "launcher.unread", "launcher.earlier", "launcher.noversion",
    "launcher.newer", "launcher.other", "launcher.page", "launcher.theirs", "suite.newer",
    "suite.behind", "suite.unread", "suite.missing", "door.blocked", "door.link", "door.unversioned",
    "host.sync")}
PART = re.compile(r"[a-z0-9][a-z0-9-]*\Z")  # a plugin id's name and its marketplace (review 1 F2)


def readers(answers, read):
    """[(the tool, the argv)] of every tool, in name order, whose counted describe answer names a
    status read `read` (row ak10c5-table-gone R5, review 1 F1)."""
    found = []
    for name, answer in sorted(answers.items()):
        for r in (answer or {}).get("reads") or ():
            if isinstance(r, dict) and r.get("kind") == "status" and r.get("name") == read \
                    and isinstance(r.get("argv"), list):
                found.append((name, [str(w) for w in r["argv"]]))
                break
    return found


def runner_pid(text, runner):
    """The pid of the first line whose program is the runner's (its name, its old `agent-` name or
    `agentik-` name) and whose words hold `run`, `gate` or `plan`, or `agentik <runner>` with one of
    them; the words stop at the first environment value, and a path's text is never a word (R3).
    The program is each prefix of the words in turn, joined by one space, so a runner under a path
    with a space holds (review 1 F3); where that reads an editor's two file words as a runner and
    its verb (`vim /x/<runner> run`), the update is held, the safe side. None when no line holds."""
    programs = (runner, "agent-" + runner, "agentik-" + runner)
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2 or not parts[0].isdigit():
            continue
        words = []
        for word in parts[1:]:
            if ASSIGN.match(word):
                break
            words.append(word)
        for k in range(1, len(words) + 1):
            program, rest = os.path.basename(" ".join(words[:k])), words[k:]
            if program in programs and any(w in HOLDS for w in rest):
                return parts[0]
            if program == "agentik" and rest[:1] == [runner] and len(rest) > 1 and rest[1] in HOLDS:
                return parts[0]
    return None


def _unattended(path, argv, env):
    """True when the tool at `path` answers `argv` with JSON other than null inside SESSION_WALL,
    whatever its exit (review 1 lead c); absent, slow, or text that is no JSON is False."""
    try:
        p = subprocess.Popen([path] + argv, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=dict(env),
                             start_new_session=True)
    except (OSError, ValueError):
        return False
    try:
        out, _ = p.communicate(timeout=SESSION_WALL)
    except subprocess.TimeoutExpired:
        apply._kill(p.pid)
        p.kill()
        p.communicate()
        return False
    try:
        return json.loads(out.decode("utf-8")) is not None
    except (ValueError, UnicodeDecodeError):
        return False


def listing(env):
    """The process list through the `ps` the env's PATH finds: (text, None) or (None, why), the
    why agentik_install.processes gives (row lx1-ps-linux R1); the doctor reads it the same way."""
    ps = shutil.which("ps", path=env.get("PATH", ""))  # none on PATH: a list that cannot be read
    return agentik_install.processes(ps, timeout=PS_WALL) if ps else (None, "ps is not on PATH")


def asked(cmd):
    """({name: counted describe answer}, [name whose file runs and gave none], {name: finder
    row}) of every tool the suite knows, the cache first (row ak10c5-table-gone R5)."""
    rows = tools.rows(cmd.env, cmd.lib, cmd.cwd)
    answers, _, silent = tools.answered(cmd.env, rows)
    return answers, silent, rows


def holding(cmd, told=None):
    """(the held text or None, whether it is a list that cannot be read) (R3). It starts the
    process list and, where the finder says a file runs for a tool whose describe names the
    `unattended` read, that file; every tool that names `run`, then every one that names
    `unattended`, in name order, is found from the describes (`told`, else asked here), and the
    first live one holds (review 1 F1). A list that cannot be read says why (row lx1-ps-linux R3)."""
    env = cmd.env
    text, why = listing(env)
    if text is None:
        return cmd.t.text("update.held.ps", why=why), True
    answers, _, rows = asked(cmd) if told is None else told
    for runner, _argv in readers(answers, "run"):
        pid = runner_pid(text, runner)
        if pid:
            return cmd.t.text("update.held.run", tool=runner, pid=pid), False
    for name, argv in readers(answers, "unattended"):
        path = ((rows.get(name) or {}).get("runs") or {}).get("path")
        if path and _unattended(path, argv, env):
            return cmd.t.text("update.held.unattended"), False
    return None, False


def hold(cmd):
    """The held text, or None (R3): holding's first."""
    return holding(cmd)[0]


def _standing(row):
    """True where the finder gives a standing source of the user's own: `own`, or `plugin` (R2)."""
    return row["kind"] in ("own", "plugin") and bool(row["plugin"]) and row["scope"] == "user"


def _market(pid):
    return pid.rpartition("@")[2]


class Unread(Exception):
    """Something the ancestry check needs that is here and cannot be read."""


def _object(path, absent=False):
    """The JSON object at `path`; with `absent`, {} where nothing stands there."""
    if absent and not os.path.lexists(path):
        return {}
    found = plan._read_json(path)
    if not isinstance(found, dict):
        raise Unread("%s is no JSON object that can be read" % path)
    return found


def plugin_id(pid):
    """True where the id is `name@market`, each part lowercase letters, digits and dashes that
    begins with a letter or a digit, so no word read from the file is ever a command's option
    (review 1 F2)."""
    name, at, market = pid.partition("@") if isinstance(pid, str) else ("", "", "")
    return bool(at and PART.match(name) and PART.match(market))


class Update:
    def __init__(self, cmd, nouns):
        self.cmd, self.t, self.env, self.o = cmd, cmd.t, cmd.env, cmd.opts
        self.hosts = plan.resolve_hosts(self.o.get("host"), self.env)
        self.has_claude = "claude" in self.hosts
        self.own_short = cmd.tool[len("agentik-"):] if cmd.tool.startswith("agentik-") else cmd.tool
        self.suite_name = self.own_short
        self.sources = {}
        self.nouns = list(dict.fromkeys(nouns))
        self.home = self.env.get("HOME") or ""
        self.config = self.env.get("CLAUDE_CONFIG_DIR") or os.path.join(self.home, ".claude")
        self.bindir = os.path.join(self.home, ".local", "bin")
        self.slots = dict(cmd.slots(), setup=cmd.say("update"))  # setup's lines name this verb
        self.names, self.tools, self.skips, self.shown, self.absent, self.gone = [], [], {}, [], [], []
        self.suite, self.order = None, []  # a held run's JSON reads no scope (review 1 F1)
        self.current = None  # the row whose command runs now (up4 R5)
        self.told = set()  # the guard's lines said, so a second verdict repeats none
        self.unfit = None  # the failure of a checkout pulled and not installed (R14)

    # ---- the scope (R2) ---------------------------------------------------------------------

    def scope(self):
        self.sources = {} if self.env.get("AGENTIK_SKIP_SOURCE_PULL") else checkouts.load_recorded_sources(self.env)
        known = tools.known(self.env, self.cmd.lib)
        allowed = set(known) | {SUITE, LEGACY_SUITE, self.own_short}
        has_uv = bool(shutil.which("uv", path=self.env.get("PATH", "")))
        obs_installed = checkouts.observer_installed(self.env)
        if "agentik-observer" in self.sources or has_uv or obs_installed:
            allowed |= {"agentik-observer", "observer"}
        if "agentik-harness" in self.sources:
            allowed |= {"agentik-harness", "harness"}
        for name in self.nouns:
            if name not in allowed:  # a name, and no tool's (up4 R4)
                raise self.cmd.Refusal("bad_name", "err.update.unknown", self.cmd.say("update", "--dry-run"),
                                       name=name)
        if not self.has_claude:
            self.names = list(self.nouns)
            self.tools, self.skips, self.absent, self.order = [], {}, [], []
            self.suite = None
            self.shown = list(self.hosts)
            return
        if self.nouns:
            names = list(self.nouns)
        else:
            names = [n for n in known if n not in (self.suite_name, LEGACY_SUITE)]
            if LEGACY_SUITE in known and self.own_short != LEGACY_SUITE:
                names.append(LEGACY_SUITE)
            names.append(self.suite_name)
        self.names = [n for n in names if n != self.suite_name] + (
            [self.suite_name] if self.suite_name in names else []
        )
        rows = tools.rows(self.env, self.cmd.lib, self.cmd.cwd, names=self.names)
        self.tools, self.skips, self.shown, self.absent = [], {}, [], []
        self.suite = None
        for name in self.names:
            if name in ("agentik-observer", "observer"):
                has_obs_source = "agentik-observer" in self.sources
                has_obs_uv = has_uv and (obs_installed or name in self.nouns)
                if name not in known or (rows[name]["kind"] == "absent" and (has_obs_source or has_obs_uv)):
                    if has_obs_source or has_obs_uv:
                        self.shown.append(name)
                    elif name in self.nouns:
                        self.absent.append(name)
                    continue
            if name == "agentik-harness" and name not in known:
                if self.suite_name not in self.shown:
                    self.shown.append(self.suite_name)
                continue
            row = rows[name]
            if name == LEGACY_SUITE and self.own_short != LEGACY_SUITE:
                if _standing(row):
                    self.skips[name] = plan._step(2, "skip", "todo", name, "update.skip.legacy",
                                                  id=row["plugin"])
                    self.shown.append(name)
                elif row["kind"] == "absent":
                    if name in self.nouns:
                        self.absent.append(name)
                else:
                    step = plan._plugin_row(2, name, row, self.home)[0]
                    step["command"] = None
                    self.skips[name] = step
                    self.shown.append(name)
                continue
            if _standing(row) and not plugin_id(row["plugin"]):
                self.skips[name] = plan._step(2, "skip", "todo", name, "update.skip.id",
                                              id=term.clean(row["plugin"]))
                self.shown.append(name)
            elif _standing(row):
                entry = {"name": name, "plugin": row["plugin"], "from": row["version"]}
                if name == self.suite_name:
                    self.suite = entry
                else:
                    self.tools.append(entry)
                self.shown.append(name)
            elif name == self.suite_name:
                self.shown.append(name)
            elif row["kind"] == "absent":
                if name in self.nouns:
                    self.absent.append(name)
            elif row["kind"] == "folder":
                self.skips[name] = plan._step(2, "skip", "todo", name, "update.skip.folder", name=name)
                self.shown.append(name)
            else:
                step = plan._plugin_row(2, name, row, self.home)[0]
                step["command"] = None
                self.skips[name] = step
                self.shown.append(name)
        self.order = self.tools + ([self.suite] if self.suite else [])

    # ---- the plan (R4) ------------------------------------------------------------------------

    def detail(self, steps):
        for s in steps:
            s["detail"] = self.t.text(SAYS.get(s["mid"], s["mid"]), **dict(self.slots, **s["values"]))
        return steps

    def head(self):
        """Steps 1 and 2, and the step 1 rows of setup's plan where one is blocked."""
        markets = list(dict.fromkeys(_market(e["plugin"]) for e in self.order))
        markets.sort(key=lambda m: m != plan.MARKETPLACE)  # agentik first, the rest as met
        steps = [plan._step(1, "marketplace", "todo", m, "update.market",
                            "claude plugin marketplace update %s" % shlex.quote(m)) for m in markets]
        updates = {e["name"]: plan._step(2, "plugin", "todo", e["plugin"], "update.plugin",
                                         "claude plugin update %s" % shlex.quote(e["plugin"]),
                                         version=e["from"] or "?") for e in self.order}
        for name in self.names:
            if name in updates:
                steps.append(updates[name])
            elif name in self.skips:
                steps.append(self.skips[name])
        return steps

    def selected_sources(self):
        if not self.sources:
            return []
        if not self.nouns:
            return [(n, self.sources[n]) for n in checkouts.TRACKED_TOOLS if n in self.sources]
        picked = []
        if any(n in ("agentik-observer", "observer") for n in self.nouns) and "agentik-observer" in self.sources:
            picked.append(("agentik-observer", self.sources["agentik-observer"]))
        if (any(n in (self.suite_name, "agentik-harness", LEGACY_SUITE) for n in self.nouns)
                and "agentik-harness" in self.sources):
            picked.append(("agentik-harness", self.sources["agentik-harness"]))
        return picked

    def _observer_https_fallback(self):
        """True when observer has no local checkout and should update via anonymous HTTPS uv."""
        if "agentik-observer" in self.sources:
            return False
        if not shutil.which("uv", path=self.env.get("PATH", "")):
            return False
        if not self.nouns:
            return checkouts.observer_installed(self.env)
        return any(n in ("agentik-observer", "observer") for n in self.nouns)

    def source_steps(self):
        steps, planned = [], set()  # a repo two tools share is pulled once (mr2-harness N3)
        for name, repo_path in self.selected_sources():
            clean, _ = checkouts.git_clean_and_upstream(repo_path, self.env)
            if not clean:
                continue
            key = checkouts.repo_key(repo_path)
            if key is None or key not in planned:
                planned.add(key)
                steps.append(plan._step(4, "source", "todo", plan.shown(repo_path, self.home),
                                        "update.source.pull",
                                        "git -C %s pull --ff-only" % shlex.quote(repo_path), name=name))
            if name == "agentik-observer":
                if shutil.which("uv", path=self.env.get("PATH", "")) and checkouts.observer_installed(self.env):
                    steps.append(plan._step(4, "source", "todo", "agentik-observer",
                                            "update.source.reinstall",
                                            "uv tool install --force %s" % shlex.quote(repo_path), name=name))
            elif name == "agentik-harness":
                installer = os.path.join(repo_path, "plugin", "bin", "agentik-harness")
                if os.path.isfile(installer) and os.access(installer, os.X_OK):
                    steps.append(plan._step(4, "source", "todo", "agentik-harness",
                                            "update.source.reinstall",
                                            "%s install-cli" % shlex.quote(installer), name=name))
        if self._observer_https_fallback():
            steps.append(plan._step(4, "source", "todo", "agentik-observer",
                                    "update.source.reinstall",
                                    OBSERVER_HTTPS_INSTALL, name="agentik-observer"))
        return steps

    def tail(self, only=None, include_sources=True):
        """Steps 3 to 5, from the finder as it reads now: setup's step 4 rows for each tool, its
        step 5 rows for the suite's own command and the door, and the doctor (R4, R5, R6). A tool
        the finder now reads absent is gone and gets no row here (review 1 F4); a step 3 row of
        setup's that is not ok is shown with its command and left for the person to run (F5). With
        `only`, the rows of those tools alone, and no suite, door or doctor row (up4 R3)."""
        cmd = self.cmd
        read = tools.rows(self.env, cmd.lib, cmd.cwd, names=[e["name"] for e in self.order]) if self.order else {}
        self.gone = [e for e in self.order if read[e["name"]]["kind"] == "absent"]
        names = [e["name"] for e in self.tools if e not in self.gone and (only is None or e["name"] in only)]
        built = plan.build(names, self.env, cmd.lib, cmd.tool, cmd.version, cwd=cmd.cwd, hosts=self.hosts)
        self.prereqs = [s for s in built if s["n"] == 1]
        steps = [dict(s, n=3, left=True) for s in built if s["n"] == 3 and s["state"] != "ok"]
        steps += [dict(s, n=3) for s in built if s["n"] == 4]
        if only is not None:
            return steps if not any(s["state"] == "blocked" for s in self.prereqs) else []
        if self.has_claude and cmd.tool in SUITE_TOOLS and self.suite and self.suite not in self.gone:
            row = read[self.suite_name]
            root, ver = row["root"], row["version"]
            if isinstance(root, str) and isinstance(ver, str) and ver:
                own = plan.build([], self.env, os.path.join(root, "lib"), cmd.tool, ver,
                                 cwd=cmd.cwd, hosts=self.hosts)
                steps += [dict(s, n=4) for s in own if s["n"] == 5]
        else:
            steps += [dict(s, n=4) for s in built if s["n"] == 5]
        if include_sources:
            steps += self.source_steps()
        doc_args = ("doctor", "--host", self.o["host"]) if self.o.get("host") else ("doctor",)
        steps.append(plan._step(5, "doctor", "todo", "doctor", "update.doctor", cmd.say(*doc_args)))
        if any(s["state"] == "blocked" for s in self.prereqs):
            for s in steps:
                s["command"] = None if s["id"] != "doctor" else s["command"]
        return steps

    def runnable(self, steps):
        return [s for s in steps if s["n"] in (1, 2, 3, 4) and s["state"] == "todo" and s["command"]
                and s["line"] == "run" and not s.get("left")]

    def title(self):
        if self.shown:
            self.t.line("update.plan.dry" if self.o["dry_run"] else "update.plan", names=", ".join(self.shown))
        elif self.absent:  # a name typed that is listed and not installed (review 1 lead b)
            self.t.line("update.plan.absent" if len(self.absent) == 1 else "update.plan.absent.many",
                        names=", ".join(self.absent))
        else:
            self.t.line("update.plan.none")

    # ---- the close (R6, R7, R8) -----------------------------------------------------------------

    def named(self):
        """The path the suite's launcher names on its `CHECKOUT=` line (row up2 R1), or None."""
        found = agentik_install.read_launcher(os.path.join(self.bindir, self.cmd.tool))
        return (found or {}).get("checkout") or None

    def checkout(self):
        """The checkout the suite's launcher names, where `setup` still stands there."""
        path = self.named()
        return path if agentik_install._plain_checkout(path) else None

    def pull_line(self, path):
        """The one line that moves a suite placed from `path`: a pull, then its setup (R2)."""
        q = prog.shown(path, self.home, full=self.o["json"])
        return "git -C %s pull --ff-only && %s/setup" % (q, q)

    def suite_close(self):
        """The close's last lines for a legacy suite placed from a checkout."""
        if (not self.has_claude or self.cmd.tool != "agentik-suite" or self.suite is not None
                or self.suite_name not in self.names or self.suite_name in self.skips or self.t.quiet):
            return
        path = self.checkout()
        if path:
            why, command = "update.suite.why", self.pull_line(path)
        else:
            why, command = "update.suite.why.none", "claude plugin install suite@agentik"
        self.t.flush()
        self.t.line(why, err=True, **self.slots)
        self.t.hint("hint.update.suite", command=command)

    def hints(self):
        """A tool named and not installed, or gone: the reason, then `next:` and setup's line alone
        (up4 R4)."""
        missing = self.absent + [e["name"] for e in self.gone]
        if missing and not self.t.quiet:
            self.t.flush()
            self.t.line("update.setup.why" if len(missing) == 1 else "update.setup.why.many", err=True,
                        names=", ".join(missing))
            self.t.hint("hint.update.setup", command=self.cmd.say("setup", *missing))

    def launcher(self, name):
        found = agentik_install.read_launcher(os.path.join(self.bindir, "agentik-" + name))
        return (found or {}).get("version")

    def tool_json(self, after):
        return [{"name": e["name"], "plugin": e["plugin"], "from": e["from"],
                 "to": after.get(e["name"]) if after is not None else None,
                 "launcher": self.launcher(e["name"])} for e in self.order]

    def skipped_json(self, steps):
        found = [{"name": name, "why": s["detail"]} for name, s in self.skips.items()]
        found += [{"name": SUITE, "why": s["detail"]} for s in steps
                  if s["mid"] in ("update.suite.checkout", "update.suite.checkout.gone", "update.suite.checkout.none")]
        return found

    def json(self, ok, steps, after=None, ran=(), wrote=(), checked=None, error=None, held=None):
        obj = {"schema": SCHEMA, "ok": ok, "held": held, "dry_run": bool(self.o["dry_run"]),
               "hosts": list(self.hosts),
               "tools": self.tool_json(after), "skipped": self.skipped_json(steps),
               "ran": list(ran), "wrote": list(wrote), "doctor": checked}
        if self.o["dry_run"]:
            obj["steps"] = [apply.step_json(s) for s in steps]
        if error:
            obj["error"] = error
        self.t.json(obj)

    def journal(self, ran, wrote, code):
        path = apply.journal_path(self.env, self.home)
        entry = {"at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "verb": "update", "version": self.cmd.version, "plugins": self.names,
                 "ran": [{k: r[k] for k in ("n", "command", "exit")} for r in ran],
                 "wrote": wrote + [path], "exit": code}
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            term.append(path, json.dumps(entry) + "\n")
        except OSError as e:
            self.t.refusal_card(
                label="journal",
                state="warn",
                why=self.t.text("err.update.journal", path=plan.shown(path, self.home),
                                why=e.strerror or str(e)),
                err=True,
            )
            return wrote
        return wrote + [path]

    # ---- the ancestry (row s2-cutover-ancestry-refusal R6) ------------------------------------

    def repositories(self):
        """([the git top of each repository here that the update would install from], [each
        registered marketplace that has none], [each `file://` url with no repository behind it]).
        The tops: of a marketplace registered as a folder, the folder's and each `file://` url's of
        its marketplace file, and each selected source checkout's. A repo two of them share is
        named once. A url whose folder only lies inside a repository is named with the last."""
        tops, keys, away, lost = [], set(), [], []

        def add(path):
            top = find_git_top(os.path.realpath(path)) if os.path.exists(path) else None
            if top is None:
                return None
            key = checkouts.repo_key(top) or top
            if key not in keys:
                keys.add(key)
                tops.append(top)
            return top

        if self.has_claude:
            known = _object(os.path.join(self.config, "plugins", "known_marketplaces.json"), absent=True)
            for name in dict.fromkeys([plan.MARKETPLACE] + [_market(e["plugin"]) for e in self.order]):
                entry = known.get(name)
                source = entry.get("source") if isinstance(entry, dict) else None
                if entry is None:
                    continue
                if not isinstance(source, dict) or source.get("source") != "directory":
                    away.append(name)
                    continue
                folder = source.get("path") or entry.get("installLocation")
                if not isinstance(folder, str) or not os.path.isabs(folder):
                    raise Unread("the marketplace %s is registered as a folder with no path" % name)
                here = bool(add(folder))
                path = os.path.join(folder, ".claude-plugin", "marketplace.json")
                plugins = _object(path).get("plugins")
                if not isinstance(plugins, list):
                    raise Unread("%s holds no `plugins` list" % path)
                for p in plugins:
                    src = p.get("source") if isinstance(p, dict) else None
                    url = src.get("url") if isinstance(src, dict) else None
                    if isinstance(url, str) and url.lower().startswith("file://"):
                        here = True
                        at = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
                        top = add(at)
                        if url not in lost and not (top and any(
                                checkouts._same_folder(at, x) for x in (top, os.path.join(top, ".git")))):
                            lost.append(url)
                if not here:
                    away.append(name)
        for _name, path in self.selected_sources():
            add(path)
        return tops, away, lost

    def judge(self, top):
        """The guard's answer on the repository at `top`, read at HEAD."""
        from agentik_core import ancestry as core
        return core.guard(top, os.path.join(self.config, "plugins", "installed_plugins.json"),
                          bindir=self.bindir, env=self.env)

    def remedy(self, top, lines):
        """The line to run next: the fetch where a final tag is missing, else the plan again."""
        if any(": final-tag-missing: " in x for x in lines):
            return "git -C %s fetch origin --tags" % shlex.quote(top)
        return self.cmd.say("update", "--dry-run")

    def say_named(self, lines):
        for line in lines:
            if line not in self.told and not (self.o["json"] or self.o["quiet"]):
                self.t.line("update.ancestry.named", err=True, style="hint", line=line)
            self.told.add(line)

    def judge_pulled(self, path):
        """Judge a checkout at the HEAD its pull brought (R14). True where what it holds may be
        installed; else `unfit` is the failure that ends the run, with the findings."""
        top = find_git_top(os.path.realpath(path)) or path
        try:
            got = self.judge(top)
            code, lines = got.code, list(got.lines)
        except Exception as e:  # fail closed: a check that did not run is no pass
            code, lines = 2, ["ancestry: error: %s: %s" % (type(e).__name__, e)]
        if not code:
            self.say_named(lines)
            return True
        self.unfit = ("err.update.ancestry.pulled" if code == 1 else "err.update.ancestry.pulled.unread",
                      {"top": top}, code, {"findings": lines, "again": self.remedy(top, lines)})
        return False

    def ancestry(self):
        """0 where the update may go on, its notes said; else the exit, the refusal said. Each
        repository is judged at HEAD, what a clone of its `file://` url with no ref checks out."""
        quiet = self.o["json"] or self.o["quiet"]
        code, bad, found, named, again, away, lost = 0, [], [], [], None, [], []
        dry = self.cmd.say("update", "--dry-run")
        try:
            tops, away, lost = self.repositories()
            for top in tops:
                got = self.judge(top)
                if got.code:
                    code = max(code, got.code)
                    bad.append(top)
                    found += got.lines
                    if again in (None, dry):
                        again = self.remedy(top, got.lines)
                else:
                    named += got.lines
        except Exception as e:  # fail closed: a check that did not run is no pass
            code, bad = 2, []
            found.append("ancestry: error: %s" % (e if isinstance(e, Unread) else
                                                  "%s: %s" % (type(e).__name__, e)))
        if not code:
            self.say_named(named)
            if away and not quiet:
                self.t.line("update.ancestry.unchecked", err=True, style="hint", names=", ".join(away))
        if not quiet:  # R17: also where another repository was judged, or refused
            for url in lost:
                self.t.line("update.ancestry.unjudged", err=True, style="hint", url=url)
        if not code:
            return 0
        why = self.t.text("err.update.ancestry", top=", ".join(bad)) if code == 1 else \
            self.t.text("err.update.ancestry.unread")
        again = again or dry
        if self.o["json"]:
            self.json(False, [], error={"code": "ancestry", "message": why, "remedy": again,
                                        "findings": found})
        else:
            self.t.refusal_card(label="update", state="refused", why=why,
                                rows=[("note", line) for line in found], fix=again,
                                next_command=True, err=True)
        return code

    # ---- the verb ---------------------------------------------------------------------------

    def held(self, what, steps=None, unread=False):
        _ = steps
        if self.o["json"]:
            self.json(False, [], held=what)
        else:
            again = self.cmd.say("update", *(self.nouns + (["--dry-run"] if self.o["dry_run"] else [])))
            self.t.refusal_card(
                label="update",
                state="refused",
                why=self.t.text("err.update.held", what=what),
                fix=again,
                next_command=True,
                err=True,
            )
        return 2

    def main(self):
        for name in self.nouns:
            if not tools.NAME.match(name):
                raise self.cmd.Refusal("bad_name", "err.setup.name", self.cmd.say("update", "--dry-run"),
                                       name=name)
        told = asked(self.cmd)
        what, unread = holding(self.cmd, told)
        if what:
            return self.held(what, unread=unread)
        # R5: no answer holds nothing; the line names only a tool public.json lists (build 2 fork 2),
        # on stderr under --json as on the text screen, and off under -q (review 1 L2)
        listed = tools.public(self.cmd.lib)["tools"]
        silent = [n for n in told[1] if n in listed]
        if silent and not self.o["quiet"]:
            self.t.line("update.unasked", err=True, style="hint", names=", ".join(silent))
        self.scope()
        steps = self.detail(self.head() + self.tail())
        blocked = [s for s in self.prereqs if s["state"] == "blocked"]
        if blocked:
            steps = self.detail(blocked) + steps
        else:
            code = self.ancestry()
            if code:
                return code
        t, o = self.t, self.o
        if o["dry_run"]:
            if o["json"]:
                self.json(True, steps)
                return 0
            self.title()
            apply.show(self.cmd, steps)
            self.hints()
            self.suite_close()
            return 0
        if blocked:
            missing = ", ".join(s["subject"] for s in blocked)
            if o["json"]:
                raise self.cmd.Usage("blocked", "err.update.blocked", self.cmd.say("update", "--dry-run"),
                                     missing=missing, **self.slots)
            self.title()
            apply.show(self.cmd, steps)
            old = apply.old_python(blocked)
            if old:  # installed and too old: no install, no dry run that refuses again (review 1 F2)
                t.flush()
                t.line("hint.setup.blocked.old", err=True, version=old["version"], floor=old["floor"])
            elif not t.quiet:  # the reason, then update alone with the names given (up4 review 1 F1)
                t.flush()
                claude = any(s["subject"] == "claude" for s in blocked)
                t.line("update.blocked.why.claude" if claude else "update.blocked.why", err=True, missing=missing,
                       get=t.text("setup.cmd.get"))  # the address, as setup's row has it, held once
                t.hint("hint.update.blocked", command=self.cmd.say("update", *dict.fromkeys(self.nouns)))
            return 2
        if not o["json"]:
            self.title()
            apply.show(self.cmd, steps)
        todo = self.runnable(steps)
        if todo and not o["yes"]:
            if not apply._terminal(self.cmd) or o["json"]:
                raise self.cmd.Usage("needs_yes", "err.update.yes", self.cmd.say("update", "--yes"), **self.slots)
            self.ask(len(todo))
        return self.run(steps)

    def ask(self, count):
        t = self.t
        t.line("setup.ask.one" if count == 1 else "setup.ask", err=True, count=count)
        t.flush()
        try:
            answer = sys.stdin.readline()
        except (OSError, ValueError):
            answer = ""
        except KeyboardInterrupt:
            answer = None
            t.blank(err=True)
        if (answer or "").strip().lower() not in ("y", "yes"):
            raise self.cmd.Usage("declined", "err.update.declined", self.cmd.say("update"), **self.slots)

    def execute(self, row, ran, wrote):
        """One command, as setup runs one; its result (with `LiveRegion` progress)."""
        live = None
        region = None
        if not self.t.quiet and not self.o["json"]:
            if apply.drawn(self.cmd):
                live = apply.Live(self.cmd, row)
            else:
                region = term.LiveRegion(stream=self.t.err, mode=self.t.err.mode)
                region.update("update", state="active", detail=row["command"])
        before = apply.look(self.home, self.config, env=self.env)
        self.current = row  # what an interrupt stopped (up4 R5)
        try:
            result = apply.execute(row["command"], self.env, live=live)
        finally:
            self.current = None
            if region is not None:
                region.close()
        after = apply.look(self.home, self.config, env=self.env)
        wrote.extend(p for p in sorted(after) if after[p] != before.get(p) and p not in wrote)
        ran.append({"n": row["n"], "command": row["command"], "exit": result["exit"]})
        return result

    def run(self, steps):
        saved = {}
        try:
            for sig in (signal.SIGINT, signal.SIGTERM):
                saved[sig] = signal.signal(sig, apply._interrupt)
        except ValueError:  # not the main thread
            pass
        try:
            return self._run(steps)
        finally:
            for sig, handler in saved.items():
                signal.signal(sig, handler)

    def _run_source_cmd(self, name, command, ran, wrote):
        """Execute a source refresh/reinstall command, warning cleanly on failure."""
        res = self.execute({"n": 4, "command": command}, ran, wrote)
        if res["why"] or res["exit"] != 0:
            if not self.t.quiet:
                self.t.line("update.source.warn", err=True, style="hint",
                            name=name, why=res["last"] or res["why"] or ("exit %s" % res["exit"]))
            return False
        return True

    def _head(self, repo_path):
        """The commit at HEAD of a checkout, or None where git gives none."""
        git = shutil.which("git", path=self.env.get("PATH", ""))
        try:
            p = subprocess.run([git, "-C", repo_path, "rev-parse", "--verify", "--quiet", "HEAD"],
                               env=checkouts._git_env(self.env), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=10) if git else None
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        return p.stdout.strip() or None if p and p.returncode == 0 else None

    def _pull_source(self, repo_path, ran):
        """Pull one checkout, fast-forward only, and log the command in `ran`; `(rc, why, moved)`.
        `moved`: whether what is at HEAD may be new, which a pull that failed can leave too (R22):
        it was cut, or ended non-zero, after its merge. A HEAD that cannot be read may be."""
        old = self._head(repo_path)
        pull_cmd = "git -C %s pull --ff-only" % shlex.quote(repo_path)
        region = None
        if not self.t.quiet and not self.o["json"]:
            region = term.LiveRegion(
                stream=self.t.err, mode=self.t.err.mode, cursor=True, install_signals=True
            )
            region.update("source", state="active", detail=pull_cmd)
        try:
            rc, why = checkouts.pull_ff_only(repo_path, self.env, timeout=30)
        finally:
            if region is not None:
                region.clear() if apply.drawn(self.cmd) else region.close()
        ran.append({"n": 4, "command": pull_cmd, "exit": rc})
        return rc, why, rc == 0 or old is None or self._head(repo_path) != old

    def _refresh_sources(self, ran, wrote):
        """Pull clean source-backed checkouts with upstreams and reinstall observer/harness, each
        repository judged once between its pull and the first install from it (R14), the suite's
        own later install included where this command runs from it. A pull that failed and moved
        HEAD is judged the same (R22), and nothing here is installed from it. Where a verdict
        refuses, `unfit` says why, and nothing more is pulled or installed."""
        did_any, fit = False, set()
        own = checkouts.repo_key(getattr(self.cmd, "lib", None))
        pulled = {}  # a repo's identity -> its pull's (rc, why, moved): two tools of one repo, one pull (N3)
        for name, repo_path in self.selected_sources():
            clean, _ = checkouts.git_clean_and_upstream(repo_path, self.env)
            if not clean:
                continue
            key = checkouts.repo_key(repo_path)
            if key is not None and key in pulled:
                rc, why, moved = pulled[key]
            else:
                rc, why, moved = self._pull_source(repo_path, ran)
                if key is not None:
                    pulled[key] = (rc, why, moved)
            if rc != 0:
                if not self.t.quiet:
                    self.t.line("update.source.warn", err=True, style="hint",
                                name=name, why=why or ("exit %d" % rc))
                if not moved:
                    continue
            did_any, install = did_any or rc == 0, None
            if name == "agentik-observer":
                if shutil.which("uv", path=self.env.get("PATH", "")) and checkouts.observer_installed(self.env):
                    install = "uv tool install --force %s" % shlex.quote(repo_path)
            elif name == "agentik-harness":
                installer = os.path.join(repo_path, "plugin", "bin", "agentik-harness")
                if os.path.isfile(installer) and os.access(installer, os.X_OK):
                    install = "%s install-cli" % shlex.quote(installer)
            if (install or (key is not None and key == own)) and (key is None or key not in fit):
                if not self.judge_pulled(repo_path):
                    return did_any
                fit.add(key)
            if install and rc == 0:
                self._run_source_cmd(name, install, ran, wrote)
        if self._observer_https_fallback():
            if self._run_source_cmd("agentik-observer", OBSERVER_HTTPS_INSTALL, ran, wrote):
                did_any = True
        return did_any

    def _run(self, steps):
        t, ran, wrote, failure, placed = self.t, [], [], None, False
        moved, before = [], []  # the plugins step 2 moved; the commands placed before a stop (up4 R3)
        cause, broke = None, None  # the step 2 failure that began the placing; a placement that failed
        try:
            for row in [s for s in steps if s["n"] in (1, 2) and s["command"]]:  # always run (R5)
                old = self.root(row) if row["n"] == 2 else None
                result = self.execute(row, ran, wrote)
                if result["why"] or result["exit"] != 0:
                    failure = apply._failure(row["command"], result)
                    break
                new = self.root(row) if row["n"] == 2 else None
                if new and new != old:
                    moved.append(row["subject"].rpartition("@")[0])
                if new and new != old and new not in wrote:
                    wrote.append(new)
            if failure and moved:  # `before` is filled as it goes, so an interrupt keeps it (review 1 F2)
                cause = failure
                broke = self.place(moved, ran, wrote, before)
            if failure is None and self._refresh_sources(ran, wrote):
                placed = True
            if failure is None and self.unfit:  # the plugins step 2 moved still get their commands
                failure = self.unfit
                broke = self.place(moved, ran, wrote, before) if moved else None
            done = set()
            while failure is None:  # steps 3 and 4 from the finder read again, after each command
                rows = self.runnable(self.detail(self.tail(include_sources=False)))
                if not rows:
                    break
                if rows[0]["command"] in done:
                    failure = ("err.setup.todo", {"command": rows[0]["command"], "n": rows[0]["n"]})
                    break
                done.add(rows[0]["command"])
                placed = True
                result = self.execute(rows[0], ran, wrote)
                if result["why"] or result["exit"] != 0:
                    failure = apply._failure(rows[0]["command"], result)
        except KeyboardInterrupt:
            apply._ignore()
            if self.current:  # the command it stopped, in the journal and on screen (up4 R5)
                ran.append({"n": self.current["n"], "command": self.current["command"], "exit": None})
                failure = ("err.update.interrupted", {"command": self.current["command"]}, apply.INTERRUPTED)
            else:
                failure = ("err.setup.interrupted.idle", {}, apply.INTERRUPTED)
            self.current = None
        apply._ignore()
        code = (failure[2] if len(failure) > 2 else 1) if failure else 0
        left = [] if failure else [s for s in self.detail(self.tail(include_sources=False)) if s.get("left")]  # F4, F5
        if left or (self.gone and not failure):
            code = 1
        if ran:
            wrote = self.journal(ran, wrote, code)
        rows = tools.rows(self.env, self.cmd.lib, self.cmd.cwd, names=[e["name"] for e in self.order])
        after = {name: row["version"] for name, row in rows.items()}
        commands = [r["command"] for r in ran]
        if failure:
            mid = FAILS.get(failure[0], failure[0])
            said = failure[1].get("last") if mid in SAID else None  # the child's own line (sc18 R1)
            message = t.text(mid, **dict(self.slots, **failure[1]))
            judged = failure[3] if len(failure) > 3 else None  # R14: the findings, and what to run next
            if self.o["json"]:
                if said:  # its line stays in the message, as setup's JSON keeps it
                    message = t.text("err.setup.last", message=message, last=said)
                error = {"code": "step_failed", "message": message, "remedy": self.cmd.say("update")}
                if judged:
                    error = {"code": "ancestry", "message": message, "remedy": judged["again"],
                             "findings": judged["findings"]}
                if mid in CODED:  # the code the message held, as setup's `ran` rows name it (R8)
                    error["exit"] = failure[1].get("exit", 0)
                self.json(False, steps, after, commands, wrote, error=error)
            else:
                self.restart(moved)
                t.flush()
                again = self.cmd.say("update", "--dry-run") if mid == "err.update.todo" else \
                    self.cmd.say("update") if mid in AGAIN else judged["again"] if judged else None
                below = self.placing(before, cause if cause is not failure else None, broke)
                rows = [("said", said)] if said else []
                rows += [("note", line) for line in judged["findings"]] if judged else []
                t.refusal_card(
                    label="update",
                    state="failed",
                    why=t.text(mid, **dict(self.slots, **failure[1])),
                    rows=rows,
                    fix="" if below else (again or ""),
                    next_command=bool(not below and again),
                    err=True,
                )
                for line, values in below:
                    t.line(line, err=True, **values)
                if below and again:  # `next:` stays last
                    t.hint("hint.update.again", command=again)
            return code
        short = None
        if left:
            short = ("err.update.left" if left[0]["command"] else "err.update.left.none",
                     dict(self.slots, subject=left[0]["subject"], command=left[0]["command"] or ""))
        gone = [e["name"] for e in self.gone]
        groups, failed, warned, total, entries = doctor.read(self.cmd, hosts=self.hosts)
        if self.o["json"]:
            error = None
            if short:
                error = {"code": "step_todo", "message": t.text(short[0], **short[1]),
                         "remedy": left[0]["command"] or self.cmd.say("update")}
            elif gone:
                error = {"code": "not_installed", "message": self.gone_text(self.gone[0]),
                         "remedy": self.cmd.say("setup", *gone)}
            self.json(code == 0, steps, after, commands, wrote, checked={"failed": failed, "warned": warned},
                      error=error)
            return code
        moved = [e for e in self.order if e not in self.gone and after.get(e["name"]) != e["from"]]
        if not moved and not placed and not gone and not left and not self.absent:  # F5; up4 R4
            t.line("update.nothing")
        elif moved or placed or gone or left or self.order:  # a tool named and not installed: no
            # `everything is current`; the rows of those that are, and the reason below (up4 R4)
            pages = self.pages() if moved else {}
            t.table([("fail", [self.gone_text(e)], None) if e in self.gone else
                     self.page_row(e, after, pages[e["name"]]) if e in moved and e["name"] in pages else
                     ("ok", [t.text("update.tool.moved", name=e["name"], old=e["from"], new=after.get(e["name"]))
                             if e in moved else  # the suite's row speaks of the plugin (R3)
                             t.text("update.suite.same" if e["name"] == self.suite_name else "update.tool.same",
                                    name=e["name"], version=e["from"])], None)
                     for e in self.order])
        self.restart(moved)
        if left:
            apply.show(self.cmd, left)
        self.hints()
        doctor.screen(self.cmd, groups, failed, warned, total, entries)
        self.suite_close()
        if short:
            t.flush()
            t.refusal_card(
                label="update",
                state="failed",
                why=t.text(short[0], **short[1]),
                err=True,
            )
        return code

    def place(self, names, ran, wrote, placed):
        """After a step 2 failure, the install-cli of each tool step 2 moved, as step 3 runs it; the
        first that fails stops the placing. Each command placed goes into `placed` as it lands, with
        its version, so an interrupt keeps the list (up4 R3, review 1 F2); the placement that
        failed, as (command, result), else None (review 1 L5)."""
        done = set()
        while True:
            rows = [s for s in self.runnable(self.detail(self.tail(only=names))) if s["command"] not in done]
            if not rows:
                return None
            done.add(rows[0]["command"])
            result = self.execute(rows[0], ran, wrote)
            if result["why"] or result["exit"] != 0:
                return rows[0]["command"], result
            exe = os.path.basename(rows[0]["subject"])
            found = agentik_install.read_launcher(os.path.join(self.bindir, exe))
            placed.append("%s %s" % (exe, (found or {}).get("version") or "?"))

    @staticmethod
    def placing(before, cause, broke):
        """The lines under a FAIL where step 2's failure began the placing: the commands placed, the
        step 2 failure where the FAIL is another's, and a placement that failed (review 1 F2, L5)."""
        lines = []
        if before:
            lines.append(("update.placed", {"commands": ", ".join(before)}))
        if cause:
            lines.append(("update.place.cause", {"command": cause[1]["command"]}))
        if broke:
            command, result = broke
            lines.append(("update.place.failed" if result["last"] else "update.place.failed.silent",
                          {"command": command, "last": result["last"] or ""}))
        return lines

    def restart(self, moved):
        """Where a plugin moved, the one line that open sessions keep the old ones (up4 R1)."""
        if moved and not self.t.quiet:
            self.t.line("update.restart")

    def pages(self):
        """{tool: (its page, the file the finder says runs for it, or None)} for each tool in scope
        that installs its own command (public.json, row ak10c5 R4), read from step 3's rows as the
        finder reads now (up4 R2)."""
        found = {}
        for s in self.tail():
            name = s["values"].get("name")
            page = name and tools.page(self.cmd.lib, name)
            if page and s["mid"] in ("setup.launcher.theirs", "setup.launcher.page"):
                found[name] = (page, s["values"].get("path"))
        return found

    def page_row(self, e, after, found):
        """A moved tool that installs its own command: a note, never ok, with its page (up4 R2)."""
        page, path = found
        values = dict(name=e["name"], old=e["from"], new=after.get(e["name"]))
        text = self.t.text("update.tool.page", path=path, **values) if path else \
            self.t.text("update.tool.page.none", **values)
        return ("note", [text], self.t.text("setup.page", command=page))

    def gone_text(self, e):
        return self.t.text("update.tool.gone", name=e["name"], version=e["from"] or "?")

    def root(self, row):
        name = row["subject"].rpartition("@")[0]
        found = tools.rows(self.env, self.cmd.lib, self.cmd.cwd, names=[name])[name]["root"]
        return found if isinstance(found, str) else None


def do_update(cmd, nouns):
    return Update(cmd, nouns).main()
