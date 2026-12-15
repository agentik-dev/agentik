"""The list `main` holds, read from the repository's object store (row eg5-expect-hosts, R6).

`instructionguard` judges a file of a checkout or a worktree against the union of the list on
disk and the list `refs/heads/main:.claude/edit-gates` holds in the repository's common
directory, so replacing a worktree's list on disk (`git reset --hard`, a `cp` whose target sits
in a shell variable) never drops a pattern of `main`.

The hook spawns no process, so this module reads git's files itself: the top's `.git` entry (a
folder, or a file naming the git directory), the common directory (`commondir`), the ref
(a loose ref file, or `packed-refs`; a symbolic ref followed up to `REF_DEPTH`), and the
objects (loose, zlib-compressed; or in a pack, by its version 2 index, deltas applied up to
`DELTA_DEPTH`), with the object folders `objects/info/alternates` names. SHA-1 and SHA-256
repositories are read alike, the hash's length taken from the ref.

`main_list(top)` answers:
- `(None, None)`: no repository at `top`, no `refs/heads/main`, or `main` holds no list;
- `(bytes, None)`: the list's bytes;
- `(None, why)`: the list could not be read (a reftable ref store, a missing or damaged object,
  a list that is a symbolic link in `main`); the caller fails closed on it.
"""
from __future__ import annotations

import glob
import mmap
import os
import struct
import zlib

MAIN_REF = "refs/heads/main"
LIST_PARTS = (".claude", "edit-gates")
REF_DEPTH = 5
DELTA_DEPTH = 64
SMALL = 4096                      # a `.git` file, a ref file, `commondir`: read at most this
OBJECT_CAP = 32 * 1024 * 1024     # a commit, tree or delta base: inflated at most this
TYPES = {1: "commit", 2: "tree", 3: "blob", 4: "tag"}
_HEX = frozenset("0123456789abcdef")


class Unread(Exception):
    """The list cannot be read; `str(e)` says why."""


def _small(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read(SMALL)


def git_dir(top: str) -> str | None:
    """The git directory of the checkout `top`: its `.git` folder, or the folder a `.git` file
    names (`gitdir: <path>`, relative to `top`); None where there is none to read."""
    g = os.path.join(top, ".git")
    if os.path.isdir(g):
        return g
    if not os.path.isfile(g):
        return None
    try:
        text = _small(g).decode("utf-8", "replace")
    except OSError:
        return None
    if not text.startswith("gitdir:"):
        return None
    p = text[len("gitdir:"):].strip()
    d = os.path.normpath(p if os.path.isabs(p) else os.path.join(top, p))
    return d if os.path.isdir(d) else None


def common_dir(gitdir: str) -> str:
    """The common directory: the folder `commondir` names (relative to the git directory), or
    the git directory itself."""
    try:
        p = _small(os.path.join(gitdir, "commondir")).decode("utf-8", "replace").strip()
    except OSError:
        return gitdir
    if not p:
        return gitdir
    return os.path.normpath(p if os.path.isabs(p) else os.path.join(gitdir, p))


def _oid(s: str) -> str | None:
    s = s.strip()
    return s if len(s) in (40, 64) and set(s) <= _HEX else None


def resolve_ref(common: str, name: str = MAIN_REF, depth: int = 0) -> str | None:
    """The object id `name` points at, or None where the repository has no such ref."""
    if depth > REF_DEPTH:
        raise Unread(f"the ref {name} is a chain of more than {REF_DEPTH} symbolic refs")
    if os.path.lexists(os.path.join(common, "reftable")):
        raise Unread("the repository keeps its refs in a reftable, which this reader cannot read")
    loose = os.path.join(common, *name.split("/"))
    if os.path.isfile(loose):
        try:
            text = _small(loose).decode("ascii", "replace").strip()
        except OSError as e:
            raise Unread(f"the ref {name} cannot be read ({e.strerror or e})") from None
        if text.startswith("ref:"):
            return resolve_ref(common, text[4:].strip(), depth + 1)
        oid = _oid(text)
        if oid is None:
            raise Unread(f"the ref {name} holds no object id")
        return oid
    packed = os.path.join(common, "packed-refs")
    try:
        with open(packed, "rb") as f:
            for raw in f:
                line = raw.decode("utf-8", "replace").rstrip("\n")
                if not line or line[0] in "#^":
                    continue
                oid, _, ref = line.partition(" ")
                if ref == name:
                    if _oid(oid) is None:
                        raise Unread(f"packed-refs holds no object id for {name}")
                    return oid
    except FileNotFoundError:
        return None
    except OSError as e:
        raise Unread(f"packed-refs cannot be read ({e.strerror or e})") from None
    return None


def _varint_size(data: bytes, i: int) -> tuple:
    size, shift = 0, 0
    while True:
        if i >= len(data):
            raise Unread("a delta's header is cut short")
        c = data[i]
        i += 1
        size |= (c & 0x7F) << shift
        shift += 7
        if not c & 0x80:
            return size, i


def apply_delta(base: bytes, delta: bytes) -> bytes:
    """git's delta: the source size, the target size, then copy and insert instructions."""
    src, i = _varint_size(delta, 0)
    want, i = _varint_size(delta, i)
    if src != len(base):
        raise Unread("a delta's base has the wrong size")
    if want > OBJECT_CAP:
        raise Unread(f"an object is past {OBJECT_CAP} B")
    out = bytearray()
    n = len(delta)
    while i < n:
        op = delta[i]
        i += 1
        if op & 0x80:
            off = size = 0
            for k in range(4):
                if op & (1 << k):
                    off |= delta[i] << (8 * k)
                    i += 1
            for k in range(3):
                if op & (0x10 << k):
                    size |= delta[i] << (8 * k)
                    i += 1
            size = size or 0x10000
            if off + size > len(base):
                raise Unread("a delta copies past its base")
            out += base[off:off + size]
        elif op:
            out += delta[i:i + op]
            i += op
        else:
            raise Unread("a delta holds a zero instruction")
    if len(out) != want:
        raise Unread("a delta gives the wrong size")
    return bytes(out)


class _Pack:
    """One pack, by its version 2 index; both files mapped, read on demand."""

    def __init__(self, idx_path: str, hashlen: int):
        self.hashlen = hashlen
        with open(idx_path, "rb") as f:
            self.idx = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        if self.idx[:4] != b"\377tOc" or struct.unpack(">I", self.idx[4:8])[0] != 2:
            raise Unread(f"{os.path.basename(idx_path)} is no version 2 pack index")
        self.n = struct.unpack(">I", self.idx[8 + 255 * 4:8 + 256 * 4])[0]
        self.names = 8 + 256 * 4
        self.offsets = self.names + self.n * hashlen + self.n * 4
        self.large = self.offsets + self.n * 4
        with open(idx_path[:-4] + ".pack", "rb") as f:
            self.pack = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        if self.pack[:4] != b"PACK":
            raise Unread(f"{os.path.basename(idx_path)[:-4]}.pack is no pack")

    def find(self, oid: bytes) -> int | None:
        first = oid[0]
        lo = 0 if first == 0 else struct.unpack(">I", self.idx[8 + (first - 1) * 4:
                                                                 8 + first * 4])[0]
        hi = struct.unpack(">I", self.idx[8 + first * 4:8 + (first + 1) * 4])[0]
        h = self.hashlen
        while lo < hi:
            mid = (lo + hi) // 2
            at = self.idx[self.names + mid * h:self.names + (mid + 1) * h]
            if at == oid:
                off = struct.unpack(">I", self.idx[self.offsets + mid * 4:
                                                   self.offsets + mid * 4 + 4])[0]
                if off & 0x80000000:
                    k = off & 0x7FFFFFFF
                    off = struct.unpack(">Q", self.idx[self.large + k * 8:
                                                       self.large + k * 8 + 8])[0]
                return off
            if at < oid:
                lo = mid + 1
            else:
                hi = mid
        return None

    def _inflate(self, at: int, size: int) -> bytes:
        if size > OBJECT_CAP:
            raise Unread(f"an object is past {OBJECT_CAP} B")
        d = zlib.decompressobj()
        out, pos, buf = bytearray(), at, b""
        while len(out) <= size and not d.eof:
            if not buf:
                buf = self.pack[pos:pos + 65536]
                pos += len(buf)
                if not buf:
                    break
            out += d.decompress(buf, size + 1 - len(out))
            buf = d.unconsumed_tail
        if len(out) != size:
            raise Unread("a packed object's data has the wrong size")
        return bytes(out)

    def read(self, off: int, store, depth: int = 0) -> tuple:
        if depth > DELTA_DEPTH:
            raise Unread(f"a delta chain is longer than {DELTA_DEPTH}")
        p = self.pack
        c = p[off]
        kind, size, shift, i = (c >> 4) & 7, c & 15, 4, off + 1
        while c & 0x80:
            c = p[i]
            i += 1
            size |= (c & 0x7F) << shift
            shift += 7
        if kind in TYPES:
            return TYPES[kind], self._inflate(i, size)
        if kind == 6:                     # OFS_DELTA: the base by its distance back
            c = p[i]
            i += 1
            dist = c & 0x7F
            while c & 0x80:
                c = p[i]
                i += 1
                dist = ((dist + 1) << 7) | (c & 0x7F)
            btype, base = self.read(off - dist, store, depth + 1)
        elif kind == 7:                   # REF_DELTA: the base by its id
            boid = bytes(p[i:i + self.hashlen])
            i += self.hashlen
            btype, base = store.read(boid.hex(), depth + 1)
        else:
            raise Unread(f"a packed object of unknown type {kind}")
        return btype, apply_delta(base, self._inflate(i, size))


class Store:
    """The object folders of one common directory: its own, then the alternates it names."""

    def __init__(self, common: str, hashlen: int):
        self.hashlen = hashlen
        self.dirs = [os.path.join(common, "objects")]
        alt = os.path.join(common, "objects", "info", "alternates")
        try:
            with open(alt, "rb") as f:
                for raw in f.read(SMALL * 4).decode("utf-8", "replace").splitlines():
                    s = raw.strip()
                    if s and not s.startswith("#"):
                        self.dirs.append(os.path.normpath(
                            s if os.path.isabs(s) else os.path.join(common, "objects", s)))
        except OSError:
            pass
        self._packs = None

    def packs(self) -> list:
        if self._packs is None:
            self._packs = []
            for d in self.dirs:
                for idx in sorted(glob.glob(os.path.join(glob.escape(d), "pack", "*.idx"))):
                    try:
                        self._packs.append(_Pack(idx, self.hashlen))
                    except (OSError, ValueError, struct.error) as e:
                        raise Unread(f"the pack {os.path.basename(idx)} cannot be read "
                                     f"({getattr(e, 'strerror', None) or e})") from None
        return self._packs

    def read(self, oid: str, depth: int = 0) -> tuple:
        """(type, data) of the object `oid` (hex)."""
        for d in self.dirs:
            p = os.path.join(d, oid[:2], oid[2:])
            try:
                with open(p, "rb") as f:
                    raw = f.read()
            except FileNotFoundError:
                continue
            except OSError as e:
                raise Unread(f"the object {oid} cannot be read ({e.strerror or e})") from None
            try:
                data = zlib.decompressobj().decompress(raw, OBJECT_CAP + 64)
            except zlib.error:
                raise Unread(f"the object {oid} is damaged") from None
            head, nul, body = data.partition(b"\0")
            kind, _, size = head.decode("ascii", "replace").partition(" ")
            if not nul or not size.isdigit() or int(size) != len(body):
                raise Unread(f"the object {oid} is damaged or past {OBJECT_CAP} B")
            return kind, body
        want = bytes.fromhex(oid)
        for pk in self.packs():
            off = pk.find(want)
            if off is not None:
                try:
                    return pk.read(off, self, depth)
                except (IndexError, ValueError, zlib.error, struct.error):
                    raise Unread(f"the packed object {oid} is damaged") from None
        raise Unread(f"the object {oid} is in no object folder")


def _entry(tree: bytes, name: str, hashlen: int) -> tuple:
    """(mode, oid hex) of `name` in a tree, or (None, None)."""
    i, want = 0, name.encode("utf-8")
    while i < len(tree):
        sp = tree.index(b" ", i)
        nul = tree.index(b"\0", sp)
        mode, ename = tree[i:sp], tree[sp + 1:nul]
        oid = tree[nul + 1:nul + 1 + hashlen]
        i = nul + 1 + hashlen
        if ename == want:
            return mode.decode("ascii", "replace"), oid.hex()
    return None, None


def list_at(common: str, oid: str) -> bytes | None:
    """The bytes of `.claude/edit-gates` in the commit `oid`, or None where it holds none."""
    store = Store(common, len(oid) // 2)
    kind, body = store.read(oid)
    while kind == "tag":                  # a ref to an annotated tag: its object
        line = body.split(b"\n", 1)[0].decode("ascii", "replace")
        if not line.startswith("object "):
            raise Unread("a tag names no object")
        kind, body = store.read(line[7:].strip())
    if kind != "commit":
        raise Unread(f"{MAIN_REF} names a {kind}, not a commit")
    line = body.split(b"\n", 1)[0].decode("ascii", "replace")
    if not line.startswith("tree "):
        raise Unread("the commit names no tree")
    kind, tree = store.read(line[5:].strip())
    for k, part in enumerate(LIST_PARTS):
        try:
            mode, sub = _entry(tree, part, store.hashlen)
        except ValueError:
            raise Unread("a tree is damaged") from None
        if mode is None:
            return None
        last = k == len(LIST_PARTS) - 1
        if not last:
            if mode != "40000":
                return None
            kind, tree = store.read(sub)
            if kind != "tree":
                raise Unread(f"{part} is no tree")
            continue
        if mode == "120000":
            raise Unread("the list is a symbolic link in main")
        if not mode.startswith("100"):
            return None
        kind, blob = store.read(sub)
        if kind != "blob":
            raise Unread("the list is no blob")
        return blob
    return None


def main_list(top: str) -> tuple:
    """(the bytes of `refs/heads/main:.claude/edit-gates` of the repository at `top`, None),
    (None, None) where there is none, or (None, why) where it cannot be read."""
    gd = git_dir(top)
    if gd is None:
        return None, None
    common = common_dir(gd)
    try:
        oid = resolve_ref(common)
        if oid is None:
            return None, None
        return list_at(common, oid), None
    except Unread as e:
        return None, str(e)
    except (OSError, ValueError, IndexError, struct.error, zlib.error) as e:
        return None, f"the object store cannot be read ({type(e).__name__})"
