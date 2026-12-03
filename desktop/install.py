#!/usr/bin/env python3
"""Install the Focus Timer and Study Dashboard for the current Linux desktop user."""
import argparse
from datetime import datetime
import importlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
HOME = Path.home()
TARGET = HOME / '.local/share/laptop-widgets'
UNIT = 'laptop-widget@focus.service'


def service(*args, check=True):
    return subprocess.run(['systemctl', '--user', *args], check=check, capture_output=True, text=True)


def quote(value):
    return '"' + str(value).replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--autostart', action='store_true', help='Start Focus at login')
    args = parser.parse_args()
    if os.geteuid() == 0:
        raise SystemExit('Run as your desktop user without sudo.')
    for name in ('gi', 'cairo', 'numpy'):
        try:
            importlib.import_module(name)
        except ImportError:
            raise SystemExit('Missing system dependency: ' + name + '. See README.md.')
    import gi
    gi.require_version('Gtk', '3.0')
    gi.require_version('Gst', '1.0')
    from gi.repository import Gtk, Gst
    Gst.init(None)
    active = service('is-active', UNIT, check=False).returncode == 0
    if active:
        service('stop', UNIT)
    backup = HOME / '.local/state/laptop-widgets/focus-upgrades' / (datetime.now().strftime('%Y%m%d-%H%M%S') + '-install')
    backup.mkdir(parents=True, mode=0o700, exist_ok=False)
    copied = []
    try:
        TARGET.mkdir(parents=True, exist_ok=True)
        for source in [*ROOT.glob('*.py'), ROOT/'recordings.json', ROOT/'audio', ROOT/'README.md']:
            destination = TARGET / (source.name if source.name != 'README.md' else 'FOCUS.md')
            if destination.is_symlink():
                raise RuntimeError('Refusing to replace a symlink: ' + destination.name)
            if destination.exists():
                if destination.is_dir():
                    shutil.copytree(destination, backup/destination.name)
                else:
                    shutil.copy2(destination, backup/destination.name)
            copied.append(destination)
            if source.is_dir():
                shutil.copytree(source, destination, dirs_exist_ok=True)
            else:
                shutil.copy2(source, destination)
        unit = HOME / '.config/systemd/user/laptop-widget@.service'
        if not unit.exists():
            unit.parent.mkdir(parents=True, exist_ok=True)
            unit.write_text('[Unit]\nDescription=Desktop Utility Widget %i\nAfter=graphical-session.target\n\n[Service]\nType=simple\nExecStart=/usr/bin/python3 ' + quote(TARGET/'widgets.py') + ' %i\nRestart=on-failure\nRestartSec=10\nUMask=0077\nEnvironment=NO_AT_BRIDGE=1\nEnvironment=GIO_USE_VFS=local\n\n[Install]\nWantedBy=default.target\n')
        applications = HOME / '.local/share/applications'
        applications.mkdir(parents=True, exist_ok=True)
        for filename, title, executable in [('laptop-focus-widget.desktop', 'Focus Timer Widget', ['/usr/bin/systemctl','--user','start',UNIT]), ('laptop-study-dashboard.desktop', 'Study Dashboard', ['/usr/bin/python3',str(TARGET/'study_dashboard.py')])]:
            entry = applications/filename
            entry.write_text('[Desktop Entry]\nType=Application\nName=' + title + '\nExec=' + ' '.join(quote(part) for part in executable) + '\nIcon=appointment-soon\nTerminal=false\nCategories=Education;Utility;\n')
        service('daemon-reload')
        names = [name for name in ('DISPLAY', 'XAUTHORITY', 'WAYLAND_DISPLAY', 'XDG_CURRENT_DESKTOP') if name in os.environ]
        if names:
            service('import-environment', *names)
        if args.autostart:
            service('enable', UNIT)
        if active:
            service('start', UNIT)
        print('Installed. Open Focus Timer Widget or Study Dashboard from Applications.')
        print('Program backup: ' + str(backup))
    except Exception:
        for destination in reversed(copied):
            saved = backup/destination.name
            if destination.is_dir():
                shutil.rmtree(destination)
            elif destination.exists():
                destination.unlink()
            if saved.exists():
                if saved.is_dir():
                    shutil.copytree(saved, destination)
                else:
                    shutil.copy2(saved, destination)
        if active:
            service('start', UNIT, check=False)
        raise


if __name__ == '__main__':
    main()
