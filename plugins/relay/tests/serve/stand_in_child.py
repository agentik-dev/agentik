#!/usr/bin/python3
"""A stand-in for `claude -p` with streamed input, for tests/serve: never `claude`.

It reads its session id from `--session-id=`. `STAND_IN_DIR` is where it writes `<id>.argv.json`,
`<id>.env.json` (its environment's names and the chain and profile marks), `<id>.in` (each
message's text, a JSON line) and `<id>.pid`. `STAND_IN_MODE`, words separated by commas:
- `mute-first`: in the first session a folder sees, it reads and never answers;
- `mute`: it never answers;
- `error`: each result has `is_error` true;
- `exit-after-1`: it exits with `STAND_IN_CODE` after its first answer;
- `close-stdin`: after its first message it closes its input and lives on;
- `stop-after-1`: after its first answer (its `STAND_IN_STOP_AFTER`th) it writes a stop request, `now`, at `STAND_IN_STOP`;
- `term-parent`: after its first answer it sends SIGTERM to its parent.
Standard library only, Python 3.9.
"""
import json
import os
import signal
import sys
import time


def main():
    sid = next(a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--session-id="))
    where = os.environ["STAND_IN_DIR"]
    mode = set(filter(None, os.environ.get("STAND_IN_MODE", "").split(",")))
    base = os.path.join(where, sid)
    with open(base + ".argv.json", "w") as f:
        json.dump(sys.argv[1:], f)
    with open(base + ".env.json", "w") as f:
        json.dump({"names": sorted(os.environ), "chain": os.environ.get("CLAUDE_SESSION_CHAIN"),
                   "profile": os.environ.get("CLAUDE_SESSION_PROFILE")}, f)
    with open(base + ".pid", "w") as f:
        f.write(str(os.getpid()))
    mark = os.path.join(where, "muted")
    mute = "mute" in mode or ("mute-first" in mode and not os.path.exists(mark))
    if "mute-first" in mode:
        open(mark, "a").close()

    def say(obj):
        os.write(1, (json.dumps(obj) + "\n").encode())

    answered = 0
    for raw in sys.stdin.buffer:
        msg = json.loads(raw)
        with open(base + ".in", "a") as f:
            f.write(json.dumps(msg["message"]["content"]) + "\n")
        if mute:
            continue
        if "close-stdin" in mode:
            os.close(0)
        say({"type": "system", "subtype": "init", "session_id": sid, "model": "made-model",
             "permissionMode": "dontAsk"})
        say({"type": "result", "subtype": "success", "is_error": "error" in mode, "num_turns": 1,
             "total_cost_usd": 0.01, "session_id": sid})
        if "exit-after-1" in mode:
            sys.exit(int(os.environ.get("STAND_IN_CODE", "0")))
        answered += 1
        if "stop-after-1" in mode and answered >= int(os.environ.get("STAND_IN_STOP_AFTER", "1")):
            with open(os.environ["STAND_IN_STOP"], "w") as f:
                json.dump({"at": 0, "now": True}, f)
        if "term-parent" in mode:
            os.kill(os.getppid(), signal.SIGTERM)
        if "close-stdin" in mode:
            while True:
                time.sleep(0.05)


if __name__ == "__main__":
    main()
