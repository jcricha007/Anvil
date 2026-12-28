"""Bounded acceptance waits that keep Qt events moving during real worker jobs."""

from pathlib import Path
from time import monotonic, sleep


def wait_for_job(app, workbench, errors, label):
    native_limit = float(getattr(workbench, "job_timeout", 120))
    # Allow the job's actual native limit, plus archive/review and event delivery.
    # A fixed 20 s wait races cold Python/library imports on Windows.
    budget = max(60.0, native_limit + 30.0)
    print(f"Waiting for {label} (acceptance limit {budget:g} s)", flush=True)
    started = monotonic()
    while workbench.busy and monotonic() - started < budget:
        app.processEvents()
        sleep(0.01)
    app.processEvents()
    detail = (
        f"{label}: busy={workbench.busy}; action={workbench.job_action}; "
        f"elapsed={monotonic() - started:.1f} s; native limit={native_limit:g} s; "
        f"status={workbench.statusBar().currentMessage()!r}; errors={errors!r}; "
        f"archive root={Path.cwd() / 'runs'}"
    )
    assert not workbench.busy, "Timed out waiting for " + detail
    assert not errors, "Worker failed during " + detail
    print("Completed " + label, flush=True)
    return detail
