"""Offline speech recognition with Whisper (faster-whisper) - Syrian Arabic + English, no internet.

How it works
  1. audio arrives (16 kHz, 16-bit mono)
  2. a small voice detector finds where the guest starts and stops talking
     (it waits SPEECH_END_PAUSE_S of silence, so it never cuts the guest off mid-sentence)
  3. the whole sentence goes to Whisper, which also says which language it was (ar / en)

Audio source (config.VOICE_INPUT):
  "browser"   microphone of the robot phone running /customer (sent by the page, 16 kHz)
  "ipwebcam"  microphone of an IP Webcam phone  (http://<phone-ip>:8080/audio.wav)
  "laptop"    the laptop microphone (needs: pip install sounddevice)
  "off"       no microphone - you can still type what the guest says on the dashboards

While the robot is speaking the microphone is muted, so it doesn't hear itself.
"""

import os
import queue
import re
import struct
import threading
import time
import urllib.parse
import urllib.request

try:
    import numpy as np
except ImportError:
    np = None

try:
    from faster_whisper import WhisperModel
except Exception:          # not installed (run install_voice.bat)
    WhisperModel = None

# things Whisper "hears" in silence / noise - never treat them as the guest talking
JUNK = re.compile(r"(ترجمة|اشتركوا|اشترك في القناة|نانسي قنقر|موسيقى|subscribe|subtitles|amara\.org|"
                  r"thanks for watching|thank you for watching|\[.*?\]|\(.*?\))", re.I)


class VoiceInput:
    RATE = 16000
    FRAME = 480                      # 30 ms

    def __init__(self, cfg, base_dir, get_camera_source, on_heard, on_partial=None):
        self.mode = (getattr(cfg, "VOICE_INPUT", "browser") or "off").lower()
        path = getattr(cfg, "WHISPER_MODEL_PATH", "models/whisper-small")
        self.model_path = path if os.path.isabs(path) else os.path.join(base_dir, path)
        self.device = getattr(cfg, "WHISPER_DEVICE", "auto")
        self.end_pause = float(getattr(cfg, "SPEECH_END_PAUSE_S", 0.9))
        self.audio_url = getattr(cfg, "VOICE_AUDIO_URL", "") or ""
        self.get_camera_source = get_camera_source
        self.on_heard = on_heard            # (text, lang)
        self.on_partial = on_partial
        self.languages = ("ar", "en")
        self.prefer = getattr(cfg, "VOICE_DEFAULT_LANG", "ar")
        self.auto_lang = bool(getattr(cfg, "VOICE_AUTO_LANG", False))
        self.lang_hint = None if self.auto_lang else self.prefer      # fixed language = faster + fewer mistakes
        self.prompt_words = []              # dish names, so Whisper spells them right

        self.model = None
        self.device_used = ""
        self.status = "Starting..."
        self.listening = False
        self.level = 0.0
        self.partial = ""
        self._mute_until = 0.0
        self._gen = 0
        self._audio_q = queue.Queue(maxsize=400)
        self._utter_q = queue.Queue(maxsize=4)
        self._last_audio = 0.0
        self._buf = b""
        self._reset_vad()
        threading.Thread(target=self._run, daemon=True).start()
        threading.Thread(target=self._recognize_loop, daemon=True).start()

    # ------------------------------------------------------------ input from the server
    def push_audio(self, pcm16k):
        """16 kHz mono 16-bit audio from the robot phone's browser."""
        if self.mode != "browser":
            return False
        self._last_audio = time.time()
        try:
            self._audio_q.put_nowait(pcm16k)
        except queue.Full:
            pass
        return True

    def mute(self, seconds):
        self._mute_until = max(self._mute_until, time.time() + seconds)

    def unmute(self):
        self._mute_until = min(self._mute_until, time.time() + 0.4)

    @property
    def muted(self):
        return time.time() < self._mute_until

    def reconnect(self):
        self._gen += 1

    def set_words(self, words):
        self.prompt_words = [w for w in words if w][:60]

    def set_language(self, lang):
        """The robot's conversation language changed (عربي / English button, or a new guest)."""
        if not self.auto_lang and lang in self.languages:
            self.lang_hint = lang

    def info(self):
        return {
            "mode": self.mode,
            "engine": "whisper",
            "model_loaded": self.model is not None,
            "device": self.device_used,
            "status": self.status,
            "listening": self.listening and not self.muted
                         and (self.mode != "browser" or time.time() - self._last_audio < 3),
            "muted": self.muted,
            "level": round(self.level, 2),
            "partial": self.partial,
            "phone_audio": time.time() - self._last_audio < 3,
            "source": self._source_url() if self.mode == "ipwebcam" else
                      ("robot phone microphone" if self.mode == "browser" else self.mode),
        }

    # ------------------------------------------------------------ Whisper model
    def _load_model(self):
        if self.model is not None:
            return True
        if WhisperModel is None:
            self.status = "Whisper not installed - run install_voice.bat"
            return False
        if not os.path.isfile(os.path.join(self.model_path, "model.bin")):
            self.status = f"Whisper model missing - run install_voice.bat ({self.model_path})"
            return False
        self.status = "Loading Whisper (Arabic + English)..."
        tries = [("cuda", "float16"), ("cpu", "int8")] if self.device in ("auto", "cuda") else [("cpu", "int8")]
        for device, ctype in tries:
            try:
                self.model = WhisperModel(self.model_path, device=device, compute_type=ctype,
                                          cpu_threads=max(1, (os.cpu_count() or 2) - 1))
                self.device_used = "graphics card (CUDA)" if device == "cuda" else "processor (CPU)"
                return True
            except Exception as e:
                last = e
        self.status = f"Could not load Whisper: {str(last)[:90]}"
        return False

    # ------------------------------------------------------------ main loop (audio in)
    def _run(self):
        if self.mode == "off":
            self.status = "Microphone off (VOICE_INPUT = \"off\") - type on the dashboards"
            return
        while not self._load_model():
            time.sleep(3)
        while True:
            gen = self._gen
            try:
                if self.mode == "browser":
                    self._listen_browser(gen)
                elif self.mode == "laptop":
                    self._listen_laptop(gen)
                else:
                    url = self._source_url()
                    if not url:
                        self.status = "No microphone address yet (set the camera on the Admin page)"
                        time.sleep(2)
                        continue
                    self._listen_http(url, gen)
            except Exception as e:
                self.status = f"Microphone not reachable: {str(e)[:90]} - retrying..."
            self.listening = False
            if gen == self._gen:
                time.sleep(2)

    def _source_url(self):
        if self.audio_url:
            return self.audio_url
        src = self.get_camera_source() or ""
        if not src.startswith("http"):
            return ""
        p = urllib.parse.urlparse(src)
        return f"{p.scheme}://{p.netloc}/audio.wav"

    def _listen_browser(self, gen):
        self.listening = True
        while gen == self._gen:
            if time.time() - self._last_audio > 3:
                self.status = "Waiting for the robot phone microphone (open /customer and tap «▶ Start robot»)"
            else:
                self.status = f"Listening - Whisper on the {self.device_used}"
            try:
                data = self._audio_q.get(timeout=1)
            except queue.Empty:
                continue
            self._feed(data, 16000, 1)

    def _listen_http(self, url, gen):
        self.status = f"Connecting to microphone {url} ..."
        req = urllib.request.Request(url, headers={"User-Agent": "SmartRestaurant/1.0"})
        with urllib.request.urlopen(req, timeout=6) as r:
            read = getattr(r, "read1", r.read)
            head = b""
            while b"data" not in head:
                chunk = read(4096)
                if not chunk:
                    raise RuntimeError("no audio")
                head += chunk
                if len(head) > 65536:
                    raise RuntimeError("not a WAV stream - enable Audio in IP Webcam")
            i = head.find(b"fmt ")
            rate, channels = 16000, 1
            if i >= 0:
                _, channels, rate, _, _, _ = struct.unpack("<HHIIHH", head[i + 8:i + 24])
            self.status = f"Listening ({rate} Hz) - Whisper on the {self.device_used}"
            self.listening = True
            self._feed(head[head.index(b"data") + 8:], rate, channels)
            while gen == self._gen:
                chunk = read(8192)
                if not chunk:
                    raise RuntimeError("audio stream ended")
                self._feed(chunk, rate, channels)

    def _listen_laptop(self, gen):
        import sounddevice as sd
        q = queue.Queue()
        with sd.RawInputStream(samplerate=16000, blocksize=4000, dtype="int16", channels=1,
                               callback=lambda data, frames, t, status: q.put(bytes(data))):
            self.status = f"Listening (laptop microphone) - Whisper on the {self.device_used}"
            self.listening = True
            while gen == self._gen:
                self._feed(q.get(), 16000, 1)

    # ------------------------------------------------------------ voice activity detection
    def _reset_vad(self):
        self._frames = []           # frames of the current sentence
        self._pre = []              # a little audio before the guest started (so the first word isn't cut)
        self._talking = False
        self._loud_run = 0
        self._silence = 0.0
        self._noise = 250.0         # running background noise level

    def _feed(self, data, rate, channels):
        if np is None:
            self.status = "numpy missing - run install_voice.bat"
            return
        data = self._buf + data
        frame_bytes = 2 * channels
        cut = len(data) - len(data) % frame_bytes
        data, self._buf = data[:cut], data[cut:]
        if not data:
            return
        s = np.frombuffer(data, dtype="<i2")
        if channels > 1:
            s = s.reshape(-1, channels).mean(axis=1)
        if rate != self.RATE:
            n = int(len(s) * self.RATE / rate)
            s = np.interp(np.linspace(0, len(s) - 1, n), np.arange(len(s)), s)
        s = s.astype(np.int16)
        if self.muted:                       # robot is talking: don't listen to ourselves
            if self._talking or self._frames:
                self._reset_vad()
                self.partial = ""
            self.level = 0.0
            return
        self._pending = getattr(self, "_pending", np.zeros(0, np.int16))
        self._pending = np.concatenate([self._pending, s])
        while len(self._pending) >= self.FRAME:
            fr, self._pending = self._pending[:self.FRAME], self._pending[self.FRAME:]
            self._vad_frame(fr)

    def _vad_frame(self, fr):
        rms = float(np.sqrt(np.mean(fr.astype(np.float32) ** 2)))
        self.level = min(1.0, rms / 6000)
        loud = rms > max(self._noise * 2.8, 350)
        if not self._talking:
            self._noise = 0.97 * self._noise + 0.03 * min(rms, 3000)
            self._pre = (self._pre + [fr])[-10:]                  # 300 ms
            self._loud_run = self._loud_run + 1 if loud else 0
            if self._loud_run >= 4:                                # 120 ms of voice -> a sentence starts
                self._talking = True
                self._frames = list(self._pre)
                self._silence = 0.0
                self.partial = "…"
                if self.on_partial:
                    self.on_partial("…")
            return
        self._frames.append(fr)
        self._silence = 0.0 if loud else self._silence + 0.03
        too_long = len(self._frames) * 0.03 > 15
        if self._silence >= self.end_pause or too_long:
            audio = np.concatenate(self._frames).astype(np.float32) / 32768.0
            spoken = len(self._frames) * 0.03 - self._silence
            self._reset_vad()
            self.partial = ""
            if spoken >= 0.35:
                try:
                    self._utter_q.put_nowait(audio)
                except queue.Full:
                    pass

    # ------------------------------------------------------------ Whisper
    def _recognize_loop(self):
        while True:
            audio = self._utter_q.get()
            if self.model is None:
                continue
            try:
                text, lang = self._transcribe(audio)
            except Exception as e:
                print("  [mic] whisper error:", e)
                continue
            if text:
                print(f"  [mic] ({lang}) {text}")
                try:
                    self.on_heard(text, lang)
                except Exception as e:
                    print("  [mic] error:", e)

    def _transcribe(self, audio):
        """Whisper finds the language itself; anything that is not Arabic or English is re-read as the
        closer of the two (Syrian dialect is sometimes detected as Persian or Urdu)."""
        t0 = time.time()
        prompt = None
        if self.prompt_words:
            if self.lang_hint == "ar":
                words = [w for w in self.prompt_words if re.search(r"[\u0600-\u06FF]", w)]
                prompt = "مطعم: " + "، ".join(words[:30])
            elif self.lang_hint == "en":
                words = [w for w in self.prompt_words if not re.search(r"[\u0600-\u06FF]", w)]
                prompt = "Restaurant: " + ", ".join(words[:30])
            else:
                prompt = "مطعم - Restaurant: " + "، ".join(self.prompt_words[:30])
        kw = dict(beam_size=1, vad_filter=False, condition_on_previous_text=False,
                  initial_prompt=prompt, without_timestamps=True)
        segs, info = self.model.transcribe(audio, language=self.lang_hint, **kw)
        lang = info.language
        if lang not in self.languages:
            probs = dict(info.all_language_probs or [])
            lang = max(self.languages, key=lambda l: (probs.get(l, 0.0), l == self.prefer))
            segs, info = self.model.transcribe(audio, language=lang, **kw)
        parts = []
        for seg in segs:
            if seg.no_speech_prob > 0.6 and seg.avg_logprob < -0.8:
                continue
            parts.append(seg.text)
        text = " ".join(" ".join(parts).split())
        text = JUNK.sub("", text).strip(" .,،-")
        if prompt and text and text in prompt:           # Whisper repeated our hint list
            text = ""
        if len(text.replace(" ", "")) < 2:
            return "", lang
        print(f"  [mic] whisper {time.time() - t0:.1f}s")
        return text, lang
