# agentik-site

A public research site on long-running and multi-agent Claude Code work, and on why the agentik tools exist. Once GitHub Pages is enabled, it lives at <https://agentik-dev.github.io/agentik-site/>.

The site answers three questions. First, what fails when Claude Code runs for hours, days, or unattended, and what evidence says helps. Second, why each agentik tool exists: its problem, human example, design, evidence, and open gaps. Third, which practices follow, each tied to evidence and any automating tool. A dated journal records what we tried, what worked, what failed, and what changed.

Every claim includes a footnote to a source opened when its page was written. Contested claims include an evidence level: measured, documented, reported, our use, or conjecture. Vendor facts are dated. The tools are young and used by one owner, and the site states so.

## Build

```sh
make venv    # once, with pyenv: the virtualenv .python-version names, with requirements.txt
make setup   # .sources/: the agentik-dev repos, read-only; the Python and npm packages
make check   # structure, the Makefile's path tests, respeak's style gate, the hygiene scan, mkdocs --strict, a11y, links
make serve   # http://127.0.0.1:8000
make shots   # every page at 390, 768, 1280 and 1680 px, light and dark, into .cache/shots/
```

`make setup` links each agentik-dev component listed in `components.tsv` under `.sources/`. It links local checkouts or shallow-clones remaining repos from GitHub, then installs packages from `requirements.txt` and `package.json`.

Where pyenv is installed, `make venv` creates the `agentik-site` virtualenv on Python 3.12.7 and installs Python packages. `make setup` runs it, and all targets use that Python. Elsewhere targets use `python3`, and `PY=<path>` overrides either.

The `a11y`, `links`, and `shots` targets need Playwright Chromium. Run `npx playwright install chromium`, or set `CHROMIUM=<path>` to an existing binary.

`make check` runs the style gate and hygiene scan from this repository's respeak and commons folders (or `.sources/` when standalone). It must pass before pushing, and the pull request workflow runs it.

`.github/workflows/pages.yml` builds with `mkdocs build --strict` and deploys via `actions/deploy-pages` on every push to `main`.

## Layout

| Path | What it holds |
|---|---|
| `docs/` | The site: `index.md`, `summary.md`, `field/` (part 1), `tools/` (part 2), `practices.md` (part 3), `journal/` (the dated entries), `method.md`, `glossary.md`, `sources.md` |
| `docs/assets/glass/` | The vendored glass CSS bundle (`glass.css`, `glass-browse.js`, `glass-cards.js`, the Inter fonts) and the agentik skin in `skins/agentik.css` |
| `docs/assets/stylesheets/`, `docs/assets/javascripts/` | The site's own components and its config script, which registers the sources browse |
| `overrides/` | The home page, 404 and blog templates, the newest-entries partial, the social card layout, and two MkDocs hooks: one numbers footnotes in reading order, one gives glossary terms their links |
| `research/sources/` | One note per source: what was opened, when, and what it says |
| `research/synthesis/` | The internal survey per tool, external survey per question, journal outlines, fixer briefs, and critic reports |
| `research/OUTLINE.md` | Each page's claims in order, with sources and evidence levels, from the research pass |
| `research/prompts/` | One prompt per agentik repository, listing numbers and claims the survey found wrong or unsourced |
| `research/screenshots/` | The screenshots each pull request shows |
| `history/` | The briefs and session charters |
| `scripts/` | `sources` (links the source repos), `check` (the structural checks), `sources-page` (writes `docs/sources.md` and `docs/assets/data/sources.json` from the notes; regenerate them, never edit them by hand), and the shots, a11y and links checks |
| `.claude/` | The four helper agents and respeak's project configuration |

## Licences

The site's text and code are MIT, matching the other agentik-dev repositories; see `LICENSE`. The Inter typeface in `docs/assets/glass/fonts/` uses the SIL Open Font License 1.1; see `docs/assets/glass/fonts/OFL.txt`. The glass CSS bundle is vendored from the owner's glass design system, version 2.1.0. The agentik icon comes from [agentik-dev/.github](https://github.com/agentik-dev/.github).
