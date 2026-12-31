"""Path containment, display and staging for Spec files."""

import os


def inside(base: str, path: str, *, include_base: bool = False) -> bool:
    """Compare a resolved base with the destination reached through links."""
    real = os.path.realpath(path)
    return (include_base or real != base) and os.path.commonpath((base, real)) == base


def within(folder: str, path: str) -> bool:
    """True only for a strict descendant of folder."""
    return inside(os.path.realpath(folder), path)


def relative(line: str, base: str) -> str:
    """Strip a directory prefix from a path or path-prefixed diagnostic."""
    head = base.rstrip(os.sep) + os.sep
    return line[len(head):] if line.startswith(head) else line


def create_temp(folder: str, name: str) -> tuple[int, str]:
    """A new temp file beside `name` in `folder`: (descriptor, path)."""
    for n in range(100):
        path = os.path.join(folder, ".%s.%d.%d.tmp" % (name, os.getpid(), n))
        try:
            return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666), path
        except FileExistsError:
            continue
    raise OSError("no temp name is free in %s" % folder)


def write_all(fd: int, data: bytes, what: str) -> None:
    """Write a complete staged file, refusing a write that cannot advance."""
    view = memoryview(data)
    while view:
        count = os.write(fd, view)
        if not count:
            raise OSError("no progress writing " + what)
        view = view[count:]
    os.fsync(fd)
