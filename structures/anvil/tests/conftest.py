"""Retire Python GUI cycles on the test thread, before another worker starts."""
import gc
import threading
import pytest


@pytest.fixture(autouse=True)
def collect_retired_ui_cycles_on_main_thread():
    # Tk objects may outlive destroy() through Python cycles. A later numerical
    # worker must not be the thread that happens to finalize those objects.
    assert threading.current_thread() is threading.main_thread()
    gc.collect()
    yield
    assert threading.current_thread() is threading.main_thread()
    gc.collect()
