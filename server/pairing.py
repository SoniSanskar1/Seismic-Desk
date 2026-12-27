"""
Seismic Desk — Wi-Fi Multi-Device Pairing & Isolation Manager
==============================================================
Code-First Phone <-> PC Pairing for Shared Wi-Fi Networks:
  1. Phone generates a clean 8-char alphanumeric pairing code (`XXXX-XXXX`) that
     carries the phone's LAN IPv4 address + a random 14-bit secret (40 bits total
     in Crockford Base32, scrambled so every generated code looks fresh).
  2. User enters ONLY that 8-char code on their Windows/Mac PC.
  3. PC decodes the phone's exact Wi-Fi IP directly from the code and sends a
     signed UDP pairing claim (`SEISMIC_PAIR_CLAIM` on port 5557, both unicast
     to the decoded phone IP AND LAN broadcast fallback) carrying the PC's own
     `host_ip`, `http_port`, `udp_port`, `server_id`, `server_name`, and `claim_nonce`.
  4. Only the phone holding that EXACT 8-char code accepts the claim, posts back
     to `POST http://<pc_ip>:<http_port>/api/pair/complete`, receives a persistent
     per-device token, and both Phone & PC automatically enter the full Seismic Desk UI!
  5. All subsequent UDP (5555), WebSocket, and remote HTTP API traffic enforces
     strict per-device token isolation so User A and User B on the same Wi-Fi
     NEVER see or interfere with each other's devices.
"""

import json
from pathlib import Path
import secrets
import socket
import time
from typing import Any

PAIR_UDP_PORT = 5557
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 32 unambiguous chars (5 bits/char)
_CHAR_TO_VAL = {ch: idx for idx, ch in enumerate(CODE_ALPHABET)}


def is_localhost_ip(host: str | None) -> bool:
    if not host:
        return False
    clean = host.strip().lower()
    return clean in ("127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1")


def normalize_pair_code(raw: str) -> str:
    """Strip spaces/dashes and uppercase an 8-char alphanumeric pairing code."""
    return "".join(ch for ch in str(raw).upper() if ch in _CHAR_TO_VAL)


def _whiten_mask26(secret14: int) -> int:
    return ((secret14 * 0x9E3779B9) ^ (secret14 << 13) ^ 0x2A5F9C3) & ((1 << 26) - 1)


def encode_pair_code(ipv4: str | None, secret14: int | None = None) -> str:
    """
    Encode a LAN IPv4 address + 14-bit random secret into an 8-char alphanumeric code (`XXXX-XXXX`).
    Supports all RFC-1918 private Wi-Fi subnets (`192.168.x.y`, `10.x.y.z`, `172.16-31.x.y`)
    plus a broadcast-only fallback for non-standard IPs.
    """
    sec = (int(secret14) & 0x3FFF) if secret14 is not None else (secrets.randbelow(16383) + 1)
    if sec == 0:
        sec = 1

    subnet_type = 3
    ip24 = secrets.randbits(24)

    if ipv4:
        parts = ipv4.strip().split(".")
        if len(parts) == 4 and all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
            b0, b1, b2, b3 = (int(p) for p in parts)
            if b0 == 192 and b1 == 168:
                subnet_type = 0
                salt8 = secrets.randbits(8)
                ip24 = (salt8 << 16) | (b2 << 8) | b3
            elif b0 == 10:
                subnet_type = 1
                ip24 = (b1 << 16) | (b2 << 8) | b3
            elif b0 == 172 and 16 <= b1 <= 31:
                subnet_type = 2
                salt4 = secrets.randbits(4)
                ip24 = (salt4 << 20) | ((b1 - 16) << 16) | (b2 << 8) | b3

    top26 = ((subnet_type & 0x3) << 24) | (ip24 & 0xFFFFFF)
    scrambled_top26 = top26 ^ _whiten_mask26(sec)
    val40 = (scrambled_top26 << 14) | sec

    chars = []
    for shift in range(35, -1, -5):
        chars.append(CODE_ALPHABET[(val40 >> shift) & 0x1F])
    raw8 = "".join(chars)
    return f"{raw8[:4]}-{raw8[4:]}"


def decode_pair_code(code: str) -> dict[str, Any] | None:
    """
    Decode an 8-char pairing code (`XXXX-XXXX` or `XXXXXXXX`) into:
      {"code": "XXXXXXXX", "formatted": "XXXX-XXXX", "phone_ip": "192.168.0.12" | None, "secret": int}
    Returns None if invalid length or invalid characters.
    """
    clean = normalize_pair_code(code)
    if len(clean) != 8:
        return None

    val40 = 0
    for ch in clean:
        val40 = (val40 << 5) | _CHAR_TO_VAL[ch]

    sec = val40 & 0x3FFF
    scrambled_top26 = (val40 >> 14) & ((1 << 26) - 1)
    top26 = scrambled_top26 ^ _whiten_mask26(sec)

    subnet_type = (top26 >> 24) & 0x3
    ip24 = top26 & 0xFFFFFF

    phone_ip: str | None = None
    if subnet_type == 0:
        phone_ip = f"192.168.{(ip24 >> 8) & 0xFF}.{ip24 & 0xFF}"
    elif subnet_type == 1:
        phone_ip = f"10.{(ip24 >> 16) & 0xFF}.{(ip24 >> 8) & 0xFF}.{ip24 & 0xFF}"
    elif subnet_type == 2:
        b1 = 16 + ((ip24 >> 16) & 0xF)
        phone_ip = f"172.{b1}.{(ip24 >> 8) & 0xFF}.{ip24 & 0xFF}"

    return {
        "code": clean,
        "formatted": f"{clean[:4]}-{clean[4:]}",
        "phone_ip": phone_ip,
        "secret": sec,
    }


class PairingManager:
    """Manages unique server identity, PC-initiated 8-char code claims, and paired phones."""

    def __init__(self, config_path: Path) -> None:
        self.config_path = config_path
        self.server_id: str = f"sd_{secrets.token_hex(4)}"
        self.server_name: str = socket.gethostname()[:32] or "Seismic PC"
        self.require_pairing: bool = True
        self.devices: dict[str, dict[str, Any]] = {}  # token -> device record
        # Active outbound PC -> Phone claim state (ephemeral, expires in 30s)
        self._pending_claim: dict[str, Any] | None = None
        self._load_or_init()

    def _load_or_init(self) -> None:
        if self.config_path.exists():
            try:
                saved = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(saved.get("server_id"), str) and saved["server_id"].strip():
                    self.server_id = saved["server_id"].strip()[:24]
                if isinstance(saved.get("server_name"), str) and saved["server_name"].strip():
                    self.server_name = saved["server_name"].strip()[:32]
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
                    "require_pairing": self.require_pairing,
                    "devices": self.devices,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    def set_require_pairing(self, enabled: bool) -> dict[str, Any]:
        self.require_pairing = bool(enabled)
        self._save()
        return self.status()

    def start_claim(self, raw_code: str) -> dict[str, Any]:
        """Validate & decode the phone's 8-char code and register a short-lived claim nonce."""
        decoded = decode_pair_code(raw_code)
        if decoded is None:
            return {"ok": False, "error": "Enter the full 8-character pairing code shown on your phone."}

        nonce = secrets.token_hex(8)
        self._pending_claim = {
            "code": decoded["code"],
            "formatted": decoded["formatted"],
            "phone_ip": decoded["phone_ip"],
            "nonce": nonce,
            "created_at": time.monotonic(),
            "expires_at": time.monotonic() + 30.0,
            "completed": False,
            "device_name": None,
        }
        return {"ok": True, "claim": dict(self._pending_claim)}

    def get_pending_claim(self) -> dict[str, Any] | None:
        c = self._pending_claim
        if c is None:
            return None
        if time.monotonic() > c["expires_at"] and not c.get("completed"):
            return None
        return c

    def complete_claim(
        self,
        *,
        code: str,
        claim_nonce: str,
        device_id: str,
        device_name: str,
    ) -> dict[str, Any]:
        """Called by the phone once it receives our UDP claim matching its active 8-char code."""
        c = self._pending_claim
        clean_code = normalize_pair_code(code)
        clean_nonce = str(claim_nonce).strip()

        if c is None or time.monotonic() > c["expires_at"]:
            return {"ok": False, "error": "Pairing session expired. Click Connect again on your PC."}
        if clean_code != c["code"] or clean_nonce != c["nonce"]:
            return {"ok": False, "error": "Pairing code or session mismatch."}

        clean_dev_id = str(device_id).strip()[:48] or f"phone_{secrets.token_hex(4)}"
        clean_name = str(device_name).strip()[:40] or "Android Phone"

        # Reuse existing token if this exact phone is re-pairing
        token = None
        for existing_tok, rec in self.devices.items():
            if rec.get("device_id") == clean_dev_id:
                rec["name"] = clean_name
                rec["last_seen_at"] = int(time.time() * 1000)
                token = existing_tok
                break

        if token is None:
            token = secrets.token_hex(8)
            now = int(time.time() * 1000)
            self.devices[token] = {
                "device_id": clean_dev_id,
                "name": clean_name,
                "paired_at": now,
                "last_seen_at": now,
            }

        c["completed"] = True
        c["device_name"] = clean_name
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
        self._pending_claim = None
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
        if is_localhost_ip(client_host):
            return True
        if not self.require_pairing:
            return True
        return self.is_valid_token(token)

    def status(self, *, include_pin: bool = False) -> dict[str, Any]:
        dev_list = [
            {
                "device_id": rec.get("device_id", ""),
                "name": rec.get("name", "Android Phone"),
                "paired_at": rec.get("paired_at", 0),
            }
            for rec in self.devices.values()
        ]
        return {
            "server_id": self.server_id,
            "server_name": self.server_name,
            "require_pairing": self.require_pairing,
            "paired_count": len(dev_list),
            "devices": dev_list,
        }
