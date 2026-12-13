#!/usr/bin/env python3
"""The suite: `tests/run.py [module ...]`.

Discovers `tests` from the repository root when no module is named, else loads
the named modules (`tests.test_guard`), runs them with
`TextTestRunner(verbosity=1)`, and exits 1 on a failure or an error, 0 when the
suite passes. It writes no compiled copies beside the source.
"""
import os
import sys
import unittest

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    sys.path.insert(0, ROOT)
    loader = unittest.TestLoader()
    if argv:
        suite = loader.loadTestsFromNames(argv)
    else:
        suite = loader.discover(os.path.join(ROOT, "tests"), top_level_dir=ROOT)
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
