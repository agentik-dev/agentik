"""Row eg5-expect-hosts R1 and R7, and row eg4-gates-cap R1 to R3, on `gates write`.

R1, the owner's three checks before any confirmation code exists: (1) an agent's variable or an
agent ancestor refuses at once; (2) a live agent process attached to the terminal's device
refuses; (3) the device must belong to a person's terminal session (a live `USER_PROCESS` entry
of the user on it whose process's parent passes the leader rule, or a session leader whose
parent is `login`, `sshd`, `sshd-session` or a terminal application; R11: never `tmux`, `screen`
or an editor's terminal panel). R7: the code is asked for every gated file that is no list and for every list
write that removes or changes a pattern; an add-only list write takes the hash alone, even from
an agent. eg4: a list past the cap counts as a pattern matching every file under its folder.
The terminal, the process table, the `utmpx` entries and the parent chain are all faked."""
from __future__ import annotations

import pytest

from claude_session import gatesconfirm, instructionguard as ig
from test_eg2_gates_write import (CHECKOUT, CODE, HOME, FakeTty, _git, _lane, _no_ask, _no_tty,
                                  _try, fake_host, lw)  # noqa: F401 - the fixture

DEV = "ttys009"
REMOVAL = "CLAUDE.md\n"                   # the checkout's list less `docs/**`


def _no_code(tty, err, out=""):
    assert not CODE.search(tty.said if isinstance(tty, FakeTty) else b""), "a code was shown"
    assert "type the code" not in err and "type the code" not in out


# ---- R1 (1): an agent's variable or ancestor, before the terminal is opened -------------------

@pytest.mark.parametrize("var", ["CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_ANYTHING",
                                 "ANTIGRAVITY_SESSION", "GEMINI_CLI", "AUGMENT_AGENT",
                                 "AGENTIK_DRIVER", "AGENTIK_ROLE"])
def test_r1_1_an_agents_variable_refuses_before_the_terminal_opens(lw, var):
    rc, pre, err = _try(lw, lw.clist, REMOVAL, env=dict(lw.env, **{var: "x"}), tty=_no_ask)
    assert rc == 1 and var in err and "terminal of your own" in err, err
    _no_code(None, err, pre[1])
    assert lw.clist.read_text() == CHECKOUT


# ---- R8: the whole CLAUDE_* family and CLAUDECODE, less CLAUDE_CONFIG_DIR ----------------------

def test_r8_claude_config_dir_alone_passes_check_1(lw, tmp_path):
    """The owner's shell exports it for the second account; it says nothing about who runs."""
    cfg = tmp_path / "second-account"
    cfg.mkdir()
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, env=dict(lw.env, CLAUDE_CONFIG_DIR=str(cfg)),
                      tty=tty)
    assert rc == 0 and tty.asked == 1, err
    assert gatesconfirm.agent_variable({"CLAUDE_CONFIG_DIR": str(cfg)}) is None
    assert lw.clist.read_text() == REMOVAL


@pytest.mark.parametrize("var", ["CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT",
                                 "CLAUDE_PROJECT_DIR", "CLAUDE_ANYTHING"])
def test_r8_claude_config_dir_beside_another_claude_name_is_refused(lw, tmp_path, var):
    env = dict(lw.env, CLAUDE_CONFIG_DIR=str(tmp_path), **{var: "x"})
    rc, pre, err = _try(lw, lw.clist, REMOVAL, env=env, tty=_no_ask)
    assert rc == 1 and var in err and "terminal of your own" in err, err
    assert "CLAUDE_CONFIG_DIR" not in err.split("environment holds", 1)[1].split(")")[0], err
    _no_code(None, err, pre[1])
    assert lw.clist.read_text() == CHECKOUT


@pytest.mark.parametrize("var", ["CLAUDE_ZQX_NEW_IN_A_LATER_RELEASE", "CLAUDE_", "CLAUDE_CONFIG",
                                 "CLAUDE_CONFIG_DIRS", "CLAUDE_CONFIG_DIR_X"])
def test_r8_a_made_up_claude_name_is_refused(lw, var):
    """A name a later release adds is refused; only the exact name CLAUDE_CONFIG_DIR passes."""
    rc, pre, err = _try(lw, lw.clist, REMOVAL, env=dict(lw.env, **{var: "x"}), tty=_no_ask)
    assert rc == 1 and var in err and "terminal of your own" in err, err
    _no_code(None, err, pre[1])
    assert lw.clist.read_text() == CHECKOUT


# ---- row s2-session-owner-tmpdir: CLAUDE_CODE_TMPDIR is the owner's too -------------------------

def test_tmpdir_alone_passes_check_1(lw, tmp_path):
    """The owner's login shell exports it while a RAM disk is mounted; it says where a folder is."""
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, env=dict(lw.env, CLAUDE_CODE_TMPDIR=str(tmp_path)),
                      tty=tty)
    assert rc == 0 and tty.asked == 1, err
    assert gatesconfirm.agent_variable({"CLAUDE_CODE_TMPDIR": str(tmp_path)}) is None
    assert lw.clist.read_text() == REMOVAL


@pytest.mark.parametrize("var", ["CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT",
                                 "AGENTIK_ROLE"])
def test_tmpdir_beside_an_agents_name_is_refused(lw, tmp_path, var):
    env = dict(lw.env, CLAUDE_CODE_TMPDIR=str(tmp_path), **{var: "x"})
    rc, pre, err = _try(lw, lw.clist, REMOVAL, env=env, tty=_no_ask)
    assert rc == 1 and var in err and "terminal of your own" in err, err
    assert "CLAUDE_CODE_TMPDIR" not in err.split("environment holds", 1)[1].split(")")[0], err
    _no_code(None, err, pre[1])
    assert gatesconfirm.agent_variable({"CLAUDE_CODE_TMPDIR": "/x", var: "x"}) == var
    assert lw.clist.read_text() == CHECKOUT


@pytest.mark.parametrize("var", ["CLAUDE_CODE_TMPDIR_X", "CLAUDE_CODE_TMPDIRS", "CLAUDE_CODE_TMP"])
def test_a_name_near_tmpdir_is_refused(lw, var):
    """Only the exact name passes, never a prefix of it or a name it is a prefix of."""
    rc, pre, err = _try(lw, lw.clist, REMOVAL, env=dict(lw.env, **{var: "x"}), tty=_no_ask)
    assert rc == 1 and var in err and "terminal of your own" in err, err
    _no_code(None, err, pre[1])
    assert lw.clist.read_text() == CHECKOUT


def test_r8_the_other_markers_stay_beside_claude_config_dir(lw, tmp_path):
    for var in ("ANTIGRAVITY_X", "GEMINI_X", "AUGMENT_X", "AGENTIK_DRIVER", "AGENTIK_ROLE"):
        env = dict(lw.env, CLAUDE_CONFIG_DIR=str(tmp_path), **{var: "x"})
        rc, _, err = _try(lw, lw.clist, REMOVAL, env=env, tty=_no_ask)
        assert rc == 1 and var in err, (var, err)
    rc, _, err = _try(lw, lw.clist, REMOVAL, env=dict(lw.env, CLAUDE_CONFIG_DIR=str(tmp_path)),
                      ancestors=lambda: ["zsh", "claude", "launchd"], tty=_no_ask)
    assert rc == 1 and "ancestor" in err, err


@pytest.mark.parametrize("name", ["claude", "agy", "antigravity", "auggie", "Claude", "AGY"])
def test_r1_1_an_agent_ancestor_refuses_before_the_terminal_opens(lw, name):
    rc, _, err = _try(lw, lw.clist, REMOVAL, ancestors=lambda: ["zsh", name, "launchd"],
                      tty=_no_ask)
    assert rc == 1 and "terminal of your own" in err, err
    assert lw.clist.read_text() == CHECKOUT


def test_r1_1_a_variable_named_like_one_but_outside_the_families_passes(lw):
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, env=dict(lw.env, MYCLAUDE_X="1", AGENTIK_OTHER="1"),
                      tty=tty)
    assert rc == 0 and tty.asked == 1, err


# ---- R1 (2): a live agent process attached to the device ----------------------------------------

@pytest.mark.parametrize("cmd", ["/usr/local/bin/claude", "claude", "agy", "Antigravity",
                                 "/opt/x/auggie"])
def test_r1_2_an_agent_on_the_device_refuses_with_no_code(lw, cmd):
    table = fake_host()["procs"]() + [(300, 1, DEV, cmd)]
    tty = FakeTty()
    rc, pre, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=fake_host(procs=table))
    assert rc == 1 and "attached to" in err and DEV in err, err
    _no_code(tty, err, pre[1])
    assert lw.clist.read_text() == CHECKOUT


def test_r1_2_an_agent_on_another_device_passes(lw):
    table = fake_host()["procs"]() + [(300, 1, "ttys004", "claude")]
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=fake_host(procs=table))
    assert rc == 0 and tty.asked == 1, err


def test_r1_2_the_tty_alias_is_resolved_from_the_process_table(lw):
    import os
    table = fake_host()["procs"]() + [(os.getpid(), 101, DEV, "python3"), (300, 1, DEV, "claude")]
    host = dict(fake_host(procs=table), device=lambda term: "tty")
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=host)
    assert rc == 1 and "attached to" in err, err
    _no_code(tty, err)


def test_r1_2_a_device_that_cannot_be_named_refuses(lw):
    host = dict(fake_host(), device=lambda term: None)
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=host)
    assert rc == 1 and "cannot be named" in err, err
    _no_code(tty, err)


def test_r1_2_a_process_table_that_cannot_be_read_refuses(lw):
    host = dict(fake_host(), procs=lambda: None)
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=host)
    assert rc == 1 and "process table" in err, err
    _no_code(tty, err)


# ---- R1 (3): a person's terminal session -------------------------------------------------------

def _leader(parent: str) -> list:
    """A session leader (pid 200) on the device whose parent (150) is `parent`."""
    return [(150, 1, "??", parent), (200, 150, DEV, "-zsh"), (201, 200, DEV, "agentik")]


@pytest.mark.parametrize("parent", ["sshd", "sshd-session",
                                    "/Applications/iTerm.app/Contents/MacOS/iTerm2",
                                    "Terminal", "ghostty",
                                    "/Applications/WezTerm.app/Contents/MacOS/wezterm-gui"])
def test_r1_3_a_leader_under_a_login_or_a_terminal_application_passes(lw, parent):
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty,
                      host=fake_host(procs=_leader(parent), sid=200))
    assert rc == 0 and tty.asked == 1, (parent, err)


@pytest.mark.parametrize("parent", ["python3", "python3.12", "/usr/bin/python3", "node",
                                    "script", "agy", "claude", "launchd", "bash", "make",
                                    # R11 D1: a multiplexer and an editor's terminal panel
                                    "tmux", "tmux: server", "/opt/homebrew/bin/tmux", "screen",
                                    "SCREEN", "Code Helper (Plugin)", "Code", "Electron",
                                    "Cursor Helper (Plugin)", "zed"])
def test_r1_3_a_leader_under_anything_else_refuses_with_no_code(lw, parent):
    """`setsid()` and `pty.fork()` from a script: the leader's parent is the script."""
    tty = FakeTty()
    rc, pre, err = _try(lw, lw.clist, REMOVAL, tty=tty,
                        host=fake_host(procs=_leader(parent), sid=200))
    assert rc == 1 and "user's terminal session" in err, (parent, err)
    _no_code(tty, err, pre[1])
    assert lw.clist.read_text() == CHECKOUT


def _recorded(parent: str, pid: int = 300) -> list:
    """A leader under `python3` (fails the leader rule) and a login record's process `pid` on
    the device whose parent (250) is `parent`."""
    return _leader("python3") + [(250, 1, "??", parent), (pid, 250, DEV, "login")]


@pytest.mark.parametrize("parent", ["Terminal", "iTerm2", "sshd", "sshd-session",
                                    "/Applications/Ghostty.app/Contents/MacOS/ghostty"])
def test_r1_3_a_live_utmpx_entry_of_the_user_on_the_device_passes(lw, parent):
    """R11 D1: the record counts where its process's parent passes the leader rule."""
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty,
                      host=fake_host(procs=_recorded(parent), sid=200,
                                     utmp=[("tester", DEV, 300)]))
    assert rc == 0 and tty.asked == 1, (parent, err)


@pytest.mark.parametrize("parent", ["python3", "/usr/bin/python3", "node", "script", "agy",
                                    "tmux", "screen", "Code Helper (Plugin)", "launchd"])
def test_r11_a_utmpx_entry_whose_process_has_a_parent_the_rule_refuses_does_not_count(lw, parent):
    """`login -pf` in a pseudo-terminal an agent holds writes a real login record; its parent
    is the agent's script, so the record does not count and no code is shown."""
    tty = FakeTty()
    rc, pre, err = _try(lw, lw.clist, REMOVAL, tty=tty,
                        host=fake_host(procs=_recorded(parent), sid=200,
                                       utmp=[("tester", DEV, 300)]))
    assert rc == 1 and "user's terminal session" in err, (parent, err)
    _no_code(tty, err, pre[1])
    assert lw.clist.read_text() == CHECKOUT


def test_r11_a_utmpx_entry_whose_process_is_not_in_the_table_does_not_count(lw):
    tty = FakeTty()
    rc, pre, err = _try(lw, lw.clist, REMOVAL, tty=tty,
                        host=fake_host(procs=_recorded("Terminal"), sid=200,
                                       utmp=[("tester", DEV, 999)]))
    assert rc == 1 and "user's terminal session" in err, err
    _no_code(tty, err, pre[1])


def test_r11_a_tmux_servers_pane_refuses_with_no_code(lw):
    """A detached `tmux` server an agent starts: the pane's shell leads its session under the
    server, and no login record names the pane."""
    procs = [(140, 1, "??", "tmux"), (200, 140, DEV, "-zsh"), (201, 200, DEV, "agentik")]
    tty = FakeTty()
    rc, pre, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=fake_host(procs=procs, sid=200))
    assert rc == 1 and "user's terminal session" in err and "`tmux`" in err, err
    _no_code(tty, err, pre[1])
    assert lw.clist.read_text() == CHECKOUT


@pytest.mark.parametrize("where", ["leader", "record"])
def test_r11_sshd_session_is_accepted_beside_sshd(lw, where):
    """OpenSSH 9.8 splits the per-connection process out as `sshd-session`."""
    host = (fake_host(procs=_leader("sshd-session"), sid=200) if where == "leader" else
            fake_host(procs=_recorded("sshd-session"), sid=200, utmp=[("tester", DEV, 300)]))
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=host)
    assert rc == 0 and tty.asked == 1, (where, err)


def test_r11_the_hosts_login_records_carry_their_process(lw):
    """The C library's records are read as (user, line, pid); read only, never written."""
    for e in gatesconfirm.utmp_entries():
        assert len(e) == 3 and isinstance(e[2], int) and e[2] > 0, e


@pytest.mark.parametrize("entry", [("someone", DEV, 300), ("tester", "ttys004", 300)])
def test_r1_3_a_utmpx_entry_of_another_user_or_device_does_not(lw, entry):
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty,
                      host=fake_host(procs=_recorded("Terminal"), sid=200, utmp=[entry]))
    assert rc == 1 and "user's terminal session" in err, err
    _no_code(tty, err)


def test_r1_3_a_leader_absent_from_the_table_refuses(lw):
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=fake_host(sid=999))
    assert rc == 1 and "user's terminal session" in err, err


# ---- R12 F1: a process is named by its executable's path, never by its argv[0] ---------------

PY = "/opt/homebrew/bin/python3.12"


def _refused(lw, host, says="user's terminal session"):
    tty = FakeTty()
    rc, pre, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=host)
    assert rc == 1 and says in err, err
    _no_code(tty, err, pre[1])
    assert lw.clist.read_text() == CHECKOUT
    return err


@pytest.mark.parametrize("name", ["login", "sshd", "sshd-session", "Terminal", "iTerm2",
                                  "/Applications/iTerm.app/Contents/MacOS/iTerm2", "ghostty"])
def test_r12_f1_a_leaders_parent_that_only_wears_an_accepted_name_refuses(lw, name):
    """The review's spoof: an interpreter started with argv[0] `login` (or a terminal's name),
    the pty's session leader under it; its executable is the interpreter's."""
    procs = [(140, 1, "??", "Terminal"), (150, 140, "??", name), (200, 150, DEV, "-zsh"),
             (201, 200, DEV, "agentik")]
    err = _refused(lw, fake_host(procs=procs, sid=200, exe={150: PY}))
    assert "`python3.12`" in err, err


def test_r12_f1_a_login_records_parent_that_only_wears_a_name_does_not_count(lw):
    host = fake_host(procs=_recorded("Terminal"), sid=200, utmp=[("tester", DEV, 300)],
                     exe={250: PY})
    _refused(lw, host)


@pytest.mark.parametrize("path", [f"{HOME}/Applications/Terminal.app/Contents/MacOS/Terminal",
                                  "/tmp/x/Ghostty.app/Contents/MacOS/ghostty", "/tmp/login",
                                  "/usr/local/sbin/sshd", "/opt/homebrew/bin/login"])
def test_r12_f1_an_accepted_name_at_another_path_refuses(lw, path):
    """Only the fixed system paths of `login`, `sshd` and `sshd-session`, and a terminal
    application's own executable, pass."""
    _refused(lw, fake_host(procs=_leader(path), sid=200))


def test_r12_f1_a_parent_whose_executable_the_platform_does_not_give_refuses(lw):
    """A permission error, or a process that has ended: the check cannot name it, so it refuses."""
    err = _refused(lw, fake_host(procs=_leader("Terminal"), sid=200, exe={150: None}))
    assert "cannot be read" in err, err
    _refused(lw, fake_host(procs=_recorded("Terminal"), sid=200, utmp=[("tester", DEV, 300)],
                           exe={250: None}))


def _iterm(server_parent: str = "/Applications/iTerm.app/Contents/MacOS/iTerm2",
           server: str = "iTermServer-3.7.10") -> list:
    """iTerm2, its server (under the user's home), the session leader `login` under the server."""
    return [(130, 1, "??", server_parent), (140, 130, "??", server), (200, 140, DEV, "login"),
            (201, 200, DEV, "-zsh")]


def test_r12_f1_iterm2s_server_passes_under_iterm2(lw):
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=fake_host(procs=_iterm(), sid=200))
    assert rc == 0 and tty.asked == 1, err


@pytest.mark.parametrize("parent", ["launchd", "python3", "agy", "/tmp/iTerm2"])
def test_r12_f1_iterm2s_server_whose_parent_does_not_pass_refuses(lw, parent):
    """The server sits under the user's home, where any process of the user can put a file of
    that name, so it passes only where its own parent passes."""
    _refused(lw, fake_host(procs=_iterm(parent), sid=200))


@pytest.mark.parametrize("server", ["/tmp/iTermServer-3.7.10",
                                    f"{HOME}/iTermServer-3.7.10"])
def test_r12_f1_iterm2s_server_outside_its_folder_refuses(lw, server):
    _refused(lw, fake_host(procs=_iterm(server=server), sid=200))


@pytest.mark.parametrize("exe", ["/opt/x/agy", f"{HOME}/.local/share/claude/versions/2.1.9",
                                 "/usr/local/bin/claude", "/opt/x/Antigravity"])
def test_r12_f1_an_agent_on_the_device_is_named_by_its_executable(lw, exe):
    """Check (2): an agent whose argv[0] says `zsh` is still the agent; a versioned install
    (`claude/versions/<v>`) is named by its folder."""
    table = fake_host()["procs"]() + [(300, 1, DEV, "zsh")]
    _refused(lw, fake_host(procs=table, exe={300: exe}), says="attached to")


def test_r12_f1_a_process_on_the_device_whose_executable_is_not_given_refuses(lw):
    table = fake_host()["procs"]() + [(300, 101, DEV, "zsh")]
    err = _refused(lw, fake_host(procs=table, exe={300: None}), says="cannot be read")
    assert "300" in err, err


def test_r12_f1_the_hosts_lookup_names_the_executable_not_argv0(lw):
    """The review's reproduction on this host's own process table: an interpreter started with
    argv[0] `login`; the lookup the check uses gives the interpreter's executable."""
    import subprocess
    import sys
    p = subprocess.Popen(["login", "-c", "import time; time.sleep(60)"],
                         executable=sys.executable, stdin=subprocess.DEVNULL)
    try:
        real = gatesconfirm.HOST.get("exe")
        procs = [(140, 1, "??", "Terminal"), (p.pid, 140, "??", "login"),
                 (200, p.pid, DEV, "-zsh"), (201, 200, DEV, "agentik")]
        host = fake_host(procs=procs, sid=200)
        if real is not None:
            fake = host["exe"]
            host["exe"] = lambda pid: real(pid) if pid == p.pid else fake(pid)
            path = real(p.pid)
            assert path and path not in gatesconfirm.LOGIN_EXES, path
        _refused(lw, host)
    finally:
        p.kill()
        p.wait()


# ---- R12 F2: `login` or `sshd` counts only where its own parent passes ------------------------

def test_r12_f2_the_reviews_setsid_and_new_pty_under_login_under_an_agent_refuses(lw):
    """The review's `login1`: an agent's script runs `/usr/bin/login -pf <user> <python>` in a
    pty it holds; login's child calls `setsid()`, opens a new pty and makes it its controlling
    terminal, so the new session's leader has the real `login` as its parent."""
    procs = [(10, 1, "??", "python3"), (20, 10, "ttys002", "login"),
             (30, 20, DEV, "-python"), (31, 30, DEV, "agentik")]
    err = _refused(lw, fake_host(procs=procs, sid=30))
    assert "`login`" in err, err


@pytest.mark.parametrize("parent", ["launchd", "python3", "node", "script", "agy", "tmux",
                                    "/opt/homebrew/bin/login"])
def test_r12_f2_a_leader_under_login_whose_parent_does_not_pass_refuses(lw, parent):
    procs = [(10, 1, "??", parent), (20, 10, "??", "login"), (30, 20, DEV, "-zsh")]
    _refused(lw, fake_host(procs=procs, sid=30))


def test_r12_f2_a_leader_under_login_directly_under_process_1_refuses(lw):
    _refused(lw, fake_host(procs=_leader("login"), sid=200))


@pytest.mark.parametrize("chain", [["Terminal"], ["Terminal", "login"],
                                   ["/Applications/iTerm.app/Contents/MacOS/iTerm2",
                                    "iTermServer-3.7.10"]])
def test_r12_f2_a_leader_under_login_whose_parent_passes_passes(lw, chain):
    procs, ppid = [], 1
    for i, name in enumerate(chain):
        procs.append((10 + i, ppid, "??", name))
        ppid = 10 + i
    procs += [(20, ppid, "??", "login"), (30, 20, DEV, "-zsh")]
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=fake_host(procs=procs, sid=30))
    assert rc == 0 and tty.asked == 1, (chain, err)


def _ssh(listener_uid: int = 0, listener_parent: str | None = None) -> tuple:
    """The listener `sshd`, its privileged `sshd-session` (root), the user's `sshd-session`,
    the shell leading the session; the listener's parent is process 1, or `listener_parent`."""
    procs = [(5, 1, "??", listener_parent)] if listener_parent else []
    procs += [(40, 5 if listener_parent else 1, "??", "sshd"), (41, 40, "??", "sshd-session"),
              (42, 41, "??", "sshd-session"), (43, 42, DEV, "-zsh")]
    return procs, {40: listener_uid, 41: listener_uid, 42: 501}


def test_r12_f2_a_session_under_the_systems_sshd_passes(lw):
    procs, uid = _ssh()
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=fake_host(procs=procs, sid=43, uid=uid))
    assert rc == 0 and tty.asked == 1, err


@pytest.mark.parametrize("parent", [None, "python3", "agy"])
def test_r12_f2_an_sshd_the_user_runs_refuses(lw, parent):
    """An agent can run `/usr/sbin/sshd` as the user on a port of its own, under its script or
    double-forked under process 1; only the system's listener (root, under process 1) roots a
    chain of `sshd` and `sshd-session`."""
    procs, uid = _ssh(listener_uid=501, listener_parent=parent)
    _refused(lw, fake_host(procs=procs, sid=43, uid=uid))


def test_r12_f2_a_root_sshd_under_another_parent_refuses(lw):
    procs, uid = _ssh(listener_parent="python3")
    _refused(lw, fake_host(procs=procs, sid=43, uid=uid))


def test_r12_f2_an_sshd_whose_user_the_platform_does_not_give_refuses(lw):
    procs, uid = _ssh()
    _refused(lw, fake_host(procs=procs, sid=43, uid={**uid, 40: None}))


def test_r12_f2_a_login_record_under_login_under_an_agent_does_not_count(lw):
    procs = _leader("python3") + [(240, 1, "??", "python3"), (250, 240, "??", "login"),
                                  (300, 250, DEV, "login")]
    _refused(lw, fake_host(procs=procs, sid=200, utmp=[("tester", DEV, 300)]))


# ---- R12 F3: check (2) reads an agent an interpreter hosts, as check (1) does -----------------

NODE = "/opt/homebrew/Cellar/node/22.1.0/bin/node"


@pytest.mark.parametrize("args,exe", [
    ("node /opt/x/lib/node_modules/agy/bin/agy", NODE),
    ("node --no-warnings /opt/x/bin/agy --serve", NODE),
    ("/usr/local/bin/node /opt/x/bin/claude", NODE),
    ("zsh /opt/x/bin/auggie", NODE),
    ("python3 /opt/x/antigravity", "/usr/bin/python3"),
    ("python3.12 -m claude", PY),
    ("bun /opt/x/agy", "/opt/homebrew/bin/bun")])
def test_r12_f3_an_agent_an_interpreter_hosts_on_the_device_refuses(lw, args, exe):
    """The review's table: `(777, 1, ttys042, node)` on the device, `node .../agy` its line."""
    table = fake_host()["procs"]() + [(777, 1, DEV, args)]
    err = _refused(lw, fake_host(procs=table, exe={777: exe}), says="attached to")
    assert "777" in err, err


def test_r12_f3_an_interpreter_hosting_another_script_on_the_device_passes(lw):
    table = fake_host()["procs"]() + [(777, 101, DEV, "node /opt/x/build.js --name claude")]
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=fake_host(procs=table, exe={777: NODE}))
    assert rc == 0 and tty.asked == 1, err


def test_r12_f3_checks_1_and_2_read_a_hosted_agent_by_one_rule():
    for words in (["node", "/opt/x/agy"], ["node", "--no-warnings", "/opt/x/agy"],
                  ["python3", "-m", "claude"]):
        assert gatesconfirm.hosted(words) in gatesconfirm.AGENTS, words
    assert gatesconfirm.hosted(["zsh", "/opt/x/agy"]) is None


# ---- R13: a `login` session leader passes only where `login`'s own parent passes ---------------

def _login_under(chain: list, uid: dict | None = None):
    """A session led by `login` (pid 200) on the device, under the processes of `chain` (the
    first under process 1), its shell `-zsh` under it."""
    procs, ppid = [], 1
    for i, name in enumerate(chain):
        procs.append((10 + i, ppid, "??", name))
        ppid = 10 + i
    procs += [(200, ppid, DEV, "login"), (201, 200, DEV, "-zsh")]
    return fake_host(procs=procs, sid=200, uid=uid)


@pytest.mark.parametrize("chain,exe", [
    ([], None), (["python3"], None), (["/usr/bin/python3"], None), (["node"], None),
    (["script"], None), (["/usr/bin/script"], None), (["agy"], None), (["claude"], None),
    (["zsh"], {10: f"{HOME}/.local/share/claude/versions/2.1.9"}),
    (["Terminal", "python3"], None), (["Terminal", "agy"], None)])
def test_r13_a_login_leader_whose_parent_is_process_1_an_interpreter_or_an_agent_refuses(
        lw, chain, exe):
    """The owner's words: never `PID 1` or an interpreter/agent; refused before any code."""
    host = _login_under(chain)
    if exe:
        host = fake_host(procs=host["procs"](), sid=200, exe=exe)
    _refused(lw, host)


def test_r13_process_1_never_passes_whatever_its_executable(lw):
    procs = [(1, 0, "??", "Terminal"), (200, 1, DEV, "login"), (201, 200, DEV, "-zsh")]
    _refused(lw, fake_host(procs=procs, sid=200))


@pytest.mark.parametrize("chain,uid", [
    (["Terminal"], None), (["/Applications/iTerm.app/Contents/MacOS/iTerm2"], None),
    (["/Applications/iTerm.app/Contents/MacOS/iTerm2", "iTermServer-3.7.10"], None),
    (["ghostty"], None), (["/Applications/WezTerm.app/Contents/MacOS/wezterm-gui"], None),
    (["sshd"], None), (["sshd", "sshd-session"], None),
    (["sshd", "sshd-session", "sshd-session"], {12: 501})])
def test_r13_a_login_leader_under_a_terminal_application_or_sshd_passes(lw, chain, uid):
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=_login_under(chain, uid))
    assert rc == 0 and tty.asked == 1, (chain, err)


def test_r1_the_three_checks_run_in_order_and_each_refusal_prints_no_code(lw):
    order = []
    host = fake_host()
    for k in ("device", "procs", "utmp", "sid"):
        f = host[k]
        host[k] = (lambda f, k: lambda *a: (order.append(k), f(*a))[1])(f, k)
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=host)
    assert rc == 0, err
    assert order.index("device") < order.index("procs")
    assert CODE.search(tty.said)


# ---- R7: which writes ask -----------------------------------------------------------------------

def test_r7_a_gated_file_that_is_no_list_is_refused_on_the_hash_alone(lw):
    t = lw.repo / "CLAUDE.md"
    t.write_text("one\n")
    rc, pre, err = _try(lw, t, "one\ntwo\n")        # adding text too: no list, so it asks
    assert rc == 1 and "no terminal" in err and "nothing written" in err, err
    assert "\nasks: the file is gated and is no list" in pre[1]
    assert t.read_text() == "one\n"


def test_r7_a_gated_file_that_is_no_list_is_written_on_the_owners_code(lw):
    t = lw.repo / "docs" / "a.md"
    t.parent.mkdir()
    t.write_text("one\n")
    tty = FakeTty()
    rc, _, err = _try(lw, t, "one\ntwo\n", tty=tty)
    assert rc == 0 and tty.asked == 1, err
    assert str(t).encode() in tty.said and t.read_text() == "one\ntwo\n"


def test_r7_a_gated_file_that_is_no_list_is_refused_to_an_agent(lw):
    t = lw.repo / "CLAUDE.md"
    t.write_text("one\n")
    rc, _, err = _try(lw, t, "two\n", env=dict(lw.env, AGENTIK_ROLE="builder"), tty=_no_ask)
    assert rc == 1 and "AGENTIK_ROLE" in err, err


def test_r7_an_add_only_list_write_takes_the_hash_alone_even_from_an_agent(lw):
    env = dict(lw.env, CLAUDECODE="1", AGENTIK_ROLE="builder")
    rc, pre, err = _try(lw, lw.clist, CHECKOUT + "SPEC.md\n", env=env,
                        ancestors=lambda: ["claude"], tty=_no_ask)
    assert rc == 0, err
    assert pre[1].splitlines()[-1] == "asks: nothing; the draft only adds to the list"  # R2
    assert lw.clist.read_text() == CHECKOUT + "SPEC.md\n"


def test_r7_a_list_write_that_keeps_the_file_but_drops_a_head_pattern_asks(lw):
    lw.clist.write_text("CLAUDE.md\n")               # the file already lacks HEAD's docs/**
    rc, pre, err = _try(lw, lw.clist, "CLAUDE.md\nSPEC.md\n", tty=_no_tty)
    assert rc == 1 and "`docs/**`" in err, err
    assert "removes: docs/**" in pre[1]


# ---- eg4 R1 to R3: the cap ---------------------------------------------------------------------

def _padded(body: str, size: int) -> str:
    return body + "#" * (size - len(body) - 1) + "\n"


def test_eg4_r1_a_list_past_the_cap_shrunk_to_its_patterns_asks_naming_cap_and_size(lw):
    big = _padded(CHECKOUT, 70006)
    lw.clist.write_text(big)
    rc, pre, err = _try(lw, lw.clist, CHECKOUT, tty=_no_tty)
    asks = [r for r in pre[1].splitlines() if r.startswith("asks: ")]
    assert asks and "70006 B" in asks[0] and str(ig.LIST_CAP) in asks[0], pre[1]
    assert rc == 1 and "no terminal" in err and "70006" in err, err
    assert lw.clist.read_text() == big


def test_eg4_r1_the_bound_at_the_cap_and_one_byte_past_it(lw):
    at = _padded(CHECKOUT, ig.LIST_CAP)
    lw.clist.write_text(at)
    assert len(lw.clist.read_bytes()) == ig.LIST_CAP
    rc, pre, err = _try(lw, lw.clist, CHECKOUT, tty=_no_ask)
    assert rc == 0 and "asks: nothing" in pre[1], err        # at the cap: its lines are read
    past = _padded(CHECKOUT, ig.LIST_CAP + 1)
    lw.clist.write_text(past)
    rc, pre, err = _try(lw, lw.clist, CHECKOUT, tty=_no_tty)
    assert rc == 1 and f"{ig.LIST_CAP + 1} B" in pre[1], pre[1]
    assert lw.clist.read_text() == past


def test_eg4_r1_a_tracked_list_whose_head_copy_is_past_the_cap(lw):
    lw.clist.write_text(_padded(CHECKOUT, 70006))
    _git(lw.repo, "commit", "-q", "-am", "padded")
    lw.clist.write_text(CHECKOUT)
    rc, pre, err = _try(lw, lw.clist, CHECKOUT + "SPEC.md\n", tty=_no_tty)
    assert rc == 1 and "70006" in err and "HEAD" in err, err
    assert "70006 B" in [r for r in pre[1].splitlines() if r.startswith("asks: ")][0]
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, CHECKOUT + "SPEC.md\n", tty=tty)
    assert rc == 0 and tty.asked == 1, err


def test_eg4_r2_a_draft_past_the_cap_is_refused_over_a_list_under_and_past_it(lw):
    for current in (CHECKOUT, _padded(CHECKOUT, 70006)):
        lw.clist.write_text(current)
        rc, pre, err = _try(lw, lw.clist, _padded(CHECKOUT, ig.LIST_CAP + 1), tty=_no_ask)
        assert rc == 1 and "past the lists' cap" in err and "nothing written" in err, err
        assert lw.clist.read_text() == current


def test_eg4_r3_under_to_under_is_as_before(lw):
    rc, pre, err = _try(lw, lw.clist, CHECKOUT + "x.md\n", tty=_no_ask)
    assert rc == 0 and "asks: nothing; the draft only adds to the list" in pre[1], err


def test_eg4_the_cap_is_the_readers_one_constant():
    assert gatesconfirm.LIST_CAP is ig.LIST_CAP
    from claude_session import mainlist  # noqa: F401 - main's copy is judged by ig.LIST_CAP
    assert "LIST_CAP" not in vars(mainlist)


# ---- R21 (review 2 N1): a login record counts only where its process sits on the judged device --

@pytest.mark.parametrize("tty_of_300", ["ttys001", "??", "-"])
def test_r21_a_record_naming_the_device_whose_process_sits_elsewhere_does_not_count(lw, tty_of_300):
    """The review's case: a record names ttys009, its process 300 is on ttys001 under Terminal;
    the leader's own parent fails, so nothing else vouches for the device."""
    procs = _leader("python3") + [(250, 1, "??", "Terminal"), (300, 250, tty_of_300, "login")]
    _refused(lw, fake_host(procs=procs, sid=200, utmp=[("tester", DEV, 300)]))


def test_r21_the_same_record_whose_process_sits_on_the_device_counts(lw):
    procs = _leader("python3") + [(250, 1, "??", "Terminal"), (300, 250, f"/dev/{DEV}", "login")]
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty,
                      host=fake_host(procs=procs, sid=200, utmp=[("tester", DEV, 300)]))
    assert rc == 0 and tty.asked == 1, err


# ---- R22 (review 2 N2): an agent an interpreter hosts, behind the interpreter's own options ----

BEHIND = ["node -r /opt/x/pre.js /opt/x/bin/agy", "node --require /opt/x/pre.js /opt/x/bin/agy",
          "node -r /opt/x/pre.js --no-warnings /opt/x/claude --serve",
          "node --import /opt/x/a.mjs -r /opt/x/b.js /opt/x/auggie",
          "python3 -X dev /opt/x/antigravity", "python3 -W ignore -m claude",
          "bun --preload /opt/x/p.ts /opt/x/agy"]


@pytest.mark.parametrize("args", BEHIND)
def test_r22_check_2_reads_a_hosted_agent_behind_an_option_that_takes_a_value(lw, args):
    """The review's case: `node -r <file> <path>/agy` on the device, as `node <path>/agy`."""
    exe = PY if args.startswith("python3") else NODE
    table = fake_host()["procs"]() + [(777, 1, DEV, args)]
    err = _refused(lw, fake_host(procs=table, exe={777: exe}), says="attached to")
    assert "777" in err, err


def test_r22_check_1_reads_it_by_the_same_rule():
    for args in BEHIND:
        assert gatesconfirm.hosted(args.split()) in gatesconfirm.AGENTS, args
    # the script's own words, after the first word no option precedes, are not the interpreter's
    assert gatesconfirm.hosted("node -r /opt/x/pre.js /opt/x/build.js --name claude".split()) \
        is None
    assert gatesconfirm.hosted("node /opt/x/build.js /opt/x/agy".split()) is None


# ---- R25 (review 3 H1, H2): where an option or a lone `-` stands before the script ------------

STDIN = ["node - /opt/x/agy", "python3 - /opt/x/claude"]


@pytest.mark.parametrize("args", STDIN)
def test_r25_h2_check_2_reads_the_words_after_a_lone_dash(lw, args):
    """A lone `-` stands as an option does: the words after it are read, as at `02c35e03c`."""
    exe = PY if args.startswith("python3") else NODE
    table = fake_host()["procs"]() + [(777, 1, DEV, args)]
    err = _refused(lw, fake_host(procs=table, exe={777: exe}), says="attached to")
    assert "777" in err, err


def test_r25_h2_check_1_reads_them_by_the_same_rule():
    for args in STDIN:
        assert gatesconfirm.hosted(args.split()) in gatesconfirm.AGENTS, args


def test_r25_h1_an_option_before_the_script_has_the_scripts_next_word_read(lw):
    """H1 stands as built: the reader cannot tell an option's value from the script, so it
    refuses where it cannot decide (R12 F4)."""
    args = "node --no-warnings /opt/x/build.js claude"
    assert gatesconfirm.hosted(args.split()) == "claude"
    table = fake_host()["procs"]() + [(777, 1, DEV, args)]
    err = _refused(lw, fake_host(procs=table, exe={777: NODE}), says="attached to")
    assert "777" in err, err


def test_r25_no_option_before_the_script_reads_the_script_alone(lw):
    args = "node /opt/x/build.js --name claude"
    assert gatesconfirm.hosted(args.split()) is None
    table = fake_host()["procs"]() + [(777, 101, DEV, args)]
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=fake_host(procs=table, exe={777: NODE}))
    assert rc == 0 and tty.asked == 1, err


# ---- R27 (review 4 B1): after `--`, every later word is read -----------------------------------

DASHDASH = ["node -- - /opt/x/agy", "node -- /opt/x/build.js /opt/x/agy"]


@pytest.mark.parametrize("args", DASHDASH)
def test_r27_check_2_reads_every_word_after_dashdash(lw, args):
    """B1: `node -- - <path>/agy` was refused at `02c35e03c` and passed at `2ca555c83`."""
    table = fake_host()["procs"]() + [(777, 1, DEV, args)]
    err = _refused(lw, fake_host(procs=table, exe={777: NODE}), says="attached to")
    assert "777" in err, err


def test_r27_check_1_reads_them_by_the_same_rule():
    for args in DASHDASH:
        assert gatesconfirm.hosted(args.split()) == "agy", args


def test_r27_dashdash_and_a_script_with_no_agents_name_passes(lw):
    args = "node -- /opt/x/build.js --name x"
    assert gatesconfirm.hosted(args.split()) is None
    table = fake_host()["procs"]() + [(777, 101, DEV, args)]
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=fake_host(procs=table, exe={777: NODE}))
    assert rc == 0 and tty.asked == 1, err


# ---- R23 (review 2 N3): on macOS the terminal applications are R13's four and no other --------

def test_r23_the_macos_terminal_applications_are_r13s_four():
    mac = {p for p in gatesconfirm.TERMINAL_EXES if not p.startswith("/usr/")}
    assert mac == {"/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal",
                   "/Applications/iTerm.app/Contents/MacOS/iTerm2",
                   "/Applications/Ghostty.app/Contents/MacOS/ghostty",
                   "/Applications/WezTerm.app/Contents/MacOS/wezterm-gui"}
    assert gatesconfirm.ITERM_SERVERS == "Library/Application Support/iTerm2"   # its server


@pytest.mark.parametrize("parent", ["kitty", "/Applications/Alacritty.app/Contents/MacOS/alacritty",
                                    "/Applications/Warp.app/Contents/MacOS/stable",
                                    "/Applications/Rio.app/Contents/MacOS/rio"])
@pytest.mark.parametrize("where", ["leader", "login", "record"])
def test_r23_a_session_under_a_terminal_r13_does_not_name_refuses_with_no_code(lw, parent, where):
    host = (fake_host(procs=_leader(parent), sid=200) if where == "leader" else
            _login_under([parent]) if where == "login" else
            fake_host(procs=_recorded(parent), sid=200, utmp=[("tester", DEV, 300)]))
    _refused(lw, host)
