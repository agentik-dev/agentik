"""`agentik session security-review` (packet sr1a-review-profile A3 to A7): a defensive,
read-only security review of the repo it runs in, started as `run` starts a chain, under the
`security-review` profile, with every helper pinned to `helpers.model` by the engine's own
variables and the review's files kept in a run's folder under the state root, outside every
repo. The task is said plainly in the first prompt: nothing here words a request to pass a
classifier or hides what the task is (design/38 §1, §4)."""
from __future__ import annotations

import errno
import json
import os
import re
import stat
import time
from pathlib import Path

PROFILE = "security-review"
SKILL = "session:security-review"
# A5: the first prompt's opening words, the task as it is.
TASK = ("This is a defensive security review of the owner's own repository, "
        "at the owner's request.")
RUN_VAR = "AGENTIK_SECURITY_RUN"
MODEL_VAR = "CLAUDE_CODE_SUBAGENT_MODEL"
FORCE_VAR = "CLAUDE_CODE_SUBAGENT_MODEL_FORCE"
# Ruling 4: the shape alone; the names are the review skill's (trust, secrets, input, supply,
# automation). G7: a slug opens on a letter and holds at most 32 characters.
SLUG = r"[a-z][a-z0-9-]{0,31}"
AREAS_RE = re.compile(rf"{SLUG}(,{SLUG})*")
HARDEN_LINE = ("security-review: --harden is recorded in the run (its run.json and the first "
               "prompt); the fixes it asks for are not built by this version")


# Review 2 F1: each run folder this process made, by its path: the (device, inode) of its
# `security/`, its repo's folder and its own, read from make's descriptors, for `unmake`.
_MADE: dict = {}


class Refused(Exception):
    """One line the verb prints before exit 2."""


def areas(text) -> list:
    """`--areas` as a list of distinct slugs; [] where none was given. Raises Refused."""
    if text is None:
        return []
    parts = str(text).split(",")
    if not AREAS_RE.fullmatch(str(text)) or len(set(parts)) != len(parts):
        raise Refused(f"--areas {str(text)[:80]!r} is refused; give one or more distinct "
                      "names joined by commas, each a letter a-z then up to 31 of a-z 0-9 -, "
                      "such as trust,secrets")
    return parts


def top(cwd) -> str:
    """The git top of `cwd`. Raises Refused outside a git repo."""
    from . import gitinfo
    rc, out = gitinfo._git(str(cwd), "rev-parse", "--show-toplevel")
    if rc != 0 or not out.strip():
        raise Refused("not inside a git repo; run it in the repo to review")
    return out.strip()


def _main_name(repo: str) -> str:
    """G3: the main worktree's basename, the folder that holds `--git-common-dir`, so a repo
    and its worktrees share one name; a bare repo, or a common dir git cannot name, the top's
    basename."""
    import subprocess
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        p = subprocess.run(["git", "-C", repo, "rev-parse", "--git-common-dir"], env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=10)
        out = p.stdout.rstrip("\n") if p.returncode == 0 else ""
    except (OSError, ValueError, subprocess.SubprocessError):
        out = ""
    common = Path(os.path.normpath(os.path.join(repo, out))) if out else None
    if common is not None and common.name == ".git" and common.parent.name:
        return common.parent.name
    return Path(repo).name


def folder_name(repo: str) -> str:
    """Ruling 2: `<the main worktree's basename>-<dev>-<ino>`, `gate.repo_key`'s ':' as '-'.
    The basename alone is cut to a file name's alphabet and 80 characters; the key is
    appended whole, so two repos never share a folder (G2)."""
    from . import gate
    base = re.sub(r"[^A-Za-z0-9._-]", "-", _main_name(repo))[:80]
    key = re.sub(r"[^A-Za-z0-9._-]", "-", gate.repo_key(repo))
    return f"{base}-{key}"


def _day_numbers(parent, day: str) -> list:
    try:
        names = os.listdir(parent)
    except OSError:
        return []
    return [int(n[len(day) + 1:]) for n in names
            if n.startswith(day + "-") and n[len(day) + 1:].isdigit()]


def planned(state, repo: str, day: str | None = None) -> Path:
    """The run's folder this start would make: `<state>/security/<name>/<day>-<n>`, `n` one
    past the day's highest. Makes nothing (ruling 6)."""
    day = day or time.strftime("%Y-%m-%d")
    parent = Path(state) / "security" / folder_name(repo)
    return parent / f"{day}-{max(_day_numbers(parent, day), default=0) + 1}"


def _no_folder(path) -> Refused:
    return Refused(f"{path} is a symbolic link or not a folder; the review's folders are made "
                   "under the state root and never through a link; remove it")


def _hold(parent_fd: int, name: str, path: Path) -> int:
    """G1: the folder `name` under `parent_fd`, opened without following a link and set to
    0700; a descriptor. Raises Refused at a link or anything that is no folder, before any
    mode is changed."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.ENOTDIR):
            raise _no_folder(path) from None
        raise Refused(f"{path} cannot be opened: {e.strerror}") from None
    os.fchmod(fd, 0o700)
    return fd


def _private_dir(parent_fd: int, name: str, path: Path) -> int:
    try:
        os.mkdir(name, 0o700, dir_fd=parent_fd)
    except FileExistsError:
        pass
    except OSError as e:
        raise Refused(f"{path} cannot be made: {e.strerror}") from None
    return _hold(parent_fd, name, path)


def make(state, repo: str, key: str, picked: list, harden: bool, helpers_model: str,
         day: str | None = None) -> Path:
    """A6: make the run's folder, each of its three folders 0700, `n` one past the day's
    highest (a folder that exists takes the next), and its `run.json`, 0600. G1: below the
    state root (which may be a link, the owner's choice) each folder is made and held by
    descriptor, never through a link; a link or a file at one of them is Refused."""
    day = day or time.strftime("%Y-%m-%d")
    Path(state).mkdir(parents=True, exist_ok=True)
    sec = Path(state) / "security"
    parent = sec / folder_name(repo)
    fds = [os.open(state, os.O_RDONLY | os.O_DIRECTORY)]
    try:
        fds.append(_private_dir(fds[-1], "security", sec))
        fds.append(_private_dir(fds[-1], parent.name, parent))
        n = max(_day_numbers(fds[-1], day), default=0) + 1
        while True:
            run = parent / f"{day}-{n}"
            try:
                os.mkdir(run.name, 0o700, dir_fd=fds[-1])
                break
            except FileExistsError:
                try:
                    st = os.stat(run.name, dir_fd=fds[-1], follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if not stat.S_ISDIR(st.st_mode):
                    raise _no_folder(run) from None
                n += 1
        fds.append(_hold(fds[-1], run.name, run))
        _MADE[str(run)] = [(st.st_dev, st.st_ino) for st in map(os.fstat, fds[1:])]
        doc ={"repo": repo, "key": key, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
               "areas": picked, "harden": bool(harden), "helpers_model": helpers_model}
        fd = os.open("run.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
                     dir_fd=fds[-1])
        with os.fdopen(fd, "w") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(json.dumps(doc, indent=2) + "\n")
    finally:
        for fd in fds:
            os.close(fd)
    return run


def held(state, name: str) -> str | None:
    """G4: the chain `name`'s lock read before the run's folder is made: one line where
    another start holds it, None where it is free or not there yet. Makes nothing."""
    import fcntl
    from . import chain
    home = chain.home(state, name)
    if home is None:
        return None
    try:
        fd = os.open(home / "lock", os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            return f"the chain {name} already runs (its lock {home / 'lock'} is held)"
        fcntl.flock(fd, fcntl.LOCK_UN)
        return None
    finally:
        os.close(fd)


def _same(fd: int, made) -> bool:
    st = os.fstat(fd)
    return (st.st_dev, st.st_ino) == made


def unmake(run) -> None:
    """G4: a start refused after the make removes a run folder that holds its `run.json`
    alone; the folders above it stay. Never raises. Review 2 F1: it removes by descriptor,
    each folder opened without following a link from the state root down, and removes
    nothing where a folder on the way is a link or is not the folder the make made."""
    run = Path(run)
    made = _MADE.pop(str(run), None)
    if made is None:
        return
    fds = []
    try:
        fds.append(os.open(run.parent.parent.parent, os.O_RDONLY | os.O_DIRECTORY))
        for name, ident in zip(("security", run.parent.name, run.name), made):
            fds.append(os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                               dir_fd=fds[-1]))
            if not _same(fds[-1], ident):
                return
        if os.listdir(fds[-1]) != ["run.json"]:
            return
        os.unlink("run.json", dir_fd=fds[-1])
        st = os.stat(run.name, dir_fd=fds[-2], follow_symlinks=False)
        if (st.st_dev, st.st_ino) == made[-1]:
            os.rmdir(run.name, dir_fd=fds[-2])
    except OSError:
        pass
    finally:
        for fd in fds:
            os.close(fd)


def prompt(folder, picked: list, harden: bool) -> str:
    """A5: the verb's first prompt, one line, the task's words first."""
    return (f"{TASK} Run the skill {SKILL} on it. The run's folder, outside the repository, "
            f"is {folder}; go on from its INDEX.md where one is there. "
            f"Areas: {','.join(picked) or 'all'}. Mode: {'harden' if harden else 'report'}.")


def names(helpers_model: str, folder) -> dict:
    """A4: what every start of the chain carries, in the dry line's order (the profile first)."""
    return {"CLAUDE_SESSION_PROFILE": PROFILE, MODEL_VAR: helpers_model, FORCE_VAR: "1",
            RUN_VAR: str(folder)}


class Unread(Exception):
    """sr1b G2: a helper's transcript not read whole; the rule denies on it, never passes."""


class _Cut(Unread):
    """X1: a file's last line, ended by no newline, is not JSON: it may be still being written."""


# sr1b ruling 4: every spawn reads every helper's file again, with no cache, to this bound.
HELPER_BOUND = 64 << 20
# Review 2 X1: the wait in seconds before a cut file is read again, and one call's re-reads in all.
REREAD_WAIT = 0.02
REREADS = 5
REREAD_LIMIT = 1.0  # X5: no re-read starts once the call has taken this many seconds
CALL_LIMIT = 3.0  # Y2: the seconds one call may take, under the hook's timeout of 5


def matches(model, pin: str) -> bool:
    """sr1b P3: the pin, or the pin followed by `-` and digits (a dated spelling)."""
    tail = model[len(pin) + 1:] if isinstance(model, str) else ""
    return isinstance(model, str) and (model == pin or (
        model.startswith(pin + "-") and tail.isascii() and tail.isdigit()))


_SHOWN = re.compile(r"[^A-Za-z0-9_.:/-]")


def shown(text: object, limit: int = 128) -> str:
    """sr1b review 1 V3: a file's name or path as a printed line may hold it: every character
    but a letter, a digit and `_.:/-` replaced by `?` (a newline, an escape, a space), cut to
    `limit`, so the line stays one line and plants no words."""
    return _SHOWN.sub("?", str(text))[:limit] or "?"


def _helper_names(sub: Path) -> list:
    """X3: the sorted names `agent-*.jsonl` in `sub`; none only where nothing at all is at
    `sub`, not even a link. Unread where it cannot be listed for any other reason."""
    try:
        with os.scandir(sub) as found:
            return sorted(e.name for e in found
                          if e.name.startswith("agent-") and e.name.endswith(".jsonl"))
    except OSError as e:
        why = e
    if isinstance(why, FileNotFoundError):
        try:
            os.lstat(sub)
        except FileNotFoundError:
            return []
        except OSError as e:
            why = e
    raise Unread(f"the helpers' folder cannot be listed ({type(why).__name__})")


def _helper_bytes(f: Path, total: int) -> tuple:
    """V4: (the bytes of helper file `f`, the running total), read only where `f` is a
    regular file, opened without following a link and without blocking; Unread else. X2:
    exactly up to the size `fstat` gave, Unread where the file ends before it."""
    try:
        fd = os.open(f, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError as e:
        raise Unread(f"{shown(f.name)} unreadable ({type(e).__name__})") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise Unread(f"{shown(f.name)} is not a regular file")
        total += st.st_size
        if total > HELPER_BOUND:
            raise Unread(f"the helpers' files pass {HELPER_BOUND >> 20} MB together")
        chunks, left = [], st.st_size
        while left:
            b = os.read(fd, min(1 << 20, left))
            if not b:
                raise Unread(f"{shown(f.name)} ended before its size")
            chunks.append(b)
            left -= len(b)
        return b"".join(chunks), total
    except OSError as e:
        raise Unread(f"{shown(f.name)} unreadable ({type(e).__name__})") from None
    finally:
        os.close(fd)


def _line_model(raw: bytes, name: str, cut: bool):
    """V1: the model id an `assistant` line names, None for any other line; Unread where the
    line is not a JSON object of UTF-8 text, or an `assistant` line's model is not a text.
    X1: _Cut where it is not JSON of UTF-8 text and `cut`, a last line ended by no newline."""
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise (_Cut if cut else Unread)(
            f"{name} holds a line that is not JSON of UTF-8 text") from None
    if not isinstance(obj, dict) or not isinstance(obj.get("type", ""), str):
        raise Unread(f"{name} holds a line whose type is not a text")
    if obj.get("type") != "assistant":
        return None
    msg = obj.get("message")
    m = msg.get("model") if isinstance(msg, dict) else None
    if not (isinstance(m, str) and m):
        raise Unread(f"{name} holds an assistant line whose model is not a text")
    return m


def _in_time(began: float) -> None:
    """Y2: Unread where the call that began at `began` has taken more than CALL_LIMIT."""
    if time.monotonic() - began > CALL_LIMIT:
        raise Unread("the helpers' files take too long to read")


def _file_models(data: bytes, name: str, began: float) -> list:
    """The model ids a helper file's `data` names, first seen first, `<synthetic>` skipped.
    A blank line is skipped, but never a last line ended by no newline (X1). Y2: the call's
    time is checked every 1,000 lines, blank ones among them."""
    lines, ids = data.splitlines(), []
    open_at = -1 if data.endswith((b"\n", b"\r")) else len(lines) - 1
    for i, raw in enumerate(lines):
        if i % 1000 == 0:
            _in_time(began)
        if not raw.strip() and i != open_at:
            continue
        m = _line_model(raw, name, i == open_at)
        if m is not None and m != "<synthetic>" and m not in ids:
            ids.append(m)
    return ids


def helper_models(transcript_path) -> dict:
    """sr1b G2, P2: {agent id: [model ids, first seen first]} of each helper of the session
    whose transcript is `transcript_path`, found as the meter finds them
    (`<its folder>/<its stem>/subagents/agent-*.jsonl`; a helper's own file names its
    folder): every `assistant` line's `message.model`, `<synthetic>` skipped, no content
    kept. A helper with no model line yet (every line read, none an assistant's) is left out.
    Raises Unread where the transcript is not an absolute path to a regular file (V2), the
    helpers' folder is there but cannot be listed (X3), a helper's file is not a regular file
    or a line of it cannot be read (V1, V4), or the files pass HELPER_BOUND together. A file
    whose last line is cut is read again, whole, after REREAD_WAIT, REREADS times in one call
    over all its helpers, each started within REREAD_LIMIT of the call's start (X5), the
    whole call within CALL_LIMIT (Y2); then Unread (X1). A re-read must start with all the
    bytes of the read before it, so nothing read is forgotten; else Unread (Y1). Each file
    counts once to the bound, by its last read. The proof fails closed."""
    began = time.monotonic()
    if not (isinstance(transcript_path, str) and os.path.isabs(transcript_path)):
        raise Unread("the transcript path is not an absolute path")
    try:
        if not stat.S_ISREG(os.lstat(transcript_path).st_mode):
            raise Unread("the transcript path names no regular file")
    except (OSError, ValueError):
        raise Unread("the transcript path names no file") from None
    path = Path(transcript_path)
    sub = (path.parent if path.parent.name == "subagents"
           else path.parent / path.stem / "subagents")
    out, before, left = {}, 0, REREADS
    for f in [sub / n for n in _helper_names(sub)]:
        last = b""
        while True:
            _in_time(began)
            data, total = _helper_bytes(f, before)
            if not data.startswith(last):
                raise Unread(f"{shown(f.name)} was changed while it was read")
            last = data
            try:
                ids = _file_models(data, shown(f.name), began)
                break
            except _Cut:
                if not left:
                    raise
                left -= 1
                time.sleep(REREAD_WAIT)
                if time.monotonic() - began >= REREAD_LIMIT:
                    raise
        before = total
        if ids:
            out[f.stem[len("agent-"):]] = ids
    return out


def claude_args(given: list, folder, effort, first_prompt: str) -> list:
    """A4: `--add-dir <folder>` first, the owner's arguments, `--effort <effort>` where they
    name none, the verb's prompt last. Raises Refused where the owner's arguments carry a first
    prompt or `--model` (G6: the profile pins it), or an option would read the prompt as its
    value."""
    from . import chain
    if any(str(a) == "--model" or str(a).startswith("--model=") for a in given):
        raise Refused("--model is refused; the security-review profile pins the model")
    gap = chain.prompt_gap(given)
    if gap is None:
        raise Refused("a first prompt after -- is refused; the review's own prompt is its "
                      "sitting's; give claude's options alone")
    if gap:
        raise Refused(f"{gap} takes every argument after it as its value; write "
                      f"{gap}=<value>")
    named = any(str(a) == "--effort" or str(a).startswith("--effort=") for a in given)
    out = ["--add-dir", str(folder), *given,
           *([] if named or not effort else ["--effort", str(effort)])]
    if chain.prompt_gap([*out, "x"]) is not None:
        raise Refused("claude's options would read the review's prompt as a value; write "
                      "each list option as --name=<value>")
    return out + [first_prompt]
