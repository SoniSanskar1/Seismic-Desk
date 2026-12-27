package com.seismicdesk.console

import android.annotation.SuppressLint
import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Handler
import android.os.HandlerThread
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.util.Locale
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

data class DiscoveredComputer(
    val serverId: String,
    val hostIp: String,
    val hostName: String,
    val pairingRequired: Boolean = true,
)

data class PairResult(
    val ok: Boolean,
    val serverId: String = "",
    val serverName: String = "",
    val token: String = "",
    val error: String = "",
)

data class ConsoleUiState(
    val isStreaming: Boolean = false,
    val imuHz: Int = 0,
    val micMode: String = "Mic Off",
    val isStereoMic: Boolean = false,
    val audioRms: Float = 0f,
    val audioCentroidHz: Int = 0,
    val lrBalance: Float = 0f,
    val itdSamples: Float = 0f,
    val serverConnected: Boolean = false,
    val lastPredictionLabel: String = "Ready",
    val lastPredictionZone: String = "center",
    val lastConfidencePct: Int = 0,
    val lastActionText: String = "",
    val statusMessage: String = "Lay phone flat on desk & tap START",
    // Phone-side Desk Setup & Zero-IP Auto-Discovery state
    val recordingLabel: String? = null,
    val sampleCounts: Map<String, Int> = mapOf("left" to 0, "center" to 0, "right" to 0, "ignore" to 0),
    val canSaveDesk: Boolean = false,
    val isDeskReady: Boolean = false,
    val deskAccuracyPct: Int? = null,
    val discoveredInfo: String? = null,
    val actionsArmed: Boolean = false,
    val actionsIgnored: Boolean = false,
    // Live phone desk orientation (0..360°) for Portrait / Landscape / any-angle auto-alignment
    val phoneYawDeg: Float? = null,
    val deskRefYawDeg: Float? = null,
    val deltaYawDeg: Float = 0f,
    // Pairing enforcement feedback when server rejects an unpaired connection
    val pairingRejected: Boolean = false,
)

/**
 * Core hardware streaming engine for the Redmi Note 8 Pro:
 *  1. Raw Accelerometer + Gyroscope at SENSOR_DELAY_FASTEST (200–400 Hz) -> UDP port 5555
 *  2. 48 kHz Dual-Mic Stereo AudioRecord -> DualMicAnalyzer -> ws://<ip>:8000/ws/audio
 *  3. Live Desk Prediction feedback -> ws://<ip>:8000/ws/dashboard
 */
class SeismicStreamer(
    context: Context,
    private val _state: MutableStateFlow<ConsoleUiState> = MutableStateFlow(ConsoleUiState()),
) : SensorEventListener {

    private val sensorManager = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
    private val accelSensor: Sensor? = sensorManager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
    private val gyroSensor: Sensor? = sensorManager.getDefaultSensor(Sensor.TYPE_GYROSCOPE)
    // Prefer 6-axis GAME_ROTATION_VECTOR (Gyro + Accel, ZERO magnetometer!) so sliding the phone
    // near monitors, laptops, metal desk frames, or mechanical keyboard steel plates NEVER causes
    // magnetic compass drift or Left<->Right swaps!
    private val rotationSensor: Sensor? =
        sensorManager.getDefaultSensor(Sensor.TYPE_GAME_ROTATION_VECTOR)
            ?: sensorManager.getDefaultSensor(Sensor.TYPE_ROTATION_VECTOR)

    val state: StateFlow<ConsoleUiState> = _state.asStateFlow()

    private val running = AtomicBoolean(false)
    private val packetsThisSec = AtomicInteger(0)

    @Volatile private var latestGx = 0f
    @Volatile private var latestGy = 0f
    @Volatile private var latestGz = 0f
    @Volatile private var latestYawDeg: Float? = null
    private var smoothYawSin = 0.0
    private var smoothYawCos = 1.0
    private var yawInitialized = false
    private val rotMatrix = FloatArray(9)
    private val oriAngles = FloatArray(3)

    private var sensorThread: HandlerThread? = null
    private var udpExecutor = Executors.newSingleThreadExecutor()
    private var udpSocket: DatagramSocket? = null
    private var targetAddr: InetAddress? = null
    private var targetUdpPort: Int = 5555

    private var audioThread: Thread? = null
    private var hzThread: Thread? = null

    private val httpClient = OkHttpClient.Builder()
        .pingInterval(15, TimeUnit.SECONDS)
        .connectTimeout(4, TimeUnit.SECONDS)
        .build()

    @Volatile private var audioWs: WebSocket? = null
    @Volatile private var dashboardWs: WebSocket? = null
    @Volatile private var activePairToken: String = ""

    fun start(
        hostIp: String,
        httpPort: Int = 8000,
        udpPort: Int = 5555,
        enableMic: Boolean,
        pairToken: String = "",
    ) {
        if (running.getAndSet(true)) return

        targetUdpPort = udpPort
        activePairToken = pairToken.trim()
        packetsThisSec.set(0)
        _state.update {
            it.copy(
                isStreaming = true,
                pairingRejected = false,
                statusMessage = "Streaming fastest IMU + Dual-Mic to $hostIp…",
                lastPredictionLabel = "Listening…",
                lastActionText = "",
            )
        }

        // Open UDP socket off UI thread
        udpExecutor.execute {
            try {
                targetAddr = InetAddress.getByName(hostIp.trim())
                udpSocket = DatagramSocket()
            } catch (e: Exception) {
                _state.update { it.copy(statusMessage = "UDP error: ${e.message}") }
            }
        }

        // 1. Register IMU sensors at maximum hardware rate (SENSOR_DELAY_FASTEST) on HandlerThread
        val ht = HandlerThread("SeismicImuThread").apply { start() }
        sensorThread = ht
        val handler = Handler(ht.looper)

        accelSensor?.let {
            sensorManager.registerListener(this, it, SensorManager.SENSOR_DELAY_FASTEST, handler)
        }
        gyroSensor?.let {
            sensorManager.registerListener(this, it, SensorManager.SENSOR_DELAY_FASTEST, handler)
        }
        yawInitialized = false
        latestYawDeg = null
        rotationSensor?.let {
            sensorManager.registerListener(this, it, SensorManager.SENSOR_DELAY_GAME, handler)
        }

        // 2. Connect WebSockets for Dual-Mic audio stream + live prediction feedback
        connectDashboardSocket(hostIp.trim(), httpPort)
        if (enableMic) {
            connectAudioSocket(hostIp.trim(), httpPort)
            startDualMicThread()
        } else {
            _state.update { it.copy(micMode = "Mic Permission Needed", isStereoMic = false) }
        }

        // 3. 1-second Hz counter thread
        hzThread = Thread {
            while (running.get()) {
                try {
                    Thread.sleep(1000)
                } catch (_: InterruptedException) {
                    break
                }
                val hz = packetsThisSec.getAndSet(0)
                val yaw = latestYawDeg
                _state.update { it.copy(imuHz = hz, phoneYawDeg = yaw ?: it.phoneYawDeg) }
            }
        }.apply { start() }
    }

    fun stop() {
        if (!running.getAndSet(false)) return

        sensorManager.unregisterListener(this)
        sensorThread?.quitSafely()
        sensorThread = null

        audioThread?.interrupt()
        audioThread = null
        hzThread?.interrupt()
        hzThread = null

        audioWs?.close(1000, "Stopped")
        audioWs = null
        dashboardWs?.close(1000, "Stopped")
        dashboardWs = null

        udpExecutor.execute {
            udpSocket?.close()
            udpSocket = null
        }

        _state.update {
            it.copy(
                isStreaming = false,
                imuHz = 0,
                serverConnected = false,
                micMode = "Mic Off",
                audioRms = 0f,
                statusMessage = "Stopped — tap START to resume",
            )
        }
    }

    override fun onSensorChanged(event: SensorEvent) {
        if (!running.get()) return
        when (event.sensor.type) {
            Sensor.TYPE_ROTATION_VECTOR, Sensor.TYPE_GAME_ROTATION_VECTOR -> {
                SensorManager.getRotationMatrixFromVector(rotMatrix, event.values)
                SensorManager.getOrientation(rotMatrix, oriAngles)
                val rawRad = oriAngles[0].toDouble() // Azimuth clockwise from North in [-pi, pi]
                val s = kotlin.math.sin(rawRad)
                val c = kotlin.math.cos(rawRad)
                if (!yawInitialized) {
                    smoothYawSin = s
                    smoothYawCos = c
                    yawInitialized = true
                } else {
                    // Snappy circular EMA keeps desk heading responsive (~150 ms) & wrap-safe around 0°/360°
                    smoothYawSin = 0.72 * smoothYawSin + 0.28 * s
                    smoothYawCos = 0.72 * smoothYawCos + 0.28 * c
                }
                var deg = Math.toDegrees(kotlin.math.atan2(smoothYawSin, smoothYawCos))
                if (deg < 0.0) deg += 360.0
                latestYawDeg = deg.toFloat()
            }
            Sensor.TYPE_GYROSCOPE -> {
                latestGx = event.values[0]
                latestGy = event.values[1]
                latestGz = event.values[2]
            }
            Sensor.TYPE_ACCELEROMETER -> {
                val ax = event.values[0]
                val ay = event.values[1]
                val az = event.values[2]
                val gx = latestGx
                val gy = latestGy
                val gz = latestGz
                val yaw = latestYawDeg
                val ts = System.currentTimeMillis()

                packetsThisSec.incrementAndGet()

                // Compact native UDP line parsed directly by server/main.py:
                //   SD,[<token>,]ts,ax,ay,az,gx,gy,gz[,yaw_deg]
                val tok = activePairToken
                val prefix = if (tok.isNotEmpty()) "SD,$tok," else "SD,"
                val line = if (yaw != null) {
                    String.format(
                        Locale.US,
                        "%s%d,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,%.1f\n",
                        prefix, ts, ax, ay, az, gx, gy, gz, yaw
                    )
                } else {
                    String.format(
                        Locale.US,
                        "%s%d,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f\n",
                        prefix, ts, ax, ay, az, gx, gy, gz
                    )
                }
                udpExecutor.execute {
                    val sock = udpSocket ?: return@execute
                    val addr = targetAddr ?: return@execute
                    try {
                        val bytes = line.toByteArray(Charsets.UTF_8)
                        sock.send(DatagramPacket(bytes, bytes.size, addr, targetUdpPort))
                    } catch (_: Exception) {
                        // Drop single UDP packet silently on transient Wi-Fi hiccup
                    }
                }
            }
        }
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit

    private fun wsQuery(): String {
        val tok = activePairToken
        return if (tok.isNotEmpty()) "?token=$tok" else ""
    }

    private fun connectAudioSocket(hostIp: String, httpPort: Int) {
        val req = Request.Builder().url("ws://$hostIp:$httpPort/ws/audio${wsQuery()}").build()
        audioWs = httpClient.newWebSocket(req, object : WebSocketListener() {
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                _state.update { it.copy(statusMessage = "Audio WS retrying (${t.message ?: "offline"})") }
            }
        })
    }

    private fun connectDashboardSocket(hostIp: String, httpPort: Int) {
        val req = Request.Builder().url("ws://$hostIp:$httpPort/ws/dashboard${wsQuery()}").build()
        dashboardWs = httpClient.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                _state.update {
                    it.copy(
                        serverConnected = true,
                        pairingRejected = false,
                        statusMessage = "Connected to Seismic Server ($hostIp)",
                    )
                }
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                if (!text.contains("\"impact_event\"") && !text.contains("\"gesture_event\"") && !text.contains("\"status\"")) return
                try {
                    val msg = JSONObject(text)
                    val msgType = msg.optString("type")

                    if (msgType == "status") {
                        val ml = msg.optJSONObject("ml")
                        val acts = msg.optJSONObject("actions")
                        val ori = msg.optJSONObject("orientation")
                        val recLbl = if (ml == null || ml.isNull("recording_label")) null else ml.optString("recording_label")
                        val countsObj = ml?.optJSONObject("counts")
                        val countsMap = mutableMapOf<String, Int>()
                        if (countsObj != null) {
                            val keys = countsObj.keys()
                            while (keys.hasNext()) {
                                val k = keys.next()
                                countsMap[k] = countsObj.optInt(k, 0)
                            }
                        }
                        val accPct = if (ml == null || ml.isNull("cv_accuracy")) null else (ml.optDouble("cv_accuracy", 0.0) * 100.0).toInt()
                        val refYaw = if (ori == null || ori.isNull("reference_yaw_deg")) null else ori.optDouble("reference_yaw_deg").toFloat()
                        val curYaw = if (ori == null || ori.isNull("current_yaw_deg")) latestYawDeg else ori.optDouble("current_yaw_deg").toFloat()
                        val deltaYaw = ori?.optDouble("delta_yaw_deg", 0.0)?.toFloat() ?: 0f
                        _state.update {
                            it.copy(
                                recordingLabel = recLbl,
                                sampleCounts = if (countsMap.isNotEmpty()) countsMap else it.sampleCounts,
                                canSaveDesk = ml?.optBoolean("can_train", it.canSaveDesk) ?: it.canSaveDesk,
                                isDeskReady = ml?.optBoolean("is_trained", it.isDeskReady) ?: it.isDeskReady,
                                deskAccuracyPct = accPct ?: it.deskAccuracyPct,
                                actionsArmed = acts?.optBoolean("armed", it.actionsArmed) ?: it.actionsArmed,
                                actionsIgnored = acts?.optBoolean("actions_ignored", it.actionsIgnored) ?: it.actionsIgnored,
                                phoneYawDeg = curYaw ?: it.phoneYawDeg,
                                deskRefYawDeg = refYaw,
                                deltaYawDeg = deltaYaw,
                            )
                        }
                        return
                    }

                    if (msgType == "gesture_event") {
                        val label = msg.optString("label", "impact")
                        val count = msg.optInt("count", 1)
                        val zone = msg.optString("zone", "center")
                        val confPct = (msg.optDouble("confidence", 1.0) * 100.0).toInt()
                        val act = msg.optJSONObject("action")
                        val mult = if (count >= 2) " ${count}×" else ""
                        val actionText = if (act != null && act.optBoolean("fired", false)) {
                            "PC: ${act.optString("action_label", "")}"
                        } else {
                            ""
                        }
                        val toggledIgnore = act?.optBoolean("toggled_ignore", false) == true
                        _state.update {
                            it.copy(
                                lastPredictionLabel = "${label.uppercase()}$mult",
                                lastPredictionZone = zone,
                                lastConfidencePct = confPct,
                                lastActionText = actionText,
                                actionsIgnored = if (toggledIgnore) act!!.optBoolean("actions_ignored", it.actionsIgnored) else it.actionsIgnored,
                            )
                        }
                        return
                    }

                    if (msgType != "impact_event") return
                    val pred = msg.optJSONObject("prediction") ?: return
                    val combo = msg.optJSONObject("combo")
                    val label = pred.optString("label", "impact")
                    val confPct = (pred.optDouble("confidence", 0.0) * 100.0).toInt()
                    val zone = pred.optString("zone", "center")

                    val niceTitle = when {
                        pred.optBoolean("ood_rejected", false) -> "IGNORED (Unknown)"
                        pred.optBoolean("ignored", false) -> "IGNORED (Noise)"
                        combo != null && combo.optString("state") == "collecting" -> {
                            "${label.uppercase()} (${combo.optInt("count", 1)}/${combo.optInt("max_taps", 2)}…)"
                        }
                        pred.optBoolean("accepted_hit", false) -> label.uppercase()
                        else -> "UNCERTAIN"
                    }

                    _state.update {
                        it.copy(
                            lastPredictionLabel = niceTitle,
                            lastPredictionZone = zone,
                            lastConfidencePct = confPct,
                        )
                    }
                } catch (_: Exception) {
                    // Ignore malformed messages
                }
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                if (code == 4401) {
                    _state.update {
                        it.copy(
                            serverConnected = false,
                            pairingRejected = true,
                            statusMessage = "Pairing required — enter the 4-digit PIN shown on this PC",
                        )
                    }
                } else {
                    _state.update { it.copy(serverConnected = false) }
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                _state.update { it.copy(serverConnected = false, statusMessage = "Check laptop IP ($hostIp) & Wi-Fi") }
            }
        })
    }

    @SuppressLint("MissingPermission")
    private fun startDualMicThread() {
        audioThread = Thread {
            val sampleRate = 48000
            // Try CAMCORDER Stereo first: on Redmi Note 8 Pro (MIUI), this opens Top + Bottom dual mics!
            val candidates = listOf(
                Triple(MediaRecorder.AudioSource.CAMCORDER, AudioFormat.CHANNEL_IN_STEREO, "Dual-Mic Stereo 48kHz"),
                Triple(MediaRecorder.AudioSource.UNPROCESSED, AudioFormat.CHANNEL_IN_STEREO, "Unprocessed Stereo 48kHz"),
                Triple(MediaRecorder.AudioSource.MIC, AudioFormat.CHANNEL_IN_STEREO, "Mic Stereo 48kHz"),
                Triple(MediaRecorder.AudioSource.MIC, AudioFormat.CHANNEL_IN_MONO, "Mono Mic 48kHz"),
            )

            var recorder: AudioRecord? = null
            var isStereo = false
            var label = "Mic Off"

            for ((src, chCfg, name) in candidates) {
                val minBuf = AudioRecord.getMinBufferSize(sampleRate, chCfg, AudioFormat.ENCODING_PCM_16BIT)
                if (minBuf <= 0) continue
                val rec = try {
                    AudioRecord(src, sampleRate, chCfg, AudioFormat.ENCODING_PCM_16BIT, maxOf(minBuf * 2, 8192))
                } catch (_: Exception) {
                    null
                }
                if (rec != null && rec.state == AudioRecord.STATE_INITIALIZED) {
                    recorder = rec
                    isStereo = (chCfg == AudioFormat.CHANNEL_IN_STEREO)
                    label = name
                    break
                } else {
                    rec?.release()
                }
            }

            if (recorder == null) {
                _state.update { it.copy(micMode = "Mic Unavailable", isStereoMic = false) }
                return@Thread
            }

            _state.update { it.copy(micMode = label, isStereoMic = isStereo) }
            val chunkShorts = if (isStereo) 4096 else 2048 // 2048 frames ≈ 42.6 ms (~23 Hz updates)
            val pcm = ShortArray(chunkShorts)

            try {
                recorder.startRecording()
                while (running.get() && !Thread.currentThread().isInterrupted) {
                    val read = recorder.read(pcm, 0, pcm.size)
                    if (read <= 0) continue

                    val feat = DualMicAnalyzer.analyze(pcm, read, sampleRate, isStereo)
                    _state.update {
                        it.copy(
                            audioRms = feat.rms,
                            audioCentroidHz = feat.centroidHz.toInt(),
                            lrBalance = feat.lrDiff,
                            itdSamples = feat.itdSamples,
                        )
                    }

                    val json = JSONObject().apply {
                        put("rms", feat.rms.toDouble())
                        put("centroid_hz", feat.centroidHz.toDouble())
                        put("low_ratio", feat.lowRatio.toDouble())
                        put("mid_ratio", feat.midRatio.toDouble())
                        put("high_ratio", feat.highRatio.toDouble())
                        put("lr_diff", feat.lrDiff.toDouble())
                        put("itd_samples", feat.itdSamples.toDouble())
                        put("source", if (isStereo) "redmi-dual-mic" else "redmi-mono-mic")
                    }.toString()

                    audioWs?.send(json)
                }
            } catch (_: Exception) {
                // Clean exit on stop
            } finally {
                try {
                    recorder.stop()
                } catch (_: Exception) {
                }
                recorder.release()
            }
        }.apply { start() }
    }

    companion object {
        private val JSON_MEDIA = "application/json; charset=utf-8".toMediaType()
        private val sharedHttp = OkHttpClient.Builder()
            .connectTimeout(3, TimeUnit.SECONDS)
            .readTimeout(5, TimeUnit.SECONDS)
            .build()

        /**
         * Broadcasts a discovery probe on UDP 5556 and collects ALL Seismic Desk computers
         * replying on the same Wi-Fi (so users can pick their own PC without cross-talk!).
         */
        fun discoverServers(onComplete: (List<DiscoveredComputer>) -> Unit) {
            Thread {
                val found = LinkedHashMap<String, DiscoveredComputer>()
                var sock: DatagramSocket? = null
                try {
                    sock = DatagramSocket(null).apply {
                        reuseAddress = true
                        broadcast = true
                        soTimeout = 450
                        bind(InetSocketAddress(0))
                    }
                    val probe = "SEISMIC_DISCOVER".toByteArray(Charsets.UTF_8)
                    val pkt = DatagramPacket(probe, probe.size, InetAddress.getByName("255.255.255.255"), 5556)
                    sock.send(pkt)

                    val deadline = System.currentTimeMillis() + 1600L
                    val buf = ByteArray(1024)
                    while (System.currentTimeMillis() < deadline) {
                        try {
                            val resp = DatagramPacket(buf, buf.size)
                            sock.receive(resp)
                            val body = String(resp.data, 0, resp.length, Charsets.UTF_8)
                            val json = JSONObject(body)
                            if (json.optString("app") == "SeismicDesk") {
                                val ip = json.optString("host").ifBlank { resp.address.hostAddress ?: "" }
                                val hostName = json.optString("hostname", "Computer")
                                val sid = json.optString("server_id", "").ifBlank { ip }
                                val reqPair = json.optBoolean("pairing_required", true)
                                if (ip.isNotBlank()) {
                                    found[sid] = DiscoveredComputer(sid, ip, hostName, reqPair)
                                }
                            }
                        } catch (_: Exception) {
                            // Short receive timeout chunk -> continue until 1.6s window ends
                        }
                    }
                } catch (_: Exception) {
                    // Offline or broadcast blocked
                } finally {
                    sock?.close()
                }
                onComplete(found.values.toList())
            }.start()
        }

        /** Pair this phone with a specific PC using the 4-digit PIN displayed on that PC. */
        fun pairWithServer(
            hostIp: String,
            pin: String,
            deviceId: String,
            deviceName: String,
            onResult: (PairResult) -> Unit,
        ) {
            Thread {
                try {
                    val bodyJson = JSONObject().apply {
                        put("pin", pin.trim())
                        put("device_id", deviceId)
                        put("device_name", deviceName)
                    }.toString()
                    val req = Request.Builder()
                        .url("http://${hostIp.trim()}:8000/api/pair")
                        .post(bodyJson.toRequestBody(JSON_MEDIA))
                        .build()
                    sharedHttp.newCall(req).execute().use { resp ->
                        val body = resp.body?.string() ?: "{}"
                        val obj = JSONObject(body)
                        if (resp.isSuccessful && obj.optBoolean("ok", false)) {
                            onResult(
                                PairResult(
                                    ok = true,
                                    serverId = obj.optString("server_id", ""),
                                    serverName = obj.optString("server_name", hostIp),
                                    token = obj.optString("token", ""),
                                )
                            )
                        } else {
                            onResult(PairResult(ok = false, error = obj.optString("error", "Pairing failed (HTTP ${resp.code})")))
                        }
                    }
                } catch (e: Exception) {
                    onResult(PairResult(ok = false, error = e.message ?: "Could not reach computer"))
                }
            }.start()
        }

        /** Phone-side API helper (includes X-Seismic-Token for paired device isolation). */
        fun postApi(
            hostIp: String,
            path: String,
            jsonBody: String = "{}",
            token: String = "",
            onResult: ((Boolean, String) -> Unit)? = null,
        ) {
            Thread {
                try {
                    val builder = Request.Builder()
                        .url("http://${hostIp.trim()}:8000$path")
                        .post(jsonBody.toRequestBody(JSON_MEDIA))
                    if (token.isNotBlank()) {
                        builder.header("X-Seismic-Token", token.trim())
                    }
                    sharedHttp.newCall(builder.build()).execute().use { resp ->
                        val body = resp.body?.string() ?: "{}"
                        val ok = resp.isSuccessful && JSONObject(body).optBoolean("ok", true)
                        onResult?.invoke(ok, body)
                    }
                } catch (e: Exception) {
                    onResult?.invoke(false, e.message ?: "Network error")
                }
            }.start()
        }
    }
}
