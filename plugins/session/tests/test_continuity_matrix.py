"""Charter continuations and pinned handoffs between two independent paths."""

import json
from pathlib import Path

import pytest

from test_handoff_continuity import NOTE, _run, box, git, note, save, write  # noqa: F401


@pytest.mark.parametrize("parent", [" ", "x"], ids=["open", "closed"])
@pytest.mark.parametrize("between", ["", "    - [ ] child\n", "    - [x] child\n",
                                     "  ~~~text\n  example\n  ~~~\n"],
                         ids=["plain", "open-child", "closed-child", "fence"])
def test_parent_paragraph(tmp_path, parent, between):
    from agentik_core import continuity
    from claude_session import charter, resume

    detail = "  #42 private parent detail\n"
    text = (f"## Next act\nRESPAWN:\n- [{parent}] parent\n" + between
            + "\n" + detail + "\nCheck status.\n")
    assert continuity.open_lines(text) == ([3] if parent == " " else []) + ([4] if "[ ]" in between else [])
    assert resume._next(text, [], Path.cwd()) == "Check status."
    path = tmp_path / Path(NOTE).name
    path.write_text(text.replace("RESPAWN:\n", ""))
    assert charter.read(tmp_path, path)["next_act"] == "Check status."
    continuity.check([text, text])
    continuity.check([text, text.replace("[ ] parent", "[x] parent")])
    if "[ ]" in between:
        with pytest.raises(ValueError, match="open work"):
            continuity.check([text, text.replace(between, "")])
    omitted = text.replace(detail, "")
    if parent == " ":
        with pytest.raises(ValueError, match="open work"):
            continuity.check([text, omitted])
    else:
        continuity.check([text, omitted])


def pinned(box, items):
    """A committed predecessor, with a fresh second launch pinned to it."""
    base = save(items)
    folder = box["state"] / "respawn-codex" / "fixture"
    folder.mkdir(parents=True)
    prior = folder / "handoff-gen-1.json"
    prior.write_text(json.dumps(dict(gen=1, charter_path=NOTE, commit_sha=base,
                                     blob_sha=git("rev-parse", "HEAD:" + NOTE), pending_gate_jobs=[])))
    launch = dict(gen=2, incoming=True, base=base, cwd=str(box["crate"]), charter_dir=str(Path(NOTE).parent))
    (folder / "launch.json").write_text(json.dumps(launch))
    env = dict(AGENTIK_HOST="codex", AGENTIK_CHAIN="fixture", AGENTIK_CHAIN_GEN="2", AGENTIK_HANDOFF=str(prior))
    return folder, env, base


OTHER = NOTE[:-3] + "-other.md"
CASES = [(target, missing) for target in ("same", "fresh", "closed", "existing", "added")
         for missing in ("none", "source", "destination", "both")
         if target in ("existing", "added") or missing in ("none", "source")]


@pytest.mark.parametrize("target,missing", CASES)
@pytest.mark.parametrize("mark", [" ", "x"], ids=["retain", "resolve"])
def test_pinned_destination(box, target, missing, mark):
    from claude_session import codex_chain, resume

    dest = NOTE if target == "same" else OTHER
    if target == "fresh":
        save("- [ ] unselected", OTHER.replace("-1-", "-2-"))
    elif target == "closed":
        save("- [x] resolved", dest)
    elif target == "existing":
        save("- [ ] independent", dest)
    folder, env, base = pinned(box, "- [ ] source")
    if target == "added":
        save("- [ ] independent", dest)
        save("- [x] unrelated", dest)
    lines = ["updated"]
    if missing not in ("source", "both"):
        lines.append(f"- [{mark}] source")
    if target in ("existing", "added") and missing not in ("destination", "both"):
        lines.append(f"- [{mark}] independent")
    draft = "\n".join(lines)
    write(note(draft), dest)
    before = git("rev-parse", "HEAD")
    handoff = folder / "handoff-gen-2.json"
    rc, _, err = _run(box, "checkpoint", "--commit", dest, env=env)
    if missing == "none":
        assert rc == 0, err
        assert codex_chain.verified(folder, 2, box["crate"])["charter_path"] == dest
        result = resume.inspect(box["env"], box["crate"], handoff)
        assert result["open_lines"] == (list(range(3, len(lines) + 2)) if mark == " " else [])
        return
    assert rc == 2 and "open work" in err
    assert before == git("rev-parse", "HEAD") and not handoff.exists()
    assert git("diff", "--cached", "--name-only") == ""
    # Replay an otherwise valid but incomplete handoff at each downstream reader.
    sha = save(draft, dest)
    handoff.write_text(json.dumps(dict(gen=2, charter_path=dest, commit_sha=sha, launch_base=base,
                                       predecessor_sha=base, blob_sha=git("rev-parse", "HEAD:" + dest),
                                       pending_gate_jobs=[])))
    with pytest.raises(ValueError, match="open work"):
        codex_chain.verified(folder, 2, box["crate"])
    with pytest.raises(ValueError, match="open work"):
        resume.inspect(box["env"], box["crate"], handoff)


@pytest.mark.parametrize("source,destination", [(" ", "x"), ("x", " "), (" ", " ")])
def test_independent_duplicates(box, source, destination):
    from agentik_core import continuity

    save(f"- [{destination}] item", OTHER)
    _, _, base = pinned(box, f"- [{source}] item")
    prior = (base, Path(NOTE).name, git("rev-parse", "HEAD:" + NOTE))
    with pytest.raises(ValueError, match="open work"):
        continuity.verify(OTHER, note("- [x] item").encode(), predecessor=prior)
    continuity.verify(OTHER, note("- [x] item\n- [x] item").encode(), predecessor=prior)


def test_interleaved_changes_keep_each_paths_open_work(box):
    from agentik_core import continuity

    save("- [ ] earlier", OTHER)
    _, _, base = pinned(box, "- [ ] original")
    prior = (base, Path(NOTE).name, git("rev-parse", "HEAD:" + NOTE))
    save("- [x] original\n- [ ] source change", NOTE)
    save("- [x] earlier\n- [ ] destination change", OTHER)
    save("- [x] destination change", NOTE)
    save("- [x] source change", OTHER)
    for draft in ("- [ ] source change", "- [ ] destination change"):
        with pytest.raises(ValueError, match="open work"):
            continuity.verify(OTHER, note(draft).encode(), predecessor=prior)
    continuity.verify(OTHER, note("- [ ] source change\n- [ ] destination change").encode(), predecessor=prior)


def test_indented_example_with_continuation_is_never_an_action():
    from agentik_core import continuity

    text = "## Next act\n    - [ ] example\n      #42 example detail\n\nCheck status."
    assert not continuity.open_lines(text)
    assert continuity.prose(text).split() == ["##", "Next", "act", "Check", "status."]
