import json
from pathlib import Path
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from models import FocusTimer
from storage import write


class FocusTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / 'focus.json'
        self.now = 1_800_000_000.0
        self.timer = FocusTimer(self.path, clock=lambda: self.now)

    def tearDown(self):
        self.directory.cleanup()

    def finish(self):
        if not self.timer.running:
            self.timer.toggle()
        self.now += self.timer.remaining + 1
        return self.timer.tick()

    def test_four_focus_sessions_have_three_short_breaks_then_a_long_break(self):
        for number in range(1, 5):
            self.assertEqual(self.finish(), 'focus')
            self.assertEqual(self.timer.data['completed_in_cycle'], number)
            self.assertEqual(self.timer.data['mode'], 'break' if number < 4 else 'long_break')
            self.assertEqual(self.timer.remaining, 300 if number < 4 else 900)
            self.assertFalse(self.timer.running)
            self.finish()
        self.assertEqual(self.timer.data['completed_in_cycle'], 0)
        self.assertEqual(self.timer.data['mode'], 'focus')
        self.assertEqual(self.timer.today_minutes(), 100)
        self.assertEqual(self.timer.today_sessions(), 4)

    def test_upgrade_preserves_a_running_legacy_session_and_history(self):
        history = [{'ended': self.now - 600, 'seconds': 1500}]
        write(self.path, {'mode': 'focus', 'focus_minutes': 25, 'break_minutes': 5,
                          'remaining': 1500, 'deadline': self.now + 432,
                          'session_seconds': 1500, 'sessions': history})
        upgraded = FocusTimer(self.path, clock=lambda: self.now)
        self.assertTrue(upgraded.running)
        self.assertEqual(upgraded.remaining, 432)
        self.assertEqual(upgraded.data['sessions'], history)
        self.assertEqual(upgraded.data['long_break_every'], 4)
        self.assertEqual(upgraded.data['long_break_minutes'], 15)

    def test_skip_and_reset_do_not_earn_completed_work(self):
        self.timer.toggle()
        self.now += 60
        self.timer.reset()
        self.timer.skip()
        self.assertEqual(self.timer.data['mode'], 'break')
        self.assertEqual(self.timer.today_sessions(), 0)
        self.assertEqual(self.timer.data['completed_in_cycle'], 0)

    def test_configure_preserves_partially_paused_work(self):
        self.timer.toggle()
        self.now += 123
        self.timer.toggle()
        self.timer.configure(45, 7, 20, 4)
        self.assertEqual(self.timer.duration, 1500)
        self.assertEqual(self.timer.remaining, 1377)
        self.finish()
        self.assertEqual(self.timer.remaining, 420)
        self.finish()
        self.assertEqual(self.timer.remaining, 2700)
        self.assertEqual(self.timer.today_minutes(), 25)

    def test_auto_start_is_optional_and_does_not_invent_work_during_suspend(self):
        self.timer.configure(25, 5, 15, 4, True, True)
        self.timer.toggle()
        self.now += 3 * 86400
        self.timer.tick()
        self.assertEqual(self.timer.today_sessions(), 0)
        self.assertEqual(len(self.timer.data['sessions']), 1)
        self.assertEqual(self.timer.data['mode'], 'break')
        self.assertTrue(self.timer.running)
        self.assertEqual(self.timer.remaining, 300)

    def test_concurrent_clients_count_completion_once(self):
        second = FocusTimer(self.path, clock=lambda: self.now)
        self.timer.toggle()
        self.now += 1600
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda timer: timer.tick(), [self.timer, second]))
        reloaded = FocusTimer(self.path, clock=lambda: self.now)
        self.assertEqual(reloaded.data['completed_in_cycle'], 1)
        self.assertEqual(len(reloaded.data['sessions']), 1)

    def test_cycle_survives_restart_and_skipping_long_break_resets_it(self):
        self.timer.configure(25, 5, 15, 2)
        self.finish()
        self.finish()
        self.timer = FocusTimer(self.path, clock=lambda: self.now)
        self.assertEqual(self.timer.data['completed_in_cycle'], 1)
        self.finish()
        self.assertEqual(self.timer.data['mode'], 'long_break')
        self.timer.skip()
        self.assertEqual(self.timer.data['completed_in_cycle'], 0)
        self.assertEqual(self.timer.data['mode'], 'focus')
        self.assertEqual(self.timer.today_sessions(), 2)

    def test_settings_are_validated_before_changes(self):
        original = json.dumps(self.timer.data, sort_keys=True)
        for values in [(0, 5, 15, 4), (25, 10, 5, 4), (25, 5, 15, 0), (25.5, 5, 15, 4)]:
            with self.assertRaises(ValueError):
                self.timer.configure(*values)
        self.assertEqual(json.dumps(self.timer.data, sort_keys=True), original)

    def test_paused_time_does_not_count_down(self):
        self.timer.toggle()
        self.now += 60
        self.timer.toggle()
        self.now += 3600
        self.timer = FocusTimer(self.path, clock=lambda: self.now)
        self.assertEqual(self.timer.remaining, 1440)
        self.assertFalse(self.timer.running)

    def test_shortening_cycle_does_not_overflow_the_counter(self):
        for _ in range(3):
            self.finish()
            self.finish()
        self.timer.configure(25, 5, 15, 2)
        self.finish()
        self.assertEqual(self.timer.data['mode'], 'long_break')
        self.assertEqual(self.timer.data['completed_in_cycle'], 2)


if __name__ == '__main__':
    unittest.main()
