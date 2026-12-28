import subprocess
import builtins
import pytest
from anvil.whisper_exchange import inspect_whisper_export


def test_optional_whisper_dependency_has_actionable_failure(monkeypatch, tmp_path):
    original = builtins.__import__
    def unavailable(name, *args, **kwargs):
        if name == 'whisper.bounded_run_export':
            raise ImportError('not installed')
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', unavailable)
    with pytest.raises(RuntimeError, match='both ANVIL and the current WHISPER'):
        inspect_whisper_export(tmp_path)


@pytest.fixture
def producer(monkeypatch):
    pytest.importorskip("whisper.bounded_run_export", reason="Install current WHISPER for cross-application replay")
    monkeypatch.setattr(subprocess, 'Popen', lambda *a, **k: pytest.fail('Evidence review must never launch a process'))
    from whisper_exchange_support import exported_run
    return exported_run


def test_verified_producer_export_and_pinned_recheck(producer, tmp_path):
    output = producer(tmp_path)
    before = {p.relative_to(output): p.read_bytes() for p in output.rglob('*') if p.is_file()}
    review = inspect_whisper_export(output)
    assert review['integrity'] == review['numerical'] == 'passed'
    assert review['physical'] == 'not_assessed'
    assert review['coefficients']['lift'] == .3
    assert review['load_mapping'] == 'not_performed'
    assert review['receipt_binding'] == 'self_consistency_only'
    pinned = inspect_whisper_export(output, expected_receipt_sha256=review['receipt_sha256'])
    assert pinned['receipt_binding'] == 'external_receipt_pin_matched'
    assert before == {p.relative_to(output): p.read_bytes() for p in output.rglob('*') if p.is_file()}
    with pytest.raises(ValueError, match='pin'):
        inspect_whisper_export(output, expected_receipt_sha256='f'*64)


@pytest.mark.parametrize('path', ['coefficients.csv', 'source/run/native_case/history.csv', 'receipt.json'])
def test_changed_evidence_is_refused(producer, tmp_path, path):
    output = producer(tmp_path)
    (output/path).write_text('modified')
    with pytest.raises(ValueError):
        inspect_whisper_export(output)


def test_failed_numerical_evidence_never_becomes_loads_or_zero_coefficients(producer, tmp_path):
    output = producer(tmp_path, malformed=True)
    review = inspect_whisper_export(output)
    assert review['numerical'] == 'failed'
    assert review['coefficients'] == {}
    assert review['load_mapping'] == 'not_performed'


def test_cancel_before_review(producer, tmp_path):
    def cancel():
        raise InterruptedError('cancelled')
    with pytest.raises(InterruptedError):
        inspect_whisper_export(tmp_path, checkpoint=cancel)
