"""Gemini Live through the laptop.

The robot phone normally talks to Google by itself. When it can't (no internet on the phone, or the VPN is only on the
laptop), its voice goes  phone -> laptop -> Google  instead. The phone needs only the Wi-Fi of the laptop.

  /api/gemini/live    the voice line (WebSocket), passes everything in both directions
  /api/gemini/check   why does it (not) work: internet / key / country / limit - in clear words
  /api/gemini/key     the phone saves its key here once, so it survives a new laptop address or another phone
"""

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

HOST = "generativelanguage.googleapis.com"
LIVE = f"wss://{HOST}/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?key="

try:
    from flask_sock import Sock
    import websocket
except ImportError:                     # pip could not install them: the phone still connects directly
    Sock = websocket = None


def _proxy():
    """The system proxy (some VPN programs work this way instead of a full tunnel)."""
    p = urllib.request.getproxies().get("https") or urllib.request.getproxies().get("http")
    if not p or urllib.request.proxy_bypass(HOST):
        return {}
    u = urllib.parse.urlparse(p if "//" in p else "http://" + p)
    out = {"http_proxy_host": u.hostname, "http_proxy_port": u.port or 80, "proxy_type": "http"}
    if u.username:
        out["http_proxy_auth"] = (urllib.parse.unquote(u.username), urllib.parse.unquote(u.password or ""))
    return out


def reason(text, code=0):
    """Google's error -> one word the pages understand"""
    t = (text or "").lower()
    if "location" in t:
        return "country"
    if "api key" in t or "api_key" in t or (t and code in (401, 403)):
        return "key"
    if code == 403:
        return "blocked"                 # an answer without Google's words: some filter on the way
    if "quota" in t or "exceeded" in t or code == 429:
        return "limit"
    return "other"


def check(key):
    """-> {ok, why, detail}   why: '' | no_key | internet | blocked | key | country | limit | other"""
    if not key:
        return {"ok": False, "why": "no_key", "detail": ""}
    try:
        req = urllib.request.Request(f"https://{HOST}/v1beta/models?pageSize=1", headers={"x-goog-api-key": key})
        with urllib.request.urlopen(req, timeout=7) as r:
            r.read()
        return {"ok": True, "why": "", "detail": ""}
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error", {}).get("message", "")
        except ValueError:
            msg = ""
        return {"ok": False, "why": reason(msg, e.code), "detail": (msg or f"HTTP {e.code}")[:200]}
    except Exception as e:
        detail = str(e)[:160]
    for url in ("https://www.gstatic.com/generate_204", "http://connectivitycheck.gstatic.com/generate_204",
                "http://www.msftconnecttest.com/connecttest.txt"):
        try:
            urllib.request.urlopen(url, timeout=4).read()
            return {"ok": False, "why": "blocked", "detail": detail}        # internet works, Gemini's address doesn't
        except Exception:
            continue
    return {"ok": False, "why": "internet", "detail": detail}


def register(app, load_settings, save_settings, cfg, on_active=lambda: None):
    from flask import jsonify, request

    live_url = getattr(cfg, "GEMINI_LIVE_URL", "") or LIVE       # (tests put their own address here)

    def saved_key():
        return (load_settings().get("gemini_key") or getattr(cfg, "GEMINI_API_KEY", "") or "").strip()

    @app.route("/api/gemini/key", methods=["GET", "POST"])
    def gemini_key():
        if request.method == "POST":
            key = str((request.get_json(silent=True) or {}).get("key", "")).strip()
            if key and key != saved_key():
                st = load_settings()
                st["gemini_key"] = key
                save_settings(st)
        return jsonify({"have": bool(saved_key())})              # never sends the key itself to a page

    @app.route("/api/gemini/check")
    def gemini_check():
        return jsonify(dict(check(saved_key()), relay=Sock is not None))

    if Sock is None:
        print("  Gemini through the laptop: OFF (run: pip install flask-sock websocket-client)")
        return False
    app.config["SOCK_SERVER_OPTIONS"] = {"ping_interval": 20, "receive_bytes": 65536}
    sock = Sock(app)

    @sock.route("/api/gemini/live")
    def gemini_live(phone):
        key = saved_key()
        if not key:
            return phone.close(1008, "API key missing")
        try:
            up = websocket.create_connection(live_url + urllib.parse.quote(key), timeout=9, enable_multithread=True, **_proxy())
        except Exception as e:
            c = check(key)
            text = {"internet": "RELAY no internet on the laptop", "blocked": "RELAY Gemini blocked on this network",
                    "country": "RELAY location not supported", "key": "RELAY API key not valid",
                    "limit": "RELAY quota exceeded"}.get(c["why"], "RELAY " + str(e))
            return phone.close(1011, text[:110])
        up.settimeout(None)
        done = threading.Event()

        def down():                                              # Google -> phone
            code, why = 1011, "line closed"
            try:
                while not done.is_set():
                    op, data = up.recv_data()
                    if op == websocket.ABNF.OPCODE_CLOSE:
                        if len(data) >= 2:
                            code, why = int.from_bytes(data[:2], "big"), data[2:].decode("utf-8", "replace")
                        break
                    if op in (websocket.ABNF.OPCODE_TEXT, websocket.ABNF.OPCODE_BINARY):
                        phone.send(data.decode("utf-8"))
            except Exception as e:
                why = str(e)[:100] or why
            done.set()
            try:
                phone.close(code if code in (1000, 1007, 1008, 1011) else 1011, why.encode()[:118].decode("utf-8", "ignore"))
            except Exception:
                pass

        threading.Thread(target=down, daemon=True).start()
        try:
            while not done.is_set():                             # phone -> Google
                msg = phone.receive(timeout=30)
                if msg is None:
                    continue
                on_active()
                up.send(msg)
        except Exception:
            pass
        done.set()
        try:
            up.close(timeout=1)
        except Exception:
            pass
        time.sleep(0.05)

    return True
