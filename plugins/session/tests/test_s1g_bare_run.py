"""Row s1-git-embedded-bare-repository, fix brief of review 15 (F1): a whole unattended run in
the owner's own bare repository reads its pin and drops its stale tree records as at f2b2d7a09.
The pin (`rev-parse main^{commit}`) and `_drop_records`' `rev-parse --git-common-dir` name the
run's repository (`named=True`, design D4), as `stage` and `sha_lines` do. A repository's shape
planted at a checkout's top is never named by either: the checkout's own answers come back."""
import os
import shutil
import subprocess

from claude_session import unattended
from test_s1g_named_repository import checkout, git, hook, named, plant, starts  # noqa: F401
from test_u2 import _packet
from test_unattended import box  # noqa: F401  (box is a fixture)


def own_bare(box):
    """`box.repo` made the owner's bare repository: a bare clone holding `main`, the queue and
    packets beside it in the folder, as a run in a bare repository reads them."""
    bare = box.tmp / "own.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(box.repo), str(bare)], check=True)
    for d in ("relay", "design"):
        shutil.copytree(box.repo / d, bare / d)
    box.repo = bare
    return bare


def test_a_whole_run_in_the_owner_bare_repository_measures_its_as_main_line(box, starts):
    _packet(box, "green-row", "`true` exits 0; `true` as main")
    bare = own_bare(box)
    box.go([{"stream": "green.jsonl", "commit": True}], ["green-row"])
    (row,) = box.kind("row")
    assert (row["state"], row.get("reason")) == ("built", None), row
    (base,) = box.kind("baseline")
    assert [c["exit"] for c in base["lines"]] == [None, 0] and not base["lines"][1].get("error")
    (acc,) = box.kind("accept")
    assert [c["status"] for c in acc["lines"]] == ["green", "green"]
    pins = [a for a in starts if "main^{commit}" in a]
    assert pins and named(pins) == pins
    assert "unattended-pin-" not in git(bare, "worktree", "list")


def test_a_failed_remove_in_the_owner_bare_repository_leaves_no_record(tmp_path, monkeypatch):
    seed = checkout(tmp_path / "seed")
    bare = tmp_path / "own.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(seed), str(bare)], check=True)
    real = unattended._git

    def no_remove(cwd, *args, **kw):
        if args[:2] == ("worktree", "remove"):
            return subprocess.CompletedProcess(args, 1, "", "fatal: cannot remove")
        return real(cwd, *args, **kw)
    monkeypatch.setattr(unattended, "_git", no_remove)
    got, why = unattended.sha_lines(bare, git(bare, "rev-parse", "main"), [], {})
    assert why is None and got == []
    left = os.listdir(bare / "worktrees") if (bare / "worktrees").is_dir() else []
    assert left == []


def test_a_plant_at_a_checkout_top_is_never_named_by_the_pin_or_the_records(tmp_path, starts):
    """The plant holds another `main` and a `post-checkout`: the pin is the checkout's own, the
    records read are the checkout's, no start names the folder and nothing of the plant runs."""
    marker = tmp_path / "marker"
    top = checkout(tmp_path / "top")
    other = checkout(tmp_path / "other")
    (other / "b.txt").write_text("two\n")
    git(other, "add", "b.txt")
    git(other, "commit", "-q", "-m", "another")
    plant(other, top, marker)
    hook(top, marker)
    pin = unattended._out(top, "rev-parse", "--verify", "--quiet", "main^{commit}", named=True)
    assert pin == git(top, "rev-parse", "main") != git(other, "rev-parse", "main")
    tree = tmp_path / "t" / "tree"
    git(top, "worktree", "add", "-q", "--detach", str(tree), "main")
    shutil.rmtree(tree.parent)
    unattended._drop_records(top, os.path.realpath(tmp_path / "t") + os.sep)
    assert os.listdir(top / ".git" / "worktrees") == []
    assert named(starts) == [] and starts
    assert not marker.exists()
