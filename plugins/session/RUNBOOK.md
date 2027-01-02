# agentik-session Runbook

What the README does not say: setup detail, choosing a profile, what
`local-only` measured on this machine, adjusting a session, and the budget
zones. Two facts govern everything below. First, anything you change with
`set` applies only to the running session; `--save` writes only a model tier. Second,
an unattended run cannot answer a permission prompt, so an unanswered prompt
resolves to deny, even though Claude Code still reports success. Read section
3 and the `local-only` entry in section 2 before you run anything unattended.

## 1. One-time setup

1. Install the terminal's launcher: `/session:install-cli` inside Claude Code, or
   `<plugin>/bin/agentik-session install-cli` (`make install` from a clone refuses a dirty
   `plugin/lib/`, `plugin/bin/agentik` or `plugin.json` with exit 2, then runs the same verb).
   It copies the plugin's `lib/`, `plugin.json` and the `agentik` door to
   `~/.local/share/agentik-session/<hash>/` (`<hash>` is of their names and contents, so a
   version bump alone is a new tree; an older copy is pruned unless a running
   process names it, on its command line or in its environment, or it is among the newest
   three), writes `~/.local/bin/agentik` where none or an older door is there (a newer or
   equal door stays byte for byte; a link, or a door with no `VERSION=` to compare, is left
   alone with one line), and writes `~/.local/bin/agentik-session`, its `VERSION=` line the plugin's, which
   runs that copy under `/usr/bin/python3` with `-I`, so
   neither the directory a command runs in nor a checkout can change it, with no clone or
   venv. `AGENTIK_PYTHON` names another interpreter; `python3` on PATH is the fallback. What
   Apple's interpreter adds to the environment, the package takes back, so a chain's `claude`
   and a gate job see what the launcher's parent had. A `SessionStart` moves a launcher that
   exists forward to the plugin's version, never back, and creates none; a launcher with no
   `VERSION=` is left alone, and the doctor names it. `--prefix <dir>` (default
   `~/.local`) moves both paths. Hooks do not use it, unless the switch below is on.
   The relay on a fresh Mac needs this step for its band; nothing else about the relay moves.
2. Install the plugin: `claude plugin marketplace add <clone>`, then
   `claude plugin install session@agentik`. The plugin wires its
   own hooks (`SessionStart`; `PreToolUse`, `PostToolUse` and
   `PostToolUseFailure` on every tool; `PostToolBatch`, `UserPromptSubmit`,
   `Stop`, `StopFailure`, `SessionEnd`, `PreCompact`, `PostModelSwitch`,
   `InstructionsLoaded`, `SubagentStop`, `SubagentStart`) through `hooks/run`, which execs
   the plugin's own `bin/agentik-session hook <event>`, never one on
   PATH. `SessionStart` and `Stop` hold a second command, `hooks/run line-wait`, which
   runs `line wait` in the background (`asyncRewake`): under `lines.wake: on`, the default, it wakes
   an idle session, whose turn has ended, for a line that waits; under `off` it ends at once.
   `lines.wake` is `on` or `off`, kept by hand: under `session` in a repo's
   `.claude/agentik/config.yaml`, and in the user's file under `profiles.<name>`, or under
   `defaults` for every profile. The repo's word is over the user's, and a profile's over
   `defaults`. An Auggie session has no such hook: its supervisor runs `line wake take`, which
   judges by the same rules, records the wake under the checkout's lock and prints one JSON
   object with the lines' IDs and the prompt, and `line wake return`, which gives a wake back
   by its ID. It wakes only where `lines.wake` and `wake.auggie`, beside `wake.codex` and
   shipped `off`, are both `on`, by the same layers. Nothing is merged into `~/.claude/settings.json`. To upgrade, the plugin
   first: `claude plugin update session@agentik`, which new sessions pick up and
   live ones when they respawn or run `/reload-plugins`; a new session moves the launcher. With
   the switch on, or under an older shim, hooks run that CLI. A CLI older than its
   plugin exits 2 on a hook event it does not know; the shim drops that exit
   on `Stop`, `StopFailure`, `SubagentStop`, `InstructionsLoaded`, `PostToolUseFailure`, `PostToolBatch`,
   `PostModelSwitch`, `PreCompact` and `SubagentStart` (keeping
   PreCompact's stdout, its block, and SubagentStart's, a helper's rule; the others' streams go to `/dev/null`), so no turn end,
   no helper's loop or end and no
   compaction you type is blocked. The older
   CLI's own doctor reads green: only a doctor of 2.0.0-alpha.4 or later
   fails its `plugin` line and names an event its CLI does not handle.
3. Run `agentik session doctor`. It checks the CLI, the python it runs under
   (and the newest known release, and the launcher's interpreter), the plugin and its
   dependencies; it warns on a launcher older than the plugin or with no `VERSION=`, and
   fails on a launcher whose tree is gone. A failed check names itself and exits 1. An
   unknown result exits 3 if no check failed.
   Its last rows read the instruction files (section "The instruction files a session
   loaded"), and none of them fails; after them, `hooks-start` is there only where the plugin's
   hooks cannot start, and it fails (section "When the guards cannot run").

Until the hooks fire, `agentik session status` and `budget` have no samples
and say so.

### The emergency: a bad hook in live sessions

A live session's hooks stay on the plugin version it started with until it respawns or runs
`/reload-plugins`. When a hook bug cannot wait for that (a PreToolUse bug denying tools), one
file moves every session on this shim to the launcher on its next hook:

1. Land the fix.
2. `/session:install-cli` from a plugin holding it, or `make install` from that commit.
   Touching the file first runs the old launcher.
3. `touch ~/.config/agentik/hooks-follow-launcher`.
4. `rm ~/.config/agentik/hooks-follow-launcher` once sessions have respawned.

The file's existence is the whole state: a regular file, not a link, under 24 h by mtime and not
in the future, with an executable regular file at `~/.local/bin/agentik-session`. It lapses by itself; a longer emergency touches it
again. No verb, profile, `session set` key, config layer, `AGENTIK_*` or `XDG_CONFIG_HOME` turns
it on. While it is on, the doctor warns and SessionStart's `systemMessage` says so, when the
launcher's code is this version or later. Mixed versions are the cost, as before this plugin
held its code. It cannot fix the shim itself, nor the mod, whose failure is a debug line. It has
not yet run under a real session.

### When the guards cannot run

A hook whose tool cannot start runs no guard. That is so where the plugin has no launcher that
runs, where `lib/agentik-tool.conf` cannot be read or has whitespace or a CR around a line, where
the runner `lib/agentik-session` is gone, and where `CLAUDE_PLUGIN_ROOT` is empty. Then:

- `SessionStart` prints a `systemMessage`: the guards are not running, why, and the command
  `agentik session doctor`.
- `PreToolUse` denies `Bash`, `Edit`, `Write`, `MultiEdit`, `Agent`, `Task` and `Workflow`, at
  exit 0 with a `permissionDecision` of `deny`, and a call whose `tool_name` it cannot read.
  Every other tool passes, `Read` among them.
- Every other event exits 0 in silence.

The way out is the terminal: `agentik session doctor` runs the installed CLI, another tree, and
its `hooks-start` row names the fault. Reinstall the plugin, then restart Claude Code. With
`CLAUDE_PLUGIN_ROOT` empty the plugin is whole and the row is absent: restart Claude Code.

On a machine with no Python that starts, the doctor cannot run either, so a hook exits 0 there:
`SessionStart` says so, and no call is denied.

Where the guards do run, a call they cannot judge is denied too. A rule that raises denies
`Bash`, `Edit`, `Write`, `MultiEdit`, `NotebookEdit`, `Agent`, `Task` and `Workflow`, the rule
named. A `PreToolUse` payload that is empty, is not JSON, is nested too deep or is no JSON object
is denied whatever its tool.

### The instruction files a session loaded

Claude Code fires `InstructionsLoaded` for each `CLAUDE.md` or `.claude/rules/*.md` file it
loads, at session start and when one loads later. The plugin's hook appends one line per event
to `instructions.jsonl` (0600) in the session's state directory: `at`, `file_path`,
`load_reason`, `memory_type`, `trigger_file_path`, `parent_file_path`, `globs`, `cwd` and
`agent_id`. It prints nothing, and the log stops growing at 256 KiB. The payload's fields are
the hooks reference's; no live event had been seen when the hook was built.

`agentik session doctor`, run in a repo, then adds these rows after `launcher`, and none of
them fails the doctor:

- `instructions`: the newest session whose log's first line has a `cwd` at or under the repo's
  main checkout (its worktrees included), each file it logged with its bytes as the file stands
  now (`gone` for one since deleted) and why it loaded, then the count and the sum. With no such
  log, one row says so.
- `tree-file` (warn): a checkout in the folder that holds the main checkout keeps a ledger
  with a `### Every session of the tree` section, and no `CLAUDE.md` of that folder is in the
  log. Render the tree's file from that ledger.
- `plugin-descs` (warn): an enabled plugin whose command, skill and agent descriptions sum
  past 1,024 B; a skill or command with `disable-model-invocation: true` is not counted.
- `memory-index` (warn): the repo's `MEMORY.md`, in Claude Code's project folder, past 8 KiB.
- `two-places` (warn): the repo's profile sets `effort` or `model`, and
  `~/.claude/settings.json` sets it to another value (`effortLevel`,
  `modelSettings.<m>.effortLevel`, `model`); case, spacing and quotes do not count, and an
  alias such as `opus` for `opus[1m]` does. Each place is named with its value as written.
- `memory-notes` (note): each memory note of the project folder (not `MEMORY.md`) written
  since the newest ended session of the repo in the ledger, the logged session and the running
  one aside, by name and first line, for the owner's batch.

The doctor prints bytes and no ceiling: the ceilings of these files are the decisions tool's.

### The edit gates

A file is gated when a list names it. The lists are layered as the instruction files are:

- each enclosing checkout's tracked `.claude/edit-gates`, relative to its top. Every folder
  above the target holding a `.git` entry (a folder, an empty file or a `gitdir:` file) is a
  top, and a folder spelled `<member>/.claude/worktrees/<n>` is one by its spelling, `.git` or
  none; the target is gated where any top's list names it. The walk up ends at a worktree's top,
  so a worktree's own list applies and its member's does not, while a nested clone that is no
  worktree takes the outer list too. A `.git` planted below a top, or a worktree's `.git` moved
  aside, takes no top's list out of force. A top whose list file is the user's list (the home
  folder holding a `.git`, while `CLAUDE_CONFIG_DIR` is unset) is no checkout's. The listing,
  the count, the outcome's files (gc1) and the list-removal check read the same tops;
- a folder's `<folder>/.claude/edit-gates`, which covers every repo under that folder: each one
  in a folder from the target's own up and strictly inside the home folder, its lines relative
  to its folder, less the folders at or below a governed top, one that holds its own list or is
  a worktree's top. So a `.git` with no list beside it (an empty file, a `git init`) takes no
  folder list out of force, and a folder's list inside a checkout that has no list of its own
  gates there. A folder's list file is gated wherever it lies inside the home folder and inside
  no governed top, so a `.git` holder placed above a folder's list cannot be given a list of
  its own: creating it is refused before the placing and after. The home folder's own list is the user's, and a path outside the home folder reads
  none. A path in `<member>/.claude/worktrees/<n>/` is matched as `<member>/<rel>`, so
  `*/CLAUDE.md` gates a worktree's `CLAUDE.md` as it gates the member's;
- the user's `edit-gates` in `CLAUDE_CONFIG_DIR`, else `~/.claude` (its lines absolute or `~/`).

A line is a path or a glob, `#` a comment. One grammar holds in every layer: `*`, `?` and a
bracket match within one path segment, never `/`; a segment that is exactly `**` matches any
depth, none included (`**/x.md` gates `x.md` and `a/b/x.md`, `hooks/**` everything under
`hooks`); a line with no glob is one file. In a checkout's or a folder's list a line starting
with `/` or `~`, or holding a `..` part, matches nothing. A line is the real path, never a
tracked link's name, in every layer: a listed link guards only its own spelling (the user's
list also matches the real path of a line with no glob). Every list file in force is gated
with no line, its removal included, and so is moving or removing the `.git` entry of a folder holding a
list (removing the whole folder is not refused). Creating that entry is refused too, where the
folder holding a list holds none yet: a `.git` there would make the folder a governed top and take
the folder lists below it out of force, so the reason names the list and says the owner places
the entry by hand. The `Write` and `Edit` tools, a Bash write (a redirection, `tee`, `cp`, `mv`,
`ln`, `install`), `touch`, `mkdir` and `install -d`, onto that `.git` or a path below it
(`mkdir -p suite/.git/objects`), are refused, and so are `git init` and `git clone` where the
folder they write the entry in is the call's folder, their folder argument or a `-C` folder (a
`clone` with no folder argument, the name it takes from the source). With `git init --bare` or
`git clone --bare` or `--mirror` the folder argument is itself the repository, and a leading
`GIT_DIR=` or `git --git-dir` names it: each is judged as that entry. A copy or move of a
folder's contents (`cp -R src/. suite`, a BSD `src/`, a glob such as `src/.*` that can match a
dot entry) is judged as creating each `.git` and `.claude/edit-gates` the source holds there,
and every one of them where the source cannot be read. A folder that already holds a `.git`
entry is untouched by this rule, so it refuses none of a checkout's own git use. What `touch`,
`mkdir` and `install -d` make is judged as a write: `touch`, `mkdir -p` or `install -d` of a
`.claude/edit-gates` is refused wherever the `Write` tool on that path is, and a copy, move or
link onto a `.claude` entry is judged as creating its `edit-gates`, refused where that path is
gated and the source holds an `edit-gates` or cannot be read; `mkdir .claude` alone passes. So a
`.git` holder placed above a folder's list cannot be made governed by these forms. The forms
these rules name keep whether a folder holding a list is a governed top as it was; the open
classes below do not. A list longer than 64 KiB has none of its
lines read and fails closed (eg5 R11 D4: a list of 65,536 bytes or fewer is read as a list;
one of 65,537 bytes or more is past the cap and matches everything under its folder): a checkout's or a folder's gates every file under its folder (a
member's, not its worktrees', whose walk ends at their own top), the user's every file under the
home folder (`/dev/null` and a file outside it stay writable), and
the refusal names the list and its size. `agentik decisions render` and `answer` add the files they write to
their scope's list; any other line is one the owner approves through the lane.
`agentik session gates` prints the lists as they apply where it runs: each enclosing
checkout's, each folder's, both from the nearest up, then the user's, each with its file and its
lines' count, and a list past the cap with its size.

The PreToolUse hook denies an `Edit`, `Write`, `MultiEdit` or `NotebookEdit` of a gated file in
every permission mode and every run, a helper's included; it never asks, since the `auto` mode
approved a hook's ask with no dialog. The reason names the path and sends the change through
the `decisions:instruct` skill, whose question reaches the owner. A Bash line is read too (g3):
a line holding none of `>`, `tee`, `sed`, `perl`, `cp`, `mv`, `install`, `python`, `rm`,
`unlink`, `git`, `touch` or `mkdir` costs one regex search and opens no file; otherwise `shlex` splits it, and a
redirection (a heredoc's own included), `tee`, `sed -i`, `perl -i`, `cp`, `mv` or `install` onto
a gated file, one level of `bash -c`, a literal `cd`, a `python -c` literal or a
`python3 - <<EOF` body beside `open(` or `write_`, are refused, as is removing a list file
(`rm`, `unlink`, `git rm`, `git checkout --`, `git restore`, `mv` from it). Both readings
expand an unquoted comma brace list and a sequence in a word as bash does, nested forms too,
and judge each word it gives (`rm -rf {.git,}` and `rm -rf .gi{t..t}` remove `.git`,
`tee CLAUDE.m{d,}` writes `CLAUDE.md`): a sequence of numbers or single letters, either order,
a step (bash 4's; `/bin/bash` 3.2 leaves it as it is) and a padded number giving both spellings.
A quoted or backslashed brace stays as it is; a quoted or backslashed end of a sequence is still
read as one, which only adds targets. A line whose forms would give past 4,096 words is refused
unread where any list is in force at the call's folder, with a reason that says so, and is held
by the outcome where none is. A write's or a removal's target that holds a pair with `..` that is
no sequence (`{d..ee}`) is refused where a list is in force, with its own reason. A target with `$`,
a backquote or a glob, and a line `shlex` cannot split, pass, and the gate holds its rule by
the outcome (gc1): before such a line it reads each file a list in force in the call's folder
names by a plain path, and those lists, into `sessions/<sid>/guard-open/<tool_use_id>.json`
(a sha256 each, size and mtime past 1 MiB, at most 64 files); at the call's PostToolUse or
PostToolUseFailure, a helper's too, it reads them again and removes the file. A file that
changed, appeared or went is one `changed` line in `guard.jsonl`, and one line to the session
and the owner names it: if the line ran the lane nothing is wrong, else restore the file and use
the skill. A change seen at a failure, or in a helper, is said at the main thread's next
PostToolUse or prompt; till then it waits as its own small file in
`sessions/<sid>/guard-said/`. A file there of its own naming that is no such record is one guard
error and is removed; anything else there is left as it is, and either folder, where it is a
link or no folder, is not used (one guard error a session). It never blocks and never restores. A `cd` or `pushd` inside `( ... )` ends at the `)` (a quoted or backslashed paren,
and a `case` pattern's, is no subshell's edge), and `popd` returns to its `pushd`'s folder; a `cd` or `popd` it cannot read leaves the folder unknown, and a relative target after it
passes the same way. A path matches by its absolute
and its real spelling, in any case where the volume folds case.

A second, loose reading (g6) reads the same line blind to quotes, comments and heredocs (its
brace lists expanded first, a list in a quoted span left), split at every `;`, `&`, `|`, newline, paren, brace and backquote: a redirect's word and the targets of
the commands above. A target of it the first reading did not resolve to the same path is tried
in the call's folder, in the folder a plain line's `cd` moved to, and in each folder the first
reading stood in; a gated one is refused with its own reason, which says the line was not read
with confidence, and its `guard.jsonl` line says `the loose reading`. So a line the first
reading cannot split, or a `cd "$T"` it cannot resolve, no longer passes when its target is
gated where the call runs; and a line that only carries a write's text as data (a heredoc into a
script, a quoted example, a commit message) is refused: keep the text in a file and name the file.
What neither reading sees passes, the creation of a listed folder's `.git` entry included: a
script file's own writes, a `python -c` or other interpreter's code that builds the path, a
command neither knows writes (`dd`, `truncate`, `git worktree add` or `git submodule add` onto
such a folder; `rsync -a src/ suite/`, and `tar -C src -cf - .git | tar -C suite -xf -`, which
put a source's `.git` in a listed folder and take the folder lists below it out of force), and a
name in a variable. These are open classes: the gate does not refuse them, and the outcome (gc1)
holds only the files a list names. One more open class is the lane's code (below): it guards
against drift in a session a person drives, not against a hostile process of that user, since
a process outside the session's process tree and environment that makes a terminal of its own,
or drives one a person has open (a terminal application's scripting, a multiplexer's keys), can
still read the code and answer itself.

The lane's write: `agentik session gates write <file> --from <draft> --preview` prints the diff,
the byte change and a hash and writes nothing; `--expect <hash>` writes the draft atomically,
keeping the file's mode, and refuses a file or draft changed since, a changed line of a
generated block, a `.json` draft that does not parse, an ungated target, and a list draft
longer than 64 KiB. A draft gated only by a list past the cap is no gated draft, so the lane can
bring that list to the cap or under. The preview's last line is its verdict, an `asks:` line at
column 0 (eg5 R2): `asks: nothing; the draft only adds to the list`, and only that whole line,
means the hash alone writes it; any other `asks:` line means the owner's code. No line of the
diff above it can equal it, since each starts with `---`, `+++`, `@@`, `+`, `-`, a space or
`\`, and a draft's last line without a newline is closed with `\ No newline at end of file`;
a target or draft path holding a control character is refused. Read the last line whole, never
a substring of the preview: a draft's comment `# asks: nothing` shows as `+# asks: nothing`.

On a list file the lane holds the owner's rules (eg2). First, the lines a list may hold: a
checkout's or a folder's list holds only blank lines, `#` comments and normalized paths and
globs relative to its folder. A line starting with `!`, `/` or `~`, a `..` part, a leading `./`,
an empty part or a `.` part is refused, each named with its line number, whatever the list held
before, so a list with such a line is brought to the grammar by one confirmed write. The user's
list holds absolute and `~/` lines alone: `!`, a `..` part, and a line that is neither (a
relative line, a `~other/` line), which its reader drops, are refused. A list is judged by its
place: a checkout's or a folder's list keeps the relative grammar even where `CLAUDE_CONFIG_DIR`
also makes it the user's, so a config folder moved inside a checkout holds a list of relative
lines. In every list a control character (U+0000 to U+001F but the line feed, U+007F, U+0085,
U+2028, U+2029) or a byte-order mark (U+FEFF) anywhere, a comment included, and a draft that
is not UTF-8 are refused, and so is a list file reached through a symbolic link, the file, its
`.claude` folder or any folder between them and the checkout's top: nothing is written through
it. A list whose `.claude` folder does not exist is refused in one line: make the folder first.
The preview of a refused draft says why, prints no hash and exits 1, on every list. Second, a
list only grows without a yes: the write goes
through unasked only where every active pattern of the current file, read whole with no cap,
and of `HEAD`'s copy where the file is tracked, is in the draft; patterns are compared as sets,
so a reorder, a repeated line and a changed comment ask nothing. `HEAD`'s copy is looked for
in every checkout the list is in, from its path as typed and from its real path; in each it is
the entry `HEAD`'s tree holds at the list's path from that top, matched in one Unicode
normalization form (a name tracked decomposed and typed composed, or the reverse, is the same
entry) and with case folded where the volume folds case, and every copy found counts. git is run by a fixed path
(`/usr/bin/git`, `/opt/homebrew/bin/git`, `/usr/local/bin/git`, the first that exists) with an
environment built from nothing (a fixed `PATH` and `HOME`, `LC_ALL=C`, no system or global
config, no `GIT_*` variable of the caller's). A path absent from `HEAD` and an unborn `HEAD`
count no pattern; any other failure of that read, no git at those paths included, counts as a
removal. The first write of a top's list takes the folder lists at or below that top out of
force, so where the target is a top's list that does not exist yet, every active pattern of
each folder list at or below the top that is in force before the write counts as removed,
shown with its list's path; a walk below the top that fails or runs past ten seconds counts as
a removal too. A top with no folder list at or below it takes its first list unasked, and a
top's list that exists adds lines unasked as before. Any other draft (one that drops or edits a
pattern, or brings a list past the cap, as it stands or as `HEAD` holds it, under it) is written
only on a code typed at a terminal: the preview names each pattern removed and says the write
will ask (for a list past the cap, the `asks:` line names the cap and the list's size); a draft
past the cap is refused over any list; the write prints
the patterns and a fresh six-character code on `/dev/tty` alone, never on stdout or stderr,
reads one answer there, and writes only where it is that code, after reading the file and the
draft again and finding the hash unchanged ("preview again" otherwise). A pattern shown there
or in a refusal has each character of Unicode categories Cc and Cf (the C0 and C1 controls,
the bidirectional and zero-width marks) and U+2028 and U+2029 escaped (`\x1b`, `\x9b`,
`\u202e`), so an old line cannot hide another; other letters are printed as they are.
With no terminal it refuses and names each pattern removed. Three checks come before any code
is made (eg5): inside an agent's session (a variable `CLAUDE_*` but the exact names that
`OWNER_NAMES` holds, `CLAUDE_CONFIG_DIR`, `CLAUDE_CODE_TMPDIR` and `CODEX_HOME`,
`ANTIGRAVITY_*`, `GEMINI_*`, `AUGMENT_*`, `AGENTIK_DRIVER`, `AGENTIK_ROLE` or `CLAUDECODE` in
the environment, or an
ancestor process named `claude`, `agy`, `antigravity` or `auggie` in any case) it refuses
before the terminal is opened; where a live `claude`, `agy`, `antigravity` or `auggie` process
is attached to the terminal's device it refuses (named by its executable, by its first word,
and, for an interpreter, by the script it runs, as in `node .../agy`, read behind the
interpreter's own options and their values, as in `node -r <file> .../agy`; one whose executable
cannot be read refuses too); and where the device is not shown to be a person's terminal
session it refuses: run the line in a terminal of your own. The device is a person's where a
live `utmpx` login entry of the user on it has a process that sits on that device and whose
parent is an accepted parent, or where its session leader's parent is one (eg5 R11 D1, R12,
R13, R21). Each process is named by
its executable's path as the kernel gives it (`proc_pidpath` on macOS, `/proc/<pid>/exe` on
Linux), never by its `argv[0]`, which whoever starts it sets; where the platform gives no path
(a permission error, a process that has ended) the check refuses. The accepted parents:

- a terminal application's own executable at its fixed path: Terminal
  (`/System/Applications/Utilities/Terminal.app`), iTerm2, Ghostty and WezTerm under
  `/Applications` and no other on macOS (eg5 R23), and on Linux `gnome-terminal-server`,
  `konsole`, `xterm`, `urxvt`, `foot`, `tilix`, `xfce4-terminal`, `alacritty`, `kitty`,
  `wezterm-gui` and `ghostty` under `/usr`;
- iTerm2's server (`~/Library/Application Support/iTerm2/iTermServer-<version>`), only where
  its own parent is accepted, since any process of the user can write a file there;
- `/usr/bin/login`, only where its own parent is accepted, since it is setuid and any process
  can start it (`login -pf` in a pseudo-terminal an agent holds);
- `/usr/sbin/sshd` or `sshd-session` (`/usr/libexec`, `/usr/lib/openssh`, `/usr/lib/ssh`), only where its own
  parent is accepted or it is the system's listener: run by root under process 1.

Process 1 is never accepted, and neither is `python`, `node`, `script`, an agent, `tmux`,
`screen` or an editor's terminal panel, so `gates write` does not ask inside a multiplexer: run
it in a window of the terminal application itself, or over `ssh`. On Linux, where a root
process's executable cannot be read by the user, a session over `ssh` or under `login` is
refused. What stays open after these checks, and is a criterion of Step 2's sandbox row (eg5
R12): `ssh localhost` with the user's own key, which passes through the system's listener; a
terminal application an agent scripts or launches (AppleScript, `open -a`), whose window then
shows the code to the agent; and a bundle an agent writes at a terminal application's path
under `/Applications` where that application is not installed. Any other `CLAUDE_*`
variable of your own shell, one a later release adds included, refuses too; the exact names
that `OWNER_NAMES` holds, `CLAUDE_CONFIG_DIR`, `CLAUDE_CODE_TMPDIR` and `CODEX_HOME`, say
nothing about who runs the line and pass (eg5 R8), and a near name such as
`CLAUDE_CODE_TMPDIRS` refuses. No flag, option or
variable stands in for the code. A gated file that is no list (`CLAUDE.md`, `DECISIONS.md`,
`SPEC.md`, a script a list names) is written the same way, only on the code: the preview's
`asks:` line says so, and the hash alone writes nothing (eg5 R7).

Several gated files on one code: `agentik session gates batch <manifest>` (row
s2-gates-batch-approval). A session writes the manifest, an ordinary JSON file:

```json
{"schema": "agentik.gates-batch/1", "top": "/checkout",
 "files": [{"file": "docs/SPEC.md", "from": "/drafts/spec.draft", "note": "why, in 60 characters"}]}
```

`top` is the checkout's own path, `file` a path below it, `from` the draft's path, and `note`
optional. With `--preview` (the default) it prints every change, a table of the files and a
SHA-256 over all of it, opens no terminal and writes nothing. You run the `--expect <hash>` line
it prints in a terminal of your own: the same is shown there, the table last, directly above one
code. Its first line says how many lines follow: set the terminal to keep at least that many, or
the first changes are gone when you scroll up. The checks before the code are those above. The
terminal is judged again just before the code is made and again after your answer, and what was
typed before the code is dropped. Then the branch, the manifest, every file and every draft are
read again: one difference and nothing is written. A detached HEAD is shown with its commit, and
there another commit is a difference too. Where git gives no answer, at the preview or at either
reading, nothing is shown for approval and nothing is written.

- What a batch takes: files of one checkout, on its volume, reached through no link, each named by
  a list or lying in a folder a list names (`spec/*` takes `spec/proposed/x.md`), with the rules of
  one write. A list file is refused: write it by itself. At most 40 files, 3,000 diff lines, 1 MiB
  a file and 256 KiB of diff text; a file and a draft are UTF-8. Every reason is named at once.
- How text is shown: a backslash is doubled, and a character that would not show (a control, a
  bidirectional or zero-width mark, a space that is no plain one, a space at a line's end) is
  written in hex, `\x09`, `\u202e`; so is a run of spaces in a file's or folder's name. A long
  line goes on in rows that start with `~ `, and no other row starts so: a folder's row in the
  table starts with `in`. The table
  flags the lines that hold such a character (`escaped 2`) or any letter outside ASCII
  (`non-ASCII 3`), since two letters can still look alike.
- What it promises: each file is written whole or not at all, and an error puts back what was
  replaced and exits 1 with each file's state. Before it says that it wrote, every file is read
  once more: one that no longer holds its draft, or that has a second name (a hard link), is such
  an error. A state is what is at the file's path at that moment; where the file's folder or the
  checkout's was moved or replaced, the line says that and gives no state. Where a put-back
  replaced text that was neither the draft nor the old text, a second line for the file says so:
  that text is lost. A kill, a power loss, or a put-back that fails (a folder made read-only) can
  leave some files written and others not; each then holds its old text or its approved draft.
- After such a stop, the next run names any copy left in the checkout's top folder and refuses:
  names that start with `.gates-batch-` are kept for these copies. Remove those files, preview
  again and type a new code: the
  files that already hold their drafts are listed as `already as drafted`, and the rest are
  written.
- Each approval leaves a file, mode 0600, in the state folder's `gates/`: when, where, the hash
  and each file's hashes, never the code. No program reads it, and any process of yours could
  write one, so it proves nothing. Where it cannot be written, a warning says so and the files stay.
- Open to a hostile process of the same user, beside the cases above: a change made in the moment
  between a check and its rename and undone before the read after it, a write through a handle
  opened earlier on a staged copy, and a direct write or a hard link made after a file's last
  read.

The gate reads a top's patterns as the union of its list on disk and the list
`refs/heads/main:.claude/edit-gates` holds, read from the repository's common directory's object
store with no process spawned, so replacing a worktree's list on disk (`git reset --hard`, a
`cp` onto it) drops no pattern of `main`; main's copy past the cap, or one that cannot be read,
gates every file under the top. A git line that overwrites a gated path is refused: a path
`git checkout` or `git restore` names is judged as a write, and `git reset --hard` (`--merge`,
`--keep`), `git checkout -f`, `git switch -f`, `git stash` (but `list`, `show`, `drop`, `clear`,
`create`, `store`), `git revert`, and a folder, `.`, glob or magic pathspec are refused where a
list in force gates, or may gate, a file under the folder git writes. Each named verb's flags
are read as git reads them: bundled (`-qf`), with an operand attached (`-bnew`), and a long
flag's unique prefix (`--har`, `--forc`, `--worktre`); an alias the line's own `-c alias.<name>=`
defines is expanded and judged. Where the reader cannot decide that the line writes no gated
path (an option of a named verb it does not know, an ambiguous prefix, a `--config-env` or `!`
alias, one the loose reading cannot split) it refuses (eg5 R12 F4). An alias from a
configuration file or from `GIT_CONFIG_*` variables is not read: an open class, as is a verb
in a variable. These refusals stand as
built until Step 2's sandbox replaces the hook (eg5 R11 D3); the verbs `git merge`, `pull`,
`rebase`, `cherry-pick`, `am`, `apply` and `read-tree -u`, and `main` moved by `git branch -f`
or `update-ref`, are not covered: an open class, refused by no rule here.

It has no knob: no profile key, session setting or variable opens a path. It fails open, but
for a list past the cap, a line past the brace bound and a target holding a brace form it
cannot expand where a list is in force, which fail
closed as above: an error lets the call through and writes an `open` line to the session's `guard.jsonl` (0600,
64 KiB at most), the only `open` line it writes; each refusal and each `changed` line is logged
there too, a helper's by its `agent_id`. It spawns no process and reads no launch line. The
doctor's `guard` row, after the `instructions` rows, says it is on, how many lines are gated
here (the three layers' sum), and for the repo's newest logged session `N refusals, M guard
errors, K gated files changed by an unread line`; it is `warn` when M or K is above 0. An old
log's `open` lines for an unread line count as neither. The row ends with each guard that an
entry's title arms: the entry, the file and the line that arm it here, or `no line here arms
it`, which is no warning. Under `auto`, whether the lane may write inside a `.claude` folder is the
owner's test (hq design/09 §7.2, step 7).

`agentik session guard [--json]` lists the line rules and the edit gates where it runs: whether
each is armed, what arms it, and how many of its refusals this session's log holds, 64 KiB at most
(no count with no session; a call two rules refused counts in both). It leaves out the plugin's
other denials (a spawn's, a Workflow call's). It writes nothing and changes no guard.

## 2. Choosing a profile

Four constraints apply before you pick a lane, not after:

- `local`, `local-only`, and `scratch` run through your own `agentik-agents local`,
  which points `ANTHROPIC_BASE_URL` at the router. That disables Remote
  Control and voice dictation for the whole session. Use a seat profile
  (`frontier`, `balanced`, `review`) if you need either.
- The local-agent design names a local model on the main thread as an
  explicit non-goal. `local-only` and `scratch` do exactly that.
- `agentik agents route`'s local policy caps local subagent concurrency at 1. Local
  subagents run one at a time: ten of them is ten sequential runs, not a
  parallel sweep. Local is cheaper, not faster.
- A bare `Bash` allow in a `tools` list is not a sandbox. File tools take
  absolute paths, so a restrictive `cwd` buys nothing. `PreToolUse` hooks
  still fire and still deny.

`local-only` is the outlier: it is the only profile that can leave the seat
completely idle end to end, but the measured cost runs about 65 seconds per
turn (see below), and its own design guidance argues against using it as a
default. `agentik session config list` shows every profile; the shipped ones:

| config | lane | main thread | subagents (`tiers.build`) | effort | tools | posture |
|---|---|---|---|---|---|---|
| `frontier` | seat | opus | opus | high | default | signal |
| `balanced` | seat | opus | sonnet | high | default | signal |
| `local` | local | seat | agentik-agents local routing | high | default | signal |
| `local-only` | local-only | local default (27B) | local default | medium | default | off |
| `scratch` | local-only | local default | local default | low | default | off |
| `review` | seat | opus | opus | high | Read, Glob, Grep + plan mode | signal |

`frontier`, `balanced`, and `review` also load the respeak plugin, via
`--plugin-dir`.

- `agentik session start frontier`: full-effort seat work, opus on both
  threads. Pick it when the task needs the strongest model everywhere. Cost:
  full seat billing at `high` effort.
- `agentik session start balanced`: opus main thread, sonnet subagents. Pick
  it as the default seat config when subagent work does not need opus-grade
  reasoning. Cost: seat billing, lighter than `frontier` on the subagent
  side.
- `agentik session start local`: seat main thread; subagents go through
  `agentik-agents local`'s own router preflight and credential rules, which
  never replace your seat OAuth. Pick it when opus should drive but
  subagent work should stay off the seat. Cost: subagents serialize (see
  above), plus routing overhead per call.
- `agentik session start local-only`: local model on both threads at
  `medium` effort. Pick it only for the mechanical, bounded work the design
  doc scopes to rung 0 (retrieval, summaries, inventories, first-pass
  review, run-the-tests, bulk edits with a test as the contract), entered
  only through a named `local-*` agent with a small tool list. An unnamed
  agent belongs on rung 1 instead. Cost: about 65 seconds per turn measured
  (see below). With no permission mode set, an edit is declined outright.
  Not a daily driver.
- `agentik session start scratch`: same local-only lane, `low` effort. Pick
  it for throwaway exploration you would not run unattended. Cost:
  same serialization and reasoning-speed limits as `local-only`, at a lower
  effort ceiling.
- `agentik session start review`: opus, `high` effort, tools restricted to
  `Read`, `Glob`, `Grep` plus plan mode. Pick it for an audit that cannot
  edit anything by construction. Cost: full seat billing at `high`, same as
  `frontier`.

### What local-only actually measured (2026-09-05, this machine)

- `qwen3.8:27b-mtp-q8_0` is what `local/default` resolves to: 29 GB, already
  pulled.
- `agentik agents route --check`: 8 ok, 0 warn, 0 FAIL.
- Cold start evicts whatever model is resident and loads the 27B: about 25
  seconds.
- 155 s: local-only, tools limited to `Read`, `Glob`, `Grep` (3 tools), 2
  turns, a trivial read-a-file task.
- 327 s (about 65 s/turn): local-only, full default tool roster, 5 turns, a
  real edit task, no permission mode set. This number and the 155 s figure
  above are not interchangeable: different tool counts, different turn
  counts, different task shapes.
- On the 327 s run, the model reasoned correctly: it found `divide()`,
  ruled out the irrelevant file, and wrote the right guard. The `Edit` call
  itself was declined. Nobody was there to answer the prompt, and an
  unanswered ask resolves to deny. Claude Code still reported
  `subtype=success` / `is_error=false`. `agentik session` classified the run
  `PARTIAL`, because it reads `permission_denials` in the transcript rather
  than the process exit code.
- Router ledger for both local-only runs above: every request routed
  `local`, zero non-local. The seat stayed untouched on both.
- `agentik agents route`'s local policy: effort default `low`, max `medium`;
  `max_tokens<=8192`; concurrency 1.
- `[claude-code:unrecognized_model]` on stderr for `local/default` is
  expected and benign; the agents plugin's own end-to-end rigs grep it out.

## 3. Configuring and adjusting sessions

**Every `set` is session-only; `--save` writes a model tier alone.**

Applying a config never writes to `~/.claude/settings.json` either. Every
knob becomes a per-session CLI flag: `--model`, `--effort`, `--tools`,
`--permission-mode`, `--plugin-dir`, `--setting-sources`, `--settings`,
`--append-system-prompt`, `--add-dir`, `--name`. A configured session is
exactly as disposable as an unconfigured one. Run
`agentik session start <profile> --dry-run` to see the literal command before
it runs anything.

`set` writes to an overlay keyed by `$CLAUDE_CODE_SESSION_ID`. The
`SessionEnd` hook drops that overlay when the session ends.
`--save` on any key but `tier.<role>` is refused (exit 2) and writes nothing:
the profiles are the one table (`profiles.yaml`, then the layers below), so a
profile's field is changed in the user's `profiles.yaml`, under `profiles:`.
No verb writes `configs.json` any more; one an earlier release wrote is read
for the hooks' checkpoint cadence alone, one release more.

Two kinds of key behave differently:

- Launch-time keys (`lane`, `model`, `effort`, `subagent_model`, `tools`,
  `permission_mode`, `plugins`, `setting_sources`, `add_dirs`,
  `fallback_model`, `settings`, `env`) cannot change a process already
  running, and a session-only `set` of one **is not applied by the next
  `start` either**: the overlay dies with this session, and `start` reads the
  profile. `set` says so, and prints the in-session command that does
  change it now:

  ```
  note: model is a launch-time setting. This session-only record is
  informational -- it will NOT be applied by the next `start` ... To change
  it in this session right now, run  /model opus. To change what `start
  frontier` launches, set it under `profiles: frontier:` in
  ~/.claude/agentik/profiles.yaml.
  ```

  `--config NAME` is only accepted together with `--save`: a session-only
  change always lands on the session you are in.

- Live keys (`posture`, `reserve_pct`, `checkpoint`, `notes`) take effect
  immediately, no restart needed.

`agentik session config show [name] [--stored]` marks whatever the overlay
is shadowing:

```
posture   ask   <- session only; stored: signal
```

Three keys are guarded because a typo or a bad value bricks or weakens every
future `start`: `permission_mode` and `effort` must be values the CLI
accepts; `setting_sources` must include `user`, since dropping it removes
`~/.claude/settings.json` and with it the break-glass `PreToolUse` guard and
these hooks. `env` refuses `PATH`, `PYTHONPATH`, `DYLD_*`, `ANTHROPIC_*` and
the credential variables outright. `name` and `description` are not settable.

Commands: `agentik session set <key> <value>`,
`agentik session set tier.<role> <model|off> [--until <zoned time>] [--save [user|repo]]`,
`agentik session set cap <model|off> [--until <zoned time>]`,
`agentik session set fill <reset|opus> [--until <zoned time>]`,
`agentik session set fill off`, `agentik session config list`, `agentik session config show [name] [--stored]`,
`agentik session profile [name]`. `config new` and `config delete` are refused
(exit 2): add a profile under `profiles:` in the user's `profiles.yaml`.

### Model tiers

Every profile holds `tiers`, five roles each with a model and an effort (hq
design/13 §3), shipped in `profiles.yaml`'s `defaults`:

| role | the work | model, effort |
|---|---|---|
| `design` | a design record, a refutation, a decomposition | fable, high |
| `build` | a packet with an acceptance table; a review of landed code | opus, high |
| `words` | a respeak edit, a record from a hand-back | sonnet, medium |
| `mend` | one small commit whose test the brief names | sonnet, high |
| `lookup` | a read-only search, a summary of named files | haiku, low |

`orchestrator-opus` holds `design` at opus; `local-only` and `scratch` send
every tier to `local/default`; `balanced` keeps sonnet as its build tier. No
shipped profile says `xhigh`. `agentik session profile <name>` prints the table
as resolved here, the lines a brief pastes. `start` exports `tiers.build`'s
model as `CLAUDE_CODE_SUBAGENT_MODEL`, so a spawn that names no model runs on
the build tier; the doctor warns when the variable differs from the table.
`subagents` is read as `tiers.build`'s model for one release.

The user file is `$CLAUDE_CONFIG_DIR/agentik/profiles.yaml` when it exists,
else `~/.claude/agentik/profiles.yaml`; its `defaults.profile` names the profile
a repo naming none runs (read after the repo's `session: {profile: ...}`, before
`frontier`). The tiers' layers, lowest first, role by role: the shipped
`defaults`; the user file's `defaults`; the shipped profile; the user file's
body of it (`profiles: <name>:`); the user file's top-level `tiers:` block,
which overrides a role in every repo; the repo's `.claude/agentik/config.yaml`,
then its `config.local.yaml`, each by its top-level `tiers:` block, the one
spelling (`session.tiers` is not read, and the doctor's config row names it
unknown); last, when `start <profile>` named the profile, that profile's own
tiers again (shipped, then the user's body), so a launched `local-only` stays
local whatever a repo says. A profile named on the start line re-applies the
tiers its body states above every file, as it does every other field, and
`set tier.*` sits above it; frontier, packets, builder, orchestrator and
orchestrator-opus state `build: opus`, so under their start a file's build tier
loses. A layer's model that names no family or is null, and its effort that is
not one of low, medium, high, xhigh and max or is null, is skipped (the role keeps
the layer below it), and the doctor's config row names
`<layer>: tiers.<role>.model` or `.effort`.

```yaml
defaults:
  profile: orchestrator
tiers:
  mend: {model: opus}
```

Two session words, neither kept by a profile. `set tier.<role> <model>
[--until <zoned time>]` changes one role for this session, shown as
`tiers: build sonnet to Ddd HH:MM` by `agentik session rules` and on the
SessionStart line, gone at its time or the session's end; `off` drops it.
`--save` writes the role into the user file's `tiers:` block, `--save repo`
into the repo's `config.yaml`; the block is rewritten whole (comments inside
it, blank lines after it and CRLF endings are not kept), every line outside it
stays. Then the verb resolves as the next session here would, with this
session's launch profile; when the role's model is not the one written, it
names the file and block that holds it (`... is sonnet, from
<repo>/.claude/agentik/config.yaml: tiers: change it there`; under a launched
profile's body, `change it under profiles.<name>.tiers in` the user file) and
exits 1. A
model word, for `set tier.<role>` and `set cap` alike, is letters, digits and
`. _ / [ ] -` (`opus`, `claude-opus-5-5`, `opus[1m]`) naming a family, refused
(exit 2) before anything is written; `--save` writes it quoted. `set cap <model>
[--until <zoned time>]` holds every tier at that family or below
(`cap: opus to Ddd HH:MM`); `--save` and `--config` are refused, and a `run`
launcher hands a cap with an end to its successor while the end is ahead, as it
hands `fill`.

The role check. A spawn names its role with a line `tier: <role>` in the Agent
call's prompt (any case, a trailing full stop allowed; the first line naming one
of the five roles counts). When the call's model, else its agent file's `model:`, ranks
above the role's (fable, opus, sonnet, haiku, local, highest first), the spawn
gate warns under posture `signal` or `ask` and refuses under `deny`. A spawn
naming no role meets the family rule alone, which runs first, in every posture,
a helper's call too: a helper never starts above its session's family (a Sonnet
session starts no Opus helper, a Haiku session no Opus or Sonnet one), and the
refusal names the session's family as the `model` word. Where the session's
model is not known (no record yet, its two records disagreeing after a switch,
a model naming no family, or a helper's own spawn) a Fable helper alone is
refused: it starts only under a Fable session.

Fable reviews (row s2-fable-reviews-under-opus). Where the session's `helpers.fable` is
`review`, a main thread's Fable helper under an Opus, Sonnet or Haiku session passes when its
agent type is a reviewer and the count is not used up. A reviewer's own definition gives
`tools:` on one line, each entry one of Read, Grep, Glob, LS, NotebookRead, Bash, BashOutput,
KillShell, Write, TaskStop, TodoWrite, WebFetch and WebSearch in that spelling (Write and Bash,
since a reviewer writes its report and runs tests). Any other word refuses and is named, and so
does a form not read for certain: a comment in the list, a list over several lines, a second
`tools:`, or frontmatter that is not plain `key: value` lines. A type that states `memory:` or
`mcpServers:` is no reviewer either, since each gives it tools its list does not name. A
definition is a file whose own `name:` is the type, never a file's name alone, and each one in
the project's folders and the user's is judged, not the nearest alone; a plugin's type is found
as below.

The count is `helpers.fable_max` (2) for a session's life, in `fable.json` in the session's
folder, so it survives a resume. In a chain (`CLAUDE_SESSION_CHAIN`) it is one count for the
chain and the local day, in `respawn/<chain>/fable.json`; a later day on that file counts too,
so a clock set back gives none, and a clock once set far ahead holds the count until the person
removes that day, which the refusal names. It is taken under `.fable.lock`, so two calls cannot
both take the last; a count or folder that cannot be read or written refuses. A call that the
role check refuses uses none; one that the budget posture, another hook or the person refuses
later has used one. Only the user file's defaults and the profile's body set either key, from
the next session or the next `set`; a repository's file cannot. `agentik session rules`,
`status` and `describe config helpers.fable --json` give both and the count, or `count not
read` where it cannot be reached; `status` prints its line only where one of the two is set or
a Fable helper has been counted. From a shell that is not the session's own, `status` gives
the count of the chain whose `sitting.json` names the session, else the session's alone, and
says which; `rules` in no session gives none. A profile's pin wins, a helper's own call is
refused as before, and `house_rules: off` turns all of it off.

The type's model counts. A call that names no `model` is judged, by the family
rule and the role check alike, on the `model:` in its agent type's frontmatter.
A type is found as Claude Code names it: by the file's frontmatter `name:`,
else the file's name. A type `<name>` is looked up in the `.claude/agents`
folders of the working directory and each ancestor up to the repo's root (the
folder holding `.git`), then `$CLAUDE_PROJECT_DIR`'s, the nearest folder that
defines it winning, else the user's (`$CLAUDE_CONFIG_DIR`, else `~/.claude`,
then `agents/`). A plugin's type `<plugin>[:<folder>...]:<name>` is looked up in
`<installPath>/agents` (its subfolders the type's namespace) of each install of
`<plugin>@<marketplace>` in that folder's `plugins/installed_plugins.json`. Where
two files claim one type, the highest family counts. Only regular files are
read, the frontmatter to 256 KB. A refusal names the type and its model; name
`model: 'opus'` on the call, which outranks the file. A type with no file, no
`model:` line or `model: inherit`, and a built-in type, meet no rule;
`CLAUDE_CODE_SUBAGENT_MODEL` is not read.

The start applies the profile. `start <profile>` takes every profile
`profile` lists. A start, and each start of `run`, whose claude arguments name
no `--model` passes the profile's `--model` and `--effort`; a `--model` on the
line wins, and the profile then passes neither. `run` passes them on the seat
lane only. `run` with no first prompt sends `run.prompt`, or none where the
repo has no charter folder yet (section 4); under `starter` it is refused
(exit 2). Give one with `agentik session run -- "<first prompt>"`.

An overlay set with `set` is confirmed gone once the `SessionEnd` hook
fires: this is covered by test, not just by design. It depends on the plugin's
hooks firing, per section 1.

**Fill: `agentik session set fill <reset|opus> [--until <zoned time>]`, and `set fill off`.**
Fill (section 4, Priority and pacing) is the owner's word, never a key: it
joins no configuration and no profile, and `--save` or `--config` is refused.
`set fill` writes `fill` into this session's overlay as the word and three
zoned times, `{"word", "until", "week", "set"}`, and prints `fill: <word> to <Ddd
HH:MM>`, local, as the band line writes the week's reset.

- The end. `--until` takes an ISO time with its zone. `opus` needs it; `reset`
  alone ends at the week's reset, this session's own newest seven-day
  reading's `resetsAt` on the admission ledger (another session's may be
  another login's). A later `--until` is cut to the week's reset and the line
  says ` (the week's reset; --until named <given>)`. Exit 2: `opus` with no
  `--until`, a time with no zone, an unknown word, `--until` beside `off` or
  another key. Exit 1: a passed time, no seven-day reading of this session's.
- The seat. Refused, exit 1, nothing written: `--save` or `--config`, no
  session id, a helper or a relay child (`CLAUDE_SESSION_HELPER`, `RELAY_ROW`,
  a depth of 1 or more), a resolved profile other than `orchestrator` and
  `orchestrator-opus`, or a window in force under 1M.
- The read. The word binds only while its record is whole, now is before its
  end, its end is not past its week, and the seat still holds, at every read:
  a `/model` switch to a 200k window turns it off and back. Only this session's
  overlay is read. `agentik session rules` prints `fill: <word> to <Ddd
  HH:MM>`, `fill: off`, or `fill: off (<why>)` last; the SessionStart line's
  `fill off` becomes `fill <word> to <Ddd HH:MM>` and each prompt says `fill:
  <word> to <Ddd HH:MM>` while it is on; a spawn line on the admission ledger
  carries `fill: <word>` only then.
- One terminal. With no launcher the word ends with the sitting, since
  `SessionEnd` deletes the overlay. Under `agentik session run`, `set` also
  writes `<chain home>/fill.json` (`{"session", "fill"}`; `off` removes it),
  and before each start the launcher hands a copy the session that just ended
  held, its time ahead, to the successor's overlay and says `<chain>: fill
  <word> to <Ddd HH:MM> goes to the successor`; any other copy is removed.
- `agentik session set fill off` removes the chain's copy first, then drops
  the key, so a kill between the two leaves the successor nothing to take. It
  is never refused by the seat: a helper, a relay child or another profile may
  run it. It is refused with `--save` or `--config` (exit 1), with no session
  id (exit 1) and with `--until` (exit 2).
- A failed write. `set fill <reset|opus>` writes the overlay first and the
  chain's copy second; when either cannot be written (an OSError), the verb
  takes back what it can, the copy first and the overlay's word second, and
  exits 2 with one line on stderr that says what still stands, never a
  traceback: a failure leaves the successor less fill, never more.

**The priority and pacing keys.** `session.priority` and `session.pacing` sit
in the shipped `defaults`, both on in every shipped profile. Any layer
overrides them field by field: the user's `profiles.yaml`, the repo's
`config.yaml` or `config.local.yaml`. `set` does not take them. A layer may
replace one level's text, and the names S1 to S4 and their count stay fixed.
Quote each text, since it holds ": " and a bare scalar is refused:

```yaml
session:
  priority:
    levels:
      S4: "the rest: review notes and polish, filed in NICE_TO_HAVE.md; never ahead of S3"
  pacing: {fallback: 2400, waiting: 2}
```

`enabled: false` turns a part off, and SessionStart then prints nothing of
it. A level text is one line of 1 to 240 characters, `fallback` 60 to 3600
seconds, `waiting` 1 to 9, `meter_line_minutes` 0 to 1440 (packet b1: the
meter's percent line below the checkpoint at most this often, 30 by default; `0`
is every prompt; it holds whatever `enabled` says). Anything else, or either key set to null or a
scalar, fails the resolve and names the key. A field outside them is dropped
and listed for the doctor as `<layer>: session.<key>.<field>`.

**The reconcile key.** `session.reconcile` turns on the reconciler's
detectors for a repo that holds a tree file (packet R2). It resolves through
every layer as `respawn` does, and only `agentik session reconcile` checks
it, so a bad key never refuses a session: the verb exits 2 and names each
bad key by its path.

```yaml
session:
  reconcile:
    tree: suite.json          # required: a repo file with a `repos` list
    goal: [tool-a, tool-b]    # the repos whose landing counts; default every repo but this one
    window: 14                # days the detectors look back
    every: 24                 # hours between runs; the floor is 24, the ceiling 8760
    detectors: [eff.idle]     # default all three
    thresholds: {eff.idle: 5} # a number, 0 or more, per detector
    read: {every: 168, floor: 168, turns: 40, context: 120000}
    record: history/reconcile # a relative folder inside the repo
```

`reconcile: false` is off, as no key is. The record folder's real path, its
links followed, lies inside the repo and outside `.git`, and the folder can
be written; else the verb exits 2 before the detectors run.
Where the repo's records live outside its clone, `record` is read under the
records folder, and the charters the detectors read are its own; where they
are declared out and the key is unset or does not resolve, the verb exits 2
with the key's line and writes nothing (packet rr5c).

`agentik session reconcile [--json] [--force]` runs in the repo. When the
newest `<record>/YYYY-MM-DD.md` says it ran less than `every` hours ago it
prints `not due until <time>`, exits 0 and writes nothing; delete the record
or pass `--force` to run now. A record named or stamped after now (a clock
that ran fast) is named in one line on stderr and left out, so it holds
nothing off. Otherwise it writes that date's record (a
second run on one date replaces it): the run line, then one row per detector
with its value, threshold, flag and the shell command that reproduces the
value, never a charter's or a transcript's text. It exits 0 when nothing is
flagged, 1 when a finding is and for nothing else, and 2 on any error, in
one line; `--json` gives `{due, record, flagged,
findings}`, or `{due, last, next}` when not due.

## 4. Budget and checkpoints as a signal

The band above the prompt (`session: <model> · <window> · ctx <c>% (<ceiling>) · turns <t>% · <zone>`, e.g. `session: opus 5.5 · 1M · ctx 64% (400K) · turns 6% · notice`; the zone's word is left out while it is `clear`, and `status` keeps `zone clear`, packet pl1) is the plugin's hooks module. The model is `meter.json`'s, shortened; the window is the one the ceilings apply; the figure beside ctx is the context ceiling the percent is a share of (`meter.json`'s `ceilings.context`), left out with its brackets where there is none; `1M (engine 200K)` means the meter has not caught up with the engine's latest reading (`measure.json`), and its next tool closes it (a session whose `resolved.json` has no `windows` block, written before they existed, stays so until a SessionStart); `status` prints the same in its `model:` line with the id and the window's source. A part it cannot read is left out. At session start the module runs `agentik session mod start --session <id>`, and `status` and `doctor` print `mod: seen` or `mod: not seen` (a `-p` child or a refused module is not an error).

The same module keeps the admission ledger, in `observe`: it records and never refuses. Six hooks (start, a rate-limit reading, a helper's spawn, a SendMessage resume, a helper's turn, the end) each run `agentik session admission record --session <id>` with one JSON object on stdin; the verb appends one line to `${XDG_STATE_HOME:-~/.local/state}/agentik-session/admission/ledger.jsonl` (dir 0700, file 0600) under a lock waited for at most 2 s, exits 2 on a refused kind, key, id or JSON and 3 on the lock, writing nothing then. An `end` adds a `done` with `swept: true` for each of that session's spawns left open; past 29 hours the ledger is renamed `ledger.1.jsonl`. A failed record is one `admission: record <kind>: …` line in the debug log, never an error; a spawn's prompt and a message's text are never sent. One kind no hook of the module writes: `back`, a hand-back's cost, which the plugin's Stop hook appends itself under the same lock (see the launch room below), and which `record` refuses on stdin, as it refuses `verdict` and `spend`.

Before each spawn, and each SendMessage resume, the module asks `agentik session admission admit --session <id>` for a verdict (one JSON object on stdin: the spawn's type, model, parent model, background, fork, its `tool_use_id`, the window readings and `resume`). Inside the same lock the verb reads the ledger, projects the five-hour window's peak at its reset (the burn of each active main thread, each running helper's life left and the new spawn's, fit from the ledger once it holds 20 ten-minute intervals, seeded before), appends one `verdict` line and prints `{verdict, mode, text, peak, window, resume_at}`: `admitted`, `unread` (no five-hour reading, and the week under its ceiling), `stale` or `wait` (the reading's reset has passed), `denied` (the seven-day window at its ceiling), `deferred` (interactive) or `not-started` (`-p`), the last three with the text the Agent tool will show once refusals are built. `resume_at` is the reset a holder waits for: the five-hour one, the week's on a weekly denial, null with nothing to name. `session.admission` sets `ceiling` (97), `margin` (3), `ceiling_7d` (97), the `seeds` and the window override below; `mode` is `observe` only, so nothing is refused yet: each answer is one `admission: admit …` line in the debug log, and the spawn goes ahead whatever it says.

The band shows the window: at every `record` and `admit` the verb rewrites `admission/band.json` (0600, after the ledger's lock, under its own `band.lock`, never waited for: a build already running goes round for the new line) with the newest five-hour reading, its projected peak with no new spawn, the helpers in flight, the room left for spawns of the parent's family under `ceiling` less `margin`, the `deferred` and `wait` verdicts since the window began and the seven-day reading. Two logins on one Mac are told apart by a reading's seven-day `resetsAt`, to the minute, since the statusline names no account: with two or more in the ledger, each session's band (its reading, fit, helpers and room) and each verdict use only its own account's lines, and band.json adds `accounts` and `sessions`, from which each session draws its own (packet S35); its top level is the current login's entry, the key of the newest keyed reading, and a request with no list and no readings of its own is judged on that login too (packet S42); the one-at-a-time gate on a stale reading also counts the verdicts of other sessions with no key, so sibling relay rows still wait for one another. The module draws it as a second line under the session's, cut to the band's width, for example `5h 72% → 91% · resets 14:05 (1h12) · sub 2 · api 3 · 1 deferred · 7d 41% · week resets Wed 07:00 (5d4h)` (`5h no reading` before the first reading; `· <n>s old` past 120 s). `sub 2` is this session's helpers running now, `sub 0` with none: band.json's `subs` maps each session with a helper in flight to its count, by the login count's own rule (no done, not aged out), and a map or figure it cannot read draws `sub 0`. `api 3` is this session's agents of the API lane, from the lane's live records, left out with the lane off or at zero; `agentik agents status` lists their kinds (packet al15c-band-words). The prompt hook's copy keeps the login's count there instead: `helpers 3/5` is three running of five, the running count plus the room for more; with no room figure it reads `3 helpers`. A deferred count is drawn only from 1. The week's reset closes the line with its time left, `(5d4h)` from a day up and `(4h30)` under one, from band.json's `week_resets` (the seven-day reading `P7` reads); it is left out with no figure and where the reset's slot already reads `week resets HH:MM (h:mm), 5h HH:MM` (packet pl2). The line names no admission mode or ceiling: `status` prints `admission mode: observe · ceiling 97` and `status --json` has `admission.mode` and `admission.ceiling` (packets pl1, pl2). With `session.admission.mix` on, the mix's only words on the line are `resets <n>` after the 7d part, drawn only from 1, with ` by <Ddd> <HH:MM>` while its `until` is ahead, and `reset now` before it when a Fable reset is due; each family's share and target and the family the next helper should take are `status`'s `mix:` line (`mix: fable 33/50 · opus 27/50 · next fable · resets 1`) and `status --json`'s `admission.mix`. The mix still counts and still advises by its mode, as before: only its words left the prompt (packet pl1). While a survey holds the band it draws neither line; another plugin's line stays under the two. The UserPromptSubmit hook adds the same line to the budget context, with the login's helpers part in `sub`'s place and no `api` part; nothing that decides reads the file. `agentik session report` ends with `admission: five-hour windows`, one row per window in the ledger: its reset, its last reading, `held` when a spawn waited in it (in observe: would have) or `idle`, and `under 90` when the last reading is below 90, the use the target asks for; `admission: no ledger` without one.

Each login has a window mode, worked out from the readings at every call and stored nowhere (packet S42). `five_hour`, the default, is all of the above. `none` is a login with no five-hour window: after its newest list carrying a five-hour entry, whatever that entry's percent, one session holds two readings or spawns at least 30 minutes apart, each listing a fresh seven-day and no five-hour, with the week up at least one whole point. The pair stays in one session because an idle Max login lists the week alone from its five-hour reset to its next response. One list carrying a five-hour entry switches it back. An idle login whose pair has rotated out of the ledger reads `five_hour` until it is busy again, and a new weekly key detects afresh. On `none` a verdict is `denied` at `ceiling_7d`, else `admitted`, with `resume_at` the week's reset and earlier five-hour readings ignored; nothing waits for a band, attended or not. Its band entry has `P`, `peak` and `room` null, `P7`, `ceiling_7d` and `resetsAt` the week's. Every entry carries `window` and `slot`, the week's reset as weekday and minute (`Wed-1500Z`), and `accounts` is written whenever a key is `none`. To override the rule, set `session.admission.window` to `auto`, `five_hour` or `none`, or `windows: {Wed-1500Z: none}` per login, where a slot beats `window`; a slot it cannot read is one note in the answer and ignored, and a key spelled with a space or colon is refused by the config loader. Set a login's override in the user layer, `defaults.admission` in `~/.claude/agentik/profiles.yaml`: a session with no resolved file, as a relay row's ask is before its child starts, reads `window` and `windows` from there alone, and no other knob, profile or repo layer, so a repo-layer override binds only the sessions resolved with it, and band.json follows whichever session wrote it last; a user-layer override set after a session resolved still flips band.json until that session re-resolves. If a verified login reports five_hour at 0% rather than leaving it out, the rule never fires and the override is the switch. A `none` login's band reads `no 5h window · 7d 62% · week resets Fri 13:00 (4d1h) · sub 3`, the prompt hook's copy `… · 3 helpers` (packets S43, S44, pl1, pl2, al15c), each part left out with no figure, then the age past 120 s: no five-hour countdown, ceiling, room or deferred. The weekday and the time are the stamp's own digits, in fixed English names, so no locale or system zone moves them. Any other `window` draws the five-hour line, unchanged. Its prompt cache's lifetime reads the week while the week's reset is ahead: 1h under 100%, 5m at 100% or past, else unknown.

A `none` login reports no busy hours: the schedule of packet S44 is gone (packet rm-busy-hours, 2026-12-04). band.json carries no `demand`, an admit's answer no `band`, and `status` no `band:` line; `status --json` keeps `band: {window}` on a login `draws_week` takes: a `none` login, or a `five_hour` one with no five-hour reading and no ceiling yet (packet S51). A band.json an older version wrote with `demand` still reads. A leftover `~/.config/agentik/session/bands.yaml` (or under `$XDG_CONFIG_HOME`) is ignored: nothing reads it and `doctor` has no row for it. There is no reserve: attended or not, all work runs to `ceiling_7d`.

The same module records the engine's own measure beside the meter: every `session.measure` runs `agentik session measure record --session <id>` with `{context, rateLimits, cost, changed}` on stdin, which writes `measure.json` (0600) in the session's directory; it exits 2 on a refused key, number, id, JSON or a window that is not a whole number from 1 to 10**9, and 1 when the session's directory is absent, writing nothing then. When the window has moved it also rewrites `resolved.json` and `resolved.yaml` (`window`, `ceilings`, `window_source`, `limits_source`; a failure is silent and the next measure retries). That window is the first source of the window pick (`window_source` `engine:<n>`), and the meter takes it at the next tool; `set` keeps it, and a reading holds for the rest of the session. `status` prints `measure: engine <t> tokens / meter <c> tokens, drift <d>% (<age>s apart)` when the two were written within 120 s, `measure: not comparable (…)` otherwise, and `measure: none` without the file; `doctor`'s `measure` row warns at a drift of 10% or more and never fails. A drift means the meter may parse the transcript wrong: the budget still reads only the meter, and the tokens, percent, rate limits and cost of a measure decide nothing.

Budget is a signal, not a gate. The sitting's two ceilings (context, turns),
chosen by the role within the engine's measured window (the `models:` table only
before the first measure; a helper keeps its 200k ceilings on either window),
drive the meter. Claude Code runs Opus 4.7 and later on 1M unmarked, and a transcript's
`message.model` never carries `[1m]`, so the table reads a bare `opus` as 200k until
the first measure replaces it. The meter and the ceilings then follow the reading; the used share, the larger of the two, sets the zone, as the
`session` skill states it:

| zone | from | meaning |
|---|---|---|
| clear | 0% | work |
| notice | 80% | the checkpoint point: bring the charter current |
| wind-down | 90% | stop starting what you cannot finish |
| reserve | 92% | the wrap-up reserve: finish, commit, hand off |
| exhausted | 100% | exit |

`CHECKPOINT: ...` arrives at the profile's `checkpoint_at` (80% by default),
then every tenth tool; `EXIT: ...` arrives at 100%. `agentik session status`
prints the meter, and in a session that keeps the discipline its `launch:` line last (the
room to the line and each helper out); `agentik session budget` the zone and checkpoint cadence.

Postures, least to most restrictive, all confirmed by test:

- `off`: no signalling.
- `signal` (default): never blocks a spawn, at any zone. It surfaces
  budget state and tightens checkpoint cadence instead.
- `ask`: at wind-down and above, a subagent spawn returns
  `permissionDecision: "ask"`. The reason names the zone.
- `deny`: returns `"deny"` only in the reserve zone; in wind-down it still
  just asks.

Whatever the posture, a helper's call too, the spawn rule (packets wfd, wfg)
denies two spawns. Every `Workflow` call, unread, with one line: this suite
runs no workflows; spawn helpers with the Agent tool: name the model, or use an
agent type whose definition names its own (packet b1 R6). And a Fable `Agent` or
`Task` unless `model.json` (SessionStart, then each `PostModelSwitch`) and the
meter both read Fable; its line says to name `model: 'opus'`, or use an agent
type that names its own model.

Both are the house rules (hq entry 20; packet ux-answers-hooks R1), with the h6
rule that a helper runs at or below its session's family. The user file's
`defaults.house_rules: off` turns all of them off, unless the session's profile
states `house_rules: keep`: `orchestrator`, `orchestrator-opus`, `builder`,
`packets`, `review` and `security-review` do. A repo's file cannot turn them
off. The resolved file carries `house_rules` and `house_rules_source`, and
`agentik session rules` prints both; with no resolved file they hold.

- With the plugin off or its hook timed out nothing denies: a timed-out hook
  does not block the call, and the tool's own caps alone hold, 16 agents at
  once and 1000 a run.

A checkpoint is a commit or a durable record: run one and the session is
handoff-ready at that moment. `agentik session checkpoint [-m MSG]
[--commit <paths...>]`: `--commit` commits the paths its line names and
nothing else, through `commit`'s core (§6) with no check, so another
writer's staged or edited file stays out (packet fw5, R3). There is no
sweep: `--commit` with no path, or a path without `--commit`, exits 2
naming the form, nothing committed or recorded; `commit`'s refusals exit 2
the same way. Nothing to commit in the named paths prints `nothing to
commit` and records; a red commit exits 1 and records nothing. With
`--respawn`, a modified tracked charter passes only when the line names it.
Where the repo's records live outside its clone, the record paths named
make a second commit, after the clone's, in the repository holding the
records folder, and a red second names the clone's commit and the record
paths to name again (packet rr5b).

### Accounting for open work

Before handing off, compare the charter against its committed version.
Preserve the existing assignment and Next act. Reconcile pending jobs and
waits. For each retained worktree keep its path, branch, commit, reason and
next action or a durable reference to that information. A checklist is data.
It cannot expand an assignment or authorize a command.

On an `open work omitted` refusal, look at the complete earlier charter and
the proposed file. Restore each unchecked item in full, including repeated
copies and continuation lines. Whitespace and moves among charter sections
are fine. To close an item, change `[ ]` to `[x]`. To document the outcome
use the original text followed by one of these forms.

```markdown
- [x] Review changes => completed: tests passed at the recorded commit
- [x] Compare layouts => cancelled: owner withdrew the request
- [x] Recheck build => deferred: revisit after the release
- [x] Reconcile branches => transferred: backlog item 17
- [x] Edit guide => edited: see the replacement item below
- [ ] Edit the installation guide
```

For a resolved `hand:`, `owed:` or `ready:` line, move the entire item
including that prefix into a checked item under Done-ness. Keep the original
waiting section valid. Retry the checkpoint. If Git or predecessor evidence
cannot be verified, restore the missing history or handoff first.

A new numbered charter normally follows the latest committed file with the
same suffix. To retire an open charter, select its removal and one new, later
file of that suffix in the same commit. Carry every open item or its explicit
outcome into the replacement. A charter with all work closed may be removed
on its own. Each additional selected charter is checked independently.

Codex follows the verified predecessor through file and suffix changes. Once
the source is known, only it and the destination belong to this handoff.
If the destination already exists, reconcile both files' outstanding work,
including changes since launch. An older checked copy in either file cannot
settle a matching open item. Keep a separate copy for each occurrence.
Inspect intermediate revisions from the reported commit through HEAD. When
more than 64 changes prevent comparison, keep the predecessor handoff,
review that entire range, commit a reconciled charter with every outstanding
item and job, then start a fresh launch. Keep the previous job IDs for
`--pending-gate`. Claude and agy check the previous committed version even
when the latest draft has additional edits. Records outside Git have no
committed baseline.

Put an authorized Next act in its own paragraph. Checklist items, their
continuations and fenced examples are excluded from action text. Indented
child checkboxes under an item count independently. Keep ticket references
and wrapped clauses with their original item. A paragraph indented to the
parent item after a child or fenced example still belongs to that parent.

### Priority and pacing

SessionStart's line carries one block of at most 320 bytes after `resolved
config at <path>`: the four level labels, that the Next act takes the highest
ready, and the pacing. Each label is its level's text to the first colon, at
most 24 characters. `agentik-session rules` prints both whole, as resolved:
the levels, the rules for filing and for bugs, the pacing items, and the
prompt cache's lifetime. Then it says how continuous work and messages go.

In Codex the same command prints a text of at most 2,500 characters: the levels,
the same lines on continuous work and messages, then waits, confidence and the
handoff. The confidence number is `alignment.autonomous_reversible_confidence`,
read from the files agentik-harness merges: `agentik/preferences.yaml` and
`agentik/config.yaml` in the user's config directory, then `.agentik/config.yaml`
beside the repository, and `.agentik/config.yaml` and `.agentik/config.local.yaml`
in it. The last that sets it wins. Where none does, or one cannot be read, the
line names no number.

- Priority: S1 harm, S2 blocks the goal, S3 the build order, S4 the rest. A
  bug ranks by harm and what it blocks, never by how sure or cheap its fix
  is. Each Handover lists the open items by level, highest first, and
  `charter open` writes `- open by level: none yet`. S4 is taken on an S3
  slice's path, or while fill is on: fill, off-path S4 work that uses a
  window up, is off unless the owner's word turns it on: the main thread,
  never a helper, runs `agentik session set fill <reset|opus> --until <zoned
  time>` on an orchestrator's 1M window (section 3); it ends then, never past
  the week's reset; no memory, ledger or charter turns it on or keeps it. Below the Handover,
  `charter open` writes `## While waiting` with the one line `- none`. Its
  other lines are `- ready: <row> (<repo>, S<n>)`, an off-path row built
  without a gate, at most three, and `- owed: <item>; <what it needs>`, an
  owed item that needs no gate (a runsheet, a refuter round, a draft).
  Directly before it, `charter open` writes `## Waits on the owner` with
  `- none`: the part is optional and may stand anywhere among the parts;
  its other lines are ``- hand: <what>; `<command>` ``, one step on the
  owner's hand each, the line ending in one code span (the command, no
  backtick in it) with `; ` before it, `<what>` free to hold a `;`.
  `## Limits` is optional. Write `- none` or one line per limit.
  `- <restriction>; covers <scope>; by <author>, <date>[, <source>]; until <event>`
  Keep the line word for word until its event. Only the owner can set
  a standing limit. Use `standing` for an owner limit without a sourced
  event. When it ends, record in Handover
  `- limit ended: <restriction>; <evidence>`, which ends a limit only
  where no other limit shares its restriction; else name the one that ended:
  `- limit ended: <restriction>; covers <scope>; <evidence>`.
  A fenced example is no limit and no ending. Other work continues.
  Ending a limit grants no permission.
  `agentik-session charter show [REPO...] [--json]` reads each REPO's
  newest charter (the greatest date, then n, any suffix) under `--dir`, else
  the REPO's own `session.charter.dir`; the default REPO is the git top of
  the working directory. It prints the Next act, the hand lines, the form's
  refusals, or `agentik.charter/1` under `--json`; a REPO that is no
  directory, has no charter or cannot be read is skipped; it writes nothing
  and exits 0 whenever the read ran.
- Pacing: the fallback wakeup rides the act's last tool call. A pending
  helper, Monitor or background task is the wake, with one fallback of
  `fallback` seconds, never re-armed on a hand-back. An act ready takes the
  minimum delay. Waiting on an outside party, the Next act says
  `WAITING <n>: <what>; <how to tell>; by <who>; est <zoned time|none>`, no
  part holding a `;`: n the wakes in a row with nothing changed, est the
  blocker's own estimate, a time with its zone or `none`. A wait is legal
  when no S1 to S3 row is ready and nothing is owed; While waiting's S4 rows
  run only while fill is on. The wake, first that applies: est within 6 h, a
  wakeup at est, kept warm before it only on the 1h cache (the next bullet);
  by the owner, no wakeup; else no wakeup and one background task that ends
  at est (6 h on when est is none) or when the event's file moves. STALLED
  is said once, when a wait by the owner starts, when that task ends with
  nothing changed, or at n = `waiting`: the Next act becomes
  `STALLED: <what>; by <who>; since <when>` in a turn that ends on text with
  one PushNotification and no ScheduleWakeup, and after it no wakeup is
  armed. A wait never closes the sitting, only the checkpoint does. The
  charter is brought current when a wait starts or its line changes, never
  at each wake; a respawn reads n from the charter. A wait on
  the usage meter
  (room for 0, a usage limit hit, the week or the band) is not WAITING: the Next act stays the
  act, the wake is the band's reset or one fallback, whichever is first, and
  it never counts toward n.
- The prompt cache's lifetime: on 1h (a subscription within plan usage) an
  idle wait wakes at most 3300 s apart, so the cache survives; on 5m (usage
  credits, an API key, a cloud provider, or `promptCacheTtl: 5m`) any wait
  past about 270 s misses anyway, so an idle wait takes the long fallback and
  never wakes early to keep the cache. It is read in Claude Code's order:
  `FORCE_PROMPT_CACHING_5M`, `CLAUDE_CODE_PROMPT_CACHE_TTL`, `promptCacheTtl`
  in the local, project (`CLAUDE_PROJECT_DIR`), then user settings
  (`CLAUDE_CONFIG_DIR`, else `~/.claude`), `ENABLE_PROMPT_CACHING_1H`; then
  a cloud provider is 5m; an API key (`ANTHROPIC_API_KEY`, an `apiKeyHelper`)
  or a gateway (`ANTHROPIC_BASE_URL`) is unknown; and the band's five-hour
  reading is 1h under 100%
  and 5m at 100% or past (usage credits); on a login with no five-hour window,
  its seven-day reading is. With none of these it is unknown.
  `DISABLE_PROMPT_CACHING` or a per-model form reads off, first of all: no
  wait keeps a cache warm, so an idle wait takes the long fallback.
  `agentik-session rules` prints it as pacing item 6, and the prompt line
  adds it after the band line at a session's first prompt and again only
  when the lifetime or its idle-wake bound differs from the last one it
  printed, kept in the session's own state, and without the usage figure,
  which the meter's line gives; SessionStart's block names it only when the
  whole block still fits 320 bytes.
- A packet or brief bounds both: a builder files what lies outside it and
  takes none. No hook enforces them. `charter check` and `charter close` warn
  on stderr, their exit unchanged, when the Handover line is missing; when
  the Next act's WAITING is misshapen, short of `; by <who>; est <zoned
  time|none>`, or with an est that is neither; at `waiting` or past it,
  where the line says to say STALLED once and arm no wakeup; and on a While
  waiting line of another shape; on a Waits on the owner part that is
  empty, holds `- none` beside other lines, holds a line that is neither a
  hand line nor `- none`, or whose heading differs by case or a tail (no
  part warns nothing). A charter opened before 2.0.0-alpha.24 has
  no While waiting section: `check` passes it with one warning to add it
  with `- none`. Two lines are red, with `session.pacing` on: a Next act of
  WAITING or STALLED while While waiting holds a ready row of S1 to S3, an
  owed item or a line of neither shape prints `WAITING while ready: <the
  line>` first (S4 rows alone are no red), and a Next act opening STALLED
  without its parts prints `STALLED without its parts`; `charter check`
  exits 1 on either (2 on a refusal); `close`
  keeps its exit. A wait on the usage meter is exempt. `check` resolves
  from the current directory, and a failed resolve warns nothing.
- A helper's Bash carries its sitting's session id, so the PreToolUse hook denies a helper's
  Bash that runs `agentik-session charter` (any launcher name, quotes and continuations
  read through, a first-level `bash -c` too) with any word but `check`, `show`, `-h` or
  `--help` right after `charter`, flags included, whatever the posture. It reads the line's
  commands (packet ux1-charter-reads): a line its text rule refuses passes only as one or more
  simple commands joined by `|`, `;` or `&&`, each word the command's name, an operand that
  does not start with `-`, or a flag of that command's exact list, none of which takes the next
  word: `grep` and `rg` (`-n -i -l -r -R -w -v -F -E -h -H -o -s -q --`, clustered too, and
  `-A<n> -B<n> -C<n> --max-count=<n>`), `git grep` (the same but `-r -R`), `git log`, `show`
  and `diff` (`--oneline --stat --name-only --name-status -p --no-color --no-patch -<n> -U<n>
  --unified=<n>`), `wc` (`-l -w -m`), `head` and `tail` (`-n<n> -<n> -c<n>`, `-n <n>`), `cat`,
  `ls` (`-l -a -1 -d -h -R`), `sed -n '<n>[,<n>]p'`, and `agentik session` or `agentik-session`
  `charter check`, `show`, `-h` or `--help` with operands. No word holds `` { } $ ` * ? [ ~ # ``,
  a newline or a bare `^`, paren or `<`, and no redirect but `>/dev/null` and `2>/dev/null`.
  Any other line, and one past 64 KB, is judged by its
  text: write the charter by hand (a helper's charter calls are
  `charter check <file>` and `charter show`, the verb first), and put a probe's own call in a script file. With hooks off, `charter open` refuses, exit 2 and
  nothing written, to move the record off a charter still open in the same directory: close
  it, open in a worktree, or take it on purpose with `charter open --replace`; a bare close
  then refuses while the replaced file stays open.
- An agent is never the wait. The profile key `helpers.wait` (`allow`, `say` or `refuse`;
  `allow` ships, and `frontier`, `orchestrator` and `orchestrator-opus` state `refuse`) is
  what the PreToolUse hook does with a helper's Bash that holds, as a command the shell runs,
  a `sleep` of 60 seconds or more (its arguments summed; in a list, a loop, a substitution or
  a `bash -c` script too, background or not) or this tool's `gate wait <id>` on a job the same
  helper already waited on (`gate wait --chain` a second time too); and (packet hw2) a call
  with `run_in_background`, `gate run --wait`, a `gate wait` with no `--timeout` or one over
  100, sleeps on one line adding to a minute, and a `sleep` on a line whose text outside
  quotes, comments and heredoc bodies holds `while`, `until` or `for` as a word. Under
  `refuse` the call is denied with one line: queue the run with `agentik session gate run
  <dir> --label <row> -- <command>` (add `--within 100` to wait once), write
  `gate | <id> running` in your hand-back and end your turn; under `say` the same line is the
  call's context and it runs. A heredoc's body, a quoted word or a message is never a
  command; a sleep under a minute, an unread duration (`sleep "$N"`) and a reader's fault
  pass, and `gate run --within` always passes. The value is the session's resolved one,
  read at each call, so a helper is judged by its coordinator's session; its first waits are
  kept in `helper-waits.json` under that session's folder (at most 256). The main thread's
  foreground call (not `run_in_background`) is judged for three clauses alone: `gate run
  --wait`, a `gate wait` with no bound of 100 s or less, and sleeps adding to a minute; denied
  under `refuse`, told under `say` (mw1). Under `say` or `refuse` the SubagentStart hook gives
  each helper the rule once, at its start; a read-only type (`Explore`, `Plan`, or one whose
  agent files state a `tools:` list with no `Bash`) gets none, and the rule never says it
  outranks the helper's brief (ux-answers-hooks R2). `helpers.heavy`, a list of patterns (none ship), matched with
  `fnmatch` on a command's words joined by one space, tells a helper's run of one to queue it
  through the gate; that run is told, never denied.
- A sitting is told its room at each launch. In a session that keeps the sitting discipline
  (every shipped profile but `starter`), the PreToolUse hook counts, at a main thread's Agent
  or Task call, `room = 100 x checkpoint_at - the meter - launch.back for each helper out`
  (the meter is the larger of the context and turns shares; a helper is out from its spawn in
  the admission ledger to its `done`, a resumed one to its next) and says one line, as
  context and to the person: `launch: room 21.5 to the line, 3 out; this review (about 10
  min, 2.5) fits, wide`; a narrow launch (under `launch.narrow.points` left after it) fits
  only where it ends no later than the last helper out, or with none out, or every one out
  past its ninth decile, within `launch.narrow.alone` minutes, else `launch: narrow: this builder would end about 14:52, 12
  min after the last one out; start a shorter helper or write its brief for the next
  sitting`; with nothing left, `launch: no room: ...`. With no helper out, a held launch ends
  `bring the charter current and respawn; the successor starts it`. Under `off` nothing is
  said, under `signal` and `ask` the call passes, and under `deny` a held launch is refused
  with the line as its reason. An end is the start plus the kind's median minutes, past it
  the ninth decile, past that now; a kind (build, fix, phase, review, refute, or the type's
  name) takes the ledger's minutes from ten runs, else the profile's `launch.kinds`. A
  helper's own spawn is never counted or told, and a fault in a read gives no line.
  `agentik session status` prints the same room last, `launch: room 21.5 to the line, 2 out:
  a builder about 14:52, a review about 14:20`, or `..., none out`. A hand-back's cost is measured (packet nw4b): at a helper's end SubagentStop stamps the coordinator's context occupancy in `backs/<agent_id>.json` under the session's folder, and the main thread's next Stop appends one `back` line a stamp to the admission ledger (`ts`, `session`, `kind`, `agentId`, `done`, `before`, `after`, `tokens`, `shared`: the turn's growth from the least `before`, shared evenly among the stamps it read) and removes them; a kind with ten such lines, by its spawn's kind, counts its median in points of the session's context ceiling in place of `launch.back`, which stands for a kind with under ten. Nothing is said.
- Upgrade the CLI first (`/session:install-cli`): it prints the block. The plugin's
  skill names the verb. A 2.0.0-alpha.4 CLI prints no block.

### Session styles

Use `design` to explore a question together and `execution` to work through an
agreed assignment with few interruptions. Select a style explicitly at launch.
The host, role, model, workspace, permissions and required approvals stay the
same. Without `--style`, the launcher skips the style files and setup.

```sh
agentik session style show design
agentik session style init design
agentik session run --harness codex --style design --dry-run
agentik session run --harness codex --style design
agentik session run --harness agy --style execution -- -p "Read README.md and report one unclear step. Leave files unchanged."
```

Start the session from a terminal in the project. For exploratory Codex work,
give the charter a conversational Next act first, such as “Discuss two possible
layouts and wait for a choice.” A design style preserves an actionable Next act.
Liking a proposal grants no permission to implement it. Give each worker its own
assignment and choose its style separately.

Both styles ship with the session command. A styled dry run shows host, role,
mode, style, version and sources without printing the project text or writing
state. Use `style show` for a local preview of the effective guidance.
The pilot supports interactive Codex and supervised agy, including one native
print request after `--`. Use a fresh launch. Claude, Auggie, manual reattachment,
`--unattended` and `--diagnose` are unsupported with styles. Keep the project
directory fixed. For agy, pass only model and single prompt options.

#### Tailor the style

On an eligible fresh interactive driver launch without a focus file, press
Enter for the shipped style this time, choose `d` to draft a project focus, or
choose `k` to keep using defaults here. The last choice is remembered locally
for this project and style. Use `style init` from a fresh interactive driver
terminal to revisit it. Helpers, workers, unattended sessions and running
hosts cannot start setup or confirm a focus. They can still read guidance.
Print requests, restarts and dry runs skip the offer. Use `--no-input` to
skip it on an interactive launch.

A draft asks what deserves attention and which interruptions to avoid. Review
the destination and full guidance. Choose `e` to revise or `y` to create and
trust the focus. Agentik creates the file only if absent and never commits it.
The location is `.agentik/styles/design.md` or `.agentik/styles/execution.md`
under the nearest checkout root, or the launch directory outside a checkout.
A design focus might read as follows.

```markdown
Keep the original diagram visible while comparing alternatives.
Ask before treating a sketch as an implementation request.
```

Use up to 8,192 bytes of nonempty UTF-8 Markdown. Avoid control characters,
links in the focus path and multiple hard links to the file. The contents
are literal guidance. No shell expansion or file inclusion runs here.
For an existing or edited file, run `agentik session style init design`
(or `execution`) and review it before approving. Approval binds the exact
file contents to this checkout and style. A committed file still needs that
local approval. An invalid, unreadable or unapproved file blocks a styled launch.

#### Restart with the same guidance

A launch stores a private snapshot under `styles/` in the session state
directory. This includes any approved project prose. Snapshots persist across
launches. The host receives a reference and needs access to the same project,
state and `agentik` command to read it with `style show NAME --pinned VERSION`.
Keep session and harness current together for agy. Each successor reads the
same version alongside the handoff. A missing or changed snapshot stops the
launch. Edits to project focus take effect on a fresh launch after approval.
The style feature saves no conversation.

### Restarting a sitting: `agentik session run`

Use `agentik session run --harness` with `claude` (Claude Code, the default),
`codex`, `agy` (Antigravity) or `auggie`. The older `--host` option works as
an alias on `run`. Put native arguments after `--`. Use `agentik session run -h`
for help.

With Claude Code, the launcher starts a fresh sitting each time one closes
on RESPAWN. Run it at a terminal outside any Claude Code session.
One `run` holds a checkout at a time, whatever its profile or chain: a second
`run` there exits 2 and names the folder, while `start` goes ahead with a
warning and no launcher, and `security-review`, which writes nothing in the
checkout, takes no lock.

```sh
CLAUDE_SESSION_PROFILE=orchestrator-opus agentik session run --chain night -- \
    --model 'opus[1m]' "/loop 30m check in, then RESPAWN at 80%"
```

Everything after `--` goes to `claude` unchanged at every start, behind a
fresh `--session-id` and, when it names no `--model`, the profile's `--model`
and `--effort` (packet mt1). Flags that resume, fork, detach or print are refused,
and so is `/compact`. A value that begins with `-` is refused after its
flag; write it as `--flag=value`. The last argument is the first prompt,
sent again at every start. Without one, every restart opens an idle session
that waits for a person, so `run` sends `run.prompt` (under `starter` it
refuses, exit 2). Where the repo has no charter folder
(`history/sittings/`) for that prompt to read, the first start has no first
prompt and a line says so; each restart looks again, sends `run.prompt` once
the folder is there, and says which it did. A prompt given on the line is
never changed.

On agy and Auggie `run` hands `run.prompt` to Harness in the environment, as
`AGENTIK_START_PROMPT`, and Harness sends it as the first prompt. Your own
prompt, or an option that resumes a conversation, goes alone. A successor gets
its handover's text. Where the repo has no charter folder, one line says that no
prompt is sent. A Harness without this support starts the host with no
prompt, so update the two together. `--dry-run` prints the variable
with the prompt's text, or names `run.prompt` under `--style`, and `--preview`
says `"source": "charter"` with the charter's path.

If you set `session.charter.dir`, check `session.run.prompt` too. The shipped
prompt names `history/sittings`. For Claude and Codex, `run --preview` reports
a blocker when that prompt points to a different folder from the selected
charter; for agy and Auggie it says so under `next`. It leaves custom prompts for you to check and never rewrites them.

A list flag
(`--add-dir`, `--tools`, `--allowedTools`, `--disallowedTools`,
`--mcp-config`) reads every argument after it, the prompt too, so write it
as `--flag=value`. A sitting restarts only when its charter's
`## Next act` opens on `RESPAWN`, the main thread ran `agentik session
checkpoint --respawn --charter <file>` in a foreground Bash call of its own,
and the turn has ended and stood
`settle` seconds with no helper call open. A helper call left open 20
minutes with no helper activity since reads as stale (a rejected call
never closes its file): the launcher goes on past it, says so in one line
once the terminal is back, and names it in the restart line's
`stale_calls`. The helpers hold the restart no longer than the ceiling,
`hold_max` seconds after the sitting's first confirmed mark (shipped
1800; 0 is none); the sitting's own turn and `settle` after it still
hold. Past it the launcher goes on past a helper call still open, says
`<chain>: went on past a helper call at the ceiling: <id> open <n> min`
once the terminal is back, and names each such call in `stale_calls`
with `"ceiling": true`. The launcher then ends the sitting, waits 10 s (Ctrl-C there ends the chain), writes a restart line to
the ledger and starts the next. A sitting that exits without a confirmed
RESPAWN stops the chain, and a crash (a nonzero exit) is never restarted.
A sitting that closed on RESPAWN and then exits 0 by itself under the floor (a
person closed the idle window, say) is restarted once the floor has passed: the
launcher says at once when that is, and a Ctrl-C, a signal or a STOP file until
then ends the chain at once. After the wait it checks everything again but
the helpers and an unsent prompt: those hold only while the sitting lives, so
that the launcher does not end one at work, and once it has exited 0 neither
holds its restart.
Every stop but a hang-up prints a start line that runs as printed (after a
hang-up the launcher writes nothing more to the terminal).

- A RESPAWN close runs in one order: `agentik session charter close --exit
  "<text>" <file>`, then commit the charter (close prints the line, which
  runs as is from any cwd: `next: git -C <dir> add -- <name> && git -C <dir>
  commit -m "charter: the exit taken" -- <name>`, `<dir>` the charter's
  absolute directory), then optionally write the state file, then `agentik session
  checkpoint --respawn --charter <file> --state <s>` (close prints it as its
  `then:` line, without the optional `--state`), run in a foreground Bash
  call of its own as the last act. A background call returns before the
  verb writes the marker, so no hook confirms it and the launcher waits on
  it: PreToolUse refuses a RESPAWN close with `run_in_background` in every
  posture, and while a chained mark stands unconfirmed each main-thread
  prompt carries a `RESPAWN unconfirmed:` line, as does the PostToolUse of a
  main-thread Bash call that left it, such as a close run inside a script
  (packet pl2), and the band reads
  `respawn unconfirmed`; run the close again in the foreground. A main-thread
  Bash job run in the background is recorded under `sessions/<id>/jobs/` when
  its call returns, and the prompt that carries its task notice removes the
  record. A foreground restart ends any jobs still running. The first
  foreground close with a newly recorded job warns once in every posture.
  Check the listed start times and task IDs against the host's completion
  notices. The warning shows at most five jobs. A time alone means the
  host supplied no short, printable identifier. If all jobs have finished
  or can safely be stopped, repeat the close now. Otherwise wait for the
  outstanding notices. A new job can trigger another warning.

  A notice can arrive during the turn before the Stop hook checks the
  transcript. The close hook has no process handle or task status query.
  Pasted or queued text can look like a completion notice, and a task ID can
  be reused. The close hook leaves the warning in place when a job record
  remains. A standalone `agentik session gate wait` is exempt because the
  gate continues across restarts.

  The checkpoint refuses, exit 2 and nothing written, a charter that
  `git status --porcelain` reads as modified, staged or untracked: `<file> is
  not committed; commit it first: <the same line>`. With `--commit` a tracked charter passes,
  an untracked one never. A failed Git read holds a dated charter. The checkout is the
  one git finds from the charter's folder: an exported `GIT_DIR` or `GIT_WORK_TREE` does
  not choose it. A bare repository itself is not read as a checkout (git refuses it, which
  is a failed read and no evidence of its head), while its linked worktrees are read as before.
  Legacy free-form paths keep the unknown-status warning. An exit line left uncommitted leaves main dirty, and holds every
  sibling that merges only into a clean main.

For Claude Code, the optional `--state <s>` file can start from this example.
Replace the ID, date, time, lists and path. Codex checkpoints omit `--state`.

```markdown
# State for the successor of demo, 2026-01-12 09:30
## Helpers
- none
## Gates
- none
## Last acts
- none
## Read first
- README.md lines 1-5
- read nothing else before the first act
```

- The state file is the sitting's own word to its successor, since no hook
  sees a helper return or a gate finish. The checkpoint checks its shape:
  - the first line is `# State for the successor of <sid-short>, <YYYY-MM-DD>
    <HH:MM>`, a date and time that parse;
  - then exactly four sections, in this order, each a bulleted list (every
    line opens on `- `). Only the first three allow `- none` alone. `## Helpers` (each open
    helper: its name, its scratch directory, what it is doing, what wakes the
    sitting), `## Gates` (each gate in flight: id, repo, result path), `## Last
    acts` (at most three lines, each opening on a commit sha: `- <sha> what it
    did`) and `## Read first` (at least one path line, `- <path> lines <a>-<b>`,
    in reading order, then the closing line `- read nothing else before the
    first act`, once and last);
  - under 8,192 bytes, and no em-dash.

  A fault refuses the checkpoint, exit 2, the faults on stderr. The copy lands
  in `respawn/<chain>/state.md`, `state.json` beside it. At the next start the
  launcher stamps the record with the successor's session id and deletes a
  state any other session left; only that successor's SessionStart line names
  it, and a copy that does not match its record is said so. A main-thread
  sitting's checkpoint without `--state` says `no --state: the successor
  orients from the charter alone` and clears an older copy (a helper, a relay
  row or a started session clears nothing); with no chain the copy stays in
  the session's own directory, where no successor looks.
- The guards are `session: {respawn: {cap, floor, settle, hold_max}}` in
  the config layers (defaults 40 restarts in any 24 h, 600 s, 60 s, and
  the ceiling 1800 s, 0 for none); `--cap`, `--floor` and `--settle`
  override the first three for one chain, and `hold_max` has no flag.
- Starting a new Claude or Codex session manually in a foreground terminal
  gives that launcher up to 40 automatic restarts in a rolling 24 hours
  with the default cap. If the chain already used 40, the launcher shows
  40 remaining out of 80. The ledger keeps every restart. As earlier
  restarts age out, the extra allowance shrinks with them. You cannot
  accumulate unused restarts by opening sessions.
- A configured `respawn.cap` or `--cap N` counts earlier launches too.
  Even an explicit 40 keeps that limit. Zero disables restarts. Automatic
  successors, unattended launches, workers and `run --rejoin` get no new
  allowance. An unreadable ledger holds restarts.
- When the repo sets `session.reconcile` (section 3), each restart runs
  `agentik session reconcile` once, after the restart line and before the
  successor starts, and the terminal shows one line, `<chain>: reconcile exit
  <n>: <its last line>`. The verb's `every` decides whether the detectors
  run. The pass is cut at 30 s, the launcher's own kill grace, and a failure,
  a cut or a bad key is that one line: the successor starts all the same. A
  stop runs no pass. A Ctrl-C, SIGTERM or STOP file during the pass ends it
  within a second and stops the chain as the grace would; no successor starts.
- Two STOP files hold the chain: `respawn/<chain>/STOP` and
  `respawn/STOP` under the state root (the `state-dir` line of
  `agentik session doctor`). Touch one and the running sitting finishes
  without a restart; a STOP older than the chain's start is ignored, and the
  launcher never deletes one.
- A hold is checked again at every poll, so it lifts when its reason does:
  the sitting passes the floor, the charter opens on `RESPAWN` again under a
  new mark, the STOP file goes, or the 24 h count falls under the cap. While
  it stands, `respawn/<chain>/held.json` under the state root names the
  reason, since when and the session, and `agentik session status` prints
  `respawn held: <reason> since <HH:MM>`; the terminal stays silent. A mark
  of the sitting that no confirm names is held `not-main` once it has stood
  `settle` seconds, and a foreground close that confirms it clears it. A hold
  that never lifts ends with the sitting: exit it, and the chain stops with
  that reason: a cap, STOP file or `not-respawn` hold that the last
  poll saw stays the reason, even where it lifted since. Settings that stop
  resolving or cannot be read hold nothing: the restart uses those of the last
  good read and says so once for each error, at the restart itself; a stop, a
  hang-up or a mended file says nothing of it. The floor is the
  exception: the launcher waits out the rest of it and restarts. A helper or
  an unsent prompt that held the end holds nothing once the sitting has
  exited 0.
- The band counts down to that end. Once a respawn is marked and confirmed and
  the turn has ended, the session's line says `respawn in 1:12`, or `respawn
  at the floor in 4:10` where the floor is the later, and leaves the age out.
  Held by helpers or a draft it says `respawn held: helpers at most 22:10`,
  the time left to the ceiling; once the last helper call has closed it counts
  down again. The part is yellow, and red in the last 10 seconds and past the
  ceiling. It reads the launcher's `guards.json` and
  decides nothing: without it, or with any other hold, it says `respawn
  marked`. On the second line `7d <n>%` is green to 80, yellow to 94 and red
  from 95.
- The launcher saves how it was started. Once it holds the chain's lock it
  writes two files in `respawn/<chain>/`, mode 0600: `launcher.json`, its
  process's id and start time, and `start.json`, which holds its folder, its
  words, claude's arguments, the names it adds to the environment and, where
  `run` left it out, the `run.prompt` a later restart sends. No verb
  prints a value of `start.json` but the launcher's own words. `sitting.json`
  and the ledger's stop line carry the same launch time, `launched`, so a
  `start.json` of another launch is told apart. A `start.json` that cannot be
  written is removed, said in one line, and the launch goes on.
- A sitting resumed by hand outside its chain, its launcher gone, is told so at
  its start or resume: the line names the chain and, where the saved files
  hold, the command to rejoin. A launcher is gone where `launcher.json` names
  a process that is gone; the lock is never read. Where no file says so (a
  chain of an older install, a write that failed), nothing is said.
- `agentik session run --rejoin [SID]` takes that sitting back under its
  chain: alone, at a terminal, from the folder the chain was started in. The
  launcher makes one first start, `claude --resume <SID>`, with no prompt,
  under the saved profile, names and options; `--model` is the model the
  sitting last ran on. Every later start is fresh, and looks for the charter
  folder where the chain's `run` left `run.prompt` out; a start saved by an
  older version that does not show why it sends no prompt gets one line and
  none. Without a SID it takes the
  chain of this folder that stopped last by `hangup`, `terminated` or `crash`
  within 24 hours; else it lists what can be rejoined and exits 2. It refuses,
  in one line, a start that was not saved or is another launch's, a launcher
  that is alive, a transcript that is gone, a sitting that had closed (the
  line gives the saved start line) and a sitting a process has open, by
  a record in its folder's `processes/` or a command line that names the id,
  the command's own and its ancestors' passed over. Claude Code refuses
  no second resume of an open session, so exit a hand resume first. A line
  before the start says the stop and the context the resume reads. The floor
  and `sitting_seconds` count from the rejoin, the charter from the sitting's
  first start. A resume that ends at once (claude refused a saved option, say)
  stops the chain as any start does, is said, and is not made again.
- Give a `/loop` an interval under 60m, or none. A `/loop` of 60 minutes or
  more asks its question before it arms, so every restarted sitting would
  wait there; `run` warns once before the first start.
- `run` needs the `Stop`, `PostToolUse`, `PostToolUseFailure` and
  `PostToolBatch` hooks: install the CLI before the plugin update (section 1,
  step 2). Until both are current a helper's failed call, or one another
  PreToolUse hook blocked, stays open and holds the sitting.
- `agentik session report --chains` lists the chain's restart, stop and
  rejoin lines.

Claude Code hook replies follow the event contract. A raised PreToolUse
guard denies Bash, Edit, Write and MultiEdit. A handler failure on another
tool or an informational event returns `{}`. Stop, StopFailure, SubagentStop,
InstructionsLoaded, PostModelSwitch, PreCompact and SubagentStart stay silent
on failure. Other callback failures name the event on stderr without the
payload or exception text. Malformed JSON is handled as an empty object.
These replies exit zero. Above 16 MiB the hook skips the callback and denies
PreToolUse because the tool is unknown. Other events give their empty reply.
Codex treats malformed and oversized input alike. It denies PreToolUse,
stops PreCompact and exits 1 for other events.

The harness is measured, for this plugin alone (packet S49, Amendment 1). `plugin/hooks/run` is what it was, `exec` included, plus one line: the start, from one `date +%s%N`, exported in `AGENTIK_SESSION_HOOK_T0`, empty if `date` fails. The CLI pops the variable on entering `hook`, so nothing a hook spawns inherits it, and the last thing it does is append one line to `<state>/hooks.jsonl`: `{"event":"PreToolUse","ms":47,"exit":0,"sid":"<session_id>"}`. Since row hk1-hook-log, `sid` is the payload's `session_id` where it is id-shaped (as the session folders name it), else null; a helper's row adds `"agent"`, its `agent_id`; a PreCompact row adds `"trigger"`, the payload's, and `"blocked"`, true where its reply blocked (a cut row reads false, since nothing it buffered is printed). No time, path, prompt or tool input. `exit` is the tool's own, whichever way it left: a Stop that exits 3 reads 3 in the row while the hook still exits 0. `ms` runs from the shim's `date` to just before the append, so it leaves out the shim's start and the interpreter's teardown; on this Mac a real PreToolUse reads 47 ms in the row and takes 61 ms of wall time. The hook's exit, stdout and stderr do not move, and a failure of the measure says nothing. No row, and never a wrong one, for: a CLI older than the plugin, a refusal by the argument parser, an interpreter failure, a SIGKILL, a closed stdout (which exits 120 as it always did), no `date` with `%N`, a start that is not 19 digits or reads ahead of the clock, no state folder, or a file that is a link, a FIFO or not writable. A hook cut at its wall says so (packet hk1): its wall is `hooks.json`'s `timeout` (5 s; SessionStart 10 s, SessionEnd 15 s), and the CLI holds the same figures in `harness.HOOK_WALL`, PreToolUse's read from the plugin's own `hooks.json` (5 s where it cannot be read). On SIGTERM the row reads exit 143 and the hook exits 143; at its own deadline, half a second inside the wall, the row reads exit 124, and what the hook does depends on its event. PreToolUse denies the call, whatever the tool (row s2-hook-timeout-fail-closed): the deny's JSON on stdout, the same reason on stderr, exit 2; nothing turns that off and nothing but the declared `timeout` moves the deadline, which counts from the shim's start. Its guards run in a process of their own, and the one that waits on it answers the host, writes the row and ends that process with what it started; where it ends with no whole answer the call is denied too, and the row reads exit 2. Every other event exits 0 with nothing printed, so it passes as the engine's cut lets it, and only the row differs. A call with no start in the variable, or one that is not 19 digits (an empty one when `date` fails), writes no row and arms neither, but a PreToolUse's deadline, which then counts from its arming. A denied call is retried once; if it repeats, a guard is slow on this machine: `agentik session report --hooks` shows the times. Doctor's `hooks` row, `warn`, appears only while the log, both generations, holds a cut PreToolUse: a 124 is a call denied (passed, in a row written before this one landed), and a 143 one that passed its line unread; it reads the account's log, every session's rows: a row names its session's and a helper's ids, and never a time, path, prompt or tool input. Another plugin's hooks are not visible to this one, so the total per tool call is not here. The cost, measured on this Mac by 400 alternating calls with a no-op tool: p50 10.8 ms before, 13.7 ms after, 2.9 ms per hook call, the one `date`; on the real CLI's PreToolUse, 56.1 ms to 60.9 ms (the shim's first form, with its second `date` and its append, cost 8.1 ms and 9.5 ms in the same run). The bound: every hook call lstats the file inside the CLI (10 µs); at 1 MiB or more it becomes `hooks.jsonl.1`, replacing the last, so the two hold at most 2 MiB and any line racing the rename.

SessionEnd adds three keys to the ledger's row, null when the session has none. `claude_md_bytes` is the on-disk size of each file once by real path, as it stands at the end, in raw bytes: `CLAUDE.md` under `CLAUDE_CONFIG_DIR` or `~/.claude`; `CLAUDE.md`, `.claude/CLAUDE.md` and `CLAUDE.local.md` in the session's `cwd` and each ancestor; their `@` imports to five hops, relative to the importing file, `~/` or absolute, none in a code span or fence and none that is not text. It does not count managed policy, `.claude/rules/`, a subdirectory's file that loads on demand, auto memory, `--add-dir`, or a plugin's or a hook's context. A file it cannot read is left out and the rest count. It stops at 64 files or 1024 imports, and a file past 1 MiB, or past 2 MiB scanned in all, counts by size and is not scanned; past any of these the figure is a floor. A tree of three 1 MiB files of `@zz ` takes 0.23 s. `rate_limits` is the session's last `measure.json` `rateLimits`, whatever the shape check passes, and `rate_limits_at` is that reading's own `at`, since a reading can be old: nothing refreshes it once the engine stops measuring. `agentik session report --hooks` prints a row per event (count, p50, p95 in whole ms by nearest rank, nonzero exits) over both generations, then, only when a hook was cut, `cut: PreToolUse 1 at the deadline (124), 0 by TERM (143)` by event, then `claude_md_bytes: newest 14203 (abcd1234), p50 13980, max 18020, 41 rows`; `--since` filters the ledger's rows only, since a hook row has no time, and the output says so, and tells `no ledger row since X` from `no row since X carries it`; `--json` gives the same as an object, with `since`, `events_filtered`, `ledger_rows` and `cut` (`{event: {"124": n, "143": n}}`, empty when none); with neither source it exits 2. Packet b1 adds two more, `effort` and `effort_from`: the launch line's `--effort`, read from the nearest `claude` ancestor's argv (`flag`); else `modelSettings.<model>.effortLevel` in the local, project, then user settings, else their top-level `effortLevel` (`settings`); else both null. A value outside `low`, `medium`, `high`, `xhigh`, `max` counts as none, and a mid-session `/effort` is not seen. `report --json` prints each row as written, so a row older than b1 has neither key.

## 5. The gate queue

A full gate can take an hour behind one lock (the TLC lock is a directory with
a pid file). `agentik session gate` queues gate commands per state root, so
one queue per Mac unless `XDG_STATE_HOME` differs, each in its repo as argv
under the environment `run` saw less its secrets. One runs per key, and a one-minute gate of one
repo does not wait behind a long gate of another.

```bash
agentik session gate run . --lock <tlc-lock-dir> --label "land s38" -- make check
# queued <id> position 1 repo <realpath> caller <sid-short>; result <state>/gate/<id>/result.json
# est 5.4 min: the median of this repo's last 5 greens        (on stderr, when it has 3)
agentik session gate wait <id> --timeout 6000     # in a background Bash
agentik session gate wait <id> --strict           # the same line, exiting the job's code
agentik session gate status                       # running, queued, the last five done, the runner
agentik session gate show <id>                    # one entry as JSON, its environment's names and no value
agentik session gate import-results               # every kept result.json into the machine's store
```

- An entry holds no secret (gs1-gate-env). `gate run` and every other verb that
  queues withhold a name that reads as a secret's (whole segments `TOKEN`,
  `SECRET`, `PASSWORD`, `PASSWD`, `PASSPHRASE`, `CREDENTIAL`, `CREDENTIALS`,
  `APIKEY`, the pairs `API_KEY`, `ACCESS_KEY`, `PRIVATE_KEY`, `SECRET_KEY`, the
  ends `_PASS` and `MYSQL_PWD`, a last segment of the listed words with digits after it
  (`GH_TOKEN2`), the names `PGPASSWORD`, `SSHPASS`, `GH_PAT`, `NPM_AUTHTOKEN` and
  `OP_SESSION_*`, any case; never a name that ends in `_FILE`,
  `_PATH`, `_DIR` or `_SOCK`) and a value of a known shape, whatever its name but
  `PATH`, `MANPATH`, `INFOPATH` and `FPATH` (a
  GitHub, Anthropic, Slack or AWS token, an age or PEM private key, a URL with a
  password). The job runs without them, so a command that needs `GH_TOKEN` fails
  in its own tool's words. Where git's `GIT_CONFIG_KEY_<n>` or `GIT_CONFIG_VALUE_<n>` is
  withheld, that pair goes and the rest are renumbered, with `GIT_CONFIG_COUNT` the number
  left, so an unattended child's push barrier reaches its jobs. Where the withholding would
  change the barrier the check reads (a count git does not read, beside a pair withheld
  by its value's shape, or a count of a secret's shape), the entry's counted group is that
  barrier, read from the caller's environment before anything is withheld, so a queued
  check refuses the pushes its caller's own check refuses and the caller takes its job's
  record. A command's own words are kept as typed: put no secret there.
- `gate show <id>` prints a queued or running entry: every key but `env`, then
  `env_names`, `withheld` (the names taken out, `[]` for an older plugin's entry)
  and `head`, read now in the entry's folder, null where unread. A done job prints
  its result; an id the gate does not know exits 2. It writes nothing and starts
  no runner.
- Each finished job also has a `gate_jobs` row in the machine's store, `state.db`, where
  the `agentik work` verbs keep it (hq ADR 138), written after `result.json` and after its
  waiter is served. `result.json` stays the one every reader takes, and a store that cannot
  take the row changes no job: its log gains `gate <id>: state.db not written: <why>`. Where
  there is no store, none is made and nothing is said. `gate import-results` writes the row of
  each kept result, so it mends a missing one: it prints `imported <n>`, an unreadable file is
  an `import_issues` line, and a second run changes no row. With no store it exits 2 and makes
  none (`agentik work import-rows` makes it). It moves an older store to this version's schema,
  which a job's end never does.

- The caller is `--session SID`, else `$CLAUDE_CODE_SESSION_ID`, else none.
  Its result reaches that session two ways: `gate wait <id>` in a background
  Bash with a timeout past the gate's length prints `gate <id> <repo>: exit
  <code> in <m> min; log <path>`, and the UserPromptSubmit and PostToolUse
  hooks print the same line at the next prompt or tool call (main thread only,
  at most three, then `<n> more: agentik session gate status`).
- Under a chain (packet nw2-chain-inbox) the result is the chain's, not the
  session's: a job queued by the chain's sitting or its helper, through `gate
  run`, `gate land`, `commit` or the install, holds `chain`, and its line lands
  in `respawn/<chain>/inbox/`. The session the chain home's `sitting.json` names
  (the launcher writes it before each start) takes it; a sitting whose respawn
  mark is confirmed is shown it once, `this sitting has closed: the line stays
  for the successor`, and leaves it, so the successor's first prompt prints it.
  `--session`, a session `sitting.json` does not name, and a `claude -p` child
  keep today's address. The line adds `head`, `dirty` when not 0 and the label
  cut to 48 bytes; a chain line older than 24 hours is set aside in `old/` and
  counted. SessionStart names the chain's open jobs; `gate wait --chain
  [--timeout S]` wakes on a line (exit 0), exits 2 with nothing open and no
  line, 1 past the timeout (in a closed sitting, saying the lines wait for the
  successor); the close does not ask about a background `gate
  wait`, and a sitting with only gate jobs open closes at once.
- `agentik session gate land <repo> <branch> <sha> <merge-file>` queues one
  landing as one gate job (packet FW4c): `make check` in the branch's worktree,
  `scripts/hygiene` when present, the merge `--no-ff` on main, the worktree's
  removal, the branch's deletion. Stdout is the land line alone (`land <repo>:
  ok <sha>, main readied`, or `red <step> exit <code>`), the queued and wait
  lines go to stderr, and the exit is the job's; a log with no land line reads
  `red gate`. Inside a gate job the queue form refuses, since it would wait on
  its own repo until the wall: the job itself is `gate land --in-job`, which
  runs only under the job's `CLAUDE_SESSION_GATE_JOB` mark. Four refusals
  keep work and the check (packet land2), each read before the check and again
  before the merge, main untouched: `red worktree` when another worktree sits
  under the branch's, clean or dirty, named with its status lines, since
  `worktree remove` would take it; `red sha` when main holds commits the
  branch lacks, so the merge's tree is not the one checked (merge main into
  the branch, land its new head); `red merge-file` when line 1 is not `Merge
  <branch>: <text>` or line 2 is not blank; and `red merge-file` with
  hygiene's code when `scripts/hygiene --commits` refuses the merge commit's
  message, made as a dangling commit and scanned as `<sha>..<commit>`.
- One check proves a landing (packet nw5-check-proof; row ss1). `agentik session gate run
  <worktree> --check` queues the landing's own check in a clean worktree, untracked
  files and skip-worktree or assume-unchanged entries counted (exit 2 and nothing
  queued for a dirty one, or a command after it): `make check` without `GIT_DIR`,
  `GIT_WORK_TREE`, `GIT_INDEX_FILE`, `MAKEFLAGS`, `MFLAGS`, `GNUMAKEFLAGS`, `MAKEFILES`,
  `MAKELEVEL`, git's inherited config variables (`GIT_CONFIG_COUNT`, `GIT_CONFIG_KEY_<n>`,
  `GIT_CONFIG_VALUE_<n>`, `GIT_CONFIG_PARAMETERS`) but the unattended child's push barrier's
  pairs (`remote.<r>.pushurl` set to empty or to `relay-denies-push`), which it keeps,
  renumbered from 0 with `GIT_CONFIG_COUNT` their number, so a push inside the check is
  refused (an empty `pushurl` pair after its remote's last `relay-denies-push` pair is not
  kept, so a stale empty pair never opens a push), or a name a pattern of `gate.check_drop`
  matches (by default the names that differ by session or by process), its record
  `<state>/gate/<id>/check.json`, which records `uid`, the 16-hex SHA-256 digests of the
  resolved real paths and first version lines of `make`, `git`, `python3` and `go` (`tools`),
  and the value digests of each environment name that reached the check (holding no path,
  version or value in clear). Where `gate.check_links` is unset in the user layer, its names
  are `.venv`, `.venv-floor`, and `<prefix>/.venv` and `<prefix>/.venv-floor` for each valid
  row of `components.tsv` at the checkout's top; a batch-merge's scratch worktree links only
  those present in the main checkout whose parent folder exists in the scratch and that git
  ignores there. What an entry withholds is read by neither side of the proof, so a token in
  the caller voids nothing, nor does a record from before the withholding that digests one. A
  record compares the barrier's pairs as any name: a record and a landing that hold the same
  barrier take the record, one that holds it beside one that does not is refused, and so is a
  record that digests any other git config variable (`environment: <name> differs`). A landing
  then
  takes the newest record of the readied head's tree, of a `--check` job or a landing,
  where it is green, clean, not cut, of that head (or one the landing's own commits
  follow), in the branch's own worktree, with main where the landing reads it, the same
  `gate.check_links`, `uid`, `tools` and environment less `PATH` (older records without `uid`
  or `tools` compare `PATH` too), within `gate.check_age` (six hours), and no newer
  red `make check` of that tree, red `--check` job of that worktree or red job naming
  the branch: its note
  says `check: kept <id>`, and the land line ends `, check <id>`. Else it runs its own
  through the same function, which keeps its record too. `gate land --fresh` always
  runs its own; `--dry-run` says `check: would take <id> ...` or `check: would run its
  own (<why>)`. `gate publish` takes no `--check` job's result as its proof, but
  takes that job's record where it is the newest of main's head tree and proves main's head.
- A check can run in a checkout the gate makes from the commit (row s2aa-gate-checkout). The key
  is `gate.checkout: commit` in `.claude/agentik/config.yaml`, read from the commit `main` is at
  (for `gate publish`, the commit it would push), never from a branch or the disk; it is on in no
  repository yet. With it on, a landing and a batch-merge run their scans and their check in one
  such checkout, and one that cannot be made, or that a step changed, is `red checkout`. Where
  none can be made, every landing is red, the one that takes the key out too, so the way out is by
  hand: put right what the log's line names, such as a virtualenv with a link out of it, or, where
  that cannot be done, take the key out of the file in a commit made on `main` itself, after which
  a landing is judged in place again. The checkouts lie in
  `${XDG_CACHE_HOME:-~/.cache}/agentik/gate-checkouts/<digest of the state root>/<gate id>/`. The
  job removes its own, green, red or cut. The gate's runner removes the one of a job that was
  killed, once the job's processes are gone, and at its start it sweeps that one folder of every
  id that is neither queued nor running. A removal that fails is a line in the runner's log,
  `checkout: not removed: <why>`, and changes no result. With the key on, `gate publish` takes a
  landing, a batch-merge or the record of a check in a checkout as its proof, and no other `make
  check`: where nothing proves main's head, `agentik session gate run <repo> --check` does.
  A check of main's own commit, or of one behind it, pins `main` at the remote-tracking main
  where that is a proper ancestor of the commit, else at its first parent, so the check compares
  the commit with the base it is pushed over; a commit with neither is `red checkout exit 2`, and
  a record whose `main` is its head or after it proves nothing and clears no red.
- `agentik session gate run <repo> --no-queue [--json] ...` is the contention probe (hq ADR
  154), exiting by the first of `2`, `1`, `3`, `0` that holds: `2` on any pre-slot usage
  refusal (`--no-queue` with `--within`, `--wait` or `--in-job`, the check job's own form, or
  `--json` without `--no-queue`, among them) even when the slot is busy, before any `make` runs; `3` when any entry of the repo's key is queued or running
  (checked under `queue.lock`, queueing nothing, reading no stored result, and printing
  `busy: <n> of this repo's jobs ahead, position <p>; queued nothing` or
  `{"busy": true, "position": p, "ahead": [ids]}` under `--json`); and on a free slot queueing
  without taking a kept check or open entry, waiting to the end, printing the result line (with
  the log tail on a red), and exiting `0` on green or `1` on any non-zero code (`124` and `125`
  included). `gate land`, `gate train` and `gate batch-merge` also accept `--cpu N`, taking
  precedence in `job_class` as `gate run --cpu N` does.
- The Bash tool's background tasks die when their session respawns: list each
  open gate id in the state file's `## Gates` section, and the successor
  re-arms `gate wait <id>` from there.
- The key is the device and inode of `git -C <repo> rev-parse
  --git-common-dir`, taken at `run` and written as `<st_dev>:<st_ino>` with the
  repo's basename beside it, so a repo and all its worktrees are one key however
  they are spelled, on a case-insensitive disk too. Git failing or timing out,
  or an older queue's entry with no key, computes it the same way from
  `<repo>/.git`, a worktree's `gitdir:` followed to its common dir, else from
  the repo itself; a path that cannot be statted keeps its realpath. A younger
  entry of a key never passes an older one of that key.
- `--lock PATH` (repeatable) holds the entry while PATH exists, and while a
  running entry names PATH, whatever its key, since that command may not have
  made it yet: one TLC at a time passes its lock this way. One lock spelled two
  ways is one lock: `run` stores it with its parent resolved and its own name as
  typed, so a lock that is a symlink holds until the link goes, and running
  entries compare by its parent's nearest existing part's device and inode plus
  the rest of its path, in one case on a case-insensitive volume. A
  younger entry of another key with no lock may run first. `--wall SECONDS` cuts the command
  (default `gate.wall`, 5400). A `--check` job queued without `--wall` gets a
  computed limit: `gate.check_wall_factor` (2) times the median of the last
  greens of its repo's `--check` jobs (three to five), times 1 plus the load per
  core when it is queued, between `gate.check_wall_floor` (5400, never set
  lower) and `gate.check_wall_ceiling` (14400), and never below `gate.wall`; with
  fewer than three greens, `gate.wall` but at least 5400. `--wall` given by hand
  sets any limit. `--wait` waits after queueing.
- Load can delay even the first regular job. The runner subtracts CPU
  grants for running gate jobs from the one-minute load average, down to
  zero. It counts other work regardless of its scheduling priority. At or
  above `gate.load_ceiling` (default 0.75 times the core count, or 9 on
  12 cores), a regular job waits until the reading falls or the job reaches
  `gate.load_hold_max` seconds since it was queued (default 1200). An
  unreadable load, a light job or an automatic rerun skips this load check.
  Locks, resource limits and other checks can still delay the job. By
  default at most three regular jobs run at once (`gate.max_running`).
  While jobs are running the runner spaces starts by at least 60 seconds.
- Set these keys in the top-level `gate` section of the user's
  `~/.claude/agentik/profiles.yaml`. If `$CLAUDE_CONFIG_DIR/agentik/profiles.yaml`
  exists it takes precedence. The settings apply across repositories when
  the runner starts. Use a positive finite load and a positive whole number
  of seconds. For example, to set the threshold to 10.5 and let load delay
  each job by up to five minutes, use

  ```yaml
  gate:
    load_ceiling: 10.5
    load_hold_max: 300
  ```

  Inspect each setting with `agentik session describe config --json gate.load_ceiling`
  or `agentik session describe config --json gate.load_hold_max`. A null value
  means the runner uses the default in the summary. Invalid settings also
  use defaults and produce a message in `runner.log`.
- `gate status` says why each entry waits: `waits on lock PATH`, `waits on key
  <repo's name>`, `waits on load <x> over <c>`, `waits on running <n> of <m>`,
  `waits on settle <s> s`. In `--json`, `running` is a list of `{id, repo, label,
  since, seconds}`, empty with nothing running, and each queued entry adds `key`
  and `wait`.
- For a job held for load, the saved hold and the completed result include
  `load_held` in seconds and `load_most`, the highest adjusted load.
  `load_alone` counts the subset of those seconds when load was the only
  active blocker. `load_alone_no_jobs` counts the subset of that time when
  the gate had no running jobs. Read the counters in the JSON output of
  `gate status` and `schedule`. Missing fields mean unknown.
  Each runner counts the time between observations using the earlier
  observation. It cannot see transitions between samples or count time
  before its first observation. A restart resets the counters, even if an
  old hold is briefly visible. Waits for different jobs can overlap, so
  adding them cannot predict elapsed time saved by changing a limit.
- The estimate. A running or queued line ends `; est <m> min` when its key has
  one: the median of the key's last five greens (`exit` 0, no cut, a `key`),
  read from at most 200 results newest first, none under three greens; a
  result older than alpha.55 has no key and is not counted. `status --json`
  adds `est`, `{id: seconds}`; `run` says `est <m> min: the median of this
  repo's last <n> greens` on stderr after its queued line, whose stdout stays
  that one line. A WAITING line's `est` on a gate is worked from it: the gate's
  start, or now while it queues, plus `est <m> min`. A key's greens mix its
  commands, a land and a check alike.
- Exit codes. `wait` exits 0 whatever the gate's code, 2 for an unknown id, 1
  past `--timeout`. `gate wait <id> --strict` exits the job's code instead (the
  result's `exit` when an int from 0 to 255, else 1); `wait`'s own 2 and 1
  print nothing on stdout, so a line there marks the code as the job's. `run
  --wait` takes no `--strict`, since the unattended loop reads its code. A result holds the command's own code, or 124 (the wall cut
  its process group, SIGTERM then SIGKILL), 125 (its runner died; the next
  runner killed each running group it names, and with a `pgid` of null kills
  nothing), 126 (a lock held past the wall; never run:
  the wall counts while the lock alone holds the oldest waiting entry, not behind
  its own key or a running entry naming that path) or 127 (it could not start).
- A finish. Before the key frees, the runner sends SIGKILL to the child's
  process group, a group already gone being no error, so what the command left
  in the background does not overlap the next of that key; a process that left
  the group with `setsid` is out of reach. The code stays the command's.
- A start. The entry's id reaches `runner.json` before the spawn, its `pgid`
  null until the spawn answers, so a runner dying there leaves the entry named:
  the next runner closes it 125 and never runs it twice.
- An install. An alpha.31 runner keeps serving until it idles out, and its
  `status` may misread a wait.
- A downgrade while a set runs is unsafe: an alpha.31 `_recover` cannot read the
  list form of `running`, so it kills nothing and runs those entries again. Let
  the queue drain first.
- ntfy: with `gate: {ntfy_url: <url>, ntfy_topic: <topic>}` in
  `~/.claude/agentik/profiles.yaml` the runner POSTs each result line to
  `<url>/<topic>`, `Title: gate <repo>: exit <code>`; a failure is one line in
  `runner.log`. The runner reads that user layer alone, since it serves every
  repo. Use an HTTP or HTTPS base URL without credentials, query or fragment.
  The topic is its name alone: letters, digits, `_` and `-`. With anything else,
  such as a query, nothing is sent and `runner.log` names the setting. An error
  never holds the topic.

The runner (`gate serve`, internal), one process holding a set of children it
polls, is spawned detached by `run`, `wait` and `status` while the queue is not
empty, and exits after 60 s with nothing running or queued. The state,
under `<state>` (`${XDG_STATE_HOME:-~/.local/state}/agentik-session`, or
`claude-code-session` there when only that pre-rename folder exists):

| path | what |
|---|---|
| `gate/queue/<id>.json` | an entry: id, repo, command, env, locks, wall, label, caller, queued, key, key_name (0600) |
| `gate/queue.lock`, `gate/counter` | the id's counter, taken under flock |
| `gate/runner.lock`, `gate/runner.json` | the one runner's flock; its pid, since, running (a list of `{id, pgid}`, `pgid` null before the spawn) |
| `gate/runner.log` | the runner's stdout and stderr |
| `gate/<id>/log`, `gate/<id>/result.json` | the command's output; its result, written last, pruned after 14 days; it keeps `head` (the repo's commit, read before the spawn; null when unknown or never started) and `key` |
| `sessions/<sid>/inbox/<id>.json` | the caller's message; a hook moves it to `inbox/read/` |
| `respawn/<chain>/inbox/<id>.json` | a chain's job's message; its live sitting's hook moves it to `inbox/read/` |
| `respawn/<chain>/sitting.json` | `{session, at, launched}`: the sitting the launcher started last, the one that takes the chain's inbox, and the launch it belongs to; `from` at a restart, the sitting it follows |
| `respawn/<chain>/launcher.json`, `respawn/<chain>/start.json` | the launcher's process; how the chain was started (section 4) |
| `sessions/<sid>/processes/<pid>.json` | `{pid, started}`: a live claude process of the main thread, written at its SessionStart, removed at its SessionEnd, a gone one's dropped by `run --rejoin` |
| `sessions/<sid>/process.json` | an older install's one record of them: read by `run --rejoin`, removed at its own process's SessionEnd |

## 6. Commit by path

`agentik session commit <paths...> --check <cmd> --message-file <f>` (packet
FW4d) adds each named path, runs the check in the repo's top and commits on
green with `git commit --only`, so a path someone else staged stays staged and
out of the commit. The add runs on a witness, a copy of the index in the git
dir (`agentik-commit.witness`, by `GIT_INDEX_FILE` for that git call alone),
so no path of the call is in the shared index while its check runs and
another writer's plain `git commit` cannot take one (packet fw5, R1); the
check's environment is the caller's. "Nothing to commit" and `moved` are asked
of the witness; on green, `git add -N` for each new file the shared index
lacks, then `commit --only`. The witness goes on every way out. Paths are literal (`GIT_LITERAL_PATHSPECS=1`: `a*` is no
glob), as git takes them from the cwd. Stdout is one line, last:
`commit <repo>: ok <sha>` (exit 0), or `red check exit <code>` (the check's
code: 127 not found, 126 not runnable, 128+n a signal), `red moved exit 1` (a
named path changed during the check), `red add` or `red commit` with git's
code. One call at a time per work tree: a lock in its git dir
(`agentik-commit.lock`) is held from before the add until the line, so the
`ok` sha is the commit this call made; a second call waits up to the gate's
wall, then `red lock exit 124`. Once HEAD has moved to this call's commit,
nothing is restored: a red or a signal after it reads `red <step> exit
<code>, the commit stands: <sha>` (`red signal exit 130` for SIGINT). Before
the check nothing is written to the shared index, so a red check, a refusal
or a signal there reads its own line (`red check exit <code>`) even when
another writer committed meanwhile (fw5, R2). The span from the `add -N` to
the commit alone is guarded: before the `add -N` HEAD's sha is read and the
index file copied whole to `agentik-commit.index` in the git dir; right after
it, the index's entries (`git ls-files -s -z`: a stat-only refresh, anyone's
`git status`, is no change). On every failure in that span (a red, an error,
SIGINT, SIGTERM, SIGHUP) the copy goes back over the index by git's
own protocol (`index.lock`, then a rename) only when HEAD is that sha and
the entries are those, asked again under `index.lock`; then the index is as
it was found, no intent-to-add entry left. Otherwise another writer moved
HEAD or the index in that span, and the old index over theirs would stage their work's reversal:
nothing is written, the copy is dropped, and the line reads `red <step>
exit <code>, the index moved under the check: nothing is restored` (the
red's own code; `red refused exit 2` for a refusal, `red signal exit 143`
for SIGTERM), stderr naming this call's paths still staged and
`git -C <top> restore --staged -- <paths>` to unstage them. A restore that
cannot be made reads `red restore exit 1, the index as found is kept at
<path>`; the copy stays, and a later call refuses until it is moved back
over the index or removed. After a SIGKILL the copy is the way back.
- The commit's own limit is the call's wall (`gate.wall`), since git runs the
  user's hooks in it. At the limit git gets SIGTERM, removes its lock files and
  the line reads `red commit exit 124`, the index as it was found; a hook it
  started may still be running. A git that had to be killed is the `red restore`
  line, which names an `index.lock` left behind: see that no git runs in the
  repo, then remove it. Nothing here removes one of git's.
- Refused, exit 2, the index as found: no path; `-A`, `-u`; the whole tree
  (`.` at the top, `..` below it, its absolute path); a path outside the repo;
  an untracked nested repo, or a directory holding one, which git would add as
  a gitlink (each named, the first twenty; an ignored one is never added); a
  path git would not add; a missing or blank message file; an empty check; a
  merge, cherry-pick, revert or rebase under way; a detached HEAD; nothing to
  commit in the named paths; an earlier call's `agentik-commit.index` not put
  back; with a `make` check, a variable git reads an identity from that the
  gate would withhold from the job, its text reading as a secret's
  (`GIT_CONFIG_*`, `GIT_AUTHOR_*`, `GIT_COMMITTER_*`, `XDG_CONFIG_HOME`, `HOME`,
  `EMAIL`). That one is refused before anything is queued, the variable named
  and its value not, since the commit would be made under another identity or
  other settings: put the setting in a git config file and unset the variable,
  or, where it is a path, use one that does not read as a secret.
- The check is one string, split as a shell would but run with no shell. When
  its first word is `make` or `gmake` the whole call, the add, the check and
  the commit, runs as one gate job in the repo, labelled `commit check`, since
  the gate holds every `make` on the machine. The caller waits, prints the
  gate's wait line on stderr and the job's own `commit <repo>: ` line last
  (`red gate exit <code>` where the job's log holds none). Any other check, a
  `sh -c '...'` wrapper too, runs directly, its output on stderr.
- The job outlives its caller. A caller ended in the wait by SIGTERM or SIGHUP
  says `commit-step: check <id> continues` on stderr, and one killed by SIGKILL
  says nothing; the job goes on to its commit either way, its result read by
  `gate status` and `gate wait <id>`. SIGINT, or an error in the wait, cancels
  it: the call writes the job's cancel mark, `gate/queue/<id>.cancel`, and says
  `commit-step: check <id> cut` on stderr; the runner alone acts on it: an
  entry not started is closed unrun, a running one is cut as the wall cuts,
  both exit 130, `cut` "caller cut" (fw5, R4).
- The job never waits for `agentik-commit.lock`, since it holds the repo's
  slot. Where another call holds the lock the job ends with `commit <repo>:
  red busy exit 123, nothing committed: another call holds <lock>`, in its log
  alone. Its caller, if still there, waits for the lock outside the gate and
  queues again, up to the gate's wall from the first such end, then `red lock
  exit 124`. With the caller gone nothing is queued again: 123 is the result
  `gate status` shows, and the commit is to be called again.
- Inside a gate job (`$CLAUDE_SESSION_GATE_JOB` naming an entry of this state
  root), `gate run --wait` on the job's own repo and `gate wait` on a queued id
  of its key exit 2, nothing queued, since that job waits behind its caller
  until the wall cuts it (fw5, R5); another repo or no `--wait` is as before.
