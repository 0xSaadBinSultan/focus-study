from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo
from models import FocusTimer
from study_store import StudyStore, UNASSIGNED
from storage import write


class StudyTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.wall = 1_800_000_000.0
        self.mono = 1000.0
        self.timer = self.load()
        self.store = self.timer.study
        self.math = self.store.save_topic('Probability', 120)
        self.code = self.store.save_topic('Graph algorithms', 180)

    def load(self):
        return FocusTimer(self.root/'focus.json', clock=lambda:self.wall, monotonic=lambda:self.mono)

    def advance(self, seconds):
        self.wall += seconds
        self.mono += seconds

    def seconds(self, topic=None):
        data=self.store.snapshot()
        return next(t['seconds'] for t in data['topics'] if t['id']==topic) if topic else data['total_seconds']

    def test_partial_pause_reset_and_skip_keep_actual_study_time(self):
        self.timer.select_topic(self.math); self.timer.toggle(); self.advance(600)
        self.timer.toggle()
        self.assertEqual(self.seconds(self.math), 600)
        self.timer.reset(); self.timer.skip()
        self.assertEqual(self.seconds(self.math), 600)
        self.assertEqual(self.store.snapshot()['completed_sessions'], 0)

    def test_switching_topics_preserves_countdown_and_splits_time(self):
        self.timer.select_topic(self.math); self.timer.toggle(); self.advance(120)
        remaining=self.timer.remaining
        self.timer.select_topic(self.code)
        self.assertEqual(self.timer.remaining, remaining)
        self.advance(180); self.timer.toggle()
        self.assertEqual(self.seconds(self.math), 120)
        self.assertEqual(self.seconds(self.code), 180)

    def test_breaks_and_paused_time_are_not_study(self):
        self.timer.choose('break'); self.timer.toggle(); self.advance(100); self.timer.toggle()
        self.assertEqual(self.seconds(), 0)
        self.timer.choose('focus'); self.timer.select_topic(self.math); self.timer.toggle()
        self.advance(90); self.timer.toggle(); self.advance(600); self.timer.toggle()
        self.advance(60); self.timer.toggle()
        self.assertEqual(self.seconds(), 150)

    def test_completion_tracks_focus_once_and_new_auto_focus_uses_topic(self):
        self.timer.configure(1,1,1,4,True,True)
        self.timer.select_topic(self.math); self.timer.toggle(); self.advance(61); self.timer.tick()
        self.assertEqual(self.seconds(self.math), 60)
        self.assertEqual(self.store.snapshot()['completed_sessions'], 1)
        self.advance(61); self.timer.tick(); self.advance(20); self.timer.toggle()
        self.assertEqual(self.seconds(self.math), 80)

    def test_suspend_excludes_sleeping_time(self):
        self.timer.select_topic(self.math); self.timer.toggle()
        self.mono += 10; self.wall += 3600
        self.timer.tick()
        self.assertEqual(self.seconds(self.math), 10)
        self.assertEqual(self.store.snapshot()['completed_sessions'], 1)

    def test_restart_and_concurrent_timer_instances_do_not_double_count(self):
        self.timer.select_topic(self.math); self.timer.toggle(); self.advance(90)
        second=self.load(); self.advance(30); second.toggle(); self.timer.tick()
        self.assertEqual(self.seconds(), 120)

    def test_ledger_commit_before_timer_save_is_idempotent_after_crash(self):
        self.timer.select_topic(self.math); self.timer.toggle(); self.advance(80)
        with patch('models.write',side_effect=OSError('simulated disk failure')):
            with self.assertRaises(OSError):self.timer.checkpoint_study()
        self.advance(40); recovered=self.load(); recovered.toggle()
        self.assertEqual(self.seconds(self.math), 120)

    def test_legacy_history_is_preserved_and_imported_only_once(self):
        root=self.root/'old'; root.mkdir()
        path=root/'focus.json'; history=[{'ended':self.wall-100,'seconds':1500}]
        write(path,{'sessions':history})
        one=FocusTimer(path,clock=lambda:self.wall,monotonic=lambda:self.mono)
        two=FocusTimer(path,clock=lambda:self.wall,monotonic=lambda:self.mono)
        self.assertEqual(two.data['sessions'],history)
        data=one.study.snapshot()
        self.assertEqual(data['total_seconds'],1500)
        self.assertEqual(len(data['intervals']),1)
        self.assertTrue(data['intervals'][0]['legacy'])
        self.assertEqual(data['intervals'][0]['topic_id'],UNASSIGNED)

    def test_topic_goal_status_and_duplicate_validation(self):
        with self.assertRaises(ValueError):self.store.save_topic(' probability ')
        with self.assertRaises(ValueError):self.store.save_topic('Bad',-1)
        self.store.save_topic('Probability',60,'completed','Reviewed Bayes',self.math)
        topic=self.store.topic(self.math)
        self.assertEqual(topic['status'],'completed')
        self.assertEqual(topic['goal_minutes'],60)

    def test_midnight_is_split_in_the_requested_timezone(self):
        zone=ZoneInfo('America/New_York')
        started=datetime(2026,12,2,23,55,tzinfo=zone).timestamp()
        self.store.record('midnight','session',self.math,started,started+600,600,'paused')
        data=self.store.snapshot(days=1,now=started+600)
        self.assertAlmostEqual(data['total_seconds'],300)

    def test_concurrent_interval_retries_keep_maximum_total(self):
        def save(seconds):self.store.record('same','session',self.math,self.wall,self.wall+seconds,seconds,'studying')
        with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(save,[40,50,30,80]))
        self.assertEqual(self.seconds(),80)

    def test_dashboard_topic_request_is_consumed_once(self):
        self.store.request_topic(self.code)
        self.assertEqual(self.store.take_requested_topic(),self.code)
        self.assertIsNone(self.store.take_requested_topic())

    def test_pre_upgrade_session_that_expired_is_kept_as_historical_unassigned(self):
        root=self.root/'expired';root.mkdir()
        path=root/'focus.json';write(path,{'deadline':self.wall-10,'remaining':1500,'session_seconds':1500})
        timer=FocusTimer(path,clock=lambda:self.wall,monotonic=lambda:self.mono)
        self.assertEqual(timer.study.snapshot()['total_seconds'],1500)
        self.assertEqual(timer.study.snapshot()['completed_sessions'],1)
        self.assertTrue(timer.study.snapshot()['intervals'][0]['legacy'])


if __name__=='__main__':unittest.main()
