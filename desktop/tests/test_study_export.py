from datetime import datetime
from pathlib import Path
import json
import tempfile
import unittest
from types import SimpleNamespace
from io import BytesIO
import urllib.error
from unittest.mock import patch
import openpyxl
from storage import write,read
from study_store import StudyStore,ZONE
from study_export import export_workbook
from study_sync import sync,SyncError,DriveClient


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.store=StudyStore(self.root/'study.db')
        self.topic=self.store.save_topic('Graph algorithms',120)
        self.stamp=datetime(2026,12,3,12,tzinfo=ZONE).timestamp()
        self.store.record('one','session',self.topic,self.stamp-3600,self.stamp,3600,'paused')
        self.store.complete('session',self.stamp)

    def test_export_totals_formulas_goals_and_source_notes_are_traceable(self):
        path=export_workbook(self.store.snapshot(now=self.stamp),self.root/'dashboard.xlsx')
        values=openpyxl.load_workbook(path,data_only=True);formulas=openpyxl.load_workbook(path,data_only=False)
        self.assertEqual(values.sheetnames,['Dashboard','Topics','Log','Completed','Daily','Data Sources'])
        self.assertEqual(values['Dashboard']['B5'].value,1)
        self.assertEqual(values['Dashboard']['B6'].value,1)
        self.assertEqual(values['Dashboard']['B7'].value,1)
        self.assertTrue(formulas['Dashboard']['B5'].value.startswith('=SUM('))
        row=next(row for row in values['Dashboard'].iter_rows(min_row=10) if row[0].value=='Graph algorithms')
        self.assertEqual(row[2].value,1);self.assertEqual(row[3].value,2);self.assertEqual(row[4].value,.5)
        self.assertIsNotNone(formulas['Log']['A1'].comment)
        self.assertEqual(len(formulas['Dashboard']._charts),1)

    def test_user_topic_text_is_never_evaluated_as_a_formula(self):
        self.store.save_topic('=1+1',30)
        path=export_workbook(self.store.snapshot(now=self.stamp),self.root/'safe.xlsx')
        book=openpyxl.load_workbook(path,data_only=False)
        cell=next(row[1] for row in book['Topics'].iter_rows(min_row=2) if row[1].value=='=1+1')
        self.assertEqual(cell.data_type,'s')

    def test_sync_preserves_cloud_file_identity_and_uploads_only_when_changed(self):
        config=self.root/'sync.json';status=self.root/'status.json'
        write(config,{'enabled':True,'remote':'test'})
        calls=[]
        class Client:
            def __init__(self,remote):self.remote=remote
            def upload_mobile(self,payload,file_id=None):return {'id':'mobile-stable','webViewLink':'https://drive.google.com/file/d/mobile-stable/view'}
            def upload(self,path,file_id=None):
                self.assert_path=Path(path);assert self.assert_path.exists()
                calls.append(file_id);return {'id':'stable-id','webViewLink':'https://docs.google.com/spreadsheets/d/stable-id/edit'}
        with patch('study_sync.DriveClient',Client):
            first=sync(config,status,self.store.path)
            self.assertEqual(read(config)['file_id'],'stable-id')
            sync(config,status,self.store.path)
            self.assertEqual(calls,[None])
            self.store.save_topic('Probability',60)
            second=sync(config,status,self.store.path)
            self.assertEqual(calls,[None,'stable-id'])
            self.assertEqual(first['url'],second['url'])

    def test_network_failure_keeps_local_records_and_last_success(self):
        config=self.root/'sync.json';status=self.root/'status.json'
        write(config,{'enabled':True,'remote':'test'})
        write(status,{'synced_at':123,'file_id':'existing'})
        original=self.store.snapshot()['total_seconds']
        with patch('study_sync.DriveClient',side_effect=SyncError('Offline')):
            with self.assertRaises(SyncError):sync(config,status,self.store.path)
        self.assertEqual(read(status)['synced_at'],123)
        self.assertEqual(self.store.snapshot()['total_seconds'],original)
        self.assertFalse(read(status)['running'])

    def test_valid_existing_authorization_does_not_make_a_storage_quota_request(self):
        config={'test':{'type':'drive','token':json.dumps({'access_token':'synthetic-token','expiry':'2099-01-01T00:00:00Z'})}}
        with patch('study_sync.subprocess.run',return_value=SimpleNamespace(stdout=json.dumps(config),returncode=0)) as run:
            client=DriveClient('test')
        self.assertEqual(client.token,'synthetic-token')
        self.assertEqual(run.call_count,1)
        self.assertEqual(run.call_args.args[0],['rclone','config','dump'])

    def test_phone_only_mode_keeps_one_private_snapshot_and_skips_spreadsheets(self):
        config=self.root/'sync.json';status=self.root/'status.json'
        write(config,{'enabled':True,'remote':'test','sheet_enabled':False})
        calls=[]
        class Client:
            def __init__(self,remote):pass
            def upload_mobile(self,payload,file_id=None):calls.append(file_id);return {'id':'mobile-stable'}
            def upload(self,*args,**kwargs):raise AssertionError('Phone-only mode must not generate a spreadsheet')
        with patch('study_sync.DriveClient',Client):
            one=sync(config,status,self.store.path);two=sync(config,status,self.store.path)
        self.assertEqual(calls,[None]);self.assertEqual(one['mobile_file_id'],two['mobile_file_id'])

    def test_drive_rate_limit_retries_without_misreporting_sign_in_failure(self):
        error=urllib.error.HTTPError('https://www.googleapis.com/drive/v3/files/x',403,'rate limit',{},
            BytesIO(json.dumps({'error':{'errors':[{'reason':'rateLimitExceeded'}]}}).encode()))
        response=unittest.mock.MagicMock()
        response.__enter__.return_value.read.return_value=b'{"id":"stable"}'
        client=object.__new__(DriveClient);client.token='synthetic'
        with patch('study_sync.urllib.request.urlopen',side_effect=[error,response]) as request,patch('study_sync.time.sleep') as sleep:
            self.assertEqual(client.request('GET','/files/x'),{'id':'stable'})
        self.assertEqual(request.call_count,2);sleep.assert_called_once_with(2)


if __name__=='__main__':unittest.main()
