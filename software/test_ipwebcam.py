"""Checks the robot's IP Webcam phone and saves its address for the server.

    python test_ipwebcam.py            (or double-click test_ipwebcam.bat)
"""
import json
import os
import time
import urllib.error
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(BASE, "settings.json")

print("=" * 60)
print(" Robot camera check (IP Webcam)")
print("=" * 60)
print("On the robot phone: open IP Webcam -> Start server.")
print("Look at the address at the bottom, e.g.  http://10.105.246.136:8080\n")
ip = input("Type the address shown on the phone (e.g. 10.105.246.136:8080): ").strip()
ip = ip.replace("http://", "").replace("https://", "").strip("/ ")
if ":" not in ip:
    ip += ":8080"
base = f"http://{ip}"


def check(path, want_bytes=20000):
    url = base + path
    t0 = time.time()
    try:
        with urllib.request.urlopen(url, timeout=6) as r:
            ctype = r.headers.get("Content-Type", "")
            data = r.read(want_bytes)
        print(f"  OK    {url}   ({len(data)} bytes in {time.time() - t0:.1f}s, {ctype})")
        return True
    except urllib.error.HTTPError as e:      # the phone answered, but not this page
        print(f"  --    {url}   -> {e.code} (phone reachable, page not available)")
        return "reachable"
    except Exception as e:
        print(f"  FAIL  {url}   -> {e}")
        return False


print(f"\nChecking {base} ...")
page = check("/", 2000)
video = check("/video", 60000) is True
shot = check("/shot.jpg", 400000) is True
audio = check("/audio.wav", 16000) is True

print()
if not page:
    print("The laptop cannot reach the phone. Check:")
    print("  - phone and laptop on the SAME Wi-Fi (not mobile data)")
    print("  - VPN OFF on the phone")
    print("  - IP Webcam is started and the screen is on")
    print("  - the address is typed exactly as shown on the phone")
else:
    camera = f"{base}/video" if video else (f"{base}/shot.jpg" if shot else "")
    if camera:
        try:
            with open(SETTINGS, encoding="utf-8") as f:
                settings = json.load(f)
        except (OSError, ValueError):
            settings = {}
        settings["camera_url"] = camera
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2)
        print(f"SAVED camera: {camera}")
        print("Restart the server (close the black window, run start_windows.bat).")
    else:
        print("The phone answers but gives no picture. In IP Webcam: Stop, then Start server again.")
    if not audio:
        print("\nNo sound from the phone: IP Webcam -> Audio mode -> Enabled, then restart IP Webcam.")

input("\nPress Enter to close...")
