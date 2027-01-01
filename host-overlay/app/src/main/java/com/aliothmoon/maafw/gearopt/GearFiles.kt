package com.aliothmoon.maafw.gearopt

import kotlinx.serialization.Serializable
import java.io.IOException

/** The files the optimizer keeps, and the ones the user picks: behind an interface, so that the view model runs
 *  without a device (the tests keep everything in memory). */
interface GearFiles {
    /** The text of one of the app's own files; null when there is none. */
    fun read(name: String): String?

    /** Replaces one of the app's own files. */
    fun write(name: String, text: String)

    /** The text of a file the user picked. Throws when it cannot be read. */
    fun readPicked(uri: String): String

    /** Writes into a place the user picked. Throws when it cannot be written. */
    fun writePicked(uri: String, text: String)

    companion object {
        const val BOX = "box.json"
        const val SETTINGS = "settings.json"
        /** v0.3.12: the last judgment of e7gear's engine, kept here so that it is still shown when the project's
         *  folder, where the agent writes, is unpacked again. */
        const val JUDGMENT = "judgment.json"
        /** v0.3.12: the configuration of the 작업 tab to give back once the judgment is done. */
        const val RETURN = "judge-return.txt"
    }
}

/** A file the user picked that is larger than any gear file is. */
class FileTooLargeException(val mostBytes: Int) : IOException("more than $mostBytes bytes")

/** What is kept of the last choices between runs. */
@Serializable
data class SavedSettings(
    val heroId: String? = null,
    /** A [Preset]'s name, or null for weights of the user's own. */
    val preset: String? = null,
    /** The twelve weights, in [StatType] order, when they are the user's own. */
    val weights: List<Double>? = null,
    val minimums: Map<String, Double> = emptyMap(),
    val requiredSet: String? = null,
    val excludeEquipped: Boolean = true,
    val count: Int = 10,
    /** v0.3.12: the league the judgment judges for ([JudgeGrade.key]). */
    val judgeGrade: String? = null,
)

/** Everything in memory. */
class MemoryGearFiles : GearFiles {
    val files = HashMap<String, String>()
    val picked = HashMap<String, String>()
    val written = ArrayList<Pair<String, String>>()
    var unreadable: String? = null

    override fun read(name: String): String? = files[name]

    override fun write(name: String, text: String) {
        files[name] = text
    }

    override fun readPicked(uri: String): String = unreadable?.let { throw java.io.IOException(it) }
        ?: (picked[uri] ?: throw java.io.IOException("no such file: $uri"))

    override fun writePicked(uri: String, text: String) {
        written.add(uri to text)
    }
}

/** The box and the last choices, kept in two files of the app's own. */
class GearBoxStore(private val files: GearFiles) {
    private val json = kotlinx.serialization.json.Json { ignoreUnknownKeys = true; encodeDefaults = true }

    class Loaded(val box: Box, val problem: String?)

    fun load(): Loaded {
        val text = files.read(GearFiles.BOX) ?: return Loaded(Box(), null)
        return try {
            val imported = FribbelsFormat.parse(text)
            val skipped = imported.skippedItems + imported.skippedHeroes
            Loaded(
                imported.box,
                if (skipped > 0) "저장된 보관함에서 읽지 못한 항목이 있습니다 (장비 ${imported.skippedItems}개, 영웅 ${imported.skippedHeroes}명)." else null,
            )
        } catch (broken: IllegalArgumentException) {
            // kotlinx.serialization's SerializationException is one: the file is not what was expected. It is left as it is.
            Loaded(Box(), "저장된 보관함을 읽지 못했습니다. 파일을 다시 가져와 주세요.")
        }
    }

    fun save(box: Box) {
        files.write(GearFiles.BOX, FribbelsFormat.write(box))
    }

    fun loadSettings(): SavedSettings? = files.read(GearFiles.SETTINGS)?.let { text ->
        try {
            json.decodeFromString(SavedSettings.serializer(), text)
        } catch (broken: IllegalArgumentException) {
            null   // not what was expected: the choices start over, the box is not touched
        }
    }

    fun saveSettings(settings: SavedSettings) {
        files.write(GearFiles.SETTINGS, json.encodeToString(SavedSettings.serializer(), settings))
    }
}

/** v0.3.12: the last judgment, in a file of the app's own beside the box. */
class GearJudgeStore(private val files: GearFiles) {
    private val json = kotlinx.serialization.json.Json { ignoreUnknownKeys = true; encodeDefaults = true }

    /** Null when there is none or when it is not what was expected: nothing is judged is what it comes to. */
    fun load(): Judgment? = files.read(GearFiles.JUDGMENT)?.let { text ->
        try {
            json.decodeFromString(Judgment.serializer(), text)
        } catch (broken: IllegalArgumentException) {
            null
        }
    }

    fun save(judgment: Judgment) {
        files.write(GearFiles.JUDGMENT, json.encodeToString(Judgment.serializer(), judgment))
    }
}
