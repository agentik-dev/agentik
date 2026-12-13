---
name: check
description: Run the suite's own checkers over a repo's agent files (CLAUDE.md, skills, ledgers, records) and read one report, before a commit or when a session's instructions grow.
allowed-tools: Bash(*/bin/agentik-consult check*)
---

Run `${CLAUDE_PLUGIN_ROOT}/bin/agentik-consult check [PATH...]`; PATH is `.` by default, and a
folder of checkouts is read one checkout at a time. It writes nothing and starts no model.

How to read the report:

- Each repo with a row that is not ok gets its path as a heading, then one row a line: the
  checker and the file, then the checker's own line, whole.
- `fail` is the owning checker's finding; mend the file as that line says, never the checker.
- `warn` is what a checker printed while passing; `note` is worth a look and asks nothing
  (an audit mark, a design record no checker reads yet, or a suite tool whose verbs could
  not be read).
- Rows of the checker `consult` are this tool's own rules over the files a host loads: an
  `AGENTS.md` over 3,000 B is a `fail`; a code span naming a path or an `agentik` verb that
  does not resolve is a `warn` (a made-up example in a public repo can be one; judge it).
- `unknown` is a checker that gave no verdict: its command is absent (the row names the
  install line), its exit is outside its table, it ran past its wall, or its JSON did not
  parse. It is never a pass.
- The last line of each repo counts its files by kind, the bytes and estimated tokens
  (bytes / 4) of the files a host loads, the checkers run and the rows by status. A detail
  is cut at 300 characters; `--json` keeps it whole.

Exit 0: no fail and no unknown; 1: a fail; 3: an unknown and no fail; 2: a PATH in no repo.
`--json` prints one agentik.doctor/1 object with every row and every file and keeps the exit.
