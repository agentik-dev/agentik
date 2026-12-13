---
status: current
updated: 2026-12-09
audience: agent
---
# agentik-decisions: agent contract

The plugin `decisions@agentik` and its stdlib Python tool, run as `agentik decisions`: one `DECISIONS.md` per repo, served by six verbs plus doctor.

- **This repo's own ledger is format 2.** A rule is a statement `N.K` of an ADR in `decisions/`; `DECISIONS.md` and the block below are generated from them and `decisions/log.jsonl`. Read with `agentik decisions show N`, `find WORD` or `log N`. Change with `propose`, `accept N --preview`, then the owner's yes; steps in the `decisions:instruct` skill.
- **Read first:** `README.md`; `design/d44-*.md` by sections (format 2); `design/d18-one-flow.md` (format 1). The charter, packets and backlog are outside this repo: `agentik session charter show`.
- **Run and test:** the pyenv venv `agentik-decisions` (3.12.7), `unittest`; `PYTHONPATH=plugin/lib python -m decisions` runs the checkout's tool; `make check` runs every check.
- **Rendered; edit the source:** `README.md` from `design/readme/source.md` (`make readme`); `plugin/respeak-include.md` from respeak; `scripts/{agentik,hygiene,bounded}` from agentik-commons.
- **Authority:** the suite's ledger, entries 6 to 9; then this repo's ADRs.

@plugin/respeak-include.md

<!-- BEGIN GENERATED: decisions -->
Generated from `decisions/` by `agentik decisions render`; change a rule with `agentik decisions propose`, never by editing this block or `DECISIONS.md`.

The ADRs in force, one line each; `agentik decisions show N` reads one.

- 1 A format-2 ledger is a generated live view (Ledger format)
- 2 What accept refuses (Acceptance)
- 4 The tool reads acceptance tests and never runs them (Acceptance tests)
- 5 A pick of the first option accepts its draft (Questions)
- 6 A preference guides a design and binds nothing (Preferences)
- 7 The lint proves each ADR against the digest in force (Lint)
- 9 Format 1 changes for a bug fix or a prose import (Ledger format)
<!-- END GENERATED: decisions -->
