import functools
import hashlib
import http.server
from pathlib import Path
import tempfile
import threading
import time
import unittest
import wave
import shutil
import random
from unittest.mock import patch

from focus_sources import AudioLibrary, online_url
from focus_sources import ShufflePlaylist
from focus_audio import FocusAudio, Gst, GLib


def pump(seconds):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        while GLib.MainContext.default().pending():
            GLib.MainContext.default().iteration(False)
        time.sleep(.005)


class RecordingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.library = AudioLibrary(config=self.root / 'library.json', directory=self.root / 'audio')
        self.wav = self.root / 'rain.wav'
        with wave.open(str(self.wav), 'wb') as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(24000)
            output.writeframes(b'\0\0' * 4800)

    def audio(self):
        errors = []
        audio = FocusAudio(on_error=errors.append, sink='fakesink sync=true')
        self.addCleanup(audio.close)
        return audio, errors

    def test_bundled_recordings_have_valid_hashes_and_creator_attribution(self):
        self.assertEqual(len(self.library.recordings), 8)
        credits = self.library.credits()
        for item in self.library.recordings.values():
            content = (self.library.root / item['file']).read_bytes()
            self.assertTrue(content.startswith(b'OggS'))
            self.assertEqual(hashlib.sha256(content).hexdigest(), item['sha256'])
            self.assertIn(item['author'], credits)
            self.assertIn(item['license'], credits)
            self.assertTrue(self.library.uri('recorded', item['id']).startswith('file:'))
            self.assertTrue(self.library.uri('online', item['id']).startswith('https:'))

    def test_import_copies_audio_and_library_survives_original_removal(self):
        item = self.library.import_file('My rain', self.wav)
        self.wav.unlink()
        loaded = AudioLibrary(config=self.library.config, directory=self.library.directory)
        self.assertEqual(loaded.choices('recorded')[item['id']], 'My rain')
        self.assertEqual(loaded.uri('recorded', item['id']), item['uri'])
        self.assertEqual(self.library.config.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(list(self.library.directory.glob('*.wav'))), 1)
        self.assertFalse(list(self.library.directory.glob('.import-*')))

    def test_direct_urls_reject_commands_logins_and_website_links(self):
        for value in ['file:///etc/passwd', 'javascript:alert(1)', 'ftp://example.org/a',
                      'https://user:password@example.org/a', 'https://youtu.be/abc',
                      'https://open.spotify.com/track/a', 'https://example.org/a\nb',
                      'http://[invalid', 'https://example.org:bad/a']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                online_url(value)
        item = self.library.add_url('Rain station', 'https://example.org/audio?token=private')
        self.assertEqual(self.library.uri('online', item['id']), item['uri'])

    def test_local_file_loops_pauses_and_switches_to_generated_audio(self):
        audio, errors = self.audio()
        audio.set_media(self.wav.as_uri())
        self.assertFalse(audio.playing)
        loops = []
        audio.media.connect('about-to-finish', lambda *_: loops.append(True))
        audio.set_playing(True)
        pump(.85)
        self.assertGreaterEqual(len(loops), 2)
        self.assertEqual(errors, [])
        audio.set_playing(False)
        pump(.08)
        self.assertEqual(audio.media.get_state(Gst.SECOND)[1], Gst.State.PAUSED)
        audio.set_playing(True)
        pump(.1)
        audio.set_sound('brown')
        pump(.2)
        self.assertIsNone(audio.media_uri)
        self.assertEqual(audio.media.get_state(Gst.SECOND)[1], Gst.State.NULL)
        self.assertGreater(audio.frames, 0)
        audio.stop()
        self.assertFalse(audio.playing)
        self.assertEqual(audio.pipeline.get_state(Gst.SECOND)[1], Gst.State.NULL)

    def test_online_audio_connects_only_on_play_and_releases_connection_when_paused(self):
        requests = []
        class Handler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                requests.append(self.path)
                super().do_GET()
        server = http.server.ThreadingHTTPServer(
            ('127.0.0.1', 0), functools.partial(Handler, directory=str(self.root)))
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        audio, errors = self.audio()
        audio.set_media(f'http://127.0.0.1:{server.server_port}/rain.wav')
        pump(.05)
        self.assertEqual(requests, [])
        audio.set_playing(True)
        pump(.6)
        self.assertTrue(requests)
        self.assertEqual(errors, [])
        audio.set_playing(False)
        pump(.1)
        self.assertEqual(audio.media.get_state(Gst.SECOND)[1], Gst.State.NULL)
        count = len(requests)
        pump(.2)
        self.assertEqual(len(requests), count)

    def test_bad_media_reports_error_without_leaking_private_url_and_can_retry(self):
        audio, errors = self.audio()
        audio.set_media((self.root / 'missing.wav').as_uri())
        audio.set_playing(True)
        pump(.2)
        self.assertTrue(errors)
        self.assertFalse(audio.playing)
        self.assertNotIn(str(self.root), errors[-1])
        audio.set_media(self.wav.as_uri())
        audio.set_playing(True)
        pump(.2)
        self.assertTrue(audio.playing)
        audio.set_media('https://example.invalid/audio?token=keep-private')
        audio._network_timeout()
        self.assertNotIn('keep-private', errors[-1])
        self.assertFalse(audio.playing)

    def test_every_bundled_recording_decodes_without_errors(self):
        audio, errors = self.audio()
        for key in self.library.recordings:
            with self.subTest(key=key):
                audio.set_media(self.library.uri('recorded', key))
                audio.set_playing(True)
                pump(.1)
                self.assertEqual(errors, [])
                self.assertTrue(audio.playing)
        audio.close()
        self.assertFalse(audio.playing)
        self.assertEqual(audio.media.get_state(Gst.SECOND)[1], Gst.State.NULL)

    def test_online_playlist_changes_tracks_and_skips_a_failed_source(self):
        requests = []
        class Handler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                requests.append(self.path)
                super().do_GET()
        shutil.copy2(self.wav, self.root / 'second.wav')
        server = http.server.ThreadingHTTPServer(
            ('127.0.0.1', 0), functools.partial(Handler, directory=str(self.root)))
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        audio, errors = self.audio()
        prefix = f'http://127.0.0.1:{server.server_port}'
        audio.set_playlist([{'id': 'a', 'name': 'Rain A', 'url': prefix + '/rain.wav'},
                            {'id': 'b', 'name': 'Rain B', 'url': prefix + '/second.wav'}])
        self.assertFalse(requests)
        audio.set_playing(True)
        pump(.9)
        self.assertIn('/rain.wav', requests)
        self.assertIn('/second.wav', requests)
        self.assertEqual(errors, [])
        audio.stop()
        with patch('focus_audio.ShufflePlaylist', side_effect=lambda tracks: ShufflePlaylist(tracks, rng=random.Random(2))):
            audio.set_playlist([{'id': 'bad', 'name': 'Unavailable', 'url': prefix + '/missing.wav'},
                                {'id': 'good', 'name': 'Rain', 'url': prefix + '/rain.wav'}])
        self.assertEqual(audio.current_track['id'], 'bad')
        audio.set_playing(True)
        pump(.6)
        self.assertTrue(audio.playing)
        self.assertEqual(audio.current_track['id'], 'good')
        self.assertEqual(errors, [])
        self.assertIn(prefix + '/missing.wav', audio.playlist.failed)


if __name__ == '__main__':
    unittest.main()
