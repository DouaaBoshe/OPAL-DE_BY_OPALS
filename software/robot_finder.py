"""Finds the ESP32 robot by itself (config.ROBOT_URL = "auto").

The robot can be in two places:
  - on the restaurant Wi-Fi / a phone hotspot (it got an address from the router, e.g. 192.168.1.37)
  - on its own Wi-Fi "Mecanum_Robot_Pro" (fallback when it can't join the router) -> 192.168.4.1

The laptop asks every address of its own network for /status and picks the one that answers
{"robot":"OPALS",...}. Takes a few seconds. The address found is remembered in settings.json.
"""

import concurrent.futures
import ipaddress
import json
import socket
import threading
import time
import urllib.request


def _local_networks():
    """The /24 networks the laptop is on (Wi-Fi, cable, USB...)."""
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    for probe in ("8.8.8.8", "192.168.4.1", "10.255.255.255"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((probe, 80))
            ips.add(s.getsockname()[0])
            s.close()
        except OSError:
            pass
    nets = []
    for ip in ips:
        if ip.startswith("127.") or ip.startswith("169.254."):
            continue
        net = ipaddress.ip_network(ip + "/24", strict=False)
        if net not in nets:
            nets.append(net)
    return nets


def _is_robot(base):
    try:
        with urllib.request.urlopen(base + "/status", timeout=0.6) as r:
            data = json.loads(r.read(400))
        return data.get("robot") == "OPALS" or ("dist" in data and "action" in data)
    except Exception:
        return False


class RobotFinder:
    def __init__(self, navigator, load_settings, save_settings, on_found=None):
        self.nav = navigator
        self.load_settings = load_settings
        self.save_settings = save_settings
        self.on_found = on_found
        self.status = "looking for the robot..."
        threading.Thread(target=self._loop, daemon=True).start()

    def _candidates(self):
        first = []
        saved = (self.load_settings() or {}).get("robot_url")
        if saved:
            first.append(saved)
        first += ["http://opals-robot.local", "http://192.168.4.1"]
        return first

    def find_once(self):
        for url in self._candidates():
            if _is_robot(url):
                return url
        for net in _local_networks():
            hosts = [f"http://{h}" for h in net.hosts()]
            self.status = f"searching {net} ..."
            with concurrent.futures.ThreadPoolExecutor(max_workers=64) as ex:
                for url, ok in zip(hosts, ex.map(_is_robot, hosts)):
                    if ok:
                        return url
        return None

    def _loop(self):
        while True:
            last_ok = getattr(self.nav, "last_ok", 0)
            if self.nav.robot_url and time.time() - last_ok < 8:
                time.sleep(3)
                continue
            url = self.find_once()
            if url:
                if url != self.nav.robot_url:
                    print(f"  [robot] found the ESP32 at {url}")
                self.nav.robot_url = url
                self.status = f"found at {url}"
                st = self.load_settings()
                if st.get("robot_url") != url:
                    st["robot_url"] = url
                    self.save_settings(st)
                if self.on_found:
                    self.on_found(url)
                time.sleep(5)
            else:
                self.status = "robot not found - is it on, and on the same Wi-Fi as the laptop?"
                time.sleep(4)
