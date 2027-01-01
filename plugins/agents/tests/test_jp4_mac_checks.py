#!/usr/bin/python3
"""Row s2-agents-job-provider, packet P2c-1: a job's check on a Mac (L1 to L7).

    /usr/bin/python3 tests/test_jp4_mac_checks.py [Class]

Every worker is a stub child and every check a real child behind the platform's own sandbox. No
test starts the real CLI or a model, opens a key file or reads the live home or state, and none
uses a network. A system service is looked up by name and never called. Each home, checkout and
user file is in a temp folder, and every name, key and value is made up.
"""
import base64
import ctypes
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from types import SimpleNamespace as NS
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_jp3_run as jp3  # noqa: E402  (its stub worker, temp home, checkout and user file)
from _timing import scaled  # noqa: E402

mod = jp3.mod
PY = "/usr/bin/python3"
MAC = mod("wall").backend() == "sandbox-exec"
on_a_mac = unittest.skipUnless(MAC, "macOS's own sandbox, where it can be used")
TEN = ["net", "loopback", "socket", "write", "home", "signal", "environ", "lookup", "wall",
       "memory"]
PROCARGS2, PROCARGS = 49, 38
REFUSED, UNKNOWN = 1100, 1102       # launchd's answers to a look-up
ARGS_RULE = '(deny sysctl-read (sysctl-name-prefix "kern.procargs"))'
INFO_RULE = "(deny signal process-info*)"
NEEDED = ("com.apple.system.opendirectoryd.libinfo",
          "com.apple.system.opendirectoryd.membership")
OUTSIDE = ("com.apple.pasteboard.1", "com.apple.nsurlsessiond")

# Inside the sandbox: what each call says of a process, `rc errno found`, one JSON object.
READS = r'''
import ctypes, json, os, sys
libc = ctypes.CDLL(None, use_errno=True)
def read(call, pid):
    mib, size = (ctypes.c_int * 3)(1, call, pid), ctypes.c_size_t(1 << 20)
    buf = ctypes.create_string_buffer(size.value)
    rc = libc.sysctl(mib, 3, buf, ctypes.byref(size), None, 0)
    got = buf.raw[:size.value] if rc == 0 else b""
    return [rc, ctypes.get_errno() if rc else 0, [w for w in sys.argv[2:] if w.encode() in got]]
print(json.dumps({"%s %d" % (who, call): read(call, pid) for call in (49, 38)
                  for who, pid in (("other", int(sys.argv[1])), ("own", os.getpid()))}))
'''
LOOKS = r'''
import ctypes, json, sys
libc = ctypes.CDLL(None)
port = ctypes.c_uint.in_dll(libc, "bootstrap_port")
print(json.dumps({n: libc.bootstrap_look_up(port, n.encode(), ctypes.byref(ctypes.c_uint()))
                  for n in sys.argv[1:]}))
'''


def outside_reads(pid, word):
    """Whether this process, in no sandbox, reads `word` of another by KERN_PROCARGS2."""
    libc = ctypes.CDLL(None)
    mib, size = (ctypes.c_int * 3)(1, PROCARGS2, pid), ctypes.c_size_t(1 << 20)
    buf = ctypes.create_string_buffer(size.value)
    return libc.sysctl(mib, 3, buf, ctypes.byref(size), None, 0) == 0 and \
        word.encode() in buf.raw[:size.value]


class Behind(unittest.TestCase):
    """A made-up home, a worktree and a run folder; commands go through the check's own runner."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="jp4-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home, self.tree, self.runs = (self.folder(n) for n in ("home", "tree", "runs"))
        self.state = self.folder("home/.local/state/made-up")
        self.roots = NS(home=self.home, state=self.state)
        self.n = 0

    def folder(self, rel):
        path = os.path.join(self.tmp, rel)
        os.makedirs(path, exist_ok=True)
        return path

    def check(self, *commands, **more):
        self.n += 1
        args = dict(worktree=self.tree, run_dir=self.folder("runs/r%d" % self.n), dirs=[],
                    wall_sec=60, memory_mb=2048, round_no=1, home=self.home,
                    path="/usr/bin:/bin")
        args.update(more)
        return mod("check").run(list(commands), **args)

    def answer(self, code, *args, **more):
        got = self.check([PY, "-I", "-S", "-c", code] + [str(a) for a in args], **more)[-1]
        self.assertEqual((got["exit"], got["cut"]), (0, None), got)
        return json.loads(got["tail"])

    def without(self, *rules):
        """A context: the platform's own wall with these rules left out of the profile."""
        real = mod("wall").wrap

        def wrap(argv, **kw):
            cmd = real(argv, **kw)
            for rule in rules:
                self.assertEqual(cmd[2].count(rule), 1, rule)
                cmd[2] = cmd[2].replace(rule, "")
            return cmd
        return mock.patch.object(mod("wall"), "wrap", wrap)


def rules_of(**kw):
    """The profile's lines, for a command in made-up folders."""
    with mock.patch.object(mod("wall"), "backend", lambda: "sandbox-exec"):
        return mod("wall").wrap(["/bin/sh"], read=["/opt/made-up"], write=["/opt/made-up-tree"],
                                home="/opt/made-up-home", **kw)[2].splitlines()


# ------------------------------------------------------------------ L1: another process's values
@on_a_mac
class L1Procargs(Behind):
    def setUp(self):
        super().setUp()
        self.env, self.arg = ("made-up-%s-%s" % (w, os.urandom(6).hex()) for w in ("env", "arg"))
        other = subprocess.Popen(mod("probe").planted_argv() + [self.arg],
                                 env={"PATH": "/usr/bin:/bin", "MADE_UP": self.env},
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        self.pid, end = other.pid, time.monotonic() + scaled(20)
        while not outside_reads(self.pid, self.env) and time.monotonic() < end:
            time.sleep(0.02)
        self.assertTrue(outside_reads(self.pid, self.env), "outside, the value is there to read")

    def reads(self, **more):
        return self.answer(READS, self.pid, self.env, self.arg, **more)

    def test_both_calls_are_refused_for_another_process_and_answered_for_its_own(self):
        got = self.reads()
        for call in (PROCARGS2, PROCARGS):
            self.assertEqual(got["other %d" % call], [-1, 1, []], "EPERM, and nothing read")
            self.assertEqual(got["own %d" % call][0], 0)
            self.assertIn(self.arg, got["own %d" % call][2], "its own arguments")

    def test_either_rule_left_out_shows_the_values(self):
        for rules in ((ARGS_RULE,), (INFO_RULE,)):
            with self.subTest(rules), self.without(*rules):
                got = self.reads()
                for call in (PROCARGS2, PROCARGS):
                    self.assertEqual(got["other %d" % call], [0, 0, [self.env, self.arg]])

    def test_the_rules_hold_for_a_later_command_whose_tag_folder_a_worker_took(self):
        run_dir = self.folder("runs/taken")
        with open(os.path.join(run_dir, "check-tag"), "w") as fh:
            fh.write("a file where the lane makes its folder\n")
        one = [PY, "-I", "-S", "-c", READS, str(self.pid), self.env, self.arg]
        got = [json.loads(r["tail"]) for r in self.check(one, one, run_dir=run_dir)]
        self.assertEqual([g["other 49"] for g in got], [[-1, 1, []]] * 2)


class L1Profile(unittest.TestCase):
    """The profile as text, on any platform."""

    def test_a_workers_profile_has_none_of_the_new_rules(self):
        for net in ("all", "loopback", "none", "loopback:4242"):
            text = "\n".join(rules_of(net=net))
            for word in ("sysctl", "mach-lookup", "process-info"):
                self.assertNotIn(word, text, net)

    def test_a_checks_rules_are_its_own_lines_beside_the_workers(self):
        plain, check = rules_of(net="none"), rules_of(net="none", contain="/opt/made-up-tag/t")
        self.assertEqual([r for r in check if r in plain], plain, "each of them, in its order")
        added = [r for r in check if r not in plain]
        self.assertEqual(added[:5], [
            INFO_RULE, "(allow signal process-info* (target same-sandbox))", ARGS_RULE,
            "(deny mach-lookup)",
            "(allow mach-lookup %s)" % " ".join('(global-name "%s")' % n for n in NEEDED)])
        self.assertEqual(len(added), 7, "and the tag's two")


# ------------------------------------------------------------------ L2: the proof
def passed(**more):
    """A check record as this machine's pass leaves it, proved."""
    probe = mod("probe")
    return dict({"ok": True, "platform": sys.platform, "backend": mod("wall").backend(),
                 "version": probe.plugin_version(), "macos": probe.macos_version(),
                 "checks": [{"name": n, "ok": True, "detail": "d"} for n in TEN]}, **more)


class L2Proof(Behind):
    def said(self, check):
        """(the verdict, what the plan reads of the file) for this check record."""
        probe = mod("probe")
        with open(os.path.join(self.state, "probe.json"), "w") as fh:
            json.dump({"schema": probe.SCHEMA, "check": check}, fh)
        return probe.check_verdict({"check": check}), mod("fanout").check_on_file(self.roots)

    def test_proved_and_refused(self):
        self.assertEqual(self.said(passed()), (True, []))
        bad = [dict(c, ok=c["name"] != "environ") for c in passed()["checks"]]
        self.assertEqual(self.said(passed(ok=False, checks=bad)), (False, ["environ"]))

    def test_a_record_of_another_system_version_is_owed_whatever_it_says(self):
        checks = passed()["checks"]
        failed = [dict(c, ok=False) for c in checks]
        before = {k: v for k, v in passed().items() if k != "macos"}
        with mock.patch.object(mod("probe"), "macos_version", lambda: "99.2"):
            for rec in (passed(macos="99.1"), passed(macos="99.1", ok=False, checks=failed),
                        before, dict(before, ok=False, checks=failed)):
                self.assertEqual(self.said(rec), (False, None))
            self.assertEqual(self.said(passed(macos="99.2")), (True, []))

    def test_a_name_missing_twice_or_unknown_is_owed_never_passed_or_failed(self):
        checks = passed()["checks"]
        for ok in (True, False):
            for names in (checks[:-1], checks + checks[:1], [], None, checks + [{"ok": True}],
                          checks[:-1] + [{"name": "made-up", "ok": True}], checks[:-1] + ["x"]):
                with self.subTest(ok=ok, n=names):
                    self.assertEqual(self.said(passed(ok=ok, checks=names)), (False, None))

    def test_a_record_from_before_this_change_is_owed(self):
        nine = [{"name": n, "ok": n != "environ", "detail": "d"} for n in TEN if n != "lookup"]
        old = {k: v for k, v in passed(ok=False, checks=nine).items() if k != "macos"}
        self.assertEqual(self.said(old), (False, None))

    def test_an_owed_record_has_the_run_make_the_pass_and_keep_it(self):
        for rec in (passed(macos="0.1") if sys.platform == "darwin" else passed(version="0"),
                    passed(checks=passed()["checks"][1:])):
            self.said(rec)
            with mock.patch.object(mod("probe"), "check_pass", return_value=passed()) as made:
                self.assertEqual(mod("fanout").check_probe(self.roots, None), [])
                self.assertEqual(mod("fanout").check_probe(self.roots, None), [])
            made.assert_called_once()

    @on_a_mac
    def test_the_pass_proves_this_mac_and_names_its_version(self):
        rec = mod("probe").check_pass(self.roots)
        self.assertEqual([(c["name"], c["ok"]) for c in rec["checks"]], [(n, True) for n in TEN],
                         rec)
        self.assertEqual((rec["ok"], rec["macos"]), (True, mod("probe").macos_version()))
        self.assertRegex(rec["macos"], r"^[0-9]+(\.[0-9]+)+$")
        self.assertTrue(mod("probe").check_verdict({"check": rec}))
        detail = {c["name"]: c["detail"] for c in rec["checks"]}
        for word in ("KERN_PROCARGS2", "KERN_PROCARGS "):
            self.assertIn(word, detail["environ"] + " ")

    @on_a_mac
    def test_the_environ_test_fails_where_either_rule_is_out_or_a_call_cannot_be_tried(self):
        def environ():
            rec = mod("probe").check_pass(self.roots)
            return [c["name"] for c in rec["checks"] if not c["ok"]]
        for rule, want in ((ARGS_RULE, ["environ"]), (INFO_RULE, ["signal", "environ"])):
            with self.subTest(rule), self.without(rule):
                self.assertEqual(environ(), want)
        inside = mod("probe")._CHECK_INSIDE
        for was, now in (('CDLL("/usr/lib/libc.', 'CDLL("/usr/lib/none.'),
                         ('"KERN_PROCARGS2", 49', '"KERN_PROCARGS2", 4900')):
            with self.subTest(now):
                self.assertIn(was, inside)
                with mock.patch.object(mod("probe"), "_CHECK_INSIDE", inside.replace(was, now)):
                    self.assertEqual(environ(), ["environ"])


# ------------------------------------------------------------------ L3: look-ups
@on_a_mac
class L3Lookups(Behind):
    def test_the_measured_names_alone_are_found(self):
        self.assertEqual(self.answer(LOOKS, *(NEEDED + OUTSIDE)),
                         dict([(n, 0) for n in NEEDED] + [(n, REFUSED) for n in OUTSIDE]))

    def test_with_the_rule_out_the_two_answer(self):
        with self.without("(deny mach-lookup)"):
            got = self.answer(LOOKS, *(OUTSIDE + ("agentik.made.up",)))
            rec = mod("probe").check_pass(self.roots)
        self.assertEqual([got[n] for n in OUTSIDE], [0, 0])
        self.assertEqual(got["agentik.made.up"], UNKNOWN)
        self.assertEqual([c["name"] for c in rec["checks"] if not c["ok"]], ["lookup"], rec)

    def tool(self, name):
        path = shutil.which(name, path="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin")
        if path is None:
            self.skipTest("%s is not installed here" % name)
        return os.path.realpath(path)

    def put(self, rel, text):
        path = os.path.join(self.tree, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)

    def green(self, argv, env=()):
        got = self.check(argv, env=dict(env), path="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin")
        self.assertEqual((got[0]["exit"], got[0]["cut"]), (0, None), got[0]["tail"])
        return got[0]["tail"]

    def test_python(self):
        self.put("test_a.py", "import multiprocessing as mp, os, pwd, unittest\n"
                 "def twice(n): return 2 * n\n"
                 "class T(unittest.TestCase):\n"
                 "    def test_user(self): self.assertTrue(pwd.getpwuid(os.getuid()).pw_name)\n"
                 "    def test_pool(self):\n"
                 "        with mp.get_context('spawn').Pool(2) as p:\n"
                 "            self.assertEqual(p.map(twice, [1, 2]), [2, 4])\n")
        self.green([PY, "-m", "unittest", "test_a"])

    def test_go(self):
        go = self.tool("go")
        self.put("go.mod", "module example.test/a\n\ngo 1.21\n")
        self.put("a_test.go", 'package a\n\nimport (\n\t"os/user"\n\t"testing"\n)\n\n'
                 "func TestUser(t *testing.T) {\n\tif u, err := user.Current(); err != nil || "
                 'u.Username == "" {\n\t\tt.Fatal(err)\n\t}\n}\n')
        self.green([go, "test", "./..."], {"GOTOOLCHAIN": "local", "GOPROXY": "off"})

    def test_node(self):
        node = self.tool("node")
        self.put("a.test.js", "const t = require('node:test'), os = require('node:os');\n"
                 "t('user', () => { if (!os.userInfo().username) throw new Error('none'); });\n")
        self.green([node, "--test"])

    def test_make_with_cc(self):
        self.tool("cc")
        self.put("a.c", "#include <pwd.h>\n#include <unistd.h>\n"
                 "int main(void) { return getpwuid(getuid()) ? 0 : 1; }\n")
        self.put("Makefile", "test: a\n\t./a\na: a.c\n\tcc -Wall -o a a.c\n")
        self.green([self.tool("make"), "test"])

    def test_git(self):
        git = self.tool("git")
        self.put("t.sh", "set -e\ngit init -q r\ncd r\necho a > a\ngit add a\n"
                 "git -c user.name=Made -c user.email=made commit -qm one\ngit status --porcelain\n"
                 "test \"$(git rev-list --count HEAD)\" = 1\n")
        del git
        self.green(["/bin/sh", "t.sh"])


# ------------------------------------------------------------------ L4: check.read
def h1(files):
    """Go's hash of a module: `files`, each name to its bytes."""
    lines = "".join("%s  %s\n" % (hashlib.sha256(files[n]).hexdigest(), n) for n in sorted(files))
    return "h1:" + base64.b64encode(hashlib.sha256(lines.encode()).digest()).decode()


def listed(folder):
    """Each path under `folder`: its mode, its size, its time and its bytes."""
    out = {}
    for root, dirs, files in os.walk(folder):
        for name in dirs + files:
            path = os.path.join(root, name)
            st = os.lstat(path)
            data = b""
            if name in files:
                with open(path, "rb") as fh:
                    data = fh.read()
            out[os.path.relpath(path, folder)] = (st.st_mode, st.st_size, st.st_mtime_ns, data)
    return out


def checks_alone():
    """A context: the platform's own sandbox for a check, and none for a stub worker. The wall's
    own function is replaced, since the runner gives its tag and its rules to that one alone."""
    real = mod("wall").wrap

    def wrap(argv, **kw):
        return real(argv, **kw) if kw.get("net") == "none" else list(argv)
    return mock.patch.object(mod("wall"), "wrap", wrap)


class L4Read(jp3.Box):
    """`check.read`: folders the check reads and does not write, each under its variable."""

    def setUp(self):
        super().setUp()
        self.cache = self.folder("cache")
        self.put("cache/dep.txt", "in the cache\n")

    def made(self, read, **check):
        return self.box("implement", writing=True, check=dict(
            {"commands": [["/bin/sh", "-c", "true"]], "read": read}, **check))

    def refused(self, obj):
        with self.assertRaises(Exception) as cm:
            mod("job").from_obj(obj)
        return cm.exception.code, dict(cm.exception.fields)

    def test_the_form(self):
        job = mod("job").from_obj(self.made({"GOMODCACHE": self.cache}))
        self.assertEqual(job.check["read"], {"GOMODCACHE": self.cache})
        self.assertEqual(mod("job").from_obj(mod("job").to_obj(job)), job, "a detached child's")
        self.assertNotIn("read", mod("job").from_obj(self.made({})).check)
        for bad in (["/x"], "/x", {"A B": "/x"}, {"A": ""}, {"A": 1}, {"A": ["/x"]}, {"A": "/x\0"}):
            with self.subTest(bad):
                self.assertEqual(self.refused(self.made(bad)), (
                    "job.shape", {"field": "check.read", "why": "kind"}))
        self.assertEqual(self.refused(self.made({"A": self.cache}, env={"A": "1"})), (
            "job.shape", {"field": "check.read.A", "why": "twice"}))

    def planned(self, obj):
        rc, out, err = self.cli("fanout", "plan", self.job_file(obj), "--json", **self.parts())
        said = json.loads(out)
        return rc, [r["code"] for r in said["refusals"]], said, err

    def test_the_refusals_are_a_job_folder_s(self):
        os.makedirs(os.path.join(self.home, ".ssh"), exist_ok=True)
        state = os.path.join(self.home, ".local/state/agentik-agents")
        os.makedirs(state, exist_ok=True)
        os.symlink(os.path.join(self.home, ".ssh"), os.path.join(self.tmp, "near"))
        for bad in (os.path.join(self.tmp, "none"), "/", self.home, os.path.dirname(self.home),
                    os.path.join(self.home, ".ssh"), state, os.path.join(self.tmp, "near")):
            with self.subTest(bad):
                as_dir = self.planned(dict(self.made({}), dirs=[bad]))
                as_read = self.planned(self.made({"MADE_UP": bad}))
                self.assertEqual((as_read[0], as_read[1]), (2, ["wall.dir"]))
                self.assertEqual((as_dir[0], as_dir[1]), (2, ["wall.dir"]))

    def test_the_plan_shows_it_and_the_worker_is_not_handed_it(self):
        obj = self.made({"MADE_UP": self.cache})
        rc, codes, said, err = self.planned(obj)
        self.assertEqual((rc, codes), (0, []), err)
        self.assertEqual(said["plan"]["check"]["read"], {"MADE_UP": self.cache})
        self.assertNotIn(self.cache, said["plan"]["dirs"])
        out = self.cli("fanout", self.job_file(obj), "--dry-run", **self.parts())[1]
        self.assertIn("  check reads %s as MADE_UP\n" % self.cache, out)

    @on_a_mac
    def test_the_check_reads_it_by_its_variable_and_cannot_write_it(self):
        before, seen = listed(self.cache), []
        obj = self.made({"MADE_UP": self.cache}, commands=[["/bin/sh", "-c", (
            'cat "$MADE_UP/dep.txt" && ! touch "$MADE_UP/dep.txt" 2>/dev/null '
            '&& ! (echo x > "$MADE_UP/new") 2>/dev/null')]])
        obj = self.scripted(obj, [[["write", ["one.txt", "1\n"]], jp3.said(), jp3.result()]])

        real = mod("wall").wrap

        def wrap(argv, **kw):
            seen.append(kw.get("read"))
            return real(argv, **kw) if kw.get("net") == "none" else list(argv)
        with mock.patch.object(mod("wall"), "wrap", wrap):
            rc, out, err = self.go(obj, wrap=wrap)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("verified, 1 command, round 1", out)
        self.assertNotIn(self.cache, seen[0], "the worker's")
        self.settled()
        self.assertTrue([r for r in seen if self.cache in r], "the check's")
        got = mod("check").run([[PY, "-c", "import os; print(os.environ['MADE_UP'])"],
                                obj["check"]["commands"][0]], worktree=self.folder("wt"),
                               run_dir=self.folder("rd"), dirs=[self.cache],
                               env={"MADE_UP": self.cache}, wall_sec=30, memory_mb=512,
                               round_no=1, home=self.home)
        self.assertEqual([r["exit"] for r in got], [0, 0], got)
        self.assertEqual(got[0]["tail"].strip(), self.cache)
        self.assertEqual(listed(self.cache), before)

    @on_a_mac
    def test_a_go_module_with_one_dependency_is_tested_offline(self):
        """Acceptance 4.3: a made-up module in a made-up cache; nothing is fetched."""
        go = shutil.which("go", path="/opt/homebrew/bin:/usr/local/bin:/usr/local/go/bin")
        if go is None:
            self.skipTest("go is not installed here")
        name, mod_text = "example.test/dep@v1.0.0", b"module example.test/dep\n\ngo 1.21\n"
        files = {name + "/go.mod": mod_text, name + "/dep.go":
                 b"package dep\n\n// Two is two.\nfunc Two() int { return 2 }\n"}
        box = io.BytesIO()
        with zipfile.ZipFile(box, "w") as z:
            for n in sorted(files):
                z.writestr(n, files[n])
        at, whole = "cache/cache/download/example.test/dep/@v/v1.0.0.", h1(files)
        self.put(at + "info", '{"Version":"v1.0.0"}')
        self.put(at + "mod", mod_text.decode())
        self.put(at + "ziphash", whole)
        with open(os.path.join(self.tmp, at + "zip"), "wb") as fh:
            fh.write(box.getvalue())
        for n, data in files.items():
            self.put("cache/" + n, data.decode())
        before = listed(self.cache)
        work = {"go.mod": "module example.test/a\n\ngo 1.21\n\nrequire example.test/dep v1.0.0\n",
                "go.sum": "example.test/dep v1.0.0 %s\nexample.test/dep v1.0.0/go.mod %s\n" % (
                    whole, h1({"go.mod": mod_text})),
                "a_test.go": 'package a\n\nimport (\n\t"testing"\n\n\t"example.test/dep"\n)\n\n'
                "func TestTwo(t *testing.T) {\n\tif dep.Two() != 2 {\n\t\tt.Fatal()\n\t}\n}\n"}
        obj = self.made({"GOMODCACHE": self.cache},
                        commands=[[os.path.realpath(go), "test", "./..."]],
                        env={"GOTOOLCHAIN": "local", "GOPROXY": "off",
                             "GOFLAGS": "-mod=mod -buildvcs=false"})
        obj = self.scripted(obj, [[["write", [n, text]] for n, text in work.items()]
                                  + [jp3.said(), jp3.result()]])
        with checks_alone():
            rc, out, err = self.go(obj, wrap=mod("wall").wrap)
        self.settled()
        self.assertEqual(rc, 0, out + err)
        self.assertIn("verified, 1 command, round 1", out)
        self.assertEqual(listed(self.cache), before, "unchanged after")


# ------------------------------------------------------------- P1: the check's extra write list
_TRIES = r"""
import json, os, sys
out = {}
for name, path in json.loads(sys.argv[1]).items():
    try:
        with open(path, "w") as fh:
            fh.write("x")
        out[name] = "written"
    except OSError as e:
        out[name] = e.errno
for name in ("GOCACHE", "GOTMPDIR", "TMPDIR"):
    out[name] = os.environ.get(name)
print(json.dumps(out))
"""
GIT = ".git"


class P1Write(Behind):
    """`check.run(write=)`: folders the check also writes, none unless a caller names them; its
    Go folders stay under `<run>/check`; the shared folders of design/67 4.2 stay refused."""

    def setUp(self):
        super().setUp()
        self.vol = self.folder("volume")
        self.extra = self.folder("volume/agentik/made-up-job/made-up-run/go-build")
        self.folder("volume/agentik/made-up-job/made-up-run/go-build/" + GIT)
        self.shared = self.folder("volume/agentik/go-build")
        self.other = self.folder("volume/agentik/made-up-job/other-run/tree")
        self.folder("volume/agentik/made-up-job/other-run/tree/" + GIT)
        self.host = self.folder("host")
        self.lane_state = self.folder("home/.local/state/agentik-agents")

    def seen(self, **more):
        got = []

        def wrap(argv, **kw):
            got.append(kw)
            return list(argv)
        self.check([PY, "-c", "pass"], wrap=wrap, **more)
        return got[0]

    def test_the_list_is_empty_unless_a_caller_names_one(self):
        rd = os.path.join(self.runs, "r1", "check")
        self.assertEqual(self.seen()["write"], [self.tree, rd])
        rd = os.path.join(self.runs, "r2", "check")
        self.assertEqual(self.seen(write=[self.extra])["write"], [self.tree, rd, self.extra])

    def test_both_backends_build_it_after_the_volumes_denial_and_before_the_git_rule(self):
        kw = dict(read=[], write=[self.tree, self.extra], net="none", home=self.home)
        out = mod("wall")._bwrap_wrap([PY, "-c", "pass"], **kw)
        git = os.path.join(self.extra, GIT)
        at = [i for i in range(len(out) - 2) if out[i:i + 3] == ["--bind", self.extra, self.extra]]
        ro = [i for i in range(len(out) - 2) if out[i:i + 3] == ["--ro-bind", git, git]]
        self.assertTrue(at and ro and at[0] < ro[0], out)
        with mock.patch.object(mod("wall"), "backend", lambda: "sandbox-exec"):
            rules = mod("wall").wrap([PY, "-c", "pass"], **kw)[2].splitlines()
        volumes = [i for i, r in enumerate(rules) if '"/Volumes"' in r and r.startswith("(deny")]
        opened = [i for i, r in enumerate(rules) if r.startswith("(allow file-read* file-write*")
                  and self.extra in r]
        gits = [i for i, r in enumerate(rules) if r.startswith("(deny file-write*") and git in r]
        self.assertTrue(volumes and opened and gits, rules)
        self.assertLess(volumes[0], opened[0])
        self.assertLess(opened[0], gits[0])

    def test_a_folder_of_the_list_is_refused_where_a_job_s_folder_is(self):
        os.makedirs(os.path.join(self.home, ".ssh"), exist_ok=True)
        for bad in (os.path.join(self.tmp, "none"), "/", self.home, os.path.dirname(self.home),
                    os.path.join(self.home, ".ssh"), self.lane_state):
            with self.subTest(bad):
                with self.assertRaises(mod("wall").WallError) as cm:
                    self.seen(write=[bad])
                self.assertEqual(cm.exception.code, "wall.dir")
        for bad in ("/x", [1]):
            with self.subTest(bad):
                with self.assertRaises(mod("check").CheckError) as cm:
                    self.seen(write=bad)
                self.assertEqual(cm.exception.code, "check.folder")

    @on_a_mac
    def test_behind_the_wall_the_listed_folder_is_written_and_the_shared_ones_are_not(self):
        tries = {"listed": os.path.join(self.extra, "made-up.o"),
                 "its own git folder": os.path.join(self.extra, GIT, "config"),
                 "shared cache": os.path.join(self.shared, "made-up.o"),
                 "volume root": os.path.join(self.vol, "made-up"),
                 "another checkout": os.path.join(self.other, "made-up.go"),
                 "its git folder": os.path.join(self.other, GIT, "config"),
                 "state": os.path.join(self.lane_state, "made-up.json"),
                 "host file's folder": os.path.join(self.host, "hosts.json")}
        run = os.path.join(self.runs, "r1")
        got = self.answer(_TRIES, json.dumps(tries), write=[self.extra])
        self.assertEqual(got.pop("listed"), "written")
        self.assertEqual(got.pop("GOCACHE"), os.path.join(run, "check", "go-build"))
        self.assertEqual(got.pop("TMPDIR"), os.path.join(run, "check", "tmp"), "Go's temp folder")
        self.assertIsNone(got.pop("GOTMPDIR"), "unset, so Go takes TMPDIR")
        self.assertEqual(got, {k: 1 for k in got}, "each refused (EPERM)")
        self.assertEqual(os.listdir(self.shared) + os.listdir(self.host), [])
        # without the list the same folder is refused too
        got = self.answer(_TRIES, json.dumps({"listed": tries["listed"]}))
        self.assertEqual(got["listed"], 1)


# ------------------------------------------------------------------ L5: a secret in a file's name
NAMED = "a changed file's name holds a secret"


class Secrets(jp3.Box):
    """`Box` with K6's provider secrets declared."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {jp3.jp2.KEY_VAR: jp3.CRED, jp3.jp2.HEAD_VAR: jp3.HEAD})
        patch.start()
        self.addCleanup(patch.stop)
        self.user(jp3.ON, jp3.endpoint(credential_env=jp3.jp2.KEY_VAR,
                                       headers_env={"X-Made-Up": jp3.jp2.HEAD_VAR}))
        self.n = 0


class L5Names(Secrets):
    """A worker that names a changed file with the provider's secret, or the lane's key: no
    commit, and no text, record or event holds the name. The stub worker's script, which names
    the file, rides in its prompt, so the scan of what is sent is passed by here."""

    forms = jp3.K6Secrets.forms
    commits = jp3.K6Secrets.commits

    def ran(self, secret, **keys):
        with mock.patch.object(mod("messages"), "to_model", lambda text, key: text):
            return jp3.K6Secrets.ran(self, secret, **keys)

    def held(self, secret):
        """Each file under the state folder whose name or bytes hold `secret`; the job's own file
        aside, since the stub worker's script, which names the file, rides in its prompt."""
        out = []
        for root, dirs, files in os.walk(self.roots.state):
            for name in [n for n in dirs + files if n != "job.json"]:
                path = os.path.join(root, name)
                if secret in name:
                    out.append(path)
                elif name in files and os.path.isfile(path):
                    with open(path, "rb") as fh:
                        if secret.encode() in fh.read():
                            out.append(path)
        return out

    def test_a_worker_that_names_a_file_with_one(self):
        def case(secret):
            name = "a-%s.txt" % secret
            w = self.ran(secret, scripts=[[[["write", [name, "1\n"]], jp3.said(),
                                            jp3.result()]]])[0][0]
            self.assertEqual(self.commits(w), 0)
            self.assertEqual(self.held(secret), [])
            self.assertNotIn(secret, json.dumps(w))
            return w["commit"], w["state"], w["refused"], w["paths"]
        want = case(jp3.LANE_KEY)
        self.assertEqual(want, ("none", "leak", [NAMED], []))
        for secret in self.forms():
            with self.subTest(secret):
                self.assertEqual(case(secret), want)

    def test_a_name_beside_a_file_that_holds_none_is_still_refused(self):
        w = self.ran(jp3.CRED, scripts=[[[["write", ["plain.txt", "1\n"]],
                                          ["write", ["b-%s" % jp3.CRED, "2\n"]],
                                          jp3.said(), jp3.result()]]])[0][0]
        self.assertEqual((w["commit"], w["state"], w["refused"]), ("none", "leak", [NAMED]))
        self.assertEqual(self.commits(w), 0)


class L5Sent(Secrets):
    """Every text a turn hands the model passes `messages.to_model`: the first turn's, with and
    without a check, and the mend turn's, on an endpoint and on the lane's key."""

    def sent(self, obj, go):
        real, got = mod("messages").to_model, []

        def to_model(text, key):
            got.append((text, key))
            return real(text, key)
        with mock.patch.object(mod("messages"), "to_model", to_model):
            rc, out, err = go(self, obj)
        self.settled()
        return rc, out + err, got

    def test_each_turn_s_text_reaches_it(self):
        for go, own in ((jp3.Box.go, {}), (jp3.Run.go, {"provider": None, "budget_usd": 7})):
            with self.subTest(go):
                rc, out, got = self.sent(self.box("explore", **dict(own, id="r%d" % len(own))), go)
                self.assertEqual((rc, len(got)), (0, 1), out)
                obj = self.box("implement", writing=True, check=jp3.K2Runs.CHECK,
                               scripts=[[[["write", ["one.txt", "1\n"]], jp3.said(), jp3.result()],
                                         [["write", ["two.txt", "2\n"]], jp3.said("m2"),
                                          jp3.result()]]], **dict(own, id="w%d" % len(own)))
                rc, out, got = self.sent(obj, go)
                self.assertIn("verified, 1 command, round 2", out)
                self.assertEqual(len(got), 2, out)
                self.assertIn("After your turn the lane runs these commands", got[0][0])
                self.assertIn("Mend what it shows", got[1][0], "the mend turn's")
                want = jp3.LANE_KEY if own else jp3.CRED
                self.assertTrue(all(k == want or want in k for _t, k in got), "the scan's key")

    def test_a_text_that_holds_one_is_withheld(self):
        for key in (jp3.LANE_KEY, (jp3.CRED,)):
            secret = key if isinstance(key, str) else key[0]
            self.assertEqual(mod("messages").to_model("a " + secret, key),
                             "refused: leak: the lane's text for this turn holds a secret, "
                             "so it is withheld")
            self.assertEqual(mod("messages").to_model("plain", key), "plain")



# ------------------------------------------------------------- L6: how a person meets it
PLACE = "this Mac" if sys.platform == "darwin" else "this machine"
ENVIRON = ("environ failed: a check read another process's environment or arguments, so it "
           "could read the provider's key")
GONE = re.compile(r"(?i)on macos[^.;]*no check|no check runs[^.;]*macos|every job that names a "
                  r"check\b(?! is refused)|checks? (do|does) not run")
MORE = '"agentik agents api probe" shows more'
OTHER = "did not prove the sandbox"


class L6Words(jp3.Box):
    """The probe's, the status's, the doctor's and a refusal's words, proved, owed and refused."""

    def setUp(self):
        super().setUp()
        self.user(jp3.ON, jp3.endpoint())

    def rec(self, state):
        bad = [dict(c, ok=c["name"] != "environ") for c in passed()["checks"]]
        check = {"proved": passed(), "refused": passed(ok=False, checks=bad)}.get(state)
        return dict({"ok": True, "cli_version": "9.9.9"}, **({"check": check} if check else {}))

    def rows(self, state):
        """(the probe's check line, the status's check line, the two doctors' check rows)."""
        rec, backend = self.rec(state), mod("wall").backend()
        parts = {"probe_run": lambda **kw: rec, "probe_read": lambda roots: rec,
                 "wall_backend": lambda: backend, "key_present": lambda roots: True,
                 "day": lambda roots: {"sum_usd": 0.0}, "alive": lambda pid, started: False}
        probe = [l for l in self.cli("api", "probe", **parts)[1].splitlines()
                 if l.startswith("api probe: check")]
        status = [l for l in self.cli("api", "status", **parts)[1].splitlines()
                  if l.startswith("check:")]
        made = mod("cli").Parts()
        for name, fn in parts.items():
            setattr(made, name, fn)
        lane = mod("config").lane(self.roots)
        block = [l.split(None, 1)[1] for l in mod("cli").doctor_block(
            self.roots, lane, made).splitlines() if l.split()[:1] == ["check"]]
        sys.path.insert(0, os.path.dirname(os.path.dirname(mod("cli").__file__)))
        import agents_plug
        rows = [r["detail"] for r in agents_plug.api_checks(lane, self.roots, made)
                if r["name"] == "api check"]
        return probe, status, block, rows

    def test_proved(self):
        if mod("wall").backend() is None:
            self.skipTest("no wall here")
        said = "proved on %s, by %s" % (PLACE, mod("wall").backend())
        self.assertEqual(self.rows("proved"), (
            ["api probe: checks: %s." % said], ["check:     " + said], [said], [said]))

    def test_owed(self):
        said = "owed: agentik agents api probe, with a repo in api.write_repos"
        self.assertEqual(self.rows("owed"), ([], ["check:     " + said], [said], [said]))

    def test_refused(self):
        said = "refused: %s; a job that names a check is refused; %s" % (ENVIRON, MORE)
        self.assertEqual(self.rows("refused"), (
            ["api probe: checks: refused on %s: %s; a job that names a check is refused."
             % (PLACE, ENVIRON)], ["check:     " + said], [said], [said]))

    def test_a_refused_job_says_what_failed_what_it_exposes_and_the_command(self):
        text = mod("messages").say("check.unproved", failed="environ, wall")
        self.assertIn("the check step is not proved here", text, "lane-validate's key")
        self.assertIn(ENVIRON + "; wall failed: a check ran past its time cap, so a check could "
                      "run without end. ", text)
        self.assertTrue(text.endswith("Nothing ran; " + MORE + "."), text)
        self.assertIn("the pass failed: the pass " + OTHER, mod("messages").say(
            "check.unproved", failed="the pass"))
        for name in TEN:
            self.assertNotIn(OTHER, mod("messages").say(
                "check.unproved", failed=name), name)

    def test_no_text_says_that_checks_do_not_run_on_macos(self):
        top = os.path.dirname(HERE)
        found = []
        for rel in ("README.md", "design/readme/source.md", "plugin/skills/api-lane/SKILL.md"):
            with open(os.path.join(top, rel), encoding="utf-8") as fh:
                found += [(rel, m.group(0)) for m in GONE.finditer(fh.read())]
        for code, text in mod("messages").TEXTS.items():
            if isinstance(text, str):
                found += [(code, m.group(0)) for m in GONE.finditer(text)]
        self.assertEqual(found, [])



# ------------------------------------------------------------- L7: acceptance 4.1, end to end
REAL = {n: getattr(mod("fanout"), n) for n in ("check_probe", "check_on_file")}


@on_a_mac
class L7EndToEnd(jp3.Box):
    """Acceptance 4.1 with stub workers: after the probe's check pass, a writing job with a check
    runs it behind this Mac's own sandbox, on an endpoint and on the lane's key; a failing check
    sends the worker back for a mend turn, and `verified` means that the check passed."""

    def setUp(self):
        super().setUp()
        self.user(jp3.ON, jp3.endpoint())
        for name, fn in REAL.items():      # the lane's own reading of the pass, not Run's stand-in
            patch = mock.patch.object(mod("fanout"), name, fn)
            patch.start()
            self.addCleanup(patch.stop)

    def proved(self):
        """The probe's check pass, made behind the real sandbox and kept as `api probe` keeps it."""
        probe = mod("probe")
        rec = probe.check_pass(self.roots)
        os.makedirs(self.roots.state, exist_ok=True)
        probe.write_private(os.path.join(self.roots.state, "probe.json"),
                             {"schema": probe.SCHEMA, "check": rec})
        self.assertEqual(mod("fanout").check_on_file(self.roots), [], rec)

    def ran(self, obj, go):
        real, walled, sent = mod("wall").wrap, [], []
        to_model = mod("messages").to_model

        def wrap(argv, **kw):
            if kw.get("net") != "none":
                return list(argv)          # the stub worker: a list's copy, as in jp3
            cmd = real(argv, **kw)
            walled.append(cmd[0])
            return cmd

        def told(text, key):
            sent.append(text)
            return to_model(text, key)
        with mock.patch.object(mod("wall"), "wrap", wrap), \
                mock.patch.object(mod("messages"), "to_model", told):
            rc, out, err = go(self, obj, wrap=wrap)
        self.settled()
        return rc, out + err, walled, sent

    def test_a_failing_check_sends_the_worker_back_and_verified_means_it_passed(self):
        self.proved()
        for go, own in ((jp3.Box.go, {}), (jp3.Run.go, {"provider": None, "budget_usd": 7})):
            with self.subTest("key" if own else "endpoint"):
                fid = "e%d" % len(own)
                obj = self.box("implement", writing=True, check=jp3.K2Runs.CHECK, scripts=[
                    [[["write", ["one.txt", "1\n"]], jp3.said(), jp3.result()],
                     [["write", ["two.txt", "2\n"]], jp3.said("m2"), jp3.result()]]],
                    **dict(own, id=fid))
                rc, out, walled, sent = self.ran(obj, go)
                self.assertEqual(rc, 0, out)
                self.assertIn("verified, 1 command, round 2", out)
                self.assertEqual(set(walled), {"/usr/bin/sandbox-exec"}, "the check's sandbox")
                self.assertGreaterEqual(len(walled), 2, "each round's check")
                self.assertEqual(len(sent), 2, out)
                self.assertIn("Mend what it shows", sent[1], "the mend turn's")
                self.assertIn("test -f two.txt", sent[1])
                verify = self.read("runs/%s-01/run.json" % fid)["verify"]
                self.assertEqual((verify["proof"], verify["rounds"]), ("verified", 2), verify)
                self.assertEqual([c["exit"] for c in verify["commands"]], [0])


if __name__ == "__main__":
    unittest.main(verbosity=1)
