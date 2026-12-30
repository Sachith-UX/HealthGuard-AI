"""Paths and default settings. Every default can be changed on the Settings page."""
import os
import sys
from pathlib import Path

HOST = "127.0.0.1"
PORT = int(os.environ.get("HEALTHGUARD_PORT", "8765"))
ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = Path(__file__).resolve().parent / "web"
MODEL_PATH = ROOT / "models" / "yolox_tiny.onnx"


def data_dir() -> Path:
    if os.environ.get("HEALTHGUARD_DATA"):
        base = Path(os.environ["HEALTHGUARD_DATA"])
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "HealthGuardAI"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "HealthGuardAI"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "healthguard-ai"
    base.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        base.chmod(0o700)
    return base


DEFAULTS = {
    # Nothing is watched until the person agrees on the welcome screen.
    "consent": False,
    "auto_screen": False,            # turned on by the welcome screen, which explains it
    "autostart": False,
    "camera_enabled": True,
    "camera_index": 0,
    "camera_mode": "balanced",       # balanced = 30 s of every minute, continuous = all the time
    "camera_fov_deg": 65,            # typical webcam; "Set my good posture" corrects for yours
    "sitting_distance_cm": 60,       # how far the person sits when they calibrate
    "calibration": None,
    "mic_enabled": False,            # coughs, sneezes and the wake word. Off until the person turns it on
    # Gemini is off until the person adds their own key
    "gemini_key": "",
    "gemini_model": "gemini-3.5-flash-lite",
    "gemini_daily_limit": 100,
    # Alerts
    "voice_enabled": True,
    "voice_volume": 40,
    "voice_gap_min": 30,
    "alert_gap_min": 8,
    "quiet_start": "22:00",
    "quiet_end": "07:00",
    "eye_break_min": 20,
    "move_break_min": 50,
    "water_gap_min": 90,
    "breakfast_time": "08:00",
    "lunch_time": "12:30",
    "dinner_time": "19:30",
    "phone_limit_min": 15,
    "screen_limit_h": 8,
    "min_distance_cm": 45,
    "min_blinks": 8,
    "disabled_alerts": [],
    "ml_per_drink_seen": 60,
    "water_goal_ml": None,           # None = worked out from the profile
    "retention_days": 365,
    "profile": {
        "name": "", "age": None, "sex": "", "height_cm": None, "weight_kg": None, "waist_cm": None,
        "asian_cutoffs": False, "family_diabetes": False, "high_bp": False, "diabetes": False,
        "smoker": False, "pregnant": False, "fluid_limit": False, "diet": "any",
    },
}
