#!/usr/bin/env python3
"""Install study topics and dashboard with private backups; update only Focus."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import py_compile
import shutil
import sqlite3
import subprocess
import tempfile
import time
from storage import read,write

ROOT=Path(__file__).resolve().parent
TARGET=Path.home()/'.local/share/laptop-widgets'
CONFIG=Path.home()/'.config/laptop-widgets'
STATE=Path.home()/'.local/state/laptop-widgets'
SERVICE='laptop-widget@focus.service'
CODE=('models.py','widgets.py','study_store.py','study_dialogs.py','study_runtime.py',
      'study_dashboard.py','study_export.py','study_sync.py','study_mobile.py')


def service(*arguments,check=False):
    environment=dict(os.environ);runtime=Path(f'/run/user/{os.getuid()}')
    if (runtime/'bus').is_socket():
        environment['XDG_RUNTIME_DIR']=str(runtime)
        environment['DBUS_SESSION_BUS_ADDRESS']='unix:path='+str(runtime/'bus')
    return subprocess.run(['systemctl','--user',*arguments],env=environment,check=check,text=True,capture_output=True)


def copy_atomic(source,target):
    target.parent.mkdir(parents=True,exist_ok=True)
    fd,temporary=tempfile.mkstemp(prefix='.'+target.name+'-',dir=target.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(source.read_bytes());stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,target)
    finally:
        if os.path.exists(temporary):os.unlink(temporary)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--google-remote',help='Enable the private mirror using this existing personal rclone Drive remote')
    parser.add_argument('--phone-only',action='store_true',help='Update the Android snapshot and pause the spreadsheet mirror')
    args=parser.parse_args()
    if os.geteuid()==0:raise SystemExit('Run as your desktop user, without sudo.')
    if not (TARGET/'widgets.py').is_file():raise SystemExit('The existing Focus widget was not found.')
    for name in CODE:py_compile.compile(str(ROOT/name),doraise=True)
    if args.google_remote:
        subprocess.run(['/usr/bin/python3','-c','import xlsxwriter'],check=True)
        if not shutil.which('rclone'):raise SystemExit('The existing rclone Google Drive connection is required.')
    status=service('is-active',SERVICE)
    if status.returncode not in (0,3,4):raise RuntimeError(status.stderr.strip())
    active=status.returncode==0
    if active:service('stop',SERVICE,check=True)
    base=STATE/'focus-upgrades';base.mkdir(parents=True,exist_ok=True,mode=0o700)
    backup=Path(tempfile.mkdtemp(prefix=datetime.now().strftime('%Y%m%d-%H%M%S-study-'),dir=base))
    entry=Path.home()/'.local/share/applications/laptop-study-dashboard.desktop'
    targets=[*(TARGET/name for name in CODE),TARGET/'FOCUS.md',STATE/'focus.json',CONFIG/'focus-position.json',CONFIG/'study-sync.json',entry]
    records=[]
    try:
        for index,target in enumerate(targets):
            if target.is_symlink():raise RuntimeError('Refusing to overwrite a symlink: '+target.name)
            record={'path':str(target),'existed':target.exists(),'backup':f'{index}-{target.name}'}
            if target.exists():shutil.copy2(target,backup/record['backup']);os.chmod(backup/record['backup'],0o600)
            records.append(record)
        write(backup/'files.json',records)
        database=STATE/'focus-study.sqlite3'
        if database.exists():
            with sqlite3.connect(database) as source,sqlite3.connect(backup/'focus-study.sqlite3') as destination:
                source.backup(destination)
            os.chmod(backup/'focus-study.sqlite3',0o600)
        for name in CODE:copy_atomic(ROOT/name,TARGET/name)
        copy_atomic(ROOT/'README.md',TARGET/'FOCUS.md')
        from study_store import StudyStore
        StudyStore(database).import_legacy(read(STATE/'focus.json').get('sessions',[]))
        position=read(CONFIG/'focus-position.json')
        if isinstance(position,dict) and position.get('height',0)<440:
            position.update(width=max(270,position.get('width',270)),height=max(250,position.get('height',250)))
            write(CONFIG/'focus-position.json',position)
        if args.google_remote or args.phone_only:
            config=read(CONFIG/'study-sync.json');config['enabled']=True
            if args.google_remote:config['remote']=args.google_remote
            if args.phone_only:config['sheet_enabled']=False
            write(CONFIG/'study-sync.json',config)
        entry.parent.mkdir(parents=True,exist_ok=True)
        entry.write_text(f'''[Desktop Entry]
Type=Application
Name=Study Dashboard
Comment=Study time, topics, goals and progress
Exec=/usr/bin/python3 {TARGET}/study_dashboard.py
Icon=office-chart-bar
Terminal=false
Categories=Education;Utility;
''');entry.chmod(0o644)
        subprocess.run(['desktop-file-validate',str(entry)],check=True,capture_output=True)
        subprocess.run(['update-desktop-database',str(entry.parent)],check=True,capture_output=True)
        if active:
            service('start',SERVICE,check=True);time.sleep(2)
            if service('is-active',SERVICE).returncode:raise RuntimeError('Updated timer did not remain active.')
    except Exception:
        service('stop',SERVICE)
        for record in records:
            target=Path(record['path'])
            if record['existed']:copy_atomic(backup/record['backup'],target)
            else:target.unlink(missing_ok=True)
        if active:service('start',SERVICE)
        raise
    print('Study tracking and dashboard installed'+(' and Focus restarted.' if active else '.'))
    print('Timer history, selected audio and existing other widgets were preserved.')
    print('Private rollback backup:',backup)


if __name__=='__main__':main()
