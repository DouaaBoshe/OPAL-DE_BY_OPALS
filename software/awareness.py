"""The robot's senses: notices when it can't see, when something is in the way, or when the link is lost,
and tells the robot phone so the face, the voice and the screen lamp react.

This file only WATCHES. It never sends a drive command - robot_nav.py and the ESP32 decide every movement
(only exception: the little white light on the ESP32 board when it gets dark).

Events published to the pages:  {"type": "sense", "data": {"kind": ..., ...}}
  dark     too dark to see well      -> the phone screen becomes a lamp
  blind    still can't see anything  -> asks for a light / to clean the camera, tells the staff
  light    the light is back         -> lamp off
  blocked  something is in front while driving (stage 1, 2, 3: asks nicely, asks again, calls the staff)
  clear    the way is free again
  link     ESP32 not answering       /  link_ok  it is back
"""

import threading
import time


class Awareness:
    def __init__(self, cfg, camera, navigator, publish, notify, guard_active=lambda: False):
        self.camera, self.nav = camera, navigator
        self.publish, self.notify = publish, notify
        self.guard_active = guard_active
        self.enabled = getattr(cfg, "ROBOT_SENSES", True)
        self.dark_level = float(getattr(cfg, "DARK_LEVEL", 32))
        self.blind_level = float(getattr(cfg, "BLIND_LEVEL", 9))
        self.ask_after = float(getattr(cfg, "OBSTACLE_ASK_S", 1.0))
        self.staff_after = float(getattr(cfg, "OBSTACLE_STAFF_S", 20))
        if camera is not None:
            camera.dark_level = max(45.0, self.dark_level + 13)

        self.lamp = False
        self._dark_since = self._light_since = self._blind_since = None
        self._lamp_at = 0.0
        self._lamp_base = None          # brightness measured with our own lamp on
        self._told_blind = False
        self._block_since = None
        self._free_since = None
        self._stage = 0
        self._linked = False
        self._link_lost_since = None
        self._told_link = False
        if self.enabled:
            threading.Thread(target=self._loop, daemon=True).start()

    def _say(self, kind, **data):
        data.update(kind=kind, quiet=bool(self.guard_active()))      # at night: lamp and face only, no talking
        print(f"  [senses] {kind} {({k: v for k, v in data.items() if k not in ('kind', 'quiet')}) or ''}")
        self.publish("sense", data)

    def _loop(self):
        while True:
            time.sleep(0.2)
            try:
                self.step(time.time())
            except Exception as e:           # a sense must never take the robot down
                print("  [senses] error:", e)
                time.sleep(1)

    def step(self, now):
        self._see(now)
        self._feel(now)
        self._link(now)

    # ------------------------------------------------------------ light
    def _see(self, now):
        cam = self.camera
        if cam is None or not cam.online or cam.light is None:
            self._dark_since = self._light_since = self._blind_since = None
            return
        level = cam.light
        if not self.lamp:
            if level < self.dark_level:
                self._dark_since = self._dark_since or now
                if now - self._dark_since > 1.2:
                    self.lamp, self._lamp_at, self._lamp_base = True, now, None
                    self._light_since = self._blind_since = None
                    self._told_blind = False
                    cam.motion_hold = now + 3
                    self.nav.light(True)
                    self._say("dark", light=round(level))
            else:
                self._dark_since = None
            return

        # our lamp is on: it brightens the picture itself, so remember that level and only switch off
        # when it gets clearly brighter than what the lamp alone gives
        if now - self._lamp_at < 2.5:
            return
        if self._lamp_base is None:
            self._lamp_base = level
        self._lamp_base = min(self._lamp_base, level)
        if level > max(self.dark_level * 1.9, self._lamp_base + 28):
            self._light_since = self._light_since or now
            if now - self._light_since > 2.0:
                self.lamp = False
                self._dark_since = self._light_since = self._blind_since = None
                cam.motion_hold = now + 3
                self.nav.light(False)
                self._say("light", light=round(level))
            return
        self._light_since = None
        flat = (cam.contrast or 0) < 4                       # covered camera: no light and nothing to see
        if (level < self.blind_level or (flat and level < self.dark_level)) and not cam.markers:
            self._blind_since = self._blind_since or now
            if now - self._blind_since > 4 and not self._told_blind:
                self._told_blind = True
                self._say("blind", light=round(level))
                self.notify("💡 The robot can't see: it is too dark or something covers the phone camera")
        else:
            self._blind_since = None
            if level > self.blind_level * 1.6:
                self._told_blind = False

    # ------------------------------------------------------------ obstacle in front while driving
    def _blocked(self):
        return bool(self.nav.blocked)                        # robot_nav.py knows it: standing behind something

    def _feel(self, now):
        nav = self.nav
        if self._blocked():
            self._free_since = None
            self._block_since = self._block_since or now
            waited = now - self._block_since
            want = 3 if waited > self.staff_after else 2 if waited > 9 else 1 if waited > self.ask_after else 0
            if want > self._stage:
                self._stage = want
                self._say("blocked", stage=want, cm=nav.obstacle_cm, waited=round(waited))
                if want == 3:
                    self.notify("🚧 The robot is stuck behind an obstacle - please clear the way")
            return
        if self._block_since is None:
            return
        self._free_since = self._free_since or now
        if now - self._free_since < 0.7:
            return
        stage, self._stage = self._stage, 0
        self._block_since = self._free_since = None
        if stage:
            self._say("clear", going=nav.mode in ("goto", "follow"), stage=stage)

    # ------------------------------------------------------------ link to the ESP32
    def _link(self, now):
        nav = self.nav
        if not nav.robot_url:
            return
        if nav.link_ok:
            self._linked, self._link_lost_since = True, None
            if self._told_link:
                self._told_link = False
                self._say("link_ok")
        elif self._linked and nav.link_ok is False:
            self._link_lost_since = self._link_lost_since or now
            if now - self._link_lost_since > 4 and not self._told_link:
                self._told_link = True
                self._say("link", moving=nav.mode != "idle")
                self.notify("📡 The robot's wheels don't answer (ESP32 Wi-Fi or power)")

    def info(self):
        return {"lamp": self.lamp, "blocked": self._stage > 0, "enabled": self.enabled}
