package com.aliothmoon.maafw.epiccoach

import android.content.Context
import com.aliothmoon.maafw.config.OptionSecretCipher
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import timber.log.Timber
import java.io.File

data class EpicCoachSettings(
    val sessionToken: String = "",
    val userLabel: String = "",
    val modelKey: String = "free",
    val rosterMode: String = "all",
    val prebanRecommendationEnabled: Boolean = false,
    val recommendK: Int = 5,
    val autoRecognizeEnabled: Boolean = true,
    /** Resize the virtual display where it stands when the helper starts and stops, instead of rebuilding it. */
    val resizeWithoutRestart: Boolean = true,
    /**
     * While the helper runs, the game's input fields bring up the phone's keyboard: it shows over this app and what is
     * typed goes to the game (design §11). Off, nothing comes up, as while the scripts run.
     */
    val gameKeyboard: Boolean = true,
    /**
     * The site's own login outlived an explicit logout of the app: its stored token is to be removed before any is
     * read, the next time the site is opened. Kept until that has happened, so that it survives the app being killed.
     */
    val clearSiteTokenOnOpen: Boolean = false,
) {
    val isLoggedIn: Boolean get() = sessionToken.isNotBlank()
}

/** Whether two settings produce the same recommendation request; only a difference here is worth another request. */
internal fun EpicCoachSettings.sameRecommendationRequestAs(other: EpicCoachSettings): Boolean =
    modelKey == other.modelKey &&
        rosterMode == other.rosterMode &&
        prebanRecommendationEnabled == other.prebanRecommendationEnabled &&
        recommendK == other.recommendK

interface EpicCoachStorePort {
    fun loadSettings(): EpicCoachSettings
    fun saveSettings(settings: EpicCoachSettings)
    fun loadBootstrapCache(): BootstrapResponse?
    fun saveBootstrapCache(response: BootstrapResponse)
    fun readIconBytes(code: String): ByteArray?
    fun writeIconBytes(code: String, bytes: ByteArray)
    fun iconFile(code: String): File

    /** Forgets the icon kept for the hero, so that it is fetched again. */
    fun dropIconBytes(code: String)

    /** The wide face art a draft card shows for the hero: `assets/face/<code>_l.png` of the collection the site takes its icons from. */
    fun readFaceBytes(code: String): ByteArray?
    fun writeFaceBytes(code: String, bytes: ByteArray)
    fun faceFile(code: String): File

    /** Forgets the face art kept for the hero, so that it is fetched again. */
    fun dropFaceBytes(code: String)

    fun readScreenTemplates(width: Int, height: Int): ByteArray?
    fun writeScreenTemplates(width: Int, height: Int, bytes: ByteArray)
    fun readRegisteredColumns(width: Int, height: Int): ByteArray?
    fun writeRegisteredColumns(width: Int, height: Int, bytes: ByteArray)
    fun deleteScreenTemplates()
}

/**
 * The EpicCoach files and preferences of this app. Nothing here touches the disk before something is written:
 * the store is made while the app's first screen is composed, and the caller does the reading off the main thread.
 *
 * The session token is sealed with the host's AndroidKeyStore cipher before it is written, and never written in plain
 * text: when it cannot be sealed it is left out, and the user simply logs in again next time.
 */
class EpicCoachStore(
    context: Context,
    private val seal: (String) -> String? = OptionSecretCipher::seal,
    private val open: (String) -> String? = OptionSecretCipher::open,
) : EpicCoachStorePort {
    private val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    private val rootDir = File(context.filesDir, "epiccoach")
    private val iconsDir = File(rootDir, "icons")
    private val facesDir = File(rootDir, "faces")
    private val screensDir = File(rootDir, "screens")
    private val bootstrapFile = File(rootDir, "bootstrap.json")

    private val json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
    }

    override fun loadSettings(): EpicCoachSettings = EpicCoachSettings(
        sessionToken = openToken(prefs.getString(KEY_TOKEN, "").orEmpty()),
        userLabel = prefs.getString(KEY_USER_LABEL, "").orEmpty(),
        modelKey = prefs.getString(KEY_MODEL_KEY, "free").orEmpty().ifBlank { "free" },
        rosterMode = prefs.getString(KEY_ROSTER_MODE, "all").orEmpty().ifBlank { "all" },
        prebanRecommendationEnabled = prefs.getBoolean(KEY_PREBAN_REC, false),
        recommendK = prefs.getInt(KEY_RECOMMEND_K, 5).coerceIn(3, 10),
        autoRecognizeEnabled = prefs.getBoolean(KEY_AUTO_RECOGNIZE, true),
        resizeWithoutRestart = prefs.getBoolean(KEY_RESIZE_WITHOUT_RESTART, true),
        gameKeyboard = prefs.getBoolean(KEY_GAME_KEYBOARD, true),
        clearSiteTokenOnOpen = prefs.getBoolean(KEY_CLEAR_SITE_TOKEN, false),
    )

    override fun saveSettings(settings: EpicCoachSettings) {
        prefs.edit()
            .putString(KEY_TOKEN, sealedToken(settings.sessionToken))
            .putString(KEY_USER_LABEL, settings.userLabel)
            .putString(KEY_MODEL_KEY, settings.modelKey)
            .putString(KEY_ROSTER_MODE, settings.rosterMode)
            .putBoolean(KEY_PREBAN_REC, settings.prebanRecommendationEnabled)
            .putInt(KEY_RECOMMEND_K, settings.recommendK.coerceIn(3, 10))
            .putBoolean(KEY_AUTO_RECOGNIZE, settings.autoRecognizeEnabled)
            .putBoolean(KEY_RESIZE_WITHOUT_RESTART, settings.resizeWithoutRestart)
            .putBoolean(KEY_GAME_KEYBOARD, settings.gameKeyboard)
            .putBoolean(KEY_CLEAR_SITE_TOKEN, settings.clearSiteTokenOnOpen)
            .apply()
    }

    /** The token sealed for disk; null when there is none or sealing failed, so that none is left stored. */
    private fun sealedToken(token: String): String? {
        if (token.isBlank()) return null
        val sealed = runCatching { seal(token) }.onFailure { Timber.w(it, "Sealing EpicCoach session token failed") }.getOrNull()
        if (sealed == null) Timber.w("EpicCoach session token left unstored: it could not be sealed")
        return sealed
    }

    /** The token read back; empty when there is none, or when the stored one is damaged or of an unknown format. */
    private fun openToken(sealed: String): String {
        if (sealed.isEmpty()) return ""
        return runCatching { open(sealed) }.onFailure { Timber.w(it, "Opening EpicCoach session token failed") }.getOrNull().orEmpty()
    }

    override fun loadBootstrapCache(): BootstrapResponse? {
        if (!bootstrapFile.isFile) return null
        return runCatching {
            json.decodeFromString<BootstrapResponse>(bootstrapFile.readText(Charsets.UTF_8))
        }.getOrNull()
    }

    override fun saveBootstrapCache(response: BootstrapResponse) {
        runCatching {
            rootDir.mkdirs()
            writeWhole(bootstrapFile) { it.writeText(json.encodeToString(response), Charsets.UTF_8) }
        }
    }

    override fun iconFile(code: String): File = File(iconsDir, "${safeCode(code)}.png")

    override fun faceFile(code: String): File = File(facesDir, "${safeCode(code)}.png")

    override fun readIconBytes(code: String): ByteArray? = readIfPresent(iconFile(code))

    // Whether it is gone is not looked at: a file that cannot be dropped is left, and dropped at the next pass
    override fun dropIconBytes(code: String) {
        iconFile(code).delete()
    }

    override fun writeIconBytes(code: String, bytes: ByteArray) {
        iconsDir.mkdirs()
        writeWhole(iconFile(code)) { it.writeBytes(bytes) }
    }

    override fun readFaceBytes(code: String): ByteArray? = readIfPresent(faceFile(code))

    override fun dropFaceBytes(code: String) {
        faceFile(code).delete()
    }

    override fun writeFaceBytes(code: String, bytes: ByteArray) {
        facesDir.mkdirs()
        writeWhole(faceFile(code)) { it.writeBytes(bytes) }
    }

    private fun safeCode(code: String): String = code.replace(SAFE_CODE_REGEX, "")

    /** A file's bytes when it is there and has something in them; null otherwise, a damaged one being as good as absent. */
    private fun readIfPresent(file: File): ByteArray? =
        if (file.isFile && file.length() > 0) runCatching { file.readBytes() }.getOrNull() else null

    /** The registered draft screens of a display of this size; a size has its own, since the layout scales with it. */
    override fun readScreenTemplates(width: Int, height: Int): ByteArray? {
        val file = File(screensDir, "${width}x${height}.bin")
        return if (file.isFile && file.length() > 0) runCatching { file.readBytes() }.getOrNull() else null
    }

    override fun writeScreenTemplates(width: Int, height: Int, bytes: ByteArray) {
        screensDir.mkdirs()
        writeWhole(File(screensDir, "${width}x${height}.bin")) { it.writeBytes(bytes) }
    }

    /** Pick column positions learned from a registered draft screen of this frame size. */
    override fun readRegisteredColumns(width: Int, height: Int): ByteArray? {
        val file = File(screensDir, "${width}x${height}.cols")
        return if (file.isFile && file.length() > 0) runCatching { file.readBytes() }.getOrNull() else null
    }

    override fun writeRegisteredColumns(width: Int, height: Int, bytes: ByteArray) {
        screensDir.mkdirs()
        writeWhole(File(screensDir, "${width}x${height}.cols")) { it.writeBytes(bytes) }
    }

    override fun deleteScreenTemplates() {
        screensDir.listFiles()?.forEach { it.delete() }
    }

    /** Written to a unique temporary file first and renamed, so concurrent writes never collide or leave orphans. */
    private inline fun writeWhole(target: File, write: (File) -> Unit) {
        var tmp: File? = null
        runCatching {
            val dir = target.parentFile ?: error("missing parent dir")
            dir.mkdirs()
            val temp = File.createTempFile("${target.name}.", ".tmp", dir)
            tmp = temp
            write(temp)
            if (!temp.renameTo(target)) {
                error("rename failed")
            }
            tmp = null
        }.onFailure {
            tmp?.delete()
            Timber.w(it, "EpicCoach: writing ${target.name} failed")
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
        private const val KEY_RESIZE_WITHOUT_RESTART = "resize_without_restart"
    private const val KEY_GAME_KEYBOARD = "game_keyboard"
        private const val KEY_CLEAR_SITE_TOKEN = "clear_site_token_on_open"
        private val SAFE_CODE_REGEX = Regex("[^A-Za-z0-9_-]")
    }
}
