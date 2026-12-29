# ---------------------------------------------------------------------------
#  Smart Restaurant - settings
# ---------------------------------------------------------------------------

# ----- Robot camera (the "eye" of the robot) --------------------------------
# Pick ONE:
#   "browser"                                -> the robot phone itself: front camera of the phone
#                                               that shows /customer (no extra app)  <- what we use
#   "http://<phone-ip>:8080/video"           -> a phone with the IP Webcam app
#   "http://192.168.1.30:81/stream"          -> ESP32-CAM
#   ""                                       -> no camera
# The phone and the laptop MUST be on the same Wi-Fi (and the phone's VPN off).
CAMERA_URL = "browser"
# You can also change the camera address from the Admin page (Robot camera -> Change).
# That choice is saved in settings.json and wins over this line.

CAMERA_ROTATE = 0          # 0, 90, 180 or 270 if the picture is sideways
CAMERA_MIRRORED = False    # True if left/right are swapped in the picture (front camera)
CAMERA_HFOV_DEG = 70       # horizontal field of view of the camera (used for distance)

RECORD_VIDEO = False       # save the camera to recordings/*.mp4 (off: saves the laptop's processor)
SEGMENT_MINUTES = 10       # start a new video file every N minutes
DETECT_PEOPLE = True       # count people who appear in front of the camera

# ----- ArUco markers (OpenCV DICT_4X4_50) ----------------------------------
# id: (key used by the dashboard buttons, name shown, real printed size in mm)
MARKERS = {
    1: ("table1", "Table 1", 150),
    2: ("table2", "Table 2", 150),
    3: ("table3", "Table 3", 150),
    4: ("reception", "Reception (center)", 150),   # optional: hang it at the door and the robot looks at it while waiting
    5: ("kitchen", "Kitchen", 150),
    6: ("follow", "Waiter (Follow me)", 150),   # <-- set the waiter marker's real size
}

# ----- Robot driving ---------------------------------------------------------
# OPALS.ino joins the restaurant Wi-Fi / phone hotspot (HOME_SSID in the .ino) -> laptop, robot phone and
# robot are on ONE network that has internet. If it can't join, it makes its own Wi-Fi "Mecanum_Robot_Pro".
ROBOT_URL = "auto"         # "auto" = find the robot by itself (restaurant Wi-Fi / hotspot / its own Wi-Fi)
                           # or a fixed address like "http://192.168.1.50"  |  "" = simulation only
ROBOT_PROTOCOL = "mecanum" # "mecanum" = team firmware (/?State=F...) | "simple" = /move?dir=... (firmware/old/esp32_robot.ino)
ROBOT_SAFE_DIST_CM = 10    # same as SAFE_DIST in the ESP32 code (it stops by itself this close to anything)
GUARD_HORN = True          # night guard alarm also sounds the robot's buzzer
STOP_DISTANCE_CM = 60      # stop this far from the ArUco cube (measured by the camera)
FOLLOW_DISTANCE_CM = 50    # keep this distance from the waiter in Follow-me mode
ANGLE_TOLERANCE_DEG = 5    # "facing the marker" means within +-this angle
DRIVE_SPEED = 170          # 100-255 (PWM). The team's manual speed is 220 - slower is safer near tables
TURN_SPEED = 150           # turning with the dashboard arrows
SEARCH_SPEED = 140         # turning on the spot during a trip (too low and the wheels won't move)
SEARCH_TIMEOUT_S = 120     # give up completely after this long

# The restaurant: a SQUARE. The robot waits in the MIDDLE = reception. The 3 tables and the kitchen are in the corners.
# Every job starts in the middle and ends in the middle. To find a corner it turns 45 degrees, looks, turns 45 degrees...
# and remembers where everything was (the next trips go straight there).
# These numbers only have to be roughly right: the robot measures its real speed while it works and corrects them.
SEARCH_STEPS = 8           # directions per full circle (8 = every 45 degrees)
TURN_STEP_S = 0.36         # first guess: seconds for one 45 degree turn
LOOK_S = 0.7               # (old setting: now the robot waits for 2 real pictures, not for a fixed time)
MOVE_CM = 60               # only for the "forward / back" test buttons
MOVE_S = 1.5               # first guess: seconds for MOVE_CM
SEARCH_ROUNDS = 2          # full circles without seeing the target -> give up and tell the staff
CAMERA_DELAY_S = 0.18      # only a first guess: the phone page sends the real age of every picture

# PID steering: keeps the marker in the middle of the picture while driving (OPALS v19 firmware)
PID_KP = 2.4               # correction per degree of error. Robot reacts too lazily -> higher, snakes left-right -> lower
PID_KI = 1.5               # removes a steady pull to one side (one weak motor)
PID_KD = 0.12              # calms the movement down
PID_LIMIT = 60             # strongest steering correction (PWM)

# Obstacles in the way
AVOID_OBSTACLES = True     # True = go around it (looks left and right first)  |  False = only wait until it is gone
AVOID_AFTER_S = 4.0        # first ask politely and wait this long

# ----- Voice (Syrian Arabic + English, works offline) --------------------------
VOICE_INPUT = "browser"    # "browser" = mic of the robot phone (/customer) | "ipwebcam" | "laptop" | "off"
VOICE_AUDIO_URL = ""       # only for "ipwebcam": leave "" = automatic http://<camera-ip>:8080/audio.wav
VOICE_DEFAULT_LANG = "ar"  # greetings + kitchen talk. The robot answers each guest in the language they speak.
WHISPER_MODEL_PATH = "models/whisper-base"    # hearing (install_voice.bat): base = light (8 GB laptops). "models/whisper-small" = better, heavier
WHISPER_DEVICE = "auto"    # "auto" = graphics card (NVIDIA) if possible, else processor | "cpu"
VOICE_AUTO_LANG = False    # False = listen in the robot's current language only (faster, no mistakes). True = detect ar/en every time
USE_EDGE_TTS = True        # Microsoft online voice (free, needs internet on the laptop). No internet -> Piper / phone
EDGE_VOICE_AR = "ar-SY-LaithNeural"  # Syrian man. Woman: "ar-SY-AmanyNeural"
EDGE_VOICE_EN = "en-US-AriaNeural"
PIPER_DIR = "models/piper" # the robot's voice (install_voice.bat)
PIPER_VOICE_AR = "ar_JO-kareem-medium"
PIPER_VOICE_EN = "en_US-amy-medium"
VOICE_SPEED = 1.0          # 1.2 = faster talking, 0.9 = slower
SPEECH_END_PAUSE_S = 0.9   # the guest finished talking after this much silence (higher = never cuts you off)
AI_ENGINE = "gemini"       # who answers free questions (discounts, suggestions, "who are you?"):
                           #   "gemini" = Google Gemini over the internet (free key, light for the laptop)
                           #   "local"  = Qwen3.5 on the laptop (install_ai.bat, needs 16 GB)   |  "off"
GEMINI_API_KEY = ""        # free key: https://aistudio.google.com/apikey  (paste it between the quotes)
GEMINI_MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash-lite", "gemini-2.5-flash"]
USE_AI = True              # False = no AI at all (only the order rules)
CURRENCY_WORD = "Syrian pounds"  # how the robot says the currency (English)
CURRENCY_WORD_AR = "ليرة"  # ... and in Arabic
IDLE_RESET_S = 120         # guest silent this long -> the robot gives up on them and goes back to reception

# ----- Robot senses (awareness.py: only watches, never drives) ------------------
ROBOT_SENSES = True        # notice darkness, a blocked way and a lost link, and react (face, voice, lamp)
DARK_LEVEL = 32            # picture brightness 0-255: darker than this -> the phone screen becomes a lamp
                           # (Admin shows the live number next to the light bulb; raise it to switch on earlier)
BLIND_LEVEL = 9            # still darker than this with the lamp on -> asks for a light and tells the staff
OBSTACLE_ASK_S = 1.0       # blocked this long -> politely asks for the way
OBSTACLE_STAFF_S = 20      # still blocked after this long -> calls the staff

# ----- Robot jobs --------------------------------------------------------------
GREET_ON_PERSON = True     # camera sees a person at reception -> the robot says hello by itself
GREET_PERSON_SECONDS = 1.5 # the person must stay this long (people walking past are ignored)
AUTO_HOME_S = 45           # out at a table and nobody talks for this long -> back to the center by itself (0 = off)
GREET_COOLDOWN_S = 25      # don't greet again right after a guest job finished
SERVE_WAIT_S = 45          # delivering food: wait this long for "thank you" before going back

# ----- Opening hours + night guard -------------------------------------------
OPEN_TIME = "00:00"        # 24h clock
CLOSE_TIME = "00:00"       # midnight. Night guard runs from CLOSE_TIME to OPEN_TIME
GUARD_MODE = "off"        # auto (by the hours) | on | off  - can be changed on the Admin page
GUARD_ALERT_EVERY_S = 20   # at most one alert of each kind every N seconds
MOTION_SENSITIVITY = 0.02  # part of the picture that must change to count as movement (0.02 = 2%)

# ----- Restaurant ------------------------------------------------------------
TABLES = 3                 # number of tables (customer page)
CURRENCY = "ل.س"           # new Syrian pounds
PORT = 5000
USE_HTTPS = True           # needed so Chrome on the phone may use the camera + microphone

DEMO_DATA = True           # first run only: fill the database with sample orders
