"""Timer persistence and file-display behavior, using disposable fixtures."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from models import FocusTimer,recent_downloads
from storage import write

class Models(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.stamp=1_800_000_000.
    def tearDown(self):self.temp.cleanup()
    def timer(self):return FocusTimer(self.root/'focus.json',clock=lambda:self.stamp)
    def test_pause_restart_and_resume(self):
        timer=self.timer();timer.toggle();self.stamp+=60;timer.toggle()
        self.assertEqual(timer.remaining,1440);self.stamp+=3600;timer=self.timer()
        self.assertFalse(timer.running);self.assertEqual(timer.remaining,1440)
        timer.toggle();self.stamp+=120;self.assertEqual(self.timer().remaining,1320)
    def test_finish_during_restart_is_counted_exactly_once(self):
        timer=self.timer();timer.toggle();self.stamp+=1600;restarted=self.timer()
        self.assertEqual(restarted.data['mode'],'break');self.assertFalse(restarted.running)
        self.assertEqual(restarted.remaining,300);self.assertEqual(len(restarted.data['sessions']),1)
        self.assertEqual(self.timer().today_minutes(),25);self.assertEqual(len(self.timer().data['sessions']),1)
    def test_duration_change_does_not_rewrite_running_session(self):
        timer=self.timer();timer.toggle();timer.set_minutes(50)
        self.assertEqual(timer.duration,1500);self.stamp+=1500
        self.assertEqual(timer.tick(),'focus');self.assertEqual(timer.today_minutes(),25)
        timer.choose('focus');self.assertEqual(timer.duration,3000);self.assertEqual(timer.remaining,3000)
    def test_reset_does_not_add_a_completed_session(self):
        timer=self.timer();timer.toggle();self.stamp+=300;timer.reset()
        self.assertFalse(timer.running);self.assertEqual(timer.remaining,1500);self.assertEqual(timer.today_minutes(),0)
    def test_recent_files_do_not_include_partials_symlinks_or_other_subfolders(self):
        downloads=self.root/'Downloads';downloads.mkdir()
        for name in ['recent.pdf','unfinished.crdownload','x.part','.hidden','Organized/Documents/notes.pdf','Unrelated/private.txt']:
            p=downloads/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('fixture')
        (downloads/'link.pdf').symlink_to(downloads/'recent.pdf')
        with patch.object(Path,'home',return_value=self.root):names={row['name'] for row in recent_downloads(10)}
        self.assertEqual(names,{'recent.pdf','notes.pdf'})
    def test_state_is_private(self):
        p=self.root/'config/preferences.json';write(p,{'width':300});self.assertEqual(p.stat().st_mode&0o777,0o600)
    def test_two_timer_clients_reload_changes_and_count_completion_once(self):
        widget=self.timer();controls=self.timer();controls.toggle();widget.tick()
        self.assertTrue(widget.running);self.stamp+=60;widget.toggle();controls.tick()
        self.assertFalse(controls.running);self.assertEqual(controls.remaining,1440)
        controls.toggle();self.stamp+=1500
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(lambda timer:timer.tick(),[widget,controls]))
        self.assertEqual(len(self.timer().data['sessions']),1)

if __name__=='__main__':unittest.main()
