/*
 * Seismic Desk — Lesson 2 Live Seismograph Dashboard
 * ===================================================
 * Upgrades over Lesson 1:
 *  - Auto-tare baseline calibration (cancels gravity + Redmi Note 8 Pro camera-bump tilt!)
 *  - Accelerometer AND Gyroscope live waveforms + telemetry
 *  - Auto-detected Wi-Fi LAN IP & one-click Copy URL for Sensor Logger
 */

const BUFFER_SIZE = 300;       // ~3 seconds of live trace at 100 Hz
const IMPACT_THRESHOLD = 1.2;  // Visual ripple trigger threshold (m/s^2)
const TARE_SAMPLES = 25;       // Number of resting samples averaged when taring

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
let lastRippleTime = 0;

// Resting gravity/tilt baseline (auto-calibrated when a sensor connects or Tare is clicked)
let baseline = { x: 0.0, y: 0.0, z: 9.81 };
let tareRemaining = TARE_SAMPLES;
let tareSum = { x: 0.0, y: 0.0, z: 0.0 };

// DOM references
const canvas = document.getElementById("seismoCanvas");
const ctx = canvas.getContext("2d");

const setupPanel = document.getElementById("setupPanel");
const btnToggleSetup = document.getElementById("btnToggleSetup");
const lanIpBadge = document.getElementById("lanIpBadge");
const udpTargetDisplay = document.getElementById("udpTargetDisplay");
const btnCopyIp = document.getElementById("btnCopyIp");
let detectedLanIp = "127.0.0.1";

const serverPill = document.getElementById("serverPill");
const serverStatusText = document.getElementById("serverStatusText");
const sensorPill = document.getElementById("sensorPill");
const sensorStatusText = document.getElementById("sensorStatusText");
const pulseDot = document.getElementById("pulseDot");

const metricHz = document.getElementById("metricHz");
const metricDeltaZ = document.getElementById("metricDeltaZ");
const metricMag = document.getElementById("metricMag");
const metricGyro = document.getElementById("metricGyro");
const metricEvent = document.getElementById("metricEvent");

const chartTitle = document.getElementById("chartTitle");
const baselineHint = document.getElementById("baselineHint");
const energyFill = document.getElementById("energyFill");
const energyReadout = document.getElementById("energyReadout");

const modeAccel = document.getElementById("modeAccel");
const modeGyro = document.getElementById("modeGyro");
const toggleX = document.getElementById("toggleX");
const toggleY = document.getElementById("toggleY");
const toggleZ = document.getElementById("toggleZ");
const btnTare = document.getElementById("btnTare");
const btnPause = document.getElementById("btnPause");
const btnClear = document.getElementById("btnClear");

const phoneOutline = document.getElementById("phoneOutline");
const deskRipple = document.getElementById("deskRipple");
const zoneEls = {
  left: document.getElementById("zoneLeft"),
  center: document.getElementById("zoneCenter"),
  right: document.getElementById("zoneRight"),
};

// Keep Canvas sharp on HiDPI / Retina Windows displays
function resizeCanvas() {
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.floor(rect.width * dpr);
  canvas.height = Math.floor(rect.height * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}
window.addEventListener("resize", resizeCanvas);
resizeCanvas();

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

// Start a fresh resting baseline calibration (cancels gravity + camera-bump tilt)
function startTare() {
  tareRemaining = TARE_SAMPLES;
  tareSum = { x: 0.0, y: 0.0, z: 0.0 };
  baselineHint.textContent = "Calibrating resting desk baseline… keep desk still for 0.3s";
}

btnTare.addEventListener("click", startTare);

// Switch between Accelerometer and Gyroscope canvas modes
function setViewMode(mode) {
  viewMode = mode;
  modeAccel.classList.toggle("active", mode === "accel");
  modeGyro.classList.toggle("active", mode === "gyro");
  chartTitle.textContent =
    mode === "accel"
      ? "3-Axis Accelerometer Seismograph (m/s²)"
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
  metricEvent.textContent = "Idle";
});

// Visual desk impact feedback
function triggerVisualImpact(label, zone) {
  const now = performance.now();
  if (label) {
    metricEvent.textContent = label;
  }

  if (now - lastRippleTime < 220) return;
  lastRippleTime = now;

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

// Push an incoming sensor frame into our circular buffers
function pushSample(frame) {
  // Auto-tare collects the first TARE_SAMPLES frames to lock in resting gravity + tilt
  if (tareRemaining > 0) {
    tareSum.x += frame.ax;
    tareSum.y += frame.ay;
    tareSum.z += frame.az;
    tareRemaining -= 1;

    if (tareRemaining === 0) {
      baseline = {
        x: tareSum.x / TARE_SAMPLES,
        y: tareSum.y / TARE_SAMPLES,
        z: tareSum.z / TARE_SAMPLES,
      };
      baselineHint.textContent =
        `Resting baseline locked: (${baseline.x.toFixed(2)}, ${baseline.y.toFixed(2)}, ${baseline.z.toFixed(2)}) m/s² — gravity & tilt removed.`;
    }
  }

  const dx = frame.ax - baseline.x;
  const dy = frame.ay - baseline.y;
  const dz = frame.az - baseline.z;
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

  // Update telemetry readouts
  metricHz.textContent = Math.round(frame.hz || 0);
  metricDeltaZ.textContent = (dz >= 0 ? "+" : "") + dz.toFixed(2);
  metricMag.textContent = mag.toFixed(2);
  metricGyro.textContent = gyroMag.toFixed(3);

  const energyPct = Math.min(100, (mag / 10) * 100);
  energyFill.style.width = `${energyPct.toFixed(1)}%`;
  energyReadout.textContent = `${mag.toFixed(2)} m/s²`;

  if (frame.sim_event) {
    triggerVisualImpact(frame.sim_event.label, frame.sim_event.zone);
  } else if (tareRemaining === 0 && mag >= IMPACT_THRESHOLD) {
    triggerVisualImpact(`Knock (${mag.toFixed(1)} m/s²)`, "center");
  }
}

let wasSensorConnected = false;

function updateSensorStatus(connected, source) {
  if (connected) {
    sensorPill.classList.add("online");
    sensorPill.classList.remove("offline");
    sensorStatusText.textContent = `Sensor: ${source || "Connected"}`;
    // Auto-tare whenever a new phone/sensor starts streaming
    if (!wasSensorConnected) {
      startTare();
    }
  } else {
    sensorPill.classList.remove("online");
    sensorStatusText.textContent = "No Sensor Connected";
    metricHz.textContent = "0";
  }
  wasSensorConnected = connected;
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
    } else if (msg.type === "status") {
      updateSensorStatus(msg.sensor_connected, msg.sensor_source);
    }
  });

  ws.addEventListener("close", () => {
    serverPill.classList.remove("online");
    serverPill.classList.add("offline");
    serverStatusText.textContent = "Reconnecting…";
    updateSensorStatus(false, null);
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

  // Oscilloscope grid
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

  // Center zero line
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
