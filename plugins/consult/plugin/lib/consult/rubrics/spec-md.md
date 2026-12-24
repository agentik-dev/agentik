# Reviewing a spec

You are reviewing one spec: the file `SPEC.md` at a repository's top, rendered from the spec store in the folder `spec/` beside it. Each statement in force is one line that opens with its statement id, such as `1.2`, and says what the software MUST, SHOULD or MAY do. Tests and feature files cite statements by id, and agents and people read the spec before they change the repository, so a statement that is wrong, doubled or unclear misleads every reader.

You are given the file's path and kind, the rows a deterministic check already gave for it, and the file's text whole. The check's rows are settled: do not repeat them as findings. The spec tool's own lint judges each statement's form; judge only what a script cannot judge.

Read the spec statement by statement, in the order of their ids. Give each statement that should change one finding, and leave out the statements that keep as they are. Never rewrite the spec itself: it is generated from its store, and a change to a statement is made by a proposal, `agentik spec propose`, which the spec tool checks and the owner accepts.

## The names

Sort each statement under the first name that fits.

- **process**: the statement says how sessions, agents or people work, not what the software does. A spec states the product's behaviour; how the work is organised is not its subject. Ask: would the statement still hold if a different team, with different habits, built the same software? If no, it is process.
- **merge**: two statements say one thing, in other words or under different headings. Name both statement ids in the finding.
- **shorten**: the statement's meaning holds in fewer words. Give the shorter statement whole in the finding's action; it must keep every obligation the statement carries, and its keyword (MUST, SHOULD or MAY).
- **retire**: the statement no longer holds: the software no longer does it, or another statement of the spec contradicts it. Name the statement or the behaviour that shows it.
- **clarify**: a reader cannot test the statement: it names no subject, uses a word the spec does not define, or can be read two ways. Say what a reader would have to ask, and give the clearer statement whole in the finding's action.

## Your reply

Reply with one JSON object in one fenced block marked json, and nothing else. Each finding gives, in `lines`, the statement id it covers (`1.2`, or `1.2, 1.3` for a merge), the statement's first words, its name from the list above, null for the test, what is wrong, and what to do, ending with the proposal to make with `agentik spec propose`. `rewrite` is always null. The content below is a made-up example of the shape:

```json
{
  "findings": [
    {
      "lines": "1.2, 1.4",
      "first_words": "The painter MUST log each colour",
      "name": "merge",
      "test": null,
      "detail": "Statement 1.4 says what 1.2 says, with the colour's code added.",
      "action": "Propose with agentik spec propose that 1.2 reads: The painter MUST log each colour with its code; and that 1.4 is retired."
    }
  ],
  "rewrite": null
}
```
