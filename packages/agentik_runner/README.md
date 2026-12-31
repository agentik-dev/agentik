# agentik-runner

`agentik_runner` is the runner core of the agentik suite: a standard-library-only Python package (3.9 and later) that holds what runs work, the `claude` launch, worktrees, the check then the merge, and restarts. It ships no plugin and no installer of its own: each consumer takes it as a bundle at its own `plugin/lib/_vendor/agentik_runner/`, which the suite's root `make build-plugins` writes and `make root-lints` holds equal to this folder.

## The modules

- `launch`: a named config turned into a `claude` command line. `build` reads the config through the `LaunchConfig` protocol and writes no settings file: every setting is a per-session flag or environment variable. `resolve_plugin` finds a plugin's folder by name in the search folders (`plugin_search`: `~/code`, then `~/.claude/plugins`), else the one checkout a folder below the first; `find_checkout` is that lookup, which `land.resolve_repo` shares with a rule of its own.
- `claude_args`: the reader of `claude`'s arguments, one scan of options, their values and positional words: `prompt_gap`, `options`, `prints` (print mode asked) and `long_loop` (a last positional `/loop` of an hour or more), with the allowlist `ALLOWED` and the refused `FORBIDDEN`.
- `stream_host`: the host adapter for a session held with streamed input and output (`claude -p --input-format stream-json --output-format stream-json`), with no process in it: `argv` builds the argument list from a `ServiceConfig`, each one-value option as `--flag=value`, and refuses an id that is no UUID, an empty model and any mode but `dontAsk`, `acceptEdits`, `plan` and `manual`; `environment` drops the starter's own session variables, its turn limit, model and chain and the relay's row name, and sets the service mark to the session's id; a tool list is a sequence of texts, and one string is refused; `message` is the one line a user message is on standard input. `StreamReader` is fed the output's bytes in pieces of any size and yields `init`, `turn_end`, `denied`, `checkpoint`, `exit`, `hook` and `rate_limit` events; `checkpoint` and `exit` come only from a hook's own text, never from text the model wrote; every other type, and a line it cannot read, it drops and counts, and it never raises on input.
- `service`: the process for one service session on `stream_host`, with no verb: `Service(settings, work, hold, stop).run()` starts the child in a session of its own with the stream host's argument list and environment, keeps its output, standard error, a record of what it did and a state file in a home folder for the user alone, writes the texts `work` gives as one message when the session is idle, restarts it with a new session id and the configured prompt at a CHECKPOINT or EXIT line once the turn has ended and the settle time, the consumer's hold, the floor and the cap of starts in 24 hours allow, and stops it by closing its input, then SIGTERM, then SIGKILL to its process group; once the child has ended, by a stop, a restart or unasked, its process group is sent SIGTERM, then SIGKILL. A start is written to the record before the child is started, and none is made where it cannot be; at a restart the successor's start is written before the predecessor is stopped, which keeps running where it cannot be. The record is opened only where it is a regular file, and each line goes in with one write, after a line feed where the last line was cut. A message is recorded once its last byte reaches the child, and bytes the child never took are recorded as dropped. A held restart never ends the loop; a child that ends unasked does, with no successor, and so do a start that sees no `init` within `init_wait` seconds (`stalled`), a child whose input is found closed while it lives (stopped, `input_closed`), and a start whose program could not be started (`spawn`, counted for the floor and not for the cap). Its clock, child, pipes, signals and files are one seam, `ServiceEffects`.
- `process`: the process layer: `on_tty`, `exit_status` (a signal N reads 128 + N, as a shell reports it), and `ProcessEffects`, the clock, the child, the signals sent to it, the terminal's modes and the launcher's lines behind one object a test replaces.
- `land`: one landing as one job: the merge message's scan, the check in the branch's worktree, the tree's and the range's hygiene scans, the ready step (main merged into the branch, then the stamp where the makefile has a `stamp` rule), `git merge --no-ff` in the main checkout, then the worktree and the branch removed. `main` prints one verdict line, `land <repo>: ok <sha>` or `land <repo>: red <step> exit <code>`, and exits with that code.
- `train`: two or more ready branches of one repo landed as one job: the cars merged in order on a scratch branch through `land`'s functions and checked once, then main fast-forwarded to that merge; a red before the fast-forward lands nothing.

## Service callbacks

The supervisor checks `stop()` at loop entry and again after polling before it asks for work or starts a restart. After recording a start and preparing the command, it checks again just before launching the first child or a successor. A stop seen there cancels the reservation and records `not_started`. Once process creation begins, a later stop can still require child shutdown. The first stop reason it observes goes into the stop record and the outcome. A stop observed at either check leaves the queue untouched. The supervisor calls `work()` only when the session is idle and no restart is armed. The queue owner controls acknowledgements and retries. A stop that arrives inside `work()` cannot undo changes the callback has already made.

The supervisor counts failed writes in `Service.faults`. It retries an unpublished snapshot on the next state update even if the state is unchanged. A stream write failure can leave gaps on disk. The supervisor still processes those events in memory. If it cannot record a start, it holds the start and keeps any running predecessor.

The supervisor assumes a single writer appending to the locked home's record. It reads new lines for the restart guards and rebuilds the history after replacement or truncation. After exit it drains available output up to 64 MiB. Extra bytes increment `faults` and produce a `stream_truncated` record.

## The check seam

`land.land`, `land.main`, `train.train`, `train.scratch_add` and `train.main` reach the check only through a `checks` object. Where none is given the default is `land.PlainChecks`: no links, no kept record, and `make check` in the worktree with the caller's environment less the eight names a landing drops (`land.DROPPED`: `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE` and make's five inherited variables). A consumer with a check proof of its own passes an object that answers the same four calls:

- `links()`: the paths to link into the worktree before the check, a list.
- `kept(root, repo, tree, branch, given, head, ours, main=True)`: `(id, why)`, the id of a green check already kept for this tree, else None and the reason.
- `run(tree, root=None, gid=None, log=None)`: `(exit, begin)`, the check's exit and where its output begins in the job's log.
- `dry(root, repo, tree, branch, given, head, fresh, stamp)`: the line a dry run prints for the check.

## Vendoring

The core is never installed. The suite's root table `bundles.tsv` names each plugin that takes it, and the root's `make build-plugins` (`scripts/build-plugins`) writes the package into that plugin's `plugin/lib/_vendor/agentik_runner/`, every file mode 644, with `_vendor/MANIFEST.sha256` beside it: a `# agentik_runner packages/agentik_runner/agentik_runner` line, then each file's digest. The build reads the files git tracks in this folder and carries no time, commit id, user or host, so the same sources give the same bytes. The consumer commits the bundle; the root's `make root-lints` runs `scripts/build-plugins --check`, red where a rebuild would change a committed bundle, and the consumer's own check holds the bundle to its manifest.

The consumer imports the core as it imports its other vendored packages, `from agentik_runner import launch`: its entry script puts `plugin/lib` and then `plugin/lib/_vendor` on the path.

## The import boundary and the Python floor

`agentik_runner` imports only itself and the Python standard library. The static check in `tests/test_boundary.py` reads every module's syntax tree. The runtime check in `tests/test_boundary_runtime.py` imports each module in a fresh interpreter and exercises the lazy checkout import.

`make test` and `make test-boundary-runtime` run the full suite once per interpreter through `tests/guard.py`. The guard refuses imports of the Session package by name and by path. The suite runs under `/usr/bin/python3` (3.9, the floor) and under Python 3.12 where available. A failure on either interpreter fails the target.

## Checks and versions

`make check` is the gate: the tests and a byte-compile under both interpreters, the pins of the files synced from agentik-commons, and the public-hygiene scan. The version is `__version__` in `agentik_runner/__init__.py`. It steps by hand, one minor step in the last commit of a branch that changes the package, since the core has no `stamp` target. A change of the package rebuilds each consumer's bundle in the same branch (`make build-plugins`), and the root's `make check` runs each consumer's check with it.

## License

See `LICENSE`.
