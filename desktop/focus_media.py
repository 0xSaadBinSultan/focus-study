"""MPRIS interface for desktop, Bluetooth headset and media-key audio controls."""
import hashlib
import math
import os
from pathlib import Path
from gi.repository import Gio, GLib

NAME = 'org.mpris.MediaPlayer2.FocusTimer'
PATH = '/org/mpris/MediaPlayer2'
PLAYER = 'org.mpris.MediaPlayer2.Player'
XML = '''<node>
<interface name="org.mpris.MediaPlayer2">
 <method name="Raise"/><method name="Quit"/>
 <property name="CanQuit" type="b" access="read"/>
 <property name="CanRaise" type="b" access="read"/>
 <property name="HasTrackList" type="b" access="read"/>
 <property name="Identity" type="s" access="read"/>
 <property name="DesktopEntry" type="s" access="read"/>
 <property name="SupportedUriSchemes" type="as" access="read"/>
 <property name="SupportedMimeTypes" type="as" access="read"/>
</interface>
<interface name="org.mpris.MediaPlayer2.Player">
 <method name="Next"/><method name="Previous"/><method name="Pause"/>
 <method name="PlayPause"/><method name="Stop"/><method name="Play"/>
 <method name="Seek"><arg type="x" direction="in"/></method>
 <method name="SetPosition"><arg type="o" direction="in"/><arg type="x" direction="in"/></method>
 <property name="PlaybackStatus" type="s" access="read"/>
 <property name="LoopStatus" type="s" access="readwrite"/>
 <property name="Rate" type="d" access="readwrite"/>
 <property name="Shuffle" type="b" access="readwrite"/>
 <property name="Metadata" type="a{sv}" access="read"/>
 <property name="Volume" type="d" access="readwrite"/>
 <property name="Position" type="x" access="read"/>
 <property name="MinimumRate" type="d" access="read"/>
 <property name="MaximumRate" type="d" access="read"/>
 <property name="CanGoNext" type="b" access="read"/>
 <property name="CanGoPrevious" type="b" access="read"/>
 <property name="CanPlay" type="b" access="read"/>
 <property name="CanPause" type="b" access="read"/>
 <property name="CanSeek" type="b" access="read"/>
 <property name="CanControl" type="b" access="read"/>
</interface></node>'''


class FocusMedia:
    def __init__(self, widget):
        self.widget = widget
        self.connection = None
        self.owner = 0
        self.registrations = []
        self.last = {}
        self.closed = False
        self.failed = False

    def _connect(self):
        if self.connection or self.failed or self.closed:
            return
        try:
            address = os.environ.get('DBUS_SESSION_BUS_ADDRESS')
            runtime = Path(f'/run/user/{os.getuid()}/bus')
            if not address and runtime.is_socket():
                address = f'unix:path={runtime}'
            if not address:
                self.failed = True
                return
            self.connection = Gio.DBusConnection.new_for_address_sync(
                address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
            self.connection.set_exit_on_close(False)
            info = Gio.DBusNodeInfo.new_for_xml(XML)
            for interface in info.interfaces:
                self.registrations.append(self.connection.register_object(
                    PATH, interface, self._method, self._get, self._set))
            self.owner = Gio.bus_own_name_on_connection(
                self.connection, NAME, Gio.BusNameOwnerFlags.NONE, None, None)
        except GLib.Error:
            self.failed = True
            self.close()

    def properties(self):
        widget = self.widget
        status = ('Playing' if widget.audio and widget.audio.playing else
                  'Paused' if widget.audio_requested or widget.audio_paused else 'Stopped')
        key = str(widget.sound_prefs.get('mode')) + ':' + str(widget.sound_prefs.get('sound'))
        track = '/org/mpris/MediaPlayer2/track/' + hashlib.sha256(key.encode()).hexdigest()[:24]
        title = widget.sound_names.get(widget.sound_prefs['sound'], 'Focus background sound')
        return {
            'PlaybackStatus': GLib.Variant('s', status),
            'LoopStatus': GLib.Variant('s', 'Track'), 'Rate': GLib.Variant('d', 1.0),
            'Shuffle': GLib.Variant('b', False),
            'Metadata': GLib.Variant('a{sv}', {
                'mpris:trackid': GLib.Variant('o', track),
                'xesam:title': GLib.Variant('s', title),
                'xesam:album': GLib.Variant('s', 'Focus Timer background audio')}),
            'Volume': GLib.Variant('d', widget.sound_prefs['volume']),
            'Position': GLib.Variant('x', 0),
            'MinimumRate': GLib.Variant('d', 1.0), 'MaximumRate': GLib.Variant('d', 1.0),
            'CanGoNext': GLib.Variant('b', False), 'CanGoPrevious': GLib.Variant('b', False),
            'CanPlay': GLib.Variant('b', widget.audio is not None),
            'CanPause': GLib.Variant('b', widget.audio is not None),
            'CanSeek': GLib.Variant('b', False), 'CanControl': GLib.Variant('b', True)}

    def _get(self, _connection, _sender, _path, interface, key):
        if interface == PLAYER:
            return self.properties().get(key)
        root = {'CanQuit': GLib.Variant('b', False), 'CanRaise': GLib.Variant('b', False),
                'HasTrackList': GLib.Variant('b', False),
                'Identity': GLib.Variant('s', 'Focus Timer'),
                'DesktopEntry': GLib.Variant('s', 'laptop-widget-focus'),
                'SupportedUriSchemes': GLib.Variant('as', []),
                'SupportedMimeTypes': GLib.Variant('as', [])}
        return root.get(key)

    def _set(self, _connection, _sender, _path, interface, key, value):
        if interface != PLAYER:
            return False
        if key == 'Volume':
            volume = value.unpack()
            if not math.isfinite(volume):
                return False
            self.widget.volume.set_value(max(0, min(1, volume)) * 100)
            return True
        return (key == 'Rate' and value.unpack() == 1.0 or
                key == 'LoopStatus' and value.unpack() == 'Track' or
                key == 'Shuffle' and value.unpack() is False)

    def _method(self, _connection, _sender, _path, interface, method, _parameters, invocation):
        if interface == PLAYER and method in ('Play', 'Pause', 'PlayPause', 'Stop'):
            self.widget.media_action(method)
        invocation.return_value(None)

    def publish(self):
        # Register only after a user asks for sound, avoiding selection over other players at startup.
        if self.widget.audio_requested and not self.connection:
            self._connect()
        if not self.connection or self.closed:
            return
        current = self.properties()
        changed = {key: value for key, value in current.items()
                   if key != 'Position' and (key not in self.last or not value.equal(self.last[key]))}
        if changed:
            try:
                self.connection.emit_signal(None, PATH, 'org.freedesktop.DBus.Properties',
                                            'PropertiesChanged', GLib.Variant('(sa{sv}as)', (PLAYER, changed, [])))
            except GLib.Error:
                pass
        self.last = current

    def close(self):
        self.closed = True
        if self.owner:
            Gio.bus_unown_name(self.owner)
            self.owner = 0
        if self.connection:
            for registration in self.registrations:
                self.connection.unregister_object(registration)
            self.registrations.clear()
            self.connection.close_sync(None)
            self.connection = None
