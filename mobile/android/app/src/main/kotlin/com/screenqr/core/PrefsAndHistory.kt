package com.screenqr.core

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper

/**
 * SharedPreferences-backed user preferences for ScreenQR Android.
 */
class ScreenQRPrefs(context: Context) {

    private val prefs = context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    var volumeChordEnabled: Boolean
        get() = prefs.getBoolean(KEY_VOLUME_CHORD, true)
        set(value) = prefs.edit().putBoolean(KEY_VOLUME_CHORD, value).apply()

    var autoCopyEnabled: Boolean
        get() = prefs.getBoolean(KEY_AUTO_COPY, true)
        set(value) = prefs.edit().putBoolean(KEY_AUTO_COPY, value).apply()

    var hapticsEnabled: Boolean
        get() = prefs.getBoolean(KEY_HAPTICS, true)
        set(value) = prefs.edit().putBoolean(KEY_HAPTICS, value).apply()

    var saveHistoryEnabled: Boolean
        get() = prefs.getBoolean(KEY_SAVE_HISTORY, true)
        set(value) = prefs.edit().putBoolean(KEY_SAVE_HISTORY, value).apply()

    var lastScanTimestampMs: Long
        get() = prefs.getLong(KEY_LAST_SCAN_MS, 0L)
        set(value) = prefs.edit().putLong(KEY_LAST_SCAN_MS, value).apply()

    companion object {
        private const val PREFS_NAME = "screenqr_prefs"
        private const val KEY_VOLUME_CHORD = "volume_chord_enabled"
        private const val KEY_AUTO_COPY = "auto_copy_enabled"
        private const val KEY_HAPTICS = "haptics_enabled"
        private const val KEY_SAVE_HISTORY = "save_history_enabled"
        private const val KEY_LAST_SCAN_MS = "last_scan_ms"
    }
}

/**
 * Local WAL-enabled SQLite history store with strict OTP/sensitive payload privacy.
 */
class ScanHistoryStore(
    context: Context,
    private val maxItems: Int = 200,
) : SQLiteOpenHelper(context.applicationContext, DB_NAME, null, DB_VERSION) {

    override fun onConfigure(db: SQLiteDatabase) {
        super.onConfigure(db)
        db.enableWriteAheadLogging()
    }

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS scan_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp_ms INTEGER NOT NULL,
                kind TEXT NOT NULL,
                raw_text TEXT NOT NULL,
                title TEXT NOT NULL,
                subtitle TEXT NOT NULL,
                risk_level TEXT NOT NULL
            )
            """.trimIndent(),
        )
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_scan_history_ts ON scan_history(timestamp_ms DESC)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        // v1 initial schema
    }

    /**
     * Stores a parsed payload unless it is marked sensitive (e.g., 2FA OTP secret).
     */
    fun add(payload: ParsedPayload, allowSensitive: Boolean = false): Long {
        if (payload.isSensitive && !allowSensitive) {
            return -1L
        }
        val db = writableDatabase
        val values = ContentValues().apply {
            put("timestamp_ms", System.currentTimeMillis())
            put("kind", payload.kind.name)
            put("raw_text", payload.raw)
            put("title", payload.title)
            put("subtitle", payload.subtitle)
            put("risk_level", payload.riskLevel.name)
        }
        val rowId = db.insert("scan_history", null, values)
        pruneIfNeeded(db)
        return rowId
    }

    fun listRecent(limit: Int = 50): List<HistoryEntry> {
        val db = readableDatabase
        val items = mutableListOf<HistoryEntry>()
        db.query(
            "scan_history",
            arrayOf("id", "timestamp_ms", "kind", "raw_text", "title", "subtitle", "risk_level"),
            null,
            null,
            null,
            null,
            "timestamp_ms DESC",
            limit.coerceIn(1, maxItems).toString(),
        ).use { cursor ->
            while (cursor.moveToNext()) {
                val kind = runCatching { PayloadKind.valueOf(cursor.getString(2)) }
                    .getOrDefault(PayloadKind.TEXT)
                val risk = runCatching { RiskLevel.valueOf(cursor.getString(6)) }
                    .getOrDefault(RiskLevel.SAFE)
                items.add(
                    HistoryEntry(
                        id = cursor.getLong(0),
                        timestampMs = cursor.getLong(1),
                        kind = kind,
                        rawText = cursor.getString(3),
                        title = cursor.getString(4),
                        subtitle = cursor.getString(5),
                        riskLevel = risk,
                    ),
                )
            }
        }
        return items
    }

    fun delete(id: Long) {
        writableDatabase.delete("scan_history", "id = ?", arrayOf(id.toString()))
    }

    fun clearAll() {
        writableDatabase.delete("scan_history", null, null)
    }

    private fun pruneIfNeeded(db: SQLiteDatabase) {
        db.execSQL(
            """
            DELETE FROM scan_history
            WHERE id NOT IN (
                SELECT id FROM scan_history ORDER BY timestamp_ms DESC LIMIT ?
            )
            """.trimIndent(),
            arrayOf(maxItems),
        )
    }

    companion object {
        private const val DB_NAME = "screenqr_history.db"
        private const val DB_VERSION = 1
    }
}
