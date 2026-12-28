<div align="center">

<img src="docs/images/hero.jpg" alt="OPAL!DE, the smart waiter robot" width="100%">

# OPAL!DE

**A smart waiter robot that greets guests in Syrian Arabic, walks them to a table, takes the order by voice and brings the food.**

A waiter by day, a guard by night.

Python · Flask · OpenCV / ArUco · ESP32-S3 · Gemini Live

[Demo, poster and report (Google Drive)](https://drive.google.com/drive/folders/1qI5AWPCaVOAq3PzklOkFcmBGgo3NJkPS) · [Poster](docs/poster.jpg) · [3D presentation](presentation/) · [Report (Arabic, PDF)](docs/report_full_ar.pdf)

**English** · [العربية](README_AR.md)

</div>

---

## What it does

A restaurant waiter spends most of the shift walking. Opalide takes over the walking, so people can take care of people.

| | |
|---|---|
| **Welcomes guests** | Sees a person at reception, says hello and asks how many they are |
| **Guides them** | Picks a free table and drives there while they follow |
| **Takes the order by voice** | Natural conversation in Syrian Arabic or English, confirms, then sends it to the kitchen |
| **Delivers** | The kitchen calls it, staff put the food on the tray, it drives to the right table |
| **Follows a waiter** | Keeps 50 cm behind a person who carries the "waiter" marker, never drives backwards |
| **Avoids obstacles** | Slows down, stops about 10 cm before anything, looks left and right, drives around it |
| **Guards at night** | Watches the camera after closing time and sends alerts with photos to the manager |

It needs **no LiDAR and no changes to the building**: a phone, printed markers and one ultrasonic sensor are enough.

## Contents

- [The problem](#the-problem)
- [How it works](#how-it-works)
- [Hardware](#hardware)
- [Quick start](#quick-start)
- [The pages](#the-pages)
- [Navigation](#navigation)
- [Conversation](#conversation)
- [Car firmware](#car-firmware)
- [Settings](#settings)
- [API](#api)
- [Repository structure](#repository-structure)
- [Presentation and documents](#presentation-and-documents)
- [Troubleshooting](#troubleshooting)
- [Privacy and security](#privacy-and-security)
- [Limits and next steps](#limits-and-next-steps)
- [Team](#team)

## The problem

- **Rush hours:** orders arrive late when the restaurant is full.
- **Mistakes on the way:** details get lost between the table and the kitchen.
- **Nights without a guard:** a fixed camera does not move, and nobody walks the room after closing.
- **Expensive answers:** commercial service robots cost a lot and often need changes to the building.

Opalide does not replace the waiter. It takes over the walking and leaves the human side of the service to people.

## How it works

Three devices on one Wi-Fi network. The phone is the robot's face, eyes, ears and mouth. The laptop is the brain. The ESP32 moves the wheels and has the last word on safety.

```mermaid
flowchart LR
    subgraph Robot
        PH["Phone<br/>face, camera, microphone, speaker"]
        ESP["ESP32-S3<br/>4 Mecanum wheels, ultrasonic sensor"]
    end
    subgraph Laptop
        SRV["server.py<br/>Flask + SQLite"]
        CAM["camera.py<br/>ArUco markers"]
        NAV["robot_nav.py<br/>navigation + PID"]
    end
    G["Gemini Live"]
    K["Kitchen page"]
    A["Manager page"]

    PH -- "camera pictures" --> CAM
    CAM --> NAV
    NAV -- "V x y r (UDP)" --> ESP
    ESP -- "distance" --> NAV
    PH <-- "voice" --> G
    PH <-- "orders, movement" --> SRV
    SRV <--> NAV
    SRV <-- "live updates" --> K
    SRV <-- "live updates" --> A
```

One guest, from the door to the food:

```mermaid
sequenceDiagram
    actor Guest
    participant R as Opalide
    participant K as Kitchen
    R->>Guest: Welcome! How many are you?
    Guest->>R: Four
    R->>Guest: You are at table 1, follow me
    Note over R: drives to the marker of table 1
    R->>Guest: What would you like to order?
    Guest->>R: Two burgers and a lemonade
    R->>Guest: Two burgers and a lemonade, is that right?
    Guest->>R: Yes
    R->>K: Order for table 1
    Note over R: goes back to reception
    K->>R: Food is ready
    R->>Guest: Your order is here, enjoy!
```

## Hardware

<img src="docs/images/assembly.gif" alt="The robot being assembled part by part" width="640">

| Part | Details |
|---|---|
| Controller | ESP32-S3 |
| Wheels | 4 Mecanum wheels with DC motors: forward, sideways, diagonal, turning on the spot |
| Motor drivers | 2 dual H-bridge drivers (ENA / IN1 / IN2 / IN3 / IN4 / ENB) |
| Distance | HC-SR04 ultrasonic sensor at the front |
| Sound | Buzzer |
| Power | 3 × 18650 lithium batteries and voltage regulators |
| Body | Acrylic chassis; 3D-printed frame, tray, cover and phone holder (Bambu Lab A1) |
| Face, eyes, voice | An Android phone in a holder |
| Brain | A Windows laptop (8 GB of memory is enough, no graphics card needed) |

### Wiring

| ESP32-S3 pin | Goes to |
|---|---|
| 1, 2, 3 | Left driver: ENA, IN1, IN2 (front left wheel) |
| 4, 5, 6 | Left driver: ENB, IN3, IN4 (back left wheel) |
| 7, 8, 9 | Right driver: ENA, IN1, IN2 (back right wheel) |
| 10, 11, 12 | Right driver: ENB, IN3, IN4 (front right wheel) |
| 15 | Buzzer |
| 16 / 21 | Ultrasonic sensor: TRIG / ECHO |

> The ECHO pin of an HC-SR04 gives 5 V when the sensor runs on 5 V, and the ESP32-S3 works with 3.3 V. Use a voltage divider on ECHO.

Wheel directions and speed balance are at the top of `OPALS.ino` (`invLF`, `scaleLF`, ...). If a wheel turns the wrong way, change it there, not in the wiring.

### Markers

Print [`software/markers.pdf`](software/markers.pdf) at **100 %** (not "fit to page"). The black square must measure exactly 15 cm. Dictionary: `DICT_4X4_50`.

| ID | Place |
|---|---|
| 1, 2, 3 | Tables 1, 2, 3 |
| 4 | Reception (optional) |
| 5 | Kitchen |
| 6 | The waiter, for follow-me |

Put the three tables and the kitchen in the corners of a square, each with its marker facing the middle. The robot lives **in the middle**, and that is the reception:

```
table 1 ------------- table 2
   |                     |
   |        robot        |
   |                     |
kitchen ------------- table 3
```

## Quick start

### 1. Car

1. Open `firmware/OPALS/OPALS.ino` in the Arduino IDE and choose your **ESP32-S3** board.
2. Write your Wi-Fi name and password in `HOME_SSID` and `HOME_PASSWORD`. It must be a **2.4 GHz** network with internet; a phone hotspot is fine.
3. Upload. At start-up **one beep** means it joined your Wi-Fi. **Two beeps** mean it could not, so it opened its own network, `Mecanum_Robot_Pro`.

### 2. Laptop (Windows)

1. Install [Python 3.12](https://www.python.org/downloads/) and tick *Add python.exe to PATH*.
2. Write the same Wi-Fi name and password in `software/connect_wifi.bat`.
3. Optional, recommended: run `software/install_voice.bat` once (about 270 MB). The robot can then hear and speak without internet.
4. Double-click `software/start_windows.bat`. It installs the libraries the first time, starts the server and prints the links.

On another system:

```bash
cd software
pip install -r requirements.txt
python server.py
```

If other devices cannot open the pages, allow the port (PowerShell as administrator):

```powershell
netsh advfirewall firewall add rule name="Opalide 5000" dir=in action=allow protocol=TCP localport=5000
```

### 3. Phone on the robot

1. Join the same Wi-Fi and open `https://<laptop-ip>:5000/customer`.
2. The browser warns about the certificate because the laptop makes its own. Choose *Advanced*, then *Proceed*.
3. Tap the face once and allow the camera and the microphone.
4. Open ⚙ and paste a free Gemini key from [Google AI Studio](https://aistudio.google.com/apikey). It is stored on the laptop only.

### 4. Teach it the room

Put the robot in the middle. On the manager page press **هو بالنص هلأ** (it is in the middle now), then **احفظ المكان** (save the place). It turns once, remembers where every marker is and learns how fast it really turns.

No car at hand? Set `ROBOT_URL = ""` in `software/config.py` and everything except the wheels runs as a simulation.

## The pages

| Page | For | Link |
|---|---|---|
| Face | The phone on the robot | `/customer` |
| Menu | Guests | `/menu` |
| Kitchen | Kitchen tablet | `/kitchen` |
| Manager | Manager: live map, camera, driving, sales | `/admin` |
| Advanced | Prices, dishes, statistics, robot tests | `/advanced` |
| Show | A rehearsed show, step by step, from `script.txt` | `/show` |
| Marker check | Tests whether a marker is readable | `/scan` |

<table>
<tr>
<td width="50%"><img src="docs/images/admin.jpg" alt="Manager page"><br><sub>Manager: live map, robot camera, sales</sub></td>
<td width="50%"><img src="docs/images/kitchen.jpg" alt="Kitchen page"><br><sub>Kitchen: new, cooking, ready to deliver</sub></td>
</tr>
<tr>
<td><img src="docs/images/menu.jpg" alt="Menu page"><br><sub>Menu: dishes on a turntable</sub></td>
<td><img src="docs/images/face.jpg" alt="Face of the robot"><br><sub>The face, on the phone</sub></td>
</tr>
</table>

Prices are in new Syrian pounds. Change them on `/advanced`; the menu and the robot use the new price at once.

## Navigation

One rule: **see it, go to it.** Twenty times a second the robot asks what matters most right now, and does only that:

| # | Priority | What it does |
|---|---|---|
| 1 | Safety | The car does not answer: stand still, go on when it is back |
| 2 | Obstacle | Wait and ask politely, then look for a free side and drive around it |
| 3 | Arrive | The marker is 60 cm away: stop |
| 4 | Go | The marker is visible: drive, and steer **while** driving |
| 5 | Recover | The marker disappeared: roll on for a moment, then look where it was last |
| 6 | Search | No idea where it is: turn 45° at a time until it appears |

- **Distance and angle** come from the size and position of the marker in the phone's camera picture.
- **Steering** is a PID controller on the camera angle (`PID_KP`, `PID_KI`, `PID_KD`). It uses the real age of every picture, so Wi-Fi delay does not make it swerve.
- **Self-calibration:** it measures its own turning and driving speed on every trip, and pushes harder when the wheels do not move.
- **Two layers of braking:** the laptop slows down near an obstacle, and the ESP32 stops by itself even when the laptop or the Wi-Fi is gone.

## Conversation

The phone talks to **Gemini Live** directly, voice to voice. If the phone cannot reach Google, the laptop passes the voice on (`gemini_link.py`). If neither can, a built-in rule-based waiter takes over with Whisper for hearing and Piper for speaking.

Gemini does not run the service alone. A step engine in `dashboard/live.html` (`Serve`) keeps the order of things: welcome, party size, table, order, confirmation, kitchen, reception. If the model forgets a step, the page does it. In **work mode** a long answer is cut at the next pause after about 5 seconds, and the robot returns to its question. **Free chat** removes that limit.

Gemini can use these tools:

| Tool | Does |
|---|---|
| `take_to_table` | Chooses a free table and drives there |
| `place_order` | Sends the confirmed order to the kitchen |
| `move_robot` | Goes to a place, stops, or follows the waiter |
| `look_around` | Looks at one picture from the camera |
| `light` | Turns the phone screen into a lamp |

Edit `software/restaurant_info.txt` to tell the robot about your restaurant (opening hours, offers, Wi-Fi). The text in this repository is an example.

## Car firmware

`OPALS.ino` starts softly, so the voltage does not drop and restart the board. It reads the ultrasonic sensor every few hundredths of a second, uses the middle of three readings, and starts braking earlier when the car is faster. It stops when the laptop goes silent.

**HTTP**

```
/?State=F|B|L|R|FL|FR|BL|BR|CW|CCW|S     move, or S = stop
    &Speed=80..255                        speed
    &W=1                                  stop by itself after 1.5 s without a new command
/?State=V&X=..&Y=..&R=..                  smooth driving, each -255..255 (forward, right, clockwise)
/?State=H                                 buzzer
/?State=A                                 drive alone and avoid obstacles
/status                                   {"robot":"OPALS","ver":20,"dist":45,"wifi":"home", ...}
```

**UDP, port 4210** (fast, used while driving)

```
V x y r    ->  D <distance cm> <moving 0/1> <blocked 0/1>
S          ->  stop
```

## Settings

Everything is in `software/config.py`. Restart the server after a change. The ones you will need most:

| Setting | Default | Meaning |
|---|---|---|
| `ROBOT_URL` | `"auto"` | Finds the car by itself. A fixed address also works; `""` = simulation |
| `STOP_DISTANCE_CM` | `60` | How far from a table marker it stops |
| `FOLLOW_DISTANCE_CM` | `50` | Distance to the waiter in follow-me |
| `DRIVE_SPEED` | `170` | Driving power, 100 to 255 |
| `PID_KP` | `2.4` | Swings left and right: lower it. Reacts too slowly: raise it |
| `AVOID_OBSTACLES` | `True` | `False` = only wait until the way is free |
| `AUTO_HOME_S` | `45` | Seconds of silence before it returns to the middle |
| `TABLES` | `3` | Number of tables |
| `OPEN_TIME`, `CLOSE_TIME` | `"00:00"` | Opening hours |
| `GUARD_MODE` | `"off"` | Night guard: `auto`, `on` or `off` |
| `CAMERA_HFOV_DEG` | `70` | The camera's field of view; correct it if distances are wrong |

The 10 cm safety distance is in the car: `SAFE_DIST` in `OPALS.ino`. Keep `ROBOT_SAFE_DIST_CM` in `config.py` the same.

## API

The pages use the same API, so you can use it for your own screens. Main routes:

| Method | Route | |
|---|---|---|
| GET | `/api/menu` | All dishes |
| POST | `/api/orders` | `{"table": 1, "items": [{"id": 5, "qty": 2}], "note": ""}` |
| GET | `/api/orders?active=1` | Open orders |
| POST | `/api/orders/<id>/status` | `{"status": "preparing"}`, then `ready`, `served` |
| GET | `/api/stats` | Sales and visitors of the day |
| GET | `/api/robot` | Position, distance, connection, what it is doing |
| POST | `/api/robot/goto` | `{"target": "table1"}`, `kitchen`, `reception` |
| POST | `/api/robot/stop` | Stop now |
| GET | `/api/stream` | Live events (Server-Sent Events) |
| GET | `/video_feed` | Live camera picture |

## Repository structure

```
software/               the laptop side: server and robot brain
  server.py             web server, database, live updates, HTTPS
  robot_nav.py          navigation, PID steering, obstacles, follow-me
  camera.py             camera, ArUco markers, people counting
  robot_finder.py       finds the car on the network
  voice_agent.py        built-in waiter and the job queue (kitchen first)
  nlu.py                understands orders in Syrian Arabic and English
  voice_input.py        hearing: Whisper
  tts.py                speaking: Edge TTS, Piper without internet
  gemini_link.py        passes Gemini Live through the laptop
  llm.py                text AI for the built-in waiter
  awareness.py          notices darkness, a blocked way, a lost connection
  guard.py              night guard
  showtime.py           show mode, plays script.txt
  menu_data.py          names and keywords of the dishes
  config.py             all settings
  restaurant_info.txt   what the robot may tell guests
  make_markers.py       creates markers.pdf
  *.bat                 start and install with a double-click (Windows)
dashboard/              all web pages, served by software/server.py
  live.html             the face and the conversation (/customer)
  menu.html             guest menu
  kitchen.html          kitchen screen
  admin.html            manager page
  advanced.html         prices, statistics, robot tests
  dishes/               pictures of the dishes
firmware/               the car
  OPALS/OPALS.ino       upload this one
  original/, old/       earlier versions, for reference
presentation/           interactive 3D presentation
docs/                   reports, poster, Arabic guide, pictures
```

Keep `software/` and `dashboard/` next to each other: the server reads the pages from there.

## Presentation and documents

- **3D presentation:** download [`presentation/OPALIDE_3D.html`](presentation/OPALIDE_3D.html) and open it in Chrome or Edge. It is one file and needs no installation. GitHub shows only its code, not the slides.
- **Poster:** [`docs/poster.jpg`](docs/poster.jpg)
- **Report (Arabic):** [full, 11 pages](docs/report_full_ar.pdf) · [summary, 2 pages](docs/report_summary_ar.pdf)
- **User guide (Syrian Arabic):** [`docs/guide_ar.txt`](docs/guide_ar.txt)
- **Demo video:** in the [Google Drive folder](https://drive.google.com/drive/folders/1qI5AWPCaVOAq3PzklOkFcmBGgo3NJkPS)

## Troubleshooting

| Problem | Try |
|---|---|
| Two beeps at start-up | Wrong Wi-Fi name or password, or a 5 GHz network. The car needs 2.4 GHz |
| "Car not connected" | Laptop, phone and car must be on the same network |
| The phone does not ask for camera or microphone | Open the link with `https://`, not `http://` |
| Gemini does not answer | Manager page, **افحص Gemini** tells you why: internet, key, country or free limit |
| Does not see a marker | Check it on `/scan`. More light, print at 100 %, no shiny plastic over it |
| Stops too far from a table | That is `STOP_DISTANCE_CM`, measured by the camera |
| Stops about 20 cm before obstacles | The car still has older firmware. Upload `OPALS.ino` again |
| Swings left and right | Lower `PID_KP` to `1.6` |
| The board restarts when it drives off | The battery is weak. Charge it, or lower `RAMP_UP` in `OPALS.ino` to `600` |

## Privacy and security

- `settings.json` holds the Gemini key. `.gitignore` keeps it out of the repository, together with `certs/`, the order database and all photos and recordings. **Never commit them.**
- If you write the key in `config.py` instead, remove it before every commit.
- The Wi-Fi name and password in `OPALS.ino` and `connect_wifi.bat` are placeholders. Fill in your own on your computer, and do not commit them.
- The car's own fallback network, `Mecanum_Robot_Pro`, has a simple default password in `OPALS.ino`. Change it before real use.
- The server has no login. Run it on a private network only, never open to the internet.
- The robot has a camera and a microphone, and the conversation goes to Google when Gemini is on. Tell your guests.

## Limits and next steps

This is a student prototype, not a commercial product.

- The room is a square with three tables and one kitchen. More tables need new markers and settings.
- It finds places by sight, so it needs light and a free view of the markers.
- One ultrasonic sensor looks forward only. It can miss soft, thin or slanted things. Do not leave the robot alone near stairs or small children.
- Natural conversation needs internet. Without it, only orders and simple questions work.
- Follow-me needs the waiter to carry a marker.

Planned: a full field test in a real restaurant, follow-me without a marker, a charging dock the robot finds by itself, battery level on the manager page, more distance sensors around the body, payment on the robot's screen, and several robots sharing the orders.

## Team

**OPALS**, Damascus University, supervised by the **HMK AI & Robotics Club**.

- **Esraa Ziad Khalaf**, Control Engineering
- **Douaa Abdullah Boshi**, Computers and Automation

*Why the name?* Opalite is a man-made stone that looks like natural opal, just as this robot is man-made and imitates a human waiter.

Built with [Flask](https://flask.palletsprojects.com), [OpenCV](https://opencv.org), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [Piper](https://github.com/OHF-Voice/piper1-gpl), [edge-tts](https://github.com/rany2/edge-tts), [Gemini API](https://ai.google.dev) and [Arduino-ESP32](https://github.com/espressif/arduino-esp32). Developed with help from Claude (Anthropic).
