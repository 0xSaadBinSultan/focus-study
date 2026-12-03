"""Launch short-lived dashboard/sync processes without adding work to the timer loop."""
import os
from pathlib import Path
import subprocess
import sys
import time
from storage import CONFIG, STATE, read

ROOT = Path(__file__).resolve().parent


def service_environment():
    env = dict(os.environ)
    runtime = Path(f'/run/user/{os.getuid()}')
    if (runtime/'bus').is_socket():
        env['XDG_RUNTIME_DIR'] = str(runtime)
        env['DBUS_SESSION_BUS_ADDRESS'] = f'unix:path={runtime}/bus'
    return env


def open_dashboard():
    return subprocess.Popen([sys.executable, str(ROOT/'study_dashboard.py')], env=service_environment(),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def start_timer():
    subprocess.run(['systemctl', '--user', 'start', 'laptop-widget@focus.service'],
                   env=service_environment(), check=True, timeout=15, capture_output=True)


class SyncScheduler:
    def __init__(self, enabled=True):
        self.enabled = enabled
        self.process = None
        self.last_attempt = 0

    def request(self, force=False):
        config = read(CONFIG/'study-sync.json')
        if not self.enabled or not config.get('enabled'):
            return False
        if self.process and self.process.poll() is None:
            return False
        if not force and time.monotonic()-self.last_attempt < 300:
            return False
        self.last_attempt = time.monotonic()
        arguments=[sys.executable, str(ROOT/'study_sync.py')]
        if force:arguments.append('--force')
        self.process = subprocess.Popen(arguments,
            env=service_environment(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
