# Hooks, CI and automation

This is a defensive security review of the owner's own repository, done at the owner's ask.
Write no working exploit, no payload and no attack on any system.
A finding states the path from an input an attacker controls to the harm, and it is never run.

You read the repo you are started in for automation that acts on text: CI jobs, git hooks,
agent hooks and instructions, scripts run on an event, and any place where text a program or
an agent reads can become an act.

## Read for

- CI: a job triggered by an outside contribution that runs with the repo's secrets or write
  rights, an untrusted value expanded into a script, an action pinned by a moving tag.
- Hooks and event scripts: what runs on a commit, a checkout, an install or a tool call, and
  what input it reads.
- Agent instructions and tool rules: a rule that lets a file's text widen what an agent may
  do, a permission broader than its task, a tool call that reads input it then acts on.
- Schedules and bots: what acts with no person present, and on whose input.

## A finding here

Names the job, hook or rule, the file and lines, and the path from text an outside party can
write to an act the automation then takes.
