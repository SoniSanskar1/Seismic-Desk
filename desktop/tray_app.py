"""
Seismic Desk — Background System Tray Desktop App
==================================================
Runs the FastAPI + UDP + Zero-IP Discovery server silently in the background
with a System Tray icon (Windows) / Menu Bar icon (macOS):
  - Double-click / "Open Seismic Desk" -> opens http://localhost:8000
  - Toggle Actions ON/OFF directly from tray
  - Toggle Ignore Actions (Pause Desk) directly from tray
  - Optional "Launch at Windows Startup" registry toggle (no admin required)
  - Cleanly shuts down server & ports on Quit

Run in dev:   python desktop/tray_app.py
Build .exe:   .\desktop\build_windows.ps1
"""

import argparse
import os
from pathlib import Path
import platform
import sys
import threading
import time
import webbrowser

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from PIL import Image, ImageDraw
import pystray
import uvicorn

from server.main import app, get_lan_ip, hub

IS_WINDOWS = platform.system() == "Windows"
STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_APP_NAME = "SeismicDesk"


def create_tray_icon_image(size: int = 256) -> Image.Image:
    """Draw the Seismic Desk brand mark: Matte Carbon squircle + Signal Vermilion wave + Ivory core."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    s = size / 512.0
    pad = max(1, int(16 * s))
    rad = max(4, int(116 * s))
    border_w = max(1, int(8 * s))

    # Matte carbon squircle
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=rad,
        fill=(23, 22, 20, 255),
        outline=(56, 52, 48, 255),
        width=border_w,
    )

    # Subtle concentric seismic rings
    cx, cy = size // 2, size // 2
    ring_w = max(1, int(10 * s))
    for r_base, alpha in [(184, 42), (118, 68)]:
        r = int(r_base * s)
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(244, 241, 234, alpha), width=ring_w)

    # Bold Signal Vermilion (#E04F26) seismic waveform
    raw_pts = [
        (68, 256),
        (150, 256),
        (194, 120),
        (250, 392),
        (304, 158),
        (348, 256),
        (444, 256),
    ]
    pts = [(int(x * s), int(y * s)) for (x, y) in raw_pts]
    line_w = max(2, int(34 * s))
    cap_r = max(1, line_w // 2)
    draw.line(pts, fill=(224, 79, 38, 255), width=line_w, joint="curve")
    for (x, y) in pts:
        draw.ellipse([x - cap_r, y - cap_r, x + cap_r, y + cap_r], fill=(224, 79, 38, 255))

    # Warm alabaster focal dot
    dot_r = max(2, int(22 * s))
    draw.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill=(244, 241, 234, 255))
    return img


def get_startup_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = pythonw if pythonw.exists() else Path(sys.executable)
    script = Path(__file__).resolve()
    return f'"{exe}" "{script}" --minimized'


def is_startup_enabled() -> bool:
    if not IS_WINDOWS:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, STARTUP_APP_NAME)
            return bool(val)
    except OSError:
        return False


def toggle_windows_startup() -> bool:
    if not IS_WINDOWS:
        return False
    import winreg
    enabled = is_startup_enabled()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.DeleteValue(key, STARTUP_APP_NAME)
                return False
            winreg.SetValueEx(key, STARTUP_APP_NAME, 0, winreg.REG_SZ, get_startup_command())
            return True
    except OSError as exc:
        print(f"[Tray] Startup toggle failed: {exc}")
        return enabled


def main() -> None:
    parser = argparse.ArgumentParser(description="Seismic Desk — Background Desktop App")
    parser.add_argument("--port", type=int, default=8000, help="HTTP/WebSocket server port")
    parser.add_argument("--minimized", action="store_true", help="Start silently in tray without opening browser")
    args = parser.parse_args()

    url = f"http://localhost:{args.port}"
    config = uvicorn.Config(
        app=app,
        host="0.0.0.0",
        port=args.port,
        log_config=None,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(config)

    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()

    if not args.minimized:
        def _open_later() -> None:
            time.sleep(1.2)
            webbrowser.open(url)
        threading.Thread(target=_open_later, daemon=True).start()

    def on_open(_icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        webbrowser.open(url)

    def on_toggle_arm(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        hub.actions.update_config({"armed": not hub.actions.armed})
        icon.update_menu()

    def on_toggle_ignore(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        hub.actions.update_config({"actions_ignored": not hub.actions.actions_ignored})
        icon.update_menu()

    def on_toggle_startup(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        toggle_windows_startup()
        icon.update_menu()

    def on_quit(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        server.should_exit = True
        icon.stop()

    menu_items = [
        pystray.MenuItem("Open Seismic Desk", on_open, default=True),
        pystray.MenuItem(f"Wi-Fi IP: {get_lan_ip()}", None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(
            "Actions ON (Armed)",
            on_toggle_arm,
            checked=lambda _it: hub.actions.armed,
        ),
        pystray.MenuItem(
            "Ignore Actions (Pause Desk)",
            on_toggle_ignore,
            checked=lambda _it: hub.actions.actions_ignored,
        ),
        pystray.Menu.SEPARATOR,
    ]
    if IS_WINDOWS:
        menu_items.append(
            pystray.MenuItem(
                "Launch at Windows Startup",
                on_toggle_startup,
                checked=lambda _it: is_startup_enabled(),
            )
        )
    menu_items.append(pystray.MenuItem("Quit Seismic Desk", on_quit))

    icon = pystray.Icon(
        "Seismic Desk",
        create_tray_icon_image(64),
        title=f"Seismic Desk ({get_lan_ip()})",
        menu=pystray.Menu(*menu_items),
    )
    icon.run()


if __name__ == "__main__":
    main()
