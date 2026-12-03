package com.aliothmoon.maafw.epiccoach

import android.content.Context
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import java.io.File

data class EpicCoachSettings(
    val sessionToken: String = "",
    val userLabel: String = "",
    val modelKey: String = "free",
    val rosterMode: String = "all",
    val prebanRecommendationEnabled: Boolean = false,
    val recommendK: Int = 5,
    val autoRecognizeEnabled: Boolean = true,
) {
    val isLoggedIn: Boolean get() = sessionToken.isNotBlank()
}

interface EpicCoachStorePort {
    fun loadSettings(): EpicCoachSettings
    fun saveSettings(settings: EpicCoachSettings)
    fun loadBootstrapCache(): BootstrapResponse?
    fun saveBootstrapCache(response: BootstrapResponse)
    fun readIconBytes(code: String): ByteArray?
    fun writeIconBytes(code: String, bytes: ByteArray)
    fun iconFile(code: String): File
}

class EpicCoachStore(context: Context) : EpicCoachStorePort {
    private val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    private val rootDir = File(context.filesDir, "epiccoach").apply { mkdirs() }
    private val iconsDir = File(rootDir, "icons").apply { mkdirs() }
    private val bootstrapFile = File(rootDir, "bootstrap.json")

    private val json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
    }

    override fun loadSettings(): EpicCoachSettings = EpicCoachSettings(
        sessionToken = prefs.getString(KEY_TOKEN, "").orEmpty(),
        userLabel = prefs.getString(KEY_USER_LABEL, "").orEmpty(),
        modelKey = prefs.getString(KEY_MODEL_KEY, "free").orEmpty().ifBlank { "free" },
        rosterMode = prefs.getString(KEY_ROSTER_MODE, "all").orEmpty().ifBlank { "all" },
        prebanRecommendationEnabled = prefs.getBoolean(KEY_PREBAN_REC, false),
        recommendK = prefs.getInt(KEY_RECOMMEND_K, 5).coerceIn(3, 10),
        autoRecognizeEnabled = prefs.getBoolean(KEY_AUTO_RECOGNIZE, true),
    )

    override fun saveSettings(settings: EpicCoachSettings) {
        prefs.edit()
            .putString(KEY_TOKEN, settings.sessionToken)
            .putString(KEY_USER_LABEL, settings.userLabel)
            .putString(KEY_MODEL_KEY, settings.modelKey)
            .putString(KEY_ROSTER_MODE, settings.rosterMode)
            .putBoolean(KEY_PREBAN_REC, settings.prebanRecommendationEnabled)
            .putInt(KEY_RECOMMEND_K, settings.recommendK.coerceIn(3, 10))
            .putBoolean(KEY_AUTO_RECOGNIZE, settings.autoRecognizeEnabled)
            .apply()
    }

    override fun loadBootstrapCache(): BootstrapResponse? {
        if (!bootstrapFile.isFile) return null
        return runCatching {
            json.decodeFromString<BootstrapResponse>(bootstrapFile.readText(Charsets.UTF_8))
        }.getOrNull()
    }

    override fun saveBootstrapCache(response: BootstrapResponse) {
        runCatching {
            val tmp = File(rootDir, "bootstrap.json.tmp")
            tmp.writeText(json.encodeToString(response), Charsets.UTF_8)
            tmp.renameTo(bootstrapFile)
        }
    }

    override fun iconFile(code: String): File {
        val safe = code.replace(SAFE_CODE_REGEX, "")
        return File(iconsDir, "$safe.png")
    }

    override fun readIconBytes(code: String): ByteArray? {
        val file = iconFile(code)
        return if (file.isFile && file.length() > 0) runCatching { file.readBytes() }.getOrNull() else null
    }

    override fun writeIconBytes(code: String, bytes: ByteArray) {
        runCatching {
            val target = iconFile(code)
            val tmp = File(iconsDir, "${target.name}.tmp")
            tmp.writeBytes(bytes)
            tmp.renameTo(target)
        }
    }

    companion object {
        private const val PREFS_NAME = "eab_epiccoach_prefs"
        private const val KEY_TOKEN = "session_token"
        private const val KEY_USER_LABEL = "user_label"
        private const val KEY_MODEL_KEY = "model_key"
        private const val KEY_ROSTER_MODE = "roster_mode"
        private const val KEY_PREBAN_REC = "preban_rec"
        private const val KEY_RECOMMEND_K = "recommend_k"
        private const val KEY_AUTO_RECOGNIZE = "auto_recognize"
        private val SAFE_CODE_REGEX = Regex("[^A-Za-z0-9_-]")
    }
}
