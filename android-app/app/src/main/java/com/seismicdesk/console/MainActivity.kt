package com.seismicdesk.console

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        setContent {
            MaterialTheme(
                colorScheme = darkColorScheme(
                    background = Color(0xFF090E17),
                    surface = Color(0xFF111827),
                    primary = Color(0xFF34D399),
                    secondary = Color(0xFF38BDF8),
                )
            ) {
                SeismicConsoleScreen()
            }
        }
    }
}

@Composable
fun SeismicConsoleScreen() {
    val context = LocalContext.current
    val prefs = remember { context.getSharedPreferences("seismic_prefs", Context.MODE_PRIVATE) }
    var hostIp by remember { mutableStateOf(prefs.getString("host_ip", "192.168.0.8") ?: "192.168.0.8") }
    var discoveredHost by remember { mutableStateOf<String?>(null) }
    var activeTab by remember { mutableStateOf("live") } // "live" | "setup"
    var setupBanner by remember { mutableStateOf<String?>(null) }

    val ui by SeismicForegroundService.state.collectAsState()

    // Zero-IP Auto-Discovery on launch!
    LaunchedEffect(Unit) {
        SeismicStreamer.discoverServer { foundIp, hostName ->
            if (!ui.isStreaming) {
                hostIp = foundIp
                prefs.edit().putString("host_ip", foundIp).apply()
            }
            discoveredHost = "$hostName ($foundIp)"
        }
    }

    val permissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestMultiplePermissions()
    ) { results ->
        val micGranted = results[Manifest.permission.RECORD_AUDIO] == true ||
            ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
        prefs.edit().putString("host_ip", hostIp.trim()).apply()
        SeismicForegroundService.startService(context, hostIp = hostIp.trim(), enableMic = micGranted)
    }

    fun toggleStreaming() {
        if (ui.isStreaming) {
            SeismicForegroundService.stopService(context)
        } else {
            prefs.edit().putString("host_ip", hostIp.trim()).apply()
            val needed = mutableListOf<String>()
            if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                needed.add(Manifest.permission.RECORD_AUDIO)
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
                ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
            ) {
                needed.add(Manifest.permission.POST_NOTIFICATIONS)
            }
            if (needed.isEmpty()) {
                SeismicForegroundService.startService(context, hostIp = hostIp.trim(), enableMic = true)
            } else {
                permissionLauncher.launch(needed.toTypedArray())
            }
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(Color(0xFF090E17))
            .padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        // Top Header + Mode Tabs + Start/Stop
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Box(
                    modifier = Modifier
                        .size(11.dp)
                        .clip(CircleShape)
                        .background(if (ui.isStreaming) Color(0xFF34D399) else Color(0xFF64748B))
                )
                Column {
                    Text("SEISMIC DESK", color = Color(0xFFE5EDF8), fontWeight = FontWeight.Bold, fontSize = 17.sp)
                    Text(
                        text = discoveredHost?.let { "Auto-Found: $it" } ?: "Fastest IMU + 48 kHz Dual-Mic",
                        color = if (discoveredHost != null) Color(0xFF34D399) else Color(0xFF8A9BB5),
                        fontSize = 11.sp
                    )
                }
            }

            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                // Tab Switcher: LIVE | SETUP DESK
                Row(
                    modifier = Modifier
                        .clip(RoundedCornerShape(10.dp))
                        .background(Color(0xFF111827))
                        .border(1.dp, Color(0xFF1F2B3E), RoundedCornerShape(10.dp))
                        .padding(3.dp),
                    horizontalArrangement = Arrangement.spacedBy(4.dp)
                ) {
                    TabChip("LIVE", activeTab == "live") { activeTab = "live" }
                    TabChip("SETUP DESK", activeTab == "setup") { activeTab = "setup" }
                }

                StatusPill("${ui.imuHz} Hz", ui.imuHz > 50, Color(0xFF34D399))
                StatusPill(if (ui.isStereoMic) "Dual-Mic" else ui.micMode, ui.isStereoMic, Color(0xFFC084FC))

                Button(
                    onClick = { toggleStreaming() },
                    colors = ButtonDefaults.buttonColors(
                        containerColor = if (ui.isStreaming) Color(0xFFDC2626) else Color(0xFF10B981)
                    ),
                    shape = RoundedCornerShape(10.dp),
                    contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp)
                ) {
                    Text(if (ui.isStreaming) "STOP" else "START", fontWeight = FontWeight.Bold, color = Color.White)
                }
            }
        }

        if (activeTab == "live") {
            // ================= LIVE DESK CONSOLE VIEW =================
            Row(
                modifier = Modifier.fillMaxWidth().weight(1f),
                horizontalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                // Left Panel: Server IP + Telemetry
                Column(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxHeight()
                        .clip(RoundedCornerShape(14.dp))
                        .background(Color(0xFF111827))
                        .border(1.dp, Color(0xFF1F2B3E), RoundedCornerShape(14.dp))
                        .padding(14.dp),
                    verticalArrangement = Arrangement.SpaceBetween
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text("COMPUTER IP", color = Color(0xFF8A9BB5), fontSize = 11.sp, fontWeight = FontWeight.Bold)
                            Text(
                                "Scan Wi-Fi",
                                color = Color(0xFF38BDF8),
                                fontSize = 11.sp,
                                fontWeight = FontWeight.Bold,
                                modifier = Modifier.clickable {
                                    SeismicStreamer.discoverServer { ip, name ->
                                        if (!ui.isStreaming) hostIp = ip
                                        discoveredHost = "$name ($ip)"
                                    }
                                }
                            )
                        }
                        OutlinedTextField(
                            value = hostIp,
                            onValueChange = { if (!ui.isStreaming) hostIp = it },
                            singleLine = true,
                            enabled = !ui.isStreaming,
                            modifier = Modifier.fillMaxWidth(),
                            textStyle = LocalTextStyle.current.copy(
                                color = Color(0xFFE5EDF8),
                                fontFamily = FontFamily.Monospace,
                                fontSize = 14.sp
                            )
                        )
                        Text(ui.statusMessage, color = Color(0xFF94A3B8), fontSize = 11.sp)
                        if (ui.isStreaming) {
                            Text(
                                "Safe to press Home or lock screen — runs in background!",
                                color = Color(0xFF34D399),
                                fontSize = 11.sp
                            )
                        }
                    }

                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        TelemetryTile("AUDIO HZ", "${ui.audioCentroidHz} Hz", Color(0xFFC084FC), Modifier.weight(1f))
                        TelemetryTile("DUAL-MIC LAG", String.format("%+.0f smp", ui.itdSamples), Color(0xFF38BDF8), Modifier.weight(1f))
                    }
                }

                // Right Panel: Dual-Mic Compass + Live Zone & Multi-Tap Action
                Column(
                    modifier = Modifier
                        .weight(1.35f)
                        .fillMaxHeight()
                        .clip(RoundedCornerShape(14.dp))
                        .background(Color(0xFF111827))
                        .border(1.dp, Color(0xFF1F2B3E), RoundedCornerShape(14.dp))
                        .padding(14.dp),
                    verticalArrangement = Arrangement.SpaceBetween,
                    horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Column(modifier = Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            Text("LEFT MIC (TOP)", color = Color(0xFF38BDF8), fontSize = 10.sp, fontWeight = FontWeight.Bold)
                            Text("DUAL-MIC COMPASS", color = Color(0xFF8A9BB5), fontSize = 10.sp)
                            Text("RIGHT MIC (BOTTOM)", color = Color(0xFF34D399), fontSize = 10.sp, fontWeight = FontWeight.Bold)
                        }
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(12.dp)
                                .clip(RoundedCornerShape(999.dp))
                                .background(Color(0xFF070B13))
                                .border(1.dp, Color(0xFF1E2D45), RoundedCornerShape(999.dp))
                        ) {
                            val normPos = ((ui.lrBalance + 1f) / 2f).coerceIn(0.05f, 0.95f)
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth(normPos)
                                    .fillMaxHeight()
                                    .background(Color(0xFF38BDF8).copy(alpha = 0.55f))
                            )
                        }
                    }

                    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(
                            text = ui.lastPredictionLabel,
                            color = if (ui.lastPredictionLabel.startsWith("IGNORED")) Color(0xFFFBBF24) else Color(0xFF34D399),
                            fontSize = 28.sp,
                            fontWeight = FontWeight.ExtraBold,
                            fontFamily = FontFamily.Monospace
                        )
                        if (ui.lastConfidencePct > 0) {
                            Text(
                                "Confidence: ${ui.lastConfidencePct}%  •  Zone: ${ui.lastPredictionZone.uppercase()}",
                                color = Color(0xFF94A3B8),
                                fontSize = 12.sp
                            )
                        }
                        if (ui.lastActionText.isNotEmpty()) {
                            Text(ui.lastActionText, color = Color(0xFF38BDF8), fontSize = 14.sp, fontWeight = FontWeight.Bold)
                        }
                    }

                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        listOf("left", "center", "right").forEach { z ->
                            val active = ui.lastPredictionZone == z && ui.lastConfidencePct > 0 && !ui.lastPredictionLabel.startsWith("IGNORED")
                            Box(
                                modifier = Modifier
                                    .weight(1f)
                                    .height(34.dp)
                                    .clip(RoundedCornerShape(8.dp))
                                    .background(if (active) Color(0xFF065F46) else Color(0xFF0B1220))
                                    .border(1.dp, if (active) Color(0xFF34D399) else Color(0xFF1F2B3E), RoundedCornerShape(8.dp)),
                                contentAlignment = Alignment.Center
                            ) {
                                Text(z.uppercase(), color = if (active) Color.White else Color(0xFF64748B), fontSize = 12.sp, fontWeight = FontWeight.Bold)
                            }
                        }
                    }
                }
            }
        } else {
            // ================= PHONE-SIDE DESK SETUP & RECORDING VIEW =================
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(1f)
                    .clip(RoundedCornerShape(14.dp))
                    .background(Color(0xFF111827))
                    .border(1.dp, Color(0xFF1F2B3E), RoundedCornerShape(14.dp))
                    .padding(14.dp),
                verticalArrangement = Arrangement.SpaceBetween
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column {
                        Text("RECORD & SAVE THIS DESK RIGHT FROM YOUR PHONE", color = Color(0xFFE5EDF8), fontWeight = FontWeight.Bold, fontSize = 14.sp)
                        Text(
                            text = setupBanner ?: if (!ui.isStreaming) "Tap START above first, then tap a zone below and knock 8 times."
                            else if (ui.recordingLabel != null) "RECORDING ${ui.recordingLabel!!.uppercase()} — tap your desk now!"
                            else "Tap any card below to record 8 taps, then tap Save & Activate Desk.",
                            color = if (ui.recordingLabel != null) Color(0xFFF87171) else Color(0xFF94A3B8),
                            fontSize = 12.sp
                        )
                    }
                    if (ui.deskAccuracyPct != null) {
                        StatusPill("Accuracy: ${ui.deskAccuracyPct}%", true, Color(0xFF34D399))
                    }
                }

                // 4 Quick Recording Cards (Left, Center, Right, Ignore Noise)
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    listOf(
                        Triple("left", "LEFT TAP", "Left edge"),
                        Triple("center", "CENTER KNOCK", "Middle"),
                        Triple("right", "RIGHT TAP", "Right edge"),
                        Triple("noise", "IGNORE NOISE", "Mouse / keys"),
                    ).forEach { (key, title, sub) ->
                        val isRec = ui.recordingLabel == key
                        val cnt = ui.sampleCounts[key] ?: 0
                        Column(
                            modifier = Modifier
                                .weight(1f)
                                .clip(RoundedCornerShape(12.dp))
                                .background(if (isRec) Color(0xFF3B1219) else Color(0xFF0B1220))
                                .border(
                                    width = if (isRec) 2.dp else 1.dp,
                                    color = if (isRec) Color(0xFFF87171) else if (cnt >= 3) Color(0xFF34D399) else Color(0xFF1F2B3E),
                                    shape = RoundedCornerShape(12.dp)
                                )
                                .clickable(enabled = ui.isStreaming) {
                                    setupBanner = null
                                    if (isRec) {
                                        SeismicStreamer.postApi(hostIp, "/api/ml/record/stop")
                                    } else {
                                        SeismicStreamer.postApi(hostIp, "/api/ml/record/start", """{"label":"$key"}""")
                                    }
                                }
                                .padding(12.dp),
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.spacedBy(4.dp)
                        ) {
                            Text(title, color = Color(0xFFE5EDF8), fontWeight = FontWeight.Bold, fontSize = 12.sp)
                            Text(sub, color = Color(0xFF8A9BB5), fontSize = 10.sp)
                            Text(
                                text = "$cnt / 8",
                                color = if (isRec) Color(0xFFFCA5A5) else Color(0xFF38BDF8),
                                fontFamily = FontFamily.Monospace,
                                fontWeight = FontWeight.ExtraBold,
                                fontSize = 18.sp
                            )
                            Text(
                                text = if (isRec) "TAP TO STOP" else "TAP TO RECORD",
                                color = if (isRec) Color(0xFFF87171) else Color(0xFF64748B),
                                fontSize = 10.sp,
                                fontWeight = FontWeight.Bold
                            )
                        }
                    }
                }

                // Bottom Save & Activate Bar
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    OutlinedButton(
                        onClick = {
                            SeismicStreamer.postApi(hostIp, "/api/ml/sample/clear", """{"all":true}""") { ok, _ ->
                                setupBanner = if (ok) "Desk recordings cleared." else "Could not reach server."
                            }
                        },
                        enabled = ui.isStreaming
                    ) {
                        Text("Reset Recordings", color = Color(0xFF94A3B8))
                    }

                    Button(
                        onClick = {
                            setupBanner = "Saving & activating desk…"
                            SeismicStreamer.postApi(hostIp, "/api/ml/train", """{"model_type":"rf"}""") { ok, _ ->
                                setupBanner = if (ok) "Desk saved & activated! Switching to Live…" else "Record at least 3 taps in 2 zones first."
                                if (ok) activeTab = "live"
                            }
                        },
                        enabled = ui.isStreaming && ui.canSaveDesk,
                        colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF059669)),
                        shape = RoundedCornerShape(10.dp)
                    ) {
                        Text("SAVE & ACTIVATE DESK", fontWeight = FontWeight.Bold, color = Color.White)
                    }
                }
            }
        }
    }
}

@Composable
private fun TabChip(label: String, selected: Boolean, onClick: () -> Unit) {
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(8.dp))
            .background(if (selected) Color(0xFF1F3354) else Color.Transparent)
            .clickable { onClick() }
            .padding(horizontal = 10.dp, vertical = 5.dp)
    ) {
        Text(
            text = label,
            color = if (selected) Color.White else Color(0xFF8A9BB5),
            fontSize = 11.sp,
            fontWeight = FontWeight.Bold
        )
    }
}

@Composable
private fun StatusPill(text: String, active: Boolean, activeColor: Color) {
    Row(
        modifier = Modifier
            .clip(RoundedCornerShape(999.dp))
            .background(Color(0xFF111827))
            .border(1.dp, if (active) activeColor.copy(alpha = 0.6f) else Color(0xFF1F2B3E), RoundedCornerShape(999.dp))
            .padding(horizontal = 9.dp, vertical = 5.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(5.dp)
    ) {
        Box(modifier = Modifier.size(7.dp).clip(CircleShape).background(if (active) activeColor else Color(0xFF64748B)))
        Text(text, color = Color(0xFFE5EDF8), fontSize = 11.sp, fontFamily = FontFamily.Monospace)
    }
}

@Composable
private fun TelemetryTile(title: String, value: String, color: Color, modifier: Modifier = Modifier) {
    Column(
        modifier = modifier
            .clip(RoundedCornerShape(10.dp))
            .background(Color(0xFF0B1220))
            .border(1.dp, Color(0xFF1E2D45), RoundedCornerShape(10.dp))
            .padding(9.dp)
    ) {
        Text(title, color = Color(0xFF8A9BB5), fontSize = 10.sp)
        Spacer(modifier = Modifier.height(3.dp))
        Text(value, color = color, fontSize = 15.sp, fontWeight = FontWeight.Bold, fontFamily = FontFamily.Monospace)
    }
}
