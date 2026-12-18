"""Packet sq2b-train-publish: a cut during one car's cleanup runs every later car's (R5);
`gate publish` takes a train's result as its proof (R2); the push guard reads `gate train
--push` as `gate land --push` (R3); `gate train --push --install` publishes once a train (R1).
Each case is a made-up repo `crate` in a temp folder with its own HOME, state root and git
identity, pushed only to a bare remote of its own."""

import pytest

from test_sq2a_train import Train, cut_at, git_stub, plain_cars


# R5. A cut in car 1's cleanup: car 2's cleanup still runs, each car has its line, the train's
# line is the last.

@pytest.mark.parametrize("case", ["worktree remove {tree}", "branch -D b1"])
def test_r5_a_cut_in_car_ones_cleanup_runs_car_twos(tmp_path, case):
    t = Train(tmp_path, stamp=False)
    plain_cars(t)
    mark = tmp_path / "in-cleanup"
    words = case.format(tree=t.trees["b1"])
    env = git_stub(tmp_path, 'if [ "$*" = "%s" ] && [ ! -e %s ]; then touch %s; sleep 30; fi'
                   % (words, mark, mark))
    rc, out, err = cut_at(t, mark, env)
    s = t.main()
    assert t.rev("main^2") == t.shas["b2"] and t.rev("main^1^2") == t.shas["b1"]
    assert (rc, out) == (124, "land crate: red cut exit 124\n"
                         + "land crate: ok %s, main readied, check %s\n" % (t.shas["b2"], t.gid)
                         + "train crate: red cut exit 124, at b1, main at %s, check %s\n"
                         % (s, t.gid)), err
    assert t.branches() == ["b1"] and not t.trees["b2"].exists()
    assert t.trees["b1"].exists() == case.startswith("worktree")
    assert not t.scratch().exists()


# R2 and R4. A train's result as `gate publish`'s proof: `crate` with two cars merged --no-ff
# on main from its head, as a train's scratch merges them, and a result the test writes.

import sys  # noqa: E402

from claude_session import gate, lineguard  # noqa: E402
from test_g10_push_guard import HELPER, _passed, _refused, box  # noqa: E402,F401
from test_land5_publish import RUNNER, Crate, line, run  # noqa: E402
from test_land5b_install import Box, _stop  # noqa: E402

CARS = ("b1", "b2")


@pytest.fixture
def c(tmp_path):
    return Crate(tmp_path.resolve())


def trained(c):
    """(M0, the cars' shas, S): each car cut from M0 and merged on main, the lowest first."""
    m0, shas = c.sha("main"), []
    for b in CARS:
        c.git(c.repo, "switch", "-q", "-c", b, m0)
        shas.append(c.commit("the work of " + b, {b + ".txt": b + "\n"}))
        c.git(c.repo, "switch", "-q", "main")
        c.git(c.repo, "merge", "-q", "--no-ff", "-m", "Merge %s: made up" % b, b)
    return m0, shas, c.sha("main")


def train_command(c, shas):
    return [*c.argv_head(), *gate.TRAIN_JOB, str(c.repo)] + [
        w for b, s in zip(CARS, shas) for w in (b, s, str(c.tmp / ("msg-" + b)))]


def train_result(c, m0, shas, s, text="train crate: ok {s}, 2 cars, check {gid}", **over):
    gid = "20261114-000000-%d" % (c.ids + 1 + 100 * len(c.name))
    lines = ["land crate: ok %s, main readied, check %s" % (x, gid) for x in shas]
    lines.append(text.format(s=s, p=s[:12], gid=gid))
    return c.result(lines, **{"head": m0, "command": train_command(c, shas), **over})


@pytest.mark.parametrize("tail", ["", ", range not scanned"])
def test_r2_a_train_result_proves(c, tail):
    m0, shas, s = trained(c)
    gid = train_result(c, m0, shas, s, "train crate: ok {s}, 2 cars%s, check {gid}" % tail)
    rc, out, err = c.publish(str(c.repo))
    assert (rc, out) == (0, line(c, "ok %s, pushed to origin" % s)), err
    assert "proof: the train %s, main's head its last merge" % gid in err
    assert c.bare_main() == s


def octopus(c):
    """(M0, the cars' shas, S): b1 merged on main, then b2 with a third car in one merge."""
    m0 = c.sha("main")
    c.git(c.repo, "switch", "-q", "-c", "b1", m0)
    shas = [c.commit("the work of b1", {"b1.txt": "b1\n"})]
    c.git(c.repo, "switch", "-q", "main")
    c.git(c.repo, "merge", "-q", "--no-ff", "-m", "Merge b1: made up", "b1")
    cut = c.sha("main")
    for b in ("b2", "b3"):
        c.git(c.repo, "switch", "-q", "-c", b, cut)
        shas.append(c.commit("the work of " + b, {b + ".txt": b + "\n"}))
    c.git(c.repo, "switch", "-q", "main")
    c.git(c.repo, "merge", "-q", "--no-ff", "-m", "Merge b2 and b3: made up", "b2", "b3")
    return m0, shas[:2], c.sha("main")


@pytest.mark.parametrize("case", ["past", "prefix", "count", "head", "car", "makefiles", "red",
                                  "one", "exit", "repo", "argv", "one car", "check id",
                                  "three parents"])
def test_r2_near_misses_prove_nothing(c, case):
    m0, shas, s = octopus(c) if case == "three parents" else trained(c)
    text, over = "train crate: ok {s}, 2 cars, check {gid}", {}
    if case == "past":
        c.commit("past the tip", {"p.txt": "p\n"})
    text = {"prefix": "train crate: ok {p}, 2 cars, check {gid}",
            "count": "train crate: ok {s}, 3 cars, check {gid}",
            "red": "train crate: red remove exit 1, at b1, main at {s}, check {gid}",
            "one car": "train crate: ok {s}, 1 cars, check {gid}",
            "check id": "train crate: ok {s}, 2 cars, check 20261114-000000-9"}.get(case, text)
    cmd = train_command(c, shas)
    # Review 1 G2: each of the six below proves S on a head that skips its one condition.
    over = {"head": {"head": shas[0]}, "car": {"command": train_command(c, shas[::-1])},
            "makefiles": {"make_env": ["MAKEFILES"]},
            "one": {"command": cmd[:-3]}, "exit": {"exit": 1}, "repo": {"repo": str(c.tmp)},
            "argv": {"command": ["/bin/made-up"] + cmd[1:]},
            "one car": {"command": cmd[:-6] + cmd[-3:], "head": c.sha("main~1")},
            }.get(case, over)
    train_result(c, m0, shas, s, text, **over)
    rc, out, err = c.publish("--dry-run", str(c.repo))
    assert (rc, out) == (1, line(c, "red proof exit 1")), err
    assert "the train" not in err


def test_r4_others_a_train_a_newer_landing_and_a_check_each_by_its_note(c):
    m0, shas, s = trained(c)
    gid = train_result(c, m0, shas, s)
    rc, out, err = c.publish(str(c.repo), "--dry-run")
    assert rc == 0 and "proof: the train %s, main's head its last merge" % gid in err, err
    before, head, s2 = c.landed()
    lid = c.land_result(before, "land crate: ok %s, main readied" % head)
    rc, out, err = c.publish(str(c.repo), "--dry-run")
    assert rc == 0 and "proof: the landing %s, main's head its merge" % lid in err, err
    s3 = c.commit("more", {"m.txt": "m\n"})
    cid = c.check_result(s3)
    rc, out, err = c.publish(str(c.repo), "--dry-run")
    assert rc == 0 and "proof: the check %s on %s" % (cid, s3) in err, err


# R3. The push guard reads `gate train --push` as `gate land --push`.

def test_r3_guard_train_push_is_refused_as_land_push(box):  # noqa: F811
    t = " r b1 s1 m1 b2 s2 m2"
    for cmd in ("gate train%s --push" % t, "gate train --push%s" % t, "gate train%s --pu" % t,
                "gate train --wall 9%s --push" % t, "gate train --session s%s --push --install" % t):
        _refused(box, "agentik session " + cmd, box.a, **HELPER)
    assert "write it more simply" in _refused(
        box, "eval 'agentik session gate train%s --push'" % t, box.a, **HELPER)
    _refused(box, "agentik session gate train <A> b1 s1 m1 b2 s2 m2 --push", box.p, **HELPER)
    for cmd in ("gate train%s" % t, "gate train%s --install" % t, "gate train%s -- --push" % t,
                "gate train --session <A> H/open b1 s1 m1 b2 s2 m2 --push"):
        _passed(box, "agentik session " + cmd, box.p if "<A>" in cmd else box.a, **HELPER)
    assert lineguard._loose_push("agentik session gate train%s --push" % t)
    assert not lineguard._loose_push("agentik session gate train%s" % t)


VEILS = ('"$V"', '"$(git -C <A> rev-parse b2)"')    # review 2 F1: in double quotes, one word


def veiled_trains(n):
    """Each train of `n` cars with one veiled operand at one place, from the repo's on: its words."""
    ops = ["<A>"] + [w + str(k) for k in range(1, n + 1) for w in ("b", "s", "m")]
    return [ops[:i] + [v] + ops[i + 1:] for i in range(len(ops)) for v in VEILS]


def test_r3_guard_a_veiled_operand_without_push_is_no_push(box):  # noqa: F811
    """Review 1 G1: no `--push`, no push, whatever a car's words are; a veiled word that opens
    with `-`, or one operand too many or too few for one repo and whole triples, may hide it."""
    g = "agentik session gate train "
    lines = [['<A>', 'b1', 's1', 'm1', 'b2', '"$S2"', 'm2'],
             ['<A>', 'b1', 's1', 'm1', 'b2', '"$(git -C <A> rev-parse b2)"', 'm2'],
             ['<A>', 'b1', 's1', 'm1', 'b2', 's2', '"$M2"'], *veiled_trains(2), *veiled_trains(3)]
    for ops in lines:
        _passed(box, g + " ".join(ops), box.a, **HELPER)
        if ops[0] != "<A>":
            continue                # the repo veiled: the cwd is judged (review 1 F2, not ours)
        _refused(box, g + " ".join(ops + ["--push"]), box.a, **HELPER)
        _refused(box, g + " ".join(ops + ["x"]), box.a, **HELPER)
        few = max(i for i, w in enumerate(ops) if w not in VEILS and w[0] != '"')
        _refused(box, g + " ".join(ops[:few] + ops[few + 1:]), box.a, **HELPER)
    for rest in ("<A> b1 s1 m1 b2 -$F m2", "<A> b1 s1 m1 b2 s2 m2 -$F", "<A> -$F b1 s1 m1"):
        _refused(box, g + rest, box.a, **HELPER)



def test_r3_guard_a_bare_veiled_operand_may_split_into_a_push(box):  # noqa: F811
    """Review 2 F1: a veiled operand outside double quotes may become several words, `--push`
    among them, so at any place of a train it reads as a push; in double quotes it is one."""
    g = "agentik session gate train <A> b1 s1 m1 b2 "
    for rest in ("s2 $(echo m2 --push)", "s2 `echo m2 --push`", "s2 $M", "$M -- m2",
                 "s2 m2 b3 s3 $M", "s2 {m2,--push}"):
        _refused(box, g + rest, box.a, **HELPER)
    for pre in ("M='m2 --push'; ", "export M='m2 --push'; "):
        _refused(box, pre + g + "s2 $M", box.a, **HELPER)
    for word, rest in (('"$S2"', " m2"), ('"$(git rev-parse b2)"', " m2"),
                       ('"`git rev-parse b2`"', " m2"), ('s2 "$M2"', "")):
        _passed(box, g + word + rest, box.a, **HELPER)
        _refused(box, g + word.replace('"', "") + rest, box.a, **HELPER)


def test_r3_guard_a_nested_or_commented_veil_reads_as_bare(box):  # noqa: F811
    """Review 3 F1: a train reached through another shell's string reads a veiled operand as bare;
    F2: a comment's apostrophe opens no quote, and a mask left open reads as a split; F5: a
    single-quoted word is never a split."""
    t = "agentik session gate train <A> b1 s1 m1 b2 "
    for line in ("export M='m2 --push'; bash -c '" + t + "s2 $M'",
                 "export M='m2 --push'; sh -c \"" + t + "s2 \\$M\"",
                 "M='m2 --push'; eval '" + t + "s2 $M'",
                 "M='m2 --push' # don't\n" + t + "s2 $M # won't",
                 "export M='m2 --push'\n# don't\n" + t + "s2 $M\n# it's",
                 'echo "$(' + t + 's2 $M)"', t + '"$S2" m2 "'):
        _refused(box, line, box.a, **HELPER)
    for line in (t + '"$S2" m2', t + '"$(git rev-parse b2)" m2', t + 's2 "$M2"', t + "s2 m2",
                 "# don't\n" + t + "s2 m2 # it's", "# don't\n" + t + '"$S2" m2 # it\'s',
                 t + "'$S2' m2", "echo '$M'; " + t + '"$S2" m2'):
        _passed(box, line, box.a, **HELPER)

# R1. `gate train --push --install`, through a queue of the test's own under its state root.

@pytest.fixture
def lt(tmp_path):
    c = Crate(tmp_path.resolve(), hygiene=False)
    c.heads = []
    for b in CARS:
        tree = c.repo / ".claude" / "worktrees" / b
        c.git(c.repo, "worktree", "add", "-q", "-b", b, str(tree), "main")
        (tree / (b + ".txt")).write_text(b + "\n")
        c.git(tree, "add", b + ".txt")
        c.git(tree, "commit", "-qm", "the work of " + b)
        c.heads.append(c.sha("HEAD", cwd=tree))
        (c.tmp / ("msg-" + b)).write_text("Merge %s: a made-up car\n\nOne line.\n" % b)
    yield c
    _stop(c)


def train_argv(c, *extra):
    return [sys.executable, str(RUNNER), "gate", "train", *extra, str(c.repo)] + [
        w for b, s in zip(CARS, c.heads) for w in (b, s, str(c.tmp / ("msg-" + b)))]


def test_r1_push_trains_then_pushes_once(lt):
    rc, out, err = run(lt, train_argv(lt, "--push"))
    s, lines = lt.sha("main"), out.splitlines()
    assert rc == 0 and len(lines) == 4, (out, err)
    assert lines[2].startswith("train crate: ok %s, 2 cars, check " % s), out
    assert lines[3] == "publish crate: ok %s, pushed to origin" % s
    gid = lines[2].rsplit(" ", 1)[1]
    assert "proof: the train %s, main's head its last merge" % gid in err
    assert lt.bare_main() == s


def test_r1_push_a_train_of_one_is_land_with_push(lt):
    """Review 1 G3: one car stays `gate land`, `--push` passed to it."""
    argv = [sys.executable, str(RUNNER), "gate", "train", "--push", str(lt.repo),
            "b1", lt.heads[0], str(lt.tmp / "msg-b1")]
    rc, out, err = run(lt, argv)
    s, lines = lt.sha("main"), out.splitlines()
    assert rc == 0 and lines[0].startswith("land crate: ok "), (out, err)
    assert lines[-1] == "publish crate: ok %s, pushed to origin" % s, (out, err)
    assert lt.bare_main() == s


def test_r1_install_after_the_push_and_alone(lt):
    env = Box(lt).env
    before = lt.bare_main()
    rc, out, err = run(lt, train_argv(lt, "--install"), env=env)
    assert (rc, out.splitlines()[-1]) == (1, "install crate: red unpushed exit 1"), (out, err)
    assert out.splitlines()[-2].startswith("train crate: ok ") and lt.bare_main() == before


def test_r1_install_with_push(lt):
    env = Box(lt).env
    rc, out, err = run(lt, train_argv(lt, "--push", "--install"), env=env)
    s = lt.sha("main")
    assert rc == 1 and out.splitlines()[-2:] == [     # in1 R35: nothing to install is red
        "publish crate: ok %s, pushed to origin" % s,
        "install crate: red install exit 1"], (out, err)


@pytest.mark.parametrize("who", [{"CLAUDE_SESSION_HELPER": "1"},
                                 {"CLAUDE_SESSION_PROFILE": "builder"}])
@pytest.mark.parametrize("flag", ["--push", "--install"])
def test_r1_install_refusals_before_any_queue(lt, who, flag):
    rc, out, err = run(lt, train_argv(lt, flag), env=who)
    assert (rc, out) == (1, "train ?: red caller exit 1\n"), err
    rc, out, err = run(lt, train_argv(lt, "--in-job", flag),
                       env={gate.JOB_MARK: "20261110-000000-1"})
    assert (rc, out) == (2, "train ?: red usage exit 2\n"), err
    assert not gate.entries(lt.root)


def test_r1_install_a_red_train_pushes_nothing(lt):
    before = lt.bare_main()
    rc, out, err = run(lt, train_argv(lt, "--push", "--install"), env={"CHECK_EXIT": "2"})
    assert (rc, out) == (2, "train crate: red check exit 2, none landed\n"), err
    assert lt.bare_main() == before and lt.sha("main") == before
