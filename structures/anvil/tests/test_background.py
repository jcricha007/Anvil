"""UI job startup collects stale cycles before numerical worker allocation."""
import gc
from threading import Event, Thread, get_ident

from anvil.background import start_background


def test_collects_cycles_on_caller_before_worker():
    owner = get_ident()
    finalized = []
    finished = Event()
    class Cycle:
        def __del__(self):
            finalized.append(get_ident())
    enabled = gc.isenabled()
    gc.disable()
    try:
        value = Cycle(); value.self_cycle = value
        del value
        def work():
            gc.collect()
            finished.set()
        thread = start_background(work)
        thread.join(timeout=5)
        assert finished.is_set() and not thread.is_alive()
        assert finalized == [owner]
    finally:
        if enabled:
            gc.enable()


def test_start_rejects_non_ui_thread_before_target_or_collection():
    errors, targets = [], []
    def wrong_caller():
        try:
            start_background(lambda: targets.append(True))
        except RuntimeError as error:
            errors.append(str(error))
    thread = Thread(target=wrong_caller)
    thread.start(); thread.join(timeout=5)
    assert errors == ['Start UI background jobs from the main thread.']
    assert targets == []
