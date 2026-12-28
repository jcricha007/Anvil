"""Optional one-way WHISPER evidence review, using the producer's verifier.

No cached coefficient file is trusted on its own. This does not map CFD loads
onto an FE mesh, run a solver, or change a structural model.
"""
from pathlib import Path


def inspect_whisper_export(directory, *, expected_receipt_sha256=None, checkpoint=lambda: None):
    try:
        from whisper.bounded_run_export import inspect_exported_run
    except ImportError as exc:
        raise RuntimeError(
            "WHISPER export verification is unavailable. Use an environment with "
            "both ANVIL and the current WHISPER installed."
        ) from exc
    checkpoint()
    result = inspect_exported_run(Path(directory).absolute(),
                                 expected_receipt_sha256=expected_receipt_sha256,
                                 checkpoint=checkpoint)
    checkpoint()
    report = result["report"]
    receipt = result["receipt"]
    return {
        "directory": str(Path(directory).absolute()),
        "receipt_sha256": receipt["receipt_sha256"],
        "source_sha256": receipt["source_sha256"],
        "execution": report["execution_state"],
        "integrity": report["integrity"],
        "numerical": report["numerical"],
        "physical": report["physical"],
        "receipt_binding": result["receipt_binding"],
        "coefficients": report.get("coefficients") or {},
        "warnings": [*report.get("warnings", []), *report.get("limitations", [])],
        "load_mapping": "not_performed",
    }
