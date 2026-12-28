"""Human-readable presentation of replay-checked time-resolution evidence."""

from .forced_time_studies import read_forced_time_study
from .models import CaseError
from .nonlinear_archives import _outside


MEASURES = (
    ("coincident_displacement", "Coincident displacement components", "m"),
    ("coincident_stress", "Coincident stress components", "Pa"),
    ("peak_displacement", "Sampled displacement peak", "m"),
    ("peak_von_mises", "Sampled IP von Mises peak", "Pa"),
)


def _number(value):
    return format(value, ".17g")


def pair_details(change):
    """Plain text shared by the desktop selection and evidence report."""
    final = change["from_refinement"] == 2 and change["to_refinement"] == 4
    lines = [
        f"{change['from_refinement']}x to {change['to_refinement']}x: "
        + ("final acceptance pair" if final else "coarse diagnostic pair")
        + (" — PASS" if change["criteria_met"] else " — FAIL"),
        "Each check passes when error <= absolute tolerance + relative tolerance * scale.",
    ]
    for key, label, unit in MEASURES:
        measure = change[key]
        lines.append(
            f"{label}: {'PASS' if measure['passed'] else 'FAIL'}; "
            f"error {_number(measure['error'])} {unit}; "
            f"allowed {_number(measure['allowed'])} {unit}; "
            f"scale {_number(measure['scale'])} {unit}."
        )
    return "\n".join(lines)


def export_forced_time_report(directory, output, *, expected_report=None):
    """Revalidate before creating a new Markdown report outside the archive."""
    loaded = read_forced_time_study(directory, expected_report=expected_report)
    path = _outside(directory, output)
    if path.exists() or path.suffix.lower() != ".md":
        raise CaseError("Choose a new Markdown (.md) file outside the source study.")
    plan, result, report = loaded["request"], loaded["result"], loaded["report"]
    lines = [
        "# Checked time-resolution evidence", "",
        f"Study request SHA-256: {report['request_sha256']}",
        f"Solver executable SHA-256: {result.get('executable_sha256', 'unavailable')}",
        f"Archive status: {report['status']}",
        f"Final 2x-to-4x pair: {'PASS' if result['criteria_met'] else 'FAIL'}", "",
        "## Sample intervals and peaks", "",
    ]
    for row in result["rows"]:
        lines.extend([
            f"### {row['refinement']}x refinement", "",
            f"Child archive: {row['run_directory']}",
            f"Child request SHA-256: {row['request_sha256']}",
            f"Sample interval: {_number(row['dt_s'])} s; samples: {row['samples']}",
            f"Peak sampled displacement magnitude: {_number(row['peak_sample_displacement_m'])} m",
            f"Peak sampled integration-point von Mises: {_number(row['peak_sample_ip_von_mises_pa'])} Pa", "",
        ])
    lines.extend([
        "## Tolerances and pair checks", "",
        f"Displacement: absolute {_number(plan.displacement_absolute_limit_m)} m; relative {_number(plan.displacement_relative_limit)}.",
        f"Stress: absolute {_number(plan.stress_absolute_limit_pa)} Pa; relative {_number(plan.stress_relative_limit)}.",
        "Scale is the largest absolute component across both coincident histories, or the larger sampled peak for peak checks.",
        "All four checks on the final pair must pass; the coarse pair is diagnostic only.", "",
    ])
    for change in result["changes"]:
        lines.extend([pair_details(change), ""])
    lines.extend([
        "## Numerical limitations", "", result["scope"],
        "Archive checks reproduce retained evidence; checksums do not establish cryptographic authorship.",
        "This report does not run a new solver or establish physical validation.", "",
    ])
    text = "\n".join(lines)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation also prevents overwriting a file created after checks.
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    return path
