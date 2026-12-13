"""Row sw11d-session-window: wish-list rows n641, n642 and n643 of agentik-session.

n641 `models.pick`: the effective configured model (the first), when it has the 1M marker and
names the session's family, goes before an unmarked session model, as a declared one does
(sw1 W1); a marked one further down moves nothing, and every pick with no configured marked
model stays as it was. n642: no test file keeps its own copy of the window table; the
shipped one is read. n643 `admission.api_spend` takes the state folder as the Mod's `apiSpend`
does: `<state>/live/<session>` with at most one trailing slash, anything else is None.
"""
import ast
import itertools
import re
import warnings
from pathlib import Path

import pytest

from claude_session import admission, models
from claude_session.yamlsubset import load as yaml_load

ROOT = Path(__file__).resolve().parents[1]
SHIPPED = yaml_load((ROOT / "plugin" / "lib" / "claude_session" / "profiles.yaml").read_text())["models"]
ONE_M, K200 = 1000000, 200000


def _main_pick(table, observed=None, session=None, declared=None, configured=()):
    """models.pick at the pin (348c985b) with no engine reading, kept here as the reference."""
    first = [("session", session), ("declared", declared)]
    if (models.marked(declared) and not models.marked(session)
            and models.family(declared, table) is not None
            and models.family(session, table) == models.family(declared, table)):
        first.reverse()
    candidates = first + [("configured", c) for c in configured or ()]
    fam = models.family(observed, table)
    if fam is not None:
        if models.marked(observed) or models._one_window(fam, table):
            return models.window_of(observed, table), f"model:{observed}"
        for src, m in candidates:
            if models.family(m, table) == fam:
                return models.window_of(m, table), f"{src}:{m}"
        return table[fam], f"model:{observed}"
    for src, m in candidates:
        w = models.window_of(m, table)
        if w is not None:
            return w, f"{src}:{m}"
    return models.DEFAULT_WINDOW, "default"


# ---- n641 ------------------------------------------------------------------------------

@pytest.mark.parametrize("observed", [None, "claude-sonnet-4-6"])
def test_n641_a_configured_1m_goes_before_an_unmarked_session_model(observed):
    got = models.pick(SHIPPED, observed, "claude-sonnet-4-6", "opus[1m]", ["sonnet[1m]"])
    assert got == (ONE_M, "configured:sonnet[1m]")
    assert models.guessed(got[1], SHIPPED) is False


def test_n641_only_the_effective_configured_model_moves():
    """A configured model ahead of the marked one overrides it (`ANTHROPIC_MODEL` before the
    local, shared and user settings), so only `configured[0]` goes before the session."""
    got = models.pick(SHIPPED, None, "claude-sonnet-4-6", None, ["sonnet[1m]", "haiku", "opus"])
    assert got == (ONE_M, "configured:sonnet[1m]")


@pytest.mark.parametrize("session,configured", [
    # review 1 F1: ANTHROPIC_MODEL=claude-opus-5-5 over a user settings `opus[1m]`
    ("claude-opus-5-5", ["claude-opus-5-5", "opus[1m]"]),
    # settings.local.json `opus` over a user `opus[1m]`
    ("claude-opus-5-5", ["opus", "opus[1m]"]),
    # ANTHROPIC_MODEL=sonnet before `opus[1m]`
    ("claude-opus-5-5", ["sonnet", "opus[1m]"]),
    ("claude-sonnet-4-6", ["haiku[1m]", "opus", "sonnet[1m]"]),
])
def test_n641_a_marked_model_further_down_moves_nothing(session, configured):
    """With no model read yet, and with the session's own unmarked model read: 200k, held."""
    for observed in (None, session):
        args = (SHIPPED, observed, session, None, configured)
        got = models.pick(*args)
        assert got == _main_pick(*args), args
        assert got[0] == K200, args


@pytest.mark.parametrize("session,declared,want", [
    ("claude-sonnet-4-6[1m]", "opus[1m]", (ONE_M, "session:claude-sonnet-4-6[1m]")),
    ("claude-sonnet-4-6", "sonnet", (K200, "session:claude-sonnet-4-6")),
    ("claude-sonnet-4-6", "sonnet[1m]", (ONE_M, "declared:sonnet[1m]")),
    ("claude-opus-5-5", None, (K200, "session:claude-opus-5-5")),
    (None, "opus", (K200, "declared:opus")),
])
def test_n641_these_keep_main_s_pick(session, declared, want):
    """A marked session, a declared model of the session's family, a configured model of
    another family, no session: the configured `sonnet[1m]` moves nothing."""
    args = (SHIPPED, None, session, declared, ["sonnet[1m]"])
    assert models.pick(*args) == _main_pick(*args) == want


POOL = [None, "claude-opus-5-5", "claude-opus-5-5[1m]", "claude-sonnet-4-6", "sonnet[1m]",
        "haiku", "claude-fable-5-2", "local/default"]
CONF = [(), ("opus",), ("sonnet",), ("claude-haiku-5-5", "opus"), ("local/default",)]


def test_n641_every_pick_with_no_configured_1m_is_main_s():
    n = 0
    for observed, session, declared in itertools.product(POOL, repeat=3):
        for conf in CONF:
            args = (SHIPPED, observed, session, declared, list(conf))
            assert models.pick(*args) == _main_pick(*args), args
            n += 1
    assert n == len(POOL) ** 3 * len(CONF)


# ---- n642 ------------------------------------------------------------------------------

def _window_tables(path: Path) -> list:
    """Dict literals in a test file that map a table's family to a window-sized int."""
    out = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)     # another file's escapes are its own
        warnings.simplefilter("ignore", DeprecationWarning)   # the same under 3.9
        tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict) or not node.keys or None in node.keys:
            continue
        keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
        vals = [v.value for v in node.values if isinstance(v, ast.Constant)]
        if (len(keys) == len(node.keys) and len(vals) == len(node.values)
                and any(str(k).replace("-1m", "") in SHIPPED for k in keys)
                and all(isinstance(v, int) and v >= 32000 for v in vals)):
            out.append(f"{path.name}:{node.lineno}")
    return out


def test_n642_no_test_file_keeps_its_own_window_table():
    """test_models.TABLE is the one literal, pinned to the shipped table by sw1's F2 test."""
    found = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        if path.name != "test_models.py":
            found += _window_tables(path)
    assert found == []


def test_n642_the_pinned_literal_is_the_shipped_table():
    from test_models import TABLE
    assert TABLE == SHIPPED
    assert len(_window_tables(ROOT / "tests" / "test_models.py")) == 1     # the scan sees it


# ---- n643 ------------------------------------------------------------------------------

MOD_STATE = re.compile(r"^(\/.*)\/live\/[^/]+\/?$")      # session.ts apiSpend's regex


def _spend_at(tmp_path) -> Path:
    state = tmp_path / "api"
    (state / "live" / "sess").mkdir(parents=True)
    (state / "spend.json").write_text('{"schema": 1}')
    (state / "live" / "spend.json").write_text('{"wrong": 1}')
    (tmp_path / "spend.json").write_text('{"wrong": 2}')
    return state


@pytest.mark.parametrize("tail", ["live/sess", "live/sess/"])
def test_n643_a_trailing_slash_reads_the_state_folder(tmp_path, tail):
    state = _spend_at(tmp_path)
    assert admission.api_spend(f"{state}/{tail}") == '{"schema": 1}'


@pytest.mark.parametrize("tail", ["other/sess", "live/sess//", "live", "live/", "sess"])
def test_n643_a_path_not_under_live_is_none(tmp_path, tail):
    state = _spend_at(tmp_path)
    (state / "other" / "sess").mkdir(parents=True)
    assert admission.api_spend(f"{state}/{tail}") is None


@pytest.mark.parametrize("live", ["/s/live/sess", "/s/live/sess/", "/s/other/sess", "//live/sess",
                                  "/live/sess", "s/live/sess", "/s/live/sess//", "/s/live/a/live/b",
                                  "/s/live/sess\n", "/s/li\nve/live/sess"])
def test_n643_the_state_is_the_mod_s(live, monkeypatch):
    seen = []
    monkeypatch.setattr(admission.os, "open", lambda p, *a: seen.append(p) or (_ for _ in ()).throw(OSError()))
    assert admission.api_spend(live) is None
    m = MOD_STATE.fullmatch(live)          # fullmatch: JS `$` ends at the string's end only
    assert seen == ([f"{m.group(1)}/{admission.SPEND_NAME}"] if m else [])
