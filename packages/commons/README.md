# agentik-commons

agentik-commons holds the shared base code, linters, conventions, front door, and marketplace for the agentik tools; to bootstrap a machine, install [agentik-harness](https://github.com/agentik-dev/agentik-harness) instead.
Use it when you maintain an agentik tool repo or want to sync its vendored scripts and `agentik_term` library.

To set up the agentik suite on Claude Code, Antigravity, or Auggie, run both lines in a terminal:

```sh
git clone https://github.com/agentik-dev/agentik-harness && agentik-harness/setup
agentik doctor
```

It needs git and Python 3.9 or newer on the standard library alone, and installs no packages.
Part of [agentik](https://github.com/agentik-dev): shared conventions, front door, and marketplace.

## For maintainers

The shared ground of the eight public agentik tools (session, decisions, respeak, relay, agents, observer, consult and spec): the `agentik` front door, the one `agentik` marketplace that lists the eight public plugins, the shared `agentik_term` writer library, the consistency guide, and the canonical copies of the scripts each tool repo vendors.

Bootstrap installation and the multi-host control plane (`./setup`, `status`, `doctor`, `config`, `update`, `remove`, `inbox`, `issue`, `issues`, `init`, `completion`) live in `agentik-harness`. `make install` in this repo places only the `agentik` front door (forward-only, never downgrading a newer door) and a compatibility shim at `agentik-suite` forwarding to `agentik-harness` (ends 2026-12-31), under `PREFIX` (default `~/.local`).

## What it holds

| path | what |
|---|---|
| `bin/agentik` | the front door, POSIX sh, under 120 lines: `agentik <tool>` execs `agentik-<tool>` on PATH or beside itself, else hands the line to `agentik-harness` first and falls back to `agentik-suite`, bare and `--version` too; with neither installed it lists the tools and exits 3 on an unknown word with `next:` pointing to `agentik-harness/setup` |
| `lib/agentik_term/` | the canonical terminal writer (`term.py`, `catalogue.py`, `__init__.py`, and base seed `messages.md`), vendored one-way into sibling plugin repos by `scripts/sync` |
| `.claude-plugin/marketplace.json` | the `agentik` marketplace as published: eight `git-subdir` entries on `github.com/agentik-dev`, public repos only, each at `plugin`, checked by `scripts/marketplace-check`; a plugin whose repo is not public reaches the owner's machine through the local file's overlay only |
| `GUIDE.md` | the conventions every tool repo follows: layout, naming, verbs, exit codes, README shape, install, and hygiene |
| `docs/sibling.md` | the paragraph each README carries under "Conventions shared with the sibling plugins" |
| `templates/` | canonical `CONTRIBUTING.md` and `SECURITY.md` synced to repos that carry a root `LICENSE` |
| `scripts/hygiene` | the canonical hygiene scan, its `renamed` and `records` groups included |
| `scripts/recordlint [FILE...]` | holds `HANDOFF.md` and `NICE_TO_HAVE.md` to their tables (GUIDE §9): one `path:line: rule: detail` line per finding, exit 2; a file without its header is skipped |
| `scripts/readme-top [FILE...]` | holds a README's top, the lines before its first `## `, to the ten-line form of GUIDE §10: at most ten lines of text, one fenced block of two lines, one "Use it when" line and a link to `https://github.com/agentik-dev`; one `<file>: top: <what>` line per finding, exit 1; `README.md` when no file is named |
| `scripts/bounded` | the breaker `make check` runs under in each tool repo |
| `scripts/plugin-version-check` | run from a plugin repo's root: exit 1, one line per file, when `plugin/` changed after the commit that last changed `plugin.json`'s version, or the branch changed `plugin/` since a merge base with `main` (else `origin/main`; every base of a criss-cross) and its version is not above that base's (GUIDE §7) |
| `scripts/plugin-description-bytes [--max BYTES] [PLUGIN_DIR]` | a plugin's loaded description bytes, one line per command, skill and agent type, a command or skill that sets `disable-model-invocation: true` listed `hidden` and not counted; exit 1 over 1,024 B or on a counted file with no description (GUIDE §1) |
| `scripts/door-probe` | run by hand, never by `make check`: clones, at main, each checkout beside this one that writes the `agentik` door into a temp folder and checks whether each leaves a newer door in place |
| `scripts/agentik_install.py` | the canonical `install-cli`: freeze, launcher, prune, uninstall, and forward refresh, generic by name, stdlib at Python 3.9 (GUIDE §10) |
| `scripts/agentik_records.py` | the records root's resolver: where a repo's working records are, `own`, `out`, `unset` or `broken`, from the clone's own `agentik.records` and the tracked declaration; stdlib at Python 3.9, its cases in `tests/records_cases.json` (GUIDE §12) |
| `scripts/records-cut` | cuts a repo's working records out to its out-of-tree records store |
| `scripts/plugin-launcher` | the canonical launcher a plugin keeps in `plugin/bin/agentik-<tool>`; its names come from `plugin/lib/agentik-tool.conf` (GUIDE §10) |
| `scripts/shell-lines.json` | shell command-parsing test corpus synced to repos that opt in |
| `scripts/sync <repo>` | copies `bin/agentik`, `scripts/hygiene`, `scripts/recordlint`, `scripts/readme-top`, `scripts/bounded`, `scripts/plugin-version-check` and `scripts/plugin-description-bytes` into `<repo>/scripts/` and writes `scripts/vendored.sha256`; in a repo with a `plugin/lib/`, also places `agentik_install.py`, `agentik_records.py`, the launcher, the door, and `plugin/lib/agentik_term/` from `lib/agentik_term/`, seeding `messages.md` once when absent (GUIDE §10) |

## Make targets

- `make check`: the tests, `sh -n` and the line bound on the front door, `scripts/readme-top` on this README, the hygiene scan of this repo, the records lint (`scripts/recordlint` on `HANDOFF.md` and `NICE_TO_HAVE.md`), the marketplace check, and `voice-check`, `lib/agentik_term/messages.md` against `design/voice/checked.sha256`.
- `make voice`: runs the base catalogue through respeak's voice scanner, found by `RESPEAK_ROOT` or in Claude Code's installed plugins manifest; on its pass it writes `design/voice/checked.sha256`. Not part of `make check`; with no scanner it exits 2 and writes nothing.
- `make install`: places `bin/agentik` (forward-only) and a POSIX `sh` compatibility shim at `agentik-suite` forwarding to `agentik-harness` (ends 2026-12-31) under `PREFIX` (default `~/.local`).
- `make help`: the targets, one line each.
- `make local-marketplace`: writes the marketplace, its `file://` urls on the repository at `AGENTIK_CODE` (default this repo's top; set by hand it must be the top of a git repository that holds `import.lock` at `HEAD`; any other repository, a plain folder of one checkout per tool, and a top whose `components.tsv` on the disk is not `HEAD`'s, are refused, hq ADR 163), into `AGENTIK_MARKETPLACE_DIR` (default `~/.local/share/agentik/marketplace`), then checks it with `marketplace-check --local`, which also holds each checkout's `plugin/.claude-plugin/plugin.json` to its entry: the marketplace's description is the source of the text `/plugin` shows, and a plugin.json whose `description` differs, an absent checkout or an unreadable plugin.json fails the target, naming the plugin and, for a drift, both texts; nothing is rewritten. The published file names public repos only; the local file adds, after the eight, the entries of the overlay `AGENTIK_MARKETPLACE_OVERLAY` (default `~/.config/agentik/marketplace-local.json`, kept outside every repo), a JSON object whose `plugins` are in the published form, for a plugin whose repo is not public. An absent overlay adds nothing; one that cannot be read, is not JSON or has no `plugins` list fails the target, which then writes nothing. `scripts/local-marketplace` does the merge.

## Tests

Python stdlib `unittest`, no venv: `make test` runs the tests that `python3 -m unittest discover -s tests` finds, each file in a process of its own, at most four at once (`AGENTIK_CPUS` sets the count), by the repository's `scripts/root-tests`. In a copy of this folder alone it runs that plain command, and says so.

## Design of record

[design/agentik-r1.md](design/agentik-r1.md): one command surface, and this repo.

## License

MIT; see [LICENSE](LICENSE).
