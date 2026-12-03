#!/usr/bin/env python3
"""Private Google Sheet mirror via existing rclone Drive authorization, without new scopes."""
import fcntl
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from storage import CONFIG, STATE, read, write
from study_store import StudyStore
from study_mobile import mobile_snapshot

DRIVE = 'https://www.googleapis.com/drive/v3'
UPLOAD = 'https://www.googleapis.com/upload/drive/v3'
SHEET = 'application/vnd.google-apps.spreadsheet'
XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
MARKER = 'focusStudyDashboard'


class SyncError(Exception):
    pass


class DriveClient:
    def __init__(self, remote):
        if not isinstance(remote,str) or not remote or any(ch in remote for ch in '\r\n:'):
            raise SyncError('Choose a configured Google Drive connection.')
        # Reuse a valid token; asking for storage quota on every upload adds needless network work.
        def load():
            result=subprocess.run(['rclone','config','dump'],capture_output=True,text=True,timeout=10,check=True)
            config=json.loads(result.stdout).get(remote,{})
            token=config.get('token');token=json.loads(token) if isinstance(token,str) else token
            return config,token
        config,token=load()
        if config.get('type')!='drive' or config.get('team_drive'):
            raise SyncError('Use a personal Google Drive connection for the private study mirror.')
        try:expires=datetime.fromisoformat(token['expiry'].replace('Z','+00:00')).timestamp()
        except (ValueError,KeyError,TypeError):expires=0
        if expires<time.time()+120:
            try:
                result=subprocess.run(['rclone','--contimeout=10s','--timeout=20s','--low-level-retries=1',
                    '--retries=1','about',remote+':','--json'],capture_output=True,timeout=35)
            except subprocess.TimeoutExpired:
                raise SyncError('Google Drive sign-in refresh timed out. Local study data is safe; sync will retry.') from None
            if result.returncode:
                raise SyncError('Google Drive is offline or needs sign-in. Your study data is safe locally.')
            config,token=load()
        self.token=token['access_token']

    def request(self, method, path, data=None, content_type='application/json', raw=False, upload=False):
        url=(UPLOAD if upload else DRIVE)+path
        if data is not None and not isinstance(data,bytes):data=json.dumps(data).encode()
        req=urllib.request.Request(url,data=data,method=method,
            headers={'Authorization':'Bearer '+self.token,'Content-Type':content_type})
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req,timeout=45) as response:
                    result=response.read()
                    return result if raw else (json.loads(result) if result else {})
            except urllib.error.HTTPError as error:
                # Inspect only error codes. Never log bodies, raw config or token-bearing URLs.
                try:
                    detail=json.loads(error.read()).get('error',{})
                    reasons={item.get('reason') for item in detail.get('errors',[])}
                except (ValueError,OSError):reasons=set()
                limited=error.code==429 or bool(reasons&{'rateLimitExceeded','userRateLimitExceeded'})
                transient=limited or (method!='POST' and error.code in (500,502,503,504))
                if transient and attempt<3:
                    time.sleep(2**(attempt+1));continue
                if limited:raise SyncError('Google Drive is temporarily rate-limited. Your data is safe locally; sync will retry.') from None
                if error.code in (401,403):raise SyncError('Google Drive denied access. Check your existing Drive sign-in.') from None
                if error.code==404:raise SyncError('The cloud study dashboard was moved to trash or is unavailable.') from None
                raise SyncError(f'Google Drive could not finish syncing (HTTP {error.code}). Local data is retained.') from None
            except (OSError,TimeoutError):
                raise SyncError('Network unavailable. Study changes will sync when the connection returns.') from None

    def find_mirror(self):
        query=f"trashed=false and appProperties has {{ key='{MARKER}' and value='v1' }}"
        params=urllib.parse.urlencode({'q':query,'spaces':'drive','pageSize':10,
            'fields':'files(id,mimeType,webViewLink,appProperties)','orderBy':'createdTime'})
        files=self.request('GET','/files?'+params).get('files',[])
        return next((item for item in files if item['mimeType']==SHEET),None)

    def upload(self, workbook, file_id=None):
        if file_id:
            metadata=self.request('GET',f'/files/{urllib.parse.quote(file_id,safe="")}?fields=id,mimeType,appProperties,trashed')
            if metadata.get('trashed') or metadata.get('mimeType')!=SHEET or metadata.get('appProperties',{}).get(MARKER)!='v1':
                raise SyncError('The configured cloud file is not this widget’s study mirror. No file was overwritten.')
        else:
            found=self.find_mirror()
            if found:file_id=found['id']
        boundary='focus-'+uuid.uuid4().hex
        metadata={'mimeType':SHEET}
        if not file_id:
            metadata.update(name='Focus Study Dashboard',description='Private automatic study-progress mirror from your PC. Edit topics in the desktop dashboard.',appProperties={MARKER:'v1'})
        body=(f'--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n'.encode()+
              json.dumps(metadata).encode()+f'\r\n--{boundary}\r\nContent-Type: {XLSX}\r\n\r\n'.encode()+
              Path(workbook).read_bytes()+f'\r\n--{boundary}--\r\n'.encode())
        path='/files'+('/'+urllib.parse.quote(file_id,safe='') if file_id else '')
        return self.request('PATCH' if file_id else 'POST',path+'?uploadType=multipart&fields=id,name,mimeType,webViewLink',
                            body,'multipart/related; boundary='+boundary,upload=True)

    def upload_mobile(self,payload,file_id=None):
        marker='focusStudyMobile'
        if file_id:
            metadata=self.request('GET',f'/files/{urllib.parse.quote(file_id,safe="")}?fields=id,mimeType,appProperties,trashed')
            if metadata.get('trashed') or metadata.get('mimeType')!='application/json' or metadata.get('appProperties',{}).get(marker)!='v1':
                raise SyncError('The configured phone snapshot is not this app’s file. No unrelated file was changed.')
        else:
            query=f"trashed=false and appProperties has {{ key='{marker}' and value='v1' }}"
            found=self.request('GET','/files?'+urllib.parse.urlencode({'q':query,'fields':'files(id)','pageSize':1})).get('files',[])
            if found:file_id=found[0]['id']
        boundary='focus-mobile-'+uuid.uuid4().hex
        metadata={'mimeType':'application/json'}
        if not file_id:metadata.update(name='Focus Study Snapshot.json',appProperties={marker:'v1'},description='Private data snapshot for the native Focus Study Android companion.')
        body=(f'--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n'.encode()+json.dumps(metadata).encode()+
              f'\r\n--{boundary}\r\nContent-Type: application/json\r\n\r\n'.encode()+
              json.dumps(payload,ensure_ascii=False,allow_nan=False).encode()+f'\r\n--{boundary}--\r\n'.encode())
        path='/files'+('/'+urllib.parse.quote(file_id,safe='') if file_id else '')
        return self.request('PATCH' if file_id else 'POST',path+'?uploadType=multipart&fields=id,name,webViewLink',body,
                            'multipart/related; boundary='+boundary,upload=True)


def sync(config_path=CONFIG/'study-sync.json', status_path=STATE/'study-sync-status.json', database=STATE/'focus-study.sqlite3', force=False):
    config=read(config_path)
    if not config.get('enabled'):
        return {'disabled':True}
    store=StudyStore(database);snapshot=store.snapshot()
    previous=read(status_path)
    if not force and previous.get('version')==snapshot['version'] and previous.get('mobile_file_id') and (previous.get('file_id') or not config.get('sheet_enabled',True)) and not previous.get('error'):
        return previous
    write(status_path,{**previous,'running':True,'attempted_at':time.time()})
    try:
        client=DriveClient(config.get('remote','saad'))
        mobile=client.upload_mobile(mobile_snapshot(snapshot),config.get('mobile_file_id'))
        latest=read(config_path);latest.update(mobile_file_id=mobile['id'],mobile_url=mobile.get('webViewLink',f'https://drive.google.com/file/d/{mobile["id"]}/view'))
        write(config_path,latest)
        previous.update(mobile_file_id=mobile['id'],mobile_url=latest['mobile_url'],mobile_synced_at=time.time())
        if config.get('sheet_enabled',True):
            from study_export import export_workbook
            with tempfile.TemporaryDirectory(prefix='focus-study-export-') as directory:
                workbook=export_workbook(snapshot,Path(directory)/'study.xlsx')
                result=client.upload(workbook,config.get('file_id'))
            file_id=result['id'];url=result.get('webViewLink') or f'https://docs.google.com/spreadsheets/d/{file_id}/edit'
        else:
            file_id=config.get('file_id');url=config.get('url')
        # Preserve an enable/disable change made while the network request was running.
        latest=read(config_path);latest.update(file_id=file_id,url=url,remote=config.get('remote','saad'))
        write(config_path,latest)
        status={'running':False,'synced_at':time.time(),'version':snapshot['version'],'file_id':file_id,'url':url,
                'mobile_file_id':mobile['id'],'mobile_url':latest.get('mobile_url'),'error':None}
        write(status_path,status)
        return status
    except (SyncError,OSError,ValueError,KeyError,subprocess.SubprocessError) as error:
        message=str(error) if isinstance(error,SyncError) else 'Sync could not finish. Your study data remains stored locally.'
        status={**previous,'running':False,'error':message,'attempted_at':time.time()};write(status_path,status)
        raise SyncError(message) from None


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--force',action='store_true')
    args=parser.parse_args();STATE.mkdir(parents=True,exist_ok=True,mode=0o700)
    with (STATE/'study-sync.lock').open('a+') as lock:
        os.chmod(lock.name,0o600)
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return 0
        try:
            result=sync(force=args.force)
            print('Private study dashboard synced.' if result.get('mobile_file_id') or result.get('file_id') else 'Google study sync is disabled.')
            return 0
        except SyncError as error:
            print(str(error));return 1


if __name__=='__main__':raise SystemExit(main())
