# agentik-session: what is settled about this tool alone

This file holds the decisions that bind agentik-session and no other repo. A decision that binds more than one repo of the suite lives in the suite's own ledger. It has no `Every session` section, so no `CLAUDE.md` is rendered from it; `agentik decisions show N` reads an entry.

## In force

### The verbs that write

8. **checkpoint --commit takes named paths only.** `agentik session checkpoint --commit` commits the paths named on its line and nothing else. With no path it refuses with exit 2 and names the form. No flag brings back the sweep of every tracked file, because several sittings write in one checkout and a sweep commits another's files. (2026-11-17; the owner's answer to decision 8, the owner's answer to hq's decision 40 on 2026-11-12, moved here by the owner's answer to hq's decision 43)

9. **set --save for a setting that is not a model tier.** A session setting that is not a model tier is kept by a hand edit of the user's profiles file. `agentik session set <key> <value> --save` writes a model tier alone, to the user's file or the repo's. For any other key it refuses with exit 2 and names the file and the block to edit, so no command an agent can run changes posture for later sessions. (2026-11-17; the owner's answer to decision 9, the owner's answer to hq's decision 41 on 2026-11-12, moved here by the owner's answer to hq's decision 43)

### The profiles

10. **A machine with no user file runs the starter profile.** With no user file the plugin runs the `starter` profile, its shipped default: the meter on, no charter asked, and no priority or pacing text. A first session on a new machine is told nothing of the sitting discipline, which a person takes up by naming the `frontier` profile in the user file. Setup asks once whether to restart from a written plan in place of compacting; a yes writes the frontier profile into the user file, and the launch command says what is missing in place of refusing. (2026-11-17; amended 2026-12-03, the owner's answer to decision 25, the owner's word, given in hq sitting 2026-12-03-2 and recorded in agentik-hq's history/sittings/2026-12-03-2.md)

23. **A session with no model named runs Opus on its 1M window.** A session whose launch names no model runs Opus on its 1M window: opus[1m] is the shipped default model, and the model a bare run adds. A session on a 1M window is metered at a context ceiling of 400,000 tokens by default, as the orchestrators are, and one on a 200k window at 180,000. The builder profile, which the relay starts a row's child on, keeps 180,000 on both. A helper keeps its tier's model on that model's own window. The band shows the ceiling beside the percent, as in ctx 14% (400K). (2026-11-30; the owner's answer to decision 23, the owner's word of 2026-11-30)

### The refusals

11. **Three shell spellings are refused in every session.** The plugin's PreToolUse hook refuses four shell spellings in every session, on every install, with no entry of any repo arming them: `rm -r` on a variable that may be empty, anywhere; `git init`, and a git identity being set, where the shell stands in a checkout and the line names no other place; and `agentik issue send` in a tool call, which a person types at a terminal, as the refusal says. A variable the same line set to a fixed value is not one that may be empty, and a `cd` into a folder the same line just made is trusted for `git init`; an unset or computed variable, and any other `cd`, is still refused. Each refusal names the safe spelling, so the hook refuses a spelling and never the act. (2026-11-17; amended once, 2026-11-22; amended 2026-12-03, the owner's answer to decision 26, the owner's word, given in hq sitting 2026-12-03-2 and recorded in agentik-hq's history/sittings/2026-12-03-2.md)

15. **A helper is never the wait.** Under the profile key `helpers.wait: refuse` the plugin refuses a helper's background shell, each wait on a gate job but one of 100 seconds or less, and a helper's `sleep` of a minute or more or inside a loop, and its refusal says to queue the run, record its id and hand back. The shipped default allows all of them. Once a tree's telling log holds twenty tellings that name every entry of its `helpers.heavy` list and its sitting has read them clean (`helpers.heavy_read`), under `refuse` the plugin also refuses a helper's direct run of a listed command. Where the plugin's standing text to a helper and the helper's brief disagree, the brief wins: the standing text tells no helper to set a brief aside, and read-only helper types are not given its queue paragraph; where the brief is silent, the rule that a helper never waits holds. (2026-11-22; amended 2 times, 2026-11-28 to 2026-11-28; amended 2026-12-03, the owner's answer to decision 27, the owner's word, given in hq sitting 2026-12-03-2 and recorded in agentik-hq's history/sittings/2026-12-03-2.md)

### The session's start

12. **A declared watcher that is not running is said at session start.** Where a watcher the user file declares is not running, a session says so when it starts: one line, printed only while something declared is missing, on the person's screen and to the session itself, which can act on it. When every declared watcher runs, nothing is printed. The prompt band carries no mark for it. (2026-11-17; the owner's answer to decision 12, the owner's answer to hq's decision 55 on 2026-11-17)

### The gate

13. **A gate job's result follows the chain.** A job queued by a chain's sitting or by its helper, through any verb, is addressed to the chain. Its line is taken by a sitting of that chain that has not closed, so a result that lands at or after a close reaches the successor. A job queued outside a chain is addressed to the session that queued it. A respawn never waits for a gate job. A helper's own wait on one holds a restart no longer than the ceiling. (2026-11-22; amended 2026-11-26, the owner's answer to decision 19, the owner's answer to hq question 83, given in hq sitting 2026-11-25-1's one batch)

17. **One check proves a landing.** A landing is proved by one green `make check` of the tree that lands, run by the gate's check function in that branch's worktree with main where the landing reads it: the landing's own run, or one kept for the same tree with no commit since but the landing's own. A train's landings are proved together: one green `make check` of the last merge's tree, run by the same function in a scratch worktree at main's head, proves each merge under it, though each was tested only as part of that tree; a red train voids no car's own kept check. (2026-11-23; amended 2026-11-28, the owner's answer to decision 21, the owner's answer to design/36 section 8 question 3, given in hq sitting 2026-11-28-5 through the selector)

### The helpers

16. **A sitting is told its room at each launch.** In a session whose profile asks the sitting discipline, before a helper starts, the plugin says how many points of context are left to the checkpoint once every helper out has handed back, and whether the new helper fits. It refuses only under the posture `deny`. (2026-11-22; the owner's answer to decision 16, the owner's word, given in the coordinating sitting's ask of 2026-11-22)

18. **A held respawn has a ceiling.** The launcher restarts a marked sitting once its helpers are quiet, and thirty minutes after the sitting's first confirmed mark whatever helper is still out (respawn.hold_max, 1800 seconds; 0 means none). A helper still working then loses the item it had not committed, and the successor reads its branch. (2026-11-26; the owner's answer to decision 18, the owner's answer to hq question 83, given in hq sitting 2026-11-25-1's one batch)

### The lines

24. **Whether a line wakes an idle session.** A request or a text line that has waited a minute at a checkout wakes one idle session there, with no one typing: each line wakes a session once, lines that came together are one wake, and a session is woken at most four times in an hour. A close-back, the tool's own report and a line the session sent wake nobody. `lines.wake`, `on` or `off` in a repo's file or the user's, turns it off; the shipped profiles hold `off` until the wake is seen to work installed. (2026-12-02; the owner's answer to decision 24, sitting 2026-12-02-3 of agentik-hq; hq question 98, 2026-12-01)

## Proposed

## Superseded
