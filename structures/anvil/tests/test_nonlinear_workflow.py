"""Desktop job routing uses native services and refuses unchecked results."""

from pathlib import Path
import queue
import shutil
import threading
import pytest
from anvil.solid_jobs import solid_worker
from anvil.solid_nonlinear import SolidNonlinearRequest
from anvil.mystran_native import NativeCheckError

FIXTURE = Path(__file__).parent / "fixtures/nonlinear_native/plastic"


@pytest.fixture
def nonlinear_request():
    return SolidNonlinearRequest.model_validate_json((FIXTURE / "request.json").read_text())


def test_worker_replays_completed_native_archive(nonlinear_request, tmp_path, monkeypatch):
    pytest.importorskip("pyccx")
    from anvil import solid_nonlinear
    archive = tmp_path / "archive"
    shutil.copytree(FIXTURE, archive)
    messages = queue.Queue()
    event = threading.Event()
    calls = []

    def solve(r, root, **options):
        calls.append((r, root, options))
        return archive

    monkeypatch.setattr(solid_nonlinear, "solve_nonlinear", solve)
    solid_worker(messages, "nonlinear", nonlinear_request, tmp_path, {"executable": "chosen-ccx", "cancel_event": event})
    action, path, review, error = messages.get_nowait()
    assert (action, path, error) == ("nonlinear", archive, None)
    assert review.increment_count == 2
    assert review.summary(2)["load_factor"] == 1
    assert calls == [(nonlinear_request, tmp_path, {"executable": "chosen-ccx", "cancel_event": event})]


def test_worker_refuses_tampered_success_path(nonlinear_request, tmp_path, monkeypatch):
    from anvil import solid_nonlinear
    archive = tmp_path / "archive"
    shutil.copytree(FIXTURE, archive)
    (archive / "result.json").write_text("{}")
    monkeypatch.setattr(solid_nonlinear, "solve_nonlinear", lambda *a, **kw: archive)
    messages = queue.Queue()
    solid_worker(messages, "nonlinear", nonlinear_request, tmp_path, {})
    action, path, value, error = messages.get_nowait()
    assert action == "nonlinear" and path is None and value is None
    assert "checksum" in str(error)


def test_worker_rejects_another_valid_request(nonlinear_request, tmp_path, monkeypatch):
    pytest.importorskip("pyccx")
    from anvil import solid_nonlinear
    other = FIXTURE.parent / "elastic"
    monkeypatch.setattr(solid_nonlinear, "solve_nonlinear", lambda *a, **kw: other)
    messages = queue.Queue()
    solid_worker(messages, "nonlinear", nonlinear_request, tmp_path, {})
    action, path, value, error = messages.get_nowait()
    assert action == "nonlinear" and path is None and value is None
    assert "differs from the submitted request" in str(error)
    assert error.directory == other


@pytest.mark.parametrize("reason", ["cancelled", "increment limit reached", "solver unavailable"])
def test_worker_failure_preserves_diagnostics(nonlinear_request, tmp_path, monkeypatch, reason):
    from anvil import solid_nonlinear
    failure = NativeCheckError(reason, tmp_path / "failed-native")

    def fail(*a, **kw):
        raise failure

    monkeypatch.setattr(solid_nonlinear, "solve_nonlinear", fail)
    messages = queue.Queue()
    solid_worker(messages, "nonlinear", nonlinear_request, tmp_path, {})
    action, path, value, error = messages.get_nowait()
    assert (action, path, value, error) == ("nonlinear", None, None, failure)
    assert error.directory == tmp_path / "failed-native"
