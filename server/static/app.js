/*
 * Seismic Desk — Studio Hardware Console Client
 * ==============================================
 *  - Light / Dark theme toggle (persisted in localStorage)
 *  - Unmistakable Master ACTIONS ON / OFF switch + Ignore Actions (Pause) banner
 *  - Single Default preset + "+ New Preset" creator
 *  - 4 clean calibration classes: Left, Center, Right, Ignore (no mug/keys)
 *  - 3 actionable zones (Left, Center, Right) x 1x / 2x / 3x combos + Custom Macros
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

const CLASS_ORDER = ["left", "center", "right", "ignore"];
const ACTIONABLE_ZONES = ["left", "center", "right"];

const LABEL_DISPLAY = {
  left: "Left Tap",
  center: "Center Knock",
  right: "Right Tap",
  ignore: "Ignore",
};

const LABEL_SUB = {
  left: "Tap left side of desk",
  center: "Knock center of desk",
  right: "Tap right side of desk",
  ignore: "Keyboard keys, mouse drag/click, wrist bumps",
};

function prettyLabel(lbl) {
  if (!lbl) return "—";
  if (LABEL_DISPLAY[lbl]) return LABEL_DISPLAY[lbl];
  return lbl.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

// ---------------- DOM ----------------
const tabs = document.querySelectorAll(".tab");
const views = document.querySelectorAll(".view");

const pulseDot = document.getElementById("pulseDot");
const hwSummary = document.getElementById("hwSummary");
const btnTheme = document.getElementById("btnTheme");
const themeIcon = document.getElementById("themeIcon");
const themeLabel = document.getElementById("themeLabel");
const btnDesktopUpdate = document.getElementById("btnDesktopUpdate");
const updateBtnLabel = document.getElementById("updateBtnLabel");
const updateModal = document.getElementById("updateModal");
const btnCloseUpdateModal = document.getElementById("btnCloseUpdateModal");
const updCurrentVer = document.getElementById("updCurrentVer");
const updLatestVer = document.getElementById("updLatestVer");
const updSize = document.getElementById("updSize");
const updDate = document.getElementById("updDate");
const updStatusText = document.getElementById("updStatusText");
const updProgressWrap = document.getElementById("updProgressWrap");
const updProgressFill = document.getElementById("updProgressFill");
const btnRecheckUpdate = document.getElementById("btnRecheckUpdate");
const btnStartDesktopUpdate = document.getElementById("btnStartDesktopUpdate");
const btnSoundChime = document.getElementById("btnSoundChime");
const chimeLabel = document.getElementById("chimeLabel");

const btnArmActions = document.getElementById("btnArmActions");
const armMainText = document.getElementById("armMainText");
const armSubText = document.getElementById("armSubText");

const ignoreBanner = document.getElementById("ignoreBanner");
const ignoreBannerHint = document.getElementById("ignoreBannerHint");
const btnManualResume = document.getElementById("btnManualResume");

const serverDot = document.getElementById("serverDot");
const serverStatusText = document.getElementById("serverStatusText");
const sensorDot = document.getElementById("sensorDot");
const sensorStatusText = document.getElementById("sensorStatusText");
const audioDot = document.getElementById("audioDot");
const audioStatusText = document.getElementById("audioStatusText");
const chipHz = document.getElementById("chipHz");
const chipDeskStatus = document.getElementById("chipDeskStatus");
const appShell = document.getElementById("appShell");
const pairGateScreen = document.getElementById("pairGateScreen");
const gateCodeInput = document.getElementById("gateCodeInput");
const btnGateConnect = document.getElementById("btnGateConnect");
const gateStatusText = document.getElementById("gateStatusText");
const gatePcName = document.getElementById("gatePcName");
const btnSkipPairGate = document.getElementById("btnSkipPairGate");

const chipAngle = document.getElementById("chipAngle");
const btnLockAngle = document.getElementById("btnLockAngle");
const btnPairModal = document.getElementById("btnPairModal");
const pairModal = document.getElementById("pairModal");
const btnClosePairModal = document.getElementById("btnClosePairModal");
const pairServerName = document.getElementById("pairServerName");
const modalCodeInput = document.getElementById("modalCodeInput");
const btnModalConnect = document.getElementById("btnModalConnect");
const modalPairStatus = document.getElementById("modalPairStatus");
const chkRequirePairing = document.getElementById("chkRequirePairing");
const pairedCountBadge = document.getElementById("pairedCountBadge");
const pairedDevicesList = document.getElementById("pairedDevicesList");
const lanIpChip = document.getElementById("lanIpChip");
const btnMicFusion = document.getElementById("btnMicFusion");
const btnQuickTare = document.getElementById("btnQuickTare");

// Live Desk tab
const deskHint = document.getElementById("deskHint");
const predictionPill = document.getElementById("predictionPill");
const quickPresetPills = document.getElementById("quickPresetPills");
const btnQuickNewPreset = document.getElementById("btnQuickNewPreset");
const quickPresetCreator = document.getElementById("quickPresetCreator");
const inputQuickPreset = document.getElementById("inputQuickPreset");
const btnConfirmQuickPreset = document.getElementById("btnConfirmQuickPreset");
const btnCancelQuickPreset = document.getElementById("btnCancelQuickPreset");

const phoneOutline = document.getElementById("phoneOutline");
const deskRipple = document.getElementById("deskRipple");
const probBars = document.getElementById("probBars");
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
const kpiFired = document.getElementById("kpiFired");
const liveActionHistory = document.getElementById("liveActionHistory");

// Actions tab
const sliderComboWindow = document.getElementById("sliderComboWindow");
const valComboWindow = document.getElementById("valComboWindow");
const actionsPresetPills = document.getElementById("actionsPresetPills");
const btnActionsNewPreset = document.getElementById("btnActionsNewPreset");
const actionsPresetCreator = document.getElementById("actionsPresetCreator");
const inputActionsPreset = document.getElementById("inputActionsPreset");
const btnConfirmActionsPreset = document.getElementById("btnConfirmActionsPreset");
const btnCancelActionsPreset = document.getElementById("btnCancelActionsPreset");
const comboMatrix = document.getElementById("comboMatrix");
const macroName = document.getElementById("macroName");
const macroKind = document.getElementById("macroKind");
const macroValue = document.getElementById("macroValue");
const btnAddMacro = document.getElementById("btnAddMacro");
const customMacroList = document.getElementById("customMacroList");

// Calibrate tab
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
const selectModelType = document.getElementById("selectModelType");
const btnTrainDesk = document.getElementById("btnTrainDesk");
const btnResetMl = document.getElementById("btnResetMl");
const topFeaturesBar = document.getElementById("topFeaturesBar");
const topFeaturesPills = document.getElementById("topFeaturesPills");

// Signal Lab tab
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
const countAccepted = document.getElementById("countAccepted");
const countRejected = document.getElementById("countRejected");
const metricNoiseFloor = document.getElementById("metricNoiseFloor");
const metricGyro = document.getElementById("metricGyro");
const snapshotTitle = document.getElementById("snapshotTitle");
const snapshotMeta = document.getElementById("snapshotMeta");
const fftMeta = document.getElementById("fftMeta");
const sliderThreshold = document.getElementById("sliderThreshold");
const valThreshold = document.getElementById("valThreshold");
const sliderCrest = document.getElementById("sliderCrest");
const valCrest = document.getElementById("valCrest");
const sliderZRatio = document.getElementById("sliderZRatio");
const valZRatio = document.getElementById("valZRatio");
const eventLog = document.getElementById("eventLog");
const btnClearLog = document.getElementById("btnClearLog");
const nativeIpDisplay = document.getElementById("nativeIpDisplay");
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

// ---------------- Theme (Light / Dark) ----------------
function applyTheme(theme) {
  const next = theme === "dark" ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", next);
  localStorage.setItem("sd_theme", next);
  themeIcon.textContent = next === "dark" ? "☀" : "☾";
  themeLabel.textContent = next === "dark" ? "Light" : "Dark";
}
applyTheme(localStorage.getItem("sd_theme") || "light");
btnTheme.addEventListener("click", () => {
  const cur = document.documentElement.getAttribute("data-theme");
  applyTheme(cur === "dark" ? "light" : "dark");
});

// ---------------- Tabs ----------------
function switchTab(id) {
  tabs.forEach((b) => b.classList.toggle("active", b.dataset.tab === id));
  views.forEach((v) => v.classList.toggle("active", v.id === `tab-${id}`));
  requestAnimationFrame(resizeAllCanvases);
}
tabs.forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));

// ---------------- Toasts & Sound Chime ----------------
function showToast(title, sub = "", kind = "default") {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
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
    const freqs = tapCount === 3 ? [440, 554, 659] : tapCount === 2 ? [440, 554] : [523];
    freqs.forEach((hz, idx) => {
      const osc = chimeCtx.createOscillator();
      const gain = chimeCtx.createGain();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(hz, now + idx * 0.055);
      gain.gain.setValueAtTime(0.07, now + idx * 0.055);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + idx * 0.055 + 0.13);
      osc.connect(gain);
      gain.connect(chimeCtx.destination);
      osc.start(now + idx * 0.055);
      osc.stop(now + idx * 0.055 + 0.14);
    });
  } catch {}
}

btnSoundChime.addEventListener("click", () => {
  soundChimeEnabled = !soundChimeEnabled;
  btnSoundChime.classList.toggle("active", soundChimeEnabled);
  chimeLabel.textContent = soundChimeEnabled ? "Chime" : "Muted";
  if (soundChimeEnabled) playChime(2);
});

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
    lanIpChip.textContent = `IP: ${info.lan_ip}`;
    nativeIpDisplay.textContent = info.lan_ip;
  } catch {
    lanIpChip.textContent = "IP: offline";
  }
}
loadNetworkInfo();

btnCopyIp.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(detectedLanIp);
    showToast("Copied IP", detectedLanIp, "ok");
  } catch {}
});

async function triggerTare() {
  await fetch("/api/dsp/reset", { method: "POST" }).catch(() => {});
  showToast("Baseline Zeroed", "Resting desk tilt calibrated");
}
btnTare.addEventListener("click", triggerTare);
btnQuickTare.addEventListener("click", triggerTare);

btnLockAngle.addEventListener("click", async () => {
  const res = await postJson("/api/ml/orientation/lock", {});
  if (res.ok && res.orientation) {
    renderOrientation(res.orientation);
    showToast("Desk Angle Locked", `Saved ${Math.round(res.orientation.reference_yaw_deg)}° — phone now works at any angle!`, "ok");
  } else {
    showToast("Angle Unavailable", res.error || "Connect your Android phone first.", "warn");
  }
});

function renderOrientation(ori) {
  if (!ori || ori.current_yaw_deg === null || ori.current_yaw_deg === undefined) {
    chipAngle.textContent = ori?.reference_yaw_deg != null ? `Ref: ${Math.round(ori.reference_yaw_deg)}°` : "Angle: —";
    return;
  }
  const cur = Math.round(ori.current_yaw_deg);
  if (ori.reference_yaw_deg === null || ori.reference_yaw_deg === undefined) {
    chipAngle.textContent = `${cur}° (Unlocked)`;
  } else {
    const d = Math.round(ori.delta_yaw_deg || 0);
    const sign = d > 0 ? `+${d}°` : `${d}°`;
    chipAngle.textContent = Math.abs(d) >= 12 ? `${cur}° (Auto ${sign})` : `${cur}° (Aligned)`;
  }
}

// ---------------- Optional Laptop Mic Fusion ----------------
let micStream = null, audioCtx = null, audioWs = null, audioTimer = null;
function stopMicFusion() {
  if (audioTimer) clearInterval(audioTimer);
  audioTimer = null;
  if (audioWs) audioWs.close();
  audioWs = null;
  if (micStream) micStream.getTracks().forEach((t) => t.stop());
  micStream = null;
  if (audioCtx) audioCtx.close();
  audioCtx = null;
  btnMicFusion.textContent = "Laptop Mic";
  audioFill.style.width = "0%";
  audioReadout.textContent = "Mic Off";
}
async function startMicFusion() {
  try {
    micStream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
    });
  } catch (err) {
    showToast("Mic Unavailable", err.message, "warn");
    return;
  }
  audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  const src = audioCtx.createMediaStreamSource(micStream);
  const analyser = audioCtx.createAnalyser();
  analyser.fftSize = 1024;
  src.connect(analyser);
  const timeBuf = new Float32Array(analyser.fftSize);
  const freqBuf = new Uint8Array(analyser.frequencyBinCount);
  const binHz = audioCtx.sampleRate / analyser.fftSize;

  const proto = location.protocol === "https:" ? "wss" : "ws";
  audioWs = new WebSocket(`${proto}://${location.host}/ws/audio`);
  audioWs.addEventListener("open", () => {
    btnMicFusion.textContent = "Stop Mic";
    audioTimer = setInterval(() => {
      if (!audioWs || audioWs.readyState !== WebSocket.OPEN) return;
      analyser.getFloatTimeDomainData(timeBuf);
      let s = 0;
      for (let i = 0; i < timeBuf.length; i++) s += timeBuf[i] * timeBuf[i];
      const rms = Math.sqrt(s / timeBuf.length);
      analyser.getByteFrequencyData(freqBuf);
      let w = 0, t = 0, lo = 0, mi = 0, hi = 0;
      for (let i = 1; i < freqBuf.length; i++) {
        const hz = i * binHz;
        const p = (freqBuf[i] / 255) ** 2;
        t += p; w += hz * p;
        if (hz < 500) lo += p; else if (hz < 2500) mi += p; else hi += p;
      }
      const d = t + 1e-9;
      const ctr = w / d;
      audioFill.style.width = `${Math.min(100, rms * 320).toFixed(1)}%`;
      audioReadout.textContent = `${Math.round(ctr)} Hz`;
      audioWs.send(JSON.stringify({
        rms, centroid_hz: ctr, low_ratio: lo / d, mid_ratio: mi / d, high_ratio: hi / d,
        lr_diff: 0, itd_samples: 0, source: "laptop-mic",
      }));
    }, 45);
  });
  audioWs.addEventListener("close", () => { if (micStream) stopMicFusion(); });
}
btnMicFusion.addEventListener("click", () => (micStream ? stopMicFusion() : startMicFusion()));

// ---------------- Presets Creator Helpers ----------------
function setupPresetCreator(openBtn, box, input, confirmBtn, cancelBtn) {
  openBtn.addEventListener("click", () => {
    box.classList.remove("hidden");
    input.focus();
  });
  cancelBtn.addEventListener("click", () => {
    box.classList.add("hidden");
    input.value = "";
  });
  async function create() {
    const name = input.value.trim();
    if (!name) return;
    const res = await postJson("/api/actions/presets/create", { name });
    if (res.ok && res.actions) {
      renderActionsState(res.actions);
      showToast("Preset Created", name, "ok");
      box.classList.add("hidden");
      input.value = "";
    } else if (res.error) {
      showToast("Error", res.error, "warn");
    }
  }
  confirmBtn.addEventListener("click", create);
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") create(); });
}
setupPresetCreator(btnQuickNewPreset, quickPresetCreator, inputQuickPreset, btnConfirmQuickPreset, btnCancelQuickPreset);
setupPresetCreator(btnActionsNewPreset, actionsPresetCreator, inputActionsPreset, btnConfirmActionsPreset, btnCancelActionsPreset);

// ---------------- Actions, Presets, Ignore Actions Banner ----------------
function formatComboKey(ck) {
  if (!ck || !ck.includes(":")) return ck || "";
  const [lbl, cnt] = ck.split(":");
  return `${prettyLabel(lbl)} ${cnt}×`;
}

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
      items.forEach((it) => { html += `<option value="${it.id}" ${it.id === selectedId ? "selected" : ""}>${it.label}</option>`; });
    } else {
      html += `<optgroup label="${cat}">`;
      items.forEach((it) => { html += `<option value="${it.id}" ${it.id === selectedId ? "selected" : ""}>${it.label}</option>`; });
      html += `</optgroup>`;
    }
  }
  return html;
}

function actionLabelById(id) {
  const found = (currentActionsState?.catalog || []).find((c) => c.id === id);
  return found ? found.label : "— No Action —";
}

function renderPresetPillsInto(container, actions) {
  const profiles = actions.profiles || [];
  container.innerHTML = profiles
    .map((p) => {
      const isAct = p.id === actions.active_profile;
      const del = p.id !== "default" ? `<button class="preset-del" data-del-preset="${p.id}" title="Delete preset">×</button>` : "";
      return `<div class="preset-pill ${isAct ? "active" : ""}" data-preset-id="${p.id}"><span>${p.name}</span>${del}</div>`;
    })
    .join("");

  container.querySelectorAll("[data-preset-id]").forEach((el) => {
    el.addEventListener("click", async (e) => {
      if (e.target.closest("[data-del-preset]")) return;
      const pid = el.dataset.presetId;
      const res = await postJson("/api/actions/config", { active_profile: pid });
      if (res.actions) renderActionsState(res.actions);
    });
  });

  container.querySelectorAll("[data-del-preset]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (!confirm("Delete this preset?")) return;
      const res = await postJson("/api/actions/presets/delete", { preset_id: btn.dataset.delPreset });
      if (res.actions) renderActionsState(res.actions);
    });
  });
}

function renderActionsState(actions) {
  if (!actions) return;
  currentActionsState = actions;

  // Unmistakable Master ARM Switch
  const isArmed = !!actions.armed;
  btnArmActions.classList.toggle("armed", isArmed);
  btnArmActions.setAttribute("aria-checked", isArmed ? "true" : "false");
  armMainText.textContent = isArmed ? "ACTIONS ON" : "ACTIONS OFF";
  armSubText.textContent = isArmed ? "Desk Controls PC" : "Safe Mode";

  // Ignore Actions (Pause/Sleep) Banner
  const isIgnored = !!actions.actions_ignored;
  ignoreBanner.classList.toggle("hidden", !isIgnored);
  if (isIgnored) {
    const combos = (actions.ignore_toggle_combos || []).map(formatComboKey);
    ignoreBannerHint.textContent = combos.length
      ? `All other actions are paused. Repeat ${combos.join(" or ")} to resume.`
      : "All other actions are paused. Click Resume Now or assign an Ignore Actions combo.";
  }

  kpiFired.textContent = `${actions.fired_count || 0} fired`;

  // Render presets in BOTH Live Desk & Actions tabs
  renderPresetPillsInto(quickPresetPills, actions);
  renderPresetPillsInto(actionsPresetPills, actions);

  // Zone bindings summary on Live Desk mat
  const mappings = actions.mappings || {};
  ACTIONABLE_ZONES.forEach((zone) => {
    const el = zoneBindingsEls[zone];
    if (!el) return;
    const lines = [];
    [1, 2, 3].forEach((n) => {
      const aid = mappings[`${zone}:${n}`];
      if (aid && aid !== "none") {
        lines.push(`<div class="za-line"><strong>${n}×</strong> ${actionLabelById(aid)}</div>`);
      }
    });
    el.innerHTML = lines.length ? lines.join("") : `<div class="za-line">—</div>`;
  });

  // Recent Activity
  const hist = actions.history || [];
  liveActionHistory.innerHTML = hist.length
    ? hist.slice(0, 6).map((h) => {
        const who = h.source_label === "manual_test" ? "TEST" : `${prettyLabel(h.source_label).toUpperCase()} ${h.tap_count || 1}×`;
        return `<div class="act-row"><span class="act-combo">${who}</span><span>${h.action_label}</span></div>`;
      }).join("")
    : `<div class="empty">Switch <strong>ACTIONS ON</strong> in the top right and tap your desk!</div>`;

  // 3-Zone Multi-Tap Matrix (Strictly ONLY Left, Center, Right)
  const catalog = actions.catalog || [];
  comboMatrix.innerHTML = "";
  for (const zone of ACTIONABLE_ZONES) {
    const group = document.createElement("div");
    group.className = "combo-group";
    const slots = [1, 2, 3].map((n) => {
      const key = `${zone}:${n}`;
      const chosen = mappings[key] || "none";
      const mappedCls = chosen !== "none" ? "mapped" : "";
      const name = n === 1 ? "1× Single" : n === 2 ? "2× Double" : "3× Triple";
      return `
        <div class="combo-slot ${mappedCls}">
          <div class="slot-head">
            <span>${name}</span>
            <button class="btn btn-small btn-ghost" data-test-key="${key}">Test</button>
          </div>
          <select class="select" data-combo-key="${key}">
            ${buildGroupedOptionsHtml(catalog, chosen)}
          </select>
        </div>
      `;
    }).join("");

    group.innerHTML = `
      <div class="combo-group-head">
        <span>${prettyLabel(zone)}</span>
        <span class="small muted">${zone === "center" ? "Keep 1× = No Action to block wrist rests" : "1×, 2×, or 3× taps"}</span>
      </div>
      <div class="combo-slots">${slots}</div>
    `;
    comboMatrix.appendChild(group);
  }

  comboMatrix.querySelectorAll("[data-combo-key]").forEach((sel) => {
    sel.addEventListener("change", async () => {
      const res = await postJson("/api/actions/config", { mappings: { [sel.dataset.comboKey]: sel.value } });
      if (res.actions) renderActionsState(res.actions);
    });
  });

  comboMatrix.querySelectorAll("[data-test-key]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const sel = comboMatrix.querySelector(`[data-combo-key="${btn.dataset.testKey}"]`);
      if (sel && sel.value !== "none") {
        const res = await postJson("/api/actions/test", { action_id: sel.value });
        if (res.actions) renderActionsState(res.actions);
        if (res.fired) showToast("Action Triggered", res.action_label, "ok");
      }
    });
  });

  // Custom Macros
  const customs = actions.custom_actions || [];
  customMacroList.innerHTML = customs.length
    ? customs.map((m) => `
        <div class="macro-tag">
          <span>${m.label}</span>
          <code>${m.value}</code>
          <button class="preset-del" data-del-macro="${m.id}" title="Delete">×</button>
        </div>
      `).join("")
    : `<span class="small muted">No custom actions yet.</span>`;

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
  showToast(next ? "ACTIONS ON" : "ACTIONS OFF", next ? "Desk taps now control Windows" : "Safe mode enabled", next ? "ok" : "warn");
});

btnManualResume.addEventListener("click", async () => {
  const res = await postJson("/api/actions/config", { actions_ignored: false });
  if (res.actions) renderActionsState(res.actions);
  showToast("Desk Resumed", "Ignore Actions turned OFF", "ok");
});

btnAddMacro.addEventListener("click", async () => {
  const label = macroName.value.trim();
  const kind = macroKind.value;
  const value = macroValue.value.trim();
  if (!label || !value) {
    showToast("Missing Fields", "Enter a name and hotkey or URL.", "warn");
    return;
  }
  const res = await postJson("/api/actions/custom/add", { label, kind, value });
  if (res.ok && res.actions) {
    macroName.value = "";
    macroValue.value = "";
    renderActionsState(res.actions);
    showToast("Custom Action Added", res.created.label, "ok");
  }
});

let comboTimer = null;
sliderComboWindow.addEventListener("input", () => {
  valComboWindow.textContent = `${sliderComboWindow.value} ms`;
  clearTimeout(comboTimer);
  comboTimer = setTimeout(() => {
    postJson("/api/gestures/config", { combo_window_ms: parseFloat(sliderComboWindow.value) }).catch(() => {});
  }, 140);
});

// ---------------- Calibration (4 Clean Classes: Left, Center, Right, Ignore) ----------------
async function mlPost(path, payload = {}) {
  const data = await postJson(path, payload);
  if (data.ml) renderMlState(data.ml);
  return data;
}

function renderMlState(ml) {
  if (!ml) return;
  currentMlState = ml;
  const deskName = ml.active_desk_name || "Home Desk";
  calDeskTitle.textContent = deskName;

  if (ml.is_trained) {
    const acc = typeof ml.cv_accuracy === "number" ? `${Math.round(ml.cv_accuracy * 100)}%` : "—";
    chipDeskStatus.textContent = `${deskName} • ${acc} CV`;
    mlStatusBadge.textContent = `Trained (${ml.model_type.toUpperCase()})`;
    mlStatusBadge.classList.add("tag-ok");
    mlAccBadge.classList.remove("hidden");
    mlAccBadge.textContent = `${acc} CV (${ml.train_time_ms} ms)`;
    deskHint.textContent = `Active desk: ${deskName}. Tap Left, Center, or Right to fire your combos.`;
  } else {
    chipDeskStatus.textContent = `${deskName} • Not Calibrated`;
    mlStatusBadge.textContent = `${ml.total_samples} samples`;
    mlStatusBadge.classList.remove("tag-ok");
    mlAccBadge.classList.add("hidden");
    deskHint.textContent = `Go to the Calibrate tab and record ~10 samples per zone to activate ${deskName}.`;
  }

  deskProfilePills.innerHTML = (ml.desks || [])
    .map((d) => `
      <div class="desk-pill ${d.id === ml.active_desk_id ? "active" : ""}" data-desk-id="${d.id}">
        <span>${d.name}</span>
        <span class="mono small muted">${d.trained ? "Ready" : "New"}</span>
        ${d.id !== "home_desk" ? `<button class="preset-del" data-del-desk="${d.id}" title="Delete">×</button>` : ""}
      </div>
    `)
    .join("");

  deskProfilePills.querySelectorAll("[data-desk-id]").forEach((el) => {
    el.addEventListener("click", async (e) => {
      if (e.target.closest("[data-del-desk]")) return;
      await mlPost("/api/ml/desks/switch", { desk_id: el.dataset.deskId });
    });
  });
  deskProfilePills.querySelectorAll("[data-del-desk]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (confirm("Delete this saved desk?")) await mlPost("/api/ml/desks/delete", { desk_id: btn.dataset.delDesk });
    });
  });

  if (ml.recording_label) {
    const cnt = ml.counts[ml.recording_label] || 0;
    recordingBanner.classList.remove("hidden");
    recordingText.textContent = `RECORDING "${prettyLabel(ml.recording_label)}" — tap now (${cnt}/${TARGET_SAMPLES})`;
  } else {
    recordingBanner.classList.add("hidden");
  }

  classGrid.innerHTML = "";
  for (const label of CLASS_ORDER) {
    const count = (ml.counts || {})[label] || 0;
    const isRec = ml.recording_label === label;
    const isReady = count >= (ml.min_samples_per_class || 3);
    const pct = Math.min(100, (count / TARGET_SAMPLES) * 100);
    const isIgnore = label === "ignore";

    const card = document.createElement("div");
    card.className = `cal-card ${isIgnore ? "ignore-card" : ""} ${isRec ? "recording" : ""} ${isReady ? "ready" : ""}`;
    card.innerHTML = `
      <div class="cal-top">
        <span>${prettyLabel(label)}</span>
        <span class="mono small muted">${count}/${TARGET_SAMPLES}</span>
      </div>
      <div class="cal-sub">${LABEL_SUB[label]}</div>
      <div class="cal-bar"><div class="cal-bar-fill" style="width:${pct.toFixed(0)}%"></div></div>
      <div class="cal-btns">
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

  if (ml.top_features && ml.top_features.length) {
    topFeaturesBar.classList.remove("hidden");
    topFeaturesPills.innerHTML = ml.top_features
      .map((tf) => `<span class="tag">${tf.name} ${Math.round(tf.weight * 100)}%</span>`)
      .join("");
  } else {
    topFeaturesBar.classList.add("hidden");
  }
}

btnCreateDesk.addEventListener("click", async () => {
  const name = inputNewDesk.value.trim();
  if (!name) return;
  const res = await mlPost("/api/ml/desks/create", { name });
  if (res.ok) {
    inputNewDesk.value = "";
    showToast("New Desk Created", name, "ok");
  }
});
btnStopRecord.addEventListener("click", () => mlPost("/api/ml/record/stop"));
btnTrainDesk.addEventListener("click", async () => {
  btnTrainDesk.disabled = true;
  btnTrainDesk.textContent = "Training…";
  try {
    const res = await mlPost("/api/ml/train", { model_type: selectModelType.value });
    if (res.ok) showToast("Desk Trained", `${Math.round((res.ml.cv_accuracy || 0) * 100)}% CV accuracy`, "ok");
    else if (res.error) showToast("Training Failed", res.error, "warn");
  } finally {
    btnTrainDesk.textContent = "Train This Desk";
    if (currentMlState) btnTrainDesk.disabled = !currentMlState.can_train;
  }
});
btnResetMl.addEventListener("click", () => {
  if (confirm("Reset all samples for this desk?")) mlPost("/api/ml/sample/clear", { all: true });
});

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

modeAccel.addEventListener("click", () => {
  viewMode = "accel";
  modeAccel.classList.add("active");
  modeGyro.classList.remove("active");
  chartTitle.textContent = "Live Seismograph (High-Pass Filtered)";
});
modeGyro.addEventListener("click", () => {
  viewMode = "gyro";
  modeGyro.classList.add("active");
  modeAccel.classList.remove("active");
  chartTitle.textContent = "Live Gyroscope (rad/s)";
});
btnPause.addEventListener("click", () => { isPaused = !isPaused; btnPause.textContent = isPaused ? "Resume" : "Pause"; });
btnClear.addEventListener("click", () => { accelX.fill(0); accelY.fill(0); accelZ.fill(0); gyroX.fill(0); gyroY.fill(0); gyroZ.fill(0); });
btnClearLog.addEventListener("click", () => { eventLog.innerHTML = `<div class="empty">Log cleared.</div>`; });

// ---------------- Visual Feedback & Plots ----------------
function triggerDeskVisual(zone, mode = "active") {
  pulseDot.classList.add("spike");
  phoneOutline.classList.add("vibrate");
  setTimeout(() => { pulseDot.classList.remove("spike"); phoneOutline.classList.remove("vibrate"); }, 180);

  if (mode === "active") {
    deskRipple.classList.remove("animate");
    void deskRipple.offsetWidth;
    deskRipple.classList.add("animate");
  }
  const pad = zoneEls[zone] || zoneEls.center;
  pad.classList.remove("active", "collecting");
  pad.classList.add(mode);
  setTimeout(() => pad.classList.remove(mode), 420);
}

function renderProbBars(pred) {
  const entries = Object.entries(pred?.probabilities || {});
  if (!entries.length) return;
  probBars.classList.remove("hidden");
  probBars.innerHTML = entries
    .map(([lbl, p], i) => {
      const w = Math.round(p * 100);
      return `
        <div class="prob-item ${i === 0 && pred.confident ? "winner" : ""}">
          <div class="prob-row"><span>${prettyLabel(lbl)}</span><span>${w}%</span></div>
          <div class="prob-track"><div class="prob-fill" style="width:${w}%"></div></div>
        </div>
      `;
    })
    .join("");
}

function drawSnapshot(ev) {
  const w = snapshotCanvas.clientWidth, h = snapshotCanvas.clientHeight;
  if (w < 10 || h < 10) return;
  const midY = h / 2;
  snapCtx.fillStyle = "#171614";
  snapCtx.fillRect(0, 0, w, h);
  snapCtx.strokeStyle = "#2d2a26";
  snapCtx.beginPath(); snapCtx.moveTo(0, midY); snapCtx.lineTo(w, midY); snapCtx.stroke();

  if (!ev || !ev.waveform || !ev.waveform.dz.length) return;
  const { dx, dy, dz } = ev.waveform;
  const n = dz.length;
  let maxVal = 1.5;
  for (let i = 0; i < n; i++) maxVal = Math.max(maxVal, Math.abs(dx[i]), Math.abs(dy[i]), Math.abs(dz[i]));
  const scaleY = (h * 0.44) / (maxVal * 1.15);

  const plot = (arr, color, lw) => {
    snapCtx.beginPath(); snapCtx.strokeStyle = color; snapCtx.lineWidth = lw;
    for (let i = 0; i < n; i++) {
      const x = (i / Math.max(n - 1, 1)) * w;
      const y = midY - arr[i] * scaleY;
      if (i === 0) snapCtx.moveTo(x, y); else snapCtx.lineTo(x, y);
    }
    snapCtx.stroke();
  };
  plot(dx, "#a8a29e", 1.4);
  plot(dy, "#eab308", 1.4);
  plot(dz, "#f05a2b", 2.2);
}

function drawFftSpectrum(ev) {
  const w = fftCanvas.clientWidth, h = fftCanvas.clientHeight;
  if (w < 10 || h < 10) return;
  fftCtx.fillStyle = "#171614";
  fftCtx.fillRect(0, 0, w, h);

  const spec = ev?.fingerprint?.spectrum;
  if (!spec || !spec.freqs_hz || !spec.freqs_hz.length) return;
  const freqs = spec.freqs_hz, mags = spec.magnitudes, n = freqs.length;
  const padL = 8, padR = 8, padB = 18, padT = 12;
  const plotW = w - padL - padR, plotH = h - padT - padB;
  const barW = Math.max(2, plotW / n - 2);
  for (let i = 0; i < n; i++) {
    const f = freqs[i];
    const barH = mags[i] * plotH;
    const x = padL + (i / n) * plotW + 1;
    fftCtx.fillStyle = f < 15 ? "#a8a29e" : f < 30 ? "#f05a2b" : "#f4f1ea";
    fftCtx.fillRect(x, h - padB - barH, barW, barH);
  }
  fftCtx.fillStyle = "#9a948a";
  fftCtx.font = "10px Consolas, monospace";
  fftCtx.fillText("0 Hz", padL, h - 5);
  fftCtx.fillText(`${Math.round(freqs[n - 1] || 50)} Hz`, w - 38, h - 5);
}

// ---------------- Event Handlers ----------------
function handleGestureCommit(ev) {
  const count = ev.count || 1;
  const nice = `${prettyLabel(ev.label).toUpperCase()} ${count}×`;
  const act = ev.action;

  predictionPill.classList.remove("ok", "warn");
  if (act && act.toggled_ignore) {
    predictionPill.classList.add(act.actions_ignored ? "warn" : "ok");
    predictionPill.textContent = act.action_label;
    triggerDeskVisual(ev.zone, "active");
    playChime(count);
    showToast(act.actions_ignored ? "Desk Paused" : "Desk Resumed", act.action_label, act.actions_ignored ? "warn" : "ok");
  } else if (act && act.blocked_by_ignore) {
    predictionPill.classList.add("warn");
    predictionPill.textContent = `${nice} — Paused (Ignore Actions ON)`;
  } else if (act && act.fired) {
    predictionPill.classList.add("ok");
    predictionPill.textContent = `${nice} → ${act.action_label}`;
    triggerDeskVisual(ev.zone, "active");
    playChime(count);
    showToast(nice, act.action_label, "ok");
  } else if (act && act.action_id !== "none") {
    predictionPill.classList.add("warn");
    predictionPill.textContent = `${nice} (Actions OFF)`;
    triggerDeskVisual(ev.zone, "active");
    playChime(count);
  } else {
    predictionPill.textContent = `${nice} — No Action`;
  }
}

function handleImpactEvent(ev, isReplay = false) {
  lastSnapshot = ev;
  drawSnapshot(ev);
  drawFftSpectrum(ev);

  const m = ev.metrics, fp = ev.fingerprint, f = fp?.features;
  if (ev.counts) {
    countAccepted.textContent = ev.counts.accepted;
    countRejected.textContent = ev.counts.rejected;
    metricNoiseFloor.textContent = ev.counts.noise_floor.toFixed(3);
  }
  snapshotTitle.textContent = ev.accepted ? `#${ev.id} Impact (${m.peak_mag.toFixed(1)} m/s²)` : `#${ev.id} Filtered`;
  snapshotMeta.textContent = `${m.duration_ms.toFixed(0)} ms • ${m.sample_count} pts`;
  if (fp) fftMeta.textContent = `fs ≈ ${fp.sample_rate_est_hz} Hz`;

  const pred = ev.prediction, rec = ev.recorded, combo = ev.combo;
  if (ev.accepted) {
    if (rec) {
      predictionPill.classList.remove("warn");
      predictionPill.classList.add("ok");
      predictionPill.textContent = `Saved → ${prettyLabel(rec.label)} #${rec.count}`;
      if (!isReplay) {
        triggerDeskVisual(rec.label === "left" ? "left" : rec.label === "right" ? "right" : "center", "active");
        playChime(1);
      }
    } else if (pred) {
      renderProbBars(pred);
      const pct = Math.round(pred.confidence * 100);
      if (pred.ood_rejected || pred.ignored) {
        predictionPill.classList.remove("ok");
        predictionPill.classList.add("warn");
        predictionPill.textContent = pred.ood_rejected ? "Ignored (Unknown)" : `Ignored (${pct}%)`;
      } else if (combo && combo.state === "collecting") {
        predictionPill.classList.remove("ok");
        predictionPill.classList.add("warn");
        predictionPill.textContent = `${prettyLabel(pred.label).toUpperCase()} (${combo.count}/${combo.max_taps}…)`;
        if (!isReplay) triggerDeskVisual(pred.zone, "collecting");
      } else if (!pred.accepted_hit) {
        predictionPill.classList.remove("ok", "warn");
        predictionPill.textContent = `Uncertain (${pct}%)`;
      }
    } else if (!isReplay) {
      triggerDeskVisual("center", "active");
    }
  }

  const emptyEl = eventLog.querySelector(".empty");
  if (emptyEl) emptyEl.remove();

  let tag = ev.accepted ? "IMPACT" : "FILTERED";
  if (rec) tag = `SAVED → ${prettyLabel(rec.label).toUpperCase()} #${rec.count}`;
  else if (pred && (pred.ignored || pred.ood_rejected)) tag = "IGNORED";
  else if (pred && pred.accepted_hit) tag = `${prettyLabel(pred.label).toUpperCase()} ${Math.round(pred.confidence * 100)}%`;

  const isRej = !ev.accepted || (pred && (pred.ignored || pred.ood_rejected));
  const row = document.createElement("div");
  row.className = `ev-item ${isRej ? "rejected" : ""}`;
  row.innerHTML = `
    <div class="ev-top"><span>${tag}</span><span class="mono muted">#${ev.id}</span></div>
    <div class="muted">${ev.reason}</div>
    <div class="mono muted">Peak ${m.peak_mag.toFixed(2)} • Crest ${m.crest_factor.toFixed(1)}× • FFT ${f ? f.dominant_freq_hz.toFixed(0) : "—"} Hz</div>
  `;
  eventLog.prepend(row);
  while (eventLog.children.length > 10) eventLog.lastElementChild.remove();
}

// ---------------- WebSocket Stream ----------------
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
  chipHz.textContent = `${hz} Hz`;
  hwSummary.textContent = `${hz} Hz • ${currentMlState?.active_desk_name || "Home Desk"}`;
  metricGyro.textContent = gyroMag.toFixed(3);
  if (typeof frame.noise_floor === "number") metricNoiseFloor.textContent = frame.noise_floor.toFixed(3);

  if (typeof frame.yaw_deg === "number") {
    renderOrientation({
      current_yaw_deg: frame.yaw_deg,
      reference_yaw_deg: currentMlState?.reference_yaw_deg ?? null,
      delta_yaw_deg: frame.delta_yaw_deg ?? 0,
    });
  }

  const pct = Math.min(100, (mag / 8) * 100);
  energyFill.style.width = `${pct.toFixed(1)}%`;
  energyReadout.textContent = `${mag.toFixed(2)} m/s²`;
  liveMiniEnergy.textContent = `${mag.toFixed(2)} m/s²`;
}

function updateStatus(msg) {
  sensorDot.className = `sdot ${msg.sensor_connected ? "online" : ""}`;
  sensorStatusText.textContent = msg.sensor_connected ? (msg.sensor_source || "Phone Connected") : "Phone Offline";
  if (!msg.sensor_connected) chipHz.textContent = "0 Hz";

  audioDot.className = `sdot ${msg.audio_active ? "accent" : ""}`;
  audioStatusText.textContent = msg.audio_active ? (msg.audio_source || "Mic Live") : "Mic Off";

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
  if (msg.orientation) renderOrientation(msg.orientation);
  if (msg.pairing) renderPairingState(msg.pairing);
}

function connectDashboard() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/dashboard`);
  ws.addEventListener("open", () => {
    serverDot.className = "sdot online";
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
    serverDot.className = "sdot offline";
    serverStatusText.textContent = "Reconnecting…";
    updateStatus({ sensor_connected: false, audio_active: false });
    setTimeout(connectDashboard, 1500);
  });
}

// ---------------- 60 FPS Oscilloscopes ----------------
function drawScope(el, ctx, bx, by, bz, yRange, labels) {
  const w = el.clientWidth, h = el.clientHeight;
  if (w < 10 || h < 10) return;
  const midY = h / 2;

  ctx.fillStyle = "#171614";
  ctx.fillRect(0, 0, w, h);
  ctx.strokeStyle = "#262420";
  ctx.lineWidth = 1;
  for (let i = 1; i < 4; i++) {
    const y = (h / 4) * i;
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
  }
  ctx.strokeStyle = "#3c3832";
  ctx.beginPath(); ctx.moveTo(0, midY); ctx.lineTo(w, midY); ctx.stroke();

  const plot = (buf, color, lw) => {
    ctx.beginPath(); ctx.strokeStyle = color; ctx.lineWidth = lw;
    const scaleY = (h * 0.44) / yRange;
    for (let i = 0; i < BUFFER_SIZE; i++) {
      const idx = (writeIndex + i) % BUFFER_SIZE;
      const x = (i / (BUFFER_SIZE - 1)) * w;
      const y = midY - buf[idx] * scaleY;
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.stroke();
  };
  if (toggleX.checked) plot(bx, "#a8a29e", 1.5);
  if (toggleY.checked) plot(by, "#eab308", 1.5);
  if (toggleZ.checked) plot(bz, "#f05a2b", 2.0);

  if (labels) {
    const unit = viewMode === "accel" ? "m/s²" : "rad/s";
    ctx.fillStyle = "#9a948a";
    ctx.font = "11px Consolas, monospace";
    ctx.fillText(`+${yRange.toFixed(1)} ${unit}`, 10, 17);
    ctx.fillText("0.0", 10, midY - 4);
    ctx.fillText(`-${yRange.toFixed(1)} ${unit}`, 10, h - 8);
  }
}

function renderLoop() {
  const isAccel = viewMode === "accel";
  drawScope(
    seismoCanvas, seismoCtx,
    isAccel ? accelX : gyroX, isAccel ? accelY : gyroY, isAccel ? accelZ : gyroZ,
    isAccel ? 8.0 : 2.0, true
  );
  drawScope(miniSeismoCanvas, miniSeismoCtx, accelX, accelY, accelZ, 6.0, false);
  requestAnimationFrame(renderLoop);
}

connectDashboard();
requestAnimationFrame(renderLoop);

// ---------------- Desktop In-App Updater (Minimal Clean Modal) ----------------
let updatePollTimer = null;
let latestUpdateData = null;

function renderUpdateModal(data) {
  if (!data) return;
  latestUpdateData = data;
  const rel = data.release;
  updCurrentVer.textContent = `v${data.current_version || "—"}`;
  if (rel) {
    updLatestVer.textContent = rel.update_available ? `v${rel.latest_version}` : `v${rel.latest_version} (Up to date)`;
    updSize.textContent = rel.size_mb ? `${rel.size_mb} MB` : "—";
    updDate.textContent = rel.published_date || "—";
    btnDesktopUpdate.classList.toggle("has-update", !!rel.update_available);
    updateBtnLabel.textContent = rel.update_available ? `v${rel.latest_version}` : "Update";
  } else {
    updLatestVer.textContent = "—";
    updSize.textContent = "—";
    updDate.textContent = "—";
  }

  updStatusText.classList.remove("err", "ok");
  if (data.error) {
    updStatusText.textContent = data.error;
    updStatusText.classList.add("err");
  } else {
    updStatusText.textContent = data.message || "Ready";
    if (data.state === "installing" || (rel && !rel.update_available && data.state === "ready")) {
      updStatusText.classList.add("ok");
    }
  }

  const busy = ["checking", "downloading", "verifying", "installing"].includes(data.state);
  updProgressWrap.classList.toggle("hidden", !busy);
  updProgressFill.style.width = `${Math.round((data.progress || (data.state === "checking" ? 0.25 : 0)) * 100)}%`;

  btnRecheckUpdate.disabled = busy;
  if (rel && rel.can_auto_install) {
    btnStartDesktopUpdate.classList.remove("hidden");
    btnStartDesktopUpdate.disabled = busy;
    btnStartDesktopUpdate.textContent = rel.update_available ? "Download & Update" : "Reinstall Verified";
  } else {
    btnStartDesktopUpdate.classList.add("hidden");
  }
}

async function checkDesktopUpdate(silent = false) {
  if (!silent) {
    renderUpdateModal({ ...(latestUpdateData || {}), state: "checking", message: "Checking for updates…", error: null });
  }
  try {
    const res = await fetch("/api/updater/check");
    const data = await res.json();
    renderUpdateModal(data);
  } catch (err) {
    if (!silent) {
      renderUpdateModal({ ...(latestUpdateData || {}), state: "error", error: "Could not reach GitHub Releases." });
    }
  }
}

btnDesktopUpdate.addEventListener("click", () => {
  updateModal.classList.remove("hidden");
  checkDesktopUpdate(false);
});
btnCloseUpdateModal.addEventListener("click", () => updateModal.classList.add("hidden"));
updateModal.addEventListener("click", (e) => {
  if (e.target === updateModal) updateModal.classList.add("hidden");
});
btnRecheckUpdate.addEventListener("click", () => checkDesktopUpdate(false));

btnStartDesktopUpdate.addEventListener("click", async () => {
  const res = await postJson("/api/updater/install", {});
  renderUpdateModal(res);
  if (updatePollTimer) clearInterval(updatePollTimer);
  updatePollTimer = setInterval(async () => {
    try {
      const r = await fetch("/api/updater/status");
      const st = await r.json();
      renderUpdateModal(st);
      if (st.state === "error" || st.state === "ready") {
        clearInterval(updatePollTimer);
        updatePollTimer = null;
      }
    } catch {
      // Server stopped while installing the new version -> wait and reload when back!
      clearInterval(updatePollTimer);
      updatePollTimer = null;
      updStatusText.textContent = "Restarting Seismic Desk with the new version…";
      setTimeout(() => location.reload(), 4500);
    }
  }, 350);
});

// Silent background check shortly after launch
setTimeout(() => checkDesktopUpdate(true), 2500);

// ---------------- Multi-Device Wi-Fi Pairing UI (Full-Screen Gate + Modal) ----------------
let pairGateDismissed = false;

function formatPairCodeInput(inputEl) {
  const clean = inputEl.value.toUpperCase().replace(/[^ABCDEFGHJKLMNPQRSTUVWXYZ23456789]/g, "").slice(0, 8);
  inputEl.value = clean.length > 4 ? `${clean.slice(0, 4)}-${clean.slice(4)}` : clean;
}
gateCodeInput.addEventListener("input", () => formatPairCodeInput(gateCodeInput));
modalCodeInput.addEventListener("input", () => formatPairCodeInput(modalCodeInput));

function updatePairGateVisibility(p) {
  const needGate = !!(p && p.require_pairing !== false && (p.paired_count || 0) === 0 && !pairGateDismissed);
  pairGateScreen.classList.toggle("hidden", !needGate);
  appShell.classList.toggle("hidden", needGate);
  if (!needGate) {
    requestAnimationFrame(resizeAllCanvases);
  }
}

function renderPairingState(p) {
  if (!p) return;
  const req = p.require_pairing !== false;
  const cnt = p.paired_count || 0;
  const devs = p.devices || [];

  pairServerName.textContent = p.server_name || "this computer";
  gatePcName.textContent = `PC: ${p.server_name || "Seismic Desk"}`;
  chkRequirePairing.checked = req;
  pairedCountBadge.textContent = `${cnt} paired`;
  if (cnt > 0) {
    btnPairModal.textContent = `Paired: ${devs[0]?.name || `${cnt} device`}`;
  } else {
    btnPairModal.textContent = req ? "Pair Phone" : "Wi-Fi: Open";
  }

  updatePairGateVisibility(p);

  if (!devs.length) {
    pairedDevicesList.innerHTML = `<div class="empty">No phones paired yet. Enter your phone's 8-character code above.</div>`;
  } else {
    pairedDevicesList.innerHTML = devs
      .map(
        (d) => `
          <div class="paired-row">
            <strong>${d.name || "Android Phone"}</strong>
            <button class="btn btn-small btn-ghost" data-unpair-id="${d.device_id}">Unpair</button>
          </div>
        `
      )
      .join("");
    pairedDevicesList.querySelectorAll("[data-unpair-id]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const res = await postJson("/api/pairing/unpair", { device_id: btn.dataset.unpairId });
        if (res.pairing) {
          if ((res.pairing.paired_count || 0) === 0) pairGateDismissed = false;
          renderPairingState(res.pairing);
          pairModal.classList.add("hidden");
        }
        showToast("Device Unpaired", "Phone removed from this PC", "warn");
      });
    });
  }
}

async function claimPhoneByCode(inputEl, btnEl, statusEl, closeModalOnOk = false) {
  const code = inputEl.value.trim();
  if (code.replace(/-/g, "").length !== 8) {
    statusEl.className = statusEl === gateStatusText ? "pair-gate-status err" : "update-status-line err";
    statusEl.textContent = "Enter all 8 characters shown on your phone (e.g. K7M4-P9X2).";
    return;
  }
  btnEl.disabled = true;
  const origLabel = btnEl.textContent;
  btnEl.textContent = "Connecting…";
  statusEl.className = statusEl === gateStatusText ? "pair-gate-status" : "update-status-line";
  statusEl.textContent = "Reaching your phone on Wi-Fi…";

  try {
    const res = await postJson("/api/pairing/claim", { code });
    if (res.ok && res.paired) {
      inputEl.value = "";
      statusEl.className = statusEl === gateStatusText ? "pair-gate-status ok" : "update-status-line ok";
      statusEl.textContent = `Connected to ${res.device_name}!`;
      if (res.pairing) renderPairingState(res.pairing);
      if (closeModalOnOk) pairModal.classList.add("hidden");
      showToast("Phone Paired", `${res.device_name} is now linked to this PC`, "ok");
    } else {
      statusEl.className = statusEl === gateStatusText ? "pair-gate-status err" : "update-status-line err";
      statusEl.textContent = res.error || "Could not connect to phone. Check the code and Wi-Fi.";
    }
  } catch {
    statusEl.className = statusEl === gateStatusText ? "pair-gate-status err" : "update-status-line err";
    statusEl.textContent = "Server error while pairing. Try again.";
  } finally {
    btnEl.disabled = false;
    btnEl.textContent = origLabel;
  }
}

btnGateConnect.addEventListener("click", () => claimPhoneByCode(gateCodeInput, btnGateConnect, gateStatusText, false));
gateCodeInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") claimPhoneByCode(gateCodeInput, btnGateConnect, gateStatusText, false);
});
btnSkipPairGate.addEventListener("click", () => {
  pairGateDismissed = true;
  pairGateScreen.classList.add("hidden");
  appShell.classList.remove("hidden");
  requestAnimationFrame(resizeAllCanvases);
});

btnModalConnect.addEventListener("click", () => claimPhoneByCode(modalCodeInput, btnModalConnect, modalPairStatus, true));
modalCodeInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") claimPhoneByCode(modalCodeInput, btnModalConnect, modalPairStatus, true);
});

async function loadPairingStatus() {
  try {
    const res = await fetch("/api/pairing/status");
    const data = await res.json();
    if (data.ok && data.pairing) renderPairingState(data.pairing);
  } catch {}
}
loadPairingStatus();

btnPairModal.addEventListener("click", () => {
  modalPairStatus.textContent = "";
  pairModal.classList.remove("hidden");
  loadPairingStatus();
  setTimeout(() => modalCodeInput.focus(), 60);
});
btnClosePairModal.addEventListener("click", () => pairModal.classList.add("hidden"));
pairModal.addEventListener("click", (e) => {
  if (e.target === pairModal) pairModal.classList.add("hidden");
});
chkRequirePairing.addEventListener("change", async () => {
  const res = await postJson("/api/pairing/config", { require_pairing: chkRequirePairing.checked });
  if (res.pairing) renderPairingState(res.pairing);
});
