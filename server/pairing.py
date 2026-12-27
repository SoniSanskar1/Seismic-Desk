"""
Seismic Desk — Wi-Fi Multi-Device Pairing & Isolation Manager
==============================================================
Solves multi-user / multi-device conflicts on shared Wi-Fi networks:
  - Gives every laptop/PC a persistent unique `server_id` (e.g. `sd_a4f9c210`) and
    a 4-digit Pair PIN (e.g. `4829`) stored in `%APPDATA%\SeismicDesk\pairing_config.json`.
  - Pairs phones once via `POST /api/pair` -> issues a persistent per-device token.
  - Enforces strict token verification on ALL remote UDP (port 5555), WebSocket
    (`/ws/audio`, `/ws/dashboard`, `/ws/sensor`), and remote HTTP API traffic so
    two people on the same Wi-Fi NEVER interfere with each other's PCs!
  - Always trusts localhost (`127.0.0.1` / `::1`) so the local desktop app works seamlessly.
"""

import json
from pathlib import Path
import secrets
import socket
import time
from typing import Any


def is_localhost_ip(host: str | None) -> bool:
    if not host:
        return False
    clean = host.strip().lower()
    return clean in ("127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1")


class PairingManager:
    """Manages unique server identity, 4-digit Pair PIN, and paired mobile devices."""

    def __init__(self, config_path: Path) -> None:
        self.config_path = config_path
        self.server_id: str = f"sd_{secrets.token_hex(4)}"
        self.server_name: str = socket.gethostname()[:32] or "Seismic PC"
        self.pair_pin: str = self._new_pin()
        self.require_pairing: bool = True
        self.devices: dict[str, dict[str, Any]] = {}  # token -> device record
        self._load_or_init()

    @staticmethod
    def _new_pin() -> str:
        return f"{secrets.randbelow(9000) + 1000}"

    def _load_or_init(self) -> None:
        if self.config_path.exists():
            try:
                saved = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(saved.get("server_id"), str) and saved["server_id"].strip():
                    self.server_id = saved["server_id"].strip()[:24]
                if isinstance(saved.get("server_name"), str) and saved["server_name"].strip():
                    self.server_name = saved["server_name"].strip()[:32]
                if isinstance(saved.get("pair_pin"), str) and len(saved["pair_pin"].strip()) == 4:
                    self.pair_pin = saved["pair_pin"].strip()
                if isinstance(saved.get("require_pairing"), bool):
                    self.require_pairing = saved["require_pairing"]
                if isinstance(saved.get("devices"), dict):
                    self.devices = saved["devices"]
                return
            except Exception as exc:
                print(f"[Pairing] Could not load saved pairing config: {exc}")
        self._save()

    def _save(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(
            json.dumps(
                {
                    "server_id": self.server_id,
                    "server_name": self.server_name,
                    "pair_pin": self.pair_pin,
                    "require_pairing": self.require_pairing,
                    "devices": self.devices,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    def rotate_pin(self) -> str:
        self.pair_pin = self._new_pin()
        self._save()
        return self.pair_pin

    def set_require_pairing(self, enabled: bool) -> dict[str, Any]:
        self.require_pairing = bool(enabled)
        self._save()
        return self.status()

    def pair_device(self, *, pin: str, device_id: str, device_name: str) -> dict[str, Any]:
        clean_pin = str(pin).strip()
        if clean_pin != self.pair_pin:
            return {"ok": False, "error": "Invalid 4-digit Pair PIN. Check the code on your computer."}

        clean_dev_id = str(device_id).strip()[:48] or f"phone_{secrets.token_hex(4)}"
        clean_name = str(device_name).strip()[:40] or "Android Phone"

        # Reuse existing token if this exact device_id is re-pairing
        for tok, rec in self.devices.items():
            if rec.get("device_id") == clean_dev_id:
                rec["name"] = clean_name
                rec["last_seen_at"] = int(time.time() * 1000)
                self._save()
                return {
                    "ok": True,
                    "server_id": self.server_id,
                    "server_name": self.server_name,
                    "token": tok,
                    "device_name": clean_name,
                }

        # Short, high-entropy 16-hex token (64 bits — compact for 400 Hz UDP lines!)
        token = secrets.token_hex(8)
        now = int(time.time() * 1000)
        self.devices[token] = {
            "device_id": clean_dev_id,
            "name": clean_name,
            "paired_at": now,
            "last_seen_at": now,
        }
        self._save()
        return {
            "ok": True,
            "server_id": self.server_id,
            "server_name": self.server_name,
            "token": token,
            "device_name": clean_name,
        }

    def unpair_device(self, device_id: str) -> dict[str, Any]:
        clean = str(device_id).strip()
        removed = False
        for tok in list(self.devices.keys()):
            if self.devices[tok].get("device_id") == clean or tok == clean:
                del self.devices[tok]
                removed = True
        if removed:
            self._save()
        return self.status()

    def unpair_all(self) -> dict[str, Any]:
        self.devices.clear()
        self._save()
        return self.status()

    def is_valid_token(self, token: str | None) -> bool:
        if not token:
            return False
        return str(token).strip() in self.devices

    def device_name_for_token(self, token: str | None) -> str | None:
        if not token:
            return None
        rec = self.devices.get(str(token).strip())
        return str(rec.get("name")) if rec else None

    def is_authorized(self, *, client_host: str | None, token: str | None) -> bool:
        """
        Authorization check for HTTP, WebSocket, and UDP traffic:
          - Localhost (127.0.0.1 / ::1) is ALWAYS trusted.
          - If `require_pairing` is False (Open Mode), allow any LAN client.
          - Otherwise, require a valid paired device token issued by THIS laptop!
        """
        if is_localhost_ip(client_host):
            return True
        if not self.require_pairing:
            return True
        return self.is_valid_token(token)

    def status(self, *, include_pin: bool = True) -> dict[str, Any]:
        dev_list = [
            {
                "device_id": rec.get("device_id", ""),
                "name": rec.get("name", "Android Phone"),
                "paired_at": rec.get("paired_at", 0),
            }
            for rec in self.devices.values()
        ]
        out: dict[str, Any] = {
            "server_id": self.server_id,
            "server_name": self.server_name,
            "require_pairing": self.require_pairing,
            "paired_count": len(dev_list),
            "devices": dev_list,
        }
        if include_pin:
            out["pair_pin"] = self.pair_pin
        return out
