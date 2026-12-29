"""Robot camera: live view, recording, ArUco markers and people counting.

Three background threads so nothing ever waits on anything else:
  reader     - pulls frames from the camera and keeps ONLY the newest one (no lag)
  processor  - markers (robot navigation), recording, live picture for the dashboard
  people     - people counting (slow), runs on the newest frame when it is free

Works with the Android "IP Webcam" app (http://<ip>:8080/video), any MJPEG/HTTP
camera, ESP32-CAM, RTSP cameras, a laptop webcam ("0") or a video file.
"""

import math
import os
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime

try:
    import cv2
    import numpy as np
except ImportError:  # the app still runs without a camera
    cv2 = None
    np = None

MAX_WIDTH = 960  # bigger frames are scaled down: faster markers, smaller recordings


def normalize_url(url):
    """'10.1.2.3:8080' -> 'http://10.1.2.3:8080/video' (IP Webcam).
    The laptop webcam ("0", "1"...) is disabled on purpose: only the robot's phone camera is used."""
    url = str(url or "").strip()
    if url.isdigit():
        return ""
    if url.lower() in ("browser", "phone", "robot phone"):
        return "browser"
    if not url or os.path.isfile(url):
        return url
    if "://" not in url:
        url = "http://" + url
    if url.startswith("http"):
        rest = url.split("://", 1)[1]
        if "/" not in rest or rest.endswith("/") and rest.count("/") == 1:
            url = url.rstrip("/") + "/video"
    return url


class Camera:
    def __init__(self, source, snapshot_dir, record_dir, record=True,
                 segment_minutes=10, detect=True, on_visit=None,
                 marker_sizes=None, on_markers=None, hfov_deg=70,
                 rotate=0, mirrored=False):
        self.source = normalize_url(source)
        self.snapshot_dir = snapshot_dir
        self.record_dir = record_dir
        self.record = record
        self.segment_seconds = max(1, segment_minutes) * 60
        self.on_visit = on_visit
        self.on_markers = on_markers
        self.marker_sizes = marker_sizes or {}
        self.hfov = float(hfov_deg)
        self.rotate = int(rotate) % 360
        self.mirrored = bool(mirrored)

        self.status = "Starting..."
        self.people_now = 0
        self.recording_file = None
        self.markers = []
        self.fps = 0.0
        self.resolution = None
        self.delay = None            # age of the pictures in seconds (Admin shows it)
        self.motion_enabled = False  # switched on by the night guard
        self.on_motion = None
        self.motion_threshold = 0.02
        self._motion_prev = None
        self._motion_t = 0.0
        self.motion_hold = 0.0       # the robot switched its own lamp: ignore that change of light

        # light sense: how bright is what the robot sees (read by awareness.py)
        self.light = None            # 0 = black .. 255 = white (smoothed)
        self.contrast = None
        self.dark_level = 45         # below this the marker reader also tries a brightened picture
        self._light_t = 0.0
        self._dark_seen = {}         # marker id -> (time, cx, cy) seen in a brightened picture
        self.dark_reads = 0

        self._lock = threading.Lock()
        self._gen = 0                  # bumps when the source changes -> reader reconnects
        self._raw = None               # newest frame from the reader: ndarray or jpeg bytes
        self._raw_seq = 0
        self._raw_time = 0.0
        self._raw_shot = None          # when the picture was really taken (from the phone's clock)
        self._clock = deque(maxlen=60) # laptop clock minus phone clock, the smallest one = the fastest delivery
        self._frame = None             # newest processed frame
        self._frame_seq = 0
        self._jpeg = None
        self._prev_count = 0
        self._history = deque()

        os.makedirs(snapshot_dir, exist_ok=True)
        os.makedirs(record_dir, exist_ok=True)

        self.detect = False
        self.aruco = False
        if cv2 is None:
            self.status = "OpenCV not installed (pip install opencv-python)"
            return
        if detect:
            try:
                self._hog = cv2.HOGDescriptor()
                getter = getattr(cv2, "HOGDescriptor_getDefaultPeopleDetector", None) \
                    or cv2.HOGDescriptor.getDefaultPeopleDetector
                self._hog.setSVMDetector(getter())
                self.detect = True
            except Exception as e:
                print("People detection unavailable:", e)
        self.aruco = self._init_aruco()

        threading.Thread(target=self._reader, daemon=True).start()
        threading.Thread(target=self._processor, daemon=True).start()
        if self.detect:
            threading.Thread(target=self._people_loop, daemon=True).start()

    # ------------------------------------------------------------ public
    @property
    def online(self):
        return self._raw_time > 0 and time.time() - self._raw_time < 4

    def set_source(self, url):
        self.source = normalize_url(url)
        with self._lock:
            self._gen += 1
            self._raw = None
            self._raw_time = 0.0
            self._jpeg = None
        self.status = f"Connecting to {self.source} ..." if self.source else "No camera configured"

    def push_external(self, jpeg_bytes, phone_ms=None):
        """A frame sent by the robot phone's browser (front camera). phone_ms = the phone's clock when it took it.
        The two clocks don't have to agree: the quickest delivery of the last minute shows the difference."""
        if self.source != "browser" or not jpeg_bytes:
            return False
        shot = None
        if phone_ms:
            now = time.time()
            diff = now - phone_ms / 1000.0
            if self._clock and abs(diff - min(self._clock)) > 5:
                self._clock.clear()                       # page reloaded / the phone's clock was changed
            self._clock.append(diff)
            shot = phone_ms / 1000.0 + min(self._clock) - 0.09      # + camera chip and the quickest way over Wi-Fi
            if now - shot > 2.5:
                return True                               # hopelessly old: driving after it would be wrong
        self._push(jpeg_bytes, shot)
        return True

    def get_jpeg(self):
        with self._lock:
            return self._jpeg if self.online else None

    def save_snapshot(self, prefix):
        if cv2 is None:
            return None
        with self._lock:
            frame = None if self._frame is None or not self.online else self._frame.copy()
        if frame is None:
            return None
        name = f"{prefix}_{datetime.now():%Y%m%d_%H%M%S_%f}.jpg"
        cv2.imwrite(os.path.join(self.snapshot_dir, name), frame)
        return name

    def info(self):
        return {
            "online": self.online,
            "status": "Live" if self.online else self.status,
            "people_now": self.people_now,
            "recording": bool(self.online and self.record),
            "recording_file": self.recording_file,
            "detecting": self.detect,
            "aruco": self.aruco,
            "fps": round(self.fps, 1),
            "resolution": self.resolution,
            "delay_s": self.delay,
            "light": None if self.light is None or not self.online else round(self.light),
            "source": self.source,
        }

    # ------------------------------------------------------------ reader thread
    def _push(self, data, shot=None):
        with self._lock:
            self._raw = data
            self._raw_shot = shot
            self._raw_seq += 1
            self._raw_time = time.time()

    def _reader(self):
        while True:
            gen = self._gen
            src = self.source
            if not src:
                self.status = ("No camera set. Laptop camera is disabled - enter the IP Webcam address "
                               "(Admin → Robot camera → Change) or run test_ipwebcam.bat")
                time.sleep(1)
                continue
            if src == "browser":
                if not self.online:
                    self.status = ("Waiting for the robot phone: open /customer on it and tap "
                                   "«▶ Start robot» (camera + microphone)")
                time.sleep(0.5)
                continue
            try:
                if src.startswith("http"):
                    try:
                        self._read_http(src, gen)
                    except urllib.error.HTTPError:
                        if not src.endswith("/video"):
                            raise
                        shot = src[:-len("/video")] + "/shot.jpg"     # older IP Webcam / other apps
                        self.status = f"/video not available - trying {shot}"
                        self._read_http(shot, gen)
                else:
                    self._read_opencv(src, gen)
                if gen == self._gen:
                    self.status = f"Camera stopped sending pictures ({src}) - reconnecting..."
            except Exception as e:
                if gen == self._gen:
                    self.status = f"Cannot reach camera {src}: {str(e)[:90]} - retrying..."
            if gen == self._gen:
                time.sleep(2)

    def _read_http(self, url, gen):
        """MJPEG stream reader (IP Webcam /video). Always keeps the newest JPEG only."""
        self.status = f"Connecting to {url} ..."
        req = urllib.request.Request(url, headers={"User-Agent": "SmartRestaurant/1.0"})
        with urllib.request.urlopen(req, timeout=6) as r:
            ctype = r.headers.get("Content-Type", "")
            if "multipart" not in ctype:          # a single picture (e.g. /shot.jpg): poll it
                self._push(r.read())
                while gen == self._gen:
                    with urllib.request.urlopen(req, timeout=6) as r2:
                        self._push(r2.read())
                    time.sleep(0.08)
                return
            read = getattr(r, "read1", r.read)
            buf = b""
            while gen == self._gen:
                chunk = read(65536)
                if not chunk:
                    return
                buf += chunk
                while True:
                    a = buf.find(b"\xff\xd8")
                    if a < 0:
                        buf = buf[-2:]
                        break
                    b = buf.find(b"\xff\xd9", a + 2)
                    if b < 0:
                        buf = buf[a:]
                        break
                    self._push(buf[a:b + 2])
                    buf = buf[b + 2:]
                if len(buf) > 4_000_000:
                    buf = b""

    def _read_opencv(self, src, gen):
        is_file = os.path.isfile(src)
        cap = cv2.VideoCapture(src)          # RTSP camera or a video file (never the laptop webcam)
        if not cap.isOpened():
            raise RuntimeError("could not open")
        delay = 1.0 / (cap.get(cv2.CAP_PROP_FPS) or 15) if is_file else 0
        failures = 0
        try:
            while gen == self._gen:
                if delay:
                    time.sleep(delay)
                ok, frame = cap.read()
                if not ok and is_file:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    ok, frame = cap.read()
                if not ok:
                    failures += 1
                    if failures > 40:
                        return
                    time.sleep(0.05)
                    continue
                failures = 0
                self._push(frame)
        finally:
            cap.release()

    # ------------------------------------------------------------ processor thread
    def _processor(self):
        last_seq = 0
        writer = None
        writer_gen = -1
        writer_size = None
        segment_start = 0.0
        frames, fps_t0 = 0, time.time()
        while True:
            with self._lock:
                seq, raw, shot = self._raw_seq, self._raw, self._raw_shot
            if seq == last_seq or raw is None:
                if writer is not None and not self.online:
                    writer.release()
                    writer = None
                    self.markers = []
                    if self.on_markers:
                        self.on_markers([], time.time())
                time.sleep(0.005)
                continue
            last_seq = seq

            frame = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR) if isinstance(raw, bytes) else raw
            if frame is None:
                continue
            frame = self._orient(frame)
            h, w = frame.shape[:2]
            if w > MAX_WIDTH:
                frame = cv2.resize(frame, (MAX_WIDTH, int(h * MAX_WIDTH / w)))
                h, w = frame.shape[:2]
            self.resolution = f"{w}x{h}"
            now = time.time()

            frames += 1
            if now - fps_t0 >= 2:
                self.fps = frames / (now - fps_t0)
                frames, fps_t0 = 0, now

            if now - self._light_t > 0.25:
                self._light_t = now
                self._measure_light(frame)

            if self.motion_enabled and self.on_motion and now - self._motion_t > 0.5:
                self._motion_t = now
                self._check_motion(frame)

            if self.aruco:
                try:
                    self.markers = self._find_markers(frame)
                except Exception as e:
                    print("Marker detection error:", e)
                    self.markers = []
                if self.on_markers:
                    self.on_markers(self.markers, now, shot)
                    self.delay = round(now - shot, 2) if shot else None

            stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            cv2.rectangle(frame, (6, h - 32), (226, h - 6), (0, 0, 0), -1)
            cv2.putText(frame, stamp, (12, h - 13), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)

            if self.record:
                if writer is not None and (now - segment_start > self.segment_seconds or writer_gen != self._gen
                                           or writer_size != (w, h)):
                    writer.release()
                    writer = None
                if writer is None:
                    name = f"rec_{datetime.now():%Y%m%d_%H%M%S}.mp4"
                    rec_fps = max(5.0, min(30.0, self.fps or 12.0))
                    writer = cv2.VideoWriter(os.path.join(self.record_dir, name),
                                             cv2.VideoWriter_fourcc(*"mp4v"), rec_fps, (w, h))
                    writer_gen, writer_size, segment_start = self._gen, (w, h), now
                    self.recording_file = name
                writer.write(frame)

            view = self._brighten(frame) if self.is_dark else frame.copy()
            if self.markers:
                self._draw_markers(view, self.markers)
            ok, buf = cv2.imencode(".jpg", view, [cv2.IMWRITE_JPEG_QUALITY, 70])
            with self._lock:
                self._frame = frame
                self._frame_seq += 1
                if ok:
                    self._jpeg = buf.tobytes()

    def _orient(self, frame):
        if self.rotate == 90:
            frame = cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
        elif self.rotate == 180:
            frame = cv2.rotate(frame, cv2.ROTATE_180)
        elif self.rotate == 270:
            frame = cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
        if self.mirrored:
            frame = cv2.flip(frame, 1)
        return frame

    # ------------------------------------------------------------ ArUco
    def _init_aruco(self):
        try:
            dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
            if hasattr(cv2.aruco, "ArucoDetector"):          # OpenCV 4.7+
                params = cv2.aruco.DetectorParameters()
                # read small / far / tilted markers and markers in dim light more reliably
                params.adaptiveThreshWinSizeMin = 3
                params.adaptiveThreshWinSizeMax = 33
                params.adaptiveThreshWinSizeStep = 6
                params.minMarkerPerimeterRate = 0.02
                params.polygonalApproxAccuracyRate = 0.05
                params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
                detector = cv2.aruco.ArucoDetector(dictionary, params)
                self._aruco_detect = detector.detectMarkers
            else:                                            # older OpenCV
                params = cv2.aruco.DetectorParameters_create()
                self._aruco_detect = lambda g: cv2.aruco.detectMarkers(g, dictionary, parameters=params)
            return True
        except Exception as e:
            print("ArUco unavailable (pip install opencv-contrib-python):", e)
            return False

    # ------------------------------------------------------------ light
    @property
    def is_dark(self):
        return self.light is not None and self.light < self.dark_level

    def _measure_light(self, frame):
        small = cv2.cvtColor(cv2.resize(frame, (64, 48), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        mean, std = float(small.mean()), float(small.std())
        self.light = mean if self.light is None else self.light * 0.6 + mean * 0.4
        self.contrast = std if self.contrast is None else self.contrast * 0.6 + std * 0.4

    def _brighten(self, img):
        """Pull the picture out of the dark (picture only - nothing here drives the robot)."""
        level = max(3.0, float(img.mean()))
        gain = min(12.0, max(1.0, 95.0 / level))
        lut = np.clip(255.0 * (np.arange(256) * gain / 255.0).clip(0, 1) ** 0.85, 0, 255).astype(np.uint8)
        return cv2.LUT(img, lut)

    def _detect_dark(self, gray):
        """Markers the normal reader misses in the dark. A brightened picture is noisy, so a marker only counts
        when it is one of OUR markers, not tiny, and seen twice in a row at the same place."""
        clean = self._brighten(cv2.GaussianBlur(gray, (0, 0), 1.2))
        now, best = time.time(), (None, None)
        corners, ids, _ = self._aruco_detect(clean)
        if ids is None:
            return best
        keep_c, keep_i, seen = [], [], {}
        for c, mid in zip(corners, ids.flatten()):
            mid, pts = int(mid), c.reshape(4, 2)
            if mid not in self.marker_sizes or cv2.contourArea(pts.astype(np.float32)) < 18 * 18:
                continue
            cx, cy = (float(v) for v in pts.mean(axis=0))
            seen[mid] = (now, cx, cy)
            old = self._dark_seen.get(mid)
            if old and now - old[0] < 0.6 and math.hypot(cx - old[1], cy - old[2]) < 0.06 * gray.shape[1]:
                keep_c.append(c)
                keep_i.append(mid)
        self._dark_seen = seen
        if not keep_i:
            return best
        self.dark_reads += 1
        return keep_c, np.array(keep_i)

    def _find_markers(self, frame):
        """[{id, distance_cm, angle_deg, cx, cy, pts}] for DICT_4X4_50 markers.
        angle < 0: marker is LEFT of the robot, > 0: RIGHT."""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        corners, ids, _ = self._aruco_detect(gray)
        h, w = gray.shape
        flipped = False
        if ids is None:
            # a front camera picture can arrive mirrored - mirrored markers can't be read, so try flipped
            corners, ids, _ = self._aruco_detect(cv2.flip(gray, 1))
            if ids is not None:
                flipped = True
                self.mirrored = not self.mirrored     # from now on every frame is un-mirrored automatically
                print(f"  [camera] picture was mirrored - fixed automatically (mirrored={self.mirrored})")
        if ids is None and self.is_dark:
            corners, ids = self._detect_dark(gray)
        focal_px = (max(w, h) / 2) / math.tan(math.radians(self.hfov) / 2)      # the wide side, also when the phone stands upright
        found = []
        if ids is None:
            return found
        for c, mid in zip(corners, ids.flatten()):
            mid = int(mid)
            pts = c.reshape(4, 2)
            side_px = max(float(np.linalg.norm(pts[k] - pts[(k + 1) % 4])) for k in range(4))
            cx, cy = (float(v) for v in pts.mean(axis=0))
            size_mm = self.marker_sizes.get(mid)
            distance = (focal_px * size_mm / side_px) / 10 if size_mm and side_px > 0 else None
            angle = math.degrees(math.atan((cx - w / 2) / focal_px))
            found.append({
                "id": mid,
                "distance_cm": round(distance, 1) if distance else None,
                "angle_deg": round(angle, 1),
                "cx": round(cx), "cy": round(cy),
                "pts": pts.astype(int).tolist(),
                "mirrored": flipped,
            })
        return found

    def _draw_markers(self, frame, markers):
        for m in markers:
            pts = np.array(m["pts"], dtype=np.int32)
            cv2.polylines(frame, [pts], True, (0, 220, 120), 3)
            label = f"ID {m['id']}"
            if m["distance_cm"]:
                label += f"  {m['distance_cm']:.0f}cm  {m['angle_deg']:+.0f}deg"
            x, y = int(pts[:, 0].min()), max(24, int(pts[:, 1].min()) - 10)
            cv2.rectangle(frame, (x - 2, y - 20), (x + 11 * len(label), y + 6), (0, 0, 0), -1)
            cv2.putText(frame, label, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 140), 2, cv2.LINE_AA)
        h, w = frame.shape[:2]
        cv2.line(frame, (w // 2, 0), (w // 2, h), (255, 255, 255), 1)

    # ------------------------------------------------------------ motion (night guard)
    def _check_motion(self, frame):
        small = cv2.GaussianBlur(cv2.cvtColor(cv2.resize(frame, (160, 120)), cv2.COLOR_BGR2GRAY), (7, 7), 0)
        prev, self._motion_prev = self._motion_prev, small
        if time.time() < self.motion_hold:
            return
        if prev is None:
            return
        changed = cv2.threshold(cv2.absdiff(prev, small), 25, 255, cv2.THRESH_BINARY)[1]
        amount = cv2.countNonZero(changed) / changed.size
        if amount > self.motion_threshold:
            self.on_motion(amount)

    # ------------------------------------------------------------ people counting thread
    def _people_loop(self):
        last = 0
        while True:
            time.sleep(0.8)
            with self._lock:
                if self._frame is None or self._frame_seq == last or not self.online:
                    continue
                last = self._frame_seq
                frame = self._frame.copy()
            self._count_people(frame, time.time())

    def _count_people(self, frame, now):
        h, w = frame.shape[:2]
        scale = 480.0 / w if w > 480 else 1.0
        small = cv2.resize(frame, (int(w * scale), int(h * scale))) if scale < 1 else frame
        if self.is_dark:
            small = self._brighten(small)
        try:
            _, weights = self._hog.detectMultiScale(small, winStride=(8, 8), padding=(8, 8), scale=1.05)
        except Exception:
            return
        count = int(sum(1 for wgt in np.array(weights).ravel() if float(wgt) > 0.5))
        self.people_now = count

        confirmed = min(count, self._prev_count)   # seen in two checks in a row
        self._prev_count = count
        while self._history and now - self._history[0][0] > 8:
            self._history.popleft()
        baseline = max((c for _, c in self._history), default=0)
        self._history.append((now, confirmed))
        if confirmed > baseline and self.on_visit:
            self.on_visit(confirmed - baseline, self.save_snapshot("visit"))
