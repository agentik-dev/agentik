"""Activation journal, installer interlock and pruning pins. Hook checks never import SQLite."""
import base64
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import tempfile

CLIENTS = ("agentik-session", "agentik-harness")
# Mirror the installer's derivation from its package. Recovery cannot import
# a client installation that it may be in the middle of restoring.
LEGACY_SESSION = "claude_session".replace("_", "-")


def state(env):
    return Path(env.get("XDG_STATE_HOME") or Path(env["HOME"]) / ".local/state")


def journal(env):
    return state(env) / "agentik-activation/journal.json"


def read(env, *, hook=False):
    path = journal(env)
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(mode):
        raise ValueError("invalid activation journal file")
    if hook:
        # A launcher snapshot can be large. Defer oversized journals to install-cli.
        with path.open("rb") as stream:
            data = stream.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024:
            raise ValueError("activation journal too large for hook")
    else:
        data = path.read_bytes()
    record = json.loads(data)
    if not isinstance(record, dict) or record.get("status") not in ("open", "closed", "rolled-back"):
        raise ValueError("invalid activation journal")
    return record


def _saved_file(saved):
    if saved is None:
        return
    if not isinstance(saved, dict):
        raise ValueError("invalid saved activation file")
    if (set(saved) == {"link"} and isinstance(saved["link"], str)
            and saved["link"] and "\0" not in saved["link"]):
        return
    if (set(saved) != {"mode", "bytes"} or type(saved["mode"]) is not int
            or not 0 <= saved["mode"] <= 0o7777 or not isinstance(saved["bytes"], str)):
        raise ValueError("invalid saved activation file")
    data = base64.b64decode(saved["bytes"], validate=True)
    if base64.b64encode(data).decode() != saved["bytes"]:
        raise ValueError("invalid saved activation bytes")
    return data


def migration_record(env, path):
    """Authorize the writer only at the durable step 4 boundary, with a way back."""
    record = read(env)
    marks = [["activate", i, side] for i in range(1, 5) for side in ("before", "after")][:-1]
    if (not record or record["status"] != "open" or record["marks"] != marks
            or record["db"] != os.path.abspath(path) or record["previous"] != 2):
        raise ValueError("missing step 4 activation record")
    validate_recovery(env, record)
    return record


def activation_writer(env, path):
    """Return the digest recorder only for this store's open activation."""
    from . import state_db
    try:
        entry = migration_record(env, path)
    except state_db.READ_ERRORS + (KeyError, TypeError, AttributeError):
        raise state_db.Unavailable(
            "state migrate needs an open activation; run scripts/activate-store") from None

    def save(value):
        dest = os.path.abspath(path) + ".pre-schema3.bak"
        with contextlib.closing(state_db._open_readonly(dest, state_db._regular(dest))) as copy:
            before = state_db.digest(copy)
        if read(env) != entry:
            raise state_db.Unavailable("activation changed during migration")
        write(env, dict(entry, digest=value, backup_digest=before))

    return save


def _validate_marks(record):
    forward = [["activate", i, edge] for i in range(1, 8) for edge in ("before", "after")]
    rollback = [["rollback", step, edge] for step in ("store", "launchers", "plugin", "finish")
                for edge in ("before", "after")]
    marks = record["marks"]
    if not isinstance(marks, list) or marks[:5] != forward[:5]:
        raise ValueError("missing activation marks")
    # Activation has one prefix. Each retry starts rollback again at the store.
    step = 0
    sequence = forward
    for mark in marks:
        if mark == rollback[0]:
            sequence = rollback
            step = 0
        if step >= len(sequence) or mark != sequence[step]:
            raise ValueError("inconsistent activation marks")
        step += 1
    expected = "open"
    if step == len(sequence):
        expected = "closed" if sequence is forward else "rolled-back"
    if record["status"] != expected:
        raise ValueError("inconsistent activation status")


def _validate_launcher(data, folder):
    """Bind a saved primary launcher to the exact tree kept by the pruners."""
    import shlex

    if not data or len(data) > 65536 or b"\0" in data:
        raise ValueError("invalid saved launcher")
    text = data.decode("utf-8")
    # Both installer writers use shlex.quote. Reject extra assignments even
    # when a reader that takes the first match would still find this pin.
    line = re.search(r"^(TREE|CODE)=(.*)$", text, re.M)
    if not line or text.count("TREE=") + text.count("CODE=") != 1:
        raise ValueError("missing or ambiguous launcher tree")
    name, value = line.groups()
    if value == shlex.quote(folder):
        return
    # Older CODE launchers can have a literal double-quoted directory.
    if name == "CODE" and not any(c in folder for c in '"$`\\') and value == '"' + folder + '"':
        return
    raise ValueError("saved launcher does not match rollback runner tree")


def validate_recovery(env, record):
    """Check the complete recovery set before either store operation."""
    home = Path(env["HOME"]).resolve()
    required = {"id", "home", "db", "previous", "status", "marks", "old", "commit", "market",
                "key", "version", "market_file", "original", "files", "trees", "session_marker"}
    optional = {"digest", "backup_digest", "schema", "evidence"}
    if (not required <= record.keys() <= required | optional or record["home"] != str(home)
            or record["previous"] not in (None, 2) or not Path(record["db"]).is_absolute()
            or not re.fullmatch("[0-9a-f]{24}", record["id"])):
        raise ValueError("invalid activation recovery record")
    _validate_marks(record)
    for key in ("old", "commit"):
        if not re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", record[key]):
            raise ValueError("invalid activation revision")
    market = record["market"]
    if (not market or record["key"] != "session@" + market or not record["version"]
            or not isinstance(record["version"], str) or not Path(record["market_file"]).is_absolute()
            or Path(record["market_file"]).parts[-2:] != (".claude-plugin", "marketplace.json")):
        raise ValueError("missing plugin recovery data")
    original = json.loads(_saved_file(record["original"]))
    source, = [p["source"] for p in original["plugins"] if p["name"] == "session"]
    if (original["name"] != market or not isinstance(source, dict)
            or source.get("source") != "git-subdir"
            or source.get("path", "").strip("/") != "plugins/session/plugin"):
        raise ValueError("invalid saved marketplace")
    bindir = home / ".local/bin"
    paths = {str(bindir / name) for name in (*CLIENTS, "agentik", "akt", LEGACY_SESSION)}
    paths.add(str(state(env) / "agentik-harness/install-needed"))
    files = record["files"]
    if not isinstance(files, dict) or set(files) != paths or record["db"] in paths:
        raise ValueError("incomplete launcher recovery data")
    # Session owns its directory names. The journal cannot supply a path for this marker.
    marker = record["session_marker"]
    if (not isinstance(marker, dict) or set(marker) != {"role", "saved"}
            or marker["role"] not in ("current", "legacy")):
        raise ValueError("invalid Session marker")
    _saved_file(marker["saved"])
    saved = {path: _saved_file(value) for path, value in files.items()}
    trees = record["trees"]
    expected = [tool for tool in CLIENTS if files[str(bindir / tool)] is not None]
    if (not isinstance(trees, dict) or len(trees) != len(expected)
            or any(tool not in trees.values() for tool in expected)):
        raise ValueError("missing or inconsistent rollback trees")
    for folder, tool in trees.items():
        tree = Path(folder)
        runner = tree / tool
        share = home / ".local/share" / tool
        if (str(tree) != folder or tree.parent != share or tree.is_symlink()
                or tree.resolve().parent != share.resolve() or runner.is_symlink()
                or not runner.is_file() or not os.access(runner, os.R_OK)):
            raise ValueError("invalid rollback runner tree")
        _validate_launcher(saved[str(bindir / tool)], folder)


def sync(folder):
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def replace(path, data, mode=0o600):
    """Write and flush a complete file, then persist the rename."""
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
        os.replace(name, path)
        sync(path.parent)
    finally:
        Path(name).unlink(missing_ok=True)


def write(env, record):
    replace(journal(env), json.dumps(record, sort_keys=True).encode())


@contextlib.contextmanager
def exclusive(env):
    """One activation or delivery per home. The lock itself creates no file."""
    fd = os.open(env["HOME"], os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise OSError("another activation or delivery is in progress") from None
        yield
    finally:
        os.close(fd)


def evidence(path):
    """Metadata for an unchanged, quiescent main file. A WAL may supersede it."""
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode):
        return None
    for suffix in ("-wal", "-journal"):
        try:
            side = os.lstat(str(path) + suffix)
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(side.st_mode) or side.st_size:
            return None
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def hold(env, *, explicit=False):
    """Only an explicit update can inspect the current schema through SQLite."""
    if not env.get("HOME"):
        return None
    try:
        record = read(env, hook=not explicit)
        if record and record["status"] in ("open", "rolled-back"):
            return "activation is " + record["status"] + ", use scripts/activate-store"
        path = env.get("AGENTIK_STATE_DB") or str(state(env) / "agentik/state.db")
        if path.startswith("~/"):
            path = os.path.join(env["HOME"], path[2:])
        path = os.path.abspath(path)
        try:
            mode = os.lstat(path).st_mode
        except FileNotFoundError:
            return None
        if (not record or record.get("db") != path or not stat.S_ISREG(mode)
                or record.get("home") != str(Path(env["HOME"]).resolve())
                or record.get("marks", [])[-1:] != [["activate", 7, "after"]]):
            return "store needs confirmed schema 3 activation, use scripts/activate-store"
        if not explicit:
            saved = record.get("evidence")
            if saved and record.get("schema") == 3 and saved == evidence(path):
                return None
            return "activation needs a current schema check, run install-cli"
        from . import state_db
        try:
            if state_db.version(path) == 3:
                return None
        except state_db.StateError:
            return "cannot verify current activation store"
        return "activation needs schema 3, use scripts/activate-store"
    except (OSError, ValueError, TypeError, RecursionError):
        return "cannot verify activation"


def require(env, *, explicit=False):
    reason = hold(env, explicit=explicit)
    if reason:
        raise OSError(reason)


def pins(share, env=None):
    env = os.environ if env is None else env
    if not env.get("HOME"):
        return set()
    record = read(env, hook=True)
    if not record:
        return set()
    return {Path(p).name for p in record["trees"]
            if Path(p).parent.resolve() == Path(share).resolve()}
