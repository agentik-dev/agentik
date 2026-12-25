# Method

Claude Code cloud sessions and helper agents researched and wrote this site from two written briefs. Pages cite only sources a session opened, and contested claims include an evidence level. A helper agent verifies every claim against its source, and `make check` runs six site checks[^brief][^sitebrief][^check]. Because this site and the tools share one owner, this page documents the resulting limits.

## The rules both briefs set

Two work passes built this site, each governed by one brief and one charter. Each pass spanned multiple Claude Code cloud sessions. Each session stopped at a `RESPAWN:` marker in its charter (see [respawn](glossary.md#respawn)), and the next session resumed from that charter[^log][^sitecharter]. Both briefs set these rules:

- Pages cite only opened sources, logged as notes under `research/sources/`[^brief].
- Volatile vendor facts include dates, and contested claims include an evidence level[^brief].
- Helper agents run surveys, claim checks, and editorial passes. At most four helpers run at once, and the main session reads reports rather than full transcripts[^brief][^sitebrief].
- Each new or rewritten page goes through a refute round. A refuter checks every claim against its cited source and flags unsupported, overstated, stale, or leaking lines. The main session fixes every unsupported or leaking line, up to two rounds per page[^brief][^sitebrief].
- Each phase ends with a commit, a push, and an updated charter under 4 KB. At roughly 60 percent context, the session finishes its current step, writes a `RESPAWN:` next step, and exits. A fresh session resumes from the brief and charter[^brief][^sitebrief].

Those are the brief rules. The sections below compare each brief's phases with what charters and commit logs show ran.

## The evidence levels

The research brief defines five levels in "Evidence levels" (lines 87 to 95)[^brief]. The site brief keeps those same five (lines 20 and 50)[^sitebrief]. This site widens only one level: reported. Each item below states the brief's rule and any addition.

- **Measured**. A study or benchmark with a readable method. When a vendor ran the study on its own product, the text notes that.
- **Documented**. Vendor documentation or changelog, dated. Footnotes record the read date because vendor pages change without notice.
- **Reported**. The brief defines this as "A named practitioner's write-up". This site also includes issue reports and vendor posts without stated samples[^brief].
- **Our use**. The agentik repositories' own records: incidents, log lines, and tests, cited by repo, path, and commit. The site brief places private-repo owner records at this level[^sitebrief].
- **Conjecture**. Reasoned but untested. The brief advises rare use and naming what would test it. This site applies it to unmeasured owner rules and extrapolations.

## The checks

`make check` runs six checks: `scripts/check`, respeak's style gate on `docs/` and README, commons hygiene, strict MkDocs build, axe accessibility in light and dark, and link checking[^check]. The seed ran the first four; phase 0 of the site pass added accessibility and links (`11ffca6`)[^check][^log]. Axe fails on serious or critical violations, and link checks fail on broken internal links[^check].

`scripts/check` requires every page in `mkdocs.yml` nav while keeping journal posts out of nav. Posts require front matter with a date and an allowed category. Every footnote must be defined and cited under `## Sources` with a URL. The check rejects draft markers and private paths or addresses, validates source-note front matter, and caps the newest charter at 4 KB[^check].

## The limits

- **One owner**. One person wrote and used every tool before this site existed. The profile calls the tools early and built for one author's daily use; the brief calls them young[^profile][^brief]. No source found measures whether any tool beats the alternative it replaced.
- **Shared authorship**. The brief requires naming every limit, and each tool page lists failures and open gaps. Even so, the tools' author commissioned this research, so weigh that bias[^brief].
- **Private repositories**. The journal draws some facts from private repositories that readers cannot inspect. The site brief records them under generic names in "The owner's record" at the our-use level[^sitebrief].
- **Volatile vendor facts**. Timeouts and hook semantics changed the month before writing[^changelog]. One user report shows cache lifetime regressed earlier in 2026[^issue46829]. Vendor facts reflect October 2026, citing the pages read.
- **No long-session Claude Code measurements**. Length studies use benchmarks, and their newest Claude models are Opus 4 and Sonnet 4[^chroma][^ifscale]. No source found compares compaction with a written-handoff restart.
- **Unopened pages**. The brief forbids citing unopened pages[^brief]. Grepping research notes at `2c11bbd` for unopened-page markers and HTTP 4xx statuses matches 32 notes. One match is a tool's own HTTP 404, leaving 31 notes[^notes]. Nine notes record failed fetches. Five returned HTTP 403: ISO 24495-1's catalogue page, Kincaid's 1975 PDF, Reading Rockets, the Joint Commission list, and a dissertation record. One 2017 fact-check page returned HTTP 402, and an arXiv HTML page returned 404. Parnin's interruption paper required login, and Anthropic's April 2025 best-practices post redirected to current docs. Each of those nine notes records what was read instead or left unverified. Another 22 notes skipped linked pages, full papers behind abstracts, or remaining folders by choice. For Replit's July 2025 incident, a news report was opened rather than a vendor post-mortem. Because phrasing varies (e.g. "the full paper was not read"), 31 is a lower bound[^notes].
- **Duplicate notes**. Parallel helpers sometimes opened the same page and wrote separate notes. The sources page lists one entry per URL[^charter].
- **Private names**. The brief warns that source repositories may mention a private product or household. Sessions describe them generically, and the owner runs a private-term scan before publishing[^brief].

## The research pass

The research pass surveyed the field and tools, wrote twenty cited pages, and merged in pull request #1[^sitebrief][^log]. Its brief is `PROMPT-2026-10-13-cloud-research.md`. Two commits seeded the repository on 2026-10-13: `9663532` added respeak config, and `4703b79` added the brief, charter, agents, checks, and initial page. The phases ran on 2026-10-14[^charter][^log].

| Phase | The brief sets | The record shows |
|---|---|---|
| 0. Setup | `make setup` links the sources; `make check` passes on the seed; each source's commit is recorded | All seven sources linked and `make check` passing on the seed, at agentik-commons e456f4b, agentik-relay a326550, agentik-session e7f0723, agentik-decisions 80d59eb, agentik-respeak 319f060, agentik-agents 78ce312 and the organization profile 6476f3a[^charter] |
| 1. Internal survey | A synthesis per tool in `research/synthesis/tools-<tool>.md`; a researcher helper can take each repository | Six `tools-*.md` syntheses. The charter counts 115 repository source notes; 372539c, the first commit that holds them, has 108[^charter][^log] |
| 2. External survey | A researcher helper per part 1 question writes source notes; then a synthesis per question | `field-1.md` to `field-10.md`. The charter's 402 notes match every note at 372539c, the phase 1 notes included: 108 on a repository and 294 on a web page. Duplicate notes from parallel helpers are kept[^charter][^log] |
| 3. Outline | `research/OUTLINE.md`: each page's claims with their sources and levels | The outline, every page's claims with slugs and levels[^charter] |
| 4. Draft | Each page in `docs/`, written from the outline | All 20 pages in the nav and draft pull request #1 open. No commit holds phases 1 to 4 alone: their files first appear in 372539c, a commit of 461 files titled for the first refute fix[^charter][^log] |
| 5. Refute | A refuter helper per page; fix every unsupported or leaking line; at most two rounds per page | Round 1: the charter records all 20 pages refuted and all 20 failed on first read. Six refute commits, 372539c to 3ea8756, name 8 pages in their titles. Round 2 ran after the edit: 13 commits, 721b60c to 7ce0144, each changing 1 to 8 pages[^charter][^log] |
| 6. Edit | An editor helper per page runs respeak's editorial pass; it keeps the meaning, and `make style` passes | 13 edit commits, 36faf3d to ed586db, between the two refute rounds. The generated sources page skips the editor[^charter][^log] |
| 7. Finish | `make check` passes; rewrite `README.md`; mark the pull request ready with a bluf summary | `make check` passing, the README re-read with two layout rows added, and pull request #1 marked ready (983d5b3), then merged (31a0a29)[^charter][^log] |

That pass stopped at a respawn point after round 1, near 63 percent context (`3ea8756`). At least one later session finished the remaining phases. It started by writing fix prompts for the six tool repositories into `research/prompts/` (`b9cd496`)[^charter][^log].

## The site pass

The site pass added the visual design, journal, and page structure[^sitecharter]. Its brief is `PROMPT-2026-10-14-cloud-site.md`. Commit `576aaa1` added it on 2026-10-14 with the vendored glass CSS bundle and critic agent. The work lives on draft pull request #2[^sitecharter][^log].

| Phase | The brief sets | The record shows, as of 2026-10-14 |
|---|---|---|
| 0. Setup | `make setup`; `make check` passes on `main`; npm version locks; `shots`, `a11y` and `links` targets, with `a11y` and `links` added to `make check`; Inter's licence | Done (11ffca6)[^sitecharter][^log] |
| 1. The skin and the frame | The layers, the skin, the overrides, the home page template, the nav, the favicon and the social cards, checked in screenshots | The glass frame and the agentik skin, with the journal's `blog` and `rss` plugins and its feed link in `mkdocs.yml` (8f77e45); the CI packages for the new checks and the RSS plugin's package (b2845c8)[^sitecharter][^log] |
| 2. The journal | The blog plugin, the RSS feed and six entries, each drafted in `research/synthesis/` first | Six entries, their outlines in `research/synthesis/journal-*.md`, and back-links from the field and tool pages (fd9b1c9). The blog plugin and the feed merged in phase 1[^sitecharter][^log] |
| 3. The shape | Rewrite the home page, the summary and the six tool pages: the tool pages in the story shape, the home page and the summary bluf; restyle the field pages and practices with no claim changed | The six tool pages in the story shape, the home page and the summary in bluf, and evidence pills, a legend and limits cards on the field pages and practices (48acc27)[^sitecharter][^log] |
| 4. The sources browse | A JSON list from `scripts/sources-page` and a faceted browse page | `scripts/sources-page` writes `docs/assets/data/sources.json` for the browse (48acc27)[^sitecharter][^log] |
| 5. Refute | A refuter on every new or rewritten page; at most two rounds; fix every unsupported or leaking line | Round 1 ran on every page. The decisions page and the journal index passed on first read; the decisions page was still revised for lines stale at its repository's new head (e858185). Every other page failed and was fixed: the six journal entries, the tools index and the session page (2debfd5 to 7676b3e); after updating commit locks (b33bd13), the relay, respeak and agents pages (bdc3bd1, 0a850b8, 2e9e2e8); then the home page, the summary, this page and the sources page with its generator (ae9529b, 4758fed, d9c28d9, 0b88431). Round 2, the last, ran on every page that failed round 1 (15 commits, 31b5b70 to d774f96), and a sweep left no footnote citing a commit no note read (770a2fd, 43b5d40)[^sitecharter][^log] |
| 6. Polish | `make shots`; a critic on each group of pages, at most two rounds; then the editor on every new or rewritten page; `make style` passes | Two critic rounds on five groups of pages, each round's findings fixed (d5aea8e and 7c519a1; de05614 and 5c75210), and the editor on the 16 new or rewritten pages; `make style` passes. See [Status](#status)[^log][^critics] |
| 7. Publish | The Pages workflow; `make check` passes; rewrite `README.md`; mark the pull request ready with a bluf summary and three screenshots | The workflow and the README merged early (2e11630), and the README was brought current in 5c75210; [Status](#status) gives the rest[^log] |

On 2026-10-14, source repositories merged fixes for findings this site raised. Commit `b33bd13` locked the site to each repository's head commit that day. Those commits are agentik-commons `588530f`, agentik-relay `405d1e0`, agentik-session `e8477a7`, agentik-decisions `569a120`, agentik-respeak `c83e9b8`, agentik-agents `f986500`, and `.github` `8a0a188`. From then on, the site restates stale lines from those heads[^sitecharter]. Refuter reports go to a fixer helper with a brief holding the commit lock and verdict rules[^sitecharter].

The site pass paused at a respawn point during round 1 (`7676b3e`). Its charter calls the resumed run session 2[^log][^sitecharter].

## Status

This section reflects commit `5c75210` on 2026-10-14[^log].

- **Refute**. Round 1 ran on every new or rewritten page, and round 2 covered every round-1 failure. A final sweep aligned every footnote with a note that read its cited commit[^log].
- **Polish**. Critic round 1 failed all five page groups: home and summary, journal, field, tools, and reference. Commits `d5aea8e` and `7c519a1` fixed those findings. Round 2 passed home, summary, and journal, and failed field, tools, and reference. Commits `de05614` and `5c75210` fixed those issues with no third round, since the brief caps critic rounds at two. The editor ran on all 16 new or rewritten pages in separate commits[^log][^critics].
- **Publish**. `make check` passed at `5c75210`: structure, respeak style gate, hygiene, strict MkDocs build, axe, and internal links. After that commit, the pull request is marked ready for owner review, Pages activation, and publication[^log].
- **Left open**. `NICE_TO_HAVE.md` lists deferred items, including a second human example for decisions and glass CSS bundle defects[^log].

## Sources

[^brief]: agentik-dev/agentik-site, "history/sessions/PROMPT-2026-10-13-cloud-research.md", research brief, commit b33bd13, <https://github.com/agentik-dev/agentik-site/blob/b33bd13/history/sessions/PROMPT-2026-10-13-cloud-research.md>.
[^sitebrief]: agentik-dev/agentik-site, "history/sessions/PROMPT-2026-10-14-cloud-site.md", site brief, commit b33bd13, <https://github.com/agentik-dev/agentik-site/blob/b33bd13/history/sessions/PROMPT-2026-10-14-cloud-site.md>.
[^charter]: agentik-dev/agentik-site, "history/sittings/2026-10-13-1-research.md", research charter, commit b33bd13, <https://github.com/agentik-dev/agentik-site/blob/b33bd13/history/sittings/2026-10-13-1-research.md>.
[^sitecharter]: agentik-dev/agentik-site, "history/sittings/2026-10-14-1-research.md", site charter, commit 0b9f4c7, <https://github.com/agentik-dev/agentik-site/blob/0b9f4c7/history/sittings/2026-10-14-1-research.md>.
[^log]: agentik-dev/agentik-site, commit history from 9663532 to 5c75210, read 2026-10-14, <https://github.com/agentik-dev/agentik-site/commits/5c75210>.
[^critics]: agentik-dev/agentik-site, "research/synthesis/critic-round-1.md" and "research/synthesis/critic-round-2.md", commit 5c75210, <https://github.com/agentik-dev/agentik-site/tree/5c75210/research/synthesis>.
[^profile]: agentik-dev, ".github/profile/README.md", commit 8a0a188, <https://github.com/agentik-dev/.github/blob/8a0a188/profile/README.md>.
[^changelog]: Anthropic, "Claude Code changelog", documentation read 2026-10-14, <https://code.claude.com/docs/en/changelog>.
[^issue46829]: Issue reporter, "Cache TTL silently regressed from 1h to 5m around early March 2026, causing quota and cost inflation", anthropics/claude-code issue 46829, 12 April 2026, <https://github.com/anthropics/claude-code/issues/46829>.
[^chroma]: Kelly Hong, Anton Troynikov and Jeff Huber, Chroma Research, "Context Rot: How Increasing Input Tokens Impacts LLM Performance", July 2025, <https://www.trychroma.com/research/context-rot>.
[^ifscale]: Jaroslawicz et al., "How Many Instructions Can LLMs Follow at Once?", July 2025, <https://arxiv.org/abs/2507.11538>.
[^notes]: agentik-dev/agentik-site, "research/sources/", research source notes, commit 2c11bbd, <https://github.com/agentik-dev/agentik-site/tree/2c11bbd/research/sources>.
[^check]: agentik-dev/agentik-site, "scripts/check" and "Makefile", commit b33bd13, <https://github.com/agentik-dev/agentik-site/blob/b33bd13/scripts/check>.
