"""
Seismic Desk — Lesson 3: DSP Impact Detector & Noise Filter
============================================================
Turns a raw, noisy stream of 6-axis sensor frames (ax, ay, az, gx, gy, gz)
into clean, discrete 250 ms desk-impact events while rejecting:
  - Earth's gravity & Redmi Note 8 Pro camera-bump tilt (EMA high-pass filter)
  - Background hum / continuous vibration / rapid typing (Crest Factor filter)
  - Picking up or sliding the phone (Gyroscope rotation guard)
  - Double-triggers from one ringing knock (Refractory cooldown)

How a 250 ms impact window is captured:
  |--- 50 ms pre-trigger ---|▲ TRIGGER|-------- 200 ms post-trigger --------|
                            ^
                   first spike >= threshold
"""

from collections import deque
from dataclasses import dataclass, field
import time
from typing import Any

import numpy as np


@dataclass
class DSPConfig:
    """User-tunable DSP thresholds (adjustable live from the dashboard)."""

    threshold: float = 1.25         # Min 3D vibration spike (m/s^2) to trigger capture
    min_crest: float = 1.75         # Min peak/RMS sharpness ratio (rejects continuous hum/typing)
    max_gyro_peak: float = 3.5      # Max rotation speed (rad/s); above this = phone picked up/moved
    min_z_ratio: float = 0.35       # Min vertical-to-horizontal ratio for soft impacts
    pre_ms: float = 50.0            # History kept BEFORE trigger instant
    post_ms: float = 200.0          # Ringing captured AFTER trigger instant (total = 250 ms)
    cooldown_ms: float = 280.0      # Refractory period after capture so 1 knock = 1 event
    ema_alpha: float = 0.03         # Slow baseline tracking rate (high-pass gravity/drift filter)
    snr_multiplier: float = 4.0     # Trigger must also beat (noise_floor * snr_multiplier)

    def to_dict(self) -> dict[str, Any]:
        return {
            "threshold": self.threshold,
            "min_crest": self.min_crest,
            "max_gyro_peak": self.max_gyro_peak,
            "min_z_ratio": self.min_z_ratio,
            "pre_ms": self.pre_ms,
            "post_ms": self.post_ms,
            "cooldown_ms": self.cooldown_ms,
        }


@dataclass
class SamplePoint:
    """One high-pass filtered 6-axis sample."""

    t_ms: float
    dx: float
    dy: float
    dz: float
    gx: float
    gy: float
    gz: float
    mag: float


@dataclass
class ImpactDetector:
    """
    Real-time state machine for catching sharp desk impacts in a 250 ms window.

    States:
      1. IDLE      — Updates slow gravity baseline & noise floor; watches for spike.
      2. CAPTURING — Freezes baseline; records 200 ms of ringing after trigger.
      3. COOLDOWN  — Brief quiet period after capture finishes to prevent echoes.
    """

    config: DSPConfig = field(default_factory=DSPConfig)

    # Running filter state
    baseline: np.ndarray | None = None
    noise_floor: float = 0.08
    warmup_left: int = 20

    # Pre-trigger rolling history (~600 ms buffer at 100 Hz)
    _history: deque[SamplePoint] = field(default_factory=lambda: deque(maxlen=120))

    # Capture state machine
    _capturing: bool = False
    _capture_start_ms: float = 0.0
    _capture_samples: list[SamplePoint] = field(default_factory=list)
    _trigger_index: int = 0
    _cooldown_until_ms: float = 0.0

    # Counters & recent history for dashboard telemetry (survives browser refresh)
    event_counter: int = 0
    accepted_count: int = 0
    rejected_count: int = 0
    recent_events: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=10))

    def reset_baseline(self) -> None:
        """Re-zero gravity/tilt baseline (called on sensor connect or 'Tare / Zero Flat')."""
        self.baseline = None
        self.noise_floor = 0.08
        self.warmup_left = 20
        self._history.clear()
        self._capturing = False
        self._capture_samples.clear()
        self._cooldown_until_ms = 0.0

    def update_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        """Safely update tunable DSP parameters from the dashboard sliders."""
        if "threshold" in updates:
            self.config.threshold = float(np.clip(float(updates["threshold"]), 0.3, 10.0))
        if "min_crest" in updates:
            self.config.min_crest = float(np.clip(float(updates["min_crest"]), 1.0, 4.5))
        if "max_gyro_peak" in updates:
            self.config.max_gyro_peak = float(np.clip(float(updates["max_gyro_peak"]), 0.5, 15.0))
        if "cooldown_ms" in updates:
            self.config.cooldown_ms = float(np.clip(float(updates["cooldown_ms"]), 100.0, 1000.0))
        return self.config.to_dict()

    def stats(self) -> dict[str, Any]:
        return {
            "accepted_count": self.accepted_count,
            "rejected_count": self.rejected_count,
            "noise_floor": round(self.noise_floor, 4),
            "effective_threshold": round(self.effective_threshold, 3),
            "baseline": [round(float(v), 3) for v in self.baseline] if self.baseline is not None else None,
            "config": self.config.to_dict(),
        }

    @property
    def effective_threshold(self) -> float:
        """Adaptive threshold: always at least user threshold AND well above resting noise."""
        return max(self.config.threshold, self.noise_floor * self.config.snr_multiplier)

    def process_sample(
        self,
        *,
        ax: float,
        ay: float,
        az: float,
        gx: float,
        gy: float,
        gz: float,
        ts_ms: int | None = None,
    ) -> tuple[tuple[float, float, float], dict[str, Any] | None]:
        """
        Process one raw 6-axis sensor packet.

        Returns:
          (dx, dy, dz)  — High-pass filtered dynamic acceleration (gravity/tilt removed)
          impact_event  — Dict when a 250 ms capture window just finished, else None
        """
        now_ms = time.monotonic() * 1000.0
        raw_acc = np.array([ax, ay, az], dtype=np.float64)

        # 1. Initialize baseline on first sample (handles 9.81 raw OR 0.0 linear accel)
        if self.baseline is None:
            self.baseline = raw_acc.copy()
            return (0.0, 0.0, 0.0), None

        # High-pass subtraction: remove slow gravity + camera-bump tilt
        dyn = raw_acc - self.baseline
        dx, dy, dz = float(dyn[0]), float(dyn[1]), float(dyn[2])
        mag = float(np.sqrt(dx * dx + dy * dy + dz * dz))

        # 2. Warmup phase: converge baseline quickly during first ~20 resting samples
        if self.warmup_left > 0:
            self.baseline = 0.80 * self.baseline + 0.20 * raw_acc
            self.warmup_left -= 1
            return (0.0, 0.0, 0.0), None

        sample = SamplePoint(
            t_ms=now_ms,
            dx=dx,
            dy=dy,
            dz=dz,
            gx=gx,
            gy=gy,
            gz=gz,
            mag=mag,
        )

        # 3. If currently recording a 250 ms impact window, append and check completion
        if self._capturing:
            self._capture_samples.append(sample)
            elapsed = now_ms - self._capture_start_ms
            # Wait until post_ms has elapsed (and collect at least 8 samples if slow rate)
            if elapsed >= self.config.post_ms and len(self._capture_samples) >= 8:
                event = self._finalize_window(ts_ms or int(time.time() * 1000))
                self._capturing = False
                self._capture_samples = []
                self._cooldown_until_ms = now_ms + self.config.cooldown_ms
                self._history.append(sample)
                return (dx, dy, dz), event
            return (dx, dy, dz), None

        # 4. Outside capture: gently track resting baseline & ambient noise floor
        #    Only update EMA when quiet so a knock onset never corrupts the baseline!
        in_cooldown = now_ms < self._cooldown_until_ms
        if not in_cooldown and mag < self.effective_threshold * 0.6:
            a = self.config.ema_alpha
            self.baseline = (1.0 - a) * self.baseline + a * raw_acc
            self.noise_floor = 0.98 * self.noise_floor + 0.02 * mag

        # 5. Check trigger condition!
        if not in_cooldown and mag >= self.effective_threshold:
            # Grab the last `pre_ms` (50 ms) from rolling history before the shock
            pre_cutoff = now_ms - self.config.pre_ms
            pre_samples = [s for s in self._history if s.t_ms >= pre_cutoff]
            self._trigger_index = len(pre_samples)
            self._capture_samples = pre_samples + [sample]
            self._capture_start_ms = now_ms
            self._capturing = True
            return (dx, dy, dz), None

        self._history.append(sample)
        return (dx, dy, dz), None

    def _finalize_window(self, wall_ts_ms: int) -> dict[str, Any]:
        """Analyze the captured 250 ms window with NumPy and classify Impact vs. Noise."""
        samples = self._capture_samples
        self.event_counter += 1

        dx = np.array([s.dx for s in samples], dtype=np.float64)
        dy = np.array([s.dy for s in samples], dtype=np.float64)
        dz = np.array([s.dz for s in samples], dtype=np.float64)
        gx = np.array([s.gx for s in samples], dtype=np.float64)
        gy = np.array([s.gy for s in samples], dtype=np.float64)
        gz = np.array([s.gz for s in samples], dtype=np.float64)

        mag = np.sqrt(dx * dx + dy * dy + dz * dz)
        gyro_mag = np.sqrt(gx * gx + gy * gy + gz * gz)

        # Core DSP metrics (Lesson 3)
        peak_mag = float(np.max(mag))
        rms_mag = float(np.sqrt(np.mean(mag * mag)))
        crest_factor = float(peak_mag / (rms_mag + 1e-6))

        peak_z = float(np.max(np.abs(dz)))
        peak_xy = float(np.max(np.hypot(dx, dy)))
        z_dominance = float(peak_z / (peak_xy + 1e-6))
        gyro_peak = float(np.max(gyro_mag))
        duration_ms = float(samples[-1].t_ms - samples[0].t_ms) if len(samples) > 1 else 0.0

        # Noise Filter Decision Rules
        accepted = True
        reason = "Valid desk impact"

        if gyro_peak > self.config.max_gyro_peak:
            accepted = False
            reason = f"Phone moved / picked up (gyro {gyro_peak:.2f} rad/s)"
        elif peak_mag < self.config.threshold:
            accepted = False
            reason = f"Below threshold ({peak_mag:.2f} < {self.config.threshold:.2f} m/s²)"
        elif crest_factor < self.config.min_crest:
            accepted = False
            reason = f"Low sharpness / continuous noise (crest {crest_factor:.2f})"
        elif z_dominance < self.config.min_z_ratio and peak_mag < (self.config.threshold * 2.2):
            accepted = False
            reason = f"Horizontal bump / non-tap (Z-ratio {z_dominance:.2f})"

        if accepted:
            self.accepted_count += 1
        else:
            self.rejected_count += 1

        # Keep JSON waveform preview compact (~<=120 points) even at ultra-high sample rates
        step = max(1, len(samples) // 120)
        trig_preview = self._trigger_index // step

        event = {
            "type": "impact_event",
            "id": self.event_counter,
            "ts": wall_ts_ms,
            "accepted": accepted,
            "reason": reason,
            "trigger_index": trig_preview,
            "metrics": {
                "peak_mag": round(peak_mag, 3),
                "rms_mag": round(rms_mag, 3),
                "crest_factor": round(crest_factor, 2),
                "z_dominance": round(z_dominance, 2),
                "gyro_peak": round(gyro_peak, 3),
                "duration_ms": round(duration_ms, 1),
                "sample_count": len(samples),
            },
            "waveform": {
                "dx": [round(float(v), 3) for v in dx[::step]],
                "dy": [round(float(v), 3) for v in dy[::step]],
                "dz": [round(float(v), 3) for v in dz[::step]],
            },
            "counts": {
                "accepted": self.accepted_count,
                "rejected": self.rejected_count,
                "noise_floor": round(self.noise_floor, 4),
            },
        }
        self.recent_events.append(event)
        return event
