<div align="center">

<img src="docs/assets/hero-banner.png" alt="Seismic Desk Hero Banner" width="100%" />

<br />

[![Latest Release](https://img.shields.io/github/v/release/SoniSanskar1/Seismic-Desk?style=for-the-badge&color=14b8a6&label=Release)](https://github.com/SoniSanskar1/Seismic-Desk/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/SoniSanskar1/Seismic-Desk/total?style=for-the-badge&color=38bdf8&label=Downloads)](https://github.com/SoniSanskar1/Seismic-Desk/releases)
[![Platforms](https://img.shields.io/badge/Platforms-Windows%20%7C%20macOS%20%7C%20Android-6366f1?style=for-the-badge)](#downloads)
[![Stack](https://img.shields.io/badge/Python%20%2B%20Kotlin-FastAPI%20%7C%20SciPy%20%7C%20Compose-0ea5e9?style=for-the-badge)](#architecture)
[![Accuracy](https://img.shields.io/badge/5--Fold%20CV-95%25%20Accuracy-22c55e?style=for-the-badge)](#real-desk-telemetry--benchmarks)

**Turn any ordinary desk (wood, glass, or metal) into an interactive touch, multi-tap combo, and knock-controlled surface using only a spare Android phone lying flat on the table — zero external hardware.**

[Download Latest Release](https://github.com/SoniSanskar1/Seismic-Desk/releases/latest) &bull;
[Live UI](#desktop--android-experience) &bull;
[Telemetry & Graphs](#real-desk-telemetry--benchmarks) &bull;
[Architecture](#architecture) &bull;
[Quick Start](#quick-start)

</div>

---

## Why Seismic Desk?

Most smart-surface projects require piezo arrays, Arduino boards, or glued contact microphones. **Seismic Desk** replaces all of that with software signal processing and machine learning running on hardware you already own:

| Capability | How Seismic Desk Solves It |
| :--- | :--- |
| **Zero External Hardware** | Streams raw `SENSOR_DELAY_FASTEST` (**400+ Hz**) 6-axis IMU over local UDP (`< 5 ms`) fused with **48 kHz Top + Bottom Dual-Mic Stereo Audio**. |
| **Place Anywhere, Any Angle (360&deg;)** | Uses **magnetic-free 6-axis `TYPE_GAME_ROTATION_VECTOR`** (immune to monitor stands, laptops, and keyboard steel plates) + a **2-Expert ML Engine** so sliding from Center &rarr; Top Center or rotating Horizontal &harr; Vertical works without retraining. |
| **Mechanical Keyboard Immunity** | Fuses acoustic spectral brightness (`> 1.4 kHz` plastic clack energy vs. `< 600 Hz` wood thud), vibration sharpness (Crest Factor), rapid typing-burst guards, and a dedicated **`Ignore`** ML class + OOD boundary. |
| **Instant `1× / 2× / 3×` Multi-Tap Combos** | Time-based quiet-valley detection (`12–38 ms`) splits rapid `tap-tap-tap` strikes at 411 Hz while a `95 ms` bounce guard blocks heavy single-knock camera-bump echoes. |
| **60-Second Self-Calibration** | Place the phone on *any* new table, record ~10 taps per zone (`Left`, `Center`, `Right`, `Ignore`), train `scikit-learn` in `< 1 second`, and save unlimited named desk profiles. |
| **Shared Wi-Fi Device Isolation** | Unpaired phones display a dedicated **8-character code (`XXXX-XXXX`)** encoding their LAN IP + cryptographic token so multiple laptops and phones on the same Wi-Fi never cross-talk. |
| **Verified In-App Auto-Updater** | One-click updates inside both **Windows** and **Android** — jumps straight to the latest GitHub release even when multiple versions behind, verified with **`SHA256SUMS.txt`** and a pinned **Android Release Signing Certificate**. |

---

## Desktop & Android Experience

### Native Desktop Console (Windows System Tray & macOS Menu Bar)
Runs silently in your **Windows System Tray** (or macOS Menu Bar) even after closing the window, with a Studio Light/Dark left-sidebar console (**Desk**, **Actions**, **Calibrate**, **Signal Lab**, **Devices**, and **Update**), custom **Presets**, **Custom Hotkey / URL Macros**, and an **Ignore Actions (Sleep Mode)** toggle combo so you can pause and resume your entire desk with a triple-knock.

<div align="center">
  <img src="docs/assets/ui-desktop-console.png" alt="Seismic Desk Desktop Console Live Screenshot" width="96%" />
</div>

### Native Android Companion App (Kotlin + Jetpack Compose)
Supports both **Portrait** and **Landscape** layouts, continues streaming in the **background & screen-off** via an Android Foreground Service, and locks onto your PC in seconds using the 8-character pairing code.

<div align="center">
  <img src="docs/assets/ui-android-showcase.png" alt="Seismic Desk Android Companion App Screens" width="96%" />
</div>

---

## Real-Desk Telemetry & Benchmarks

All plots below were generated from **real captures** on a wooden/laminate desk with a mechanical keyboard using a **Redmi Note 8 Pro** streaming at **411 Hz IMU + 48 kHz Dual-Mic Stereo**.

<div align="center">
  <img src="docs/assets/graph-sensor-fusion.png" alt="Real-Desk Sensor Fusion and Verification Telemetry" width="98%" />
</div>

### 411 Hz DSP Impact Gate: Bounce Immunity vs. Instant Multi-Tap

<div align="center">
  <img src="docs/assets/graph-dsp-multitap.png" alt="411 Hz DSP Bounce Guard and Instant 3x Multi-Tap Splitting" width="98%" />
</div>

---

## Architecture

Every tap travels from the table surface through your phone's IMU & dual microphones to a Windows/macOS shortcut in **under 15 ms** on local Wi-Fi:

```mermaid
flowchart LR
    subgraph PHONE["Android Phone (Kotlin + Foreground Service)"]
        IMU["411 Hz Accel + Gyro<br/>6-Axis Game Yaw (Zero Magnet)"]
        MIC["48 kHz Top + Bottom Dual-Mic<br/>On-Device FFT + Stereo ITD"]
    end

    subgraph NET["Token-Locked LAN Transport"]
        UDP["UDP :5555<br/>(&lt;5 ms IMU Stream)"]
        WS["WebSocket /ws/audio<br/>(Phone-Priority Ring Buffer)"]
    end

    subgraph BRAIN["Desktop Brain (Python FastAPI + SciPy + scikit-learn)"]
        ROT["360&deg; Yaw De-Rotator<br/>&amp; Flat Auto-Anchor"]
        DSP["DSP Impact Gate<br/>Bounce Guard + Keyboard Filter"]
        FEAT["34-Feature Fingerprinter<br/>SciPy rFFT + Wave Corr + Audio"]
        ML["2-Expert ML Engine<br/>Aligned Dual-Mic / Vertical IMU"]
        COMBO["1x / 2x / 3x Combo Engine<br/>+ Ignore Actions Sleep Mode"]
        ACT["PC Automation<br/>Media, Volume, Hotkeys, URLs"]
    end

    IMU --> UDP --> ROT --> DSP --> FEAT --> ML --> COMBO --> ACT
    MIC --> WS --> DSP
    WS --> FEAT
```

<details>
<summary><b>Explore the 34-Feature Vibration + Acoustic Fingerprint &amp; 2-Expert ML Design</b></summary>

1. **Time-Domain & Directional Wave Vector (19 features):** `peak_mag`, `rms_mag`, `crest_factor`, `peak_x/y/z`, `z_dominance`, `energy_x/y/z_ratio`, phase-invariant signed cross-correlations (`corr_xz`, `corr_yz`, `corr_xy`, `corr_gxz`, `corr_gyz`), initial onset polarity, `decay_ratio`, and `gyro_peak/rms`.
2. **SciPy Real FFT Vibration Spectrum (6 features):** `dominant_freq_hz`, `spectral_centroid_hz`, `band_low/mid/high_ratio`, and `zcr`.
3. **48 kHz Dual-Mic Acoustic Fusion (7 features):** `audio_peak_rms`, `audio_centroid_hz`, `audio_low/mid/high_ratio`, `audio_lr_diff`, and `audio_itd_samples` (`±25` samples = `±0.52 ms` inter-mic arrival lag).
4. **2-Expert Routing (`server/ml.py`):**
   - **Aligned Mode (`0°` or `180°`):** Blends a **18-feature Position-Invariant Dual-Mic Expert** (`62%`) with the **Full 34-Feature Expert** (`38%`) + Stereo ITD sanity guard so sliding the phone from Center &rarr; Top Center never swaps Left &harr; Right.
   - **Vertical / Perpendicular Mode (`±90°`):** Automatically routes to a **22-feature Vertical-Safe Expert** (dropping Front/Back mic lag and rectangular body X/Y ratios while keeping de-rotated wave correlations, Z-dominance, and mono acoustic timbre).

</details>

---

## Downloads

Pre-built binaries are published for every release on the **[GitHub Releases Page](https://github.com/SoniSanskar1/Seismic-Desk/releases/latest)**:

| Platform | Asset | Notes |
| :--- | :--- | :--- |
| **Windows** *(Recommended)* | `SeismicDesk-Windows-Setup-v*.exe` | Graphical Setup Wizard with custom install folder, Start Menu/Desktop shortcuts, Windows Uninstall registration, System Tray background mode, and one-click in-app updates. |
| **Windows** *(Portable)* | `SeismicDesk-Windows-Portable-v*.exe` | Single standalone executable — zero Python or installation required. |
| **macOS** | `SeismicDesk-macOS-v*.zip` | Unzip and double-click `Launch Seismic Desk.command` to run the macOS Menu Bar app + local server. |
| **Android** *(8.0+ / minSdk 26)* | `SeismicDesk-Android-v*.apk` | Signed Release APK with Foreground Service, 48 kHz Dual-Mic DSP, 8-char code pairing, and SHA-256 + signing-certificate verified in-app updater. |
| **Checksums** | `SHA256SUMS.txt` | Cryptographic SHA-256 hashes verified automatically by both desktop and Android updaters. |

---

## Quick Start

### 1. Pair Your Phone & Computer (10 Seconds)
1. Install and launch **Seismic Desk** on Windows (or macOS) and install the signed **Android APK** on your phone (same Wi-Fi).
2. Your phone opens directly to an **8-character pairing code** (`XXXX-XXXX`).
3. Type that code into the pairing gate on your computer &rarr; click **Connect**. Both devices are now token-locked with zero cross-talk from other devices on Wi-Fi.

### 2. Calibrate Any Desk (60 Seconds)
1. Lay your phone flat on your desk and tap **START** (then tap **Lock Angle** if you plan to move or rotate the phone later).
2. Open **Calibrate** (on either your PC or phone) and record **~10 samples** each for:
   - **Left Tap** &bull; **Center Knock** &bull; **Right Tap** &bull; **Ignore** *(type normally on your keyboard + drag your mouse)*
3. Click **Train & Activate Desk** (`< 1 second`).

### 3. Arm Your Multi-Tap Combos
- Switch to **Actions**, customize any **`1×` / `2×` / `3×`** slot (Play/Pause, Volume, Next/Prev Track, Mute, Screenshot, Lock PC, Custom Hotkeys, or Open URLs), map an **Ignore Actions (Pause/Resume)** combo (e.g. `Center 3×`), and flip **ACTIONS ON**.

---

## Project Structure & Building From Source

```text
Seismic Desk/
├── server/
│   ├── main.py              # FastAPI + WebSocket + UDP (5555) + Zero-IP Discovery (5556)
│   ├── dsp.py               # 411 Hz impact gate, 95 ms bounce guard & acoustic keyboard filter
│   ├── features.py          # 34-feature SciPy rFFT + phone-priority dual-mic AudioRingBuffer
│   ├── ml.py                # 2-Expert position & 360° orientation-invariant ML engine
│   ├── gestures.py          # Zero-lag 1× / 2× / 3× multi-tap combo engine
│   ├── actions.py           # Cross-platform PC automation, presets, custom macros & sleep mode
│   ├── pairing.py           # 40-bit Crockford Base32 IP-carrying code & token isolation
│   ├── updater.py           # Multi-version-jump SHA-256 verified desktop updater
│   └── static/              # Studio Light/Dark Left-Sidebar Console (Canvas 60 FPS + FFT)
├── desktop/
│   ├── tray_app.py          # Native Windows System Tray / macOS Menu Bar + PyWebView host
│   ├── installer_gui.py     # Graphical Windows Setup Wizard (custom install path + Uninstall)
│   ├── build_windows.ps1    # PyInstaller one-file builder (App + Setup EXE)
│   └── package_release.ps1  # Platform-separated release packager + SHA256SUMS.txt
├── android-app/             # Native Kotlin + Jetpack Compose app
│   └── app/src/main/java/com/seismicdesk/console/
│       ├── MainActivity.kt              # Pairing Gate, Portrait/Landscape Nav & Console UI
│       ├── SeismicStreamer.kt           # 411 Hz IMU, Game Rotation Vector & Dual-Mic Streamer
│       ├── DualMicAnalyzer.kt           # On-device 48 kHz Radix-2 FFT + Stereo ITD lag DSP
│       ├── SeismicForegroundService.kt  # Screen-off / background wake-locked streaming
│       ├── PhonePairHost.kt             # 8-char Crockford code generator + UDP 5557 listener
│       └── AppUpdater.kt                # SHA-256 + Pinned Signing Cert verified APK updater
├── docs/assets/             # High-DPI README banner, real-data graphs & UI screenshots
└── tools/simulator.py       # Virtual tap & noise simulator for hardware-free testing
```

<details>
<summary><b>Developer Commands (Run From Source &amp; Build Releases)</b></summary>

```powershell
# 1. Run Desktop Server + Console from source (Windows)
.\.venv\Scripts\Activate.ps1
pip install -r server/requirements.txt
python desktop/tray_app.py

# 2. Build Windows Portable + Graphical Setup Installer EXEs
powershell -ExecutionPolicy Bypass -File .\desktop\build_windows.ps1

# 3. Build Signed Android Release APK
cd android-app
.\gradlew.bat assembleRelease

# 4. Package Windows, macOS, Android & SHA256SUMS.txt
powershell -ExecutionPolicy Bypass -File .\desktop\package_release.ps1 -Version "2.6.0"
```

</details>

---

<div align="center">
  <sub>Built with Python, FastAPI, SciPy, scikit-learn, Kotlin &amp; Jetpack Compose &mdash; turning everyday surfaces into intelligent interfaces.</sub>
</div>
