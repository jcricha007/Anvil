"""Explicit solve, independent recomputation and comparison for small panels."""
import argparse
import json
from pathlib import Path
from hashlib import sha256
from .beam_archives import _bytes, _json, _same
from .composite_laminates import canonical
from .coreweave_review import digest
from .coreweave_screen import publish


def compute(raw, request):
    if set(request) != {'case','setup','policy'} or not isinstance(request['case'],str) or not request['case'].strip():
        raise ValueError('Supply case, setup and policy.')
    version = request['setup']['version']
    if version == 'coreweave-flat-1':
        from .coreweave_flat import solve
    elif version == 'coreweave-pressure-1':
        from .coreweave_pressure import solve
    elif version in ('coreweave-sector-1','coreweave-sector-2','coreweave-radial-1'):
        from .coreweave_arc import solve
    elif version == 'coreweave-sandwich-1':
        from .coreweave_sandwich_panel import solve
    else:
        raise ValueError('Unknown solver version.')
    return solve(raw,request['setup'],request['case'],request['policy'])


def save(raw, request, folder):
    result = compute(raw,request)
    payload = canonical(result)
    if len(payload)>128*1024**2 or len(canonical(request))>2*1024**2:
        raise ValueError('Reduce mesh or study size.')
    folder = Path(folder)
    folder.mkdir(parents=True,exist_ok=False)
    (folder/'panel.cwgeom').write_bytes(raw)
    (folder/'request.json').write_bytes(canonical(request))
    (folder/'result.json').write_bytes(payload)
    publish(result['map'],folder/'view.cwmap')
    (folder/'record.json').write_bytes(canonical([sha256(raw).hexdigest(),digest(request),digest(result)]))
    return result


def replay(folder):
    return verified_run(folder)[1]


def verified_run(folder):
    """Return the exact request used for replay alongside the recomputation."""
    folder = Path(folder)
    request = _json(_bytes(folder/'request.json',2*1024**2),'request')
    stored = _json(_bytes(folder/'result.json',128*1024**2),'panel')
    raw = _bytes(folder/'panel.cwgeom',16*1024**2)
    if _bytes(folder/'record.json',1024)!=canonical([sha256(raw).hexdigest(),digest(request),digest(stored)]):
        raise ValueError('Changed panel record.')
    expected = dict(format='coreweave-map-1',report=stored['map'],sha256=digest(stored['map']))
    if _bytes(folder/'view.cwmap',16*1024**2)!=canonical(expected):
        raise ValueError('Changed panel view.')
    result = compute(raw,request)
    if not _same(result,stored):
        raise ValueError('Panel results do not reproduce.')
    return request, result, raw


def receipt(folder):
    """Bounded identity for a replayed panel. The full station data stays in the run."""
    return panel_receipt(*verified_run(folder))


def panel_receipt(request, result, raw):
    report = result["map"]
    setup = request["setup"]
    case = request["case"]
    if not case.isprintable() or len(case) > 120:
        raise ValueError("Use a printable case label up to 120 characters.")
    axes = {k: setup[k] for k in ("axis_x", "axis_y", "origin_m", "center_m", "tangent",
                                   "generator", "stack_normal") if k in setup}
    return dict(format="anvil-panel-review-v1", kind="panel", name=case, case_id=case,
                geometry=report["geometry"], schedule=report["schedules"],
                project=sha256(raw).hexdigest(), solver=setup["version"], axes=axes,
                mapping=digest([report["elements"], report["corners_m"],
                                [report["rows"][str(i)]["zone_id"] for i in report["elements"]]]),
                request=digest(request), evidence=digest(result), load_revision=digest(setup),
                assessment=digest(request["policy"]) if request["policy"] else None,
                summary=report["summary"], upstream="unknown")


def compare(folders):
    output, panels = [], []
    for folder in folders:
        request, result, raw = verified_run(folder)
        report = result["map"]
        if len(folders) == 2:
            from oxcart_coreweave.geometry_project import decode_project
            from oxcart_coreweave.workspace_mesh import Panel
            panels.append(Panel.from_result(decode_project(raw), request, result))
        assessed = [v for v in report['rows'].values() if v['utilization'] is not None]
        peak = max(assessed,key=lambda v:v['utilization'],default={})
        output.append(dict(folder=str(folder),cases=report['cases'],margin=peak.get('margin'),
                           **report['summary']))
    if panels:
        from oxcart_coreweave.workspace_cases import differences
        a, b = panels
        try:
            differences(b, a)
            message = "Matched cases, loads, mesh, ownership and policy. Revision comparison available."
        except ValueError:
            mismatches = [key for key in ("case", "policy") if a.request[key] != b.request[key]]
            left, right = a.request["setup"], b.request["setup"]
            mismatches += sorted(k for k in left.keys() | right.keys() if left.get(k) != right.get(k))
            if a.report["geometry"] != b.report["geometry"]:
                mismatches.append("geometry")
            if a.report["elements"] != b.report["elements"] or a.report["corners_m"] != b.report["corners_m"]:
                mismatches.append("mesh")
            if {k:r["zone_id"] for k,r in a.report["rows"].items()} != {
                    k:r["zone_id"] for k,r in b.report["rows"].items()}:
                mismatches.append("ownership")
            message = "Inspection only. Different " + (", ".join(mismatches) or "coverage")
        for row in output:
            row["comparison"] = message
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folders',nargs='+',type=Path)
    parser.add_argument('--project',type=Path)
    parser.add_argument('--request',type=Path)
    parser.add_argument('--receipt', action='store_true')
    parser.add_argument('--pressure', type=Path)
    parser.add_argument('--inspect-pressure', action='store_true')
    parser.add_argument('--expected-pressure')
    parser.add_argument("--check-study", action="store_true")
    a = parser.parse_args()
    if a.check_study:
        from oxcart_coreweave.workspace_cases import selected
        if len(a.folders) != 1:
            parser.error("Select one study.")
        _, panels, _ = selected(a.folders[0])
        print(json.dumps(sorted(panels)))
        return
    if a.project or a.request:
        if not (a.project and a.request and len(a.folders)==1):
            parser.error('Specify project and request for one new directory.')
        raw = _bytes(a.project, 16*1024**2)
        request = _json(_bytes(a.request, 2*1024**2), "request")
        if a.pressure:
            from .coreweave_pressure import preview
            request, audit = preview(raw, request, a.pressure, a.expected_pressure)
            if not a.expected_pressure:
                if a.inspect_pressure:
                    from oxcart_coreweave.workspace_pressure import confirm
                    if not confirm(request["setup"], audit):
                        raise ValueError("Pressure preview cancelled.")
                print(json.dumps(audit))
                return
        save(raw, request, a.folders[0])
    if a.receipt:
        print(json.dumps([receipt(path) for path in a.folders], allow_nan=False))
    else:
        print(json.dumps(compare(a.folders),indent=2))


if __name__ == '__main__':
    main()
