## Layout

```
.hygiene-allow             the names scripts/hygiene permits, per path
.python-version            the pyenv virtualenv the checks run under (3.12)
CLAUDE.md                  how a session in this repo works and checks
Makefile                   make check, make readme, make doctor, make venv, make install
assets/icon.svg            the project icon
plugin/                    the plugin, self-contained: what an install copies
plugin/skills/decisions/   the skill that consults and drafts
plugin/skills/ask/         the skill that asks the owner: /decisions:ask
plugin/skills/instruct/    the lane for a change of instruction text
plugin/commands/           show, find, new, answer, render, backlog, expire, analyze, audit
plugin/respeak-include.md  respeak's include file: how to write here; CLAUDE.md imports it
src/decisions.py           the runner
plugin/lib/decisions/     the package, each module under a thousand lines
design/                    the current design, its packet and this README's source
scripts/                   readme-render, hygiene, doclint, bounded, the agentik door
tests/                     unittest suites and the sample ledger
history/                   the old designs and packets, and one charter per session
```

`make readme` renders this README from `design/readme/source.md` in technical mode; `make check` refuses a README older than its source.

## License

[MIT](/LICENSE); LICENSE holds the copyright line.
