"""CM1 package boundary and cycle tests for packages/commons/lib/ (R1 to R4)."""

import ast
import importlib.util
import os
import sys
import sysconfig
import tempfile
import unittest
from pathlib import Path

COMMONS_LIB = Path(__file__).resolve().parents[1] / "lib"

# R1: one import order table for commons' three packages.
ALLOWED = {
    "agentik_term": frozenset(),
    "agentik_core": frozenset({"agentik_term"}),
    "agentik_gherkin": frozenset({"agentik_term"}),
}
OPTIONAL_PACKAGES = frozenset({"agentik_gherkin"})


def _is_stdlib(top_name):
    """True when `top_name` is a standard-library module (R2)."""
    if hasattr(sys, "stdlib_module_names"):
        return top_name in sys.stdlib_module_names
    if top_name in sys.builtin_module_names:
        return True
    try:
        spec = importlib.util.find_spec(top_name)
    except (ImportError, ValueError, AttributeError):
        return False
    if spec is None:
        return False
    if spec.origin in ("built-in", "frozen"):
        return True
    paths = sysconfig.get_paths()
    roots = {os.path.realpath(paths[k]) for k in ("stdlib", "platstdlib") if paths.get(k)}

    def _under_stdlib(path_str):
        real = os.path.realpath(path_str)
        parts = Path(real).parts
        if "site-packages" in parts or "dist-packages" in parts:
            return False
        return any(real == r or real.startswith(r.rstrip(os.sep) + os.sep) for r in roots)

    if isinstance(spec.origin, str):
        return _under_stdlib(spec.origin)
    if spec.submodule_search_locations:
        locs = list(spec.submodule_search_locations)
        return bool(locs) and all(_under_stdlib(loc) for loc in locs)
    return False


def _resolve_relative_name(base_parts, raw_name):
    """Resolve a dotted relative name like `.foo` against `base_parts`, or return None."""
    dots = 0
    while dots < len(raw_name) and raw_name[dots] == ".":
        dots += 1
    rest = raw_name[dots:]
    drop = dots - 1
    if drop > len(base_parts):
        return None
    kept = base_parts[: len(base_parts) - drop]
    if rest:
        kept = kept + rest.split(".")
    return ".".join(kept)


def _find_cycles(nodes, edges):
    """Return sorted cycle descriptions naming each cycle's modules in order (R3)."""
    seen_cycles = set()
    findings = []

    def _canonical(cycle_nodes):
        if not cycle_nodes:
            return ()
        best = min(range(len(cycle_nodes)), key=lambda i: cycle_nodes[i])
        return tuple(cycle_nodes[best:] + cycle_nodes[:best])

    # Run DFS from each node in deterministic order to enumerate elementary cycles.
    state = {}  # 0=unvisited, 1=on-stack, 2=done
    stack = []
    stack_pos = {}

    def _dfs(u):
        state[u] = 1
        stack_pos[u] = len(stack)
        stack.append(u)
        for v in edges.get(u, ()):
            st = state.get(v, 0)
            if st == 1:
                cycle = stack[stack_pos[v]:]
                canon = _canonical(cycle)
                if canon not in seen_cycles:
                    seen_cycles.add(canon)
                    chain = " -> ".join(list(canon) + [canon[0]])
                    findings.append(f"cycle: {chain}")
            elif st == 0:
                _dfs(v)
        stack.pop()
        del stack_pos[u]
        state[u] = 2

    for node in nodes:
        if state.get(node, 0) == 0:
            _dfs(node)
    return findings


def check_boundaries(lib_dir):
    """Return a list of boundary, dynamic-import, layout, or cycle findings under `lib_dir`."""
    lib_path = Path(lib_dir)
    findings = []

    if not lib_path.is_dir():
        return [f"lib folder missing: {lib_path}"]

    # R1: check top-level entries under lib/.
    for entry in sorted(lib_path.iterdir(), key=lambda p: p.name):
        if entry.name == "__pycache__":
            continue
        if entry.is_dir():
            if entry.name not in ALLOWED:
                findings.append(f"undeclared package under lib/: {entry.name}")
        elif entry.name.endswith(".py"):
            findings.append(f"lone module under lib/: {entry.name}")

    for pkg in sorted(ALLOWED):
        if not (lib_path / pkg).is_dir() and pkg not in OPTIONAL_PACKAGES:
            findings.append(f"missing package folder under lib/: {pkg}")

    # Discover all Python modules inside the declared packages.
    modules = {}
    for pkg in sorted(ALLOWED):
        pkg_dir = lib_path / pkg
        if not pkg_dir.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(pkg_dir):
            dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
            for fname in sorted(filenames):
                if not fname.endswith(".py"):
                    continue
                py_file = Path(dirpath) / fname
                rel = py_file.relative_to(lib_path)
                if fname == "__init__.py":
                    mod_name = ".".join(rel.parts[:-1])
                    pkg_parts = list(rel.parts[:-1])
                else:
                    mod_name = ".".join(list(rel.parts[:-1]) + [py_file.stem])
                    pkg_parts = list(rel.parts[:-1])
                modules[mod_name] = (pkg, pkg_parts, py_file)

    # R2: parse each module with ast (never importing or running it) and collect edges.
    edges = {m: [] for m in modules}
    for mod_name in sorted(modules):
        pkg, pkg_parts, py_file = modules[mod_name]
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))

        importlib_aliases = {"importlib"}
        import_module_aliases = {"import_module"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "importlib":
                        importlib_aliases.add(alias.asname or "importlib")
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "importlib":
                for alias in node.names:
                    if alias.name == "import_module":
                        import_module_aliases.add(alias.asname or "import_module")

        targets = []  # list of (module_name, lineno)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    targets.append((alias.name, node.lineno))
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    drop = node.level - 1
                    if drop > len(pkg_parts):
                        findings.append(
                            f"{mod_name}:{node.lineno}: relative import escapes lib/"
                        )
                        continue
                    base_parts = pkg_parts[: len(pkg_parts) - drop]
                    if node.module:
                        base_parts = base_parts + node.module.split(".")
                    base = ".".join(base_parts)
                else:
                    base = node.module or ""
                for alias in node.names:
                    if alias.name == "*":
                        if base:
                            targets.append((base, node.lineno))
                        continue
                    cand = f"{base}.{alias.name}" if base else alias.name
                    if cand in modules:
                        targets.append((cand, node.lineno))
                    elif base:
                        targets.append((base, node.lineno))
                    else:
                        targets.append((alias.name, node.lineno))
            elif isinstance(node, ast.Call):
                call_kind = None
                if isinstance(node.func, ast.Name):
                    if node.func.id == "__import__":
                        call_kind = "__import__"
                    elif node.func.id in import_module_aliases:
                        call_kind = "importlib.import_module"
                elif isinstance(node.func, ast.Attribute):
                    if node.func.attr == "__import__":
                        call_kind = "__import__"
                    elif node.func.attr == "import_module" and (
                        isinstance(node.func.value, ast.Name)
                        and node.func.value.id in importlib_aliases
                    ):
                        call_kind = "importlib.import_module"
                if call_kind is None:
                    continue
                name_arg = node.args[0] if node.args else None
                if name_arg is None:
                    for kw in node.keywords:
                        if kw.arg == "name":
                            name_arg = kw.value
                            break
                if (
                    isinstance(name_arg, ast.Constant)
                    and isinstance(name_arg.value, str)
                    and name_arg.value
                ):
                    raw = name_arg.value
                    if raw.startswith("."):
                        pkg_arg = node.args[1] if len(node.args) >= 2 else None
                        if pkg_arg is None:
                            for kw in node.keywords:
                                if kw.arg == "package":
                                    pkg_arg = kw.value
                                    break
                        if isinstance(pkg_arg, ast.Constant) and isinstance(pkg_arg.value, str):
                            resolved = _resolve_relative_name(pkg_arg.value.split("."), raw)
                            if resolved:
                                targets.append((resolved, node.lineno))
                            else:
                                findings.append(
                                    f"{mod_name}:{node.lineno}: invalid relative {call_kind}({raw!r})"
                                )
                        else:
                            findings.append(
                                f"{mod_name}:{node.lineno}: dynamic {call_kind} with non-literal package"
                            )
                    else:
                        targets.append((raw, node.lineno))
                else:
                    findings.append(
                        f"{mod_name}:{node.lineno}: dynamic {call_kind} with non-literal argument"
                    )

        seen_edges = set()
        for target, lineno in targets:
            top = target.split(".")[0]
            if top == pkg:
                pass
            elif top in ALLOWED:
                if top not in ALLOWED[pkg]:
                    findings.append(
                        f"{mod_name}:{lineno}: {pkg} may not import {target}"
                    )
            elif not _is_stdlib(top):
                findings.append(
                    f"{mod_name}:{lineno}: non-stdlib import {target} in {pkg}"
                )
            if target in modules and target not in seen_edges:
                seen_edges.add(target)
                edges[mod_name].append(target)

    # R3: cycle detection across the three packages' module graph.
    for mod_name in edges:
        edges[mod_name].sort()
    findings.extend(_find_cycles(sorted(modules), edges))
    return findings


def _write(root, rel, text):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _make_base_tree(root, include_gherkin=False):
    _write(root, "agentik_term/__init__.py", '"""term."""\n')
    _write(root, "agentik_term/catalogue.py", "import os\n")
    _write(root, "agentik_term/term.py", "import sys\nfrom . import catalogue\n")
    _write(root, "agentik_core/__init__.py", '"""core."""\n')
    _write(root, "agentik_core/settle.py", "import os\n")
    _write(root, "agentik_core/ancestry.py", "from agentik_core.settle import os as _os\n")
    if include_gherkin:
        _write(root, "agentik_gherkin/__init__.py", '"""gherkin."""\n')
        _write(root, "agentik_gherkin/runner.py", "import agentik_term\n")


class RealLibBoundariesTest(unittest.TestCase):
    """R1 to R3 on the repository's real packages/commons/lib/ tree."""

    def test_real_commons_lib_has_no_findings(self):
        self.assertEqual(check_boundaries(COMMONS_LIB), [])


class PlantedTreesTest(unittest.TestCase):
    """R4: prove the checker on planted trees under temp folders."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = Path(self.tmp.name) / "lib"
        self.lib.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_clean_planted_three_packages(self):
        _make_base_tree(self.lib, include_gherkin=True)
        _write(self.lib, "agentik_core/printer.py", "from agentik_term import term\n")
        _write(self.lib, "agentik_gherkin/out.py", "from agentik_term.catalogue import os as _o\n")
        self.assertEqual(check_boundaries(self.lib), [])

    def test_term_importing_core_top_level(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_term/bad.py", "import agentik_core\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for agentik_term -> agentik_core")
        self.assertTrue(any("agentik_core" in f for f in findings), findings)

    def test_term_importing_core_inside_function(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_term/bad.py",
               "def helper():\n    from agentik_core import settle\n    return settle\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for function-body import")
        self.assertTrue(any("agentik_core" in f for f in findings), findings)

    def test_term_importing_core_in_type_checking(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_term/bad.py",
               "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import agentik_core.settle\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for TYPE_CHECKING import")
        self.assertTrue(any("agentik_core" in f for f in findings), findings)

    def test_core_importing_gherkin(self):
        _make_base_tree(self.lib, include_gherkin=True)
        _write(self.lib, "agentik_core/bad.py", "import agentik_gherkin\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for agentik_core -> agentik_gherkin")
        self.assertTrue(any("agentik_gherkin" in f for f in findings), findings)

    def test_two_module_cycle_in_core_by_relative_import(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_core/alpha.py", "from . import beta\n")
        _write(self.lib, "agentik_core/beta.py", "from . import alpha\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected cycle finding")
        self.assertTrue(
            any("agentik_core.alpha" in f and "agentik_core.beta" in f for f in findings),
            findings,
        )

    def test_cycle_through_init(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_core/__init__.py", "from . import loop\nVALUE = 1\n")
        _write(self.lib, "agentik_core/loop.py", "from . import VALUE\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected cycle through __init__.py")
        self.assertTrue(
            any("agentik_core" in f and "agentik_core.loop" in f for f in findings),
            findings,
        )

    def test_importlib_import_module_forbidden(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_term/dyn.py",
               'import importlib\ndef f():\n    return importlib.import_module("agentik_core.x")\n')
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for importlib.import_module")
        self.assertTrue(any("agentik_core" in f for f in findings), findings)

    def test_dunder_import_with_non_literal(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_core/dyn.py", "def f(name):\n    return __import__(name)\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for dynamic __import__(name)")
        self.assertTrue(any("__import__" in f for f in findings), findings)

    def test_third_party_import(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_core/third.py", "import yaml\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for third-party import yaml")
        self.assertTrue(any("yaml" in f for f in findings), findings)

    def test_undeclared_package_under_lib(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_extra/__init__.py", "")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for undeclared package")
        self.assertTrue(any("agentik_extra" in f for f in findings), findings)

    def test_lone_module_under_lib(self):
        _make_base_tree(self.lib)
        _write(self.lib, "stray.py", "import os\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for lone module under lib/")
        self.assertTrue(any("stray.py" in f for f in findings), findings)

    def test_missing_required_package_is_finding(self):
        _write(self.lib, "agentik_term/__init__.py", "")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding when agentik_core is missing")
        self.assertTrue(any("agentik_core" in f for f in findings), findings)


if __name__ == "__main__":
    unittest.main()
