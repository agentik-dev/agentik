"""agentik_runner: the runner core of the agentik suite.

What runs work lives here: the ``claude`` launch, worktrees, the check then the
merge, and restarts. A consumer never installs this package: the root's
``make build-plugins`` copies it into the consumer's bundle,
``plugin/lib/_vendor/agentik_runner/``, from this tree, and the root's
``build-plugins --check`` holds each bundle equal to this package.

The package imports the Python standard library and itself, nothing else, at
any depth, lazy imports included (``tests/test_boundary.py`` proves it), and
runs on Python 3.9 and later.
"""

__version__ = "0.10.0"
