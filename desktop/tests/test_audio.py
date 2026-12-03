import time
import unittest
import numpy as np
from focus_soundscape import Soundscape, SOUNDS


class SoundTests(unittest.TestCase):
    def test_every_scene_streams_finite_bounded_audio(self):
        for sound in SOUNDS:
            with self.subTest(sound=sound):
                generator = Soundscape(sound, seed=42)
                generator.set_level(1)
                chunks = [generator.next_chunk() for _ in range(90)]
                audio = np.concatenate(chunks)
                self.assertTrue(np.isfinite(audio).all())
                self.assertLessEqual(float(np.abs(audio).max()), .701)
                self.assertGreater(float(np.std(audio)), .01)
                self.assertLess(abs(float(np.mean(audio))), .03)

    def test_colored_noise_has_distinct_frequency_balance(self):
        ratios = []
        for sound in ['white', 'pink', 'brown']:
            generator = Soundscape(sound, seed=7)
            generator.set_level(1)
            audio = np.concatenate([generator.next_chunk() for _ in range(80)])
            spectrum = np.abs(np.fft.rfft(audio)) ** 2
            frequencies = np.fft.rfftfreq(len(audio), 1 / generator.RATE)
            ratios.append(spectrum[(frequencies > 30) & (frequencies < 300)].mean() / spectrum[(frequencies > 3000) & (frequencies < 6000)].mean())
        self.assertLess(ratios[0], ratios[1])
        self.assertLess(ratios[1], ratios[2])

    def test_muting_reaches_silence_and_scene_switch_is_supported(self):
        generator = Soundscape(seed=0)
        generator.set_level(1)
        for _ in range(10):
            generator.next_chunk()
        generator.set_sound('storm')
        generator.set_level(0)
        for _ in range(10):
            last = generator.next_chunk()
        self.assertEqual(float(np.max(np.abs(last))), 0)
        with self.assertRaises(ValueError):
            generator.set_sound('unknown')
        with self.assertRaises(ValueError):
            generator.set_level(float('nan'))

    def test_gstreamer_output_can_play_pause_resume_and_close_silently(self):
        from focus_audio import FocusAudio, Gst, GLib
        errors = []
        audio = FocusAudio('storm', .2, errors.append, sink='fakesink sync=true')
        self.addCleanup(audio.close)
        self.assertFalse(audio.playing)
        audio.set_playing(True)
        self.pump(GLib, .6)
        self.assertGreater(audio.frames, 0)
        audio.set_playing(False)
        self.pump(GLib, .5)
        self.assertEqual(audio.pipeline.get_state(Gst.SECOND)[1], Gst.State.PAUSED)
        audio.set_sound('pink')
        audio.set_volume(.4)
        audio.set_playing(True)
        self.pump(GLib, .3)
        audio.close()
        self.assertEqual(audio.pipeline.get_state(Gst.SECOND)[1], Gst.State.NULL)
        self.assertEqual(errors, [])

    @staticmethod
    def pump(GLib, seconds):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            while GLib.MainContext.default().pending():
                GLib.MainContext.default().iteration(False)
            time.sleep(.01)


if __name__ == '__main__':
    unittest.main()
