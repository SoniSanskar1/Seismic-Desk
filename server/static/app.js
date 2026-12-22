/*
 * Seismic Desk — Live Seismograph + FFT Fingerprinting + Audio Fusion
 * ====================================================================
 *  - Plots server EMA high-pass filtered acceleration (dx, dy, dz) & gyro
 *  - Renders both the 250 ms time-domain impact snapshot AND SciPy FFT spectrum
 *  - Captures live 48 kHz microphone audio via Web Audio API and streams compact
 *    acoustic band features over /ws/audio so solid vibration + sound fuse cleanly!
 */

const BUFFER_SIZE = 300; // ~3 seconds of live trace at 100 Hz

// Rolling circular buffers for Accelerometer (m/s^2) and Gyroscope (rad/s)
const accelX = new Float32Array(BUFFER_SIZE);
const accelY = new Float32Array(BUFFER_SIZE);
const accelZ = new Float32Array(BUFFER_SIZE);

const gyroX = new Float32Array(BUFFER_SIZE);
const gyroY = new Float32Array(BUFFER_SIZE);
const gyroZ = new Float32Array(BUFFER_SIZE);

let writeIndex = 0;
let isPaused = false;
let viewMode = "accel"; // "accel" | "gyro"
let lastSnapshot = null;
let detectedLanIp = "127.0.0.1";

// DOM references
const canvas = document.getElementById("seismoCanvas");
const ctx = canvas.getContext("2d");

const snapshotCanvas = document.getElementById("snapshotCanvas");
const snapCtx = snapshotCanvas.getContext("2d");

const fftCanvas = document.getElementById("fftCanvas");
const fftCtx = fftCanvas.getContext("2d");

const setupPanel = document.getElementById("setupPanel");
const btnToggleSetup = document.getElementById("btnToggleSetup");
const btnMicFusion = document.getElementById("btnMicFusion");
const lanIpBadge = document.getElementById("lanIpBadge");
const udpTargetDisplay = document.getElementById("udpTargetDisplay");
const btnCopyIp = document.getElementById("btnCopyIp");

const serverPill = document.getElementById("serverPill");
const serverStatusText = document.getElementById("serverStatusText");
const sensorPill = document.getElementById("sensorPill");
const sensorStatusText = document.getElementById("sensorStatusText");
const audioPill = document.getElementById("audioPill");
const audioStatusText = document.getElementById("audioStatusText");
const pulseDot = document.getElementById("pulseDot");

const metricHz = document.getElementById("metricHz");
const metricDeltaZ = document.getElementById("metricDeltaZ");
const metricNoiseFloor = document.getElementById("metricNoiseFloor");
const metricGyro = document.getElementById("metricGyro");
const metricEvent = document.getElementById("metricEvent");

const chartTitle = document.getElementById("chartTitle");
const baselineHint = document.getElementById("baselineHint");
const energyFill = document.getElementById("energyFill");
const energyReadout = document.getElementById("energyReadout");
const audioFill = document.getElementById("audioFill");
const audioReadout = document.getElementById("audioReadout");

const modeAccel = document.getElementById("modeAccel");
const modeGyro = document.getElementById("modeGyro");
const toggleX = document.getElementById("toggleX");
const toggleY = document.getElementById("toggleY");
const toggleZ = document.getElementById("toggleZ");
const btnTare = document.getElementById("btnTare");
const btnPause = document.getElementById("btnPause");
const btnClear = document.getElementById("btnClear");

// DSP & FFT inspector DOM
const countAccepted = document.getElementById("countAccepted");
const countRejected = document.getElementById("countRejected");
const snapshotTitle = document.getElementById("snapshotTitle");
const snapshotMeta = document.getElementById("snapshotMeta");
const fftMeta = document.getElementById("fftMeta");

const fpDomFreq = document.getElementById("fpDomFreq");
const fpCentroid = document.getElementById("fpCentroid");
const fpDecay = document.getElementById("fpDecay");
const fpPolarity = document.getElementById("fpPolarity");
const fpAudioFreq = document.getElementById("fpAudioFreq");
const fpAudioBands = document.getElementById("fpAudioBands");

const sliderThreshold = document.getElementById("sliderThreshold");
const valThreshold = document.getElementById("valThreshold");
const sliderCrest = document.getElementById("sliderCrest");
const valCrest = document.getElementById("valCrest");
const sliderZRatio = document.getElementById("sliderZRatio");
const valZRatio = document.getElementById("valZRatio");
const eventLog = document.getElementById("eventLog");
const btnClearLog = document.getElementById("btnClearLog");

const phoneOutline = document.getElementById("phoneOutline");
const deskRipple = document.getElementById("deskRipple");
const zoneEls = {
  left: document.getElementById("zoneLeft"),
  center: document.getElementById("zoneCenter"),
  right: document.getElementById("zoneRight"),
};

// Lesson 5 ML Calibration DOM
const mlStatusBadge = document.getElementById("mlStatusBadge");
const mlAccBadge = document.getElementById("mlAccBadge");
const recordingBanner = document.getElementById("recordingBanner");
const recordingText = document.getElementById("recordingText");
const btnStopRecord = document.getElementById("btnStopRecord");
const classGrid = document.getElementById("classGrid");
const inputCustomLabel = document.getElementById("inputCustomLabel");
const btnAddClass = document.getElementById("btnAddClass");
const selectModelType = document.getElementById("selectModelType");
const btnTrainDesk = document.getElementById("btnTrainDesk");
const btnResetMl = document.getElementById("btnResetMl");
const topFeaturesBar = document.getElementById("topFeaturesBar");
const topFeaturesPills = document.getElementById("topFeaturesPills");
const deskHint = document.getElementById("deskHint");
const predictionPill = document.getElementById("predictionPill");
const probBars = document.getElementById("probBars");
const dkCheckboxes = [
  document.getElementById("chkDkLeft"),
  document.getElementById("chkDkCenter"),
  document.getElementById("chkDkRight"),
];

// Windows PC Automation DOM
const btnArmActions = document.getElementById("btnArmActions");
const lastActionBadge = document.getElementById("lastActionBadge");
const actionsGrid = document.getElementById("actionsGrid");
let currentActionsState = null;

const TARGET_SAMPLES = 10;
const LABEL_DISPLAY = {
  left: "Left Tap",
  center: "Center Knock",
  right: "Right Tap",
  noise: "Noise / Ignore",
  mug: "Coffee Mug",
  keys: "Keys / Nail",
};

const LABEL_SUB = {
  left: "Tap left edge of desk",
  center: "Knock near center (2× guard)",
  right: "Tap right edge of desk",
  noise: "Mouse, keyboard & wrist bumps",
  mug: "Set down a cup or mug",
  keys: "Drop keys or fingernail tap",
};

function prettyLabel(lbl) {
  if (LABEL_DISPLAY[lbl]) return LABEL_DISPLAY[lbl];
  return lbl.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

let currentMlState = null;

// Keep all Canvases sharp on HiDPI displays
function resizeCanvasEl(el, context) {
  const rect = el.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  el.width = Math.floor(rect.width * dpr);
  el.height = Math.floor(rect.height * dpr);
  context.setTransform(dpr, 0, 0, dpr, 0, 0);
}

function resizeAllCanvases() {
  resizeCanvasEl(canvas, ctx);
  resizeCanvasEl(snapshotCanvas, snapCtx);
  resizeCanvasEl(fftCanvas, fftCtx);
  drawSnapshot(lastSnapshot);
  drawFftSpectrum(lastSnapshot);
}
window.addEventListener("resize", resizeAllCanvases);
resizeAllCanvases();

// Load laptop Wi-Fi IP for the Phone Setup panel
async function loadNetworkInfo() {
  try {
    const res = await fetch("/api/network-info");
    const info = await res.json();
    detectedLanIp = info.lan_ip;
    lanIpBadge.textContent = `UDP ${info.lan_ip}:${info.udp_port}`;
    udpTargetDisplay.textContent = `IP: ${info.lan_ip}   |   Port: ${info.udp_port}`;
  } catch {
    lanIpBadge.textContent = "LAN IP unavailable";
  }
}
loadNetworkInfo();

btnToggleSetup.addEventListener("click", () => {
  setupPanel.classList.toggle("hidden");
});

btnCopyIp.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(detectedLanIp);
    btnCopyIp.textContent = "Copied!";
    setTimeout(() => (btnCopyIp.textContent = "Copy IP"), 1400);
  } catch {
    btnCopyIp.textContent = detectedLanIp;
    setTimeout(() => (btnCopyIp.textContent = "Copy IP"), 1800);
  }
});

// ---------------- Web Audio API Live Mic Fusion (/ws/audio) ----------------
let micStream = null;
let audioCtx = null;
let audioWs = null;
let audioTimer = null;

function stopMicFusion() {
  if (audioTimer) clearInterval(audioTimer);
  audioTimer = null;
  if (audioWs) audioWs.close();
  audioWs = null;
  if (micStream) micStream.getTracks().forEach((t) => t.stop());
  micStream = null;
  if (audioCtx) audioCtx.close();
  audioCtx = null;

  btnMicFusion.textContent = "Enable Mic Fusion";
  audioFill.style.width = "0%";
  audioReadout.textContent = "Mic Off";
}

async function startMicFusion() {
  try {
    // Request raw mic audio (disable speech processing so wooden knocks stay crisp!)
    micStream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: false,
        noiseSuppression: false,
        autoGainControl: false,
      },
    });
  } catch (err) {
    alert(`Could not access microphone: ${err.message}`);
    return;
  }

  audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  const sourceNode = audioCtx.createMediaStreamSource(micStream);
  const analyser = audioCtx.createAnalyser();
  analyser.fftSize = 1024;
  analyser.smoothingTimeConstant = 0.2;
  sourceNode.connect(analyser);

  // Optional stereo L/R channel analyzers if the device has 2 mic channels
  let analyserL = null;
  let analyserR = null;
  if (sourceNode.channelCount >= 2) {
    const splitter = audioCtx.createChannelSplitter(2);
    analyserL = audioCtx.createAnalyser();
    analyserR = audioCtx.createAnalyser();
    analyserL.fftSize = 256;
    analyserR.fftSize = 256;
    sourceNode.connect(splitter);
    splitter.connect(analyserL, 0);
    splitter.connect(analyserR, 1);
  }

  const timeBuf = new Float32Array(analyser.fftSize);
  const freqBuf = new Uint8Array(analyser.frequencyBinCount);
  const bufL = analyserL ? new Float32Array(analyserL.fftSize) : null;
  const bufR = analyserR ? new Float32Array(analyserR.fftSize) : null;
  const binHz = audioCtx.sampleRate / analyser.fftSize;

  const proto = location.protocol === "https:" ? "wss" : "ws";
  audioWs = new WebSocket(`${proto}://${location.host}/ws/audio`);

  audioWs.addEventListener("open", () => {
    btnMicFusion.textContent = "Stop Mic Fusion";
    audioTimer = setInterval(() => {
      if (!audioWs || audioWs.readyState !== WebSocket.OPEN) return;

      analyser.getFloatTimeDomainData(timeBuf);
      let sumSq = 0;
      for (let i = 0; i < timeBuf.length; i++) sumSq += timeBuf[i] * timeBuf[i];
      const rms = Math.sqrt(sumSq / timeBuf.length);

      // Compute acoustic spectral centroid & Low/Mid/High energy split
      analyser.getByteFrequencyData(freqBuf);
      let weightedSum = 0;
      let totalPower = 0;
      let lowE = 0;
      let midE = 0;
      let highE = 0;

      for (let i = 1; i < freqBuf.length; i++) {
        const hz = i * binHz;
        const mag = freqBuf[i] / 255.0;
        const p = mag * mag;
        totalPower += p;
        weightedSum += hz * p;
        if (hz < 500) lowE += p;
        else if (hz < 2500) midE += p;
        else highE += p;
      }

      const denom = totalPower + 1e-9;
      const centroidHz = weightedSum / denom;
      const lowRatio = lowE / denom;
      const midRatio = midE / denom;
      const highRatio = highE / denom;

      // Stereo L/R balance if available
      let lrDiff = 0.0;
      if (analyserL && analyserR && bufL && bufR) {
        analyserL.getFloatTimeDomainData(bufL);
        analyserR.getFloatTimeDomainData(bufR);
        let sL = 0, sR = 0;
        for (let i = 0; i < bufL.length; i++) {
          sL += bufL[i] * bufL[i];
          sR += bufR[i] * bufR[i];
        }
        const rL = Math.sqrt(sL / bufL.length);
        const rR = Math.sqrt(sR / bufR.length);
        lrDiff = (rR - rL) / (rR + rL + 1e-6);
      }

      // Live Acoustic Meter UI
      const pct = Math.min(100, rms * 320);
      audioFill.style.width = `${pct.toFixed(1)}%`;
      audioReadout.textContent = `${Math.round(centroidHz)} Hz`;

      audioWs.send(JSON.stringify({
        rms,
        centroid_hz: centroidHz,
        low_ratio: lowRatio,
        mid_ratio: midRatio,
        high_ratio: highRatio,
        lr_diff: lrDiff,
        source: `mic (${Math.round(audioCtx.sampleRate / 1000)}kHz)`,
      }));
    }, 45); // ~22 Hz lightweight acoustic updates
  });

  audioWs.addEventListener("close", () => {
    if (micStream) stopMicFusion();
  });
}

btnMicFusion.addEventListener("click", () => {
  if (micStream) stopMicFusion();
  else startMicFusion();
});

// Send Tare / Zero Flat directly to the server's DSP baseline filter
btnTare.addEventListener("click", async () => {
  baselineHint.textContent = "Re-zeroing server DSP baseline… keep desk still for 0.3s";
  try {
    await fetch("/api/dsp/reset", { method: "POST" });
    setTimeout(() => {
      baselineHint.textContent = "Server EMA high-pass filter continuously removes gravity & camera-bump tilt.";
    }, 600);
  } catch {
    baselineHint.textContent = "Could not reach server to reset baseline.";
  }
});

// Live DSP sensitivity sliders
let configTimer = null;
function pushDspConfig() {
  valThreshold.textContent = `${parseFloat(sliderThreshold.value).toFixed(2)} m/s²`;
  valCrest.textContent = `${parseFloat(sliderCrest.value).toFixed(2)}×`;
  valZRatio.textContent = `${parseFloat(sliderZRatio.value).toFixed(2)}×`;

  clearTimeout(configTimer);
  configTimer = setTimeout(async () => {
    try {
      await fetch("/api/dsp/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          threshold: parseFloat(sliderThreshold.value),
          min_crest: parseFloat(sliderCrest.value),
          min_z_ratio: parseFloat(sliderZRatio.value),
        }),
      });
    } catch {
      // Ignore transient network errors
    }
  }, 120);
}

sliderThreshold.addEventListener("input", pushDspConfig);
sliderCrest.addEventListener("input", pushDspConfig);
sliderZRatio.addEventListener("input", pushDspConfig);

function syncDspUI(dsp) {
  if (!dsp) return;
  countAccepted.textContent = dsp.accepted_count ?? 0;
  countRejected.textContent = dsp.rejected_count ?? 0;
  if (typeof dsp.noise_floor === "number") {
    metricNoiseFloor.textContent = dsp.noise_floor.toFixed(3);
  }
  if (dsp.config) {
    sliderThreshold.value = dsp.config.threshold;
    valThreshold.textContent = `${Number(dsp.config.threshold).toFixed(2)} m/s²`;
    sliderCrest.value = dsp.config.min_crest;
    valCrest.textContent = `${Number(dsp.config.min_crest).toFixed(2)}×`;
    if (typeof dsp.config.min_z_ratio === "number") {
      sliderZRatio.value = dsp.config.min_z_ratio;
      valZRatio.textContent = `${Number(dsp.config.min_z_ratio).toFixed(2)}×`;
    }
  }
}

// Switch between Accelerometer and Gyroscope canvas modes
function setViewMode(mode) {
  viewMode = mode;
  modeAccel.classList.toggle("active", mode === "accel");
  modeGyro.classList.toggle("active", mode === "gyro");
  chartTitle.textContent =
    mode === "accel"
      ? "3-Axis Accelerometer Seismograph (High-Pass Filtered)"
      : "3-Axis Gyroscope Seismograph (rad/s)";
}

modeAccel.addEventListener("click", () => setViewMode("accel"));
modeGyro.addEventListener("click", () => setViewMode("gyro"));

btnPause.addEventListener("click", () => {
  isPaused = !isPaused;
  btnPause.textContent = isPaused ? "Resume" : "Pause";
});

btnClear.addEventListener("click", () => {
  accelX.fill(0);
  accelY.fill(0);
  accelZ.fill(0);
  gyroX.fill(0);
  gyroY.fill(0);
  gyroZ.fill(0);
});

btnClearLog.addEventListener("click", () => {
  eventLog.innerHTML = `<div class="event-empty">Log cleared. Knock on your desk to inspect a fresh FFT + Audio fingerprint!</div>`;
});

// ---------------- Lesson 5: 60-Second "Train This Desk" ML UI ----------------
async function mlPost(path, payload = {}) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (data.ml) renderMlState(data.ml);
  return data;
}

function renderMlState(ml) {
  if (!ml) return;
  currentMlState = ml;

  // Header status badges
  if (ml.is_trained) {
    mlStatusBadge.textContent = `Trained (${ml.model_type.toUpperCase()} • ${ml.classes.length} classes)`;
    mlStatusBadge.classList.add("badge-ok");
    if (typeof ml.cv_accuracy === "number") {
      mlAccBadge.classList.remove("hidden");
      mlAccBadge.textContent = `CV Acc: ${(ml.cv_accuracy * 100).toFixed(0)}% (${ml.train_time_ms} ms)`;
    }
    deskHint.textContent = `Model active for [${ml.classes.map(prettyLabel).join(", ")}]. Tap anywhere on your desk!`;
  } else {
    mlStatusBadge.textContent = `Collecting Samples (${ml.total_samples} total)`;
    mlStatusBadge.classList.remove("badge-ok");
    mlAccBadge.classList.add("hidden");
    predictionPill.textContent = "Waiting for trained model…";
    predictionPill.classList.remove("confident");
    probBars.classList.add("hidden");
  }

  // Recording banner
  if (ml.recording_label) {
    const cnt = ml.counts[ml.recording_label] || 0;
    recordingBanner.classList.remove("hidden");
    recordingText.textContent = `RECORDING "${prettyLabel(ml.recording_label)}" — tap your desk now! (${cnt} / ${TARGET_SAMPLES} samples)`;
  } else {
    recordingBanner.classList.add("hidden");
  }

  // Render class recording cards
  classGrid.innerHTML = "";
  for (const [label, count] of Object.entries(ml.counts || {})) {
    const isRec = ml.recording_label === label;
    const isReady = count >= (ml.min_samples_per_class || 3);
    const pct = Math.min(100, (count / TARGET_SAMPLES) * 100);

    const isNoiseCard = /noise|typing|ignore|mouse/i.test(label);
    const subText = LABEL_SUB[label] || "Custom desk event";

    const card = document.createElement("div");
    card.className = `class-card ${isNoiseCard ? "noise-card" : ""} ${isRec ? "recording" : ""} ${isReady ? "ready" : ""}`;
    card.innerHTML = `
      <div class="class-card-top">
        <span class="class-name" title="${label}">${prettyLabel(label)}</span>
        <span class="class-count">${count}/${TARGET_SAMPLES}</span>
      </div>
      <div class="class-sub">${subText}</div>
      <div class="class-progress-track">
        <div class="class-progress-fill" style="width:${pct.toFixed(0)}%"></div>
      </div>
      <div class="class-actions">
        <button class="btn btn-small btn-rec ${isRec ? "btn-danger" : ""}" data-rec="${label}">
          ${isRec ? "Stop" : "Record"}
        </button>
        <button class="btn btn-small btn-ghost" title="Undo last sample" data-undo="${label}" ${count === 0 ? "disabled" : ""}>↩</button>
        <button class="btn btn-small btn-ghost" title="Clear class" data-clear="${label}" ${count === 0 ? "disabled" : ""}>✕</button>
      </div>
    `;
    classGrid.appendChild(card);
  }

  // Wire card buttons
  classGrid.querySelectorAll("[data-rec]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const lbl = btn.getAttribute("data-rec");
      if (currentMlState?.recording_label === lbl) {
        mlPost("/api/ml/record/stop");
      } else {
        mlPost("/api/ml/record/start", { label: lbl });
      }
    });
  });

  classGrid.querySelectorAll("[data-undo]").forEach((btn) => {
    btn.addEventListener("click", () => mlPost("/api/ml/sample/undo", { label: btn.getAttribute("data-undo") }));
  });

  classGrid.querySelectorAll("[data-clear]").forEach((btn) => {
    btn.addEventListener("click", () => mlPost("/api/ml/sample/clear", { label: btn.getAttribute("data-clear") }));
  });

  btnTrainDesk.disabled = !ml.can_train;
  if (ml.model_type) {
    selectModelType.value = ml.model_type;
  }
  if (Array.isArray(ml.double_knock_labels)) {
    dkCheckboxes.forEach((cb) => {
      if (cb) cb.checked = ml.double_knock_labels.includes(cb.value);
    });
  }

  // Top learned features strip
  if (ml.top_features && ml.top_features.length) {
    topFeaturesBar.classList.remove("hidden");
    topFeaturesPills.innerHTML = ml.top_features
      .map((tf) => `<span class="tf-pill">${tf.name} (${Math.round(tf.weight * 100)}%)</span>`)
      .join("");
  } else {
    topFeaturesBar.classList.add("hidden");
  }
}

function renderPrediction(pred) {
  if (!pred) return;
  const pct = Math.round((pred.confidence || 0) * 100);
  predictionPill.classList.remove("confident", "armed");

  if (pred.ood_rejected) {
    predictionPill.textContent = `Ignored • Unknown Desk Movement`;
    predictionPill.classList.add("armed");
  } else if (pred.ignored) {
    predictionPill.textContent = `Ignored (${prettyLabel(pred.label)} ${pct}%)`;
    predictionPill.classList.add("armed");
  } else if (pred.gesture_state === "armed") {
    predictionPill.textContent = `${prettyLabel(pred.label).toUpperCase()} (1/2) — Knock again…`;
    predictionPill.classList.add("armed");
  } else if (pred.triggered) {
    const tag = pred.combo_count >= 2 ? " 2×" : "";
    predictionPill.textContent = `${prettyLabel(pred.label).toUpperCase()}${tag} • ${pct}%`;
    predictionPill.classList.add("confident");
  } else {
    predictionPill.textContent = `Uncertain (${prettyLabel(pred.raw_label)} ${pct}%)`;
  }

  const entries = Object.entries(pred.probabilities || {});
  if (entries.length) {
    probBars.classList.remove("hidden");
    probBars.innerHTML = entries
      .map(([lbl, p], idx) => {
        const w = Math.round(p * 100);
        const win = idx === 0 && pred.confident ? "winner" : "";
        return `
          <div class="prob-item ${win}">
            <div class="prob-row">
              <span>${prettyLabel(lbl)}</span>
              <span>${w}%</span>
            </div>
            <div class="prob-track">
              <div class="prob-fill" style="width:${w}%"></div>
            </div>
          </div>
        `;
      })
      .join("");
  }
}

btnStopRecord.addEventListener("click", () => mlPost("/api/ml/record/stop"));

btnAddClass.addEventListener("click", async () => {
  const val = inputCustomLabel.value.trim();
  if (!val) return;
  await mlPost("/api/ml/record/start", { label: val });
  inputCustomLabel.value = "";
});

inputCustomLabel.addEventListener("keydown", (e) => {
  if (e.key === "Enter") btnAddClass.click();
});

btnTrainDesk.addEventListener("click", async () => {
  btnTrainDesk.disabled = true;
  btnTrainDesk.textContent = "Training…";
  try {
    const res = await mlPost("/api/ml/train", { model_type: selectModelType.value });
    if (!res.ok && res.error) alert(res.error);
  } finally {
    btnTrainDesk.textContent = "Train This Desk";
    if (currentMlState) btnTrainDesk.disabled = !currentMlState.can_train;
  }
});

btnResetMl.addEventListener("click", () => {
  if (confirm("Clear all recorded desk samples and reset the trained model?")) {
    mlPost("/api/ml/sample/clear", { all: true });
  }
});

dkCheckboxes.forEach((cb) => {
  if (!cb) return;
  cb.addEventListener("change", () => {
    const selected = dkCheckboxes.filter((el) => el && el.checked).map((el) => el.value);
    mlPost("/api/ml/gestures", { double_knock_labels: selected });
  });
});

// ---------------- Windows PC Automation (PyAutoGUI) UI ----------------
async function actionsPost(path, payload = {}) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (data.actions) renderActionsState(data.actions);
  return data;
}

function renderActionsState(actions) {
  if (!actions) return;
  currentActionsState = actions;

  if (actions.armed) {
    btnArmActions.textContent = "PC Actions: ARMED (Live)";
    btnArmActions.classList.add("armed");
  } else {
    btnArmActions.textContent = "PC Actions: DISARMED";
    btnArmActions.classList.remove("armed");
  }

  if (actions.last_action && actions.last_action.fired) {
    lastActionBadge.textContent = `Last Fired: ${actions.last_action.action_label}`;
    lastActionBadge.classList.add("badge-ok");
  } else {
    lastActionBadge.textContent = `Fired: ${actions.fired_count || 0}`;
    lastActionBadge.classList.remove("badge-ok");
  }

  // Show action mapping row for every non-noise class
  const mlLabels = Object.keys(currentMlState?.counts || { left: 0, center: 0, right: 0, mug: 0, keys: 0 });
  const actionableLabels = mlLabels.filter((lbl) => !/noise|typing|ignore|mouse/i.test(lbl));
  const catalog = actions.catalog || [];
  const mappings = actions.mappings || {};

  actionsGrid.innerHTML = "";
  for (const lbl of actionableLabels) {
    const chosen = mappings[lbl] || "none";
    const optionsHtml = catalog
      .map((item) => `<option value="${item.id}" ${item.id === chosen ? "selected" : ""}>${item.label}</option>`)
      .join("");

    const row = document.createElement("div");
    row.className = "action-row";
    row.innerHTML = `
      <span class="action-row-label">${prettyLabel(lbl)}</span>
      <div class="action-row-controls">
        <select class="select-input" data-action-label="${lbl}">${optionsHtml}</select>
        <button class="btn btn-small" data-test-label="${lbl}">Test</button>
      </div>
    `;
    actionsGrid.appendChild(row);
  }

  actionsGrid.querySelectorAll("[data-action-label]").forEach((sel) => {
    sel.addEventListener("change", () => {
      const lbl = sel.getAttribute("data-action-label");
      actionsPost("/api/actions/config", { mappings: { [lbl]: sel.value } });
    });
  });

  actionsGrid.querySelectorAll("[data-test-label]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const lbl = btn.getAttribute("data-test-label");
      const sel = actionsGrid.querySelector(`[data-action-label="${lbl}"]`);
      if (sel && sel.value !== "none") {
        actionsPost("/api/actions/test", { action_id: sel.value });
      }
    });
  });
}

btnArmActions.addEventListener("click", () => {
  const nextArmed = !(currentActionsState?.armed);
  actionsPost("/api/actions/config", { armed: nextArmed });
});

// Trigger desk ripple on a verified desk impact
function triggerDeskRipple(zone) {
  pulseDot.classList.add("spike");
  phoneOutline.classList.add("vibrate");
  setTimeout(() => {
    pulseDot.classList.remove("spike");
    phoneOutline.classList.remove("vibrate");
  }, 180);

  deskRipple.classList.remove("animate");
  void deskRipple.offsetWidth;
  deskRipple.classList.add("animate");

  const targetZone = zoneEls[zone] || zoneEls.center;
  targetZone.classList.add("active");
  setTimeout(() => targetZone.classList.remove("active"), 380);
}

// Draw the frozen 250 ms time-domain waveform
function drawSnapshot(event) {
  const width = snapshotCanvas.clientWidth;
  const height = snapshotCanvas.clientHeight;
  const midY = height / 2;

  snapCtx.fillStyle = "#070b13";
  snapCtx.fillRect(0, 0, width, height);

  snapCtx.strokeStyle = "#1f2e47";
  snapCtx.lineWidth = 1;
  snapCtx.beginPath();
  snapCtx.moveTo(0, midY);
  snapCtx.lineTo(width, midY);
  snapCtx.stroke();

  if (!event || !event.waveform || !event.waveform.dz.length) {
    snapCtx.fillStyle = "#5c7091";
    snapCtx.font = "12px Segoe UI, sans-serif";
    snapCtx.textAlign = "center";
    snapCtx.fillText("Waiting for a 250 ms capture…", width / 2, midY - 4);
    snapCtx.textAlign = "left";
    return;
  }

  const { dx, dy, dz } = event.waveform;
  const n = dz.length;

  let maxVal = 2.0;
  for (let i = 0; i < n; i++) {
    maxVal = Math.max(maxVal, Math.abs(dx[i]), Math.abs(dy[i]), Math.abs(dz[i]));
  }
  const yRange = maxVal * 1.15;
  const scaleY = (height * 0.44) / yRange;

  const trigIdx = Math.min(Math.max(event.trigger_index || 0, 0), Math.max(n - 1, 1));
  const trigX = (trigIdx / Math.max(n - 1, 1)) * width;
  snapCtx.save();
  snapCtx.setLineDash([4, 4]);
  snapCtx.strokeStyle = event.accepted ? "rgba(52, 211, 153, 0.65)" : "rgba(251, 191, 36, 0.65)";
  snapCtx.beginPath();
  snapCtx.moveTo(trigX, 0);
  snapCtx.lineTo(trigX, height);
  snapCtx.stroke();
  snapCtx.restore();

  function plotSeries(arr, color, lw) {
    snapCtx.beginPath();
    snapCtx.strokeStyle = color;
    snapCtx.lineWidth = lw;
    for (let i = 0; i < n; i++) {
      const x = (i / Math.max(n - 1, 1)) * width;
      const y = midY - arr[i] * scaleY;
      if (i === 0) snapCtx.moveTo(x, y);
      else snapCtx.lineTo(x, y);
    }
    snapCtx.stroke();
  }

  plotSeries(dx, "#38bdf8", 1.5);
  plotSeries(dy, "#fbbf24", 1.5);
  plotSeries(dz, "#34d399", 2.2);

  snapCtx.fillStyle = "#647a9c";
  snapCtx.font = "10px Consolas, monospace";
  snapCtx.fillText(`±${yRange.toFixed(1)} m/s²`, 6, 14);
  snapCtx.fillText("TRIG", Math.min(trigX + 4, width - 34), 14);
}

// Draw the SciPy Vibration FFT Spectrum bar chart (0 – 50 Hz)
function drawFftSpectrum(event) {
  const width = fftCanvas.clientWidth;
  const height = fftCanvas.clientHeight;

  fftCtx.fillStyle = "#070b13";
  fftCtx.fillRect(0, 0, width, height);

  const spec = event?.fingerprint?.spectrum;
  if (!spec || !spec.freqs_hz || !spec.freqs_hz.length) {
    fftCtx.fillStyle = "#5c7091";
    fftCtx.font = "12px Segoe UI, sans-serif";
    fftCtx.textAlign = "center";
    fftCtx.fillText("FFT spectrum appears on impact…", width / 2, height / 2);
    fftCtx.textAlign = "left";
    return;
  }

  const freqs = spec.freqs_hz;
  const mags = spec.magnitudes;
  const n = freqs.length;
  const padL = 8;
  const padR = 8;
  const padB = 20;
  const padT = 16;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  // Baseline axis
  fftCtx.strokeStyle = "#1f2e47";
  fftCtx.beginPath();
  fftCtx.moveTo(padL, height - padB);
  fftCtx.lineTo(width - padR, height - padB);
  fftCtx.stroke();

  const barW = Math.max(2, plotW / n - 2);
  for (let i = 0; i < n; i++) {
    const f = freqs[i];
    const m = mags[i];
    const x = padL + (i / n) * plotW + 1;
    const barH = m * plotH;
    const y = height - padB - barH;

    // Color by frequency band: Low (thud) = Blue, Mid (knuckle) = Green, High (tap) = Purple
    if (f < 15) fftCtx.fillStyle = "#38bdf8";
    else if (f < 30) fftCtx.fillStyle = "#34d399";
    else fftCtx.fillStyle = "#c084fc";

    fftCtx.fillRect(x, y, barW, barH);
  }

  // Frequency axis labels
  fftCtx.fillStyle = "#647a9c";
  fftCtx.font = "10px Consolas, monospace";
  const maxHz = freqs[n - 1] || 50;
  fftCtx.fillText("0 Hz", padL, height - 6);
  fftCtx.fillText(`${Math.round(maxHz / 2)} Hz`, width / 2 - 14, height - 6);
  fftCtx.fillText(`${Math.round(maxHz)} Hz`, width - 38, height - 6);

  // Legend
  fftCtx.fillStyle = "#38bdf8";
  fftCtx.fillText("Low", padL, 12);
  fftCtx.fillStyle = "#34d399";
  fftCtx.fillText("Mid", padL + 30, 12);
  fftCtx.fillStyle = "#c084fc";
  fftCtx.fillText("High", padL + 58, 12);
}

// Handle a completed 250 ms DSP impact_event with FFT + Audio Fingerprint
function handleImpactEvent(ev, isReplay = false) {
  lastSnapshot = ev;
  drawSnapshot(ev);
  drawFftSpectrum(ev);

  const m = ev.metrics;
  const fp = ev.fingerprint;
  const f = fp?.features;

  if (ev.counts) {
    countAccepted.textContent = ev.counts.accepted;
    countRejected.textContent = ev.counts.rejected;
    metricNoiseFloor.textContent = ev.counts.noise_floor.toFixed(3);
  }

  snapshotTitle.textContent = ev.accepted
    ? `#${ev.id} VALID (${m.peak_mag.toFixed(1)} m/s²)`
    : `#${ev.id} REJECTED`;
  snapshotMeta.textContent = `${m.duration_ms.toFixed(0)} ms • ${m.sample_count} pts`;

  if (f) {
    fftMeta.textContent = `fs ≈ ${fp.sample_rate_est_hz} Hz`;
    fpDomFreq.textContent = `${f.dominant_freq_hz.toFixed(1)} Hz`;
    fpCentroid.textContent = `${f.spectral_centroid_hz.toFixed(1)} Hz`;
    fpDecay.textContent = `${f.decay_ratio.toFixed(1)}×`;
    const sx = f.initial_sign_x >= 0 ? "+X" : "-X";
    const sz = f.initial_sign_z >= 0 ? "+Z" : "-Z";
    fpPolarity.textContent = `${sx} / ${sz}`;

    if (fp.audio_active) {
      fpAudioFreq.textContent = `${Math.round(f.audio_centroid_hz)} Hz`;
      const l = Math.round(f.audio_low_ratio * 100);
      const mid = Math.round(f.audio_mid_ratio * 100);
      const h = Math.round(f.audio_high_ratio * 100);
      fpAudioBands.textContent = `${l}/${mid}/${h}%`;
    } else {
      fpAudioFreq.textContent = "Mic Off";
      fpAudioBands.textContent = "—";
    }
  }

  metricEvent.classList.remove("valid", "rejected");
  const pred = ev.prediction;
  const rec = ev.recorded;

  if (ev.accepted) {
    if (rec) {
      metricEvent.textContent = `SAVED → ${prettyLabel(rec.label)} (#${rec.count})`;
      metricEvent.classList.add("valid");
      if (!isReplay) triggerDeskRipple(rec.label.includes("left") ? "left" : rec.label.includes("right") ? "right" : "center");
    } else if (pred) {
      const pct = Math.round(pred.confidence * 100);
      if (pred.ood_rejected) {
        metricEvent.textContent = "Ignored (Unknown Move)";
        metricEvent.classList.add("rejected");
        renderPrediction(pred);
      } else if (pred.ignored) {
        metricEvent.textContent = `Ignored (${prettyLabel(pred.label)})`;
        metricEvent.classList.add("rejected");
        renderPrediction(pred);
      } else if (pred.gesture_state === "armed") {
        metricEvent.textContent = `${prettyLabel(pred.label)} 1/2 (Armed)`;
        metricEvent.classList.add("rejected");
        renderPrediction(pred);
      } else if (pred.triggered) {
        const tag = pred.combo_count >= 2 ? " 2×" : "";
        metricEvent.textContent = `${prettyLabel(pred.label)}${tag} (${pct}%)`;
        metricEvent.classList.add("valid");
        renderPrediction(pred);
        if (!isReplay) triggerDeskRipple(pred.zone);
      } else {
        metricEvent.textContent = `Uncertain (${pct}%)`;
        metricEvent.classList.add("rejected");
        renderPrediction(pred);
      }
    } else {
      metricEvent.textContent = f
        ? `VALID • ${f.dominant_freq_hz.toFixed(0)} Hz`
        : `VALID (${m.peak_mag.toFixed(1)} m/s²)`;
      metricEvent.classList.add("valid");
      if (!isReplay) triggerDeskRipple("center");
    }
  } else {
    metricEvent.textContent = "Filtered Noise";
    metricEvent.classList.add("rejected");
  }

  const emptyEl = eventLog.querySelector(".event-empty");
  if (emptyEl) emptyEl.remove();

  const audioNote = fp?.audio_active ? ` | Mic: ${Math.round(f.audio_centroid_hz)} Hz` : "";
  const freqNote = f ? `FFT: ${f.dominant_freq_hz.toFixed(1)} Hz (ctr ${f.spectral_centroid_hz.toFixed(1)})` : "";
  const actNote = ev.action && ev.action.fired ? ` | PC ACTION: ${ev.action.action_label}` : "";
  let badgeText = ev.accepted ? "VALID IMPACT" : "REJECTED";
  if (rec) badgeText = `RECORDED → ${prettyLabel(rec.label).toUpperCase()} #${rec.count}`;
  else if (pred && pred.ood_rejected) badgeText = `IGNORED • UNKNOWN MOVEMENT (d=${pred.ood_distance})`;
  else if (pred && pred.ignored) badgeText = `IGNORED • ${prettyLabel(pred.label).toUpperCase()} (${Math.round(pred.confidence * 100)}%)`;
  else if (pred && pred.gesture_state === "armed") badgeText = `${prettyLabel(pred.label).toUpperCase()} 1/2 (WAIT 2ND KNOCK)`;
  else if (pred && pred.triggered) badgeText = `${prettyLabel(pred.label).toUpperCase()}${pred.combo_count >= 2 ? " 2×" : ""} • ${Math.round(pred.confidence * 100)}%`;

  const isLogRejected = !ev.accepted || (pred && (pred.ignored || pred.ood_rejected));
  const item = document.createElement("div");
  item.className = `event-item ${isLogRejected ? "rejected" : "valid"}`;
  item.innerHTML = `
    <div class="event-top">
      <span class="event-tag">${badgeText}</span>
      <span class="snapshot-meta">#${ev.id} • ${m.duration_ms.toFixed(0)} ms</span>
    </div>
    <div class="event-reason">${ev.reason}</div>
    <div class="event-metrics">
      Peak: ${m.peak_mag.toFixed(2)} | Crest: ${m.crest_factor.toFixed(2)}× | Z: ${m.z_dominance.toFixed(2)} | Gyro: ${m.gyro_peak.toFixed(2)}
    </div>
    <div class="event-metrics">${freqNote}${audioNote}${actNote}</div>
  `;
  eventLog.prepend(item);
  while (eventLog.children.length > 8) {
    eventLog.lastElementChild.remove();
  }
}

// Push a live sensor frame into the rolling seismograph buffers
function pushSample(frame) {
  const dx = typeof frame.dx === "number" ? frame.dx : frame.ax;
  const dy = typeof frame.dy === "number" ? frame.dy : frame.ay;
  const dz = typeof frame.dz === "number" ? frame.dz : frame.az - 9.81;
  const mag = Math.sqrt(dx * dx + dy * dy + dz * dz);

  const gx = frame.gx || 0;
  const gy = frame.gy || 0;
  const gz = frame.gz || 0;
  const gyroMag = Math.sqrt(gx * gx + gy * gy + gz * gz);

  if (!isPaused) {
    accelX[writeIndex] = dx;
    accelY[writeIndex] = dy;
    accelZ[writeIndex] = dz;

    gyroX[writeIndex] = gx;
    gyroY[writeIndex] = gy;
    gyroZ[writeIndex] = gz;

    writeIndex = (writeIndex + 1) % BUFFER_SIZE;
  }

  metricHz.textContent = Math.round(frame.hz || 0);
  metricDeltaZ.textContent = (dz >= 0 ? "+" : "") + dz.toFixed(2);
  metricGyro.textContent = gyroMag.toFixed(3);
  if (typeof frame.noise_floor === "number") {
    metricNoiseFloor.textContent = frame.noise_floor.toFixed(3);
  }

  const energyPct = Math.min(100, (mag / 10) * 100);
  energyFill.style.width = `${energyPct.toFixed(1)}%`;
  energyReadout.textContent = `${mag.toFixed(2)} m/s²`;
}

function updateStatus(msg) {
  if (msg.sensor_connected) {
    sensorPill.classList.add("online");
    sensorPill.classList.remove("offline");
    sensorStatusText.textContent = `Sensor: ${msg.sensor_source || "Connected"}`;
  } else {
    sensorPill.classList.remove("online");
    sensorStatusText.textContent = "No Sensor Connected";
    metricHz.textContent = "0";
  }

  if (msg.audio_active) {
    audioPill.classList.add("online");
    audioPill.classList.remove("offline");
    audioStatusText.textContent = `Mic: ${msg.audio_source || "Live"}`;
  } else {
    audioPill.classList.remove("online");
    audioStatusText.textContent = "Mic: Off";
  }

  syncDspUI(msg.dsp);
  renderMlState(msg.ml);
  renderActionsState(msg.actions);
}

// WebSocket connection with automatic reconnect
function connectDashboard() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const wsUrl = `${proto}://${location.host}/ws/dashboard`;
  const ws = new WebSocket(wsUrl);

  ws.addEventListener("open", () => {
    serverPill.classList.add("online");
    serverPill.classList.remove("offline");
    serverStatusText.textContent = "Server Connected";
  });

  ws.addEventListener("message", (event) => {
    const msg = JSON.parse(event.data);
    if (msg.type === "sensor_frame") {
      pushSample(msg);
    } else if (msg.type === "impact_event") {
      handleImpactEvent(msg, false);
    } else if (msg.type === "recent_events" && Array.isArray(msg.events)) {
      eventLog.innerHTML = "";
      for (const ev of msg.events) {
        handleImpactEvent(ev, true);
      }
    } else if (msg.type === "status") {
      updateStatus(msg);
    }
  });

  ws.addEventListener("close", () => {
    serverPill.classList.remove("online");
    serverPill.classList.add("offline");
    serverStatusText.textContent = "Reconnecting…";
    updateStatus({ sensor_connected: false, audio_active: false });
    setTimeout(connectDashboard, 1500);
  });
}

function drawTrace(buffer, color, width, height, yRange) {
  ctx.beginPath();
  ctx.strokeStyle = color;
  ctx.lineWidth = 2;

  const midY = height / 2;
  const scaleY = (height * 0.44) / yRange;

  for (let i = 0; i < BUFFER_SIZE; i++) {
    const idx = (writeIndex + i) % BUFFER_SIZE;
    const x = (i / (BUFFER_SIZE - 1)) * width;
    const y = midY - buffer[idx] * scaleY;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.stroke();
}

function renderLoop() {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  const midY = height / 2;

  ctx.fillStyle = "#070b13";
  ctx.fillRect(0, 0, width, height);

  ctx.strokeStyle = "#141f31";
  ctx.lineWidth = 1;
  for (let i = 1; i < 6; i++) {
    const y = (height / 6) * i;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
    ctx.stroke();
  }
  for (let i = 1; i < 10; i++) {
    const x = (width / 10) * i;
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, height);
    ctx.stroke();
  }

  ctx.strokeStyle = "#263754";
  ctx.beginPath();
  ctx.moveTo(0, midY);
  ctx.lineTo(width, midY);
  ctx.stroke();

  const isAccel = viewMode === "accel";
  const yRange = isAccel ? 8.0 : 2.0;
  const unit = isAccel ? "m/s²" : "rad/s";

  ctx.fillStyle = "#647a9c";
  ctx.font = "11px Consolas, monospace";
  ctx.fillText(`+${yRange.toFixed(1)} ${unit}`, 10, 18);
  ctx.fillText("0.0", 10, midY - 5);
  ctx.fillText(`-${yRange.toFixed(1)} ${unit}`, 10, height - 10);

  const bx = isAccel ? accelX : gyroX;
  const by = isAccel ? accelY : gyroY;
  const bz = isAccel ? accelZ : gyroZ;

  if (toggleX.checked) drawTrace(bx, "#38bdf8", width, height, yRange);
  if (toggleY.checked) drawTrace(by, "#fbbf24", width, height, yRange);
  if (toggleZ.checked) drawTrace(bz, "#34d399", width, height, yRange);

  requestAnimationFrame(renderLoop);
}

connectDashboard();
requestAnimationFrame(renderLoop);
