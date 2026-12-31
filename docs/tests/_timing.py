"""One factor for every test's own time bound: the same bytes in each component, held equal by
the root's tests/test_timing_helper.py. AGENTIK_TEST_TIME_FACTOR sets it, 3 by default; with 1 a
test runs under the numbers it is written with. A value under 1, empty or no number is 3."""
import os


def scaled(seconds):
    try:
        factor = float(os.environ.get("AGENTIK_TEST_TIME_FACTOR", ""))
    except ValueError:
        factor = 3.0
    return seconds * (factor if 1 <= factor < float("inf") else 3.0)
