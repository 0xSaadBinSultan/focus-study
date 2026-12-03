from pathlib import Path
from datetime import datetime
import tempfile
import unittest
from study_store import StudyStore,ZONE
from study_mobile import mobile_snapshot


class MobileTests(unittest.TestCase):
    def test_phone_totals_and_topic_periods_match_the_same_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            store=StudyStore(Path(directory)/'study.db');topic=store.save_topic('Graphs',120)
            now=datetime(2026,12,3,12,tzinfo=ZONE).timestamp()
            store.record('today','a',topic,now-600,now,600,'paused')
            store.record('yesterday','b',topic,now-86400-1200,now-86400,1200,'paused')
            store.complete('a',now)
            data=mobile_snapshot(store.snapshot(now=now))
            self.assertEqual(data['totals']['1'],600)
            self.assertEqual(data['totals']['7'],1800)
            self.assertEqual(data['totals']['all'],1800)
            self.assertEqual(data['completed']['1'],1)
            row=next(item for item in data['topics'] if item['id']==topic)
            self.assertEqual(row['seconds']['7'],1800)
            self.assertEqual(row['goal_minutes'],120)
            self.assertTrue(data['view_only'])
            self.assertEqual(data['schema_version'],1)
            self.assertIsInstance(data['recent'][0]['legacy'],bool)

    def test_mobile_payload_uses_an_explicit_field_allowlist(self):
        with tempfile.TemporaryDirectory() as directory:
            store=StudyStore(Path(directory)/'study.db');store.save_topic('Math')
            snapshot=store.snapshot();snapshot['private_credential']='do-not-export'
            snapshot['topics'][0]['private_credential']='do-not-export'
            import json
            self.assertNotIn('do-not-export',json.dumps(mobile_snapshot(snapshot)))


if __name__=='__main__':unittest.main()
