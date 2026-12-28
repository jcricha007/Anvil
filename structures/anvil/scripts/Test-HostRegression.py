"""Run the complete host suite and retain bounded, source-bound evidence.

Run with the intended host Python. This does not install packages or qualify
external solvers; optional/native skips remain visible in the report.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


def source_inventory(root: Path) -> dict[str, str]:
    files = [root / "pyproject.toml"]
    for directory in ("src", "tests", "scripts", "examples"):
        files.extend(path for path in (root / directory).rglob("*")
                     if path.is_file() and not any(part.startswith(".") or part == "__pycache__"
                                                  for part in path.relative_to(root).parts)
                     and path.suffix not in (".pyc", ".pyo"))
    return {str(path.relative_to(root)).replace("\\", "/"): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(set(files))}


def read_results(path: Path) -> dict:
    tree = ET.parse(path)
    cases = list(tree.iter("testcase"))
    failures = sum(case.find("failure") is not None for case in cases)
    errors = sum(case.find("error") is not None for case in cases)
    skipped = [dict(name=case.get("classname", "") + "::" + case.get("name", ""),
                    reason=case.find("skipped").get("message", ""))
               for case in cases if case.find("skipped") is not None]
    # Collection errors can be represented as suite-level errors by other pytest versions.
    declared_errors = sum(int(suite.get("errors", "0")) for suite in tree.iter("testsuite"))
    errors = max(errors, declared_errors)
    suites = list(tree.iter("testsuite"))
    declared_failures = sum(int(suite.get("failures", "0")) for suite in suites)
    failures = max(failures, declared_failures)
    # Pytest writes flat suites. A mismatch is incomplete evidence, not a pass.
    for suite in suites:
        if suite.get("tests") is not None and int(suite.get("tests")) != len(list(suite.iter("testcase"))):
            raise ValueError("JUnit declared test count does not match testcase records")
    return dict(total=len(cases), failures=failures, errors=errors,
                skipped=len(skipped), passed=len(cases) - failures - errors - len(skipped),
                skip_reasons=skipped)


def run(root: Path, output: Path, timeout: int = 3600) -> dict:
    output = output.resolve()
    # Never overwrite a previous report, including an interrupted run.
    output.mkdir(parents=True, exist_ok=False)
    summary = dict(schema_version=1, status="running", started_at=datetime.now(timezone.utc).isoformat(),
                   python=sys.executable, python_version=sys.version, source_root=str(root.resolve()),
                   scope="complete host regression; skipped native/desktop checks are not qualified",
                   native_qualification_claimed=False)
    start = time.monotonic()
    try:
        before = source_inventory(root)
        summary["source_files"] = before
        for label, args in (("commit", ["rev-parse", "HEAD"]), ("working_tree", ["status", "--porcelain", "--", "."])):
            try:
                result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)
                summary[label] = result.stdout.strip() if result.returncode == 0 else None
            except FileNotFoundError:
                summary[label] = None
        dependencies = {}
        for name in ("pytest", "numpy", "pydantic", "matplotlib", "scipy"):
            module = importlib.import_module(name)
            dependencies[name] = getattr(module, "__version__", "unknown")
        summary["dependencies"] = dependencies
        env = os.environ.copy()
        # Prevent inherited selection flags from silently turning this into a focused run.
        env.pop("PYTEST_ADDOPTS", None)
        env["PYTHONPATH"] = str((root / "src").resolve())
        env["MPLBACKEND"] = "Agg"
        env["QT_QPA_PLATFORM"] = "offscreen"
        summary["native_and_desktop_opt_ins"] = {name: value for name, value in env.items()
                                                 if name.startswith("ANVIL_") and name.endswith("_TEST")}
        command = [sys.executable, "-m", "pytest", str(root / "tests"), "-ra",
                   "-o", "addopts=", "--junitxml=" + str(output / "pytest.xml")]
        summary["command"] = command
        with (output / "pytest.log").open("w", encoding="utf-8") as log:
            result = subprocess.run(command, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT,
                                    timeout=timeout, check=False)
        summary["exit_code"] = result.returncode
        counts = read_results(output / "pytest.xml")
        summary["results"] = counts
        summary["source_unchanged"] = source_inventory(root) == before
        summary["status"] = ("host_regression_passed" if result.returncode == 0 and counts["passed"] > 0
                             and counts["failures"] == counts["errors"] == 0 and summary["source_unchanged"]
                             else "failed")
    except Exception as exc:
        summary["status"] = "failed"
        summary["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        summary["elapsed_seconds"] = round(time.monotonic() - start, 3)
        summary["finished_at"] = datetime.now(timezone.utc).isoformat()
        (output / "regression-summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New evidence directory; must not already exist")
    parser.add_argument("--timeout", type=int, default=3600, help="pytest process timeout in seconds (1..14400)")
    args = parser.parse_args()
    if not 1 <= args.timeout <= 14400:
        parser.error("timeout must be 1..14400 seconds")
    try:
        summary = run(ROOT, args.output, args.timeout)
    except OSError as exc:
        parser.exit(1, f"Cannot create evidence directory: {exc}\n")
    print(f"{summary['status']}: {args.output.resolve() / 'regression-summary.json'}")
    return 0 if summary["status"] == "host_regression_passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
