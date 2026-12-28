"""Fresh native joint-sensitivity study acceptance, retaining all evidence."""
import json
from .calculix import calculix_executable
from .engineering_runs import new_run, seal_run
from .forced_joint_studies import (ForcedJointStudy, default_forced_joint_study,
    run_forced_joint_study, read_forced_joint_study, export_forced_joint_csv)
from .models import SolveError


def forced_joint_acceptance(root="runs", *, executable=None, require_native=False):
    plan = default_forced_joint_study()
    folder = new_run(plan, root, "forced-joint-acceptance")
    report = dict(kind="forced_joint_acceptance", status="failed", passed=False, benchmarks=[],
        qualification_scope="Fresh native execution, complete replay, CSV export and exact zero response. Pulse sensitivity criteria are measured, not required for qualification.")
    try:
        try:
            binary = calculix_executable(executable)
        except (ValueError, OSError) as exc:
            report.update(status="native_unavailable", error=str(exc))
            return folder, report
        zero = plan.model_dump()
        zero["response"]["load_factors"] = [0.0] * 9
        for name, request in [("pulse", plan), ("zero", ForcedJointStudy.model_validate(zero))]:
            path = run_forced_joint_study(request, folder / name, executable=binary)
            loaded = read_forced_joint_study(path)
            export_forced_joint_csv(path, folder / (name + ".csv"), expected_report=loaded["report"])
            result = loaded["result"]
            if name == "zero" and not result["criteria_met"]:
                raise SolveError("Zero joint-sensitivity criteria not met")
            if name == "zero" and any(r["peak_sample_displacement_m"] != 0 or r["peak_sample_ip_von_mises_pa"] != 0 for r in result["rows"]):
                raise SolveError("Zero loading did not retain zero sampled peaks")
            report["benchmarks"].append(dict(name=name, execution_passed=True, directory=path.relative_to(folder).as_posix(), results=result, criteria_met=result["criteria_met"], execution_and_replay_passed=True))
            if name == "pulse":
                report["study_directory"] = path.relative_to(folder).as_posix()
                report["pulse_criteria_met"] = result["criteria_met"]
                report["pulse_criteria_status"] = loaded["report"]["status"]
        report.update(status="execution_checks_passed", passed=True)
        return folder, report
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        (folder / "acceptance.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        seal_run(folder, report)
