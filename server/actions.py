"""
Seismic Desk — Cross-Platform PC Automation Controller (Windows & macOS)
=========================================================================
Supports:
  - Full Windows AND macOS shortcut execution (auto-detects OS at runtime!)
  - Multi-Tap Combo Mappings per zone/object (`left:1`, `left:2`, `center:2`, `center:3`, etc.)
  - 30+ built-in categorized actions (Media, Presentation, Meetings, Productivity, System)
  - Custom User Macros (Custom Hotkeys like `ctrl+shift+p` / `cmd+shift+p` OR Open URLs)
  - 4 One-Click Action Profiles (Media & Daily, Presentation, Meetings, Developer)
  - Safe-by-default ARM / DISARM switch + cooldown guard + live action history
"""

from collections import deque
import ctypes
import json
from pathlib import Path
import platform
import subprocess
import time
from typing import Any
import webbrowser

import pyautogui

pyautogui.PAUSE = 0.02
pyautogui.FAILSAFE = True

OS_SYSTEM = platform.system()
IS_MAC = OS_SYSTEM == "Darwin"
IS_WINDOWS = OS_SYSTEM == "Windows"
PLATFORM_NAME = "macOS" if IS_MAC else ("Windows" if IS_WINDOWS else "Linux")
MOD_KEY = "command" if IS_MAC else "ctrl"
MOD_SYMBOL = "⌘" if IS_MAC else "Ctrl"


def _build_builtin_actions() -> list[dict[str, str]]:
    """Build OS-aware action catalog with native shortcut hints for Windows or macOS."""
    m = MOD_SYMBOL
    return [
        {"id": "none", "category": "None", "label": "— No Action —", "desc": "Do nothing"},
        # Media
        {"id": "playpause", "category": "Media", "label": "Play / Pause Media", "desc": "Toggle Spotify, YouTube, or media player"},
        {"id": "volumemute", "category": "Media", "label": "Mute / Unmute Audio", "desc": f"Toggle {PLATFORM_NAME} system sound"},
        {"id": "volumeup", "category": "Media", "label": "Volume Up (+6%)", "desc": f"Raise {PLATFORM_NAME} volume"},
        {"id": "volumedown", "category": "Media", "label": "Volume Down (-6%)", "desc": f"Lower {PLATFORM_NAME} volume"},
        {"id": "prevtrack", "category": "Media", "label": "Previous Track", "desc": "Skip to previous song"},
        {"id": "nexttrack", "category": "Media", "label": "Next Track", "desc": "Skip to next song"},
        # Presentation
        {"id": "slide_next", "category": "Presentation", "label": "Next Slide (Right Arrow)", "desc": "Advance PowerPoint / Keynote / Slides"},
        {"id": "slide_prev", "category": "Presentation", "label": "Previous Slide (Left Arrow)", "desc": "Go back in PowerPoint / Keynote / Slides"},
        {"id": "slide_start", "category": "Presentation", "label": "Start Slideshow", "desc": "Enter full-screen presentation mode"},
        {"id": "slide_black", "category": "Presentation", "label": "Blackout Slide (B)", "desc": "Pause audience view on a black screen"},
        # Meetings & Calls
        {"id": "meet_mute", "category": "Meetings", "label": f"Google Meet Mute ({m}+D)", "desc": "Toggle mic in Google Meet"},
        {"id": "meet_cam", "category": "Meetings", "label": f"Google Meet Camera ({m}+E)", "desc": "Toggle webcam in Google Meet"},
        {"id": "teams_mute", "category": "Meetings", "label": f"Teams Mute ({m}+Shift+M)", "desc": "Toggle mic in Microsoft Teams"},
        {"id": "zoom_mute", "category": "Meetings", "label": "Zoom Mute (⌘+Shift+A)" if IS_MAC else "Zoom Mute (Alt+A)", "desc": "Toggle mic in Zoom"},
        {"id": "meet_hand", "category": "Meetings", "label": f"Raise Hand ({m}+Alt+H)", "desc": "Raise / lower hand in Meet"},
        # Productivity & Browser
        {"id": "tab_next", "category": "Productivity", "label": "Next Browser Tab (Ctrl+Tab)", "desc": "Switch to next tab"},
        {"id": "tab_prev", "category": "Productivity", "label": "Prev Browser Tab (Ctrl+Shift+Tab)", "desc": "Switch to previous tab"},
        {"id": "switch_app", "category": "Productivity", "label": "Switch App (⌘+Tab)" if IS_MAC else "Switch Window (Alt+Tab)", "desc": "Flip between active apps"},
        {"id": "browser_refresh", "category": "Productivity", "label": f"Refresh Page ({'⌘+R' if IS_MAC else 'F5'})", "desc": "Reload active browser tab"},
        {"id": "copy", "category": "Productivity", "label": f"Copy ({m}+C)", "desc": "Copy current selection"},
        {"id": "paste", "category": "Productivity", "label": f"Paste ({m}+V)", "desc": "Paste from clipboard"},
        {"id": "undo", "category": "Productivity", "label": f"Undo ({m}+Z)", "desc": "Undo last edit"},
        {"id": "emoji_picker", "category": "Productivity", "label": "Emoji Picker (⌃⌘Space)" if IS_MAC else "Emoji Picker (Win+.)", "desc": "Open system emoji picker"},
        # System & Apps
        {"id": "show_desktop", "category": "System", "label": "Show Desktop (Mission Control)" if IS_MAC else "Show Desktop (Win+D)", "desc": "Reveal desktop"},
        {"id": "task_view", "category": "System", "label": "Mission Control" if IS_MAC else "Task View (Win+Tab)", "desc": "Overview of open windows"},
        {"id": "screenshot", "category": "System", "label": "Screenshot (⌘+Shift+4)" if IS_MAC else "Snip Screenshot (Win+Shift+S)", "desc": "Capture screen region"},
        {"id": "open_calc", "category": "System", "label": "Launch Calculator", "desc": f"Open {PLATFORM_NAME} Calculator"},
        {"id": "open_notepad", "category": "System", "label": "Launch Notes" if IS_MAC else "Launch Notepad", "desc": "Open quick scratchpad"},
        {"id": "lock_pc", "category": "System", "label": f"Lock {PLATFORM_NAME}", "desc": "Lock screen immediately"},
    ]


BUILTIN_ACTIONS: list[dict[str, str]] = _build_builtin_actions()
BUILTIN_IDS: set[str] = {item["id"] for item in BUILTIN_ACTIONS}

PRESET_PROFILES: dict[str, dict[str, Any]] = {
    "media": {
        "name": "Media & Daily",
        "desc": "Music controls, volume combos, and quick screen lock",
        "mappings": {
            "left:1": "prevtrack",
            "left:2": "volumedown",
            "left:3": "volumemute",
            "center:1": "none",       # Keeps wrist rests safe!
            "center:2": "playpause",
            "center:3": "show_desktop",
            "right:1": "nexttrack",
            "right:2": "volumeup",
            "right:3": "screenshot",
            "mug:1": "volumemute",
            "keys:1": "lock_pc",
        },
    },
    "presentation": {
        "name": "Presentation Deck",
        "desc": "Tap desk edges to control slides hands-free",
        "mappings": {
            "left:1": "slide_prev",
            "left:2": "none",
            "left:3": "none",
            "center:1": "none",
            "center:2": "slide_start",
            "center:3": "slide_black",
            "right:1": "slide_next",
            "right:2": "none",
            "right:3": "none",
            "mug:1": "slide_black",
            "keys:1": "lock_pc",
        },
    },
    "meetings": {
        "name": "Meetings & Calls",
        "desc": "Instant mic mute, camera toggle, and hand raise on calls",
        "mappings": {
            "left:1": "volumedown",
            "left:2": "meet_hand",
            "left:3": "none",
            "center:1": "none",
            "center:2": "meet_mute",
            "center:3": "meet_cam",
            "right:1": "volumeup",
            "right:2": "teams_mute",
            "right:3": "none",
            "mug:1": "volumemute",
            "keys:1": "lock_pc",
        },
    },
    "developer": {
        "name": "Developer & Browser",
        "desc": "Fast tab switching, app flipping, and quick screenshots",
        "mappings": {
            "left:1": "tab_prev",
            "left:2": "undo",
            "left:3": "none",
            "center:1": "none",
            "center:2": "switch_app",
            "center:3": "screenshot",
            "right:1": "tab_next",
            "right:2": "browser_refresh",
            "right:3": "open_calc",
            "mug:1": "playpause",
            "keys:1": "lock_pc",
        },
    },
}


def _mac_osascript(script: str) -> None:
    subprocess.Popen(["osascript", "-e", script])


def execute_os_action(action_id: str, custom_actions: dict[str, dict[str, Any]] | None = None) -> bool:
    """Execute one built-in or custom shortcut cross-platform (Windows & macOS)."""
    if action_id == "none":
        return False

    # Custom user macro (hotkey or URL)
    if custom_actions and action_id in custom_actions:
        macro = custom_actions[action_id]
        kind = macro.get("kind")
        value = str(macro.get("value", "")).strip()
        if not value:
            return False
        if kind == "url":
            if not value.startswith(("http://", "https://")):
                value = "https://" + value
            webbrowser.open(value)
            return True
        if kind == "hotkey":
            raw_keys = [k.strip().lower() for k in value.split("+") if k.strip()]
            keys = [("command" if k in ("cmd", "meta") else k) for k in raw_keys]
            if not keys:
                return False
            if len(keys) == 1:
                pyautogui.press(keys[0])
            else:
                pyautogui.hotkey(*keys)
            return True
        return False

    # Media controls
    if action_id == "playpause":
        if IS_MAC:
            _mac_osascript('tell application "System Events" to key code 16')
        else:
            pyautogui.press("playpause")
    elif action_id == "volumemute":
        if IS_MAC:
            _mac_osascript("set volume output muted (not (output muted of (get volume settings)))")
        else:
            pyautogui.press("volumemute")
    elif action_id == "volumeup":
        if IS_MAC:
            _mac_osascript("set volume output volume ((output volume of (get volume settings)) + 7)")
        else:
            pyautogui.press("volumeup", presses=3)
    elif action_id == "volumedown":
        if IS_MAC:
            _mac_osascript("set volume output volume ((output volume of (get volume settings)) - 7)")
        else:
            pyautogui.press("volumedown", presses=3)
    elif action_id == "prevtrack":
        pyautogui.press("prevtrack")
    elif action_id == "nexttrack":
        pyautogui.press("nexttrack")
    # Presentation
    elif action_id == "slide_prev":
        pyautogui.press("left")
    elif action_id == "slide_next":
        pyautogui.press("right")
    elif action_id == "slide_start":
        if IS_MAC:
            pyautogui.hotkey("option", "command", "p")
        else:
            pyautogui.press("f5")
    elif action_id == "slide_black":
        pyautogui.press("b")
    # Meetings
    elif action_id == "meet_mute":
        pyautogui.hotkey(MOD_KEY, "d")
    elif action_id == "meet_cam":
        pyautogui.hotkey(MOD_KEY, "e")
    elif action_id == "teams_mute":
        pyautogui.hotkey(MOD_KEY, "shift", "m")
    elif action_id == "zoom_mute":
        if IS_MAC:
            pyautogui.hotkey("command", "shift", "a")
        else:
            pyautogui.hotkey("alt", "a")
    elif action_id == "meet_hand":
        pyautogui.hotkey(MOD_KEY, "option" if IS_MAC else "alt", "h")
    # Productivity
    elif action_id == "tab_next":
        pyautogui.hotkey("ctrl", "tab")
    elif action_id == "tab_prev":
        pyautogui.hotkey("ctrl", "shift", "tab")
    elif action_id == "switch_app":
        pyautogui.hotkey("command" if IS_MAC else "alt", "tab")
    elif action_id == "browser_refresh":
        if IS_MAC:
            pyautogui.hotkey("command", "r")
        else:
            pyautogui.press("f5")
    elif action_id == "copy":
        pyautogui.hotkey(MOD_KEY, "c")
    elif action_id == "paste":
        pyautogui.hotkey(MOD_KEY, "v")
    elif action_id == "undo":
        pyautogui.hotkey(MOD_KEY, "z")
    elif action_id == "emoji_picker":
        if IS_MAC:
            pyautogui.hotkey("ctrl", "command", "space")
        else:
            pyautogui.hotkey("win", ".")
    # System & Apps
    elif action_id == "show_desktop":
        if IS_MAC:
            pyautogui.hotkey("command", "f3")
        else:
            pyautogui.hotkey("win", "d")
    elif action_id == "task_view":
        if IS_MAC:
            pyautogui.hotkey("ctrl", "up")
        else:
            pyautogui.hotkey("win", "tab")
    elif action_id == "screenshot":
        if IS_MAC:
            pyautogui.hotkey("command", "shift", "4")
        else:
            pyautogui.hotkey("win", "shift", "s")
    elif action_id == "open_calc":
        subprocess.Popen(["open", "-a", "Calculator"] if IS_MAC else ["calc.exe"])
    elif action_id == "open_notepad":
        subprocess.Popen(["open", "-a", "Notes"] if IS_MAC else ["notepad.exe"])
    elif action_id == "lock_pc":
        if IS_MAC:
            subprocess.Popen(["pmset", "displaysleepnow"])
        elif IS_WINDOWS:
            ctypes.windll.user32.LockWorkStation()
        else:
            subprocess.Popen(["xdg-screensaver", "lock"])
    else:
        return False
    return True


def normalize_combo_key(key: str) -> str:
    """Ensure mapping keys follow `<label>:<taps>` format (auto-migrates legacy `left` -> `left:1`)."""
    raw = key.strip().lower()
    if ":" in raw:
        lbl, cnt = raw.rsplit(":", 1)
        try:
            n = max(1, min(3, int(cnt)))
            return f"{lbl.strip()}:{n}"
        except ValueError:
            return f"{lbl.strip()}:1"
    return f"{raw}:1"


class ActionController:
    """Manages profiles, multi-tap combo mappings, custom macros, safety arming, and history."""

    def __init__(self, config_path: Path) -> None:
        self.config_path = config_path
        self.armed: bool = False  # Always boots DISARMED for safety
        self.cooldown_ms: float = 450.0
        self.active_profile: str = "media"
        self.profiles: dict[str, dict[str, Any]] = {
            pid: {
                "name": p["name"],
                "desc": p["desc"],
                "mappings": dict(p["mappings"]),
            }
            for pid, p in PRESET_PROFILES.items()
        }
        self.custom_actions: dict[str, dict[str, Any]] = {}
        self._last_fire_ms: float = 0.0
        self.fired_count: int = 0
        self.last_action: dict[str, Any] | None = None
        self.history: deque[dict[str, Any]] = deque(maxlen=15)
        self._load_if_exists()

    @property
    def mappings(self) -> dict[str, str]:
        prof = self.profiles.get(self.active_profile)
        if prof is None:
            self.active_profile = "media"
            prof = self.profiles["media"]
        return prof["mappings"]

    def _valid_action_ids(self) -> set[str]:
        return BUILTIN_IDS | set(self.custom_actions.keys())

    def _action_label(self, action_id: str) -> str:
        for item in BUILTIN_ACTIONS:
            if item["id"] == action_id:
                return item["label"]
        if action_id in self.custom_actions:
            return str(self.custom_actions[action_id].get("label", action_id))
        return "— No Action —"

    def _load_if_exists(self) -> None:
        if not self.config_path.exists():
            return
        try:
            saved = json.loads(self.config_path.read_text(encoding="utf-8"))
            if isinstance(saved.get("custom_actions"), dict):
                self.custom_actions = saved["custom_actions"]
            if isinstance(saved.get("profiles"), dict):
                for pid, pdata in saved["profiles"].items():
                    if isinstance(pdata, dict) and isinstance(pdata.get("mappings"), dict):
                        norm_map = {
                            normalize_combo_key(k): str(v)
                            for k, v in pdata["mappings"].items()
                            if str(v) in self._valid_action_ids()
                        }
                        if pid in self.profiles:
                            self.profiles[pid]["mappings"].update(norm_map)
                        else:
                            self.profiles[pid] = {
                                "name": str(pdata.get("name", pid)),
                                "desc": str(pdata.get("desc", "Custom profile")),
                                "mappings": norm_map,
                            }
            elif isinstance(saved.get("mappings"), dict):
                for k, v in saved["mappings"].items():
                    if str(v) in self._valid_action_ids():
                        self.profiles["media"]["mappings"][normalize_combo_key(k)] = str(v)
            if isinstance(saved.get("active_profile"), str) and saved["active_profile"] in self.profiles:
                self.active_profile = saved["active_profile"]
            if isinstance(saved.get("cooldown_ms"), (int, float)):
                self.cooldown_ms = float(max(150.0, min(5000.0, saved["cooldown_ms"])))
        except Exception as exc:
            print(f"[Actions] Could not load saved config: {exc}")

    def _save(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(
            json.dumps(
                {
                    "active_profile": self.active_profile,
                    "cooldown_ms": self.cooldown_ms,
                    "profiles": self.profiles,
                    "custom_actions": self.custom_actions,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    def max_mapped_taps(self, label: str) -> int:
        clean = label.strip().lower()
        highest = 1
        for count in (3, 2):
            act = self.mappings.get(f"{clean}:{count}", "none")
            if act != "none":
                highest = count
                break
        return highest

    def update_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        changed = False
        if "armed" in updates:
            self.armed = bool(updates["armed"])
        if "cooldown_ms" in updates:
            self.cooldown_ms = float(max(150.0, min(5000.0, float(updates["cooldown_ms"]))))
            changed = True
        if "active_profile" in updates:
            pid = str(updates["active_profile"]).strip().lower()
            if pid in self.profiles:
                self.active_profile = pid
                changed = True
        if isinstance(updates.get("mappings"), dict):
            valid = self._valid_action_ids()
            for raw_k, act_id in updates["mappings"].items():
                ck = normalize_combo_key(str(raw_k))
                clean_act = str(act_id).strip()
                if clean_act in valid:
                    self.mappings[ck] = clean_act
                    changed = True
        if changed:
            self._save()
        return self.status()

    def add_custom_action(self, *, label: str, kind: str, value: str) -> dict[str, Any]:
        clean_label = label.strip()[:36]
        clean_kind = kind.strip().lower()
        clean_val = value.strip()[:200]
        if not clean_label or clean_kind not in ("hotkey", "url") or not clean_val:
            raise ValueError("Provide a name, kind ('hotkey' or 'url'), and value.")
        slug = "".join(c if c.isalnum() else "_" for c in clean_label.lower()).strip("_")[:20] or "macro"
        action_id = f"custom_{slug}_{int(time.time()) % 10000}"
        tag = f"Hotkey: {clean_val}" if clean_kind == "hotkey" else f"URL: {clean_val}"
        self.custom_actions[action_id] = {
            "id": action_id,
            "category": "Custom",
            "label": f"★ {clean_label}",
            "desc": tag,
            "kind": clean_kind,
            "value": clean_val,
        }
        self._save()
        return self.custom_actions[action_id]

    def delete_custom_action(self, action_id: str) -> bool:
        if action_id not in self.custom_actions:
            return False
        del self.custom_actions[action_id]
        for prof in self.profiles.values():
            for k, v in list(prof["mappings"].items()):
                if v == action_id:
                    prof["mappings"][k] = "none"
        self._save()
        return True

    def trigger_for_combo(self, label: str, tap_count: int = 1, *, dry_run: bool = False) -> dict[str, Any]:
        clean = label.strip().lower()
        count = max(1, min(3, int(tap_count)))
        combo_key = f"{clean}:{count}"
        action_id = self.mappings.get(combo_key, "none")
        action_label = self._action_label(action_id)

        if action_id == "none":
            return {
                "fired": False,
                "combo_key": combo_key,
                "action_id": "none",
                "action_label": action_label,
                "reason": "No action mapped",
            }

        if not self.armed and not dry_run:
            return {
                "fired": False,
                "combo_key": combo_key,
                "action_id": action_id,
                "action_label": action_label,
                "reason": "Actions disarmed",
            }

        now_ms = time.monotonic() * 1000.0
        if not dry_run and (now_ms - self._last_fire_ms) < self.cooldown_ms:
            return {
                "fired": False,
                "combo_key": combo_key,
                "action_id": action_id,
                "action_label": action_label,
                "reason": "Action cooldown",
            }

        if not dry_run:
            try:
                ok = execute_os_action(action_id, self.custom_actions)
            except Exception as exc:
                return {
                    "fired": False,
                    "combo_key": combo_key,
                    "action_id": action_id,
                    "action_label": action_label,
                    "reason": f"Error: {exc}",
                }
            if not ok:
                return {
                    "fired": False,
                    "combo_key": combo_key,
                    "action_id": action_id,
                    "action_label": action_label,
                    "reason": "Unknown action",
                }
            self._last_fire_ms = now_ms

        self.fired_count += 1
        result = {
            "fired": True,
            "dry_run": dry_run,
            "source_label": clean,
            "tap_count": count,
            "combo_key": combo_key,
            "action_id": action_id,
            "action_label": action_label,
            "ts": int(time.time() * 1000),
        }
        self.last_action = result
        self.history.appendleft(result)
        return result

    def test_action(self, action_id: str) -> dict[str, Any]:
        if action_id not in self._valid_action_ids() or action_id == "none":
            return {"ok": False, "error": "Choose an action first"}
        try:
            ok = execute_os_action(action_id, self.custom_actions)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        res = {
            "ok": ok,
            "fired": ok,
            "action_id": action_id,
            "action_label": self._action_label(action_id),
            "source_label": "manual_test",
            "tap_count": 1,
            "combo_key": "test:1",
            "ts": int(time.time() * 1000),
        }
        if ok:
            self.last_action = res
            self.history.appendleft(res)
        return res

    def status(self) -> dict[str, Any]:
        full_catalog = list(BUILTIN_ACTIONS) + list(self.custom_actions.values())
        profile_summaries = [
            {"id": pid, "name": p["name"], "desc": p["desc"]}
            for pid, p in self.profiles.items()
        ]
        return {
            "platform": PLATFORM_NAME,
            "armed": self.armed,
            "cooldown_ms": self.cooldown_ms,
            "active_profile": self.active_profile,
            "profiles": profile_summaries,
            "mappings": dict(self.mappings),
            "catalog": full_catalog,
            "custom_actions": list(self.custom_actions.values()),
            "fired_count": self.fired_count,
            "last_action": self.last_action,
            "history": list(self.history),
        }
