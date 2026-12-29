"""Smart Restaurant server.

    python server.py

Then open (from any phone / laptop on the same Wi-Fi):
    http://<this-laptop-ip>:5000/customer   -> phone on the robot (ordering)
    http://<this-laptop-ip>:5000/kitchen    -> kitchen screen
    http://<this-laptop-ip>:5000/admin      -> manager dashboard + live camera
"""

import json
import re
import os
import queue
import random
import socket
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta

from flask import Flask, Response, abort, jsonify, request

import config
from camera import Camera, normalize_url
from robot_nav import Navigator
from showtime import Showtime
from robot_finder import RobotFinder
from menu_data import MENU_KEYWORDS, MENU_AR, OLD_AR_NAMES
import nlu
from voice_agent import VoiceAgent
from voice_input import VoiceInput
from tts import TTS
from llm import GeminiAI, LocalAI
from guard import Guard
from awareness import Awareness
import gemini_link

BASE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(os.path.dirname(BASE), "dashboard")      # the pages live in ../dashboard
SNAP_DIR = os.path.join(BASE, "snapshots")
REC_DIR = os.path.join(BASE, "recordings")
DB_PATH = os.path.join(BASE, "restaurant.db")
SETTINGS_PATH = os.path.join(BASE, "settings.json")

VERSION = "v24 (2026-12-28, prices in Syrian pounds)"

# Prices are in (new) Syrian pounds. An older config.py still says "$": it is corrected here, nothing to edit.
if config.CURRENCY.strip() in ("$", "USD"):
    config.CURRENCY, config.CURRENCY_WORD, config.CURRENCY_WORD_AR = "ل.س", "Syrian pounds", "ليرة"
SYP_RATE = 100             # old dollar price x 100 = the menu price in new Syrian pounds
ACTIVE = ("new", "preparing", "ready")
STATUSES = ("new", "preparing", "ready", "served", "cancelled")

app = Flask(__name__, static_folder=None)

MIME = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".png": "image/png", ".jpg": "image/jpeg",
        ".svg": "image/svg+xml", ".ico": "image/x-icon", ".json": "application/json", ".webp": "image/webp", ".woff2": "font/woff2"}


def serve_file(folder, name, download=False):
    """Reads a file from disk and returns it (works the same on every Python/OS)."""
    folder = os.path.abspath(folder)
    path = os.path.abspath(os.path.join(folder, name))
    if not path.startswith(folder + os.sep) or not os.path.isfile(path):
        return Response(f"File not found: {path}", status=404, mimetype="text/plain")
    with open(path, "rb") as f:
        data = f.read()
    ext = os.path.splitext(path)[1].lower()
    resp = Response(data, content_type=MIME.get(ext, "application/octet-stream"))
    resp.headers["Cache-Control"] = "max-age=86400" if ext in (".webp", ".woff2") else "no-cache"
    if download:
        resp.headers["Content-Disposition"] = f'attachment; filename="{os.path.basename(path)}"'
    return resp


@app.route("/static/<path:name>")
def static_file(name):
    return serve_file(STATIC, name)

# ------------------------------------------------------------------ database
_db_lock = threading.RLock()
_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
_conn.row_factory = sqlite3.Row


def q(sql, args=(), one=False):
    with _db_lock:
        rows = [dict(r) for r in _conn.execute(sql, args).fetchall()]
    if one:
        return rows[0] if rows else None
    return rows


def x(sql, args=()):
    with _db_lock:
        cur = _conn.execute(sql, args)
        _conn.commit()
        return cur.lastrowid


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


MENU_SEED = [                                              # prices in new Syrian pounds
    ("Lentil Soup", "Starters", 450, "🥣"),
    ("Fattoush Salad", "Starters", 500, "🥗"),
    ("Hummus & Bread", "Starters", 400, "🫓"),
    ("Mixed Grill", "Mains", 1650, "🍢"),
    ("Classic Burger", "Mains", 1100, "🍔"),
    ("Chicken Shawarma", "Mains", 950, "🌯"),
    ("Margherita Pizza", "Mains", 1000, "🍕"),
    ("Grilled Salmon", "Mains", 1800, "🐟"),
    ("Chicken Rice Bowl", "Mains", 900, "🍛"),
    ("Kunafa", "Desserts", 600, "🧁"),
    ("Chocolate Cake", "Desserts", 550, "🍰"),
    ("Ice Cream", "Desserts", 450, "🍨"),
    ("Lemon Mint", "Drinks", 350, "🍋"),
    ("Turkish Coffee", "Drinks", 250, "☕"),
    ("Black Tea", "Drinks", 150, "🍵"),
    ("Orange Juice", "Drinks", 300, "🍊"),
    ("Water", "Drinks", 50, "💧"),
    ("Ayran", "Drinks", 150, "🥛"),
    ("Cola", "Drinks", 150, "🥤"),
    ("French Fries", "Starters", 300, "🍟"),
    ("Falafel", "Starters", 300, "🧆"),
    ("Grilled Chicken", "Mains", 1200, "🍗"),
    ("Spaghetti", "Mains", 900, "🍝"),
    ("Fruit Plate", "Desserts", 500, "🍉"),
]


def init_db():
    with _db_lock:
        _conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS menu (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL, category TEXT NOT NULL,
                price REAL NOT NULL, emoji TEXT DEFAULT '🍽️',
                available INTEGER DEFAULT 1);
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                table_no INTEGER, status TEXT NOT NULL DEFAULT 'new',
                total REAL NOT NULL, note TEXT DEFAULT '',
                snapshot TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS order_items (
                order_id INTEGER, item_id INTEGER, name TEXT, emoji TEXT,
                price REAL, qty INTEGER);
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                at TEXT NOT NULL, kind TEXT, text TEXT, snapshot TEXT, seen INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entered_at TEXT NOT NULL, people INTEGER NOT NULL,
                snapshot TEXT, source TEXT);
            """
        )
        _conn.commit()
        cols = {r[1] for r in _conn.execute("PRAGMA table_info(menu)")}
        for col in ("name_ar", "keywords"):
            if col not in cols:
                _conn.execute(f"ALTER TABLE menu ADD COLUMN {col} TEXT DEFAULT ''")
        _conn.commit()
    if not q("SELECT 1 FROM menu LIMIT 1"):
        for name, cat, price, emoji in MENU_SEED:
            x("INSERT INTO menu (name, category, price, emoji) VALUES (?,?,?,?)", (name, cat, price, emoji))
        if config.DEMO_DATA:
            seed_demo()
    top = q("SELECT MAX(price) AS p FROM menu")[0]["p"] or 0
    if config.CURRENCY == "ل.س" and 0 < top < 100:         # still the old dollar prices -> pounds, once (orders too)
        with _db_lock:
            _conn.execute("UPDATE menu SET price = ROUND(price * ?)", (SYP_RATE,))
            _conn.execute("UPDATE order_items SET price = ROUND(price * ?)", (SYP_RATE,))
            _conn.execute("UPDATE orders SET total = ROUND(total * ?)", (SYP_RATE,))
            _conn.commit()
    have = {m["name"] for m in q("SELECT name FROM menu")}
    for name, cat, price, emoji in MENU_SEED[16:]:          # newer dishes for an existing database
        if name not in have:
            x("INSERT INTO menu (name, category, price, emoji) VALUES (?,?,?,?)", (name, cat, price, emoji))
    for item in q("SELECT id, name, name_ar, keywords FROM menu"):
        kw = item["keywords"] or ""
        if not kw and item["name"] in MENU_KEYWORDS:
            kw = MENU_KEYWORDS[item["name"]]
        if item["name"] in MENU_AR:
            ar_name, ar_kw = MENU_AR[item["name"]]
            if not re.search(r"[\u0600-\u06FF]", kw):
                kw = kw + "، " + ar_kw if kw else ar_kw                    # add the Arabic words once
            elif item["name_ar"] in OLD_AR_NAMES:
                kw = MENU_KEYWORDS.get(item["name"], "") + "، " + ar_kw    # older version: new Arabic words
            if not (item["name_ar"] or "").strip() or item["name_ar"] in OLD_AR_NAMES:
                x("UPDATE menu SET name_ar=? WHERE id=?", (ar_name, item["id"]))
        if kw != (item["keywords"] or ""):
            x("UPDATE menu SET keywords=? WHERE id=?", (kw, item["id"]))


def seed_demo():
    """Sample orders and visitors from earlier today, so the dashboards are not empty."""
    menu = q("SELECT * FROM menu")
    start = datetime.now() - timedelta(hours=6)
    for minutes in sorted(random.sample(range(0, 330), 26)):
        t = start + timedelta(minutes=minutes)
        ts = t.isoformat(timespec="seconds")
        x("INSERT INTO visits (entered_at, people, source) VALUES (?,?,?)",
          (ts, random.randint(1, 4), "demo"))
        picks = random.sample(menu, random.randint(1, 4))
        lines = [(m, random.choice([1, 1, 2])) for m in picks]
        total = sum(m["price"] * n for m, n in lines)
        oid = x("INSERT INTO orders (table_no, status, total, note, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?)",
                (random.randint(1, config.TABLES), "served", round(total, 2), "",
                 (t + timedelta(minutes=3)).isoformat(timespec="seconds"), ts))
        for m, n in lines:
            x("INSERT INTO order_items VALUES (?,?,?,?,?,?)", (oid, m["id"], m["name"], m["emoji"], m["price"], n))


# ------------------------------------------------------------------ live events (Server-Sent Events)
_subscribers = set()
_sub_lock = threading.Lock()


def publish(kind, data):
    msg = f"data: {json.dumps({'type': kind, 'data': data})}\n\n"
    with _sub_lock:
        subs = list(_subscribers)
    for sq in subs:
        try:
            sq.put_nowait(msg)
        except queue.Full:
            pass


@app.route("/api/live/say", methods=["POST"])
def live_say():
    """The manager types a sentence, the robot says it."""
    text = str((request.get_json(silent=True) or {}).get("text", "")).strip()[:300]
    if text and not show.paused:
        if live_active():
            publish("live", {"cmd": "say", "text": text})
        else:
            voice_agent.say(text)
    return {"ok": True}


@app.route("/api/nlu", methods=["POST"])
def understand():
    """The robot page asks: what is in this sentence? A number of people, dishes, yes / no."""
    text = str((request.get_json(silent=True) or {}).get("text", ""))[:600]
    items = nlu.parse_items(text, menu_rows())
    items = items.items() if isinstance(items, dict) else items
    ints = nlu.intents(text)
    return {"people": nlu.find_number(text), "yes": "yes" in ints, "no": "no" in ints, "words": len(text.split()),
            "items": [{"id": (i["id"] if isinstance(i, dict) else i), "qty": q} for i, q in items]}


@app.route("/api/live/<cmd>", methods=["POST"])
def live_cmd(cmd):
    """Manager buttons -> the Gemini page on the robot phone."""
    if cmd == "greet" and (show.paused or show.on):
        return {"ok": False}
    if cmd == "stop":
        navigator.stop()
    publish("live", {"cmd": cmd})
    return {"ok": True}


@app.route("/api/stream")
def stream():
    sq = queue.Queue(maxsize=200)
    with _sub_lock:
        _subscribers.add(sq)

    def gen():
        try:
            yield "retry: 2000\n\n"
            while True:
                try:
                    yield sq.get(timeout=15)
                except queue.Empty:
                    yield ": ping\n\n"
        finally:
            with _sub_lock:
                _subscribers.discard(sq)

    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ------------------------------------------------------------------ camera
def on_visit(people, snapshot):
    if guard is not None and guard.person_seen(people, snapshot):
        return                                   # at night a person is an alert, not a visitor
    vid = x("INSERT INTO visits (entered_at, people, snapshot, source) VALUES (?,?,?,?)",
            (now_iso(), people, snapshot, "camera"))
    publish("visit", q("SELECT * FROM visits WHERE id=?", (vid,), one=True))


def on_robot_event(e):
    publish("robot", e)
    if voice_agent is not None:
        voice_agent.on_robot_event(e)


voice_agent = None
guard = None
navigator = Navigator(config, on_event=on_robot_event)

_settings_lock = threading.Lock()


def load_settings():
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_settings(data):
    tmp = SETTINGS_PATH + ".tmp"
    with _settings_lock, open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, SETTINGS_PATH)


def pick_camera_source():
    for origin, value in (("environment CAMERA_URL", os.environ.get("CAMERA_URL")),
                          ("settings.json (Admin → Change)", load_settings().get("camera_url")),
                          ("config.py", config.CAMERA_URL)):
        if value and normalize_url(value):
            return normalize_url(value), origin
    return "", "none"


CAMERA_SOURCE, CAMERA_ORIGIN = pick_camera_source()
camera = Camera(
    CAMERA_SOURCE,
    SNAP_DIR, REC_DIR,
    record=config.RECORD_VIDEO,
    segment_minutes=config.SEGMENT_MINUTES,
    detect=config.DETECT_PEOPLE,
    on_visit=on_visit,
    marker_sizes={mid: size for mid, (_, _, size) in config.MARKERS.items()},
    on_markers=navigator.update,
    hfov_deg=config.CAMERA_HFOV_DEG,
    rotate=config.CAMERA_ROTATE,
    mirrored=config.CAMERA_MIRRORED,
)


# ------------------------------------------------------------------ robot control
@app.route("/api/robot")
def robot_info():
    return jsonify(navigator.info())


@app.route("/api/robot/goto", methods=["POST"])
def robot_goto():
    if show.paused:
        show.pause(False)                        # somebody pressed a table: that means go on
    key = request.get_json(force=True).get("target", "")
    if key == "any":                             # test button: go to the first marker you see
        if not camera.online:
            abort(409, "no camera")
        voice_agent.stopped_from_dashboard()
        navigator.goto("any")
        return jsonify(navigator.info())
    try:
        voice_agent.command(str(key))
    except ValueError as e:
        abort(400, str(e))
    return jsonify(navigator.info())


@app.route("/api/robot/stop", methods=["POST"])
def robot_stop():
    navigator.stop()
    voice_agent.stopped_from_dashboard()
    publish("robot", {"kind": "stop", "text": "🛑 Robot stopped", "status": navigator.status})
    return jsonify(navigator.info())


@app.route("/api/robot/patrol", methods=["POST"])
def robot_patrol():
    navigator.patrol()
    return jsonify(navigator.info())


@app.route("/api/robot/horn", methods=["POST"])
def robot_horn():
    navigator.horn(1.0)
    return jsonify(navigator.info())


@app.route("/api/robot/test_step", methods=["POST"])
def robot_test_step():
    """Calibration: 'turn' = one 45 degree step, 'forward' / 'back' = 60 cm."""
    try:
        navigator.test_step(request.get_json(force=True).get("kind", "turn"))
    except ValueError as e:
        abort(400, str(e))
    return jsonify(navigator.info())


@app.route("/api/robot/center", methods=["POST"])
def robot_center():
    """go = back to the middle (reception) | here = staff put the robot on the center point by hand
    scan = turn one circle and learn where every marker is | forget = the tables were moved"""
    action = request.get_json(force=True).get("action")
    if action == "here":
        navigator.set_at_center()
        voice_agent.at_reception()
    elif action == "scan":
        navigator.scan_room()
    elif action == "forget":
        navigator.forget_room()
    else:
        voice_agent.command("reception")
    return jsonify(navigator.info())


@app.route("/api/robot/light", methods=["POST"])
def robot_light():
    """White light on the ESP32 board and the screen of the robot phone."""
    on = bool(request.get_json(force=True).get("on"))
    navigator.light(on)
    publish("live", {"cmd": "lamp", "on": on})
    return jsonify({"ok": True})


@app.route("/api/robot/tuning", methods=["POST"])
def robot_tuning():
    data = request.get_json(force=True)
    navigator.set_tuning(data.get("turn_step_s"), data.get("move_s"))
    return jsonify(navigator.info())


@app.route("/api/robot/hold", methods=["POST"])
def robot_hold():
    """10-arrow pad: {move: F|B|L|R|FL|FR|BL|BR|CW|CCW|S, speed}. Repeated while the button is held."""
    d = request.get_json(force=True)
    try:
        navigator.hold(d.get("move"), d.get("speed"))
    except ValueError as e:
        abort(400, str(e))
    return ("", 204)


@app.route("/api/robot/manual", methods=["POST"])
def robot_manual():
    try:
        navigator.manual(request.get_json(force=True).get("dir", "stop"))
    except ValueError as e:
        abort(400, str(e))
    return jsonify(navigator.info())


@app.route("/video_feed")
def video_feed():
    if camera.get_jpeg() is None:
        abort(503)

    def gen():
        last = None
        idle_since = time.time()
        while True:
            frame = camera.get_jpeg()
            if frame is not None and frame is not last:
                last = frame
                idle_since = time.time()
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
            elif time.time() - idle_since > 10:
                break
            time.sleep(0.06)

    return Response(gen(), mimetype="multipart/x-mixed-replace; boundary=frame")


@app.route("/api/camera")
def camera_info():
    return jsonify(dict(camera.info(), senses=senses.info()))


@app.route("/api/about")
def about():
    """restaurant_info.txt for the robot's conversation (the lines that start with # are notes for you)."""
    try:
        with open(os.path.join(BASE, "restaurant_info.txt"), encoding="utf-8") as f:
            text = "\n".join(l for l in f.read().splitlines() if l.strip() and not l.startswith("#"))
    except OSError:
        text = ""
    return jsonify({"info": text, "language": getattr(config, "VOICE_DEFAULT_LANG", "ar")})


@app.route("/api/eye/frame", methods=["POST"])
def eye_frame():
    """JPEG from the robot phone's front camera (sent by /customer)."""
    global live_page_at
    if request.headers.get("X-Live"):
        live_page_at = time.time()
    data = request.get_data(cache=False)
    try:
        phone_ms = float(request.headers.get("X-T") or 0) or None      # the phone's clock when it took the picture
    except ValueError:
        phone_ms = None
    if len(data) > 3_000_000 or not camera.push_external(data, phone_ms):
        return ("", 409)
    return ("", 204)


@app.route("/api/eye/audio", methods=["POST"])
def eye_audio():
    """16 kHz mono 16-bit microphone audio from the robot phone (sent by /customer)."""
    data = request.get_data(cache=False)
    if len(data) > 400_000 or not voice_input.push_audio(data):
        return ("", 409)
    return ("", 204)


@app.route("/api/eye/config")
def eye_config():
    return jsonify({"camera": camera.source == "browser", "mic": voice_input.mode == "browser"})


@app.route("/api/camera/source", methods=["POST"])
def camera_source():
    """Change the robot camera address live, e.g. '10.105.246.136:8080'."""
    url = normalize_url(request.get_json(force=True).get("url", ""))
    camera.set_source(url)
    settings = load_settings()
    settings["camera_url"] = url
    save_settings(settings)
    print(f"  Camera changed to: {url or 'none'}")
    return jsonify(camera.info())


@app.route("/snapshots/<path:name>")
def snapshot_file(name):
    return serve_file(SNAP_DIR, name)


@app.route("/recordings/<path:name>")
def recording_file(name):
    return serve_file(REC_DIR, name, download=True)


@app.route("/api/recordings")
def recordings():
    files = []
    for name in sorted(os.listdir(REC_DIR), reverse=True)[:30]:
        if name.endswith(".mp4"):
            size = os.path.getsize(os.path.join(REC_DIR, name))
            files.append({"name": name, "mb": round(size / 1_048_576, 1)})
    return jsonify(files)


# ------------------------------------------------------------------ menu
@app.route("/api/config")
def get_config():
    return jsonify({"currency": config.CURRENCY, "tables": config.TABLES, "version": VERSION, "relay": RELAY})


@app.route("/api/menu")
def get_menu():
    return jsonify(q("SELECT * FROM menu ORDER BY category, id"))


@app.route("/api/menu", methods=["POST"])
def add_menu_item():
    d = request.get_json(force=True)
    name = str(d.get("name", "")).strip()
    if not name:
        abort(400, "name required")
    mid = x("INSERT INTO menu (name, category, price, emoji, available, name_ar, keywords) VALUES (?,?,?,?,1,?,?)",
            (name, str(d.get("category") or "Mains"), float(d.get("price") or 0), d.get("emoji") or "🍽️",
             str(d.get("name_ar") or ""), str(d.get("keywords") or "")))
    publish("menu", {})
    update_voice_words()
    return jsonify(q("SELECT * FROM menu WHERE id=?", (mid,), one=True))


@app.route("/api/menu/<int:mid>", methods=["POST"])
def update_menu_item(mid):
    d = request.get_json(force=True)
    item = q("SELECT * FROM menu WHERE id=?", (mid,), one=True)
    if not item:
        abort(404)
    if d.get("delete"):
        x("DELETE FROM menu WHERE id=?", (mid,))
    else:
        x("UPDATE menu SET name=?, category=?, price=?, emoji=?, available=?, name_ar=?, keywords=? WHERE id=?",
          (d.get("name", item["name"]), d.get("category", item["category"]),
           float(d.get("price", item["price"])), d.get("emoji", item["emoji"]),
           1 if d.get("available", item["available"]) else 0,
           d.get("name_ar", item["name_ar"]), d.get("keywords", item["keywords"]), mid))
    publish("menu", {})
    update_voice_words()
    return jsonify({"ok": True})


# ------------------------------------------------------------------ orders
def full_order(oid):
    o = q("SELECT * FROM orders WHERE id=?", (oid,), one=True)
    if o:
        o["items"] = q("SELECT item_id, name, emoji, price, qty FROM order_items WHERE order_id=?", (oid,))
    return o


def create_order(table, items, note=""):
    """items: [(menu_id, qty)] -> the new order (or None if nothing valid)."""
    lines = []
    for item_id, qty in items:
        m = q("SELECT * FROM menu WHERE id=? AND available=1", (int(item_id),), one=True)
        if m and int(qty) > 0:
            lines.append((m, int(qty)))
    if not lines:
        return None
    total = round(sum(m["price"] * n for m, n in lines), 2)
    ts = now_iso()
    oid = x("INSERT INTO orders (table_no, status, total, note, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (int(table or 0), "new", total, str(note or "")[:300], ts, ts))
    for m, n in lines:
        x("INSERT INTO order_items VALUES (?,?,?,?,?,?)", (oid, m["id"], m["name"], m["emoji"], m["price"], n))
    # photo of the customer at the moment they ordered (from the robot camera)
    snap = camera.save_snapshot(f"order{oid}")
    if snap:
        x("UPDATE orders SET snapshot=? WHERE id=?", (snap, oid))
    order = full_order(oid)
    publish("order_new", order)
    return order


@app.route("/api/orders", methods=["POST"])
def place_order():
    d = request.get_json(force=True)
    order = create_order(d.get("table"), [(it["id"], it.get("qty", 1)) for it in d.get("items", [])],
                         d.get("note", ""))
    if not order:
        abort(400, "empty order")
    return jsonify(order)


@app.route("/api/orders")
def list_orders():
    if request.args.get("active"):
        rows = q(f"SELECT id FROM orders WHERE status IN ({','.join('?' * len(ACTIVE))}) ORDER BY id", ACTIVE)
    else:
        limit = int(request.args.get("limit", 50))
        rows = q("SELECT id FROM orders WHERE created_at >= ? ORDER BY created_at DESC, id DESC LIMIT ?",
                 (date.today().isoformat(), limit))
    return jsonify([full_order(r["id"]) for r in rows])


@app.route("/api/orders/<int:oid>")
def get_order(oid):
    o = full_order(oid)
    if not o:
        abort(404)
    return jsonify(o)


@app.route("/api/orders/<int:oid>/status", methods=["POST"])
def set_status(oid):
    status = request.get_json(force=True).get("status")
    if status not in STATUSES:
        abort(400, "bad status")
    x("UPDATE orders SET status=?, updated_at=? WHERE id=?", (status, now_iso(), oid))
    order = full_order(oid)
    if not order:
        abort(404)
    publish("order_update", order)
    return jsonify(order)


# ------------------------------------------------------------------ visitors + stats
@app.route("/api/visits")
def list_visits():
    return jsonify(q("SELECT * FROM visits WHERE entered_at >= ? ORDER BY entered_at DESC, id DESC LIMIT 60",
                     (date.today().isoformat(),)))


@app.route("/api/visits", methods=["POST"])
def add_visit():
    people = max(1, int(request.get_json(force=True).get("people", 1)))
    vid = x("INSERT INTO visits (entered_at, people, snapshot, source) VALUES (?,?,?,?)",
            (now_iso(), people, camera.save_snapshot("visit"), "manual"))
    visit = q("SELECT * FROM visits WHERE id=?", (vid,), one=True)
    publish("visit", visit)
    return jsonify(visit)


@app.route("/api/stats")
def stats():
    today = date.today().isoformat()
    orders = q("SELECT * FROM orders WHERE created_at >= ? AND status != 'cancelled'", (today,))
    visits = q("SELECT * FROM visits WHERE entered_at >= ?", (today,))
    revenue = sum(o["total"] for o in orders)
    hourly_orders = [0] * 24
    hourly_visitors = [0] * 24
    for o in orders:
        hourly_orders[int(o["created_at"][11:13])] += 1
    for v in visits:
        hourly_visitors[int(v["entered_at"][11:13])] += v["people"]
    top = q("""SELECT oi.name, oi.emoji, SUM(oi.qty) AS qty, SUM(oi.qty * oi.price) AS sales
               FROM order_items oi JOIN orders o ON o.id = oi.order_id
               WHERE o.created_at >= ? AND o.status != 'cancelled'
               GROUP BY oi.name ORDER BY qty DESC LIMIT 6""", (today,))
    return jsonify({
        "revenue": round(revenue, 2),
        "orders": len(orders),
        "avg_order": round(revenue / len(orders), 2) if orders else 0,
        "visitors": sum(v["people"] for v in visits),
        "active": sum(1 for o in orders if o["status"] in ACTIVE),
        "ready": sum(1 for o in orders if o["status"] == "ready"),
        "items_sold": sum(r["qty"] for r in q(
            "SELECT oi.qty FROM order_items oi JOIN orders o ON o.id=oi.order_id "
            "WHERE o.created_at >= ? AND o.status != 'cancelled'", (today,))),
        "hourly_orders": hourly_orders,
        "hourly_visitors": hourly_visitors,
        "top_items": top,
        "people_now": camera.people_now,
    })


# ------------------------------------------------------------------ voice robot (reception mode)
def menu_rows():
    return q("SELECT * FROM menu ORDER BY category, id")


def notify(text):
    publish("notice", {"text": text})


live_talk_at = 0.0        # last time somebody talked with the Gemini page
live_page_at = 0.0        # last sign of life of the Gemini page on the robot phone


def on_robot_says(text, lang):
    """Make the robot's voice (Piper) and mute the microphone while the robot phone plays it."""
    if time.time() - live_page_at < 5:
        return None             # Gemini is the voice now: don't wait for a second voice nobody plays
    key = tts.speak(text, lang)
    if key:
        voice_input.mute(tts.seconds(tts.get(key)) + 1.2)
        return f"/api/tts/{key}.wav"
    voice_input.mute(1.5 + len(text) * 0.08)        # the phone's own voice will read it
    return None


def mark_served(order_id):
    x("UPDATE orders SET status='served', updated_at=? WHERE id=?", (now_iso(), int(order_id)))
    order = full_order(int(order_id))
    if order:
        publish("order_update", order)


tts = TTS(config, BASE)
_engine = getattr(config, "AI_ENGINE", "local") if getattr(config, "USE_AI", True) else "off"
local_ai = GeminiAI(config) if _engine == "gemini" else LocalAI(BASE, enabled=(_engine == "local"))
voice_agent = VoiceAgent(config, menu_rows, create_order, navigator, camera, publish, notify,
                         ai=local_ai, info_path=os.path.join(BASE, "restaurant_info.txt"), mark_served=mark_served)
voice_agent.on_say = on_robot_says
voice_input = VoiceInput(config, BASE, lambda: camera.source,
                         on_heard=lambda t, lang=None: None if show.paused or (show.on and show.state != "listen")
                         else voice_agent.heard(t, "mic", lang),
                         on_partial=lambda p: publish("voice_partial", {"text": p}))
voice_agent.on_lang = voice_input.set_language


def live_active():
    return time.time() - live_page_at < 5


@app.route("/api/live/talking", methods=["POST"])
def live_talking():
    """The robot phone reports (every few seconds) that a conversation is going on."""
    global live_talk_at, live_page_at
    live_talk_at = time.time()
    if request.headers.get("X-Live"):            # only when Gemini really is the voice
        live_page_at = live_talk_at
    voice_agent._touch()
    return ("", 204)


@app.route("/api/live/off", methods=["POST"])
def live_off():
    """Gemini is gone, the page switched to the backup talk: from now on the laptop makes the voice."""
    global live_page_at
    live_page_at = 0.0
    return ("", 204)


def person_watch():
    """Somebody stands in front of the waiting robot for a moment -> it greets them by itself.
    And when it is out at a table and nobody needs it any more, it goes back to the center."""
    since, greeted = None, 0.0
    while True:
        time.sleep(0.3)
        now = time.time()
        if guard is None or guard.active or show.paused or show.on:      # paused or in a show: nothing happens by itself
            since = None
            continue
        quiet = now - max(live_talk_at, voice_agent._last_activity)
        if (live_active() and navigator.away and navigator.mode == "idle" and voice_agent.state in ("wait", "off")
                and getattr(config, "AUTO_HOME_S", 45) and quiet > getattr(config, "AUTO_HOME_S", 45)):
            print("  [robot] nobody needs me here -> back to the center")
            voice_agent.command("reception")
            continue
        if not getattr(config, "GREET_ON_PERSON", True):
            continue
        free = (navigator.mode == "idle" and not navigator.away and now - live_talk_at > 20
                and now - greeted > getattr(config, "GREET_COOLDOWN_S", 25)) if live_active() \
            else voice_agent.state == "wait"
        if camera.people_now > 0 and free:
            since = since or now
            if now - since >= getattr(config, "GREET_PERSON_SECONDS", 1.5):
                if live_active():
                    greeted = now
                    publish("live", {"cmd": "greet", "auto": True})
                else:
                    voice_agent.person_seen()
                since = None
        else:
            since = None




init_db()
robot_finder = RobotFinder(navigator, load_settings, save_settings) if navigator.auto_find else None
navigator.load_learned(load_settings().get("robot_learned"))      # what the robot learned about itself and the room


def on_learn(data):
    st = load_settings()
    st["robot_learned"] = data
    save_settings(st)


navigator.on_learn = on_learn


# ------------------------------------------------------------------ the show: script.txt, and the pause switch
def show_order(table, item):
    m = q("SELECT id FROM menu WHERE available=1 AND lower(name)=lower(?)", (item,), one=True)
    return bool(m and create_order(table, [(m["id"], 1)], "من السكريبت"))


def show_hush():
    """Leave the guest job: no more talking or driving from it."""
    navigator.stop("Stopped for the show")
    with voice_agent._lock:
        voice_agent._reset(free_table=True)
        voice_agent._conv += 1
        voice_agent.job = None
        if voice_agent.state != "off":
            voice_agent.state = "wait"


def show_clip(text):
    key = tts.speak(text, "ar")
    return (f"/api/tts/{key}.wav", tts.seconds(tts.get(key))) if key else None


show = Showtime(os.path.join(BASE, "script.txt"), navigator, publish, order=show_order, hush=show_hush, clip=show_clip,
                live=live_active)
threading.Thread(target=person_watch, daemon=True).start()


@app.route("/show")
def show_page():
    return serve_file(STATIC, "show.html")


@app.route("/api/show")
def show_info():
    return jsonify(show.info(full=True))


@app.route("/api/show/text", methods=["GET", "POST"])
def show_text():
    if request.method == "POST":
        show.save(str(request.get_json(force=True).get("text", ""))[:20000])
        return jsonify(show.info(full=True))
    return jsonify({"text": show.read()})


@app.route("/api/show/<cmd>", methods=["POST"])
def show_cmd(cmd):
    d = request.get_json(silent=True) or {}
    if cmd == "pause":
        show.pause(d.get("on", not show.paused))
    elif cmd == "spoke":
        show.spoke(d.get("id"), d.get("ok", True))
    elif cmd in ("next", "back", "stop"):
        getattr(show, cmd)()
    elif cmd == "play":
        try:
            show.play(d.get("i"))
        except ValueError as e:
            abort(400, str(e))
    else:
        abort(404)
    return jsonify(show.info())

guard = Guard(config, voice_agent.is_open, load_settings, save_settings, publish, x, q, camera)
camera.on_motion = guard.motion_seen
if getattr(config, "GUARD_HORN", True):
    _guard_alert = guard.alert

    def guard_alert_with_horn(kind, text, snapshot, snapshot_fn=None):
        before = guard._last.get(kind, 0)
        _guard_alert(kind, text, snapshot, snapshot_fn)
        if guard._last.get(kind, 0) != before and kind != "test":
            navigator.horn(2.0)                  # the robot's buzzer sounds too
    guard.alert = guard_alert_with_horn
camera.motion_threshold = getattr(config, "MOTION_SENSITIVITY", 0.02)
RELAY = gemini_link.register(app, load_settings, save_settings, config)
senses = Awareness(config, camera, navigator, publish, notify, guard_active=lambda: guard.active)


@app.route("/api/guard")
def guard_info():
    info = guard.info()
    info["alerts"] = q("SELECT * FROM alerts ORDER BY id DESC LIMIT 30")
    info["now"] = datetime.now().strftime("%H:%M")
    info["open"] = voice_agent.is_open()
    return jsonify(info)


@app.route("/api/guard/<action>", methods=["POST"])
def guard_action(action):
    d = request.get_json(silent=True) or {}
    if action == "mode":
        try:
            guard.set_mode(str(d.get("mode", "auto")))
        except ValueError as e:
            abort(400, str(e))
    elif action == "seen":
        x("UPDATE alerts SET seen=1 WHERE seen=0")
    elif action == "test":
        guard.alert("test", "🔔 Test alarm (from the Admin page)", camera.save_snapshot("guard"))
    else:
        abort(404)
    publish("guard_state", guard.info())
    return guard_info()


def update_voice_words():
    """The recognizer only listens for restaurant words (menu, numbers, yes/no...): faster + more accurate."""
    try:
        voice_input.set_words(nlu.menu_words(menu_rows()))
    except sqlite3.OperationalError:
        pass


@app.route("/api/voice")
def voice_info():
    info = voice_agent.info()
    info["mic"] = voice_input.info()
    info["tts"] = tts.info()
    return jsonify(info)


@app.route("/api/voice/<action>", methods=["POST"])
def voice_action(action):
    d = request.get_json(silent=True) or {}
    if action == "reception":
        voice_agent.start_reception() if d.get("on", True) else voice_agent.stop()
    elif action == "start":
        voice_agent.tap_start()
    elif action == "new_guest":
        voice_agent.new_guest()
    elif action == "text":              # typed instead of spoken (testing / noisy room)
        if not (show.paused or (show.on and show.state != "listen")):
            voice_agent.heard(str(d.get("text", "")), "typed", d.get("lang"))
    elif action == "lang":              # عربي / English button
        voice_agent.choose_lang(d.get("lang"))
    elif action == "taken":             # guests took the food (robot screen button)
        voice_agent.taken()
    elif action == "speaking":          # robot phone started / finished speaking
        if d.get("speaking"):
            voice_input.mute(2 + len(str(d.get("text", ""))) * 0.09)
        else:
            voice_input.unmute()
    elif action == "test":              # "test the voice" button on the robot phone
        voice_agent.say("هلا! أنا أوبالايد، وصوتي شغّال." if voice_agent.lang == "ar"
                        else "Hello, I am the restaurant robot. My voice works.")
    elif action == "skip":
        voice_agent.skip()
    elif action == "table":
        voice_agent.set_busy(int(d.get("table", 0)), bool(d.get("busy")))
    else:
        abort(404)
    return voice_info()


@app.route("/api/tts/<key>.wav")
def tts_audio(key):
    data = tts.get(key)
    if not data:
        abort(404)
    return Response(data, mimetype="audio/wav" if data[:4] == b"RIFF" else "audio/mpeg", headers={"Cache-Control": "max-age=3600"})


@app.route("/api/robot/job", methods=["POST"])
def robot_job():
    """Kitchen jobs: {action: call|loaded|cancel|taken, table, order_id, id}"""
    d = request.get_json(force=True)
    a = d.get("action")
    table = int(d["table"]) if d.get("table") else None
    oid = int(d["order_id"]) if d.get("order_id") else None
    if a == "call":
        voice_agent.kitchen_call(table, oid)
    elif a == "loaded":
        voice_agent.loaded(table, oid)
    elif a == "taken":
        voice_agent.taken()
    elif a == "cancel":
        voice_agent.cancel_job(d.get("id", 0))
    else:
        abort(400, "bad action")
    return voice_info()


# ------------------------------------------------------------------ pages
@app.route("/")
def index():
    return serve_file(STATIC, "index.html")


@app.route("/customer")
def customer_page():
    return serve_file(STATIC, "live.html")


@app.route("/menu")
def menu_page():
    return serve_file(STATIC, "menu.html")


@app.route("/classic")
def old_customer_page():
    return serve_file(STATIC, "customer.html")


@app.route("/kitchen")
def kitchen_page():
    return serve_file(STATIC, "kitchen.html")


@app.route("/admin")
def admin_page():
    return serve_file(STATIC, "admin.html")


@app.route("/advanced")
def advanced_page():
    return serve_file(STATIC, "advanced.html")


def ensure_certificate(ip):
    """Self-signed HTTPS certificate so phones may use camera + microphone in Chrome."""
    folder = os.path.join(BASE, "certs")
    crt, key = os.path.join(folder, f"server_{ip}.crt"), os.path.join(folder, f"server_{ip}.key")
    if os.path.isfile(crt) and os.path.isfile(key):
        return crt, key
    try:
        import ipaddress
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
    except ImportError:
        return None
    os.makedirs(folder, exist_ok=True)
    pkey = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Smart Restaurant")])
    alt = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    try:
        alt.append(x509.IPAddress(ipaddress.ip_address(ip)))
    except ValueError:
        pass
    now = datetime.now()
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(pkey.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName(alt), critical=False)
            .sign(pkey, hashes.SHA256()))
    with open(crt, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(key, "wb") as f:
        f.write(pkey.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                   serialization.NoEncryption()))
    return crt, key


def lan_ips():
    """All addresses of this laptop that a phone on the Wi-Fi can open, best first.
    (With a VPN on, the "normal" address is the VPN's - a phone can't reach that one.)"""
    found = []
    try:
        found += [i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    for target in ("192.168.4.1", "192.168.43.1", "192.168.137.1", "172.20.10.1", "192.168.1.1", "10.0.0.1", "8.8.8.8"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((target, 80))
            found.append(s.getsockname()[0])
            s.close()
        except OSError:
            pass
    tail = subprocess_wifi_ip()

    def rank(ip):
        return (ip != tail, not ip.startswith("192.168."), not ip.startswith("172.20.10."), not ip.startswith("10."))
    ips = sorted({ip for ip in found if not ip.startswith(("127.", "169.254."))}, key=rank)
    return ips or ["127.0.0.1"]


def subprocess_wifi_ip():
    """Windows: the address of the Wi-Fi card itself (never the VPN)."""
    if os.name != "nt":
        return None
    import subprocess
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "(Get-NetAdapter -Physical | Where-Object Status -eq Up | Get-NetIPAddress -AddressFamily IPv4)"
                              ".IPAddress"], capture_output=True, text=True, timeout=12).stdout.split()
        return next((ip for ip in out if not ip.startswith(("127.", "169.254."))), None)
    except Exception:
        return None


@app.route("/scan")
def scan_page():
    return serve_file(STATIC, "scan.html")


if __name__ == "__main__":
    init_db()
    update_voice_words()
    ips = lan_ips()
    ip = ips[0]
    ssl = ensure_certificate(ip) if getattr(config, "USE_HTTPS", False) else None
    scheme = "https" if ssl else "http"
    print(f"\n  Smart Restaurant {VERSION} is running\n")
    missing = [p for p in ("index.html", "live.html", "menu.html", "kitchen.html", "admin.html", "room.js", "dishes.js", "look.css")
               if not os.path.isfile(os.path.join(STATIC, p))]
    print(f"  Pages folder: {STATIC}" + (f"  !! MISSING: {', '.join(missing)}" if missing else "  (ok)"))
    print(f"  Customer (robot phone): {scheme}://{ip}:{config.PORT}/customer")
    print(f"  Kitchen:                {scheme}://{ip}:{config.PORT}/kitchen")
    print(f"  Admin dashboard:        {scheme}://{ip}:{config.PORT}/admin")
    if len(ips) > 1:
        print(f"  If a page doesn't open, try the same address with: {', '.join(ips[1:])}")
    if ssl:
        print("  (first time on each device: 'Not secure' warning -> Advanced -> Proceed)\n")
    elif getattr(config, "USE_HTTPS", False):
        print("  !! HTTPS off: run  pip install cryptography  - the phone camera/mic need HTTPS\n")
    print(f"  Camera: {camera.source or 'NOT SET - run test_ipwebcam.bat'}   (from {CAMERA_ORIGIN})")
    print(f"  Robot (ESP32): {'auto - searching the network (first 192.168.4.1)' if navigator.auto_find else (config.ROBOT_URL or 'simulation - set ROBOT_URL in config.py')}"
          f"  ({getattr(config, 'ROBOT_PROTOCOL', 'simple')})  - laptop, robot phone and robot on the same Wi-Fi")
    print(f"  Hearing (Whisper): {voice_input.status}")
    print(f"  Voice: Arabic {tts.info()['ar']} | English {tts.info()['en']}")
    print(f"  Language: answers each guest in Arabic or English (default {getattr(config, 'VOICE_DEFAULT_LANG', 'ar')})")
    print(f"  AI: {local_ai.status}")
    print(f"  Hours: open {config.OPEN_TIME} - {config.CLOSE_TIME}, night guard: {guard.mode} "
          f"({'ACTIVE now' if guard.active else 'not active now'})\n")
    app.run(host="0.0.0.0", port=config.PORT, threaded=True, debug=False, ssl_context=ssl)
else:
    init_db()
    update_voice_words()
