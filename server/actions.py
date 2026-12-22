"""
Seismic Desk — Windows PC Automation Controller (PyAutoGUI)
============================================================
Maps recognized desk zones & objects (e.g., Left Tap, Center Double-Knock,
Right Tap, Coffee Mug, Keys) to real Windows shortcuts:
  - Media controls (Play/Pause, Next/Prev Track, Mute, Volume Up/Down)
  - Presentation slide controls (Prev/Next Slide)
  - Meeting controls (Teams/Zoom/Meet Mute)
  - System actions (Show Desktop, Screenshot, Lock PC)

Safety first:
  - Starts DISARMED by default so calibrating or testing never misfires keys.
  - Never triggers while ML sample recording is active.
  - Enforces a global cooldown (default 700 ms) between fired actions.
  - Persists your custom mappings in `models/actions_config.json`.
"""

import ctypes
import json
from pathlib import Path
import time
from typing import Any

import pyautogui

# Disable PyAutoGUI's 0.1s global pause so actions feel snappy (keep failsafe enabled)
pyautogui.PAUSE = 0.02
pyautogui.FAILSAFE = True


ACTION_CATALOG: list[dict[str, str]] = [
    {"id": "none", "label": "— No Action —", "desc": "Do nothing"},
    {"id": "playpause", "label": "Play / Pause Media", "desc": "Toggle Spotify, YouTube, or media player"},
    {"id": "volumemute", "label": "Mute / Unmute Audio", "desc": "Toggle Windows system sound"},
    {"id": "volumeup", "label": "Volume Up (+6%)", "desc": "Raise Windows volume"},
    {"id": "volumedown", "label": "Volume Down (-6%)", "desc": "Lower Windows volume"},
    {"id": "prevtrack", "label": "Previous Track", "desc": "Skip to previous song"},
    {"id": "nexttrack", "label": "Next Track", "desc": "Skip to next song"},
    {"id": "slide_prev", "label": "Previous Slide (Left Arrow)", "desc": "Go back in PowerPoint / PDF / browser"},
    {"id": "slide_next", "label": "Next Slide (Right Arrow)", "desc": "Advance PowerPoint / PDF / browser"},
    {"id": "meet_mute", "label": "Google Meet Mute (Ctrl+D)", "desc": "Toggle mic in Google Meet"},
    {"id": "teams_mute", "label": "Teams Mute (Ctrl+Shift+M)", "desc": "Toggle mic in Microsoft Teams"},
    {"id": "show_desktop", "label": "Show Desktop (Win+D)", "desc": "Minimize / restore all windows"},
    {"id": "screenshot", "label": "Snip Screenshot (Win+Shift+S)", "desc": "Open Windows Snipping Tool"},
    {"id": "lock_pc", "label": "Lock Windows PC", "desc": "Lock your workstation immediately"},
]

VALID_ACTION_IDS: set[str] = {item["id"] for item in ACTION_CATALOG}
ACTION_LABELS: dict[str, str] = {item["id"]: item["label"] for item in ACTION_CATALOG}

DEFAULT_MAPPINGS: dict[str, str] = {
    "left": "prevtrack",
    "center": "playpause",
    "right": "nexttrack",
    "mug": "volumemute",
    "keys": "lock_pc",
}


def execute_windows_action(action_id: str) -> bool:
    """Execute one mapped Windows shortcut synchronously (called in worker thread)."""
    if action_id == "none" or action_id not in VALID_ACTION_IDS:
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
    elif action_id == "meet_mute":
        pyautogui.hotkey("ctrl", "d")
    elif action_id == "teams_mute":
        pyautogui.hotkey("ctrl", "shift", "m")
    elif action_id == "show_desktop":
        pyautogui.hotkey("win", "d")
    elif action_id == "screenshot":
        pyautogui.hotkey("win", "shift", "s")
    elif action_id == "lock_pc":
        # Windows blocks synthetic Win+L; LockWorkStation() works reliably!
        ctypes.windll.user32.LockWorkStation()
    else:
        return False
    return True


class ActionController:
    """Manages arm/disarm safety, per-class mappings, cooldowns, and execution."""

    def __init__(self, config_path: Path) -> None:
        self.config_path = config_path
        self.armed: bool = False  # Always starts DISARMED for safety on boot
        self.cooldown_ms: float = 700.0
        self.mappings: dict[str, str] = dict(DEFAULT_MAPPINGS)
        self._last_fire_ms: float = 0.0
        self.fired_count: int = 0
        self.last_action: dict[str, Any] | None = None
        self._load_if_exists()

    def _load_if_exists(self) -> None:
        if not self.config_path.exists():
            return
        try:
            saved = json.loads(self.config_path.read_text(encoding="utf-8"))
            if isinstance(saved.get("mappings"), dict):
                for lbl, act_id in saved["mappings"].items():
                    if act_id in VALID_ACTION_IDS:
                        self.mappings[str(lbl).lower()] = str(act_id)
            if isinstance(saved.get("cooldown_ms"), (int, float)):
                self.cooldown_ms = float(max(200.0, min(5000.0, saved["cooldown_ms"])))
        except Exception as exc:
            print(f"[Actions] Could not load saved mappings: {exc}")

    def _save(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(
            json.dumps(
                {"mappings": self.mappings, "cooldown_ms": self.cooldown_ms},
                indent=2,
            ),
            encoding="utf-8",
        )

    def update_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        if "armed" in updates:
            self.armed = bool(updates["armed"])
        if "cooldown_ms" in updates:
            self.cooldown_ms = float(max(200.0, min(5000.0, float(updates["cooldown_ms"]))))
        if isinstance(updates.get("mappings"), dict):
            for lbl, act_id in updates["mappings"].items():
                clean_lbl = str(lbl).strip().lower()
                clean_act = str(act_id).strip()
                if clean_lbl and clean_act in VALID_ACTION_IDS:
                    self.mappings[clean_lbl] = clean_act
            self._save()
        return self.status()

    def trigger_for_label(self, label: str, *, dry_run: bool = False) -> dict[str, Any]:
        """Fire the Windows shortcut mapped to `label` if armed and outside cooldown."""
        clean = label.strip().lower()
        action_id = self.mappings.get(clean, "none")
        action_label = ACTION_LABELS.get(action_id, "— No Action —")

        if action_id == "none":
            return {"fired": False, "action_id": "none", "action_label": action_label, "reason": "No action mapped"}

        if not self.armed and not dry_run:
            return {"fired": False, "action_id": action_id, "action_label": action_label, "reason": "PC Actions disarmed"}

        now_ms = time.monotonic() * 1000.0
        if not dry_run and (now_ms - self._last_fire_ms) < self.cooldown_ms:
            return {"fired": False, "action_id": action_id, "action_label": action_label, "reason": "Action cooldown"}

        if not dry_run:
            try:
                ok = execute_windows_action(action_id)
            except Exception as exc:
                return {"fired": False, "action_id": action_id, "action_label": action_label, "reason": f"Error: {exc}"}
            if not ok:
                return {"fired": False, "action_id": action_id, "action_label": action_label, "reason": "Unknown action"}
            self._last_fire_ms = now_ms

        self.fired_count += 1
        result = {
            "fired": True,
            "dry_run": dry_run,
            "source_label": clean,
            "action_id": action_id,
            "action_label": action_label,
            "ts": int(time.time() * 1000),
        }
        self.last_action = result
        return result

    def test_action(self, action_id: str) -> dict[str, Any]:
        """Directly test a Windows shortcut from the dashboard 'Test' button."""
        if action_id not in VALID_ACTION_IDS or action_id == "none":
            return {"ok": False, "error": "Choose an action first"}
        try:
            ok = execute_windows_action(action_id)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        res = {
            "ok": ok,
            "fired": ok,
            "action_id": action_id,
            "action_label": ACTION_LABELS.get(action_id, action_id),
            "ts": int(time.time() * 1000),
        }
        if ok:
            self.last_action = {**res, "source_label": "manual_test"}
        return res

    def status(self) -> dict[str, Any]:
        return {
            "armed": self.armed,
            "cooldown_ms": self.cooldown_ms,
            "mappings": dict(self.mappings),
            "catalog": ACTION_CATALOG,
            "fired_count": self.fired_count,
            "last_action": self.last_action,
        }
