import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from server import frozen_record, require_waveforms, window_size


def scope_with_record(running, stop_after="RUNSTOP"):
    scope = Mock()
    scope.acquire = SimpleNamespace(state=running, stop_after=stop_after)
    scope.acquisitions.return_value = 8
    scope.stop.side_effect = lambda: setattr(scope.acquire, "state", False)
    scope.run.side_effect = lambda: setattr(scope.acquire, "state", True)
    return scope


class CaptureTests(unittest.TestCase):
    def test_armed_sequence_is_preserved(self):
        scope = scope_with_record(True, "SEQUENCE")
        with self.assertRaisesRegex(ValueError, "armed"), frozen_record(scope):
            self.fail("must not read a pending sequence")
        scope.stop.assert_not_called()
        scope.run.assert_not_called()

    def test_failed_transfer_resumes_continuous_acquisition(self):
        scope = scope_with_record(True)
        with self.assertRaises(IOError), frozen_record(scope) as resumed:
            self.assertTrue(resumed)
            self.assertFalse(scope.acquire.state)
            raise IOError("interrupted transfer")
        scope.run.assert_called_once()

    def test_stopped_record_stays_stopped(self):
        scope = scope_with_record(False, "SEQUENCE")
        with frozen_record(scope) as resumed:
            self.assertFalse(resumed)
        scope.stop.assert_not_called()
        scope.run.assert_not_called()

    def test_changed_record_is_discarded(self):
        scope = scope_with_record(False)
        with self.assertRaisesRegex(RuntimeError, "changed"), frozen_record(scope):
            scope.acquisitions.return_value += 1

    def test_empty_record_keeps_continuous_running(self):
        scope = scope_with_record(True)
        scope.acquisitions.return_value = 0
        with self.assertRaisesRegex(ValueError, "No completed"), frozen_record(scope):
            self.fail("must not read an empty record")
        scope.stop.assert_not_called()

    def test_transfer_window_includes_last_sample(self):
        self.assertEqual(window_size(500, 499, None), 2)
        self.assertEqual(window_size(500, 500, 1), 1)
        with self.assertRaises(ValueError):
            window_size(500, 500, 2)

    def test_visible_channel_without_samples_is_reported(self):
        scope = Mock()
        scope.session.query.return_value = "CH1"
        with self.assertRaisesRegex(ValueError, "No waveform.*CH2"):
            require_waveforms(scope, ["CH1", "CH2"])
