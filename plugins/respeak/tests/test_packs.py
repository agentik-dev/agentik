"""Tests for the corpus packs (row rs1-respeak-packs, rulings R1 to R6).

The corpus is two packs under plugin/corpus/packs/: core-clarity, a small set
of plain-language rules, and agentik-house, every other entry. Joined in that
order they are the corpus the base shipped as four files, frozen in
tests/fixtures/corpus-48k/ (R3). The selection is the configuration's
style.packs, then style.extra_corpora (R4); agentik-respeak runs render, check
and measure, each with --packs in place of style.packs (R5).

Run: python3 -m unittest tests.test_packs -v
"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from _timing import scaled

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PLUGIN = os.path.join(REPO, "plugin")
PACKS_DIR = os.path.join(PLUGIN, "corpus", "packs")
PACKS = ("core-clarity", "agentik-house")
FROZEN = os.path.join(HERE, "fixtures", "corpus-48k")
MEASURE = os.path.join(PLUGIN, "scripts", "respeak-measure.py")
LAUNCHER = os.path.join(PLUGIN, "bin", "agentik-respeak")
YAML_FILES = ("banned-phrases.yaml", "suggestions.yaml", "replacements.yaml")
TONE = os.path.join("style", "tone-mapping.md")
CORE_LIMIT = 6144

# The base's four blobs (R3): the frozen copy must hold exactly these.
BASE_SHA256 = {
    "banned-phrases.yaml": "52f9b81da016f8d200478a77ba74ed1f41f3c08943050de6ba856aa6c3fdbb8e",
    "replacements.yaml": "bc266aaa235436ef11d21a566e5757b0173980de74a15190459c29d710465b15",
    "suggestions.yaml": "f3876718ac9ec879d0e7059b95b054363411c011ee66c259b4cb71d13440240c",
    "style/tone-mapping.md": "32e388c8a379d4a5240a96ec530fc45162ca920633d072345830f77f8d18e3c8",
}

_spec = importlib.util.spec_from_file_location("respeak_measure_packs", MEASURE)
rm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rm)


def pack_path(pack, name):
    return os.path.join(PACKS_DIR, pack, name)


def joined(name):
    """The file `name` of the shipped packs, each loaded with load_yaml and
    joined in pack order (R3 a)."""
    docs = [rm.load_yaml(pack_path(p, name)) for p in PACKS if os.path.isfile(pack_path(p, name))]
    return rm.join_docs(docs)


def env_for_scripts(**extra):
    env = dict(os.environ)
    for k in ("RESPEAK_PACKS", "RESPEAK_CONFIG", "RESPEAK_RENDER_DEPTH", "RESPEAK_RENDER_CMD",
              "CLAUDE_PROJECT_DIR", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PLUGIN_ROOT"):
        env.pop(k, None)
    env["PATH"] = os.path.dirname(sys.executable) + os.pathsep + env.get("PATH", "")
    env.update(extra)
    return env


def measure(args, env=None):
    return subprocess.run([sys.executable, MEASURE] + list(args), capture_output=True, text=True,
                          env=env or env_for_scripts())


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


class TestFrozenCopy(unittest.TestCase):
    def test_the_frozen_copy_is_the_base_corpus(self):
        with open(os.path.join(FROZEN, "SHA256SUMS"), encoding="utf-8") as f:
            listed = dict(reversed(line.split()) for line in f if line.strip())
        self.assertEqual(listed, BASE_SHA256)
        for name, digest in BASE_SHA256.items():
            with open(os.path.join(FROZEN, name), "rb") as f:
                self.assertEqual(hashlib.sha256(f.read()).hexdigest(), digest, name)


class TestPackShape(unittest.TestCase):
    """R1: two packs, the four files at plugin/corpus/ gone."""

    def test_two_packs_ship(self):
        self.assertEqual(sorted(os.listdir(PACKS_DIR)), sorted(PACKS))

    def test_the_four_files_at_the_corpus_root_are_gone(self):
        for name in YAML_FILES + (TONE,):
            self.assertFalse(os.path.exists(os.path.join(PLUGIN, "corpus", name)), name)

    def test_every_entry_is_in_exactly_one_pack(self):
        seen = {}
        for p in PACKS:
            for name in ("banned-phrases.yaml", "suggestions.yaml"):
                path = pack_path(p, name)
                if not os.path.isfile(path):
                    continue
                for cat, cdef in (rm.load_yaml(path).get("categories") or {}).items():
                    for e in cdef.get("entries") or []:
                        key = (name, cat, e.get("phrase") or e.get("pattern"))
                        self.assertNotIn(key, seen, "%s in %s and %s" % (key, seen.get(key), p))
                        seen[key] = p


class TestParityData(unittest.TestCase):
    """R3 (a): core-clarity then agentik-house, joined, equals the frozen copy."""

    def test_each_yaml_file_joins_to_the_frozen_file(self):
        for name in YAML_FILES:
            got, want = joined(name), rm.load_yaml(os.path.join(FROZEN, name))
            self.assertEqual(got, want, name)
            self.assertEqual(list(got), list(want), name + ": key order")
            if "categories" in want:
                self.assertEqual(list(got["categories"]), list(want["categories"]), name + ": category order")
                for cat in want["categories"]:
                    self.assertEqual(list(got["categories"][cat]), list(want["categories"][cat]),
                                     "%s %s: field order" % (name, cat))

    def test_tone_mapping_is_byte_equal(self):
        found = [p for p in PACKS if os.path.isfile(pack_path(p, TONE))]
        self.assertEqual(len(found), 1, found)
        with open(pack_path(found[0], TONE), "rb") as a, open(os.path.join(FROZEN, TONE), "rb") as b:
            self.assertEqual(a.read(), b.read())


def parity_docs(tmp):
    """Every Markdown file under docs, examples and design/readme, and each
    test sentence of tests/test_corpus.py written to its own file."""
    docs = []
    for sub in ("docs", "examples", os.path.join("design", "readme")):
        for root, _dirs, files in os.walk(os.path.join(REPO, sub)):
            docs += [os.path.join(root, f) for f in sorted(files) if f.endswith(".md")]
    sys.path.insert(0, HERE)
    try:
        import test_corpus
    finally:
        sys.path.remove(HERE)
    texts = []

    def walk(v):
        if isinstance(v, str):
            if " " in v and v not in texts:
                texts.append(v)
        elif isinstance(v, dict):
            for k, x in v.items():
                walk(k)
                walk(x)
        elif isinstance(v, (list, tuple, set, frozenset)):
            for x in sorted(v, key=repr) if isinstance(v, (set, frozenset)) else v:
                walk(x)

    for name in sorted(vars(test_corpus)):
        if name.isupper():
            walk(getattr(test_corpus, name))
    for i, text in enumerate(texts):
        docs.append(write(os.path.join(tmp, "s%04d.md" % i), text))
    return docs


class TestParityBehaviour(unittest.TestCase):
    """R3 (b): the measure's --json output is byte-identical over the frozen
    copy and over the two packs."""

    def test_measure_output_is_byte_identical(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        docs = parity_docs(tmp)
        self.assertGreater(len(docs), 100)
        frozen = measure(docs + ["--corpus", os.path.join(FROZEN, "banned-phrases.yaml"), "--json"])
        packs = measure(docs + ["--packs", ",".join(PACKS), "--json"])
        default = measure(docs + ["--json"])
        self.assertEqual(frozen.returncode, 0, frozen.stderr)
        self.assertEqual(packs.returncode, 0, packs.stderr)
        self.assertGreater(frozen.stdout.count('"rule"'), 50)
        self.assertEqual(packs.stdout, frozen.stdout)
        self.assertEqual(default.stdout, frozen.stdout)


class TestCoreClaritySize(unittest.TestCase):
    """R2: core-clarity is under 6,144 bytes and holds no project ban."""

    def test_under_6144_bytes(self):
        total = 0
        for root, _dirs, files in os.walk(os.path.join(PACKS_DIR, "core-clarity")):
            total += sum(os.path.getsize(os.path.join(root, f)) for f in files)
        self.assertGreater(total, 0)
        self.assertLess(total, CORE_LIMIT)

    def test_no_user_banned_and_no_owner_preference(self):
        for name in ("banned-phrases.yaml", "suggestions.yaml"):
            path = pack_path("core-clarity", name)
            if not os.path.isfile(path):
                continue
            cats = rm.load_yaml(path).get("categories") or {}
            self.assertNotIn("user_banned", cats)
            for cat, cdef in cats.items():
                for e in cdef.get("entries") or []:
                    self.assertNotEqual(e.get("provenance"), "owner-preference", (cat, e))


class TestSelection(unittest.TestCase):
    """R4: style.packs, style.extra_corpora, a repeated identity, the project override."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.doc = write(os.path.join(self.tmp, "doc.md"),
                         "# Doc\n\nFeel free to delve into the zebra fixture. It is arguably done.\n")

    def rules(self, args, env=None):
        r = measure([self.doc, "--json"] + list(args), env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        res = json.loads(r.stdout)[0]
        hits = {h["rule"] for sev in ("error", "warn") for h in res["detail"][sev]}
        return hits, {h["rule"] for h in res["detail"]["suggest"]}

    def test_the_plugin_default_names_both_packs(self):
        cfg = rm.load_yaml(os.path.join(PLUGIN, "config", "respeak.config.yaml"))
        self.assertEqual(cfg["style"]["packs"], list(PACKS))
        self.assertEqual(cfg["style"].get("extra_corpora") or [], [])

    def test_packs_flag_replaces_the_list(self):
        both, _ = self.rules([])
        core, _ = self.rules(["--packs", "core-clarity"])
        self.assertIn("delve", both)
        self.assertNotIn("delve", core)
        self.assertIn(r"\bfeel free to\b", core)

    def test_packs_from_the_configuration_and_the_environment(self):
        cfg = write(os.path.join(self.tmp, "cfg.yaml"), "style:\n  packs: [core-clarity]\n")
        hits, _ = self.rules(["--config", cfg])
        self.assertNotIn("delve", hits)
        hits, _ = self.rules([], env=env_for_scripts(RESPEAK_PACKS="core-clarity"))
        self.assertNotIn("delve", hits)

    def extra_pack(self, name, entry):
        d = os.path.join(self.tmp, name)
        write(os.path.join(d, "banned-phrases.yaml"),
              "version: 1\ncategories:\n  pleasantries:\n    entries:\n      - %s\n" % entry)
        return d

    def test_extra_corpora_are_read_after_the_packs(self):
        extra = self.extra_pack("mine", "{ phrase: zebra fixture, severity: error }")
        corpus = rm.load_packs([os.path.join(PACKS_DIR, "core-clarity"), extra])
        self.assertEqual(corpus["categories"]["pleasantries"]["entries"][-1]["phrase"], "zebra fixture")
        cfg = write(os.path.join(self.tmp, "cfg.yaml"),
                    "style:\n  packs: [core-clarity]\n  extra_corpora: [%s]\n" % extra)
        hits, _ = self.rules(["--config", cfg])
        self.assertIn("zebra fixture", hits)
        self.assertNotIn("delve", hits)

    def test_a_repeated_identity_is_exit_2_naming_both(self):
        extra = self.extra_pack("dupe", r"{ pattern: '\bfeel free to\b', severity: warn }")
        r = measure([self.doc, "--packs", "core-clarity," + extra])
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("core-clarity", r.stderr)
        self.assertIn(extra, r.stderr)

    def test_an_unknown_pack_is_exit_2(self):
        r = measure([self.doc, "--packs", "no-such-pack"])
        self.assertEqual(r.returncode, 2)
        self.assertIn("no-such-pack", r.stderr)

    def test_a_project_suggestions_file_replaces_the_joined_one(self):
        _, sug = self.rules([])
        self.assertIn(r"\barguably\b", sug)
        mine = write(os.path.join(self.tmp, "proj", ".claude", "respeak", "suggestions.yaml"),
                     "version: 1\ncategories:\n  mine:\n    entries:\n"
                     "      - { phrase: zebra fixture, severity: suggest }\n")
        _, sug = self.rules(["--suggestions", mine])
        self.assertEqual(sug, {"zebra fixture"})


class TestSelectionLayers(unittest.TestCase):
    """R4 in the resolver: style.packs is a project key; style.extra_corpora
    comes from the user and the project layers, the user's first."""

    def setUp(self):
        sys.path.insert(0, HERE)
        try:
            import test_config_layers
        finally:
            sys.path.remove(HERE)
        self.layers = test_config_layers
        self.fx = test_config_layers.Fixture()
        self.addCleanup(self.fx.cleanup)

    def test_extra_corpora_append_user_then_project(self):
        self.fx.user("style: {extra_corpora: [/packs/mine]}\n")
        self.fx.proj("style: {extra_corpora: [/packs/team]}\n")
        res = self.fx.resolve()
        self.assertEqual(self.layers.rc.get_dotted(res.config, "style.extra_corpora"), ["/packs/mine", "/packs/team"])
        self.assertEqual(self.layers.rc.get_dotted(res.config, "style.packs"), list(PACKS))

    def test_a_user_layer_cannot_set_the_packs(self):
        self.fx.user("style: {packs: [core-clarity]}\n")
        res = self.fx.resolve()
        self.assertEqual(self.layers.rc.get_dotted(res.config, "style.packs"), list(PACKS))
        self.fx.proj("style: {packs: [core-clarity]}\n")
        res = self.fx.resolve()
        self.assertEqual(self.layers.rc.get_dotted(res.config, "style.packs"), ["core-clarity"])


class TestVerbs(unittest.TestCase):
    """R5: agentik-respeak render|check|measure, each with --packs."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = env_for_scripts(XDG_CACHE_HOME=os.path.join(self.tmp, "cache"),
                                   XDG_CONFIG_HOME=os.path.join(self.tmp, "xdg"),
                                   CLAUDE_CONFIG_DIR=os.path.join(self.tmp, "no-user-config"),
                                   RESPEAK_LOAD_MAX="100000")

    def cli(self, *args, cwd=None):
        return subprocess.run([LAUNCHER] + list(args), capture_output=True, text=True,
                              env=self.env, cwd=cwd or self.tmp, timeout=scaled(60))

    def test_help_lists_the_three_verbs(self):
        r = self.cli("help")
        self.assertEqual(r.returncode, 0, r.stderr)
        for verb in ("render", "check", "measure"):
            self.assertRegex(r.stdout, r"(?m)^  %s\b" % verb)

    def test_describe_json_lists_the_three_verbs(self):
        r = self.cli("describe", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        names = [v["name"] for v in json.loads(r.stdout)["verbs"]]
        for verb in ("render", "check", "measure"):
            self.assertIn(verb, names)

    def test_measure_runs_the_script_with_packs(self):
        doc = write(os.path.join(self.tmp, "d.md"), "# D\n\nWe delve into it.\n")
        r = self.cli("measure", doc, "--packs", "core-clarity", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, measure([doc, "--packs", "core-clarity", "--json"]).stdout)
        r = self.cli("measure", doc, "--json")
        self.assertIn('"delve"', r.stdout)

    def test_check_runs_the_script_with_packs(self):
        proj = os.path.join(self.tmp, "proj")
        write(os.path.join(proj, ".claude", "respeak", "config.yaml"),
              'version: 3\ngate: {enabled: true, include: ["**/*.md"], fail_on: error}\n')
        write(os.path.join(proj, "docs", "a.md"), "# A\n\nWe delve into the release.\n")
        subprocess.run(["git", "init", "-q"], cwd=proj, check=True)
        subprocess.run(["git", "add", "docs", ".claude"], cwd=proj, check=True)
        subprocess.run(["git", "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-q",
                        "-m", "init"], cwd=proj, check=True)
        r = self.cli("check", cwd=proj)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        r = self.cli("check", "--packs", "core-clarity", cwd=proj)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_render_runs_the_script_with_packs(self):
        bin_dir = os.path.join(self.tmp, "bin")
        prompts = os.path.join(self.tmp, "prompts.txt")
        fake = write(os.path.join(bin_dir, "claude"),
                     "#!%s\nimport json, os, sys\nt = sys.stdin.read()\n"
                     "open(os.environ['FAKE_PROMPTS'], 'a').write(t)\n"
                     "i = t.index('--- source material')\n"
                     "print(json.dumps({'result': t[t.index(chr(10), i) + 1:]}))\n" % sys.executable)
        os.chmod(fake, 0o755)
        self.env.update(RESPEAK_RENDER_CMD=fake, FAKE_PROMPTS=prompts, CLAUDE_PROJECT_DIR=self.tmp)
        src = write(os.path.join(self.tmp, "src.md"), "# Src\n\nWe delve into the release.\n")
        out = os.path.join(self.tmp, "out.md")
        r = self.cli("render", "--packs", "core-clarity", "--mode", "technical", "--source", src, "--out", out)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(out, encoding="utf-8") as f:
            self.assertIn("delve", f.read())
        with open(prompts, encoding="utf-8") as f:
            prompt = f.read()
        self.assertRegex(prompt, r"packs:\n\s*- core-clarity\n")
        self.assertNotIn("- agentik-house", prompt)


class TestReaders(unittest.TestCase):
    """R6: the agent and the skill read the configured packs; the agent's
    description states the default's measured bytes."""

    def read(self, rel):
        with open(os.path.join(PLUGIN, rel), encoding="utf-8") as f:
            return f.read()

    def test_the_agent_and_skill_name_the_packs(self):
        for rel in ("agents/respeak.md", "skills/respeak/SKILL.md"):
            text = self.read(rel)
            self.assertIn("style.packs", text, rel)
            self.assertIn("corpus/packs/", text, rel)
            self.assertNotIn("corpus/banned-phrases.yaml", text, rel)

    def test_the_description_states_the_default_bytes(self):
        cfg = rm.load_yaml(os.path.join(PLUGIN, "config", "respeak.config.yaml"))
        total = 0
        for p in cfg["style"]["packs"]:
            for root, _dirs, files in os.walk(os.path.join(PACKS_DIR, p)):
                total += sum(os.path.getsize(os.path.join(root, f)) for f in files)
        head = self.read("agents/respeak.md").split("\n---", 1)[0]
        self.assertNotIn("about 48 KB", head)
        self.assertIn("{:,} bytes".format(total), head)



CHECK = os.path.join(PLUGIN, "scripts", "respeak-check.sh")


def fake_runner(tmp):
    """A fake RESPEAK_RENDER_CMD that echoes the source back and logs each
    prompt it is given, so no test runs `claude`."""
    fake = write(os.path.join(tmp, "bin", "claude"),
                 "#!%s\nimport json, os, sys\nt = sys.stdin.read()\n"
                 "open(os.environ['FAKE_PROMPTS'], 'a').write(t)\n"
                 "i = t.index('--- source material')\n"
                 "print(json.dumps({'result': t[t.index(chr(10), i) + 1:]}))\n" % sys.executable)
    os.chmod(fake, 0o755)
    return fake


class TestCommittedSelection(unittest.TestCase):
    """R9 (review 1, F1 F2 F5): the committed verdict reads style.packs and
    style.extra_corpora from the plugin and the committed project file alone;
    an inherited RESPEAK_PACKS is unset unless the check's own --packs set it."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.user = os.path.join(self.tmp, "userhome")
        self.env = env_for_scripts(XDG_CACHE_HOME=os.path.join(self.tmp, "cache"),
                                   XDG_CONFIG_HOME=os.path.join(self.tmp, "xdg"),
                                   CLAUDE_CONFIG_DIR=self.user, RESPEAK_LOAD_MAX="100000")
        self.proj = os.path.join(self.tmp, "proj")
        write(os.path.join(self.proj, ".claude", "respeak", "config.yaml"),
              'version: 3\ngate: {enabled: true, include: ["**/*.md"], fail_on: error}\n')
        write(os.path.join(self.proj, "docs", "a.md"), "# A\n\nWe delve into the release.\n")
        write(os.path.join(self.proj, "docs", "b.md"), "# B\n\nThe zebra fixture is ready.\n")
        subprocess.run(["git", "init", "-q"], cwd=self.proj, check=True)
        subprocess.run(["git", "add", "docs", ".claude"], cwd=self.proj, check=True)
        subprocess.run(["git", "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-q",
                        "-m", "init"], cwd=self.proj, check=True)

    def check(self, *args, **env):
        e = dict(self.env)
        e.update(env)
        r = subprocess.run(["bash", CHECK, "--json"] + list(args), capture_output=True, text=True,
                           env=e, cwd=self.proj, timeout=scaled(60))
        try:
            files = {f["path"]: f["status"] for f in json.loads(r.stdout)["files"]}
        except ValueError:
            files = None
        return r, files

    def assert_baseline(self, r, files):
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(files, {"docs/a.md": "blocked", "docs/b.md": "pass"}, r.stdout + r.stderr)

    def test_the_baseline_blocks_delve(self):
        self.assert_baseline(*self.check())

    def test_an_inherited_respeak_packs_moves_no_verdict(self):
        self.assert_baseline(*self.check(RESPEAK_PACKS="core-clarity"))
        self.assert_baseline(*self.check(RESPEAK_PACKS="core-clarity,"))

    def test_the_checks_own_packs_flag_holds(self):
        r, files = self.check("--packs", "core-clarity")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(files, {"docs/a.md": "pass", "docs/b.md": "pass"})
        r = subprocess.run([LAUNCHER, "check", "--packs", "core-clarity"], capture_output=True,
                           text=True, env=self.env, cwd=self.proj, timeout=scaled(60))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_an_untracked_local_file_sets_no_packs(self):
        local = os.path.join(self.proj, ".claude", "respeak", "config.local.yaml")
        for text in ("style: {packs: [core-clarity]}\n", "style: {packs: []}\n",
                     "style: {packs: null}\n"):
            write(local, text)
            self.assert_baseline(*self.check())
            # a blocked file's lines name the key the committed verdict dropped
            r = subprocess.run(["bash", CHECK], capture_output=True, text=True, env=self.env,
                               cwd=self.proj, timeout=scaled(60))
            self.assertRegex(r.stdout, r"ignored \S*config\.local\.yaml\S* style\.packs \(committed\)", text)

    def test_a_user_layers_extra_corpora_moves_no_verdict(self):
        mine = os.path.join(self.tmp, "mine")
        write(os.path.join(mine, "banned-phrases.yaml"),
              "version: 1\ncategories:\n  mine:\n    entries:\n"
              "      - { phrase: zebra fixture, severity: error }\n")
        write(os.path.join(self.user, "respeak", "config.yaml"),
              "style: {extra_corpora: [%s]}\n" % mine)
        self.assert_baseline(*self.check())
        write(os.path.join(self.user, "respeak", "config.yaml"),
              "style: {extra_corpora: [%s]}\n" % os.path.join(self.tmp, "no-such-pack"))
        self.assert_baseline(*self.check())

    def test_the_committed_project_file_still_sets_the_packs(self):
        cfg = os.path.join(self.proj, ".claude", "respeak", "config.yaml")
        mine = os.path.join(self.tmp, "mine")
        write(os.path.join(mine, "banned-phrases.yaml"),
              "version: 1\ncategories:\n  mine:\n    entries:\n"
              "      - { phrase: zebra fixture, severity: error }\n")
        with open(cfg, "a", encoding="utf-8") as f:
            f.write("style: {packs: [core-clarity], extra_corpora: [%s]}\n" % mine)
        subprocess.run(["git", "add", cfg], cwd=self.proj, check=True)
        r, files = self.check()
        self.assertEqual(files, {"docs/a.md": "pass", "docs/b.md": "blocked"}, r.stdout + r.stderr)


class TestEmptySelection(unittest.TestCase):
    """R10 (review 1, F3): a selection that resolves to no pack is exit 2, in
    the launcher and the script alike."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.doc = write(os.path.join(self.tmp, "doc.md"), "# Doc\n\nWe delve into it. Feel free to ask.\n")
        self.env = env_for_scripts(XDG_CACHE_HOME=os.path.join(self.tmp, "cache"),
                                   XDG_CONFIG_HOME=os.path.join(self.tmp, "xdg"),
                                   CLAUDE_CONFIG_DIR=os.path.join(self.tmp, "no-user-config"),
                                   RESPEAK_LOAD_MAX="100000")

    def test_the_script_refuses_an_empty_packs_flag(self):
        for val in ("", ",", " ", " , "):
            r = measure([self.doc, "--json", "--packs", val])
            self.assertEqual(r.returncode, 2, "%r: %s" % (val, r.stdout + r.stderr))
            self.assertIn("no pack", r.stderr)

    def test_the_script_refuses_an_empty_environment_list(self):
        for val in (",", " "):
            r = measure([self.doc, "--json"], env=env_for_scripts(RESPEAK_PACKS=val))
            self.assertEqual(r.returncode, 2, "%r: %s" % (val, r.stdout + r.stderr))

    def test_the_script_refuses_an_empty_configured_list(self):
        for text in ("style:\n  packs: []\n", "style:\n  packs: null\n", "style:\n  packs: ''\n"):
            cfg = write(os.path.join(self.tmp, "cfg.yaml"), text)
            r = measure([self.doc, "--json", "--fail-on", "error", "--config", cfg])
            self.assertEqual(r.returncode, 2, "%r: %s" % (text, r.stdout + r.stderr))
            self.assertIn("no pack", r.stderr)

    def test_the_launcher_refuses_an_empty_packs_flag(self):
        for verb in ("measure", "check"):
            for val in ("", ",", " "):
                for form in (["--packs", val], ["--packs=" + val]):
                    args = [verb] + form + ([self.doc] if verb == "measure" else [])
                    r = subprocess.run([LAUNCHER] + args, capture_output=True, text=True,
                                       env=self.env, cwd=self.tmp, timeout=scaled(60))
                    self.assertEqual(r.returncode, 2, "%r: %s" % (args, r.stdout + r.stderr))
                    self.assertIn("no pack", r.stderr)

    def test_the_check_script_refuses_an_empty_packs_flag(self):
        for val in ("", ","):
            r = subprocess.run(["bash", CHECK, "--packs", val], capture_output=True, text=True,
                               env=self.env, cwd=self.tmp, timeout=scaled(60))
            self.assertEqual(r.returncode, 2, "%r: %s" % (val, r.stdout + r.stderr))


class TestRenderSetup(unittest.TestCase):
    """R11 (review 1, F4): render loads the selected packs once before its
    first narrator round and exits 2 on a setup error, with no runner started."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.prompts = os.path.join(self.tmp, "prompts.txt")
        self.user = os.path.join(self.tmp, "userhome")
        self.env = env_for_scripts(XDG_CACHE_HOME=os.path.join(self.tmp, "cache"),
                                   XDG_CONFIG_HOME=os.path.join(self.tmp, "xdg"),
                                   CLAUDE_CONFIG_DIR=self.user, RESPEAK_LOAD_MAX="100000",
                                   RESPEAK_RENDER_CMD=fake_runner(self.tmp),
                                   FAKE_PROMPTS=self.prompts, CLAUDE_PROJECT_DIR=self.tmp)
        self.src = write(os.path.join(self.tmp, "src.md"), "# Src\n\nWe delve into the release.\n")

    def render(self, *packs):
        out = os.path.join(self.tmp, "out.md")
        r = subprocess.run([LAUNCHER, "render"] + list(packs) +
                           ["--mode", "technical", "--source", self.src, "--out", out],
                           capture_output=True, text=True, env=self.env, cwd=self.tmp, timeout=scaled(60))
        return r

    def assert_refused(self, r):
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(self.prompts), "a runner was started")
        self.assertNotIn("style gate", r.stderr)

    def test_an_unknown_pack_is_exit_2_before_the_runner(self):
        r = self.render("--packs", "no-such-pack")
        self.assert_refused(r)
        self.assertIn("no-such-pack", r.stderr)

    def test_an_empty_selection_is_exit_2_before_the_runner(self):
        self.assert_refused(self.render("--packs", ","))

    def test_a_repeated_identity_is_exit_2_before_the_runner(self):
        dupe = os.path.join(self.tmp, "dupe")
        write(os.path.join(dupe, "banned-phrases.yaml"),
              "version: 1\ncategories:\n  pleasantries:\n    entries:\n"
              "      - { pattern: '\\bfeel free to\\b', severity: warn }\n")
        self.assert_refused(self.render("--packs", "core-clarity," + dupe))

    def test_a_user_extra_corpus_that_is_missing_is_exit_2_before_the_runner(self):
        write(os.path.join(self.user, "respeak", "config.yaml"),
              "style: {extra_corpora: [%s]}\n" % os.path.join(self.tmp, "no-such-folder"))
        self.assert_refused(self.render())

    def test_a_good_selection_still_renders(self):
        r = self.render("--packs", "core-clarity")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(os.path.exists(self.prompts))


if __name__ == "__main__":
    unittest.main()
