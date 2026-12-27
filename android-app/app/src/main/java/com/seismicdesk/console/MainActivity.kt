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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.core.content.ContextCompat
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.UUID

/**
 * Custom Studio Hardware Palette (Warm Alabaster Light & Matte Carbon Dark)
 * Accent: Signal Vermilion (#E04F26) + Forest Pine (#15803D)
 */
private data class StudioPalette(
    val bg: Color,
    val surface: Color,
    val surfaceAlt: Color,
    val border: Color,
    val ink: Color,
    val muted: Color,
    val accent: Color,
    val ok: Color,
    val okBg: Color,
    val warn: Color,
    val warnBg: Color,
    val danger: Color,
)

private val LightStudio = StudioPalette(
    bg = Color(0xFFF4F1EA),
    surface = Color(0xFFFCFBF8),
    surfaceAlt = Color(0xFFEAE5DC),
    border = Color(0xFFDCD5C9),
    ink = Color(0xFF171614),
    muted = Color(0xFF6C675E),
    accent = Color(0xFFE04F26),
    ok = Color(0xFF15803D),
    okBg = Color(0xFFDCFCE7),
    warn = Color(0xFFB45309),
    warnBg = Color(0xFFFEF3C7),
    danger = Color(0xFFC81E1E),
)

private val DarkStudio = StudioPalette(
    bg = Color(0xFF111110),
    surface = Color(0xFF1A1917),
    surfaceAlt = Color(0xFF24221F),
    border = Color(0xFF2E2C28),
    ink = Color(0xFFF3EFE7),
    muted = Color(0xFF9A948A),
    accent = Color(0xFFF05A2B),
    ok = Color(0xFF22C55E),
    okBg = Color(0xFF143521),
    warn = Color(0xFFF59E0B),
    warnBg = Color(0xFF3A280A),
    danger = Color(0xFFEF4444),
)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        setContent {
            val prefs = remember { getSharedPreferences("seismic_prefs", Context.MODE_PRIVATE) }
            var isDark by remember { mutableStateOf(prefs.getBoolean("dark_theme", false)) }
            val palette = if (isDark) DarkStudio else LightStudio

            MaterialTheme(
                colorScheme = if (isDark) {
                    darkColorScheme(background = palette.bg, surface = palette.surface, primary = palette.accent)
                } else {
                    lightColorScheme(background = palette.bg, surface = palette.surface, primary = palette.accent)
                }
            ) {
                SeismicConsoleScreen(
                    palette = palette,
                    isDark = isDark,
                    onToggleTheme = {
                        isDark = !isDark
                        prefs.edit().putBoolean("dark_theme", isDark).apply()
                    },
                )
            }
        }
    }
}

@Composable
private fun SeismicConsoleScreen(
    palette: StudioPalette,
    isDark: Boolean,
    onToggleTheme: () -> Unit,
) {
    val context = LocalContext.current
    val prefs = remember { context.getSharedPreferences("seismic_prefs", Context.MODE_PRIVATE) }
    val deviceId = remember {
        prefs.getString("device_id", null) ?: "ph_${UUID.randomUUID().toString().take(8)}".also {
            prefs.edit().putString("device_id", it).apply()
        }
    }
    val deviceName = remember {
        val m = Build.MODEL?.trim().orEmpty()
        if (m.isNotBlank()) m else "Android Phone"
    }

    var pairedTokens by remember {
        val raw = prefs.getString("paired_tokens_json", "{}") ?: "{}"
        val map = mutableMapOf<String, String>()
        runCatching {
            val obj = JSONObject(raw)
            val keys = obj.keys()
            while (keys.hasNext()) {
                val k = keys.next()
                map[k] = obj.optString(k, "")
            }
        }
        mutableStateOf(map.toMap())
    }
    var activeServerId by remember { mutableStateOf(prefs.getString("active_server_id", "") ?: "") }
    var activeServerName by remember { mutableStateOf(prefs.getString("active_server_name", "") ?: "") }
    var hostIp by remember { mutableStateOf(prefs.getString("host_ip", "192.168.0.8") ?: "192.168.0.8") }
    var discoveredList by remember { mutableStateOf<List<DiscoveredComputer>>(emptyList()) }
    var isScanning by remember { mutableStateOf(false) }
    var activeTab by remember { mutableStateOf("live") } // "live" | "setup"
    var setupBanner by remember { mutableStateOf<String?>(null) }
    var showUpdateDialog by remember { mutableStateOf(false) }
    var availableRelease by remember { mutableStateOf<ReleaseInfo?>(null) }
    var githubToken by remember { mutableStateOf(prefs.getString("github_token", "") ?: "") }
    var pairTarget by remember { mutableStateOf<DiscoveredComputer?>(null) }

    val activePairToken = remember(activeServerId, pairedTokens) {
        pairedTokens[activeServerId] ?: ""
    }

    fun savePairedToken(serverId: String, serverName: String, ip: String, token: String) {
        val next = pairedTokens.toMutableMap()
        if (serverId.isNotBlank() && token.isNotBlank()) {
            next[serverId] = token
        }
        pairedTokens = next.toMap()
        activeServerId = serverId
        activeServerName = serverName
        hostIp = ip
        val json = JSONObject().apply { next.forEach { (k, v) -> put(k, v) } }.toString()
        prefs.edit()
            .putString("paired_tokens_json", json)
            .putString("active_server_id", serverId)
            .putString("active_server_name", serverName)
            .putString("host_ip", ip)
            .apply()
    }

    fun clearActivePairing() {
        SeismicForegroundService.stopService(context)
        val next = pairedTokens.toMutableMap()
        if (activeServerId.isNotBlank()) next.remove(activeServerId)
        pairedTokens = next.toMap()
        activeServerId = ""
        activeServerName = ""
        val json = JSONObject().apply { next.forEach { (k, v) -> put(k, v) } }.toString()
        prefs.edit()
            .putString("paired_tokens_json", json)
            .putString("active_server_id", "")
            .putString("active_server_name", "")
            .apply()
    }

    val ui by SeismicForegroundService.state.collectAsState()

    fun runWifiScan() {
        isScanning = true
        SeismicStreamer.discoverServers { list ->
            discoveredList = list
            isScanning = false
            // Silently refresh our paired PC's IP if Wi-Fi DHCP reassigned it (matches ONLY our saved serverId!)
            if (!ui.isStreaming && activeServerId.isNotBlank() && pairedTokens.containsKey(activeServerId)) {
                val mine = list.firstOrNull { it.serverId == activeServerId }
                if (mine != null && mine.hostIp != hostIp) {
                    hostIp = mine.hostIp
                    activeServerName = mine.hostName
                    prefs.edit()
                        .putString("host_ip", mine.hostIp)
                        .putString("active_server_name", mine.hostName)
                        .apply()
                }
            }
        }
    }

    // Background update check + paired-PC IP refresh on launch
    LaunchedEffect(Unit) {
        if (activePairToken.isNotBlank()) {
            runWifiScan()
        }
        AppUpdater.checkLatestRelease(githubToken.ifBlank { null }).onSuccess { rel ->
            if (rel.isNewer) {
                availableRelease = rel
            }
        }
    }

    // If the PC unpairs this phone (code 4401), stop streaming and return cleanly to the Pairing Screen!
    LaunchedEffect(ui.pairingRejected) {
        if (ui.pairingRejected) {
            clearActivePairing()
        }
    }

    val permissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestMultiplePermissions()
    ) { results ->
        val micGranted = results[Manifest.permission.RECORD_AUDIO] == true ||
            ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
        prefs.edit().putString("host_ip", hostIp.trim()).apply()
        SeismicForegroundService.startService(
            context,
            hostIp = hostIp.trim(),
            enableMic = micGranted,
            pairToken = activePairToken,
        )
    }

    fun startStreamingWithPermissions(targetIp: String = hostIp.trim(), targetToken: String = activePairToken) {
        prefs.edit().putString("host_ip", targetIp).apply()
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
            SeismicForegroundService.startService(
                context,
                hostIp = targetIp,
                enableMic = true,
                pairToken = targetToken,
            )
        } else {
            permissionLauncher.launch(needed.toTypedArray())
        }
    }

    fun toggleStreaming() {
        if (ui.isStreaming) {
            SeismicForegroundService.stopService(context)
        } else {
            startStreamingWithPermissions()
        }
    }

    // Screen 1: Dedicated Full-Screen Pairing Code Screen FIRST (no other app UI until paired!)
    if (activePairToken.isBlank()) {
        PhonePairingGateScreen(
            deviceId = deviceId,
            deviceName = deviceName,
            palette = palette,
            isDark = isDark,
            availableRelease = availableRelease,
            onToggleTheme = onToggleTheme,
            onOpenUpdate = { showUpdateDialog = true },
            onPaired = { info ->
                savePairedToken(info.serverId, info.serverName, info.hostIp, info.token)
                startStreamingWithPermissions(targetIp = info.hostIp, targetToken = info.token)
            },
        )
        if (showUpdateDialog) {
            UpdateAppDialog(
                palette = palette,
                initialRelease = availableRelease,
                githubToken = githubToken,
                onSaveToken = { newToken ->
                    githubToken = newToken
                    prefs.edit().putString("github_token", newToken).apply()
                },
                onReleaseFound = { rel ->
                    if (rel.isNewer) availableRelease = rel
                },
                onDismiss = { showUpdateDialog = false }
            )
        }
        return
    }

    // Screen 2: Full Seismic Desk App (Clean Top Bar + Bottom Icon Bar in Portrait / Left Icon Rail in Landscape)
    BoxWithConstraints(
        modifier = Modifier
            .fillMaxSize()
            .background(palette.bg)
    ) {
        val isPortrait = maxHeight > maxWidth

        val bodyContent: @Composable ColumnScope.() -> Unit = {
            // Ultra-Clean Top Header Bar (Brand + Hz + Master ACTIONS ON/OFF + START/STOP)
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(12.dp))
                    .background(palette.surface)
                    .border(1.dp, palette.border, RoundedCornerShape(12.dp))
                    .padding(horizontal = 12.dp, vertical = 8.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    Box(
                        modifier = Modifier
                            .size(11.dp)
                            .clip(CircleShape)
                            .background(if (ui.isStreaming) palette.ok else palette.muted)
                    )
                    Column {
                        Text("Seismic Desk", color = palette.ink, fontWeight = FontWeight.ExtraBold, fontSize = 15.sp)
                        Text(
                            text = if (ui.isStreaming) "${ui.imuHz} Hz • ${ui.micMode}" else "Linked to ${activeServerName.ifBlank { "PC" }}",
                            color = palette.muted,
                            fontSize = 10.sp,
                            fontFamily = FontFamily.Monospace
                        )
                    }
                }

                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(999.dp))
                            .background(if (ui.actionsArmed) palette.okBg else palette.surfaceAlt)
                            .border(1.5.dp, if (ui.actionsArmed) palette.ok else palette.border, RoundedCornerShape(999.dp))
                            .clickable(enabled = ui.serverConnected) {
                                SeismicStreamer.postApi(hostIp, "/api/actions/config", """{"armed":${!ui.actionsArmed}}""", token = activePairToken)
                            }
                            .padding(horizontal = 10.dp, vertical = 6.dp)
                    ) {
                        Text(
                            text = if (ui.actionsArmed) (if (isPortrait) "ON" else "ACTIONS ON") else (if (isPortrait) "OFF" else "ACTIONS OFF"),
                            color = if (ui.actionsArmed) palette.ok else palette.muted,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.ExtraBold,
                            fontFamily = FontFamily.Monospace
                        )
                    }

                    Button(
                        onClick = { toggleStreaming() },
                        colors = ButtonDefaults.buttonColors(
                            containerColor = if (ui.isStreaming) palette.danger else palette.accent
                        ),
                        shape = RoundedCornerShape(9.dp),
                        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 6.dp)
                    ) {
                        Text(if (ui.isStreaming) "STOP" else "START", fontWeight = FontWeight.Bold, color = Color.White, fontSize = 12.sp)
                    }
                }
            }

            // Ignore Actions Sleep Banner
            if (ui.actionsIgnored) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(10.dp))
                        .background(palette.warnBg)
                        .border(1.5.dp, palette.warn, RoundedCornerShape(10.dp))
                        .padding(horizontal = 12.dp, vertical = 6.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        "DESK PAUSED (Ignore Actions ON) — Repeat your Ignore Actions tap or tap Resume",
                        color = palette.warn,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.weight(1f)
                    )
                    Box(
                        modifier = Modifier
                            .padding(start = 10.dp)
                            .clip(RoundedCornerShape(7.dp))
                            .background(palette.warn)
                            .clickable(enabled = ui.serverConnected) {
                                SeismicStreamer.postApi(hostIp, "/api/actions/config", """{"actions_ignored":false}""", token = activePairToken)
                            }
                            .padding(horizontal = 10.dp, vertical = 5.dp)
                    ) {
                        Text("RESUME", color = Color.White, fontSize = 11.sp, fontWeight = FontWeight.ExtraBold)
                    }
                }
            }

            when (activeTab) {
                "live" -> LiveTabContent(
                    ui = ui,
                    hostIp = hostIp,
                    pairToken = activePairToken,
                    activeServerId = activeServerId,
                    activeServerName = activeServerName,
                    pairedTokens = pairedTokens,
                    discoveredList = discoveredList,
                    isScanning = isScanning,
                    isPortrait = isPortrait,
                    palette = palette,
                    onHostChange = { hostIp = it },
                    onScanClick = { runWifiScan() },
                    onSwitchPc = { clearActivePairing() },
                )
                "setup" -> CalibrateTabContent(
                    ui = ui,
                    hostIp = hostIp,
                    pairToken = activePairToken,
                    setupBanner = setupBanner,
                    isPortrait = isPortrait,
                    palette = palette,
                    onBanner = { setupBanner = it }
                )
                else -> UpdatesAndSettingsTabContent(
                    palette = palette,
                    isDark = isDark,
                    onToggleTheme = onToggleTheme,
                    activeServerName = activeServerName,
                    hostIp = hostIp,
                    initialRelease = availableRelease,
                    githubToken = githubToken,
                    onReleaseFound = { rel -> if (rel.isNewer) availableRelease = rel },
                    onSwitchPc = { clearActivePairing() },
                )
            }
        }

        if (isPortrait) {
            // Portrait: Main Workspace + Crisp Bottom Icon Bar
            Column(modifier = Modifier.fillMaxSize()) {
                Column(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth()
                        .padding(start = 12.dp, end = 12.dp, top = 12.dp, bottom = 8.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                    content = bodyContent
                )
                AndroidBottomNavBar(
                    activeTab = activeTab,
                    hasUpdate = availableRelease != null,
                    palette = palette,
                    onSelect = { activeTab = it },
                )
            }
        } else {
            // Landscape: Slim Left Icon Rail + Full-Height Workspace
            Row(modifier = Modifier.fillMaxSize()) {
                AndroidLeftNavRail(
                    activeTab = activeTab,
                    hasUpdate = availableRelease != null,
                    palette = palette,
                    onSelect = { activeTab = it },
                )
                Column(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxHeight()
                        .padding(14.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                    content = bodyContent
                )
            }
        }
    }

    if (pairTarget != null) {
        PairPinDialog(
            target = pairTarget!!,
            deviceId = deviceId,
            deviceName = deviceName,
            palette = palette,
            onPaired = { res ->
                val ip = pairTarget!!.hostIp
                savePairedToken(res.serverId, res.serverName, ip, res.token)
                pairTarget = null
                startStreamingWithPermissions(targetIp = ip, targetToken = res.token)
            },
            onDismiss = { pairTarget = null },
        )
    }

    if (showUpdateDialog) {
        UpdateAppDialog(
            palette = palette,
            initialRelease = availableRelease,
            githubToken = githubToken,
            onSaveToken = { newToken ->
                githubToken = newToken
                prefs.edit().putString("github_token", newToken).apply()
            },
            onReleaseFound = { rel ->
                if (rel.isNewer) availableRelease = rel
            },
            onDismiss = { showUpdateDialog = false }
        )
    }
}

@Composable
private fun HeaderUtilityControls(
    ui: ConsoleUiState,
    hostIp: String,
    pairToken: String,
    availableRelease: ReleaseInfo?,
    isDark: Boolean,
    palette: StudioPalette,
    onOpenUpdate: () -> Unit,
    onToggleTheme: () -> Unit,
    compact: Boolean = false,
) {
    val hPad = if (compact) 8.dp else 10.dp
    // Unmistakable Actions ON / OFF Pill
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(999.dp))
            .background(if (ui.actionsArmed) palette.okBg else palette.surfaceAlt)
            .border(1.5.dp, if (ui.actionsArmed) palette.ok else palette.border, RoundedCornerShape(999.dp))
            .clickable(enabled = ui.serverConnected) {
                SeismicStreamer.postApi(hostIp, "/api/actions/config", """{"armed":${!ui.actionsArmed}}""", token = pairToken)
            }
            .padding(horizontal = hPad, vertical = 6.dp)
    ) {
        Text(
            text = if (ui.actionsArmed) (if (compact) "ON" else "ACTIONS ON") else (if (compact) "OFF" else "ACTIONS OFF"),
            color = if (ui.actionsArmed) palette.ok else palette.muted,
            fontSize = 11.sp,
            fontWeight = FontWeight.ExtraBold,
            fontFamily = FontFamily.Monospace
        )
    }

    // Update App Pill (GitHub Releases + Signature Verified)
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(9.dp))
            .background(if (availableRelease != null) palette.accent.copy(alpha = 0.14f) else palette.surfaceAlt)
            .border(
                1.dp,
                if (availableRelease != null) palette.accent else palette.border,
                RoundedCornerShape(9.dp)
            )
            .clickable { onOpenUpdate() }
            .padding(horizontal = hPad, vertical = 6.dp)
    ) {
        Text(
            text = if (availableRelease != null) "↓ v${availableRelease.version}" else if (compact) "↓" else "↓ Update",
            color = if (availableRelease != null) palette.accent else palette.ink,
            fontSize = 11.sp,
            fontWeight = FontWeight.Bold
        )
    }

    // Light / Dark Theme Toggle
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(9.dp))
            .background(palette.surfaceAlt)
            .border(1.dp, palette.border, RoundedCornerShape(9.dp))
            .clickable { onToggleTheme() }
            .padding(horizontal = hPad, vertical = 6.dp)
    ) {
        Text(
            text = if (isDark) (if (compact) "☀" else "☀ Light") else (if (compact) "☾" else "☾ Dark"),
            color = palette.ink,
            fontSize = 11.sp,
            fontWeight = FontWeight.Bold
        )
    }
}

@Composable
private fun ColumnScope.LiveTabContent(
    ui: ConsoleUiState,
    hostIp: String,
    pairToken: String,
    activeServerId: String,
    activeServerName: String,
    pairedTokens: Map<String, String>,
    discoveredList: List<DiscoveredComputer>,
    isScanning: Boolean,
    isPortrait: Boolean,
    palette: StudioPalette,
    onHostChange: (String) -> Unit,
    onScanClick: () -> Unit,
    onSwitchPc: () -> Unit,
) {
    if (isPortrait) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .weight(1f)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            LiveSurfaceCard(ui = ui, palette = palette, modifier = Modifier.fillMaxWidth())
            ConnectionAndAngleCard(
                ui = ui,
                hostIp = hostIp,
                pairToken = pairToken,
                activeServerName = activeServerName,
                palette = palette,
                onSwitchPc = onSwitchPc,
                modifier = Modifier.fillMaxWidth(),
            )
        }
    } else {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .weight(1f),
            horizontalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            ConnectionAndAngleCard(
                ui = ui,
                hostIp = hostIp,
                pairToken = pairToken,
                activeServerName = activeServerName,
                palette = palette,
                onSwitchPc = onSwitchPc,
                modifier = Modifier.weight(1f).fillMaxHeight(),
            )
            LiveSurfaceCard(
                ui = ui,
                palette = palette,
                modifier = Modifier.weight(1.35f).fillMaxHeight(),
            )
        }
    }
}

@Composable
private fun ConnectionAndAngleCard(
    ui: ConsoleUiState,
    hostIp: String,
    pairToken: String,
    activeServerName: String,
    palette: StudioPalette,
    onSwitchPc: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier = modifier
            .clip(RoundedCornerShape(14.dp))
            .background(palette.surface)
            .border(1.dp, palette.border, RoundedCornerShape(14.dp))
            .padding(14.dp),
        verticalArrangement = Arrangement.SpaceBetween
    ) {
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text("PAIRED COMPUTER", color = palette.muted, fontSize = 11.sp, fontWeight = FontWeight.Bold)
                Text(
                    text = "Switch PC",
                    color = palette.accent,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold,
                    modifier = Modifier.clickable { onSwitchPc() }
                )
            }

            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(10.dp))
                    .background(palette.okBg)
                    .border(1.dp, palette.ok, RoundedCornerShape(10.dp))
                    .padding(horizontal = 12.dp, vertical = 10.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column {
                    Text(
                        text = activeServerName.ifBlank { "My PC" },
                        color = palette.ink,
                        fontSize = 14.sp,
                        fontWeight = FontWeight.ExtraBold
                    )
                    Text(
                        text = hostIp,
                        color = palette.muted,
                        fontSize = 11.sp,
                        fontFamily = FontFamily.Monospace
                    )
                }
                Text(
                    text = if (ui.serverConnected) "LINKED" else "PAIRED",
                    color = palette.ok,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.ExtraBold,
                    fontFamily = FontFamily.Monospace
                )
            }

            // Orientation Auto-Align Strip (works in Portrait, Landscape, or ANY angle!)
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(9.dp))
                    .background(palette.surfaceAlt)
                    .border(1.dp, palette.border, RoundedCornerShape(9.dp))
                    .padding(horizontal = 10.dp, vertical = 7.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                val curDeg = ui.phoneYawDeg?.let { "${it.toInt()}°" } ?: "—"
                val angleLabel = when {
                    ui.phoneYawDeg == null -> "Angle: —"
                    ui.deskRefYawDeg == null -> "Angle $curDeg • Tap Lock"
                    kotlin.math.abs(ui.deltaYawDeg) >= 12f -> {
                        val d = ui.deltaYawDeg.toInt()
                        val s = if (d > 0) "+$d°" else "$d°"
                        "Angle $curDeg • Auto $s"
                    }
                    else -> "Angle $curDeg • Aligned"
                }
                Text(
                    text = angleLabel,
                    color = if (ui.deskRefYawDeg != null) palette.ok else palette.muted,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold,
                    fontFamily = FontFamily.Monospace
                )
                Text(
                    text = "Lock Angle",
                    color = palette.accent,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold,
                    modifier = Modifier.clickable(enabled = ui.serverConnected && ui.phoneYawDeg != null) {
                        val yawPayload = ui.phoneYawDeg?.let { """{"yaw_deg":$it}""" } ?: "{}"
                        SeismicStreamer.postApi(hostIp, "/api/ml/orientation/lock", yawPayload, token = pairToken)
                    }
                )
            }

            Text(ui.statusMessage, color = palette.muted, fontSize = 11.sp)
        }

        Spacer(modifier = Modifier.height(8.dp))

        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            MetricBox("AUDIO", "${ui.audioCentroidHz} Hz", palette.accent, palette, Modifier.weight(1f))
            MetricBox("ITD LAG", String.format("%+.0f smp", ui.itdSamples), palette.ink, palette, Modifier.weight(1f))
        }
    }
}

@Composable
private fun LiveSurfaceCard(
    ui: ConsoleUiState,
    palette: StudioPalette,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier = modifier
            .clip(RoundedCornerShape(14.dp))
            .background(palette.surface)
            .border(1.dp, palette.border, RoundedCornerShape(14.dp))
            .padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        // Dual-Mic L <-> R Balance Meter
        Column(modifier = Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text("LEFT MIC", color = palette.muted, fontSize = 10.sp, fontWeight = FontWeight.Bold)
                Text("DUAL-MIC BALANCE", color = palette.muted, fontSize = 10.sp)
                Text("RIGHT MIC", color = palette.muted, fontSize = 10.sp, fontWeight = FontWeight.Bold)
            }
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(10.dp)
                    .clip(RoundedCornerShape(999.dp))
                    .background(palette.surfaceAlt)
                    .border(1.dp, palette.border, RoundedCornerShape(999.dp))
            ) {
                val normPos = ((ui.lrBalance + 1f) / 2f).coerceIn(0.05f, 0.95f)
                Box(
                    modifier = Modifier
                        .fillMaxWidth(normPos)
                        .fillMaxHeight()
                        .background(palette.accent)
                )
            }
        }

        // Live Gesture / Action Readout
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(
                text = ui.lastPredictionLabel,
                color = if (ui.lastPredictionLabel.startsWith("IGNORED")) palette.warn else palette.accent,
                fontSize = 28.sp,
                fontWeight = FontWeight.ExtraBold,
                fontFamily = FontFamily.Monospace
            )
            if (ui.lastActionText.isNotEmpty()) {
                Text(ui.lastActionText, color = palette.ok, fontSize = 13.sp, fontWeight = FontWeight.Bold)
            } else if (ui.lastConfidencePct > 0) {
                Text(
                    "${ui.lastConfidencePct}% • ${ui.lastPredictionZone.uppercase()}",
                    color = palette.muted,
                    fontSize = 12.sp,
                    fontFamily = FontFamily.Monospace
                )
            }
        }

        // 3-Zone Visual Strip
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf("left", "center", "right").forEach { z ->
                val active = ui.lastPredictionZone == z && ui.lastConfidencePct > 0 && !ui.lastPredictionLabel.startsWith("IGNORED")
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .height(42.dp)
                        .clip(RoundedCornerShape(9.dp))
                        .background(if (active) palette.accent else palette.surfaceAlt)
                        .border(1.dp, if (active) palette.accent else palette.border, RoundedCornerShape(9.dp)),
                    contentAlignment = Alignment.Center
                ) {
                    Text(
                        text = z.uppercase(),
                        color = if (active) Color.White else palette.muted,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Bold
                    )
                }
            }
        }
    }
}

@Composable
private fun ColumnScope.CalibrateTabContent(
    ui: ConsoleUiState,
    hostIp: String,
    pairToken: String,
    setupBanner: String?,
    isPortrait: Boolean,
    palette: StudioPalette,
    onBanner: (String?) -> Unit,
) {
    val classes = listOf(
        Triple("left", "Left Tap", "Tap left side of desk"),
        Triple("center", "Center Knock", "Knock center of desk"),
        Triple("right", "Right Tap", "Tap right side of desk"),
        Triple("ignore", "Ignore", "Keys, mouse & bumps"),
    )

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .weight(1f)
            .clip(RoundedCornerShape(14.dp))
            .background(palette.surface)
            .border(1.dp, palette.border, RoundedCornerShape(14.dp))
            .padding(14.dp)
            .verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        if (isPortrait) {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("60-Second Desk Calibration", color = palette.ink, fontSize = 15.sp, fontWeight = FontWeight.Bold)
                Text(
                    setupBanner ?: "Place phone at any angle, record ~10 taps per zone, then Train Desk. Your angle is saved automatically!",
                    color = palette.muted,
                    fontSize = 11.sp
                )
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(
                        onClick = {
                            SeismicStreamer.postApi(hostIp, "/api/ml/sample/clear", """{"all":true}""", token = pairToken) { _, _ ->
                                onBanner("Samples cleared.")
                            }
                        },
                        modifier = Modifier.weight(1f),
                        shape = RoundedCornerShape(9.dp),
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 6.dp)
                    ) {
                        Text("Reset", color = palette.muted, fontSize = 11.sp)
                    }

                    Button(
                        enabled = ui.canSaveDesk,
                        onClick = {
                            onBanner("Training desk…")
                            SeismicStreamer.postApi(hostIp, "/api/ml/train", """{"model_type":"rf"}""", token = pairToken) { ok, _ ->
                                onBanner(if (ok) "Desk calibrated & angle saved!" else "Need at least 3 taps in 2 zones.")
                            }
                        },
                        modifier = Modifier.weight(1.4f),
                        colors = ButtonDefaults.buttonColors(containerColor = palette.ok),
                        shape = RoundedCornerShape(9.dp),
                        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 6.dp)
                    ) {
                        Text("Train Desk", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 12.sp)
                    }
                }
            }
        } else {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text("60-Second Desk Calibration", color = palette.ink, fontSize = 15.sp, fontWeight = FontWeight.Bold)
                    Text(
                        setupBanner ?: "Tap Record on each zone, tap ~10 times, then tap Train Desk. Angle is saved automatically!",
                        color = palette.muted,
                        fontSize = 11.sp
                    )
                }

                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(
                        onClick = {
                            SeismicStreamer.postApi(hostIp, "/api/ml/sample/clear", """{"all":true}""", token = pairToken) { _, _ ->
                                onBanner("Samples cleared.")
                            }
                        },
                        shape = RoundedCornerShape(9.dp),
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 6.dp)
                    ) {
                        Text("Reset", color = palette.muted, fontSize = 11.sp)
                    }

                    Button(
                        enabled = ui.canSaveDesk,
                        onClick = {
                            onBanner("Training desk…")
                            SeismicStreamer.postApi(hostIp, "/api/ml/train", """{"model_type":"rf"}""", token = pairToken) { ok, _ ->
                                onBanner(if (ok) "Desk calibrated & angle saved!" else "Need at least 3 taps in 2 zones.")
                            }
                        },
                        colors = ButtonDefaults.buttonColors(containerColor = palette.ok),
                        shape = RoundedCornerShape(9.dp),
                        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 6.dp)
                    ) {
                        Text("Train Desk", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 12.sp)
                    }
                }
            }
        }

        // 4 Clean Calibration Cards: 2x2 grid in Portrait, 4-across in Landscape
        if (isPortrait) {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                classes.chunked(2).forEach { pair ->
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        pair.forEach { (key, title, subtitle) ->
                            CalibrateClassCard(key, title, subtitle, ui, hostIp, pairToken, palette, Modifier.weight(1f))
                        }
                    }
                }
            }
        } else {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                classes.forEach { (key, title, subtitle) ->
                    CalibrateClassCard(key, title, subtitle, ui, hostIp, pairToken, palette, Modifier.weight(1f))
                }
            }
        }
    }
}

@Composable
private fun CalibrateClassCard(
    key: String,
    title: String,
    subtitle: String,
    ui: ConsoleUiState,
    hostIp: String,
    pairToken: String,
    palette: StudioPalette,
    modifier: Modifier = Modifier,
) {
    val count = ui.sampleCounts[key] ?: 0
    val isRec = ui.recordingLabel == key
    val isReady = count >= 3
    Column(
        modifier = modifier
            .clip(RoundedCornerShape(11.dp))
            .background(palette.surfaceAlt)
            .border(
                1.5.dp,
                when {
                    isRec -> palette.danger
                    isReady -> palette.ok
                    else -> palette.border
                },
                RoundedCornerShape(11.dp)
            )
            .padding(10.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp)
    ) {
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(title, color = palette.ink, fontSize = 12.sp, fontWeight = FontWeight.Bold)
            Text("$count/10", color = palette.muted, fontSize = 11.sp, fontFamily = FontFamily.Monospace)
        }
        Text(subtitle, color = palette.muted, fontSize = 10.sp, maxLines = 1)
        Button(
            onClick = {
                if (isRec) {
                    SeismicStreamer.postApi(hostIp, "/api/ml/record/stop", token = pairToken)
                } else {
                    SeismicStreamer.postApi(hostIp, "/api/ml/record/start", """{"label":"$key"}""", token = pairToken)
                }
            },
            modifier = Modifier.fillMaxWidth().height(36.dp),
            colors = ButtonDefaults.buttonColors(
                containerColor = if (isRec) palette.danger else palette.ink
            ),
            shape = RoundedCornerShape(8.dp),
            contentPadding = PaddingValues(0.dp)
        ) {
            Text(if (isRec) "STOP" else "RECORD", color = if (isRec) Color.White else palette.surface, fontSize = 11.sp, fontWeight = FontWeight.Bold)
        }
    }
}

@Composable
private fun PhonePairingGateScreen(
    deviceId: String,
    deviceName: String,
    palette: StudioPalette,
    isDark: Boolean,
    availableRelease: ReleaseInfo?,
    onToggleTheme: () -> Unit,
    onOpenUpdate: () -> Unit,
    onPaired: (PairedHostInfo) -> Unit,
) {
    val context = LocalContext.current
    var pairCode by remember { mutableStateOf(PhonePairHost.generatePairCode()) }
    var statusText by remember { mutableStateOf("Waiting for your PC on Wi-Fi…") }
    val mainHandler = remember { android.os.Handler(android.os.Looper.getMainLooper()) }

    DisposableEffect(pairCode) {
        statusText = "Waiting for your PC on Wi-Fi…"
        val handle = PhonePairHost.startListening(
            context = context,
            expectedCode = pairCode,
            deviceId = deviceId,
            deviceName = deviceName,
            onStatus = { msg -> mainHandler.post { statusText = msg } },
            onPaired = { info -> mainHandler.post { onPaired(info) } },
        )
        onDispose { handle.stop() }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(palette.bg)
            .padding(18.dp)
    ) {
        // Minimal top-right Update & Theme pills only (zero main app UI!)
        Row(
            modifier = Modifier.align(Alignment.TopEnd),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            Row(
                modifier = Modifier
                    .clip(RoundedCornerShape(9.dp))
                    .background(palette.surface)
                    .border(1.dp, if (availableRelease != null) palette.accent else palette.border, RoundedCornerShape(9.dp))
                    .clickable { onOpenUpdate() }
                    .padding(horizontal = 10.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(5.dp)
            ) {
                Text(
                    text = "↓ Update",
                    color = if (availableRelease != null) palette.accent else palette.ink,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold
                )
                if (availableRelease != null) {
                    Box(modifier = Modifier.size(6.dp).clip(CircleShape).background(palette.accent))
                }
            }
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(9.dp))
                    .background(palette.surface)
                    .border(1.dp, palette.border, RoundedCornerShape(9.dp))
                    .clickable { onToggleTheme() }
                    .padding(horizontal = 10.dp, vertical = 6.dp)
            ) {
                Text(
                    text = if (isDark) "☀ Light" else "☾ Dark",
                    color = palette.ink,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold
                )
            }
        }

        // Centered Clean Pairing Card
        Column(
            modifier = Modifier
                .align(Alignment.Center)
                .widthIn(max = 420.dp)
                .fillMaxWidth()
                .clip(RoundedCornerShape(18.dp))
                .background(palette.surface)
                .border(1.dp, palette.border, RoundedCornerShape(18.dp))
                .padding(22.dp)
                .verticalScroll(rememberScrollState()),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(14.dp)
        ) {
            Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("Seismic Desk", color = palette.ink, fontSize = 22.sp, fontWeight = FontWeight.ExtraBold)
                Text(
                    "Enter this code in Seismic Desk on your PC to connect",
                    color = palette.muted,
                    fontSize = 12.sp
                )
            }

            // Big High-Contrast 8-Character IP-Carrying Code Box
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(14.dp))
                    .background(palette.surfaceAlt)
                    .border(2.dp, palette.accent, RoundedCornerShape(14.dp))
                    .padding(vertical = 18.dp, horizontal = 14.dp),
                contentAlignment = Alignment.Center
            ) {
                Text(
                    text = pairCode,
                    color = palette.accent,
                    fontSize = 30.sp,
                    fontWeight = FontWeight.ExtraBold,
                    fontFamily = FontFamily.Monospace,
                    letterSpacing = 3.sp
                )
            }

            Button(
                onClick = { pairCode = PhonePairHost.generatePairCode() },
                colors = ButtonDefaults.buttonColors(containerColor = palette.ink),
                shape = RoundedCornerShape(10.dp),
                modifier = Modifier.fillMaxWidth().height(42.dp)
            ) {
                Text("Generate New Code", color = palette.surface, fontWeight = FontWeight.Bold, fontSize = 13.sp)
            }

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Box(
                    modifier = Modifier
                        .size(8.dp)
                        .clip(CircleShape)
                        .background(palette.ok)
                )
                Text(statusText, color = palette.muted, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
            }
        }
    }
}

@Composable
private fun PairPinDialog(
    target: DiscoveredComputer,
    deviceId: String,
    deviceName: String,
    palette: StudioPalette,
    onPaired: (PairResult) -> Unit,
    onDismiss: () -> Unit,
) {
    var pin by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var errorMsg by remember { mutableStateOf<String?>(null) }

    Dialog(onDismissRequest = { if (!busy) onDismiss() }) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(16.dp))
                .background(palette.surface)
                .border(1.dp, palette.border, RoundedCornerShape(16.dp))
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            Text("Pair with ${target.hostName}", color = palette.ink, fontSize = 16.sp, fontWeight = FontWeight.ExtraBold)
            Text(
                "Enter the 4-digit PIN shown in Seismic Desk on ${target.hostName} (${target.hostIp}). You only need to do this once.",
                color = palette.muted,
                fontSize = 12.sp
            )

            OutlinedTextField(
                value = pin,
                onValueChange = { next ->
                    if (next.length <= 4 && next.all { it.isDigit() }) {
                        pin = next
                        errorMsg = null
                    }
                },
                singleLine = true,
                placeholder = { Text("4-digit PIN (e.g. 4829)", fontSize = 13.sp) },
                modifier = Modifier.fillMaxWidth(),
                textStyle = LocalTextStyle.current.copy(
                    color = palette.ink,
                    fontFamily = FontFamily.Monospace,
                    fontSize = 20.sp,
                    fontWeight = FontWeight.Bold
                )
            )

            if (errorMsg != null) {
                Text(errorMsg!!, color = palette.danger, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
            }

            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                OutlinedButton(
                    enabled = !busy,
                    onClick = onDismiss,
                    shape = RoundedCornerShape(9.dp)
                ) {
                    Text("Cancel", color = palette.ink, fontSize = 12.sp)
                }
                Spacer(modifier = Modifier.width(8.dp))
                Button(
                    enabled = !busy && pin.length == 4,
                    onClick = {
                        busy = true
                        errorMsg = null
                        SeismicStreamer.pairWithServer(
                            hostIp = target.hostIp,
                            pin = pin,
                            deviceId = deviceId,
                            deviceName = deviceName,
                        ) { res ->
                            busy = false
                            if (res.ok) {
                                onPaired(res)
                            } else {
                                errorMsg = res.error.ifBlank { "Invalid PIN" }
                            }
                        }
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = palette.accent),
                    shape = RoundedCornerShape(9.dp)
                ) {
                    Text(if (busy) "Pairing…" else "Pair Device", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 12.sp)
                }
            }
        }
    }
}

@Composable
private fun TabPill(label: String, active: Boolean, palette: StudioPalette, onClick: () -> Unit) {
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(7.dp))
            .background(if (active) palette.surface else Color.Transparent)
            .clickable { onClick() }
            .padding(horizontal = 10.dp, vertical = 5.dp)
    ) {
        Text(
            text = label,
            color = if (active) palette.ink else palette.muted,
            fontSize = 11.sp,
            fontWeight = FontWeight.Bold
        )
    }
}

@Composable
private fun MetricBox(title: String, value: String, color: Color, palette: StudioPalette, modifier: Modifier = Modifier) {
    Column(
        modifier = modifier
            .clip(RoundedCornerShape(9.dp))
            .background(palette.surfaceAlt)
            .border(1.dp, palette.border, RoundedCornerShape(9.dp))
            .padding(9.dp)
    ) {
        Text(title, color = palette.muted, fontSize = 9.sp, fontWeight = FontWeight.Bold)
        Spacer(modifier = Modifier.height(3.dp))
        Text(value, color = color, fontSize = 14.sp, fontWeight = FontWeight.Bold, fontFamily = FontFamily.Monospace)
    }
}

@Composable
private fun UpdateAppDialog(
    palette: StudioPalette,
    initialRelease: ReleaseInfo?,
    githubToken: String,
    onSaveToken: (String) -> Unit,
    onReleaseFound: (ReleaseInfo) -> Unit,
    onDismiss: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var checking by remember { mutableStateOf(false) }
    var downloading by remember { mutableStateOf(false) }
    var progress by remember { mutableStateOf(0f) }
    var statusText by remember { mutableStateOf("Checking GitHub Releases…") }
    var errorText by remember { mutableStateOf<String?>(null) }
    var release by remember { mutableStateOf(initialRelease) }
    var verifiedApk by remember { mutableStateOf<UpdateVerificationResult?>(null) }
    var showTokenField by remember { mutableStateOf(false) }
    var tokenInput by remember { mutableStateOf(githubToken) }

    fun runCheck(tok: String = tokenInput) {
        checking = true
        errorText = null
        statusText = "Checking GitHub Releases (${BuildConfig.GITHUB_REPO})…"
        scope.launch {
            val res = AppUpdater.checkLatestRelease(tok.ifBlank { null })
            checking = false
            res.onSuccess { rel ->
                release = rel
                onReleaseFound(rel)
                statusText = if (rel.isNewer) {
                    "Update available: v${rel.version} (${rel.apkName})"
                } else {
                    "You are on the latest version (v${BuildConfig.VERSION_NAME})."
                }
            }.onFailure { err ->
                errorText = err.message ?: "Failed to check GitHub Releases."
                statusText = "Check failed"
            }
        }
    }

    fun startDownloadAndInstall(rel: ReleaseInfo) {
        if (!AppUpdater.canInstallPackages(context)) {
            statusText = "Enable 'Allow from this source' for Seismic Desk, then return and tap Install."
            AppUpdater.openInstallPermissionSettings(context)
            return
        }
        downloading = true
        errorText = null
        progress = 0.02f
        statusText = "Downloading ${rel.apkName}…"
        scope.launch {
            val res = AppUpdater.downloadAndVerifyApk(
                context = context,
                release = rel,
                token = tokenInput.ifBlank { null },
                onProgress = { pct, msg ->
                    progress = pct
                    statusText = msg
                }
            )
            downloading = false
            res.onSuccess { verified ->
                verifiedApk = verified
                statusText = if (verified.sha256Matched) {
                    "Verified SHA-256 + Release Signature! Launching installer…"
                } else {
                    "Release Signature Verified! Launching installer…"
                }
                AppUpdater.launchApkInstaller(context, verified.apkFile)
            }.onFailure { err ->
                errorText = err.message ?: "Update verification failed."
                statusText = "Verification failed"
            }
        }
    }

    LaunchedEffect(Unit) {
        if (release == null) {
            runCheck()
        } else {
            statusText = if (release!!.isNewer) {
                "Update available: v${release!!.version} (${release!!.apkName})"
            } else {
                "You are on the latest version (v${BuildConfig.VERSION_NAME})."
            }
        }
    }

    Dialog(onDismissRequest = { if (!downloading) onDismiss() }) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(16.dp))
                .background(palette.surface)
                .border(1.dp, palette.border, RoundedCornerShape(16.dp))
                .padding(16.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text("Seismic Desk Update", color = palette.ink, fontSize = 16.sp, fontWeight = FontWeight.ExtraBold)
                Text(
                    "✕",
                    color = palette.muted,
                    fontSize = 16.sp,
                    fontWeight = FontWeight.Bold,
                    modifier = Modifier
                        .clickable(enabled = !downloading) { onDismiss() }
                        .padding(horizontal = 6.dp, vertical = 2.dp)
                )
            }

            // Clean Minimal Metadata Box (Current Version, Available Version, Update Size, Release Date)
            val rel = release
            val sizeText = rel?.let { String.format("%.1f MB", it.apkSizeBytes / (1024.0 * 1024.0)) } ?: "—"
            val availText = when {
                rel == null -> "—"
                rel.isNewer -> "v${rel.version}"
                else -> "v${rel.version} (Up to date)"
            }
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(10.dp))
                    .background(palette.surfaceAlt)
                    .border(1.dp, if (errorText != null) palette.danger else palette.border, RoundedCornerShape(10.dp))
                    .padding(12.dp),
                verticalArrangement = Arrangement.spacedBy(7.dp)
            ) {
                UpdateMetaRow("Current Version", "v${BuildConfig.VERSION_NAME}", palette)
                UpdateMetaRow("Available Version", availText, palette, highlight = rel?.isNewer == true)
                UpdateMetaRow("Update Size", sizeText, palette)
                UpdateMetaRow("Release Date", rel?.publishedDate ?: "—", palette)
            }

            Text(
                text = errorText ?: statusText,
                color = when {
                    errorText != null -> palette.danger
                    verifiedApk != null -> palette.ok
                    else -> palette.muted
                },
                fontSize = 12.sp,
                fontWeight = FontWeight.SemiBold
            )

            if (downloading || checking) {
                LinearProgressIndicator(
                    progress = { if (checking) 0.35f else progress.coerceIn(0f, 1f) },
                    modifier = Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(999.dp)),
                    color = palette.accent,
                    trackColor = palette.border
                )
            }

            // Action Buttons
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.End,
                verticalAlignment = Alignment.CenterVertically
            ) {
                OutlinedButton(
                    enabled = !checking && !downloading,
                    onClick = { runCheck() },
                    shape = RoundedCornerShape(9.dp),
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)
                ) {
                    Text("Check Again", color = palette.ink, fontSize = 12.sp)
                }

                Spacer(modifier = Modifier.width(8.dp))

                if (rel != null) {
                    Button(
                        enabled = !checking && !downloading,
                        onClick = {
                            if (verifiedApk != null) {
                                AppUpdater.launchApkInstaller(context, verifiedApk!!.apkFile)
                            } else {
                                startDownloadAndInstall(rel)
                            }
                        },
                        colors = ButtonDefaults.buttonColors(
                            containerColor = if (rel.isNewer) palette.accent else palette.ok
                        ),
                        shape = RoundedCornerShape(9.dp),
                        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 6.dp)
                    ) {
                        Text(
                            text = when {
                                verifiedApk != null -> "Install Verified APK"
                                rel.isNewer -> "Download & Update"
                                else -> "Reinstall Verified"
                            },
                            color = Color.White,
                            fontWeight = FontWeight.Bold,
                            fontSize = 12.sp
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun AndroidBottomNavBar(
    activeTab: String,
    hasUpdate: Boolean,
    palette: StudioPalette,
    onSelect: (String) -> Unit,
) {
    val items = listOf(
        Triple("live", "◈", "Desk"),
        Triple("setup", "◎", "Calibrate"),
        Triple("update", "↓", "Update"),
    )
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .background(palette.surface)
            .border(1.dp, palette.border)
            .padding(horizontal = 10.dp, vertical = 6.dp),
        horizontalArrangement = Arrangement.SpaceEvenly,
        verticalAlignment = Alignment.CenterVertically
    ) {
        items.forEach { (id, iconGlyph, label) ->
            val selected = activeTab == id
            Column(
                modifier = Modifier
                    .weight(1f)
                    .clip(RoundedCornerShape(10.dp))
                    .background(if (selected) palette.accent.copy(alpha = 0.12f) else Color.Transparent)
                    .clickable { onSelect(id) }
                    .padding(vertical = 6.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(2.dp)
            ) {
                Box {
                    Text(
                        text = iconGlyph,
                        color = if (selected) palette.accent else palette.muted,
                        fontSize = 17.sp,
                        fontWeight = FontWeight.Bold
                    )
                    if (id == "update" && hasUpdate) {
                        Box(
                            modifier = Modifier
                                .align(Alignment.TopEnd)
                                .offset(x = 5.dp, y = (-1).dp)
                                .size(7.dp)
                                .clip(CircleShape)
                                .background(palette.accent)
                        )
                    }
                }
                Text(
                    text = label,
                    color = if (selected) palette.accent else palette.muted,
                    fontSize = 10.sp,
                    fontWeight = if (selected) FontWeight.ExtraBold else FontWeight.SemiBold
                )
            }
        }
    }
}

@Composable
private fun AndroidLeftNavRail(
    activeTab: String,
    hasUpdate: Boolean,
    palette: StudioPalette,
    onSelect: (String) -> Unit,
) {
    val items = listOf(
        Triple("live", "◈", "Desk"),
        Triple("setup", "◎", "Calibrate"),
        Triple("update", "↓", "Update"),
    )
    Column(
        modifier = Modifier
            .width(74.dp)
            .fillMaxHeight()
            .background(palette.surface)
            .border(1.dp, palette.border)
            .padding(vertical = 12.dp, horizontal = 6.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterVertically),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        items.forEach { (id, iconGlyph, label) ->
            val selected = activeTab == id
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(11.dp))
                    .background(if (selected) palette.accent.copy(alpha = 0.14f) else Color.Transparent)
                    .clickable { onSelect(id) }
                    .padding(vertical = 10.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(3.dp)
            ) {
                Box {
                    Text(
                        text = iconGlyph,
                        color = if (selected) palette.accent else palette.muted,
                        fontSize = 18.sp,
                        fontWeight = FontWeight.Bold
                    )
                    if (id == "update" && hasUpdate) {
                        Box(
                            modifier = Modifier
                                .align(Alignment.TopEnd)
                                .offset(x = 5.dp, y = (-1).dp)
                                .size(7.dp)
                                .clip(CircleShape)
                                .background(palette.accent)
                        )
                    }
                }
                Text(
                    text = label,
                    color = if (selected) palette.accent else palette.muted,
                    fontSize = 9.5.sp,
                    fontWeight = if (selected) FontWeight.ExtraBold else FontWeight.SemiBold
                )
            }
        }
    }
}

@Composable
private fun ColumnScope.UpdatesAndSettingsTabContent(
    palette: StudioPalette,
    isDark: Boolean,
    onToggleTheme: () -> Unit,
    activeServerName: String,
    hostIp: String,
    initialRelease: ReleaseInfo?,
    githubToken: String,
    onReleaseFound: (ReleaseInfo) -> Unit,
    onSwitchPc: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var checking by remember { mutableStateOf(false) }
    var downloading by remember { mutableStateOf(false) }
    var progress by remember { mutableStateOf(0f) }
    var statusText by remember { mutableStateOf("Checking for updates…") }
    var errorText by remember { mutableStateOf<String?>(null) }
    var release by remember { mutableStateOf(initialRelease) }
    var verifiedApk by remember { mutableStateOf<UpdateVerificationResult?>(null) }

    fun runCheck() {
        checking = true
        errorText = null
        statusText = "Checking for updates…"
        scope.launch {
            val res = AppUpdater.checkLatestRelease(githubToken.ifBlank { null })
            checking = false
            res.onSuccess { rel ->
                release = rel
                onReleaseFound(rel)
                statusText = if (rel.isNewer) "Update available." else "You are on the latest version."
            }.onFailure { err ->
                errorText = err.message ?: "Failed to check for updates."
                statusText = "Check failed"
            }
        }
    }

    fun startDownload(rel: ReleaseInfo) {
        if (!AppUpdater.canInstallPackages(context)) {
            statusText = "Enable 'Allow from this source' for Seismic Desk, then tap Install."
            AppUpdater.openInstallPermissionSettings(context)
            return
        }
        downloading = true
        errorText = null
        progress = 0.02f
        statusText = "Downloading update…"
        scope.launch {
            val res = AppUpdater.downloadAndVerifyApk(
                context = context,
                release = rel,
                token = githubToken.ifBlank { null },
                onProgress = { pct, msg ->
                    progress = pct
                    statusText = msg
                }
            )
            downloading = false
            res.onSuccess { verified ->
                verifiedApk = verified
                statusText = "Verified! Launching installer…"
                AppUpdater.launchApkInstaller(context, verified.apkFile)
            }.onFailure { err ->
                errorText = err.message ?: "Verification failed."
                statusText = "Verification failed"
            }
        }
    }

    LaunchedEffect(Unit) {
        runCheck()
    }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .weight(1f)
            .verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        // Software Update Card (Current Version, Available Version, Update Size, Release Date ONLY)
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(14.dp))
                .background(palette.surface)
                .border(1.dp, palette.border, RoundedCornerShape(14.dp))
                .padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            Text("Software Update", color = palette.ink, fontSize = 15.sp, fontWeight = FontWeight.ExtraBold)

            val rel = release
            val sizeText = rel?.let { String.format("%.1f MB", it.apkSizeBytes / (1024.0 * 1024.0)) } ?: "—"
            val availText = when {
                rel == null -> "—"
                rel.isNewer -> "v${rel.version}"
                else -> "v${rel.version} (Up to date)"
            }
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(10.dp))
                    .background(palette.surfaceAlt)
                    .border(1.dp, if (errorText != null) palette.danger else palette.border, RoundedCornerShape(10.dp))
                    .padding(12.dp),
                verticalArrangement = Arrangement.spacedBy(7.dp)
            ) {
                UpdateMetaRow("Current Version", "v${BuildConfig.VERSION_NAME}", palette)
                UpdateMetaRow("Available Version", availText, palette, highlight = rel?.isNewer == true)
                UpdateMetaRow("Update Size", sizeText, palette)
                UpdateMetaRow("Release Date", rel?.publishedDate ?: "—", palette)
            }

            Text(
                text = errorText ?: statusText,
                color = when {
                    errorText != null -> palette.danger
                    verifiedApk != null -> palette.ok
                    else -> palette.muted
                },
                fontSize = 12.sp,
                fontWeight = FontWeight.SemiBold
            )

            if (downloading || checking) {
                LinearProgressIndicator(
                    progress = { if (checking) 0.35f else progress.coerceIn(0f, 1f) },
                    modifier = Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(999.dp)),
                    color = palette.accent,
                    trackColor = palette.border
                )
            }

            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                OutlinedButton(
                    enabled = !checking && !downloading,
                    onClick = { runCheck() },
                    shape = RoundedCornerShape(9.dp),
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)
                ) {
                    Text("Check Again", color = palette.ink, fontSize = 12.sp)
                }
                Spacer(modifier = Modifier.width(8.dp))
                if (rel != null) {
                    Button(
                        enabled = !checking && !downloading,
                        onClick = {
                            if (verifiedApk != null) {
                                AppUpdater.launchApkInstaller(context, verifiedApk!!.apkFile)
                            } else {
                                startDownload(rel)
                            }
                        },
                        colors = ButtonDefaults.buttonColors(containerColor = if (rel.isNewer) palette.accent else palette.ok),
                        shape = RoundedCornerShape(9.dp),
                        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 6.dp)
                    ) {
                        Text(
                            text = when {
                                verifiedApk != null -> "Install Verified APK"
                                rel.isNewer -> "Download & Update"
                                else -> "Reinstall Verified"
                            },
                            color = Color.White,
                            fontWeight = FontWeight.Bold,
                            fontSize = 12.sp
                        )
                    }
                }
            }
        }

        // Appearance & Paired PC Card
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(14.dp))
                .background(palette.surface)
                .border(1.dp, palette.border, RoundedCornerShape(14.dp))
                .padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            Text("Preferences", color = palette.ink, fontSize = 15.sp, fontWeight = FontWeight.ExtraBold)

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column {
                    Text("Theme", color = palette.ink, fontSize = 13.sp, fontWeight = FontWeight.Bold)
                    Text(if (isDark) "Matte Carbon Dark" else "Warm Alabaster Light", color = palette.muted, fontSize = 11.sp)
                }
                OutlinedButton(
                    onClick = onToggleTheme,
                    shape = RoundedCornerShape(9.dp),
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)
                ) {
                    Text(if (isDark) "☀ Switch to Light" else "☾ Switch to Dark", color = palette.ink, fontSize = 11.sp, fontWeight = FontWeight.Bold)
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column {
                    Text("Paired Computer", color = palette.ink, fontSize = 13.sp, fontWeight = FontWeight.Bold)
                    Text("${activeServerName.ifBlank { "PC" }} ($hostIp)", color = palette.muted, fontSize = 11.sp, fontFamily = FontFamily.Monospace)
                }
                OutlinedButton(
                    onClick = onSwitchPc,
                    shape = RoundedCornerShape(9.dp),
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)
                ) {
                    Text("Switch PC", color = palette.accent, fontSize = 11.sp, fontWeight = FontWeight.Bold)
                }
            }
        }
    }
}

@Composable
private fun UpdateMetaRow(label: String, value: String, palette: StudioPalette, highlight: Boolean = false) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(label, color = palette.muted, fontSize = 12.sp)
        Text(
            value,
            color = if (highlight) palette.accent else palette.ink,
            fontSize = 12.sp,
            fontWeight = FontWeight.Bold,
            fontFamily = FontFamily.Monospace
        )
    }
}
