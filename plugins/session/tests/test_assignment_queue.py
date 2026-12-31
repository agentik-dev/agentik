"""A cooperating private child never resumes or checkpoints the parked queue."""
import json
from pathlib import Path

import pytest

from _assignment_child import exit_child, reserved
from claude_session import assignment, resume
from test_continuity_matrix import pinned
from test_handoff_continuity import NOTE, _run, git, note, write
from test_handoff_continuity import box as box


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("operation", ["inspect", "inspect_json", "commit"])
def test_private_child_cannot_resume_or_checkpoint_queue(box, host, operation):
    _, incoming, head = pinned(box, "- [ ] parked work")
    parent = {**box["env"], **incoming}
    repo = box["crate"]
    handoff = Path(incoming["AGENTIK_HANDOFF"])
    prior = handoff.read_bytes()
    assert resume.inspect(parent, repo)["next_act"] == "verify results"
    source = box["tmp"] / "owner-only"
    source.write_text("private goal")
    source.chmod(0o600)
    pending = Path("work.txt")
    pending.write_text("pending work")
    newer = NOTE.replace("-1.md", "-2.md")
    with assignment.bind(repo, parent, host, source) as binding:
        for generation in (1, 2):
            claim = binding.claim
            child = binding.job_environment(claim, parent)
            # Claude assigns its own session ID after launching.
            if host == "claude":
                child["CLAUDE_CODE_SESSION_ID"] = "fixture-claude"
            with reserved(binding, claim) as (proc, pipe):
                binding.acknowledge(claim, proc, pipe)
                if generation == 1:
                    write(note("- [ ] unrelated").replace("verify results", "queued action"), newer)
                assert binding.context(claim) == "private goal"
                if operation == "commit":
                    args = ["checkpoint", "--commit", str(pending)]
                else:
                    args = ["resume", "--inspect"]
                    if operation == "inspect_json":
                        args.append("--json")
                rc, out, err = _run(box, *args, env=child)
                assert git("rev-parse", "HEAD") == head
                assert rc != 0 and "private assignment" in (out + err).lower(), (rc, out, err)
                assert "queued action" not in out + err and "private goal" not in out + err
                if operation == "inspect_json":
                    assert json.loads(out)["ok"] is False
                if generation == 1:
                    binding.checkpoint(claim, progress="continue private work")
                exit_child(proc)
            if generation == 1:
                binding.rotate(claim)
            else:
                binding.finish(claim)
    assert handoff.read_bytes() == prior and git("rev-parse", "HEAD") == head
    assert resume.inspect(parent, repo)["next_act"] == "verify results"
    assert resume.inspect(box["env"], repo)["next_act"] == "queued action"


def test_private_child_can_only_inspect_a_named_handoff(box):
    folder, incoming, _ = pinned(box, "- [ ] parked work")
    parent = {**box["env"], **incoming}
    source = box["tmp"] / "brief"
    source.write_text("private goal")
    source.chmod(0o600)
    with assignment.bind(box["crate"], parent, "codex", source) as binding:
        child = binding.job_environment(binding.claim, parent)
        handoff = incoming["AGENTIK_HANDOFF"]
        assert resume.inspect(child, box["crate"], handoff)["next_act"] == "verify results"
        # A stale handoff in the environment is never an explicit request.
        child.update(incoming)
        with pytest.raises(ValueError, match="Private assignment"):
            resume.inspect(child, box["crate"])
        with pytest.raises(ValueError, match="Private assignment"):
            resume.inspect(child, box["crate"], report="acknowledged")
        assert not (folder / "recovery-gen-2.json").exists()
        binding.stop()


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("operation", ["open", "adopt", "replace", "close", "named_close"])
def test_private_child_leaves_queue_charters_alone(box, host, operation):
    rc, out, err = _run(box, "charter", "open", "parked work")
    assert rc == 0, (out, err)
    parked = Path(out.strip())
    before = {p: p.read_bytes() for p in parked.parent.iterdir()}
    source = box["tmp"] / "brief"
    source.write_text("private goal")
    source.chmod(0o600)
    with assignment.bind(box["crate"], box["env"], host, source) as binding:
        child = binding.job_environment(binding.claim, box["env"])
        args = {
            "open": ["open", "private goal"],
            "adopt": ["open", "--continue", "private goal"],
            "replace": ["open", "--replace", "private goal"],
            "close": ["close", "--exit", "private result"],
            "named_close": ["close", str(parked), "--exit", "private result"],
        }[operation]
        rc, out, err = _run(box, "charter", *args, env=child)
        assert {p: p.read_bytes() for p in parked.parent.iterdir()} == before
        assert rc == 2 and "private assignment" in err.lower(), (out, err)
        assert "private goal" not in out + err and "private result" not in out + err
        assert _run(box, "charter", "check", str(parked), env=child)[0] == 0
        assert _run(box, "charter", "show", "--json", env=child)[0] == 0
        assert {p: p.read_bytes() for p in parked.parent.iterdir()} == before
        binding.stop()
    assert _run(box, "charter", "close", str(parked))[0] == 0


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_private_child_guidance_respects_the_stopping_point(box, host):
    from claude_session import rules

    source = box["tmp"] / "brief"
    source.write_text("private goal")
    source.chmod(0o600)
    with assignment.bind(box["crate"], box["env"], host, source) as binding:
        child = binding.job_environment(binding.claim, box["env"])
        rc, out, err = _run(box, "rules", env=child)
        assert rc == 0, err
        assert "private goal" not in out + err
        assert rules.WORK not in out and "private assignment" in out.lower()
        assert "pause" in out and "checkpoint --commit" not in out
        assert rules.MESSAGES in out
        if host == "codex":
            steps = rules.handoff_steps(child)
            assert steps in out and "supervisor" in steps and "--commit" not in steps
        binding.stop()
    assert rules.WORK in _run(box, "rules")[1]


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_private_child_cannot_start_unattended_queue(box, host):
    from claude_session import unattended

    repo = box["crate"]
    source = box["tmp"] / "brief"
    source.write_text("private goal")
    source.chmod(0o600)
    queue = repo / unattended.QUEUE
    queue.parent.mkdir(parents=True, exist_ok=True)
    queue.write_text("version: 1\nrows:\n  - id: parked-row\n    parked: true\n")
    seen = []

    def effects(env):
        return unattended.Fx(env=env, ps=lambda: "", say=seen.append,
                             popen=lambda *a, **kw: pytest.fail("unexpected child"))

    with assignment.bind(repo, box["env"], host, source) as binding:
        child = binding.job_environment(binding.claim, box["env"])
        with pytest.raises(unattended.UnattendedError, match="Private assignment"):
            unattended.run(repo, fx=effects(child))
        assert not seen and not unattended.runs_dir(child).exists()
        for command in ("status", "report"):
            rc, out, err = _run(box, "unattended", command, env=child)
            assert rc == 0 and "private goal" not in out + err
        binding.stop()
    assert unattended.run(repo, fx=effects(box["env"])) == 0
    assert unattended.runs_dir(box["env"]).is_dir()


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_private_child_cannot_commit_the_parked_charter(box, host):
    _, incoming, head = pinned(box, "- [ ] parked work")
    parent = {**box["env"], **incoming}
    source = box["tmp"] / "brief"
    source.write_text("private goal")
    source.chmod(0o600)
    message = box["tmp"] / "message"
    message.write_text("fixture update")
    Path("staged").write_text("unrelated")
    git("add", "staged")
    index = git("write-tree")
    write(note("- [ ] pending change"))
    parked = Path(NOTE).read_bytes()
    args = ("commit", NOTE, "--check", "touch checked", "--message-file", str(message))
    with assignment.bind(box["crate"], parent, host, source) as binding:
        child = binding.job_environment(binding.claim, parent)
        rc, out, err = _run(box, *args, env=child)
        assert git("rev-parse", "HEAD") == head
        assert git("write-tree") == index and Path(NOTE).read_bytes() == parked
        assert not Path("checked").exists()
        assert rc == 2 and "private assignment" in err.lower(), (rc, out, err)
        assert "private goal" not in out + err
        binding.stop()
    assert _run(box, *args, env=box["env"])[0] == 0
    assert Path("checked").exists() and git("rev-parse", "HEAD") != head
    assert git("diff", "--cached", "--name-only") == "staged"


@pytest.mark.parametrize("operation", ["queued", "in_job", "paths"])
def test_private_commit_refuses_before_reading_message_or_scheduling(box, operation, monkeypatch):
    from claude_session import commit, gate

    def unexpected(*args, **kwargs):
        pytest.fail("private commit reached message, queue or index")

    for name in ("_message", "_queued", "_core"):
        monkeypatch.setattr(commit, name, unexpected)
    env = {**box["env"], gate.PRIVATE_MARK: "1"}
    with pytest.raises(commit.Refused, match="Private assignment"):
        if operation == "paths":
            commit.commit_paths(str(box["crate"]), [NOTE], "fixture update", env)
        else:
            commit.commit(str(box["crate"]), [NOTE], "make check", "missing", env,
                          in_job=operation == "in_job")
