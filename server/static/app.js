/*
 * Seismic Desk — Lesson 1 Live Seismograph Dashboard
 * ===================================================
 * Connects to ws://<host>/ws/dashboard, stores the last 300 accelerometer
 * samples in a rolling ring buffer, and draws them at 60 FPS on HTML5 Canvas.
 */

const BUFFER_SIZE = 300;   // ~3 seconds of live trace at 100 Hz
const GRAVITY = 9.81;      // Earth's gravity on Z when the phone lies flat
const IMPACT_THRESHOLD = 1.4; // Visual ripple trigger threshold (m/s^2)

// Rolling buffers for our three axes
const traceX = new Float32Array(BUFFER_SIZE);
const traceY = new Float32Array(BUFFER_SIZE);
const traceZ = new Float32Array(BUFFER_SIZE); // Stores dynamic Z (az - GRAVITY)
let writeIndex = 0;
let isPaused = false;
let lastRippleTime = 0;

// DOM references
const canvas = document.getElementById("seismoCanvas");
const ctx = canvas.getContext("2d");

const serverPill = document.getElementById("serverPill");
const serverStatusText = document.getElementById("serverStatusText");
const sensorPill = document.getElementById("sensorPill");
const sensorStatusText = document.getElementById("sensorStatusText");
const pulseDot = document.getElementById("pulseDot");

const metricHz = document.getElementById("metricHz");
const metricDeltaZ = document.getElementById("metricDeltaZ");
const metricMag = document.getElementById("metricMag");
const metricEvent = document.getElementById("metricEvent");

const energyFill = document.getElementById("energyFill");
const energyReadout = document.getElementById("energyReadout");

const toggleX = document.getElementById("toggleX");
const toggleY = document.getElementById("toggleY");
const toggleZ = document.getElementById("toggleZ");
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

// Controls
btnPause.addEventListener("click", () => {
  isPaused = !isPaused;
  btnPause.textContent = isPaused ? "Resume" : "Pause";
});

btnClear.addEventListener("click", () => {
  traceX.fill(0);
  traceY.fill(0);
  traceZ.fill(0);
  metricEvent.textContent = "Idle";
});

// Trigger desk surface visual feedback when a knock/impact arrives
function triggerVisualImpact(label, zone) {
  const now = performance.now();
  if (label) {
    metricEvent.textContent = label;
  }

  // Throttle ripple animation so a single ringing knock triggers one clean wave
  if (now - lastRippleTime < 220) return;
  lastRippleTime = now;

  pulseDot.classList.add("spike");
  phoneOutline.classList.add("vibrate");
  setTimeout(() => {
    pulseDot.classList.remove("spike");
    phoneOutline.classList.remove("vibrate");
  }, 180);

  deskRipple.classList.remove("animate");
  void deskRipple.offsetWidth; // Restart CSS animation
  deskRipple.classList.add("animate");

  const targetZone = zoneEls[zone] || zoneEls.center;
  targetZone.classList.add("active");
  setTimeout(() => targetZone.classList.remove("active"), 380);
}

// Push a new incoming sample into the rolling circular buffer
function pushSample(frame) {
  const dx = frame.ax;
  const dy = frame.ay;
  const dz = frame.az - GRAVITY;
  const mag = Math.sqrt(dx * dx + dy * dy + dz * dz);

  if (!isPaused) {
    traceX[writeIndex] = dx;
    traceY[writeIndex] = dy;
    traceZ[writeIndex] = dz;
    writeIndex = (writeIndex + 1) % BUFFER_SIZE;
  }

  // Update telemetry readouts
  metricHz.textContent = Math.round(frame.hz || 0);
  metricDeltaZ.textContent = (dz >= 0 ? "+" : "") + dz.toFixed(2);
  metricMag.textContent = mag.toFixed(2);

  // Update energy bar (clamped to 12 m/s^2 for visual clarity)
  const energyPct = Math.min(100, (mag / 12) * 100);
  energyFill.style.width = `${energyPct.toFixed(1)}%`;
  energyReadout.textContent = `${mag.toFixed(2)} m/s²`;

  // Highlight simulator event or strong physical impulse
  if (frame.sim_event) {
    triggerVisualImpact(frame.sim_event.label, frame.sim_event.zone);
  } else if (mag >= IMPACT_THRESHOLD) {
    triggerVisualImpact(`Impact (${mag.toFixed(1)} m/s²)`, "center");
  }
}

function updateSensorStatus(connected, source) {
  if (connected) {
    sensorPill.classList.add("online");
    sensorPill.classList.remove("offline");
    sensorStatusText.textContent = `Sensor: ${source || "Connected"}`;
  } else {
    sensorPill.classList.remove("online");
    sensorStatusText.textContent = "No Sensor Connected";
    metricHz.textContent = "0";
  }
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

// Draw a single axis trace from oldest sample (left) to newest sample (right)
function drawTrace(buffer, color, width, height, yRange) {
  ctx.beginPath();
  ctx.strokeStyle = color;
  ctx.lineWidth = 2;

  const midY = height / 2;
  const scaleY = (height * 0.44) / yRange;

  for (let i = 0; i < BUFFER_SIZE; i++) {
    // Read oldest -> newest across the circular buffer
    const idx = (writeIndex + i) % BUFFER_SIZE;
    const x = (i / (BUFFER_SIZE - 1)) * width;
    const y = midY - buffer[idx] * scaleY;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.stroke();
}

// 60 FPS animation loop
function renderLoop() {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  const midY = height / 2;

  // Clear background
  ctx.fillStyle = "#070b13";
  ctx.fillRect(0, 0, width, height);

  // Subtle oscilloscope grid
  ctx.strokeStyle = "#141f31";
  ctx.lineWidth = 1;
  const hLines = 6;
  for (let i = 1; i < hLines; i++) {
    const y = (height / hLines) * i;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
    ctx.stroke();
  }
  const vLines = 10;
  for (let i = 1; i < vLines; i++) {
    const x = (width / vLines) * i;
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

  // Scale label (+/- 10 m/s^2)
  const yRange = 10.0;
  ctx.fillStyle = "#647a9c";
  ctx.font = "11px Consolas, monospace";
  ctx.fillText(`+${yRange.toFixed(0)} m/s²`, 10, 18);
  ctx.fillText("0.0", 10, midY - 5);
  ctx.fillText(`-${yRange.toFixed(0)} m/s²`, 10, height - 10);

  // Draw active axes
  if (toggleX.checked) drawTrace(traceX, "#38bdf8", width, height, yRange);
  if (toggleY.checked) drawTrace(traceY, "#fbbf24", width, height, yRange);
  if (toggleZ.checked) drawTrace(traceZ, "#34d399", width, height, yRange);

  requestAnimationFrame(renderLoop);
}

connectDashboard();
requestAnimationFrame(renderLoop);
