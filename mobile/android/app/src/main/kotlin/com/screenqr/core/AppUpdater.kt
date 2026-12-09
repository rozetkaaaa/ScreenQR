package com.screenqr.core

import android.content.Context
import com.screenqr.BuildConfig
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.io.FileInputStream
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
 * Native Android release update checker for ScreenQR.
 *
 * Fetches the canonical GitHub Pages manifest (`https://rozetkaaaa.github.io/ScreenQR/version.json`)
 * with automatic fallback to GitHub Releases API (`https://api.github.com/repos/rozetkaaaa/ScreenQR/releases/latest`),
 * compares SemVer against [BuildConfig.VERSION_NAME], and returns verified release metadata so the user
 * can open the official HTTPS release page cleanly in their browser (zero REQUEST_INSTALL_PACKAGES).
 */
class AppUpdater(
    @Suppress("unused") private val context: Context,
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

    companion object {
        const val CANONICAL_MANIFEST_URL = "https://rozetkaaaa.github.io/ScreenQR/version.json"
        const val FALLBACK_GITHUB_API_URL = "https://api.github.com/repos/rozetkaaaa/ScreenQR/releases/latest"
        const val DEFAULT_RELEASES_URL = "https://github.com/rozetkaaaa/ScreenQR/releases/latest"
        private const val DEFAULT_APK_NAME = "ScreenQR-android.apk"
        private const val DEFAULT_TIMEOUT_MS = 10_000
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

        private fun ByteArray.toHexString(): String {
            val sb = StringBuilder(size * 2)
            for (b in this) {
                sb.append(String.format("%02x", b.toInt() and 0xff))
            }
            return sb.toString()
        }
    }
}
