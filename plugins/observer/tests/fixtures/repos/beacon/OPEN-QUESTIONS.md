---
status: current
updated: 2026-10-16
---
# Decisions for the owner (beacon, at most 5)

No decision is open. `agentik decisions new` adds one, each with its recommended answer; `agentik decisions ask` puts them to the owner in one batch.

## 2. Where the served plan lives

**Where things stand.** The served plan is built from main and shown on a preview port of the build host. Nothing ships it yet; the guide says to run make serve by hand.

**The choice.** Where should the served plan live once it ships?

**What each answer sets in motion.**

- **The preview port (Recommended).** make serve stays the one way in; nothing new to run or keep
- **A static folder.** the build writes the plan to a folder any web server can read; one more target to keep green
- **Nowhere yet.** the plan stays a local build until the guide is done

**Recommendation.** The preview port

**Your answer:**

## Decided without asking

These were reversible, so the sitting that met each one decided it and logged it in one sentence. You may reverse any of them.

- 2026-10-16, sitting 2: the serve target binds the loopback address only, since nothing outside the host needs it yet.

## Answered

- 1. Which build the plan is served from: Main only (2026-10-15; the owner's word in sitting 2026-10-15-4)
