"""
Seismic Desk — Windows PC Automation & Preset Controller
=========================================================
Supports:
  - Actionable zones ONLY: Left Tap, Center Knock, Right Tap (each with 1x / 2x / 3x combos)
  - Single built-in `Default` preset + user-created custom presets ("+ New Preset")
  - Special `ignore_actions` action: toggles "Ignore Actions (Sleep Mode)" ON/OFF.
    While ON, every other gesture/action is completely ignored until the exact
    combo mapped to `ignore_actions` is triggered again!
  - 28+ categorized Windows actions + Custom Hotkey / URL Macros
  - Safe-by-default ARM / DISARM switch + cooldown guard + action history
"""

from collections import deque
import ctypes
import json
from pathlib import Path
import subprocess
import time
from typing import Any
import webbrowser

import pyautogui

pyautogui.PAUSE = 0.02
pyautogui.FAILSAFE = True

ACTIONABLE_ZONES: tuple[str, ...] = ("left", "center", "right")

BUILTIN_ACTIONS: list[dict[str, str]] = [
    {"id": "none", "category": "None", "label": "— No Action —", "desc": "Do nothing"},
    # Seismic Desk Control
    {
        "id": "ignore_actions",
        "category": "Seismic Control",
        "label": "Ignore Actions (Pause / Resume Desk)",
        "desc": "Toggle sleep mode — ignores all other actions until repeated",
    },
    # Media
    {"id": "playpause", "category": "Media", "label": "Play / Pause Media", "desc": "Toggle Spotify, YouTube, or media player"},
    {"id": "volumemute", "category": "Media", "label": "Mute / Unmute Audio", "desc": "Toggle Windows system sound"},
    {"id": "volumeup", "category": "Media", "label": "Volume Up (+6%)", "desc": "Raise Windows system volume"},
    {"id": "volumedown", "category": "Media", "label": "Volume Down (-6%)", "desc": "Lower Windows system volume"},
    {"id": "prevtrack", "category": "Media", "label": "Previous Track", "desc": "Skip to previous song"},
    {"id": "nexttrack", "category": "Media", "label": "Next Track", "desc": "Skip to next song"},
    # Presentation
    {"id": "slide_next", "category": "Presentation", "label": "Next Slide (Right Arrow)", "desc": "Advance PowerPoint / Slides / PDF"},
    {"id": "slide_prev", "category": "Presentation", "label": "Previous Slide (Left Arrow)", "desc": "Go back in PowerPoint / Slides / PDF"},
    {"id": "slide_start", "category": "Presentation", "label": "Start Slideshow (F5)", "desc": "Enter full-screen presentation mode"},
    {"id": "slide_black", "category": "Presentation", "label": "Blackout Slide (B)", "desc": "Pause audience view on a black screen"},
    # Meetings & Calls
    {"id": "meet_mute", "category": "Meetings", "label": "Google Meet Mute (Ctrl+D)", "desc": "Toggle mic in Google Meet"},
    {"id": "meet_cam", "category": "Meetings", "label": "Google Meet Camera (Ctrl+E)", "desc": "Toggle webcam in Google Meet"},
    {"id": "teams_mute", "category": "Meetings", "label": "Teams Mute (Ctrl+Shift+M)", "desc": "Toggle mic in Microsoft Teams"},
    {"id": "zoom_mute", "category": "Meetings", "label": "Zoom Mute (Alt+A)", "desc": "Toggle mic in Zoom"},
    {"id": "meet_hand", "category": "Meetings", "label": "Raise Hand (Ctrl+Alt+H)", "desc": "Raise / lower hand in Meet"},
    # Productivity & Browser
    {"id": "tab_next", "category": "Productivity", "label": "Next Browser Tab (Ctrl+Tab)", "desc": "Switch to next tab"},
    {"id": "tab_prev", "category": "Productivity", "label": "Prev Browser Tab (Ctrl+Shift+Tab)", "desc": "Switch to previous tab"},
    {"id": "switch_app", "category": "Productivity", "label": "Switch Window (Alt+Tab)", "desc": "Flip between active apps"},
    {"id": "browser_refresh", "category": "Productivity", "label": "Refresh Page (F5)", "desc": "Reload active browser tab"},
    {"id": "copy", "category": "Productivity", "label": "Copy (Ctrl+C)", "desc": "Copy current selection"},
    {"id": "paste", "category": "Productivity", "label": "Paste (Ctrl+V)", "desc": "Paste from clipboard"},
    {"id": "undo", "category": "Productivity", "label": "Undo (Ctrl+Z)", "desc": "Undo last edit"},
    {"id": "emoji_picker", "category": "Productivity", "label": "Emoji Picker (Win+.)", "desc": "Open Windows emoji panel"},
    # System & Apps
    {"id": "show_desktop", "category": "System", "label": "Show Desktop (Win+D)", "desc": "Minimize / restore all windows"},
    {"id": "task_view", "category": "System", "label": "Task View (Win+Tab)", "desc": "Overview of open windows"},
    {"id": "screenshot", "category": "System", "label": "Snip Screenshot (Win+Shift+S)", "desc": "Open Windows Snipping Tool"},
    {"id": "open_calc", "category": "System", "label": "Launch Calculator", "desc": "Open Windows Calculator"},
    {"id": "open_notepad", "category": "System", "label": "Launch Notepad", "desc": "Open quick scratchpad"},
    {"id": "lock_pc", "category": "System", "label": "Lock Windows PC", "desc": "Lock your workstation immediately"},
]

BUILTIN_IDS: set[str] = {item["id"] for item in BUILTIN_ACTIONS}

# Single clean Default preset (users create additional presets via "+ New Preset")
DEFAULT_PRESET_MAPPINGS: dict[str, str] = {
    "left:1": "prevtrack",
    "left:2": "volumedown",
    "left:3": "none",
    "center:1": "none",             # Wrist-rest protection
    "center:2": "playpause",
    "center:3": "ignore_actions",   # 3x Center knocks pause/resume ALL other actions!
    "right:1": "nexttrack",
    "right:2": "volumeup",
    "right:3": "none",
}


def empty_zone_mappings() -> dict[str, str]:
    return {f"{z}:{n}": "none" for z in ACTIONABLE_ZONES for n in (1, 2, 3)}


def execute_windows_action(action_id: str, custom_actions: dict[str, dict[str, Any]] | None = None) -> bool:
    """Execute one built-in or custom Windows shortcut synchronously (called in worker thread)."""
    if action_id in ("none", "ignore_actions"):
        return False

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
            keys = [k.strip().lower() for k in value.split("+") if k.strip()]
            if not keys:
                return False
            if len(keys) == 1:
                pyautogui.press(keys[0])
            else:
                pyautogui.hotkey(*keys)
            return True
        return False

    if action_id == "playpause":
        pyautogui.press("playpause")
    elif action_id == "volumemute":
        pyautogui.press("volumemute")
    elif action_id == "volumeup":
        pyautogui.press("volumeup", presses=3)
    elif action_id == "volumedown":
        pyautogui.press("volumedown", presses=3)
    elif action_id == "prevtrack":
        pyautogui.press("prevtrack")
    elif action_id == "nexttrack":
        pyautogui.press("nexttrack")
    elif action_id == "slide_prev":
        pyautogui.press("left")
    elif action_id == "slide_next":
        pyautogui.press("right")
    elif action_id == "slide_start":
        pyautogui.press("f5")
    elif action_id == "slide_black":
        pyautogui.press("b")
    elif action_id == "meet_mute":
        pyautogui.hotkey("ctrl", "d")
    elif action_id == "meet_cam":
        pyautogui.hotkey("ctrl", "e")
    elif action_id == "teams_mute":
        pyautogui.hotkey("ctrl", "shift", "m")
    elif action_id == "zoom_mute":
        pyautogui.hotkey("alt", "a")
    elif action_id == "meet_hand":
        pyautogui.hotkey("ctrl", "alt", "h")
    elif action_id == "tab_next":
        pyautogui.hotkey("ctrl", "tab")
    elif action_id == "tab_prev":
        pyautogui.hotkey("ctrl", "shift", "tab")
    elif action_id == "switch_app":
        pyautogui.hotkey("alt", "tab")
    elif action_id == "browser_refresh":
        pyautogui.press("f5")
    elif action_id == "copy":
        pyautogui.hotkey("ctrl", "c")
    elif action_id == "paste":
        pyautogui.hotkey("ctrl", "v")
    elif action_id == "undo":
        pyautogui.hotkey("ctrl", "z")
    elif action_id == "emoji_picker":
        pyautogui.hotkey("win", ".")
    elif action_id == "show_desktop":
        pyautogui.hotkey("win", "d")
    elif action_id == "task_view":
        pyautogui.hotkey("win", "tab")
    elif action_id == "screenshot":
        pyautogui.hotkey("win", "shift", "s")
    elif action_id == "open_calc":
        subprocess.Popen(["calc.exe"])
    elif action_id == "open_notepad":
        subprocess.Popen(["notepad.exe"])
    elif action_id == "lock_pc":
        ctypes.windll.user32.LockWorkStation()
    else:
        return False
    return True


def normalize_combo_key(key: str) -> str | None:
    """Normalize `<zone>:<taps>` keys and restrict strictly to Left / Center / Right."""
    raw = key.strip().lower()
    if ":" in raw:
        lbl, cnt = raw.rsplit(":", 1)
        lbl = lbl.strip()
        try:
            n = max(1, min(3, int(cnt)))
        except ValueError:
            n = 1
    else:
        lbl, n = raw, 1
    if lbl not in ACTIONABLE_ZONES:
        return None
    return f"{lbl}:{n}"


class ActionController:
    """Manages presets, multi-tap combo mappings, Ignore Actions sleep gate, and custom macros."""

    def __init__(self, config_path: Path) -> None:
        self.config_path = config_path
        self.armed: bool = False          # Starts DISARMED for safety on boot
        self.actions_ignored: bool = False  # Toggled ONLY by a combo mapped to `ignore_actions`
        self.cooldown_ms: float = 450.0
        self.active_profile: str = "default"
        self.profiles: dict[str, dict[str, Any]] = {
            "default": {
                "name": "Default",
                "mappings": dict(DEFAULT_PRESET_MAPPINGS),
            }
        }
        self.custom_actions: dict[str, dict[str, Any]] = {}
        self._last_fire_ms: float = 0.0
        self._last_ignore_toggle_ms: float = 0.0
        self.fired_count: int = 0
        self.last_action: dict[str, Any] | None = None
        self.history: deque[dict[str, Any]] = deque(maxlen=15)
        self._load_if_exists()

    @property
    def mappings(self) -> dict[str, str]:
        prof = self.profiles.get(self.active_profile)
        if prof is None:
            self.active_profile = "default"
            prof = self.profiles["default"]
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

            valid = self._valid_action_ids()
            loaded_profiles = saved.get("profiles")
            if isinstance(loaded_profiles, dict) and loaded_profiles:
                # Only load presets that aren't legacy auto-seeded extra presets unless edited,
                # or load `default` + any user-created presets cleanly.
                legacy_extra = {"media", "presentation", "meetings", "developer"}
                has_v2_default = "default" in loaded_profiles
                if has_v2_default:
                    self.profiles = {}
                    for pid, pdata in loaded_profiles.items():
                        if not isinstance(pdata, dict):
                            continue
                        norm_map = empty_zone_mappings()
                        for k, v in (pdata.get("mappings") or {}).items():
                            ck = normalize_combo_key(str(k))
                            if ck and str(v) in valid:
                                norm_map[ck] = str(v)
                        self.profiles[pid] = {
                            "name": str(pdata.get("name", pid.title())),
                            "mappings": norm_map,
                        }
                else:
                    # Migrate legacy v1 config -> single clean Default preset
                    for pid, pdata in loaded_profiles.items():
                        if pid not in legacy_extra and isinstance(pdata, dict):
                            norm_map = empty_zone_mappings()
                            for k, v in (pdata.get("mappings") or {}).items():
                                ck = normalize_combo_key(str(k))
                                if ck and str(v) in valid:
                                    norm_map[ck] = str(v)
                            self.profiles[pid] = {
                                "name": str(pdata.get("name", pid.title())),
                                "mappings": norm_map,
                            }

            if "default" not in self.profiles:
                self.profiles["default"] = {
                    "name": "Default",
                    "mappings": dict(DEFAULT_PRESET_MAPPINGS),
                }

            saved_active = saved.get("active_profile")
            if isinstance(saved_active, str) and saved_active in self.profiles:
                self.active_profile = saved_active
            else:
                self.active_profile = "default"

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

    def create_preset(self, name: str) -> dict[str, Any]:
        clean_name = name.strip()[:28]
        if not clean_name:
            raise ValueError("Preset name cannot be empty.")
        slug = "".join(c if c.isalnum() else "_" for c in clean_name.lower()).strip("_")[:20] or "preset"
        pid = slug
        if pid in self.profiles:
            pid = f"{slug}_{int(time.time()) % 1000}"
        # Start new preset with clean blank slots (keep center:3 -> ignore_actions handy)
        new_map = empty_zone_mappings()
        new_map["center:3"] = "ignore_actions"
        self.profiles[pid] = {"name": clean_name, "mappings": new_map}
        self.active_profile = pid
        self._save()
        return self.status()

    def delete_preset(self, preset_id: str) -> dict[str, Any]:
        pid = preset_id.strip().lower()
        if pid == "default":
            raise ValueError("Cannot delete the Default preset.")
        if pid in self.profiles:
            del self.profiles[pid]
        if self.active_profile not in self.profiles:
            self.active_profile = "default"
        self._save()
        return self.status()

    def max_mapped_taps(self, label: str) -> int:
        """Return highest mapped tap count (1, 2, or 3) for `label` in the active preset."""
        clean = label.strip().lower()
        if clean not in ACTIONABLE_ZONES:
            return 1
        highest = 1
        for count in (3, 2):
            act = self.mappings.get(f"{clean}:{count}", "none")
            if act != "none":
                highest = count
                break
        return highest

    def ignore_toggle_combos(self) -> list[str]:
        """Return list of combo keys currently mapped to `ignore_actions` (e.g. ['center:3'])."""
        return [k for k, v in self.mappings.items() if v == "ignore_actions"]

    def update_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        changed = False
        if "armed" in updates:
            self.armed = bool(updates["armed"])
        if "actions_ignored" in updates:
            self.actions_ignored = bool(updates["actions_ignored"])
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
                if ck and clean_act in valid:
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
        """
        Fire the Windows action mapped to `<label>:<tap_count>`.
        Special behavior for `ignore_actions`:
          - Works even when `actions_ignored` is True — toggling it back OFF!
          - When `actions_ignored` is True, EVERY other action is silently skipped!
        """
        clean = label.strip().lower()
        count = max(1, min(3, int(tap_count)))
        combo_key = f"{clean}:{count}"
        if clean not in ACTIONABLE_ZONES:
            return {
                "fired": False,
                "combo_key": combo_key,
                "action_id": "none",
                "action_label": "— No Action —",
                "reason": "Non-actionable class",
            }

        action_id = self.mappings.get(combo_key, "none")
        action_label = self._action_label(action_id)

        # 1. Special `ignore_actions` toggle works ALWAYS (uses its own short 300 ms debounce
        #    so prior actions never block pausing or resuming!)
        if action_id == "ignore_actions":
            now_ms = time.monotonic() * 1000.0
            if not dry_run and (now_ms - self._last_ignore_toggle_ms) < 300.0:
                return {
                    "fired": False,
                    "combo_key": combo_key,
                    "action_id": action_id,
                    "action_label": action_label,
                    "reason": "Toggle debounce",
                }
            if not dry_run:
                self._last_ignore_toggle_ms = now_ms
                self._last_fire_ms = now_ms
            self.actions_ignored = not self.actions_ignored
            state_lbl = "Ignore Actions: ON (Desk Paused)" if self.actions_ignored else "Ignore Actions: OFF (Desk Active)"
            self.fired_count += 1
            result = {
                "fired": True,
                "toggled_ignore": True,
                "actions_ignored": self.actions_ignored,
                "dry_run": dry_run,
                "source_label": clean,
                "tap_count": count,
                "combo_key": combo_key,
                "action_id": action_id,
                "action_label": state_lbl,
                "ts": int(time.time() * 1000),
            }
            self.last_action = result
            self.history.appendleft(result)
            return result

        # 2. If Ignore Actions (Sleep Mode) is ON -> block ALL other actions!
        if self.actions_ignored:
            return {
                "fired": False,
                "blocked_by_ignore": True,
                "combo_key": combo_key,
                "action_id": action_id,
                "action_label": action_label,
                "reason": "Ignored (Desk Paused via Ignore Actions)",
            }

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
                "reason": "PC Actions disarmed",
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
                ok = execute_windows_action(action_id, self.custom_actions)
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
        """Directly test a built-in or custom Windows shortcut from the dashboard."""
        if action_id == "ignore_actions":
            self.actions_ignored = not self.actions_ignored
            lbl = "Ignore Actions: ON (Desk Paused)" if self.actions_ignored else "Ignore Actions: OFF (Desk Active)"
            res = {
                "ok": True,
                "fired": True,
                "toggled_ignore": True,
                "actions_ignored": self.actions_ignored,
                "action_id": action_id,
                "action_label": lbl,
                "source_label": "manual_test",
                "tap_count": 1,
                "combo_key": "test:1",
                "ts": int(time.time() * 1000),
            }
            self.last_action = res
            self.history.appendleft(res)
            return res

        if action_id not in self._valid_action_ids() or action_id == "none":
            return {"ok": False, "error": "Choose an action first"}
        try:
            ok = execute_windows_action(action_id, self.custom_actions)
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
            {"id": pid, "name": p["name"]}
            for pid, p in self.profiles.items()
        ]
        return {
            "armed": self.armed,
            "actions_ignored": self.actions_ignored,
            "ignore_toggle_combos": self.ignore_toggle_combos(),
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
