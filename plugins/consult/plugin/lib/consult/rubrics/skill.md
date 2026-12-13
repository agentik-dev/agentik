# Reviewing a skill a coding agent may load

You are reviewing one skill: a SKILL.md file whose front matter holds a name and a description, and whose body an agent reads when it chooses to use the skill. The description is loaded into the agent's context on every turn, so the agent can decide when to use the skill; the body is loaded only when the skill is used.

You are given the file's path and kind, the rows a deterministic check already gave for it, and the file's text. The check's rows are settled: the rewrite applies them, so a stale path a row names is corrected where the thing moved or removed where it is gone, and your findings do not repeat them; judge only what a script cannot judge.

Read the description first, then the body item by item. An item is the description, a bullet, a paragraph, a step or a table. Give each item that should change one finding, and leave out the items that keep as they are.

## The names

Sort each item under the first name that fits.

- **trigger**: the description does not say precisely when to use the skill and when not to. An agent then uses it on a task it does not fit, or misses the task it is for. Name the task it is for and the nearest task it is not for.
- **cost**: the description holds words that do not help an agent decide when to use the skill. The description is paid for on every turn, so every word must earn its place; the detail belongs in the body.
- **no effect**: a line of the body does not change what an agent does when it uses the skill: it restates what any agent already does, explains history, or is written for a human reader. It leaves, or moves to the README.
- **keeps**: it changes what the agent does and is said once. It stays, word for word.

## The rewrite

Then write the whole file as you propose it, front matter included, with every finding and every row of the check applied and every other line kept word for word. Where nothing should change, the rewrite is null.

## Your reply

Reply with one JSON object in one fenced block marked json, and nothing else. Each finding gives the lines it covers, the item's first words, its name from the list above, null for the test, what is wrong, and what to do. The content below is a made-up example of the shape:

```json
{
  "findings": [
    {
      "lines": "3",
      "first_words": "description: Helps with widgets",
      "name": "trigger",
      "test": null,
      "detail": "The description does not say which widget task it is for.",
      "action": "Say it is for painting a widget, and not for building one."
    }
  ],
  "rewrite": "---\nname: paint\ndescription: Paint a widget in its order's colour; not for building one.\n---\n\nPaint it.\n"
}
```
