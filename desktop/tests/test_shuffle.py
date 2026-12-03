from pathlib import Path
import random
import tempfile
import unittest
from focus_sources import AudioLibrary, ShufflePlaylist


class ShuffleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.library = AudioLibrary(config=Path(self.temp.name) / 'library.json')

    def test_every_builtin_type_has_distinct_online_variants(self):
        for key in self.library.recordings:
            with self.subTest(type=key):
                tracks = self.library.playlist(key)
                self.assertGreaterEqual(len(tracks), 2)
                self.assertEqual(len(tracks), len({item['url'] for item in tracks}))
                for item in tracks:
                    if 'category' in item:
                        self.assertEqual(item['category'], key)

    def test_shuffle_plays_every_track_and_avoids_immediate_repeats(self):
        tracks = self.library.playlist('rain')
        playlist = ShufflePlaylist(tracks, rng=random.Random(24))
        chosen = [playlist.next()['url'] for _ in range(len(tracks) * 20)]
        for start in range(0, len(chosen), len(tracks)):
            self.assertEqual(len(set(chosen[start:start + len(tracks)])), len(tracks))
        self.assertTrue(all(a != b for a, b in zip(chosen, chosen[1:])))

    def test_failed_sources_are_skipped_and_exhaustion_is_bounded(self):
        playlist = ShufflePlaylist(self.library.playlist('storm'), rng=random.Random(3))
        first = playlist.next()['url']
        second = playlist.next(failed=first)['url']
        self.assertNotEqual(first, second)
        with self.assertRaises(ValueError):
            playlist.next(failed=second)

    def test_offline_selection_is_a_fixed_local_recording(self):
        for key in self.library.recordings:
            original = self.library.uri('recorded', key)
            playlist = ShufflePlaylist(self.library.playlist(key))
            for _ in range(5):
                playlist.next()
            self.assertEqual(self.library.uri('recorded', key), original)

    def test_personal_online_stream_is_not_mixed_with_unrelated_types(self):
        item = self.library.add_url('My station', 'https://example.org/radio.ogg')
        playlist = self.library.playlist(item['id'])
        self.assertEqual(len(playlist), 1)
        self.assertEqual(playlist[0]['url'], item['uri'])


if __name__ == '__main__':
    unittest.main()
