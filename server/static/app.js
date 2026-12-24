/*
 * Seismic Desk Pro v2.0 — Market-Ready Smart Surface Console
 * ===========================================================
 *  - Tabbed Pro Workspace (Live Desk | Actions & Combos | 60s Calibration | Signal Lab | Setup)
 *  - Multi-Tap Combo Matrix (1x Single, 2x Double, 3x Triple per zone/object)
 *  - One-Click Action Profiles + Custom Hotkey / URL Macro Builder
 *  - Multi-Desk Profile Switching (Home Desk, Office Glass, etc.)
 *  - Synthesized Web Audio Tactile Chime + Floating Toast Notifications
 */

const BUFFER_SIZE = 300;
const TARGET_SAMPLES = 10;

const accelX = new Float32Array(BUFFER_SIZE);
const accelY = new Float32Array(BUFFER_SIZE);
const accelZ = new Float32Array(BUFFER_SIZE);
const gyroX = new Float32Array(BUFFER_SIZE);
const gyroY = new Float32Array(BUFFER_SIZE);
const gyroZ = new Float32Array(BUFFER_SIZE);

let writeIndex = 0;
let isPaused = false;
let viewMode = "accel";
let lastSnapshot = null;
let detectedLanIp = "127.0.0.1";
let soundChimeEnabled = true;

let currentMlState = null;
let currentActionsState = null;

const LABEL_DISPLAY = {
  left: "Left Tap",
  center: "Center Knock",
  right: "Right Tap",
  noise: "Noise / Ignore",
  mug: "Coffee Mug",
  keys: "Keys / Nail",
};

const LABEL_SUB = {
  left: "Tap left side of desk",
  center: "Knock near center",
  right: "Tap right side of desk",
  noise: "Mouse, keyboard & wrist bumps",
  mug: "Set down a cup or mug",
  keys: "Drop keys or fingernail tap",
};

function prettyLabel(lbl) {
  if (!lbl) return "—";
  if (LABEL_DISPLAY[lbl]) return LABEL_DISPLAY[lbl];
  return lbl.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

// ---------------- DOM References ----------------
const navItems = document.querySelectorAll(".nav-item");
const tabViews = document.querySelectorAll(".tab-view");
const pageTitle = document.getElementById("pageTitle");
const TAB_TITLES = {
  live: "Live Desk",
  actions: "Actions & Multi-Tap Combos",
  calibrate: "Desk Setup",
  lab: "Signal Lab (DSP & FFT)",
  setup: "Phone & Desktop Setup",
};

const pulseDot = document.getElementById("pulseDot");
const serverDot = document.getElementById("serverDot");
const serverStatusText = document.getElementById("serverStatusText");
const sensorDot = document.getElementById("sensorDot");
const sensorStatusText = document.getElementById("sensorStatusText");
const audioDot = document.getElementById("audioDot");
const audioStatusText = document.getElementById("audioStatusText");
const sidebarHz = document.getElementById("sidebarHz");
const sidebarDeskName = document.getElementById("sidebarDeskName");

const chipDeskStatus = document.getElementById("chipDeskStatus");
const chipProfileName = document.getElementById("chipProfileName");
const btnQuickTare = document.getElementById("btnQuickTare");
const btnArmActions = document.getElementById("btnArmActions");
const armBtnText = document.getElementById("armBtnText");
const btnMicFusion = document.getElementById("btnMicFusion");
const btnSoundChime = document.getElementById("btnSoundChime");
const btnDevMode = document.getElementById("btnDevMode");
const detectedPlatformEl = document.getElementById("detectedPlatform");

// Guided Wizard DOM
const btnStartWizard = document.getElementById("btnStartWizard");
const wizardActiveBox = document.getElementById("wizardActiveBox");
const wizardStepBadge = document.getElementById("wizardStepBadge");
const wizardStepCount = document.getElementById("wizardStepCount");
const wizardPrompt = document.getElementById("wizardPrompt");
const wizardProgressFill = document.getElementById("wizardProgressFill");
const btnWizardSkip = document.getElementById("btnWizardSkip");
const btnWizardFinish = document.getElementById("btnWizardFinish");
const btnWizardCancel = document.getElementById("btnWizardCancel");

let devModeEnabled = false;
const WIZARD_STEPS = [
  { label: "left", target: 8, prompt: "Tap the LEFT side of your desk 8 times" },
  { label: "center", target: 8, prompt: "Knock the CENTER of your desk 8 times" },
  { label: "right", target: 8, prompt: "Tap the RIGHT side of your desk 8 times" },
  { label: "noise", target: 8, prompt: "Move your mouse, type, & rest wrists (~8 bumps to ignore)" },
];
let wizardStepIdx = -1;
let wizardBaseCount = 0;

const metricHz = document.getElementById("metricHz");
const kpiAccuracy = document.getElementById("kpiAccuracy");
const kpiFired = document.getElementById("kpiFired");
const metricEvent = document.getElementById("metricEvent");

const deskHint = document.getElementById("deskHint");
const predictionPill = document.getElementById("predictionPill");
const quickProfilePills = document.getElementById("quickProfilePills");
const probBars = document.getElementById("probBars");
const phoneOutline = document.getElementById("phoneOutline");
const deskRipple = document.getElementById("deskRipple");
const zoneEls = {
  left: document.getElementById("zoneLeft"),
  center: document.getElementById("zoneCenter"),
  right: document.getElementById("zoneRight"),
};
const zoneBindingsEls = {
  left: document.getElementById("zoneLeftBindings"),
  center: document.getElementById("zoneCenterBindings"),
  right: document.getElementById("zoneRightBindings"),
};
const liveMiniEnergy = document.getElementById("liveMiniEnergy");
const liveActionHistory = document.getElementById("liveActionHistory");

// Actions & Combos DOM
const sliderComboWindow = document.getElementById("sliderComboWindow");
const valComboWindow = document.getElementById("valComboWindow");
const profileCardsGrid = document.getElementById("profileCardsGrid");
const comboMatrix = document.getElementById("comboMatrix");
const macroName = document.getElementById("macroName");
const macroKind = document.getElementById("macroKind");
const macroValue = document.getElementById("macroValue");
const btnAddMacro = document.getElementById("btnAddMacro");
const customMacroList = document.getElementById("customMacroList");

// Calibration DOM
const inputNewDesk = document.getElementById("inputNewDesk");
const btnCreateDesk = document.getElementById("btnCreateDesk");
const deskProfilePills = document.getElementById("deskProfilePills");
const calDeskTitle = document.getElementById("calDeskTitle");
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

// Signal Lab DOM
const metricDeltaZ = document.getElementById("metricDeltaZ");
const metricNoiseFloor = document.getElementById("metricNoiseFloor");
const metricGyro = document.getElementById("metricGyro");
const countAccepted = document.getElementById("countAccepted");
const countRejected = document.getElementById("countRejected");
const chartTitle = document.getElementById("chartTitle");
const baselineHint = document.getElementById("baselineHint");
const modeAccel = document.getElementById("modeAccel");
const modeGyro = document.getElementById("modeGyro");
const toggleX = document.getElementById("toggleX");
const toggleY = document.getElementById("toggleY");
const toggleZ = document.getElementById("toggleZ");
const btnTare = document.getElementById("btnTare");
const btnPause = document.getElementById("btnPause");
const btnClear = document.getElementById("btnClear");
const energyFill = document.getElementById("energyFill");
const energyReadout = document.getElementById("energyReadout");
const audioFill = document.getElementById("audioFill");
const audioReadout = document.getElementById("audioReadout");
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

// Setup DOM
const lanIpBadge = document.getElementById("lanIpBadge");
const nativeIpDisplay = document.getElementById("nativeIpDisplay");
const udpTargetDisplay = document.getElementById("udpTargetDisplay");
const btnCopyIp = document.getElementById("btnCopyIp");
const toastStack = document.getElementById("toastStack");

// Canvases
const seismoCanvas = document.getElementById("seismoCanvas");
const seismoCtx = seismoCanvas.getContext("2d");
const miniSeismoCanvas = document.getElementById("miniSeismoCanvas");
const miniSeismoCtx = miniSeismoCanvas.getContext("2d");
const snapshotCanvas = document.getElementById("snapshotCanvas");
const snapCtx = snapshotCanvas.getContext("2d");
const fftCanvas = document.getElementById("fftCanvas");
const fftCtx = fftCanvas.getContext("2d");

// ---------------- Tab Navigation ----------------
function switchTab(tabId) {
  navItems.forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === tabId));
  tabViews.forEach((v) => v.classList.toggle("active", v.id === `tab-${tabId}`));
  pageTitle.textContent = TAB_TITLES[tabId] || "Seismic Desk";
  requestAnimationFrame(resizeAllCanvases);
}

navItems.forEach((btn) => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));
document.querySelectorAll("[data-jump]").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.jump));
});

// ---------------- Toasts & Tactile Audio Chime ----------------
function showToast(title, sub = "", isWarn = false) {
  const el = document.createElement("div");
  el.className = `toast ${isWarn ? "warn" : ""}`;
  el.innerHTML = `<div class="toast-title">${title}</div>${sub ? `<div class="toast-sub">${sub}</div>` : ""}`;
  toastStack.appendChild(el);
  setTimeout(() => el.remove(), 3000);
}

let chimeCtx = null;
function playChime(tapCount = 1) {
  if (!soundChimeEnabled) return;
  try {
    if (!chimeCtx) chimeCtx = new (window.AudioContext || window.webkitAudioContext)();
    if (chimeCtx.state === "suspended") chimeCtx.resume();
    const now = chimeCtx.currentTime;
    const freqs = tapCount === 3 ? [523, 659, 784] : tapCount === 2 ? [523, 659] : [587];
    freqs.forEach((hz, idx) => {
      const osc = chimeCtx.createOscillator();
      const gain = chimeCtx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(hz, now + idx * 0.055);
      gain.gain.setValueAtTime(0.08, now + idx * 0.055);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + idx * 0.055 + 0.14);
      osc.connect(gain);
      gain.connect(chimeCtx.destination);
      osc.start(now + idx * 0.055);
      osc.stop(now + idx * 0.055 + 0.15);
    });
  } catch {
    // Ignore audio context autoplay restrictions
  }
}

btnSoundChime.addEventListener("click", () => {
  soundChimeEnabled = !soundChimeEnabled;
  btnSoundChime.textContent = `Sound Chime: ${soundChimeEnabled ? "ON" : "OFF"}`;
  btnSoundChime.classList.toggle("active", soundChimeEnabled);
  if (soundChimeEnabled) playChime(2);
});
btnSoundChime.classList.add("active");

function setDevMode(enabled) {
  devModeEnabled = enabled;
  btnDevMode.textContent = `Lab Mode: ${enabled ? "ON" : "OFF"}`;
  btnDevMode.classList.toggle("active", enabled);
  document.querySelectorAll(".dev-only").forEach((el) => {
    if (el.id === "topFeaturesBar") {
      const hasFeats = currentMlState?.top_features?.length > 0;
      el.classList.toggle("hidden", !enabled || !hasFeats);
    } else {
      el.classList.toggle("hidden", !enabled);
    }
  });
  if (!enabled && document.getElementById("tab-lab").classList.contains("active")) {
    switchTab("live");
  }
}

btnDevMode.addEventListener("click", () => setDevMode(!devModeEnabled));

// ---------------- Guided 60s Desk Setup Wizard ----------------
async function beginWizardStep(idx) {
  if (idx >= WIZARD_STEPS.length) {
    await finishWizard();
    return;
  }
  wizardStepIdx = idx;
  const step = WIZARD_STEPS[idx];
  wizardBaseCount = currentMlState?.counts?.[step.label] || 0;
  wizardActiveBox.classList.remove("hidden");
  btnStartWizard.classList.add("hidden");
  updateWizardUI(0);
  await mlPost("/api/ml/record/start", { label: step.label });
  playChime(2);
}

function updateWizardUI(capturedInStep) {
  if (wizardStepIdx < 0 || wizardStepIdx >= WIZARD_STEPS.length) return;
  const step = WIZARD_STEPS[wizardStepIdx];
  wizardStepBadge.textContent = `Step ${wizardStepIdx + 1} of ${WIZARD_STEPS.length}`;
  wizardStepCount.textContent = `${capturedInStep} / ${step.target} recorded`;
  wizardPrompt.textContent = step.prompt;
  const pct = Math.min(100, (capturedInStep / step.target) * 100);
  wizardProgressFill.style.width = `${pct.toFixed(0)}%`;
}

async function finishWizard() {
  wizardStepIdx = -1;
  wizardActiveBox.classList.add("hidden");
  btnStartWizard.classList.remove("hidden");
  await mlPost("/api/ml/record/stop");
  const res = await mlPost("/api/ml/train", { model_type: selectModelType.value });
  if (res.ok) {
    const acc = Math.round((res.ml.cv_accuracy || 0) * 100);
    playChime(3);
    showToast("Desk Saved & Activated!", `Accuracy: ${acc}% — ready to use!`);
    switchTab("live");
  } else if (res.error) {
    showToast("Need More Taps", res.error, true);
  }
}

async function cancelWizard() {
  wizardStepIdx = -1;
  wizardActiveBox.classList.add("hidden");
  btnStartWizard.classList.remove("hidden");
  await mlPost("/api/ml/record/stop");
}

btnStartWizard.addEventListener("click", () => beginWizardStep(0));
btnWizardSkip.addEventListener("click", () => beginWizardStep(wizardStepIdx + 1));
btnWizardFinish.addEventListener("click", finishWizard);
btnWizardCancel.addEventListener("click", cancelWizard);

// ---------------- Canvas Sizing ----------------
function resizeCanvasEl(el, context) {
  const rect = el.getBoundingClientRect();
  if (rect.width < 10 || rect.height < 10) return;
  const dpr = window.devicePixelRatio || 1;
  el.width = Math.floor(rect.width * dpr);
  el.height = Math.floor(rect.height * dpr);
  context.setTransform(dpr, 0, 0, dpr, 0, 0);
}

function resizeAllCanvases() {
  resizeCanvasEl(seismoCanvas, seismoCtx);
  resizeCanvasEl(miniSeismoCanvas, miniSeismoCtx);
  resizeCanvasEl(snapshotCanvas, snapCtx);
  resizeCanvasEl(fftCanvas, fftCtx);
  drawSnapshot(lastSnapshot);
  drawFftSpectrum(lastSnapshot);
}
window.addEventListener("resize", resizeAllCanvases);
resizeAllCanvases();

// ---------------- API Helpers ----------------
async function postJson(path, payload = {}) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return res.json();
}

async function loadNetworkInfo() {
  try {
    const res = await fetch("/api/network-info");
    const info = await res.json();
    detectedLanIp = info.lan_ip;
    lanIpBadge.textContent = `Wi-Fi IP: ${info.lan_ip} • UDP ${info.udp_port}`;
    nativeIpDisplay.textContent = info.lan_ip;
    udpTargetDisplay.textContent = `IP: ${info.lan_ip}   |   Port: ${info.udp_port}`;
  } catch {
    lanIpBadge.textContent = "LAN IP unavailable";
  }
}
loadNetworkInfo();

btnCopyIp.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(detectedLanIp);
    btnCopyIp.textContent = "Copied!";
    showToast("Copied Laptop IP", detectedLanIp);
    setTimeout(() => (btnCopyIp.textContent = "Copy IP"), 1400);
  } catch {
    btnCopyIp.textContent = detectedLanIp;
  }
});

async function triggerTare() {
  baselineHint.textContent = "Zeroing baseline… keep desk still for 0.3s";
  try {
    await fetch("/api/dsp/reset", { method: "POST" });
    showToast("Desk Baseline Zeroed", "Gravity & camera-bump tilt recalibrated");
    setTimeout(() => {
      baselineHint.textContent = "EMA high-pass filter continuously removes gravity & camera-bump tilt.";
    }, 600);
  } catch {
    baselineHint.textContent = "Server unreachable";
  }
}
btnTare.addEventListener("click", triggerTare);
btnQuickTare.addEventListener("click", triggerTare);

// ---------------- Optional Laptop Mic Fusion (/ws/audio) ----------------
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
  btnMicFusion.textContent = "Enable Laptop Mic";
  btnMicFusion.classList.remove("active");
  audioFill.style.width = "0%";
  audioReadout.textContent = "Mic Off";
}

async function startMicFusion() {
  try {
    micStream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
    });
  } catch (err) {
    showToast("Microphone Denied", err.message, true);
    return;
  }
  audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  const sourceNode = audioCtx.createMediaStreamSource(micStream);
  const analyser = audioCtx.createAnalyser();
  analyser.fftSize = 1024;
  analyser.smoothingTimeConstant = 0.2;
  sourceNode.connect(analyser);

  const timeBuf = new Float32Array(analyser.fftSize);
  const freqBuf = new Uint8Array(analyser.frequencyBinCount);
  const binHz = audioCtx.sampleRate / analyser.fftSize;

  const proto = location.protocol === "https:" ? "wss" : "ws";
  audioWs = new WebSocket(`${proto}://${location.host}/ws/audio`);
  audioWs.addEventListener("open", () => {
    btnMicFusion.textContent = "Stop Laptop Mic";
    btnMicFusion.classList.add("active");
    audioTimer = setInterval(() => {
      if (!audioWs || audioWs.readyState !== WebSocket.OPEN) return;
      analyser.getFloatTimeDomainData(timeBuf);
      let sumSq = 0;
      for (let i = 0; i < timeBuf.length; i++) sumSq += timeBuf[i] * timeBuf[i];
      const rms = Math.sqrt(sumSq / timeBuf.length);

      analyser.getByteFrequencyData(freqBuf);
      let wSum = 0, tot = 0, lowE = 0, midE = 0, highE = 0;
      for (let i = 1; i < freqBuf.length; i++) {
        const hz = i * binHz;
        const p = (freqBuf[i] / 255) ** 2;
        tot += p;
        wSum += hz * p;
        if (hz < 500) lowE += p;
        else if (hz < 2500) midE += p;
        else highE += p;
      }
      const d = tot + 1e-9;
      const centroid = wSum / d;
      audioFill.style.width = `${Math.min(100, rms * 320).toFixed(1)}%`;
      audioReadout.textContent = `${Math.round(centroid)} Hz`;

      audioWs.send(JSON.stringify({
        rms,
        centroid_hz: centroid,
        low_ratio: lowE / d,
        mid_ratio: midE / d,
        high_ratio: highE / d,
        lr_diff: 0,
        itd_samples: 0,
        source: `laptop-mic (${Math.round(audioCtx.sampleRate / 1000)}kHz)`,
      }));
    }, 45);
  });
  audioWs.addEventListener("close", () => { if (micStream) stopMicFusion(); });
}

btnMicFusion.addEventListener("click", () => (micStream ? stopMicFusion() : startMicFusion()));

// ---------------- DSP Sliders & Controls ----------------
let dspTimer = null;
function pushDspConfig() {
  valThreshold.textContent = `${parseFloat(sliderThreshold.value).toFixed(2)} m/s²`;
  valCrest.textContent = `${parseFloat(sliderCrest.value).toFixed(2)}×`;
  valZRatio.textContent = `${parseFloat(sliderZRatio.value).toFixed(2)}×`;
  clearTimeout(dspTimer);
  dspTimer = setTimeout(() => {
    postJson("/api/dsp/config", {
      threshold: parseFloat(sliderThreshold.value),
      min_crest: parseFloat(sliderCrest.value),
      min_z_ratio: parseFloat(sliderZRatio.value),
    }).catch(() => {});
  }, 120);
}
sliderThreshold.addEventListener("input", pushDspConfig);
sliderCrest.addEventListener("input", pushDspConfig);
sliderZRatio.addEventListener("input", pushDspConfig);

let comboTimer = null;
sliderComboWindow.addEventListener("input", () => {
  valComboWindow.textContent = `${sliderComboWindow.value} ms`;
  clearTimeout(comboTimer);
  comboTimer = setTimeout(() => {
    postJson("/api/gestures/config", { combo_window_ms: parseFloat(sliderComboWindow.value) }).catch(() => {});
  }, 140);
});

modeAccel.addEventListener("click", () => {
  viewMode = "accel";
  modeAccel.classList.add("active");
  modeGyro.classList.remove("active");
  chartTitle.textContent = "3-Axis Accelerometer Seismograph (High-Pass Filtered)";
});
modeGyro.addEventListener("click", () => {
  viewMode = "gyro";
  modeGyro.classList.add("active");
  modeAccel.classList.remove("active");
  chartTitle.textContent = "3-Axis Gyroscope Seismograph (rad/s)";
});
btnPause.addEventListener("click", () => {
  isPaused = !isPaused;
  btnPause.textContent = isPaused ? "Resume" : "Pause";
});
btnClear.addEventListener("click", () => {
  accelX.fill(0); accelY.fill(0); accelZ.fill(0);
  gyroX.fill(0); gyroY.fill(0); gyroZ.fill(0);
});
btnClearLog.addEventListener("click", () => {
  eventLog.innerHTML = `<div class="empty-note">Log cleared. Tap your desk to capture new fingerprints!</div>`;
});

// ---------------- Render Actions, Profiles & Multi-Tap Matrix ----------------
function buildGroupedOptionsHtml(catalog, selectedId) {
  const groups = {};
  for (const item of catalog) {
    const cat = item.category || "Other";
    if (!groups[cat]) groups[cat] = [];
    groups[cat].push(item);
  }
  let html = "";
  for (const [cat, items] of Object.entries(groups)) {
    if (cat === "None") {
      items.forEach((it) => {
        html += `<option value="${it.id}" ${it.id === selectedId ? "selected" : ""}>${it.label}</option>`;
      });
    } else {
      html += `<optgroup label="${cat}">`;
      items.forEach((it) => {
        html += `<option value="${it.id}" ${it.id === selectedId ? "selected" : ""}>${it.label}</option>`;
      });
      html += `</optgroup>`;
    }
  }
  return html;
}

function actionLabelById(id) {
  const cat = currentActionsState?.catalog || [];
  const found = cat.find((c) => c.id === id);
  return found ? found.label : "— No Action —";
}

function renderZoneBindingsSummary(actions) {
  if (!actions) return;
  const mappings = actions.mappings || {};
  ["left", "center", "right"].forEach((zone) => {
    const el = zoneBindingsEls[zone];
    if (!el) return;
    const lines = [];
    [1, 2, 3].forEach((n) => {
      const aid = mappings[`${zone}:${n}`];
      if (aid && aid !== "none") {
        lines.push(`<div class="zb-line"><strong>${n}×</strong> ${actionLabelById(aid)}</div>`);
      }
    });
    el.innerHTML = lines.length ? lines.join("") : `<div class="zb-line">No actions mapped</div>`;
  });
}

function renderActionsState(actions) {
  if (!actions) return;
  currentActionsState = actions;

  // Arm / Disarm button + OS detection
  const plat = actions.platform || "PC";
  if (detectedPlatformEl) detectedPlatformEl.textContent = plat;
  btnArmActions.classList.toggle("armed", !!actions.armed);
  armBtnText.textContent = actions.armed ? `${plat} Actions: ON` : `${plat} Actions: OFF`;
  kpiFired.textContent = actions.fired_count || 0;

  const activeProf = (actions.profiles || []).find((p) => p.id === actions.active_profile);
  chipProfileName.textContent = `Profile: ${activeProf ? activeProf.name : actions.active_profile}`;

  // Quick Profile Pills (Live Desk tab)
  quickProfilePills.innerHTML = (actions.profiles || [])
    .map((p) => `<button class="profile-pill ${p.id === actions.active_profile ? "active" : ""}" data-prof="${p.id}">${p.name}</button>`)
    .join("");
  quickProfilePills.querySelectorAll("[data-prof]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const pid = btn.dataset.prof;
      const res = await postJson("/api/actions/config", { active_profile: pid });
      if (res.actions) renderActionsState(res.actions);
      showToast("Profile Switched", btn.textContent);
    });
  });

  // Full Profile Cards (Actions tab)
  profileCardsGrid.innerHTML = (actions.profiles || [])
    .map((p) => `
      <button class="profile-card ${p.id === actions.active_profile ? "active" : ""}" data-prof-card="${p.id}">
        <h3>${p.name}</h3>
        <p>${p.desc}</p>
      </button>
    `)
    .join("");
  profileCardsGrid.querySelectorAll("[data-prof-card]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const pid = btn.dataset.profCard;
      const res = await postJson("/api/actions/config", { active_profile: pid });
      if (res.actions) renderActionsState(res.actions);
      showToast("Profile Activated", btn.querySelector("h3").textContent);
    });
  });

  // Live Desk Zone Binding previews
  renderZoneBindingsSummary(actions);

  // Recent Actions Fired History
  const hist = actions.history || [];
  if (hist.length) {
    liveActionHistory.innerHTML = hist
      .slice(0, 6)
      .map((item) => {
        const badge = item.source_label === "manual_test"
          ? "TEST"
          : `${prettyLabel(item.source_label).toUpperCase()} ${item.tap_count || 1}×`;
        return `
          <div class="act-hist-row">
            <span class="act-hist-combo">${badge}</span>
            <span>${item.action_label}</span>
          </div>
        `;
      })
      .join("");
  } else {
    liveActionHistory.innerHTML = `<div class="empty-note">Arm PC Actions above and tap your desk to fire Windows shortcuts!</div>`;
  }

  // Multi-Tap 1x / 2x / 3x Matrix
  const mlLabels = Object.keys(currentMlState?.counts || { left: 0, center: 0, right: 0, mug: 0, keys: 0 });
  const actionable = mlLabels.filter((lbl) => !/noise|typing|ignore|mouse/i.test(lbl));
  const catalog = actions.catalog || [];
  const mappings = actions.mappings || {};

  comboMatrix.innerHTML = "";
  for (const lbl of actionable) {
    const isObject = lbl === "mug" || lbl === "keys";
    const card = document.createElement("div");
    card.className = "combo-card";
    const slots = [1, 2, 3].map((n) => {
      const key = `${lbl}:${n}`;
      const chosen = mappings[key] || "none";
      const mappedCls = chosen !== "none" ? "mapped" : "";
      const slotName = n === 1 ? "1× Single Tap" : n === 2 ? "2× Double Tap" : "3× Triple Tap";
      return `
        <div class="combo-slot ${mappedCls}">
          <div class="slot-head">
            <span>${slotName}</span>
            <button class="btn btn-small btn-ghost" data-test-key="${key}">Test</button>
          </div>
          <div class="slot-controls">
            <select class="select-input" data-combo-key="${key}">
              ${buildGroupedOptionsHtml(catalog, chosen)}
            </select>
          </div>
        </div>
      `;
    }).join("");

    card.innerHTML = `
      <div class="combo-card-title">
        <span>${prettyLabel(lbl)}</span>
        <span class="hint">${isObject ? "Usually mapped on 1×" : lbl === "center" ? "Keep 1× = No Action to ignore wrist rests" : "Supports 1×, 2× & 3× combos"}</span>
      </div>
      <div class="combo-slots">${slots}</div>
    `;
    comboMatrix.appendChild(card);
  }

  comboMatrix.querySelectorAll("[data-combo-key]").forEach((sel) => {
    sel.addEventListener("change", async () => {
      const key = sel.dataset.comboKey;
      const res = await postJson("/api/actions/config", { mappings: { [key]: sel.value } });
      if (res.actions) renderActionsState(res.actions);
    });
  });

  comboMatrix.querySelectorAll("[data-test-key]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const key = btn.dataset.testKey;
      const sel = comboMatrix.querySelector(`[data-combo-key="${key}"]`);
      if (sel && sel.value !== "none") {
        const res = await postJson("/api/actions/test", { action_id: sel.value });
        if (res.actions) renderActionsState(res.actions);
        if (res.fired) showToast("Action Tested", res.action_label);
      }
    });
  });

  // Custom Macros list
  const customs = actions.custom_actions || [];
  customMacroList.innerHTML = customs.length
    ? customs.map((m) => `
        <div class="macro-pill">
          <span>${m.label}</span>
          <code>${m.value}</code>
          <button class="desk-del" data-del-macro="${m.id}" title="Delete macro">✕</button>
        </div>
      `).join("")
    : `<span class="hint">No custom macros yet. Add a hotkey or website above!</span>`;

  customMacroList.querySelectorAll("[data-del-macro]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const res = await postJson("/api/actions/custom/delete", { action_id: btn.dataset.delMacro });
      if (res.actions) renderActionsState(res.actions);
    });
  });
}

btnArmActions.addEventListener("click", async () => {
  const next = !(currentActionsState?.armed);
  const res = await postJson("/api/actions/config", { armed: next });
  if (res.actions) renderActionsState(res.actions);
  showToast(next ? "PC Actions ARMED" : "PC Actions Disarmed", next ? "Desk gestures now control Windows!" : "Safe mode active", !next);
});

btnAddMacro.addEventListener("click", async () => {
  const label = macroName.value.trim();
  const kind = macroKind.value;
  const value = macroValue.value.trim();
  if (!label || !value) {
    showToast("Missing Macro Details", "Enter both a name and hotkey/URL.", true);
    return;
  }
  const res = await postJson("/api/actions/custom/add", { label, kind, value });
  if (res.ok && res.actions) {
    macroName.value = "";
    macroValue.value = "";
    renderActionsState(res.actions);
    showToast("Custom Action Created", res.created.label);
  } else if (res.error) {
    showToast("Could Not Create", res.error, true);
  }
});

// ---------------- Render Calibration & Multi-Desk Profiles ----------------
async function mlPost(path, payload = {}) {
  const data = await postJson(path, payload);
  if (data.ml) renderMlState(data.ml);
  return data;
}

function renderMlState(ml) {
  if (!ml) return;
  currentMlState = ml;

  const deskName = ml.active_desk_name || "Home Desk";
  sidebarDeskName.textContent = deskName;
  calDeskTitle.textContent = deskName;

  if (ml.is_trained) {
    const pct = typeof ml.cv_accuracy === "number" ? Math.round(ml.cv_accuracy * 100) : null;
    const rating = pct === null ? "Ready" : pct >= 90 ? "Excellent" : pct >= 78 ? "Good" : "Fair";
    const accStr = pct !== null ? `${rating} (${pct}%)` : "Ready";
    chipDeskStatus.textContent = `${deskName} • ${accStr}`;
    kpiAccuracy.textContent = pct !== null ? `${pct}%` : "Ready";
    mlStatusBadge.textContent = `Active (${ml.classes.length} zones/objects)`;
    mlStatusBadge.classList.add("badge-ok");
    mlAccBadge.classList.remove("hidden");
    mlAccBadge.textContent = `Accuracy: ${accStr}`;
    deskHint.textContent = `Active desk: ${deskName}. Try 1×, 2×, or 3× taps on your zones!`;
  } else {
    chipDeskStatus.textContent = `${deskName} • Needs Setup`;
    kpiAccuracy.textContent = "—";
    mlStatusBadge.textContent = `Recorded ${ml.total_samples} taps`;
    mlStatusBadge.classList.remove("badge-ok");
    mlAccBadge.classList.add("hidden");
    predictionPill.textContent = "Open Desk Setup to record your table…";
    predictionPill.classList.remove("confident", "armed");
    probBars.classList.add("hidden");
  }

  // Advance Guided Wizard automatically when current step reaches target tap count!
  if (wizardStepIdx >= 0 && wizardStepIdx < WIZARD_STEPS.length) {
    const step = WIZARD_STEPS[wizardStepIdx];
    const totalNow = ml.counts?.[step.label] || 0;
    const inStep = Math.max(0, totalNow - wizardBaseCount);
    updateWizardUI(inStep);
    if (inStep >= step.target) {
      beginWizardStep(wizardStepIdx + 1);
    }
  }

  // Multi-Desk Pills
  deskProfilePills.innerHTML = (ml.desks || [])
    .map((d) => `
      <div class="desk-pill ${d.id === ml.active_desk_id ? "active" : ""}" data-desk-id="${d.id}">
        <span>${d.name}</span>
        <span class="dp-meta">${d.trained ? `${d.classes} cls` : "empty"}</span>
        ${d.id !== "home_desk" ? `<button class="desk-del" data-del-desk="${d.id}" title="Delete desk">✕</button>` : ""}
      </div>
    `)
    .join("");

  deskProfilePills.querySelectorAll("[data-desk-id]").forEach((el) => {
    el.addEventListener("click", async (e) => {
      if (e.target.closest("[data-del-desk]")) return;
      const did = el.dataset.deskId;
      await mlPost("/api/ml/desks/switch", { desk_id: did });
      showToast("Switched Desk Profile", el.querySelector("span").textContent);
    });
  });

  deskProfilePills.querySelectorAll("[data-del-desk]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (confirm("Delete this saved desk profile?")) {
        await mlPost("/api/ml/desks/delete", { desk_id: btn.dataset.delDesk });
      }
    });
  });

  // Recording Banner
  if (ml.recording_label) {
    const cnt = ml.counts[ml.recording_label] || 0;
    recordingBanner.classList.remove("hidden");
    recordingText.textContent = `RECORDING "${prettyLabel(ml.recording_label)}" — tap your desk now! (${cnt} / ${TARGET_SAMPLES})`;
  } else {
    recordingBanner.classList.add("hidden");
  }

  // Class Recording Cards
  classGrid.innerHTML = "";
  for (const [label, count] of Object.entries(ml.counts || {})) {
    const isRec = ml.recording_label === label;
    const isReady = count >= (ml.min_samples_per_class || 3);
    const pct = Math.min(100, (count / TARGET_SAMPLES) * 100);
    const isNoise = /noise|typing|ignore|mouse/i.test(label);

    const card = document.createElement("div");
    card.className = `class-card ${isNoise ? "noise-card" : ""} ${isRec ? "recording" : ""} ${isReady ? "ready" : ""}`;
    card.innerHTML = `
      <div class="class-card-top">
        <span class="class-name">${prettyLabel(label)}</span>
        <span class="class-count">${count}/${TARGET_SAMPLES}</span>
      </div>
      <div class="class-sub">${LABEL_SUB[label] || "Custom desk event"}</div>
      <div class="class-progress-track"><div class="class-progress-fill" style="width:${pct.toFixed(0)}%"></div></div>
      <div class="class-actions">
        <button class="btn btn-small btn-rec ${isRec ? "btn-danger" : ""}" data-rec="${label}">${isRec ? "Stop" : "Record"}</button>
        <button class="btn btn-small btn-ghost" data-undo="${label}" ${count === 0 ? "disabled" : ""}>↩</button>
        <button class="btn btn-small btn-ghost" data-clear="${label}" ${count === 0 ? "disabled" : ""}>✕</button>
      </div>
    `;
    classGrid.appendChild(card);
  }

  classGrid.querySelectorAll("[data-rec]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const lbl = btn.dataset.rec;
      if (currentMlState?.recording_label === lbl) mlPost("/api/ml/record/stop");
      else mlPost("/api/ml/record/start", { label: lbl });
    });
  });
  classGrid.querySelectorAll("[data-undo]").forEach((btn) => {
    btn.addEventListener("click", () => mlPost("/api/ml/sample/undo", { label: btn.dataset.undo }));
  });
  classGrid.querySelectorAll("[data-clear]").forEach((btn) => {
    btn.addEventListener("click", () => mlPost("/api/ml/sample/clear", { label: btn.dataset.clear }));
  });

  btnTrainDesk.disabled = !ml.can_train;
  if (ml.model_type) selectModelType.value = ml.model_type;

  if (devModeEnabled && ml.top_features && ml.top_features.length) {
    topFeaturesBar.classList.remove("hidden");
    topFeaturesPills.innerHTML = ml.top_features
      .map((tf) => `<span class="tf-pill">${tf.name} (${Math.round(tf.weight * 100)}%)</span>`)
      .join("");
  } else {
    topFeaturesBar.classList.add("hidden");
  }

  // Re-sync actions matrix if custom classes changed
  if (currentActionsState) renderActionsState(currentActionsState);
}

btnCreateDesk.addEventListener("click", async () => {
  const name = inputNewDesk.value.trim();
  if (!name) return;
  const res = await mlPost("/api/ml/desks/create", { name });
  if (res.ok) {
    inputNewDesk.value = "";
    showToast("New Desk Created", `Ready to calibrate "${name}"`);
  }
});
btnStopRecord.addEventListener("click", () => mlPost("/api/ml/record/stop"));
btnAddClass.addEventListener("click", async () => {
  const val = inputCustomLabel.value.trim();
  if (!val) return;
  await mlPost("/api/ml/record/start", { label: val });
  inputCustomLabel.value = "";
});
inputCustomLabel.addEventListener("keydown", (e) => { if (e.key === "Enter") btnAddClass.click(); });

btnTrainDesk.addEventListener("click", async () => {
  btnTrainDesk.disabled = true;
  btnTrainDesk.textContent = "Saving Desk…";
  try {
    const res = await mlPost("/api/ml/train", { model_type: selectModelType.value });
    if (res.ok) {
      const acc = Math.round((res.ml.cv_accuracy || 0) * 100);
      playChime(3);
      showToast("Desk Saved & Activated!", `Accuracy: ${acc}%`);
    } else if (res.error) {
      showToast("Could Not Save Desk", res.error, true);
    }
  } finally {
    btnTrainDesk.textContent = "Save & Activate Desk";
    if (currentMlState) btnTrainDesk.disabled = !currentMlState.can_train;
  }
});

btnResetMl.addEventListener("click", () => {
  if (confirm("Reset all recorded samples and model for this desk?")) {
    mlPost("/api/ml/sample/clear", { all: true });
  }
});

// ---------------- Visual Effects, Snapshot & FFT ----------------
function triggerDeskVisual(zone, mode = "active") {
  pulseDot.classList.add("spike");
  phoneOutline.classList.add("vibrate");
  setTimeout(() => {
    pulseDot.classList.remove("spike");
    phoneOutline.classList.remove("vibrate");
  }, 180);

  if (mode === "active") {
    deskRipple.classList.remove("animate");
    void deskRipple.offsetWidth;
    deskRipple.classList.add("animate");
  }

  const target = zoneEls[zone] || zoneEls.center;
  target.classList.remove("active", "collecting");
  target.classList.add(mode);
  setTimeout(() => target.classList.remove(mode), mode === "active" ? 420 : 520);
}

function renderProbBars(pred) {
  const entries = Object.entries(pred?.probabilities || {});
  if (!entries.length) return;
  probBars.classList.remove("hidden");
  probBars.innerHTML = entries
    .map(([lbl, p], idx) => {
      const w = Math.round(p * 100);
      const win = idx === 0 && pred.confident ? "winner" : "";
      return `
        <div class="prob-item ${win}">
          <div class="prob-row"><span>${prettyLabel(lbl)}</span><span>${w}%</span></div>
          <div class="prob-track"><div class="prob-fill" style="width:${w}%"></div></div>
        </div>
      `;
    })
    .join("");
}

function drawSnapshot(event) {
  const width = snapshotCanvas.clientWidth;
  const height = snapshotCanvas.clientHeight;
  if (width < 10 || height < 10) return;
  const midY = height / 2;

  snapCtx.fillStyle = "#060a12";
  snapCtx.fillRect(0, 0, width, height);
  snapCtx.strokeStyle = "#1c2b44";
  snapCtx.beginPath(); snapCtx.moveTo(0, midY); snapCtx.lineTo(width, midY); snapCtx.stroke();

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
  let maxVal = 1.5;
  for (let i = 0; i < n; i++) maxVal = Math.max(maxVal, Math.abs(dx[i]), Math.abs(dy[i]), Math.abs(dz[i]));
  const yRange = maxVal * 1.15;
  const scaleY = (height * 0.44) / yRange;

  const trigX = (Math.min(event.trigger_index || 0, Math.max(n - 1, 1)) / Math.max(n - 1, 1)) * width;
  snapCtx.save();
  snapCtx.setLineDash([4, 4]);
  snapCtx.strokeStyle = event.accepted ? "rgba(52, 211, 153, 0.65)" : "rgba(251, 191, 36, 0.65)";
  snapCtx.beginPath(); snapCtx.moveTo(trigX, 0); snapCtx.lineTo(trigX, height); snapCtx.stroke();
  snapCtx.restore();

  const plot = (arr, color, lw) => {
    snapCtx.beginPath(); snapCtx.strokeStyle = color; snapCtx.lineWidth = lw;
    for (let i = 0; i < n; i++) {
      const x = (i / Math.max(n - 1, 1)) * width;
      const y = midY - arr[i] * scaleY;
      if (i === 0) snapCtx.moveTo(x, y); else snapCtx.lineTo(x, y);
    }
    snapCtx.stroke();
  };
  plot(dx, "#38bdf8", 1.5);
  plot(dy, "#fbbf24", 1.5);
  plot(dz, "#34d399", 2.1);

  snapCtx.fillStyle = "#647a9c";
  snapCtx.font = "10px Consolas, monospace";
  snapCtx.fillText(`±${yRange.toFixed(1)} m/s²`, 6, 13);
}

function drawFftSpectrum(event) {
  const width = fftCanvas.clientWidth;
  const height = fftCanvas.clientHeight;
  if (width < 10 || height < 10) return;

  fftCtx.fillStyle = "#060a12";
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
  const padL = 8, padR = 8, padB = 18, padT = 14;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  fftCtx.strokeStyle = "#1c2b44";
  fftCtx.beginPath(); fftCtx.moveTo(padL, height - padB); fftCtx.lineTo(width - padR, height - padB); fftCtx.stroke();

  const barW = Math.max(2, plotW / n - 2);
  for (let i = 0; i < n; i++) {
    const f = freqs[i];
    const barH = mags[i] * plotH;
    const x = padL + (i / n) * plotW + 1;
    fftCtx.fillStyle = f < 15 ? "#38bdf8" : f < 30 ? "#34d399" : "#c084fc";
    fftCtx.fillRect(x, height - padB - barH, barW, barH);
  }

  fftCtx.fillStyle = "#647a9c";
  fftCtx.font = "10px Consolas, monospace";
  const maxHz = freqs[n - 1] || 50;
  fftCtx.fillText("0 Hz", padL, height - 5);
  fftCtx.fillText(`${Math.round(maxHz)} Hz`, width - 38, height - 5);
}

// ---------------- Live Events Handlers ----------------
function handleGestureCommit(ev) {
  const count = ev.count || 1;
  const nice = `${prettyLabel(ev.label).toUpperCase()} ${count}×`;
  const act = ev.action;

  predictionPill.classList.remove("armed");
  predictionPill.classList.add("confident");

  if (act && act.fired) {
    predictionPill.textContent = `${nice} → ${act.action_label}`;
    metricEvent.textContent = `${nice} • ${act.action_label}`;
    triggerDeskVisual(ev.zone, "active");
    playChime(count);
    showToast(`${nice} Triggered`, act.action_label);
  } else if (act && act.action_id !== "none") {
    predictionPill.textContent = `${nice} (${act.reason})`;
    metricEvent.textContent = `${nice} (Disarmed)`;
    triggerDeskVisual(ev.zone, "active");
    playChime(count);
  } else {
    // e.g. single Center wrist-rest when center:1 == "none"
    predictionPill.classList.remove("confident");
    predictionPill.classList.add("armed");
    predictionPill.textContent = `${nice} — Ignored (No action on ${count}×)`;
    metricEvent.textContent = `${nice} (No action)`;
  }
}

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

  snapshotTitle.textContent = ev.accepted ? `#${ev.id} VALID (${m.peak_mag.toFixed(1)} m/s²)` : `#${ev.id} REJECTED`;
  snapshotMeta.textContent = `${m.duration_ms.toFixed(0)} ms • ${m.sample_count} pts`;

  if (f) {
    fftMeta.textContent = `fs ≈ ${fp.sample_rate_est_hz} Hz`;
    fpDomFreq.textContent = `${f.dominant_freq_hz.toFixed(1)} Hz`;
    fpCentroid.textContent = `${f.spectral_centroid_hz.toFixed(1)} Hz`;
    fpDecay.textContent = `${f.decay_ratio.toFixed(1)}×`;
    fpPolarity.textContent = `${f.corr_xz >= 0 ? "+" : ""}${f.corr_xz.toFixed(2)} / ${f.corr_yz >= 0 ? "+" : ""}${f.corr_yz.toFixed(2)}`;
    if (fp.audio_active) {
      fpAudioFreq.textContent = `${Math.round(f.audio_centroid_hz)} Hz`;
      fpAudioBands.textContent = `LR ${f.audio_lr_diff >= 0 ? "+" : ""}${f.audio_lr_diff.toFixed(2)} | ITD ${f.audio_itd_samples.toFixed(0)}`;
    } else {
      fpAudioFreq.textContent = "Mic Off";
      fpAudioBands.textContent = "—";
    }
  }

  const pred = ev.prediction;
  const rec = ev.recorded;
  const combo = ev.combo;

  if (ev.accepted) {
    if (rec) {
      metricEvent.textContent = `SAVED → ${prettyLabel(rec.label)} #${rec.count}`;
      if (!isReplay) {
        triggerDeskVisual(rec.label.includes("left") ? "left" : rec.label.includes("right") ? "right" : "center", "active");
        playChime(1);
      }
    } else if (pred) {
      renderProbBars(pred);
      const pct = Math.round(pred.confidence * 100);
      if (pred.ood_rejected || pred.ignored) {
        predictionPill.classList.remove("confident");
        predictionPill.classList.add("armed");
        predictionPill.textContent = pred.ood_rejected ? "Ignored • Unknown Movement" : `Ignored • ${prettyLabel(pred.label)} (${pct}%)`;
        metricEvent.textContent = pred.ood_rejected ? "Ignored (Unknown)" : `Ignored (${prettyLabel(pred.label)})`;
      } else if (combo && combo.state === "collecting") {
        predictionPill.classList.remove("confident");
        predictionPill.classList.add("armed");
        predictionPill.textContent = `${prettyLabel(pred.label).toUpperCase()} (${combo.count}/${combo.max_taps}…)`;
        metricEvent.textContent = `${prettyLabel(pred.label)} ${combo.count}×…`;
        if (!isReplay) triggerDeskVisual(pred.zone, "collecting");
      } else if (!pred.accepted_hit) {
        predictionPill.classList.remove("confident", "armed");
        predictionPill.textContent = `Uncertain (${prettyLabel(pred.raw_label)} ${pct}%)`;
        metricEvent.textContent = `Uncertain (${pct}%)`;
      }
    } else {
      metricEvent.textContent = `Impact (${m.peak_mag.toFixed(1)} m/s²)`;
      if (!isReplay) triggerDeskVisual("center", "active");
    }
  }

  // Event Log in Signal Lab
  const emptyEl = eventLog.querySelector(".empty-note");
  if (emptyEl) emptyEl.remove();

  let badgeText = ev.accepted ? "VALID IMPACT" : "REJECTED";
  if (rec) badgeText = `RECORDED → ${prettyLabel(rec.label).toUpperCase()} #${rec.count}`;
  else if (pred && pred.ood_rejected) badgeText = `IGNORED • UNKNOWN (d=${pred.ood_distance})`;
  else if (pred && pred.ignored) badgeText = `IGNORED • ${prettyLabel(pred.label).toUpperCase()}`;
  else if (pred && pred.accepted_hit) badgeText = `${prettyLabel(pred.label).toUpperCase()} • ${Math.round(pred.confidence * 100)}%`;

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
      Peak: ${m.peak_mag.toFixed(2)} | Crest: ${m.crest_factor.toFixed(2)}× | Z: ${m.z_dominance.toFixed(2)} | FFT: ${f ? f.dominant_freq_hz.toFixed(1) : "—"} Hz
    </div>
  `;
  eventLog.prepend(item);
  while (eventLog.children.length > 10) eventLog.lastElementChild.remove();
}

// ---------------- Live Stream & WebSocket ----------------
function pushSample(frame) {
  const dx = typeof frame.dx === "number" ? frame.dx : frame.ax;
  const dy = typeof frame.dy === "number" ? frame.dy : frame.ay;
  const dz = typeof frame.dz === "number" ? frame.dz : frame.az - 9.81;
  const mag = Math.sqrt(dx * dx + dy * dy + dz * dz);

  const gx = frame.gx || 0, gy = frame.gy || 0, gz = frame.gz || 0;
  const gyroMag = Math.sqrt(gx * gx + gy * gy + gz * gz);

  if (!isPaused) {
    accelX[writeIndex] = dx; accelY[writeIndex] = dy; accelZ[writeIndex] = dz;
    gyroX[writeIndex] = gx; gyroY[writeIndex] = gy; gyroZ[writeIndex] = gz;
    writeIndex = (writeIndex + 1) % BUFFER_SIZE;
  }

  const hz = Math.round(frame.hz || 0);
  metricHz.textContent = hz;
  sidebarHz.textContent = `${hz} Hz`;
  metricDeltaZ.textContent = (dz >= 0 ? "+" : "") + dz.toFixed(2);
  metricGyro.textContent = gyroMag.toFixed(3);
  if (typeof frame.noise_floor === "number") metricNoiseFloor.textContent = frame.noise_floor.toFixed(3);

  const energyPct = Math.min(100, (mag / 8) * 100);
  energyFill.style.width = `${energyPct.toFixed(1)}%`;
  energyReadout.textContent = `${mag.toFixed(2)} m/s²`;
  liveMiniEnergy.textContent = `${mag.toFixed(2)} m/s²`;
}

function updateStatus(msg) {
  sensorDot.className = `hw-dot ${msg.sensor_connected ? "online" : ""}`;
  sensorStatusText.textContent = msg.sensor_connected ? (msg.sensor_source || "Connected") : "No Phone Stream";
  if (!msg.sensor_connected) { metricHz.textContent = "0"; sidebarHz.textContent = "0 Hz"; }

  audioDot.className = `hw-dot ${msg.audio_active ? "purple" : ""}`;
  audioStatusText.textContent = msg.audio_active ? `Mic: ${msg.audio_source || "Live"}` : "Mic: Off";

  if (msg.dsp) {
    countAccepted.textContent = msg.dsp.accepted_count ?? 0;
    countRejected.textContent = msg.dsp.rejected_count ?? 0;
    if (typeof msg.dsp.noise_floor === "number") metricNoiseFloor.textContent = msg.dsp.noise_floor.toFixed(3);
    if (msg.dsp.config) {
      sliderThreshold.value = msg.dsp.config.threshold;
      valThreshold.textContent = `${Number(msg.dsp.config.threshold).toFixed(2)} m/s²`;
      sliderCrest.value = msg.dsp.config.min_crest;
      valCrest.textContent = `${Number(msg.dsp.config.min_crest).toFixed(2)}×`;
      sliderZRatio.value = msg.dsp.config.min_z_ratio;
      valZRatio.textContent = `${Number(msg.dsp.config.min_z_ratio).toFixed(2)}×`;
    }
  }
  if (msg.gestures && typeof msg.gestures.combo_window_ms === "number") {
    sliderComboWindow.value = msg.gestures.combo_window_ms;
    valComboWindow.textContent = `${Math.round(msg.gestures.combo_window_ms)} ms`;
  }
  renderMlState(msg.ml);
  renderActionsState(msg.actions);
}

function connectDashboard() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/dashboard`);

  ws.addEventListener("open", () => {
    serverDot.className = "hw-dot online";
    serverStatusText.textContent = "Server Online";
  });
  ws.addEventListener("message", (event) => {
    const msg = JSON.parse(event.data);
    if (msg.type === "sensor_frame") pushSample(msg);
    else if (msg.type === "impact_event") handleImpactEvent(msg, false);
    else if (msg.type === "gesture_event") handleGestureCommit(msg);
    else if (msg.type === "recent_events" && Array.isArray(msg.events)) {
      eventLog.innerHTML = "";
      for (const ev of msg.events) handleImpactEvent(ev, true);
    } else if (msg.type === "status") updateStatus(msg);
  });
  ws.addEventListener("close", () => {
    serverDot.className = "hw-dot offline";
    serverStatusText.textContent = "Reconnecting…";
    updateStatus({ sensor_connected: false, audio_active: false });
    setTimeout(connectDashboard, 1500);
  });
}

// ---------------- 60 FPS Seismograph Renderers ----------------
function drawSeismograph(targetCanvas, targetCtx, bx, by, bz, yRange, showLabels) {
  const w = targetCanvas.clientWidth;
  const h = targetCanvas.clientHeight;
  if (w < 10 || h < 10) return;
  const midY = h / 2;

  targetCtx.fillStyle = "#060a12";
  targetCtx.fillRect(0, 0, w, h);

  targetCtx.strokeStyle = "#131d2f";
  targetCtx.lineWidth = 1;
  for (let i = 1; i < 4; i++) {
    const y = (h / 4) * i;
    targetCtx.beginPath(); targetCtx.moveTo(0, y); targetCtx.lineTo(w, y); targetCtx.stroke();
  }
  targetCtx.strokeStyle = "#223452";
  targetCtx.beginPath(); targetCtx.moveTo(0, midY); targetCtx.lineTo(w, midY); targetCtx.stroke();

  const plot = (buf, color) => {
    targetCtx.beginPath();
    targetCtx.strokeStyle = color;
    targetCtx.lineWidth = 1.8;
    const scaleY = (h * 0.44) / yRange;
    for (let i = 0; i < BUFFER_SIZE; i++) {
      const idx = (writeIndex + i) % BUFFER_SIZE;
      const x = (i / (BUFFER_SIZE - 1)) * w;
      const y = midY - buf[idx] * scaleY;
      if (i === 0) targetCtx.moveTo(x, y); else targetCtx.lineTo(x, y);
    }
    targetCtx.stroke();
  };

  if (toggleX.checked) plot(bx, "#38bdf8");
  if (toggleY.checked) plot(by, "#fbbf24");
  if (toggleZ.checked) plot(bz, "#34d399");

  if (showLabels) {
    const unit = viewMode === "accel" ? "m/s²" : "rad/s";
    targetCtx.fillStyle = "#647a9c";
    targetCtx.font = "11px Consolas, monospace";
    targetCtx.fillText(`+${yRange.toFixed(1)} ${unit}`, 10, 17);
    targetCtx.fillText("0.0", 10, midY - 4);
    targetCtx.fillText(`-${yRange.toFixed(1)} ${unit}`, 10, h - 9);
  }
}

function renderLoop() {
  const isAccel = viewMode === "accel";
  drawSeismograph(
    seismoCanvas, seismoCtx,
    isAccel ? accelX : gyroX, isAccel ? accelY : gyroY, isAccel ? accelZ : gyroZ,
    isAccel ? 8.0 : 2.0, true
  );
  drawSeismograph(miniSeismoCanvas, miniSeismoCtx, accelX, accelY, accelZ, 6.0, false);
  requestAnimationFrame(renderLoop);
}

connectDashboard();
requestAnimationFrame(renderLoop);
