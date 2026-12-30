# HealthGuard AI

A private health companion for people who work at a screen. An AI agent looks for visible signs on your eyes and face skin through the webcam, live and quietly during the day, and tells you which check-up to ask for. It also notices drinks, meals, coughs and habits, shows them on a 3D body, and talks to you when it is time to drink, eat, stand up or rest your eyes.

![The Today page, showing demo data](docs/dashboard.png)

> **Experimental, and not a medical device.** The screening misses real problems and raises false alarms. It never gives a diagnosis, and "nothing found" does not mean you are healthy. If you feel unwell, see a doctor. In an emergency, call your local emergency number.

## Install

You need a webcam, about 2 GB of free disk space, 64-bit Windows 10/11, macOS 11+, or Linux, and [Python 3](https://www.python.org/downloads/). Internet is needed only for the installation. Windows on ARM and Linux on ARM are not supported.

| | Windows | macOS and Linux |
|---|---|---|
| 1. Install | Double-click `install.bat` | Run `./install.sh` in a terminal |
| 2. Start | Double-click `start.bat` | Run `./start.sh` |

The dashboard opens at http://127.0.0.1:8765. Read the welcome page, agree to camera use, then:

1. Fill in **About you** on the Settings page.
2. Open **Check-up**, sit well and choose **Save my good posture**.

To explore with invented data and no camera: `start.bat --demo` or `./start.sh --demo`.

### Running in the background

Closing the browser tab does not stop HealthGuard. It keeps running with an icon in the system tray (Windows), menu bar (macOS) or panel (Linux). Leave **Start when I sign in** ticked and it also starts by itself after a restart. Use the icon to open the dashboard, pause or quit. Nothing can be tracked while the computer is off or asleep.

Do not move the folder after turning on start at sign-in. If you do, untick and tick the setting again.

## The Today page

- **Live camera.** See what the computer sees: face points, shoulders, cups, food and phone. It is live while the page is open.
- **3D body.** Shaped by your height, weight and sex. Body parts glow when something needs attention, the suit fills up as you drink, and the body slouches when you do. Drag to turn it, and choose a part to move closer. **Put my face on the body** adds your face from one picture.
- **Guardian.** An assistant you can type to, or call with "Hey Guardian": *I drank a glass of water*, *I had rice for lunch*, *how am I doing*, *pause for 30 minutes*. It greets you, and asks about meals and drinks at the right time.
- **Next up.** What is due next: a drink, a meal, standing up or resting your eyes.

The microphone, watching all the time, your face and Gemini are off until you turn them on at the top of the page.

### Gemini (optional)

Without it, HealthGuard notices drinks and simple meals but cannot name most food. With your own free key from [Google AI Studio](https://aistudio.google.com/apikey), Gemini names what you eat and drink, and Guardian can chat. Free limits differ per model, and [Google AI Studio](https://aistudio.google.com/rate-limit) shows yours.

## Live health screening

![The live screening page](docs/screening.png)

Open **Check-up** and choose **Start screening**. The agent tells you how to sit, checks both eyes, forehead and cheeks over many frames, shows what it noticed, asks a few questions, and tells you how soon to see someone and which test to ask for.

| Sign | Looks like | Noticed, of 100 | Named correctly, of 100 | Test photos |
|---|---|---|---|---|
| Red or irritated eye | Conjunctivitis, inflammation | 74 | 52 | 162 |
| Cloudy pupil | Cataract | 100 | 100 | 22 |
| Patch on the white of the eye | Pterygium, pinguecula | 94 | 89 | 53 |
| Swollen eyelid | Stye, blepharitis | 81 | 71 | 58 |
| Yellow patch near the eyelid | Xanthelasma, linked to cholesterol | 84 | 82 | 44 |
| Spots | Acne | 85 | 59 | 131 |
| Red skin | Rosacea, eczema | 85 | 68 | 303 |
| Dark patches | Melasma, sun spots | 71 | 57 | 75 |

It also measures whether the two sides of the face are even, from face points and not from a trained model.

These numbers come from photos the models never saw, made to look like webcam pictures. Most were close-ups, so **expect lower accuracy in real use**. False alarms: 3.7 of 100 on 191 ordinary faces for eyes, and 15 of 100 on 54 older, wrinkled faces for skin.

With the quiet daily check on, the same models look for a few seconds every 10 minutes at most. You hear about a sign only if it shows on two days out of three.

It does **not** check moles or skin cancer, tongue, hair, nails, or illnesses such as diabetes or anaemia from your face. You can train your own models, see [training/README.md](training/README.md).

## What it tracks

| What | How | Accuracy |
|---|---|---|
| Screen time and breaks | Face in view, or keyboard or mouse used in the last minute | Good |
| Blink rate, long eye closures, yawns | 478 face points, compared with your own open eyes | Fair. Glasses glare and low light reduce it |
| Distance from the screen | Apparent size of the iris | Fair, better after saving your posture |
| Slouching, head tilt | Head and shoulder points against your saved posture | Fair |
| Phone use | Phone visible to the camera | Rough. It cannot read the phone's own screen time |
| Drinks | Cup or bottle held at the mouth | Rough. The amount is a guess, so use **Add glass of water** too |
| Meals | Hand to mouth several times, with food or cutlery in view. Gemini, if on, confirms and names the food | Rough. Eating with nothing in view needs Gemini. Tell Guardian what it missed |
| Coughs and sneezes | Sound, with YAMNet | Fair. In 40 recordings each, it caught 34 with coughs and 27 with sneezes. Laughing and heavy breathing can count as coughs |
| Sleep | Time away overnight, unless you tell Guardian | An upper limit, not a measurement |
| Exercise | Tell Guardian, or add it | Depends on you |
| Eye and cheek colour | Compared with your own earlier screenings in similar light | Trend only |
| Skin, tongue, hair, nails, energy | Questions you answer | Depends on you |

Read [how it works and its limits](docs/HOW_IT_WORKS.md) for the models, the guidelines and the reasons behind these choices.

## When it speaks up

Reminders come at most once every 8 minutes, and one at a time. The voice covers only the more important ones, at most every 30 minutes and at low volume. Everything is held while you are on a call (detected on Windows, and on Linux with PulseAudio or PipeWire), and quiet hours start at 22:00. On macOS calls cannot be detected, so pause from the menu bar icon. All of this can be changed in Settings.

## Privacy

- Screening results are saved as names and scores. The close-up pictures you see on the results page are never saved.
- Frames and sound are analysed in memory and thrown away. The only picture ever saved is the face for the 3D body, if you take one. Remove it in Settings.
- Without Gemini, nothing is sent anywhere. The dashboard only answers to your own computer.
- With Gemini on, one picture goes to Google when you seem to eat or drink, at most once a minute. The upper half of each face it finds is covered, but the room is visible, and a face it misses is not covered. Questions to Guardian that are not everyday commands go too. Readings, screening results and sound are never sent. On the free plan, Google may use what it gets to improve its products, and people may review it.
- The Gemini key is stored in the same local file, and is left out of exports.
- Readings are stored in a local file that is not encrypted, so use a password on your computer account:
  - Windows: `%LOCALAPPDATA%\HealthGuardAI`
  - macOS: `~/Library/Application Support/HealthGuardAI`
  - Linux: `~/.local/share/healthguard-ai`
- You can export or delete everything in Settings.

Install it only on your own computer, or with the clear agreement of the person who uses it. Tracking someone's health without their knowledge is harmful, and illegal in many places.

## If something goes wrong

| Problem | Try this |
|---|---|
| Camera unavailable | Close other apps using it. Windows: Settings > Privacy & security > Camera, allow desktop apps. macOS: System Settings > Privacy & Security > Camera, allow Terminal or Python |
| Wrong camera | Change **Camera number** in Settings to 1 or 2 |
| No tray icon on Linux | GNOME needs an AppIndicator extension. The dashboard still works |
| No notifications | Allow them in system settings. Linux needs `notify-send` (package `libnotify-bin`) |
| No voice on Linux | `sudo apt install espeak-ng` |
| Port in use | Set `HEALTHGUARD_PORT` to another number, such as 8790 |
| Anything else | Read `healthguard.log` in the data folder above |

## For developers

```
healthguard/
  app.py       start-up, single instance, tray and server
  monitor.py   the once-a-minute background loop
  assistant.py Guardian: everyday commands and conversation
  ears.py      microphone: coughs, sneezes and the wake word
  brain.py     Gemini, only with your own key
  avatar.py    the face for the 3D body, and covering faces
  vision.py    camera and AI models
  signals.py   face, body and object positions into readings
  screening.py the live agent, its questions and advice
  regions.py   how eyes and skin are cut out, shared with training
  rules.py     when to remind, and when to stay quiet
  health.py    check-ups, food, movement, personal baseline
  storage.py   SQLite
  server.py    local dashboard API
  system.py    idle time, call detection, voice, start at login
  web/         dashboard (plain HTML, CSS and JavaScript)
models/        YOLOX-Tiny object detector, the eye and skin models, sound and speech
training/      clean the data, train and test the models
tests/
```

Run the tests on macOS or Linux:

```
.tools/bin/uv pip install --python .venv/bin/python -r requirements-dev.txt
.venv/bin/python -m pytest
```

On Windows:

```
.tools\Scripts\uv pip install --python .venv\Scripts\python.exe -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

To put this project on GitHub, follow [docs/GITHUB.md](docs/GITHUB.md).

## Licence

The code is MIT licensed. YOLOX, MediaPipe, YAMNet and the Vosk speech model are Apache 2.0. The 3D body comes from MakeHuman (CC0), and three.js is MIT. **The eye and skin models are for learning and research only**: the photos they were trained on have no stated licence. Train again on licensed photos before selling a product. The Bricolage Grotesque and Atkinson Hyperlegible fonts have their licences in `healthguard/web/fonts`.
