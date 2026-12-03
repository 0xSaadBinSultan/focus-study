"""Bounded GStreamer playback for generated, recorded and online audio."""
import math
from urllib.parse import urlsplit
import gi
gi.require_version('Gst', '1.0')
from gi.repository import Gst, GLib
from focus_soundscape import Soundscape
from focus_sources import online_url, ShufflePlaylist

Gst.init(None)


class FocusAudio:
    def __init__(self, sound='rain', volume=.3, on_error=None, sink='autoaudiosink'):
        if sink not in ('autoaudiosink', 'fakesink sync=true'):
            raise ValueError('Unsupported audio output')
        self.generator = Soundscape(sound)
        self.volume = max(0, min(1, float(volume)))
        self.playing = False
        self.closed = False
        self.frames = 0
        self.pause_source = None
        self.on_error = on_error
        self.sink = sink
        self.media = None
        self.media_uri = None
        self.media_handlers = []
        self.media_bus_handler = None
        self.watchdog = None
        self.buffering = False
        self.loading = False
        self.playlist = None
        self.current_track = None
        self.queued_track = None
        self.pipeline = Gst.parse_launch(
            'appsrc name=source is-live=true block=true format=time max-bytes=32768 '
            'caps=audio/x-raw,format=F32LE,rate=24000,channels=1,layout=interleaved '
            '! queue max-size-buffers=4 max-size-bytes=0 max-size-time=0 '
            '! audioconvert ! audioresample ! ' + sink)
        self.source = self.pipeline.get_by_name('source')
        self.source.connect('need-data', self._feed)
        self.bus = self.pipeline.get_bus()
        self.bus.add_signal_watch()
        self.bus_handler = self.bus.connect('message::error', self._error)

    def _feed(self, source, _length):
        if self.closed:
            return
        try:
            chunk = self.generator.next_chunk()
            buffer = Gst.Buffer.new_allocate(None, chunk.nbytes, None)
            buffer.fill(0, chunk.tobytes())
            buffer.pts = Gst.util_uint64_scale(self.frames, Gst.SECOND, self.generator.RATE)
            buffer.duration = Gst.util_uint64_scale(len(chunk), Gst.SECOND, self.generator.RATE)
            self.frames += len(chunk)
            source.emit('push-buffer', buffer)
        except Exception as error:
            GLib.idle_add(self._report_error, str(error))

    def _report_error(self, text):
        if self.closed:
            return False
        self.playing = False
        self.loading = False
        self._cancel_watchdog()
        self._cancel_pause()
        self.pipeline.set_state(Gst.State.NULL)
        if self.media:
            self.media.set_state(Gst.State.NULL)
        self.frames = 0
        self.generator.level = 0
        if self.on_error:
            self.on_error('Sound unavailable: ' + text)
        return False

    def _error(self, _bus, message):
        error, _debug = message.parse_error()
        self._report_error(error.message)

    def set_sound(self, sound):
        if self.closed:
            return
        self.generator.set_sound(sound)
        self.playlist = self.current_track = self.queued_track = None
        if self.media_uri is not None:
            was_playing = self.playing
            self._halt()
            self.media_uri = None
            self.set_playing(was_playing)

    def set_media(self, uri):
        if self.closed:
            return
        scheme = urlsplit(uri).scheme
        if scheme in ('http', 'https'):
            uri = online_url(uri)
        elif scheme == 'file':
            parsed = urlsplit(uri)
            if parsed.netloc or not parsed.path.startswith('/') or parsed.query or parsed.fragment:
                raise ValueError('Choose an absolute local audio file.')
        else:
            raise ValueError('Use a local audio file or HTTP(S) audio stream.')
        self.playlist = self.current_track = self.queued_track = None
        if uri == self.media_uri:
            return
        was_playing = self.playing
        self._halt()
        if self.media is None:
            self.media = Gst.ElementFactory.make('playbin', 'focus-recordings')
            if self.media is None:
                raise RuntimeError('The GStreamer playback plugin is missing.')
            self.media.set_property('flags', 2)  # Audio only; never open a video window.
            sink = Gst.parse_bin_from_description(self.sink, True)
            self.media.set_property('audio-sink', sink)
            self.media.set_property('buffer-size', 2 * 1024 * 1024)
            self.media.set_property('buffer-duration', 5 * Gst.SECOND)
            self.media_handlers = [self.media.connect('about-to-finish', self._loop),
                                   self.media.connect('source-setup', self._source_setup)]
            bus = self.media.get_bus()
            bus.add_signal_watch()
            self.media_bus_handler = bus.connect('message', self._media_message)
        self.media_uri = uri
        self.media.set_property('uri', uri)
        self.media.set_property('volume', self.volume ** 1.5)
        self.set_playing(was_playing)

    def set_playlist(self, tracks):
        playlist = ShufflePlaylist(tracks)
        first = playlist.next()
        self.set_media(first['url'])
        self.playlist = playlist
        self.current_track = first

    def next_track(self, failed=False):
        if not self.playlist or self.closed:
            return False
        try:
            track = self.playlist.next(failed=self.media_uri if failed else None)
        except ValueError:
            self._report_error('Online sources are unavailable. Try again later or use offline recordings.')
            return False
        was_playing = self.playing
        self._halt()
        self.current_track = track
        self.queued_track = None
        self.media_uri = track['url']
        self.media.set_property('uri', self.media_uri)
        self.set_playing(was_playing)
        return True

    def _source_setup(self, _playbin, source):
        if source.find_property('timeout'):
            source.set_property('timeout', 15)
        if source.find_property('ssl-strict'):
            source.set_property('ssl-strict', True)

    def _loop(self, media):
        if self.playing and not self.closed and self.media_uri:
            if self.playlist:
                try:
                    self.queued_track = self.playlist.next()
                except ValueError:
                    return
                media.set_property('uri', self.queued_track['url'])
            else:
                media.set_property('uri', self.media_uri)

    def _media_message(self, _bus, message):
        if self.closed or self.media_uri is None or not self.playing:
            return
        if message.type == Gst.MessageType.ERROR:
            # Library URLs can contain private tokens. Never echo URLs or debug dumps.
            remote = self.media_uri.startswith(('http:', 'https:'))
            if remote and self.playlist:
                self.next_track(failed=True)
                return
            self._report_error('Cannot play online audio. Check the connection or try another direct audio URL.'
                               if remote else 'Cannot read this recording. Check the file and audio format.')
        elif message.type == Gst.MessageType.STREAM_START:
            if self.playlist and self.queued_track:
                current = self.media.get_property('current-uri')
                if current == self.queued_track['url']:
                    self.current_track = self.queued_track
                    self.media_uri = current
                    self.queued_track = None
        elif message.type == Gst.MessageType.BUFFERING:
            percent = message.parse_buffering()
            self.buffering = percent < 100
            self.loading = self.buffering
            result = self.media.set_state(Gst.State.PAUSED if self.buffering else Gst.State.PLAYING)
            if result == Gst.StateChangeReturn.NO_PREROLL:
                self.buffering = self.loading = False
                self.media.set_state(Gst.State.PLAYING)
            if self.buffering and self.watchdog is None:
                self.watchdog = GLib.timeout_add_seconds(25, self._network_timeout)
        elif message.type == Gst.MessageType.STATE_CHANGED and message.src == self.media:
            _old, state, _pending = message.parse_state_changed()
            if state == Gst.State.PLAYING:
                self.loading = self.buffering = False
                self._cancel_watchdog()
        elif message.type == Gst.MessageType.EOS:
            # Fallback for sources that cannot perform gapless re-queueing.
            if self.playlist:
                self.next_track()
                return
            self.media.set_state(Gst.State.NULL)
            self.media.set_property('uri', self.media_uri)
            self.media.set_state(Gst.State.PLAYING)

    def _network_timeout(self):
        self.watchdog = None
        if self.playlist:
            self.next_track(failed=True)
            return False
        self._report_error('Online audio timed out. Try again or choose Real recordings for offline playback.')
        return False

    def _cancel_watchdog(self):
        if self.watchdog:
            GLib.source_remove(self.watchdog)
            self.watchdog = None

    def _cancel_pause(self):
        if self.pause_source:
            GLib.source_remove(self.pause_source)
            self.pause_source = None

    def _halt(self):
        self._cancel_pause()
        self._cancel_watchdog()
        self.playing = self.loading = self.buffering = False
        self.pipeline.set_state(Gst.State.NULL)
        if self.media:
            self.media.set_state(Gst.State.NULL)
        self.frames = 0
        self.generator.level = 0

    def set_volume(self, volume):
        if not math.isfinite(float(volume)):
            raise ValueError('Volume must be finite')
        self.volume = max(0, min(1, float(volume)))
        if self.media:
            self.media.set_property('volume', self.volume ** 1.5)
        if self.playing:
            self.generator.set_level(self.volume ** 1.5)

    def set_playing(self, playing):
        if self.closed or playing == self.playing:
            return
        self._cancel_pause()
        self.playing = bool(playing)
        if self.media_uri is not None:
            self._cancel_watchdog()
            self.buffering = False
            self.loading = bool(playing)
            if playing:
                result = self.media.set_state(Gst.State.PLAYING)
                if result == Gst.StateChangeReturn.FAILURE:
                    self._report_error('Cannot start audio playback.')
                elif self.media_uri.startswith(('http:', 'https:')):
                    self.watchdog = GLib.timeout_add_seconds(25, self._network_timeout)
            else:
                # Release network connections while paused; keep local playback position.
                self.media.set_state(Gst.State.NULL if self.media_uri.startswith(('http:', 'https:')) else Gst.State.PAUSED)
            return
        self.generator.set_level(self.volume ** 1.5 if playing else 0)
        if playing:
            result = self.pipeline.set_state(Gst.State.PLAYING)
            if result == Gst.StateChangeReturn.FAILURE:
                self._report_error('Cannot open the audio output.')
        else:
            self.pause_source = GLib.timeout_add(350, self._pause)

    def _pause(self):
        self.pause_source = None
        if not self.playing and not self.closed:
            self.pipeline.set_state(Gst.State.PAUSED)
        return False

    def stop(self):
        if not self.closed:
            self._halt()

    def close(self):
        if self.closed:
            return
        self.closed = True
        self._halt()
        if self.media:
            for handler in self.media_handlers:
                self.media.disconnect(handler)
            bus = self.media.get_bus()
            bus.disconnect(self.media_bus_handler)
            bus.remove_signal_watch()
        self.bus.disconnect(self.bus_handler)
        self.bus.remove_signal_watch()
