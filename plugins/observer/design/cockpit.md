# One Observer snapshot for the cockpit and host banners

**Recommendation.** Start with a single foreground collector owned by `agentik observer watch`. Let other windows display its latest observation. Offer a per-user daemon only after measuring the value of collection when every watch window is closed. This is a design proposal. It changes no host, startup setting, collector or session.

## Read-only status

Run `agentik observer status --attention` for the review list or add `--json` for the same evidence. The command reads current sources directly. It works with watch stopped and leaves the cursor, headline and records alone. Plain `status` keeps its existing table and JSON. With a saved process listing (`--ps`), Observer skips the live Codex read.

Each review item names the owner and an inspection command. Age refers to the source stamp. An undated question has unknown age. If the process list disappears, the review list keeps repository questions and independent sources and suppresses process-based conclusions. The headline shows its writer and expires on its own schedule. A fresh report cannot tell you whether watch is running.

The optional Session read runs `agentik-session status --all --host codex --json` with a two-second timeout and a 1 MiB limit. A failed read leaves its own error visible alongside recent Codex hook activity, where available. A meter describes a record. Process liveness, permission and completion remain unknown. Activity becomes stale at 180 seconds. Session lists records from the last 30 minutes.

A current supervisor sample can supply the generation, time of a matching pre-tool guard and reason a restart is held. The supervisor sample expires after six seconds. Review a stop file, restart limit or unreadable record in the original terminal. Another active turn may finish on its own. Older Session listings can omit the sample. No inspection runs the suggested commands or changes approval.

## Proposed first screen

Synthetic example, wide terminal. The owner can tell which session needs a decision, how recent the evidence is and which filesystem would run out first.

```text
Observer    4 sessions    1 needs you    1 stalled              read 4s ago

QUOTA       code  5h 38% used    week 64% used     agy  unknown
STORAGE     RAM disk     1.2 / 16 GiB free    low                4s ago
            SSD        172.0 / 512 GiB free   steady             4s ago
            Go build    ≥8.4 GiB on RAM disk  scan limit        38s ago

YOU         atlas   Approval pending  ·  answer in its tab
            cedar   Handoff unconfirmed  ·  inspect the predecessor
              agentik observer inspect cedar

SESSIONS    cedar   agy       stalled     successor unseen        8m
            atlas   claude    waiting     approval                3m
            delta   codex     verifying   brief  ·  2 jobs       14s
            tide    auggie    busy        1 helper                6s

CHANGES     delta   generation 3 acknowledged
TOOLS       spec    last good read 2m ago  ·  timed out

            space fold all   j/k select   enter fold   d done   r refresh   q quit
```

In this proposal assignment phase is a secondary column. Keep the existing verdict vocabulary and precedence. A verifying assignment can still be stalled. At 40 columns retain the attention count, free space and age first, stack labels above details, and keep copyable lines whole. A compact host footer might show `obs 1 waits · RAM disk low` after the host's own essential fields. Drop the resource hint first. Use words as well as palette tokens. No attention glyph for unknown data. Static, accessible and redirected output gets a stable text view, with a single snapshot available as JSON.

## What actually supplies the screen

| Surface | Current behavior | Consequence |
|---|---|---|
| [Collector](../observer/cli.py#L511) and [sources](../observer/sources.py#L4190) | Reads Session and Harness roots, processes, Agents, Relay, quota and checkout evidence. Classifies before rendering. Includes [Auggie](../observer/sources.py#L1799) as well as Claude and agy. With a saved process list it skips live machine and spec reads. | Preserve this fixture boundary. The separate [attention list](../observer/attention.py) reads Codex activity. The mockup still needs assignment and job data. |
| [Watch tick](../observer/watch.py#L867) and [screen](../observer/watch.py#L685) | Default 60 seconds. First baseline, then verdict and sighting changes in the record. A saved in-process snapshot supports redraw and folding. Quota refresh can run asynchronously. Continuous watch can refresh cache sizes. | Reuse the tick's data. A keypress to fold a group need not rescan repositories. Resource cleanup suggestions and the watch heap warning are distinct from the moves passed to the headline. |
| [One-shot commands](../observer/cli.py#L448) | Status JSON exposes resources and moves. Report writes a headline even with `--peek`. The usual report also has record and cursor responsibilities. Inspect gives targeted evidence. | Keep status side-effect free, preserve report's cursor semantics and avoid making every display a report writer. |
| [Headline](../observer/headline.py) and [Claude band](../plugin/hooks/band.tsx#L95) | Watch and report publish six v1 fields, `v, at, fresh_s, writer, line, waits`. Watch uses max(180 seconds, three intervals). The interactive hook checks `AGENTIK_LEGACY_ABOVE_PROMPT=1`, then reads at startup and on a timer. It tests the payload time, shows staleness and hides a missing or day-old line. | The [README](../README.md) describes the experience when enabled. It is off by default, as the [test](../plugin/hooks/band.test.tsx#L229) confirms. The [Session hook](../../session/plugin/hooks/session.ts#L876) also gates its own legacy display. Neither provides a background collector. |
| [Harness statusline](../../harness/plugin/lib/agentik_harness/statusline.py#L398) | Builds a compact alert only when waits is true and the file mtime is fresh under the XDG state base. Counts can be inferred from the headline text. | A copied old file can look fresh here. A custom `AGENTIK_OBSERVER_STATE` can point the [Observer resolver](../observer/roots.py#L73) elsewhere. Add parity fixtures before changing either reader. |
| [Codex footer](../../session/plugin/lib/claude_session/codex_statusline.py) | The Session MCP resource reads the displayed thread's metadata for project, model, context, quota and an optional restart countdown. | A footer working in Codex does not prove Observer knows that thread. Keep native fields authoritative. Offer the compact Observer summary as a separate opt-in field, never a new prompt. |
| [Suite status](../../harness/plugin/lib/agentik_suite/status_read.py) | Aggregates named tool reads including watchers, sessions, gate and backlog. | Link to a cockpit view. Keep explicit watcher checks and tool-specific failures independent of snapshot freshness. |

[Observer ADR 4](../decisions/0004-what-the-observer-is-at-rest.md) specifies foreground operation and excludes a daemon. [Observer ADR 5](../decisions/0005-the-watch-window-is-a-live-screen.md) preserves the order of YOU, SESSIONS, CHANGES and TOOLS. [Observer ADR 6](../decisions/0006-a-band-above-every-session-s-prompt.md) limits the band to the headline. Keep those contracts in the first slice. A resident service, extra hook input or changes to the band contract require explicit decision changes. A shared cross-component contract also needs suite review.

## Collector and reader contract

```text
Session   Harness   Relay   Agents   Spec   OS
   \         |        |       |      |    /
     bounded, read-only source adapters
                   |
          one Observer collector
       classify, redact, attach ages
          /          |           \
  v1 headline    snapshot v1    verdict deltas
       |           /    \            |
 existing band   watch   custom     record
                         views
```

1. **One writer per resolved Observer state directory.** Start with an explicit foreground owner. Acquire an exclusive advisory lock under the guard, hold the descriptor for the collector lifetime and prevent child inheritance. A second watch attaches to the published snapshot. A stale timestamp alone cannot authorize taking a held lock. If an owner dies, the next explicit watch can acquire the released lock. On restart, use a new epoch, reset deltas and mark the first sample as a baseline. Prevent duplicate history across readers. Give explicit report appends their own origin and preserve the existing report cursor.
2. **Publish a complete, bounded local file.** Use the [guard's atomic write](../observer/guard.py#L254) under an owner-only directory, reject links and unsafe ownership, and keep files private. One latest snapshot, capped at 1 MiB, with counts and an explicit omitted-row count on overflow. Project a separate tiny headline. Keep the v1 headline keys and allowed writer names. While attached, delegate headline production to the existing watch owner. Coordinate report publication against that owner under a short publication lock so an older sample cannot win. Do not invent a daemon writer in v1. Use a versioned successor or an agreed compatibility projection before enabling the service.
3. **Use file reads first.** A client validates schema, size, ownership, timestamp and sequence before display. No socket is required for a host banner. If demand later justifies subscriptions, add an owner-only local socket under the same guard, check the peer identity, and expose read-only subscribe and get-snapshot operations. Coalesce slow viewers onto the latest sequence. A missed sequence triggers a fresh read. No TCP, remote query, shell execution, signaling workers or queued action endpoint.
4. **Isolate sampling from presentation.** Start with 10 seconds for local filesystem capacity and load, 60 seconds for the full session pass, 300 seconds for bounded cache scans. These are proposed budgets. Coalesce refreshes, use the last completed sample while a slow source runs, prohibit overlapping scans per target, back off failures and skip missed ticks. Use monotonic time for deadlines, wall time for display and an independent age per source. A new disk reading cannot refresh an old session. Start no model calls. Keep external quota refresh off in a resident process unless separately enabled and bounded.
5. **Service lifecycle after approval.** Proposed `observer serve --foreground` starts the same collector without a screen. The owner can supervise it in a terminal or opt into an OS user service later. No automatic installation. Stop via the owning supervisor, finish or cancel owned probes, release the lease and leave the last observation to expire. Status exposes epoch, sample ages and failures. Disable by stopping the service and returning to foreground watch. No migration of watched state.

Illustrative file, abbreviated. Integers are bytes and Unix seconds. The consumer compares sequence only within an epoch.

```json
{
  "schema": "agentik.observer.snapshot/1",
  "epoch": "sample-a",
  "sequence": 19,
  "at": 1800000040,
  "omitted": 0,
  "sources": {
    "sessions": {"at": 1800000036, "ttl_s": 180, "state": "fresh"},
    "volumes": {"at": 1800000036, "ttl_s": 30, "state": "fresh"},
    "go-build": {"at": 1800000002, "ttl_s": 300, "state": "partial", "reason": "entry_limit"}
  },
  "sessions": [{"id": "s1", "host": "codex", "verdict": "busy", "phase": "verify", "jobs": 2}],
  "volumes": [{"id": "v1", "role": "scratch", "free": 1288490189, "total": 17179869184}],
  "caches": [{"id": "go-build", "volume": "v1", "allocated": 9019431322, "method": "bounded_walk", "complete": false}]
}
```

Session owns durable assignment IDs, generations, acknowledgments, job state and meter policy. Harness owns host binding and statusline layout. Relay owns its run state, Agents its seats and budgets, Spec its revision state. Observer computes read-only verdicts and freshness. Distinguish requested, bound, acknowledged, first verified action and terminal outcome. A process ID, folder match or launcher tag alone never proves progress. A missing adapter is an explicit coverage gap. An ambiguous identity remains unjoined. The [assignment design](../../session/design/assignment-ux.md) describes the proposed supervisor side.

## Storage and the Go build cache

Today [resources.py](../observer/resources.py#L215) normalizes one-minute load by cores, measures one home filesystem (with a root fallback), and calculates binary units. [Cache specs](../observer/resources.py#L304) include Go, Python, Node, Rust, worktrees and custom paths from the two user config layers. A mounted `/Volumes/GoCache` can use guarded `df -Pk`. Otherwise Go combines an environment path and conventional directories. [Directory scans](../observer/resources.py#L274) stop at 25,000 entries or 1.5 seconds and can return a partial sum without a completion flag. The [watch resource row](../observer/watch.py#L370) puts the largest four estimates after disk free. A narrow screen can hide Go. A five-minute cache is already present. Build on it.

| Requested reading | Proposed measurement | Failure or ambiguity |
|---|---|---|
| RAM disk free | Configure a scratch mount and expected identity in owner settings. Verify the mount before each capacity read. Show available and total GiB with a per-volume reserve, separately from physical memory pressure. | A leftover mount directory after reboot must show unmounted. Never substitute its parent SSD. A changed device invalidates the old sample. |
| SSD free | Configure the home or build volume with an owner label. Measure bytes available to this user. Group roots by filesystem identity. Keep shared APFS capacity separate from allocated directory sizes. | An unidentified home volume is labelled home. Do not guess storage technology, add shared free space twice or apply a 100 GiB home warning to a 16 GiB RAM disk. |
| Go build size | Prefer a verified active cache root. Resolve `off`, absolute overrides and the host default separately. Count allocated bytes in that directory, deduplicate roots and hard links, skip symlinks and mount crossings. Pin the row when requested. | Only a verified dedicated cache mount permits a volume-use estimate, labelled as such. Shared mounts require a directory scan. Report truncation as a lower bound for visited files, permission loss as partial or unknown and an unavailable path as unavailable. Never add cache bytes to disk usage again. |

[Session's machine reader](../../session/plugin/lib/claude_session/machine.py#L265) already resolves `GOCACHE` or runs `go env GOCACHE` outside a repository with local toolchain selection. It groups mounts and knows memory pressure. Its [cleanup estimate](../../session/plugin/lib/claude_session/machine.py#L665) can intentionally skip a home-volume walk. Prefer a small, versioned export of resolved roles and measurement methods from Session, or explicit owner configuration. Observer's [guard](../observer/guard.py#L41) permits only the fixed Session listing and has no `go` read. Do not add arbitrary commands or run project code to populate a view. Treat build cache, module cache and worktrees as different objects. Keep `session machine fits` and reclaim with Session. Display only a reviewed preview hint such as `agentik session machine reclaim --dry-run`. Never execute configured cleanup text.

## Pluggable views and failure behavior

Start with reviewed, versioned source adapters built into Observer. Each declares a source ID, typed result, required guard capabilities, redaction, time and byte budgets, TTL and fixture cases. Unknown capabilities fail registration. Support user-defined views as local declarative files selecting existing fields. A view gets no I/O or process rights. Future executable extensions require a separate approval and isolation design. Never auto-load code from a watched checkout.

```yaml
version: 1
name: build
blocks:
  - kind: volumes
    roles: [scratch, home]
  - kind: caches
    ids: [go-build]
  - kind: sessions
    columns: [alias, host, verdict, phase, jobs, age]
    order: attention
```

Proposed `agentik observer watch --view build` selects this layout. The default keeps the existing blocks and hotkeys. Validate the full file before activation, reject arbitrary expressions, interpolation, executable fields and oversized lists, and keep the last valid view on reload failure. Match plain and colored text, escape control characters, mark age and source even without color, and never truncate an action into a different command. Native desktop or terminal cockpit clients consume the same projection. Keep raw transcripts, process arguments, prompts, paths, emails, credentials, terminal IDs and model replies out of the shared file and default exports. Resolve short aliases and inspect details locally on demand. Existing detailed records stay under their own access and retention policy.

| Condition | What the owner sees | Recovery |
|---|---|---|
| No collector, unsupported version, unsafe file | Direct foreground read where supported, otherwise an unavailable source | Explain which reader failed. Never start a service from a banner. |
| Stale, partial or clock skew | Last-good value with age and reason, or unknown. Suppress attention claims based only on expired evidence. | Retry bounded reads. Clear age only after that source succeeds. |
| Disk full, read failure or killed writer | Last whole snapshot ages out, publication error local to owner | Never overwrite a valid snapshot with an empty success. Keep the terminal usable and stop duplicate appends. |
| No readable session root | Sessions unavailable, independently available capacity still visible | Decouple capacity from today's early refusal in `snapshot.look` for the new collector. |
| Quota or host unavailable | Unknown quota or unlinked session, with source name | Never borrow another login's budget or infer zero consumption. |
| Noisy threshold crossings | One sustained low-space alert per volume | Use separate entry and recovery thresholds, count consecutive readings and clear only on fresh data. |

## Rollout and acceptance

1. Prove the existing paths with [watch](../tests/test_watch.py), [resource](../tests/test_ob7_resources_and_ux.py), [headline](../tests/test_headline.py) and [band](../plugin/hooks/band.test.tsx) fixtures. Add cross-reader cases for state overrides, stale payload with fresh mtime, future clocks and the legacy switch. Align the documentation with actual opt-in behavior.
2. Add independent capacity rows and honest cache provenance to foreground watch first. Test missing mounts, shared volumes, a duplicated Go path, empty cache, permission errors, a scan just over its limit and an unmounted disk during refresh. Compare widths 40, 80 and 120 and redirected output.
3. Add a guarded snapshot and declarative views. Replay two windows and repeated folds. Require one scan per cadence, one baseline per writer epoch, zero extra probes on fold, no duplicate changes and no loss of direct operation after the writer exits. Compare 95th percentile render delay, CPU, memory, child count and bytes read against standalone watch. Inject stopped writers, failed atomic replacement, a corrupt view and malicious text.
4. Seek the ADR changes only if unattended visibility is worth the measured idle cost. Before enabling a service prove restart, rollback, lost lease, private path refusal and zero source reads from each host render. Keep host integration optional throughout.
