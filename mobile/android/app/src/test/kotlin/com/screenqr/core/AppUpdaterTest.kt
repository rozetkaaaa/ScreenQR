package com.screenqr.core

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import java.io.File

class AppUpdaterTest {

    @Test
    fun `isNewerVersion compares semver and handles v prefix and debug suffix`() {
        assertTrue(AppUpdater.isNewerVersion("1.2.0", "1.1.0"))
        assertTrue(AppUpdater.isNewerVersion("v1.1.1", "1.1.0"))
        assertTrue(AppUpdater.isNewerVersion("2.0.0", "1.9.9"))
        assertFalse(AppUpdater.isNewerVersion("1.1.0", "1.1.0"))
        assertFalse(AppUpdater.isNewerVersion("1.1.0", "1.1.0-debug"))
        assertFalse(AppUpdater.isNewerVersion("1.0.9", "1.1.0"))
        assertTrue(AppUpdater.isNewerVersion("1.1.0", "1.1.0-rc1"))
        assertFalse(AppUpdater.isNewerVersion("1.1.0-rc1", "1.1.0"))
    }

    @Test
    fun `parseSha256FromSums extracts matching asset hash cleanly`() {
        val sampleHash = "a".repeat(64)
        val otherHash = "b".repeat(64)
        val sums = """
            $otherHash  ScreenQR.exe
            $sampleHash *dist/ScreenQR-android.apk
        """.trimIndent()

        assertEquals(sampleHash, AppUpdater.parseSha256FromSums(sums, "ScreenQR-android.apk"))
        assertNull(AppUpdater.parseSha256FromSums(sums, "Missing.apk"))
    }

    @Test
    fun `normalizeSha256 rejects malformed digests and accepts 64-char hex`() {
        val valid = "0123456789abcdef".repeat(4)
        assertEquals(valid, AppUpdater.normalizeSha256("SHA256:${valid.uppercase()}"))
        assertNull(AppUpdater.normalizeSha256("not-a-hash"))
        assertNull(AppUpdater.normalizeSha256(""))
        assertNull(AppUpdater.normalizeSha256(null))
    }

    @Test
    fun `isValidHttpsUrl enforces strict HTTPS transport`() {
        assertTrue(AppUpdater.isValidHttpsUrl("https://rozetkaaaa.github.io/ScreenQR/version.json"))
        assertFalse(AppUpdater.isValidHttpsUrl("http://rozetkaaaa.github.io/ScreenQR/version.json"))
        assertFalse(AppUpdater.isValidHttpsUrl("file:///tmp/evil.apk"))
        assertFalse(AppUpdater.isValidHttpsUrl(""))
    }

    @Test
    fun `computeFileSha256 computes exact digest for temp file`() {
        val tmp = File.createTempFile("screenqr_sha_test", ".bin")
        try {
            tmp.writeText("screenqr-v1.1.0", Charsets.UTF_8)
            val hash = AppUpdater.computeFileSha256(tmp)
            assertEquals(64, hash.length)
            assertEquals(hash, AppUpdater.normalizeSha256(hash))
        } finally {
            tmp.delete()
        }
    }
}
