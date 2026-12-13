"""Wish-list row n609 (mh1c-session-aliases review 2 N3): the push guard's forms that only
review 2's probes covered, through the PreToolUse hook from another folder with a helper's
payload: the `=` form, several options together, the option after the repo, no `--`, and the
land and batch-merge `--timeout` forms. The hook runs under the g10 box's temp HOME; no command
runs.
"""
import pytest

from test_g10_push_guard import HELPER, box, _refused  # noqa: F401 (fixture)

CARS = "<A> b1 s1 m1"


@pytest.mark.parametrize("line", [
    "gate run --within=100 <A> -- git push",
    "gate run --label=x <A> -- git push",
    "gate run --within 100 --cpu 2 --mem 512 --light --wall 9 <A> -- git push",
    "gate run --lock a --lock b --label q <A> -- git push",
    "gate run --jvm --mem 512 <A> -- git push",
    "gate run --priority --within 100 <A> -- git push",
    "gate run --fresh --within 100 <A> -- git push",
    "gate run <A> --within 100 -- git push",
    "gate run --within 100 <A> git push origin main",
    "gate run --label git <A> -- git push",
])
def test_a_gate_run_push_in_an_armed_checkout_is_refused(box, line):  # noqa: F811
    _refused(box, "agentik session " + line, box.o, **HELPER)


@pytest.mark.parametrize("line", [
    f"gate land {CARS} --timeout 9 --push",
    f"gate land {CARS} --ti 9 --push",
    f"gate land {CARS} --t 9 --push",
    f"gate land {CARS} --wa 9 --push",
    f"gate land --timeout=9 {CARS} --push",
    f"gate batch-merge {CARS} b2 s2 m2 --timeout 9 --push",
    f"gate batch-merge --ti 9 --se x {CARS} b2 s2 m2 --pu",
    f"gate train {CARS} b2 s2 m2 --t 9 --push",
])
def test_a_land_or_batch_merge_push_with_a_timeout_is_refused(box, line):  # noqa: F811
    _refused(box, "agentik session " + line, box.o, **HELPER)
