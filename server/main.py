"""
Seismic Desk — Lesson 2: Real-Time Seismic Server + Redmi Note 8 Pro Ingestion
===============================================================================
This FastAPI server receives live Accelerometer + Gyroscope streams from:
  1. WebSocket sensor stream:  ws://<laptop-ip>:8000/ws/sensor
     (used by tools/simulator.py, /phone web streamer, and our Lesson 6 Kotlin app)
  2. HTTP Push sensor stream:  POST http://<laptop-ip>:8000/api/sensor-logger
     (plug-and-play with the free "Sensor Logger" Android app over Wi-Fi!)

And broadcasts every normalized sensor frame in real time to:
  - Browser dashboards on:     ws://<laptop-ip>:8000/ws/dashboard
"""

from collections import deque
import json
from pathlib import Path
import socket
import time
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title="Seismic Desk Server", version="0.2.0 (Lesson 2)")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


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
        self.last_http_packet_time: float = 0.0
        self.sensor_source: str | None = None
        # Keep arrival timestamps from the last 1.0 second to calculate live Hz
        self._packet_times: deque[float] = deque()
        # Remember latest gyroscope reading so batched HTTP sensors stay aligned
        self.latest_gyro: tuple[float, float, float] = (0.0, 0.0, 0.0)

    @property
    def sensor_connected(self) -> bool:
        http_alive = (time.monotonic() - self.last_http_packet_time) < 3.0
        return self.ws_sensor_connected or http_alive

    def record_packet(self) -> float:
        """Record a received sensor packet and return the live sample rate (Hz)."""
        now = time.monotonic()
        self._packet_times.append(now)
        cutoff = now - 1.0
        while self._packet_times and self._packet_times[0] < cutoff:
            self._packet_times.popleft()
        return float(len(self._packet_times))

    def status_payload(self) -> dict[str, Any]:
        active = self.sensor_connected
        return {
            "type": "status",
            "sensor_connected": active,
            "sensor_source": self.sensor_source if active else None,
            "dashboards": len(self.dashboards),
            "sample_rate_hz": float(len(self._packet_times)) if active else 0.0,
        }

    async def connect_dashboard(self, ws: WebSocket) -> None:
        await ws.accept()
        self.dashboards.add(ws)
        await ws.send_text(json.dumps(self.status_payload()))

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
        sim_event: dict[str, Any] | None = None,
    ) -> None:
        """Normalize and broadcast a single accelerometer + gyroscope frame."""
        hz = self.record_packet()
        frame: dict[str, Any] = {
            "type": "sensor_frame",
            "ts": ts_ms,
            "ax": ax,
            "ay": ay,
            "az": az,
            "gx": gx,
            "gy": gy,
            "gz": gz,
            "hz": hz,
            "source": source,
        }
        if sim_event:
            frame["sim_event"] = sim_event
        await self.broadcast(frame)


hub = SeismicHub()


@app.get("/")
async def index() -> FileResponse:
    """Serve the live Seismograph Dashboard web page."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/phone")
async def phone_page() -> FileResponse:
    """Serve the lightweight mobile browser sensor streamer."""
    return FileResponse(STATIC_DIR / "phone.html")


@app.get("/api/health")
async def health() -> dict[str, Any]:
    """Quick health-check endpoint (also great to open on your phone to test Wi-Fi)."""
    return {
        "status": "ok",
        "project": "Seismic Desk",
        "lesson": 2,
        **hub.status_payload(),
    }


@app.get("/api/network-info")
async def network_info(request: Request) -> dict[str, Any]:
    """Return this laptop's LAN IP and ready-to-paste phone streaming URLs."""
    lan_ip = get_lan_ip()
    port = request.url.port or 8000
    return {
        "lan_ip": lan_ip,
        "port": port,
        "sensor_logger_url": f"http://{lan_ip}:{port}/api/sensor-logger",
        "websocket_url": f"ws://{lan_ip}:{port}/ws/sensor",
        "health_url": f"http://{lan_ip}:{port}/api/health",
        "phone_web_url": f"http://{lan_ip}:{port}/phone",
    }


def _to_ms(raw_time: Any) -> int:
    """Convert nanoseconds, seconds, or milliseconds into integer milliseconds."""
    try:
        val = float(raw_time)
    except (TypeError, ValueError):
        return int(time.time() * 1000)

    if val > 1e15:      # Nanoseconds (Android SensorEvent.timestamp / Sensor Logger)
        return int(val / 1_000_000)
    if val > 1e12:      # Already milliseconds
        return int(val)
    if val > 1e9:       # Unix seconds
        return int(val * 1000)
    return int(time.time() * 1000)


@app.post("/api/sensor-logger")
async def ingest_sensor_logger(request: Request) -> dict[str, Any]:
    """
    HTTP Push endpoint for the free 'Sensor Logger' Android app (Play Store).

    In Sensor Logger on your Redmi Note 8 Pro:
      1. Enable 'Total Acceleration' (or 'Accelerometer') + 'Gyroscope'
      2. Settings -> Data Push -> HTTP Push -> ON
      3. Push URL: http://<laptop-ip>:8000/api/sensor-logger
      4. Tap Start Recording!

    Sensor Logger sends JSON batches like:
    {
      "deviceId": "...",
      "payload": [
        {"name": "totalacceleration", "time": 173..., "values": {"x": 0.1, "y": -0.2, "z": 9.8}},
        {"name": "gyroscope",         "time": 173..., "values": {"x": 0.0, "y": 0.0, "z": 0.0}}
      ]
    }
    """
    try:
        body = await request.json()
    except Exception:
        return {"ok": False, "error": "Invalid JSON body"}

    payload = body.get("payload", [])
    if not isinstance(payload, list):
        return {"ok": False, "error": "Expected 'payload' list"}

    was_connected = hub.sensor_connected
    device_id = str(body.get("deviceId") or "redmi-note-8-pro")[:24]
    source = f"sensor-logger ({device_id})"
    hub.last_http_packet_time = time.monotonic()

    if not was_connected or hub.sensor_source != source:
        hub.sensor_source = source
        await hub.broadcast(hub.status_payload())

    # If the user enabled multiple accelerometer flavors at once, pick one consistent stream
    # Priority: raw total acceleration > uncalibrated > gravity-free linear accelerometer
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
    """
    WebSocket sensor ingestion (simulator, /phone web page, and Lesson 6 Kotlin app).
    """
    await ws.accept()
    hub.ws_sensor_connected = True
    hub.sensor_source = "unknown-sensor"
    hub._packet_times.clear()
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
        hub.sensor_source = None
        hub._packet_times.clear()
        await hub.broadcast(hub.status_payload())


@app.websocket("/ws/dashboard")
async def dashboard_socket(ws: WebSocket) -> None:
    """Output WebSocket for live browser dashboards."""
    await hub.connect_dashboard(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.disconnect_dashboard(ws)
