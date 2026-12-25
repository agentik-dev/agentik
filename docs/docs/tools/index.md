# The agentik tools

The agentik suite comprises seven public repositories under one GitHub organization, written by one owner. The organization profile states its purpose: guardrails for long, unattended Claude Code work[^profile]. Five repositories are Claude Code plugins, four backed by CLI tools, each targeting one failure mode. The sixth, agentik-commons, supplies the shared CLI entry point and conventions[^commonsrecord]. The seventh, `.github`, holds the organization profile[^profile]. All evidence here is our use by one owner. No source measures whether any tool beats the alternative it replaced.

## The problem

You leave Claude Code running for hours or overnight with nobody watching. The repositories record five recurring failures, and each tool targets one.

Tool versions as of 2026-10-13:

- [agentik-session](session.md), version 2.0.0-alpha.14.
    - **Failure targeted**. A session hits its limit with no room to hand off, requiring manual restart.
    - **Mechanism**. It meters the session transcript, checkpoints at 80 percent, writes a charter under 4 KB, and restarts from that charter instead of compacting[^sessionreadme].
- [agentik-relay](relay.md), version 0.1.3.
    - **Failure targeted**. An unattended overnight queue forks past machine limits, overspends, or damages the repository.
    - **Mechanism**. A Go binary executes queued packets headless with one worktree and child per row, a deterministic gate, thirty stop reasons, and two spend caps[^relayreadme][^relayr1][^relaycode].
- [agentik-decisions](decisions.md), version 0.8.0.
    - **Failure targeted**. Settled decisions fail to reach later sessions, or the record grows too large to read.
    - **Mechanism**. It keeps one sectioned ledger per repository, capped at 25 active entries, copies critical entries into a generated CLAUDE.md block, and batches owner questions[^decisionsreadme].
- [agentik-respeak](respeak.md), version 0.8.0.
    - **Failure targeted**. Agents drift into shorthand with each other, turning the human reader into an outsider.
    - **Mechanism**. It separates agent traffic from human prose, using a ratified lexicon for agents plus a translator, style gate, and structure verifier for human text[^respeakreadme].
- [agentik-agents](agents.md), version 1.2.0.
    - **Failure targeted**. Delegated work bills across three currencies, fails silently, and reaches only one API endpoint.
    - **Mechanism**. It separates API, subscription, and local billing paths with a model-name loopback router, pooled fan-out, and cost log[^agentsreadme].

Those versions come from the marketplace file, unchanged from 2026-10-13 through commons commit `588530f` on 2026-10-14[^marketplace].

The suite also had an internal problem: five tools, five naming schemes, three marketplace rules, and one tool taking verbs as flags[^commonsrecord].

## A human example: the shipping container

Shipping container sizes were standardized before international adoption, not before ocean shipping began. A 2013 working paper by Daniel Bernhofen, Zouheir El-Sahli, and Richard Kneller traces that timeline. US container shipping started in 1956. Early container ships carried 35-foot boxes, matching US highway truck limits, while other carriers used smaller boxes. In 1961 a US maritime board fixed nominal dimensions: 8 feet wide, 8 feet high, and 10, 20, 30, or 40 feet long. ISO adopted the four lengths in 1964, then strength and lifting standards in 1965. Australia adopted containers in 1964, though not for international trade. In the paper's sample, countries first handled international container cargo in 1966, when transatlantic service began. Intermodal compatibility between land and sea carriers laid the base for global adoption[^bernhofen].

The paper estimates how containerisation affected product-level trade across 157 countries from 1962 to 1990. It measures effects starting when both trading partners handled container cargo via port or rail. For rich-country trade, the abstract reports a 20-year cumulative average effect of "about 700%". Benchmark estimates in the body sum to 790 percent <span class="ev ev-measured">measured</span>. A free trade agreement lifted trade 45 percent cumulatively, and joint GATT membership lifted it 285 percent[^bernhofen].

Those percentages come from the working paper; the 2016 journal abstract states no percentage. Abstract and body also differ on one estimate. Both hold only for North-North trade, with smaller effects for other pairs. Most importantly, the study measures containerisation as a whole system, not size standardization alone. It calls the size standard a precondition without estimating its isolated effect[^bernhofen]. That study measures trade, not software; the suite borrows the pattern, not the number. On 2026-10-14, the commons status reports four tools installed behind `agentik <tool>`, with `agentik` listing them. The fifth, respeak, has no CLI tool in this round[^commonsrecord]. All five follow one guide for names, verbs, and exit codes[^guide].

## What the research teaches

Part 1 supports the failure modes behind two commons rules and pairs a third with adjacent evidence. It measures none of the rules directly.

- **Text-matching guards miss alternate spellings**. <span class="ev ev-documented">documented</span> [Unattended runs and guardrails](../field/unattended-and-guardrails.md) shows Claude Code deny rules match command text, so `Bash(rm *)` misses `/bin/rm -rf`. Test every guard against absolute-path, `sh -c`, and `git -C` spellings. Commons records the same weakness in relay's guards, noted below.
- **Tests fail under load**. <span class="ev ev-measured">measured</span> The same chapter cites a study where 46.5 percent of 608 flaky tests were resource-affected, with CPU starvation worst. Relay enforces a load check, and [Practices](../practices.md) pairs that finding with the `bounded` wrapper.
- **A refusal counts as unrun, never red**. <span class="ev ev-our-use">our use</span> This is the owner's rule[^guide]. [Review that ends](../field/review.md) sets it beside evidence that external signals beat self-correction. That study measured reasoning revision, not skipped checks.

Each tool page evaluates its premise against the relevant field chapters.

## The approach

### Why commons exists

Three risks shaped agentik-commons.

- **New spellings bypass name-matching guards**. Guards matching command names fail on alternate spellings, including relay's earlier guards[^commonsrecord].
- **Copied scripts drift**. Scripts duplicated across five repositories diverge over time. Commons keeps canonical copies of the hygiene scanner and check wrapper, verified via sha256 checksums[^commonsrecord].
- **Public repositories can leak private strings**. The hygiene scanner catches leaks, though it had one gap detailed below.

Commons therefore holds the shared CLI entry point, the repository guide, one marketplace, canonical scripts, and tests. The entry point, `agentik <tool>`, is 96 lines of POSIX shell that finds and runs `agentik-<tool>` on `PATH`. Commons builds no tool itself[^commonsreadme][^frontdoor].

### The conventions every repo follows

| Convention | The rule |
|---|---|
| Sessions and charters | One charter per metered session under `history/sittings/`, one commit per step, never amend or push from a builder |
| Packets | A closed allowed-paths list, a verify row, acceptance lines with a measured baseline, six sections under 9,216 bytes; one recorded exception, commons' spent packet, at 9,913 bytes |
| The check | `make check` runs under `bounded`: one lock per tree; a wall set by each component (3,400 seconds in agentik-session and agentik-decisions, 2,520 in the agents, consult, observer, relay, respeak and spec components, 1,800 in the harness and the runner; none for commons' own check), raisable below relay's verify limit (900 seconds when unset); no start above load 4 per core with 25 percent or less idle CPU; exits unrun after 600 seconds or at the wall; refusals count as unrun, never red |
| Hygiene | Six generic groups scanned with counts only; owner-specific terms stay in a private list outside every repo |
| Records | Cite records by section; design records use `<topic>-rN.md`; READMEs render from a source file |
| Command surface | `agentik-<tool>`, verbs as subcommands, `--help`, `--version`, and `doctor` everywhere; exit codes 0 done, 1 check failed, 2 usage, 3 not installed |

This table paraphrases the guide[^guide]. The `bounded` wrapper's 25 percent idle minimum matches relay's night breaker threshold so both move together[^bounded]. Rendered READMEs address a hand-edited respeak README that had grown to 40,089 bytes[^respeakchangelog].

### How the tools relate

The tools are consistent rather than tightly coupled. Each runs standalone, and cross-links activate only when another plugin is installed[^guide][^profile]. agentik-session optionally writes one resolved config per session; relay, decisions, and respeak read it when compatible and never write it[^guide]. agentik-relay runs each packet in a builder session and ships adversary and attendant subagents. agentik-respeak renders relay's morning report and decisions' owner questions. agentik-agents' status view lists sessions tracked by agentik-session[^profile][^commonsrecord].

## Does it work?

<div class="ak-verdict" markdown>

<span class="ev ev-our-use">our use</span> Seven repositories by one owner, with public histories starting 2026-10-13 and holding 6 to 63 commits on 2026-10-14. No measurement shows what the shared CLI entry point and conventions save.

</div>

Every claim in Part 2 comes from the repositories' own records, labelled our use, unless noted otherwise. See [method](../method.md) for limits.

- **Scale**. Working records predate the public git histories. The agents README feedback log begins on 2026-08-13[^agentsreadme]. Respeak's README dates its field test to 2026-08-31[^respeakreadme]. Earlier history lives in design files and changelogs. Public git histories start on 2026-10-13. At initial survey commits, each repository held one to three commits[^respeakchangelog][^firstcommits]. By 2026-10-14 heads, commit counts ranged from 6 to 63: session 63, respeak 27, decisions 23, agents 22, relay 21, commons 9, and profile 6. Five had commits dated 2026-10-14; relay and profile stopped at 2026-10-13[^githeads].
- **Shared copies**. At survey time, the hygiene scanner and `bounded` wrapper matched across all five repositories, while `doclint` matched in three[^commonsrecord]. The guide requires byte-identical `doclint` copies across repositories[^guide]. At relay commits `a326550` and `405d1e0`, relay's copy had a different sha256 recorded in its Makefile[^relaydoclint]. One shared script had drifted, so unifying `doclint` waits for r2[^commonsrecord]. On 2026-10-14, commons updated the canonical hygiene scanner and `bounded`. Its backlog notes the other repositories still carry earlier vendored bytes until synced[^commonsnth].

Unmeasured: whether any tool outperforms what it replaced, and whether one entry point and guide reduce learning effort. Each tool page notes these gaps.

## What has not worked, and what is open

Two pieces of shared tooling have failed.

- **The hygiene scanner skipped large files**. A review found the scanner checked files over 4 MiB by path only. One skipped file held a home path and an email on line 1. The scanner now streams oversized files[^commonstests].
- **The load threshold missed a failing check**. The load threshold does not catch every overload. Relay's backlog records a full check failing under load 20 on 16 cores, below 4 per core. The backlog proposes a test timeout or splitting the slow package[^relaynth].

What stays open:

- The suite rename in commons is partly done. At commit `e456f4b` on 2026-10-13, the record listed the switch, proofs, and cold window as pending. On 2026-10-14, commit `3378994` added a status claiming the switch merged. It lists five tool packets and the profile packet merged, four CLI tools installed behind `agentik`, and five `@agentik` plugins enabled with old ones disabled. That status includes no run log. It does not mark proofs P1 to P3, consumer packets, or the cold window complete[^commonsrecord]. At commit `6476f3a`, the profile still showed old install commands[^profile]. On 2026-10-13, all five tool repositories merged their rename branches within one minute[^githeads]. The record permits that merge only during the switch[^commonsrecord]. The profile merged in the same minute: at `8a0a188` it installs `session@agentik` and the other four plugins from the `agentik` marketplace[^githeads][^profiler1].
- The switch plan installed plugins from a local marketplace, falling back to the public marketplace if proof P1 failed. The status names the `agentik` marketplace without specifying which copy, and P1 remains unrecorded[^commonsrecord].
- Ten items remain in the commons backlog. Item ten, added 2026-10-14, covers the stale vendored copies noted above[^commonsnth].

## From the journal

- [Agent shorthand and human prose](../journal/posts/2026-08-31-two-lanes.md): agents writing to each other drift toward shorthand and alienate human readers. Respeak separates agent traffic from human prose and gates human text. One field test, n=1.
- [The probe that stopped a night](../journal/posts/2026-09-30-the-probe-that-stopped-a-night.md): a review agent's hand-built binary overwrote and deleted a running relay's pid file. The run treated the missing file as a moved lock and stopped with nine rows ready, though its port lock held. Holes aligned across four layers.
- [Restart, don't compact](../journal/posts/2026-10-05-restart-dont-compact.md): instead of compacting full context, a session writes a charter under 4 KB and starts fresh. That carried one overnight run across three restarts. No source compares it with compaction.
- [A wake that cost a turn](../journal/posts/2026-10-10-a-wake-that-cost-a-turn.md): in one count, 581 of 614 self-paced wakeups cost a turn. Four pacing rules followed. The count has not been re-run.
- [The ledger that ran away](../journal/posts/2026-10-10-the-ledger-that-ran-away.md): a decision ledger passed 400 entries without ranking importance. A cap, sign-off bar, and four priority levels followed. The original 401 entries still apply.
- [Living inside a usage window](../journal/posts/2026-10-14-living-inside-a-usage-window.md): subscriptions meter use in five-hour windows under a weekly limit. Two controls exist: an advisory helper band and a limit pause. The band has run live only in observe mode, refusing nothing. The pause has run only in tests with fakes.

## Sources

[^profile]: agentik-dev, ".github/profile/README.md", commit 6476f3a, <https://github.com/agentik-dev/.github/blob/6476f3a/profile/README.md>.
[^profiler1]: agentik-dev, ".github/profile/README.md", profile rename merge, commit 8a0a188, <https://github.com/agentik-dev/.github/blob/8a0a188/profile/README.md>.
[^commonsrecord]: agentik-dev/agentik-commons, "design/agentik-r1.md", section 8.2 status added by commit 3378994, commit 588530f, <https://github.com/agentik-dev/agentik-commons/blob/588530f/design/agentik-r1.md>.
[^marketplace]: agentik-dev/agentik-commons, ".claude-plugin/marketplace.json", commit 588530f, <https://github.com/agentik-dev/agentik-commons/blob/588530f/.claude-plugin/marketplace.json>.
[^commonstests]: agentik-dev/agentik-commons, "tests/test_hygiene.py", commit 588530f, <https://github.com/agentik-dev/agentik-commons/blob/588530f/tests/test_hygiene.py>.
[^commonsreadme]: agentik-dev/agentik-commons, "README.md", commit 588530f, <https://github.com/agentik-dev/agentik-commons/blob/588530f/README.md>.
[^frontdoor]: agentik-dev/agentik-commons, "bin/agentik", commit 588530f, <https://github.com/agentik-dev/agentik-commons/blob/588530f/bin/agentik>.
[^guide]: agentik-dev/agentik-commons, "GUIDE.md", commit 588530f, <https://github.com/agentik-dev/agentik-commons/blob/588530f/GUIDE.md>.
[^bounded]: agentik-dev/agentik-commons, "scripts/bounded", commit 588530f, <https://github.com/agentik-dev/agentik-commons/blob/588530f/scripts/bounded>.
[^commonsnth]: agentik-dev/agentik-commons, "NICE_TO_HAVE.md", commit 588530f, <https://github.com/agentik-dev/agentik-commons/blob/588530f/NICE_TO_HAVE.md>.
[^sessionreadme]: agentik-dev/agentik-session, "README.md", commit e7f0723, <https://github.com/agentik-dev/agentik-session/blob/e7f0723/README.md>.
[^relayreadme]: agentik-dev/agentik-relay, "README.md", commit a326550, <https://github.com/agentik-dev/agentik-relay/blob/a326550/README.md>.
[^relaycode]: agentik-dev/agentik-relay, "internal/relay/types.go" and "internal/night/night.go", commit a326550, <https://github.com/agentik-dev/agentik-relay/tree/a326550/internal>.
[^relayr1]: agentik-dev/agentik-relay, "design/relay-r1.md", section 6, commit a326550, <https://github.com/agentik-dev/agentik-relay/blob/a326550/design/relay-r1.md>.
[^relaydoclint]: agentik-dev/agentik-relay, "scripts/doclint" and "Makefile", line 6, commit a326550, <https://github.com/agentik-dev/agentik-relay/blob/a326550/scripts/doclint>.
[^relaynth]: agentik-dev/agentik-relay, "NICE_TO_HAVE.md", line 442, commit a326550, <https://github.com/agentik-dev/agentik-relay/blob/a326550/NICE_TO_HAVE.md>.
[^decisionsreadme]: agentik-dev/agentik-decisions, "README.md", commit 569a120, <https://github.com/agentik-dev/agentik-decisions/blob/569a120/README.md>.
[^respeakreadme]: agentik-dev/agentik-respeak, "README.md", commit c83e9b8, <https://github.com/agentik-dev/agentik-respeak/blob/c83e9b8/README.md>.
[^respeakchangelog]: agentik-dev/agentik-respeak, "CHANGELOG.md", commit 319f060, <https://github.com/agentik-dev/agentik-respeak/blob/319f060/CHANGELOG.md>.
[^agentsreadme]: agentik-dev/agentik-agents, "README.md", commit 78ce312, <https://github.com/agentik-dev/agentik-agents/blob/78ce312/README.md>.
[^firstcommits]: agentik-dev, initial public commits dated 2026-10-13. Survey commits: session e7f0723, relay a326550, decisions 80d59eb, respeak 319f060, agents 78ce312, commons e456f4b, profile 6476f3a; e.g. <https://github.com/agentik-dev/agentik-commons/commits/e456f4b>.
[^githeads]: agentik-dev, repository heads read 2026-10-14. Commits: session e8477a7, relay 405d1e0, decisions 569a120, respeak c83e9b8, agents f986500, commons 588530f, profile 8a0a188; e.g. <https://github.com/agentik-dev/agentik-session/commits/e8477a7>.
[^bernhofen]: Daniel M. Bernhofen, Zouheir El-Sahli and Richard Kneller, "Estimating the effects of the container revolution on world trade", GEP Research Paper 2013/02, 2013. Journal version: Journal of International Economics 98:36-50, 2016, <https://www.nottingham.ac.uk/gep/documents/papers/2013/2013-02.pdf>.
