"""A styled agy launch verifies its pin for each generation and keeps one request."""
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest import mock

from agentik_harness.band import patch_meter, read_meter
from tests.test_harness import HarnessBase
from tests.test_session_loop import FAKE_AGY

VERSION = "a" * 64
OPTION = "--session-style=execution:" + VERSION
READ = "agentik session style show execution --pinned " + VERSION
TASK = "Read WORKER.md and perform only the assigned experiment.\nKeep the sketch intact."
PRIVATE = "Only the local project should see this line."


class StyledSessionTest(HarnessBase):
    def setUp(self):
        super().setUp()
        # The parallel interpreter runs its own supervisors with real checkout locks.
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        folder = Path(self.tmp)
        self.log = folder / "calls"
        self.probes = folder / "probes"
        self.plan = folder / "plan"
        self.plan.write_text('[{"cid": "one"}]')
        os.environ.update(PATH=str(folder), FAKE_AGY_LOG=str(self.log),
                          FAKE_AGY_PLAN=str(self.plan), PROBES=str(self.probes))
        for name, code in (
            ("agy", FAKE_AGY % {"python": sys.executable}),
            ("agentik", f"""#!{sys.executable}
import os, sys
with open(os.environ["PROBES"], "a") as log:
    print(" ".join(sys.argv), file=log)
print({PRIVATE!r})
print({PRIVATE!r}, file=sys.stderr)
sys.exit(int(os.path.exists(os.environ.get("FAIL_IF", ""))))
"""),
        ):
            exe = folder / name
            exe.write_text(code)
            exe.chmod(0o700)

    def run_host(self, *args, option=OPTION, driver="agy", flags=()):
        code, out, err = self.run_cli("session", "--driver", driver, "--auto-rotate",
                                      *flags, option, "--", *args)
        self.assertNotIn(PRIVATE, out + err)
        return code, err

    def launches(self):
        self.assertNotIn(PRIVATE, self.log.read_text())
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_guidance_inside_one_native_prompt(self):
        for native in (["-p", TASK], ["--print=" + TASK], ["--prompt", TASK],
                       ["-i", TASK], ["--prompt-interactive=" + TASK], ["--", TASK], []):
            with self.subTest(native=native):
                code, err = self.run_host("--model", "pro", *native)
                self.assertEqual(code, 0, err)
                first, = self.launches()
                self.assertIsNone(first["mode"])
                argv = first["argv"]
                self.assertEqual(argv[:-1], ["--model", "pro"] + (native[:-1] if native else ["-i"]))
                if len(native) == 1:
                    self.assertTrue(argv[-1].startswith(native[0].split("=")[0] + "="))
                self.assertEqual(argv[-1].count(READ), 1)
                self.assertIn("collaboration guidance", argv[-1])
                self.assertIn("Stop", argv[-1])
                if native:
                    self.assertTrue(argv[-1].endswith("\n\n" + TASK))
                self.assertEqual(self.probes.read_text().splitlines(), [str(Path(self.tmp) / READ)])
                self.probes.unlink()
                self.log.unlink()

    def test_design_driver_reads_the_reference_without_a_second_request(self):
        # Simulate a host acting on the instruction, independently of the preflight.
        agy = Path(self.tmp) / "agy"
        agy.write_text(f"""#!{sys.executable}
import subprocess, sys
assert sys.argv[1] == "-i" and len(sys.argv) == 3
request = sys.argv[2]
assert request.endswith("Would a shared companion hide a failure?")
assert {PRIVATE!r} not in request
command = request.split('`')[1].split()
assert command == ["agentik", "session", "style", "show", "design", "--pinned", {VERSION!r}]
result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=10)
assert result.stdout.strip() == {PRIVATE!r}
""")
        code, err = self.run_host("-i", "Would a shared companion hide a failure?",
                                  option="--session-style=design:" + VERSION)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.probes.read_text().splitlines()), 2)

    def test_rotation_uses_only_the_successor_and_the_same_pin(self):
        for flag in ("-i", "-p"):
            with self.subTest(flag=flag):
                old, new = "old" + flag, "new" + flag
                self.plan.write_text(json.dumps([{"cid": old, "successor": new}, {"cid": new}]))
                patch_meter(new, {"initial_prompt": "Read the new handover."})
                code, err = self.run_host("-m=pro", flag, TASK, "--")
                self.assertEqual(code, 0, err)
                first, second = self.launches()
                self.assertEqual(first["argv"][-1], "--")
                self.assertEqual(second["argv"][:-2], ["-m=pro", "-r", new, flag])
                self.assertEqual(second["argv"][-1], "--")
                self.assertNotIn(TASK, second["argv"][-2])
                self.assertTrue(second["argv"][-2].endswith("\n\nRead the new handover."))
                for call in (first, second):
                    self.assertEqual(call["argv"][-2].count(READ), 1)
                self.assertEqual(len(self.probes.read_text().splitlines()), 2)
                self.assertTrue(read_meter(new)["initial_prompt_consumed"])
                self.probes.unlink()
                self.log.unlink()

    def test_pin_loss_stops_before_reattachment(self):
        self.plan.write_text('[{"cid": "one", "successor": "two"}, {"cid": "two"}]')
        patch_meter("two", {"initial_prompt": "Read the new handover."})
        os.environ["FAIL_IF"] = str(self.log)
        code, err = self.run_host("-i", TASK)
        self.assertEqual(code, 2)
        self.assertIn("style", err)
        self.assertEqual(len(self.launches()), 1)
        self.assertEqual(len(self.probes.read_text().splitlines()), 2)
        self.assertFalse(read_meter("two").get("initial_prompt_consumed"))
        self.assertFalse(read_meter("one").get("successor_attached_at"))

    def test_unavailable_or_slow_verifier_never_starts_host(self):
        for failure in (FileNotFoundError(), subprocess.TimeoutExpired("agentik", 10)):
            with mock.patch("agentik_harness.session_loop.subprocess.run", side_effect=failure) as run:
                code, err = self.run_host("-p", TASK)
                self.assertEqual(code, 2)
                self.assertIn("style", err)
                self.assertGreater(run.call_args.kwargs["timeout"], 0)
                self.assertLessEqual(run.call_args.kwargs["timeout"], 20)
                self.assertFalse(self.log.exists())

    def test_invalid_styles_and_ambiguous_arguments_refused_before_probe(self):
        for args in (["-p"], ["-i", " "], ["--model"], ["--model="], ["-m", "-p"], ["--", "one", "two"],
                     ["-p=--"], ["--model=--"], ["-i", "--"], ["-r", "previous"], ["--continue"], ["--workspace", "other"],
                     ["-p", "one", "--", "two"], ["-i", "one", "-p=two"], ["unknown"]):
            with self.subTest(args=args):
                self.assertEqual(self.run_host(*args)[0], 2)
        for bad in ("other:" + VERSION, "execution:1", "execution:" + VERSION + "x",
                    "design:" + "A" * 64, ""):
            self.assertEqual(self.run_host(option="--session-style=" + bad)[0], 2)
        for flag in ("--exec", "--headless"):
            self.assertEqual(self.run_host("-p", TASK, flags=[flag])[0], 2)
        self.assertEqual(self.run_host(driver="auggie")[0], 2)
        self.assertFalse(self.probes.exists())
        self.assertFalse(self.log.exists())
