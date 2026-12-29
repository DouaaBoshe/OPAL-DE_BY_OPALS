"""The robot's voice, Arabic + English.

First choice: Edge TTS (Microsoft online voices, free, needs internet on the laptop) - Syrian Arabic.
If there is no internet: Piper (offline). If neither works: the phone browser's own voice.

Piper details:

The laptop makes a WAV for every sentence the robot says; the robot phone (/customer) plays it.
Much clearer than the phone browser's built-in voice, and it sounds the same on every phone.

Voices (downloaded by install_voice.bat into models/piper/):
    Arabic : ar_JO-kareem-medium   (Levantine-sounding male voice, adds tashkeel by itself)
    English: en_US-amy-medium
If Piper or a voice is missing, the phone falls back to its own browser voice.
"""

import asyncio
import hashlib
import io
import os
import threading
import time
import wave
from collections import OrderedDict

try:
    import warnings
    warnings.filterwarnings("ignore", category=DeprecationWarning)
    try:
        from piper_tts import PiperVoice
    except ImportError:
        from piper import PiperVoice
except Exception:                      # not installed - run install_voice.bat
    PiperVoice = None


try:
    import edge_tts
except Exception:                      # not installed - start_windows.bat installs it
    edge_tts = None


class TTS:
    def __init__(self, cfg, base_dir):
        folder = getattr(cfg, "PIPER_DIR", "models/piper")
        self.folder = folder if os.path.isabs(folder) else os.path.join(base_dir, folder)
        self.voice_names = {"ar": getattr(cfg, "PIPER_VOICE_AR", "ar_JO-kareem-medium"),
                            "en": getattr(cfg, "PIPER_VOICE_EN", "en_US-amy-medium")}
        self.speed = float(getattr(cfg, "VOICE_SPEED", 1.0))
        self.voices = {}
        self.status = {}
        self._cache = OrderedDict()       # key -> wav bytes (last 120 sentences)
        self._lock = threading.Lock()
        self.edge_voices = {"ar": getattr(cfg, "EDGE_VOICE_AR", "ar-SY-LaithNeural"),
                            "en": getattr(cfg, "EDGE_VOICE_EN", "en-US-AriaNeural")}
        self.use_edge = bool(getattr(cfg, "USE_EDGE_TTS", True)) and edge_tts is not None
        self.edge_error = ""
        self._edge_retry_at = 0.0          # after a failure wait a bit, so the robot is not slow offline
        threading.Thread(target=self._load_all, daemon=True).start()

    def _load_all(self):
        for lang, name in self.voice_names.items():
            path = os.path.join(self.folder, name + ".onnx")
            if PiperVoice is None:
                self.status[lang] = "Piper not installed - run install_voice.bat (phone voice is used)"
                continue
            if not os.path.isfile(path):
                self.status[lang] = f"voice {name} missing - run install_voice.bat (phone voice is used)"
                continue
            try:
                t = time.time()
                self.voices[lang] = PiperVoice.load(path)
                self.status[lang] = f"ready ({name}, loaded in {time.time() - t:.1f}s)"
            except Exception as e:
                self.status[lang] = f"could not load {name}: {str(e)[:80]}"
        for lang in ("ar", "en"):              # warm up so the first sentence is fast
            if lang in self.voices:
                try:
                    self._make("مرحبا" if lang == "ar" else "Hello", lang)
                except Exception:
                    pass

    def ready(self, lang):
        return lang in self.voices

    def info(self):
        out = {lang: self.status.get(lang, "loading...") for lang in ("ar", "en")}
        if self.use_edge:
            for lang in out:
                out[lang] = (f"Edge TTS failed: {self.edge_error} | {out[lang]}" if self.edge_error
                             else f"ready (Edge TTS {self.edge_voices[lang]}, internet)")
        return out

    def _make_edge(self, text, lang):
        """MP3 bytes from Edge TTS (raises if there is no internet)."""
        rate = f"{round((self.speed - 1) * 100):+d}%"

        async def run():
            audio = bytearray()
            async for chunk in edge_tts.Communicate(text, self.edge_voices[lang], rate=rate).stream():
                if chunk["type"] == "audio":
                    audio.extend(chunk["data"])
            return bytes(audio)

        data = asyncio.run(asyncio.wait_for(run(), timeout=8))
        if not data:
            raise RuntimeError("no audio")
        return data

    def _make(self, text, lang):
        voice = self.voices[lang]
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            try:
                from piper_tts import SynthesisConfig
                voice.synthesize_wav(text, w, syn_config=SynthesisConfig(length_scale=1.0 / max(0.5, self.speed)))
            except Exception:
                try:
                    voice.synthesize_wav(text, w)
                except AttributeError:          # older piper-tts
                    voice.synthesize(text, w)
        return buf.getvalue()

    def speak(self, text, lang):
        """Make the audio now. Returns a key for /api/tts/<key>.wav, or None (phone voice)."""
        if not text or lang not in self.edge_voices:
            return None
        key = hashlib.sha1(f"{lang}|{text}".encode()).hexdigest()[:16]
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return key
        data = None
        if self.use_edge and time.time() >= self._edge_retry_at:
            try:
                data = self._make_edge(text, lang)
                self.edge_error = ""
            except Exception as e:
                self.edge_error = (str(e) or type(e).__name__)[:80]
                self._edge_retry_at = time.time() + 30
                print("  [tts] Edge TTS failed:", self.edge_error)
        if data is None:
            if lang not in self.voices:
                return None
            try:
                data = self._make(text, lang)
            except Exception as e:
                print("  [tts] error:", e)
                return None
        with self._lock:
            self._cache[key] = data
            while len(self._cache) > 120:
                self._cache.popitem(last=False)
        return key

    def get(self, key):
        with self._lock:
            return self._cache.get(key)

    @staticmethod
    def seconds(data):
        if data[:4] != b"RIFF":            # Edge TTS MP3: 48 kbit/s = 6000 bytes per second
            return len(data) / 6000.0
        try:
            with wave.open(io.BytesIO(data)) as w:
                return w.getnframes() / float(w.getframerate())
        except Exception:
            return 3.0
