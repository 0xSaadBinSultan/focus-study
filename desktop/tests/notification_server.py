"""Isolated-session notification server for action and persistence verification."""
from gi.repository import Gio, GLib


class NotificationServer:
    def __init__(self):
        self.messages = []
        self.closed_ids = []
        self.identifier = 40
        self.connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        result = self.connection.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus',
            'org.freedesktop.DBus', 'RequestName', GLib.Variant('(su)', ('org.freedesktop.Notifications', 4)),
            GLib.VariantType.new('(u)'), Gio.DBusCallFlags.NONE, 2000, None)
        assert result.unpack()[0] == 1, 'Run this UI test on its own dbus-run-session bus'
        info = Gio.DBusNodeInfo.new_for_xml('''<node><interface name="org.freedesktop.Notifications">
        <method name="Notify"><arg type="s" direction="in"/><arg type="u" direction="in"/>
        <arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/>
        <arg type="as" direction="in"/><arg type="a{sv}" direction="in"/><arg type="i" direction="in"/>
        <arg type="u" direction="out"/></method>
        <method name="CloseNotification"><arg type="u" direction="in"/></method>
        <signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
        </interface></node>''')
        self.registration = self.connection.register_object('/org/freedesktop/Notifications',
                                                            info.interfaces[0], self._method, None, None)

    def _method(self, _connection, _sender, _path, _interface, method, parameters, invocation):
        if method == 'Notify':
            self.messages.append(parameters.unpack())
            self.identifier += 1
            invocation.return_value(GLib.Variant('(u)', (self.identifier,)))
        else:
            self.closed_ids.append(parameters.unpack()[0])
            invocation.return_value(None)

    def start(self, notification_id):
        self.connection.emit_signal(None, '/org/freedesktop/Notifications',
            'org.freedesktop.Notifications', 'ActionInvoked', GLib.Variant('(us)', (notification_id, 'start')))

    def close(self):
        self.connection.unregister_object(self.registration)
