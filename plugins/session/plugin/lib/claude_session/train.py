"""train: two or more ready branches of one repo landed as one gate job; the steps are
`agentik_runner.train`, bound here to session's check proof (r1-m5-land-train)."""

from agentik_runner import train as _runner
from agentik_runner.train import (
    USAGE as USAGE, Car as Car, log_lines as log_lines, ready_car as ready_car,
    red_after as red_after, shape as shape,
)

from . import land


def scratch_add(repo, path, m0, linked, checks=None):
    """`agentik_runner.train.scratch_add`, its seam object session's check proof by default."""
    return _runner.scratch_add(repo, path, m0, linked,
                               checks=land.SessionChecks() if checks is None else checks)


def train(repo, cars: list[Car], name: str, log=None, root=None, gid=None, checks=None) -> int:
    """`agentik_runner.train.train`, its seam object session's check proof by default."""
    return _runner.train(repo, cars, name, log, root, gid,
                         checks=land.SessionChecks() if checks is None else checks)


def main(argv: list[str], log=None, root=None, gid=None, checks=None) -> int:
    """`agentik_runner.train.main`, its seam object session's check proof by default."""
    return _runner.main(argv, log, root, gid,
                        checks=land.SessionChecks() if checks is None else checks)
