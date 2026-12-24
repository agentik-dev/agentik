---
spec: 29
title: A flow-form repository config is rewritten as block YAML by one command
status: proposed
area: Repositories
date: 2026-12-19
---
# Spec record 29: A flow-form repository config is rewritten as block YAML by one command

## Statements
- 29.1 `agentik init --upgrade [DIR]` and `agentik doctor --fix [DIR]` MUST rewrite each flow mapping and flow list of `.claude/agentik/config.yaml`, in the one git checkout that holds DIR or the working folder, as block YAML, every line that holds no flow value unchanged.
- 29.2 `agentik init --upgrade` and `agentik doctor --fix` MUST write no file but `.claude/agentik/config.yaml`, keep its mode, and stage and commit nothing.
- 29.3 `agentik init --upgrade` and `agentik doctor --fix` MUST print, with `--dry-run`, each line that would change and write nothing.
- 29.4 `agentik init --upgrade` and `agentik doctor --fix` MUST refuse, with exit 2 naming the file and the line and with nothing written, a value whose block form the strict reader does not read as the same value and type.
- 29.5 `agentik init --upgrade` and `agentik doctor --fix` MUST refuse, with exit 2 and the command for the person's own terminal, to write in an agent's session a file that a list names by which the suite's edit gate or content fence refuses an agent's edit of it, or that such a list reaches and cannot be read whole.
- 29.6 `agentik init --upgrade` and `agentik doctor --fix` MUST write in an agent's session a file that no such list names, and in a person's run whatever the lists hold.
- 29.7 `agentik doctor` MUST grade `warn` a flow value in the `.claude/agentik/config.yaml` of the git checkout that holds the working folder, and name `agentik init --upgrade` as its remedy.
