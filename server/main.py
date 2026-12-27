"""
Seismic Desk — Lesson 2: Real-Time Seismic Server + Redmi Note 8 Pro Ingestion
===============================================================================
This FastAPI server receives live Accelerometer + Gyroscope streams from:
  1. HyperIMU UDP Stream (FREE, <5 ms lag):  UDP  <laptop-ip>:5555
  2. WebSocket Sensor Stream:                WS   ws://<laptop-ip>:8000/ws/sensor
     (used by tools/simulator.py, /phone web page, and our Lesson 6 Kotlin app)
  3. Sensor Logger HTTP Push (optional):     POST http://<laptop-ip>:8000/api/sensor-logger

And broadcasts every normalized sensor frame in real time to:
  - Browser dashboards on:                   WS   ws://<laptop-ip>:8000/ws/dashboard
"""

import asyncio
from collections import deque
from contextlib import asynccontextmanager
import json
from pathlib import Path
import socket
import time
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from server.actions import ActionController
from server.dsp import ImpactDetector
from server.features import AudioRingBuffer, FEATURE_NAMES
from server.gestures import ComboGestureEngine
from server.ml import DeskClassifier
from server.pairing import PAIR_UDP_PORT, PairingManager, is_localhost_ip
from server.updater import APP_VERSION, DesktopUpdater

import os
import sys

def _resolve_base_dir() -> Path:
    """Resolve static/models paths seamlessly both in dev and inside PyInstaller .exe!"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def _resolve_data_dir() -> Path:
    """Store user desk profiles & action configs in a writable directory."""
    if getattr(sys, "frozen", False):
        # Windows: %APPDATA%\SeismicDesk | macOS: ~/Library/Application Support/SeismicDesk
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "SeismicDesk"
        return Path.home() / ".seismic_desk"
    return Path(__file__).resolve().parent.parent / "models"


STATIC_DIR = _resolve_base_dir() / "server" / "static"
MODELS_ROOT = _resolve_data_dir()
LEGACY_MODEL_PATH = MODELS_ROOT / "desk_profile.joblib"
ACTIONS_PATH = MODELS_ROOT / "actions_config.json"
PAIRING_PATH = MODELS_ROOT / "pairing_config.json"
UDP_PORT = 5555
DISCOVERY_PORT = 5556


def get_lan_ip() -> str:
    """Detect this laptop's local Wi-Fi IPv4 address for easy phone connection."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return str(sock.getsockname()[0])
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


class SeismicHub:
    """Tracks connected browser dashboards, live sensor state, and sample rate."""

    def __init__(self) -> None:
        self.dashboards: set[WebSocket] = set()
        self.ws_sensor_connected: bool = False
        self.last_push_packet_time: float = 0.0
        self.sensor_source: str | None = None
        self._last_broadcast_connected: bool = False
        # Keep arrival timestamps from the last 1.0 second to calculate live Hz
        self._packet_times: deque[float] = deque()
        # Remember latest gyroscope reading so batched sensors stay aligned
        self.latest_gyro: tuple[float, float, float] = (0.0, 0.0, 0.0)
        # Live magnetic-free phone heading on desk (0..360°) + session anchor for zero-drift 360° alignment
        self.latest_yaw_deg: float | None = None
        self.session_yaw_anchor_deg: float | None = None
        self._session_yaw_anchored: bool = False
        self._flat_still_samples: int = 0
        # Synchronized Audio + DSP Detector + Multi-Desk ML + Multi-Tap Combos + PC Actions
        self.audio_buffer = AudioRingBuffer()
        self.detector = ImpactDetector(audio_buffer=self.audio_buffer)
        self.classifier = DeskClassifier(MODELS_ROOT, legacy_model_path=LEGACY_MODEL_PATH)
        self.actions = ActionController(ACTIONS_PATH)
        self.combos = ComboGestureEngine(combo_window_ms=580.0, max_taps=3)
        self.pairing = PairingManager(PAIRING_PATH)
        self.updater = DesktopUpdater()
        # Optional callback registered by native desktop window to pop window to front
        self.show_window_callback: Any = None

    @property
    def sensor_connected(self) -> bool:
        push_alive = (time.monotonic() - self.last_push_packet_time) < 2.5
        return self.ws_sensor_connected or push_alive

    def record_packet(self) -> float:
        """Record a received sensor packet and return the live sample rate (Hz)."""
        now = time.monotonic()
        self._packet_times.append(now)
        cutoff = now - 1.0
        while self._packet_times and self._packet_times[0] < cutoff:
            self._packet_times.popleft()
        return float(len(self._packet_times))

    @property
    def active_reference_yaw_deg(self) -> float | None:
        """Session-anchored gyro yaw (preferred) or saved desk yaw fallback."""
        if self.session_yaw_anchor_deg is not None:
            return self.session_yaw_anchor_deg
        return self.classifier.reference_yaw_deg

    @property
    def delta_yaw_deg(self) -> float:
        """Signed rotation difference (current_yaw - active_reference_yaw) in [-180°, +180°]."""
        cur = self.latest_yaw_deg
        ref = self.active_reference_yaw_deg
        if cur is None or ref is None:
            return 0.0
        return round(((cur - ref + 180.0) % 360.0) - 180.0, 1)

    def lock_session_yaw(self, yaw_deg: float) -> None:
        """Anchor the current magnetic-free gyro heading as 0° (Aligned) for this session."""
        self.session_yaw_anchor_deg = round(float(yaw_deg) % 360.0, 1)
        self._session_yaw_anchored = True
        self._flat_still_samples = 0

    def reset_session_yaw(self) -> None:
        """Prepare to auto-anchor once the freshly connected phone rests flat on the desk."""
        self.session_yaw_anchor_deg = None
        self._session_yaw_anchored = False
        self._flat_still_samples = 0

    def status_payload(self) -> dict[str, Any]:
        active = self.sensor_connected
        audio_active = self.audio_buffer.is_active
        return {
            "type": "status",
            "sensor_connected": active,
            "sensor_source": self.sensor_source if active else None,
            "audio_active": audio_active,
            "audio_source": self.audio_buffer.source if audio_active else None,
            "dashboards": len(self.dashboards),
            "sample_rate_hz": float(len(self._packet_times)) if active else 0.0,
            "orientation": {
                "current_yaw_deg": self.latest_yaw_deg if active else None,
                "reference_yaw_deg": self.active_reference_yaw_deg,
                "delta_yaw_deg": self.delta_yaw_deg if active else 0.0,
            },
            "pairing": self.pairing.status(include_pin=False),
            "dsp": self.detector.stats(),
            "ml": self.classifier.status(),
            "actions": self.actions.status(),
            "gestures": {
                "combo_window_ms": self.combos.combo_window_ms,
                "max_taps": self.combos.max_taps,
            },
        }

    async def connect_dashboard(self, ws: WebSocket) -> None:
        await ws.accept()
        self.dashboards.add(ws)
        await ws.send_text(json.dumps(self.status_payload()))
        if self.detector.recent_events:
            await ws.send_text(json.dumps({
                "type": "recent_events",
                "events": list(self.detector.recent_events),
            }))

    def disconnect_dashboard(self, ws: WebSocket) -> None:
        self.dashboards.discard(ws)

    async def broadcast(self, message: dict[str, Any]) -> None:
        """Send a JSON message to every connected browser dashboard."""
        if not self.dashboards:
            return

        raw = json.dumps(message)
        stale: list[WebSocket] = []

        for ws in list(self.dashboards):
            try:
                await ws.send_text(raw)
            except Exception:
                stale.append(ws)

        for ws in stale:
            self.dashboards.discard(ws)

    async def mark_push_active(self, source: str) -> None:
        """Mark a stateless UDP / HTTP sensor stream as connected."""
        was_connected = self.sensor_connected
        self.last_push_packet_time = time.monotonic()
        if not was_connected or self.sensor_source != source:
            if not was_connected:
                self.detector.reset_baseline()
                self.reset_session_yaw()
            self.sensor_source = source
            self._last_broadcast_connected = True
            await self.broadcast(self.status_payload())

    async def check_timeout(self) -> None:
        """Notify dashboards automatically if a UDP/HTTP phone stream stops."""
        active = self.sensor_connected
        if self._last_broadcast_connected and not active:
            self._last_broadcast_connected = False
            self.sensor_source = None
            self._packet_times.clear()
            self.reset_session_yaw()
            await self.broadcast(self.status_payload())

    async def _handle_combo_commit(self, commit_payload: dict[str, Any]) -> None:
        """Called by ComboGestureEngine when a 1x, 2x, or 3x multi-tap sequence commits."""
        label = commit_payload["label"]
        count = int(commit_payload["count"])
        act_res = await asyncio.to_thread(self.actions.trigger_for_combo, label, count)
        event = {
            **commit_payload,
            "type": "gesture_event",
            "action": act_res,
        }
        await self.broadcast(event)
        if act_res.get("fired") or act_res.get("toggled_ignore"):
            await self.broadcast(self.status_payload())

    async def emit_sensor_frame(
        self,
        *,
        ts_ms: int,
        ax: float,
        ay: float,
        az: float,
        gx: float,
        gy: float,
        gz: float,
        source: str,
        yaw_deg: float | None = None,
        sim_event: dict[str, Any] | None = None,
    ) -> None:
        """Normalize, de-rotate by desk heading, run DSP filter, and broadcast sensor frame + impact events."""
        hz = self.record_packet()
        if yaw_deg is not None:
            self.latest_yaw_deg = round(float(yaw_deg) % 360.0, 1)
            # Auto-anchor magnetic-free GAME_ROTATION_VECTOR once freshly connected phone lies flat & still
            # (~25 frames) so reconnects start cleanly at 0° (Aligned) without stale compass offset!
            if not self._session_yaw_anchored:
                gyro_norm = (gx * gx + gy * gy + gz * gz) ** 0.5
                if abs(az) > 8.2 and gyro_norm < 0.25:
                    self._flat_still_samples += 1
                    if self._flat_still_samples >= 25:
                        self.lock_session_yaw(self.latest_yaw_deg)
                else:
                    self._flat_still_samples = 0
        delta_yaw = self.delta_yaw_deg
        (dx, dy, dz), impact_event = self.detector.process_sample(
            ax=ax,
            ay=ay,
            az=az,
            gx=gx,
            gy=gy,
            gz=gz,
            ts_ms=ts_ms,
            delta_yaw_deg=delta_yaw,
            recording_ignore=(self.classifier.recording_label == "ignore"),
        )
        frame: dict[str, Any] = {
            "type": "sensor_frame",
            "ts": ts_ms,
            "ax": ax,
            "ay": ay,
            "az": az,
            "dx": round(dx, 4),
            "dy": round(dy, 4),
            "dz": round(dz, 4),
            "gx": gx,
            "gy": gy,
            "gz": gz,
            "hz": hz,
            "yaw_deg": self.latest_yaw_deg,
            "delta_yaw_deg": delta_yaw,
            "noise_floor": round(self.detector.noise_floor, 4),
            "source": source,
        }
        if sim_event:
            frame["sim_event"] = sim_event
        await self.broadcast(frame)

        if impact_event is not None:
            vec = impact_event.get("fingerprint", {}).get("vector")
            status_changed = False
            if impact_event.get("accepted") and vec:
                if self.classifier.recording_label:
                    self.combos.cancel_pending()
                    lbl = self.classifier.recording_label
                    count = self.classifier.add_sample(lbl, vec)
                    impact_event["recorded"] = {"label": lbl, "count": count}
                    status_changed = True
                elif self.classifier.is_trained:
                    ori_mode = str(impact_event.get("fingerprint", {}).get("orientation_mode", "aligned"))
                    pred = self.classifier.predict(vec, orientation_mode=ori_mode)
                    if pred is not None:
                        # Combo-Locked Follow-Up Matching:
                        # Tap #1 ALWAYS requires full strict ML confidence + OOD/Ignore filtering.
                        # Once a combo is actively collecting (Tap #1 succeeded < ~600 ms ago),
                        # rapid follow-up taps (#2 / #3) can have residual desk ringing or slight
                        # finger offset. If the valid sharp DSP tap is NOT classified as ignore/noise
                        # and plausibly matches the pending zone (prob >= 0.28), lock it cleanly onto
                        # the active combo so fast 2x/3x taps never drop to 1x or 2x!
                        pending_lbl = self.combos.pending_label
                        if pending_lbl is not None:
                            raw_lbl = str(pred.get("raw_label", "")).strip().lower()
                            raw_conf = float(pred.get("confidence", 0.0))
                            probs = pred.get("probabilities") or {}
                            pending_prob = float(probs.get(pending_lbl, 0.0))
                            is_strong_ignore = (
                                any(tok in raw_lbl for tok in ("ignore", "noise", "typing", "mouse"))
                                and raw_conf >= 0.55
                            )
                            if (not is_strong_ignore) and (
                                (raw_lbl == pending_lbl and raw_conf >= 0.30)
                                or (pending_prob >= 0.28 and (not pred.get("accepted_hit") or pred.get("label") != pending_lbl))
                            ):
                                pred = {
                                    **pred,
                                    "label": pending_lbl,
                                    "zone": pending_lbl if pending_lbl in ("left", "center", "right") else pred.get("zone", "center"),
                                    "confidence": max(raw_conf, pending_prob),
                                    "confident": True,
                                    "ignored": False,
                                    "ood_rejected": False,
                                    "accepted_hit": True,
                                    "combo_locked": True,
                                }

                        impact_event["prediction"] = pred
                        if pred.get("accepted_hit"):
                            lbl = str(pred["label"]).strip().lower()
                            # When Ignore Actions (Sleep Mode) is active, ONLY listen to zones
                            # that have an `ignore_actions` toggle combo so stray taps on other
                            # zones never interrupt a 3x resume sequence — and use a generous
                            # >= 850 ms multi-tap window so resuming always works effortlessly!
                            if self.actions.actions_ignored:
                                ignore_combos = self.actions.ignore_toggle_combos()
                                matching_counts = [
                                    int(ck.split(":")[1])
                                    for ck in ignore_combos
                                    if ck.startswith(f"{lbl}:")
                                ]
                                if matching_counts:
                                    combo_res = await self.combos.register_hit(
                                        label=lbl,
                                        zone=pred["zone"],
                                        confidence=pred["confidence"],
                                        max_mapped_taps=max(matching_counts),
                                        on_commit=self._handle_combo_commit,
                                        is_capturing=lambda: self.detector._capturing,
                                        override_window_ms=max(self.combos.combo_window_ms, 850.0),
                                    )
                                    impact_event["combo"] = combo_res
                            else:
                                max_taps = self.actions.max_mapped_taps(lbl)
                                combo_res = await self.combos.register_hit(
                                    label=lbl,
                                    zone=pred["zone"],
                                    confidence=pred["confidence"],
                                    max_mapped_taps=max_taps,
                                    on_commit=self._handle_combo_commit,
                                    is_capturing=lambda: self.detector._capturing,
                                )
                                impact_event["combo"] = combo_res

            await self.broadcast(impact_event)
            if status_changed:
                await self.broadcast(self.status_payload())


hub = SeismicHub()


def _to_ms(raw_time: Any) -> int:
    """Convert nanoseconds, seconds, or milliseconds into integer milliseconds."""
    try:
        val = float(raw_time)
    except (TypeError, ValueError):
        return int(time.time() * 1000)

    if val > 1e15:      # Nanoseconds
        return int(val / 1_000_000)
    if val > 1e12:      # Milliseconds
        return int(val)
    if val > 1e9:       # Unix seconds
        return int(val * 1000)
    return int(time.time() * 1000)


def parse_hyperimu_line(
    line: str,
) -> tuple[str | None, str | None, int, float, float, float, float, float, float, float | None] | None:
    """
    Parse one UDP IMU line (from our native Kotlin app or HyperIMU) into:
        (source_tag, pair_token, ts_ms, ax, ay, az, gx, gy, gz, yaw_deg)

    Supported formats:
      - Native Kotlin app (paired):      SD,<16-hex-token>,ts_ms,ax,ay,az,gx,gy,gz[,yaw_deg]
      - Native Kotlin app (legacy):      SD,ts_ms,ax,ay,az,gx,gy,gz[,yaw_deg]
      - HyperIMU CSV (3, 4, 6, 7 cols):  [ts,] ax, ay, az [, gx, gy, gz]
      - JSON:                            {"source": "...", "token": "...", "ax": ..., "yaw_deg": ...}
    """
    cleaned = line.strip().rstrip("#,;")
    if not cleaned:
        return None

    # Optional JSON mode
    if cleaned.startswith("{"):
        try:
            obj = json.loads(cleaned)
            acc = obj.get("accelerometer") or obj.get("accel") or {}
            gyr = obj.get("gyroscope") or obj.get("gyro") or {}
            if isinstance(acc, list) and len(acc) >= 3:
                ax, ay, az = float(acc[0]), float(acc[1]), float(acc[2])
            else:
                ax = float(obj.get("ax", acc.get("x", 0.0)))
                ay = float(obj.get("ay", acc.get("y", 0.0)))
                az = float(obj.get("az", acc.get("z", 9.81)))
            if isinstance(gyr, list) and len(gyr) >= 3:
                gx, gy, gz = float(gyr[0]), float(gyr[1]), float(gyr[2])
            else:
                gx = float(obj.get("gx", gyr.get("x", 0.0)))
                gy = float(obj.get("gy", gyr.get("y", 0.0)))
                gz = float(obj.get("gz", gyr.get("z", 0.0)))
            ts_ms = _to_ms(obj.get("ts") or obj.get("timestamp"))
            src = str(obj["source"]) if obj.get("source") else None
            tok = str(obj["token"]).strip() if obj.get("token") else None
            raw_yaw = obj.get("yaw_deg")
            yaw_deg = float(raw_yaw) % 360.0 if isinstance(raw_yaw, (int, float)) else None
            return src, tok, ts_ms, ax, ay, az, gx, gy, gz, yaw_deg
        except Exception:
            return None

    # Standard CSV mode (with optional "SD," native Kotlin prefix + optional paired token)
    parts = [p.strip() for p in cleaned.split(",") if p.strip()]
    source_tag: str | None = None
    pair_token: str | None = None
    if parts and parts[0].upper() == "SD":
        source_tag = "redmi-native"
        parts = parts[1:]
        # Paired native packet carries a 16-char hex token right after "SD," (before numeric ts_ms)
        if parts and len(parts[0]) >= 8 and not parts[0].replace(".", "", 1).replace("-", "", 1).isdigit():
            pair_token = parts[0]
            parts = parts[1:]
        elif parts and len(parts[0]) == 16 and len(parts) >= 8:
            # Edge case: 16-hex token that happened to be all digits (0-9) -> detect by count (>= 8 fields left)
            pair_token = parts[0]
            parts = parts[1:]

    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None

    if len(nums) < 3:
        return None

    # Native Kotlin app always sends leading epoch timestamp:
    #   7 floats -> ts, ax, ay, az, gx, gy, gz
    #   8 floats -> ts, ax, ay, az, gx, gy, gz, yaw_deg
    if source_tag == "redmi-native" and len(nums) >= 7 and nums[0] > 1e6:
        ts_ms = _to_ms(nums[0])
        vals = nums[1:]
    elif len(nums) % 3 == 1 and (len(nums) in (4, 7) or nums[0] > 1e6):
        ts_ms = _to_ms(nums[0])
        vals = nums[1:]
    else:
        ts_ms = int(time.time() * 1000)
        vals = nums

    ax, ay, az = vals[0], vals[1], vals[2]
    if len(vals) >= 6:
        gx, gy, gz = vals[3], vals[4], vals[5]
    else:
        gx, gy, gz = 0.0, 0.0, 0.0
    yaw_deg = (float(vals[6]) % 360.0) if len(vals) >= 7 else None

    return source_tag, pair_token, ts_ms, ax, ay, az, gx, gy, gz, yaw_deg


class HyperIMUProtocol(asyncio.DatagramProtocol):
    """
    Lightweight asyncio UDP receiver for Native Kotlin App & HyperIMU (port 5555).
    UDP has zero handshake overhead -> true <5 ms real-time latency up to 400+ Hz!
    Enforces device pairing token isolation so multiple phones on the same Wi-Fi never cross-talk.
    """

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        self.logged_peer: str | None = None
        self._last_reject_log: float = 0.0

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        text = data.decode("utf-8", errors="ignore")
        peer_ip = addr[0]

        for line in text.splitlines():
            parsed = parse_hyperimu_line(line)
            if not parsed:
                continue

            source_tag, pair_token, ts_ms, ax, ay, az, gx, gy, gz, yaw_deg = parsed

            # Enforce multi-device Wi-Fi isolation: drop packets from unpaired phones!
            if not hub.pairing.is_authorized(client_host=peer_ip, token=pair_token):
                now = time.monotonic()
                if now - self._last_reject_log > 5.0:
                    self._last_reject_log = now
                    print(f"[Pairing] Ignored unpaired UDP stream from {peer_ip}")
                continue

            paired_name = hub.pairing.device_name_for_token(pair_token)
            source = f"{paired_name or source_tag or 'hyperimu'} ({peer_ip})"

            if self.logged_peer != source:
                self.logged_peer = source
                print(f"[UDP Sensor] Receiving live stream from {source} | sample: {line.strip()[:80]}")

            self.loop.create_task(self._forward(source, ts_ms, ax, ay, az, gx, gy, gz, yaw_deg))

    async def _forward(
        self,
        source: str,
        ts_ms: int,
        ax: float,
        ay: float,
        az: float,
        gx: float,
        gy: float,
        gz: float,
        yaw_deg: float | None = None,
    ) -> None:
        await hub.mark_push_active(source)
        hub.latest_gyro = (gx, gy, gz)
        await hub.emit_sensor_frame(
            ts_ms=ts_ms,
            ax=ax,
            ay=ay,
            az=az,
            gx=gx,
            gy=gy,
            gz=gz,
            source=source,
            yaw_deg=yaw_deg,
        )


class DiscoveryProtocol(asyncio.DatagramProtocol):
    """
    Zero-IP Auto-Discovery listener on UDP port 5556.
    Replies immediately to phone probes ("SEISMIC_DISCOVER") with this laptop's LAN IP & ports.
    """

    def __init__(self, http_port: int = 8000) -> None:
        self.http_port = http_port
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def beacon_bytes(self) -> bytes:
        return json.dumps({
            "app": "SeismicDesk",
            "server_id": hub.pairing.server_id,
            "host": get_lan_ip(),
            "hostname": hub.pairing.server_name,
            "http_port": self.http_port,
            "udp_port": UDP_PORT,
            "pairing_required": hub.pairing.require_pairing,
        }).encode("utf-8")

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        text = data.decode("utf-8", errors="ignore").strip()
        if text.startswith("SEISMIC_DISCOVER") and self.transport is not None:
            try:
                self.transport.sendto(self.beacon_bytes(), addr)
            except OSError:
                pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Start UDP sensor listener, Zero-IP discovery beacon, and timeout watchdog."""
    loop = asyncio.get_running_loop()
    udp_transport = None
    disc_transport = None
    disc_proto = DiscoveryProtocol(http_port=8000)

    try:
        udp_transport, _ = await loop.create_datagram_endpoint(
            lambda: HyperIMUProtocol(loop),
            local_addr=("0.0.0.0", UDP_PORT),
        )
        print(f"[Seismic Desk] UDP sensor listener ready on {get_lan_ip()}:{UDP_PORT}")
    except OSError as exc:
        print(f"[Seismic Desk] Warning: Could not bind UDP port {UDP_PORT}: {exc}")

    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("0.0.0.0", DISCOVERY_PORT))
        disc_transport, _ = await loop.create_datagram_endpoint(
            lambda: disc_proto,
            sock=sock,
        )
        print(f"[Seismic Desk] Zero-IP Wi-Fi Discovery active on UDP {DISCOVERY_PORT}")
    except OSError as exc:
        print(f"[Seismic Desk] Warning: Discovery beacon unavailable: {exc}")

    async def watchdog_and_beacon() -> None:
        tick = 0
        while True:
            await asyncio.sleep(1.0)
            await hub.check_timeout()
            tick += 1
            if tick % 2 == 0 and disc_transport is not None:
                try:
                    disc_transport.sendto(disc_proto.beacon_bytes(), ("255.255.255.255", DISCOVERY_PORT))
                except OSError:
                    pass

    watchdog_task = asyncio.create_task(watchdog_and_beacon())
    try:
        yield
    finally:
        watchdog_task.cancel()
        if udp_transport is not None:
            udp_transport.close()
        if disc_transport is not None:
            disc_transport.close()


app = FastAPI(title="Seismic Desk", version=APP_VERSION, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def enforce_pairing_and_nocache(request: Request, call_next):
    """
    1. Enforce multi-device Wi-Fi pairing isolation on remote `/api/*` requests.
       (Localhost desktop UI is always trusted; discovery/health/pair routes stay public.)
    2. Prevent browsers from caching stale JS/CSS across updates.
    """
    path = request.url.path
    client_host = request.client.host if request.client else None
    public_api_paths = {"/api/health", "/api/network-info", "/api/pair/complete", "/api/pair/verify"}

    if path.startswith("/api/") and path not in public_api_paths:
        token = request.headers.get("X-Seismic-Token") or request.query_params.get("token")
        # Pairing management endpoints (rotate PIN, unpair, toggle require_pairing) are localhost-only!
        if path.startswith("/api/pairing/") and not is_localhost_ip(client_host):
            return JSONResponse(
                {"ok": False, "error": "Pairing settings can only be changed on the host computer."},
                status_code=403,
            )
        if not hub.pairing.is_authorized(client_host=client_host, token=token):
            return JSONResponse(
                {"ok": False, "error": "Device not paired with this computer.", "pairing_required": True},
                status_code=401,
            )

    response = await call_next(request)
    if path == "/" or path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response


@app.get("/")
async def index() -> FileResponse:
    """Serve the live Seismograph Dashboard web page."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/phone")
async def phone_page() -> FileResponse:
    """Serve the lightweight mobile browser sensor streamer."""
    return FileResponse(STATIC_DIR / "phone.html")


@app.post("/api/desktop/show")
async def desktop_show_window() -> dict[str, Any]:
    """Bring an already-running native desktop window to front (single-instance guard)."""
    cb = hub.show_window_callback
    if callable(cb):
        try:
            cb()
            return {"ok": True, "shown": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
    return {"ok": True, "shown": False}


@app.get("/api/updater/check")
async def updater_check() -> dict[str, Any]:
    """Check GitHub Releases for a newer Seismic Desk desktop version (minimal metadata)."""
    return await asyncio.to_thread(hub.updater.check_latest)


@app.get("/api/updater/status")
async def updater_status() -> dict[str, Any]:
    """Return current desktop download/verification progress."""
    return {"ok": True, **hub.updater.status()}


@app.post("/api/updater/install")
async def updater_install() -> dict[str, Any]:
    """Download, SHA-256 verify, and install the latest Windows release in-place."""
    return await asyncio.to_thread(hub.updater.start_download_and_install)


# ---------------- Multi-Device Wi-Fi Pairing Endpoints (Phone Code -> PC Claim) ----------------
@app.get("/api/pairing/status")
async def pairing_status() -> dict[str, Any]:
    """Return pairing status and paired phone list."""
    return {"ok": True, "pairing": hub.pairing.status()}


@app.post("/api/pairing/claim")
async def pairing_claim(request: Request) -> dict[str, Any]:
    """
    Localhost-only: PC user enters the 8-character pairing code shown on their phone.
    Decodes the phone's LAN IP directly from the code and sends signed UDP pairing claims
    (both direct unicast to the decoded phone IP AND LAN broadcast fallback on port 5557)
    until the phone responds on `/api/pair/complete` (typically < 150 ms!).
    """
    body = await request.json()
    raw_code = str(body.get("code", "")).strip()
    started = hub.pairing.start_claim(raw_code)
    if not started.get("ok"):
        return started

    claim = started["claim"]
    http_port = request.url.port or 8000
    payload = json.dumps({
        "type": "SEISMIC_PAIR_CLAIM",
        "code": claim["code"],
        "claim_nonce": claim["nonce"],
        "server_id": hub.pairing.server_id,
        "server_name": hub.pairing.server_name,
        "host_ip": get_lan_ip(),
        "http_port": http_port,
        "udp_port": UDP_PORT,
    }).encode("utf-8")

    phone_ip = claim.get("phone_ip")

    def _send_claim_packet() -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            # 1. Direct unicast to the phone IP decoded from the 8-char code (works even if Wi-Fi blocks broadcast!)
            if phone_ip:
                try:
                    sock.sendto(payload, (phone_ip, PAIR_UDP_PORT))
                except OSError:
                    pass
            # 2. LAN broadcast backup (covers multi-homed / non-RFC1918 networks)
            try:
                sock.sendto(payload, ("255.255.255.255", PAIR_UDP_PORT))
            except OSError:
                pass
        finally:
            sock.close()

    # Transmit claim bursts and wait up to 10s for the matching phone to complete pairing
    deadline = time.monotonic() + 10.0
    next_send = 0.0
    while time.monotonic() < deadline:
        now = time.monotonic()
        if now >= next_send:
            await asyncio.to_thread(_send_claim_packet)
            next_send = now + 0.45

        pending = hub.pairing.get_pending_claim()
        if pending and pending.get("completed") and pending.get("nonce") == claim["nonce"]:
            return {
                "ok": True,
                "paired": True,
                "device_name": pending.get("device_name") or "Android Phone",
                "phone_ip": phone_ip,
                "pairing": hub.pairing.status(),
            }
        await asyncio.sleep(0.10)

    return {
        "ok": False,
        "error": (
            f"No phone responded for code {claim['formatted']}. "
            "Make sure both devices are on the same Wi-Fi and the code screen is open on your phone."
        ),
    }


@app.post("/api/pair/complete")
async def pair_complete(request: Request) -> dict[str, Any]:
    """Called by the phone when it receives our UDP claim matching its active 8-char code."""
    body = await request.json()
    res = hub.pairing.complete_claim(
        code=str(body.get("code", "")),
        claim_nonce=str(body.get("claim_nonce", "")),
        device_id=str(body.get("device_id", "")),
        device_name=str(body.get("device_name", "Android Phone")),
    )
    if res.get("ok"):
        await hub.broadcast(hub.status_payload())
    return res


@app.get("/api/pair/verify")
async def pair_verify(request: Request) -> dict[str, Any]:
    """Check whether a phone's saved token is still paired with THIS computer."""
    token = request.headers.get("X-Seismic-Token") or request.query_params.get("token")
    paired = hub.pairing.is_valid_token(token)
    return {
        "ok": True,
        "paired": paired,
        "require_pairing": hub.pairing.require_pairing,
        "server_id": hub.pairing.server_id,
        "server_name": hub.pairing.server_name,
    }


@app.post("/api/pairing/unpair")
async def pairing_unpair(request: Request) -> dict[str, Any]:
    """Remove a paired phone (or all paired phones) from this computer (localhost only)."""
    body = await request.json()
    if body.get("all"):
        st = hub.pairing.unpair_all()
    else:
        st = hub.pairing.unpair_device(str(body.get("device_id", "")))
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "pairing": st}


@app.post("/api/pairing/config")
async def pairing_config(request: Request) -> dict[str, Any]:
    """Toggle strict Wi-Fi pairing isolation ON/OFF (localhost only)."""
    body = await request.json()
    st = hub.pairing.set_require_pairing(bool(body.get("require_pairing", True)))
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "pairing": st}


@app.get("/api/health")
async def health() -> dict[str, Any]:
    """Quick health-check endpoint (also great to open on your phone to test Wi-Fi)."""
    return {
        "status": "ok",
        "project": "Seismic Desk",
        "lesson": 6,
        "udp_port": UDP_PORT,
        "feature_count": len(FEATURE_NAMES),
        **hub.status_payload(),
    }


@app.get("/api/features/schema")
async def features_schema() -> dict[str, Any]:
    """Return the ordered list of 28 vibration + audio ML features extracted per impact."""
    return {"count": len(FEATURE_NAMES), "features": FEATURE_NAMES}


@app.get("/api/ml/status")
async def ml_status() -> dict[str, Any]:
    """Return current training samples, recording state, and trained model metrics."""
    return hub.classifier.status()


@app.post("/api/ml/record/start")
async def ml_record_start(request: Request) -> dict[str, Any]:
    """Start capturing every valid desk impact into the chosen class label."""
    body = await request.json()
    label = str(body.get("label", "")).strip()
    try:
        # Auto-anchor the phone's initial flat desk heading on calibration recording
        if hub.latest_yaw_deg is not None and (not hub._session_yaw_anchored or hub.classifier.reference_yaw_deg is None):
            hub.lock_session_yaw(hub.latest_yaw_deg)
            hub.classifier.set_reference_yaw(hub.latest_yaw_deg, save=False)
        clean = hub.classifier.start_recording(label)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "recording_label": clean, "ml": hub.classifier.status()}


@app.post("/api/ml/orientation/lock")
async def ml_orientation_lock(request: Request) -> dict[str, Any]:
    """Lock the phone's current compass angle (degrees) as this desk's saved orientation (keeps all taps!)."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    yaw = body.get("yaw_deg") if isinstance(body, dict) else None
    target_yaw = float(yaw) if isinstance(yaw, (int, float)) else hub.latest_yaw_deg
    if target_yaw is None:
        return {"ok": False, "error": "Connect the Android app first so the phone angle can be read."}
    hub.lock_session_yaw(target_yaw)
    status = hub.classifier.set_reference_yaw(target_yaw, save=True)
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "ml": status, "orientation": hub.status_payload()["orientation"]}


@app.post("/api/ml/record/stop")
async def ml_record_stop() -> dict[str, Any]:
    """Stop recording training samples and return to live prediction mode."""
    hub.classifier.stop_recording()
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "ml": hub.classifier.status()}


@app.post("/api/ml/sample/undo")
async def ml_sample_undo(request: Request) -> dict[str, Any]:
    """Remove the most recently recorded sample from a class."""
    body = await request.json()
    label = str(body.get("label", "")).strip()
    count = hub.classifier.undo_last(label)
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "label": label, "count": count, "ml": hub.classifier.status()}


@app.post("/api/ml/sample/clear")
async def ml_sample_clear(request: Request) -> dict[str, Any]:
    """Clear samples for one class or reset the entire desk calibration."""
    body = await request.json()
    clear_all = bool(body.get("all", False))
    label = str(body.get("label", "")).strip() or None
    hub.classifier.clear_samples(label=label, clear_all=clear_all)
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "ml": hub.classifier.status()}


@app.post("/api/ml/train")
async def ml_train(request: Request) -> dict[str, Any]:
    """Train the scikit-learn desk classifier in < 1 second and save to disk."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    model_type = str((body or {}).get("model_type", "rf")).lower()
    try:
        if hub.classifier.reference_yaw_deg is None and hub.latest_yaw_deg is not None:
            hub.classifier.set_reference_yaw(hub.latest_yaw_deg, save=False)
        status = hub.classifier.train(model_type=model_type)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "ml": status}


@app.post("/api/ml/desks/create")
async def ml_desk_create(request: Request) -> dict[str, Any]:
    """Create and switch to a fresh named physical desk profile."""
    body = await request.json()
    name = str(body.get("name", "")).strip()
    try:
        status = hub.classifier.create_desk(name)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    hub.combos.cancel_pending()
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "ml": status}


@app.post("/api/ml/desks/switch")
async def ml_desk_switch(request: Request) -> dict[str, Any]:
    """Switch active physical desk profile (e.g. Home Desk <-> Office Desk)."""
    body = await request.json()
    desk_id = str(body.get("desk_id", "home_desk")).strip()
    status = hub.classifier.switch_desk(desk_id)
    hub.combos.cancel_pending()
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "ml": status}


@app.post("/api/ml/desks/delete")
async def ml_desk_delete(request: Request) -> dict[str, Any]:
    """Delete a saved custom desk profile."""
    body = await request.json()
    desk_id = str(body.get("desk_id", "")).strip()
    try:
        status = hub.classifier.delete_desk(desk_id)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "ml": status}


@app.post("/api/gestures/config")
async def gestures_config(request: Request) -> dict[str, Any]:
    """Adjust the multi-tap combo window (ms) for 1x / 2x / 3x tap detection."""
    body = await request.json()
    if "combo_window_ms" in body:
        hub.combos.set_window_ms(float(body["combo_window_ms"]))
    await hub.broadcast(hub.status_payload())
    return {
        "ok": True,
        "gestures": {"combo_window_ms": hub.combos.combo_window_ms, "max_taps": hub.combos.max_taps},
    }


@app.get("/api/actions/status")
async def actions_status() -> dict[str, Any]:
    """Return PC automation profiles, multi-tap mappings, custom macros, and history."""
    return hub.actions.status()


@app.post("/api/actions/config")
async def actions_config(request: Request) -> dict[str, Any]:
    """Arm/disarm PC actions, switch presets, or update 1x/2x/3x mappings."""
    body = await request.json()
    if isinstance(body, dict) and "actions_ignored" in body:
        hub.combos.cancel_pending()
    updated = hub.actions.update_config(body if isinstance(body, dict) else {})
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "actions": updated}


@app.post("/api/actions/presets/create")
async def actions_preset_create(request: Request) -> dict[str, Any]:
    """Create a new user preset via the '+ New Preset' button."""
    body = await request.json()
    try:
        updated = hub.actions.create_preset(str(body.get("name", "")))
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "actions": updated}


@app.post("/api/actions/presets/delete")
async def actions_preset_delete(request: Request) -> dict[str, Any]:
    """Delete a custom user preset."""
    body = await request.json()
    try:
        updated = hub.actions.delete_preset(str(body.get("preset_id", "")))
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "actions": updated}


@app.post("/api/actions/custom/add")
async def actions_custom_add(request: Request) -> dict[str, Any]:
    """Create a custom user hotkey or URL launch action."""
    body = await request.json()
    try:
        created = hub.actions.add_custom_action(
            label=str(body.get("label", "")),
            kind=str(body.get("kind", "hotkey")),
            value=str(body.get("value", "")),
        )
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "created": created, "actions": hub.actions.status()}


@app.post("/api/actions/custom/delete")
async def actions_custom_delete(request: Request) -> dict[str, Any]:
    """Delete a custom macro action."""
    body = await request.json()
    ok = hub.actions.delete_custom_action(str(body.get("action_id", "")))
    await hub.broadcast(hub.status_payload())
    return {"ok": ok, "actions": hub.actions.status()}


@app.post("/api/actions/test")
async def actions_test(request: Request) -> dict[str, Any]:
    """Manually test a single Windows shortcut from the dashboard."""
    body = await request.json()
    action_id = str(body.get("action_id", "none"))
    res = await asyncio.to_thread(hub.actions.test_action, action_id)
    await hub.broadcast(hub.status_payload())
    return {**res, "actions": hub.actions.status()}


@app.get("/api/dsp/config")
async def get_dsp_config() -> dict[str, Any]:
    """Return current DSP detector configuration and live counters."""
    return hub.detector.stats()


@app.post("/api/dsp/config")
async def update_dsp_config(request: Request) -> dict[str, Any]:
    """Update DSP sensitivity/sharpness parameters live from the dashboard."""
    body = await request.json()
    hub.detector.update_config(body if isinstance(body, dict) else {})
    stats = hub.detector.stats()
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "dsp": stats}


@app.post("/api/dsp/reset")
async def reset_dsp_baseline() -> dict[str, Any]:
    """Re-zero the server-side gravity/tilt baseline (Tare / Zero Flat)."""
    hub.detector.reset_baseline()
    hub.reset_session_yaw()
    await hub.broadcast(hub.status_payload())
    return {"ok": True, "dsp": hub.detector.stats()}


@app.get("/api/network-info")
async def network_info(request: Request) -> dict[str, Any]:
    """Return this laptop's LAN IP and ready-to-paste phone streaming settings."""
    lan_ip = get_lan_ip()
    port = request.url.port or 8000
    return {
        "lan_ip": lan_ip,
        "port": port,
        "udp_port": UDP_PORT,
        "sensor_logger_url": f"http://{lan_ip}:{port}/api/sensor-logger",
        "websocket_url": f"ws://{lan_ip}:{port}/ws/sensor",
        "health_url": f"http://{lan_ip}:{port}/api/health",
        "phone_web_url": f"http://{lan_ip}:{port}/phone",
    }


@app.post("/api/sensor-logger")
async def ingest_sensor_logger(request: Request) -> dict[str, Any]:
    """Optional HTTP Push endpoint for Sensor Logger."""
    try:
        body = await request.json()
    except Exception:
        return {"ok": False, "error": "Invalid JSON body"}

    payload = body.get("payload", [])
    if not isinstance(payload, list):
        return {"ok": False, "error": "Expected 'payload' list"}

    device_id = str(body.get("deviceId") or "redmi-note-8-pro")[:24]
    source = f"sensor-logger ({device_id})"
    await hub.mark_push_active(source)

    accel_names = {
        str(item.get("name", "")).lower()
        for item in payload
        if isinstance(item, dict)
    }
    chosen_accel = None
    for candidate in ("totalacceleration", "accelerometeruncalibrated", "accelerometer"):
        if candidate in accel_names:
            chosen_accel = candidate
            break

    accepted = 0
    for item in payload:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).lower()
        values = item.get("values")
        if not isinstance(values, dict):
            continue

        if name in ("gyroscope", "gyroscopeuncalibrated"):
            hub.latest_gyro = (
                float(values.get("x", 0.0)),
                float(values.get("y", 0.0)),
                float(values.get("z", 0.0)),
            )
        elif chosen_accel and name == chosen_accel:
            gx, gy, gz = hub.latest_gyro
            await hub.emit_sensor_frame(
                ts_ms=_to_ms(item.get("time")),
                ax=float(values.get("x", 0.0)),
                ay=float(values.get("y", 0.0)),
                az=float(values.get("z", 9.81)),
                gx=gx,
                gy=gy,
                gz=gz,
                source=source,
            )
            accepted += 1

    return {"ok": True, "accepted": accepted, "sensor": chosen_accel}


@app.websocket("/ws/sensor")
async def sensor_socket(ws: WebSocket) -> None:
    """WebSocket sensor ingestion (simulator, /phone web page, and native app)."""
    host = ws.client.host if ws.client else None
    token = ws.query_params.get("token")
    if not hub.pairing.is_authorized(client_host=host, token=token):
        await ws.close(code=4401, reason="Pairing required")
        return
    await ws.accept()
    hub.ws_sensor_connected = True
    hub._last_broadcast_connected = True
    hub.sensor_source = "unknown-sensor"
    hub._packet_times.clear()
    hub.detector.reset_baseline()
    hub.reset_session_yaw()
    await hub.broadcast(hub.status_payload())

    try:
        while True:
            raw_text = await ws.receive_text()
            try:
                packet = json.loads(raw_text)
            except json.JSONDecodeError:
                continue

            source = str(packet.get("source") or hub.sensor_source)
            if source != hub.sensor_source:
                hub.sensor_source = source
                await hub.broadcast(hub.status_payload())

            gx = float(packet.get("gx", 0.0))
            gy = float(packet.get("gy", 0.0))
            gz = float(packet.get("gz", 0.0))
            hub.latest_gyro = (gx, gy, gz)

            await hub.emit_sensor_frame(
                ts_ms=_to_ms(packet.get("ts")),
                ax=float(packet.get("ax", 0.0)),
                ay=float(packet.get("ay", 0.0)),
                az=float(packet.get("az", 9.81)),
                gx=gx,
                gy=gy,
                gz=gz,
                source=source,
                sim_event=packet.get("sim_event") if isinstance(packet.get("sim_event"), dict) else None,
            )

    except WebSocketDisconnect:
        pass
    finally:
        hub.ws_sensor_connected = False
        hub._last_broadcast_connected = False
        hub.sensor_source = None
        hub._packet_times.clear()
        await hub.broadcast(hub.status_payload())


@app.websocket("/ws/audio")
async def audio_socket(ws: WebSocket) -> None:
    """
    Real-time acoustic feature stream (Web Audio API mic or Android dual-mic).
    Enforces device pairing token on remote LAN connections.
    """
    host = ws.client.host if ws.client else None
    token = ws.query_params.get("token")
    if not hub.pairing.is_authorized(client_host=host, token=token):
        await ws.close(code=4401, reason="Pairing required")
        return
    await ws.accept()
    was_active = hub.audio_buffer.is_active
    last_src: str | None = None
    try:
        while True:
            raw_text = await ws.receive_text()
            try:
                pkt = json.loads(raw_text)
            except json.JSONDecodeError:
                continue

            last_src = str(pkt.get("source") or "browser-mic")
            hub.audio_buffer.push(
                rms=float(pkt.get("rms", 0.0)),
                centroid_hz=float(pkt.get("centroid_hz", 0.0)),
                low_ratio=float(pkt.get("low_ratio", 0.0)),
                mid_ratio=float(pkt.get("mid_ratio", 0.0)),
                high_ratio=float(pkt.get("high_ratio", 0.0)),
                lr_diff=float(pkt.get("lr_diff", 0.0)),
                itd_samples=float(pkt.get("itd_samples", 0.0)),
                source=last_src,
            )
            if not was_active:
                was_active = True
                await hub.broadcast(hub.status_payload())
    except WebSocketDisconnect:
        pass
    finally:
        hub.audio_buffer.clear_source(last_src)
        await hub.broadcast(hub.status_payload())


@app.websocket("/ws/dashboard")
async def dashboard_socket(ws: WebSocket) -> None:
    """Output WebSocket for live browser dashboards and paired Android apps."""
    host = ws.client.host if ws.client else None
    token = ws.query_params.get("token")
    if not hub.pairing.is_authorized(client_host=host, token=token):
        await ws.close(code=4401, reason="Pairing required")
        return
    await hub.connect_dashboard(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.disconnect_dashboard(ws)
