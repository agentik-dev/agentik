# Handoff

<!-- decisions: build order -->
## Build order

| # | item | level | repo | where | state |
|---|---|---|---|---|---|
| 2 | `cx1-ephemeral-respawn`: out-of-tree XDG handover fallback, `--mode interactive\|unattended`, `successor_cid` in `meter.json`, and statusline indicator | S3 | harness | `conversations_client.py`, `statusline.py`, `cli.py`; hq `design/46` §4.2 | done (branch `cx-four-layer-context` at 0becd18 + dcd5f10, verifier pass) |
| 3 | `cx2-stop-handover`: at-most-once `Stop` handover trigger, `/swarm` 245K cutoff and 450K drain guard, stale-schedule stop, and `run-bounded` | S3 | harness | `hooks.py`, `agy_assets.py`, `cli.py`; hq `design/46` §4.2 | done (branch `cx-four-layer-context` at 48e808c + 82c4f41, 33be78b, 2c78245; verifier pass) |
| 4 | `cx3-session-wrapper`: `agentik harness session` TTY supervisor switching the pane to `agy -r <successor_cid>` on `/exit` (`--auto-rotate` optional) | S3 | harness | `session_loop.py`, `cli.py`; hq `design/46` §4.2 | done (branch `cx-four-layer-context` at 32a915c + 45213af; verifier pass) |
| 5 | `cx1-ephemeral-respawn`: the interactive paste line and fallback orient and park; every interactive tab hands over at RESPAWN unless `context.auto_handover_interactive` is false | S3 | harness | `conversations_client.py`, `hooks.py`; hq `design/46` §4.1a | building on branch cx1-ephemeral-respawn, fix 2 |
| 6 | `hr1-spec-revisions`: `status` and `status --check` read the spec tool's requirements revisions waiting for their intake, a line each in the check, a count in the owner part | S3 | harness | `status.py`, `status_read.py`, `status_screen.py`; hq `design/55` §4.3 | building on branch hr1-spec-revisions |
