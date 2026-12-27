"""
Seismic Desk — Vibration Fingerprinting (FFT + Audio Fusion)
=============================================================
Converts every captured 250 ms desk impact into a rich, fixed-length numeric
"fingerprint" combining:
  1. Time-domain & directional vibration clues (energy split across X/Y/Z,
     initial impact polarity, decay speed, gyroscope rock)
  2. Frequency-domain vibration spectrum via SciPy Real FFT (dominant Hz,
     spectral centroid, low/mid/high frequency band energy)
  3. Synchronized acoustic audio features from the microphone ring buffer
     (acoustic loudness, spectral brightness, low/mid/high audio bands,
     and Left/Right or Top/Bottom dual-mic balance)

This exact feature dictionary & ordered vector will feed straight into
scikit-learn for 60-Second Desk Calibration in the next stage!
"""

from collections import deque
from dataclasses import dataclass, field
import time
from typing import Any

import numpy as np
from scipy.fft import rfft, rfftfreq
from scipy.signal.windows import hann


# Fixed ordered list of numeric ML feature names (stable for Lesson 5 scikit-learn!)
FEATURE_NAMES: list[str] = [
    # Time-domain & magnitude
    "peak_mag",
    "rms_mag",
    "crest_factor",
    "peak_x",
    "peak_y",
    "peak_z",
    "z_dominance",
    # Directional energy ratios & phase-invariant cross-correlations (true Left vs Right wave direction!)
    "energy_x_ratio",
    "energy_y_ratio",
    "energy_z_ratio",
    "corr_xz",
    "corr_yz",
    "corr_xy",
    "corr_gxz",
    "corr_gyz",
    "initial_sign_x",
    "initial_sign_y",
    "initial_sign_z",
    "decay_ratio",
    # Gyroscope rotational rock
    "gyro_peak",
    "gyro_rms",
    # Vibration FFT (SciPy rfft)
    "dominant_freq_hz",
    "spectral_centroid_hz",
    "band_low_ratio",
    "band_mid_ratio",
    "band_high_ratio",
    "zcr",
    # Synchronized Audio Fusion (0.0 when mic is off; rich dual-mic clues when Redmi app / mic is on!)
    "audio_peak_rms",
    "audio_centroid_hz",
    "audio_low_ratio",
    "audio_mid_ratio",
    "audio_high_ratio",
    "audio_lr_diff",
    "audio_itd_samples",
]


@dataclass
class AudioFrame:
    """One lightweight acoustic summary frame (~20–30 Hz from browser mic or Kotlin dual-mic)."""

    t_ms: float
    rms: float
    centroid_hz: float
    low_ratio: float
    mid_ratio: float
    high_ratio: float
    lr_diff: float = 0.0        # Left-Right (or Redmi Top-Bottom dual-mic) balance in [-1, +1]
    itd_samples: float = 0.0    # Inter-Mic Time Delay in 48 kHz samples ([-25, +25]: Left vs Right compass!)


@dataclass
class AudioRingBuffer:
    """
    Keeps the most recent ~2 seconds of acoustic frames so impacts can fuse with sound.

    Source-Isolated Priority:
      - Phone 48 kHz Dual-Mic (`redmi-dual-mic` / `redmi-mono-mic`) ALWAYS takes priority
        over browser/laptop fallback mics whenever a phone packet arrived within 1.5 s.
      - This prevents mono `laptop-mic` frames from ever mixing with or overwriting the
        phone's stereo ITD/LR balance or desk-surface acoustic spectrum!
    """

    _phone_frames: deque[AudioFrame] = field(default_factory=lambda: deque(maxlen=120))
    _fallback_frames: deque[AudioFrame] = field(default_factory=lambda: deque(maxlen=120))
    phone_source: str | None = None
    fallback_source: str | None = None
    last_phone_packet_time: float = 0.0
    last_fallback_packet_time: float = 0.0

    @property
    def _phone_active(self) -> bool:
        return (time.monotonic() - self.last_phone_packet_time) < 1.5 and bool(self._phone_frames)

    @property
    def _fallback_active(self) -> bool:
        return (time.monotonic() - self.last_fallback_packet_time) < 2.0 and bool(self._fallback_frames)

    @property
    def is_active(self) -> bool:
        return self._phone_active or self._fallback_active

    @property
    def source(self) -> str | None:
        if self._phone_active:
            return self.phone_source
        if self._fallback_active:
            return self.fallback_source
        return None

    @property
    def last_packet_time(self) -> float:
        return max(self.last_phone_packet_time, self.last_fallback_packet_time)

    @last_packet_time.setter
    def last_packet_time(self, value: float) -> None:
        if value <= 0.0:
            self.last_phone_packet_time = 0.0
            self.last_fallback_packet_time = 0.0
        else:
            self.last_fallback_packet_time = value

    def clear_source(self, source_name: str | None) -> None:
        """Clear only the disconnecting audio channel so phone & laptop mics stay independent."""
        if not source_name:
            return
        low = source_name.lower()
        if "laptop" in low or "browser" in low:
            self.last_fallback_packet_time = 0.0
            self._fallback_frames.clear()
        else:
            self.last_phone_packet_time = 0.0
            self._phone_frames.clear()

    def push(
        self,
        *,
        rms: float,
        centroid_hz: float,
        low_ratio: float,
        mid_ratio: float,
        high_ratio: float,
        lr_diff: float = 0.0,
        itd_samples: float = 0.0,
        source: str = "mic",
    ) -> None:
        now = time.monotonic()
        frame = AudioFrame(
            t_ms=now * 1000.0,
            rms=float(rms),
            centroid_hz=float(centroid_hz),
            low_ratio=float(low_ratio),
            mid_ratio=float(mid_ratio),
            high_ratio=float(high_ratio),
            lr_diff=float(lr_diff),
            itd_samples=float(itd_samples),
        )
        low = str(source).lower()
        is_fallback = ("laptop" in low) or ("browser" in low)
        if is_fallback:
            self.last_fallback_packet_time = now
            self.fallback_source = source
            self._fallback_frames.append(frame)
        else:
            self.last_phone_packet_time = now
            self.phone_source = source
            self._phone_frames.append(frame)

    def summarize_window(self, window_ms: float = 300.0) -> dict[str, Any]:
        """Extract fused audio features over the most recent `window_ms` matching the impact."""
        if self._phone_active:
            buf = self._phone_frames
            src = self.phone_source or "phone-mic"
        elif self._fallback_active:
            buf = self._fallback_frames
            src = self.fallback_source or "laptop-mic"
        else:
            return {
                "audio_active": False,
                "audio_source": None,
                "audio_peak_rms": 0.0,
                "audio_centroid_hz": 0.0,
                "audio_low_ratio": 0.0,
                "audio_mid_ratio": 0.0,
                "audio_high_ratio": 0.0,
                "audio_lr_diff": 0.0,
                "audio_itd_samples": 0.0,
            }

        cutoff = (time.monotonic() * 1000.0) - window_ms
        recent = [f for f in buf if f.t_ms >= cutoff]
        if not recent:
            recent = [buf[-1]]

        # Pick the loudest acoustic moment inside the 200–300 ms impact window
        loudest = max(recent, key=lambda f: f.rms)
        return {
            "audio_active": True,
            "audio_source": src,
            "audio_peak_rms": round(loudest.rms, 4),
            "audio_centroid_hz": round(loudest.centroid_hz, 1),
            "audio_low_ratio": round(loudest.low_ratio, 3),
            "audio_mid_ratio": round(loudest.mid_ratio, 3),
            "audio_high_ratio": round(loudest.high_ratio, 3),
            "audio_lr_diff": round(loudest.lr_diff, 3),
            "audio_itd_samples": round(loudest.itd_samples, 2),
        }


def extract_fingerprint(
    *,
    dx: np.ndarray,
    dy: np.ndarray,
    dz: np.ndarray,
    gx: np.ndarray,
    gy: np.ndarray,
    gz: np.ndarray,
    duration_ms: float,
    trigger_index: int,
    audio_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Compute the full Vibration + Audio Fingerprint for one 250 ms desk impact window.

    Returns a JSON-ready dict containing:
      - `features`: named dictionary of all 28 numeric features
      - `vector`:   ordered list of floats (matching FEATURE_NAMES) for scikit-learn
      - `spectrum`: {freqs_hz, magnitudes} for live dashboard FFT visualization
    """
    n = len(dz)
    if n < 4:
        empty_feats = {k: 0.0 for k in FEATURE_NAMES}
        return {
            "audio_active": False,
            "features": empty_feats,
            "vector": [0.0] * len(FEATURE_NAMES),
            "spectrum": {"freqs_hz": [], "magnitudes": []},
        }

    # Estimate true sample rate of this captured window (e.g. ~94–100 Hz on Redmi Note 8 Pro)
    fs = (n - 1) / (duration_ms / 1000.0) if duration_ms > 10.0 else 100.0
    fs = float(np.clip(fs, 20.0, 1000.0))

    # --- 1. Time-domain & Directional Features ---
    mag = np.sqrt(dx * dx + dy * dy + dz * dz)
    gyro_mag = np.sqrt(gx * gx + gy * gy + gz * gz)

    peak_mag = float(np.max(mag))
    rms_mag = float(np.sqrt(np.mean(mag * mag)))
    crest_factor = float(peak_mag / (rms_mag + 1e-6))

    peak_x = float(np.max(np.abs(dx)))
    peak_y = float(np.max(np.abs(dy)))
    peak_z = float(np.max(np.abs(dz)))
    peak_xy = float(np.max(np.hypot(dx, dy)))
    z_dominance = float(peak_z / (peak_xy + 1e-6))

    ex = float(np.sum(dx * dx))
    ey = float(np.sum(dy * dy))
    ez = float(np.sum(dz * dz))
    total_e = ex + ey + ez + 1e-9
    energy_x_ratio = ex / total_e
    energy_y_ratio = ey / total_e
    energy_z_ratio = ez / total_e

    # Phase- & force-invariant signed cross-correlations in [-1, +1]:
    # When a wave travels Left->Right vs Right->Left, dx and tilt-gyro flip phase
    # relative to vertical dz — unaffected by tap hardness or 10 ms sampling jitter!
    def _corr(u: np.ndarray, v: np.ndarray) -> float:
        u0 = u - np.mean(u)
        v0 = v - np.mean(v)
        denom = float(np.sqrt(np.sum(u0 * u0) * np.sum(v0 * v0)))
        if denom < 1e-9:
            return 0.0
        return float(np.clip(np.sum(u0 * v0) / denom, -1.0, 1.0))

    corr_xz = _corr(dx, dz)
    corr_yz = _corr(dy, dz)
    corr_xy = _corr(dx, dy)
    corr_gxz = _corr(gx, dz)
    corr_gyz = _corr(gy, dz)

    # Initial wave polarity right around the trigger spike (Left vs Right direction clue!)
    t0 = min(max(trigger_index, 0), n - 1)
    onset_slice_end = min(n, t0 + max(3, n // 5))
    onset_x = dx[t0:onset_slice_end]
    onset_y = dy[t0:onset_slice_end]
    onset_z = dz[t0:onset_slice_end]

    initial_sign_x = float(np.sign(onset_x[int(np.argmax(np.abs(onset_x)))])) if len(onset_x) else 0.0
    initial_sign_y = float(np.sign(onset_y[int(np.argmax(np.abs(onset_y)))])) if len(onset_y) else 0.0
    initial_sign_z = float(np.sign(onset_z[int(np.argmax(np.abs(onset_z)))])) if len(onset_z) else 0.0

    # Decay ratio: early post-trigger energy (first ~40%) vs late tail energy (last ~60%)
    post_mag = mag[t0:]
    split = max(1, int(len(post_mag) * 0.4))
    early_e = float(np.mean(post_mag[:split] ** 2)) if split > 0 else 0.0
    late_e = float(np.mean(post_mag[split:] ** 2)) if split < len(post_mag) else 1e-6
    decay_ratio = float(min(early_e / (late_e + 1e-6), 50.0))

    gyro_peak = float(np.max(gyro_mag))
    gyro_rms = float(np.sqrt(np.mean(gyro_mag * gyro_mag)))

    # Zero-crossing rate of dz (how rapidly the desk rings back and forth)
    zc = int(np.sum(np.diff(np.signbit(dz))))
    zcr = float(zc / max(n - 1, 1))

    # --- 2. Frequency-Domain Features via SciPy Real FFT ---
    # Zero-pad to at least 64 bins for smooth frequency resolution (~1.5 Hz/bin at 100 Hz)
    fft_n = max(64, int(2 ** np.ceil(np.log2(n))))
    win = hann(n)

    # Combine Z + X + Y power spectra so both vertical and lateral modes are captured
    spec_z = np.abs(rfft((dz - np.mean(dz)) * win, n=fft_n))
    spec_x = np.abs(rfft((dx - np.mean(dx)) * win, n=fft_n))
    spec_y = np.abs(rfft((dy - np.mean(dy)) * win, n=fft_n))
    combined_spec = np.sqrt(spec_z ** 2 + 0.5 * (spec_x ** 2 + spec_y ** 2))
    freqs = rfftfreq(fft_n, d=1.0 / fs)

    # Ignore DC bin (0 Hz)
    if len(freqs) > 1:
        f_ac = freqs[1:]
        m_ac = combined_spec[1:]
    else:
        f_ac = freqs
        m_ac = combined_spec

    power = m_ac ** 2
    total_power = float(np.sum(power)) + 1e-9

    dom_idx = int(np.argmax(m_ac)) if len(m_ac) else 0
    dominant_freq_hz = float(f_ac[dom_idx]) if len(f_ac) else 0.0
    spectral_centroid_hz = float(np.sum(f_ac * power) / total_power) if len(f_ac) else 0.0

    # 3 vibration frequency bands (tailored to ~0–50 Hz smartphone IMU bandwidth)
    nyq = fs / 2.0
    low_cut = min(15.0, nyq * 0.32)
    mid_cut = min(30.0, nyq * 0.65)
    band_low_ratio = float(np.sum(power[f_ac < low_cut]) / total_power)
    band_mid_ratio = float(np.sum(power[(f_ac >= low_cut) & (f_ac < mid_cut)]) / total_power)
    band_high_ratio = float(np.sum(power[f_ac >= mid_cut]) / total_power)

    # Normalize spectrum magnitudes to [0, 1] for crisp dashboard bar rendering (cap at <= 50 Hz)
    vis_mask = f_ac <= min(55.0, nyq)
    vis_freqs = f_ac[vis_mask]
    vis_mags = m_ac[vis_mask]
    max_mag = float(np.max(vis_mags)) if len(vis_mags) else 1.0
    norm_mags = (vis_mags / (max_mag + 1e-9)) if max_mag > 0 else vis_mags

    # --- 3. Synchronized Audio Fusion ---
    audio = audio_summary or {}
    audio_active = bool(audio.get("audio_active", False))

    features: dict[str, float] = {
        "peak_mag": round(peak_mag, 4),
        "rms_mag": round(rms_mag, 4),
        "crest_factor": round(crest_factor, 3),
        "peak_x": round(peak_x, 4),
        "peak_y": round(peak_y, 4),
        "peak_z": round(peak_z, 4),
        "z_dominance": round(z_dominance, 3),
        "energy_x_ratio": round(energy_x_ratio, 4),
        "energy_y_ratio": round(energy_y_ratio, 4),
        "energy_z_ratio": round(energy_z_ratio, 4),
        "corr_xz": round(corr_xz, 4),
        "corr_yz": round(corr_yz, 4),
        "corr_xy": round(corr_xy, 4),
        "corr_gxz": round(corr_gxz, 4),
        "corr_gyz": round(corr_gyz, 4),
        "initial_sign_x": initial_sign_x,
        "initial_sign_y": initial_sign_y,
        "initial_sign_z": initial_sign_z,
        "decay_ratio": round(decay_ratio, 3),
        "gyro_peak": round(gyro_peak, 4),
        "gyro_rms": round(gyro_rms, 4),
        "dominant_freq_hz": round(dominant_freq_hz, 2),
        "spectral_centroid_hz": round(spectral_centroid_hz, 2),
        "band_low_ratio": round(band_low_ratio, 4),
        "band_mid_ratio": round(band_mid_ratio, 4),
        "band_high_ratio": round(band_high_ratio, 4),
        "zcr": round(zcr, 4),
        "audio_peak_rms": round(float(audio.get("audio_peak_rms", 0.0)), 4),
        "audio_centroid_hz": round(float(audio.get("audio_centroid_hz", 0.0)), 1),
        "audio_low_ratio": round(float(audio.get("audio_low_ratio", 0.0)), 4),
        "audio_mid_ratio": round(float(audio.get("audio_mid_ratio", 0.0)), 4),
        "audio_high_ratio": round(float(audio.get("audio_high_ratio", 0.0)), 4),
        "audio_lr_diff": round(float(audio.get("audio_lr_diff", 0.0)), 4),
        "audio_itd_samples": round(float(audio.get("audio_itd_samples", 0.0)), 3),
    }

    return {
        "audio_active": audio_active,
        "sample_rate_est_hz": round(fs, 1),
        "features": features,
        "vector": [features[name] for name in FEATURE_NAMES],
        "spectrum": {
            "freqs_hz": [round(float(f), 1) for f in vis_freqs],
            "magnitudes": [round(float(m), 3) for m in norm_mags],
        },
    }
