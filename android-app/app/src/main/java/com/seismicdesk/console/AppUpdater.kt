package com.seismicdesk.console

import android.content.Context
import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.content.FileProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileInputStream
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

data class ReleaseInfo(
    val tagName: String,
    val version: String,
    val publishedDate: String,
    val apkName: String,
    val apkUrl: String,
    val apkSizeBytes: Long,
    val expectedSha256: String?,
    val checksumsUrl: String?,
    val isNewer: Boolean,
)

data class UpdateVerificationResult(
    val apkFile: File,
    val sha256Hex: String,
    val sha256Matched: Boolean,
    val signerSha256: String,
    val signerVerified: Boolean,
)

/**
 * Cryptographically verified GitHub Releases in-app updater for Seismic Desk.
 *
 * Security model:
 *  1. Queries GitHub Releases API (public repo needs no secret; optional local token supported).
 *  2. Downloads the release APK with live progress into app-private cache (`cache/updates/`).
 *  3. Verifies SHA-256 digest against GitHub's asset digest / `SHA256SUMS.txt` when present.
 *  4. Verifies the APK's Android signing certificate SHA-256 fingerprint matches
 *     `BuildConfig.TRUSTED_SIGNER_SHA256` (our official release keystore) before installing!
 */
object AppUpdater {

    private val http = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .followRedirects(true)
        .build()

    private fun buildRequest(url: String, token: String?, accept: String = "application/vnd.github+json"): Request {
        val builder = Request.Builder()
            .url(url)
            .header("Accept", accept)
            .header("Cache-Control", "no-cache")
            .header("User-Agent", "SeismicDesk-Android/${BuildConfig.VERSION_NAME}")
        val cleanToken = token?.trim().orEmpty()
        if (cleanToken.isNotEmpty()) {
            builder.header("Authorization", "Bearer $cleanToken")
        }
        return builder.build()
    }

    suspend fun checkLatestRelease(token: String? = null): Result<ReleaseInfo> = withContext(Dispatchers.IO) {
        runCatching {
            val repo = BuildConfig.GITHUB_REPO
            val releaseObj = fetchLatestReleaseJson(repo, token)
                ?: error("No GitHub Release with an Android APK found yet.")

            val tagName = releaseObj.optString("tag_name", "v0.0.0")
            val version = normalizeVersion(tagName)
            val rawDate = releaseObj.optString("published_at", "").ifBlank { releaseObj.optString("created_at", "") }
            val publishedDate = formatReleaseDate(rawDate)
            val assets = releaseObj.optJSONArray("assets") ?: JSONArray()

            var apkAsset: JSONObject? = null
            var checksumsUrl: String? = null

            for (i in 0 until assets.length()) {
                val asset = assets.getJSONObject(i)
                val name = asset.optString("name", "")
                val lower = name.lowercase()
                if (lower.endsWith(".apk")) {
                    // Prefer explicitly named Android release APK
                    if (apkAsset == null || lower.contains("android") || lower.contains("seismic")) {
                        apkAsset = asset
                    }
                } else if (lower == "sha256sums.txt" || lower.contains("sha256")) {
                    checksumsUrl = asset.optString("browser_download_url", "").ifBlank { null }
                }
            }

            val chosenApk = apkAsset ?: error("Release $tagName does not contain an .apk asset.")
            val apkName = chosenApk.optString("name", "SeismicDesk-Android.apk")
            val apkUrl = chosenApk.optString("browser_download_url", "")
            val apkSize = chosenApk.optLong("size", 0L)

            // GitHub Releases API may provide `"digest": "sha256:<hex>"` directly on each asset
            var expectedSha256 = chosenApk.optString("digest", "")
                .removePrefix("sha256:")
                .trim()
                .lowercase()
                .takeIf { it.length == 64 && it.all { c -> c in "0123456789abcdef" } }

            // Otherwise parse SHA256SUMS.txt published in the same release
            if (expectedSha256 == null && checksumsUrl != null) {
                expectedSha256 = fetchSha256FromChecksums(checksumsUrl, apkName, token)
            }

            ReleaseInfo(
                tagName = tagName,
                version = version,
                publishedDate = publishedDate,
                apkName = apkName,
                apkUrl = apkUrl,
                apkSizeBytes = apkSize,
                expectedSha256 = expectedSha256,
                checksumsUrl = checksumsUrl,
                isNewer = compareVersions(version, BuildConfig.VERSION_NAME) > 0,
            )
        }
    }

    private fun fetchLatestReleaseJson(repo: String, token: String?): JSONObject? {
        // Scan up to 30 published releases and ALWAYS select the single highest semantic version
        // containing an Android APK — guarantees jumping straight from 2–3+ old versions directly
        // to the absolute latest version!
        http.newCall(buildRequest("https://api.github.com/repos/$repo/releases?per_page=30", token)).execute().use { resp ->
            if (resp.code == 401 || resp.code == 403) {
                error("GitHub API access denied (${resp.code}). Check token or rate limit.")
            }
            if (resp.isSuccessful) {
                val arr = JSONArray(resp.body?.string().orEmpty())
                var bestObj: JSONObject? = null
                var bestVer: String? = null
                for (i in 0 until arr.length()) {
                    val obj = arr.getJSONObject(i)
                    if (obj.optBoolean("draft", false) || obj.optBoolean("prerelease", false)) continue
                    if (!hasApkAsset(obj)) continue
                    val ver = normalizeVersion(obj.optString("tag_name", ""))
                    if (ver.isBlank()) continue
                    if (bestVer == null || compareVersions(ver, bestVer) > 0) {
                        bestVer = ver
                        bestObj = obj
                    }
                }
                if (bestObj != null) return bestObj
            }
        }

        // Fallback to /releases/latest if list endpoint returned nothing
        http.newCall(buildRequest("https://api.github.com/repos/$repo/releases/latest", token)).execute().use { resp ->
            if (resp.isSuccessful) {
                val body = resp.body?.string().orEmpty()
                if (body.isNotBlank()) {
                    val obj = JSONObject(body)
                    if (hasApkAsset(obj)) return obj
                }
            }
        }
        return null
    }

    private fun hasApkAsset(release: JSONObject): Boolean {
        val assets = release.optJSONArray("assets") ?: return false
        for (i in 0 until assets.length()) {
            val name = assets.getJSONObject(i).optString("name", "").lowercase()
            if (name.endsWith(".apk")) return true
        }
        return false
    }

    private fun fetchSha256FromChecksums(url: String, apkName: String, token: String?): String? {
        return runCatching {
            http.newCall(buildRequest(url, token, accept = "application/octet-stream")).execute().use { resp ->
                if (!resp.isSuccessful) return@runCatching null
                val text = resp.body?.string().orEmpty()
                for (line in text.lineSequence()) {
                    val parts = line.trim().split(Regex("\\s+"))
                    if (parts.size >= 2) {
                        val hash = parts[0].trim().lowercase()
                        val file = parts.last().trim().removePrefix("*")
                        if (file.equals(apkName, ignoreCase = true) && hash.length == 64) {
                            return@runCatching hash
                        }
                    }
                }
                null
            }
        }.getOrNull()
    }

    suspend fun downloadAndVerifyApk(
        context: Context,
        release: ReleaseInfo,
        token: String? = null,
        onProgress: (Float, String) -> Unit,
    ): Result<UpdateVerificationResult> = withContext(Dispatchers.IO) {
        runCatching {
            val updatesDir = File(context.cacheDir, "updates").apply { mkdirs() }
            // Clean previous cached APKs
            updatesDir.listFiles()?.forEach { it.delete() }

            val targetFile = File(updatesDir, release.apkName.replace(Regex("[^a-zA-Z0-9._-]"), "_"))
            onProgress(0.02f, "Downloading ${release.apkName}…")

            http.newCall(buildRequest(release.apkUrl, token, accept = "application/octet-stream")).execute().use { resp ->
                if (!resp.isSuccessful) {
                    error("APK download failed (HTTP ${resp.code})")
                }
                val body = resp.body ?: error("Empty download response")
                val totalBytes = body.contentLength().takeIf { it > 0 } ?: release.apkSizeBytes
                val digest = MessageDigest.getInstance("SHA-256")

                body.byteStream().use { input ->
                    targetFile.outputStream().use { output ->
                        val buffer = ByteArray(16 * 1024)
                        var downloaded = 0L
                        var lastReport = 0L
                        while (true) {
                            val read = input.read(buffer)
                            if (read <= 0) break
                            output.write(buffer, 0, read)
                            digest.update(buffer, 0, read)
                            downloaded += read
                            val now = System.currentTimeMillis()
                            if (now - lastReport > 120 && totalBytes > 0) {
                                lastReport = now
                                val pct = (downloaded.toFloat() / totalBytes.toFloat()).coerceIn(0f, 0.92f)
                                val mbDone = downloaded / (1024f * 1024f)
                                val mbTot = totalBytes / (1024f * 1024f)
                                onProgress(pct, String.format("Downloading %.1f / %.1f MB…", mbDone, mbTot))
                            }
                        }
                    }
                }

                val actualSha256 = digest.digest().joinToString("") { "%02x".format(it) }
                onProgress(0.95f, "Verifying SHA-256 & APK release signature…")

                // Layer 1: Verify SHA-256 checksum against GitHub Release digest / SHA256SUMS.txt
                val shaMatched = if (release.expectedSha256 != null) {
                    if (!actualSha256.equals(release.expectedSha256, ignoreCase = true)) {
                        targetFile.delete()
                        error("SHA-256 verification failed! Downloaded APK does not match GitHub Release checksum.")
                    }
                    true
                } else {
                    false
                }

                // Layer 2: Verify APK Signing Certificate matches BuildConfig.TRUSTED_SIGNER_SHA256
                val apkSigner = getApkSigningCertSha256(context, targetFile)
                    ?: run {
                        targetFile.delete()
                        error("Could not read signing certificate from downloaded APK.")
                    }

                val expectedSigner = BuildConfig.TRUSTED_SIGNER_SHA256.replace(":", "").uppercase()
                if (!apkSigner.equals(expectedSigner, ignoreCase = true)) {
                    targetFile.delete()
                    error("Signature verification failed! APK is not signed by the trusted Seismic Desk release key.")
                }

                // Verify package name matches our app
                val archivePkg = getApkPackageName(context, targetFile)
                if (archivePkg != context.packageName) {
                    targetFile.delete()
                    error("Package mismatch ($archivePkg != ${context.packageName}).")
                }

                onProgress(1.0f, "Verified! Opening installer…")
                UpdateVerificationResult(
                    apkFile = targetFile,
                    sha256Hex = actualSha256,
                    sha256Matched = shaMatched,
                    signerSha256 = apkSigner,
                    signerVerified = true,
                )
            }
        }
    }

    fun canInstallPackages(context: Context): Boolean {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            context.packageManager.canRequestPackageInstalls()
        } else {
            true
        }
    }

    fun openInstallPermissionSettings(context: Context) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val intent = Intent(
                Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                Uri.parse("package:${context.packageName}")
            ).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(intent)
        }
    }

    fun launchApkInstaller(context: Context, apkFile: File) {
        val uri = FileProvider.getUriForFile(
            context,
            "${context.packageName}.fileprovider",
            apkFile
        )
        val intent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(uri, "application/vnd.android.package-archive")
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        context.startActivity(intent)
    }

    private fun getApkPackageName(context: Context, apkFile: File): String? {
        val pm = context.packageManager
        val info: PackageInfo? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            pm.getPackageArchiveInfo(apkFile.absolutePath, PackageManager.PackageInfoFlags.of(0))
        } else {
            @Suppress("DEPRECATION")
            pm.getPackageArchiveInfo(apkFile.absolutePath, 0)
        }
        return info?.packageName
    }

    private fun getApkSigningCertSha256(context: Context, apkFile: File): String? {
        val pm = context.packageManager
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            val info = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                pm.getPackageArchiveInfo(
                    apkFile.absolutePath,
                    PackageManager.PackageInfoFlags.of(PackageManager.GET_SIGNING_CERTIFICATES.toLong())
                )
            } else {
                @Suppress("DEPRECATION")
                pm.getPackageArchiveInfo(apkFile.absolutePath, PackageManager.GET_SIGNING_CERTIFICATES)
            }
            val sig = info?.signingInfo?.apkContentsSigners?.firstOrNull()
                ?: info?.signingInfo?.signingCertificateHistory?.firstOrNull()
            sig?.toByteArray()?.let { sha256Upper(it) }
        } else {
            @Suppress("DEPRECATION")
            val info = pm.getPackageArchiveInfo(apkFile.absolutePath, PackageManager.GET_SIGNATURES)
            @Suppress("DEPRECATION")
            info?.signatures?.firstOrNull()?.toByteArray()?.let { sha256Upper(it) }
        }
    }

    private fun sha256Upper(bytes: ByteArray): String {
        return MessageDigest.getInstance("SHA-256")
            .digest(bytes)
            .joinToString("") { "%02X".format(it) }
    }

    fun shortFingerprint(): String {
        val fp = BuildConfig.TRUSTED_SIGNER_SHA256
        return if (fp.length >= 12) "${fp.take(8)}…${fp.takeLast(4)}" else fp
    }

    private fun normalizeVersion(raw: String): String {
        return raw.trim().removePrefix("v").removePrefix("V")
    }

    private fun formatReleaseDate(iso: String): String {
        if (iso.length < 10) return "—"
        val ymd = iso.substring(0, 10).split("-")
        if (ymd.size != 3) return iso.substring(0, 10)
        val months = listOf("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
        val m = ymd[1].toIntOrNull()?.minus(1)?.takeIf { it in 0..11 } ?: return iso.substring(0, 10)
        val d = ymd[2].toIntOrNull() ?: return iso.substring(0, 10)
        return "${months[m]} $d, ${ymd[0]}"
    }

    fun compareVersions(a: String, b: String): Int {
        val pa = normalizeVersion(a).split(".", "-").mapNotNull { it.toIntOrNull() }
        val pb = normalizeVersion(b).split(".", "-").mapNotNull { it.toIntOrNull() }
        val maxLen = maxOf(pa.size, pb.size)
        for (i in 0 until maxLen) {
            val va = pa.getOrElse(i) { 0 }
            val vb = pb.getOrElse(i) { 0 }
            if (va != vb) return va.compareTo(vb)
        }
        return 0
    }
}
