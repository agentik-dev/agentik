"""Exercise the browser gate without a browser or the generated site."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]


class Gate(unittest.TestCase):
    def test_full_check_requires_local_packages_and_all_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            shutil.copy(ROOT / "docs/Makefile", folder)
            node = folder / "node"
            node.write_text('#!/bin/sh\necho "$1 pages=${PAGES:-all}"\n')
            node.chmod(0o755)
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"], PAGES="index")
            for name in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL", "CI"):
                env.pop(name, None)

            def run(target):
                # Ignore the non-browser prerequisites in this disposable checkout.
                cmd = ["make", "-s", target, "CI="]
                for name in ("test", "structure", "paths", "style", "hygiene", "site"):
                    cmd.extend(["-o", name])
                return subprocess.run(cmd, cwd=tmp, env=env, text=True, capture_output=True)

            local = run("check")
            self.assertEqual(local.returncode, 0, local.stderr)
            self.assertIn("INCOMPLETE", local.stderr)
            missing = run("check-full")
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("make npm", missing.stderr)
            (folder / "node_modules").mkdir()
            full = run("check-full")
            self.assertEqual(full.returncode, 0, full.stderr)
            for script in ("scripts/a11y.mjs", "scripts/links.mjs", "tests/browser.mjs"):
                self.assertIn(script + " pages=all", full.stdout)

    def test_both_workflows_check_the_checkout_before_upload(self):
        github = ROOT / ".github"
        for name in ("pages", "site-check"):
            with self.subTest(name=name):
                path = github / "workflows" / (name + ".yml")
                jobs = yaml.safe_load(path.read_text())["jobs"]
                for job in jobs.values():
                    self.assertGreater(job["timeout-minutes"], 0)
                steps = jobs["build" if name == "pages" else "check"]["steps"]
                setup = steps.index({"uses": "./.github/actions/site-tools"})
                check = steps.index({"run": "make check-full", "working-directory": "docs"})
                self.assertLess(setup, check)
                if name == "pages":
                    upload = next(i for i, step in enumerate(steps)
                                  if step.get("uses", "").startswith("actions/upload-pages-artifact@"))
                    self.assertLess(check, upload)
                    self.assertEqual(jobs["deploy"]["needs"], "build")
        action = yaml.safe_load((github / "actions/site-tools/action.yml").read_text())
        commands = "\n".join(step["run"] for step in action["runs"]["steps"] if "run" in step)
        self.assertIn("make npm", commands)
        self.assertIn("./node_modules/.bin/playwright install", commands)
        self.assertNotIn("make setup", commands)
