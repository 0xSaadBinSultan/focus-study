"""Private SQLite study ledger: durable topics and idempotent time intervals."""
from contextlib import contextmanager
from datetime import datetime, timedelta
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import time
import uuid
from zoneinfo import ZoneInfo

ZONE = ZoneInfo('America/New_York')
UNASSIGNED = 'unassigned'
STATUSES = ('ongoing', 'completed', 'archived')


def duration(seconds):
    seconds = max(0, int(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f'{hours}h {minutes:02d}m' if hours else f'{minutes}m {seconds:02d}s'


def boot_id():
    try:
        return Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    except OSError:
        return 'process-' + str(os.getpid())


def split_interval(row):
    left,end=row['started'],max(row['started'],row['ended'])
    wall=max(.000001,end-left)
    while left<end:
        day=datetime.fromtimestamp(left,ZONE).date()
        right=min(end,datetime.combine(day+timedelta(days=1),datetime.min.time(),ZONE).timestamp())
        yield left,right,row['seconds']*(right-left)/wall,str(day)
        left=right


class StudyStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.connect() as db:
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS topics (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, normalized TEXT NOT NULL UNIQUE,
                    goal_minutes REAL NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'ongoing',
                    notes TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS intervals (
                    id TEXT PRIMARY KEY, session_id TEXT NOT NULL, topic_id TEXT NOT NULL,
                    started REAL NOT NULL, ended REAL NOT NULL, seconds REAL NOT NULL,
                    reason TEXT NOT NULL, legacy INTEGER NOT NULL DEFAULT 0);
                CREATE INDEX IF NOT EXISTS intervals_topic ON intervals(topic_id);
                CREATE INDEX IF NOT EXISTS intervals_started ON intervals(started);
                CREATE TABLE IF NOT EXISTS completions (id TEXT PRIMARY KEY, ended REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            ''')
            db.execute('INSERT OR IGNORE INTO topics VALUES (?,?,?,?,?,?,?,?)',
                       (UNASSIGNED, 'Unassigned', 'unassigned', 0, 'ongoing', '', time.time(), time.time()))
        os.chmod(self.path, 0o600)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    @staticmethod
    def _changed(db):
        db.execute("INSERT INTO meta VALUES ('version','1') ON CONFLICT(key) DO UPDATE SET value=CAST(value AS INTEGER)+1")

    def version(self):
        with self.connect() as db:
            row = db.execute("SELECT value FROM meta WHERE key='version'").fetchone()
            return int(row[0]) if row else 0

    def topics(self, include_archived=False):
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                'SELECT * FROM topics ' + ('' if include_archived else "WHERE status!='archived' ") +
                'ORDER BY CASE WHEN id=? THEN 1 ELSE 0 END, name COLLATE NOCASE', (UNASSIGNED,))]

    def topic(self, identifier):
        with self.connect() as db:
            row = db.execute('SELECT * FROM topics WHERE id=?', (identifier,)).fetchone()
            return dict(row) if row else None

    def save_topic(self, name, goal_minutes=0, status='ongoing', notes='', identifier=None):
        name = name.strip()
        if not name or len(name) > 100 or any(ord(ch) < 32 for ch in name):
            raise ValueError('Enter a topic name between 1 and 100 characters.')
        if not math.isfinite(float(goal_minutes)) or not 0 <= float(goal_minutes) <= 600000:
            raise ValueError('Choose a goal between 0 and 10,000 hours; zero means no time goal.')
        if status not in STATUSES:
            raise ValueError('Choose an ongoing, completed or archived status.')
        if len(notes) > 10000:
            raise ValueError('Keep topic notes below 10,000 characters.')
        identifier = identifier or str(uuid.uuid4())
        if identifier == UNASSIGNED:
            raise ValueError('The Unassigned topic is reserved for uncategorized and historical study.')
        stamp = time.time()
        try:
            with self.connect() as db:
                db.execute('''INSERT INTO topics VALUES (?,?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET name=excluded.name,normalized=excluded.normalized,
                    goal_minutes=excluded.goal_minutes,status=excluded.status,notes=excluded.notes,updated=excluded.updated''',
                    (identifier, name, name.casefold(), float(goal_minutes), status, notes, stamp, stamp))
                self._changed(db)
        except sqlite3.IntegrityError:
            raise ValueError('That topic already exists. Choose it from your topic list.') from None
        return identifier

    def record(self, identifier, session_id, topic_id, started, ended, seconds, reason, legacy=False):
        if not all(math.isfinite(float(value)) for value in (started, ended, seconds)) or seconds < 0:
            raise ValueError('Invalid study interval')
        if seconds <= 0:
            return
        with self.connect() as db:
            db.execute('''INSERT INTO intervals VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                ended=MAX(intervals.ended,excluded.ended),seconds=MAX(intervals.seconds,excluded.seconds),
                reason=excluded.reason''',
                (identifier, session_id, topic_id, started, ended, seconds, reason, int(legacy)))
            self._changed(db)

    def complete(self, session_id, ended):
        with self.connect() as db:
            result = db.execute('INSERT OR IGNORE INTO completions VALUES (?,?)', (session_id, ended))
            if result.rowcount:
                self._changed(db)

    def import_legacy(self, sessions):
        with self.connect() as db:
            if db.execute("SELECT 1 FROM meta WHERE key='legacy_imported'").fetchone():
                return
            for item in sessions:
                try:
                    ended, seconds = float(item['ended']), float(item['seconds'])
                    if not math.isfinite(ended + seconds) or seconds <= 0:
                        continue
                except (KeyError, ValueError, TypeError):
                    continue
                identifier = 'legacy-' + hashlib.sha256(f'{ended:.6f}:{seconds:.6f}'.encode()).hexdigest()
                db.execute('INSERT OR IGNORE INTO intervals VALUES (?,?,?,?,?,?,?,?)',
                           (identifier, identifier, UNASSIGNED, ended-seconds, ended, seconds, 'completed', 1))
                db.execute('INSERT OR IGNORE INTO completions VALUES (?,?)', (identifier, ended))
            db.execute("INSERT INTO meta VALUES ('legacy_imported','1')")
            self._changed(db)

    def request_topic(self, identifier):
        if not self.topic(identifier):
            raise ValueError('This topic no longer exists.')
        with self.connect() as db:
            db.execute("INSERT INTO meta VALUES ('requested_topic',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (identifier,))

    def take_requested_topic(self):
        with self.connect() as db:
            row = db.execute("SELECT value FROM meta WHERE key='requested_topic'").fetchone()
            if row:
                db.execute("DELETE FROM meta WHERE key='requested_topic'")
            return row[0] if row else None

    def snapshot(self, days=None, now=None):
        now = time.time() if now is None else now
        today = datetime.fromtimestamp(now, ZONE).date()
        start = datetime.combine(today-timedelta(days=days-1), datetime.min.time(), ZONE).timestamp() if days else 0
        with self.connect() as db:
            db.execute('BEGIN')
            topics = [dict(row) for row in db.execute('SELECT * FROM topics ORDER BY name COLLATE NOCASE')]
            intervals = [dict(row) for row in db.execute('SELECT * FROM intervals ORDER BY started DESC')]
            completions = [dict(row) for row in db.execute('SELECT * FROM completions WHERE ended>=?', (start,))]
            version = db.execute("SELECT value FROM meta WHERE key='version'").fetchone()
        totals = {topic['id']: 0.0 for topic in topics}
        all_totals = dict(totals)
        daily = {}
        selected = []
        for interval in intervals:
            all_totals[interval['topic_id']] = all_totals.get(interval['topic_id'], 0) + interval['seconds']
            # Split by local-day boundaries. Suspended gaps are not counted as extra time.
            left, end = interval['started'], max(interval['started'], interval['ended'])
            wall_seconds = max(0.000001, end-left)
            while left < end:
                day = datetime.fromtimestamp(left, ZONE).date()
                boundary = datetime.combine(day+timedelta(days=1), datetime.min.time(), ZONE).timestamp()
                right = min(end, boundary)
                amount = interval['seconds'] * ((right-left)/wall_seconds)
                if right > start:
                    fraction = (right-max(left,start))/(right-left)
                    amount *= fraction
                    totals[interval['topic_id']] = totals.get(interval['topic_id'], 0) + amount
                    daily[str(day)] = daily.get(str(day), 0) + amount
                left = right
            if interval['ended'] > start:
                selected.append(interval)
        for topic in topics:
            topic['seconds'] = totals.get(topic['id'], 0)
            topic['all_seconds'] = all_totals.get(topic['id'], 0)
            goal = topic['goal_minutes']*60
            topic['progress'] = min(1, topic['all_seconds']/goal) if goal else None
        return {'topics': topics, 'intervals': selected, 'daily': daily, 'total_seconds': sum(totals.values()),
                'completed_sessions': len(completions), 'version': int(version[0]) if version else 0,
                'completion_rows': completions, 'generated': now, 'timezone': str(ZONE), 'days': days}
