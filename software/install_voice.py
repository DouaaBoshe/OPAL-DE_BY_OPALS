"""Installs the robot's offline voice, Arabic + English (once):
  1) Python libraries: faster-whisper (hearing) + piper-tts (speaking)
  2) Whisper "base" model  (~145 MB, light for 8 GB laptops) - Arabic + English
  3) Piper voices: Arabic (ar_JO kareem, ~63 MB) + English (en_US amy, ~63 MB)
No VPN needed: tries several download sources one after another.

    python install_voice.py        (or double-click install_voice.bat)
    python install_voice.py small  (better hearing for strong laptops, ~480 MB)
"""
import os
import subprocess
import sys
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(BASE, "models")
SIZE = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in ("base", "small", "medium") else "base"
MIRRORS = ["https://huggingface.co", "https://hf-mirror.com"]

WHISPER_REPO = f"Systran/faster-whisper-{SIZE}"
WHISPER_FILES = ["config.json", "model.bin", "tokenizer.json", "vocabulary.txt"]
PIPER_REPO = "rhasspy/piper-voices"
PIPER_VOICES = {
    "ar_JO-kareem-medium": "ar/ar_JO/kareem/medium",
    "en_US-amy-medium": "en/en_US/amy/medium",
}


def download(path_in_repo, repo, target, min_size=1000):
    if os.path.isfile(target) and os.path.getsize(target) >= min_size:
        print(f"   {os.path.basename(target)}: already here")
        return True
    for m in MIRRORS:
        url = f"{m}/{repo}/resolve/main/{path_in_repo}"
        try:
            print(f"   {os.path.basename(target)} from {m.split('//')[1]} ...")

            def progress(blocks, size, total):
                if total > 1_000_000:
                    pct = min(100, blocks * size * 100 // total)
                    print(f"\r      {pct}%  ({blocks * size // 1_048_576} of {total // 1_048_576} MB)",
                          end="", flush=True)

            tmp = target + ".part"
            urllib.request.urlretrieve(url, tmp, progress)
            os.replace(tmp, target)
            print()
            if os.path.getsize(target) < min_size:
                raise RuntimeError("file too small")
            return True
        except Exception as e:
            print(f"\n      failed: {e}")
    print(f"   !! could not download {path_in_repo}. In your browser open:\n      "
          f"{MIRRORS[0]}/{repo}/resolve/main/{path_in_repo}\n      and save it as {target}")
    return False


print("1) Installing the voice libraries (faster-whisper, piper-tts)...")
r = subprocess.run([sys.executable, "-m", "pip", "install", "-r", os.path.join(BASE, "requirements.txt"),
                    "faster-whisper>=1.1", "piper-tts>=1.3"])
if r.returncode != 0:
    print("\n!! Could not install the libraries with this Python version.")
    print("   Use Python 3.12 (py -3.12) and run this again.")
    input("Press Enter to close...")
    sys.exit(1)

ok = True
print(f"\n2) Whisper {SIZE} - the robot's ears (Arabic + English)")
wdir = os.path.join(MODELS, f"whisper-{SIZE}")
os.makedirs(wdir, exist_ok=True)
for f in WHISPER_FILES:
    ok &= download(f, WHISPER_REPO, os.path.join(wdir, f), 100_000_000 if f == "model.bin" else 100)

print("\n3) Piper voices - the robot's mouth")
pdir = os.path.join(MODELS, "piper")
os.makedirs(pdir, exist_ok=True)
for name, folder in PIPER_VOICES.items():
    ok &= download(f"{folder}/{name}.onnx", PIPER_REPO, os.path.join(pdir, name + ".onnx"), 10_000_000)
    ok &= download(f"{folder}/{name}.onnx.json", PIPER_REPO, os.path.join(pdir, name + ".onnx.json"), 500)

if SIZE != "base":
    print(f"\n   Remember: in config.py set  WHISPER_MODEL_PATH = \"models/whisper-{SIZE}\"")
print("\nDone! Restart the server (start_windows.bat)." if ok else "\nNot finished - see the messages above.")
if os.name == "nt":
    input("Press Enter to close...")
