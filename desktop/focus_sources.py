"""Recorded audio catalog and private, offline-capable personal audio library."""
import hashlib
import json
import random
import threading
from pathlib import Path
import tempfile
import uuid
from urllib.parse import urlsplit

from focus_soundscape import SOUNDS
from storage import CONFIG, STATE, read, write

ROOT = Path(__file__).resolve().parent
MODES = {'recorded': 'Real recordings · offline',
         'online': 'Online audio · internet', 'generated': 'Generated sounds · offline'}
MAX_IMPORT = 200 * 1024 * 1024
AUDIO_SUFFIXES = {'.ogg', '.oga', '.opus', '.mp3', '.wav', '.flac', '.m4a', '.aac'}


def online_url(value):
    """Accept direct HTTP(S) audio, never commands, credentials, or local URIs."""
    value = value.strip()
    if not value or len(value) > 4096 or any(ch.isspace() or ord(ch) < 32 for ch in value):
        raise ValueError('Enter a direct audio URL without spaces.')
    try:
        parsed = urlsplit(value)
        valid = (parsed.scheme in ('http', 'https') and parsed.hostname
                 and not parsed.username and not parsed.password and not parsed.fragment)
        parsed.port
    except ValueError:
        valid = False
    if not valid:
        raise ValueError('Use an http:// or https:// audio URL without a login or fragment.')
    if parsed.hostname.lower().removeprefix('www.') in (
            'youtube.com', 'm.youtube.com', 'music.youtube.com', 'youtu.be',
            'spotify.com', 'open.spotify.com', 'soundcloud.com'):
        raise ValueError('This is a website link. Use a direct audio-file or radio-stream URL.')
    return value


class AudioLibrary:
    def __init__(self, root=ROOT, config=None, directory=None):
        self.root = Path(root)
        self.config = Path(config) if config is not None else CONFIG / 'focus-library.json'
        self.directory = Path(directory) if directory is not None else STATE / 'focus-audio'
        manifest = json.loads((self.root / 'recordings.json').read_text())
        self.recordings = {item['id']: item for item in manifest['recordings']}
        self.online_tracks = manifest.get('online_tracks', [])
        self.collection_url = manifest['collection_url']
        data = read(self.config, [])
        self.custom = [item for item in data if self._valid_custom(item)] if isinstance(data, list) else []

    @staticmethod
    def _valid_custom(item):
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ('id', 'name', 'mode', 'uri')):
            return False
        if not item['id'].startswith('user-') or not item['name'].strip():
            return False
        if item['mode'] == 'recorded':
            return urlsplit(item['uri']).scheme == 'file'
        if item['mode'] == 'online':
            try:
                online_url(item['uri'])
                return True
            except ValueError:
                pass
        return False

    def choices(self, mode):
        if mode == 'generated':
            return dict(SOUNDS)
        if mode not in ('recorded', 'online'):
            raise ValueError('Unknown audio mode')
        choices = {key: item['name'] for key, item in self.recordings.items()}
        choices.update({item['id']: item['name'] for item in self.custom if item['mode'] == mode})
        return choices

    def uri(self, mode, key):
        for item in self.custom:
            if item['mode'] == mode and item['id'] == key:
                return item['uri']
        item = self.recordings[key]
        if mode == 'online':
            return online_url(item['url'])
        path = self.root / item['file']
        if not path.is_file():
            raise ValueError('This recording is missing. Choose Online audio or import a local file.')
        return path.resolve().as_uri()

    def playlist(self, key):
        """Return only recordings of the requested type; custom URLs stay single-source."""
        custom = next((item for item in self.custom if item['mode'] == 'online' and item['id'] == key), None)
        if custom:
            return [{**custom, 'url': custom['uri']}]
        base = self.recordings[key]
        tracks = [base, *(item for item in self.online_tracks if item['category'] == key)]
        unique = {}
        for item in tracks:
            unique[online_url(item['url'])] = item
        return list(unique.values())

    def add_url(self, name, uri):
        return self._add(name, 'online', online_url(uri))

    def import_file(self, name, source):
        source = Path(source).expanduser().resolve()
        if source.suffix.lower() not in AUDIO_SUFFIXES or not source.is_file():
            raise ValueError('Choose an Ogg, MP3, WAV, FLAC, M4A, AAC or Opus audio file.')
        if source.stat().st_size > MAX_IMPORT:
            raise ValueError('Choose an audio file smaller than 200 MB.')
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, temporary = tempfile.mkstemp(prefix='.import-', dir=self.directory)
        import os
        path = Path(temporary)
        try:
            size = 0
            digest = hashlib.sha256()
            with os.fdopen(fd, 'wb') as output, source.open('rb') as input_stream:
                while block := input_stream.read(128 * 1024):
                    size += len(block)
                    if size > MAX_IMPORT:
                        raise ValueError('Choose an audio file smaller than 200 MB.')
                    output.write(block)
                    digest.update(block)
                if size == 0:
                    raise ValueError('The selected audio file is empty.')
                output.flush()
                os.fsync(output.fileno())
            destination = self.directory / (digest.hexdigest() + source.suffix.lower())
            path.replace(destination)
            return self._add(name, 'recorded', destination.as_uri())
        finally:
            path.unlink(missing_ok=True)

    def _add(self, name, mode, uri):
        name = name.strip()
        if not name or len(name) > 80 or any(ord(ch) < 32 for ch in name):
            raise ValueError('Enter a name between 1 and 80 characters.')
        item = {'id': 'user-' + str(uuid.uuid4()), 'name': name, 'mode': mode, 'uri': uri}
        updated = [*self.custom, item]
        write(self.config, updated)
        self.custom = updated
        return item

    def credits(self):
        return (self.root / 'audio/CREDITS.md').read_text()


class ShufflePlaylist:
    """Shuffle without repeating a track immediately, and skip unavailable sources."""
    def __init__(self, tracks, rng=None):
        self.tracks = {online_url(track['url']): dict(track) for track in tracks}
        if not self.tracks:
            raise ValueError('No online recordings are available for this sound type.')
        self.rng = rng or random.SystemRandom()
        self.bag = []
        self.previous = None
        self.failed = set()
        self.lock = threading.Lock()

    def next(self, failed=None):
        with self.lock:
            if failed:
                self.failed.add(failed)
                self.bag = [uri for uri in self.bag if uri != failed]
            if not self.bag:
                self.bag = [uri for uri in self.tracks if uri not in self.failed]
                self.rng.shuffle(self.bag)
                if len(self.bag) > 1 and self.bag[-1] == self.previous:
                    self.bag[0], self.bag[-1] = self.bag[-1], self.bag[0]
            if not self.bag:
                raise ValueError('All online sources for this sound type are unavailable.')
            self.previous = self.bag.pop()
            return self.tracks[self.previous]
