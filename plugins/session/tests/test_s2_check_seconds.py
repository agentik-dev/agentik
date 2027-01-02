"""Row 236 item 4, narrowed: the check's record holds the seconds of each component that
`scripts/check-affected --run` ran, the red one that ended the run included, and `gate show <id>`
prints them, the longest first, and names each component not reached. A check with no
components, an older record and a cut run are shown as before. Temp state folders alone."""
import json

from claude_session import gate, land

NAMES = ["commons", "runner", "session", "relay"]


def ran(i, n, name, secs, code=0):
    return "check-affected: ran %d/%d %s in %.1f s, exit %d\n" % (i, n, name, secs, code)


def run_line(i, n, name):
    return "check-affected: run %d/%d %s\n" % (i, n, name)


def test_the_lines_are_read_in_order_from_the_start(tmp_path):
    log = tmp_path / "log"
    before = run_line(1, 4, "commons") + ran(1, 4, "commons", 99.0)   # an earlier run's
    log.write_text(before + run_line(1, 4, "commons") + ran(1, 4, "commons", 12.5)
                   + run_line(2, 4, "runner") + "noise " + ran(2, 4, "runner", 1.0)  # not whole
                   + ran(3, 4, "runner", 2.0)                   # out of its order
                   + ran(2, 4, "runner", 3.25)
                   + run_line(3, 4, "session") + ran(3, 4, "session", 40.0, 2))
    got = land.component_seconds(str(log), len(before), NAMES)
    assert got == [{"name": "commons", "seconds": 12.5, "exit": 0},
                   {"name": "runner", "seconds": 3.2, "exit": 0},
                   {"name": "session", "seconds": 40.0, "exit": 2}]
    assert land.component_seconds(str(tmp_path / "none"), 0, NAMES) is None
    assert land.component_seconds(None, None, NAMES) is None


def test_a_components_output_changes_no_other_components_line(tmp_path):
    """Review 1, F2: commons' own output imitates its line and the next one's; the last whole
    line after its own run line stands, and a component with no run line is not reached."""
    log = tmp_path / "log"
    log.write_text(run_line(1, 3, "commons") + ran(1, 3, "commons", 0.1)
                   + ran(2, 3, "session", 0.2) + ran(1, 3, "commons", 812.0, 2))
    names = ["commons", "session", "relay"]
    assert land.component_seconds(str(log), 0, names) == [
        {"name": "commons", "seconds": 812.0, "exit": 2}]
    s = selection(tmp_path, log.read_text(), first=names)
    s.timed = land.component_seconds(s.log, s.begin, s.first)
    assert s.times()["not_reached"] == ["session", "relay"]


def test_a_later_components_output_changes_no_earlier_line(tmp_path):
    log = tmp_path / "log"
    log.write_text(run_line(1, 3, "commons") + ran(1, 3, "commons", 4.0, 0)
                   + run_line(2, 3, "session") + ran(1, 3, "commons", 0.1, 2)
                   + ran(2, 3, "session", 9.0, 0))
    assert land.component_seconds(str(log), 0, ["commons", "session", "relay"]) == [
        {"name": "commons", "seconds": 4.0, "exit": 0},
        {"name": "session", "seconds": 9.0, "exit": 0}]


def selection(tmp_path, text, first=NAMES):
    s = land.Selection.__new__(land.Selection)
    s.need, s.first, s.timed = list(first), list(first), None
    s.log, s.begin = str(tmp_path / "log"), 0
    (tmp_path / "log").write_text(text)
    return s


def test_the_selection_names_each_component_not_reached(tmp_path):
    s = selection(tmp_path, run_line(1, 4, "commons") + ran(1, 4, "commons", 5.0)
                  + run_line(2, 4, "runner") + ran(2, 4, "runner", 7.0, 2))
    s.timed = land.component_seconds(s.log, s.begin, s.first)
    assert s.times() == {"component_seconds": [{"name": "commons", "seconds": 5.0, "exit": 0},
                                               {"name": "runner", "seconds": 7.0, "exit": 2}],
                         "not_reached": ["session", "relay"]}


def test_no_components_or_no_log_read_adds_nothing(tmp_path):
    s = selection(tmp_path, "")
    assert s.times() == {}                          # rest() never read it: a cut
    s.need = None
    s.timed = []
    assert s.times() == {}                          # the commit selects no components
    s = selection(tmp_path, "", first=[])
    s.timed = []
    assert s.times() == {}                          # make check selected none itself


def done_job(root, gid, result, record):
    d = gate.entry_dir(root, gid)
    d.mkdir(parents=True)
    gate.result_path(root, gid).write_text(json.dumps({"id": gid, "exit": 2, **result}))
    if record is not None:
        (d / land.CHECK_FILE).write_text(json.dumps(record))


TIMES = {"component_seconds": [{"name": "commons", "seconds": 5.0, "exit": 0},
                               {"name": "session", "seconds": 300.5, "exit": 0},
                               {"name": "relay", "seconds": 40.0, "exit": 2}],
         "not_reached": ["decisions", "spec"]}


def test_show_prints_the_seconds_longest_first_and_what_was_not_reached(tmp_path):
    gid = "20270101-120000-1"
    done_job(tmp_path, gid, {"cut": None}, {"id": gid, "cut": None, **TIMES})
    doc = gate.show(tmp_path, gid)
    assert [t["name"] for t in doc["component_seconds"]] == ["session", "relay", "commons"]
    assert doc["component_seconds"][1] == {"name": "relay", "seconds": 40.0, "exit": 2}
    assert doc["not_reached"] == ["decisions", "spec"]
    assert doc["exit"] == 2 and "env" not in doc


def test_show_of_an_older_a_cut_or_a_componentless_check_is_as_before(tmp_path):
    cases = [({"cut": None}, {"id": "x", "cut": None}),              # an older record
             ({"cut": "wall"}, {"id": "x", "cut": "wall", **TIMES}),  # a cut run
             ({"cut": None}, None),                                   # no record at all
             ({"cut": None}, {"id": "x", "cut": None, "component_seconds": "bad"})]
    for n, (result, record) in enumerate(cases, 1):
        gid = "20270101-120000-%d" % n
        done_job(tmp_path, gid, result, record)
        doc = gate.show(tmp_path, gid)
        assert "component_seconds" not in doc and "not_reached" not in doc, (result, record)
        assert doc == {"id": gid, "exit": 2, **result}


# ---- end to end: a check job served with a fake machine --------------------------------------

from test_nw5_check_proof import box, git, run  # noqa: E402,F401  (box is a fixture)

SAY = "\t@echo '%s' >&2\n"


def test_a_check_jobs_record_and_show_hold_the_seconds(box):
    lines = ["check-affected: run 1/3 a", "check-affected: ran 1/3 a in 2.0 s, exit 0",
             "check-affected: run 2/3 b", "check-affected: ran 2/3 b in 9.5 s, exit 2"]
    files = {"components.tsv": "# name\tprefix\tsource\na\tpa\tsa\nb\tpb\tsb\nc\tpc\tsc\n",
             "depends.tsv": "# name\tdepends on\na\nb\nc\n",
             "scripts/check-affected": "#!/bin/sh\n",
             "Makefile": "check:\n" + "".join(SAY % ln for ln in lines) + "\t@exit 2\n"}
    for rel, text in files.items():
        (box.path / rel).parent.mkdir(exist_ok=True)
        (box.path / rel).write_text(text)
    git(box.path, "add", *files)
    git(box.path, "commit", "-qm", "three components")
    git(box.tree, "merge", "-q", "--no-edit", "main")
    gid = box.check()
    rec = box.record(gid)
    assert rec["exit"] == 2 and rec["not_reached"] == ["c"]
    assert [t["name"] for t in rec["component_seconds"]] == ["a", "b"]
    rc, out, _ = run("gate", "show", gid)
    doc = json.loads(out)
    assert rc == 0 and doc["component_seconds"] == [{"name": "b", "seconds": 9.5, "exit": 2},
                                                    {"name": "a", "seconds": 2.0, "exit": 0}]
    assert doc["not_reached"] == ["c"]
