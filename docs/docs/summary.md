---
description: A two-page summary of how long Claude Code work fails, five Agentik case studies, and the practices with evidence.
---

# Summary

Long Claude Code runs fail in five main ways: context growth, lossy compaction, bad fan-out, closed review loops, and false success reports. Measured studies settle the direction on context length, fan-out, and review loops. One benchmark measures the false-success rate[^advani]. October 2026 vendor docs and practitioner reports cover the rest.

This summary covers five tools studied in October 2026. [Start with Agentik](tools/current.md) covers the current suite, host choices and setup checks.

## The problem

You give Claude Code a multi-hour task or an overnight queue. The session fills its context, forgets specifics, overspends, or claims unearned success. Nobody is watching when it fails. Each failure needs its own control; no single fix covers all five.

## A human example: slices of Swiss cheese

James Reason described organizational defences as layers with holes: "In reality, however, they are more like slices of Swiss cheese, having many holes"[^reason]. Harm occurs only when holes align across layers. His remedy paired stronger defences with fixing latent design conditions before an incident[^reason]. The practices on this site work as layers: a fresh context, a cap, an outside check, and a plain report. Each layer has gaps, and every chapter names them.

## Part 1: the field, in ten points

1. **Length**. Accuracy can drop as context grows, even with perfect retrieval. Instruction following falls as instruction count rises. Most coding-agent context is tool output that masking can drop cheaply[^du][^ifscale][^masking].
2. **Compaction or restart**. Compaction keeps re-injected files and a summary, summarizing early instructions[^ctxwindow]. On three non-Claude-Code compressors, the artifact trail scored lowest[^factory]. One API cookbook run lost 3 of 3 obscure values[^cookbook]. No study compares compaction against a written-handoff restart. Anthropic's harness stored state in files and git[^harnesses].
3. **Memory**. A context file cost about 20 percent more without raising success. File length did not change single-rule compliance. A hook can block where CLAUDE.md can only advise[^gloaguen][^mcmillan][^hooks].
4. **Budgets**. Cost scales with turns times context while the cache stays warm. The chapter marks this as conjecture. By default, the one-hour cache applies only on subscriptions within plan usage. Spend caps can overshoot by one response plus running subagents[^caching][^agentloop].
5. **Many agents**. At matched token budgets, fan-out gained up to 80.8 percent on decomposable tasks. It lost 39 to 70 percent on sequential planning[^kim]. Vendor guidance expects 3 to 10 times the tokens[^multiagentblog].
6. **Unattended runs**. Claude Code denies unanswered permission prompts, tells the model, and continues. With `stream-json`, denials emit `permission_denied` events and appear in `permission_denials`. Agents miss their first error in 38.5 percent of cases[^headless][^hiddenfailures]. No documented main-session progress watchdog exists.
7. **Guardrails**. Deny rules match command text and miss alternate spellings. A PreToolUse hook fails open on timeout unless set to block[^hooks]. Sandboxing covers shell commands only, not file tools or hooks. Vendor data shows the auto-mode classifier misses 17 percent of overeager actions[^permissions][^sandbox][^automode].
8. **Review**. Self-correction without an outside signal can degrade answers[^huang]. In one coding study, self-review over five samples solved 34.8, 40.6, 43.0, 43.4, and 44.0 percent of issues[^wang]. Three public review loops failed to stop on their own. A fourth spent extra rounds on nits[^fullsend][^aiwatch][^agentinfra][^meridian]. ADR practice supersedes entries without setting a cap[^nygard].
9. **Telling people**. State the outcome first and keep errors whole[^army][^outputstyles]. Readability formulas make weak gates[^zheng]. On one benchmark, 75.8 percent of failed runs with an explicit status claim claimed success[^advani].
10. **Billing paths**. Setting an API key replaces subscription login and removes plan usage limits[^gateway]. It also disables Remote Control[^gatewayconnect]. Several routers failed to beat the best single model reliably[^routerbench]. Sweep effort on your current model before adding another[^costintel].

## Part 2: five tools and one entry point

The descriptions below refer to the versions in the October study.

- [agentik-session](tools/session.md) meters the transcript and prompts the session to write a charter at its checkpoint. A supervised launch can restart from that charter[^sessionreadme]. Its premise has directional support but no measured effect size. Its window table is cautious by design. Until 2026-10-14, its record listed a 60-second hook timeout, unconditional one-hour cache, and 0.1 cache read rate. Commit `2aa18b3` corrected the timeout to Claude Code's 600-second default without changing constants. Commit `b40baa8` fixed the cache terms and the 0.05 and 0.025 read rates[^sessionhead]. Those fixes update the record, not the evidence.
- [agentik-relay](tools/relay.md) runs overnight packet queues with one worktree and child per row. It enforces a deterministic gate, thirty stop reasons, two spend caps, and an external watchdog. Its record covers one owner's runs. It lacks a sandbox, and its record shows no stall yet[^relayreadme][^relaydesign][^relaycode].
- [agentik-decisions](tools/decisions.md) maintains one ledger per repository, capped at 25 active entries and 7 rendered into CLAUDE.md. It batches owner questions. Mechanics are documented; benefits are unmeasured[^decisionsreadme]. The caps come from the owner's 2026-09-25 rulings, with no outside source[^decisionsd17].
- [agentik-respeak](tools/respeak.md) splits agent shorthand from human prose, gates prose, and checks structure. An appended false paragraph still passes the verifier. Agent shorthand and readability grades are unmeasured[^respeakreadme]. Human-prose tooling rests on our use: one field test (n=1) and a run over about 2,000 files[^respeakreadme][^respeakchangelog].
- [agentik-agents](tools/agents.md) separates API, subscription, and local billing paths, routes by model name, and pools fan-out budgets. Local records cover one machine and one model family. No recorded run has hit the five-hour or weekly subscription limit[^agentsreadme].
- [agentik-commons](tools/index.md) supplies the shared CLI entry point and conventions after five tools diverged into five naming schemes[^commonsrecord].

## Part 3: the practice

The site groups twenty-six practices by question, each paired with its evidence and automating tool. Measured evidence backs three practices: start fresh from a short brief, fan out only decomposable work, and keep sign-off outside the reviewer. A fourth, verifying "done" claims against tool output, rests on a measured false-success rate.

By evidence level, the twenty-six practices split as follows:

- 13 have measured evidence, including those four.
- 12 have no measurement and cite documentation or reports.
- 1, session usage metering, rests on our use and conjecture.

Five practices include conjecture for part of their rationale. See [Practices](practices.md).

## From the journal

The [journal](journal/index.md) logs dated incidents, failures, and design changes:

- [The ledger that ran away](journal/posts/2026-10-10-the-ledger-that-ran-away.md) covers a legacy ledger with 401 entries by 2026-10-14 and the cap, sign-off bar, and priority tiers that followed[^record].
- [Restart, don't compact](journal/posts/2026-10-05-restart-dont-compact.md) describes writing a charter under 4 KB and starting a fresh session instead of summarizing.
- [A wake that cost a turn](journal/posts/2026-10-10-a-wake-that-cost-a-turn.md) notes one unmethodized count where 581 of 614 self-paced wakeups cost a turn[^s21].
- [The probe that stopped a night](journal/posts/2026-09-30-the-probe-that-stopped-a-night.md) traces how a review agent's hand-built binary halted an overnight run.
- [Agent shorthand and human prose](journal/posts/2026-08-31-two-lanes.md) covers governed shorthand for agents, gated prose for people, and one field test.
- [Living inside a usage window](journal/posts/2026-10-14-living-inside-a-usage-window.md) describes an advisory helper band for five-hour windows and a limit pause.

## Method and date

Two Claude Code cloud sessions with helper agents researched and wrote this site on 2026-10-14. The first wrote the field, tool, and practice pages. The second added the journal, structure, and visual design. Both worked from seven repositories at fixed commits and the sources on [sources](sources.md). Each session opened every source it cites. See [method](method.md) for limits: one owner, shared authorship of site and tools, volatile vendor facts, and no long-session Claude Code measurements.

## Sources

[^du]: Du et al., "Context Length Alone Hurts LLM Performance Despite Perfect Retrieval", October 2025, <https://arxiv.org/abs/2510.05381>.
[^ifscale]: Jaroslawicz et al., "How Many Instructions Can LLMs Follow at Once?", July 2025, <https://arxiv.org/abs/2507.11538>.
[^masking]: Lindenbauer et al., "The Complexity Trap: Simple Observation Masking Is as Efficient as LLM Summarization for Agent Context Management", August 2025, <https://arxiv.org/abs/2508.21433>.
[^factory]: Factory Research, "Evaluating Context Compression for AI Agents", 16 December 2025, <https://factory.com/news/evaluating-compression>.
[^cookbook]: Isabella He, Anthropic, "Context engineering: memory, compaction, and tool clearing", 20 March 2026, <https://platform.claude.com/cookbook/tool-use-context-engineering-context-engineering-tools>.
[^ctxwindow]: Anthropic, "Explore the context window", Claude Code documentation read 2026-10-14, <https://code.claude.com/docs/en/context-window>.
[^harnesses]: Justin Young, Anthropic, "Effective harnesses for long-running agents", 26 November 2025, <https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents>.
[^gloaguen]: Gloaguen et al., "Evaluating AGENTS.md: Are Repository-Level Context Files Helpful for Coding Agents?", February 2026, <https://arxiv.org/abs/2602.11988>.
[^mcmillan]: Damon McMillan, "Instruction Adherence in Coding Agent Configuration Files: A Factorial Study of Four File-Structure Variables", May 2026, <https://arxiv.org/abs/2605.10039>.
[^hooks]: Anthropic, "Hooks reference", Claude Code documentation read 2026-10-14, <https://code.claude.com/docs/en/hooks>.
[^caching]: Anthropic, "How Claude Code uses prompt caching", Claude Code documentation read 2026-10-14, <https://code.claude.com/docs/en/prompt-caching>.
[^agentloop]: Anthropic, "How the agent loop works", Claude Agent SDK documentation read 2026-10-14, <https://code.claude.com/docs/en/agent-sdk/agent-loop>.
[^kim]: Yubin Kim et al., "Towards a Science of Scaling Agent Systems", version 3, 8 April 2026 (first version December 2025), <https://arxiv.org/abs/2512.08296>.
[^multiagentblog]: Cara Phillips, Anthropic, "Building multi-agent systems: When and how to use them", 23 January 2026, <https://www.claude.com/blog/building-multi-agent-systems-when-and-how-to-use-them>.
[^headless]: Anthropic, "Run Claude Code programmatically", Claude Code documentation read 2026-10-14, <https://code.claude.com/docs/en/headless>.
[^hiddenfailures]: Rahman et al., "Locating Hidden Failures Makes Long-Horizon Agents More Reliable", 15 September 2026, <https://arxiv.org/abs/2609.17930>.
[^permissions]: Anthropic, "Configure permissions", Claude Code documentation read 2026-10-14, <https://code.claude.com/docs/en/permissions>.
[^sandbox]: Anthropic, "Configure the sandboxed Bash tool", Claude Code documentation read 2026-10-14, <https://code.claude.com/docs/en/sandboxing>.
[^automode]: Anthropic Engineering, "How we built Claude Code auto mode: a safer way to skip permissions", 25 March 2026, <https://www.anthropic.com/engineering/claude-code-auto-mode>.
[^huang]: Jie Huang et al., "Large Language Models Cannot Self-Correct Reasoning Yet", October 2023, <https://arxiv.org/abs/2310.01798>.
[^wang]: Ruoyu Wang et al., "SWE-Review: Closing the Loop on Issue Resolution with Agentic Code Review", July 2026, <https://arxiv.org/abs/2607.06065>.
[^nygard]: Michael Nygard, "Documenting Architecture Decisions", 15 November 2011, <https://www.cognitect.com/blog/2011/11/15/documenting-architecture-decisions>.
[^fullsend]: Issue reporter, "Review agent should detect non-converging review loops and suppress low-severity new findings", fullsend-ai/agents issue 1294, 15 September 2026, <https://github.com/fullsend-ai/agents/issues/1294>.
[^aiwatch]: Issue reporter, "Review loop keeps adopting agents' suggested rewrites", bentleypark/aiwatch issue 1298, 31 August 2026, <https://github.com/bentleypark/aiwatch/issues/1298>.
[^agentinfra]: Issue reporter, "Review loops never converge when the fix pass adds the text the reviewers read", daniel-ospina/agent-infra issue 1089, 15 September 2026, <https://github.com/daniel-ospina/agent-infra/issues/1089>.
[^meridian]: Pull request author, "Review loop passes on no blocking findings; nits no longer spend fix rounds", meridianlabs-ai/agents pull request 58, 4 September 2026, <https://github.com/meridianlabs-ai/agents/pull/58>.
[^outputstyles]: Anthropic, "Output styles", Claude Code documentation read 2026-10-14, <https://code.claude.com/docs/en/output-styles>.
[^army]: Department of the Army, "Army Regulation 25-50, Preparing and Managing Correspondence", 10 October 2020, <https://www.maine.gov/dvem/policies/documents/AR%2025-50%20(10%20October%202020).pdf>.
[^zheng]: Jiaping Zheng and Hong Yu, "Readability Formulas and User Perceptions of Electronic Health Records Difficulty: A Corpus Study", March 2017, <https://pmc.ncbi.nlm.nih.gov/articles/PMC5355629/>.
[^advani]: Advani, "From Confident Closing to Silent Failure: Characterizing False Success in LLM Agents", June 2026, <https://arxiv.org/abs/2606.09863>.
[^gateway]: Anthropic, "Other LLM gateways", Claude Code documentation read 2026-10-14, <https://code.claude.com/docs/en/llm-gateway>.
[^gatewayconnect]: Anthropic, "Connect Claude Code to an LLM gateway", Claude Code documentation read 2026-10-14, <https://code.claude.com/docs/en/llm-gateway-connect>.
[^routerbench]: Li et al., "LLMRouterBench", January 2026, <https://arxiv.org/abs/2601.07206>.
[^costintel]: Anthropic, "Optimizing for cost and intelligence: multi-model strategies", documentation read 2026-10-14, <https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence>.
[^sessionreadme]: agentik-dev/agentik-session, "README.md", commit e8477a7, <https://github.com/agentik-dev/agentik-session/blob/e8477a7/README.md>.
[^sessionhead]: agentik-dev/agentik-session, "design/review-r6.md", "NICE_TO_HAVE.md" and "claude_session/profiles.yaml". Commits 2aa18b3 and b40baa8 at e8477a7, <https://github.com/agentik-dev/agentik-session/tree/e8477a7>.
[^relayreadme]: agentik-dev/agentik-relay, "README.md", commit a326550, <https://github.com/agentik-dev/agentik-relay/blob/a326550/README.md>.
[^relaydesign]: agentik-dev/agentik-relay, "design/relay-r1.md", commit a326550, <https://github.com/agentik-dev/agentik-relay/blob/a326550/design/relay-r1.md>.
[^relaycode]: agentik-dev/agentik-relay, "internal/relay/types.go", stop reasons, commit a326550, <https://github.com/agentik-dev/agentik-relay/blob/a326550/internal/relay/types.go>.
[^decisionsreadme]: agentik-dev/agentik-decisions, "README.md", commit 569a120, <https://github.com/agentik-dev/agentik-decisions/blob/569a120/README.md>.
[^decisionsd17]: agentik-dev/agentik-decisions, "design/d17-four-verbs.md", commit ba78699 at 569a120, <https://github.com/agentik-dev/agentik-decisions/blob/569a120/design/d17-four-verbs.md>.
[^respeakreadme]: agentik-dev/agentik-respeak, "README.md", commit c83e9b8, <https://github.com/agentik-dev/agentik-respeak/blob/c83e9b8/README.md>.
[^respeakchangelog]: agentik-dev/agentik-respeak, "CHANGELOG.md", commit c83e9b8, <https://github.com/agentik-dev/agentik-respeak/blob/c83e9b8/CHANGELOG.md>.
[^agentsreadme]: agentik-dev/agentik-agents, "README.md", commit 78ce312, <https://github.com/agentik-dev/agentik-agents/blob/78ce312/README.md>.
[^commonsrecord]: agentik-dev/agentik-commons, "design/agentik-r1.md", commit e456f4b, <https://github.com/agentik-dev/agentik-commons/blob/e456f4b/design/agentik-r1.md>.
[^record]: agentik-dev/agentik-site, "history/sessions/PROMPT-2026-10-14-cloud-site.md", "The owner's record", commit 576aaa1, <https://github.com/agentik-dev/agentik-site/blob/576aaa1/history/sessions/PROMPT-2026-10-14-cloud-site.md>.
[^s21]: agentik-dev/agentik-session, "design/packets/s21-priority-default.md", commit 89c69a8, <https://github.com/agentik-dev/agentik-session/blob/89c69a8/design/packets/s21-priority-default.md>.
[^reason]: James Reason, "Human error: models and management", BMJ 320(7237):768-770, 18 March 2000, <https://pmc.ncbi.nlm.nih.gov/articles/PMC1117770/>.
