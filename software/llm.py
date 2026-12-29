"""Local AI for the robot's free conversation - runs on the laptop, no internet.

Uses llama.cpp's small server program (llama-server) with the Qwen3.5 2B model (~1.3 GB),
or Qwen2.5 1.5B if that is what is installed. Both are downloaded once by install_ai.bat into the ai/ folder.
With an NVIDIA graphics card (CUDA build) the whole model runs on the card.

Orders are NOT handled by the AI (the rule system is exact with dishes and prices);
the AI answers everything else: discounts, recommendations, questions, small talk.
"""

import atexit
import glob
import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request

PORT = 8099


class LocalAI:
    def __init__(self, base_dir, enabled=True):
        self.base = base_dir
        self.enabled = enabled
        self.status = "Starting..."
        self.ready = False
        self.model_name = "local AI"
        self._proc = None
        self._lock = threading.Lock()
        if enabled:
            threading.Thread(target=self._start, daemon=True).start()
        else:
            self.status = "AI switched off in config.py (USE_AI = False)"

    # ------------------------------------------------------------ files
    def _find(self):
        ai = os.path.join(self.base, "ai")
        exe = (glob.glob(os.path.join(ai, "**", "llama-server.exe"), recursive=True)
               + glob.glob(os.path.join(ai, "**", "llama-server"), recursive=True))
        models = sorted(glob.glob(os.path.join(ai, "models", "*.gguf")),
                        key=lambda p: (0 if "qwen3.5" in os.path.basename(p).lower() else 1, p))
        exe = sorted(exe, key=lambda p: (0 if os.sep + "llama" + os.sep in p else 1, p))
        return (exe[0] if exe else None), (models[0] if models else None)

    def _start(self):
        exe, model = self._find()
        if not exe or not model:
            self.status = "AI not installed - run install_ai.bat (about 1 GB, once)"
            return
        if self._healthy():                    # already running (e.g. server restarted)
            self.ready, self.status = True, f"{self.model_name} ready"
            return
        name = os.path.basename(model).lower()
        self.model_name = "Qwen3.5 2B" if "qwen3.5-2b" in name else "Qwen2.5 1.5B" if "qwen2.5-1.5b" in name \
            else os.path.basename(model)
        threads = max(2, (os.cpu_count() or 4) - 1)
        cmd = [exe, "-m", model, "--host", "127.0.0.1", "--port", str(PORT),
               "-c", "4096", "-t", str(threads), "-np", "1"]
        gpu = bool(glob.glob(os.path.join(os.path.dirname(exe), "ggml-cuda*")))
        if gpu:
            cmd += ["-ngl", "99"]                       # whole model on the graphics card
            self.model_name += " (graphics card)"
        self.status = f"Loading {self.model_name} (30-60 s the first time)..."
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                          cwd=os.path.dirname(exe), creationflags=flags)
            atexit.register(self.close)
        except Exception as e:
            self.status = f"Could not start the AI: {e}"
            return
        for _ in range(180):
            if self._proc.poll() is not None:
                self.status = ("The AI program stopped. If Windows says a DLL is missing, install "
                               "'Microsoft Visual C++ Redistributable' and restart.")
                return
            if self._healthy():
                self.ready, self.status = True, f"{self.model_name} ready"
                self.ask([{"role": "user", "content": "Hi"}], max_tokens=4)     # warm up
                return
            time.sleep(1)
        self.status = "The AI is taking too long to start (laptop too busy?)"

    def _healthy(self):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=1.5) as r:
                return r.status == 200 and b"ok" in r.read()
        except Exception:
            return False

    # ------------------------------------------------------------ chat
    def ask(self, messages, max_tokens=110, temperature=0.5):
        """Returns the answer text, or None if the AI is not available."""
        if not self.ready:
            return None
        body = json.dumps({"messages": messages, "max_tokens": max_tokens, "temperature": temperature,
                           "top_p": 0.9, "stream": False,
                           "chat_template_kwargs": {"enable_thinking": False}}).encode()   # Qwen3.5: answer directly
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/chat/completions", data=body,
                                     headers={"Content-Type": "application/json"})
        try:
            with self._lock, urllib.request.urlopen(req, timeout=25) as r:
                data = json.loads(r.read())
            text = data["choices"][0]["message"].get("content") or ""
            return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
        except Exception as e:
            print(f"  [ai] error: {e}")
            return None

    def info(self):
        return {"ready": self.ready, "status": self.status, "model": self.model_name}

    def close(self):
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()


class GeminiAI:
    """Google Gemini (internet) instead of the local model - same ask() as LocalAI.

    Free key: https://aistudio.google.com/apikey  ->  config.py  GEMINI_API_KEY = "..."
    Needs internet on the laptop (and, from Syria, possibly a VPN). If Gemini doesn't answer,
    the robot simply says a staff member will help - orders never depend on the AI.
    """

    URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    def __init__(self, cfg):
        self.key = (getattr(cfg, "GEMINI_API_KEY", "") or "").strip()
        models = getattr(cfg, "GEMINI_MODELS", None) or ["gemini-3.5-flash-lite", "gemini-3.8-flash",
                                                         "gemini-2.5-flash-lite", "gemini-2.5-flash"]
        self.models = [m for m in models if m]
        self.model = self.models[0]
        self.model_name = "Gemini"
        self.ready = bool(self.key)
        self.status = "ready (Gemini, internet)" if self.key else "Gemini: no key - put GEMINI_API_KEY in config.py"
        self.last_error = ""
        if self.key:
            threading.Thread(target=self._check, daemon=True).start()

    def _check(self):
        answer = self.ask([{"role": "user", "content": "Say OK"}], max_tokens=5)
        if answer:
            self.status = f"ready ({self.model}, internet)"
        else:
            self.status = f"Gemini not reachable: {self.last_error or 'no answer'} (internet / VPN?)"
        print(f"  AI: {self.status}")

    def info(self):
        return {"ready": self.ready, "status": self.status, "model": f"Gemini ({self.model})"}

    def ask(self, messages, max_tokens=110, temperature=0.5):
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        contents = []
        for m in messages:
            if m["role"] == "system":
                continue
            role = "model" if m["role"] == "assistant" else "user"
            if contents and contents[-1]["role"] == role:
                contents[-1]["parts"][0]["text"] += "\n" + m["content"]
            else:
                contents.append({"role": role, "parts": [{"text": m["content"]}]})
        if not contents or contents[0]["role"] != "user":
            contents.insert(0, {"role": "user", "parts": [{"text": "(guest is listening)"}]})
        body = {"contents": contents,
                "generationConfig": {"maxOutputTokens": max_tokens + 200, "temperature": temperature}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        for model in [self.model] + [m for m in self.models if m != self.model]:
            try:
                req = urllib.request.Request(self.URL.format(model=model), data=json.dumps(body).encode(),
                                             headers={"Content-Type": "application/json",
                                                      "x-goog-api-key": self.key})
                with urllib.request.urlopen(req, timeout=10) as r:
                    data = json.loads(r.read())
                parts = data["candidates"][0]["content"].get("parts", [])
                text = " ".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
                self.model = model
                self.last_error = ""
                return text
            except urllib.error.HTTPError as e:
                detail = e.read()[:300].decode("utf-8", "ignore")
                self.last_error = f"HTTP {e.code}"
                if "location is not supported" in detail.lower() or "user location" in detail.lower():
                    self.last_error = "Gemini is not available from this country (use a VPN)"
                    self.status = "Gemini: " + self.last_error
                    return ""
                if "api key not valid" in detail.lower() or "api_key_invalid" in detail.lower():
                    self.last_error = "the GEMINI_API_KEY is wrong - copy it again from aistudio.google.com/apikey"
                    return ""
                if e.code in (404, 400):        # model name not available -> try the next one
                    continue
                return ""
            except Exception as e:
                self.last_error = str(e)[:80]
                return ""
        return ""
