"""The tray icon. It is always visible while the app runs, so tracking is never hidden."""
import logging
import webbrowser

from PIL import Image, ImageDraw

log = logging.getLogger("healthguard.tray")


def icon_image(paused=False):
    im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((2, 2, 62, 62), 16, fill="#6b7280" if paused else "#1b3a6b")
    d.ellipse((12, 20, 52, 44), fill="white")
    d.ellipse((24, 24, 40, 40), fill="#6b7280" if paused else "#1b64be")
    d.ellipse((29, 29, 35, 35), fill="white")
    return im


def make_tray(monitor, url, quit_app):
    import pystray
    from pystray import Menu, MenuItem

    def pause(minutes):
        def act(icon, _item):
            monitor.pause(minutes)
            icon.icon = icon_image(monitor.paused)
        return act

    return pystray.Icon("healthguard-ai", icon_image(), "HealthGuard AI", Menu(
        MenuItem("Open dashboard", lambda *_: webbrowser.open(url), default=True),
        MenuItem(lambda _: f"Status: {monitor.status_text}", None, enabled=False),
        Menu.SEPARATOR,
        MenuItem("Pause for 30 minutes", pause(30)),
        MenuItem("Pause for 2 hours", pause(120)),
        MenuItem("Resume", pause(0), enabled=lambda _: monitor.paused),
        Menu.SEPARATOR,
        MenuItem("Quit", lambda *_: quit_app())))
