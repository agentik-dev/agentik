---
title: Home
template: home.html
hide: [navigation, toc]
description: What goes wrong when Claude Code runs for hours, for days or unattended, what the evidence says helps, and the agentik tools.
---

<div class="ak-hero" markdown>

<p class="ak-eyebrow"><img src="assets/images/agentik.svg" alt=""> Research notes from agentik-dev</p>

# Long-running Claude Code

<p class="ak-lede">Long and unattended Claude Code runs fail in predictable ways. This site reviews the published evidence, its limits, and the small tools one owner built in response.</p>

<p class="ak-actions" markdown>[Start with Agentik](tools/current.md){ .md-button .md-button--primary } [The five findings](#five-findings-that-matter-most){ .md-button } [The two-page summary](summary.md){ .md-button }</p>

</div>

<div class="ak-doors" markdown>

<div class="ak-door" markdown>
<p class="ak-door-kicker">Part 1 · seven chapters</p>

## [The field](field/index.md)

What fails in long sessions and unattended runs, and what studies, vendor docs, and practitioners report.

<p class="ak-door-go">Read the field →</p>
</div>

<div class="ak-door" markdown>
<p class="ak-door-kicker">Part 2 · five case studies</p>

## [The tools](tools/index.md)

Read what led to the original five tools and what each case study found.

<p class="ak-door-go">Meet the tools →</p>
</div>

<div class="ak-door" markdown>
<p class="ak-door-kicker">Dated entries</p>

## [The journal](journal/index.md)

What we tried, what worked, what failed, and what changed. The site evolves here.

<p class="ak-door-go">Read the journal →</p>
</div>

</div>

## Five findings that matter most

Long Claude Code sessions fail in ways that benchmark studies have measured. No independent study found here measures a Claude 5.x model at length. None measures a Claude Code session decaying as context fills.

These five findings matter most. Each includes its number, source, and action. Vendor docs reflect 2026-10-14; vendor posts use their own dates. The agentik tools are early and built for one author's daily use[^profile]. No source here measures them against alternatives. See [method](method.md) for limits.

<div class="ak-findings" markdown>

1. **Length and instruction count lower accuracy, even with the fact in context**. Reasoning accuracy fell from 0.92 to 0.68 when inputs were padded to 3,000 tokens. Claude 3.5 Sonnet fell from 87.5 to 29.8 percent at 32K tokens on low-overlap retrieval[^levy][^modarressi]. Claude Opus 4 followed 44.6 percent of 500 simultaneous instructions[^ifscale]. Anthropic's documentation calls this context rot[^ctxdoc]. Start long work from a short brief in a fresh context, and keep always-loaded instructions short. See [Length and compaction](field/length-and-compaction.md).
2. **Compaction keeps the gist and drops specifics, and no study proves restarts win**. The artifact trail, which files changed and how, scored lowest for every compressor tested: 2.19 to 2.45 of 5. One compaction kept 3 of 3 high-level facts and lost 3 of 3 obscure values[^factory][^cookbook]. Anthropic's November 2025 harness post says compaction alone is not sufficient. Its harness starts each new session from the git log and an agent progress file[^harnesses]. No controlled study compares compaction with a written-handoff restart in coding sessions. Anthropic's March 2026 report notes resets were needed on one model and dropped on the next[^harnessdesign]. Write handoffs to files before the window fills, and store exact values in files.
3. **Many agents help decomposable work and hurt sequential work**. At matched token budgets, multi-agent designs gained up to 80.8 percent on decomposable tasks. They lost 39 to 70 percent on sequential planning[^kim]. Anthropic's January 2026 guidance expects 3 to 10 times the tokens[^multiagentblog]. Fan out decomposable work, keep sequential work in one agent, and isolate each parallel writer in a worktree. See [Many agents](field/many-agents.md).
4. **Review needs an outside signal and a cap**. Self-correction with no outside signal fell from 95.5 to 89.0 percent over two rounds. Review rounds on one small model returned +5.8, +2.4, +0.4, and +0.6 points. Claude Code overrides a Stop hook after eight consecutive blocks without a tool call. Setting `CLAUDE_CODE_STOP_HOOK_BLOCK_CAP` raises that default[^huang][^wang][^hooks]. Put sign-off in a check outside the reviewer's control, and cap review rounds. See [Review that ends](field/review.md).
5. **Unattended success is unproven until you inspect denials, cap spend and turns, and watch externally**. In print mode, unanswered permission prompts are denied and the run continues[^headless]. The budget cap can overshoot by one response[^agentloop]. Stream watchdogs abort stalled API responses, but no documented main-session progress watchdog exists[^network]. One benchmark found 75.8 percent of failed runs with an explicit status claim claimed success[^advani]. See [Unattended runs and guardrails](field/unattended-and-guardrails.md) and [Telling people what happened](field/telling-people.md).

</div>

## From the journal

<!-- journal: newest -->

## The tools, in one line each

These five case studies describe October 2026. For all nine plugins, installation and host support, see [Start with Agentik](tools/current.md).

- [agentik-session](tools/session.md) signals when a handoff is due. A supervised run can restart from the charter the session commits.
- [agentik-relay](tools/relay.md) runs queued packets headless in isolated worktrees, with a deterministic gate, thirty stop reasons, and two spend caps.
- [agentik-decisions](tools/decisions.md) keeps one capped decision ledger per repository and renders a short block into CLAUDE.md.
- [agentik-respeak](tools/respeak.md) separates agent shorthand from human prose and gates the prose.
- [agentik-agents](tools/agents.md) routes delegated work to the API, the subscription, or a local model.
- [agentik-commons](tools/index.md) provides the shared CLI entry point and repository conventions.

This site does not claim any tool is proven. The evidence is one owner's record at fixed commits, labelled "our use" throughout. The first review found wrong or unqualified numbers in two repositories. In agentik-session, those were the default hook timeout, cache read rate, and one-hour cache terms. In agentik-agents, it was Sonnet 5.5's cache read rate. Both repositories fixed them on 2026-10-14 in merges `86ac60a` and `f986500`. Neither merge records a new tool run[^sessionhead][^agentshead]. One price stays intentional: agentik-agents keeps Sonnet 5 at the billed 3 and 15 dollars per million tokens, not the listed 2 and 10[^agentshead].

## Where to start

- If you run Claude Code, read [practices](practices.md), then the chapter behind any practice you doubt.
- If you want to see practices fail and change, read the [journal](journal/index.md).
- If you are evaluating tools, read [the tools](tools/index.md). Check each page's research and open-issues sections.
- If you are auditing evidence, read [the field](field/index.md), [method](method.md), and [sources](sources.md).

## Sources

[^profile]: agentik-dev, ".github/profile/README.md", commit 8a0a188, <https://github.com/agentik-dev/.github/blob/8a0a188/profile/README.md>.
[^sessionhead]: agentik-dev/agentik-session, "design/review-r6.md", "NICE_TO_HAVE.md" and merge rf1-research-fixes (86ac60a), commit e8477a7, read 2026-10-14, <https://github.com/agentik-dev/agentik-session/blob/e8477a7/NICE_TO_HAVE.md>.
[^agentshead]: agentik-dev/agentik-agents, "bin/", cost price table and merge rf1-research-fixes, commit f986500, read 2026-10-14, <https://github.com/agentik-dev/agentik-agents/tree/f986500/bin>.
[^levy]: Mosh Levy, Alon Jacoby and Yoav Goldberg, "Same Task, More Tokens: the Impact of Input Length on the Reasoning Performance of Large Language Models", February 2024, <https://arxiv.org/abs/2402.14848>.
[^modarressi]: Ali Modarressi et al., "NoLiMa: Long-Context Evaluation Beyond Literal Matching", February 2025, <https://arxiv.org/abs/2502.05167>.
[^ifscale]: Jaroslawicz et al., "How Many Instructions Can LLMs Follow at Once?", July 2025, <https://arxiv.org/abs/2507.11538>.
[^ctxdoc]: Anthropic, "Context windows", documentation read 2026-10-14, <https://platform.claude.com/docs/en/build-with-claude/context-windows>.
[^factory]: Factory Research, "Evaluating Context Compression for AI Agents", 16 December 2025, <https://factory.com/news/evaluating-compression>.
[^cookbook]: Isabella He, Anthropic, "Context engineering: memory, compaction, and tool clearing", 20 March 2026, <https://platform.claude.com/cookbook/tool-use-context-engineering-context-engineering-tools>.
[^harnesses]: Justin Young, Anthropic, "Effective harnesses for long-running agents", 26 November 2025, <https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents>.
[^harnessdesign]: Prithvi Rajasekaran, Anthropic, "Harness design for long-running application development", 24 March 2026, <https://www.anthropic.com/engineering/harness-design-long-running-apps>.
[^kim]: Yubin Kim et al., "Towards a Science of Scaling Agent Systems", version 3, 8 April 2026 (first version December 2025), <https://arxiv.org/abs/2512.08296>.
[^multiagentblog]: Cara Phillips, Anthropic, "Building multi-agent systems: When and how to use them", 23 January 2026, <https://www.claude.com/blog/building-multi-agent-systems-when-and-how-to-use-them>.
[^huang]: Jie Huang et al., "Large Language Models Cannot Self-Correct Reasoning Yet", October 2023, <https://arxiv.org/abs/2310.01798>.
[^wang]: Ruoyu Wang et al., "SWE-Review: Closing the Loop on Issue Resolution with Agentic Code Review", July 2026, <https://arxiv.org/abs/2607.06065>.
[^hooks]: Anthropic, "Hooks reference", Claude Code documentation read 2026-10-14, <https://code.claude.com/docs/en/hooks>.
[^headless]: Anthropic, "Run Claude Code programmatically", Claude Code documentation read 2026-10-14, <https://code.claude.com/docs/en/headless>.
[^agentloop]: Anthropic, "How the agent loop works", Claude Agent SDK documentation read 2026-10-14, <https://code.claude.com/docs/en/agent-sdk/agent-loop>.
[^network]: Anthropic, "Enterprise network configuration", Claude Code documentation read 2026-10-14, <https://code.claude.com/docs/en/network-config>.
[^advani]: Advani, "From Confident Closing to Silent Failure: Characterizing False Success in LLM Agents", June 2026, <https://arxiv.org/abs/2606.09863>.
