"""Human-readable reports of replay-checked joint mode/time sensitivity."""

from .forced_joint_studies import read_forced_joint_study
from .forced_time_reports import MEASURES, _number
from .models import CaseError
from .nonlinear_archives import _outside


def export_forced_joint_report(directory, output, *, expected_report=None):
    """Replay all evidence before exclusively creating a new external report."""
    loaded = read_forced_joint_study(directory, expected_report=expected_report)
    path = _outside(directory, output)
    if path.exists() or path.suffix.lower() != ".md":
        raise CaseError("Choose a new Markdown (.md) file outside the source study.")
    plan, result, report = loaded["request"], loaded["result"], loaded["report"]
    lines = [
        "# Checked joint mode/time sensitivity evidence", "",
        f"Study request SHA-256: {report['request_sha256']}",
        f"Solver executable SHA-256: {result['executable_sha256']}",
        f"Archive status: {report['status']}",
        f"Final 2x2 corner: {'PASS' if result['criteria_met'] else 'FAIL'}", "",
        "All four edges of the final corner must pass all four checks. Earlier edges are diagnostic only.",
        f"Acceptance mode counts: {plan.mode_counts[-2]}, {plan.mode_counts[-1]}; time refinements: 2x, 4x.", "",
        "## Nine child histories", "",
    ]
    for row in result["rows"]:
        lines.extend([
            f"### {row['modes']} modes / {row['refinement']}x time refinement", "",
            f"Child archive: {row['run_directory']}",
            f"Child request SHA-256: {row['request_sha256']}",
            f"Sample interval: {_number(row['dt_s'])} s; samples: {row['samples']}",
            f"Peak sampled displacement magnitude: {_number(row['peak_sample_displacement_m'])} m",
            f"Peak sampled integration-point von Mises: {_number(row['peak_sample_ip_von_mises_pa'])} Pa", "",
        ])
    lines.extend([
        "## Tolerances and twelve neighboring edges", "",
        f"Displacement: absolute {_number(plan.displacement_absolute_limit_m)} m; relative {_number(plan.displacement_relative_limit)}.",
        f"Stress: absolute {_number(plan.stress_absolute_limit_pa)} Pa; relative {_number(plan.stress_relative_limit)}.",
        "Each check passes when error <= absolute tolerance + relative tolerance * scale.",
        "Scale is the largest absolute component across both coincident histories, or the larger sampled peak for peak checks.", "",
    ])
    for edge in result["changes"]:
        left, right = (result["rows"][edge[key]] for key in ("from_index", "to_index"))
        lines.extend([
            f"### {edge['axis']}: {left['modes']} modes / {left['refinement']}x to {right['modes']} modes / {right['refinement']}x", "",
            ("Required acceptance edge" if edge["required"] else "Diagnostic edge")
            + (": PASS" if edge["criteria_met"] else ": FAIL"),
        ])
        for key, label, unit in MEASURES:
            check = edge[key]
            lines.append(
                f"- {label}: {'PASS' if check['passed'] else 'FAIL'}; "
                f"error {_number(check['error'])} {unit}; "
                f"allowed {_number(check['allowed'])} {unit}; "
                f"scale {_number(check['scale'])} {unit}."
            )
        lines.append("")
    lines.extend([
        "## Numerical limitations", "", result["scope"],
        "Archive checks reproduce retained evidence; checksums do not establish cryptographic authorship.",
        "This report does not run a new solver or establish physical validation.", "",
    ])
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(lines))
    return path
