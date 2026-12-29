"""Robot navigation (v20) - the restaurant is a square and the robot lives in the middle.

        table 1 ------------- table 2        * The middle = RECEPTION = home. Every job starts and ends here.
           |        robot        |           * The 3 tables and the kitchen are in the corners, each with its ArUco cube.
           |          O          |           * To find a corner the robot turns 45 degrees at a time and looks. It remembers
        kitchen ------------- table 3          where every marker was, so the next time it turns straight to it.

The rule: SEE IT -> GO TO IT. The robot never stands still because it read a marker. It asks itself 20 times a second
"what is the most important thing right now?" and does only that:
  1. safety     the car doesn't answer                 -> stand still, go on by itself when it is back
  2. obstacle   something is really in the way         -> wait a moment, then go around it
  3. arrive     the marker is STOP_DISTANCE_CM away    -> stop, look straight at the guests
  4. go         it knows where the marker is           -> drive there and steer WHILE driving (PID)
  5. recover    the marker disappeared on the way      -> keep rolling a moment, then look where it was last
  6. search     it has no idea where the marker is     -> turn 45 degrees at a time; the first sight ends the search
If the wheels get a command but the marker doesn't come closer, the motors are too weak at this speed: it pushes harder
and remembers that.

Back home: in a straight line, facing the same marker, until that marker is as far as it was when the trip started.

The robot measures itself while it works (how fast it really turns and drives) and saves that, so it gets
more exact with every trip and doesn't care much about the battery level.

Angles: clockwise is positive, like the camera (marker to the right = positive).
Car link: quick UDP commands "V forward right turn" to OPALS v19, answered with the ultrasonic distance.
Old firmware still works (HTTP, without the smooth steering).
"""

import json
import math
import queue
import re
import socket
import threading
import time
import urllib.request
from collections import deque


def wrap(a):
    """angle to -180..180"""
    return (a + 180.0) % 360.0 - 180.0


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


class PID:
    """Error in -> correction out. I is limited so it can't wind up, D is smoothed so it doesn't shake."""

    def __init__(self, kp, ki, kd, limit, i_limit=0.4):
        self.kp, self.ki, self.kd, self.limit, self.i_limit = kp, ki, kd, limit, i_limit * limit
        self.reset()

    def reset(self, start=0.0):
        self.i = start
        self.last = None
        self.d = 0.0

    def step(self, err, dt):
        self.i = clamp(self.i + self.ki * err * dt, -self.i_limit, self.i_limit)
        if self.last is not None and dt > 0:
            self.d += (clamp((err - self.last) / dt, -120, 120) - self.d) * min(1.0, dt / 0.15)
        self.last = err
        return clamp(self.kp * err + self.i + self.kd * self.d, -self.limit, self.limit)


class Navigator:
    START_S = 0.09            # the wheels need this long to really start turning
    COAST = 5                 # cm it still rolls after "stop" (at the slow end of a trip)

    def __init__(self, cfg, on_event=None):
        self.cfg = cfg
        self.robot_url = (cfg.ROBOT_URL or "").rstrip("/")
        self.auto_find = self.robot_url.lower() == "auto"
        if self.auto_find:
            self.robot_url = "http://192.168.4.1"      # robot_finder.py replaces it with the real address
        self.last_ok = 0.0
        self.protocol = getattr(cfg, "ROBOT_PROTOCOL", "simple")
        self.udp_port = 0             # learned from /status (OPALS v19)
        self._udp_miss, self._udp_off_until = 0, 0.0      # a network that swallows UDP -> use HTTP instead
        self.obstacle_cm = None
        self.robot_action = None
        self.car = {}                 # /status of the ESP32: Wi-Fi strength, uptime, why it restarted
        self._safe = getattr(cfg, "ROBOT_SAFE_DIST_CM", 10)
        self.markers = {mid: {"key": k, "name": n, "size_mm": s} for mid, (k, n, s) in cfg.MARKERS.items()}
        self.stop_cm = 60 if cfg.STOP_DISTANCE_CM == 45 else cfg.STOP_DISTANCE_CM      # 45 = the old default in an old config.py
        self.follow_cm = 50 if cfg.FOLLOW_DISTANCE_CM == 100 else cfg.FOLLOW_DISTANCE_CM     # 100 = the old default
        self.tol = min(float(cfg.ANGLE_TOLERANCE_DEG), 6.0)
        self.drive_speed = cfg.DRIVE_SPEED
        self.speed = {"forward": cfg.DRIVE_SPEED, "back": cfg.DRIVE_SPEED,
                      "left": cfg.TURN_SPEED, "right": cfg.TURN_SPEED, "stop": 0}
        self.search_speed = cfg.SEARCH_SPEED
        self.search_timeout = cfg.SEARCH_TIMEOUT_S
        self.search_steps = max(4, int(getattr(cfg, "SEARCH_STEPS", 8)))
        self.step_deg = 360.0 / self.search_steps
        self.look_s = float(getattr(cfg, "LOOK_S", 0.7))
        self.move_cm = int(getattr(cfg, "MOVE_CM", 60))
        self.search_rounds = max(1, int(getattr(cfg, "SEARCH_ROUNDS", 2)))
        self.camera_delay = float(getattr(cfg, "CAMERA_DELAY_S", 0.18))
        self.avoid_on = bool(getattr(cfg, "AVOID_OBSTACLES", True))
        self.avoid_after = float(getattr(cfg, "AVOID_AFTER_S", 4.0))
        self.pid = PID(getattr(cfg, "PID_KP", 2.4), getattr(cfg, "PID_KI", 1.5), getattr(cfg, "PID_KD", 0.12),
                       getattr(cfg, "PID_LIMIT", 60))
        self.on_event = on_event
        self.on_learn = None          # server.py saves what the robot learned

        # what the robot knows about itself (learned while driving)
        self._turn_guess(float(getattr(cfg, "TURN_STEP_S", 0.36)))
        self.cm_s = self.move_cm / max(0.2, float(getattr(cfg, "MOVE_S", 1.5)))    # at DRIVE_SPEED
        self.trim = {"fwd": 0.0, "back": 0.0}      # steering needed to go straight (one side of the wheels is weaker)
        self.map = {}                 # target key -> bearing seen from the middle (degrees)
        self._remeasure = set()       # measure these again (somebody put the robot on the center point)
        self.home_dist = {}           # target key -> marker distance seen from the middle (cm)

        # where the robot thinks it is
        self.heading = 0.0
        self.oriented = False
        self.away = False
        self.at_key = None
        self.dead = 55.0              # PWM where the wheels don't move yet (learned: goes up when the robot gets stuck)
        self.goal_name = "idle"       # what it is doing right now (the 6 priorities above)
        self.out_cm = 0.0             # how far it is from the middle
        self.out_dir = 0.0            # in which direction
        self._offset = 0.0            # sideways offset (right +) after passing an obstacle, scaled to the middle
        self._trail = deque(maxlen=80)     # (time, heading, travelled) to know where it was when a picture was taken
        self._travel = 0.0
        self._sights = {}             # marker id -> deque of (time the picture was taken, distance, angle)
        self._shots = deque(maxlen=40)     # when the last pictures were taken
        self._echo = deque(maxlen=6)       # last ultrasonic readings (one wrong reading must not stop the robot)
        self._still_since = 0.0
        self._scanning = False

        self.mode = "idle"
        self.target_id = None
        self.blocked = False          # waiting behind an obstacle (awareness.py reads it)
        self.avoiding = False
        self.status = "Idle - waiting for a command"
        self.command = "stop"
        self._phase = "idle"
        self._steps = self._rounds = 0
        self.visible = []
        self.link_ok = None
        self.link_error = ""
        self.location = "At the center (reception)"
        self.last_seen = None
        self.seen = {}

        self._vec = (0, 0, 0)
        self._job = None              # the running trip (a generator, one step every 50 ms)
        self._hold_until = 0
        self._hold_speed = None
        self._last_sent = 0.0
        self._sent = ("stop", 0)       # last command that went out by HTTP
        self._told_old = False
        self.now = time.time()
        self.dt = 0.05
        self._lock = threading.RLock()
        self._q = queue.Queue(maxsize=1)
        self._events = queue.Queue()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.settimeout(0.12)
        for fn in (self._sender, self._ticker, self._event_loop):
            threading.Thread(target=fn, daemon=True).start()
        if self.robot_url and self.protocol == "mecanum":
            threading.Thread(target=self._status_loop, daemon=True).start()

    # ---- turning: degrees = turn_dps * seconds + turn_b. The line is fitted to the last real turns it measured.
    def _turn_guess(self, step_s):
        self._r0 = self.turn_dps = clamp(self.step_deg / max(0.06, step_s), 30, 700)
        self.turn_b, self._turns, self._turn_secs = 0.0, deque(maxlen=14), 0.0

    # ---- power: which PWM really moves this robot
    @property
    def floor(self):
        """slowest PWM that surely moves the robot"""
        return min(215.0, max(105.0, self.dead + 28))

    def _fit_speed(self):
        self.drive_speed = int(clamp(max(self.drive_speed, self.floor + 25), 100, 240))
        self.speed["forward"] = self.speed["back"] = self.drive_speed
        self.search_speed = int(max(self.search_speed, min(230, self.floor + 12)))

    def _stronger(self):
        self.dead = clamp(max(self.dead + 14, 80), 55, 180)
        self._fit_speed()
        self._learned()
        print(f"  [robot] wheels too weak at this speed - pushing harder (from {self.floor:.0f})")

    def _learn_turn(self, secs, deg):
        if deg < 0.2 * (self.turn_dps * secs + self.turn_b) and secs > 0.1:
            self.search_speed = int(min(230, self.search_speed + 14))   # it hardly turned: more power next time
            self._learned()
            return
        if not 0.25 < deg / max(1.0, self.turn_dps * secs + self.turn_b) < 4:
            return                                                 # somebody pushed it / wrong marker
        self._turns.append((secs, deg))
        wr, wb = (4 / 60.0) ** 2, (4 / 9.0) ** 2                   # how much the first guess still counts
        a = sum(t * t for t, _ in self._turns) + wr
        b = sum(t for t, _ in self._turns)
        c = len(self._turns) + wb
        p = sum(t * d for t, d in self._turns) + wr * self._r0
        q = sum(d for _, d in self._turns)
        det = a * c - b * b
        self.turn_dps = clamp((p * c - b * q) / det, 30, 700)
        self.turn_b = clamp((a * q - b * p) / det, -20, 28)
        self._learned()

    # ------------------------------------------------------------ commands from the dashboard / the voice
    def id_for(self, key):
        for mid, m in self.markers.items():
            if m["key"] == key:
                return mid
        return None

    def _begin(self, mode, job, target_id=None):
        self.mode, self.target_id, self._job = mode, target_id, job
        self.blocked = self.avoiding = False
        self._phase = "start"
        self._steps = self._rounds = 0

    def goto(self, key):
        if key == "center":
            key = "reception"
        mid = self.id_for(key)
        if key == "any":
            with self._lock:
                self._begin("goto", self._any())
                self.status, self.location = "Looking for any marker", "Test: going to the first marker it sees"
            return self._event("start", f"🤖 {self.status}")
        if mid is None and key != "reception":
            raise ValueError(f"unknown target {key}")
        with self._lock:
            if key == "follow":
                self._begin("follow", self._follow(mid), mid)
                self.status, self.location = f"Following the waiter (marker {mid})", "Following the waiter"
                self.away, self.at_key = True, None
                self.out_cm = self._offset = 0.0                   # it goes where the waiter goes: "back to the middle" is unknown
            elif key == "reception":
                self._begin("goto", self._trip_home(), mid)
                self.status, self.location = "Going back to the center (reception)", "On the way to the center"
            else:
                name = self.markers[mid]["name"]
                self._begin("goto", self._trip(mid), mid)
                self.status, self.location = f"Going to {name} (marker {mid})", f"On the way to {name}"
        self._event("start", f"🤖 {self.status}")

    def go_center(self):
        self.goto("reception")

    def scan_room(self):
        """Turn one full circle and remember where every marker is."""
        with self._lock:
            self._begin("goto", self._scan())
            self.status = "Learning the room: turning one full circle"
        self._event("start", f"🤖 {self.status}")

    def stop(self, reason="Stopped from the dashboard"):
        with self._lock:
            self._end("idle", reason)
        self._send("stop", force=True)

    def _end(self, mode, status):
        self._job = None
        self.mode, self._phase, self.target_id = mode, "idle", None
        self.blocked = self.avoiding = False
        self.status, self.goal_name = status, "idle"
        self._v(0, 0, 0)

    def patrol(self):
        """The robot drives by itself and avoids obstacles (firmware auto mode 'A')."""
        with self._lock:
            self._end("patrol", "Patrol: driving by itself, avoiding obstacles")
            self.location = "Patrolling"
            self.away, self.at_key = True, None
        self._send("patrol", force=True)

    def horn(self, seconds=2.0):
        """Buzzer on the robot (night guard alarm). Only when the robot is not driving somewhere."""
        if self.mode in ("goto", "follow"):
            return
        self._send("horn", force=True)
        threading.Timer(seconds, lambda: self._send("stop", force=True) if self.mode in ("idle", "manual") else None).start()

    def light(self, on):
        """White light on the ESP32 board (if the board has an RGB LED)."""
        if self.robot_url and self.protocol == "mecanum":      # own request, so it never takes the place of a drive command
            def go():
                try:
                    urllib.request.urlopen(self._url("light_on" if on else "light_off", 0), timeout=1.5).read()
                except Exception:
                    pass
            threading.Thread(target=go, daemon=True).start()

    def manual(self, direction):
        if direction not in ("forward", "back", "left", "right", "stop", "strafe_left", "strafe_right"):
            raise ValueError("bad direction")
        with self._lock:
            self._end("manual", f"Manual: {direction}")
        self._send(direction, force=True)
        if direction != "stop":
            threading.Timer(0.6, self._manual_release).start()

    def hold(self, code, speed=None):
        """Dashboard pad: drives while the button is held. The page repeats the call every ~250 ms;
        if the calls stop (button released, page closed, Wi-Fi lost) the robot stops after 0.7 s."""
        code = (code or "").upper()
        if code == "S":
            return self.stop("Stopped from the dashboard")
        if code not in self.PAD:
            raise ValueError("bad move")
        sp = max(80, min(255, int(speed))) if speed else 200
        with self._lock:
            if self.mode != "manual":
                self._end("manual", "")
            self._hold_until = time.time() + 0.7
            self.status = f"Manual: {code} (speed {sp})"
            cmd = self.PAD[code]
            changed = cmd != self.command or sp != self._hold_speed
            self._hold_speed = sp
        self._send(cmd, speed=sp, force=changed)

    def _manual_release(self):
        with self._lock:
            if self.mode != "manual":
                return
            self.mode, self.status = "idle", "Idle - waiting for a command"
        self._send("stop", force=True)

    # ------------------------------------------------------------ calibration (Admin buttons)
    def tuning(self):
        return {"turn_step_s": round((self.step_deg - self.turn_b) / self.turn_dps, 3),
                "move_s": round(self.move_cm / self.cm_s, 2), "move_cm": self.move_cm,
                "search_steps": self.search_steps, "step_deg": round(self.step_deg), "look_s": self.look_s,
                "turn_dps": round(self.turn_dps), "min_pwm": round(self.floor), "cm_s": round(self.cm_s, 1),
                "map": {k: round(v) for k, v in self.map.items()}}

    def set_tuning(self, turn_step_s=None, move_s=None):
        if turn_step_s is not None:
            self._turn_guess(float(turn_step_s))
        if move_s is not None:
            self.cm_s = clamp(self.move_cm / max(0.2, float(move_s)), 6, 200)
        self._learned()
        return self.tuning()

    def load_learned(self, d):
        d = d or {}
        if d.get("v") != 20:                      # learned by an older version: keep the room, measure the wheels again
            d = {k: d[k] for k in ("map", "home_dist") if k in d}
        self._r0 = self.turn_dps = clamp(float(d.get("turn_dps", self.turn_dps)), 30, 700)
        self.turn_b = clamp(float(d.get("turn_b", 0)), -20, 28)
        self._turns.extend((t, self.turn_dps * t + self.turn_b) for t in (0.12, 0.25, 0.4, 0.6))
        self.trim = {k: clamp(float(v), -40, 40) for k, v in (d.get("trim") or self.trim).items()}
        self.cm_s = clamp(float(d.get("cm_s", self.cm_s)), 6, 200)
        self.dead = clamp(float(d.get("dead", 55)), 55, 180)
        self.search_speed = int(clamp(float(d.get("search_speed", self.search_speed)), 100, 230))
        self._fit_speed()
        self.map = {k: float(v) for k, v in (d.get("map") or {}).items()}
        self.home_dist = {k: float(v) for k, v in (d.get("home_dist") or {}).items()}

    def _learned(self):
        if self.on_learn:
            data = {"v": 20, "turn_dps": round(self.turn_dps, 1), "turn_b": round(self.turn_b, 1),
                    "trim": {k: round(v, 1) for k, v in self.trim.items()}, "cm_s": round(self.cm_s, 1),
                    "dead": round(self.dead), "search_speed": self.search_speed,
                    "map": {k: round(v, 1) for k, v in self.map.items()},
                    "home_dist": {k: round(v, 1) for k, v in self.home_dist.items()}}
            self._events.put(lambda: self.on_learn(data))

    def forget_room(self):
        with self._lock:
            self.map, self.home_dist, self.oriented = {}, {}, False
            self._learned()

    def test_step(self, kind):
        """Calibration: 'turn' = one 45 degree step, 'forward' / 'back' = the 60 cm move."""
        with self._lock:
            if self.mode in ("goto", "follow"):
                raise ValueError("robot is busy - press STOP first")
            job, label = {"turn": (lambda: self._turn(self.step_deg), f"turn {self.step_deg:.0f}°"),
                          "forward": (lambda: self._straight(self.move_cm), f"forward {self.move_cm} cm"),
                          "back": (lambda: self._straight(-self.move_cm), f"back {self.move_cm} cm")}[kind]

            def run():
                yield from job()
                self._end("idle", f"Test done: {label}")
            self._begin("test", run())
            self.status = f"Test: {label}"

    def set_at_center(self):
        """Staff put the robot on the center point by hand."""
        with self._lock:
            self.away, self.at_key, self.out_cm, self._offset = False, None, 0.0, 0.0
            self._remeasure = set(self.home_dist)
            self.oriented = False                 # its direction is unknown now: the next look at a marker fixes it
            self.location = "At the center (reception)"
            self.status = "Ready at the center"

    # ------------------------------------------------------------ called by the camera for every frame
    def update(self, markers, now, shot=None):
        """shot = the moment the picture was taken (the phone sends it). A picture is always a little old, and the robot
        has to know HOW old, otherwise it steers after a place where the marker was half a second ago."""
        with self._lock:
            shot = min(shot, now) if shot else now - self.camera_delay
            self._shots.append(shot)
            self.visible = [dict(m, name=self.markers.get(m["id"], {}).get("name", "Unknown")) for m in markers]
            best = {}
            for mid in {m["id"] for m in self.visible} & set(self.markers):
                best[mid] = self._cube([m for m in self.visible if m["id"] == mid and m["distance_cm"]])
            best = {k: v for k, v in best.items() if v}
            for mid, m in best.items():
                self._sights.setdefault(mid, deque(maxlen=30)).append((shot, float(m["distance_cm"]), float(m["angle_deg"])))
            if best:
                near = min(best.values(), key=lambda m: m["distance_cm"])
                self.last_seen = {"id": near["id"], "name": near["name"], "distance_cm": near["distance_cm"],
                                  "angle_deg": near["angle_deg"], "at": now}
            # standing still in the middle: every marker it sees tells it which way it is looking
            if not self.away and not self._scanning and self._still_since and shot - self._still_since > 0.35:
                for mid, m in best.items():
                    self._orient(self.markers[mid]["key"], float(m["angle_deg"]))

    @staticmethod
    def _cube(faces):
        """A cube can show two faces at once. Weighted by their size in the picture, so the angle doesn't jump
        when one of them appears or disappears."""
        if not faces:
            return None

        def area(m):
            p = m.get("pts")
            if p is None or len(p) < 4:
                return 1.0 / m["distance_cm"] ** 2
            return abs(sum(p[i][0] * p[i - 1][1] - p[i - 1][0] * p[i][1] for i in range(len(p)))) + 1.0
        w = [area(m) for m in faces]
        best = dict(faces[w.index(max(w))])
        for k in ("distance_cm", "angle_deg"):
            best[k] = round(sum(a * m[k] for a, m in zip(w, faces)) / sum(w), 1)
        return best

    def _orient(self, key, angle):
        if key == "follow":
            return
        if key in self.map:
            true = wrap(self.map[key] - angle)
            if not self.oriented:
                self.heading, self.oriented = true, True
            elif abs(wrap(true - self.heading)) < 40:
                self.heading = wrap(self.heading + 0.5 * wrap(true - self.heading))
        elif self.oriented or not self.map:
            self.oriented = True
            self.map[key] = wrap(self.heading + angle)
            self._learned()

    # ------------------------------------------------------------ small steps every trip is made of (generators)
    def _wait(self, secs):
        end = self.now + secs
        while self.now < end:
            yield

    def _alive(self):
        return not self.robot_url or self.link_ok is None or self.now - self.last_ok < 1.6

    def _link(self):
        """The Wi-Fi of the car is gone: stand still and go on by itself when it is back."""
        if self._alive():
            return
        keep = self.status
        self._v(0, 0, 0)
        self.status = "Car not answering (Wi-Fi) - waiting, it reconnects by itself"
        while not self._alive():
            yield
        self.status = keep
        yield from self._wait(0.4)

    def _halt(self, settle=0.22):
        self._v(0, 0, 0)
        yield from self._wait(settle)

    def _turn(self, deg, watch=None):
        """Turn on the spot by deg (timed with the learned turning speed).
        watch = a marker id: the moment the camera sees it, the turn ends. -> True if it saw it"""
        deg = wrap(deg)
        if abs(deg) < 1.5:
            return False
        yield from self._link()
        secs = clamp((abs(deg) - self.turn_b) / self.turn_dps, 0.06, 6.0)
        self._turn_secs = secs
        self._still_since = 0
        start, t0, saw = self.heading, self.now, False
        self._phase = "turn"
        self._v(0, 0, self.search_speed if deg > 0 else -self.search_speed)
        while self.now < t0 + secs:
            yield
            self.heading = wrap(start + deg * clamp((self.now - t0 - 0.05) / secs, 0, 0.95))
            q = self._sights.get(watch) if watch else None
            if q and q[-1][0] > t0 + 0.12 and self.now < t0 + secs * 0.75:
                saw = True
                break
        done = self.heading if saw else wrap(start + deg)
        yield from self._halt(0.12 if saw else 0.2)
        self.heading = done
        self._still_since = self.now
        return saw

    def _look(self, mid, secs=1.6, need=1, empty=2):
        """Stand still and look for one marker. -> (distance, angle) or None
        Waits for real pictures, not for a fixed time: a fast camera = a fast robot, a slow camera still gets its chance."""
        self._phase = "look"
        t0, end = self.now, self.now + max(secs, 0.6)
        while True:
            got = [s for s in self._sights.get(mid, ()) if s[0] >= t0]
            if len(got) >= need or (got and self.now >= end):
                got = got[-4:]
                ds, as_ = sorted(s[1] for s in got), sorted(s[2] for s in got)
                return ds[len(ds) // 2], as_[len(as_) // 2]
            if self.now >= end or (not got and sum(1 for t in self._shots if t >= t0) >= empty):
                return None
            yield

    def _aim(self, mid, tries=2, tol=7.0):
        """Only at the end of a trip: look straight at the marker - and learn how fast the robot really turns."""
        s = yield from self._look(mid, 1.2, need=2, empty=4)
        for _ in range(tries):
            if s is None or abs(s[1]) <= max(tol, self.tol):
                return s
            want = s[1]
            yield from self._turn(want)
            after = yield from self._look(mid, 1.2, need=2, empty=4)
            if after is not None:
                self._learn_turn(self._turn_secs, (want - after[1]) * (1 if want > 0 else -1))
            s = after or s
            if after is None:
                break
        return s

    def _find(self, mid):
        """Straight to where it was last time, otherwise 45 degrees at a time all around. The first sight is enough."""
        key, name = self.markers[mid]["key"], self.markers[mid]["name"]
        self.goal_name = "search"
        self.status = f"Looking for {name}"
        s = yield from self._look(mid, 0.9)
        if s:
            return s
        if not self.away and self.oriented and key in self.map:
            self.status = f"Turning to where {name} was last time"
            yield from self._turn(self.map[key] - self.heading, watch=mid)
            s = yield from self._look(mid, 1.6, empty=3)
            if s:
                return s
        for self._rounds in range(self.search_rounds):
            for self._steps in range(self.search_steps):
                self.status = f"Looking for {name}: turning {self.step_deg:.0f}° ({self._steps + 1} of {self.search_steps})"
                before = self._views()
                yield from self._turn(self.step_deg, watch=mid)
                s = yield from self._look(mid, 1.6)
                if s:
                    return s
                after = self._views()
                if any(abs(after[m] - before[m]) < 9 for m in after if m in before):
                    self._weak_turn()                              # another marker is still at the same place: it didn't turn!
            self._weak_turn()                                      # a whole circle and nothing: maybe the wheels didn't move
        return None

    def _views(self):
        """markers in the picture right now -> their angle"""
        return {m: q[-1][2] for m, q in self._sights.items() if q and self.now - q[-1][0] < 0.9}

    def _weak_turn(self):
        self.search_speed = int(min(235, self.search_speed + 16))
        self._learned()

    # ---- estimated state while driving
    def _at(self, t):
        """heading and travelled distance at the time a picture was taken"""
        for tt, h, tr in reversed(self._trail):
            if tt <= t:
                return h, tr
        return self.heading, self._travel

    def _track(self, mid, max_age):
        """Where the marker is NOW: the last pictures, corrected for what the robot did since they were taken.
        -> (distance, error angle, age) or None"""
        q = self._sights.get(mid)
        if not q or self.now - q[-1][0] > max_age:
            return None
        W = D = E = 0.0
        ref = None
        for (t, d, a), w in zip(list(q)[-3:][::-1], (1.0, 0.45, 0.2)):
            if q[-1][0] - t > 0.7:
                break
            h, tr = self._at(t)
            d, e = d - (self._travel - tr), wrap(h + a - self.heading)
            ref = e if ref is None else ref
            W, D, E = W + w, D + w * d, E + w * wrap(e - ref)
        return D / W, wrap(ref + E / W), self.now - q[-1][0]

    @property
    def safe_dist(self):
        """The car stops by itself this close to anything (OPALS v20: 10 cm, older code: 20 cm)."""
        return 20 if int(self.car.get("ver", 20) or 20) < 20 else (10 if self._safe == 20 else self._safe)

    @property
    def smooth(self):
        """The car can steer while it drives (OPALS v19 and newer), also when the network blocks the fast UDP line."""
        return not self.robot_url or bool(self.udp_port) or int(self.car.get("ver", 0) or 0) >= 19

    def _brakes(self, x):
        """Forward speed allowed by the ultrasonic sensor: the closer something is, the slower. It beats every other wish."""
        fresh = sorted(d for t, d in list(self._echo)[-3:] if self.now - t < 0.6)
        if x <= 0 or len(fresh) < 2:
            return x
        d = fresh[len(fresh) // 2]
        if d <= self.safe_dist + 1:
            return 0
        return min(x, max(self.floor, self.floor + (d - self.safe_dist - 10) * 1.7))

    def _near(self, margin=8):
        """Something is really there: most of the last readings say so, not just one."""
        fresh = [d for t, d in self._echo if self.now - t < 0.8]
        if len(fresh) < (3 if self.udp_port else 2):
            return False
        return sorted(fresh)[len(fresh) // 2] <= self.safe_dist + margin

    def _straight(self, cm, speed=None):
        """Blind straight line (calibration, passing an obstacle). Stops for an obstacle."""
        speed = speed or self.drive_speed
        v = self.cm_s * max(8.0, speed - self.dead) / max(20.0, self.drive_speed - self.dead)
        secs, sign = abs(cm) / v + self.START_S, 1 if cm > 0 else -1
        self._phase = "drive"
        end = self.now + secs
        while self.now < end:
            if sign > 0 and self._near():
                break
            self._v(sign * speed, 0, 0)
            yield
        yield from self._halt()

    def _drive(self, mid, start):
        """The heart of the robot: see it -> go to it. -> True (arrived) or False (it is really gone)"""
        name = self.markers[mid]["name"]
        self.pid.reset(self.trim["fwd"])
        first, begin = start[0], self._travel
        base = (first, self._travel)                                # to learn the real driving speed
        gd, gh, gt = start[0], wrap(self.heading + start[1]), self._travel     # goal: distance, direction, where we were
        seen, began, checks = self.now, self.now, 0
        drove = self._travel
        ref = None                                                  # (picture time, distance): is it really getting closer?
        while True:
            # 1. safety
            if not self._alive():
                self.goal_name = "safety"
                yield from self._link()
                seen, ref = self.now, None
            tr = self._track(mid, 1.0)
            if tr:
                gd, gh, gt = tr[0], wrap(self.heading + tr[1]), self._travel
                seen = self.now - tr[2]
            dist, err = gd - (self._travel - gt), wrap(gh - self.heading)
            rem, blind = dist - self.stop_cm, self.now - seen
            self.out_cm = max(self.out_cm, self._travel - begin)
            self.status = f"Driving to {name}: {max(0, rem):.0f} cm left"

            # 2. obstacle (right before the goal it is the table itself)
            if self._near():
                yield from self._halt(0.1)
                front = yield from self._sonar(0.4)                 # one more careful look before believing it
                if front > self.safe_dist + 10:
                    self._echo.clear()
                    ref = None
                    continue
                if rem <= 24:
                    break
                self.goal_name = "obstacle"
                ok = yield from self._pass_obstacle(mid, dist)
                if not ok:
                    return False
                s = yield from self._look(mid, 1.2, empty=3)
                if s is None:
                    s = yield from self._recover(mid, err)
                if s is None:
                    return False
                gd, gh, gt, seen, ref, base = s[0], wrap(self.heading + s[1]), self._travel, self.now, None, None
                self.pid.reset(self.trim["fwd"])
                continue

            # 3. arrive: check once with the eyes, standing
            if rem <= self.COAST:
                self.goal_name = "arrive"
                yield from self._halt(0.2)
                s = yield from self._look(mid, 1.4, need=2, empty=5)
                checks += 1
                if s is None and blind > 0.6 and checks <= 3:       # only guessed the last bit: don't believe it blindly
                    s = yield from self._recover(mid, err)
                    if s is None:
                        return False
                if s is None or s[0] - self.stop_cm <= 14 or checks > 3:
                    if s and base and base[0] - s[0] > 25 and self._travel - base[1] > 15:
                        real = (base[0] - s[0]) / (self._travel - base[1])
                        if 0.3 < real < 3:
                            self.cm_s = clamp(self.cm_s * (1 + 0.5 * (real - 1)), 6, 200)
                            self._learned()
                    break
                gd, gh, gt, seen, ref = s[0], wrap(self.heading + s[1]), self._travel, self.now, None
                continue

            # 5. the marker disappeared: roll on for a moment (it knows where it was), then look for it
            if blind > 1.3 + 2 * self._gap():
                self.goal_name = "recover"
                yield from self._halt(0.15)
                if rem <= 12:
                    break
                self.status = f"Lost sight of {name} - looking where it was"
                s = yield from self._recover(mid, err)
                if s is None:
                    return False
                gd, gh, gt, seen, ref = s[0], wrap(self.heading + s[1]), self._travel, self.now, None
                self.pid.reset(self.trim["fwd"])
                continue
            if self.now - began > 90:
                return False

            # 4. go. Steers while driving; only a really big angle is turned on the spot
            self.goal_name = "go"
            smooth = self.smooth
            if abs(err) > ((40 if rem > 70 else 24) if smooth else 11):
                yield from self._turn(err * (0.9 if smooth else 1.0))
                seen, ref = self.now, None                          # keep the goal, new pictures come while it drives
                self.pid.reset(self.trim["fwd"])
                continue
            if self._phase != "drive":
                self._phase, ref, drove = "drive", None, self._travel      # just started rolling
            low = self.floor
            x = clamp(low + max(0.0, rem - 8) * 1.5, low, self.drive_speed) * (1 - 0.35 * min(abs(err), 40) / 40)
            if blind > 0.7:
                x *= 0.85
            calm = clamp(0.45 / max(0.2, self._gap() + (tr[2] if tr else blind)), 0.5, 1.0)     # old pictures: softer steering
            self._v(max(low, x), 0, self.pid.step(err * calm, self.dt))
            # are the wheels strong enough? then the marker must come closer
            if tr:
                t, d, _ = self._sights[mid][-1]
                then = self._at(t)[1]                               # how far it had driven when this picture was taken
                if ref is None:
                    ref = (t, d, then) if then - drove > 6 else None
                elif t - ref[0] > 0.9 and then - ref[2] > 22:
                    if ref[1] - d < 0.22 * (then - ref[2]) and not self._near(14):
                        self._stronger()
                        base = None
                    ref = (t, d, then)
            yield
        if self._travel - begin > 40:
            self.trim["fwd"] = clamp(0.5 * self.trim["fwd"] + 0.5 * self.pid.i, -24, 24)
        self.goal_name = "arrive"
        yield from self._halt(0.2)
        yield from self._aim(mid)
        self.out_cm = self._travel - begin
        return True

    def _gap(self):
        """seconds between two camera pictures"""
        if len(self._shots) < 4:
            return 0.2
        n = min(10, len(self._shots))
        return clamp((self._shots[-1] - self._shots[-n]) / (n - 1), 0.05, 1.0)

    def _recover(self, mid, side=0.0):
        """Lost the marker on the way: first where it should be, then more and more to both sides, then all around."""
        self.goal_name = "recover"
        s = yield from self._look(mid, 1.0)
        if s:
            return s
        k = 1 if side >= 0 else -1
        for deg in ([side] if abs(side) > 6 else []) + [28 * k, -56 * k, 84 * k, -112 * k]:
            yield from self._turn(deg, watch=mid)
            s = yield from self._look(mid, 1.4)
            if s:
                return s
        yield from self._turn(56 * k)
        for _ in range(self.search_steps - 1):
            yield from self._turn(self.step_deg * k, watch=mid)
            s = yield from self._look(mid, 1.4)
            if s:
                return s
        return None

    def _sonar(self, secs=0.35):
        """Stand still and measure the way ahead."""
        vals = []
        end = self.now + secs
        while self.now < end or len(vals) < 2:
            if self.obstacle_cm is not None:
                vals.append(self.obstacle_cm)
            self._ask()
            yield
            if self.now > end + 1.5:
                break
        vals.sort()
        return vals[len(vals) // 2] if vals else 0

    def _pass_obstacle(self, mid, dist):
        """Wait politely, then go around it. -> True: the way is free / passed"""
        self.blocked = True
        waited = self.now
        name = self.markers[mid]["name"]
        try:
            while True:
                yield from self._halt(0.1)
                self._phase = "blocked"
                end = self.now + self.avoid_after
                clear = 0
                while self.now < end:
                    self._ask()
                    self.status = f"Something is in the way ({self.obstacle_cm} cm) - waiting"
                    clear = 0 if self._near() else clear + self.dt
                    if clear > 0.6:
                        return True
                    yield
                if self.now - waited > 90:
                    return False
                if not self.avoid_on or not self.smooth:
                    continue
                # which side is free? turn the ultrasonic sensor there and measure
                self.avoiding = True
                self.status = "Looking for a free side"
                yield from self._turn(60)
                right = yield from self._sonar()
                yield from self._turn(-120)
                left = yield from self._sonar()
                yield from self._turn(60)
                side, room = (1, right) if right >= left else (-1, left)
                if room < 62:
                    self.avoiding = False
                    continue                                       # no room on both sides: keep waiting, ask again
                slid = 0.0
                for part in (40, 18):
                    if not self._near() and slid:
                        break
                    self.status = f"Going around it on the {'right' if side > 0 else 'left'}"
                    yield from self._slide(side * part)
                    slid += side * part
                front = yield from self._sonar(0.3)
                if front <= self.safe_dist + 10:
                    yield from self._slide(-slid)                  # still blocked: go back to the line
                    self.avoiding = False
                    continue
                home = self.home_dist.get(self.markers[mid]["key"], dist)
                self._offset += slid * clamp(home / max(dist, 30.0), 1.0, 1.8)
                yield from self._straight(clamp(dist - self.stop_cm - 12, 0, 42), speed=max(self.floor, self.drive_speed - 25))
                self.status = f"Passed it - aiming at {name} again"
                return True
        finally:
            self.blocked = self.avoiding = False

    def _slide(self, cm):
        """Mecanum sideways move."""
        sp = max(150, self.drive_speed, int(self.floor + 25))
        secs = abs(cm) / (self.cm_s * 0.72 * sp / self.drive_speed) + self.START_S
        self._phase = "slide"
        end = self.now + secs
        while self.now < end:
            self._v(0, sp if cm > 0 else -sp, 0)
            yield
        yield from self._halt()

    def _home(self):
        """Back to the middle in a straight line, looking at the same marker all the way."""
        if not self.away:
            return
        key = self.at_key
        mid = self.id_for(key) if key else None
        self.location = "On the way to the center"
        self.status = "Going back to the center"
        goal = self.home_dist.get(key) if key else None
        self.goal_name = "home"
        s = yield from (self._look(mid, 1.2, need=2, empty=4) if mid else self._wait(0))
        if mid and s is None:
            s = yield from self._recover(mid)
        if mid and s and abs(s[1]) > self.tol:
            t = yield from self._aim(mid, tol=5)
            s = t or s
        begin, out = self._travel, max(self.out_cm, 0.0)
        if goal is None:
            goal = (s[0] + out) if s else None
        self.pid.reset(self.trim["back"])
        last = (self.now, s[0], self._travel) if s else None
        limit, checks = self.now + 40, 0
        while self.now < limit:
            yield from self._link()
            tr = self._track(mid, 1.2) if mid else None
            err = 0.0
            if tr:
                last, err = (self.now, tr[0], self._travel), clamp(tr[1], -25, 25)
            if last and goal:
                rem = goal - (last[1] - (self._travel - last[2]))
            else:
                rem = out - (begin - self._travel)
            self.out_cm = max(0.0, rem)
            if rem <= self.COAST:
                yield from self._halt(0.25)
                s = (yield from self._look(mid, 1.2, need=2, empty=4)) if mid and goal and checks < 3 else None
                checks += 1
                if not s or goal - s[0] <= 9:                       # really back? look once more at the marker
                    break
                last = (self.now, s[0], self._travel)
                continue
            if tr and abs(err) > 11 and not self.smooth:       # old car firmware can't steer while driving
                yield from self._halt(0.1)
                yield from self._turn(err)
                continue
            self._phase = "back"
            self.status = f"Going back to the center: {rem:.0f} cm"
            self._v(-clamp(self.floor + rem * 1.4, self.floor, self.drive_speed), 0, self.pid.step(err, self.dt))
            yield
        if mid and begin - self._travel > 40:
            self.trim["back"] = clamp(0.5 * self.trim["back"] + 0.5 * self.pid.i, -24, 24)
        yield from self._halt(0.3)
        if abs(self._offset) > 6:                                  # it went around something: slide back to the line
            yield from self._slide(clamp(-self._offset, -75, 75))
        self._offset, self.out_cm = 0.0, 0.0
        self.away, self.at_key = False, None
        if key and key in self.map:
            self.heading, self.oriented = self.map[key], True
        self._still_since = self.now

    # ------------------------------------------------------------ complete trips
    def _trip(self, mid):
        key, name = self.markers[mid]["key"], self.markers[mid]["name"]
        if self.away and self.at_key == key:
            s = yield from self._look(mid, 1.0)
            if s and s[0] < self.stop_cm + 25:                     # already there
                return self._arrive(mid)
        if self.away and not (self._track(mid, 0.8) and not self.at_key):     # sees it already: no need to go home first
            yield from self._home()
        self.location = f"On the way to {name}"
        for attempt in range(3):
            s = yield from self._find(mid)
            if not s:
                break
            if not self.away:                                       # first sight, still on the center point
                self._note(key, s)
                self.away, self.at_key, self.out_dir, self.out_cm, self._offset = True, key, self.map[key], 0.0, 0.0
            ok = yield from self._drive(mid, s)
            if ok:
                return self._arrive(mid)
        self.status = f"Lost {name} - going back to the center"
        if self.away:
            yield from self._home()
        self._give_up(name)

    def _note(self, key, s):
        """Remember where this marker is, seen from the middle."""
        old = self.map.get(key)
        self.map[key] = wrap(self.heading + s[1])
        if old is not None and abs(wrap(old - self.map[key])) > 40 and not self.oriented:
            self.map = {key: self.map[key]}                        # the room was rearranged
        self.oriented = True
        old_d = self.home_dist.get(key)                            # the first trip from the exact middle sets the anchor,
        if old_d is None or key in self._remeasure or abs(old_d - s[0]) > 45:      # so small errors can't add up over the day
            self.home_dist[key] = s[0]
            self._remeasure.discard(key)
        self._learned()

    def _any(self):
        """Test button: go to whatever marker you see first."""
        self.goal_name, self.status = "search", "Looking for any marker"
        for step in range(2 * self.search_steps + 1):
            t0, end = self.now, self.now + 1.6
            while self.now < end:
                near = [(q[-1][1], mid) for mid, q in self._sights.items()
                        if q and q[-1][0] >= t0 - (0.6 if step == 0 else 0) and self.markers[mid]["key"] != "follow"]
                if near:
                    mid = min(near)[1]
                    self.target_id = mid
                    self.status = f"Going to {self.markers[mid]['name']} (marker {mid})"
                    yield from self._trip(mid)
                    return
                if sum(1 for t in self._shots if t >= t0) >= 2:
                    break
                yield
            yield from self._turn(self.step_deg)
        self._end("idle", "No marker in sight")

    def _arrive(self, mid):
        m = self.markers[mid]
        self._end("idle", f"Arrived at {m['name']} ✓")
        self.away, self.at_key = True, m["key"]
        self.location = f"At {m['name']}"
        self._event("arrived", f"✅ Robot arrived at {m['name']}", target=m["key"])

    def _give_up(self, name):
        self._end("idle", f"Could not find {name} - waiting at the center")
        self.location = "At the center (reception)"
        self._event("lost", f"⚠️ Robot could not find {name}", target=next((m["key"] for m in self.markers.values() if m["name"] == name), ""))

    def _trip_home(self):
        yield from self._home()
        mid = self.id_for("reception")
        if mid and "reception" in self.map and self.oriented:      # a marker at the door (optional): look at the guests
            yield from self._turn(self.map["reception"] - self.heading)
        else:
            yield from self._wait(0.05)
        self._end("idle", "At the center (reception) ✓ - waiting for guests")
        self.location = "At the center (reception)"
        self._event("arrived", "✅ Robot is back at the center (reception)", target="reception")

    def _scan(self):
        """Turn around once, note where every marker is, and close the circle: when the first marker comes back,
        exactly 360 degrees are done - that also tells how far one step really turns."""
        yield from self._home()
        self._scanning, self.oriented = True, False
        total, seen, close = 0.0, {}, None                         # seen: marker -> [(turned so far, angle in the picture)]
        try:
            for self._steps in range(2 * self.search_steps):
                self.status = f"Learning the room: {len(seen)} found"
                t0, end = self.now, self.now + 2.0
                while self.now < end and sum(1 for t in self._shots if t >= t0) < 3:
                    yield
                for mid in self.markers:
                    if self.markers[mid]["key"] == "follow":
                        continue
                    got = sorted(x[2] for x in self._sights.get(mid, ()) if x[0] > t0)
                    if got:
                        seen.setdefault(mid, []).append((total, got[len(got) // 2]))
                        first = seen[mid][0]
                        away = len(seen[mid]) < 2 or total - seen[mid][-2][0] > self.step_deg * 1.5
                        if total - first[0] > 120 and away:
                            close = (360.0 - (got[len(got) // 2] - first[1])) / (total - first[0])
                if close or total >= 700:
                    break
                yield from self._turn(self.step_deg)
                total += self.step_deg
        finally:
            self._scanning = False
        k = close if close and 0.4 < close < 2.5 else 1.0
        if k != 1.0:
            for _ in range(4):
                self._learn_turn(self._turn_secs, self.step_deg * k)
        self.map = {}
        for mid, xs in seen.items():
            t, a = min(xs, key=lambda x: abs(x[1]))                # the picture where it was closest to the middle
            self.map[self.markers[mid]["key"]] = wrap(t * k + a)
        self.heading, self.oriented = wrap(total * k), bool(self.map)
        found = [self.markers[mid]["name"] for mid in seen]
        self._end("idle", "Learned the room: " + (", ".join(found) or "no markers seen"))
        self._learned()
        self._still_since = self.now
        self._event("center", f"🧭 {self.status}")

    def _follow(self, mid):
        """Walk behind the waiter's marker and stop FOLLOW_DISTANCE_CM behind it.
        It never drives backwards: when the waiter is close it stands still and only looks at them."""
        self.pid.reset()
        side, lost, going, tries = 1, self.now, False, 0
        while True:
            yield from self._link()
            tr = self._track(mid, 0.9 + self._gap())
            if tr is None:                                         # out of the picture: turn after them, then the other side
                going = False
                self._phase = "look"
                self.status = "Following: waiter's marker not in view"
                self._v(0, 0, 0)
                if self.now - lost > 0.8 and tries < 8:
                    turn = (30, 30, 30, -120, -30, -30, 60, 180)[tries] * side
                    tries += 1
                    yield from self._turn(turn, watch=mid)
                    yield from self._look(mid, 1.2)
                self._ask()
                yield
                continue
            d, a, _ = tr
            lost, tries, side = self.now, 0, 1 if a >= 0 else -1
            gap = d - self.follow_cm
            going = gap > (3 if going else 12)
            near = self._near(4)
            self.blocked = near and gap > 30
            self._phase = "follow"
            self.status = f"Following the waiter: {d:.0f} cm, {a:+.0f}°"
            smooth = self.smooth
            limit = (38 if going else 14) if smooth else 13
            if abs(a) > limit:                                     # beside it: turn to them first
                yield from self._turn(a * 0.85)
                yield from self._look(mid, 0.8)
                self.pid.reset()
                continue
            if not going or near:
                self._v(0, 0, 0)
                self._ask()
                self.pid.reset()
                yield
                continue
            top = clamp(self.drive_speed + (gap - 50) * 0.8, self.drive_speed, 235)       # far behind: hurry up
            self._v(clamp(self.floor + gap * 1.5, self.floor, top), 0, self.pid.step(a, self.dt))
            yield

    # ------------------------------------------------------------ the clock
    def _ticker(self):
        last = time.time()
        while True:
            time.sleep(0.05)
            now = time.time()
            with self._lock:
                self.dt, last = min(0.2, now - last), now
                self.now = now
                try:
                    self._model()
                    if self._job is not None:
                        try:
                            next(self._job)
                        except StopIteration:
                            if self._job is not None and self.mode in ("goto", "test"):
                                self._end("idle", self.status)
                    elif self.mode == "manual" and self._hold_until:
                        if now > self._hold_until:                 # pad released / page gone -> stop
                            self._hold_until = 0
                            self.mode, self.status = "idle", "Idle - waiting for a command"
                            self._send("stop", force=True)
                        else:
                            self._send(self.command, speed=self._hold_speed)
                    if self._job is not None and any(self._vec):
                        self._push_vec()                           # repeat: the car stops if it hears nothing for 0.45 s
                except Exception as e:                             # never let the driving thread die
                    print("  [robot] tick error:", repr(e))
                    self._end("idle", "Stopped (internal error)")

    def _model(self):
        """Dead reckoning between two pictures."""
        x, y, r = self._vec
        if self.robot_url and self.last_ok and self.now - self.last_ok > 0.5:
            x = r = 0                                              # no answer from the car: it has stopped by itself
        if x:
            self._travel += self.cm_s * max(0.0, abs(x) - self.dead) / max(20.0, self.drive_speed - self.dead) * (1 if x > 0 else -1) * self.dt
        if r and x and self._phase != "turn":
            self.heading = wrap(self.heading + self.turn_dps * r / max(20.0, self.search_speed - self.dead) * self.dt * 0.9)
        self._trail.append((self.now, self.heading, self._travel))

    # ------------------------------------------------------------ talking to the ESP32
    def _v(self, x, y, r):
        """Smooth drive command. Sent again on every tick while it is not zero."""
        vec = (int(self._brakes(x)), int(y), int(r))
        if vec == (0, 0, 0) and self._vec == (0, 0, 0):
            return
        changed = vec != self._vec
        self._vec = vec
        self.command = "stop" if vec == (0, 0, 0) else "forward" if x > 0 else "back" if x < 0 else \
            ("strafe_right" if y > 0 else "strafe_left") if y else ("right" if r > 0 else "left")
        if changed:
            self._push_vec()

    def _push_vec(self):
        x, y, r = self._vec
        if self.udp_port:
            self._put(("udp", f"V {x} {y} {r}" if any(self._vec) else "S"))
        elif (x, y, r) == (0, 0, 0):
            self._send("stop", force=True)
        elif self.smooth:                                          # same smooth driving, by HTTP
            if time.time() - self._last_sent > 0.1:
                self._put(("vec", f"&X={x}&Y={y}&R={r}"))
        else:                                                      # old firmware: one simple move at a time
            sp = max(abs(x), abs(y), abs(r))
            cmd = "forward" if x > 0 else "back" if x < 0 else self.command
            old, old_sp = self._sent                               # a NEW move goes out at once, always. (v19 dropped it when it
            new = cmd != old or abs(sp - old_sp) > 18              # came right after a stop: the robot saw the marker and stood still)
            if new or time.time() - self._last_sent > 0.35:
                self._send(cmd, speed=sp, force=True, keep=True)

    def _ask(self):
        """Keep the distance readings coming while standing still."""
        if self.udp_port and self.now - self._last_sent > 0.09:
            self._put(("udp", "S"))

    def _put(self, item):
        self._last_sent = time.time()
        try:
            self._q.get_nowait()                                   # keep only the newest command
        except queue.Empty:
            pass
        try:
            self._q.put_nowait(item)
        except queue.Full:
            pass

    def _send(self, cmd, speed=None, force=False, keep=False):
        now = time.time()
        if not force and cmd == self.command and now - self._last_sent < 0.8:
            return
        if cmd not in ("light_on", "light_off"):
            self.command = cmd
            if not keep:
                self._vec = (0, 0, 0)
        speed = self.speed.get(cmd, 0) if speed is None else speed
        self._sent = (cmd, speed)
        self._put((cmd, speed))

    MECANUM = {"forward": "F", "back": "B", "left": "CCW", "right": "CW", "stop": "S",
               "strafe_left": "L", "strafe_right": "R", "patrol": "A", "horn": "H",
               "fwd_left": "FL", "fwd_right": "FR", "back_left": "BL", "back_right": "BR",
               "turn_ccw": "CCW", "turn_cw": "CW", "light_on": "LT&On=1", "light_off": "LT&On=0"}
    # the 10 mecanum moves of the dashboard (same letters as the ESP32 / the team's app)
    PAD = {"F": "forward", "B": "back", "L": "strafe_left", "R": "strafe_right",
           "FL": "fwd_left", "FR": "fwd_right", "BL": "back_left", "BR": "back_right",
           "CW": "turn_cw", "CCW": "turn_ccw"}
    SIMPLE = {"strafe_left": "left", "strafe_right": "right", "fwd_left": "left", "fwd_right": "right",
              "back_left": "back", "back_right": "back", "turn_ccw": "left", "turn_cw": "right"}

    def _url(self, cmd, sp):
        if self.protocol == "mecanum":
            code = self.MECANUM.get(cmd, "S")
            url = f"{self.robot_url}/?State={code}"
            if code[:2] not in ("S", "A", "H", "LT"):
                url += f"&Speed={max(80, min(255, int(sp or 0) or 170))}&W=1"
            return url
        cmd = self.SIMPLE.get(cmd, cmd)
        return f"{self.robot_url}/move?dir={cmd}&speed={sp}"

    def _host(self):
        return re.sub(r"^https?://", "", self.robot_url).split("/")[0].split(":")[0]

    def _sender(self):
        ip = {"url": None, "ip": None}
        while True:
            cmd, sp = self._q.get()
            if not self.robot_url:
                self.link_ok = None                                # simulation: nothing to send
                continue
            try:
                if cmd == "udp":
                    if ip["url"] != self.robot_url:
                        ip = {"url": self.robot_url, "ip": socket.gethostbyname(self._host())}
                    self._sock.sendto(sp.encode(), (ip["ip"], self.udp_port))
                    try:
                        data = self._sock.recv(64).split()
                        while True:                                # drop old answers
                            self._sock.settimeout(0)
                            try:
                                data = self._sock.recv(64).split()
                            except OSError:
                                break
                    finally:
                        self._sock.settimeout(0.12)
                    if data and data[0] == b"D":
                        self.obstacle_cm = int(data[1])
                        self._echo.append((time.time(), self.obstacle_cm))
                        self.link_ok, self.link_error, self.last_ok = True, "", time.time()
                        self._udp_miss = 0
                else:
                    url = f"{self.robot_url}/?State=V{sp}" if cmd == "vec" else self._url(cmd, sp)
                    with urllib.request.urlopen(url, timeout=1.5) as r:
                        r.read()
                    self.link_ok, self.link_error, self.last_ok = True, "", time.time()
            except Exception as e:
                if cmd == "udp":
                    self._udp_miss += 1
                    if self._udp_miss >= 6:
                        self._udp_miss = 0
                        try:                                       # HTTP answers but UDP doesn't -> use HTTP for a while
                            urllib.request.urlopen(f"{self.robot_url}/status", timeout=0.8).read()
                            self._udp_off_until, self.udp_port = time.time() + 30, 0
                            continue
                        except Exception:
                            pass
                if cmd != "udp" or time.time() - self.last_ok > 1.5:
                    self.link_ok, self.link_error = False, str(e)[:120]
                    ip["url"] = None

    def _status_loop(self):
        """Distance sensor and health of the car, once per second."""
        fails = 0
        while True:
            try:
                with urllib.request.urlopen(f"{self.robot_url}/status", timeout=1.5) as r:
                    st = json.loads(r.read())
                if st.get("up", 0) + 2 < self.car.get("up", 0):
                    why = {"power": "البطارية أو المخفض: هبط الجهد", "crash": "خطأ بالبرنامج", "on": "انقطعت الكهربا عنها",
                           "self": "كانت عم تصلّح الواي فاي"}.get(st.get("rst"), "سبب غير معروف")
                    self._event("notice", f"🔌 السيارة أعادت تشغيل حالها ({why})")
                self.car = st
                self.udp_port = int(st.get("udp", 0) or 0) if time.time() > self._udp_off_until else 0
                if not st.get("udp") and not self._told_old:
                    self._told_old = True
                    self._event("notice", "⚠️ السيارة لسا عليها كود قديم: ارفعوا firmware/OPALS/OPALS.ino لحتى تمشي أنعم وتتجاوز العوائق")
                if st.get("udp") and int(st.get("ver", 0) or 0) < 20 and not self._told_old:
                    self._told_old = True
                    self._event("notice", "⚠️ ارفعوا كود السيارة الجديد OPALS.ino (v20): بيوقف قبل العائق بـ 10 سم وبيفرمل أسرع")
                if (time.time() - self._last_sent > 0.5 or not self.udp_port) and st.get("dist") is not None:
                    self.obstacle_cm = st["dist"]
                    if not self.udp_port:
                        self._echo.append((time.time(), int(st["dist"])))
                self.robot_action = st.get("action")
                self.link_ok, self.link_error, fails = True, "", 0
                self.last_ok = time.time()
            except Exception as e:
                fails += 1
                if time.time() - self.last_ok > 4:
                    self.obstacle_cm = None
                    self.link_ok, self.link_error = False, str(e)[:120]
            driving = any(self._vec) or self.mode in ("goto", "follow")
            time.sleep(0.4 if fails else 0.1 if driving and not self.udp_port else 1)     # no fast line: ask often while driving

    def _event(self, kind, text, **data):
        if self.on_event:
            ev = dict(data, kind=kind, text=text, status=self.status)
            self._events.put(lambda: self.on_event(ev))

    def _event_loop(self):
        """Events go out from their own thread, so the driving never waits for the voice (and they can't lock each other)."""
        while True:
            fn = self._events.get()
            try:
                fn()
            except Exception as e:
                print("  [robot] event error:", repr(e))

    def info(self):
        with self._lock:
            return {
                "mode": self.mode,
                "target": self.markers[self.target_id]["key"] if self.target_id else None,
                "status": self.status,
                "command": self.command,
                "visible": [{k: v for k, v in m.items() if k != "pts"} for m in self.visible],
                "robot_url": self.robot_url or None,
                "protocol": self.protocol,
                "obstacle_cm": self.obstacle_cm,
                "link_ok": self.link_ok,
                "link_error": self.link_error,
                "car": self.car,
                "smooth": self.smooth,
                "blocked": self.blocked,
                "avoiding": self.avoiding,
                "doing": self.goal_name if self.mode in ("goto", "follow") else "idle",
                "pose": {"heading": round(self.heading), "oriented": self.oriented, "out_cm": round(self.out_cm),
                         "out_dir": round(self.out_dir), "map": {k: round(v) for k, v in self.map.items()},
                         "dist": {k: round(v) for k, v in self.home_dist.items()}, "stop_cm": self.stop_cm},
                "targets": [{"id": mid, "key": m["key"], "name": m["name"]} for mid, m in self.markers.items()],
                "location": self.location,
                "markers": [{"id": mid, "key": m["key"], "name": m["name"],
                             "visible": any(v["id"] == mid for v in self.visible),
                             "ago_s": round(time.time() - self.seen[mid]["at"], 1) if mid in self.seen else None,
                             "distance_cm": self.seen.get(mid, {}).get("distance_cm"),
                             "angle_deg": self.seen.get(mid, {}).get("angle_deg"),
                             "count": self.seen.get(mid, {}).get("count", 0)}
                            for mid, m in self.markers.items()],
                "unknown_ids": sorted({v["id"] for v in self.visible if v["id"] not in self.markers}),
                "phase": self._phase if self.mode in ("goto", "follow") else None,
                "search": {"step": self._steps + 1, "of": self.search_steps, "circle": self._rounds + 1,
                           "circles": self.search_rounds} if self.mode == "goto" else None,
                "away": self.away,
                "at": self.at_key,
                "tuning": self.tuning(),
                "last_seen": dict(self.last_seen, ago_s=round(time.time() - self.last_seen["at"]))
                if self.last_seen else None,
            }
