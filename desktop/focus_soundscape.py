"""Bounded, continuous, original offline noise and ambient sound synthesis."""
import math
import threading
import numpy as np

SOUNDS = {
    'rain': 'Rain', 'storm': 'Thunderstorm', 'ocean': 'Ocean waves',
    'wind': 'Wind', 'white': 'White noise', 'pink': 'Pink noise',
    'brown': 'Brown noise', 'fan': 'Fan',
}


class Soundscape:
    RATE = 24000
    HOP = 2048

    def __init__(self, sound='rain', seed=None):
        if sound not in SOUNDS:
            raise ValueError('Unknown soundscape')
        self.sound = sound
        self.rng = np.random.default_rng(seed)
        self._lock = threading.Lock()
        self.frame = 0
        self.tail = np.zeros(self.HOP)
        self.window = np.sin(np.pi * (np.arange(2 * self.HOP) + .5) / (2 * self.HOP))
        self.freq = np.fft.rfftfreq(2 * self.HOP, 1 / self.RATE)
        self.weights = {}
        for name, exponent in [('white', 0), ('pink', .5), ('brown', 1), ('rain', .1)]:
            weights = np.maximum(self.freq, 30) ** -exponent
            weights[self.freq < 25] = 0
            weights *= 1 / np.sqrt(1 + (self.freq / 10000) ** 8)
            weights /= np.sqrt(np.mean(weights ** 2))
            self.weights[name] = weights
        self.thunder_start = 3.0
        self.thunder_duration = 7.0
        self.next_thunder = 18.0
        self.thunder_strength = .6
        self.level = 0.0
        self.target_level = 0.0

    def set_sound(self, sound):
        if sound not in SOUNDS:
            raise ValueError('Unknown soundscape')
        with self._lock:
            self.sound = sound

    def set_level(self, level):
        if not math.isfinite(level):
            raise ValueError('Volume must be finite')
        with self._lock:
            self.target_level = max(0.0, min(1.0, float(level)))

    def _noise(self, kind):
        samples = self.rng.normal(size=2 * self.HOP)
        return np.fft.irfft(np.fft.rfft(samples) * self.weights[kind], n=2 * self.HOP)

    def _scene(self, sound, t):
        if sound in ('white', 'pink', 'brown'):
            return self._noise(sound) * .25
        if sound in ('rain', 'storm'):
            noise = .19 * self._noise('rain') + .10 * self._noise('pink')
            noise *= .85 + .10 * np.sin(.36 * t) + .05 * np.sin(.91 * t)
            drops = np.zeros(len(t))
            for _ in range(int(self.rng.poisson(1.7))):
                position = int(self.rng.integers(0, len(t)))
                length = min(len(t) - position, int(self.rng.integers(70, 400)))
                age = np.arange(length) / self.RATE
                drops[position:position + length] += self.rng.uniform(.03, .12) * np.exp(-age * 100) * np.sin(2 * np.pi * self.rng.uniform(1100, 5000) * age)
            noise += drops
            if sound == 'storm':
                if t[0] >= self.next_thunder:
                    self.thunder_start = t[0]
                    self.thunder_duration = self.rng.uniform(5, 10)
                    self.thunder_strength = self.rng.uniform(.35, .8)
                    self.next_thunder = t[0] + self.thunder_duration + self.rng.uniform(8, 24)
                age = t - self.thunder_start
                envelope = np.where((age >= 0) & (age < self.thunder_duration),
                                    np.minimum(np.maximum(age, 0) / .45, 1) * np.exp(-np.maximum(age, 0) / 2.8), 0)
                rumble = self._noise('brown')
                noise += self.thunder_strength * envelope * rumble * (.65 + .35 * np.sin(11 * t) ** 2)
            return noise
        if sound == 'ocean':
            wave = (.5 + .5 * np.sin(t * .58)) ** 2
            return self._noise('pink') * (.06 + .34 * wave) + self._noise('white') * .035 * wave
        if sound == 'wind':
            gust = .45 + .25 * np.sin(t * .31) + .20 * np.sin(t * .113 + 1)
            return self._noise('brown') * .28 * gust + self._noise('pink') * .12 * gust
        return self._noise('brown') * .20 + self._noise('pink') * .08 + .018 * np.sin(2 * np.pi * 90 * t)

    def next_chunk(self):
        with self._lock:
            sound, target = self.sound, self.target_level
        t = (self.frame + np.arange(2 * self.HOP)) / self.RATE
        block = self._scene(sound, t) * self.window
        samples = self.tail + block[:self.HOP]
        self.tail = block[self.HOP:]
        self.frame += self.HOP
        end_level = self.level + np.clip(target - self.level, -.22, .22)
        samples *= np.linspace(self.level, end_level, self.HOP)
        self.level = float(end_level)
        return (np.tanh(samples) * .7).astype('<f4')
