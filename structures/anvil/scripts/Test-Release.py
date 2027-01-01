"""Local release checks. Each invocation retains its own logs, XML and summary."""
import argparse
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[3]
PACK = ROOT/"structures"/"anvil"
GROUPS = {
    "core": "release_groups release_identity printed_evidence surface_masks ply_interaction sizing_evidence "
            "modal_repeat thermal_measurements flight_controls",
    "print": "printed_cad print_strength printed_pairing",
    "host": "@test_valinor_live valinor_study::test_revision_and_fresh_restore "
            "valinor_study::test_cancel_missing_and_wrong_identity surface_editor",
    "native": "fitted_environment::test_calculix_field wing_series wing_bore",
    "foundry": "fitted_identity layer_moments",
    "whisper": "pressure_publication pressure_exchange fitted_bridge fitted_flight wing_pressure fitted_flights fitted_feedback "
               "fitted_exchange fitted_pair fitted_native_exchange valinor_study::test_pressure_attachment_offline",
    "elmer": "fitted_environment::test_elmer_field",
    "desktop": "@test_standalone @test_valinor_projects @test_valinor_review @test_valinor_desktop",
    "engineering": "fitted_strength fitted_adaptive fitted_correlation fitted_heat thermal_reference "
                   "fitted_dynamics fitted_modal_test fitted_vibration fitted_evidence fitted_program"
}


def git(*args):
    try:
        return subprocess.check_output(["git",*args],cwd=ROOT,text=True,stderr=subprocess.DEVNULL).strip()
    except (OSError,subprocess.CalledProcessError):
        return None


def packages():
    result = {}
    for key in ("pytest","numpy","scipy","pydantic","PySide6-Essentials","pyvista","gmsh"):
        try:
            result[key] = version(key)
        except PackageNotFoundError:
            result[key] = None
    return result


def targets(group):
    for spec in GROUPS[group].split():
        name,sep,test = spec.partition("::")
        file = ROOT/"tests"/(name[1:]+".py") if name.startswith("@") else PACK/"tests"/("test_"+name+".py")
        yield str(file)+sep+test


def summarize(xml, code):
    result = dict(exit_code=code, passed=0, skipped=[], failures=[], errors=[])
    try:
        tree = ElementTree.parse(xml)
    except (OSError,ElementTree.ParseError) as exc:
        result["errors"].append(dict(message=str(exc)))
    else:
        for case in tree.iter("testcase"):
            for tag,key in (("error","errors"),("failure","failures"),("skipped","skipped")):
                child = case.find(tag)
                if child is not None:
                    result[key].append(dict(test=case.get("classname","")+"."+case.get("name",""),
                                            message=child.get("message","")))
                    break
            else:
                result["passed"] += 1
    result["complete"] = (code==0 and result["passed"]>0
                          and not any(result[k] for k in ("skipped","failures","errors")))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group",choices=[*GROUPS,"all"],action="append")
    parser.add_argument("--output",type=Path,required=True,help="Parent for timestamped run directories")
    args = parser.parse_args()
    groups = args.group or ["core"]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = args.output.resolve()/(stamp+"-"+uuid4().hex[:10])
    out.mkdir(parents=True)
    print(out,flush=True)
    env = dict(os.environ,PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",PYTHONDONTWRITEBYTECODE="1",
               ANVIL_QT_TEST="1",QT_QPA_PLATFORM="offscreen",ANVIL_GMSH_TEST="1")
    env["PYTHONPATH"] = os.pathsep.join(filter(None,[str(PACK/"src"),env.get("PYTHONPATH")]))
    results = dict(utc=stamp, python=sys.version, packages=packages(), groups={})
    for group in GROUPS if "all" in groups else dict.fromkeys(groups):
        xml = out/(group+".xml")
        revision = git("rev-parse","HEAD")
        tree = git("rev-parse","HEAD^{tree}")
        dirty = git("status","--porcelain","--untracked-files=no")
        command = [sys.executable,"-B","-m","pytest","-c",str(ROOT/"pytest.ini"),"-q","-ra",
                   "--tb=short","--junitxml="+str(xml),*targets(group)]
        with (out/(group+".log")).open("xb") as log:
            code = subprocess.call(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
        row = summarize(xml,code)
        row.update(revision=revision,tree=tree,tracked_changes=dirty,command=command)
        results["groups"][group] = row
        (out/"summary.json").write_text(json.dumps(results,indent=2),encoding="utf8")
        print(group,row["passed"],"passed,",len(row["skipped"]),"skipped,",
              len(row["errors"])+len(row["failures"]),"errors or failures",flush=True)
    return int(not all(row["complete"] for row in results["groups"].values()))


if __name__=="__main__":
    raise SystemExit(main())
