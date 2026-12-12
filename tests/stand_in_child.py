#!/usr/bin/python3
"""A stand-in for `claude -p` with streamed input, for tests/test_service.py: never `claude`.

It takes the argument list `stream_host.argv` writes and reads its session id from it. Its
behaviour comes from the environment: `STAND_IN_DIR` (where it writes `<id>.out`, a copy of
every byte it writes on standard output, `<id>.in`, each message's text as a JSON line,
`<id>.env.json`, the names of its environment, and `<id>.pid`), and `STAND_IN_MODE`, words
separated by commas:

- `ignore-eof`: at the end of input it does not exit;
- `ignore-term`: it ignores SIGTERM;
- `grandchild`: it starts `/bin/sleep 60` in its process group (the child's) and writes `<id>.grandchild`;
- `checkpoint-first`: its first answer carries a hook's `CHECKPOINT:` line, in the first
  session a folder sees (it leaves `checkpointed` there), so the successor runs on;
- `close-stdin`: after reading its first message it closes its input, then answers and lives
  on until a signal ends it;
- `exit-after-1`: it exits with `STAND_IN_CODE` (0 by default) after its first answer, or by
  SIGKILL to itself where the code is `kill`.

Each message read is answered with `init`, then a `result`; it writes one line to standard
error at its start. Standard library only, Python 3.9.
"""

import json
import os
import signal
import subprocess
import sys
import time


def main():
    sid = next(a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--session-id="))
    where = os.environ["STAND_IN_DIR"]
    mode = set(filter(None, os.environ.get("STAND_IN_MODE", "").split(",")))
    base = os.path.join(where, sid)
    with open(base + ".env.json", "w") as f:
        json.dump(sorted(os.environ), f)
    with open(base + ".pid", "w") as f:
        f.write(str(os.getpid()))
    if "ignore-term" in mode:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if "grandchild" in mode:
        g = subprocess.Popen(["/bin/sleep", "60"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        with open(base + ".grandchild", "w") as f:
            f.write(str(g.pid))
    sys.stderr.write("stand-in %s started\n" % sid)
    sys.stderr.flush()
    out = open(base + ".out", "ab")

    def say(obj):
        line = (json.dumps(obj) + "\n").encode()
        out.write(line)
        out.flush()
        os.write(1, line)

    say({"type": "system", "subtype": "hook_started", "hook_event": "SessionStart",
         "hook_name": "SessionStart:startup", "session_id": sid})
    answered = 0
    for raw in sys.stdin.buffer:
        msg = json.loads(raw)
        with open(base + ".in", "a") as f:
            f.write(json.dumps(msg["message"]["content"]) + "\n")
        if "close-stdin" in mode:
            os.close(0)
        say({"type": "system", "subtype": "init", "session_id": sid, "model": "made-model",
             "permissionMode": "dontAsk"})
        mark = os.path.join(where, "checkpointed")
        if "checkpoint-first" in mode and answered == 0 and not os.path.exists(mark):
            open(mark, "w").close()
            say({"type": "system", "subtype": "hook_response", "hook_event": "Stop", "session_id": sid,
                 "output": json.dumps({"systemMessage": "CHECKPOINT: 75% context; land the act"})})
        answered += 1
        say({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1,
             "total_cost_usd": 0.01 * answered, "session_id": sid})
        if "exit-after-1" in mode:
            code = os.environ.get("STAND_IN_CODE", "0")
            if code == "kill":
                os.kill(os.getpid(), signal.SIGKILL)
            sys.exit(int(code))
        if "close-stdin" in mode:
            while True:
                time.sleep(0.05)
    if "ignore-eof" in mode:
        while True:
            time.sleep(0.05)


if __name__ == "__main__":
    main()
