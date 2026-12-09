package com.screenqr.core

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.content.FileProvider
import com.screenqr.BuildConfig
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

/**
 * Thrown when an OTA update manifest or downloaded APK fails cryptographic or transport validation.
 */
class UpdateVerificationException(message: String, cause: Throwable? = null) : IOException(message, cause)

/**
 * Structured representation of an available or current ScreenQR Android release.
 */
data class AppUpdateInfo(
    val currentVersion: String,
    val latestVersion: String,
    val tag: String,
    val isUpdateAvailable: Boolean,
    val releaseNotes: String,
    val releasePageUrl: String,
    val apkName: String,
    val apkUrl: String,
    val apkSha256: String,
    val apkSizeBytes: Long,
    val source: String,
)

/**
 * Result of attempting to launch the system APK installer.
 */
sealed class InstallLaunchResult {
    data object Launched : InstallLaunchResult()
    data class PermissionRequired(val settingsIntent: Intent) : InstallLaunchResult()
    data class Failed(val reason: String) : InstallLaunchResult()
}

/**
 * Native Android OTA Auto-Updater for ScreenQR.
 *
 * Fetches the canonical GitHub Pages manifest (`https://rozetkaaaa.github.io/ScreenQR/version.json`)
 * with automatic fallback to GitHub Releases API (`https://api.github.com/repos/rozetkaaaa/ScreenQR/releases/latest`),
 * compares SemVer against [BuildConfig.VERSION_NAME], downloads the Android APK to the app cache directory,
 * strictly verifies its SHA-256 checksum, and launches the native Android package installer via [FileProvider].
 */
class AppUpdater(
    private val context: Context,
    private val currentVersion: String = BuildConfig.VERSION_NAME,
    private val manifestUrl: String = CANONICAL_MANIFEST_URL,
    private val fallbackApiUrl: String = FALLBACK_GITHUB_API_URL,
) {

    /**
     * Checks for a newer Android APK release using the canonical manifest first,
     * then falling back to the GitHub Releases API if unreachable.
     */
    suspend fun checkForUpdate(timeoutMs: Int = DEFAULT_TIMEOUT_MS): AppUpdateInfo = withContext(Dispatchers.IO) {
        val primary = runCatching { fetchFromCanonicalManifest(timeoutMs) }.getOrNull()
        if (primary != null) {
            return@withContext primary
        }
        fetchFromGitHubApi(timeoutMs)
    }

    /**
     * Downloads the APK asset into `cacheDir/updates/`, computes its SHA-256 digest,
     * and enforces strict checksum equality before returning the verified APK file.
     */
    suspend fun downloadAndVerifyApk(
        info: AppUpdateInfo,
        onProgress: ((downloadedBytes: Long, totalBytes: Long) -> Unit)? = null,
        timeoutMs: Int = DOWNLOAD_TIMEOUT_MS,
    ): File = withContext(Dispatchers.IO) {
        if (!isValidHttpsUrl(info.apkUrl)) {
            throw UpdateVerificationException("Refusing non-HTTPS APK download URL")
        }
        val expectedHash = normalizeSha256(info.apkSha256)
            ?: throw UpdateVerificationException("Missing or invalid SHA-256 digest for APK asset")

        val updatesDir = File(context.cacheDir, UPDATES_SUBDIR).apply { mkdirs() }
        cleanupOldFiles(updatesDir)

        val safeVersion = info.latestVersion.replace(Regex("[^A-Za-z0-9._-]"), "_")
        val partFile = File(updatesDir, "ScreenQR-$safeVersion.apk.part")
        val finalFile = File(updatesDir, "ScreenQR-$safeVersion.apk")

        if (partFile.exists()) partFile.delete()
        if (finalFile.exists()) finalFile.delete()

        val conn = openHttpsConnection(info.apkUrl, timeoutMs, acceptHeader = "application/octet-stream")
        try {
            val code = conn.responseCode
            if (code !in 200..299) {
                throw IOException("APK download failed with HTTP $code")
            }

            val totalBytes = conn.contentLengthLong.takeIf { it > 0L } ?: info.apkSizeBytes
            val digest = MessageDigest.getInstance("SHA-256")
            var downloaded = 0L
            var lastReported = 0L

            BufferedInputStream(conn.inputStream).use { input ->
                FileOutputStream(partFile).use { output ->
                    val buffer = ByteArray(16 * 1024)
                    while (true) {
                        val read = input.read(buffer)
                        if (read <= 0) break
                        output.write(buffer, 0, read)
                        digest.update(buffer, 0, read)
                        downloaded += read
                        if (onProgress != null && (downloaded - lastReported >= 64 * 1024 || downloaded == totalBytes)) {
                            lastReported = downloaded
                            onProgress(downloaded, totalBytes)
                        }
                    }
                    output.flush()
                }
            }

            onProgress?.invoke(downloaded, totalBytes)

            val actualHash = digest.digest().toHexString()
            if (!MessageDigest.isEqual(actualHash.toByteArray(Charsets.US_ASCII), expectedHash.toByteArray(Charsets.US_ASCII))) {
                partFile.delete()
                throw UpdateVerificationException(
                    "APK SHA-256 mismatch: expected=$expectedHash actual=$actualHash",
                )
            }

            if (!partFile.renameTo(finalFile)) {
                // Fallback copy if rename fails across storage boundaries
                partFile.copyTo(finalFile, overwrite = true)
                partFile.delete()
            }

            // Re-verify final file hash on disk as defense in depth
            val verifiedOnDisk = computeFileSha256(finalFile)
            if (!MessageDigest.isEqual(verifiedOnDisk.toByteArray(Charsets.US_ASCII), expectedHash.toByteArray(Charsets.US_ASCII))) {
                finalFile.delete()
                throw UpdateVerificationException("On-disk SHA-256 verification failed after move")
            }

            finalFile
        } catch (err: Throwable) {
            partFile.delete()
            throw err
        } finally {
            conn.disconnect()
        }
    }

    /**
     * Launches the native Android APK installer via [FileProvider].
     * On Android 8+ (API 26+), checks [android.content.pm.PackageManager.canRequestPackageInstalls]
     * first and returns [InstallLaunchResult.PermissionRequired] with the system settings intent if needed.
     */
    fun launchApkInstaller(apkFile: File): InstallLaunchResult {
        if (!apkFile.exists() || !apkFile.isFile) {
            return InstallLaunchResult.Failed("APK file does not exist")
        }
        if (!canInstallPackages(context)) {
            return InstallLaunchResult.PermissionRequired(buildUnknownSourcesSettingsIntent(context))
        }

        return try {
            val authority = "${context.packageName}.fileprovider"
            val apkUri = FileProvider.getUriForFile(context, authority, apkFile)
            val installIntent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(apkUri, APK_MIME_TYPE)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(installIntent)
            InstallLaunchResult.Launched
        } catch (err: Throwable) {
            InstallLaunchResult.Failed(err.message ?: "Unable to launch package installer")
        }
    }

    private fun fetchFromCanonicalManifest(timeoutMs: Int): AppUpdateInfo {
        val body = httpGetString(manifestUrl, timeoutMs)
        val root = JSONObject(body)
        val latestVersion = root.optString("version", "").trim().removePrefix("v").removePrefix("V")
        if (latestVersion.isEmpty()) {
            throw UpdateVerificationException("Manifest missing version field")
        }

        val tag = root.optString("tag", "v$latestVersion").trim()
        val releaseNotes = root.optString("release_notes", "").trim()
        val releasePageUrl = root.optString("release_page_url", DEFAULT_RELEASES_URL).trim()
            .ifEmpty { DEFAULT_RELEASES_URL }

        val assets = root.optJSONObject("assets")
        val apkObj = assets?.optJSONObject("android_apk")
        val apkName = apkObj?.optString("name", DEFAULT_APK_NAME).orEmpty().ifEmpty { DEFAULT_APK_NAME }
        val apkUrl = apkObj?.optString("url", "").orEmpty().trim()
        val apkSha256 = apkObj?.optString("sha256", "").orEmpty().trim().lowercase()
        val apkSize = apkObj?.optLong("size", 0L) ?: 0L

        return AppUpdateInfo(
            currentVersion = currentVersion,
            latestVersion = latestVersion,
            tag = tag,
            isUpdateAvailable = isNewerVersion(latestVersion, currentVersion),
            releaseNotes = releaseNotes,
            releasePageUrl = releasePageUrl,
            apkName = apkName,
            apkUrl = apkUrl,
            apkSha256 = apkSha256,
            apkSizeBytes = apkSize,
            source = "pages_manifest",
        )
    }

    private fun fetchFromGitHubApi(timeoutMs: Int): AppUpdateInfo {
        val body = httpGetString(fallbackApiUrl, timeoutMs, acceptHeader = "application/vnd.github+json")
        val root = JSONObject(body)
        val tag = root.optString("tag_name", "").trim()
        val latestVersion = tag.removePrefix("v").removePrefix("V")
        if (latestVersion.isEmpty()) {
            throw UpdateVerificationException("GitHub release missing tag_name")
        }

        val releaseNotes = root.optString("body", "").trim()
        val releasePageUrl = root.optString("html_url", DEFAULT_RELEASES_URL).trim()
            .ifEmpty { DEFAULT_RELEASES_URL }

        val assetsArr = root.optJSONArray("assets")
        var apkName = DEFAULT_APK_NAME
        var apkUrl = ""
        var apkSha256 = ""
        var apkSize = 0L
        var checksumsUrl = ""

        if (assetsArr != null) {
            for (i in 0 until assetsArr.length()) {
                val asset = assetsArr.optJSONObject(i) ?: continue
                val name = asset.optString("name", "")
                val dlUrl = asset.optString("browser_download_url", "")
                if (name.endsWith(".apk", ignoreCase = true) && apkUrl.isEmpty()) {
                    apkName = name
                    apkUrl = dlUrl
                    apkSize = asset.optLong("size", 0L)
                    val digestField = asset.optString("digest", "").trim()
                    if (digestField.startsWith("sha256:", ignoreCase = true)) {
                        apkSha256 = digestField.substringAfter(':').trim().lowercase()
                    }
                } else if (name.equals("SHA256SUMS.txt", ignoreCase = true)) {
                    checksumsUrl = dlUrl
                }
            }
        }

        // Resolve SHA-256 from SHA256SUMS.txt asset if GitHub API did not include inline digest
        if (apkSha256.isEmpty() && apkUrl.isNotEmpty() && isValidHttpsUrl(checksumsUrl)) {
            val sumsText = runCatching { httpGetString(checksumsUrl, timeoutMs) }.getOrNull()
            if (sumsText != null) {
                apkSha256 = parseSha256FromSums(sumsText, apkName).orEmpty()
            }
        }

        return AppUpdateInfo(
            currentVersion = currentVersion,
            latestVersion = latestVersion,
            tag = tag.ifEmpty { "v$latestVersion" },
            isUpdateAvailable = isNewerVersion(latestVersion, currentVersion),
            releaseNotes = releaseNotes,
            releasePageUrl = releasePageUrl,
            apkName = apkName,
            apkUrl = apkUrl,
            apkSha256 = apkSha256,
            apkSizeBytes = apkSize,
            source = "github_api",
        )
    }

    private fun httpGetString(
        urlStr: String,
        timeoutMs: Int,
        acceptHeader: String = "application/json",
    ): String {
        val conn = openHttpsConnection(urlStr, timeoutMs, acceptHeader)
        try {
            val code = conn.responseCode
            if (code !in 200..299) {
                throw IOException("HTTP $code while fetching $urlStr")
            }
            return conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
        } finally {
            conn.disconnect()
        }
    }

    private fun openHttpsConnection(
        initialUrl: String,
        timeoutMs: Int,
        acceptHeader: String,
    ): HttpURLConnection {
        var current = initialUrl
        for (hop in 0..MAX_REDIRECTS) {
            if (!isValidHttpsUrl(current)) {
                throw UpdateVerificationException("Blocked non-HTTPS redirect or URL: $current")
            }
            val conn = (URL(current).openConnection() as HttpURLConnection).apply {
                instanceFollowRedirects = false
                requestMethod = "GET"
                connectTimeout = timeoutMs
                readTimeout = timeoutMs
                useCaches = false
                setRequestProperty("User-Agent", "ScreenQR-Android/$currentVersion")
                setRequestProperty("Accept", acceptHeader)
                setRequestProperty("Cache-Control", "no-cache")
            }
            val code = conn.responseCode
            if (code in listOf(
                    HttpURLConnection.HTTP_MOVED_PERM,
                    HttpURLConnection.HTTP_MOVED_TEMP,
                    HttpURLConnection.HTTP_SEE_OTHER,
                    307,
                    308,
                )
            ) {
                val location = conn.getHeaderField("Location")
                conn.disconnect()
                if (location.isNullOrBlank()) {
                    throw IOException("Redirect without Location header")
                }
                current = URL(URL(current), location).toString()
                continue
            }
            return conn
        }
        throw IOException("Too many redirects while fetching $initialUrl")
    }

    private fun cleanupOldFiles(dir: File) {
        dir.listFiles()?.forEach { f ->
            if (f.isFile && (f.name.endsWith(".apk") || f.name.endsWith(".part"))) {
                runCatching { f.delete() }
            }
        }
    }

    companion object {
        const val CANONICAL_MANIFEST_URL = "https://rozetkaaaa.github.io/ScreenQR/version.json"
        const val FALLBACK_GITHUB_API_URL = "https://api.github.com/repos/rozetkaaaa/ScreenQR/releases/latest"
        const val DEFAULT_RELEASES_URL = "https://github.com/rozetkaaaa/ScreenQR/releases/latest"
        private const val DEFAULT_APK_NAME = "ScreenQR-android.apk"
        private const val APK_MIME_TYPE = "application/vnd.android.package-archive"
        private const val UPDATES_SUBDIR = "updates"
        private const val DEFAULT_TIMEOUT_MS = 10_000
        private const val DOWNLOAD_TIMEOUT_MS = 120_000
        private const val MAX_REDIRECTS = 5

        private val SEMVER_REGEX = Regex("""^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:[-+](.+))?$""", RegexOption.IGNORE_CASE)
        private val SHA256_REGEX = Regex("""^[0-9a-f]{64}$""")

        data class ParsedSemVer(
            val major: Int,
            val minor: Int,
            val patch: Int,
            val prerelease: String,
        )

        /**
         * Parses a SemVer string such as `1.1.0`, `v1.2.3`, or `1.1.0-beta.1`.
         */
        fun parseSemver(version: String): ParsedSemVer {
            val cleaned = version.trim()
            val match = SEMVER_REGEX.matchEntire(cleaned) ?: return ParsedSemVer(0, 0, 0, "")
            val major = match.groupValues[1].toIntOrNull() ?: 0
            val minor = match.groupValues[2].toIntOrNull() ?: 0
            val patch = match.groupValues[3].toIntOrNull() ?: 0
            val pre = match.groupValues[4].trim()
            return ParsedSemVer(major, minor, patch, pre)
        }

        /**
         * Returns `true` if [latest] is strictly newer than [current].
         * Strips `-debug` build suffixes on [current] so local debug installs do not loop-prompt
         * for the same release version.
         */
        fun isNewerVersion(latest: String, current: String): Boolean {
            val normalizedCurrent = current.trim().removeSuffix("-debug")
            val a = parseSemver(latest)
            val b = parseSemver(normalizedCurrent)
            if (a.major != b.major) return a.major > b.major
            if (a.minor != b.minor) return a.minor > b.minor
            if (a.patch != b.patch) return a.patch > b.patch
            if (a.prerelease == b.prerelease) return false
            if (a.prerelease.isEmpty() && b.prerelease.isNotEmpty()) return true
            if (a.prerelease.isNotEmpty() && b.prerelease.isEmpty()) return false
            return a.prerelease > b.prerelease
        }

        fun normalizeSha256(value: String?): String? {
            val cleaned = value?.trim()?.lowercase()?.removePrefix("sha256:") ?: return null
            return cleaned.takeIf { SHA256_REGEX.matches(it) }
        }

        fun isValidHttpsUrl(url: String?): Boolean {
            if (url.isNullOrBlank()) return false
            return runCatching {
                val parsed = URL(url.trim())
                parsed.protocol.equals("https", ignoreCase = true) && !parsed.host.isNullOrBlank()
            }.getOrDefault(false)
        }

        fun parseSha256FromSums(sumsContent: String, targetFileName: String): String? {
            for (line in sumsContent.lineSequence()) {
                val trimmed = line.trim()
                if (trimmed.isEmpty() || trimmed.startsWith("#")) continue
                val parts = trimmed.split(Regex("""\s+"""), limit = 2)
                if (parts.size < 2) continue
                val hash = normalizeSha256(parts[0]) ?: continue
                val fileName = parts[1].trim().removePrefix("*").substringAfterLast('/')
                if (fileName.equals(targetFileName, ignoreCase = true)) {
                    return hash
                }
            }
            return null
        }

        fun computeFileSha256(file: File): String {
            val digest = MessageDigest.getInstance("SHA-256")
            FileInputStream(file).use { input ->
                val buffer = ByteArray(16 * 1024)
                while (true) {
                    val read = input.read(buffer)
                    if (read <= 0) break
                    digest.update(buffer, 0, read)
                }
            }
            return digest.digest().toHexString()
        }

        fun canInstallPackages(context: Context): Boolean {
            return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                context.packageManager.canRequestPackageInstalls()
            } else {
                true
            }
        }

        fun buildUnknownSourcesSettingsIntent(context: Context): Intent {
            return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                Intent(
                    Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    Uri.parse("package:${context.packageName}"),
                )
            } else {
                Intent(Settings.ACTION_SECURITY_SETTINGS)
            }
        }

        private fun ByteArray.toHexString(): String {
            val sb = StringBuilder(size * 2)
            for (b in this) {
                sb.append(String.format("%02x", b.toInt() and 0xff))
            }
            return sb.toString()
        }
    }
}
