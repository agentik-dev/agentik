"""Local review packets for respeak-measure. No renderer, provider or gate runs here."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path

SCHEMA = "respeak.review/1"
AXES = ("reader_fit", "order", "wording", "voice")
CHECKS = ("facts", "reader_success")


def _resolver():
    path = Path(__file__).with_name("respeak-config.py")
    spec = importlib.util.spec_from_file_location("respeak_config", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _hash(value):
    if not isinstance(value, bytes):
        value = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    return hashlib.sha256(value).hexdigest()


def _shared(cfg, target, project):
    """Use the resolver's merge, scopes and profile expansion without opening private layers."""
    root = Path(cfg.DEFAULT_PLUGIN_ROOT)
    defaults = root / "config/respeak.config.yaml"
    layers = [("plugin", defaults, root), ("project", project / cfg.PROJECT_REL, project)]
    for base in reversed(target.parents):
        if base == project or project in base.parents:
            layers.append(("folder", base / cfg.FOLDER_FILE, base))
    config, origins, applied, warnings = {}, {}, [], []
    for kind, path, base in layers:
        if kind != "plugin" and not path.is_file():
            continue
        if path.resolve() != path:
            raise ValueError("shared review needs local policy files without links")
        name = "plugin" if kind == "plugin" else str(path.relative_to(project))
        layer = cfg.file_layer(kind, str(path), str(base), warnings)
        if not layer.present:
            raise ValueError(f"missing or malformed review configuration in {name}")
        layer.label = name
        cfg.apply_layer(config, origins, layer, layer.data, str(target), warnings, applied)
    return cfg.Resolution(config, origins, warnings, [], applied, str(project), str(target), str(root))


def _policy(scan, target, shared):
    cfg = _resolver()
    if shared:
        # The user-root guard needs the person's config folder, and nothing else of the
        # environment may choose the shared project (review of the second batch, F1).
        cfgdir = os.environ.get("CLAUDE_CONFIG_DIR")
        project, _ = cfg.find_project(None, {"CLAUDE_CONFIG_DIR": cfgdir} if cfgdir else {}, str(target))
        root = Path(project) if project else target.parent
        res = _shared(cfg, target, root)
    else:
        res = cfg.resolve(target=str(target))
        root = Path(res.project) if res.project else target.parent
    if res.warnings:
        raise ValueError("review configuration needs attention: " + res.warnings[0])
    config = res.config
    narrative = config["narrative"]
    if narrative.get("default_mode") not in ("eli5", "technical", "bluf"):
        raise ValueError("unknown narrative.default_mode")
    dirs = scan.selected_packs(None, config, shared_root=res.plugin_root if shared else None)
    corpus = scan.load_packs(dirs)
    name = os.path.relpath(target, root)
    vocab = config.get("style", {}).get("vocabulary")
    if shared:
        if vocab:
            vocab = root / vocab
        else:
            vocab = next((p / scan.VOCABULARY_REL for p in target.parents
                          if (p == root or root in p.parents) and (p / scan.VOCABULARY_REL).is_file()), None)
        if vocab and (root not in vocab.parents or vocab.resolve() != vocab):
            raise ValueError("shared vocabulary must be inside the project without links")
    elif not vocab:
        vocab = scan.discover_vocabulary(str(target))
    if vocab:
        corpus = scan.corpus_with_vocabulary(corpus, scan.load_vocabulary(str(vocab)), name)
    policy = {
        "scope": "shared" if shared else "effective",
        "private": not shared,
        "layers": [res.short(layer.label) for layer in res.applied],
        "origins": {k: res.short(v) for k, v in res.origins.items()
                    if k.startswith("narrative.") or k in ("style.packs", "style.extra_corpora")},
        "narrative": narrative,
        "packs": [Path(d).name for d in dirs],
        "vocabulary": os.path.relpath(vocab, root) if vocab else None,
        "corpus_sha256": _hash(corpus),
    }
    if not shared and os.environ.get(scan.PACKS_ENV):
        policy["origins"]["style.packs"] = scan.PACKS_ENV
    policy["sha256"] = _hash([policy, config, scan.get_budgets(config)])
    return policy, config, corpus, name


def _unique(items):
    value = {}
    for key, item in items:
        if key in value:
            raise ValueError("duplicate field in judgment")
        value[key] = item
    return value


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _entry(axis, entry, lines):
    """An abstention has no score. A verdict needs exact, one-based inclusive source lines."""
    if not isinstance(entry, dict) or not _text(entry.get("reason")):
        raise ValueError(f"{axis} needs a reason")
    decision = entry.get("decision")
    if decision == "unreviewed" and set(entry) == {"decision", "reason"}:
        return
    choices = ("keep", "edit") if axis in AXES else ("passed", "failed")
    if decision not in choices:
        raise ValueError(f"invalid {axis} decision")
    keys = {"decision", "reason", "confidence", "first_line", "last_line", "quote"}
    if decision == "edit":
        keys.add("edit")
        if not _text(entry.get("edit")):
            raise ValueError(f"{axis} needs the smallest useful edit")
    if axis in CHECKS:
        keys.add("evidence")
        if not _text(entry.get("evidence")):
            raise ValueError(f"{axis} needs independent evidence")
    if set(entry) != keys:
        raise ValueError(f"unexpected or missing fields for {axis}")
    confidence = entry["confidence"]
    if type(confidence) not in (int, float) or not 0 <= confidence <= 1:
        raise ValueError(f"{axis} confidence must be between 0 and 1")
    start, stop = entry["first_line"], entry["last_line"]
    if (type(start) is not int or type(stop) is not int or not 1 <= start <= stop <= len(lines)
            or not _text(entry["quote"]) or entry["quote"] != "\n".join(lines[start - 1:stop])):
        raise ValueError(f"{axis} quote does not match the source lines")


def _review(binding, path, text):
    missing = {"decision": "unreviewed", "reason": "No independent evidence supplied"}
    entries = {axis: missing.copy() for axis in AXES + CHECKS}
    report = {"schema": SCHEMA, "binding": binding, "evaluator": None, "assessments": entries}
    if path is None:
        return report
    data = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_unique)
    if not isinstance(data, dict) or set(data) != set(report) or data["schema"] != SCHEMA:
        raise ValueError("expected a review object with schema " + SCHEMA)
    if data["binding"] != binding:
        raise ValueError("judgment does not match the document, policy or brief")
    judge = data["evaluator"]
    if (not isinstance(judge, dict) or set(judge) != {"name", "version", "method"}
            or not all(_text(x) for x in judge.values())):
        raise ValueError("evaluator needs name, version and method")
    given = data["assessments"]
    if not isinstance(given, dict) or not given.keys() <= entries.keys():
        raise ValueError("unknown assessment axis")
    lines = text.split("\n")
    for axis, entry in given.items():
        _entry(axis, entry, lines)
        entries[axis] = entry
    report["evaluator"] = judge
    return report


def assess(parser, argv, scan):
    parser.add_argument("doc", type=Path)
    parser.add_argument("--review", choices=("shared", "effective"), required=True)
    parser.add_argument("--genre", required=True)
    parser.add_argument("--audience")
    parser.add_argument("--judgment")
    args = parser.parse_args(argv)
    if not args.doc.is_file():
        raise ValueError("review needs one saved document")
    target = args.doc.resolve()
    raw = target.read_bytes()
    text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    policy, config, corpus, name = _policy(scan, target, args.review == "shared")
    audience = policy["narrative"].get("profile") if args.audience is None else args.audience
    if not _text(audience) or not _text(args.genre):
        raise ValueError("review needs a nonempty audience and genre")
    binding = {"file_sha256": _hash(raw), "policy_sha256": policy["sha256"],
               "audience": audience, "genre": args.genre}
    review = _review(binding, args.judgment, text)
    return {"schema": SCHEMA, "advisory": True, "policy": policy, "review": review,
            "measurement": scan.measure(name, corpus, config, 25, source=text)}
