"""Packet ak5: `describe --json`, the config read, and the doctor and status reads in the plug's
envelope (the suite's `agentik config`, `doctor` and `status` read these). Every line runs in a
temp HOME with its XDG_* under it, a temp cwd, and no CLAUDE_* variable but those it names."""
import io
import json
import os
import resource
import subprocess
import sys
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from _timing import scaled
from claude_session import cli, doctor, gate, hooks, install, resolver

ROOT = Path(__file__).resolve().parents[1]
# A child's PYTHONPATH: the plugin's lib, then its vendored bundle (make build-plugins). Read by
# test_ss2_quiet_errors and test_ss4_quiet_values, not here.
LIB_PATH = str(ROOT / "plugin" / "lib") + os.pathsep + str(ROOT / "plugin" / "lib" / "_vendor")
S = ROOT / "plugin" / "bin" / "agentik-session"
SHIPPED = str(ROOT / "plugin" / "lib" / "claude_session" / "profiles.yaml")
SID = "ak5-sess-0000-1111"
SETTING_KEYS = {"key", "value", "default", "type", "choices", "summary", "source", "change",
                "live", "values"}
# st1: what an empty home's starter session holds off, where `default` is frontier's (ak5 R5):
# the three fields starter turns off, and frontier's own plugins and notes, which starter,
# the shipped defaults, does not state
STARTER_OFF = {"charter.required", "priority.enabled", "pacing.enabled", "plugins", "notes"}
DESCRIBE_KEYS = {"schema", "ok", "tool", "version", "summary", "repo", "plugin", "needs",
                 "verbs", "reads"}


@pytest.fixture
def box(tmp_path):
    home, cwd = tmp_path / "home", tmp_path / "cwd"
    home.mkdir()
    cwd.mkdir()
    return home, cwd


def _env(home, **extra):
    env = {"HOME": str(home), "XDG_CACHE_HOME": os.environ["XDG_CACHE_HOME"],   # conftest's CACHE
           "XDG_STATE_HOME": str(home / ".local" / "state"),
           "XDG_CONFIG_HOME": str(home / ".config"),
           "XDG_DATA_HOME": str(home / ".local" / "share"),
           "PATH": "/usr/bin:/bin", "TERM": "dumb"}
    env.update(extra)
    return env


def _cold(home):
    """For `_env`: this HOME's own cache, empty until the test's first command fills it."""
    return {"XDG_CACHE_HOME": str(home / ".cache")}


def sh(box, *argv, launcher=S, **extra):
    home, cwd = box
    p = subprocess.run([str(launcher), *argv], cwd=str(cwd), env=_env(home, **extra),
                       capture_output=True, timeout=60)
    return p.returncode, p.stdout.decode(), p.stderr.decode()


def user_file(home, text):
    p = home / ".claude" / "agentik" / "profiles.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def repo_file(cwd, text):
    p = cwd / ".claude" / "agentik" / "config.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def config(box, *words, **extra):
    rc, out, err = sh(box, "describe", "config", "--json", *words, **extra)
    return rc, json.loads(out)


def one(box, key, **extra):
    rc, d = config(box, key, **extra)
    assert rc == 0 and d["ok"] is True, d
    assert len(d["settings"]) == 1, d["settings"]
    return d["settings"][0]


# ---- line 1: describe --json ---------------------------------------------------------------

def _children_cpu():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return r.ru_utime + r.ru_stime


def _describe_in_bounds(box, launcher=S):
    """ak5's line 1, `under 1 s` (ck2's review 1, F1): the first, cold call's own CPU, which
    workers on the cores beside it do not stretch, and a second, warm call's wall, which a wait
    in `describe` breaks; a cold first spawn on a loaded box took 1.001 s of wall, a warm 0.08 s."""
    cold = _cold(box[0])
    assert not os.path.exists(cold["XDG_CACHE_HOME"])
    c0 = _children_cpu()
    rc, out, _ = sh(box, "describe", "--json", launcher=launcher, **cold)
    cpu = _children_cpu() - c0
    assert list((box[0] / ".cache" / "agentik" / "pycache").rglob("cli.*.pyc"))
    t0 = time.monotonic()
    rc2, out2, _ = sh(box, "describe", "--json", launcher=launcher, **cold)
    took = time.monotonic() - t0
    assert cpu < 1.0 and took < scaled(1.0), (cpu, took)
    assert (rc2, out2) == (rc, out)
    return rc, out


def test_describe_json(box):
    rc, out = _describe_in_bounds(box)
    assert rc == 0 and "\x1b" not in out and out.endswith("}\n")
    d = json.loads(out)
    assert DESCRIBE_KEYS <= set(d)
    assert d["schema"] == "agentik.describe/1" and d["ok"] is True and d["tool"] == "session"
    assert len(d["summary"]) < 80 and d["plugin"] == "session@agentik"
    man = json.loads((ROOT / "plugin" / ".claude-plugin" / "plugin.json").read_text())
    assert man["repository"] == f"https://github.com/{d['repo']}"     # the manifest's names
    assert d["plugin"] == f"{man['name']}@agentik" and d["version"] == man["version"]
    assert [r["name"] for r in d["reads"]] == ["config", "doctor", "meter", "gate", "unattended",
                                               "sittings", "charter",   # su4 R4, ak10c4
                                               "guard"]                 # g9 R8
    assert [r["kind"] for r in d["reads"]] == ["config", "doctor", "status", "status", "status",
                                               "status", "status", "status"]
    assert d["reads"][0]["argv"] == ["describe", "config", "--json"]
    assert d["reads"][1]["argv"] == ["doctor", "--json"]
    assert all(v["top"] is (v["name"] == "guard") for v in d["verbs"])    # g9 R8: one claim
    names = [v["name"] for v in d["verbs"]]
    assert "hook" not in names and names[:3] == ["start", "config", "doctor"]
    assert "describe" not in names            # ux9 R1: hidden, as `hook`
    assert {"claude", "git"} <= {n["name"] for n in d["needs"] if n["kind"] == "program"}
    plugins = [n for n in d["needs"] if n["kind"] == "plugin"]
    assert len(plugins) == 3 and all(n["optional"] and n["why"] for n in plugins)
    assert [n["name"] for n in plugins] == [f"{x['name']}@agentik" for x in doctor.SIBLINGS]


def test_describe_names_the_charter_read(box):
    """ak10c4: the suite's own table names this read for session today (its status screen and
    its inbox); the table goes once each tool says its own reads. The pin's four status reads
    stand before it, g9's `guard` after it, and no read carries `wall_s`."""
    rc, out, _ = sh(box, "describe", "--json")
    reads = json.loads(out)["reads"]
    assert rc == 0 and reads[-2:] == [
        {"kind": "status", "name": "charter", "argv": ["charter", "show", "--json"]},
        {"kind": "status", "name": "guard", "argv": ["guard", "--json"]}]
    assert reads[2:6] == [
        {"kind": "status", "name": "meter", "argv": ["status", "--json"]},
        {"kind": "status", "name": "gate", "argv": ["gate", "status", "--json"]},
        {"kind": "status", "name": "unattended",               # n92 R2: the live read
         "argv": ["unattended", "status", "--live", "--json"]},
        {"kind": "status", "name": "sittings", "argv": ["status", "--all", "--json"]}]
    assert len(reads) == 8 and not [r for r in reads if "wall_s" in r]


def test_the_describe_bound_is_red_for_a_describe_that_waits(box, tmp_path):
    # the test of the test (ck2's review 1, F1): a made-up launcher that waits past the bound,
    # then runs the plugin's own; the plugin's code is not touched
    slow = tmp_path / "slow-describe"
    slow.write_text(f"#!/bin/sh\nsleep {scaled(1.5)}\nexec '{S}' \"$@\"\n")
    slow.chmod(0o755)
    with pytest.raises(AssertionError):
        _describe_in_bounds(box, launcher=slow)


def test_describe_refusals(box):
    assert sh(box, "describe")[0] == 2
    assert "describe --json" in sh(box, "describe")[2]
    assert sh(box, "describe", "nosuch", "--json")[0] == 2


# ---- line 2: an empty HOME ------------------------------------------------------------------

def test_config_empty_home(box):
    home, _ = box
    rc, d = config(box)
    assert rc == 0 and d["schema"] == "agentik.config/1" and d["ok"] is True
    layers = [x["name"] for x in d["layers"]]
    assert layers[:6] == ["default", "user-defaults", "profile", "user", "repo", "local"]
    keys = [s["key"] for s in d["settings"]]
    assert len(keys) == len(set(keys))
    for s in d["settings"]:
        fable = s["key"] in ("helpers.fable", "helpers.fable_max")    # their count beside them
        assert set(s) == SETTING_KEYS | ({"used"} if fable else set()), s["key"]
        assert set(s["change"]) == {"kind", "command", "path", "block", "note"}
        if s["key"] in STARTER_OFF:     # st1: the empty home runs starter, where these are off
            assert not s["value"] and s["default"], s["key"]
        elif s["key"] == "charter.discipline":   # st1 fix C1: starter's alone, absent is true
            assert s["value"] is False and s["default"] is None
        elif s["key"] == "helpers.wait":   # nw3: starter inherits allow, frontier states refuse
            assert s["value"] == "allow" and s["default"] == "refuse"
        else:
            assert s["value"] == s["default"], s["key"]
        assert not str(s["source"]["path"] or "").startswith(str(home)), s["key"]
        assert s["source"]["layer"] in layers and all(v["layer"] in layers for v in s["values"])
        assert len(s["summary"]) < 100 and not s["summary"].startswith("This setting")
    eff = next(s for s in d["settings"] if s["key"] == "effort")
    assert eff["value"] == "high"
    # st1: starter states no effort, so the shipped defaults' line holds it
    assert eff["source"] == {"layer": "default", "path": SHIPPED, "line": 60}   # nw3 +5, hw2 +3, sw1 +5
    assert [v["layer"] for v in eff["values"]] == ["default"]
    assert {"tiers.build.model", "gate.wall", "ceilings.context", "posture"} <= set(keys)
    assert not {"description", "subagents", "window", "models"} & set(keys)


# ---- line 3: a repo file --------------------------------------------------------------------

def test_config_repo_effort(box):
    home, cwd = box
    f = repo_file(cwd, "# a made-up repo\nsession:\n  effort: medium\n")
    s = one(box, "effort")
    assert s["value"] == "medium" and s["default"] == "high"
    assert s["source"] == {"layer": "repo", "path": str(f), "line": 3}
    assert s["change"]["kind"] == "edit" and s["change"]["path"] == str(f)
    assert s["change"]["block"] == "session:\n  effort: medium"
    assert s["live"] is False
    f.unlink()
    s = one(box, "effort")
    assert s["source"] == {"layer": "default", "path": SHIPPED, "line": 60}   # st1; nw3 +5, hw2 +3, sw1 +5
    assert s["change"]["path"] == str(home / ".claude" / "agentik" / "profiles.yaml")


# ---- line 4: a user file --------------------------------------------------------------------

def test_config_user_effort(box):
    home, _ = box
    # st1: the home names frontier, whose body it holds
    f = user_file(home, "defaults:\n  profile: frontier\n  effort: max\n"
                  "profiles:\n  frontier:\n    effort: low\n")
    s = one(box, "effort")
    assert s["value"] == "low"
    assert s["source"] == {"layer": "user", "path": str(f), "line": 6}
    assert [v["layer"] for v in s["values"]] == ["default", "user-defaults", "profile", "user"]


# ---- line 5: a user tier --------------------------------------------------------------------

def test_config_user_tier(box):
    home, _ = box
    f = user_file(home, "tiers:\n  build: {model: sonnet}\n")
    s = one(box, "tiers.build.model")
    assert s["value"] == "sonnet"
    assert s["source"] == {"layer": "user", "path": str(f), "line": 2}
    assert s["change"]["kind"] == "command"
    assert s["change"]["command"] == "agentik session set tier.build VALUE --save"


# ---- line 6: a flow map, and the gate -------------------------------------------------------

def test_config_ceilings_and_gate(box):
    home, cwd = box
    f = repo_file(cwd, "session:\n  ceilings: {context: 150000, turns: 300}\n")
    s = one(box, "ceilings.context")
    assert s["value"] == 150000 and s["source"] == {"layer": "repo", "path": str(f), "line": 2}
    u = user_file(home, "gate:\n  wall: 900\n")
    s = one(box, "gate.wall")
    assert s["value"] == 900 and s["source"] == {"layer": "user", "path": str(u), "line": 2}


def test_gate_load_settings(box):
    home, cwd = box
    repo_file(cwd, "gate:\n  load_ceiling: 99\n  load_hold_max: 999\n")
    for key, default, kind in (("load_ceiling", f"{gate.LOAD_SHARE:.0%}", "number"),
                               ("load_hold_max", str(gate.HOLD_MAX), "integer")):
        s = one(box, "gate." + key)
        assert s["type"] == kind
        assert s["source"]["layer"] == "default"
        assert s["value"] is s["default"] is None  # the scheduler applies its defaults
        assert default in s["summary"]
    path = user_file(home, "gate:\n  load_ceiling: 8.5\n  load_hold_max: 300\n")
    for key, value, line in (("load_ceiling", 8.5, 2), ("load_hold_max", 300, 3)):
        s = one(box, "gate." + key)
        assert s["source"] == {"layer": "user", "path": str(path), "line": line}
        assert s["value"] == value and s["live"]
        assert s["change"]["path"] == str(path)
        assert s["change"]["block"] == f"gate:\n  {key}: {value}"
    user_file(home, "gate:\n  load_hold_max: 0\n")
    assert one(box, "gate.load_hold_max")["value"] is None


# ---- review 1, R1-F1: a secret's text is in no output of any read the plug adds --------------

SECRET = "s3cr3t-topic-xyz"
SECRET_FILES = {
    "block": f"gate:\n  ntfy_topic: {SECRET}\n",
    "padded": f"gate:\n  ntfy_url: https://ntfy.example.test\n  ntfy_topic: \"  {SECRET}  \"\n",
    "flow": f"gate: {{ntfy_topic: {SECRET}, wall: 900}}\n",
    "profile": f"profiles:\n  frontier:\n    effort: low\ngate:\n  ntfy_topic: '{SECRET}'\n",
    "misplaced": f"defaults:\n  effort: low\n  gate:\n    ntfy_topic: {SECRET}\n",
    "bad-line": f"gate:\n  ntfy_topic {SECRET}\n",
    "bad-flow": f"gate: {{wall: 900, ntfy_topic {SECRET}}}\n",
    # review 2, R2-F1: the value on a line of its own, or split from its key by a break
    "bad-own-line": f"gate:\n  ntfy_topic:\n    {SECRET}\n",
    "bad-ff": f"gate:\n  ntfy_topic: a\f{SECRET} b\n",
    "bad-fs": f"gate:\n  ntfy_topic: a\x1c{SECRET} b\n",
    "bad-nel": f"gate:\n  ntfy_topic: a\x85{SECRET} b\n",
}
SECRET_READS = (("describe", "--json"), ("describe", "config", "--json"),
                ("describe", "config", "--json", "gate.ntfy_topic"),
                ("describe", "config", "--json", "GATE.NTFY_TOPIC"), ("describe",),
                ("doctor", "--json"), ("status", "--json"), ("gate", "status", "--json"),
                ("unattended", "status", "--json"),
                # build 3, L1: the text form of each read the plug touches withholds it too
                ("doctor",), ("status",), ("gate", "status"), ("unattended", "status"))


VERBS = tuple(" ".join(a) for a in SECRET_READS)
RUNNER = ROOT / "plugin" / "lib" / "agentik-session"      # what the launcher starts Python on
# Every read in one process, each through the runner on the process's own streams. What ends a
# read is shown as Python shows it at the end of a real start: the text or object that a
# SystemExit carries, or any other error's whole traceback with its chain. A traceback quotes
# source lines of the product and none of a test's, so a secret in one is a leak. With
# `anew`, each read imports the plugin's own modules again, so what one read keeps in them hides
# nothing of the next; the broken-shape test shares one process instead, since it would import them
# over a thousand times and a leak shown once a process is already red in the secret's forms.
END = "-- the end of one read --"
_DRIVER = r"""
import os, runpy, sys
end, runner, anew, *reads = sys.argv[1:]
lib = os.path.join(os.path.dirname(os.path.realpath(runner)), "")
for read in reads:
    ours = {name.split(".")[0] for name, m in sys.modules.items()
            if anew and (getattr(m, "__file__", None) or "").startswith(lib)}
    for name in [name for name in sys.modules if name.split(".")[0] in ours]:
        del sys.modules[name]
    sys.argv[:] = [runner, *read.split()]
    try:
        runpy.run_path(runner, run_name="__main__")
    except SystemExit as e:
        if not isinstance(e.code, (int, type(None))):
            print(e.code, file=sys.stderr)
    except BaseException:
        sys.excepthook(*sys.exc_info())
    print("\n" + end, flush=True)
"""


def driven(box, anew=False, **extra):
    """What SECRET_READS print on both streams, each run by `_DRIVER` in one process."""
    home, cwd = box
    assert RUNNER.read_bytes()          # with no runner each read is a traceback, and holds nothing
    env = _env(home, **extra)
    cache = os.path.join(env["XDG_CACHE_HOME"], "agentik", "pycache")       # the launcher's own
    p = subprocess.run([sys.executable, "-I", "-X", "pycache_prefix=" + cache, "-c", _DRIVER,
                        END, str(RUNNER), "anew" if anew else "", *VERBS], cwd=str(cwd), env=env,
                       capture_output=True, timeout=120)
    out, err = p.stdout.decode(errors="replace"), p.stderr.decode(errors="replace")
    assert p.returncode == 0 and out.count(END) == len(VERBS), (p.returncode, out, err)
    return out, err


# The forms whose reads go through the real launcher as well: a file that parses, and one that
# does not. Each `bad-` form reaches 11 of the 12 lines of error handling that they reach
# together and no file that parses does; no other runs more of the product's lines than `bad-line`.
LAUNCHED = ("block", "bad-line")


@pytest.mark.parametrize("form", sorted(SECRET_FILES))
def test_a_secret_is_in_no_output(box, form):
    home, _ = box
    u = user_file(home, SECRET_FILES[form])
    for extra in ({}, {"CLAUDE_CODE_SESSION_ID": SID}):
        said = [(VERBS, *driven(box, anew=True, **extra))]
        if form in LAUNCHED:
            said += [(argv, *sh(box, *argv, **extra)[1:]) for argv in SECRET_READS]
        for argv, out, err in said:
            for part in (SECRET, "s3cr3t"):
                assert part not in out and part not in err, (form, argv, extra, out, err)
    rc, d = config(box, "gate.ntfy_topic")
    if form.startswith("bad-"):
        line = {"bad-line": 2, "bad-flow": 1}.get(form, "")   # the file and the line named
        assert rc == 2 and d["error"]["code"] == "bad_file", d
        assert d["error"]["message"].startswith(f"{u}: line {line}"), d
        return
    s = d["settings"][0]
    assert s["type"] == "secret" and s["key"] == "gate.ntfy_topic"
    if form == "misplaced":
        assert s["value"] is None and s["change"]["block"] == "gate:\n  ntfy_topic: null"
        return
    assert s["value"] == "(set)" and s["source"]["layer"] == "user"
    assert [v["value"] for v in s["values"]] == [None, "(set)"]
    assert s["change"]["block"] == 'gate:\n  ntfy_topic: "(set)"', s["change"]


# ---- line 7: the session overlay ------------------------------------------------------------

def test_config_session_posture(box):
    home, _ = box
    env = _env(home, CLAUDE_CODE_SESSION_ID=SID)
    ov = resolver.state_dir(env) / "overlays" / f"{SID}.json"
    ov.parent.mkdir(parents=True)
    ov.write_text(json.dumps({"posture": "deny"}))
    s = one(box, "posture", CLAUDE_CODE_SESSION_ID=SID)
    assert s["value"] == "deny"
    assert s["source"] == {"layer": "session", "path": str(ov), "line": None}
    assert s["change"]["command"] == "agentik session set posture VALUE"
    assert s["live"] is True


# ---- line 8: every value is resolve's -------------------------------------------------------

def _leaf(d, key):
    for seg in key.split("."):
        assert isinstance(d, dict), key
        d = d[next(k for k in d if k.lower() == seg)] if any(k.lower() == seg for k in d) \
            else None
    return d


@pytest.mark.parametrize("fixture", ["empty", "files", "scratch"])
def test_values_are_resolves(box, fixture):
    from claude_session import plug
    home, cwd = box
    extra = {}
    if fixture == "files":
        repo_file(cwd, "session:\n  effort: medium\n  ceilings: {context: 150000, turns: 300}\n")
        user_file(home, "defaults:\n  effort: max\nprofiles:\n  frontier:\n    effort: low\n"
                        "tiers:\n  build: {model: sonnet}\ngate:\n  wall: 900\n")
    if fixture == "scratch":
        extra["CLAUDE_SESSION_PROFILE"] = "scratch"
    env = _env(home, **extra)
    d, rc = plug.config_read(str(cwd), env)
    assert rc == 0 and d["settings"]
    r = resolver.resolve(cwd, "unsaved", env, profile=hooks.launch_profile(env))
    g = resolver.gate_config(env)
    for s in d["settings"]:
        if s["key"].startswith("gate."):
            want = g.get(s["key"][5:])
            if s["type"] == "secret":
                want = None if want is None else "(set)"
        else:
            want = _leaf(r.sections["session"], s["key"])
            if want is None:            # left out of the section where no file states them
                want = {"helpers.fable": "off", "helpers.fable_max": 2}.get(s["key"])
        assert s["value"] == want, s["key"]


# ---- line 9: an unknown key, an unknown word, a bad file ------------------------------------

def test_config_unknowns_and_bad_file(box):
    home, cwd = box
    rc, d = config(box, "nosuch")
    assert rc == 0 and d["ok"] is True and d["settings"] == []
    f = repo_file(cwd, "session:\n  efort: low\n")
    rc, d = config(box)
    assert rc == 0 and len(d["warnings"]) == 1
    w = d["warnings"][0]
    assert w["reason"] == "unknown" and w["path"] == str(f) and w["line"] == 2
    f.unlink()
    u = user_file(home, "defaults:\n\teffort: low\n")
    rc, d = config(box)
    assert rc == 2 and d["ok"] is False and d["error"]["code"] == "bad_file"
    assert str(u) in d["error"]["message"] and "\n" not in d["error"]["message"]


# ---- review 1, R1-F2: a file that cannot be read is `bad_file`, exit 2, never a traceback ------

def _deep(n):
    return "defaults:\n" + "".join("  " * (i + 1) + f"k{i}:\n" for i in range(n)) + \
        "  " * (n + 1) + "leaf: 1\n"


def _unreadable(home, cwd, case):
    """Lay out `case`; give the path the read must name."""
    if case == "user-mode-000":
        p = user_file(home, "defaults:\n  effort: low\n")
        p.chmod(0)
    elif case == "repo-mode-000":
        p = repo_file(cwd, "session:\n  effort: low\n")
        p.chmod(0)
    elif case == "user-folder":
        p = home / ".claude" / "agentik" / "profiles.yaml"
        p.mkdir(parents=True)
    elif case == "repo-folder":
        p = cwd / ".claude" / "agentik" / "config.yaml"
        p.mkdir(parents=True)
    elif case == "overlay-folder":
        p = resolver.state_dir(_env(home)) / "overlays" / f"{SID}.json"
        p.mkdir(parents=True)
    elif case == "user-nested-1200":
        p = user_file(home, _deep(1200))
    elif case == "repo-nested-1200":
        p = repo_file(cwd, "session:\n" + _deep(1200)[len("defaults:\n"):])
    elif case == "user-not-utf-8":
        p = user_file(home, "x")
        p.write_bytes(b"defaults:\n  effort: \xff\xfelow\n")
    else:                                               # not the subset: a tab in the indent
        p = user_file(home, "defaults:\n\teffort: low\n")
    return p


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode 000 file")
@pytest.mark.parametrize("case", ["user-mode-000", "repo-mode-000", "user-folder", "repo-folder",
                                  "overlay-folder", "user-nested-1200", "repo-nested-1200",
                                  "user-not-utf-8", "user-tab"])
def test_a_file_that_cannot_be_read_is_bad_file(box, case):
    home, cwd = box
    p = _unreadable(home, cwd, case)
    try:
        for words in ((), ("effort",)):
            rc, out, err = sh(box, "describe", "config", "--json", *words,
                              CLAUDE_CODE_SESSION_ID=SID)
            assert rc == 2 and "Traceback" not in err and err == "", (case, rc, err)
            d = json.loads(out)
            assert list(d) == ["schema", "ok", "tool", "error"] and d["ok"] is False, d
            e = d["error"]
            assert e["code"] == "bad_file" and e["message"].startswith(f"{p}: "), (case, e)
            assert "\n" not in e["message"] and e["remedy"] is None
    finally:
        if p.is_file():
            p.chmod(0o644)


# ---- build 3, L2: the doctor read with a layer file it cannot read is §5's shape, no traceback

@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode 000 file")
@pytest.mark.parametrize("layer", ["user", "repo", "local"])
@pytest.mark.parametrize("how", ["mode-000", "folder"])
def test_doctor_with_a_file_it_cannot_read(box, layer, how):
    home, cwd = box
    p = {"user": home / ".claude" / "agentik" / "profiles.yaml",
         "repo": cwd / ".claude" / "agentik" / "config.yaml",
         "local": cwd / ".claude" / "agentik" / "config.local.yaml"}[layer]
    p.parent.mkdir(parents=True, exist_ok=True)
    if how == "folder":
        p.mkdir()
    else:
        p.write_text(("defaults:\n" if layer == "user" else "session:\n") + "  effort: low\n")
        p.chmod(0)
    why = "Is a directory" if how == "folder" else "Permission denied"
    try:
        rc, out, err = sh(box, "doctor", "--json")
        assert rc == 1 and "Traceback" not in err, (rc, err)
        d = json.loads(out)
        assert d["schema"] == "agentik.doctor/1" and d["ok"] is (rc == 0) and d["tool"] == "session"
        st = [c["status"] for c in d["checks"]]
        assert d["failed"] == st.count("fail") and d["warned"] == st.count("warn")
        named = [c for c in d["checks"] if c["detail"] == f"{p}: {why}"]
        assert named and all(c["status"] == "fail" for c in named), d["checks"]
        rc_text, text, err = sh(box, "doctor")
        assert rc_text == rc and "Traceback" not in err, (rc_text, err)
        lines = text.splitlines()
        assert any("  x " in ln and f"{p}: {why}" in text for ln in lines), text
        assert any("unhealthy" in ln for ln in lines), text
    finally:
        if p.is_file():
            p.chmod(0o644)


# ---- review 2, R2-F1: no message quotes a layer file's text, whatever the line holds --------

X = "{X}"
BROKEN = ("gate:\n  ntfy_topic:\n    {X}\n", "gate:\n  ntfy_topic {X}\n",
          "gate: {{ntfy_topic {X}}}\n", "gate: {{wall: 1, {X}}}\n",
          "gate:\n  ntfy_topic: {X}\n  ntfy_topic: {X}\n", "gate:\n\tntfy_topic: {X}\n",
          "gate:\n  ntfy_topic: \"{X}\n", "gate:\n  ntfy_topic: [{X}, [1]]\n",
          "gate:\n  - {X}\n", "{X}\n", "gate:\n  ntfy_topic: '{X}' b\n",
          "gate:\n  {X}: [1\n", "gate:\n    ntfy_topic: a\n  {X}\n") + tuple(
          "gate:\n  ntfy_topic: a" + sep + "{X} b\n" for sep in "\f\v\x1c\x1d\x1e\x85 ")


@pytest.mark.parametrize("where", ["user", "repo"])
def test_a_secret_in_any_broken_shape_is_in_no_output(box, where):
    home, cwd = box
    for shape in BROKEN:
        text = shape.replace("{{", "{").replace("}}", "}").replace(X, SECRET)
        if where == "user":
            user_file(home, text)
        else:
            repo_file(cwd, "session:\n" + "".join("  " + ln + "\n" for ln in text.rstrip("\n").split("\n")))
        for extra in ({}, {"CLAUDE_CODE_SESSION_ID": SID}):
            both = "".join(driven(box, **extra))
            assert "s3cr3t" not in both, (where, shape, extra, both)


def test_a_parser_message_names_file_line_and_reason_alone(box):
    home, _ = box
    for shape in BROKEN:
        u = user_file(home, shape.replace("{{", "{").replace("}}", "}").replace(X, "zz-mark"))
        rc, d = config(box)
        if rc == 2 and ": line " in d["error"]["message"]:
            msg = d["error"]["message"]
            assert msg.startswith(f"{u}: line ") and "zz-mark" not in msg, (shape, msg)
            assert "'" not in msg and '"' not in msg, (shape, msg)


# ---- review 2, R2-F2: a folder above a layer file that cannot be searched ------------------

@pytest.mark.skipif(os.geteuid() == 0, reason="root searches a mode 000 folder")
@pytest.mark.parametrize("where", ["home", "cwd"])
def test_a_folder_that_cannot_be_searched(box, where):
    home, cwd = box
    user_file(home, "defaults:\n  effort: low\n")
    repo_file(cwd, "session:\n  effort: low\n")
    top = (home if where == "home" else cwd) / ".claude"
    top.chmod(0)
    try:
        rc, out, err = sh(box, "describe", "config", "--json")
        assert rc == 2 and "Traceback" not in err, (rc, err)
        d = json.loads(out)
        assert d["ok"] is False and d["error"]["code"] == "bad_file", d
        assert d["error"]["message"].startswith(f"{top}/") and \
            d["error"]["message"].endswith(": Permission denied"), d
        rc, out, err = sh(box, "doctor", "--json")
        assert rc == 1 and "Traceback" not in err, (rc, err)
        d = json.loads(out)
        assert d["ok"] is False and d["failed"] >= 1
        assert any(c["status"] == "fail" and c["detail"].startswith(f"{top}/")
                   and c["detail"].endswith(": Permission denied") for c in d["checks"]), d
        rc, out, err = sh(box, "doctor")
        assert rc == 1 and "Traceback" not in err, (rc, err)
        assert any("  x " in ln for ln in out.splitlines()) and f" {top}/" in out, out
    finally:
        top.chmod(0o755)


# ---- review 2, R2-F3: a cwd that is gone ---------------------------------------------------

def _in_gone(box, *argv):
    home, cwd = box
    gone = cwd / "gone"
    gone.mkdir()
    p = subprocess.run(["/bin/sh", "-c", 'cd "$1" && rmdir "$1" && shift && exec "$@"', "sh",
                        str(gone), str(S), *argv], env=_env(home), capture_output=True,
                       timeout=60)
    return p.returncode, p.stdout.decode(), p.stderr.decode()


def test_a_cwd_that_is_gone(box):
    rc, out, err = _in_gone(box, "describe", "config", "--json")
    assert rc == 2 and "Traceback" not in err, (rc, err)
    d = json.loads(out)
    assert list(d) == ["schema", "ok", "tool", "error"] and d["ok"] is False, d
    assert d["schema"] == "agentik.config/1" and d["error"]["code"] == "no_cwd", d
    rc, out, err = _in_gone(box, "doctor", "--json")
    assert rc == 2 and "Traceback" not in err, (rc, err)
    d = json.loads(out)
    assert d["schema"] == "agentik.doctor/1" and d["ok"] is False, d
    assert d["error"]["code"] == "no_cwd", d
    rc, out, err = _in_gone(box, "doctor")
    assert rc == 2 and "Traceback" not in err and out == "", (rc, out, err)
    lines = [ln for ln in err.splitlines() if not ln.startswith("shell-init:")]   # bash's own
    assert len(lines) == 1 and "working directory is gone" in lines[0], err


# ---- review 1, R1-F3: every key is unique, of [a-z0-9_-] segments ----------------------------

def test_keys_are_unique_and_a_key_out_of_the_set_is_warned(box):
    home, cwd = box
    u = user_file(home, "defaults:\n  admission:\n    Mode: off\n    mode: on\n"
                        "    a.b: 1\n    a:\n      b: 2\n")
    r = repo_file(cwd, "session:\n  reconcile:\n    Stale: 3\n")
    rc, d = config(box)
    assert rc == 0 and d["ok"] is True
    keys = [s["key"] for s in d["settings"]]
    assert len(keys) == len(set(keys)), sorted(k for k in keys if keys.count(k) > 1)
    seg = __import__("re").compile(r"[a-z0-9_-]+\Z")
    assert all(seg.match(part) for k in keys for part in k.split(".")), keys
    by = {s["key"]: s for s in d["settings"]}
    assert by["admission.mode"]["value"] == "on" and by["admission.a.b"]["value"] == 2
    assert by["admission.mode"]["source"] == {"layer": "user-defaults", "path": str(u), "line": 4}
    assert {f"priority.levels.s{n}" for n in range(1, 5)} <= set(by)   # S1 to S4, as before
    w = {(x["key"], x["path"], x["line"]) for x in d["warnings"] if x["reason"] == "unknown"}
    assert {("admission.Mode", str(u), 3), ("admission.a.b", str(u), 5),
            ("reconcile.Stale", str(r), 3)} <= w, d["warnings"]
    s = one(box, "admission.mode")
    assert s["value"] == "on"


# ---- line 11: doctor --json -----------------------------------------------------------------

def test_doctor_json(box):
    home, _ = box
    rc, out, _ = sh(box, "doctor", "--json")
    d = json.loads(out)
    assert d["schema"] == "agentik.doctor/1" and d["ok"] is (rc == 0) and d["tool"] == "session"
    st = [c["status"] for c in d["checks"]]
    assert d["failed"] == st.count("fail") and d["warned"] == st.count("warn")
    for c in d["checks"]:
        assert {"name", "status", "detail", "remedy", "ok"} <= set(c)
        assert c["status"] in ("ok", "note", "warn", "fail")
        assert (c["status"] == "fail") == (not c["ok"])
    by = {c["name"]: c for c in d["checks"]}
    assert by["resolved"]["status"] == "note" and by["meter"]["status"] == "note"
    rc_text = sh(box, "doctor")[0]
    assert rc == rc_text
    path = Path(install.launcher_path(_env(home)))
    path.parent.mkdir(parents=True)
    path.write_text(f"#!/bin/sh\nVERSION=2.0.0\nTREE={home / 'gone-tree'}\n")
    d = json.loads(sh(box, "doctor", "--json")[1])
    lau = next(c for c in d["checks"] if c["name"] == "launcher")
    assert lau["status"] == "fail" and lau["remedy"] == "/session:install-cli"


# ---- line 12: the status reads --------------------------------------------------------------

def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = cli.main(list(argv))
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 1
    return rc, out.getvalue(), err.getvalue()


def test_status_meter(box, monkeypatch):
    home, _ = box
    rc, out, err = sh(box, "status", "--json")
    assert rc == 2 and out == "" and err.startswith("no meter for this session")
    env = _env(home, CLAUDE_CODE_SESSION_ID=SID)
    sdir = resolver.session_dir(resolver.state_dir(env), SID)
    sdir.mkdir(parents=True)
    (sdir / "meter.json").write_text(json.dumps({"context": 12, "turns": 3, "zone": "clear"}))
    rc, out, _ = sh(box, "status", "--json", CLAUDE_CODE_SESSION_ID=SID)
    d = json.loads(out)
    assert rc == 0 and list(d)[:2] == ["schema", "ok"]
    assert d["schema"] == "agentik.session.meter/1" and d["ok"] is True
    assert {"context": 12, "turns": 3, "zone": "clear"}.items() <= d.items()


def test_status_gate_and_unattended(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: False)
    rc, out, _ = run("gate", "status", "--json")          # the temp state root (conftest)
    d = json.loads(out)
    assert rc == 0 and list(d)[:2] == ["schema", "ok"]
    assert d["schema"] == "agentik.session.gate/1" and "est" in d
    rc, out, _ = run("unattended", "status", "--json")
    assert rc == 0 and out.strip() == "null"


# ---- line 13: nothing written under HOME but the cache -------------------------------------

def _tree(home: Path) -> dict:
    out = {}
    for p in sorted(home.rglob("*")):
        rel = p.relative_to(home)
        if rel.parts[:2] == (".cache", "agentik") or rel.parts == (".cache",):
            continue
        out[str(rel)] = p.read_bytes() if p.is_file() and not p.is_symlink() else None
    return out


def test_reads_write_nothing(box):
    home, cwd = box
    user_file(home, "defaults:\n  effort: max\ntiers:\n  build: {model: sonnet}\n")
    repo_file(cwd, "session:\n  efort: low\n")
    before, cold = _tree(home), _cold(home)
    for argv in (("describe", "--json"), ("describe", "config", "--json"),
                 ("describe", "config", "--json", "effort"),
                 ("describe", "config", "--json", "nosuch"), ("describe",)):
        sh(box, *argv, **cold)
    sh(box, "describe", "config", "--json", CLAUDE_CODE_SESSION_ID=SID, **cold)
    assert (home / ".cache" / "agentik" / "pycache").is_dir()
    assert _tree(home) == before


def test_burst_threshold_tracks_the_spelling_and_layer_that_set_it(box):
    home, cwd = box
    user_file(home, "defaults:\n  burst:\n    threshold: 0.2\n"
                    "profiles:\n  frontier:\n    burst:\n      threshold: 0.3\n")
    defaults, profiles = resolver.load_profiles(_env(home))
    assert defaults["burst"] == {"line": 0.2}
    assert profiles["frontier"]["burst"] == {"line": 0.3}
    config_path = repo_file(cwd, "session:\n  burst:\n    line: 0.4\n")
    local = config_path.with_name("config.local.yaml")
    local.write_text("session:\n  burst:\n    threshold: 0.6\n")
    item = one(box, "burst.threshold")
    assert item == one(box, "burst.line")
    assert item["key"] == "burst.line" and item["value"] == 0.6
    assert item["source"] == {"layer": "local", "path": str(local), "line": 3}
    assert "threshold:" in item["change"]["block"]
    assert [(r["layer"], r["value"]) for r in item["values"] if r["layer"] in
            ("user-defaults", "repo", "local")] == [("user-defaults", 0.2), ("repo", 0.4), ("local", 0.6)]
    launched = one(box, "burst.line", CLAUDE_SESSION_PROFILE="frontier")
    assert launched["source"]["layer"] == "launch" and launched["value"] == 0.3
    assert "threshold:" in launched["change"]["block"]
    overlay = {"burst": {"threshold": 0.7}}
    r = resolver.resolve(cwd, "test", _env(home), overlay=overlay)
    assert r.sections["session"]["burst"] == {"line": 0.7}
    assert overlay == {"burst": {"threshold": 0.7}}
    repo_file(cwd, "session:\n  burst:\n    threshold: 0.8\n")
    local.write_text("session:\n  burst:\n    line: 0.9\n")
    current = one(box, "burst.threshold")
    assert current["value"] == 0.9 and "line:" in current["change"]["block"]
    assert "threshold:" not in current["change"]["block"]


@pytest.mark.parametrize("value", ["0", "true", "1.1", "private-input", "0.3, line: 0.4"])
def test_burst_threshold_rejects_invalid_or_ambiguous_values(box, value):
    home, cwd = box
    repo_file(cwd, "session:\n  burst: {threshold: " + value + "}\n")
    with pytest.raises(resolver.ResolveError) as error:
        resolver.resolve(cwd, "test", _env(home))
    assert "burst" in str(error.value) and "private-input" not in str(error.value)
