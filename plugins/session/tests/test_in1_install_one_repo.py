"""Row in1-install-one-repo: `--install` in a repository of components. Main's head holds a root
`.claude-plugin/marketplace.json` whose plugins sit in folders of the repository, and a
`components.tsv`; each component folder has its own `plugin/` and Makefile. The install reads
each component (R1), updates a plugin whose installed version is behind (R2), runs a component's
`make install` as a gate job where its plugin step ran or its launcher is absent or behind (R3),
session first, then the order of `components.tsv`, a red step stopping the run (R4); `--dry-run`
runs nothing (R5); the whole checkout's reads stay (R6); and no pass is printed on zero targets
(R7). Each case is land5-publish's made-up `crate` with land5b-install's stubs: a fake `claude`
and `ps` on its PATH, Claude Code's installed-plugins file under a made-up config folder, the
gate's queue under the temp state root and launchers under the temp HOME's `.local/bin`."""

import json
import os
import shutil
import time

import pytest

from claude_session import gate
from test_land5_publish import CHECK, Crate, line
from test_land5b_install import Box, _results, _stop

RULE = ('install:\n\t@echo {name} >> "$$STUB_TMP/make-log"; '
        'exit $${{INSTALL_EXIT_{name}:-0}}\n')


@pytest.fixture
def b(tmp_path):
    c = Crate(tmp_path.resolve())
    box = Box(c)
    yield box
    _stop(c)


def suite(b, parts, tsv=None, market=True, extra=None, pins=None):
    """Commit and push the components: `parts` is [(name, version, rule, launcher)]; `tsv` the
    names of components.tsv in order (None: the parts' order); `market` the marketplace file
    (True: one entry a part, at its folder's plugin/); `pins` {name: {pinned name: version}},
    each a plugin.json's `dependencies` (R35)."""
    files = dict(extra or {})
    for name, version, rule, launcher in parts:
        top = "plugins/%s/" % name
        if version is not None:
            doc = {"name": name, "version": version}
            if name in (pins or {}):
                doc["dependencies"] = pins[name]
            files[top + "plugin/.claude-plugin/plugin.json"] = json.dumps(doc) + "\n"
        files[top + "README.md"] = "a made-up component\n"
        if launcher:
            files[top + "plugin/bin/agentik-" + name] = "#!/bin/sh\n"
        if rule:
            files[top + "Makefile"] = CHECK + RULE.format(name=name)
    names = [p[0] for p in parts] if tsv is None else tsv
    files["components.tsv"] = "# name\tprefix\tsource\n" + "".join(
        "%s\tplugins/%s\tmade-up-%s\n" % (n, n, n) for n in names)
    if market is True:
        market = {"name": "acme", "owner": {"name": "acme-dev"},
                  "plugins": [{"name": p[0], "source": "./plugins/%s/plugin" % p[0]}
                              for p in parts if p[1] is not None]}
    if market is not None:
        files[".claude-plugin/marketplace.json"] = json.dumps(market, indent=2) + "\n"
    b.c.commit("the components", files)
    b.c.git(b.c.repo, "push", "-q", "origin", "main")


def ids(b, **versions):
    """The installed-plugins file: one user-scope entry `<name>@acme` a keyword."""
    b.installed({"%s@acme" % n: [{"scope": "user", "version": v, "installPath": "/x/" + n}]
                 for n, v in versions.items()})


def launcher(b, name, version):
    """A launcher under the temp HOME's prefix whose `--version` line holds `version`."""
    d = b.c.tmp / ".local" / "bin"
    d.mkdir(parents=True, exist_ok=True)
    path = d / ("agentik-" + name)
    path.write_text('#!/bin/sh\n[ "$1" = --version ] && echo "agentik-%s %s"\nexit 0\n'
                    % (name, version))
    os.chmod(str(path), 0o755)


def made(b):
    path = b.c.tmp / "make-log"
    return path.read_text().split() if path.exists() else []


def jobs(b):
    return [(os.path.basename(r["repo"]), r["exit"]) for r in _results(b.c)
            if r["command"] == ["make", "install"]]


def tail(b, out):
    """The install lines: what follows the publish line."""
    return out.splitlines()[1:]


# R8 / the defect: two components, one behind; main's code printed `nothing to install here`.

def test_in1_1_the_defect_a_component_behind_is_updated(b):
    suite(b, [("murmur", "1.0.1", False, False), ("spool", "1.0.1", False, False)])
    ids(b, murmur="1.0.0", spool="1.0.1")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, out) == (0, line(b.c, "ok %s, already pushed" % b.c.sha("main"))
                         + "install crate/murmur: ok murmur@acme 1.0.0 to 1.0.1\n"
                         + "install crate/spool: ok spool@acme 1.0.1, already installed\n"
                         + "install crate: ok, 2 components\n"), err
    assert b.ran() == ["claude plugin marketplace update acme", "claude plugin update murmur@acme"]
    assert jobs(b) == []


# R2: the marketplace is updated once, before the first plugin; an equal version runs nothing.

def test_in1_2_two_behind_update_the_marketplace_once(b):
    suite(b, [("murmur", "1.0.1", False, False), ("spool", "1.0.1", False, False)])
    ids(b, murmur="1.0.0", spool="0.9.0")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate/murmur: ok murmur@acme 1.0.0 to 1.0.1",
                                      "install crate/spool: ok spool@acme 0.9.0 to 1.0.1",
                                      "install crate: ok, 2 components"]), err
    assert b.ran() == ["claude plugin marketplace update acme", "claude plugin update murmur@acme",
                       "claude plugin update spool@acme"]


def test_in1_2_all_equal_runs_no_claude(b):
    suite(b, [("murmur", "1.0.1", False, False), ("spool", "1.0.1", False, False)])
    ids(b, murmur="1.0.1", spool="1.0.1")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate/murmur: ok murmur@acme 1.0.1, already installed",
                                      "install crate/spool: ok spool@acme 1.0.1, already installed",
                                      "install crate: ok, 2 components"]), err
    assert b.ran() == []


# R3: make install after a plugin step that ran; a launcher-only component by its launcher.

def test_in1_3_make_install_follows_the_plugin_step(b):
    suite(b, [("murmur", "1.0.1", True, True)])
    ids(b, murmur="1.0.0")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate/murmur: ok murmur@acme 1.0.0 to 1.0.1, make install",
                                      "install crate: ok, 1 components"]), err
    assert jobs(b) == [("murmur", 0)] and made(b) == ["murmur"]


@pytest.mark.parametrize("held,want", [(None, "ok, make install"), ("1.0.0", "ok, make install"),
                                       ("1.0.1", "ok agentik-spool 1.0.1, already installed")])
def test_in1_3_a_launcher_only_component(b, held, want):
    suite(b, [("spool", "1.0.1", True, True)])
    ids(b)
    if held:
        launcher(b, "spool", held)
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate/spool: " + want,
                                      "install crate: ok, 1 components"]), err
    assert jobs(b) == ([] if held == "1.0.1" else [("spool", 0)])
    assert b.ran() == []


def test_in1_3_an_equal_plugin_with_a_launcher_behind_runs_make_install(b):
    suite(b, [("murmur", "1.0.1", True, True)])
    ids(b, murmur="1.0.1")
    launcher(b, "murmur", "1.0.0")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)[0]) == (
        0, "install crate/murmur: ok murmur@acme 1.0.1, already installed, make install"), err
    assert jobs(b) == [("murmur", 0)] and b.ran() == []


UNSOUND = {"uv": "install:\n\tuv tool install .\n\t@echo {name} >> \"$$STUB_TMP/make-log\"\n",
           "claude": "CLAUDE ?= claude\ninstall:\n\t@$(CLAUDE) plugin list >/dev/null\n"
                     "\t$(CLAUDE) plugin install {name}@acme\n"}


@pytest.mark.parametrize("how", sorted(UNSOUND))
def test_in1_3_a_rule_unsound_unattended_is_not_run(b, how):
    """observer's rule (`uv tool install` places its launcher), and a rule that runs Claude
    Code's own plugin commands: named, never run (R3)."""
    suite(b, [("observer", "1.0.1", False, False)],
          extra={"plugins/observer/Makefile": CHECK + UNSOUND[how].format(name="observer")})
    ids(b, observer="1.0.0")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, [
        "install crate/observer: ok observer@acme 1.0.0 to 1.0.1, make install not run here",
        "install crate: ok, 1 components"]), err
    assert ("uv tool install" if how == "uv" else "claude plugin") in err
    assert jobs(b) == [] and made(b) == []
    assert b.ran() == ["claude plugin marketplace update acme", "claude plugin update observer@acme"]


def test_in1_3_unsound_reads_the_install_recipe_alone():
    from claude_session import deliver
    assert deliver.unsound("install:\n\tuv tool install .\n")
    assert deliver.unsound("install: a\n\t@$(CLAUDE) plugin update x@y\n")
    assert deliver.unsound("check:\n\tuv tool install .\ninstall:\n\ttrue\n") is None
    assert deliver.unsound("install:\n\tplugin/bin/x install-cli --prefix p\n") is None


def test_in1_3_a_component_without_plugin_json_is_named_not_run(b):
    suite(b, [("murmur", "1.0.1", False, False), ("tools", None, True, False)])
    ids(b, murmur="1.0.1")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, [
        "install crate/murmur: ok murmur@acme 1.0.1, already installed",
        "install crate/tools: ok, make install not run here",
        "install crate: ok, 2 components"]), err
    assert jobs(b) == []


# R4: session first, then components.tsv's order; a red step stops the run.

def test_in1_4_session_first_then_the_table_s_order(b):
    suite(b, [(n, "1.0.1", True, True) for n in ("alpha", "session", "beta")])
    ids(b)
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate/session: ok, make install",
                                      "install crate/alpha: ok, make install",
                                      "install crate/beta: ok, make install",
                                      "install crate: ok, 3 components"]), err
    assert made(b) == ["session", "alpha", "beta"]


def test_in1_4_a_red_step_stops_the_run(b):
    suite(b, [(n, "1.0.1", True, True) for n in ("alpha", "session", "beta")])
    ids(b)
    rc, out, err = b.publish(str(b.c.repo), "--install", env={"INSTALL_EXIT_alpha": "3"})
    assert (rc, tail(b, out)) == (2, ["install crate/session: ok, make install",
                                      "install crate/alpha: red install exit 2",
                                      "install crate/beta: not run, crate/alpha is red",
                                      "install crate: red install exit 2"]), err
    assert made(b) == ["session", "alpha"]


def test_in1_4_a_red_plugin_update_stops_the_run(b):
    suite(b, [("murmur", "1.0.1", True, True), ("spool", "1.0.1", True, True)])
    ids(b, murmur="1.0.0", spool="1.0.0")
    rc, out, err = b.publish(str(b.c.repo), "--install", env={"CLAUDE_EXIT": "5"})
    assert (rc, tail(b, out)) == (5, ["install crate/murmur: red install exit 5",
                                      "install crate/spool: not run, crate/murmur is red",
                                      "install crate: red install exit 5"]), err
    assert b.ran() == ["claude plugin marketplace update acme"] and jobs(b) == []


# R5: --dry-run prints what each would run; no claude, nothing queued.

def test_in1_5_dry_run_would_run_and_runs_nothing(b):
    suite(b, [("murmur", "1.0.1", True, True), ("spool", "1.0.1", True, True)])
    ids(b, murmur="1.0.0", spool="1.0.0")
    refs = b.c.refs()
    rc, out, err = b.publish(str(b.c.repo), "--dry-run", "--install")
    assert (rc, tail(b, out)) == (0, [
        "install crate/murmur: would run claude plugin marketplace update acme; "
        "claude plugin update murmur@acme; make install",
        "install crate/spool: would run claude plugin update spool@acme; make install",
        "install crate: ok, 2 components, --dry-run"]), err
    assert b.ran() == [] and not gate.entries(b.c.root) and jobs(b) == []
    assert b.c.refs() == refs


# R6: the checks of the whole checkout are read once, before any component.

def test_in1_6_a_held_repo_runs_no_component(b):
    suite(b, [("murmur", "1.0.1", True, True)])
    ids(b, murmur="1.0.0")
    b.ps_text.write_text("4242 /usr/local/bin/relay run\n")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert rc == 1 and len(tail(b, out)) == 1, (out, err)
    assert tail(b, out)[0].startswith("install crate: held install: ")
    assert b.ran() == [] and jobs(b) == []


def test_in1_6_a_dirty_component_is_red_tree(b):
    suite(b, [("murmur", "1.0.1", True, True)])
    ids(b, murmur="1.0.0")
    (b.c.repo / "plugins" / "murmur" / "Makefile").write_text(CHECK + "install:\n\t@true\n")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (1, ["install crate: red tree exit 1"]), err
    assert "plugins/murmur/Makefile" in err and b.ran() == []


# R7: no pass on zero targets.

@pytest.mark.parametrize("market", [
    {"name": "acme", "plugins": [{"name": "ghost", "source": "./plugins/ghost/plugin"}]},
    {"name": "acme", "plugins": [{"name": "far", "source": "../elsewhere/plugin"},
                                 {"name": "hub", "source": {"source": "github", "repo": "a/b"}}]},
    {"name": "acme", "plugins": []}])
def test_in1_7_a_marketplace_with_no_plugin_found_is_red(b, market):
    suite(b, [], market=market)
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (1, ["install crate: red install exit 1"]), err
    assert "marketplace.json" in err and b.ran() == []


def test_in1_35_install_with_nothing_to_install_is_red(b):
    # R35 (c): R7's empty repository is red with `--install`, exit 1 with the reason; the
    # dry run still prints R7's line, exit 0.
    suite(b, [], tsv=["ghost"], market=None)
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (1, ["install crate: red install exit 1"]), err
    assert "nothing to install" in err and "--install" in err, err
    assert b.ran() == [] and made(b) == [] and jobs(b) == []
    rc, out, err = b.publish(str(b.c.repo), "--install", "--dry-run")
    assert (rc, tail(b, out)) == (0, ["install crate: ok, nothing to install here"]), err


# R1: a repository with a root plugin/ behaves as it does today.

def test_in1_1_a_root_plugin_is_today_s_one_line(b):
    b.plugin()
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate: ok murmur@acme 1.0.0 to 1.0.1"]), err


# Review 1's rulings (R10, R14 to R18), each from the review's reproduction where it has one.

def loose(b, files, market, rows=()):
    """Commit and push `files`, a components.tsv of `rows` [(name, folder)] and, where `market`
    is not None, that marketplace file."""
    files = dict(files)
    files["components.tsv"] = "# name\tprefix\tsource\n" + "".join(
        "%s\t%s\tmade-up\n" % row for row in rows)
    if market is not None:
        files[".claude-plugin/marketplace.json"] = json.dumps(market) + "\n"
    b.c.commit("the components", files)
    b.c.git(b.c.repo, "push", "-q", "origin", "main")


def pj(name, version):
    return json.dumps({"name": name, "version": version}) + "\n"


@pytest.mark.parametrize("last", ["", "/dist"])
def test_in1_14_a_source_folder_of_any_name_is_found(b, last):
    """B1: a source that does not end in `plugin` (the component folder itself, or `dist`)."""
    src = {n: "plugins/%s%s" % (n, last) for n in ("murmur", "spool")}
    loose(b, {src[n] + "/.claude-plugin/plugin.json": pj(n, "1.0.1") for n in src},
          {"name": "acme", "plugins": [{"name": n, "source": "./" + src[n]} for n in src]})
    ids(b, murmur="1.0.0", spool="1.0.0")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate/murmur: ok murmur@acme 1.0.0 to 1.0.1",
                                      "install crate/spool: ok spool@acme 1.0.0 to 1.0.1",
                                      "install crate: ok, 2 components"]), err
    assert b.ran() == ["claude plugin marketplace update acme", "claude plugin update murmur@acme",
                       "claude plugin update spool@acme"]


@pytest.mark.parametrize("held", ["murmur", "murmur-core"])
def test_in1_14_the_entry_s_name_or_plugin_json_s_finds_the_installed_id(b, held):
    """Note 4: the entry `murmur`, plugin.json `murmur-core`; either id installed and behind."""
    loose(b, {"plugins/core/plugin/.claude-plugin/plugin.json": pj("murmur-core", "1.0.1")},
          {"name": "acme", "plugins": [{"name": "murmur", "source": "./plugins/core/plugin"}]})
    ids(b, **{held: "1.0.0"})
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate/murmur: ok %s@acme 1.0.0 to 1.0.1" % held,
                                      "install crate: ok, 1 components"]), err
    assert b.ran() == ["claude plugin marketplace update acme",
                       "claude plugin update %s@acme" % held]


@pytest.mark.parametrize("own", [True, False])
def test_in1_15_an_id_of_another_marketplace_is_never_updated(b, own):
    """B2: `murmur@aaa-other` installed beside (or instead of) the repository's `murmur@acme`."""
    suite(b, [("murmur", "1.0.1", False, False)])
    got = {"murmur@aaa-other": [{"scope": "user", "version": "0.2.0", "installPath": "/x/b"}]}
    if own:
        got["murmur@acme"] = [{"scope": "user", "version": "1.0.0", "installPath": "/x/a"}]
    b.installed(got)
    rc, out, err = b.publish(str(b.c.repo), "--install")
    want = "ok murmur@acme 1.0.0 to 1.0.1" if own else "ok, not installed for this user"
    assert (rc, tail(b, out)) == (0 if own else 1, [      # nothing installed is red (R40)
        "install crate/murmur: " + want,
        "install crate: " + ("ok, 1 components" if own else "red install exit 1")]), err
    assert b.ran() == (["claude plugin marketplace update acme", "claude plugin update murmur@acme"]
                       if own else [])
    assert "murmur@aaa-other" in err


PLACES_THEN_FAILS = (
    'install:\n\t@mkdir -p "$$HOME/.local/bin"\n'
    '\t@printf \'#!/bin/sh\\necho agentik-{name} 1.0.1\\n\' > "$$HOME/.local/bin/agentik-{name}"\n'
    '\t@chmod 755 "$$HOME/.local/bin/agentik-{name}"\n'
    '\t@echo {name} >> "$$STUB_TMP/make-log"; exit $${{INSTALL_EXIT_{name}:-0}}\n')


@pytest.mark.parametrize("name,held,again,after", [
    ("murmur", "1.0.0", "ok murmur@acme 1.0.1, already installed, make install",
     "ok murmur@acme 1.0.1, already installed"),
    ("spool", None, "ok, make install", "ok agentik-spool 1.0.1, already installed")])
def test_in1_16_a_red_make_install_that_placed_the_launcher_runs_again(b, name, held, again,
                                                                         after):
    """B3: the rule writes the launcher at the new version, then fails; the next call runs it
    again (land5b F3), and a green one ends it."""
    suite(b, [(name, "1.0.1", False, True)],
          extra={"plugins/%s/Makefile" % name: CHECK + PLACES_THEN_FAILS.format(name=name)})
    ids(b, **({name: held} if held else {}))
    rc, out, err = b.publish(str(b.c.repo), "--install", env={"INSTALL_EXIT_" + name: "3"})
    assert (rc, tail(b, out)[0]) == (2, "install crate/%s: red install exit 2" % name), err
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)[0]) == (0, "install crate/%s: %s" % (name, again)), err
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)[0]) == (0, "install crate/%s: %s" % (name, after)), err
    assert jobs(b) == [(name, 2), (name, 0)]


def test_in1_17_a_plugin_json_through_a_link_out_names_nothing(b):
    """Note 1: `plugins/tools/plugin` a committed link to a folder outside the repository."""
    outside = b.c.tmp / "outside" / "plugin" / ".claude-plugin"
    outside.mkdir(parents=True)
    (outside / "plugin.json").write_text(pj("elsewhere", "9.9.9"))
    top = b.c.repo / "plugins" / "tools"
    top.mkdir(parents=True)
    os.symlink(str(b.c.tmp / "outside" / "plugin"), str(top / "plugin"))
    loose(b, {"plugins/tools/Makefile": CHECK + RULE.format(name="tools")}, None,
          [("tools", "plugins/tools")])
    ids(b, elsewhere="1.0.0")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (1, ["install crate/tools: ok, make install not run here",
                                      "install crate: red install exit 1"]), err     # R40
    assert b.ran() == [] and jobs(b) == []


def test_in1_18_a_marketplace_entry_absent_at_s_is_red(b):
    """Note 3: `ghost` installed and behind, its folder not at S, beside a found `murmur`."""
    loose(b, {"plugins/murmur/plugin/.claude-plugin/plugin.json": pj("murmur", "1.0.1")},
          {"name": "acme", "plugins": [{"name": "murmur", "source": "./plugins/murmur/plugin"},
                                       {"name": "ghost", "source": "./plugins/ghost/plugin"}]})
    ids(b, murmur="1.0.1", ghost="1.0.0")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (1, ["install crate: red install exit 1"]), err
    assert "ghost" in err and "marketplace.json" in err and b.ran() == []


@pytest.mark.parametrize("held,dry,want", [
    (None, False, ["ok, make install"] * 3),
    ("1.0.1", False, ["ok agentik-session 1.0.1, already installed",
                      "ok agentik-alpha 1.0.1, already installed", "ok, make install not run here"]),
    (None, True, ["would run make install"] * 3)])
def test_in1_10_commons_runs_last_where_a_launcher_step_ran(b, held, dry, want):
    """R10: commons, first in the table, places the suite's command: its `make install` runs
    last, a gate job, where any component's ran in the call, and not otherwise."""
    suite(b, [("commons", None, True, False), ("session", "1.0.1", True, True),
              ("alpha", "1.0.1", True, True)])
    ids(b)
    if held:
        launcher(b, "session", held)
        launcher(b, "alpha", held)
    rc, out, err = b.publish(str(b.c.repo), *(["--dry-run"] if dry else []), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate/session: " + want[0],
                                      "install crate/alpha: " + want[1],
                                      "install crate/commons: " + want[2],
                                      "install crate: ok, 3 components" + (", --dry-run" if dry
                                                                          else "")]), err
    assert made(b) == ([] if dry or held else ["session", "alpha", "commons"])
    assert b.ran() == []


# Review 2's rulings (R22 to R25), each from the review's reproduction.

def _newer(b, n, repo, command, code=0):
    """`n` results newer than every one the gate holds, of `command` in `repo`, as the gate
    writes them; the counter moves past them, so the next job is newer still."""
    g = gate.gate_dir(b.c.root)
    top = max(gate._counter(x) for x in os.listdir(str(g)) if gate.ID.match(x))
    for k in range(1, n + 1):
        gid = "20270101-000000-%d" % (top + k)
        (g / gid).mkdir()
        (g / gid / "result.json").write_text(json.dumps(
            {"id": gid, "repo": repo, "command": command, "exit": code,
             "ended": time.time()}) + "\n")
    (g / "counter").write_text("%d\n" % (top + n))


def _spool_red(b):
    """A launcher-only component whose rule places its launcher at 1.0.1, then exits 3."""
    suite(b, [("spool", "1.0.1", False, True)],
          extra={"plugins/spool/Makefile": CHECK + PLACES_THEN_FAILS.format(name="spool")})
    ids(b)
    rc, out, err = b.publish(str(b.c.repo), "--install", env={"INSTALL_EXIT_spool": "3"})
    assert (rc, tail(b, out)[0]) == (2, "install crate/spool: red install exit 2"), err


@pytest.mark.parametrize("after", ["200 newer", "199 newer", "a newer green check here",
                                   "not opened", "not parsed"])
def test_in1_22_a_red_make_install_is_read_from_every_result_kept(b, after):
    """B1 (A1, A1c, A3, A2b, D1): the red result past the newest 200, or there and unreadable,
    still runs the rule again; a newer green `make check` on the folder does not end it."""
    _spool_red(b)
    (path,) = list(gate.gate_dir(b.c.root).glob("*/result.json"))
    if after.endswith("newer"):
        _newer(b, int(after.split()[0]), "/made-up/elsewhere", ["make", "check"])
    elif after == "a newer green check here":
        _newer(b, 1, str(b.c.repo / "plugins" / "spool"), ["make", "check"])
    elif after == "not parsed":
        path.write_text(path.read_text()[:40])
    else:
        os.chmod(str(path), 0)
    try:
        rc, out, err = b.publish(str(b.c.repo), "--install")
    finally:
        os.chmod(str(path), 0o600)
    assert (rc, tail(b, out)) == (0, ["install crate/spool: ok, make install",
                                      "install crate: ok, 1 components"]), err
    assert made(b) == ["spool", "spool"]


def test_in1_22_no_result_kept_reads_the_launcher(b):
    """R22's bound (A4): where the gate keeps no `make install` result for the folder, the
    launcher's version line holds, as on main."""
    _spool_red(b)
    for path in gate.gate_dir(b.c.root).glob("*/result.json"):
        shutil.rmtree(str(path.parent))
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate/spool: ok agentik-spool 1.0.1, already "
                                      "installed", "install crate: ok, 1 components"]), err


def test_in1_23_commons_after_a_stopped_call(b):
    """B2: session's `make install` ran, then a later plugin update was red, so commons was not
    run; the next call runs it, since session's green result is newer than any of commons'."""
    suite(b, [("commons", None, True, False), ("session", "1.0.1", False, True),
              ("beta", "1.0.1", False, False)],
          extra={"plugins/session/Makefile": CHECK + PLACES_THEN_FAILS.format(name="session")})
    ids(b, beta="1.0.0")
    rc, out, err = b.publish(str(b.c.repo), "--install", env={"CLAUDE_EXIT": "5"})
    assert (rc, tail(b, out)[-2:]) == (5, ["install crate/commons: not run, crate/beta is red",
                                           "install crate: red install exit 5"]), err
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, [
        "install crate/session: ok agentik-session 1.0.1, already installed",
        "install crate/beta: ok beta@acme 1.0.0 to 1.0.1",
        "install crate/commons: ok, make install",
        "install crate: ok, 3 components"]), err
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)[-2:]) == (0, ["install crate/commons: ok, make install not run here",
                                           "install crate: ok, 3 components"]), err
    assert jobs(b) == [("session", 0), ("commons", 0)]


@pytest.mark.parametrize("link", ["plugin.json", "plugin"])
def test_in1_24_a_root_plugin_through_a_link_is_red(b, link):
    """B3 (C1, C2): in a repository with a root `plugin/`, `plugin.json` a committed link, or
    the `plugin` folder one, is red with the reason, never the zero-target pass."""
    if link == "plugin.json":
        b.c.put({"meta/plugin.json": pj("murmur", "1.0.1")})
        d = b.c.repo / "plugin" / ".claude-plugin"
        d.mkdir(parents=True)
        os.symlink("../../meta/plugin.json", str(d / "plugin.json"))
    else:
        b.c.put({"dist/.claude-plugin/plugin.json": pj("murmur", "1.0.1")})
        os.symlink("dist", str(b.c.repo / "plugin"))
    b.c.commit("the plugin through a link")
    b.c.git(b.c.repo, "push", "-q", "origin", "main")
    ids(b, murmur="1.0.0")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (1, ["install crate: red install exit 1"]), err
    assert "symbolic link" in err and b.ran() == []


def test_in1_25_two_sources_below_one_folder_are_two_plugins(b):
    """B4: `./plugins/murmur/plugin` and `./plugins/murmur`, each its own plugin.json."""
    loose(b, {"plugins/murmur/plugin/.claude-plugin/plugin.json": pj("murmur", "1.0.1"),
              "plugins/murmur/.claude-plugin/plugin.json": pj("spool", "1.0.1")},
          {"name": "acme", "plugins": [{"name": "murmur", "source": "./plugins/murmur/plugin"},
                                       {"name": "spool", "source": "./plugins/murmur"}]})
    ids(b, murmur="1.0.1", spool="1.0.0")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, [
        "install crate/murmur: ok murmur@acme 1.0.1, already installed",
        "install crate/spool: ok spool@acme 1.0.0 to 1.0.1",
        "install crate: ok, 2 components"]), err
    assert b.ran() == ["claude plugin marketplace update acme", "claude plugin update spool@acme"]


def test_in1_25_two_entries_on_one_source_are_red(b):
    """B4 (B2b): `murmur` and `murmur-lite` on one source; both are named, nothing runs."""
    loose(b, {"plugins/murmur/plugin/.claude-plugin/plugin.json": pj("murmur", "1.0.1")},
          {"name": "acme", "plugins": [{"name": "murmur", "source": "./plugins/murmur/plugin"},
                                       {"name": "murmur-lite",
                                        "source": "./plugins/murmur/plugin"}]})
    ids(b, **{"murmur": "1.0.1", "murmur-lite": "1.0.0"})
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (1, ["install crate: red install exit 1"]), err
    assert "murmur-lite" in err and "murmur " in err and b.ran() == []


def test_in1_25_two_plugins_of_one_folder_run_its_make_install_once(b):
    """R25, with R3: both plugins of `plugins/murmur` behind and its Makefile's rule; the
    folder's `make install` follows the first plugin step and is not run again for the second."""
    loose(b, {"plugins/murmur/plugin/.claude-plugin/plugin.json": pj("murmur", "1.0.1"),
              "plugins/murmur/.claude-plugin/plugin.json": pj("spool", "1.0.1"),
              "plugins/murmur/Makefile": CHECK + RULE.format(name="murmur")},
          {"name": "acme", "plugins": [{"name": "murmur", "source": "./plugins/murmur/plugin"},
                                       {"name": "spool", "source": "./plugins/murmur"}]},
          [("murmur", "plugins/murmur")])
    ids(b, murmur="1.0.0", spool="1.0.0")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, [
        "install crate/murmur: ok murmur@acme 1.0.0 to 1.0.1, make install",
        "install crate/spool: ok spool@acme 1.0.0 to 1.0.1",
        "install crate: ok, 2 components"]), err
    assert made(b) == ["murmur"] and jobs(b) == [("murmur", 0)]


# Review 3's rulings (R27, R28), each from the review's reproduction.

def test_in1_27_commons_with_two_plugins_keeps_its_role(b):
    """B1 (T12): the table names `plugins/commons` commons; its folder holds the plugins c-one
    and c-two. Commons' rule runs after session's make install (R10), once for the folder (R25),
    and the next call, with session's launcher placed, runs it no more (R23)."""
    loose(b, {"plugins/session/plugin/.claude-plugin/plugin.json": pj("session", "1.0.1"),
              "plugins/session/plugin/bin/agentik-session": "#!/bin/sh\n",
              "plugins/session/Makefile": CHECK + RULE.format(name="session"),
              "plugins/commons/plugin/.claude-plugin/plugin.json": pj("c-one", "1.0.1"),
              "plugins/commons/.claude-plugin/plugin.json": pj("c-two", "1.0.1"),
              "plugins/commons/Makefile": CHECK + RULE.format(name="commons")},
          {"name": "acme", "plugins": [{"name": "session", "source": "./plugins/session/plugin"},
                                       {"name": "c-one", "source": "./plugins/commons/plugin"},
                                       {"name": "c-two", "source": "./plugins/commons"}]},
          [("commons", "plugins/commons"), ("session", "plugins/session")])
    ids(b)
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate/session: ok, make install",
                                      "install crate/c-one: ok, make install",
                                      "install crate/c-two: ok, not installed for this user",
                                      "install crate: ok, 3 components"]), err
    assert made(b) == ["session", "commons"]
    launcher(b, "session", "1.0.1")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, [
        "install crate/session: ok agentik-session 1.0.1, already installed",
        "install crate/c-one: ok, make install not run here",
        "install crate/c-two: ok, make install not run here",
        "install crate: ok, 3 components"]), err
    assert made(b) == ["session", "commons"]


def test_in1_27_session_with_two_plugins_installs_first(b):
    """B1 (T14): the table names zeta, then session; session's folder holds s-one and s-two,
    which install first (R4), each under its entry's name (R25)."""
    loose(b, {"plugins/zeta/plugin/.claude-plugin/plugin.json": pj("zeta", "1.0.1"),
              "plugins/session/plugin/.claude-plugin/plugin.json": pj("s-one", "1.0.1"),
              "plugins/session/.claude-plugin/plugin.json": pj("s-two", "1.0.1")},
          {"name": "acme", "plugins": [{"name": "zeta", "source": "./plugins/zeta/plugin"},
                                       {"name": "s-one", "source": "./plugins/session/plugin"},
                                       {"name": "s-two", "source": "./plugins/session"}]},
          [("zeta", "plugins/zeta"), ("session", "plugins/session")])
    ids(b, **{"zeta": "1.0.0", "s-one": "1.0.0", "s-two": "1.0.0"})
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate/s-one: ok s-one@acme 1.0.0 to 1.0.1",
                                      "install crate/s-two: ok s-two@acme 1.0.0 to 1.0.1",
                                      "install crate/zeta: ok zeta@acme 1.0.0 to 1.0.1",
                                      "install crate: ok, 3 components"]), err
    assert b.ran() == ["claude plugin marketplace update acme", "claude plugin update s-one@acme",
                       "claude plugin update s-two@acme", "claude plugin update zeta@acme"]


def test_in1_28_a_root_plugin_link_beside_a_marketplace_file_is_not_read(b):
    """Review 3's note 1 (T10): a marketplace file names the component by its source folder, and
    a root `plugin` links to that folder; the link is not read and the component installs."""
    b.c.put({"plugins/murmur/plugin/.claude-plugin/plugin.json": pj("murmur", "1.0.1"),
             ".claude-plugin/marketplace.json": json.dumps({"name": "acme", "plugins": [
                 {"name": "murmur", "source": "./plugins/murmur/plugin"}]}) + "\n",
             "components.tsv": "# name\tprefix\tsource\nmurmur\tplugins/murmur\tmade-up\n"})
    os.symlink("plugins/murmur/plugin", str(b.c.repo / "plugin"))
    b.c.commit("components, and a root plugin link to one of them")
    b.c.git(b.c.repo, "push", "-q", "origin", "main")
    ids(b, murmur="1.0.0")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate/murmur: ok murmur@acme 1.0.0 to 1.0.1",
                                      "install crate: ok, 1 components"]), err
    assert b.ran() == ["claude plugin marketplace update acme", "claude plugin update murmur@acme"]


# Review 4's rulings (R30, R31), each from the review's reproduction.

def _through_a_link(b, case):
    """Commit and push a marketplace `acme` whose one entry `murmur` (1.0.1) is read through a
    link at S; `murmur@acme` is installed at 1.0.0."""
    files = {"meta/plugin.json": pj("murmur", "1.0.1"),
             "dist/.claude-plugin/plugin.json": pj("murmur", "1.0.1")}
    source = "./plugin"
    if case in ("json", "dry", "rule"):     # review 4's B1: a real root plugin/, its json a link
        d = b.c.repo / "plugin" / ".claude-plugin"
        d.mkdir(parents=True)
        os.symlink("../../meta/plugin.json", str(d / "plugin.json"))
        files["plugin/README.md"] = "the root plugin\n"
        if case == "rule":
            files["Makefile"] = CHECK + RULE.format(name="root")
    elif case == "root":                    # review 4's note 2, B3: the root plugin a link
        os.symlink("dist", str(b.c.repo / "plugin"))
    else:                                   # a component's plugin.json, or its folder, a link
        source = "./plugins/murmur/plugin"
        files["components.tsv"] = "# name\tprefix\tsource\nmurmur\tplugins/murmur\tmade-up\n"
        d = b.c.repo / "plugins" / "murmur"
        if case == "entry json":
            (d / "plugin" / ".claude-plugin").mkdir(parents=True)
            os.symlink("../../../../meta/plugin.json",
                       str(d / "plugin" / ".claude-plugin" / "plugin.json"))
        else:
            d.mkdir(parents=True)
            os.symlink("../../dist", str(d / "plugin"))
    files[".claude-plugin/marketplace.json"] = json.dumps({"name": "acme", "plugins": [
        {"name": "murmur", "source": source}]}) + "\n"
    b.c.commit("murmur read through a link", files)
    b.c.git(b.c.repo, "push", "-q", "origin", "main")
    ids(b, murmur="1.0.0")


@pytest.mark.parametrize("case", ["json", "dry", "rule", "root", "entry json", "entry folder"])
def test_in1_30_a_marketplace_entry_read_through_a_link_is_red(b, case):
    """B1 (`test_r4_d.py`, `test_r4_b.py` b5 and b7): a marketplace entry whose source is the
    root `plugin`, or whose plugin.json S holds as a link or below a linked folder, is R24's red,
    with `--dry-run` and beside a root install rule too; never `ok, not installed for this
    user`, and R28's note that the marketplace file names the plugins is not printed."""
    _through_a_link(b, case)
    rc, out, err = b.publish(str(b.c.repo), "--install", *(["--dry-run"] if case == "dry" else []))
    assert (rc, tail(b, out)) == (1, ["install crate: red install exit 1"]), err
    assert "is a symbolic link, so" in err and "not read through it" in err, err
    assert "names the plugins" not in err and b.ran() == [] and made(b) == [], err


@pytest.mark.parametrize("entry", ["commons", "xtra"])
def test_in1_31_a_folder_the_table_does_not_name_has_no_commons_role(b, entry):
    """B2 (A3, with C3 its control): the table names `commons` the folder `plugins/core` and
    `zeta`; the unlisted `plugins/extra` (a rule, its launcher absent) has an entry named
    `commons`, or `xtra`. Either name, it installs as any component, its make install runs (R3),
    and the table's commons runs last after it (R10)."""
    loose(b, {"plugins/core/plugin/.claude-plugin/plugin.json": pj("core", "1.0.1"),
              "plugins/core/Makefile": CHECK + RULE.format(name="core"),
              "plugins/extra/plugin/.claude-plugin/plugin.json": pj(entry, "1.0.1"),
              "plugins/extra/plugin/bin/agentik-extra": "#!/bin/sh\n",
              "plugins/extra/Makefile": CHECK + RULE.format(name="extra"),
              "plugins/zeta/plugin/.claude-plugin/plugin.json": pj("zeta", "1.0.1")},
          {"name": "acme", "plugins": [{"name": "core", "source": "./plugins/core/plugin"},
                                       {"name": entry, "source": "./plugins/extra/plugin"},
                                       {"name": "zeta", "source": "./plugins/zeta/plugin"}]},
          [("commons", "plugins/core"), ("zeta", "plugins/zeta")])
    ids(b, zeta="1.0.1")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate/zeta: ok zeta@acme 1.0.1, already installed",
                                      "install crate/%s: ok, make install" % entry,
                                      "install crate/commons: ok, make install",
                                      "install crate: ok, 3 components"]), err
    assert made(b) == ["extra", "core"]


def test_in1_31_a_folder_the_table_does_not_name_has_no_session_role(b):
    """B2 (A4): an entry named `session` in the unlisted `plugins/extra`, behind, installs after
    the table's zeta, not first."""
    loose(b, {"plugins/zeta/plugin/.claude-plugin/plugin.json": pj("zeta", "1.0.1"),
              "plugins/extra/plugin/.claude-plugin/plugin.json": pj("session", "1.0.1")},
          {"name": "acme", "plugins": [{"name": "zeta", "source": "./plugins/zeta/plugin"},
                                       {"name": "session", "source": "./plugins/extra/plugin"}]},
          [("zeta", "plugins/zeta")])
    ids(b, zeta="1.0.0", session="1.0.0")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate/zeta: ok zeta@acme 1.0.0 to 1.0.1",
                                      "install crate/session: ok session@acme 1.0.0 to 1.0.1",
                                      "install crate: ok, 2 components"]), err
    assert b.ran() == ["claude plugin marketplace update acme", "claude plugin update zeta@acme",
                       "claude plugin update session@acme"]


# R35: the order of the version pins. A component another pins installs before every component
# that pins it, whatever components.tsv says; among the rest, today's order. A pin is a name of
# plugin.json's `dependencies` at S, read from its blob as R17 reads plugin.json.

def test_in1_35_a_pinned_component_installs_before_the_one_that_pins_it(b):
    suite(b, [(n, "1.0.1", True, True) for n in ("alpha", "session", "core")],
          pins={"session": {"core": "1.0.1"}})
    ids(b)
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate/core: ok, make install",
                                      "install crate/session: ok, make install",
                                      "install crate/alpha: ok, make install",
                                      "install crate: ok, 3 components"]), err
    assert made(b) == ["core", "session", "alpha"]


def test_in1_35_a_pin_of_a_pin_installs_first_and_session_stays_first_otherwise(b):
    suite(b, [(n, "1.0.1", True, True) for n in ("alpha", "session", "beta", "gamma")],
          pins={"alpha": {"gamma": "1.0.1"}, "gamma": ["beta"]})
    ids(b)
    rc, out, err = b.publish(str(b.c.repo), "--install", "--dry-run")
    assert rc == 0 and [x.split(":")[0] for x in tail(b, out)] == [
        "install crate/session", "install crate/beta", "install crate/gamma",
        "install crate/alpha", "install crate"], (out, err)


def test_in1_35_a_pin_cycle_is_red_named_and_installs_nothing(b):
    suite(b, [(n, "1.0.1", True, True) for n in ("alpha", "session", "beta")],
          pins={"alpha": {"beta": "1.0.1"}, "beta": {"alpha": "1.0.1"}})
    ids(b, alpha="1.0.0", session="1.0.0", beta="1.0.0")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (1, ["install crate: red install exit 1"]), err
    assert "pin cycle" in err and "alpha" in err and "beta" in err, err
    assert b.ran() == [] and made(b) == [] and jobs(b) == []


# R36: no pin declared, as on the real repository: relay first, then session, then the table's
# order, commons last (R10); a declared pin still orders as R35 says.

def test_in1_36_the_real_layout_with_no_pin_installs_relay_first(b):
    plugs = [(n, "1.0.1", True, True) for n in ("session", "relay", "spec", "harness")]
    suite(b, [("commons", None, True, True), ("runner", None, True, True)] + plugs,
          tsv=["commons", "runner", "session", "relay", "spec", "harness"])
    ids(b)
    rc, out, err = b.publish(str(b.c.repo), "--install", "--dry-run")
    assert rc == 0 and [x.split(":")[0] for x in tail(b, out)] == [
        "install crate/relay", "install crate/session", "install crate/runner",
        "install crate/spec", "install crate/harness", "install crate/commons",
        "install crate"], (out, err)


# R39: a pin is read in every form the suite writes; any other entry, and a pin to itself, is
# named in a note, never dropped in silence.

def _order(b, out):
    return [x.split(":")[0].rpartition("/")[2] for x in tail(b, out)[:-1]]


def test_in1_39_a_pin_written_as_an_object_of_a_list_orders(b):
    suite(b, [(n, "1.0.1", True, True) for n in ("alpha", "session", "core")],
          pins={"session": [{"name": "core", "version": "^1.0", "marketplace": "acme"}]})
    ids(b)
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, _order(b, out)) == (0, ["core", "session", "alpha"]), (out, err)
    assert made(b) == ["core", "session", "alpha"]
    assert " pins " not in err, err


def test_in1_39_a_pin_cycle_in_the_object_form_is_red_and_installs_nothing(b):
    suite(b, [(n, "1.0.1", True, True) for n in ("alpha", "session", "beta")],
          pins={"alpha": [{"name": "beta", "version": "^1.0"}],
                "beta": [{"name": "alpha", "version": "^1.0"}]})
    ids(b, alpha="1.0.0", session="1.0.0", beta="1.0.0")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (1, ["install crate: red install exit 1"]), err
    assert "pin cycle, alpha pins beta pins alpha" in err, err
    assert b.ran() == [] and made(b) == [] and jobs(b) == []


@pytest.mark.parametrize("deps,named", [
    ("core", ["'core'"]),
    (7, ["7"]),
    ([7, {"version": "^1.0"}, ["core"], {"name": 3}],
     ["7", "{'version': '^1.0'}", "['core']", "{'name': 3}"]),
    (["core@acme"], ["'core@acme'"]),
    ([{"name": "core\ninstall crate: ok"}], ["'core\\ninstall crate: ok'"])])
def test_in1_39_an_entry_that_is_no_pin_is_named_in_a_note(b, deps, named):
    """A bare string, a number, an entry of no known form or a name of no component here: each
    is named on one line of stderr, orders nothing, and the rest installs."""
    suite(b, [(n, "1.0.1", True, True) for n in ("alpha", "session", "core")],
          pins={"session": deps})
    ids(b)
    rc, out, err = b.publish(str(b.c.repo), "--install", "--dry-run")
    assert (rc, _order(b, out)) == (0, ["session", "alpha", "core"]), (out, err)
    notes = [x for x in err.splitlines() if x.startswith("install-step: session pins ")]
    assert len(notes) == len(named), err
    for want, note in zip(named, notes):
        assert note.startswith("install-step: session pins %s, " % want), err


def test_in1_39_a_pin_to_itself_is_named_in_a_note(b):
    suite(b, [(n, "1.0.1", True, True) for n in ("alpha", "session")],
          pins={"alpha": {"alpha": "1.0.1"}})
    ids(b)
    rc, out, err = b.publish(str(b.c.repo), "--install", "--dry-run")
    assert (rc, _order(b, out)) == (0, ["session", "alpha"]), (out, err)
    assert "install-step: alpha pins itself" in err, err


# R40: R35's red holds for a repository of components: no component installed anything and none
# was found installed already.

@pytest.mark.parametrize("why", ["no id", "another marketplace", "project scope", "unsound rule",
                                 "nothing to compare"])
def test_in1_40_no_component_installed_is_red(b, why):
    rule = why == "nothing to compare"
    suite(b, [(n, "1.0.1", rule, False) for n in ("alpha", "beta")],
          extra={"plugins/%s/Makefile" % n: CHECK + UNSOUND["uv"].format(name=n)
                 for n in ("alpha", "beta")} if why == "unsound rule" else None)
    scope, at = "project" if why == "project scope" else "user", "acme"
    if why == "another marketplace":
        at = "other"
    b.installed({"%s@%s" % (n, at): [{"scope": scope, "version": "1.0.0", "installPath": "/x/" + n}]
                 for n in ("alpha", "beta")} if why in ("another marketplace", "project scope")
                else {})
    said = ("ok, make install not run here" if why in ("unsound rule", "nothing to compare")
            else "ok, not installed for this user")
    lines = ["install crate/alpha: " + said, "install crate/beta: " + said]
    rc, out, err = b.publish(str(b.c.repo), "--install", "--dry-run")
    assert (rc, tail(b, out)) == (0, lines + ["install crate: ok, 2 components, --dry-run"]), err
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (1, lines + ["install crate: red install exit 1"]), err
    assert "--install installed no component of" in err, err
    assert b.ran() == [] and made(b) == [] and jobs(b) == []


@pytest.mark.parametrize("by", ["plugin", "launcher"])
def test_in1_40_every_component_already_at_its_version_is_ok(b, by):
    suite(b, [(n, "1.0.1", by == "launcher", by == "launcher") for n in ("alpha", "beta")])
    ids(b, **({"alpha": "1.0.1", "beta": "1.0.1"} if by == "plugin" else {}))
    if by == "launcher":
        launcher(b, "alpha", "1.0.1")
        launcher(b, "beta", "1.0.1")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert rc == 0 and tail(b, out)[-1] == "install crate: ok, 2 components", (out, err)
    assert all(x.endswith(" 1.0.1, already installed") for x in tail(b, out)[:-1]), out
    assert b.ran() == [] and made(b) == [] and jobs(b) == []


# R43: what is in place counts as installed, whichever branch skips its `make install`.

def _by_hand(b, name, code=0):
    """One more `make install` result on the component's folder, as a gate job run by hand ends."""
    first = gate.gate_dir(b.c.root) / "20270101-000000-1"
    if not first.parent.exists():
        first.mkdir(parents=True)
    _newer(b, 1, str(b.c.repo / "plugins" / name), ["make", "install"], code)


SKIPPED = "ok, make install not run here"


def test_in1_43_commons_after_a_green_by_hand_is_ok_again(b):
    """a1: tools has a rule and nothing to compare, and its make install ran green by hand; the
    first call runs commons' after it, and the second finds commons in place."""
    suite(b, [("tools", None, True, False), ("commons", None, True, False)], market=None)
    ids(b)
    _by_hand(b, "tools")
    for said in ("ok, make install", SKIPPED):
        rc, out, err = b.publish(str(b.c.repo), "--install")
        assert (rc, tail(b, out)) == (0, ["install crate/tools: " + SKIPPED,
                                          "install crate/commons: " + said,
                                          "install crate: ok, 2 components"]), err
    assert made(b) == ["commons"] and b.ran() == []


def test_in1_43_commons_in_place_after_a_plugin_is_uninstalled(b):
    """a2: alpha is updated and made, commons is red; alpha's plugin is then uninstalled. The
    next call runs commons', and the same call again finds commons in place."""
    suite(b, [("alpha", "1.0.1", True, False), ("commons", None, True, False)])
    ids(b, alpha="1.0.0")
    rc, out, err = b.publish(str(b.c.repo), "--install", env={"INSTALL_EXIT_commons": "3"})
    assert (rc, tail(b, out)[-2:]) == (2, ["install crate/commons: red install exit 2",
                                           "install crate: red install exit 2"]), err
    ids(b)
    for said in ("ok, make install", SKIPPED):
        rc, out, err = b.publish(str(b.c.repo), "--install")
        assert (rc, tail(b, out)) == (0, ["install crate/alpha: " + SKIPPED,
                                          "install crate/commons: " + said,
                                          "install crate: ok, 2 components"]), err
    assert made(b) == ["alpha", "commons", "commons"]


def test_in1_43_commons_alone_that_never_ran_is_red(b):
    """a4: no make install of commons' is kept, so nothing says it is in place (R40)."""
    suite(b, [("commons", None, True, False)], market=None)
    ids(b)
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (1, ["install crate/commons: " + SKIPPED,
                                      "install crate: red install exit 1"]), err
    assert "--install installed no component of" in err and made(b) == [], err


@pytest.mark.parametrize("case", ["at the version", "another version", "red by hand"])
def test_in1_43_a_launcher_under_a_rule_not_run_here(b, case):
    """a5: a rule this verb does not run, no installed id, and a launcher. At plugin.json's
    version it is in place; at another it is not, nor after a red `make install` (R16)."""
    suite(b, [("observer", "1.0.1", False, True)],
          extra={"plugins/observer/Makefile": CHECK + UNSOUND["uv"].format(name="observer")})
    ids(b)
    launcher(b, "observer", "1.0.0" if case == "another version" else "1.0.1")
    if case == "red by hand":
        _by_hand(b, "observer", 2)
    rc, out, err = b.publish(str(b.c.repo), "--install")
    last = "ok, 1 components" if case == "at the version" else "red install exit 1"
    assert (rc, tail(b, out)) == (int(case != "at the version"), [
        "install crate/observer: " + SKIPPED, "install crate: " + last]), err
    assert made(b) == [] and jobs(b) == ([("observer", 2)] if case == "red by hand" else [])
    assert b.ran() == []


# R41: R10 holds over R35 for commons: last whatever pins it, in the call that installs.

@pytest.mark.parametrize("back", [False, True])
def test_in1_41_commons_stays_last_whatever_pins_it(b, back):
    """`back`: commons pins relay too, which its last place already holds, so it is no cycle."""
    pins = {"relay": {"commons": "1.0.1"}}
    if back:
        pins["commons"] = {"relay": "1.0.1"}
    suite(b, [("commons", "1.0.1" if back else None, True, False), ("relay", "1.0.1", True, True),
              ("alpha", "1.0.1", True, True)], pins=pins)
    ids(b)
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert (rc, tail(b, out)) == (0, ["install crate/relay: ok, make install",
                                      "install crate/alpha: ok, make install",
                                      "install crate/commons: ok, make install",
                                      "install crate: ok, 3 components"]), err
    assert made(b) == ["relay", "alpha", "commons"]
    assert "install-step: relay pins commons, whose make install runs last" in err, err

# The published suite. No other bin directories can supply a suite command.

def published(b, names=("observer",), market="agentik", version="0.11.2", commons=False):
    parts = [(n, version, False, n not in ("observer", "relay")) for n in names]
    folders = [(n, "plugins/" + n) for n in names]
    extra = {"plugins/observer/Makefile": UNSOUND["uv"].format(name="observer"),
             "plugins/observer/pyproject.toml": '[project]\nname = "agentik-observer"\n'
             'version = "%s"\n[project.scripts]\nagentik-observer = "observer.cli:main"\n' % version}
    if commons:
        folders.append(("commons", "packages/commons"))
        extra.update({"packages/commons/Makefile": RULE.format(name="commons"),
                      "packages/commons/bin/agentik": "#!/bin/sh\nVERSION=0.8.0\n"})
    if "relay" in names:
        extra["plugins/relay/plugin/bin/agentik-relay-serve"] = "#!/bin/sh\n"
    suite(b, parts, extra=extra, market={"name": market, "plugins": [
        {"name": n, "source": "./plugins/%s/plugin" % n} for n in names]})
    b.c.commit("published command sources", {"components.tsv": "".join(
        "%s\t%s\tagentik-%s\n" % (n, folder, n) for n, folder in folders)})
    b.c.git(b.c.repo, "push", "-q", "origin", "main")
    b.env.update(PATH=":".join([str(b.c.tmp / n) for n in ("stubs", "rec", ".local/bin")]
                               + ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]),
                 STUB_NEW=version, PREFIX=str(b.c.tmp / ".local"))
    b.installed({})


def command(b, name="observer", version="0.11.2", folder="stubs", body=None, code=0, **fields):
    exe = b.c.tmp / folder / ("agentik-" + name)
    exe.parent.mkdir(parents=True, exist_ok=True)
    doc = {"schema": "agentik.describe/1", "ok": True, "tool": name, "version": version,
           "plugin": name + "@agentik", "summary": "Test", "repo": "example/demo",
           "needs": [], "verbs": [], "reads": []}
    doc.update(fields)
    if body is None:
        body = "echo '%s'\nexit %s\n" % (json.dumps(doc), code)
    exe.write_text('#!/bin/sh\n[ "$1" = --version ] && { echo "tool %s"; exit 0; }\n'
                   'echo "$PWD $*" >> "$STUB_TMP/asked"\n[ "$*" = "describe --json" ] || exit 2\n'
                   'echo private-output >&2\n%s' % (version, body))
    exe.chmod(0o755)
    return exe


@pytest.mark.parametrize("plugin", [None, "0.11.2", "0.11.1"])
def test_published_observer_command_independent_of_id_and_previous_success(b, plugin):
    names = ("consult", "observer", "spec") if plugin == "0.11.1" else ("observer",)
    published(b, names)
    if plugin is None:
        b.c.git(b.c.repo, "tag", "observer-final")
        b.c.commit("import", {"import.lock": "observer\tplugins/observer\t%s\n" % b.c.sha("main"),
                              "DECISIONS.md": "---\nformat: 2\n---\n", "decisions/log.jsonl": "{}\n"})
        b.c.git(b.c.repo, "push", "-q", "origin", "main")
    if plugin:
        b.installed({n + "@agentik": [{"scope": "user", "version": plugin if n == "observer"
                                       else "0.11.2"}] for n in names})
    command(b, version="0.11.1")
    command(b, folder=".local/bin")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert rc == 1 and "install crate/observer: red install exit 1" in out, (out, err)
    assert "agentik-observer" in err and "PATH" in err and "0.11.2" in err
    assert "private-output" not in err and "uv tool install" in err
    assert jobs(b) == made(b) == []
    if plugin is None:
        assert "no-plugin-entry: observer@agentik" in err
    if len(names) > 1:
        assert "install crate/consult: ok" in out and "install crate/spec: not run" in out
        assert b.ran() == ["claude plugin marketplace update agentik",
                           "claude plugin update observer@agentik"]
    else:
        assert b.ran() == []


def test_published_push_stands_and_retry_verifies_command(b):
    from test_land5b_install import proven
    published(b)
    b.installed({"observer@agentik": [{"scope": "user", "version": "0.11.2"}]})
    command(b, version="0.11.1")
    _, head = proven(b)
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert b.c.bare_main() == head and "pushed to origin" in out
    assert rc == 1 and "red install exit 1" in out, err
    command(b, version="0.12.0")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert rc == 0 and "already pushed" in out and "make install not run here" in out, err
    assert (b.c.tmp / "asked").read_text().splitlines() == ["/ describe --json"] * 2
    assert not jobs(b) and not b.ran()


def test_published_dry_plain_and_post_land(b, capfd, monkeypatch):
    from claude_session import publish
    published(b)
    b.installed({"observer@agentik": [{"version": "0.11.2"}]})
    command(b, version="0.11.1")
    repo = str(b.c.repo)
    assert b.publish(repo, "--install", "--dry-run")[0] == b.publish(repo)[0] == 0
    assert not (b.c.tmp / "asked").exists()
    env = {**b.c.env, **b.env}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert publish.after_land(repo, b.c.root, install=True, env=env) == 1
    assert "install crate/observer: red install exit 1" in capfd.readouterr().out
    assert not jobs(b) and not b.ran()


@pytest.mark.parametrize("fields", [
    {"schema": "agentik.describe/2"}, {"tool": "other"}, {"ok": 1}, {"ok": False},
    {"version": "private-output"}, {"version": 123}, {"version": "2.0.0-alpha.9"},
    {"body": "echo private-output"}, {"code": 3}, {"reads": [{}]}, {"needs": False},
    {"body": "sleep 5"}, {"body": "printf '%1048577s' x"}])
def test_published_bad_description(b, fields):
    published(b, ("session",), version="2.0.0-alpha.10")
    b.installed({"session@agentik": [{"version": "2.0.0-alpha.10"}]})
    command(b, "session", **{"version": "2.0.0-alpha.10", **fields})
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert rc == 1 and "install crate/session: red install exit 1" in out, (out, err)
    assert "agentik-session" in err and "private-output" not in err + out


@pytest.mark.parametrize("market", ["agentik", "other"])
def test_published_absent_optional_and_foreign_commands(b, market):
    published(b, market=market)
    b.installed({"observer@" + market: [{"version": "0.11.2"}]})
    if market == "other":
        command(b, version="0.11.1")
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert rc == 0 and "already installed" in out, err
    assert not (b.c.tmp / "asked").exists()


def test_published_current_command_cannot_mask_failed_plugin_update(b):
    published(b)
    b.installed({"observer@agentik": [{"version": "0.11.0"}]})
    command(b)
    rc, out, err = b.publish(str(b.c.repo), "--install", env={"STUB_NEW": "0.11.1"})
    assert rc == 1 and "install crate/observer: red install exit 1" in out, err
    assert "observer@agentik" in err and "0.11.2" in err


def test_published_relay_uses_public_binary_and_commons_uses_own_version(b):
    published(b, ("relay", "harness"), commons=True)
    b.installed({"relay@agentik": [{"version": "0.11.2"}]})
    command(b, "relay")
    command(b, "harness")
    door = b.c.tmp / "stubs" / "agentik"
    door.write_text("#!/bin/sh\nVERSION=0.7.9\n")
    door.chmod(0o755)
    rc, out, err = b.publish(str(b.c.repo), "--install")
    assert rc == 1 and "install crate/commons: red install exit 1" in out, err
    assert "0.8.0" in err and len((b.c.tmp / "asked").read_text().splitlines()) == 2
    door.write_text("#!/bin/sh\nVERSION=0.8.0\n")
    assert b.publish(str(b.c.repo), "--install")[0] == 0
    command(b, "relay", version="0.11.1")
    assert "install crate/relay: red install exit 1" in b.publish(str(b.c.repo), "--install")[1]


@pytest.mark.parametrize("state", ["missing", "inert", "checkout", "current", "release"])
def test_published_verify_after_make_and_avoid_checkout(b, monkeypatch, state):
    from claude_session import deliver
    published(b, ("session",), version="2.0.0-alpha.10")
    env = {**b.c.env, **b.env}
    repo = str(b.c.repo)
    s = b.c.commit("installer", {"plugins/session/Makefile": RULE.format(name="session")})
    comp = deliver.components(repo, s)[0]
    invoked = []

    def make(*args):
        invoked.append(args)
        if state != "missing":
            path = command(b, "session", "2.0.0" if state == "release" else "2.0.0-alpha.10",
                           folder="crate" if state == "checkout" else ".local/bin")
            if state == "inert":
                path.chmod(0o644)
            if state == "checkout":
                link = b.c.tmp / ".local" / "bin" / path.name
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(path)
                env["PATH"] = repo + ":" + env["PATH"]

    monkeypatch.setattr(deliver, "_make_install", make)
    _, rc = deliver.each(repo, "crate", s, [comp], b.c.root, env, False)
    assert len(invoked) == 1
    assert rc == (0 if state in ("current", "release") else 1)
    assert (b.c.tmp / "asked").exists() == (rc == 0)


@pytest.mark.parametrize("current_helper", [False, True])
@pytest.mark.parametrize("layout", [
    "defaults", "prefix", "split", "default_missing", "missing", "stale", "shadow"])
def test_relay_install_destinations(b, monkeypatch, capsys, current_helper, layout):
    """The Python helper selects the recipe. The public binary has a separate destination."""
    from claude_session import deliver
    repo, home = str(b.c.repo), b.c.tmp
    s = b.c.commit("two destinations", {
        "plugins/relay/Makefile": RULE.format(name="relay"),
        "plugins/relay/plugin/bin/agentik-relay-serve": "",
        "plugins/relay/plugin/.claude-plugin/plugin.json": '{"name":"relay","version":"1.2.3"}',
        "components.tsv": "relay\tplugins/relay\tagentik-relay\n",
        deliver.MARKET: json.dumps({"name": "agentik", "plugins": [
            {"name": "relay", "source": "./plugins/relay/plugin"}]})})
    found = deliver.components(repo, s)
    env = {"HOME": str(home)}
    prefix, bindir = home / ".local", home / ".local" / "bin"
    if layout != "defaults":
        prefix = home / "python"
        env["PREFIX"] = str(prefix)
    if layout not in ("defaults", "prefix", "default_missing"):
        bindir = home / "public"
        env["BINDIR"] = str(bindir)
    helper = prefix / "bin" / "agentik-relay-serve"
    binary = bindir / "agentik-relay"
    missing = layout in ("missing", "default_missing")
    winner = prefix / "bin" / binary.name if missing or layout in ("stale", "shadow") else binary
    env["PATH"] = os.pathsep.join([str(winner.parent), str(bindir)])

    def marker(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o755)

    def placed():
        marker(helper)
        if not missing:
            marker(binary)

    if current_helper:
        placed()
    if winner != binary:
        marker(winner)
    made, reads = [], []

    def make(*args):
        made.append(args[0])
        placed()

    def answer(repo, path, args, env, wall):
        reads.append((path, args))
        if path == str(helper):
            return b"agentik-relay-serve 1.2.3\n"
        stale = ((layout == "stale" and path == str(binary))
                 or (layout == "shadow" and path == str(winner)))
        return json.dumps({"schema": "agentik.describe/1", "ok": True, "tool": "relay",
                           "version": "1.2.2" if stale else "1.2.3", "plugin": "relay@agentik",
                           "summary": "Test", "repo": "example/demo",
                           "needs": [], "verbs": [], "reads": []}).encode()

    monkeypatch.setattr(deliver, "_make_install", make)
    monkeypatch.setattr(deliver, "_answer", answer)
    selection = [(str(helper), ["--version"])] if current_helper else []
    assert deliver.each(repo, "crate", s, found, b.c.root, env, True)[1] == 0
    assert not made and reads == selection
    reads.clear()
    capsys.readouterr()
    code = deliver.each(repo, "crate", s, found, b.c.root, env, False)[1]
    err = capsys.readouterr().err
    assert made == ([] if current_helper else [str(b.c.repo / "plugins" / "relay")])
    assert code == int(missing or layout in ("stale", "shadow")), err
    expected = [] if missing else [binary]
    if layout == "shadow":
        expected.append(winner)
    assert reads == selection + [(str(p), ["describe", "--json"]) for p in expected]
    if code:
        assert "agentik-relay" in err and ("on PATH" if layout == "shadow" else "BINDIR") in err
    if layout == "default_missing":
        assert "$HOME/.local/bin" in err
