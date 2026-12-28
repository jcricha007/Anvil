"""Host disposal must not leave callbacks or consume late worker messages."""
from queue import Queue
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock
import tkinter as tk

from anvil.gui import AnvilWorkbench


def shell():
    owner = SimpleNamespace(_destroyed=False, _poll_token='after#1',
                            cancel_event=Event(), after_cancel=Mock(), after=Mock(),
                            messages=Queue())
    owner._poll = lambda: AnvilWorkbench._poll(owner)
    owner._schedule_poll = lambda: AnvilWorkbench._schedule_poll(owner)
    return owner


def test_destroy_cancels_only_owner_timer_once_and_requests_cancellation():
    owner = shell()
    AnvilWorkbench._on_destroy(owner, SimpleNamespace(widget=object()))
    owner.after_cancel.assert_not_called()
    assert not owner.cancel_event.is_set()
    AnvilWorkbench._on_destroy(owner, SimpleNamespace(widget=owner))
    AnvilWorkbench._on_destroy(owner, SimpleNamespace(widget=owner))
    owner.after_cancel.assert_called_once_with('after#1')
    assert owner.cancel_event.is_set()
    assert owner._poll_token is None


def test_late_callback_never_reads_messages_or_rearms_after_destroy():
    owner = shell()
    owner.messages.put(('late-result',))
    AnvilWorkbench._on_destroy(owner, SimpleNamespace(widget=owner))
    owner._poll()
    assert owner.messages.qsize() == 1
    owner.after.assert_not_called()


def test_destroy_tolerates_timer_already_removed_by_host():
    owner = shell()
    owner.after_cancel.side_effect = tk.TclError('application destroyed')
    AnvilWorkbench._on_destroy(owner, SimpleNamespace(widget=owner))
    assert owner._destroyed and owner.cancel_event.is_set()
    assert owner._poll_token is None


def test_empty_poll_rearms_one_timer_but_schedule_after_destroy_is_noop():
    owner = shell()
    owner.after.return_value = 'after#2'
    owner._poll()
    owner.after.assert_called_once_with(100, owner._poll)
    assert owner._poll_token == 'after#2'
    AnvilWorkbench._on_destroy(owner, SimpleNamespace(widget=owner))
    owner._schedule_poll()
    assert owner.after.call_count == 1


def test_teardown_removes_real_tcl_timer_without_requiring_display():
    interpreter = tk.Tcl()
    owner = shell()
    owner.after = interpreter.after
    owner.after_cancel = interpreter.after_cancel
    owner._schedule_poll()
    token = owner._poll_token
    assert token in interpreter.tk.call('after', 'info')
    AnvilWorkbench._on_destroy(owner, SimpleNamespace(widget=owner))
    assert token not in interpreter.tk.call('after', 'info')
