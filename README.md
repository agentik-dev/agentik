# agentik

The agentik suite in one repository: the tools, their shared packages and the site.
It is being assembled: each former repository is imported whole, history included, by
`scripts/import`, and `import.lock` records the source commit and tree of each import.

Layout:
- `plugins/<name>/`: the tools (session, relay, decisions, spec, agents, consult, observer, harness, respeak)
- `packages/commons/` and `packages/agentik_runner/`: the shared packages
- `docs/`: the site
