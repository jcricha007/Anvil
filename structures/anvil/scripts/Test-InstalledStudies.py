"""Run the installed reference checks and fail if any requested evidence is skipped."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[3]
PACK = ROOT/"structures"/"anvil"


def selection(args):
    modules = ["wing_reference", "wing_series", "wing_bore", "fitted_correlation", "fitted_handoff",
               "fitted_modal_test", "thermal_reference",
               "fitted_faces", "fitted_heat", "fitted_vibration", "fitted_dynamics",
               "fitted_environment::test_film_analytic", "fitted_environment::test_radiation_balance_and_derivative",
               "fitted_environment::test_integrated_capacity_and_expansion",
               "fitted_environment::test_elmer_inputs_and_slab_identity",
               "fitted_environment::test_composite_elmer_replay",
               "fitted_environment::test_recover_transient_thermal_stress", "fitted_environment::test_bad_surface_table"]
    if os.environ.get("ANVIL_CALCULIX_EXECUTABLE"):
        modules.append("fitted_environment::test_calculix_field")
    if os.environ.get("ANVIL_ELMER_EXECUTABLE"):
        modules.append("fitted_environment::test_elmer_field")
    if args.foundry:
        modules += ["layer_moments", "fitted_identity"]
    else:
        modules += ["layer_moments::test_cut_tetra_with_quadratic_displacement",
                    "layer_moments::test_quadratic_isotropic_limit",
                    "fitted_identity::test_load_identity_and_balance"]
    if args.whisper:
        modules += ["pressure_exchange", "su2_pressure_scaling", "pressure_workflow", "whisper_exchange",
                    "fitted_bridge", "fitted_flight", "wing_pressure", "whisper_guard",
                    "fitted_feedback", "fitted_flights", "fitted_pair", "fitted_exchange", "pressure_campaign_runs"]
        if os.name == "nt":
            modules.append("fitted_native_exchange")
    if args.valinor:
        modules += ["study_workflows"]
        if args.whisper:
            modules += ["valinor_study"]
        else:
            modules += ["valinor_study::test_revision_and_fresh_restore",
                        "valinor_study::test_cancel_missing_and_wrong_identity",
                        "valinor_study::test_invalid_attachment_path"]
    for spec in modules:
        name, sep, test = spec.partition("::")
        yield str(PACK/"tests"/f"test_{name}.py")+sep+test


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--whisper", action="store_true", help="Require WHISPER reader and linked Qt checks")
    parser.add_argument("--valinor", action="store_true", help="Require the Windows project bridge and Qt controls")
    parser.add_argument("--foundry", action="store_true", help="Require the FOUNDRY material reader")
    args = parser.parse_args()
    env = dict(os.environ, ANVIL_GMSH_TEST="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(PACK/"src"), env.get("PYTHONPATH"))))
    if args.whisper or args.valinor:
        env.update(ANVIL_QT_TEST="1", QT_QPA_PLATFORM="offscreen")
    with TemporaryDirectory(prefix="anvil-installed-") as tmp:
        report = Path(tmp)/"results.xml"
        cmd = [sys.executable, "-m", "pytest", "-c", str(ROOT/"pytest.ini"), "-q", "-ra",
               "--tb=short", "--junitxml", str(report), *selection(args)]
        result = subprocess.run(cmd, env=env, cwd=ROOT)
        if result.returncode:
            return result.returncode
        cases = ElementTree.parse(report).findall(".//testcase")
        if not cases or any(case.find("skipped") is not None for case in cases):
            print("Incomplete installed study checks. Review skipped prerequisites above.", file=sys.stderr)
            return 1
        print(f"{len(cases)} installed study checks completed.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
