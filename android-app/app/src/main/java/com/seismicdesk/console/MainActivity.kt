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
        // Keep screen on when in foreground; background Foreground Service takes over if you lock screen!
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
    // Note: We intentionally do NOT stop SeismicForegroundService in onDestroy()
    // so the phone keeps streaming seamlessly in the background or with the screen off!
}

@Composable
fun SeismicConsoleScreen() {
    val context = LocalContext.current
    val prefs = remember { context.getSharedPreferences("seismic_prefs", Context.MODE_PRIVATE) }
    var hostIp by remember { mutableStateOf(prefs.getString("host_ip", "192.168.0.8") ?: "192.168.0.8") }
    val ui by SeismicForegroundService.state.collectAsState()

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
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        // Top Status Bar
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Box(
                    modifier = Modifier
                        .size(12.dp)
                        .clip(CircleShape)
                        .background(if (ui.isStreaming) Color(0xFF34D399) else Color(0xFF64748B))
                )
                Column {
                    Text("SEISMIC DESK CONSOLE", color = Color(0xFFE5EDF8), fontWeight = FontWeight.Bold, fontSize = 18.sp)
                    Text("Background Service Ready • Fastest IMU + 48 kHz Dual-Mic", color = Color(0xFF8A9BB5), fontSize = 12.sp)
                }
            }

            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                StatusPill(
                    text = "${ui.imuHz} Hz IMU",
                    active = ui.imuHz > 50,
                    activeColor = Color(0xFF34D399)
                )
                StatusPill(
                    text = ui.micMode,
                    active = ui.isStereoMic,
                    activeColor = Color(0xFFC084FC)
                )
                Button(
                    onClick = { toggleStreaming() },
                    colors = ButtonDefaults.buttonColors(
                        containerColor = if (ui.isStreaming) Color(0xFFDC2626) else Color(0xFF10B981)
                    ),
                    shape = RoundedCornerShape(10.dp)
                ) {
                    Text(
                        text = if (ui.isStreaming) "STOP" else "START",
                        fontWeight = FontWeight.Bold,
                        color = Color.White
                    )
                }
            }
        }

        // Main Landscape Split: Left = Settings & Telemetry, Right = Dual-Mic Compass & Live Zone
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .weight(1f),
            horizontalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            // Left Console Panel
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
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("LAPTOP SERVER IP", color = Color(0xFF8A9BB5), fontSize = 11.sp, fontWeight = FontWeight.Bold)
                    OutlinedTextField(
                        value = hostIp,
                        onValueChange = { if (!ui.isStreaming) hostIp = it },
                        singleLine = true,
                        enabled = !ui.isStreaming,
                        modifier = Modifier.fillMaxWidth(),
                        textStyle = LocalTextStyle.current.copy(
                            color = Color(0xFFE5EDF8),
                            fontFamily = FontFamily.Monospace,
                            fontSize = 15.sp
                        )
                    )
                    Text(ui.statusMessage, color = Color(0xFF94A3B8), fontSize = 12.sp)
                    if (ui.isStreaming) {
                        Text(
                            "Safe to press Home or lock screen — streaming stays live!",
                            color = Color(0xFF34D399),
                            fontSize = 11.sp
                        )
                    }
                }

                // Live Audio & ITD Telemetry Row
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TelemetryTile(
                        title = "AUDIO BRIGHTNESS",
                        value = "${ui.audioCentroidHz} Hz",
                        color = Color(0xFFC084FC),
                        modifier = Modifier.weight(1f)
                    )
                    TelemetryTile(
                        title = "DUAL-MIC LAG (ITD)",
                        value = String.format("%+.0f smp", ui.itdSamples),
                        color = Color(0xFF38BDF8),
                        modifier = Modifier.weight(1f)
                    )
                }
            }

            // Right Live Zone & Dual-Mic L <-> R Compass Panel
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
                // Dual-Mic L <-> R Compass Bar
                Column(modifier = Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text("LEFT MIC (TOP)", color = Color(0xFF38BDF8), fontSize = 11.sp, fontWeight = FontWeight.Bold)
                        Text("DUAL-MIC COMPASS", color = Color(0xFF8A9BB5), fontSize = 11.sp)
                        Text("RIGHT MIC (BOTTOM)", color = Color(0xFF34D399), fontSize = 11.sp, fontWeight = FontWeight.Bold)
                    }
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(14.dp)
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

                // Live Recognized Zone / Object Callout
                Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(
                        text = ui.lastPredictionLabel,
                        color = if (ui.lastPredictionLabel.startsWith("IGNORED")) Color(0xFFFBBF24) else Color(0xFF34D399),
                        fontSize = 30.sp,
                        fontWeight = FontWeight.ExtraBold,
                        fontFamily = FontFamily.Monospace
                    )
                    if (ui.lastConfidencePct > 0) {
                        Text(
                            text = "Confidence: ${ui.lastConfidencePct}%  •  Zone: ${ui.lastPredictionZone.uppercase()}",
                            color = Color(0xFF94A3B8),
                            fontSize = 13.sp
                        )
                    }
                    if (ui.lastActionText.isNotEmpty()) {
                        Text(
                            text = ui.lastActionText,
                            color = Color(0xFF38BDF8),
                            fontSize = 14.sp,
                            fontWeight = FontWeight.Bold
                        )
                    }
                }

                // Visual 3-Zone Strip synced to laptop
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("left", "center", "right").forEach { z ->
                        val active = ui.lastPredictionZone == z && ui.lastConfidencePct > 0 && !ui.lastPredictionLabel.startsWith("IGNORED")
                        Box(
                            modifier = Modifier
                                .weight(1f)
                                .height(36.dp)
                                .clip(RoundedCornerShape(8.dp))
                                .background(if (active) Color(0xFF065F46) else Color(0xFF0B1220))
                                .border(1.dp, if (active) Color(0xFF34D399) else Color(0xFF1F2B3E), RoundedCornerShape(8.dp)),
                            contentAlignment = Alignment.Center
                        ) {
                            Text(
                                text = z.uppercase(),
                                color = if (active) Color.White else Color(0xFF64748B),
                                fontSize = 12.sp,
                                fontWeight = FontWeight.Bold
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun StatusPill(text: String, active: Boolean, activeColor: Color) {
    Row(
        modifier = Modifier
            .clip(RoundedCornerShape(999.dp))
            .background(Color(0xFF111827))
            .border(1.dp, if (active) activeColor.copy(alpha = 0.6f) else Color(0xFF1F2B3E), RoundedCornerShape(999.dp))
            .padding(horizontal = 10.dp, vertical = 5.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(6.dp)
    ) {
        Box(
            modifier = Modifier
                .size(7.dp)
                .clip(CircleShape)
                .background(if (active) activeColor else Color(0xFF64748B))
        )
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
            .padding(10.dp)
    ) {
        Text(title, color = Color(0xFF8A9BB5), fontSize = 10.sp)
        Spacer(modifier = Modifier.height(4.dp))
        Text(value, color = color, fontSize = 16.sp, fontWeight = FontWeight.Bold, fontFamily = FontFamily.Monospace)
    }
}
