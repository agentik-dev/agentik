---
name: machine
description: What the machine has free and what fills its disk. Use when a build is slow, disk or memory is short, or an API answers 429, before any fix.
allowed-tools:
  - Bash(agentik-session machine *)
  - Bash(agentik session machine *)
---

# machine

Read the machine first:

```bash
agentik session machine status
```

It prints cores, load, memory, disks, the gate's jobs and the largest
consumers.
`agentik session machine fits --cpu N --mem MB` exits 0 where a run fits now,
else 75 and why.

- Run a build through `agentik session gate run`; it holds every `make`.
  Size a heavy job: `--cpu N --mem MB` (a JVM's heap: `--jvm`); it reads
  its grant in `AGENTIK_CPUS`, `AGENTIK_MEM_MB`.
- Never clean by hand: `agentik session machine reclaim --dry-run` lists what
  is safe to free and its command, never yours to run; `person` is the owner's.
  `machine reclaim` runs what the owner unlocked as one gate job. The gate
  queues it under the disk floor.
- Never loop on a `sleep` to wait for room: queue the run and hand back.
- A 429 to your own tool's call: wait `machine.backoff(attempt, retry_after)`
  seconds, at most `machine.ATTEMPTS` tries.
