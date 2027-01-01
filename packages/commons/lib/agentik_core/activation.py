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
TAKEN = ["take-over", "check", "after"]     # the one mark of a record that no activation wrote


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


class Held(ValueError):
    """Why an install stops, with a way on from that state."""


def store_path(env):
    path = env.get("AGENTIK_STATE_DB") or str(state(env) / "agentik/state.db")
    if path.startswith("~/"):
        path = os.path.join(env["HOME"], path[2:])
    return os.path.abspath(path)


def _schema(lib):
    """The store schema a client's bundle writes, or None where it has no store client."""
    try:
        source = (Path(lib) / "_vendor/agentik_core/state_db.py").read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        return None
    match = re.search(rb"^SCHEMA_VERSION\s*=\s*(\d+)\s*$", source, re.M)
    if not match:
        raise Held("cannot tell which store schema %s writes; move that folder aside, then run "
                   "install-cli again" % lib)
    return int(match[1])


def clients(env):
    """Each installed store client: (its command or plugin id, its lib folder, its schema)."""
    import shlex
    found = []
    for name in CLIENTS + ("agentik-agents",):
        path = Path(env["HOME"]) / ".local/bin" / name
        if not path.is_file():
            continue
        lines = re.findall(rb"^(?:TREE|CODE)=(.*)$", path.read_bytes()[:65536], re.M)
        try:
            tree, = shlex.split(os.fsdecode(lines[0]))
        except (IndexError, ValueError):
            raise Held("cannot tell which store client %s runs; move %s aside, then run "
                       "install-cli again" % (path, path)) from None
        found.append((str(path), tree, _schema(tree)))
    from . import ancestry
    config = env.get("CLAUDE_CONFIG_DIR") or os.path.join(env["HOME"], ".claude")
    index = os.path.join(config, "plugins", "installed_plugins.json")
    if os.path.lexists(index):
        try:
            plugins = ancestry.read_installed(index)
            for key, entries in plugins.items():
                for entry in entries:
                    lib = os.path.join(entry["installPath"], "lib")
                    found.append((key, lib, _schema(lib)))
        except (ancestry.InputError, KeyError, TypeError) as err:
            raise Held("cannot tell which store clients are installed from %s (%s); mend that file, "
                       "then run install-cli again" % (index, err)) from None
    return [client for client in found if client[2] is not None]


def same_store(one, other):
    """Whether two paths name one store: by the file where both stand, since a volume that ignores
    case and a hard link each give one file two names; else by their real paths."""
    try:
        return os.path.samefile(one, other)
    except OSError:
        return os.path.realpath(one) == os.path.realpath(other)


def _aside(path):
    """How a store is set aside. Without its side files it loses each row that only they hold, and
    a store put in its place would take those rows in."""
    return "move %s aside with its -wal and -shm" % path


def _own_backup(path, record):
    """Whether the schema 2 store is the copy its activation saved, the one a rollback takes back."""
    from . import state_db
    saved = record.get("previous") == 2 and record.get("backup_digest")
    if not saved or not os.path.isfile(path + ".pre-schema3.bak"):
        return False
    try:
        with state_db._observe(path) as conn:
            return state_db.digest(conn) == saved
    except (state_db.StateError, state_db.sqlite3.Error, OSError):
        return False


def old_store_way(env, record=None, path=None):
    """How a schema 2 store moves, by what is installed beside it. `path` is the store asked
    about (activate-store's `--db`), the environment's where None: another store than the
    environment's is never told to move, nor is the environment's for it."""
    own = store_path(env)
    path = own if path is None else os.path.abspath(str(path))
    if record and _own_backup(path, record):
        return "run scripts/activate-store --rollback, then scripts/activate-store"
    if not same_store(path, own):
        return ("%s stays at schema 2 beside these clients: it is not the environment's store, "
                "and no store is to be moved for it" % path)
    ahead = [c for c in clients(env) if c[2] >= 3
             and (c[0].startswith("session@") or os.path.basename(c[0]) in CLIENTS)]
    if not ahead:
        backup = path + ".pre-schema3.bak"      # an activation writes its own, and replaces none
        return ("%sstop its writers, then run scripts/activate-store from a clean release checkout"
                % ("move %s aside, " % backup if os.path.lexists(backup) else ""))
    # A schema 3 client from before the activation moves the store at its first write.
    for name, lib, _ in ahead:
        if (os.path.basename(name) == "agentik-harness"
                and not (Path(lib) / "_vendor/agentik_core/activation.py").exists()):
            return "run `agentik work import-rows`, which moves it, then run install-cli again"
    return ("the installed clients are past it, so %s, put the schema 3 store back if you have it, "
            "then run install-cli again" % _aside(path))


def record_fault(env, record, path):
    """Why an activation record is not a closed and good one for the store `path` in this home, or
    None where it is: the one test, for an install and for activate-store alike."""
    home = str(Path(env["HOME"]).resolve())
    return ("is %s" % record.get("status") if record.get("status") != "closed" else
            "is for the store %s" % record.get("db") if record.get("db") != path else
            "is for the home %s" % record.get("home") if record.get("home") != home else
            "is incomplete" if (record.get("marks") or [None])[-1] not in (
                ["activate", 7, "after"], TAKEN) else None)


def _judge(env, explicit):
    """None where nothing holds an install, else the store it may take over. Writes nothing."""
    if not env.get("HOME"):
        return None
    where, again = journal(env), "then run install-cli again"
    try:
        record = read(env, hook=not explicit)
    except (OSError, ValueError, TypeError, RecursionError) as err:
        raise Held("cannot verify activation: the activation record %s cannot be read (%s); %s"
                   % (where, err, "move %s aside, %s" % (where, again) if explicit else
                      "run install-cli")) from None
    if record and record["status"] == "open":
        raise Held("activation is open, run scripts/activate-store --rollback")
    if record and record["status"] == "rolled-back":
        raise Held("activation is rolled-back: run scripts/activate-store, or, where the store is "
                   "already at schema 3, move %s aside, %s" % (where, again))
    path = store_path(env)
    try:
        before = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as err:
        raise Held("cannot verify activation: the store cannot be read (%s); make its folder "
                   "readable, %s" % (err, again)) from None
    if stat.S_ISLNK(before.st_mode):
        raise Held("activation needs the store itself, and %s is a link; set AGENTIK_STATE_DB=%s, %s"
                   % (path, os.path.realpath(path), again))
    if not stat.S_ISREG(before.st_mode):
        raise Held("activation needs a store, and %s is no regular file; move %s aside, %s"
                   % (path, path, again))
    if record:
        wrong = record_fault(env, record, path)
        if wrong:
            raise Held("the activation record %s %s, and the store in use is %s; move %s aside, %s"
                       % (where, wrong, path, where, again))
    if not explicit:
        if not record:
            raise Held("the store has no activation record, run install-cli to check it")
        saved = record.get("evidence")
        if saved and record.get("schema") == 3 and saved == evidence(path):
            return None
        raise Held("activation needs a current schema check, run install-cli")
    from . import state_db
    quiet = evidence(path)
    try:
        if record:
            state_db._current(state_db.observed_version(path))
            return None
        why = state_db._refusal(state_db.probe())
        if why:
            raise Held("cannot verify activation: %s; run install-cli with a Python that has it" % why)
        state_db.check(path)
    except state_db.SchemaOld:
        raise Held("activation needs schema 3, and the store %s is at schema 2 or below; %s"
                   % (path, old_store_way(env, record))) from None
    except state_db.TooNew as err:
        raise Held("the store %s is at schema %s, newer than this version reads; install the release "
                   "that wrote it, or %s, %s"
                   % (path, str(err).split()[2], _aside(path), again)) from None
    except state_db.StateError as err:
        way = ("make it readable: chmod u+rw %s" % path if not os.access(path, os.R_OK) else
               "stop its writer" if "locked" in str(err) or "changed" in str(err) else
               "run `%s`, which settles it" % err.way if isinstance(err, state_db.WritePending) else
               _aside(path) + ", put a good backup in its place if you have one")
        raise Held("cannot verify current activation store %s: %s; %s, %s"
                   % (path, err, way, again)) from None
    for name, lib, version in clients(env):
        if version < 3:
            raise Held("activation needs every client at schema 3, and %s is at schema %d; %s, %s"
                       % (name, version, "move %s aside" % name if os.path.isabs(name) else
                          "run claude plugin update " + name, again))
    after = os.lstat(path)
    if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
        raise Held("the store %s changed during its activation check, run install-cli again" % path)
    return {"db": path, "evidence": quiet if quiet == evidence(path) else None}


def _take_over(env, found):
    """Write the record of a checked store, only where none stands; whether this call wrote it."""
    import secrets
    record = dict(found, id=secrets.token_hex(12), home=str(Path(env["HOME"]).resolve()),
                  status="closed", previous=3, schema=3, marks=[TAKEN], trees={})
    path = journal(env)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(json.dumps(record, sort_keys=True).encode())
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(name, path)     # unlike a rename, it never replaces another's record
        except FileExistsError:
            return False
        sync(path.parent)
        return True
    finally:
        Path(name).unlink(missing_ok=True)


def _look(env, explicit):
    """(why an install stops, the store it may take over), each None where it is not so."""
    try:
        return None, _judge(env, explicit)
    except Held as err:
        return str(err), None
    except (OSError, ValueError, TypeError, LookupError, RecursionError) as err:
        return "cannot verify activation: %s; mend that, then run install-cli again" % err, None


def hold(env, *, explicit=False):
    """Why an install stops, or None. Only an explicit one reads the store through SQLite."""
    return _look(env, explicit)[0]


def preview(env):
    """What an explicit install would meet, for a dry run: a line, or None. Writes nothing."""
    reason, found = _look(env, True)
    if reason:
        return "held: " + reason
    if found:
        return ("takeover: the store %s is at schema 3 and has no activation record; the install "
                "writes one and leaves the store as it is" % found["db"])
    return None


def require(env, *, explicit=False):
    """Raise where an install must stop. An explicit one records a whole schema 3 store that no
    activation made: the version before this one wrote such stores, and so does this one's first
    import after an install that found none."""
    while True:
        reason, found = _look(env, explicit)
        if reason:
            raise OSError(reason)
        if not found or _take_over(env, found):
            return


def pins(share, env=None):
    env = os.environ if env is None else env
    if not env.get("HOME"):
        return set()
    record = read(env, hook=True)
    if not record:
        return set()
    return {Path(p).name for p in record["trees"]
            if Path(p).parent.resolve() == Path(share).resolve()}
