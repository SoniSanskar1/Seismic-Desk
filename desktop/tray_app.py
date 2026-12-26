"""
Seismic Desk — Standalone Windows Desktop App + System Tray Companion
======================================================================
Runs Seismic Desk as an installed Windows background application:
  - Runs the FastAPI + UDP + Zero-IP Discovery + ML + PC Automation engine
    continuously in the Windows System Tray (closing the window NEVER stops it!).
  - Opens Seismic Desk inside a clean standalone chromeless desktop app window
    (Edge/Chrome `--app=` mode — no browser tabs or URL bar!).
  - Single-instance aware: clicking the Start Menu or Desktop icon while already
    running simply opens the app window instead of failing on port 8000.
  - System Tray menu: Open Seismic Desk, Actions ON/OFF, Ignore Actions (Pause),
    Launch at Windows Startup, and Quit Seismic Desk.
"""

import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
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

    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=rad,
        fill=(23, 22, 20, 255),
        outline=(56, 52, 48, 255),
        width=border_w,
    )

    cx, cy = size // 2, size // 2
    ring_w = max(1, int(10 * s))
    for r_base, alpha in [(184, 42), (118, 68)]:
        r = int(r_base * s)
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(244, 241, 234, alpha), width=ring_w)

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

    dot_r = max(2, int(22 * s))
    draw.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill=(244, 241, 234, 255))
    return img


def open_app_window(url: str) -> None:
    """
    Open Seismic Desk in a dedicated chromeless Windows app window (Edge/Chrome `--app=` mode).
    Closing this window NEVER stops the Seismic Desk background engine in the System Tray!
    """
    if IS_WINDOWS:
        candidates = [
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
        ]
        for exe in candidates:
            if exe.exists():
                try:
                    profile_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "SeismicDesk" / "AppProfile"
                    profile_dir.mkdir(parents=True, exist_ok=True)
                    subprocess.Popen(
                        [
                            str(exe),
                            f"--app={url}",
                            f"--user-data-dir={profile_dir}",
                            "--window-size=1180,800",
                            "--no-first-run",
                            "--no-default-browser-check",
                        ],
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                    return
                except Exception:
                    pass
    webbrowser.open(url)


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
    except OSError:
        return enabled


def notify_existing_instance(port: int) -> bool:
    """If Seismic Desk is already running in tray, reopen its desktop window and exit cleanly."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.6) as r:
            if r.status == 200:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/desktop/show",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    urllib.request.urlopen(req, timeout=1.0)
                except Exception:
                    open_app_window(f"http://localhost:{port}")
                return True
    except Exception:
        return False
    return False


def wait_for_server(port: int, timeout_s: float = 10.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.5) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.15)


def run_app() -> None:
    parser = argparse.ArgumentParser(description="Seismic Desk — Desktop App")
    parser.add_argument("--port", type=int, default=8000, help="HTTP/WebSocket server port")
    parser.add_argument("--minimized", action="store_true", help="Start silently in System Tray")
    args = parser.parse_args()

    if notify_existing_instance(args.port):
        return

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
    threading.Thread(target=server.run, daemon=True).start()
    wait_for_server(args.port)

    hub.show_window_callback = lambda: open_app_window(url)

    if not args.minimized:
        open_app_window(url)

    def on_open(_icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        open_app_window(url)

    def on_open_browser(_icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        webbrowser.open(url)

    def _post_actions_config(payload: dict) -> None:
        import json as _json
        data = _json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{args.port}/api/actions/config",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=1.5)
        except Exception:
            hub.actions.update_config(payload)

    def on_toggle_arm(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        _post_actions_config({"armed": not hub.actions.armed})
        icon.update_menu()

    def on_toggle_ignore(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        _post_actions_config({"actions_ignored": not hub.actions.actions_ignored})
        icon.update_menu()

    def on_toggle_startup(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        toggle_windows_startup()
        icon.update_menu()

    def on_quit(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        server.should_exit = True
        icon.stop()

    menu_items = [
        pystray.MenuItem("Open Seismic Desk", on_open, default=True),
        pystray.MenuItem("Open in Browser", on_open_browser),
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

    tray_icon = pystray.Icon(
        "Seismic Desk",
        create_tray_icon_image(64),
        title=f"Seismic Desk ({get_lan_ip()})",
        menu=pystray.Menu(*menu_items),
    )
    tray_icon.run()


def main() -> None:
    try:
        run_app()
    except Exception:
        log_dir = Path(os.environ.get("APPDATA", str(Path.home()))) / "SeismicDesk"
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "desktop.log").write_text(traceback.format_exc(), encoding="utf-8")
        raise


if __name__ == "__main__":
    main()
