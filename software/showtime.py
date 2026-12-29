"""Showtime: plays script.txt step by step (a rehearsed show), and the big pause switch.

While a script runs the robot says only its own lines: it doesn't answer the audience, doesn't greet people and doesn't
start topics by itself. After its own steps it goes on alone; at an actor's line (ممثل) or an open step (اسمع) it waits for
"next". The page /show is the remote control. Pause stops the wheels and the voice at once, in a script or not.
"""

import re
import threading
import time

KINDS = {"قول": "say", "ممثل": "actor", "روح": "go", "رجوع": "home", "استنى": "wait", "وش": "face", "ضو": "light",
         "اسمع": "listen", "طلب": "order", "say": "say", "actor": "actor", "go": "go", "home": "home", "wait": "wait",
         "face": "face", "light": "light", "listen": "listen", "order": "order"}
FACES = {"فرحان": "happy", "ضحكة": "laugh", "حب": "love", "غمزة": "wink", "متفاجئ": "wow", "فضولي": "curious", "نعسان": "sleep",
         "زعلان": "sorry"}
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def parse(text):
    """script.txt -> (steps, problems)"""
    steps, bad, scene = [], [], ""
    for n, raw in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        line = raw.strip().strip("\u200e\u200f")
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            scene = line[1:-1].strip()
            continue
        word, _, rest = line.partition(":")
        kind, rest = KINDS.get(word.strip().lower()), rest.strip()
        step = {"kind": kind, "text": rest, "scene": scene, "line": n}
        if kind is None:
            bad.append(f"سطر {n}: ما فهمت «{word.strip()[:20]}»")
            continue
        if kind == "go":
            t = rest.translate(DIGITS)
            m = re.search(r"\d+", t)
            step["target"] = "kitchen" if "مطبخ" in t or "kitchen" in t.lower() else "reception" if "استقبال" in t or "نص" in t \
                else f"table{m.group()}" if m else None
            if not step["target"]:
                bad.append(f"سطر {n}: لوين يروح؟ اكتبوا «روح: طاولة 1» أو «روح: المطبخ»")
                continue
        elif kind == "home":
            step["target"], step["text"] = "reception", "رجوع عالاستقبال"
        elif kind == "wait":
            m = re.search(r"[\d.]+", rest.translate(DIGITS))
            step["secs"] = min(60.0, float(m.group())) if m else 2.0
        elif kind == "face":
            step["face"] = FACES.get(rest, rest if rest in FACES.values() else "happy")
        elif kind == "light":
            step["on"] = not re.search(r"طف|off", rest)
        elif kind == "order":
            m = re.match(r"\s*(?:طاولة)?\s*(\d+)\s*[|،,-]\s*(.+)", rest.translate(DIGITS))
            if not m:
                bad.append(f"سطر {n}: اكتبوا مثلاً «طلب: 1 | Turkish Coffee»")
                continue
            step["table"], step["item"] = int(m.group(1)), m.group(2).strip()
        elif kind in ("say", "actor") and not rest:
            bad.append(f"سطر {n}: السطر فاضي")
            continue
        steps.append(step)
    return steps, bad


class Showtime:
    def __init__(self, path, navigator, publish, order=None, hush=None, clip=None, live=lambda: False, say_local=None):
        self.path, self.nav, self.publish = path, navigator, publish
        self.order, self.hush, self.clip, self.live, self.say_local = order, hush, clip, live, say_local
        self.lock = threading.RLock()
        self.on = self.paused = False
        self.idx, self.state, self.note = 0, "ready", ""
        self.steps, self.bad = [], []
        self._run = 0                    # bumps with every jump, so an old step can't go on in the background
        self._spoke = threading.Event()
        self._spoke_ok, self._say_id = True, 0
        self.load()

    # ------------------------------------------------------------ the text
    def read(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""

    def load(self):
        self.steps, self.bad = parse(self.read())

    def save(self, text):
        with self.lock:
            if self.on:
                self.stop()
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(text)
            self.load()
            self.idx = 0
        self._tell()

    # ------------------------------------------------------------ the remote control
    def play(self, i=None):
        with self.lock:
            if not self.steps:
                raise ValueError("السكريبت فاضي")
            self.idx = max(0, min(len(self.steps) - 1, self.idx if i is None else int(i)))
            if not self.on and self.hush:
                self.hush()                                       # leave whatever the robot was doing for guests
            self.on, self.paused, self.note, self.state = True, False, "", "busy"
            self._run += 1
            run = self._run
        self.publish("live", {"cmd": "quiet"})
        threading.Thread(target=self._go, args=(run,), daemon=True).start()

    def next(self):
        with self.lock:
            if not self.on:
                return self.play()
            i = self.idx + 1
        if i >= len(self.steps):
            return self.stop("done")
        self.play(i)

    def back(self):
        self.play(max(0, self.idx - 1))

    def stop(self, state="ready"):
        with self.lock:
            self._run += 1
            self.on, self.state, self.note = False, state, ""
            if state == "ready" or self.idx >= len(self.steps) - 1:
                self.idx = 0
        if self.nav.mode in ("goto", "follow"):
            self.nav.stop("Script stopped")
        self.publish("live", {"cmd": "quiet"})
        self._tell()

    def pause(self, on):
        """The big switch: wheels and voice stop now. Pressed again: in a script the same step is done once more."""
        with self.lock:
            on = bool(on)
            if on == self.paused:
                return self._tell()
            self.paused = on
            if on:
                self._run += 1
                if self.on:
                    self.state = "paused"
        if on:
            self.nav.stop("Paused")
            if self.hush and not self.on:
                self.hush()
            self.publish("live", {"cmd": "quiet"})
            self._tell()
        elif self.on:
            self.play(self.idx)
        else:
            self._tell()

    def spoke(self, sid, ok=True):
        """The robot phone: this line has been said."""
        if int(sid or 0) == self._say_id:
            self._spoke_ok = bool(ok)
            self._spoke.set()

    # ------------------------------------------------------------ playing
    def _alive(self, run):
        return self.on and not self.paused and run == self._run

    def _nap(self, run, secs):
        end = time.time() + secs
        while time.time() < end and self._alive(run):
            time.sleep(0.05)
        return self._alive(run)

    def _set(self, run, state, note=""):
        with self.lock:
            if run != self._run:
                return
            self.state, self.note = state, note
        self._tell()

    def _go(self, run):
        while self._alive(run):
            step = self.steps[self.idx]
            self._tell()
            try:
                go_on = getattr(self, "_do_" + step["kind"])(run, step)
            except Exception as e:                                # one bad step must not end the show
                print("  [show] step failed:", repr(e))
                self._set(run, "waiting", "ما زبطت هالخطوة. اضغطوا التالي")
                return
            if not go_on or not self._alive(run):
                return
            with self.lock:
                if run != self._run:
                    return
                last = self.idx + 1 >= len(self.steps)
                if not last:
                    self.idx += 1
                    self.state, self.note = "busy", ""
            if last:
                return self.stop("done")

    def _do_say(self, run, step):
        with self.lock:
            self._say_id += 1
            sid = self._say_id
            self._spoke.clear()
        self._set(run, "saying")
        guess = 1.6 + len(step["text"]) * 0.085
        if self.live():
            self.publish("live", {"cmd": "line", "id": sid, "text": step["text"]})
            end = time.time() + guess + 14
            while time.time() < end and self._alive(run) and not self._spoke.is_set():
                time.sleep(0.05)
            if not self._alive(run):
                return False
            if self._spoke.is_set() and self._spoke_ok:
                return self._nap(run, 0.35)
        url = self.clip(step["text"]) if self.clip else None      # Gemini is silent: the laptop's voice says it
        if url:
            self.publish("live", {"cmd": "clip", "url": url[0], "text": step["text"]})
            return self._nap(run, url[1] + 0.6)
        self.publish("live", {"cmd": "phone", "text": step["text"]})
        return self._nap(run, guess)

    def _do_actor(self, run, step):
        self._set(run, "actor")
        return False

    def _do_listen(self, run, step):
        self.publish("live", {"cmd": "open", "text": step["text"]})
        self._set(run, "listen")
        return False

    def _do_go(self, run, step):
        if self.nav.at_key == step["target"] and self.nav.away and self.nav.mode == "idle":
            return True
        self._set(run, "moving")
        self.nav.goto(step["target"])
        end = time.time() + 120
        while self._alive(run) and time.time() < end:
            time.sleep(0.1)
            if self.nav.mode != "goto":
                break
        if not self._alive(run):
            return False
        there = (not self.nav.away) if step["target"] == "reception" else self.nav.at_key == step["target"] and self.nav.away
        if there:
            return True
        self._set(run, "waiting", "ما وصل. صلّحوا الطريق واضغطوا «عيد»، أو «التالي» لتتخطوها")
        return False

    _do_home = _do_go

    def _do_wait(self, run, step):
        self._set(run, "wait")
        return self._nap(run, step["secs"])

    def _do_face(self, run, step):
        self.publish("live", {"cmd": "face", "face": step["face"]})
        return self._nap(run, 0.9)

    def _do_light(self, run, step):
        self.nav.light(step["on"])
        self.publish("live", {"cmd": "lamp", "on": step["on"]})
        return self._nap(run, 0.4)

    def _do_order(self, run, step):
        if self.order and not self.order(step["table"], step["item"]):
            self._set(run, "waiting", f"ما في صنف اسمه {step['item']} بالمنيو")
            return False
        return True

    # ------------------------------------------------------------ what the pages see
    def info(self, full=False):
        with self.lock:
            d = {"on": self.on, "paused": self.paused, "idx": self.idx, "state": self.state, "note": self.note,
                 "count": len(self.steps), "bad": self.bad, "open": self.on and self.state == "listen"}
            if full:
                d["steps"] = [{k: s[k] for k in ("kind", "text", "scene")} for s in self.steps]
        return d

    def _tell(self):
        self.publish("show", self.info())
