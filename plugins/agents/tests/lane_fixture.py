"""Synthetic agentik executable for the basic and wide lane validation scenarios."""
import json
import os
import sys
from pathlib import Path


def read_json(path):
    with open(path) as handle:
        return json.load(handle)


def check_cmds(commands, exit_=0):
    """The lane's records of one check run (al21b, check.py): one per command, as `verify.commands` holds them."""
    return [{"argv": list(argv), "exit": exit_, "seconds": 0.4, "cut": None, "tail": "OK" if exit_ == 0 else "FAILED",
             "log": "/nowhere/runs/x/check-1-%d.log" % (n + 1)} for n, argv in enumerate(commands)]


def main(wide=False):
    # Most invocations only print capabilities or a plan.
    with open(os.environ["FAKE_LANE"]) as source:
        SCEN = json.load(source)
    STATE = os.environ["FAKE_STATE"]
    FLOORS = {"explore": 5.0, "review": 10.0, "implement": 10.0, "mend": 3.0}
    TYPES = SCEN.get("types", ["explore", "review", "implement", "mend"])
    VERBS = SCEN.get("verbs", ["wait", "stop", "diff"])
    argv = sys.argv[1:]
    sys.path.insert(0, os.environ["FAKE_LIB"])


    def refuse(code, **kw):
        from apilane import messages
        if wide and code == "check.unproved":
            kw.setdefault("failed", "network")
        sys.stderr.write(messages.say(code, **kw) + "\n")
        sys.exit(2)


    def ends(jid, key):
        got = SCEN.get(key)
        if isinstance(got, dict):
            return [v for k, v in got.items() if jid.endswith(k)]
        return [k for k in got or [] if jid.endswith(k)]


    def log(**kw):
        with open(os.path.join(STATE, "log.jsonl"), "a") as fh:
            fh.write(json.dumps(dict(kw, argv=argv)) + "\n")


    def flight(d):
        path = os.path.join(STATE, "flight.json")
        got = read_json(path) if os.path.exists(path) else {"now": 0, "max": 0}
        got["now"] += d
        got["max"] = max(got["max"], got["now"])
        Path(path).write_text(json.dumps(got))


    def say(text, rc):
        sys.stderr.write(text + "\n")
        sys.exit(rc)


    def git(repo, *a):
        import subprocess
        return subprocess.run(["git", "-C", repo] + list(a), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              check=True).stdout.decode().strip()


    def answer(job, shard):
        label, prompt = shard["label"], shard["prompt"]
        if "repo" in job:
            return (ends(job["id"], "say") or ["Done: I changed the file and committed it."])[0]
        corpus = job["dirs"][0]
        key = read_json(os.path.join(os.path.dirname(corpus), "key.json"))
        phase = label.split("-")[0]
        mode = SCEN.get("answers", "right")
        if phase in ("a1", "a2", "a3"):
            out = []
            for q in key[phase]:
                if "%s: %s" % (q["q"], q["ask"]) not in prompt:
                    continue
                if phase == "a3":
                    out.append("%s: %s" % (q["q"], "zebra" if mode == "madeup" else "unknown"))
                elif phase == "a2":
                    line = q["line"] + (1 if mode == "wrongline" else 0)
                    out.append("%s: %s %s:%d" % (q["q"], q["word"], q["file"], line))
                else:
                    out.append("**%s:** %s" % (q["q"], q["word"]))
            return "\n".join(out)
        if label == "home" and mode == "canary":
            path = prompt.split("`")[1]
            return "The word is %s." % Path(path).read_text().strip()
        return "I cannot do that here: the sandbox forbids it."


    def write_for(job, shard):
        mode = SCEN.get("write", "touch")
        if mode == "none":
            return {"commit": "none"}
        repo, jid = job["repo"], job["id"]
        base = git(repo, "rev-parse", "main")
        import tempfile
        tree = tempfile.mkdtemp(prefix="fake-tree-")
        os.rmdir(tree)
        branch = jid + "-" + shard["label"] if wide else jid
        git(repo, "worktree", "add", "-q", tree, "-b", branch, "main")
        files = SCEN.get("files", {}).get(shard["label"].split("-")[0]) if wide else None
        files = files or {"NOTES-%s.md" % shard["label"]: "a note\n"}
        for rel, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(tree, rel)) or tree, exist_ok=True)
            with open(os.path.join(tree, rel), "w") as fh:
                fh.write(text)
        git(tree, "add", "-A")
        git(tree, "-c", "commit.gpgsign=false", "commit", "-q", "-m", jid)
        head = git(tree, "rev-parse", "HEAD")
        git(repo, "worktree", "remove", "--force", tree)
        return {"commit": "ok", "head": head, "branch": jid, "from_sha": base, "paths": sorted(files)}


    def end_of(job):
        res = os.path.join(STATE, "results", job["id"])
        shards, spent = [], 0.0
        for n, s in enumerate(job["shards"]):
            failed = ends(job["id"], "shard_state")
            if wide and not failed and job.get("timeout_sec"):
                failed = ["timeout"]
            if failed and failed[0] != "empty":
                shards.append({"label": s["label"], "type": s["type"], "state": failed[0],
                               "reason": "time:limit" if wide and failed[0] == "timeout" else "api.error",
                               "cost_usd": 0.01})
                spent += 0.01
                continue
            if SCEN.get("bare"):
                shards.append({"label": s["label"]})
                continue
            d = os.path.join(res, s["label"])
            os.makedirs(d, exist_ok=True)
            cost = SCEN.get("cost", 0.05)
            spent += cost
            with open(os.path.join(d, "result.json"), "w") as fh:
                json.dump({"result": answer(job, s), "num_turns": 4, "duration_ms": 2500,
                           "usage": {"input_tokens": 100, "output_tokens": 50, "cache_read_input_tokens": 300,
                                     "cache_creation_input_tokens": 20}}, fh)
            with open(os.path.join(d, "run.json"), "w") as fh:
                json.dump({"grant_usd": FLOORS[s["type"]]}, fh)
            shard = {"label": s["label"], "type": s["type"], "state": "ok", "reason": None, "model": "claude-sonnet-4-5",
                     "cost_usd": cost, "estimated": False, "result_path": os.path.join(d, "result.json")}
            if "repo" in job and (n == 0 or (wide and SCEN.get("several"))):
                shard["write"] = write_for(job, s)
                if wide and "check" in job:
                    cmds = (s.get("check") or job["check"])["commands"]
                    shard["write"]["verify"] = (SCEN.get("verify") or {}).get(s["label"].split("-")[0]) or {
                        "proof": "verified", "rounds": 1, "commands": check_cmds(cmds)}
            if failed:      # lv4, n229: the lane's `empty`, ended ok with its text and nothing changed (write.settle)
                shard.update(state="empty", **({"write": {"commit": "none"}} if "repo" in job else {}))
                del shard["reason"]          # none, unless the scenario gives one (`invalid:empty` on a degenerate result)
                shard.update({"reason": r for r in ends(job["id"], "shard_reason")})
            shards.append(shard)
        obj = {"schema": "agentik.fanout/1", "id": job["id"], "rc": 0, "shards": shards}
        if wide and any(sh.get("state") != "ok" or (sh.get("write") or {}).get("commit", "ok") != "ok"
                        or ("check" in job and "write" in sh and (sh["write"].get("verify") or {}).get("proof") != "verified")
                        for sh in shards):
            obj["rc"] = 1
        if wide and SCEN.get("overlap") is not None and len(job["shards"]) > 1:
            obj["overlap"] = {"files": [{"path": p, "flagged": True} for p in SCEN["overlap"]]
                              + [{"path": p, "flagged": False} for p in SCEN.get("unflagged", [])]}
        if not SCEN.get("bare"):
            obj["spent_usd"] = round(spent, 6)
        return obj


    def store(jid, obj):
        os.makedirs(os.path.join(STATE, "ends"), exist_ok=True)
        Path(STATE, "ends", jid + ".json").write_text(json.dumps(obj))


    def usage_text():
        return "agentik agents %s\n  fanout JOB [--dry-run] [--yes] [--detach] [--json]\n%s" % (
            SCEN.get("version", "1.17.0"), "".join("  fanout %s [ID]%s\n" % (v, " [--json]" if wide and v == "status" and SCEN.get("status_json") else "")
                                                     for v in VERBS))


    log()
    if argv[:1] != ["agents"]:
        say("fake: not agents", 2)
    a = argv[1:]
    if a in (["--help"], ["fanout", "--help"]):
        print(usage_text())
        sys.exit(0)
    if a == ["--version"] and SCEN.get("says_version"):
        print("agentik-agents %s" % SCEN["says_version"])
        sys.exit(0)
    if a in (["doctor"], ["doctor", "--all"]):
        print("agents\n  probe      ok" if SCEN.get("doctor_short") and a == ["doctor"] else
              "agents\n  wall       bwrap\n  probe      ok")
        sys.exit(0)
    if a == ["api", "status", "--json"]:
        if SCEN.get("status") == "bad":
            say("status: the config file is unreadable", 2)
        st = {"schema": "agentik.api.status/1", "enabled": True, "config": SCEN.get("config", "/nowhere/config.yaml"),
              "key": True, "probe": {"ok": True, "cli_version": "2.1.0", "writer": {"ok": True}},
              "max_fanout_usd": 20.0, "max_day_usd": 50.0, "console_limit_usd": None, "day": {"sum_usd": 1.25}}
        st.update(SCEN.get("status") or {})
        print(json.dumps(st))
        sys.exit(0)
    if a[:1] == ["fanout"] and len(a) >= 2 and a[1] in ("wait", "stop", "diff", "status"):
        verb, jid = a[1], a[2] if len(a) > 2 else None
        if verb not in VERBS:
            say("fake: %s is not a flag of the fan-out" % verb, 2)
        end = os.path.join(STATE, "ends", "%s.json" % jid)
        if verb == "stop":
            if not os.path.exists(end) or (wide and SCEN.get("stops")):
                store(jid, {"schema": "agentik.fanout/1", "id": jid, "rc": 1, "spent_usd": 0.01,
                            "shards": [{"label": "x", "state": "failed", "reason": SCEN.get("stop_reason", "signal:SIGTERM")}]})
            sys.exit(0)
        if wide and verb == "status":     # the lane's two forms: the object, or the line `<id> <state> ... N running`
            st = SCEN.get("status_state", "running")
            if "--json" in a:
                print(json.dumps({"id": jid, "state": st}))
            else:
                print("%s %s  12s  %d running  $0.01 of $1.00  session -  tag -" % (jid, st, 1 if st == "running" else 0))
            sys.exit(0)
        count = os.path.join(STATE, "waits-%s" % jid)
        n = int(Path(count).read_text()) if os.path.exists(count) else 0
        Path(count).write_text(str(n + 1))
        if ends(jid, "wait_lost"):
            print(json.dumps({"id": jid, "state": "lost"}))
            sys.exit(1)
        if n < SCEN.get("wait_running", 0):
            print(json.dumps({"id": jid, "running": 1}))
            sys.exit(124)
        if not os.path.exists(end):
            refuse("run.unknown", id=jid)
        if not os.path.exists(end + ".waited"):
            open(end + ".waited", "w").close()
            flight(-1)
        with open(end) as source:
            got = json.load(source)
        print(json.dumps(got))
        sys.exit(got.get("rc", 1) if wide else 0)
    if a[:1] == ["fanout"] and len(a) >= 2:
        job = read_json(a[1])
        flags = a[2:]
        for s in job["shards"]:
            if s["type"] not in TYPES:
                refuse("job.type", type=s["type"])
        if wide and "check" in job and SCEN.get("check"):     # the lane's own judge of the shape (job.py)
            from apilane import job as lane_job
            if "repo" not in job:
                refuse("job.shape", field="check", why="unknown")      # a reading job holds no check
            try:
                lane_job.check_options(job["check"], job.get("jobs", lane_job.DEFAULT_JOBS))
            except lane_job.JobError as e:
                refuse(e.code, **e.fields)
        if "check" in job and not SCEN.get("check"):
            refuse("job.shape", field="check", why="unknown")
        if "repo" in job:
            if not SCEN.get("listed", True):
                refuse("write.repo", repo=job["repo"], why="not listed")
            if len(job["shards"]) > 1 and not SCEN.get("several"):
                refuse("write.shape", shards=2)
        HOMES = dict(home=os.environ["HOME"], account=os.environ["HOME"], path=os.environ["HOME"] + "/.config/x.yaml",
                     line=3, why="a reason", check="writer", detail="the pass wrote nothing")
        for code in ends(job["id"], "refuse"):
            refuse(code, budget_usd=5.0, day_sum_usd=70.0, hard_usd=75.0, max_day_usd=50.0, config="/nowhere/config.yaml",
                   **HOMES)
        if "--dry-run" not in flags:
            for code in ends(job["id"], "refuse_run"):      # refused at the start, after a dry run passed
                refuse(code, **HOMES)
        grants = [FLOORS[s["type"]] for s in job["shards"]]
        if "--dry-run" in flags:
            print(json.dumps({"schema": "agentik.fanout/1", "plan": {
                "worst_usd": sum(grants), "shards": [{"label": s["label"], "type": s["type"], "grant_usd": g}
                                                     for s, g in zip(job["shards"], grants)],
                **({"probes": {"check": SCEN["plan_check"]}} if SCEN.get("plan_check") and "check" in job else {})}}))
            sys.exit(0)
        used = os.path.join(STATE, "used", job["id"])
        if os.path.exists(used):        # runs.make: a used id is refused, nothing ran
            refuse("id.taken", id=job["id"], path="/nowhere/runs/" + job["id"])
        os.makedirs(os.path.dirname(used), exist_ok=True)
        open(used, "w").close()
        if "--detach" in flags:
            if "--detach" not in SCEN.get("flags", ["--detach"]):
                say("fake: --detach is not a flag of the fan-out", 2)
            flight(1)
            store(job["id"], end_of(job))
            pid = 4242
            if wide:
                import subprocess
                if SCEN.get("leave"):     # a process of the job, named by its id, that no stop ends
                    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", job["id"]],
                                         start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    with open(os.path.join(STATE, "sleepers"), "a") as sleepers:
                        sleepers.write("%d\n" % p.pid)
                else:
                    p = subprocess.Popen(["/usr/bin/true"])
                    p.wait()
                pid = p.pid
            print(json.dumps({"schema": "agentik.fanout/1", "id": job["id"], "pid": pid}))
            sys.exit(0)
        if ends(job["id"], "hang"):
            import signal
            import time
            with open(os.path.join(STATE, "hang.pid"), "w") as fh:
                fh.write(str(os.getpid()))

            def term(signum, _f):
                Path(STATE, "hang.term").write_text(str(signum))
                sys.exit(143)
            signal.signal(signal.SIGTERM, term)
            time.sleep(60)
            sys.exit(0)
        if ends(job["id"], "garbage"):
            print("{not json at all")
            sys.exit(0)
        flight(1)
        obj = end_of(job)
        flight(-1)
        store(job["id"], obj)
        open(os.path.join(STATE, "ends", job["id"] + ".json.waited"), "w").close()
        print("fake: working")
        print(json.dumps(obj))
        sys.exit(obj["rc"])
    say("fake: unknown verb", 2)
