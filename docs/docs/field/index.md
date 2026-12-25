# The field

Part 1 answers ten questions about long and unattended Claude Code sessions and what the evidence supports. Measured studies settle the direction on three topics: context length, multi-agent fan-out, and review loops. A fourth, false success claims, has one measured rate from one benchmark[^levy][^kim][^huang][^advani].

The other six rely on dated vendor documentation and named practitioner reports. No source found measures a Claude Code session as context fills, beyond one adherence study's per-function drop. None compares compaction against a written-handoff restart. See [method](../method.md) for what was searched.

<ul class="ev-legend" aria-label="Evidence levels">
<li><span class="ev ev-measured">measured</span></li>
<li><span class="ev ev-documented">documented</span></li>
<li><span class="ev ev-reported">reported</span></li>
<li><span class="ev ev-our-use">our use</span></li>
<li><span class="ev ev-conjecture">conjecture</span></li>
</ul>

The five evidence levels are defined in [method](../method.md#the-evidence-levels).

## The questions and the chapters

| Question | Chapter | Strongest evidence |
|---|---|---|
| 1. How behaviour changes as context grows | [Length and compaction](length-and-compaction.md) | Measured across models: length alone lowers accuracy[^levy] |
| 2. Compaction, summaries or a restart | [Length and compaction](length-and-compaction.md) | Measured on compressors; documented for Claude Code; no restart comparison[^factory] |
| 3. Memory and the always-loaded context | [Memory](memory.md) | Measured: a context file costs about 20 percent more without raising success,[^gloaguen] and file length from 25 to 500 lines had no detectable effect on compliance with one rule[^mcmillan] |
| 4. Budgets and pacing | [Budgets, pacing and billing paths](budgets-and-lanes.md) | Documented, as of October 2026, with two practitioners' cost records[^caching] |
| 5. Many agents | [Many agents](many-agents.md) | Measured: +80.8 percent on decomposable work, -70 on sequential[^kim] |
| 6. Unattended runs | [Unattended runs and guardrails](unattended-and-guardrails.md) | Documented; measured on other harnesses[^headless] |
| 7. Guardrails | [Unattended runs and guardrails](unattended-and-guardrails.md) | Documented; vendor-measured classifier rates[^automode] |
| 8. Review that ends | [Review that ends](review.md) | Measured: self-correction without an outside signal can make answers worse[^huang] |
| 9. Telling people what happened | [Telling people what happened](telling-people.md) | Measured: 75.8 percent of failed runs with an explicit status claim claimed success on one benchmark[^advani] |
| 10. Billing paths | [Budgets, pacing and billing paths](budgets-and-lanes.md) | Measured: coding benchmarks with cost per problem; router studies do not test coding agents[^routellm] |

## How to read the evidence levels

Every contested claim has one of five labels. **Measured** means a study or benchmark with a readable method. **Documented** means vendor documentation or a changelog says so, with the read date noted. **Reported** means a named practitioner write-up or a vendor post without a stated sample. **Our use** means the agentik repositories' own records, cited by repo and commit. **Conjecture** means reasoned but untested, with a test described.

Two cautions apply across Part 1. First, the newest Claude models in length studies are Opus 4 and Sonnet 4[^chroma][^ifscale]. No independent study measures Claude 5.x at length. One adherence study tested Sonnet 4.6, Opus 4.6, and Opus 4.7 on a single rule[^mcmillan]. Second, every vendor fact reflects October 2026. Timeouts and hook semantics changed the month before writing[^changelog]. One user report shows the cache lifetime changed earlier that year[^issue46829].

## Sources

[^levy]: Mosh Levy, Alon Jacoby and Yoav Goldberg, "Same Task, More Tokens: the Impact of Input Length on the Reasoning Performance of Large Language Models", February 2024, <https://arxiv.org/abs/2402.14848>.
[^huang]: Jie Huang et al., "Large Language Models Cannot Self-Correct Reasoning Yet", October 2023, <https://arxiv.org/abs/2310.01798>.
[^kim]: Yubin Kim et al., "Towards a Science of Scaling Agent Systems", version 3, 8 April 2026 (first version December 2025), <https://arxiv.org/abs/2512.08296>.
[^factory]: Factory Research, "Evaluating Context Compression for AI Agents", 16 December 2025, <https://factory.com/news/evaluating-compression>.
[^gloaguen]: Gloaguen et al., "Evaluating AGENTS.md: Are Repository-Level Context Files Helpful for Coding Agents?", February 2026, <https://arxiv.org/abs/2602.11988>.
[^mcmillan]: Damon McMillan, "Instruction Adherence in Coding Agent Configuration Files: A Factorial Study of Four File-Structure Variables", May 2026, <https://arxiv.org/abs/2605.10039>.
[^chroma]: Kelly Hong, Anton Troynikov and Jeff Huber, Chroma Research, "Context Rot: How Increasing Input Tokens Impacts LLM Performance", July 2025, <https://www.trychroma.com/research/context-rot>.
[^ifscale]: Jaroslawicz et al., "How Many Instructions Can LLMs Follow at Once?", July 2025, <https://arxiv.org/abs/2507.11538>.
[^issue46829]: Issue reporter, "Cache TTL silently regressed from 1h to 5m around early March 2026, causing quota and cost inflation", anthropics/claude-code issue 46829, 12 April 2026, <https://github.com/anthropics/claude-code/issues/46829>.
[^caching]: Anthropic, "How Claude Code uses prompt caching", Claude Code documentation read 2026-10-14, <https://code.claude.com/docs/en/prompt-caching>.
[^headless]: Anthropic, "Run Claude Code programmatically", Claude Code documentation read 2026-10-14, <https://code.claude.com/docs/en/headless>.
[^automode]: Anthropic Engineering, "How we built Claude Code auto mode: a safer way to skip permissions", 25 March 2026, <https://www.anthropic.com/engineering/claude-code-auto-mode>.
[^advani]: Advani, "From Confident Closing to Silent Failure: Characterizing False Success in LLM Agents", June 2026, <https://arxiv.org/abs/2606.09863>.
[^routellm]: Isaac Ong et al., "RouteLLM: Learning to Route LLMs with Preference Data", June 2024, <https://arxiv.org/abs/2406.18665>.
[^changelog]: Anthropic, "Claude Code changelog", documentation page read 2026-10-14, entries to 9 October 2026, <https://code.claude.com/docs/en/changelog>.
