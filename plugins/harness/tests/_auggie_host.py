"""What Auggie 1.3.1 sends a hook and writes in its session log, for the fake hosts: the payload names
the conversation in `conversation_id` and the prompt in `user_prompt`, and holds no `session_id`, no
model and no token count. Made-up names only."""
import json
import os
from pathlib import Path

SID = "0b6f2c1e-5d3a-4c7b-9e21-7a4d8f0c6b35"


def payload(cwd, sid=SID, **fields):
    return dict(conversation_id=sid, cwd=str(cwd), **fields)


def folder(home, workspace):
    """The session folder of `workspace`: its path, each `/` but the first written `-`, between `--`s."""
    path = os.path.abspath(str(workspace))
    return Path(home) / ".augment/sessions-v2" / ("--%s--" % path[1:].replace("/", "-"))


def line(total, window=304768):
    """One line of the log. The details add up to more than the count, so a reader that adds them is seen."""
    detail = {"systemPromptTokens": 3007, "toolDefinitionsTokens": 7571, "maxContextTokens": window}
    return json.dumps({"message": {"usage": {"totalTokens": total}, "detailedContextUsage": detail}}) + "\n"


def write_log(home, workspace, total, sid=SID):
    path = folder(home, workspace) / (sid + ".jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(line(total))
    return path
