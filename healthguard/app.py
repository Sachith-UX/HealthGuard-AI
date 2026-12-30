"""Starts everything: storage, monitoring, dashboard and tray icon."""
import argparse
import json
import logging
import logging.handlers
import os
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from .config import HOST, PORT, data_dir

URL = f"http://{HOST}:{PORT}/"
log = logging.getLogger("healthguard")


def already_running():
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(URL + "api/hello", timeout=2) as r:
            return json.load(r).get("app") == "healthguard-ai"
    except (OSError, ValueError):
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(prog="healthguard", description="HealthGuard AI")
    ap.add_argument("--background", action="store_true", help="start without opening the dashboard")
    ap.add_argument("--demo", action="store_true", help="explore with invented data, camera off")
    ap.add_argument("--no-tray", action="store_true", help="run without a tray icon")
    args = ap.parse_args(argv)

    if already_running():
        print("HealthGuard AI is already running.")
        if not args.background:
            webbrowser.open(URL)
        return 0

    folder = Path(tempfile.mkdtemp(prefix="healthguard-demo-")) if args.demo else data_dir()
    handlers = [logging.handlers.RotatingFileHandler(folder / "healthguard.log", maxBytes=500_000, backupCount=2)]
    if sys.stderr:                                    # pythonw on Windows has none
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    from waitress.server import create_server

    from .monitor import Monitor
    from .server import create_app
    from .storage import Store
    from .system import desktop_notify
    from .vision import Vision

    store = Store(folder / "healthguard.db")
    tray = None

    def notify(title, message):
        log.info("alert: %s", title)
        desktop_notify(title, message, tray)

    monitor = Monitor(store, Vision(), notify)
    if args.demo:
        from .demo import fill
        fill(store)
        monitor.status_text = "demo"
        monitor.say("Good to see you. This is a demo with invented data. Try: I drank a glass of water.")
        monitor.say("You have been coughing a lot in the last hour. A warm drink may help.", kind="alert")
    try:
        server = create_server(create_app(store, monitor, args.demo), host=HOST, port=PORT, threads=6)
    except OSError as e:
        log.error("Port %s is in use by another program (%s). Set HEALTHGUARD_PORT to another number.", PORT, e)
        return 1
    if not args.demo:
        monitor.start()
    log.info("dashboard at %s", URL)
    if not args.background:
        threading.Timer(1, webbrowser.open, (URL,)).start()

    def quit_app():
        monitor.stop()
        if tray:
            tray.stop()

    if not args.no_tray:
        try:
            from .tray import make_tray
            tray = make_tray(monitor, URL, quit_app)
        except Exception as e:                        # no desktop, or tray support is missing
            log.warning("no tray icon available (%s). Alerts will show in the dashboard only.", e)
    if tray:
        threading.Thread(target=server.run, daemon=True, name="dashboard").start()
        tray.run()                                    # macOS needs the tray on the main thread
    else:
        try:
            server.run()
        except KeyboardInterrupt:
            pass
    monitor.stop()
    if monitor.is_alive():
        monitor.join(5)
    time.sleep(0.1)
    os._exit(0)                                       # the camera and model libraries keep helper threads alive
