"""Night guard mode.

After closing time (CLOSE_TIME) until opening time (OPEN_TIME) the robot guards the restaurant:
the camera watches for people (and movement), every alert is saved with a photo and sent to the
Admin dashboard straight away (red banner + alarm sound).

Mode (Admin → Night guard):  auto = by the opening hours,  on = always guarding,  off = never.
"""

import threading
import time


class Guard:
    def __init__(self, cfg, is_open, load_settings, save_settings, publish, db_exec, db_query, camera):
        self.cfg = cfg
        self.is_open = is_open
        self.load_settings = load_settings
        self.save_settings = save_settings
        self.publish = publish
        self.x = db_exec
        self.q = db_query
        self.camera = camera
        self.every = getattr(cfg, "GUARD_ALERT_EVERY_S", 20)
        self.mode = self.load_settings().get("guard_mode") or getattr(cfg, "GUARD_MODE", "auto")
        self._last = {}
        self._was_active = None
        threading.Thread(target=self._watch, daemon=True).start()

    @property
    def active(self):
        return self.mode == "on" or (self.mode == "auto" and not self.is_open())

    def set_mode(self, mode):
        if mode not in ("auto", "on", "off"):
            raise ValueError("mode must be auto, on or off")
        self.mode = mode
        s = self.load_settings()
        s["guard_mode"] = mode
        self.save_settings(s)
        self._check()

    # ------------------------------------------------------------ alerts
    def person_seen(self, people, snapshot):
        if self.active:
            self.alert("person", f"🚨 {people} person{'s' if people > 1 else ''} detected", snapshot)
            return True
        return False

    def motion_seen(self, amount):
        if self.active:
            self.alert("motion", f"⚠️ Movement detected ({amount:.0%} of the picture)",
                       None, snapshot_fn=lambda: self.camera.save_snapshot("guard"))

    def alert(self, kind, text, snapshot, snapshot_fn=None):
        now = time.time()
        if now - self._last.get(kind, 0) < self.every:
            return
        self._last[kind] = now
        if snapshot is None and snapshot_fn:
            snapshot = snapshot_fn()
        ts = time.strftime("%Y-%m-%dT%H:%M:%S")
        aid = self.x("INSERT INTO alerts (at, kind, text, snapshot, seen) VALUES (?,?,?,?,0)",
                     (ts, kind, text, snapshot))
        row = self.q("SELECT * FROM alerts WHERE id=?", (aid,), one=True)
        print(f"  [guard] {text} {'(photo: ' + snapshot + ')' if snapshot else ''}")
        self.publish("guard_alert", row)

    # ------------------------------------------------------------ on / off by the clock
    def _check(self):
        active = self.active
        if self.camera:
            self.camera.motion_enabled = active
        if active != self._was_active:
            self._was_active = active
            print(f"  [guard] night guard {'ON - watching the restaurant' if active else 'OFF'}")
            self.publish("guard_state", self.info())

    def _watch(self):
        while True:
            self._check()
            time.sleep(10)

    def info(self):
        return {
            "mode": self.mode,
            "active": self.active,
            "open_time": getattr(self.cfg, "OPEN_TIME", "10:00"),
            "close_time": getattr(self.cfg, "CLOSE_TIME", "00:00"),
            "unseen": (self.q("SELECT COUNT(*) AS n FROM alerts WHERE seen=0", one=True) or {}).get("n", 0),
        }
