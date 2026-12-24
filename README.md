# Seismic Desk

Turn any ordinary desk (wood, glass, or metal) into a smart interactive touch, zone-tap, and object-recognition surface using only a **Redmi Note 8 Pro** lying flat on the table — zero external hardware.

## Features (Seismic Desk Pro v2.0)

- **Real-Time High-Speed Sensor Fusion:** Streams raw `SENSOR_DELAY_FASTEST` (200–400 Hz) Accelerometer + Gyroscope over UDP (`<5 ms`) fused with **48 kHz Top + Bottom Dual-Mic Stereo Audio** (L/R balance + Inter-Mic Time Delay) — runs in the **background & screen-off** via Android Foreground Service.
- **Multi-Tap Combo Engine (`1× / 2× / 3×`):** Assign completely different Windows actions to **Single Tap**, **Double Tap**, and **Triple Tap** on the same zone with zero-lag instant commit and built-in wrist-rest immunity (`Center 1× = No Action`).
- **30+ Windows Actions, 4 One-Click Profiles & Custom Macros:** Switch instantly between **Media & Daily**, **Presentation Deck**, **Meetings & Calls**, and **Developer & Browser**, or build custom **Keyboard Hotkeys** and **Website/URL Launchers**.
- **Noise Immunity & Open-Set Rejection:** EMA high-pass tilt removal, Crest Factor sharpness filter, Gyroscope pick-up & 1.5s put-down settle guard, dedicated **`Noise / Ignore`** training class, and **Out-of-Distribution (OOD)** unknown-movement rejection.
- **Multi-Desk 60-Second Self-Calibration:** Save and switch between multiple calibrated physical desks (**Home Desk**, **Office Glass**, **Cafe Table**) in `models/desks/*.joblib`, trained in `<1 second` with `scikit-learn`.
- **Market-Ready Pro Console UI:** Tabbed dark workspace (**Live Desk**, **Actions & Combos**, **60s Calibration**, **Signal Lab**, **Phone & Setup**), live zone binding previews, floating toast notifications, and synthesized tactile audio chimes.

## Project Roadmap

| Lesson | Topic | Status |
| :--- | :--- | :--- |
| **Lesson 1** | Seismic Server & Live Waveform Dashboard (FastAPI + WebSockets + Virtual Tap Simulator) | Complete |
| **Lesson 2** | Connect the Redmi Note 8 Pro (Live Wi-Fi Accelerometer + Gyroscope Streaming) | Complete |
| **Lesson 3** | Impact Detector & Noise Filter (DSP Basics & 250 ms Rolling Window) | Complete |
| **Lesson 4** | Vibration Fingerprinting (SciPy FFT + Dual-Mic Audio Fusion) | Complete |
| **Lesson 5** | 60-Second Self-Calibration ("Train This Desk" with `scikit-learn`) | Complete |
| **Lesson 6** | Windows PC Actions (`PyAutoGUI`) & Native Kotlin Android Desk-Console App | Complete |

## Project Structure

```text
Seismic Desk/
├── README.md
├── server/
│   ├── requirements.txt    # FastAPI, Uvicorn, NumPy, SciPy, scikit-learn, PyAutoGUI
│   ├── main.py             # FastAPI + WebSocket + UDP (5555) real-time hub
│   ├── dsp.py              # 250 ms rolling window impact detector & noise filter
│   ├── features.py         # 34-feature SciPy FFT + Dual-Mic Audio fingerprinter
│   ├── ml.py               # 60-second desk calibration, OOD rejection & 2× knock gate
│   ├── actions.py          # Safe Windows PC automation controller (PyAutoGUI)
│   └── static/             # Live 60 FPS Seismograph, FFT, Calibration & Action UI
├── tools/
│   └── simulator.py        # Virtual 100 Hz tap + noise simulator
└── android-app/            # Native Kotlin + Jetpack Compose Redmi Note 8 Pro app
    └── app/src/main/java/com/seismicdesk/console/
        ├── MainActivity.kt      # Landscape Desk-Console Compose UI
        ├── SeismicStreamer.kt   # SENSOR_DELAY_FASTEST UDP + Dual-Mic WS + Dashboard Sync
        └── DualMicAnalyzer.kt   # On-device 48 kHz FFT, Stereo L/R & ITD lag DSP
```

## Quick Start

### 1. Start the Laptop Seismic Server
```powershell
.\.venv\Scripts\Activate.ps1
uvicorn server.main:app --host 0.0.0.0 --port 8000 --reload
```
Open your browser to **http://localhost:8000**.

### 2. Install & Run the Native Kotlin App on Redmi Note 8 Pro
- Build APK (already compiled at `android-app/app/build/outputs/apk/debug/app-debug.apk`):
  - **Via USB Debugging:**
    ```powershell
    & "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" install -r "android-app\app\build\outputs\apk\debug\app-debug.apk"
    ```
  - **Or copy** `app-debug.apk` to your Redmi Note 8 Pro and tap to install.
- Open **Seismic Desk** on your phone, enter your laptop's Wi-Fi IP (shown in the dashboard's **Phone Setup** panel), lay the phone **landscape** on any desk, and tap **START**!

### 3. Calibrate Any Desk in 60 Seconds & Arm PC Actions
1. Record ~10 samples each for **Left Tap**, **Center Knock**, **Right Tap**, **Noise / Ignore** (mouse/keyboard/wrists), and optional objects (**Coffee Mug**, **Keys**).
2. Click **Train This Desk** (<1 second).
3. Pick your Windows shortcuts in **Windows PC Automation** and toggle **PC Actions: ARMED (Live)**!
