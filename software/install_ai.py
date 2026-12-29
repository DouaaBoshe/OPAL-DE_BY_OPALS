"""Installs the robot's local AI (once): llama.cpp + Qwen3.5 2B model (~1.3 GB).
- NVIDIA graphics card found -> the CUDA build (much faster). Otherwise the normal processor build.
- No VPN needed: tries several download sources one after another.

    python install_ai.py      (or double-click install_ai.bat)
"""
import json
import os
import re
import shutil
import subprocess
import urllib.request
import zipfile

BASE = os.path.dirname(os.path.abspath(__file__))
AI = os.path.join(BASE, "ai")
MODELS = os.path.join(AI, "models")
MODEL_FILE = "Qwen3.5-2B-Q4_K_M.gguf"
MODEL_MIN = 1_100_000_000
MODEL_URLS = [
    f"https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/main/{MODEL_FILE}",
    f"https://hf-mirror.com/unsloth/Qwen3.5-2B-GGUF/resolve/main/{MODEL_FILE}",
    f"https://www.modelscope.cn/models/unsloth/Qwen3.5-2B-GGUF/resolve/master/{MODEL_FILE}",
]
RELEASES = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=8"
MARK = os.path.join(AI, "llama", "INSTALLED_FOR_QWEN35.txt")    # old llama.cpp builds can't run Qwen3.5


def download(url, path):
    def progress(blocks, size, total):
        if total > 0:
            pct = min(100, blocks * size * 100 // total)
            print(f"\r   {pct}%  ({blocks * size // 1_048_576} of {total // 1_048_576} MB)", end="", flush=True)
    tmp = path + ".part"
    urllib.request.urlretrieve(url, tmp, progress)
    os.replace(tmp, path)
    print()


def find_server():
    for root, _, files in os.walk(os.path.join(AI, "llama")):
        if "llama-server.exe" in files or "llama-server" in files:
            return root
    return None


def has_nvidia():
    try:
        out = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=10).stdout
        return "GPU" in out
    except Exception:
        return False


os.makedirs(MODELS, exist_ok=True)

# ---------------------------------------------------------------- 1) llama.cpp
print("1) llama.cpp (the program that runs the AI)")
if find_server() and os.path.isfile(MARK):
    print("   already installed")
elif os.name != "nt":
    print("   Not Windows: install llama.cpp yourself (https://github.com/ggml-org/llama.cpp) "
          "and put llama-server inside the ai/llama folder.")
else:
    gpu = has_nvidia()
    print("   NVIDIA graphics card found -> GPU build" if gpu else "   no NVIDIA card -> processor (CPU) build")
    try:
        req = urllib.request.Request(RELEASES, headers={"User-Agent": "SmartRestaurant"})
        with urllib.request.urlopen(req, timeout=30) as r:
            releases = json.loads(r.read())
        picks = []
        for rel in releases:
            names = {a["name"]: a for a in rel.get("assets", [])}
            if gpu:
                main = next((a for n, a in names.items() if re.search(r"bin-win-cuda-12[\d.]*-x64\.zip$", n)
                             and not n.startswith("cudart")), None)
                rt = next((a for n, a in names.items() if re.search(r"^cudart-.*win-cuda-12[\d.]*-x64\.zip$", n)), None)
                if main:
                    picks = [main] + ([rt] if rt else [])
            if not picks:
                main = next((a for n, a in names.items() if re.search(r"bin-win-(cpu|avx2)-x64\.zip$", n)), None)
                if main:
                    picks = [main]
            if picks:
                break
        if not picks:
            raise RuntimeError("no Windows build found in the latest releases")
        shutil.rmtree(os.path.join(AI, "llama"), ignore_errors=True)       # old version out
        for asset in picks:
            zip_path = os.path.join(AI, asset["name"])
            print(f"   downloading {asset['name']} ({asset['size'] // 1_048_576} MB)")
            download(asset["browser_download_url"], zip_path)
            with zipfile.ZipFile(zip_path) as z:
                z.extractall(os.path.join(AI, "llama"))
            os.remove(zip_path)
        server_dir = find_server()
        if server_dir and gpu:          # the CUDA runtime DLLs must sit next to llama-server.exe
            for root, _, files in os.walk(os.path.join(AI, "llama")):
                for f in files:
                    if f.lower().startswith("cu") and f.lower().endswith(".dll") and root != server_dir:
                        shutil.copy2(os.path.join(root, f), server_dir)
        if server_dir:
            with open(MARK, "w") as f:
                f.write(picks[0]["name"])
            print("   installed")
        else:
            print("   !! llama-server.exe not found in the zip")
    except Exception as e:
        print(f"   !! failed: {e}")
        print("   Download it by hand: https://github.com/ggml-org/llama.cpp/releases")
        print("   -> the file ending in  bin-win-cpu-x64.zip  (or bin-win-cuda-12...-x64.zip with an NVIDIA card)")
        print("   -> unzip it into the  ai\\llama  folder.")

# ---------------------------------------------------------------- 2) the model
print(f"\n2) The AI model: Qwen3.5 2B (~1.3 GB, understands Arabic much better)")
target = os.path.join(MODELS, MODEL_FILE)
if os.path.isfile(target) and os.path.getsize(target) > MODEL_MIN:
    print("   already installed")
else:
    for url in MODEL_URLS:
        try:
            print(f"   trying {url.split('/')[2]} ...")
            download(url, target)
            if os.path.getsize(target) < MODEL_MIN:
                raise RuntimeError("file too small - incomplete download")
            print("   installed")
            break
        except Exception as e:
            print(f"\n   failed: {e}")
            if os.path.isfile(target):
                os.remove(target)
    else:
        print("\n!! Could not download the model. Download this file in your browser and put it in")
        print(f"   {MODELS}")
        for u in MODEL_URLS:
            print("   " + u)

ok = find_server() and os.path.isfile(target)
print("\nDone! Restart the server - the AI starts by itself." if ok else "\nNot finished - see the messages above.")
if os.name == "nt":
    input("Press Enter to close...")
