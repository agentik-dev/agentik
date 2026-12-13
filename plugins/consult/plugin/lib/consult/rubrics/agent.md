# Reviewing an agent definition

You are reviewing one agent definition: a file whose front matter holds a name and a description, and whose body is the system prompt of a helper agent that another agent can start. The description is loaded into the starting agent's context on every turn, so it can decide when to start the helper; the body is loaded only when the helper runs.

You are given the file's path and kind, the rows a deterministic check already gave for it, and the file's text. The check's rows are settled: the rewrite applies them, so a stale path a row names is corrected where the thing moved or removed where it is gone, and your findings do not repeat them; judge only what a script cannot judge.

Read the description first, then the body item by item. An item is the description, a bullet, a paragraph, a step or a table. Give each item that should change one finding, and leave out the items that keep as they are.

## The names

Sort each item under the first name that fits.

- **trigger**: the description does not say precisely when to start the helper and when not to. The starting agent then starts it for work it does not fit, or does that work itself. Name the work it is for and the nearest work it is not for.
- **cost**: the description holds words that do not help the starting agent decide when to start the helper. The description is paid for on every turn, so every word must earn its place; the detail belongs in the body.
- **no effect**: a line of the body does not change what the helper does: it restates what any agent already does, explains history, or is written for a human reader. It leaves, or moves to the README.
- **keeps**: it changes what the helper does and is said once. It stays, word for word.

## The rewrite

Then write the whole file as you propose it, front matter included, with every finding and every row of the check applied and every other line kept word for word. Where nothing should change, the rewrite is null.

## Your reply

Reply with one JSON object in one fenced block marked json, and nothing else. Each finding gives the lines it covers, the item's first words, its name from the list above, null for the test, what is wrong, and what to do. The content below is a made-up example of the shape:

```json
{
  "findings": [
    {
      "lines": "8-9",
      "first_words": "You were written in spring",
      "name": "no effect",
      "test": null,
      "detail": "The line tells history and changes nothing the helper does.",
      "action": "Remove it."
    }
  ],
  "rewrite": null
}
```
