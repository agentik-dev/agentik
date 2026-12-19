"""Row s2-hook-timeout-fail-closed R15: what the guards match on a command line takes time in step
with the line's length, and answers as the patterns it replaces did.

Each timed case runs at the line guard's own size bound in a child the kernel ends at CPU seconds,
so another process's load is not in the figure. The lines are data: none is run by a shell."""
import itertools
import os
import random
import re
import resource

import pytest

from claude_session import bashrules, lineguard, shellreader

SIZE = lineguard.LINE_BYTES
CPU = 2                     # seconds of the child's own time: a case takes well under one
D, G, M = "$", "ga" + "te ", "r" + "m "
REF = D + "{a" + ":?"


def judge(name):
    return next(row[3] for row in lineguard.RULES if row[0] == name)


def fill(head, piece, tail=""):
    return head + piece * ((SIZE - len(head) - len(tail)) // len(piece)) + tail


CASES = {
    "names": lambda: lineguard._bare_names(fill("", REF)),
    "names-plain": lambda: lineguard._bare_names(fill("", D + "a")),
    "guarded": lambda: lineguard._guard(fill("", REF), set()),
    "in-place": lambda: lineguard._in_place(fill("", REF), set()),
    "braces": lambda: lineguard._BRACE_LIST.search(fill("{", ",")),
    "braces-dots": lambda: lineguard._BRACE_LIST.search(fill("{", ".")),
    "unread-rm": lambda: judge("rm")(fill("", M)),
    "unread-rm-flag": lambda: judge("rm")(fill(M + "-", "r", D)),
    "unread-init": lambda: judge("init")(fill("", "git ")),
    "unread-identity": lambda: judge("identity")(fill("", "git config ")),
    "unread-sweep": lambda: judge("sweep")(fill("", "git add ")),
    "unread-sweep-flag": lambda: judge("sweep")(fill("git add -", "A", D)),
    "unread-push-gh": lambda: judge("push")(fill("", "- gh ")),
    "unread-push-gate": lambda: judge("push")(fill("agentik-session ", "-/" + G)),
    "variable-rm-flag": lambda: bashrules._rm_variable(fill('"' + M + "-", "r", "1 " + D + 'X"')),
    "push-gate": lambda: bashrules._pushes(fill("", "-/" + G)),
    "push-operands": lambda: bashrules._pushes(fill(G + "land ", "-- a ", D)),
    "literals": lambda: shellreader._py_literals(fill("open(", "'\\")),
}


@pytest.mark.parametrize("case", CASES)
def test_r15_a_line_at_the_bound_takes_time_in_step_with_its_length(case):
    pid = os.fork()
    if not pid:
        code = 1
        try:
            resource.setrlimit(resource.RLIMIT_CPU, (
                int(sum(resource.getrusage(resource.RUSAGE_SELF)[:2])) + CPU, resource.RLIM_INFINITY))
            CASES[case]()
            code = 0
        finally:
            os._exit(code)
    _, status = os.waitpid(pid, 0)
    assert os.WIFEXITED(status), "ended by signal %d after %d s of its own time" % (
        os.WTERMSIG(status), CPU)
    assert os.WEXITSTATUS(status) == 0


# ---- the answers: each pattern as it was at 9352f4d58, read beside what stands in its place

W = r"(?:^|(?<=[\s/'\"(`{]))"
FLAG = r"(?:-\S*\s+(?:[^-\s]\S*\s+)?)*"
SAFE = r"\$\{[A-Za-z_][A-Za-z0-9_]*:\?[^}]*\}"
WAS_REF = re.compile("(" + SAFE + r")|\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
WAS_BRACES = re.compile(r"\{[^{}]*(?:,|\.\.)[^{}]*\}")
WAS_LOOSE = {
    "rm": re.compile(W + r"(?i:rm)(?=\s)(?=.*?(?:^|\s)['\"]?"
                     r"(?:--recursive|-[A-Za-z]*[rR][A-Za-z]*)(?:\s|['\"]|\Z))"
                     r"(?=.*?\$(?!\{[A-Za-z_][A-Za-z0-9_]*:\?))", re.S),
    "init": re.compile(W + r"(?i:git)\s.*?(?<![\w-])(?i:init)(?![\w-])", re.S),
    "identity": re.compile(W + r"(?i:git)\s.*?(?<![\w-])(?i:config)\s.*?"
                           r"(?<![\w.-])(?i:user\.(?:name|email))(?![\w-])", re.S),
    "sweep": re.compile(
        W + r"(?i:git)\s.*?(?:(?<![\w-])(?i:add|stage)\s(?:.*?\s)?(?:-A|--all|-u|--update|"
        r"-[A-Za-z]*[Au][A-Za-z]*|\.|\./|:/|\*)(?=[\s'\"]|\Z)|(?<![\w-])(?i:commit)\s(?:.*?\s)?"
        r"(?:--all|-[A-Za-z]*a[A-Za-z]*)(?=[\s'\"]|\Z))", re.S)}
WAS_RM_OPTION = re.compile(r"-[a-zA-Z]*[rR][a-zA-Z]*")      # as it was at 8127594af
WAS_GH = re.compile(W + r"gh\s+" + FLAG + r"(?:pr\s+" + FLAG + r"merge|repo\s+" + FLAG
                    + r"sync)(?![\w-])")
WAS_API = re.compile(W + r"gh\s+" + FLAG + r"api\s")
WAS_GATE = {v: re.compile(r"(?<![\w-])gate\s+(?:-\S*\s+)*(?:%s)(?![\w-])" % v)
            for v in ("publish", "land|train|batch-merge")}
WAS_LAND = re.compile(r"(?<![\w-])gate\s+(?:-\S*\s+)*(?:land|train|batch-merge)\s")
WAS_OPERANDS = re.compile(r"(%s[^;&|\n]*?(?<!\S)--)((?:[ \t]+[^\s;&|<>()`$'\"\\]+)+)"
                          r"(?=[ \t]*(?:[;&|\n]|\Z))" % WAS_GATE["land|train|batch-merge"].pattern)
WAS_LITERAL = re.compile(r"""(['"])((?:\\.|(?!\1)[^\\\n])*)\1""")
SYMBOLS = [" ", "  ", "\t", "-", "--", "/", "'", '"', "`", "(", ")", "{", "}", ",", ".", "..", "\\",
           ":", "?", "*", "a", "A", "r", "x", "\r", "é", "=", D, D + "{a}", REF, REF + "}", D + "a"]
WORDS = {"names": [], "rm": ["rm", "RM ", "-rf", "--recursive"], "init": ["git ", "init", "Git "],
         "identity": ["git ", "config ", "user.name", "user.email"], "literals": ["\n", "\\'", '\\"'],
         "sweep": ["git ", "add ", "stage ", "commit ", "-A", "--all", "-am", "./", ":/", "-u"],
         "gh": ["gh ", "gh ", "pr ", "repo ", "merge", "sync", "api ", "-R ", "-a b "],
         "gate": ["gate ", "gate ", "land", "train ", "batch-merge ", "publish", "-x ", " -- ", ";", "\n"]}


def lines(kind, n=6000):
    rng = random.Random(kind)
    parts = SYMBOLS + WORDS[kind] * (len(SYMBOLS) // max(len(WORDS[kind]), 1))
    for _ in range(n):
        yield "".join(rng.choice(parts) for _ in range(rng.randint(1, 14)))


def span(m):
    return m and m.span()


def test_r15_a_words_variables_are_read_as_they_were():
    for w in lines("names"):
        bare = [m.group(2) or m.group(3) for m in WAS_REF.finditer(w) if not m.group(1)]
        plain = len(lineguard._RM_VAR.findall(re.sub(SAFE, "", w))) == len(bare)
        assert lineguard._bare_names(w) == (bare, plain), w
        assert span(lineguard._BRACE_LIST.search(w)) == span(WAS_BRACES.search(w)), w


@pytest.mark.parametrize("name", sorted(WAS_LOOSE))
def test_r15_unread_text_is_judged_as_it_was(name):
    hits = 0
    for seg in lines(name, 20000):
        want = bool(WAS_LOOSE[name].search(seg))
        hits += want
        assert judge(name)(seg) == want, seg
    assert hits > 50


def test_r19_an_option_word_is_read_as_it_was():
    """The refusal of a variable's removal, for every word of up to five pieces and no other option."""
    hits = 0
    for n in range(1, 6):
        for word in map("".join, itertools.product(["-", "r", "R", "a", "Z", "1", "\u00e9"], repeat=n)):
            want = bool(WAS_RM_OPTION.fullmatch(word)) or word == "--r"     # `--recursive`'s
            hits += want
            assert (bashrules._rm_variable(M + word + " " + D + "X") is not None) == want, word
    assert hits > 50


def test_r15_the_unread_gh_is_judged_as_it_was():
    hits = 0
    for seg in lines("gh", 20000):
        m = WAS_API.search(seg)
        assert lineguard._loose_gh(seg) == bool(WAS_GH.search(seg)), seg
        assert lineguard._loose_gh_api(seg) == (m and m.end()), seg
        hits += bool(WAS_GH.search(seg)) + bool(m)
    assert hits > 50


def test_r15_a_gate_verb_is_read_as_it_was():
    hits = 0
    for line in lines("gate", 20000):
        for at in (0, 3):
            for verb, new in (("publish", bashrules._PUBLISH),
                              ("land|train|batch-merge", bashrules._LAND)):
                assert span(bashrules._found(new, line, at)) == span(WAS_GATE[verb].search(line, at))
            assert span(lineguard._gate(lineguard._LOOSE_LAND, line, at)) == span(
                WAS_LAND.search(line, at)), line
        want = WAS_OPERANDS.sub(lambda m: m.group(1) + " " * len(m.group(2)), line)
        hits += want != line
        assert bashrules._less_operands(line) == want, line
    assert hits > 50


def test_r15_a_scripts_literals_are_read_as_they_were():
    for code in lines("literals", 20000):
        assert shellreader._py_literals("open(" + code) == [
            m.group(2) for m in WAS_LITERAL.finditer("open(" + code)], code
