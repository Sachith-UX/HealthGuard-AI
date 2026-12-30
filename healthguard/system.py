"""Operating system pieces: idle time, call detection, voice and starting at login."""
import ctypes
import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from .config import ROOT

log = logging.getLogger("healthguard.system")
APP = "HealthGuardAI"
_voice = None
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def _run(cmd, timeout=5):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW).stdout


def idle_seconds():
    """Seconds since the last key press or mouse move, or None if the system will not say.

    Only the time is read. Which keys were pressed is never seen.
    """
    try:
        if sys.platform == "win32":
            class Info(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
            info = Info(ctypes.sizeof(Info), 0)
            if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
                return None
            return ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000
        if sys.platform == "darwin":
            m = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', _run(["ioreg", "-c", "IOHIDSystem", "-r", "-d", "1"]))
            return int(m.group(1)) / 1e9 if m else None
        if shutil.which("xprintidle"):
            return int(_run(["xprintidle"]).strip()) / 1000
    except Exception as e:
        log.debug("idle time unavailable: %s", e)
    return None


def on_a_call():
    """True when another app is using the microphone (Windows, and Linux with pactl)."""
    try:
        if sys.platform == "win32":
            return _windows_mic_in_use()
        if sys.platform.startswith("linux") and shutil.which("pactl"):
            return bool(_run(["pactl", "list", "short", "source-outputs"]).strip())
    except Exception as e:
        log.debug("call detection unavailable: %s", e)
    return False


def _windows_mic_in_use():
    import winreg
    base = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"

    def children(path):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
                return [path + "\\" + winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
        except OSError:
            return []

    # Our own microphone use is not a call. A virtual environment starts the base Python, so both names count.
    own = {str(Path(p)).replace("\\", "#").lower() for e in (sys.executable, getattr(sys, "_base_executable", None)) if e
           for p in (Path(e).with_name("python.exe"), Path(e).with_name("pythonw.exe"))}
    for path in children(base) + children(base + r"\NonPackaged"):
        if path.rsplit("\\", 1)[-1].lower() in own:
            continue
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
                start = winreg.QueryValueEx(k, "LastUsedTimeStart")[0]
                stop = winreg.QueryValueEx(k, "LastUsedTimeStop")[0]
            if start and stop == 0:          # Windows writes 0 while the microphone is open
                return True
        except OSError:
            continue
    return False


def speaking():
    """True while our own voice is playing."""
    return _voice is not None and _voice.poll() is None


def speak(text, volume=40):
    """Uses the voice built into the computer. Returns at once."""
    global _voice
    volume = max(0, min(100, int(volume)))
    env = {**os.environ, "HG_TEXT": text, "HG_VOLUME": str(volume)}
    if sys.platform == "win32":
        script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  "$s.Volume = [int]$env:HG_VOLUME; $s.Speak($env:HG_TEXT)")
        cmd = ["powershell", "-NoProfile", "-Command", script]
    elif sys.platform == "darwin":
        cmd = ["say", f"[[volm {volume / 100}]] {text}"]
    elif shutil.which("espeak-ng") or shutil.which("espeak"):
        cmd = [shutil.which("espeak-ng") or shutil.which("espeak"), "-a", str(volume * 2), text]
    elif shutil.which("spd-say"):
        cmd = ["spd-say", "-i", str(volume * 2 - 100), text]
    else:
        return False
    try:
        if speaking():
            _voice.terminate()                    # the newest message matters most
        _voice = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        return True
    except OSError as e:
        log.warning("voice unavailable: %s", e)
        return False


def desktop_notify(title, message, tray=None):
    """Shows a desktop notification. Returns False when none could be shown."""
    try:
        if sys.platform.startswith("linux") and shutil.which("notify-send"):
            subprocess.Popen(["notify-send", "-a", "HealthGuard AI", "--", title, message],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        if sys.platform == "darwin":
            script = "on run a\ndisplay notification (item 2 of a) with title (item 1 of a)\nend run"
            subprocess.Popen(["osascript", "-e", script, title, message],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        if tray:
            tray.notify(message[:250], title[:60])
            return True
    except Exception as e:
        log.warning("notification failed: %s", e)
    return False


# Start at login ---------------------------------------------------------------
def launch_command():
    exe = Path(sys.executable)
    if sys.platform == "win32" and exe.with_name("pythonw.exe").exists():
        exe = exe.with_name("pythonw.exe")       # no console window
    return [str(exe), str(ROOT / "run.py"), "--background"]


def _autostart_file():
    if sys.platform == "darwin":
        return Path.home() / "Library" / "LaunchAgents" / "ai.healthguard.app.plist"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "autostart" / "healthguard-ai.desktop"


def set_autostart(on):
    if sys.platform == "win32":
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
            if on:
                winreg.SetValueEx(k, APP, 0, winreg.REG_SZ, subprocess.list2cmdline(launch_command()))
            else:
                try:
                    winreg.DeleteValue(k, APP)
                except FileNotFoundError:
                    pass
        return
    path = _autostart_file()
    if not on:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        args = "".join(f"<string>{escape(a)}</string>" for a in launch_command())
        path.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
            '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict><key>Label</key>'
            f"<string>ai.healthguard.app</string><key>ProgramArguments</key><array>{args}</array>"
            "<key>RunAtLoad</key><true/></dict></plist>\n")
    else:
        cmd = " ".join('"' + a.replace("\\", "\\\\").replace('"', '\\"') + '"' for a in launch_command())
        path.write_text(f"[Desktop Entry]\nType=Application\nName=HealthGuard AI\nExec={cmd}\nTerminal=false\n")
