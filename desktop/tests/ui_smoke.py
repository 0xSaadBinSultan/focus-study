"""Render and exercise the widget in an isolated Xvfb display, without real audio."""
import sys
from pathlib import Path
import tempfile
import time
import subprocess
from unittest.mock import patch
import cairo
import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GLib
import desktop
import widgets
from models import FocusTimer
from notification_server import NotificationServer
from types import SimpleNamespace


def pump(seconds=.1):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        time.sleep(.005)


def main():
    notifications = NotificationServer()
    preview = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        stamp = [1_800_000_000.0]
        timer = FocusTimer(root / 'timer.json', clock=lambda: stamp[0])
        with patch.object(desktop, 'CONFIG', root), patch.object(widgets, 'CONFIG', root), patch.object(Gtk, 'main_quit', lambda *_: None):
            widget = widgets.FocusWidget(poll=False, timer=timer, audio_sink='fakesink sync=true')
            pump()
            assert widget.audio is not None, widget.audio_error
            assert not widget.audio.playing
            assert widget.source_picker.get_active_id() == 'recorded'
            widget.sound_picker.set_active_id('storm')
            widget.volume.set_value(45)
            widget.focus_only.set_active(True)
            widget.toggle_sound()
            assert not widget.audio.playing
            widget.toggle()
            assert widget.audio.playing
            pump(.15)
            def media_call(method):
                process = subprocess.Popen(['gdbus', 'call', '--session', '--dest',
                    'org.mpris.MediaPlayer2.FocusTimer', '--object-path', '/org/mpris/MediaPlayer2',
                    '--method', 'org.mpris.MediaPlayer2.Player.' + method],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                deadline = time.monotonic() + 3
                while process.poll() is None and time.monotonic() < deadline:
                    pump(.02)
                if process.poll() is None:
                    process.kill()
                output, error = process.communicate()
                assert process.returncode == 0, (output, error)
            before = dict(timer.data)
            media_call('Pause')
            assert not widget.audio.playing
            assert timer.data == before, 'Headset pause must not modify the timer'
            media_call('Play')
            assert widget.audio.playing
            media_call('PlayPause')
            assert not widget.audio.playing
            media_call('PlayPause')
            assert widget.audio.playing
            widget.source_picker.set_active_id('generated')
            widget.sound_picker.set_active_id('pink')
            pump(.1)
            assert widget.audio.media_uri is None
            media_call('Stop')
            assert not widget.audio.playing
            widget.source_picker.set_active_id('recorded')
            media_call('Play')
            media_call('Stop')
            widget.add_audio()
            pump(.05)
            assert widget.audio_dialog is not None
            widget.audio_dialog.kind.set_active_id('online')
            widget.audio_dialog.name.set_text('Test rain')
            widget.audio_dialog.url.set_text('https://example.org/rain.ogg')
            widget.audio_dialog.response(Gtk.ResponseType.OK)
            assert widget.audio_dialog is None
            assert widget.source_picker.get_active_id() == 'online'
            # Adding a URL while stopped must not initiate playback.
            widget.media_action('Stop')
            widget.source_picker.set_active_id('recorded')
            widget.media_action('Play')
            widget.choose('break')
            assert not widget.audio.playing
            widget.restart_cycle()
            for number in range(4):
                timer.toggle()
                stamp[0] += timer.remaining + 1
                widget.update()
                if number < 3:
                    timer.toggle()
                    stamp[0] += timer.remaining + 1
                    widget.update()
            assert timer.data['mode'] == 'long_break'
            assert widget.time_label.get_text() == '15:00'
            assert 'Long break earned' in widget.cycle.get_text()
            assert not widget.audio.playing
            pump(.1)
            assert notifications.messages, 'A completion must send a desktop notification'
            notification = notifications.messages[-1]
            assert 'Focus complete' in notification[3]
            assert '15-minute long break' in notification[4]
            assert notification[5][:2] == ['start', 'Start break']
            assert notification[6]['urgency'] == 2
            assert notification[7] == 0, 'Completion notifications must remain until dismissed'
            notifications.start(widget.alerts.notification_id)
            pump(.1)
            assert timer.running and timer.data['mode'] == 'long_break'
            widget.toggle()
            def dismiss_settings():
                for window in Gtk.Window.list_toplevels():
                    if isinstance(window, Gtk.Dialog) and window.get_title() == 'Focus settings':
                        window.response(Gtk.ResponseType.CANCEL)
                return False
            GLib.idle_add(dismiss_settings)
            widget.settings()
            pump()
            widget.full_view()
            pump(.15)
            assert widget.layout_stack.get_visible_child_name() == 'full'
            assert widget.time_label.get_allocated_height() > 1
            assert widget.source_picker.get_mapped()
            width, height = widget.get_size()
            handle = widget.handles['se']
            event = SimpleNamespace(button=1, x_root=0, y_root=0, state=0)
            widget.resize_start(handle, event, 'se')
            event.x_root, event.y_root = 270 - width, 220 - height
            widget.resize_end(handle, event)
            pump(.2)
            assert widget.layout_stack.get_visible_child_name() == 'compact'
            assert widget.get_size()[0] <= 280 and widget.get_size()[1] <= 230, widget.get_size()
            assert widget.compact_toggle.get_mapped() and widget.compact_sound.get_mapped()
            widget.save()
            width, height = widget.get_size()
            assert widget.compact_time.get_allocated_width() > 1
            assert widget.compact_toggle.get_allocated_height() > 1
            # Gtk.Stack has its own rendering window: capture this test window in Xvfb.
            x, y = widget.get_position()
            pixels = Gdk.pixbuf_get_from_window(Gdk.get_default_root_window(), x, y, width, height)
            assert pixels is not None
            pixels.savev(str(preview), 'png', [], [])
            print(f'GTK checks passed: compact corner resize, persistent completion alert with working Start-break action, recorded/generated playback, personal URL dialog, D-Bus media commands, timer independence and cycle. Preview {width}x{height}.')
            widget.destroy()
            pump(.05)
            assert widget.audio.closed
            assert (root / 'focus-sound.json').exists()
            restored = widgets.FocusWidget(poll=False, timer=timer, audio_sink='fakesink sync=true')
            pump(.1)
            assert restored.get_size()[0] <= 280 and restored.get_size()[1] <= 230
            assert restored.layout_stack.get_visible_child_name() == 'compact'
            restored.destroy()
            pump(.05)
    notifications.close()


if __name__ == '__main__':
    main()
