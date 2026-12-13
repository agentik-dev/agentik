# agentik-runner

`agentik_runner` is the runner core of the agentik suite: a standard-library-only Python package (3.9 and later) that holds what runs work, the `claude` launch, worktrees, the check then the merge, and restarts. It ships no plugin and no installer of its own: each consumer vendors it by commit sha into its own `plugin/lib/agentik_runner/` with `scripts/vendor`, which writes a `PIN` naming the version and the full sha, and a `scripts/runner.sha256` list the consumer's `make hygiene` checks.

## The modules

- `launch`: a named config turned into a `claude` command line. `build` reads the config through the `LaunchConfig` protocol and writes no settings file: every setting is a per-session flag or environment variable. `resolve_plugin` finds a plugin's folder by name in the search folders (`plugin_search`: `~/code`, then `~/.claude/plugins`), else the one checkout a folder below the first; `find_checkout` is that lookup, which `land.resolve_repo` shares with a rule of its own.
- `claude_args`: the reader of `claude`'s arguments, one scan of options, their values and positional words: `prompt_gap`, `options`, `prints` (print mode asked) and `long_loop` (a last positional `/loop` of an hour or more), with the allowlist `ALLOWED` and the refused `FORBIDDEN`.
- `stream_host`: the host adapter for a session held with streamed input and output (`claude -p --input-format stream-json --output-format stream-json`), with no process in it: `argv` builds the argument list from a `ServiceConfig`, each one-value option as `--flag=value`, and refuses an id that is no UUID, an empty model and any mode but `dontAsk`, `acceptEdits`, `plan` and `manual`; `environment` drops the starter's own session variables, its turn limit, model and chain and the relay's row name, and sets the service mark to the session's id; a tool list is a sequence of texts, and one string is refused; `message` is the one line a user message is on standard input. `StreamReader` is fed the output's bytes in pieces of any size and yields `init`, `turn_end`, `denied`, `checkpoint`, `exit`, `hook` and `rate_limit` events; `checkpoint` and `exit` come only from a hook's own text, never from text the model wrote; every other type, and a line it cannot read, it drops and counts, and it never raises on input.
- `service`: the process for one service session on `stream_host`, with no verb: `Service(settings, work, hold, stop).run()` starts the child in a session of its own with the stream host's argument list and environment, keeps its output, standard error, a record of what it did and a state file in a home folder for the user alone, writes the texts `work` gives as one message when the session is idle, restarts it with a new session id and the configured prompt at a CHECKPOINT or EXIT line once the turn has ended and the settle time, the consumer's hold, the floor and the cap of starts in 24 hours allow, and stops it by closing its input, then SIGTERM, then SIGKILL to its process group; once the child has ended, by a stop, a restart or unasked, its process group is sent SIGTERM, then SIGKILL. A start is written to the record before the child is started, and none is made where it cannot be; at a restart the successor's start is written before the predecessor is stopped, which keeps running where it cannot be. The record is opened only where it is a regular file, and each line goes in with one write, after a line feed where the last line was cut. A message is recorded once its last byte reaches the child, and bytes the child never took are recorded as dropped. A held restart never ends the loop; a child that ends unasked does, with no successor, and so do a start that sees no `init` within `init_wait` seconds (`stalled`), a child whose input is found closed while it lives (stopped, `input_closed`), and a start whose program could not be started (`spawn`, counted for the floor and not for the cap). Its clock, child, pipes, signals and files are one seam, `ServiceEffects`.
- `process`: the process layer: `on_tty`, `exit_status` (a signal N reads 128 + N, as a shell reports it), and `ProcessEffects`, the clock, the child, the signals sent to it, the terminal's modes and the launcher's lines behind one object a test replaces.
- `land`: one landing as one job: the merge message's scan, the check in the branch's worktree, the tree's and the range's hygiene scans, the ready step (main merged into the branch, then the stamp where the makefile has a `stamp` rule), `git merge --no-ff` in the main checkout, then the worktree and the branch removed. `main` prints one verdict line, `land <repo>: ok <sha>` or `land <repo>: red <step> exit <code>`, and exits with that code.
- `train`: two or more ready branches of one repo landed as one job: the cars merged in order on a scratch branch through `land`'s functions and checked once, then main fast-forwarded to that merge; a red before the fast-forward lands nothing.

## The check seam

`land.land`, `land.main`, `train.train`, `train.scratch_add` and `train.main` reach the check only through a `checks` object. Where none is given the default is `land.PlainChecks`: no links, no kept record, and `make check` in the worktree with the caller's environment less the eight names a landing drops (`land.DROPPED`: `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE` and make's five inherited variables). A consumer with a check proof of its own passes an object that answers the same four calls:

- `links()`: the paths to link into the worktree before the check, a list.
- `kept(root, repo, tree, branch, given, head, ours, main=True)`: `(id, why)`, the id of a green check already kept for this tree, else None and the reason.
- `run(tree, root=None, gid=None, log=None)`: `(exit, begin)`, the check's exit and where its output begins in the job's log.
- `dry(root, repo, tree, branch, given, head, fresh, stamp)`: the line a dry run prints for the check.

## Vendoring

The core is never installed. From this repository's checkout:

```
scripts/vendor [--rev <commit>] <consumer>
scripts/vendor --check [--rev <commit>] <consumer>
```

`vendor` reads `agentik_runner/` from a commit (default `refs/heads/main`) through git, never from files on disk, so an uncommitted edit is never copied. The consumer is a folder inside a git checkout, its top or a component's folder below it, that holds `plugin/lib/`; this folder and every folder below it, in any worktree of its repository, are refused (with this folder at its repository's top, every folder of every worktree of it), each folder known by identity on disk rather than by its path's text. It writes the files into `<consumer>/plugin/lib/agentik_runner/`, removes a file the commit lacks, writes `PIN` there (`agentik-runner <version> <full sha>`) and writes `<consumer>/scripts/runner.sha256` in `shasum -a 256 -c` form. A failed copy leaves the folder, `PIN` and the list as they were. `--check` writes nothing: it lists each file `behind`, `extra`, `stray` or `unreadable` and exits 1, or says the copy matches and exits 0. The consumer's `make hygiene` runs `shasum -a 256 -c scripts/runner.sha256`, so a hand edit of the vendored copy is red there; the consumer commits the copy, `PIN` and the list together, by path.

The consumer imports the core as it imports its other vendored packages, `from agentik_runner import launch`, with its `plugin/lib` on the path.

## The import boundary and the Python floor

`agentik_runner` imports the Python standard library and itself, nothing else, at any depth, lazy imports included. `tests/test_boundary.py` reads every module's syntax tree to prove it; `tests/test_boundary_runtime.py` imports every module and runs the suite in a fresh interpreter whose import guard refuses the consumer's package. The package runs on Python 3.9 and later: `make test` runs the suite under `/usr/bin/python3` (3.9, the floor) and again under a Python 3.12 where one runs; a red under either is the target's red.

## Checks and versions

`make check` is the gate: the tests and a byte-compile under both interpreters, the pins of the files synced from agentik-commons, and the public-hygiene scan. The version is `__version__` in `agentik_runner/__init__.py`. It steps by hand, one minor step in the last commit of a branch that changes the package, since the core has no `stamp` target. Each consumer's `PIN` names the version and the commit it vendored, and the suite's check reports a consumer whose pin is behind the newest release. A change lands in the core first; then each consumer vendors the core's new head and lands it with its own check at the new pin.

## License

See `LICENSE`.
