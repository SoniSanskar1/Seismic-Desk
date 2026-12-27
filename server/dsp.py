"""
Seismic Desk — DSP Impact Detector & Noise Filter
==================================================
Turns a raw, noisy stream of 6-axis sensor frames (ax, ay, az, gx, gy, gz)
into clean, discrete 250 ms desk-impact events while rejecting:
  - Earth's gravity & camera-bump tilt (EMA high-pass filter)
  - Picking up, holding, OR placing the phone back down (Gyroscope + 1.5s Settle Guard)
  - Mechanical keyboard typing (Z-dominance, threshold, and rapid typing-burst filter)
  - Continuous hums / desk vibrations (Crest Factor sharpness filter)
  - Double-triggers from one ringing knock (Refractory cooldown)

How a 250 ms impact window is captured:
  |--- 50 ms pre-trigger ---|▲ TRIGGER|-------- 200 ms post-trigger --------|
                            ^
                   first spike >= threshold
"""

from collections import deque
from dataclasses import dataclass, field
import math
import time
from typing import Any

import numpy as np

from server.features import AudioRingBuffer, extract_fingerprint


@dataclass
class DSPConfig:
    """User-tunable DSP thresholds (adjustable live from the dashboard)."""

    threshold: float = 0.60         # Light-touch default: ~7x above resting desk noise (~0.08)
    min_crest: float = 1.70         # Min peak/RMS sharpness ratio (rejects continuous hums)
    max_gyro_peak: float = 1.20     # Max rotation speed (rad/s); real knocks are <0.6, hand-moves >1.2
    handling_gyro: float = 0.70     # Any gyro above this marks phone as "being handled"
    settle_ms: float = 1500.0       # Quiet lock after phone is moved/placed back down
    min_z_ratio: float = 0.30       # Allows far Left/Right side taps (which carry more X energy)
    pre_ms: float = 50.0            # History kept BEFORE trigger instant
    post_ms: float = 165.0          # Ringing captured AFTER trigger instant (fast & crisp!)
    min_retrigger_ms: float = 95.0  # Blocks single-knock camera-bump bounce (50–85 ms), allows fast 10 taps/s!
    cooldown_ms: float = 35.0       # Applied only if tail is still ringing at end of window
    ema_alpha: float = 0.03         # Slow baseline tracking rate (high-pass gravity/drift filter)
    snr_multiplier: float = 4.2     # Trigger must also beat (noise_floor * snr_multiplier)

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
    gyro_mag: float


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
    audio_buffer: AudioRingBuffer | None = None

    # Running filter state
    baseline: np.ndarray | None = None
    noise_floor: float = 0.08
    warmup_left: int = 20

    # Pre-trigger rolling history (~600 ms buffer at 100 Hz)
    _history: deque[SamplePoint] = field(default_factory=lambda: deque(maxlen=120))
    # Recent soft-trigger timestamps to detect rapid mechanical keyboard typing bursts
    _recent_soft_hits: deque[float] = field(default_factory=lambda: deque(maxlen=10))

    # Capture state machine
    _capturing: bool = False
    _capture_start_ms: float = 0.0
    _capture_samples: list[SamplePoint] = field(default_factory=list)
    _capture_peak_mag: float = 0.0
    _capture_delta_yaw_deg: float = 0.0
    _capture_recording_ignore: bool = False
    _valley_seen: bool = False
    _trigger_index: int = 0
    _cooldown_until_ms: float = 0.0
    _handled_until_ms: float = 0.0
    _was_handling_at_trigger: bool = False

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
        self._recent_soft_hits.clear()
        self._capturing = False
        self._capture_samples.clear()
        self._capture_peak_mag = 0.0
        self._valley_seen = False
        self._cooldown_until_ms = 0.0
        self._handled_until_ms = 0.0
        self._was_handling_at_trigger = False

    def update_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        """Safely update tunable DSP parameters from the dashboard sliders."""
        if "threshold" in updates:
            self.config.threshold = float(np.clip(float(updates["threshold"]), 0.25, 10.0))
        if "min_crest" in updates:
            self.config.min_crest = float(np.clip(float(updates["min_crest"]), 1.0, 4.5))
        if "max_gyro_peak" in updates:
            self.config.max_gyro_peak = float(np.clip(float(updates["max_gyro_peak"]), 0.3, 15.0))
        if "min_z_ratio" in updates:
            self.config.min_z_ratio = float(np.clip(float(updates["min_z_ratio"]), 0.0, 4.0))
        if "cooldown_ms" in updates:
            self.config.cooldown_ms = float(np.clip(float(updates["cooldown_ms"]), 20.0, 1000.0))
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
        delta_yaw_deg: float = 0.0,
        recording_ignore: bool = False,
    ) -> tuple[tuple[float, float, float], dict[str, Any] | None]:
        """
        Process one raw 6-axis sensor packet.

        When `delta_yaw_deg` (current_yaw - desk_reference_yaw) is non-zero, the dynamic
        horizontal vibration (dx, dy) and gyroscope tilt (gx, gy) are rotated back into the
        desk's saved reference heading AFTER body-frame gravity/tilt removal, so the phone
        can be placed at ANY angle (Portrait, Landscape, 180°, or diagonal) without retraining!
        """
        now_ms = time.monotonic() * 1000.0
        raw_acc = np.array([ax, ay, az], dtype=np.float64)
        gyro_mag = float(np.sqrt(gx * gx + gy * gy + gz * gz))

        # 1. Initialize baseline on first sample (handles 9.81 raw OR 0.0 linear accel)
        if self.baseline is None:
            self.baseline = raw_acc.copy()
            return (0.0, 0.0, 0.0), None

        # High-pass subtraction in phone BODY frame (removes slow gravity + camera-bump tilt)
        dyn = raw_acc - self.baseline
        dx_b, dy_b, dz = float(dyn[0]), float(dyn[1]), float(dyn[2])
        mag = float(np.sqrt(dx_b * dx_b + dy_b * dy_b + dz * dz))

        # 2. Warmup phase: converge baseline quickly during first ~20 resting samples
        if self.warmup_left > 0:
            self.baseline = 0.80 * self.baseline + 0.20 * raw_acc
            self.warmup_left -= 1
            return (0.0, 0.0, 0.0), None

        # Rotate horizontal vibration & gyro vectors from current phone heading back into
        # the desk's canonical reference heading (Z axis is vertical -> rotation-invariant!)
        if abs(delta_yaw_deg) > 0.5:
            rad = math.radians(delta_yaw_deg)
            c = math.cos(rad)
            s = math.sin(rad)
            dx = dx_b * c + dy_b * s
            dy = -dx_b * s + dy_b * c
            gx_r = gx * c + gy * s
            gy_r = -gx * s + gy * c
        else:
            dx, dy = dx_b, dy_b
            gx_r, gy_r = gx, gy

        # Track phone handling (picking up, holding, tilting, or placing back down!)
        if gyro_mag >= self.config.handling_gyro:
            self._handled_until_ms = max(self._handled_until_ms, now_ms + self.config.settle_ms)
            # Re-adapt gravity baseline quickly while phone orientation changes in hand
            self.baseline = 0.82 * self.baseline + 0.18 * raw_acc

        sample = SamplePoint(
            t_ms=now_ms,
            dx=dx,
            dy=dy,
            dz=dz,
            gx=gx_r,
            gy=gy_r,
            gz=gz,
            mag=mag,
            gyro_mag=gyro_mag,
        )

        # 3. If currently recording an impact window, check for:
        #    (a) 411 Hz-safe Rapid Multi-Tap Early Re-Trigger:
        #        - Uses a TIME-BASED quiet-valley window (12–38 ms ago) so a 400+ Hz rising edge
        #          never poisons the valley check.
        #        - Requires the desk to have GENUINELY settled below threshold (never scaling above
        #          `effective_threshold * 0.85`!) so a strong Center knock's own ringing/bounce
        #          NEVER self-retriggers as 2x!
        #        - Requires a real fresh follow-up knock (>= 95 ms, >= 2.4x valley, AND >= 30% of
        #          knock #1's peak) so tiny camera-bump bounces (15-20% of peak) are ignored while
        #          real fast 2x/3x knocks split cleanly!
        #    (b) Normal post_ms window completion.
        if self._capturing:
            elapsed = now_ms - self._capture_start_ms

            if elapsed >= 55.0:
                valley_pts = [
                    p for p in self._capture_samples
                    if (now_ms - 38.0) <= p.t_ms <= (now_ms - 12.0)
                ]
                if valley_pts:
                    valley_mag = float(np.mean([p.mag for p in valley_pts]))
                    valley_max = float(np.max([p.mag for p in valley_pts]))
                    # Genuinely quiet valley: mean AND max must drop below threshold (never scales up on huge hits!)
                    settle_cap = min(self.effective_threshold * 0.85, max(0.35, self._capture_peak_mag * 0.22))
                    if valley_mag < settle_cap and valley_max < self.effective_threshold * 1.15:
                        self._valley_seen = True

                    min_new_peak = max(
                        self.effective_threshold * 1.25,
                        valley_mag * 2.4,
                        self._capture_peak_mag * 0.30,
                    )
                    if (
                        self._valley_seen
                        and elapsed >= self.config.min_retrigger_ms
                        and len(self._capture_samples) >= 8
                        and mag >= min_new_peak
                    ):
                        # Split cleanly at the quietest sample in the recent 22 ms valley
                        # so Knock 2's rising ramp stays in Knock 2, NOT Knock 1!
                        split_idx = len(self._capture_samples)
                        min_val = float("inf")
                        for idx in range(len(self._capture_samples) - 1, max(self._trigger_index + 4, 0), -1):
                            pt = self._capture_samples[idx]
                            if (now_ms - pt.t_ms) > 22.0:
                                break
                            if pt.mag <= min_val:
                                min_val = pt.mag
                                split_idx = idx

                        carry_pre = self._capture_samples[split_idx:]
                        self._capture_samples = self._capture_samples[:split_idx]
                        event = self._finalize_window(ts_ms or int(time.time() * 1000), now_ms)

                        # Start Knock 2 immediately with the valley pre-trigger + current spike!
                        pre_samples = carry_pre[-12:] if carry_pre else list(valley_pts[-4:])
                        self._trigger_index = len(pre_samples)
                        self._capture_samples = pre_samples + [sample]
                        self._capture_start_ms = now_ms
                        self._capture_peak_mag = mag
                        self._capture_delta_yaw_deg = delta_yaw_deg
                        self._capture_recording_ignore = recording_ignore
                        self._valley_seen = False
                        self._was_handling_at_trigger = now_ms < self._handled_until_ms
                        self._capturing = True
                        self._history.append(sample)
                        return (dx, dy, dz), event

            self._capture_samples.append(sample)
            if mag > self._capture_peak_mag:
                self._capture_peak_mag = mag
            if elapsed >= self.config.post_ms and len(self._capture_samples) >= 8:
                tail_end = [p.mag for p in self._capture_samples if (now_ms - p.t_ms) <= 20.0]
                end_quiet = bool(tail_end) and (float(np.max(tail_end)) < self.effective_threshold * 0.65)
                event = self._finalize_window(ts_ms or int(time.time() * 1000), now_ms)
                self._capturing = False
                self._capture_samples = []
                self._capture_peak_mag = 0.0
                self._valley_seen = False
                # Zero blind cooldown if the desk is already quiet at 165 ms; brief echo guard if still ringing!
                self._cooldown_until_ms = now_ms if end_quiet else (now_ms + self.config.cooldown_ms)
                self._history.append(sample)
                return (dx, dy, dz), event
            return (dx, dy, dz), None

        # 4. Outside capture: gently track resting baseline & ambient noise floor
        in_cooldown = now_ms < self._cooldown_until_ms
        in_settle = now_ms < self._handled_until_ms
        if in_settle and mag < 2.0:
            # Help the gravity baseline snap cleanly back to flat right after placing phone down
            self.baseline = 0.85 * self.baseline + 0.15 * raw_acc
        elif not in_cooldown and mag < self.effective_threshold * 0.6:
            a = self.config.ema_alpha
            self.baseline = (1.0 - a) * self.baseline + a * raw_acc
            self.noise_floor = 0.98 * self.noise_floor + 0.02 * mag

        # 5. Check trigger condition!
        if not in_cooldown and mag >= self.effective_threshold:
            pre_cutoff = now_ms - self.config.pre_ms
            pre_samples = [s for s in self._history if s.t_ms >= pre_cutoff]
            self._trigger_index = len(pre_samples)
            self._capture_samples = pre_samples + [sample]
            self._capture_start_ms = now_ms
            self._capture_peak_mag = mag
            self._capture_delta_yaw_deg = delta_yaw_deg
            self._capture_recording_ignore = recording_ignore
            self._valley_seen = False
            self._was_handling_at_trigger = in_settle
            self._capturing = True
            return (dx, dy, dz), None

        self._history.append(sample)
        return (dx, dy, dz), None

    def _finalize_window(self, wall_ts_ms: int, now_ms: float) -> dict[str, Any]:
        """Analyze the captured 250 ms window with NumPy and classify Impact vs. Noise."""
        samples = self._capture_samples
        self.event_counter += 1

        dx = np.array([s.dx for s in samples], dtype=np.float64)
        dy = np.array([s.dy for s in samples], dtype=np.float64)
        dz = np.array([s.dz for s in samples], dtype=np.float64)
        gx = np.array([s.gx for s in samples], dtype=np.float64)
        gy = np.array([s.gy for s in samples], dtype=np.float64)
        gz = np.array([s.gz for s in samples], dtype=np.float64)
        gyro_mag = np.array([s.gyro_mag for s in samples], dtype=np.float64)

        mag = np.sqrt(dx * dx + dy * dy + dz * dz)

        # Core DSP metrics
        peak_mag = float(np.max(mag))
        rms_mag = float(np.sqrt(np.mean(mag * mag)))
        crest_factor = float(peak_mag / (rms_mag + 1e-6))

        peak_z = float(np.max(np.abs(dz)))
        peak_xy = float(np.max(np.hypot(dx, dy)))
        z_dominance = float(peak_z / (peak_xy + 1e-6))
        gyro_peak = float(np.max(gyro_mag))

        # Check whether the phone was already moving in hand right BEFORE landing
        pre_slice = gyro_mag[: max(1, self._trigger_index)]
        pre_gyro_peak = float(np.max(pre_slice)) if len(pre_slice) else 0.0

        duration_ms = float(samples[-1].t_ms - samples[0].t_ms) if len(samples) > 1 else 0.0

        # Gather synchronized acoustic summary FIRST so DSP can fuse sound + vibration
        # to reject bright mechanical-keyboard clacks & mouse clicks BEFORE they hit ML!
        audio_summary = (
            self.audio_buffer.summarize_window(window_ms=max(130.0, duration_ms + 25.0))
            if self.audio_buffer is not None
            else None
        )
        audio_active = bool(audio_summary and audio_summary.get("audio_active"))
        audio_rms = float(audio_summary.get("audio_peak_rms", 0.0)) if audio_active else 0.0
        audio_centroid = float(audio_summary.get("audio_centroid_hz", 0.0)) if audio_active else 0.0
        audio_high = float(audio_summary.get("audio_high_ratio", 0.0)) if audio_active else 0.0

        # Track rapid cadence of soft/medium hits (< 1.95 m/s^2) to catch mechanical keyboard typing bursts
        # (including Spacebar/Enter) without EVER blocking intentional 1x / 2x / 3x desk knock combos!
        is_typing_burst = False
        if peak_mag < 1.95:
            self._recent_soft_hits.append(now_ms)
            while self._recent_soft_hits and (now_ms - self._recent_soft_hits[0]) > 1000.0:
                self._recent_soft_hits.popleft()
            if len(self._recent_soft_hits) >= 4:
                is_typing_burst = True
            elif len(self._recent_soft_hits) >= 3 and audio_active and audio_centroid >= 850.0:
                is_typing_burst = True

        # Acoustic Mechanical-Keyboard / Mouse-Click Rejection (real desk knocks are deep thuds:
        # audio_centroid ~200-650 Hz & audio_high_ratio < 0.05; mechanical keys are ~1500-7500 Hz
        # with audio_high_ratio 0.40-0.99!). Bypassed ONLY while user is explicitly recording 'ignore'.
        is_keyboard_click = False
        if (not self._capture_recording_ignore) and audio_active and audio_rms >= 0.010:
            if (audio_high >= 0.30 and audio_centroid >= 1400.0 and peak_mag < 3.2):
                is_keyboard_click = True
            elif (audio_high >= 0.50 and audio_centroid >= 2200.0 and peak_mag < 4.8):
                is_keyboard_click = True
            elif (
                peak_mag < 2.00
                and crest_factor < 2.42
                and z_dominance > 2.0
                and (audio_centroid >= 700.0 or audio_high >= 0.06)
            ):
                is_keyboard_click = True

        # Noise Filter Decision Rules
        accepted = True
        reason = "Valid desk impact"

        if gyro_peak > self.config.max_gyro_peak:
            accepted = False
            reason = f"Phone moved / picked up (gyro {gyro_peak:.2f} rad/s)"
        elif self._was_handling_at_trigger or pre_gyro_peak > 0.35:
            accepted = False
            reason = f"Phone placed down / settling (pre-gyro {pre_gyro_peak:.2f} rad/s)"
        elif peak_mag < self.config.threshold:
            accepted = False
            reason = f"Below threshold ({peak_mag:.2f} < {self.config.threshold:.2f} m/s²)"
        elif crest_factor < self.config.min_crest:
            accepted = False
            reason = f"Low sharpness / continuous noise (crest {crest_factor:.2f})"
        elif z_dominance < self.config.min_z_ratio and peak_mag < 2.2:
            accepted = False
            reason = f"Horizontal bump / non-tap (Z-ratio {z_dominance:.2f} < {self.config.min_z_ratio:.2f})"
        elif is_keyboard_click:
            accepted = False
            reason = f"Keyboard / click sound rejected ({audio_centroid:.0f} Hz, {int(audio_high * 100)}% high)"
        elif is_typing_burst:
            accepted = False
            reason = f"Rapid typing burst ({len(self._recent_soft_hits)} soft hits in 1.0s)"

        if accepted:
            self.accepted_count += 1
        else:
            self.rejected_count += 1

        step = max(1, len(samples) // 120)
        trig_preview = self._trigger_index // step

        # Compensate dual-mic directional features (lr_diff, itd_samples) for phone yaw rotation
        # and tag `orientation_mode` so the 2-Expert ML engine chooses Aligned vs Perpendicular model!
        cos_d = math.cos(math.radians(self._capture_delta_yaw_deg)) if abs(self._capture_delta_yaw_deg) > 1.0 else 1.0
        orientation_mode = "perpendicular" if abs(cos_d) < 0.50 else "aligned"
        if audio_summary and audio_summary.get("audio_active") and abs(self._capture_delta_yaw_deg) > 1.0:
            audio_summary = dict(audio_summary)
            if orientation_mode == "perpendicular":
                audio_summary["audio_lr_diff"] = 0.0
                audio_summary["audio_itd_samples"] = 0.0
            elif cos_d < 0.0:
                audio_summary["audio_lr_diff"] = round(-float(audio_summary.get("audio_lr_diff", 0.0)), 3)
                audio_summary["audio_itd_samples"] = round(-float(audio_summary.get("audio_itd_samples", 0.0)), 2)

        fingerprint = extract_fingerprint(
            dx=dx,
            dy=dy,
            dz=dz,
            gx=gx,
            gy=gy,
            gz=gz,
            duration_ms=duration_ms,
            trigger_index=self._trigger_index,
            audio_summary=audio_summary,
        )
        fingerprint["orientation_mode"] = orientation_mode
        fingerprint["delta_yaw_deg"] = round(self._capture_delta_yaw_deg, 1)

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
            "fingerprint": fingerprint,
            "counts": {
                "accepted": self.accepted_count,
                "rejected": self.rejected_count,
                "noise_floor": round(self.noise_floor, 4),
            },
        }
        self.recent_events.append(event)
        return event
