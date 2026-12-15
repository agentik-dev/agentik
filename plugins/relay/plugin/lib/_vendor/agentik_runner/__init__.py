"""agentik_runner: the runner core of the agentik suite.

What runs work lives here: the ``claude`` launch, worktrees, the check then the
merge, and restarts. A consumer never installs this package: it vendors it by
commit sha into its own ``plugin/lib/agentik_runner/`` with the core's
``scripts/vendor``, which writes a ``PIN`` naming the version and the full sha.

The package imports the Python standard library and itself, nothing else, at
any depth, lazy imports included (``tests/test_boundary.py`` proves it), and
runs on Python 3.9 and later.
"""

__version__ = "0.8.0"
