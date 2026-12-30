"""The microphone: coughs, sneezes and the wake word. All of it runs on this computer.

Sound lives in memory for about two seconds. Nothing is recorded, and no sound is ever sent anywhere.
"""
import json
import logging
import queue
import threading
import time

import numpy as np

from . import system
from .config import ROOT

log = logging.getLogger("healthguard.ears")
SOUND_MODEL = ROOT / "models" / "sound" / "yamnet.tflite"
SPEECH_MODEL = ROOT / "models" / "speech"
RATE, BLOCK = 16000, 4000                 # quarter-second blocks
WINDOW, HOP = 15600, 8000                 # what YAMNet looks at, and how often
LIMITS = {"Cough": 0.4, "Sneeze": 0.4}    # measured on ESC-50, see docs/HOW_IT_WORKS.md
SAME_SOUND_S = 1.5                        # one cough lasts over several windows
QUIET_RMS = 0.004
WAKE = ("hey guardian", "hi guardian", "okay guardian", "ok guardian", "hey guardians", "a guardian")
COMMAND_S = 8


def pick_sound(scores):
    """'cough', 'sneeze' or None from {class name: score} of one window."""
    name = max(LIMITS, key=lambda k: scores.get(k, 0))
    return name.lower() if scores.get(name, 0) >= LIMITS[name] else None


def after_wake(text):
    """What was said after the wake word, '' for the wake word alone, None when it was not said."""
    for w in WAKE:
        at = text.find(w)
        if at >= 0 and (at == 0 or text[at - 1] == " "):
            return text[at + len(w):].strip()
    return None


class SoundCounter:
    """Turns window results into single coughs and sneezes."""

    def __init__(self):
        self.last = {}

    def add(self, t, kind):
        if not kind:
            return None
        fresh = t - max(self.last.values(), default=-1e9) > SAME_SOUND_S
        self.last[kind] = t
        return kind if fresh else None


class Ears(threading.Thread):
    """wanted() says whether the microphone may be open right now."""

    def __init__(self, wanted, on_sound, on_command):
        super().__init__(daemon=True, name="ears")
        self.wanted, self.on_sound, self.on_command = wanted, on_sound, on_command
        self.halt = threading.Event()
        self.state, self.level = "off", 0.0
        self.listen_until = 0.0
        self.counter = SoundCounter()
        self.sounds = self.speech = None
        self.buffer = np.zeros(WINDOW, np.float32)
        self.fresh = 0
        self.loud_until = 0.0
        self.fed = False

    def listen(self, seconds=COMMAND_S):
        """Take the next sentence as a command, without the wake word."""
        self.listen_until = time.monotonic() + seconds

    @property
    def listening(self):
        return self.state == "listening" and time.monotonic() < self.listen_until

    def load(self):
        if self.sounds is None:
            from mediapipe.tasks.python import BaseOptions, audio
            self.sounds = audio.AudioClassifier.create_from_options(audio.AudioClassifierOptions(
                # Read here, because the library cannot open paths with some characters on Windows.
                base_options=BaseOptions(model_asset_buffer=SOUND_MODEL.read_bytes()),
                category_allowlist=list(LIMITS)))
        if self.speech is None:
            try:
                import vosk
                vosk.SetLogLevel(-1)
                self.speech = vosk.KaldiRecognizer(vosk.Model(str(SPEECH_MODEL)), RATE)
            except Exception as e:
                self.speech = False               # coughs still work without the voice
                log.warning("voice commands unavailable: %s", e)

    def run(self):
        while not self.halt.wait(1):
            if not self.wanted():
                self.state, self.level = "off", 0.0
                continue
            try:
                self._session()
            except Exception as e:
                self.state = "unavailable"
                log.warning("microphone unavailable: %s", e)
                self.halt.wait(20)

    def _session(self):
        import sounddevice as sd
        self.load()
        blocks = queue.Queue(maxsize=40)

        def grab(data, *_):
            try:
                blocks.put_nowait(bytes(data))
            except queue.Full:
                pass
        with sd.RawInputStream(samplerate=RATE, blocksize=BLOCK, channels=1, dtype="int16", callback=grab):
            self.state = "listening"
            checked = 0.0
            while not self.halt.is_set():
                t = time.monotonic()
                if t - checked > 1:
                    checked = t
                    if not self.wanted():
                        break
                try:
                    data = blocks.get(timeout=3)
                except queue.Empty:
                    raise OSError("no sound arrived from the microphone") from None
                self.hear(data, t)
        self.state, self.level = "off", 0.0

    def hear(self, data, t):
        """One quarter-second block of 16-bit sound."""
        if system.speaking():                     # never react to our own voice
            self.buffer[:] = 0
            if self.fed and self.speech:
                self.speech.Reset()
                self.fed = False
            if self.listen_until:
                self.listen_until = max(self.listen_until, t + COMMAND_S)
            return
        x = np.frombuffer(data, np.int16).astype(np.float32) / 32768
        rms = float(np.sqrt(np.mean(x * x)))
        self.level = round(min(1.0, rms * 12), 3)
        self.buffer = np.concatenate([self.buffer[len(x):], x])
        self.fresh += len(x)
        if rms > QUIET_RMS:
            self.loud_until = t + 1.0             # silence costs no processor time
        if t > self.loud_until:
            if self.fed and self.speech:
                self.said(json.loads(self.speech.FinalResult()).get("text", ""), t)
                self.fed = False
            return
        if self.fresh >= HOP:
            self.fresh = 0
            kind = self.counter.add(t, self.classify())
            if kind:
                self.on_sound(kind)
        if self.speech:
            self.fed = True
            if self.speech.AcceptWaveform(data):
                self.said(json.loads(self.speech.Result()).get("text", ""), t)

    def classify(self):
        from mediapipe.tasks.python.components import containers
        # The window is exactly as long as the model wants, so there is one result.
        out = self.sounds.classify(containers.AudioData.create_from_array(self.buffer, RATE))
        return pick_sound({c.category_name: c.score for r in out for c in r.classifications[0].categories})

    def said(self, text, t):
        if not text or text == "the":             # what the small speech model makes of noise
            return
        command = after_wake(text)
        if command is None:
            if t >= self.listen_until:
                return                            # talk that was not meant for us is dropped here
            command = text
        self.listen_until = 0.0
        self.on_command(command)
