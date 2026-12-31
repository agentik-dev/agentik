"""Synthetic inputs shared by the command tests."""
import io
import os
import subprocess
import tempfile
from pathlib import Path
from unittest import mock

SYSTEM_PATH = "/usr/bin:/bin"


def clean_env(home, *, root=None, path=SYSTEM_PATH, **extra):
    """Use real XDG defaults under HOME, or separate sibling directories for layer tests."""
    return {
        "HOME": home,
        "PATH": path,
        "XDG_CONFIG_HOME": os.path.join(root, "config") if root else os.path.join(home, ".config"),
        "XDG_STATE_HOME": os.path.join(root, "state") if root else os.path.join(home, ".local", "state"),
        "XDG_CACHE_HOME": os.path.join(root, "cache") if root else os.path.join(home, ".cache"),
        **extra,
    }


def workspace(case, prefix, *folders):
    tmp = tempfile.TemporaryDirectory(prefix=prefix)
    case.addCleanup(tmp.cleanup)
    root = os.path.realpath(tmp.name)
    for name in folders:
        os.makedirs(os.path.join(root, name))
    return root


def init_repo(path, home):
    subprocess.run(["git", "-C", path, "init", "-q"], env=clean_env(home), check=True)


def invoke(main, args, env, cwd):
    """Run the public parser with the same cwd and environment as its launcher fixture."""
    out, err = io.StringIO(), io.StringIO()
    old = os.getcwd()
    with mock.patch.dict(os.environ, env, clear=True):
        os.chdir(cwd)
        try:
            rc = main(list(args), out=out, err=err, env=env)
        finally:
            os.chdir(old)
    return rc, out.getvalue(), err.getvalue()



def executable(path, body):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body, encoding="utf-8")
    target.chmod(0o755)
    return str(target)


def doctor_read(checks):
    """A suite read containing just the supplied harness checks, with no sibling probes."""
    group = {"name": "harness", "checks": checks, "suite": True, "one": False,
             "nocmd": False, "exe": None, "source": None}
    failed = sum(c["status"] == "fail" for c in checks)
    warned = sum(c["status"] == "warn" for c in checks)
    return [group], failed, warned, len(checks), []
