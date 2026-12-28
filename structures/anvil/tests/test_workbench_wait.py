"""Cold-start completion, genuine timeouts and worker errors stay distinguishable."""

from types import SimpleNamespace
import pytest
import workbench_wait as waiting


def scenario(monkeypatch, *, finish_at=None, native_limit=120, error=None):
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(waiting, "monotonic", lambda: clock.now)
    monkeypatch.setattr(
        waiting, "sleep", lambda _: setattr(clock, "now", clock.now + 1)
    )
    status = SimpleNamespace(currentMessage=lambda: "import: waiting for native child")
    workbench = SimpleNamespace(
        busy=True,
        job_action="import",
        job_timeout=native_limit,
        statusBar=lambda: status,
    )
    errors = []

    def events():
        if finish_at is not None and clock.now >= finish_at and workbench.busy:
            workbench.busy = False
            if error:
                errors.append(error)

    return clock, SimpleNamespace(processEvents=events), workbench, errors


def test_cold_import_completing_after_twenty_seconds_is_accepted(monkeypatch):
    clock, app, window, errors = scenario(monkeypatch, finish_at=25)
    detail = waiting.wait_for_job(app, window, errors, "surface preview import")
    assert clock.now >= 25
    assert not window.busy
    assert "surface preview import" in detail and "busy=False" in detail


def test_real_timeout_reports_stage_status_and_archive_root(monkeypatch):
    _, app, window, errors = scenario(monkeypatch, native_limit=1)
    with pytest.raises(AssertionError) as exc:
        waiting.wait_for_job(app, window, errors, "surface preview import")
    text = str(exc.value)
    assert "Timed out" in text and "surface preview import" in text
    assert "busy=True" in text and "native limit=1 s" in text
    assert "waiting for native child" in text and "archive root=" in text


def test_worker_failure_keeps_its_diagnostic_message(monkeypatch):
    _, app, window, errors = scenario(
        monkeypatch, finish_at=2, error="Import failed: diagnostic archive retained"
    )
    with pytest.raises(
        AssertionError, match="Worker failed.*diagnostic archive retained"
    ):
        waiting.wait_for_job(app, window, errors, "surface preview import")
