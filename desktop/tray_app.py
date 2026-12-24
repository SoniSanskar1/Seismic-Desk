"""
Seismic Desk Pro — Background System Tray / Menu Bar Desktop App
=================================================================
Runs the FastAPI + UDP + Zero-IP Discovery server silently in the background
with a System Tray icon (Windows) / Menu Bar icon (macOS):
  - Double-click / "Open Dashboard" -> opens http://localhost:8000
  - Toggle PC/Mac Actions ON/OFF directly from tray
  - Switch Action Profiles (Media, Presentation, Meetings, Developer) from tray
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

# Ensure sys.stdout / sys.stderr are never None in PyInstaller --noconsole mode
# (uvicorn's default logger calls isatty() on stdout/stderr!)
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

# Ensure project root is on sys.path when invoked as `python desktop/tray_app.py`
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from PIL import Image, ImageDraw
import pystray
import uvicorn

from server.main import app, get_lan_ip, hub

IS_WINDOWS = platform.system() == "Windows"
STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_APP_NAME = "SeismicDeskPro"


def create_tray_icon_image(size: int = 64) -> Image.Image:
    """Draw a crisp glowing emerald/cyan Seismic Desk waveform badge."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded dark navy tile
    draw.rounded_rectangle([2, 2, size - 3, size - 3], radius=14, fill=(11, 18, 32, 255), outline=(52, 211, 153, 255), width=3)

    # Seismic pulse line
    pts = [
        (10, size // 2),
        (20, size // 2),
        (26, int(size * 0.22)),
        (35, int(size * 0.78)),
        (43, size // 2),
        (54, size // 2),
    ]
    draw.line(pts, fill=(56, 189, 248, 255), width=4, joint="curve")
    draw.ellipse([23, int(size * 0.18), 29, int(size * 0.28)], fill=(52, 211, 153, 255))
    return img


def get_startup_command() -> str:
    """Command registered in Windows HKCU Run so Seismic Desk launches silently at login."""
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
    parser = argparse.ArgumentParser(description="Seismic Desk Pro — Background Desktop App")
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

    def make_profile_handler(pid: str):
        def _handler(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
            hub.actions.update_config({"active_profile": pid})
            icon.update_menu()
        return _handler

    def on_toggle_startup(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        toggle_windows_startup()
        icon.update_menu()

    def on_quit(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        server.should_exit = True
        icon.stop()

    profile_items = [
        pystray.MenuItem(
            pdata["name"],
            make_profile_handler(pid),
            checked=lambda _it, p=pid: hub.actions.active_profile == p,
            radio=True,
        )
        for pid, pdata in hub.actions.profiles.items()
    ]

    menu_items = [
        pystray.MenuItem("Open Seismic Desk", on_open, default=True),
        pystray.MenuItem(f"Wi-Fi IP: {get_lan_ip()}", None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(
            "Enable Desk Actions",
            on_toggle_arm,
            checked=lambda _it: hub.actions.armed,
        ),
        pystray.MenuItem("Active Profile", pystray.Menu(*profile_items)),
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
        "SeismicDeskPro",
        create_tray_icon_image(64),
        title=f"Seismic Desk Pro ({get_lan_ip()})",
        menu=pystray.Menu(*menu_items),
    )
    icon.run()


if __name__ == "__main__":
    main()
