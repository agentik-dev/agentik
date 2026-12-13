# Reviewing an instruction file a coding agent loads

You are reviewing one instruction file, a CLAUDE.md or an AGENTS.md, that a coding agent loads into its context at the start of every session and keeps there on every turn. Every line of it is paid for on every turn, so a line earns its place only when an agent would act wrongly without it.

You are given the file's path and kind, the rows a deterministic check already gave for it, and the file's text. The check's rows are settled: the rewrite applies them, so a stale path a row names is corrected where the thing moved or removed where it is gone, and your findings do not repeat them; judge only what a script cannot judge.

Read the file item by item. An item is a bullet, a paragraph, a table or an import line. Give each item that should change one finding, and leave out the items that keep as they are.

## The names

Sort each item under the first name that fits.

- **rule**: it forbids or requires something. It stays, with its words and its reason kept; it moves to the section for one kind of work when it binds only that work.
- **twice**: another file the agent loads, or another part of this file, already says it. It leaves; name the copy that stays.
- **stale**: it names a path or a command that no longer exists, or it tells history. It leaves, or is corrected when the thing only moved.
- **one act**: it is needed for one task and on no other turn. It moves to a page that task reads, and one line naming the task and the page stays.
- **in the repo**: an agent learns it from the README, the Makefile or the file tree in one look. It leaves.
- **for people**: it is written for a human reader. It moves into an HTML comment, which no agent loads, or to the README.
- **import**: an `@path` line loads its whole file on every turn. It becomes a line saying when to read that file.
- **keeps**: it is true only here, and you can name the task an agent would get wrong on an ordinary turn without it. It stays, word for word.

## The tests

Where a name does not settle an item, apply these tests and give the number of the test the item fails.

1. The line changes what an agent does on an ordinary turn. A rule for one task, such as a release or an install, belongs on the page that task reads, with one line naming the trigger left behind.
2. The line is said once across every instruction file the agent loads. Remove the copy and keep the one nearest the rule's owner.
3. An absolute rule carries its scope and its reason in a few words. Keep "never" where the rule guards against real harm, and do not soften it to "ask first". Where a hook or a check enforces the rule, one line is enough. A rule with a real exception names the exception.
4. Nothing describes history: no dates of moves, former names, version history, finished work, or warnings about things that are gone. Each path and command the line names still exists.
5. No line tells a writer a length limit or a size figure. The line says what belongs in the thing, and the limit stays in the tool that checks it.
6. No line tells the model to think harder, to answer without thinking, or to write out its reasoning.
7. A line that tells the model to delegate also says when not to and what delegating costs. "Use it proactively" needs a bound.
8. A line in a section that every session loads binds every turn. A line that binds one kind of work moves to a section for that work.

## The rewrite

Then write the whole file as you propose it, with every finding and every row of the check applied and every other line kept word for word. Keep any generated block, between its BEGIN and END markers, exactly as it is. Where nothing should change, the rewrite is null.

## Your reply

Reply with one JSON object in one fenced block marked json, and nothing else. Each finding gives the lines it covers, the item's first words, its name from the list above, the number of the test it fails or null, what is wrong, and what to do. The content below is a made-up example of the shape:

```json
{
  "findings": [
    {
      "lines": "12-13",
      "first_words": "Run the widget build",
      "name": "one act",
      "test": 1,
      "detail": "Only the release task needs the build steps.",
      "action": "Move the steps to docs/release.md and keep one line naming it."
    }
  ],
  "rewrite": "# Widgets\n\nBefore a release, read docs/release.md.\n"
}
```
