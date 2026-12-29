"""Exercise local gate routing through the real queue and inbox in temporary state."""
import json
import os
import subprocess
from contextlib import ExitStack
from pathlib import Path

import pytest

from _assignment_child import exit_child, reserved, stub
from claude_session import assignment, gate, resolver
from test_assignment import brief as brief


def setup_repo(repo):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

    git("init", "-q", "-b", "topic")
    git("-c", "user.name=test", "-c", "user.email=test", "commit", "-qm", "base", "--allow-empty")
    return git("rev-parse", "HEAD")


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_child_routes_jobs_from_its_own_environment(brief, host):
    repo, source = brief
    head = setup_repo(repo)
    root = resolver.state_dir(os.environ)
    parent = dict(PATH=os.environ["PATH"], HOME=str(repo.parent),
                  XDG_STATE_HOME=os.environ["XDG_STATE_HOME"],
                  PYTHONPATH=str(Path(assignment.__file__).resolve().parents[1]),
                  AGENTIK_HOST="codex", AGENTIK_CHAIN="parked", AGENTIK_CHAIN_GEN="99",
                  AGENTIK_CODEX_CHAIN="prior", CLAUDE_SESSION_CHAIN="other",
                  CODEX_THREAD_ID="prior", CLAUDE_CODE_SESSION_ID="old",
                  AGENTIK_HANDOFF="old", AGENTIK_CODEX_WORK="parked prompt",
                  CLAUDE_SESSION_GATE_JOB="unrelated")
    with assignment.bind(repo, parent, host, source) as binding:
        first = binding.claim
        for generation in (1, 2):
            claim = binding.claim
            env = binding.job_environment(claim, parent)
            assert parent["AGENTIK_CHAIN"] == "parked"
            assert env["AGENTIK_HOST"] == host
            assert env["AGENTIK_CHAIN_GEN"] == str(generation)
            assert not env.keys() & {"AGENTIK_HANDOFF", "AGENTIK_CODEX_WORK", gate.JOB_MARK,
                                     "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"}
            assert "private goal" not in str(env) and claim.nonce not in str(env)
            with ExitStack() as stack:
                proc, pipe = binding.reserve(claim, lambda writer: stack.enter_context(
                    stub(writer, "enqueue", env=env, state=root)))
                binding.acknowledge(claim, proc, pipe)
                binding.checkpoint(claim, progress="only this task")
                exit_child(proc)
            successor = binding.rotate(claim)
            jobs = gate.entries(root, strict=True)
            assert len(jobs) == generation
            assert all(j["chain"] == binding.job_address and j["expected_sha"] == head
                       for j in jobs)
            assert {j["job_id"] for j in binding.job_evidence(successor)} == {j["id"] for j in jobs}
            with pytest.raises(assignment.Refused):
                binding.job_environment(first, parent)
        binding.stop()


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_private_route_requires_same_state_and_no_foreign_session(brief, host):
    repo, source = brief
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, host, source) as binding:
        first = binding.claim
        with pytest.raises(assignment.Refused):
            binding.job_environment(first, dict(os.environ, XDG_STATE_HOME=str(repo.parent)))
        for key in ("CLAUDE_SESSION_HELPER", "CLAUDE_SESSION_DEPTH", "RELAY_ROW"):
            with pytest.raises(assignment.Refused):
                binding.job_environment(first, {**os.environ, key: "1"})
        gate.write_sitting(root, binding.job_address, "other-session", 1800000000)
        with pytest.raises(assignment.Refused):
            binding.job_environment(first, os.environ)
        binding.stop()


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("when", ["before", "after"])
def test_private_result_delivered_across_checkpoint(brief, host, when):
    repo, source = brief
    head = setup_repo(repo)
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, host, source) as binding:
        first = binding.claim
        with reserved(binding, first) as (proc, pipe):
            binding.acknowledge(first, proc, pipe)
            # No inherited launch variables, real jobs or runner.
            env = {"AGENTIK_HOST": host, "AGENTIK_CHAIN": "private-" + first.assignment}
            job = gate.enqueue(root, repo, ["fixture"], env, [], 60, "", None, 1800000000)
            assert job["chain"] == binding.job_address
            assert job["expected_sha"] == head
            if when == "after":
                binding.checkpoint(first, progress="verify")
            fx = gate.Fx(env={"HOME": str(repo.parent)}, post=lambda *a: pytest.fail("notification"))
            gate._finish(root, fx, {}, dict(job, head=head), 0, 1800000001, 1800000002, False)
            assert not gate.entries(root)
            assert gate.chain_count(root, binding.job_address) == 1
            notice = gate.chain_inbox(root, job["chain"]) / (job["id"] + ".json")
            original = notice.read_bytes()
            if when == "before":
                binding.checkpoint(first, progress="verify")
            exit_child(proc)
        successor = binding.rotate(first)
        assert binding.job_evidence(successor) == [
            dict(job_id=job["id"], branch="topic", expected_sha=head, state="finished", exit=0)]
        assert gate.chain_count(root, binding.job_address) == 1
        assert notice.read_bytes() == original
        binding.stop()


@pytest.mark.parametrize("change", ["chain", "id", "repo", "exit", "head", "kind", "missing"])
@pytest.mark.parametrize("explicit", [True, False])
def test_unverified_delivery_cannot_pin_a_result(brief, change, explicit):
    repo, source = brief
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, "codex", source) as binding:
        claim = binding.claim
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)
            job = dict(id="20261218-101112-7", repo=str(repo), chain=binding.job_address,
                       head="a" * 40, expected_sha="a" * 40, branch="topic", exit=0)
            notice = gate.inbox_write(root, None, job)
            if change != "missing":
                result = gate.result_path(root, job["id"])
                result.parent.mkdir(parents=True, exist_ok=True)
                result.write_text(json.dumps(job))
                changed = json.loads(notice.read_text())
                changed[change] = False if change == "exit" else "other"
                notice.write_text(json.dumps(changed))
            with pytest.raises(assignment.Refused, match="delivered"):
                binding.checkpoint(claim, progress="verify", jobs=[job["id"]] if explicit else [])
            assert binding.job_evidence(claim) == []
            assert notice.exists()
            exit_child(proc)
