# Seismic Desk

Turn any ordinary desk (wood, glass, or metal) into a smart interactive touch, zone-tap, and object-recognition surface using only a **Redmi Note 8 Pro** lying flat on the table — zero external hardware.

## Project Roadmap (6 Lessons)

| Lesson | Topic | Status |
| :--- | :--- | :--- |
| **Lesson 1** | Seismic Server & Live Waveform Dashboard (FastAPI + WebSockets + Virtual Tap Simulator) | Complete |
| **Lesson 2** | Connect the Redmi Note 8 Pro (Live Wi-Fi Accelerometer + Gyroscope Streaming) | In Progress |
| **Lesson 3** | Impact Detector & Noise Filter (DSP Basics & 250 ms Rolling Window) | Upcoming |
| **Lesson 4** | Vibration Fingerprinting (FFT + Dual-Mic Audio Fusion) | Upcoming |
| **Lesson 5** | 60-Second Self-Calibration ("Train This Desk" with `scikit-learn`) | Upcoming |
| **Lesson 6** | PC Actions (`PyAutoGUI`) & Native Kotlin Android Desk-Console App | Upcoming |

## Project Structure (Lesson 1)

```text
Seismic Desk/
├── README.md
├── .gitignore
├── server/
│   ├── requirements.txt   # Python dependencies
│   ├── main.py            # FastAPI + WebSocket relay server
│   └── static/
│       ├── index.html     # Live Seismograph Dashboard UI
│       ├── style.css      # Dark lab theme
│       └── app.js         # 60 FPS Canvas waveform renderer
└── tools/
    └── simulator.py       # Virtual Redmi Note 8 Pro tap simulator (100 Hz)
```

## Quick Start (Lesson 1)

1. **Activate the virtual environment** (PowerShell):
   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```
2. **Start the Seismic Server**:
   ```powershell
   uvicorn server.main:app --host 0.0.0.0 --port 8000 --reload
   ```
3. **Open the Live Dashboard** in your browser:
   http://localhost:8000
4. **Run the Virtual Tap Simulator** in a second terminal:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   python tools/simulator.py
   ```
   Press `1` (Fingernail Tap), `2` (Knuckle Knock), `3` (Coffee Mug Thud), or `a` (Auto-tap mode).
