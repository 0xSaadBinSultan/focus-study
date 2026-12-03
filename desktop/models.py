"""Small read-only health samples and a durable, restart-safe focus clock."""
from datetime import datetime
import os
import fcntl
import threading
from functools import wraps
from pathlib import Path
import shutil
import time
import uuid
from storage import STATE,read,write

class HealthSampler:
    def __init__(self):self.previous=None
    def sample(self):
        cpu=[int(n) for n in Path('/proc/stat').read_text().splitlines()[0].split()[1:9]]
        total=sum(cpu);idle=cpu[3]+cpu[4];percent=None
        if self.previous and total>self.previous[0]:percent=max(0,min(100,100*(1-(idle-self.previous[1])/(total-self.previous[0]))))
        self.previous=(total,idle)
        memory={line.split(':')[0]:int(line.split()[1])*1024 for line in Path('/proc/meminfo').read_text().splitlines() if len(line.split())>=2 and line.split()[1].isdigit()}
        usage=shutil.disk_usage(Path.home());batteries=[];temperatures=[]
        for b in Path('/sys/class/power_supply').glob('BAT*'):
            def number(name):
                try:return float((b/name).read_text())
                except (OSError,ValueError):return None
            try:status=(b/'status').read_text().strip()
            except OSError:status='Unknown'
            energy,rate=number('energy_now'),number('power_now')
            if energy is None or not rate:energy,rate=number('charge_now'),number('current_now')
            full,design=number('energy_full'),number('energy_full_design')
            if not full or not design:full,design=number('charge_full'),number('charge_full_design')
            batteries.append({'percent':number('capacity'),'status':status,'hours':energy/rate if energy is not None and rate and status=='Discharging' else None,'health':100*full/design if full and design else None})
        for hw in Path('/sys/class/hwmon').glob('hwmon*'):
            try:device=(hw/'name').read_text().strip()
            except OSError:continue
            if device not in ('coretemp','k10temp','cpu_thermal','zenpower'):continue
            for sensor in hw.glob('temp*_input'):
                try:temperatures.append(float(sensor.read_text())/1000)
                except (OSError,ValueError):pass
        modules=set()
        try:modules={line.split()[0] for line in Path('/proc/modules').read_text().splitlines()}
        except OSError:pass
        return {'cpu':percent,'memory_total':memory['MemTotal'],'memory_used':memory['MemTotal']-memory['MemAvailable'],
                'disk_total':usage.total,'disk_free':usage.free,'battery':batteries[0] if batteries else None,
                'temperature':max(temperatures) if temperatures else None,'vmware_ready':{'vmmon','vmnet'}<=modules,
                'backup':read(Path.home()/'.local/state/laptop-kit/backup/status.json')}

def age(stamp):
    if not stamp:return 'not recorded'
    try:
        seconds=max(0,(datetime.now().astimezone()-datetime.fromisoformat(stamp)).total_seconds())
        if seconds<60:return 'just now'
        if seconds<3600:return f'{int(seconds//60)} min ago'
        if seconds<86400:return f'{int(seconds//3600)} h ago'
        return f'{int(seconds//86400)} days ago'
    except (ValueError,TypeError):return 'unknown'

def human(size):
    if size>=1024**3:return f'{size/1024**3:.1f} GB'
    if size>=1024**2:return f'{size/1024**2:.1f} MB'
    return f'{size/1024:.0f} KB'

def atomic_focus(method):
    @wraps(method)
    def wrapped(self,*args,**kwargs):
        with self._mutex:
            if self._editing:return method(self,*args,**kwargs)
            self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
            fd=os.open(self.path.with_name('.'+self.path.name+'.lock'),os.O_CREAT|os.O_RDWR,0o600)
            with os.fdopen(fd,'r+') as stream:
                fcntl.flock(stream,fcntl.LOCK_EX)
                try:
                    latest=read(self.path)
                    if latest:self.data.update(latest)
                    self.data.setdefault('session_seconds',60*self.data[self.data['mode']+'_minutes'])
                    self._editing=True
                    return method(self,*args,**kwargs)
                finally:self._editing=False;fcntl.flock(stream,fcntl.LOCK_UN)
    return wrapped

class FocusTimer:
    MODES = {'focus': 'Focus', 'break': 'Short break', 'long_break': 'Long break'}

    def __init__(self, path=None, clock=time.time, monotonic=time.monotonic, study_path=None):
        self.path = Path(path) if path else STATE / 'focus.json'
        self.clock = clock
        self.monotonic = monotonic
        from study_store import StudyStore, boot_id, UNASSIGNED
        self.boot = boot_id()
        self.study = StudyStore(study_path or self.path.with_name('focus-study.sqlite3'))
        self._mutex = threading.RLock()
        self._editing = False
        self.data = {
            'mode': 'focus', 'focus_minutes': 25, 'break_minutes': 5,
            'long_break_minutes': 15, 'long_break_every': 4,
            'completed_in_cycle': 0, 'auto_start_breaks': False,
            'auto_start_focus': False, 'remaining': 1500,
            'deadline': None, 'sessions': [], **read(self.path),
        }
        self.data.setdefault('topic_id', UNASSIGNED)
        self.data.setdefault('study_tracking', None)
        self.data.setdefault('study_session_id', None)
        self.data.setdefault('pending_completion', None)
        if not self.study.topic(self.data['topic_id']):
            self.data['topic_id'] = UNASSIGNED
        self.study.import_legacy(self.data['sessions'])
        if self.data['mode'] not in self.MODES:
            self.data['mode'] = 'focus'
        for key, default, low, high in (
            ('focus_minutes', 25, 1, 180), ('break_minutes', 5, 1, 60),
            ('long_break_minutes', 15, 1, 120), ('long_break_every', 4, 1, 12),
        ):
            value = self.data.get(key)
            if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
                self.data[key] = default
        self.data['long_break_minutes'] = max(self.data['break_minutes'], self.data['long_break_minutes'])
        count = self.data.get('completed_in_cycle', 0)
        self.data['completed_in_cycle'] = max(0, min(self.data['long_break_every'], count if isinstance(count, int) else 0))
        self.data.setdefault('session_seconds', 60 * self.data[self.data['mode'] + '_minutes'])
        if not isinstance(self.data['session_seconds'], (int, float)) or self.data['session_seconds'] <= 0:
            self.data['session_seconds'] = 60 * self.data[self.data['mode'] + '_minutes']
        self.tick()

    @property
    def running(self):
        return self.data['deadline'] is not None

    @property
    def duration(self):
        return self.data['session_seconds']

    @property
    def remaining(self):
        if self.running:
            return max(0, int(__import__('math').ceil(self.data['deadline'] - self.clock())))
        return max(0, int(self.data['remaining']))

    def save(self):
        write(self.path, self.data)

    @atomic_focus
    def toggle(self):
        self.tick()
        if self.running:
            self._flush_study('paused')
            self.data['remaining'] = self.remaining
            self.data['deadline'] = None
        else:
            if self.remaining == 0:
                self.data['remaining'] = self.duration
            self.data['deadline'] = self.clock() + self.remaining
            self._begin_study()
        self.save()

    @atomic_focus
    def reset(self):
        self._flush_study('reset')
        seconds = 60 * self.data[self.data['mode'] + '_minutes']
        self.data.update(deadline=None, remaining=seconds, session_seconds=seconds)
        self.data['study_session_id'] = None
        self.data['pending_completion'] = None
        self.save()

    @atomic_focus
    def choose(self, mode):
        if mode not in self.MODES:
            raise ValueError('Unknown session type')
        if self.data['mode'] == 'long_break' and mode != 'long_break':
            self.data['completed_in_cycle'] = 0
        self.data['mode'] = mode
        self.reset()

    @atomic_focus
    def skip(self):
        self.tick()
        self.choose('break' if self.data['mode'] == 'focus' else 'focus')

    @atomic_focus
    def restart_cycle(self):
        self.data['completed_in_cycle'] = 0
        self.data['mode'] = 'focus'
        self.reset()

    @atomic_focus
    def configure(self, focus, short, long, every, auto_breaks=False, auto_focus=False):
        for value, low, high in [(focus, 1, 180), (short, 1, 60), (long, 1, 120), (every, 1, 12)]:
            if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
                raise ValueError('Choose valid whole-minute durations and a cycle between 1 and 12.')
        if long < short:
            raise ValueError('The long break must be at least as long as the short break.')
        untouched = not self.running and self.remaining == self.duration
        self.data.update(focus_minutes=focus, break_minutes=short, long_break_minutes=long,
                         long_break_every=every, auto_start_breaks=bool(auto_breaks),
                         auto_start_focus=bool(auto_focus))
        self.data['completed_in_cycle'] = min(every, self.data['completed_in_cycle'])
        if untouched:
            self.reset()
        else:
            self.save()

    @atomic_focus
    def set_minutes(self, minutes):
        self.configure(minutes, self.data['break_minutes'], self.data['long_break_minutes'],
                       self.data['long_break_every'], self.data['auto_start_breaks'], self.data['auto_start_focus'])

    @atomic_focus
    def tick(self):
        if not self.running or self.remaining > 0:
            if self.running and self.data['mode'] == 'focus':
                tracker = self.data.get('study_tracking')
                if not tracker or tracker.get('boot') != self.boot:
                    self._begin_study()
                    self.save()
                elif self.monotonic()-tracker['mono'] >= 30:
                    self._flush_study('studying')
                    self._begin_study()
                    self.save()
            return None
        finished, ended = self.data['mode'], self.data['deadline']
        session_id = self.data.get('study_session_id')
        self._flush_study('completed')
        if finished == 'focus':
            if session_id:
                self.study.complete(session_id, ended)
            else:
                import hashlib
                identifier='legacy-'+hashlib.sha256(f'{float(ended):.6f}:{float(self.duration):.6f}'.encode()).hexdigest()
                self.study.record(identifier,identifier,'unassigned',ended-self.duration,ended,self.duration,'completed',legacy=True)
                self.study.complete(identifier,ended)
            self.data['sessions'].append({'ended': ended, 'seconds': self.duration})
            self.data['completed_in_cycle'] = min(self.data['long_break_every'], self.data['completed_in_cycle'] + 1)
            next_mode = 'long_break' if self.data['completed_in_cycle'] >= self.data['long_break_every'] else 'break'
        else:
            next_mode = 'focus'
            if finished == 'long_break':
                self.data['completed_in_cycle'] = 0
        self.data['sessions'] = [s for s in self.data['sessions'] if self.clock() - s['ended'] < 370 * 86400]
        seconds = 60 * self.data[next_mode + '_minutes']
        auto = self.data['auto_start_focus'] if next_mode == 'focus' else self.data['auto_start_breaks']
        self.data.update(mode=next_mode, remaining=seconds, session_seconds=seconds,
                         deadline=self.clock() + seconds if auto else None)
        self.data['pending_completion'] = finished
        self.data['study_session_id'] = None
        if auto:
            self._begin_study()
        self.save()
        return finished

    def _begin_study(self):
        if self.data['mode'] != 'focus' or not self.running:
            self.data['study_tracking'] = None
            return
        self.data['study_session_id'] = self.data.get('study_session_id') or str(uuid.uuid4())
        self.data['study_tracking'] = {
            'id': str(uuid.uuid4()), 'session_id': self.data['study_session_id'],
            'topic_id': self.data['topic_id'], 'wall': self.clock(), 'mono': self.monotonic(),
            'boot': self.boot, 'cap': self.remaining}

    def _flush_study(self, reason):
        tracker = self.data.get('study_tracking')
        if tracker and tracker.get('boot') == self.boot:
            elapsed = min(tracker['cap'], max(0, self.monotonic()-tracker['mono']))
            # A monotonic clock excludes suspend. Keep the credited interval out of its sleeping gap.
            ended = tracker['wall']+elapsed
            self.study.record(tracker['id'], tracker['session_id'], tracker['topic_id'],
                              tracker['wall'], ended, elapsed, reason)
        self.data['study_tracking'] = None

    @atomic_focus
    def select_topic(self, identifier):
        if not self.study.topic(identifier):
            raise ValueError('Choose an existing study topic.')
        self.tick()
        self._flush_study('topic changed')
        self.data['topic_id'] = identifier
        self._begin_study()
        self.save()

    @atomic_focus
    def checkpoint_study(self):
        self._flush_study('studying')
        self._begin_study()
        self.save()

    @atomic_focus
    def consume_completion(self):
        result=self.data.get('pending_completion')
        if result:
            self.data['pending_completion']=None
            self.save()
        return result

    def today_minutes(self):
        today = datetime.fromtimestamp(self.clock()).date()
        return sum(s['seconds'] for s in self.data['sessions'] if datetime.fromtimestamp(s['ended']).date() == today) // 60

    def today_sessions(self):
        today = datetime.fromtimestamp(self.clock()).date()
        return sum(datetime.fromtimestamp(s['ended']).date() == today for s in self.data['sessions'])

def recent_downloads(limit=4):
    root=Path.home()/'Downloads';files=[]
    folders=[root]
    organized=root/'Organized'
    if organized.is_dir() and not organized.is_symlink():folders.extend(p for p in organized.iterdir() if p.is_dir() and not p.is_symlink())
    for folder in folders:
        try:
            for p in folder.iterdir():
                if p.name.startswith('.') or p.is_symlink() or p.suffix.lower() in ('.part','.crdownload','.download','.tmp') or not p.is_file():continue
                try:s=p.stat();files.append({'path':str(p),'name':p.name,'bytes':s.st_size,'mtime':s.st_mtime})
                except OSError:continue
        except OSError:continue
    return sorted(files,key=lambda f:f['mtime'],reverse=True)[:limit]
