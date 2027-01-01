"""Scan the working copy, including additions and excluding Git-reported deletions."""
import subprocess
from tests._timing import scaled


def surface_files(root, env, *extra):
    def names(*flags):
        result = subprocess.run(
            ["git", "-C", root, "ls-files", "-z", *flags, "--", "plugin", "docs", *extra],
            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, check=True, timeout=scaled(30))
        return {name.decode("utf-8") for name in result.stdout.split(b"\0") if name}

    return sorted(names("--cached", "--others", "--exclude-standard") - names("--deleted"))
