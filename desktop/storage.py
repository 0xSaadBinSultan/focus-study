"""Atomic private files for desktop preferences and timer state."""
from contextlib import contextmanager
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import tempfile

HOME=Path.home()
CONFIG=HOME/'.config/laptop-widgets'
STATE=HOME/'.local/state/laptop-widgets'

def read(path,default=None):
    try:return json.loads(Path(path).read_text())
    except (OSError,ValueError):return {} if default is None else default

def private_dir(path):
    path=Path(path);path.mkdir(parents=True,exist_ok=True,mode=0o700);return path

def write(path,data):
    path=Path(path);private_dir(path.parent)
    fd,tmp=tempfile.mkstemp(prefix='.'+path.name+'-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as stream:
            json.dump(data,stream,ensure_ascii=False,indent=2);stream.write('\n');stream.flush();os.fsync(stream.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def now():return datetime.now().astimezone().isoformat(timespec='seconds')

@contextmanager
def lock(name):
    with (private_dir(STATE)/(name+'.lock')).open('a+') as stream:
        os.chmod(stream.name,0o600);fcntl.flock(stream,fcntl.LOCK_EX)
        try:yield
        finally:fcntl.flock(stream,fcntl.LOCK_UN)
