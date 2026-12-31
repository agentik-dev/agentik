"""Local file operations shared by the renderer and include writer."""
import os
import stat
import tempfile


def replace_bytes(path: str, data: bytes) -> None:
    """Limit regular file permissions to both the creation mask and the previous mode."""
    parent = os.path.dirname(os.path.abspath(path))
    with tempfile.TemporaryDirectory(dir=parent, prefix=".respeak-") as staging:
        # Even a mask that removes directory search must allow us to stage here.
        os.chmod(staging, 0o700)
        pending = os.path.join(staging, "pending")
        with open(pending, "xb") as stream:
            stream.write(data)
        try:
            old = os.lstat(path)
        except FileNotFoundError:
            pass
        else:
            if stat.S_ISREG(old.st_mode):
                mode = os.stat(pending).st_mode & old.st_mode & 0o666
                os.chmod(pending, mode)
        os.replace(pending, path)
