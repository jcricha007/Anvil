"""Run each test module in a fresh interpreter and retain every outcome.

This avoids sharing Tk/Qt state and native DLL initialization order between
unrelated tests. It does not qualify skipped native checks or suppress failures.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('anvil_host_evidence', ROOT/'scripts/Test-HostRegression.py')
evidence = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(evidence)


def test_modules(root, include_skyfall=False):
    suites = [root/'tests']
    if include_skyfall:
        suites.append(root.parents[1]/'software/skyfall/tests')
    modules = sorted({p.resolve() for folder in suites for pattern in ('test_*.py', '*_test.py')
                      for p in folder.rglob(pattern)})
    if not modules:
        raise ValueError('No test modules found.')
    return modules


def environment(root):
    env = os.environ.copy()
    for name in ('PYTEST_ADDOPTS', 'PYTEST_CURRENT_TEST', 'PYVISTA_OFF_SCREEN'):
        env.pop(name, None)
    repository = root.parents[1]
    candidates = [root/'src', repository/'aero/whisper/src', repository/'software/skyfall',
                  repository/'software/owned-process/src']
    env['PYTHONPATH'] = os.pathsep.join(str(path.resolve()) for path in candidates if path.is_dir())
    env['MPLBACKEND'] = 'Agg'
    env['QT_QPA_PLATFORM'] = 'windows' if sys.platform == 'win32' else 'offscreen'
    env['OPENBLAS_NUM_THREADS'] = env['OMP_NUM_THREADS'] = '1'
    return env


def combine_results(counts):
    result = {key: sum(row.get(key, 0) for row in counts)
              for key in ('total', 'passed', 'failures', 'errors', 'skipped')}
    result['skip_reasons'] = [reason for row in counts for reason in row.get('skip_reasons', [])]
    return result


def collect_tk_cases(root, path, output, label, env, timeout):
    target = output/(label+'.collection.json')
    command = [sys.executable, '-u', str(ROOT/'scripts/_pytest_native_bootstrap.py'), str(path),
               '--collect-only', '-q', '-o', 'addopts=', '--anvil-collect-json', str(target)]
    with (output/(label+'.collection.log')).open('w', encoding='utf-8') as log:
        completed = subprocess.run(command, cwd=root, env=env, stdout=log,
            stderr=subprocess.STDOUT, timeout=timeout, check=False)
    if completed.returncode != 0:
        raise RuntimeError(f'Per-case test collection failed with status {completed.returncode}.')
    nodes = json.loads(target.read_text(encoding='utf-8'))
    collection_root = root if path.is_relative_to(root) else root.parents[1]
    prefix = path.relative_to(collection_root).as_posix()+'::'
    if (not isinstance(nodes, list) or not nodes or len(set(nodes)) != len(nodes)
            or any(not isinstance(node, str) or not node.startswith(prefix) for node in nodes)):
        raise ValueError('Per-case test collection returned an invalid or empty inventory.')
    return nodes, command


def run(root, output, *, selected=(), isolated=(), include_skyfall=False, timeout=3600, module_timeout=300):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    summary = dict(schema_version=1, status='running', source_root=str(root.resolve()),
        started_at=datetime.now(timezone.utc).isoformat(), python=sys.executable,
        python_version=sys.version, native_qualification_claimed=False,
        isolation='fresh interpreter per module; per collected case for designated lifecycle modules', modules=[])
    started = time.monotonic()
    try:
        discovered = test_modules(root, include_skyfall)
        modules = [Path(path).resolve() for path in selected] if selected else discovered
        if len(set(modules)) != len(modules) or any(path not in discovered for path in modules):
            raise ValueError('Select unique test files from the discovered suite inventory.')
        isolated_paths = [Path(path).resolve() for path in isolated]
        if len(set(isolated_paths)) != len(isolated_paths) or any(path not in modules for path in isolated_paths):
            raise ValueError('Isolate unique test files selected for this regression.')
        isolated_paths = set(isolated_paths) | {
            (root/'tests/test_gui_workflow.py').resolve(),
            (root/'tests/test_solids_gui.py').resolve(),
        }
        summary['selected_modules'] = [str(path) for path in modules]
        summary['per_case_modules'] = [str(path) for path in modules if path in isolated_paths]
        summary['scope'] = ('focused module regression' if selected else
                            'complete ANVIL and SKYFALL module inventory' if include_skyfall else
                            'complete ANVIL module inventory')
        summary['full_inventory_selected'] = set(modules) == set(discovered)
        summary['discovered_modules'] = [str(path) for path in discovered]
        before = evidence.source_inventory(root)
        summary['source_files'] = before
        if include_skyfall:
            skyfall = root.parents[1]/'software/skyfall'
            # Bind sibling Python implementation and tests without assuming an
            # ANVIL-style package layout or pyproject file exists there.
            summary['skyfall_source_files'] = {str(p.relative_to(skyfall)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in skyfall.rglob('*.py') if '__pycache__' not in p.parts}
        env = environment(root)
        (output/'tmp').mkdir()
        summary['native_and_desktop_opt_ins'] = {k: v for k, v in env.items()
                                               if k.startswith('ANVIL_') and k.endswith('_TEST')}
        for index, path in enumerate(modules):
            remaining = timeout-(time.monotonic()-started)
            if remaining <= 0:
                raise TimeoutError('Total regression time budget expired; remaining modules were not run.')
            label = f'{index:03d}-{path.stem}'
            row = dict(module=str(path), status='running', processes=[])
            summary['modules'].append(row)
            began = time.monotonic()
            try:
                # Recreating many Tcl interpreters in one Windows process can
                # fail even after main-thread GC. Preserve each collected case
                # in a fresh process for this legacy desktop lifecycle module.
                selectors = [str(path)]
                if path in isolated_paths:
                    selectors, row['collection_command'] = collect_tk_cases(
                        root, path, output, label, env, min(module_timeout, remaining))
                    row['collected_case_ids'] = selectors
                    if not path.is_relative_to(root):
                        selectors = [str(root.parents[1]/node) for node in selectors]
                for case_index, selector in enumerate(selectors):
                    part = label if len(selectors) == 1 else label+f'-case-{case_index:03d}'
                    xml = output/(part+'.xml')
                    command = [sys.executable, '-u', str(ROOT/'scripts/_pytest_native_bootstrap.py'), selector,
                               '-ra', '-o', 'addopts=', '--junitxml='+str(xml),
                               '--basetemp='+str(output/'tmp'/f'{index:03d}-{case_index:03d}')]
                    if sys.platform == 'win32':
                        # Keep the native STEP writer's Windows handles valid.
                        # Its output still goes to the per-process log.
                        command.append('--capture=sys')
                    process = dict(command=command)
                    row['processes'].append(process)
                    remaining = timeout-(time.monotonic()-started)
                    if remaining <= 0: raise TimeoutError('Total regression time budget expired.')
                    with (output/(part+'.log')).open('w', encoding='utf-8') as log:
                        completed = subprocess.run(command, cwd=root, env=env, stdout=log,
                            stderr=subprocess.STDOUT, timeout=min(module_timeout, remaining), check=False)
                    process['exit_code'] = completed.returncode
                    process['results'] = evidence.read_results(xml)
                counts = row['results'] = combine_results([p['results'] for p in row['processes']])
                row['status'] = ('passed' if all(p['exit_code'] == 0 and p['results']['total'] > 0 for p in row['processes'])
                                 and counts['failures'] == counts['errors'] == 0 else 'failed')
            except Exception as exc:
                row.update(status='failed', error=f'{type(exc).__name__}: {exc}')
                if isinstance(exc, subprocess.TimeoutExpired):
                    row['elapsed_seconds'] = round(time.monotonic()-began, 3)
                    # A timed-out test module may have been exercising native
                    # children. Preserve evidence and stop the campaign rather
                    # than assume the runtime is clean for the next module.
                    raise
            row['elapsed_seconds'] = round(time.monotonic()-began, 3)
            print(f'{index+1}/{len(modules)} {path.name}: {row["status"]}', flush=True)
            # Preserve progress even if a later native process crashes/hangs.
            (output/'regression-summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
        summary['source_unchanged'] = evidence.source_inventory(root) == before
        if include_skyfall:
            summary['source_unchanged'] &= summary['skyfall_source_files'] == {
                str(p.relative_to(skyfall)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in skyfall.rglob('*.py') if '__pycache__' not in p.parts}
        counts = [row.get('results', {}) for row in summary['modules']]
        summary['results'] = combine_results(counts)
        summary['status'] = ('regression_passed' if summary['source_unchanged'] and
                             all(row['status'] == 'passed' for row in summary['modules']) and
                             summary['results']['passed'] > 0 else 'failed')
    except Exception as exc:
        summary.update(status='failed', error=f'{type(exc).__name__}: {exc}')
    finally:
        summary['elapsed_seconds'] = round(time.monotonic()-started, 3)
        summary['finished_at'] = datetime.now(timezone.utc).isoformat()
        (output/'regression-summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--test-file', type=Path, action='append', default=[])
    parser.add_argument('--isolate-test-file', type=Path, action='append', default=[],
                        help='Run each collected case in this selected module in its own interpreter.')
    parser.add_argument('--include-skyfall', action='store_true')
    parser.add_argument('--timeout', type=int, default=3600)
    parser.add_argument('--module-timeout', type=int, default=300)
    args = parser.parse_args()
    if not 1 <= args.timeout <= 14400 or not 1 <= args.module_timeout <= 3600:
        parser.error('Use timeout 1..14400 and module-timeout 1..3600 seconds.')
    report = run(ROOT, args.output, selected=args.test_file, isolated=args.isolate_test_file,
                 include_skyfall=args.include_skyfall,
                 timeout=args.timeout, module_timeout=args.module_timeout)
    print(f'{report["status"]}: {args.output.resolve()/"regression-summary.json"}')
    return 0 if report['status'] == 'regression_passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
