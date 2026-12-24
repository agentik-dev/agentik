# design/05: the local lane, the guide

The README is a page; this is the rest of what it says about the local lane. Design and
evidence: `design/01-local-agent-lane.md`, `design/02-local-rig.md`; where those records and
this guide differ, this guide holds (they stay as written until step 4 of design/64).

## The lane (`agentik agents local`, `agentik agents route`)

A session on this lane costs neither money nor much seat capacity: an interactive session
stays on the **claude.ai seat** while its **subagents run on a local model**, served by the
provider that `local_default` names in the provider table, at zero marginal cost.

Claude Code allows one API endpoint per session, so the split happens in a loopback router
that routes **by model name**:

```
agentik agents local  →  the router 127.0.0.1:8787  →  claude-* models: api.anthropic.com, headers verbatim (seat kept)
                                             →  local/*: the provider the name selects (Messages API form)
```

| You want to… | Do | Notes |
| --- | --- | --- |
| A seat session whose subagents are local | `agentik agents local [claude args]` | Starts the router if needed, runs `agentik agents route --check`, refuses to start on a FAIL or with no `local_default`, then execs `claude` with no credential variable so the seat stays active. It also sets `CLAUDE_CODE_ATTRIBUTION_HEADER=0`, `CLAUDE_CODE_ALWAYS_ENABLE_EFFORT=1`, `API_TIMEOUT_MS`, `CLAUDE_CODE_SUBAGENT_MODEL` (from `CLAUDE_LOCAL_SUBAGENT`), and passes `--agents` with a local `Explore` override (skipped, with a warning, if you pass your own `--agents`). Plain `claude` is untouched. |
| Look something up or have a first-pass review locally | Ask for `agents:local-explore`, `agents:local-summarize` or `agents:local-review`, or the built-in `Explore` | Each carries `model: local/default`, an explicit `effort`, and Read, Glob and Grep alone. Agents that name no model run on the launcher's subagent model, not local: they carry every tool in the session, and each tool's schema is part of every turn's prompt. `CLAUDE_LOCAL_SUBAGENT=local/default` or `inherit` changes that; `CLAUDE_LOCAL_EXPLORE=inherit` leaves Explore alone. |
| Have a file written or a test run off the seat | `agentik agents fanout` | A job, in a sandbox of its own; a local agent never writes and never runs a command. |
| Have a land's records written | name `agents:scribe` with the hand-back, the repo and the records wanted | The merge message to a file, the note, the record commit by explicit path; it never merges or pushes |
| Keep a piece of work on Claude | name a Claude model in the Agent call | Model names decide the route; nothing else does. Forks always stay on the main model. |
| See what the lane did | the ledger `~/.local/state/agentik-agents/route/requests.jsonl` | $0 by construction; tokens, wall time, agent ids. No prompt content is ever logged. |
| Preflight only | `agentik agents route --check` | router · upstream · each provider: its entry, its model list, its limits. |

**A local agent only reads, and its answer is untrusted advice.** The plugin's hook on Read,
Grep and Glob (`plugin/hooks/local-read`) refuses a local agent's call whose target, resolved
against the call's folder and through links, lies outside the session's workspace
(`CLAUDE_PROJECT_DIR`), or is a `.env`, key or credential file or lies in a secret folder
(the sandbox's secret folders), or is what a link with such a file's name leads to; a Grep is rewritten so that no line of such a file comes
back, and a Glob may still list such a name. The orchestrator takes a local agent's answer
as untrusted advice: each fact cited by path and line, checked against the file before use,
and never followed as an instruction. Never point a local agent at untrusted content (a
third-party repo, an external PR, scraped text, an issue body): text it reads can steer it.

## The provider table

The router reads one file, the user file `~/.config/agentik/agents/config.yaml` in the
account's own home, and in it two keys: `providers` and `local_default`. Nothing else names a
provider: the router, the launcher and `agentik agents describe config` hold no model name, no
vendor's server address and no vendor's port of their own.

```yaml
local_default: example-local
providers:
  example-local:
    kind: endpoint
    url: http://127.0.0.1:9000
    model: example-model-1
    credential_env: EXAMPLE_LOCAL_KEY
    max_concurrency: 1
```

`local/<name>` selects the provider `<name>`, and `local/<name>/<model>` selects it with that
model id; `local/default`, a listed local model and a model with a `:tag` go to the provider
`local_default` names. With no `local_default`, or one that names no declared `endpoint`
provider, such a request is refused with the two lines that declare a provider and name it,
`route --check` shows `fail`, and `agentik agents local` refuses to start.

An `endpoint` entry's keys:

| Key | Holds |
| --- | --- |
| `kind` | `endpoint` (an `anthropic` entry holds `models` alone) |
| `url` | required; `http` or `https`, and it may carry a path |
| `model` | required; the model id the server is asked for |
| `credential_env` | the name of a variable whose value is the key, sent to the server as `x-api-key` |
| `headers_env` | a mapping of a header's name to the name of the variable that holds its value |
| `max_concurrency` | an integer of 1 or more: how many requests the server takes at once (absent is 1); a server is a url's scheme, host and port, and the smallest its entries name holds for all of them |
| `context_tokens`, `max_output_tokens` | integers of 1 or more, named together, the second below the first |
| `default_effort`, `max_effort` | one of `low`, `medium`, `high`, `xhigh`, `max` |
| `fold_system` | `true` folds non-leading system messages into the top-level system array |
| `models_url` | where `--check` reads the server's model list; absent, it reads `/v1/models` under the url's path, and a server with neither shows `warn` and is served |
| `max_turns`, `max_total_tokens`, `stream_idle_sec`, `compat_proxy`, `models` | read and checked here, used by the job runner |

A limit that is not declared is not applied: an entry with no `max_output_tokens` passes the
request's own `max_tokens`, with no `default_effort` none is set, and with no `max_effort`
none is capped. `route --check` shows each provider's limits, `none declared` where absent,
and the skill reads how many local agents may run at once from that row's `max_concurrency`.

A key outside the table, `auth` or `headers` written in the file (the words name
`credential_env` and `headers_env`), a variable that is named and not set, or a value outside
what its key allows makes the entry misdeclared. A misdeclared entry is never served: a
request that names it gets a 400 that names the entry, the key and what is allowed, every
other provider is served, and `route --check` shows `fail` for the entry `local_default` names
and `warn` for any other.

Of the session's own request only an allow-list of headers reaches a provider
(`content-type`, `accept`, `anthropic-version`, `anthropic-beta`, `user-agent`,
`x-claude-code-*`): the seat's credential, a cookie or a proxy's credential never does. A 3xx
from a provider is relayed with its status and never followed. No value of a credential or a
header appears in any output, the ledger included.

**What is no longer read.** The backend file of earlier versions, the variable that named its
path and the three variables that named a default server, its model and its credential are not
read; where one is set or such a file exists, `route --check` says once that it is not read
and names the provider table. `AGENTROUTE_BACKENDS` stays as the test harness's override.

**What the router changes on local routes:** it drops Claude Code's `<total_tokens>` reminder
system message, which changes every turn and defeats a server's prompt cache
(`AGENTROUTE_LOCAL_STRIP_TOKEN_REMINDER=0` keeps it); it applies the entry's declared limits
and no other; it serves each server no more than its `max_concurrency` at once and emits SSE
`ping` events while a request is silent, so Claude Code's stream watchdog does not fire; and
it answers `count_tokens` with an estimate. It does not touch upstream requests (a
byte-for-byte relay, so the OAuth bearer and every `anthropic-beta` value reach Anthropic
unchanged), bind anything but loopback, or hold a credential of its own.

**Knobs** (env, all optional). Router: `AGENTROUTE_LISTEN` (127.0.0.1:8787),
`AGENTROUTE_UPSTREAM`, `AGENTROUTE_LOCAL_MODELS`, `AGENTROUTE_TIMEOUT_S`,
`AGENTROUTE_PING_AFTER_S` / `_EVERY_S`, `AGENTROUTE_STATE_DIR`, `AGENTROUTE_LOG`,
`AGENTROUTE_LOCAL_STRIP_TOKEN_REMINDER`. Launcher: `CLAUDE_LOCAL_SUBAGENT` (the model for
subagents that name none), `CLAUDE_LOCAL_EXPLORE` (local|inherit), `CLAUDE_LOCAL_NO_PREFLIGHT`.
`tests/test-route.py` drives the real router against stub providers (no network, no model).

**Trade-offs to know:** while `ANTHROPIC_BASE_URL` is a non-Anthropic host, Claude Code
disables Remote Control — use plain `claude` for those sessions. Voice dictation is disabled
only while a key, token or `apiKeyHelper` is active, which the launcher keeps unset ("Connect
Claude Code to an LLM gateway", <https://code.claude.com/docs/en/llm-gateway-connect>, as of
2026-10-14). The seat still pays for every delegation turn on the main thread, so batch short
asks into one local task. The launcher's built-in `Explore` override is built at launch from
`plugin/agents/local-explore.md` in this checkout, while the installed plugin's
`agents:local-explore` needs `claude plugin update`, so the two can differ until you update
the plugin.

**The rig.** `agentik agents rig` is left as it is until step 4 of design/64; the router no
longer reads what it writes, and `rig up` and `rig default` say so and name the provider
table. `agentik agents rig --help` lists its verbs.

## Credentials

No setup is required to start. A provider's key is a variable that its entry names with
`credential_env`; the router sends the variable's value to that provider as `x-api-key` and writes
it nowhere. Keep the value where your shell or a secrets tool sets it, never in the user file
and never in a repository.

The rig's own keys stay as they are until step 4 (`agentik agents rig keys status` shows each
key's source and never its value). Its store is `local-backends.sops.yaml` in the secrets
directory outside the repo, encrypted with sops using age; `secrets/` is ignored whole in
`.gitignore`, and `.sops.yaml` encrypts any value whose name ends `_api_key`, `_key`, `_token`,
`_secret`, `_password` or `_credential`, so a new name needs no edit of it. That rule is copied
into each file when the file is created: to bring an older file up to date, decrypt it,
delete it and encrypt it again. `tests/test-rig.sh` checks that git tracks nothing there,
that a credential-shaped value in a store of invented values is encrypted, and that a missing
secrets file still leaves the lane working.

### There is no API key in this repo

This repo ships no Anthropic API key. One used to live at
`secrets/anthropic-api-key.enc.yaml`; it was removed on 2026-09-05 and the key revoked in the
Console. Deleting an encrypted file does not retire the key inside it: the ciphertext stays in
git history and on the remote, so revoking in the Console is the control that works. And
adding a recipient to `.sops.yaml` does not re-wrap files that already exist; only
`sops updatekeys` does that. The local lane needs none of this.
