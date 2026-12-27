package com.seismicdesk.console

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.wifi.WifiManager
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Android Foreground Service that keeps high-rate IMU (200-400 Hz) and
 * 48 kHz Dual-Mic Audio streaming reliably even when you press Home,
 * switch apps, or turn off the Redmi Note 8 Pro's screen!
 */
class SeismicForegroundService : Service() {

    private var streamer: SeismicStreamer? = null
    private var wakeLock: PowerManager.WakeLock? = null
    private var wifiLock: WifiManager.WifiLock? = null

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
        streamer = SeismicStreamer(applicationContext, _sharedState)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                stopStreamingAndSelf()
                return START_NOT_STICKY
            }
            ACTION_START -> {
                val hostIp = intent.getStringExtra(EXTRA_HOST_IP) ?: "192.168.0.8"
                val enableMic = intent.getBooleanExtra(EXTRA_ENABLE_MIC, true)
                val pairToken = intent.getStringExtra(EXTRA_PAIR_TOKEN) ?: ""

                val notification = buildNotification("Streaming IMU + Dual-Mic to $hostIp")
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    startForeground(
                        NOTIFICATION_ID,
                        notification,
                        ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
                    )
                } else {
                    startForeground(NOTIFICATION_ID, notification)
                }

                acquireLocks()
                streamer?.start(hostIp = hostIp, enableMic = enableMic, pairToken = pairToken)
            }
        }
        return START_STICKY
    }

    private fun acquireLocks() {
        if (wakeLock == null) {
            val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
            wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "SeismicDesk::ImuWakeLock").apply {
                setReferenceCounted(false)
                acquire()
            }
        }
        if (wifiLock == null) {
            val wm = applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
            val mode = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                WifiManager.WIFI_MODE_FULL_LOW_LATENCY
            } else {
                @Suppress("DEPRECATION")
                WifiManager.WIFI_MODE_FULL_HIGH_PERF
            }
            wifiLock = wm.createWifiLock(mode, "SeismicDesk::WifiLock").apply {
                setReferenceCounted(false)
                acquire()
            }
        }
    }

    private fun releaseLocks() {
        try {
            if (wakeLock?.isHeld == true) wakeLock?.release()
        } catch (_: Exception) {
        }
        wakeLock = null

        try {
            if (wifiLock?.isHeld == true) wifiLock?.release()
        } catch (_: Exception) {
        }
        wifiLock = null
    }

    private fun stopStreamingAndSelf() {
        streamer?.stop()
        releaseLocks()
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    override fun onDestroy() {
        streamer?.stop()
        releaseLocks()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun createNotificationChannel() {
        val manager = getSystemService(NotificationManager::class.java)
        val channel = NotificationChannel(
            CHANNEL_ID,
            "Seismic Desk Sensor Stream",
            NotificationManager.IMPORTANCE_LOW
        ).apply {
            description = "Keeps IMU and dual-mic streaming active in the background"
        }
        manager.createNotificationChannel(channel)
    }

    private fun buildNotification(subtitle: String): Notification {
        val openIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val openPending = PendingIntent.getActivity(
            this, 0, openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val stopIntent = Intent(this, SeismicForegroundService::class.java).apply {
            action = ACTION_STOP
        }
        val stopPending = PendingIntent.getService(
            this, 1, stopIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("Seismic Desk Active")
            .setContentText(subtitle)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setOngoing(true)
            .setContentIntent(openPending)
            .addAction(android.R.drawable.ic_media_pause, "Stop", stopPending)
            .build()
    }

    companion object {
        const val ACTION_START = "com.seismicdesk.console.ACTION_START"
        const val ACTION_STOP = "com.seismicdesk.console.ACTION_STOP"
        const val EXTRA_HOST_IP = "extra_host_ip"
        const val EXTRA_ENABLE_MIC = "extra_enable_mic"
        const val EXTRA_PAIR_TOKEN = "extra_pair_token"
        private const val CHANNEL_ID = "seismic_desk_stream"
        private const val NOTIFICATION_ID = 1001

        private val _sharedState = MutableStateFlow(ConsoleUiState())
        val state: StateFlow<ConsoleUiState> = _sharedState.asStateFlow()

        fun startService(context: Context, hostIp: String, enableMic: Boolean, pairToken: String = "") {
            val intent = Intent(context, SeismicForegroundService::class.java).apply {
                action = ACTION_START
                putExtra(EXTRA_HOST_IP, hostIp)
                putExtra(EXTRA_ENABLE_MIC, enableMic)
                putExtra(EXTRA_PAIR_TOKEN, pairToken)
            }
            context.startForegroundService(intent)
        }

        fun stopService(context: Context) {
            val intent = Intent(context, SeismicForegroundService::class.java).apply {
                action = ACTION_STOP
            }
            context.startService(intent)
        }
    }
}
