"""Track 8C.3 Phase D platform-compatibility verification.

Verifies, with real subprocess evidence on the host platform:
1. Production and benchmark modules import cleanly with ``winreg`` blocked.
2. ``studio.bambu`` registry discovery degrades gracefully without winreg.
3. Benchmark entry points use the portable ``sys.executable`` interpreter.
4. The CI workflow declares the ubuntu/windows matrix (hosted GitHub Actions
   itself is NOT executed locally; this is recorded honestly).
"""
from __future__ import annotations

import argparse
import ast
import json
import platform
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports" / "track8c3_platform_compatibility.json"

IMPORT_MODULES = (
    "studio.evidence",
    "studio.optimizer",
    "studio.optimizer.router",
    "studio.optimizer.space",
    "studio.bambu",
    "studio.slicer",
    "studio.revisions",
    "studio.observation.health",
    "studio.resources",
    "benchmarks.track7e2",
    "benchmarks.track8c2",
    "benchmarks.track8c3",
)


def _subprocess_import_check(module: str) -> dict:
    """Import one module in a clean subprocess with winreg hard-blocked."""
    code = (
        "import sys; sys.modules['winreg'] = None; "
        f"import importlib; importlib.import_module({module!r}); print('IMPORT_OK')"
    )
    started = time.perf_counter()
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True, text=True, cwd=ROOT, timeout=180,
    )
    return {
        "module": module,
        "exit_code": completed.returncode,
        "imported": completed.returncode == 0 and "IMPORT_OK" in completed.stdout,
        "stderr_tail": completed.stderr.strip()[-400:] if completed.returncode else "",
        "duration_s": round(time.perf_counter() - started, 3),
    }


def _registry_graceful_check() -> dict:
    """`studio.bambu` must return empty registry candidates without winreg."""
    code = (
        "import sys; sys.modules['winreg'] = None; "
        "import studio.bambu as b; "
        "assert b._registry_candidates() == [], 'registry candidates not empty without winreg'; "
        "print('REGISTRY_GRACEFUL')"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True, text=True, cwd=ROOT, timeout=120,
    )
    return {
        "exit_code": completed.returncode,
        "graceful": completed.returncode == 0 and "REGISTRY_GRACEFUL" in completed.stdout,
        "stderr_tail": completed.stderr.strip()[-400:] if completed.returncode else "",
    }


SCAN_ROOTS = (
    "benchmarks/track8c2",
    "benchmarks/track8c3",
    "benchmarks/track8c3b",
    "benchmarks/track8c3c",
    "benchmarks/track8c4",
    "benchmarks/track8c4b",
    "benchmarks/track8c4c",
    "benchmarks/track8c4d",
)
_INTERPRETER_RE = re.compile(r"(?:\.venv)|(?:python\.exe)|(?:Scripts[/\\\\]python)", re.I)
_SUBPROCESS_FUNCS = {"run", "Popen", "call", "check_call", "check_output"}


def _joined_string(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            else:
                return None
        return "".join(parts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _joined_string(node.left)
        right = _joined_string(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def audit_source_for_interpreter_paths(source: str, *, filename: str = "<mem>") -> list[dict[str, Any]]:
    """Flag executable interpreter paths. Docstrings and inert records are ignored."""
    import ast

    findings: list[dict[str, Any]] = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [{"file": filename, "line": exc.lineno or 0, "text": f"syntax_error:{exc.msg}", "kind": "syntax_error"}]

    assigned: dict[str, tuple[int, str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            value = _joined_string(node.value)
            if value and _INTERPRETER_RE.search(value):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        assigned[target.id] = (node.lineno, value)
        if isinstance(node, ast.Call) and _call_name(node) in _SUBPROCESS_FUNCS:
            blobs: list[tuple[int, str]] = []
            for arg in list(node.args) + [kw.value for kw in node.keywords]:
                text = _joined_string(arg)
                if text:
                    blobs.append((getattr(arg, "lineno", node.lineno), text))
                elif isinstance(arg, (ast.List, ast.Tuple)):
                    for elt in arg.elts:
                        piece = _joined_string(elt)
                        if piece:
                            blobs.append((getattr(elt, "lineno", node.lineno), piece))
                        elif isinstance(elt, ast.Name) and elt.id in assigned:
                            blobs.append((elt.lineno, assigned[elt.id][1]))
                        elif isinstance(elt, ast.Call) and isinstance(elt.func, ast.Name) and elt.func.id == "str" and elt.args:
                            inner = elt.args[0]
                            if isinstance(inner, ast.Name) and inner.id in assigned:
                                blobs.append((elt.lineno, assigned[inner.id][1]))
                            piece = _joined_string(inner)
                            if piece:
                                blobs.append((getattr(inner, "lineno", node.lineno), piece))
                elif isinstance(arg, ast.Name) and arg.id in assigned:
                    blobs.append((arg.lineno, assigned[arg.id][1]))
            for lineno, text in blobs:
                if _INTERPRETER_RE.search(text) and "sys.executable" not in text:
                    findings.append({
                        "file": filename,
                        "line": lineno,
                        "text": text[:160],
                        "kind": "executable_interpreter_path",
                    })
    return findings


def _portable_interpreter_audit() -> dict:
    """Scan benchmark entry points for executable hardcoded interpreter paths."""
    import ast  # noqa: F401  used by audit_source_for_interpreter_paths
    findings = []
    for rel in SCAN_ROOTS:
        base = ROOT / rel
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.py")):
            if path.resolve() == Path(__file__).resolve():
                continue
            source = path.read_text(encoding="utf-8")
            for row in audit_source_for_interpreter_paths(source, filename=str(path.relative_to(ROOT)).replace("\\", "/")):
                findings.append(row)
                print(f"INTERPRETER_PATH {row['file']}:{row['line']}: {row['text']}")
    mutation = ROOT / "benchmarks" / "track8c2" / "verifier_mutation_testing.py"
    uses_sys_executable = "PYTHON = Path(sys.executable)" in mutation.read_text(encoding="utf-8")
    return {
        "verifier_mutation_testing_uses_sys_executable": uses_sys_executable,
        "hardcoded_windows_interpreter_references": findings,
        "clean": uses_sys_executable and not findings,
        "scan_roots": list(SCAN_ROOTS),
    }


def _ci_workflow_audit() -> dict:
    path = ROOT / ".github" / "workflows" / "verify-evidence.yml"
    if not path.is_file():
        return {"exists": False, "matrix_complete": False, "hosted_actions_executed": False}
    text = path.read_text(encoding="utf-8")
    checks = {
        "ubuntu_latest": "ubuntu-latest" in text,
        "windows_latest": "windows-latest" in text,
        "cross_platform_import_check": "CROSS_PLATFORM_IMPORTS_OK" in text,
        "evidence_regression": "tests/evidence/" in text,
        "cross_field_regression": "test_cross_field_invariants" in text,
        "deterministic_mutations": "deterministic_mutations.py" in text,
        "verifier_mutation_testing": "verifier_mutation_testing.py" in text,
    }
    return {
        "exists": True,
        "checks": checks,
        "matrix_complete": all(checks.values()),
        "hosted_actions_executed": False,
        "note": "Hosted GitHub Actions was NOT executed locally; this audit verifies workflow file content only.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-ci-check", action="store_true", help="Do not fail the report when CI matrix audit is incomplete")
    args = parser.parse_args()

    started = time.perf_counter()
    import_results = [_subprocess_import_check(module) for module in IMPORT_MODULES]
    registry = _registry_graceful_check()
    interpreter = _portable_interpreter_audit()
    ci = _ci_workflow_audit()

    imports_ok = all(row["imported"] for row in import_results)
    report = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "host_platform": platform.platform(),
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "import_checks_winreg_blocked": import_results,
        "all_imports_ok_without_winreg": imports_ok,
        "registry_discovery_graceful_without_winreg": registry,
        "portable_interpreter_audit": interpreter,
        "ci_workflow_audit": ci,
        "ci_executed_on_hosted_runners": False,
        "duration_s": round(time.perf_counter() - started, 3),
    }
    ok = imports_ok and registry["graceful"] and interpreter["clean"] and (ci.get("matrix_complete") or args.skip_ci_check)
    report["overall_ok"] = bool(ok)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "overall_ok": report["overall_ok"],
        "imports_ok": imports_ok,
        "import_count": len(import_results),
        "registry_graceful": registry["graceful"],
        "interpreter_audit_clean": interpreter["clean"],
        "ci_matrix_complete": ci.get("matrix_complete"),
        "ci_executed_on_hosted_runners": False,
        "duration_s": report["duration_s"],
    }, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
