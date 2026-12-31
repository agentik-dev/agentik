# Messages

This catalogue is the tool's own, not a vendored copy: scripts/sync wrote it once and never writes it again. Each message the tool prints through term is one item here, by its id (GUIDE section 10).

- `err.next`: next: `{command}`
- `usage.none`: agentik-consult: name a verb; agentik consult --help lists them
- `usage.verb`: agentik-consult: no verb '{word}'; agentik consult --help lists the verbs
- `usage.verb_shape`: agentik-consult: no verb by that name; agentik consult --help lists the verbs
- `usage.option`: agentik-consult: {verb} takes no option '{word}'; agentik consult {verb} --help
- `usage.option_shape`: agentik-consult: {verb} takes no such option; agentik consult {verb} --help
- `usage.describe`: agentik-consult: describe takes `describe --json` alone
- `usage.prefix`: agentik-consult: install-cli --prefix wants a folder
- `usage.help`: agentik-consult: help takes at most one verb; agentik consult --help
- `usage.top_option`: agentik-consult: no option '{word}' here; agentik consult --help
- `usage.top_option_shape`: agentik-consult: no such option here; agentik consult --help
- `usage.check_path`: agentik-consult: check: {path} is in no git repository and holds no checkout; nothing was run
- `usage.version`: agentik-consult: version takes no word; agentik consult --help
- `check.repo`: {path}
- `check.count`: {path}: {files} files ({kinds}); {checkers} checkers run; {rows}
- `check.machine`: this machine, once a run
- `usage.out`: agentik-consult: review --out wants a folder
- `usage.review_person`: agentik-consult: review starts only on a person's command: run it from a terminal, or add --yes; nothing was run
- `usage.review_path`: agentik-consult: review: {path} is in no git repository and holds no checkout; nothing was run
- `usage.review_kind`: agentik-consult: review: {path} is a file of kind {kind}; review reads claude-md, agents-md, skill and agent files, a format-2 ledger and the top's SPEC.md, of the kind spec; nothing was run
- `usage.review_ledger_format`: agentik-consult: review: {path} is a format-{format} ledger, and review reads a format-2 one; `{migrate}` shows the move; nothing was run
- `usage.review_ledger_no_folder`: agentik-consult: review: {path} says format 2 but has no {folder}/ folder; nothing was run
- `usage.review_ledger_part`: agentik-consult: review: {path} is part of a ledger, which review reads through its top file: name {ledger}; nothing was run
- `usage.review_many`: agentik-consult: review: {count} files, over the {most} one run takes; name the files to review; nothing was run
- `usage.review_out`: agentik-consult: review: the output folder {path} is inside the repo under review {repo}; name one outside it with --out; nothing was run
- `usage.review_out_file`: agentik-consult: review: the output folder {path} is a file; nothing was run
- `usage.review_out_none`: agentik-consult: review: no output folder: give --out, or set HOME or XDG_STATE_HOME to an absolute path; nothing was run
- `review.one`: Review of 1 file via {detail}
- `review.many`: Review of {count} files via {detail}
- `review.route.found`: {exe}. Harness selects the host and model at run time.
- `review.route.missing`: {exe} is unavailable. The command is not on PATH.
- `review.route.inside_review`: {exe} is blocked. The command is inside a folder under review.
- `review.dry`: {file}: {kind}, rubric {rubric}, prompt {bytes} B (~{tokens} tokens): {command}
- `review.dry_audit`: {file}: audit {command}: {state}
- `review.out_dry`: output folder, not created in a dry run: {path}
- `review.out`: output folder: {path}
- `review.none`: no file of the kinds review reads (claude-md, agents-md, skill, agent, a format-2 ledger); nothing was run
- `review.ledger_left_no_folder`: {path} says format 2 but has no {folder}/ folder, so it is left out
- `review.stale_copy`: {path}: a ledger's temp copy an earlier run left in the output folder; review does not remove it
- `review.ledger_left`: {path}: a format-{format} ledger, left out: review reads a format-2 one; `{migrate}` shows the move

## Live checks

- `live.doctor`: agentik consult doctor
- `live.dependencies`: Checking dependencies
- `live.check`: agentik consult check
- `live.discover`: Finding repositories
- `live.repo`: Checking repository {index}/{total}
- `live.review`: agentik consult review
- `live.prepare`: Preparing review
- `live.file`: Reviewing file {index}/{total}
- `live.verify`: Verifying file {index}/{total}
