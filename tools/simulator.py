"""
Seismic Desk — Lesson 1: Virtual Redmi Note 8 Pro Tap Simulator
================================================================
Before we connect your real Redmi Note 8 Pro in Lesson 2, this script pretends
to be a smartphone lying flat on a wooden desk, streaming 100 Hz accelerometer
packets over WebSockets to ws://localhost:8000/ws/sensor.

Physics note:
When you knock on a desk, the surface behaves like a damped spring:
    a(t) = A * exp(-decay * t) * sin(2 * pi * freq * t)
Different objects produce different amplitudes, frequencies, and decay speeds:
  [1] Fingernail Tap   -> Sharp, high frequency, decays fast       (VALID IMPACT)
  [2] Knuckle Knock    -> Medium frequency, strong Z-axis punch    (VALID IMPACT)
  [3] Coffee Mug Thud  -> Lower frequency, heavy thud              (VALID IMPACT)
  [4] Continuous Hum   -> Steady vibration / keyboard chatter      (REJECTED BY DSP)
  [5] Phone Pick-Up    -> High gyroscope spin while bumping phone  (REJECTED BY DSP)

Usage:
  python tools/simulator.py            # Interactive keyboard mode
  python tools/simulator.py --auto     # Fires a simulated impact every 2.2s
"""

import argparse
import asyncio
from dataclasses import dataclass
import json
import math
import random
import sys
import time

import websockets

# Windows non-blocking keyboard input (built into Python on Windows)
try:
    import msvcrt
except ImportError:
    msvcrt = None

SAMPLE_RATE_HZ = 100
DT = 1.0 / SAMPLE_RATE_HZ
GRAVITY = 9.81


@dataclass
class Impulse:
    """Represents one active vibrating impact ringing through the desk."""
    label: str
    zone: str
    start_time: float
    amplitude_z: float
    amplitude_xy: float
    freq_hz: float
    decay_rate: float
    duration_s: float = 0.45
    gyro_amp: float = 0.08
    announced: bool = False

    def sample(self, now: float) -> tuple[float, float, float, float, float, float]:
        t = now - self.start_time
        if t < 0 or t > self.duration_s:
            return 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
        envelope = math.exp(-self.decay_rate * t)
        # Cosine starts at peak shock (t=0), matching a real sudden strike on a desk
        z_wave = math.cos(2.0 * math.pi * self.freq_hz * t)
        xy_wave = math.sin(2.0 * math.pi * self.freq_hz * t)
        # X-axis leans slightly left (-) or right (+) depending on where the tap happened
        dir_x = -1.0 if self.zone == "left" else (1.0 if self.zone == "right" else 0.2)
        ax = self.amplitude_xy * dir_x * envelope * z_wave
        ay = self.amplitude_xy * 0.45 * envelope * xy_wave
        az = self.amplitude_z * envelope * z_wave
        gx = self.gyro_amp * envelope * xy_wave
        gy = self.gyro_amp * 0.6 * envelope * z_wave
        gz = self.gyro_amp * 0.3 * envelope * xy_wave
        return ax, ay, az, gx, gy, gz


PRESETS = {
    # key: (label, zone, amp_z, amp_xy, freq_hz, decay_rate, duration_s, gyro_amp)
    "1": ("Fingernail Tap (Left)", "left", 4.2, 0.9, 18.0, 14.0, 0.35, 0.10),
    "2": ("Knuckle Knock (Center)", "center", 7.4, 1.6, 12.0, 9.0, 0.45, 0.18),
    "3": ("Coffee Mug Thud (Right)", "right", 9.5, 2.5, 7.0, 6.0, 0.50, 0.24),
    "4": ("Continuous Hum / Typing Noise", "center", 1.7, 0.6, 14.0, 0.4, 0.45, 0.05),
    "5": ("Phone Pick-Up / Move", "center", 4.5, 3.0, 6.0, 4.0, 0.40, 5.20),
}


def make_impulse(key: str, now: float) -> Impulse:
    label, zone, amp_z, amp_xy, freq, decay, dur, gyro_amp = PRESETS[key]
    return Impulse(
        label=label,
        zone=zone,
        start_time=now,
        amplitude_z=amp_z * random.uniform(0.95, 1.05),
        amplitude_xy=amp_xy * random.uniform(0.95, 1.05),
        freq_hz=freq * random.uniform(0.97, 1.03),
        decay_rate=decay,
        duration_s=dur,
        gyro_amp=gyro_amp,
    )


def poll_keypress() -> str | None:
    """Non-blocking single keypress check for Windows PowerShell."""
    if msvcrt is None or not msvcrt.kbhit():
        return None
    ch = msvcrt.getwch()
    return ch.lower()


async def run_simulator(url: str, auto_mode: bool, duration_s: float | None) -> None:
    print(f"[Simulator] Connecting to {url} at {SAMPLE_RATE_HZ} Hz...")
    async with websockets.connect(url) as ws:
        print("[Simulator] Connected! Streaming live resting desk vibrations.")
        if auto_mode:
            print("[Simulator] AUTO mode active — firing test taps every 2.2 seconds. Ctrl+C to stop.")
        else:
            print("Controls: [1] Fingernail  [2] Knuckle  [3] Mug  [4] Continuous Noise  [5] Phone Pick-Up  [a] Auto  [q] Quit")

        active_impulses: list[Impulse] = []
        auto_keys = ["1", "2", "3", "4", "5"]
        auto_idx = 0
        start_wall = time.monotonic()
        next_auto_time = start_wall + 1.0
        next_tick = start_wall

        while True:
            now = time.monotonic()
            if duration_s is not None and (now - start_wall) >= duration_s:
                print(f"[Simulator] Finished {duration_s}s run.")
                break

            # Handle keyboard input in interactive mode
            key = poll_keypress()
            if key in PRESETS:
                imp = make_impulse(key, now)
                active_impulses.append(imp)
                print(f"  -> Triggered: {imp.label}")
            elif key == "a":
                auto_mode = not auto_mode
                next_auto_time = now + 0.5
                print(f"  -> Auto mode: {'ON' if auto_mode else 'OFF'}")
            elif key == "q":
                print("[Simulator] Quitting.")
                break

            # Fire periodic impacts when auto mode is enabled
            if auto_mode and now >= next_auto_time:
                k = auto_keys[auto_idx % len(auto_keys)]
                auto_idx += 1
                imp = make_impulse(k, now)
                active_impulses.append(imp)
                print(f"  -> [Auto] {imp.label}")
                next_auto_time = now + 2.2

            # Baseline MEMS sensor noise (phone resting flat on desk)
            ax = random.gauss(0.0, 0.04)
            ay = random.gauss(0.0, 0.04)
            az = GRAVITY + random.gauss(0.0, 0.05)
            gx = random.gauss(0.0, 0.005)
            gy = random.gauss(0.0, 0.005)
            gz = random.gauss(0.0, 0.005)
            sim_event = None

            # Sum all currently ringing desk vibrations
            still_ringing: list[Impulse] = []
            for imp in active_impulses:
                if (now - imp.start_time) <= imp.duration_s:
                    iax, iay, iaz, igx, igy, igz = imp.sample(now)
                    ax += iax
                    ay += iay
                    az += iaz
                    gx += igx
                    gy += igy
                    gz += igz
                    if not imp.announced:
                        sim_event = {"label": imp.label, "zone": imp.zone}
                        imp.announced = True
                    still_ringing.append(imp)
            active_impulses = still_ringing

            packet = {
                "ts": int(time.time() * 1000),
                "ax": round(ax, 4),
                "ay": round(ay, 4),
                "az": round(az, 4),
                "gx": round(gx, 4),
                "gy": round(gy, 4),
                "gz": round(gz, 4),
                "source": "virtual-redmi-note-8-pro",
            }
            if sim_event:
                packet["sim_event"] = sim_event

            await ws.send(json.dumps(packet))

            # Drift-free sleep to maintain steady 100 Hz streaming
            next_tick += DT
            sleep_for = next_tick - time.monotonic()
            if sleep_for > 0:
                await asyncio.sleep(sleep_for)
            else:
                next_tick = time.monotonic()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seismic Desk Virtual Tap Simulator (Lesson 1)")
    parser.add_argument("--url", default="ws://localhost:8000/ws/sensor", help="Server WebSocket URL")
    parser.add_argument("--auto", action="store_true", help="Automatically fire simulated taps")
    parser.add_argument("--duration", type=float, default=None, help="Optional run duration in seconds")
    args = parser.parse_args()

    try:
        asyncio.run(run_simulator(args.url, args.auto, args.duration))
    except KeyboardInterrupt:
        print("\n[Simulator] Stopped.")
    except OSError as exc:
        print(f"[Simulator] Could not connect to {args.url}: {exc}")
        print("            Make sure the server is running first: uvicorn server.main:app --port 8000")
        sys.exit(1)


if __name__ == "__main__":
    main()
