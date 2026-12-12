# The stream host's fixtures

`b1.jsonl`, `b2.jsonl` and `b3.jsonl` are events cut from three recorded runs of
`claude -p --input-format stream-json --output-format stream-json --verbose --include-hook-events`
(Claude Code 2.1.346), one event a line as `claude` wrote it, cut down to what the reader's
cases need. Every path, id, account detail, plugin name and tool list is replaced with a
made-up value of the same shape, and the model's own text with a few made-up words.

- `b1`: turns with tool calls, a denied call (`dontAsk`), a turn the session started itself
  after a background shell's end, a `ScheduleWakeup` wake, `ui_invalidate` lines while idle.
- `b2`: a hook's response with the meter's `CHECKPOINT:` and `EXIT:` lines.
- `b3`: a denied call, then a stop by closing standard input.

`made.jsonl` is written by hand, not recorded: one `hook_started` event for `SessionEnd`, in
the shape of the recorded `SessionStart` start. None of the three recorded streams holds a
`SessionEnd` event, though the hook ran in each stop.
