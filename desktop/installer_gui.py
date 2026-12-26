"""
Seismic Desk — Graphical Windows Installer ("Seismic Desk Setup.exe")
======================================================================
Installs Seismic Desk cleanly into %LOCALAPPDATA%\Programs\Seismic Desk:
  - Copies `Seismic Desk.exe` and `seismic_desk.ico`
  - Creates Start Menu & Desktop shortcuts with the Seismic Desk icon
  - Registers in Windows Settings -> Apps -> Installed Apps (with real Uninstall!)
  - Optional Launch at Windows Startup toggle
  - Zero UAC/Admin prompt required (per-user modern Windows install, like VS Code)
"""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox
import winreg

APP_NAME = "Seismic Desk"
APP_VERSION = "2.0.0"
PUBLISHER = "Seismic Desk"
UNINSTALL_REG = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\SeismicDesk"
STARTUP_REG = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_KEY = "SeismicDesk"


def resource_path(rel: str) -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / rel
    return Path(__file__).resolve().parent.parent / rel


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
    create_desktop: bool,
    create_start_menu: bool,
    auto_startup: bool,
    launch_after: bool,
    on_status,
) -> Path:
    local_app = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    install_dir = local_app / "Programs" / APP_NAME
    install_dir.mkdir(parents=True, exist_ok=True)

    on_status("Stopping any running Seismic Desk instance…")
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

    on_status("Installing Seismic Desk application files…")
    src_exe = resource_path("dist/Seismic Desk.exe")
    src_ico = resource_path("desktop/seismic_desk.ico")
    dst_exe = install_dir / "Seismic Desk.exe"
    dst_ico = install_dir / "seismic_desk.ico"

    shutil.copy2(src_exe, dst_exe)
    shutil.copy2(src_ico, dst_ico)

    # Write clean Uninstaller batch script (also wired into Windows Settings -> Installed Apps)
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
        on_status("Creating Start Menu shortcut…")
        create_shortcut(start_menu_lnk, dst_exe, dst_ico, "Seismic Desk — Smart Surface Controller")

    if create_desktop:
        on_status("Creating Desktop shortcut…")
        create_shortcut(desktop_lnk, dst_exe, dst_ico, "Seismic Desk — Smart Surface Controller")

    if auto_startup:
        on_status("Enabling Launch at Windows Startup…")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, STARTUP_REG) as k:
            winreg.SetValueEx(k, STARTUP_KEY, 0, winreg.REG_SZ, f'"{dst_exe}" --minimized')

    on_status("Registering Seismic Desk in Windows Installed Apps…")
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

    if launch_after:
        on_status("Launching Seismic Desk…")
        # Launch cleanly detached via Windows Shell (avoids inheriting PyInstaller _MEIPASS env!)
        os.startfile(str(dst_exe))

    return dst_exe


def main() -> None:
    # Support silent CLI install (`--silent`) for automated installs & scripts
    if "--silent" in sys.argv:
        perform_install(
            create_desktop=True,
            create_start_menu=True,
            auto_startup=True,
            launch_after="--no-launch" not in sys.argv,
            on_status=lambda m: print("[Setup]", m),
        )
        print("[Setup] Installed successfully!")
        return

    root = tk.Tk()
    root.title("Seismic Desk Setup")
    root.geometry("460x360")
    root.resizable(False, False)
    root.configure(bg="#F4F1EA")

    ico = resource_path("desktop/seismic_desk.ico")
    if ico.exists():
        try:
            root.iconbitmap(str(ico))
        except Exception:
            pass

    # Header
    hdr = tk.Frame(root, bg="#171614", height=78)
    hdr.pack(fill="x")
    hdr.pack_propagate(False)
    tk.Label(hdr, text="Seismic Desk", fg="#F3EFE7", bg="#171614", font=("Segoe UI", 18, "bold")).place(x=22, y=14)
    tk.Label(hdr, text="Smart Surface Windows Desktop App  •  v2.0", fg="#9A948A", bg="#171614", font=("Segoe UI", 9)).place(x=24, y=48)

    body = tk.Frame(root, bg="#F4F1EA", padx=24, pady=18)
    body.pack(fill="both", expand=True)

    install_dest = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / APP_NAME
    tk.Label(body, text="Install location:", fg="#6C675E", bg="#F4F1EA", font=("Segoe UI", 9, "bold")).pack(anchor="w")
    tk.Label(body, text=str(install_dest), fg="#171614", bg="#EAE5DC", font=("Consolas", 9), padx=8, pady=5).pack(fill="x", pady=(4, 14))

    var_desktop = tk.BooleanVar(value=True)
    var_start = tk.BooleanVar(value=True)
    var_startup = tk.BooleanVar(value=True)
    var_launch = tk.BooleanVar(value=True)

    for text, var in [
        ("Create Desktop shortcut", var_desktop),
        ("Add to Windows Start Menu", var_start),
        ("Launch silently in System Tray at Windows Startup", var_startup),
        ("Open Seismic Desk immediately after install", var_launch),
    ]:
        tk.Checkbutton(
            body, text=text, variable=var,
            bg="#F4F1EA", fg="#171614", activebackground="#F4F1EA",
            selectcolor="#FCFBF8", font=("Segoe UI", 10)
        ).pack(anchor="w", pady=2)

    status_var = tk.StringVar(value="Ready to install. Runs in System Tray when closed.")
    tk.Label(body, textvariable=status_var, fg="#6C675E", bg="#F4F1EA", font=("Segoe UI", 9)).pack(anchor="w", pady=(14, 8))

    btn_row = tk.Frame(body, bg="#F4F1EA")
    btn_row.pack(fill="x", side="bottom")

    btn_install = tk.Button(
        btn_row, text="Install Seismic Desk", bg="#E04F26", fg="#FFFFFF",
        activebackground="#C5411D", activeforeground="#FFFFFF",
        relief="flat", font=("Segoe UI", 10, "bold"), padx=18, pady=8, cursor="hand2"
    )
    btn_install.pack(side="right")

    def on_install_click() -> None:
        btn_install.config(state="disabled", text="Installing…")

        def worker() -> None:
            try:
                perform_install(
                    create_desktop=var_desktop.get(),
                    create_start_menu=var_start.get(),
                    auto_startup=var_startup.get(),
                    launch_after=var_launch.get(),
                    on_status=lambda msg: root.after(0, status_var.set, msg),
                )
                def done() -> None:
                    status_var.set("Seismic Desk installed successfully!")
                    messagebox.showinfo("Seismic Desk", "Seismic Desk has been installed!\n\nFind it anytime in Start Menu, Desktop, or your Windows System Tray.")
                    root.destroy()
                root.after(0, done)
            except Exception as exc:
                def fail() -> None:
                    btn_install.config(state="normal", text="Install Seismic Desk")
                    status_var.set(f"Install failed: {exc}")
                    messagebox.showerror("Install Failed", str(exc))
                root.after(0, fail)

        threading.Thread(target=worker, daemon=True).start()

    btn_install.config(command=on_install_click)
    root.mainloop()


if __name__ == "__main__":
    main()
