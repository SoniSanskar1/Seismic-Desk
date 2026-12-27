"""
Seismic Desk — Graphical Windows Setup Wizard ("Seismic Desk Setup.exe")
=========================================================================
Clean, transparent per-user Windows installer with:
  - Custom Install Location input + native Windows "Browse…" folder picker
  - Live Required vs. Available disk space indicator
  - Clear component summary (Desktop App, System Tray Engine, Uninstaller)
  - Progress bar, Desktop/Start Menu/Startup options, and Installed Apps registration
  - Silent & custom-directory CLI support for seamless in-app auto-updates:
      SeismicDesk-Windows-Setup.exe --silent [--install-dir "D:\\Apps\\Seismic Desk"] [--no-launch]
"""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import winreg

APP_NAME = "Seismic Desk"
APP_VERSION = "2.5.0"
PUBLISHER = "Seismic Desk"
UNINSTALL_REG = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\SeismicDesk"
STARTUP_REG = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_KEY = "SeismicDesk"


def resource_path(rel: str) -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / rel
    return Path(__file__).resolve().parent.parent / rel


def default_install_dir() -> Path:
    # If already installed previously, reuse the user's chosen InstallLocation!
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_REG, 0, winreg.KEY_READ) as k:
            existing, _ = winreg.QueryValueEx(k, "InstallLocation")
            if existing and str(existing).strip():
                return Path(str(existing).strip())
    except OSError:
        pass
    local_app = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    return local_app / "Programs" / APP_NAME


def create_shortcut(lnk_path: Path, target_exe: Path, icon_path: Path, description: str) -> None:
    lnk_path.parent.mkdir(parents=True, exist_ok=True)
    ps = (
        f'$ws = New-Object -ComObject WScript.Shell; '
        f'$s = $ws.CreateShortcut("{lnk_path}"); '
        f'$s.TargetPath = "{target_exe}"; '
        f'$s.WorkingDirectory = "{target_exe.parent}"; '
        f'$s.IconLocation = "{icon_path},0"; '
        f'$s.Description = "{description}"; '
        f'$s.Save()'
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def perform_install(
    *,
    install_dir: Path,
    create_desktop: bool,
    create_start_menu: bool,
    auto_startup: bool,
    launch_after: bool,
    on_progress,
) -> Path:
    install_dir = Path(str(install_dir).strip())
    if not str(install_dir):
        raise ValueError("Please choose a valid installation folder.")
    install_dir.mkdir(parents=True, exist_ok=True)

    on_progress(12, "Stopping any running Seismic Desk instance…")
    subprocess.run(
        ["taskkill", "/F", "/IM", "Seismic Desk.exe"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    subprocess.run(
        ["taskkill", "/F", "/IM", "SeismicDesk.exe"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    time.sleep(0.4)

    on_progress(35, f"Copying Seismic Desk v{APP_VERSION} to {install_dir}…")
    src_exe = resource_path("dist/Seismic Desk.exe")
    src_ico = resource_path("desktop/seismic_desk.ico")
    dst_exe = install_dir / "Seismic Desk.exe"
    dst_ico = install_dir / "seismic_desk.ico"

    shutil.copy2(src_exe, dst_exe)
    shutil.copy2(src_ico, dst_ico)

    on_progress(60, "Writing uninstaller & app shortcuts…")
    desktop_lnk = Path.home() / "Desktop" / f"{APP_NAME}.lnk"
    start_menu_lnk = (
        Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
        / "Microsoft" / "Windows" / "Start Menu" / "Programs" / f"{APP_NAME}.lnk"
    )
    uninstall_bat = install_dir / "uninstall.bat"
    uninstall_bat.write_text(
        "@echo off\r\n"
        "taskkill /F /IM \"Seismic Desk.exe\" >nul 2>&1\r\n"
        f"del /F /Q \"{desktop_lnk}\" >nul 2>&1\r\n"
        f"del /F /Q \"{start_menu_lnk}\" >nul 2>&1\r\n"
        f"reg delete \"HKCU\\{STARTUP_REG}\" /v \"{STARTUP_KEY}\" /f >nul 2>&1\r\n"
        f"reg delete \"HKCU\\{UNINSTALL_REG}\" /f >nul 2>&1\r\n"
        f"start /b \"\" cmd /c \"ping 127.0.0.1 -n 2 >nul & rmdir /S /Q \\\"{install_dir}\\\"\"\r\n",
        encoding="utf-8",
    )

    if create_start_menu:
        on_progress(72, "Creating Windows Start Menu shortcut…")
        create_shortcut(start_menu_lnk, dst_exe, dst_ico, "Seismic Desk — Smart Surface Controller")

    if create_desktop:
        on_progress(80, "Creating Desktop shortcut…")
        create_shortcut(desktop_lnk, dst_exe, dst_ico, "Seismic Desk — Smart Surface Controller")

    if auto_startup:
        on_progress(88, "Enabling Launch at Windows Startup…")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, STARTUP_REG) as k:
            winreg.SetValueEx(k, STARTUP_KEY, 0, winreg.REG_SZ, f'"{dst_exe}" --minimized')

    on_progress(94, "Registering Seismic Desk in Windows Installed Apps…")
    size_kb = max(1, dst_exe.stat().st_size // 1024)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_REG) as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
        winreg.SetValueEx(k, "Publisher", 0, winreg.REG_SZ, PUBLISHER)
        winreg.SetValueEx(k, "InstallLocation", 0, winreg.REG_SZ, str(install_dir))
        winreg.SetValueEx(k, "DisplayIcon", 0, winreg.REG_SZ, str(dst_ico))
        winreg.SetValueEx(k, "UninstallString", 0, winreg.REG_SZ, f'cmd /c "{uninstall_bat}"')
        winreg.SetValueEx(k, "EstimatedSize", 0, winreg.REG_DWORD, int(size_kb))
        winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)

    on_progress(100, "Installation complete!")
    if launch_after:
        # Launch cleanly detached via Windows Shell (avoids inheriting PyInstaller _MEIPASS env)
        os.startfile(str(dst_exe))

    return dst_exe


def _parse_cli_install_dir(argv: list[str]) -> Path:
    for i, arg in enumerate(argv):
        if arg == "--install-dir" and i + 1 < len(argv):
            return Path(argv[i + 1])
        if arg.startswith("--install-dir="):
            return Path(arg.split("=", 1)[1])
    return default_install_dir()


def _format_space_hint(path_str: str) -> str:
    src_exe = resource_path("dist/Seismic Desk.exe")
    req_mb = (src_exe.stat().st_size / (1024 * 1024)) if src_exe.exists() else 75.0
    try:
        p = Path(path_str.strip() or str(default_install_dir()))
        anchor = p if p.exists() else p.parent
        while not anchor.exists() and anchor != anchor.parent:
            anchor = anchor.parent
        free_gb = shutil.disk_usage(anchor).free / (1024 ** 3)
        return f"Required space: ~{req_mb:.0f} MB   •   Available on {anchor.drive or 'drive'}: {free_gb:.1f} GB"
    except Exception:
        return f"Required space: ~{req_mb:.0f} MB"


def main() -> None:
    if "--silent" in sys.argv:
        target = _parse_cli_install_dir(sys.argv)
        perform_install(
            install_dir=target,
            create_desktop=True,
            create_start_menu=True,
            auto_startup=True,
            launch_after="--no-launch" not in sys.argv,
            on_progress=lambda pct, msg: print(f"[Setup {pct}%] {msg}"),
        )
        print("[Setup] Installed successfully!")
        return

    root = tk.Tk()
    root.title(f"Seismic Desk Setup — v{APP_VERSION}")
    root.geometry("560x490")
    root.resizable(False, False)
    root.configure(bg="#F4F1EA")

    # Center window cleanly on screen
    root.update_idletasks()
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"560x490+{(sw - 560) // 2}+{(sh - 490) // 2}")

    ico = resource_path("desktop/seismic_desk.ico")
    if ico.exists():
        try:
            root.iconbitmap(str(ico))
        except Exception:
            pass

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure("Seismic.Horizontal.TProgressbar", troughcolor="#DCD5C9", background="#E04F26", thickness=8)

    # Top Branded Banner
    hdr = tk.Frame(root, bg="#171614", height=90)
    hdr.pack(fill="x")
    hdr.pack_propagate(False)

    # Minimal drawn logo badge inside header
    badge = tk.Canvas(hdr, width=48, height=48, bg="#171614", highlightthickness=0)
    badge.place(x=24, y=21)
    badge.create_rectangle(4, 4, 44, 44, fill="#24221F", outline="#3C3832", width=2)
    badge.create_line(9, 24, 16, 24, 20, 12, 25, 36, 30, 16, 34, 24, 39, 24, fill="#E04F26", width=3, smooth=True)
    badge.create_oval(22, 21, 28, 27, fill="#F3EFE7", outline="")

    tk.Label(hdr, text="Seismic Desk Setup", fg="#F3EFE7", bg="#171614", font=("Segoe UI", 17, "bold")).place(x=84, y=18)
    tk.Label(
        hdr,
        text=f"Version {APP_VERSION}  •  Smart Surface Desktop App + System Tray Engine",
        fg="#A8A29E",
        bg="#171614",
        font=("Segoe UI", 9),
    ).place(x=84, y=50)

    body = tk.Frame(root, bg="#F4F1EA", padx=26, pady=18)
    body.pack(fill="both", expand=True)

    # What will be installed (clear summary card)
    info_box = tk.Frame(body, bg="#FCFBF8", highlightbackground="#DCD5C9", highlightthickness=1, padx=12, pady=10)
    info_box.pack(fill="x", pady=(0, 14))
    tk.Label(info_box, text="What this installer sets up:", fg="#171614", bg="#FCFBF8", font=("Segoe UI", 9, "bold")).pack(anchor="w")
    tk.Label(
        info_box,
        text="• Standalone Seismic Desk desktop window & always-on Windows System Tray engine\n"
             "• Built-in Uninstaller registered in Windows Settings → Installed Apps (no admin needed)",
        fg="#6C675E",
        bg="#FCFBF8",
        justify="left",
        font=("Segoe UI", 8.5),
    ).pack(anchor="w", pady=(3, 0))

    # Editable Install Destination + Browse Button
    tk.Label(body, text="Install Folder:", fg="#171614", bg="#F4F1EA", font=("Segoe UI", 9.5, "bold")).pack(anchor="w")
    dir_row = tk.Frame(body, bg="#F4F1EA")
    dir_row.pack(fill="x", pady=(5, 3))

    dir_var = tk.StringVar(value=str(default_install_dir()))
    dir_entry = tk.Entry(
        dir_row,
        textvariable=dir_var,
        bg="#FCFBF8",
        fg="#171614",
        relief="solid",
        bd=1,
        font=("Consolas", 9.5),
    )
    dir_entry.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))

    space_var = tk.StringVar(value=_format_space_hint(dir_var.get()))

    def refresh_space(*_args) -> None:
        space_var.set(_format_space_hint(dir_var.get()))

    dir_var.trace_add("write", refresh_space)

    def on_browse() -> None:
        initial = dir_var.get().strip() or str(default_install_dir())
        picked = filedialog.askdirectory(
            parent=root,
            title="Choose Installation Folder for Seismic Desk",
            initialdir=initial if Path(initial).exists() else str(Path.home()),
        )
        if picked:
            p = Path(picked)
            if p.name.lower() != APP_NAME.lower():
                p = p / APP_NAME
            dir_var.set(str(p))

    btn_browse = tk.Button(
        dir_row,
        text="Browse…",
        command=on_browse,
        bg="#EAE5DC",
        fg="#171614",
        activebackground="#DCD5C9",
        relief="solid",
        bd=1,
        font=("Segoe UI", 9, "bold"),
        padx=14,
        pady=5,
        cursor="hand2",
    )
    btn_browse.pack(side="right")

    tk.Label(body, textvariable=space_var, fg="#6C675E", bg="#F4F1EA", font=("Segoe UI", 8.5)).pack(anchor="w", pady=(0, 12))

    # Options
    tk.Label(body, text="Options:", fg="#171614", bg="#F4F1EA", font=("Segoe UI", 9.5, "bold")).pack(anchor="w", pady=(0, 2))
    var_desktop = tk.BooleanVar(value=True)
    var_start = tk.BooleanVar(value=True)
    var_startup = tk.BooleanVar(value=True)
    var_launch = tk.BooleanVar(value=True)

    for text, var in [
        ("Create a Desktop shortcut", var_desktop),
        ("Add Seismic Desk to Windows Start Menu", var_start),
        ("Launch silently in System Tray at Windows Startup", var_startup),
        ("Open Seismic Desk immediately after installation", var_launch),
    ]:
        tk.Checkbutton(
            body,
            text=text,
            variable=var,
            bg="#F4F1EA",
            fg="#171614",
            activebackground="#F4F1EA",
            selectcolor="#FCFBF8",
            font=("Segoe UI", 9.5),
        ).pack(anchor="w", pady=1)

    # Progress & Status
    progress_bar = ttk.Progressbar(body, style="Seismic.Horizontal.TProgressbar", maximum=100, mode="determinate")
    progress_bar.pack(fill="x", pady=(14, 5))

    status_var = tk.StringVar(value="Ready to install. Choose a folder above and click Install.")
    tk.Label(body, textvariable=status_var, fg="#6C675E", bg="#F4F1EA", font=("Segoe UI", 9)).pack(anchor="w")

    # Bottom Action Row
    btn_row = tk.Frame(body, bg="#F4F1EA")
    btn_row.pack(fill="x", side="bottom", pady=(12, 0))

    btn_cancel = tk.Button(
        btn_row,
        text="Cancel",
        command=root.destroy,
        bg="#EAE5DC",
        fg="#171614",
        activebackground="#DCD5C9",
        relief="flat",
        font=("Segoe UI", 9.5, "bold"),
        padx=16,
        pady=8,
        cursor="hand2",
    )
    btn_cancel.pack(side="left")

    btn_install = tk.Button(
        btn_row,
        text="Install Seismic Desk",
        bg="#E04F26",
        fg="#FFFFFF",
        activebackground="#C5411D",
        activeforeground="#FFFFFF",
        relief="flat",
        font=("Segoe UI", 10, "bold"),
        padx=20,
        pady=8,
        cursor="hand2",
    )
    btn_install.pack(side="right")

    def on_install_click() -> None:
        chosen_dir = dir_var.get().strip()
        if not chosen_dir:
            messagebox.showwarning("Choose Folder", "Please select a valid installation folder.")
            return

        btn_install.config(state="disabled", text="Installing…")
        btn_browse.config(state="disabled")
        btn_cancel.config(state="disabled")
        dir_entry.config(state="disabled")

        def update_ui(pct: int, msg: str) -> None:
            def _apply() -> None:
                progress_bar["value"] = pct
                status_var.set(msg)
            root.after(0, _apply)

        def worker() -> None:
            try:
                installed_exe = perform_install(
                    install_dir=Path(chosen_dir),
                    create_desktop=var_desktop.get(),
                    create_start_menu=var_start.get(),
                    auto_startup=var_startup.get(),
                    launch_after=var_launch.get(),
                    on_progress=update_ui,
                )

                def done() -> None:
                    messagebox.showinfo(
                        "Seismic Desk Installed",
                        f"Seismic Desk v{APP_VERSION} was installed cleanly to:\n{installed_exe.parent}\n\n"
                        "Closing the window keeps it running silently in your Windows System Tray.",
                    )
                    root.destroy()

                root.after(0, done)
            except Exception as exc:
                def fail() -> None:
                    btn_install.config(state="normal", text="Install Seismic Desk")
                    btn_browse.config(state="normal")
                    btn_cancel.config(state="normal")
                    dir_entry.config(state="normal")
                    progress_bar["value"] = 0
                    status_var.set(f"Install failed: {exc}")
                    messagebox.showerror("Install Failed", str(exc))

                root.after(0, fail)

        threading.Thread(target=worker, daemon=True).start()

    btn_install.config(command=on_install_click)
    root.mainloop()


if __name__ == "__main__":
    main()
