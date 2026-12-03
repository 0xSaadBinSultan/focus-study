"""Persistent completion notifications with a Start action and a short soft chime."""
import os
from pathlib import Path
from gi.repository import Gio, GLib


class FocusAlerts:
    def __init__(self, on_start, sink='autoaudiosink'):
        self.on_start = on_start
        self.sink = sink
        self.connection = None
        self.subscription = None
        self.notification_id = 0
        self.generation = 0
        self.closed = False
        self.chime = None
        self.chime_source = None
        self.expected = None
        try:
            address = os.environ.get('DBUS_SESSION_BUS_ADDRESS')
            runtime = Path(f'/run/user/{os.getuid()}/bus')
            if not address and runtime.is_socket():
                address = f'unix:path={runtime}'
            if address:
                self.connection = Gio.DBusConnection.new_for_address_sync(
                    address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                    Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
                self.connection.set_exit_on_close(False)
                self.subscription = self.connection.signal_subscribe(
                    'org.freedesktop.Notifications', 'org.freedesktop.Notifications',
                    'ActionInvoked', '/org/freedesktop/Notifications', None,
                    Gio.DBusSignalFlags.NONE, self._action)
        except GLib.Error:
            self.connection = None

    def show(self, finished, next_mode, minutes, running=False, sound=True):
        self.generation += 1
        generation = self.generation
        names = {'focus': 'Focus', 'break': 'Short break', 'long_break': 'Long break'}
        title = 'Focus complete — time for a break' if finished == 'focus' else 'Break complete — ready to focus'
        body = (f'{names[next_mode]} has started for {minutes} minutes.' if running else
                f'Start your {minutes}-minute {names[next_mode].lower()} when you are ready.')
        self.expected = next_mode if not running else None
        actions = [] if running else ['start', 'Start break' if next_mode != 'focus' else 'Start focus']
        actions += ['dismiss', 'Dismiss']
        if self.connection and not self.connection.is_closed() and not self.closed:
            hints = {'urgency': GLib.Variant('y', 2),
                     'category': GLib.Variant('s', 'alarm'),
                     'desktop-entry': GLib.Variant('s', 'laptop-widget-focus'),
                     'suppress-sound': GLib.Variant('b', True)}
            parameters = GLib.Variant('(susssasa{sv}i)', (
                'Focus timer', self.notification_id, 'appointment-soon', title, body, actions, hints, 0))
            self.connection.call('org.freedesktop.Notifications', '/org/freedesktop/Notifications',
                                 'org.freedesktop.Notifications', 'Notify', parameters,
                                 GLib.VariantType.new('(u)'), Gio.DBusCallFlags.NONE, 5000, None,
                                 self._sent, generation)
        if sound:
            self._chime()
        return title, body

    def _sent(self, connection, result, generation):
        try:
            notification_id = connection.call_finish(result).unpack()[0]
            if not self.closed and generation == self.generation:
                self.notification_id = notification_id
            else:
                self._dismiss_id(notification_id)
        except GLib.Error:
            pass

    def _action(self, _connection, _sender, _path, _interface, _signal, parameters):
        notification_id, action = parameters.unpack()
        if self.closed or notification_id != self.notification_id:
            return
        expected = self.expected
        self.clear()
        if action == 'start' and expected:
            self.on_start(expected)

    def _dismiss_id(self, notification_id):
        if self.connection and not self.connection.is_closed() and notification_id:
            self.connection.call('org.freedesktop.Notifications', '/org/freedesktop/Notifications',
                                 'org.freedesktop.Notifications', 'CloseNotification',
                                 GLib.Variant('(u)', (notification_id,)), None,
                                 Gio.DBusCallFlags.NONE, 3000, None, None, None)

    def clear(self):
        self.generation += 1
        self.expected = None
        self._dismiss_id(self.notification_id)
        self.notification_id = 0

    def _chime(self):
        self._stop_chime()
        try:
            from focus_audio import Gst
            self.chime = Gst.parse_launch('audiotestsrc wave=sine freq=660 samplesperbuffer=1024 '
                                          'num-buffers=16 ! audioconvert ! audioresample '
                                          '! volume volume=0.08 ! ' + self.sink)
            self.chime.set_state(Gst.State.PLAYING)
            self.chime_source = GLib.timeout_add(700, self._stop_chime)
        except (ImportError, GLib.Error, RuntimeError):
            self._stop_chime()

    def _stop_chime(self):
        if self.chime_source:
            GLib.source_remove(self.chime_source)
            self.chime_source = None
        if self.chime:
            from focus_audio import Gst
            self.chime.set_state(Gst.State.NULL)
            self.chime = None
        return False

    def close(self):
        self.closed = True
        self.clear()
        self._stop_chime()
        if self.connection:
            self.connection.signal_unsubscribe(self.subscription)
            try:
                self.connection.close_sync(None)
            except GLib.Error:
                pass
            self.connection = None
