from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from anvil.engineering_ui import EngineeringDialog


class SavedRunPollTeardownTests(unittest.TestCase):
    def test_destroy_cancels_one_timer_and_late_callback_does_not_read_queue(self):
        dialog = SimpleNamespace(_destroyed=False, _poll_token="after#1",
                                 after_cancel=Mock(), results=Mock())
        EngineeringDialog._on_destroy(dialog, SimpleNamespace(widget=object()))
        dialog.after_cancel.assert_not_called()
        event = SimpleNamespace(widget=dialog)
        EngineeringDialog._on_destroy(dialog, event)
        EngineeringDialog._on_destroy(dialog, event)
        dialog.after_cancel.assert_called_once_with("after#1")
        self.assertIsNone(dialog._poll_token)
        EngineeringDialog.poll(dialog)
        dialog.results.get_nowait.assert_not_called()
