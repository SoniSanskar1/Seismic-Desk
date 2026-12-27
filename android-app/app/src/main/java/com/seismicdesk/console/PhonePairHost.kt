package com.seismicdesk.console

import android.content.Context
import android.net.wifi.WifiManager
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.security.SecureRandom
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

data class PairedHostInfo(
    val serverId: String,
    val serverName: String,
    val hostIp: String,
    val httpPort: Int,
    val udpPort: Int,
    val token: String,
)

/**
 * Generates an 8-character alphanumeric pairing code (`XXXX-XXXX`) that carries
 * this phone's Wi-Fi IPv4 address + a random 14-bit secret (bit-exact mirror of
 * `server/pairing.py`), and listens on UDP port 5557 for a matching PC pairing claim.
 *
 * Isolation guarantee on shared Wi-Fi:
 *   - User B's PC claims carry User B's code -> silently ignored by User A's phone!
 *   - Only User A's PC entering User A's exact 8-char code can complete pairing.
 */
object PhonePairHost {

    const val PAIR_UDP_PORT = 5557
    private const val CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    private val rng = SecureRandom()
    private val JSON_MEDIA = "application/json; charset=utf-8".toMediaType()
    private val http = OkHttpClient.Builder()
        .connectTimeout(4, TimeUnit.SECONDS)
        .readTimeout(6, TimeUnit.SECONDS)
        .build()

    fun normalizeCode(raw: String): String =
        raw.uppercase().filter { it in CODE_ALPHABET }

    private fun whitenMask26(secret14: Long): Long {
        val m = (secret14 * 0x9E3779B9L) xor (secret14 shl 13) xor 0x2A5F9C3L
        return m and ((1L shl 26) - 1L)
    }

    /** Detect this phone's active private Wi-Fi IPv4 address (e.g. 192.168.0.12). */
    fun getLocalWifiIpv4(): String? {
        return try {
            var fallback: String? = null
            val ifaces = NetworkInterface.getNetworkInterfaces() ?: return null
            while (ifaces.hasMoreElements()) {
                val nif = ifaces.nextElement()
                if (!nif.isUp || nif.isLoopback) continue
                val addrs = nif.inetAddresses
                while (addrs.hasMoreElements()) {
                    val addr = addrs.nextElement()
                    if (addr is Inet4Address && !addr.isLoopbackAddress) {
                        val ip = addr.hostAddress ?: continue
                        val isWlan = nif.name.lowercase().startsWith("wlan")
                        if (isWlan && (ip.startsWith("192.168.") || ip.startsWith("10.") || ip.startsWith("172."))) {
                            return ip
                        }
                        if (fallback == null && (ip.startsWith("192.168.") || ip.startsWith("10.") || ip.startsWith("172."))) {
                            fallback = ip
                        }
                    }
                }
            }
            fallback
        } catch (_: Exception) {
            null
        }
    }

    /**
     * Encode LAN IPv4 + 14-bit random secret into a crisp 8-char alphanumeric code (`XXXX-XXXX`).
     * Exact bit-for-bit match with `server/pairing.py:decode_pair_code()`.
     */
    fun generatePairCode(ipv4: String? = getLocalWifiIpv4()): String {
        val sec = (rng.nextInt(16383) + 1).toLong() // 1..16383 (14 bits)
        var subnetType = 3L
        var ip24 = rng.nextInt(1 shl 24).toLong() and 0xFFFFFFL

        if (!ipv4.isNullOrBlank()) {
            val parts = ipv4.trim().split(".")
            if (parts.size == 4) {
                val nums = parts.mapNotNull { it.toIntOrNull()?.takeIf { n -> n in 0..255 } }
                if (nums.size == 4) {
                    val (b0, b1, b2, b3) = nums
                    when {
                        b0 == 192 && b1 == 168 -> {
                            subnetType = 0L
                            val salt8 = rng.nextInt(256).toLong()
                            ip24 = (salt8 shl 16) or (b2.toLong() shl 8) or b3.toLong()
                        }
                        b0 == 10 -> {
                            subnetType = 1L
                            ip24 = (b1.toLong() shl 16) or (b2.toLong() shl 8) or b3.toLong()
                        }
                        b0 == 172 && b1 in 16..31 -> {
                            subnetType = 2L
                            val salt4 = rng.nextInt(16).toLong()
                            ip24 = (salt4 shl 20) or ((b1 - 16).toLong() shl 16) or (b2.toLong() shl 8) or b3.toLong()
                        }
                    }
                }
            }
        }

        val top26 = ((subnetType and 0x3L) shl 24) or (ip24 and 0xFFFFFFL)
        val scrambledTop26 = top26 xor whitenMask26(sec)
        val val40 = (scrambledTop26 shl 14) or (sec and 0x3FFFL)

        val sb = StringBuilder(8)
        for (shift in 35 downTo 0 step 5) {
            sb.append(CODE_ALPHABET[((val40 ushr shift) and 0x1FL).toInt()])
        }
        val raw = sb.toString()
        return "${raw.substring(0, 4)}-${raw.substring(4, 8)}"
    }

    class PairListenerHandle(
        private val active: AtomicBoolean,
        private val closeAction: () -> Unit,
    ) {
        fun stop() {
            if (active.getAndSet(false)) {
                closeAction()
            }
        }
    }

    /**
     * Listen on UDP 5557 for a PC pairing claim carrying `expectedCode`.
     * Automatically completes pairing over HTTP with the claiming PC and invokes `onPaired`.
     */
    fun startListening(
        context: Context,
        expectedCode: String,
        deviceId: String,
        deviceName: String,
        onStatus: (String) -> Unit,
        onPaired: (PairedHostInfo) -> Unit,
    ): PairListenerHandle {
        val active = AtomicBoolean(true)
        val targetNorm = normalizeCode(expectedCode)
        var socketRef: DatagramSocket? = null
        var multicastLock: WifiManager.MulticastLock? = null

        val thread = Thread {
            try {
                val wm = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
                multicastLock = wm?.createMulticastLock("SeismicDeskPairLock")?.apply {
                    setReferenceCounted(false)
                    acquire()
                }
            } catch (_: Exception) {
            }

            try {
                val sock = DatagramSocket(null).apply {
                    reuseAddress = true
                    broadcast = true
                    soTimeout = 700
                    bind(InetSocketAddress(PAIR_UDP_PORT))
                }
                socketRef = sock
                val buf = ByteArray(2048)

                while (active.get()) {
                    try {
                        val pkt = DatagramPacket(buf, buf.size)
                        sock.receive(pkt)
                        val text = String(pkt.data, 0, pkt.length, Charsets.UTF_8).trim()
                        if (!text.startsWith("{")) continue

                        val obj = JSONObject(text)
                        if (obj.optString("type") != "SEISMIC_PAIR_CLAIM") continue

                        // Strict isolation: ONLY accept claims matching our exact active 8-char code!
                        val claimCode = normalizeCode(obj.optString("code", ""))
                        if (claimCode != targetNorm) continue

                        val claimNonce = obj.optString("claim_nonce", "")
                        val hostIp = obj.optString("host_ip", "").ifBlank { pkt.address.hostAddress ?: "" }
                        val httpPort = obj.optInt("http_port", 8000)
                        val udpPort = obj.optInt("udp_port", 5555)
                        val serverName = obj.optString("server_name", hostIp)

                        if (hostIp.isBlank() || claimNonce.isBlank()) continue
                        onStatus("Connecting to $serverName…")

                        val reqBody = JSONObject().apply {
                            put("code", claimCode)
                            put("claim_nonce", claimNonce)
                            put("device_id", deviceId)
                            put("device_name", deviceName)
                        }.toString()

                        val req = Request.Builder()
                            .url("http://$hostIp:$httpPort/api/pair/complete")
                            .post(reqBody.toRequestBody(JSON_MEDIA))
                            .build()

                        http.newCall(req).execute().use { resp ->
                            val body = resp.body?.string() ?: "{}"
                            val res = JSONObject(body)
                            if (resp.isSuccessful && res.optBoolean("ok", false)) {
                                active.set(false)
                                onPaired(
                                    PairedHostInfo(
                                        serverId = res.optString("server_id", obj.optString("server_id", "")),
                                        serverName = res.optString("server_name", serverName),
                                        hostIp = hostIp,
                                        httpPort = httpPort,
                                        udpPort = udpPort,
                                        token = res.optString("token", ""),
                                    )
                                )
                                return@Thread
                            } else {
                                onStatus(res.optString("error", "Pairing rejected — try again"))
                            }
                        }
                    } catch (_: java.net.SocketTimeoutException) {
                        // Normal poll tick
                    } catch (_: Exception) {
                        if (!active.get()) break
                    }
                }
            } catch (e: Exception) {
                if (active.get()) {
                    onStatus("Wi-Fi listener error: ${e.message ?: "check Wi-Fi"}")
                }
            } finally {
                try {
                    socketRef?.close()
                } catch (_: Exception) {
                }
                try {
                    if (multicastLock?.isHeld == true) multicastLock?.release()
                } catch (_: Exception) {
                }
            }
        }.apply { start() }

        return PairListenerHandle(active) {
            try {
                socketRef?.close()
            } catch (_: Exception) {
            }
            thread.interrupt()
        }
    }
}
