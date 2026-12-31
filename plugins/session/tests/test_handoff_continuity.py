"""A fresh host gets only the committed handoff. Omission is never completion."""

import json
import subprocess
from pathlib import Path

import pytest

from test_codex_chain import NOTE, _chain, _run, _starts, codex_chain  # noqa: F401
from test_codex_chain import box as _box

box = _box

OPEN = "Check retained worktrees and reconcile branches"
ACT = "\n## Next act\nRESPAWN: verify results\n"
CHECK = ["checkpoint", "--commit", NOTE, "--respawn", "--charter", NOTE]


def note(items):
    return "## Done-ness\n" + items + ACT


def git(*args):
    return subprocess.check_output(["git", *args], text=True, timeout=5).strip()


def write(text, path=NOTE):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def save(items, path=NOTE):
    write(note(items), path)
    git("add", path)
    git("commit", "-qm", "save", "--", path)
    return git("rev-parse", "HEAD")


def launch(box):
    rc, _, _, c = _chain(box, "quit")
    assert rc == 0
    return c.home, {"AGENTIK_HOST": "codex", "AGENTIK_CHAIN": c.name, "AGENTIK_CHAIN_GEN": "1"}


def test_first_checkpoint_holds_before_any_commit_then_allows_explicit_transfer(box):
    head = save("- [ ] " + OPEN)
    folder, env = launch(box)
    write(note(""))
    Path("other").write_text("other")
    Path("staged").write_text("staged")
    git("add", "staged")
    args = ["checkpoint", "--commit", "other", NOTE, "--respawn", "--charter", NOTE]
    rc, out, err = _run(box, *args, env=env)
    assert rc == 2 and "open work" in err and OPEN not in err + out and len(err) < 600
    assert git("rev-parse", "HEAD") == head
    assert git("diff", "--cached", "--name-only") == "staged"
    target = folder / "handoff-gen-1.json"
    assert not target.exists()
    write(note("- [x] " + OPEN + " => transferred: backlog row 15"))
    assert _run(box, *args, env=env)[0] == 0
    assert target.exists() and git("diff", "--cached", "--name-only") == "staged"


def test_fresh_new_charter_uses_same_suffix_and_committed_source(box):
    save("- [ ] " + OPEN)
    save("- [ ] unrelated", NOTE[:-4] + "2-other.md")
    folder, env = launch(box)
    new = NOTE[:-4] + "3.md"
    write(note(""), new)
    args = ["checkpoint", "--commit", new]
    assert _run(box, *args, env=env)[0] == 2
    write(note("- [ ] " + OPEN), new)
    assert _run(box, *args, env=env)[0] == 0
    assert (folder / "handoff-gen-1.json").exists()


def test_later_generation_checks_previous_blob_and_intervening_work(box):
    folder, env = launch(box)
    write(note("- [ ] " + OPEN))
    assert _run(box, *CHECK, env=env)[0] == 0
    prior = folder / "handoff-gen-1.json"
    data = json.loads(prior.read_text())
    launch_path = folder / "launch.json"
    launch_path.write_text(json.dumps({**json.loads(launch_path.read_text()), "gen": 2,
                                       "incoming": True, "base": data["commit_sha"]}))
    env.update(AGENTIK_CHAIN_GEN="2")
    save("- [ ] added later")
    save("- [ ] newest")
    assert _run(box, "resume", "--inspect", env=env)[0] != 0
    write(note("- [ ] newest\n- [ ] next"))
    assert _run(box, *CHECK, env=env)[0] == 2
    env.update(AGENTIK_HANDOFF=str(prior))
    for bad in ({"blob_sha": "a" * 40}, {"gen": 4}, {"charter_path": "../else.md"}):
        prior.write_text(json.dumps({**data, **bad}))
        assert _run(box, *CHECK, env=env)[0] == 2
    prior.write_text(json.dumps(data))
    assert _run(box, *CHECK, env=env)[0] == 2
    write(note("- [ ] newest\n- [x] " + OPEN))
    assert _run(box, *CHECK, env=env)[0] == 2
    write(note("- [ ] newest\n- [x] " + OPEN + "\n- [ ] added later"))
    assert _run(box, *CHECK, env=env)[0] == 0


def test_completion_in_an_intermediate_commit_stays_closed(box):
    save("- [ ] check")
    folder, env = launch(box)
    save("- [x] check")
    write(note(""))
    assert _run(box, *CHECK, env=env)[0] == 0


def test_unchanged_charter_cannot_partially_commit_other_files(box):
    head = save("- [ ] check")
    _, env = launch(box)
    Path("other").write_text("change")
    assert _run(box, "checkpoint", "--commit", NOTE, "other", env=env)[0] == 2
    assert git("rev-parse", "HEAD") == head


def test_restart_and_resume_keep_open_work_separate_from_next_act(box):
    items = "\n## Done-ness\n- [ ] " + OPEN + "\n- [x] done"
    rc, _, log, c = _chain(box, "respawn,quit", env={"STUB_NEXT_ACT": "RESPAWN: verify" + items})
    assert rc == 0 and c.restarts == 1
    prompt = json.loads(_starts(log)[1].split(" ", 2)[2])[-1]
    assert codex_chain.METER in prompt and OPEN not in prompt
    env = {"AGENTIK_HANDOFF": str(c.home / "handoff-gen-1.json")}
    rc, out, err = _run(box, "resume", "--inspect", "--json", env=env)
    assert rc == 0, err
    doc = json.loads(out)
    assert doc["next_act"] == "verify" and doc["open_lines"] == [6]
    assert OPEN not in out


@pytest.mark.parametrize("committed", [True, False])
def test_claude_marker_checks_before_and_after_manual_commit(box, committed):
    head = save("- [ ] " + OPEN)
    write(note(""))
    if committed:
        head = save("")
    args = ["checkpoint", "--respawn", "--charter", NOTE]
    if not committed:
        args += ["--commit", NOTE]
    rc, _, err = _run(box, *args, env={"CLAUDE_CODE_SESSION_ID": "test-session"})
    assert rc == 2 and "open work" in err
    assert git("rev-parse", "HEAD") == head
    assert not list(box["state"].rglob("respawn.json"))


def test_accounting_distinguishes_examples_and_duplicate_occurrences():
    from agentik_core import continuity
    old = note("- [ ] first\n  and second\n- [ ] same\n- [ ] same\n- [x] same")
    examples = ("\n```md\n- [ ] example\n```\n~~~\n- [ ] sample\n~~~\n"
                "    - [ ] code\n## Examples\n- [ ] unrelated\n")
    new = note("## Handover\n* [ ] first and second\n- [ ] same\n- [X] same\n- [x] same")
    continuity.check([old + examples, new])
    for bad in (new.replace(" and second", ""), new.replace("- [X] same", ""),
                new.replace("first and second", "and second")):
        with pytest.raises(ValueError, match="open work"):
            continuity.check([old, bad + examples])


@pytest.mark.parametrize("how", ["cancelled", "deferred", "transferred", "edited", "completed"])
def test_recorded_dispositions_and_waits(how):
    from agentik_core import continuity
    old = note("- [ ] check\n## While waiting\n- owed: inspect; after tests"
               "\n## Waits on the owner\n- hand: decide; `print`")
    new = old.replace("[ ] check", "[x] check => " + how + ": recorded in issue 1")
    continuity.check([old, new])
    for line in ("- owed: inspect; after tests", "- hand: decide; `print`"):
        with pytest.raises(ValueError, match="open work"):
            continuity.check([old, new.replace(line, "- none")])


def test_unborn_at_launch_multiple_commits_and_a_fresh_charter(box):
    folder, env = launch(box)
    save("- [ ] " + OPEN)
    save("- [ ] newer work")
    new = NOTE[:-4] + "2.md"
    head = save("- [ ] newer work", new)
    write(note("- [ ] newer work\n- [ ] final"), new)
    assert _run(box, "checkpoint", "--commit", new, env=env)[0] == 2
    assert git("rev-parse", "HEAD") == head
    assert not (folder / "handoff-gen-1.json").exists()
    write(note("- [ ] newer work\n- [x] " + OPEN), new)
    assert _run(box, "checkpoint", "--commit", new, env=env)[0] == 0


def test_claude_restart_detects_post_marker_omission(box):
    import hashlib
    from claude_session import chain, hooks
    raw = note("- [ ] " + OPEN).encode()
    marker = dict(session="test-session", charter=str(Path(NOTE).absolute()),
                  charter_sha256=hashlib.sha256(raw).hexdigest())
    (box["state"] / hooks.MARKER).write_text(json.dumps(marker))
    write(raw.decode())
    assert chain.file_checks(box["state"], "test-session", 0, "b") is None
    write(note(""))
    assert chain.file_checks(box["state"], "test-session", 0, "b") == "not-respawn"

def test_legacy_handoff_proof_rejects_already_committed_loss(box):
    from claude_session import resume
    save("- [ ] " + OPEN)
    bad = save("")
    with pytest.raises(ValueError, match="open work"):
        resume._proof(box["crate"], {"charter_dir": str(Path(NOTE).parent)}, NOTE, bad)


def test_claude_plain_checkpoint_holds_named_charter_and_other_path(box):
    head = save("- [ ] " + OPEN)
    write(note(""))
    Path("other").write_text("other")
    rc, _, err = _run(box, "checkpoint", "--commit", "other", NOTE,
                      env={"CLAUDE_CODE_SESSION_ID": "test-session"})
    assert rc == 2 and "open work" in err
    assert git("rev-parse", "HEAD") == head


@pytest.mark.parametrize("extra", ["  #42 and report status", "    - [ ] child task"])
def test_wrapped_issue_and_nested_task_survive_a_checkpoint(box, extra):
    text = "- [ ] Reconcile tickets"
    head = save(text + "\n" + extra)
    folder, env = launch(box)
    write(note(text))
    assert _run(box, *CHECK, env=env)[0] == 2
    assert git("rev-parse", "HEAD") == head and not (folder / "handoff-gen-1.json").exists()
    write(note(text + "\n" + extra + "\n\n## Handover\nreviewed"))
    assert _run(box, *CHECK, env=env)[0] == 0


def test_nested_context_respects_code_and_real_headings():
    from agentik_core import continuity
    text = note("- [ ] parent\n    - [ ] child\n        - [ ] grandchild\n"
                "    ```md\n    - [ ] sample\n    ```\n\n    - [ ] code\n"
                "### Heading\n- [ ] independent")
    assert continuity.open_lines(text) == [2, 3, 4, 11]
    continuity.check([text, note("- [ ] parent\n- [ ] child\n- [x] grandchild\n- [ ] independent")])


@pytest.mark.parametrize("directory", [False, True])
def test_deletion_requires_a_real_selected_rollover(box, directory):
    env = {"CLAUDE_CODE_SESSION_ID": "test-session"}
    head = save("- [ ] " + OPEN)
    Path(NOTE).unlink()
    Path("staged").write_text("staged")
    git("add", "staged")
    selection = [str(Path(NOTE).parent) if directory else NOTE]
    new = NOTE[:-4] + "2.md"
    write(note("- [ ] other"), new)
    args = ["checkpoint", "--commit", *selection]
    rc, _, err = _run(box, *args, env=env)
    assert rc == 2 and "open work" in err and git("rev-parse", "HEAD") == head
    write(note("- [ ] " + OPEN), new)
    if not directory:
        assert _run(box, *args, env=env)[0] == 2
        args.append(new)
    assert _run(box, *args, env=env)[0] == 0
    assert git("ls-tree", "-r", "--name-only", "HEAD") == new
    assert git("diff", "--cached", "--name-only") == "staged"


def test_completed_charter_can_be_removed(box):
    save("- [ ] " + OPEN)
    save("- [x] " + OPEN)
    Path(NOTE).unlink()
    assert _run(box, "checkpoint", "--commit", NOTE, env={"CLAUDE_CODE_SESSION_ID": "test-session"})[0] == 0


def test_unrelated_draft_cannot_clear_a_refusal(box):
    save("- [ ] " + OPEN)
    head = save("")
    env = {"CLAUDE_CODE_SESSION_ID": "test-session"}
    assert _run(box, "checkpoint", "--respawn", "--charter", NOTE, env=env)[0] == 2
    write(note("") + "unrelated\n")
    assert _run(box, *CHECK, env=env)[0] == 2
    assert git("rev-parse", "HEAD") == head
    write(note("- [x] " + OPEN))
    assert _run(box, *CHECK, env=env)[0] == 0


def test_resume_keeps_checklists_out_of_the_action(box):
    folder, env = launch(box)
    write("## Next act\nRESPAWN:\n- [ ] private\n  #42 private\n    * [X] private\n"
          "  private\n1. [ ] private\n\nVerify results\n")
    assert _run(box, *CHECK, env=env)[0] == 0
    for flags in ([], ["--json"]):
        rc, out, err = _run(box, "resume", "--inspect", *flags,
                            env={"AGENTIK_HANDOFF": str(folder / "handoff-gen-1.json")})
        assert rc == 0 and "private" not in (err + out).replace("/private/", "/")
        assert "Verify results" in out
        if flags:
            assert json.loads(out)["open_lines"] == [3, 7]


def test_pinned_predecessor_across_suffix_changes_and_other_selections(box):
    from claude_session import codex_chain
    save("- [ ] " + OPEN)
    folder, env = launch(box)
    previous = NOTE[:-3] + "-topic.md"
    write(note("- [x] " + OPEN), previous)
    assert _run(box, "checkpoint", "--commit", previous, env=env)[0] == 0
    path = folder / "handoff-gen-1.json"
    env.update(AGENTIK_CHAIN_GEN="2", AGENTIK_HANDOFF=str(path))
    state = folder / "launch.json"
    state.write_text(json.dumps(dict(json.loads(state.read_text()), gen=2,
                                     incoming=True, base=git("rev-parse", "HEAD"))))
    sibling = NOTE[:-4] + "2.md"
    head = save("- [ ] sibling", sibling)
    write(note(""), sibling)
    new = NOTE[:-4] + "3.md"
    write(note(""), new)
    args = ["checkpoint", "--respawn", "--charter", new, "--commit", new]
    assert _run(box, *args, sibling, env=env)[0] == 2 and git("rev-parse", "HEAD") == head
    rc, _, err = _run(box, *args, env=env)
    assert rc == 0, err
    assert codex_chain.verified(folder, 2, box["crate"])["charter_path"] == new
    assert _run(box, "resume", "--inspect", "--handoff", str(folder / "handoff-gen-2.json"))[0] == 0
    assert git("diff", "--name-only") == sibling


def test_proof_uses_the_same_launch_range_as_preflight(box):
    from claude_session import codex_chain
    save("- [ ] original")
    folder, env = launch(box)
    sibling = NOTE[:-4] + "2.md"
    save("- [ ] unrelated", sibling)
    new = NOTE[:-4] + "3.md"
    write(note("- [x] original"), new)
    rc, _, err = _run(box, "checkpoint", "--commit", new, env=env)
    assert rc == 0, err
    assert codex_chain.verified(folder, 1, box["crate"])["charter_path"] == new
    assert _run(box, "resume", "--inspect", "--handoff", str(folder / "handoff-gen-1.json"))[0] == 0


def test_diagnostic_identifies_range_and_recovery_without_contents(box, monkeypatch):
    from agentik_core import continuity
    start = save("- [ ] A")
    save("- [ ] A\n- [ ] " + OPEN)
    save("- [ ] A")
    with pytest.raises(ValueError) as caught:
        continuity.verify(NOTE, note("- [ ] A").encode(), base=start)
    assert start[:12] in str(caught.value) and "intermediate" in str(caught.value)
    assert OPEN not in str(caught.value) and len(str(caught.value)) < 500
    real = continuity._git

    def history(folder, *args, **kw):
        return b"commit\n" * 65 if args[0] == "log" else real(folder, *args, **kw)

    monkeypatch.setattr(continuity, "_git", history)
    with pytest.raises(ValueError, match="Preserve the predecessor"):
        continuity.verify(NOTE, note("").encode(), base=start)


def test_claude_show_and_refusal_do_not_print_a_checklist(box):
    from claude_session import charter
    write("## Next act\n- [ ] checklist only\n  #42 without authorization\n")
    assert charter.read(box["crate"], Path(NOTE))["next_act"] is None
    rc, _, err = _run(box, "checkpoint", "--respawn", "--charter", NOTE,
                      env={"CLAUDE_CODE_SESSION_ID": "test-session"})
    assert rc == 2 and "checklist only" not in err


def test_missing_directory_cannot_hide_removals(box):
    folder = Path(NOTE).parent
    head = save("- [ ] " + OPEN)
    Path(NOTE).unlink()
    folder.rmdir()
    rc, _, err = _run(box, "checkpoint", "--commit", str(folder),
                      env={"CLAUDE_CODE_SESSION_ID": "test-session"})
    assert rc == 2 and "open work" in err and git("rev-parse", "HEAD") == head


def test_indented_paragraphs_and_plain_children_stay_with_the_task():
    from agentik_core import continuity
    text = "## Next act\n- [ ] pending\n\n  #42 status\n  - child detail\n\nVerify results."
    assert continuity.prose(text).strip().splitlines()[-1] == "Verify results."
    assert "status" not in continuity.prose(text) and "child" not in continuity.prose(text)
    with pytest.raises(ValueError, match="open work"):
        continuity.check([text, text.replace("  #42 status\n", "")])


def test_selected_rollover_has_priority_over_unselected_sibling(box):
    save("- [ ] original")
    sibling = NOTE[:-4] + "2.md"
    new = NOTE[:-4] + "3.md"
    save("- [ ] independent", sibling)
    Path(NOTE).unlink()
    write(note("- [ ] original"), new)
    rc, _, err = _run(box, "checkpoint", "--commit", NOTE, new,
                      env={"CLAUDE_CODE_SESSION_ID": "test-session"})
    assert rc == 0, err
    assert "independent" in git("show", "HEAD:" + sibling)
    rc, _, err = _run(box, "checkpoint", "--respawn", "--charter", new,
                      env={"CLAUDE_CODE_SESSION_ID": "test-session"})
    assert rc == 0, err


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("fence", ["```", "~~~~"])
def test_checkpoint_ignores_respawn_inside_an_example(box, host, fence):
    from claude_session import charter

    head = save("")
    if host == "codex":
        folder, env = launch(box)
    else:
        env = {"CLAUDE_CODE_SESSION_ID": "test-session"}
    write("## Handover\n" + fence + "markdown\n## Next act\nRESPAWN: sample only\n"
          + fence + "\n## Next act\nStop here\n")
    assert charter.read(box["crate"], NOTE)["next_act"] == "Stop here"
    rc, out, err = _run(box, *CHECK, env=env)
    assert rc == 2 and "sample only" not in out + err
    assert git("rev-parse", "HEAD") == head
    assert git("diff", "--cached", "--name-only") == ""
    if host == "codex":
        assert not (folder / "handoff-gen-1.json").exists()


@pytest.mark.parametrize("prefix", ["- [ ] draft\n\n", "```\nexample\n```\n"])
def test_filtering_a_block_cannot_promote_a_later_restart(prefix):
    from claude_session import charter

    text = "## Next act\n" + prefix + "RESPAWN: later\n"
    assert not charter.RESPAWN.match(charter.next_act_line(text) or "")


def test_example_before_a_real_restart_does_not_hide_it():
    from claude_session import charter

    text = "## Handover\n~~~\nRESPAWN: example\n~~~\n" + ACT
    assert charter.next_act_line(text) == "RESPAWN: verify results"
