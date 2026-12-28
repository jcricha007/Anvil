"""Replay matching pressure-only and quasi-static coupled archives without solving."""

import argparse
import json
from pathlib import Path
import sys

from .cfd_transfer import _digest, read_one_way_run
from .fsi_coupling import _read_fsi_evidence


def review_pair(one_way, two_way):
    """Require independent native replays against the same pressure and solid."""
    baseline = read_one_way_run(one_way)
    report, coupled = _read_fsi_evidence(two_way)
    audit = baseline["transfer"]
    if audit.get("format") != "anvil-one-way-pressure" or audit.get("mapping_options") is not None:
        raise ValueError("The pair requires the planar one-way transfer, not a different mapping")
    if audit["region"] != coupled["region"]:
        raise ValueError("The paths do not use the same structural interface region")
    pressure_sha = _digest(coupled["pressure"])
    if _digest(baseline["pressure"]) != pressure_sha:
        raise ValueError("The paths do not use the same retained baseline pressure evidence")
    case_sha = _digest(coupled["unloaded_case"].model_dump(mode="json"))
    if audit["source_case_sha256"] != case_sha:
        raise ValueError("The paths do not use the same unloaded structural case")

    return {
        "schema_version": 1,
        "status": "matched_archives_replayed",
        "engineering_qualification": "not_assessed",
        "baseline": {"pressure_sha256": pressure_sha, "unloaded_case_sha256": case_sha,
                     "interface_region": coupled["region"]},
        "one_way": {"kind": "steady_pressure_only",
                    "source_force_n": audit["source_force_n"],
                    "mapped_force_n": audit["target_force_n"],
                    "source_moment_nm": audit["source_moment_nm"],
                    "mapped_moment_nm": audit["target_moment_nm"]},
        "two_way": {"kind": "experimental_quasi_static_equilibrium",
                    "fluid_iteration": coupled["fluid_iteration"],
                    "solid_iteration": coupled["solid_iteration"],
                    "equilibrium": report["checks"]},
        "scope": "Independent archive replay on one retained baseline. "
                 "No fresh solve, discretization study, or transient FSI qualification.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("one_way", type=Path)
    parser.add_argument("two_way", type=Path)
    args = parser.parse_args(argv)
    try:
        result = review_pair(args.one_way, args.two_way)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Coupling review refused: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
