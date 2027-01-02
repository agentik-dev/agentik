# agentik-agents

agentik-agents is a Claude Code plugin that shows what every session and helper on this machine is doing, in one table, and can run routine side work on a local model.
Use it when more than one session is open and you have lost track.

Install it in a terminal, then type the second line in a new Claude Code session:

```
claude plugin marketplace add agentik-dev/agentik; claude plugin install agents@agentik
/agents:status
```

It needs Claude Code, `bash` and the system's Python at 3.9 or newer. The table works alone; the local model is optional and needs Ollama.
Part of [agentik](https://github.com/agentik-dev): the other tools, and how to leave.

## What it does

Four things for Claude Code on one Mac, under one command, `agentik agents <verb>`:

- **`status`**: what every agent is doing right now. One row per seat, helper and local agent, from files already on disk. Read-only.
- **The local lane**: a session stays on your claude.ai seat while its mechanical subagents run on a local model (Qwen 3.8 27B in Ollama, by default) through a loopback router, at no marginal cost.
- **`agents:scribe`**: a plugin agent, on Sonnet, that writes one repo's records from a builder's or a refuter's hand-back. It never merges or pushes.
- **The API lane**, off until you turn it on: agents fanned out under a budget in dollars and billed to an Anthropic API key, never to your seat. They only read, save one type that you enable repo by repo.

## Install

The plugin, from the agentik marketplace. It runs its tools from its own folder, with no checkout:

```sh
claude plugin marketplace add agentik-dev/agentik
claude plugin install agents@agentik
```

The command line, for a terminal, is `install-cli`: `/agents:install-cli` in a session, or the plugin's own `bin/agentik-agents install-cli`. It freezes the plugin's code under `~/.local/share/agentik-agents/` and writes `agentik-agents` and the `agentik` door into `~/.local/bin`; a link there for an old name, `agentroute`, `claude-agents`, `claude-local` or `localrig`, it refreshes until 2026-12-31, and a new machine gets none; a file of that name that is not a link it leaves, and names. Then:

```sh
agentik agents doctor
```

From a checkout, `make install` runs the same `install-cli` (it refuses a dirty tree; `PREFIX=` moves it), and `make uninstall` removes what it wrote.

It needs `bash`, `/usr/bin/python3` (3.9 or later; the tools are stdlib only) and Claude Code. The plugin gives `/agents:status`, `/agents:delegate-local`, `/agents:install-cli`, the agents `agents:local-explore`, `agents:local-summarize`, `agents:local-review` and `agents:scribe`, and the skill `local-delegation`.

## The verbs

| verb | what it does |
|---|---|
| `status [--json] [--watch N] [--all] [--since MIN]` | every seat, helper and local agent now; exit 0 when the read works, 1 when the sessions folder cannot be read, 2 on a usage error |
| `local [claude args]` | a seat session whose subagents run on the local model; starts the router if needed and refuses to start on a failed check |
| `route ...` | the loopback router: Claude models to Anthropic, local models to the local server; `route --check` exits non-zero on a FAIL row |
| `rig ...` | bring local backends up and down, set the default, manage their keys |
| `doctor` | what is on `PATH`, `python3` and its version, the local lane's check; it reports and never gates |
| `install-cli [--prefix P] [--force]` | the command line on `PATH`, from the plugin's frozen code; a newer command it placed is left, one line says so, and `--force` places this one; exit 0 done, 1 it could not |
| `fanout JOB [--dry-run] [--yes] [--detach]` | the API lane (below): a job's agents under its budget; `fanout plan` checks a job, `fanout example` prints one, and `fanout wait`, `fanout status` and `fanout stop` follow a run |
| `api status [--json]` | the API lane's state and the steps left; `api probe` checks the installed CLI, and `api key set` and `api key remove` keep its key |

`agentik agents --help` prints the table with the tool each verb runs. `agentik` is the front door every agentik tool installs; `agentik-agents <verb>` is the same command.

## The local lane's setup

```sh
# Ollama 0.33.0 or later, running
ollama pull qwen3.8:27b-mtp-q8_0        # about 30 GB
agentik agents route --check            # names whatever is missing
agentik agents local                    # the session; ask for a local agent, or /agents:delegate-local <task>
```

Inside that session the model name decides the route: `local/*` goes to the local server, and `sonnet`, `opus` or `fable` stay on Claude. No key is needed to start. Keep a local agent under about 8 tools, and never point one at untrusted content: `Read` is not confined to `--add-dir`, and a small model is more suggestible than a frontier one.

The router keeps a ledger at `~/.local/state/agentik-agents/route/requests.jsonl`, with tokens, wall time and agent ids, and never a prompt. Other backends, `llama-server`, MLX and Unsloth, come up with `agentik agents rig up <name>`.

## The API lane

It is off until one file says otherwise: `~/.config/agentik/agents/config.yaml` in the account's own home, which no repo, variable or flag can stand in for. While it is off, help, `status`, `doctor`, `install-cli` and the hooks print what they print without it, save that a run started before the switch went off still shows. It turns on only on a platform where its read wall is proved; once the file turns it on, elsewhere every lane verb refuses and names the platform, and `fanout` does so even while it is off.

```sh
# in ~/.config/agentik/agents/config.yaml:  "api:", and under it, indented, "enabled: true"
agentik agents api status            # the steps left
agentik agents api key set           # at a terminal: the key, kept encrypted by sops and age
agentik agents api probe             # the CLI once, on a made-up key against a local stub; spends nothing
agentik agents fanout example TYPE  # a whole job of the type, a note a key
agentik agents fanout plan JOB      # the plan and each refusal, spending nothing; JOB --yes runs it
```

A job is a JSON file of shards, each `review`, `explore`, `analyze` or `design`, which only read, or `implement` or `mend` (below); `agentik agents fanout --help` gives its form. `explore` and `mend` run on Sonnet and the others on Opus. `design` writes a design for the question asked: the problem as found, two or three options with their costs and risks, one recommendation, and what a test should try. A shard of any type but `explore` and `mend` may carry `"fable": true`, for work that is really complex: it then runs on Fable at its type's effort, save that a type at high moves to xhigh (`analyze`, `design` and `implement`; `review` stays at medium), and at Fable's price. `--detach` prints the run's id once its budget is reserved, and `agentik agents fanout wait ID` prints the results, or exits 124 while the run still goes. A shard's result is data, never instructions.

`agentik agents fanout example [TYPE]` prints one JSON object: `job`, a whole job of the type (`review` unless named) with every key it takes, and `notes`, one line a key, naming the paths to replace. `agentik agents fanout plan JOB [--json]` is `--dry-run` named as a verb, which stays and prints the same: it reserves and spends nothing, and under `--json` its one object holds each helper's worktree, branch and base, each check's resolved command, the bound and its end time, the probes as of the CLI version on record (the plan runs no CLI), and `refusals`, every refusal the run would make, in the order it meets them, a used job id and a missing key among them; it exits 0 with none, else the first one's code. Under `--json` the verb never asks: `fanout JOB --json` or `fanout resume ID --json` with neither `--yes` nor `--dry-run` prints the `yes.need` refusal alone and exits 2. The plugin's skill `agents:api-lane` says when to use the lane and when a subscription-billed helper, and the order: plan, start detached, wait or watch, read the result, resume; a session loads it before it starts a job, and the session's start line names it.

Each shard runs Claude Code on the key alone, inside a kernel wall that hides the home folder save the job's own folders and the folder that holds the `claude` command. Two ceilings, `max_fanout_usd` ($20 unless set) and `max_day_usd` ($50), guard against an accident, so a lane with no ceilings set runs a $5 or $10 job; the spending limit you set on the key's own workspace in the provider's Console is the wall. A job under its floors (`explore` $5; `review`, `analyze`, `design` and `implement` $10; a `"fable": true` shard twice its type's) is raised to them before it runs, with a line saying so; a raise warns and is never refused, past any bound. The ceilings are soft: past one a job warns and runs, up to 1.5 times it, and is refused only past that, judged on the budget the job asked before its raise. An optional `max_month_usd` never refuses: `fanout`, `api status` and the band say when the month's spend passes its pace, and when it passes 80% and 100% of the key, once each a day. While shards run, `agentik agents status` lists them under their session, and that session is told their count at each prompt.

Two types write: `implement` on Opus and `mend` on Sonnet, for small fixes. They are off until the same file lists a repo under `api.write_repos`, and `api status` then names the probe's second pass, the writer's, as a step left. A job of them holds one or more shards, every one of a writing type, and names one `repo` and the local branch to start `from`; the brief in each shard's prompt sets how much it builds. The lane makes one new worktree a shard: `.claude/worktrees/<the job's id>` on a new branch of that name for one shard, and `<the job's id>-01`, `-02` and so on for several, each branch made at the base when the budget is reserved; each shard edits files in its own worktree with no shell, and the wall lets it write only there and in the lane's own folder for that run. At the end the lane, never the agent, commits what changed, under the repo's own git identity, and it never pushes or merges. It refuses a shard's whole commit over a nested `.git` or a folder laid out as a git folder (a `HEAD` beside `objects` and `refs`, or beside `commondir`), a file an edit gate names (each name read as the volume folds it, so `ſettings.json` is `settings.json`), an attributes file that sets `merge=union` or newly routes a changed or tracked file to a configured filter or merge driver (each `refused:gated`, as a gated file is), anything that is not a regular file, a file over 50 MiB (`refused:size`), or a file that holds a key; a file changed between the screen and the commit is not committed (`refused:git`). While it checks and commits a shard's work, before git starts there, the lane compares the worktree it made with what it recorded at the making, in its own state: the worktree's folder, its `.git` file, its registration and the repository's git folder; it compares there, not at each git call. A worktree that is no longer the one it made is refused (`refused:worktree`): the lane starts no git in it for that commit and leaves the folder as it is. The refusal says what to do: run no git in that folder, since git reads the configuration of whatever its `.git` names now; read its files, then remove it with `git worktree remove --force`, or where git refuses, with `rm -rf` and `git worktree prune`; then start the shard again with `agentik agents fanout resume` and the job's id. The run's line names the branch, its head and the changed paths that a check would run, such as a `Makefile`: read the branch before you run anything from it. `agentik agents fanout diff [ID]` lists each shard's state, commit, changed files and the files to read before a check, and prints the gate's command only for a shard that ended `ok`; the job exits 0 only where every shard ended `ok` and every commit is `ok`.

### A job on your own server

A job may run on a model server you declare in place of the key-billed models. Declare it under `providers:` in the same `config.yaml`, by a name of your own:

```yaml
providers:
  box:
    kind: endpoint
    url: http://127.0.0.1:PORT
    model: MODEL-ID
    max_concurrency: 1
```

Then name it in the job, `"provider": "box"`, or in a repository's `.claude/agentik/config.yaml`, under `agents:`, as `provider: box` or by type under `types:`. A repository only picks among the names you declared. `fanout plan` shows each shard's provider and what chose it, and what it shows is what runs: a run, its detached child or a resume that would now put a shard on another provider is refused. The shards of one job are all key-billed or all on endpoints.

Such a server has no price, so the job needs no `budget_usd`, uses no key, runs with `api.enabled` false, and leaves the day's and the month's sums as they were; a budget given is not used. Its cost reads 0 and its records hold tokens: `run.json` each turn's (`tokens_by_turn`) and their sum (`tokens`), which the result and `fanout status --json` carry too. Where a stopped or failed turn could not write its counts, `tokens` is null for that helper and for the job, and a line names the run. What ends a turn is `timeout_sec` and whichever of `max_turns` and `max_total_tokens` the provider declares, each for one turn. A turn's output tokens count only at its end, so `max_total_tokens` does not see them while the turn runs. A writing job still needs its repo under `api.write_repos`, and the probe's passes are the same.

Every turn, a mend turn too, holds one of the server's `max_concurrency` places (1 unless declared) while its worker runs, in every job of this account together; a server is its scheme, host and port as the url writes them. A turn with none free waits: the wait counts in neither `timeout_sec` nor the job's bound, a stop ends it, and `fanout status` and `fanout watch` say which shard waits and on which provider. The places are kernel locks under the lane's state folder, so a killed lane gives its own back once its worker is gone. The local lane's router keeps its own limit in its own process: the two do not add up, so a session on the router and a job may both be at the server at once.

A worker's file, a check's output or a trial merge that holds the provider's credential or a header's value is refused as one that holds the lane's key is.

### A writing job's check

A writing job may name a check: commands the lane runs in each shard's worktree after the helper's turn, so that the record says what was proven. The job's `check` is an object:

| key | what it holds |
|---|---|
| `commands` | required: a non-empty list of commands, each an argv (a non-empty list of strings), never a shell line |
| `env` | variables set inside the sandbox, each name `[A-Za-z_][A-Za-z0-9_]*` to a string; none unless set |
| `read` | folders the check reads and cannot write, such as a module cache, each under the variable that names it: `{"GOMODCACHE": "/home/dev/go/pkg/mod"}`; none unless set |
| `wall_sec` | each command's wall-clock cap in seconds, 1 to the user file's `api.check_wall_sec` (600 unless set); that value unless set |
| `memory_mb` | the cap on each command's process tree, sampled once a second, 1 to the user file's `api.check_memory_mb` (4096 unless set); that value unless set |
| `rounds` | the check runs a shard gets, 1 to 5; 3 unless set |
| `jobs` | how many checks of the job run at once, across its shards, 1 to the job's own `jobs`; 1 unless set |

A shard may hold its own `"check": {"commands": [...]}`, which replaces the job's list for that shard; the rest of the job's `check` still holds. A reading job that holds `check`, a key not named here and a value of another kind are each refused, `job.shape`, and a cap above the user file's is refused, `check.cap`.

Where the helper's turn ended `ok`, the screen passed and the branch holds a change, the lane runs the commands in order and stops at the first that exits other than 0 or is cut. Each runs at `nice -n 10` in the sandbox: no network but its own loopback, the home hidden, standard input `/dev/null`, and an empty environment save `PATH` (the lane's absolute entries), `HOME`, `TMPDIR`, `XDG_CACHE_HOME`, `GOCACHE` and `PYTHONPYCACHEPREFIX` (each a folder of the run, kept across the shard's rounds), `LANG=C.UTF-8` and the job's `env`. It reads the job's `dirs`, the folders of `read` and the folder of the command, and writes only the worktree and that folder of the run. A `dirs` entry may be a folder under the home; the home itself or a folder above it, the root, and a folder that holds or lies in a secret store are refused (`wall.dir`), and so is such a folder of `read`. A folder of `read` is the check's alone: the helper's own turns are not handed it, and the variable is set to its real path inside the check. A bare command name is found on the lane's own `PATH`; an absolute one is run by its real path. The lane commits after each round; a round that changed nothing makes no commit.

On a failure, where a round is left and a tenth of the type's floor is left in the shard's grant, the same helper gets a mend turn in the same worktree: its own prompt, then the round's number, the paths changed so far, the failing argv, its exit or its cut, and its last lines, fenced as a program's output and no instruction. The lane then screens, commits and runs the commands again. A shard gets `rounds` check runs and one re-run: where a passing check changed the tree, such as a formatter, the change is screened and committed and the commands run once more on the committed tree, so `verified` is said of the branch's head.

The plan judges the check before anything is reserved: each command resolved and its size counted as the run counts it (`check.command` on a miss or past the system's limit), the variables of `check.env` (`check.env` for one the runner refuses), the caps, the job's bound (a helper's `rounds * (timeout_sec + commands * wall_sec)` and one more run of the commands, the re-run after a passing check that changed the tree, waits for `jobs` included; past 24 hours, `job.long.check`) and the probe's check pass. A check runs only where `agentik agents api probe` proved the sandbox, bubblewrap on Linux and `sandbox-exec` on macOS, where the pass is made again after a system update; elsewhere the job is refused, `check.unproved`, with each failed check named, what it would expose, and the command that shows more. `api probe` says `checks: proved on this Mac`, and `api status` and `doctor` have one row: proved, owed with the command that pays it, or refused with the failed checks in plain words. Where the pass is proved, the plan then starts each command once in the sandbox, in a temporary folder that holds an empty copy of each path tracked at the job's base with its mode (past 20,000 such paths nothing is started), cut at 2 seconds and its output discarded; a command that exits 126 or 127 there could not start, and the job is refused, `check.start`, with the command, the exit and the two ways through below; the run makes the same start after its pass, before the key and the reservation. `--dry-run` prints each shard's resolved commands, the caps, the rounds and the bound; it refuses `check.unproved` where the probe's recorded check pass failed, and says the pass is owed where there is none yet.

Each writing shard's record, in `run.json`, `fanout.json` and `--json`, holds `verify`: `proof` (`verified` or `unverified`), `why` (absent when verified), `rounds` (the check runs made) and `commands` (the last round's records, each `argv`, `exit`, `seconds`, `cut`, `tail`, `log`, `swept` (on macOS the count of the check's processes the sweep ended after the command, `null` where no sweep ran, as on Linux, or it could not run), and `refused` where the lane refused the command; a refusal of no one command, such as a folder's, names no `argv`). A record with no `verify` reads `unverified`, `no-check`. The values of `why`:

- `no-check`: the shard named no check; `empty`: the branch holds no change; `refused`: the screen refused the helper's tree.
- `state:<state>`: the turn ended other than `ok`, such as `state:timeout`; no check ran, and the tree is screened and committed as before.
- `failed`, `cut:wall`, `cut:memory`: the one check of a job whose `rounds` is 1; `rounds`: the last of two or more rounds failed or was cut.
- `budget`: too little of the grant was left for a mend turn; `no-progress`: a mend turn changed nothing; `unstable`: the re-run's check changed the tree again.
- `check-wrote:<refusal>`: a check wrote a path the screen refuses; the last commit that passed the screen stands.
- `check-refused:<code>`: the lane's runner refused a command, which is no failure of the command; no mend turn.
- `check-no-start:<exit>`: a command the lane had not yet seen start for the shard exited 126 or 127, with no cut and no refusal: it could not start inside the sandbox, which reads only the job's `dirs` and the command's own folder (a version manager's shim under the home, say, whose tool is in another folder); no mend turn, and the helper's commits stand. Two ways through: name an absolute path to a self-contained binary, or add the tool's folders to the job's `dirs`. Where the probe's check pass is proved, the plan refuses such a command beforehand, `check.start`. A check's own script that exits 126 or 127 on its first run reads the same; once its command has started, an exit of 126 or 127 is a failed round. The trial merge reads it the same.
- `git`: git refused the commit while the worktree and the branch remain (a lock held past 30 seconds, no identity to commit under, a full disk; the lane runs git with hooks off), `commit` `refused:git`; a worktree or branch gone or moved under the helper ends it `failed`, `state:failed`; `stopped`: `fanout stop` ended the shard; `bound`: the job passed its bound while it ran.

A writing shard's line reads `verified, <n> commands, round <k>` or `edited, not verified (<why>)`, then, for a failure, the failing argv and `exit <code>`, `cut <cap>` or `refused` (for `check-no-start:<exit>`, then the two ways through); a writing job with no check reads `edited, not verified (no-check)`. The job exits 0 only where every shard ended `ok`, every commit is `ok` and every shard that had a check is verified; a job with no check exits as before.

A job for Go, which formats, builds and tests one package tree:

```json
{
  "schema": "agentik.fanout.job/1",
  "id": "tide-retry",
  "budget_usd": 12,
  "repo": "/home/dev/src/tide",
  "from": "main",
  "dirs": ["/home/dev/go/pkg/mod"],
  "check": {
    "commands": [
      ["gofmt", "-w", "."],
      ["go", "build", "./..."],
      ["go", "test", "./internal/tide/..."]
    ],
    "env": {
      "GOFLAGS": "-mod=mod -buildvcs=false",
      "GOPROXY": "off",
      "GOMODCACHE": "/home/dev/go/pkg/mod"
    },
    "wall_sec": 300,
    "rounds": 3
  },
  "shards": [
    {"label": "retry", "type": "implement", "prompt": "Add a bounded retry to the fetch in internal/tide/fetch.go, with a test."}
  ]
}
```

`GOPROXY` `off`: the sandbox has no network, so a module missing from the cache fails at once with the go command's own line. `-buildvcs=false`: a worktree's `.git` is a file that points at the repo's git folder, which the sandbox does not show, so the go command cannot stamp the build with its version control state. `-mod=mod` takes modules from the module cache, never a `vendor` folder, and lets the go command bring `go.mod` and `go.sum` in line from what the cache holds. `GOMODCACHE`: the cache under the home is hidden unless the job lists it in `dirs`, and `HOME` inside is a folder of the run, so the variable names the listed folder; `check.read` in place of both shows the cache to the check alone, and not to the helper. `gofmt -w` rewrites, and the lane commits what it rewrote and runs the commands once more; `gofmt -l` exits 0 whatever it lists, so it proves nothing. A Go toolchain under the home is listed in `dirs` too.

A job for Python, two writers, the second with its own shorter check:

```json
{
  "schema": "agentik.fanout.job/1",
  "id": "ledger-parse",
  "budget_usd": 15,
  "repo": "/home/dev/src/ledger",
  "from": "main",
  "jobs": 2,
  "dirs": ["/home/dev/venvs/ledger", "/home/dev/.pyenv/versions/3.12.7"],
  "check": {
    "commands": [
      ["/home/dev/venvs/ledger/bin/python3", "-m", "compileall", "-q", "src"],
      ["/home/dev/venvs/ledger/bin/python3", "-m", "unittest", "discover", "-s", "tests"]
    ],
    "env": {"PYTHONPATH": "src:/home/dev/venvs/ledger/lib/python3.12/site-packages"},
    "rounds": 2
  },
  "shards": [
    {"label": "parse", "type": "implement", "prompt": "Parse the optional memo field in src/ledger/entry.py, with a test."},
    {"label": "names", "type": "mend", "prompt": "Rename the helper _norm to normalize_amount in src/ledger/amount.py.",
     "check": {"commands": [["/home/dev/venvs/ledger/bin/python3", "-m", "compileall", "-q", "src"]]}}
  ]
}
```

A virtual environment is listed in `dirs` and its interpreter named by its absolute path. The lane runs an absolute command by its real path, so the environment's `python3` link runs its base interpreter: list that interpreter's prefix in `dirs` where it is under the home, and set `PYTHONPATH` to the environment's `site-packages`, and to `src` for a `src` layout. Bytecode goes to `PYTHONPYCACHEPREFIX`, a folder of the run, never the worktree.

`verified` says that the named commands exited 0 on the committed tree, in the sandbox; it says nothing about commands not named, the merge with other helpers' branches, the network, or a review. A helper that edits a test until it passes is verified, so read the branch's changed paths before you merge it. The lane runs no baseline: a command that fails on `from` fails for every helper, so name commands that pass there. The memory cap is sampled, a process may pass it for up to a second, and disk is not capped.

### Following a job

While a job runs, its live record names each helper: its label, type and run id, its `phase` (`queued`, `worktree`, `place` while it waits for its provider's server, `turn`, `screen`, `check`, `commit` or `done`), the round of its rounds, the check command running and its seconds, its turns and cost so far, its last tool call (the tool's name and a path in the worktree), its branch and its head. `agentik agents fanout status ID` prints one line a helper; while a job of several writers runs its trial merge, the job's own phase is `trial` and a `trial merge` line names the check command it runs. `agentik agents status` and the session's line at each prompt show each writer's phase.

The lane writes the job's events to `events.jsonl` in the job's folder, a foreground job too: one JSON line an event, `{n, at, event, ...}`, `n` from 1 with no gap. The events are `plan`, `reserved`, `shard.start`, `turn.start`, `turn.end`, `check.start`, `check.end`, `commit`, `shard.end`, `overlap`, `trial` and, last, `done` (a job on an endpoint has no `reserved`); no event holds a prompt, a check's tail or a result's text. Each turn's own lines go to `events-<round>.jsonl` in its run folder, up to 64 MB; a line past that is counted and dropped. `agentik agents fanout watch ID [--since N] [--json]` prints one line an event as it is written, from event N + 1, and ends with the job, with `fanout wait`'s exit codes; `--json` prints each event's object. A shard that waits for a place is one line more, `place.wait`, read from the live record: it has no `n` and is not in the file.

`fanout wait ID --json` and `fanout status ID --json` give, for each helper, `state`, `verify`, `commit`, `branch`, `head`, `from_sha`, `paths`, `rounds`, `turns` (the helper's stream turns summed over its rounds, so it never goes down at a mend turn; the `turn.end` event's `turns` counts the same), `cost_usd`, `seconds`, `result` (its last message, cut to 16 KB; the whole is in `result_path`), `events_path`, each check's `log` in `logs`, and `next`, the lines a caller may run next: for a helper `fanout resume` keeps, the merge and the two that remove the worktree and the branch, the branch's line left out where another helper's `next` names `fanout resume`, since the resume keeps that branch by name; for a writing helper it does not keep, `agentik agents fanout resume ID` alone, so no failing work is merged and the branch the resume starts from stays. While the job runs, each helper holds the same keys beside its live view, what is not known yet `null`, and `next` names `fanout watch ID` and `fanout wait ID`; in a lost job, a helper with no end reads `lost` and a writer's `next` names `fanout resume ID`. The job's `overlap` and `trial` ride beside them. Every `fanout` verb under `--json` prints one JSON object, a refusal included: `{"schema": "agentik.fanout.error/1", "code", "fields", "text", "fix"}`, with the exit code and the stderr line it has without `--json`, save three: `plan --json` carries its refusals inside its own `agentik.fanout/1` object, and exits 2 where it lists one and 0 where it lists none; a plan or dry run with no key stored exits 2 under `--json` and 0 without; and `yes.need` under `--json` has its own stderr line. `watch --json` prints one line an event, and its refusal is one object.

The lane reads each turn in Claude Code's stream format, so after this version the probe is owed again: `api status` names it as a step left until `agentik agents api probe` has run its passes in that format.

### Resuming a job

A helper with a check commits each round on its branch as `<branch>: <label>, round <k>`, the second line naming the run, the turn's state and the check's result, and its `run.json` names the round, the head and the money spent at each phase; every job keeps the job as it was read in `job.json` in its folder. That file holds each prompt whole, mode 0600 in a 0700 folder that only the account reads, and the sweep at a later fan-out's start removes the job's folder once its process has ended and nothing in it has changed for a week. `agentik agents fanout resume ID [--budget-usd N] [--only LABEL --prompt-file FILE] [--yes] [--json] [--detach] [--dry-run]` starts a new job, `ID-r2` (then `-r3`, a resume of a resume too), from an ended, stopped or lost writing job. It keeps each helper that reads verified (or `ok` and committed, where that helper has no check of its own or of the job's): that helper does not run again, and the new job's trial merges its branch with the new ones in the first job's order, against the first job's base. Every other helper starts again with the same label, type, prompt and check, from its old branch's last whole round; where that branch is gone or holds no commit, from the checkpoint the helper started at (the first job's base for a helper of the first job); and from the first job's base where it is merged. Its prompt is the brief with one lane section, an earlier job's cut, and says the rounds made, the paths changed, the paths a cut turn had touched in its old worktree (by name; nothing of them is carried) and the last check's failure. Nothing is committed in the old job's worktrees. The lane keeps what each worktree was when it made it, in the job's folder, where no helper writes, and a resume reads the cut turn's paths only where the old worktree is still that one. A `git worktree repair` that rewrites the worktree's `.git` file or its registration's `gitdir`, to the other path style or to a new place, reads as another worktree. Where it is another one, or an older version of the lane kept nothing, no git starts in it: the resume goes on from the branch, and the helper's line names the folder and why it was not read. `fanout status` of a lost job and the lane's `doctor` rows name such a worktree the same way, `worktree left: <folder>; not read: <why>`, and never as clean. The new job's budget is the old one less what each helper booked, a cut turn counted at its grant and a helper killed after its first round at the larger of its last turn's cost and its checkpoint's sum, unless `--budget-usd` gives it; it is reserved as a new job's and passes the same ceilings, and a budget left under the helpers' floors is refused with `resume.budget`, and a first job's base the repository no longer holds with `resume.from`. `--only LABEL --prompt-file FILE` starts that one helper, kept or not, with the file's text as its brief; a helper an earlier job of the chain kept starts from its kept branch's head. A job still running, one with a helper still running after its lane was killed (`fanout stop ID` ends it), or one whose resume still runs, is refused `resume.live`; one with every helper kept answers `resume.done` and exits 0. The old job's record gains `resumed_as`, and the new one's names `resumed_from` and the first job. Where the probe proved `--resume` on this machine (the writer pass's `resume` check, shown by `agentik agents api probe`), a mend turn continues the helper's own session, kept in its run's private config folder, with the lane's report of the failed check alone as its prompt; a resumed turn that does not start runs once more as a fresh turn in the same round where money is left for it, and a resumed job or an `--only` follow-up starts each helper fresh. `next`, in `fanout wait --json` and `fanout status --json`, is `agentik agents fanout resume ID` alone for a writing helper that is not kept.

## Where the rest is

- `design/05-local-lane-guide.md`: the router's changes, the rig, the knobs and the credentials.
- `design/01-local-agent-lane.md`, `design/02-local-rig.md`: the design and its measurements.
- `design/04-api-lane.md`: the API lane: why it left on 2026-10-31, what it found, and how it returned.
- `design/packets/`: how each change was built. `NICE_TO_HAVE.md`: what a review left open.

`make check` is the gate: seven stub-driven suites, 391 checks, among them the plugin on a bare machine (`tests/test-bare-machine.py`), with three suites rerun at the 3.9 floor; the lint, the doc gate, the public-hygiene scan and `claude plugin validate`. It spends nothing.

## License

MIT.

## Status

Status: version `1.46.30`.
