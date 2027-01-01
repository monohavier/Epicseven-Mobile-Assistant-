package com.aliothmoon.maafw.gearopt.extract

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.delay
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonPrimitive
import java.io.File
import java.io.IOException
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/** v0.3.14. The capture as the extraction's course sees it — behind a door, so that the course runs in the JVM's tests
 *  with a capture that is played by hand. */
interface Capture {
    /** Starts and returns once the capture runs. [onEnded] is called, on another thread, with `timeout` or `no_packets`
     *  when the capture ends by itself. [CaptureRefused] when the tun could not be opened. */
    suspend fun start(onEnded: (String) -> Unit)

    /** The user's 끝내기, and the course's own end of the capture on every way out once it was asked for: the
     *  recording stops, and what was recorded stays until it is sent. After a start that did not come through it
     *  makes sure nothing is left — a service still on its way up lets go. */
    fun stop()

    fun blocks(): List<ByteArray>

    /** How long the recording has left until it ends by itself, in milliseconds — a length, never a reading of the
     *  capture's clock (the real one counts from the boot, the course by the wall clock: subtracted from each other
     *  they made the tab say "0초 남음" all through a recording, v0.3.14); null while no response has come. */
    fun recordingLeft(): Long?
}

class CaptureRefused(val code: String) : Exception(code)

/** Where the extraction keeps what it makes. */
interface ExtractFiles {
    /** Writes an export under [name], never over one that is already there; the name it got. Throws [IOException]. */
    fun write(name: String, text: String): String

    /** The catalog's cache; null where there is no place for one. */
    fun catalogCache(): File?
}

/** The app's own folders: the exports under [gears], the catalog's cache where [cache] says. */
class FolderExtractFiles(private val gears: File, private val cache: File?) : ExtractFiles {
    override fun write(name: String, text: String): String {
        if (!gears.isDirectory && !gears.mkdirs() && !gears.isDirectory) throw IOException("no gears folder")
        val file = File(gears, name)
        if (!file.createNewFile()) throw IOException("$name is there already")
        file.writeText(text, Charsets.UTF_8)
        return name
    }

    override fun catalogCache(): File? = cache
}

/** v0.3.14. One extraction's course, as EAB's `collect` has it (설계 §9.3): the device's registration, the catalog,
 *  the capture (two minutes for the first response, five minutes of recording, or the user's 끝내기), the packing, the
 *  sending, the conversion, the file. What it does not do itself — the capture, the files, the game's restart — comes
 *  in through doors; the only network it touches is the decode server's, through [GearDevice]. */
class GearExtract(private val device: GearDevice, private val api: GearApi) {
    class Failed(val code: String, val retryAfter: Int? = null) : Exception(code)

    class Outcome(
        /** The file's name, as EAB names it: `EAB-gear-<date>-<time>-<microseconds>.json`. */
        val fileName: String,
        val document: JsonObject,
        val storageIncluded: Boolean,
        /** The gear rows the server sent. */
        val rows: Int,
        val skippedItems: Int,
        val skippedHeroes: Int,
        /** A block was left out as not the game's; nothing of it left the device. */
        val excludedUnverified: Boolean,
        /** `stopped` by the user's hand, `timeout`: the five minutes ran out by themselves, or `revoked`: the system
         *  took the connection away while something was already recorded. */
        val endedBy: String,
    )

    sealed interface Step {
        data object Registering : Step
        data class Waiting(val until: Long) : Step
        data class Recording(val until: Long) : Step
        data object Processing : Step
    }

    /** Runs the whole course. [stop] completed is the user's 끝내기; [cancelled] true abandons everything without
     *  sending. [Failed] in EAB's words for every way it can go wrong. */
    suspend fun run(
        capture: Capture,
        files: ExtractFiles,
        restartGame: suspend () -> Boolean?,
        stop: CompletableDeferred<Unit>,
        cancelled: () -> Boolean,
        onStep: (Step) -> Unit,
        now: () -> Long = System::currentTimeMillis,
    ): Outcome {
        onStep(Step.Registering)
        try {
            device.ensureRegistered(cancelled)
        } catch (cancelledNow: CancellationException) {
            throw cancelledNow                         // it is an IllegalStateException too: never taken for a refusal
        } catch (e: GearApiException) {
            // v0.3.16: a request dropped because the course was cancelled comes back as the server's failure
            if (cancelled()) throw CancellationException("cancelled")
            throw Failed(e.code)
        } catch (e: IllegalStateException) {
            throw Failed("setup")
        }
        // v0.3.15: a 취소 that landed while the registration's own answer was waited for is obeyed here, before the
        // catalog, the capture and the game's restart — none of which is a cancelled course's to touch
        if (cancelled()) throw CancellationException("cancelled")
        GearCatalog.refresh({ api.fetchCatalog(it, cancelled) }, files.catalogCache())                  // the best effort; it never raises
        if (cancelled()) throw CancellationException("cancelled")                                     // v0.3.16: the same after the catalog's wait
        val ended = CompletableDeferred<String>()
        val how: String
        // the capture is stopped on every way out from the moment it is asked for (v0.3.15): a course cancelled while
        // the service was still coming up would otherwise leave the service a connection that no course reads
        try {
            try {
                capture.start { ended.complete(it) }
            } catch (refused: CaptureRefused) {
                throw Failed(refused.code)
            }
            val waitUntil = now() + ResponseRecorder.WAIT_MILLIS
            if (cancelled()) throw CancellationException("cancelled")             // v0.3.16: no game restart for a course cancelled as the capture came up
            if (restartGame() == false) throw Failed("restart")
            var shown: Step? = null
            var recordingUntil: Long? = null            // fixed the moment the recording is first seen, in the course's clock
            while (true) {
                if (cancelled()) throw CancellationException("cancelled")
                if (recordingUntil == null) recordingUntil = capture.recordingLeft()?.let { now() + it }
                val step = if (recordingUntil != null) Step.Recording(recordingUntil!!) else Step.Waiting(waitUntil)
                if (step != shown) onStep(step)
                shown = step
                if (ended.isCompleted) {
                    how = ended.getCompleted()
                    break
                }
                if (stop.isCompleted) {
                    how = "stopped"
                    break
                }
                delay(POLL_MILLIS)
            }
        } finally {
            capture.stop()
        }
        when (how) {
            "no_packets" -> throw Failed("no_packets")
            "failed" -> throw Failed("failure")                 // the capture's own limits, or a socket's: EAB's "capture interrupted"
            "revoked" -> if (capture.recordingLeft() == null) throw Failed("vpn")  // nothing was ever recorded
        }
        onStep(Step.Processing)
        val packed = try {
            GearBlocks.pack(capture.blocks(), GearBlocks.DETECT_STORAGE, cancelled)
        } catch (e: Incomplete) {
            throw Failed(e.code, e.retryAfter)
        } ?: throw CancellationException("cancelled")
        val reply = try {
            device.postGear(packed.body, cancelled)
        } catch (e: GearApiException) {
            if (cancelled()) throw CancellationException("cancelled")                                 // v0.3.16: dropped, not refused
            throw Failed(e.code)
        }
        val decoded = try {
            GearBlocks.parseExportResponse(reply.status, reply.headers, reply.body, GearBlocks.DETECT_STORAGE)
        } catch (e: Incomplete) {
            throw Failed(e.code, e.retryAfter)
        }
        val export = try {
            GearExportFormat.export(decoded)
        } catch (notSupported: IllegalArgumentException) {
            throw Failed("format")
        }
        if (cancelled()) throw CancellationException("cancelled")
        val name = try {
            files.write(fileName(now()), export.toString())
        } catch (notWritten: IOException) {
            throw Failed("save")
        }
        val skipped = GearExportFormat.summarizeSkipped(decoded)
        return Outcome(
            fileName = name, document = export, storageIncluded = decoded.storageIncluded, rows = decoded.data.size,
            skippedItems = skipped["skipped_items_total"]!!.jsonPrimitive.int, skippedHeroes = skipped["skipped_heroes_total"]!!.jsonPrimitive.int,
            excludedUnverified = packed.excludedUnverified, endedBy = how,
        )
    }

    companion object {
        const val POLL_MILLIS = 250L
        private val STAMP = DateTimeFormatter.ofPattern("yyyyMMdd-HHmmss-SSSSSS")

        /** `EAB-gear-<date>-<time>-<microseconds>.json`, in the device's time. */
        fun fileName(millis: Long): String =
            "EAB-gear-" + LocalDateTime.ofInstant(Instant.ofEpochMilli(millis), ZoneId.systemDefault()).format(STAMP) + ".json"
    }
}

/** v0.3.14. What is said of each way an extraction can go wrong — EAB's messages in this app's words. */
object GearMessages {
    val VALIDATION = mapOf(
        "LOGIN_FRAME_INVALID" to "로그인 응답의 경계가 서버 자료와 맞지 않습니다.",
        "LOGIN_DECOMPRESS_FAILED" to "로그인 응답의 압축을 풀지 못했습니다.",
        "LOGIN_MSGPACK_INVALID" to "로그인 응답의 직렬화 꼴을 읽을 수 없습니다.",
        "LOGIN_MSGPACK_TRUNCATED" to "로그인 응답이 도중에 잘렸습니다.",
        "LOGIN_MSGPACK_DEPTH" to "로그인 응답이 한도보다 깊이 묶여 있습니다.",
        "LOGIN_MSGPACK_FLOAT" to "로그인 응답에 쓸 수 없는 숫자가 있습니다.",
        "LOGIN_MSGPACK_SIZE" to "로그인 응답의 목록이 한도를 넘었습니다.",
        "LOGIN_MSGPACK_KEY" to "로그인 응답의 키 꼴이 맞지 않습니다.",
        "LOGIN_MSGPACK_TAG" to "로그인 응답에 알 수 없는 표식이 있습니다.",
        "LOGIN_MSGPACK_TRAILING" to "로그인 응답 끝에 예상 밖의 자료가 붙어 있습니다.",
        "LOGIN_MSGPACK_UTF8" to "로그인 응답의 글자 코드를 읽을 수 없습니다.",
        "LOGIN_MISSING" to "로그인 응답 꼴을 알아보지 못했습니다.",
        "LOGIN_FAILED" to "게임 로그인이 이루어지지 않았습니다.",
        "ACCOUNT_MISSING" to "로그인 응답에 계정 정보가 없거나 꼴이 다릅니다.",
        "ACCOUNT_UPDATE_ONLY" to "계정의 바뀐 부분만 보냈습니다. 처음부터 다시 로그인한 결과가 필요합니다.",
        "HERO_EMPTY" to "영웅 목록이 비어 있거나 없습니다.",
        "HERO_INVALID" to "영웅 자료의 꼴이 맞지 않습니다.",
        "HERO_ID_MISMATCH" to "영웅 목록의 번호가 서로 맞지 않습니다.",
        "GEAR_EMPTY" to "일반 장비 목록이 비어 있거나 없습니다.",
        "GEAR_INVALID" to "장비 자료의 꼴이 맞지 않습니다.",
        "GEAR_ID_MISMATCH" to "장비 목록의 번호가 서로 맞지 않습니다.",
        "GEAR_OPTION_INVALID" to "장비 옵션의 꼴이 맞지 않습니다.",
        "HERO_MISMATCH" to "장비를 착용한 영웅이 영웅 목록에 없습니다.",
    )

    private val said = mapOf(
        "no_packets" to "2분 동안 게임 서버 응답을 찾지 못했습니다. 게임을 다시 실행한 뒤 타이틀 화면을 눌러 로비까지 들어가 주세요.",
        "login" to "로그인 응답이 없습니다. 수집을 시작한 뒤 게임을 다시 실행해 주세요.",
        "storage" to "창고 응답을 확인하지 못했습니다. 창고를 열고 불러오기가 끝난 뒤 끝내기를 눌러 주세요.",
        "signature" to "서명이 맞지 않거나 같은 요청이 두 번 나갔습니다. 기기의 시각을 맞춘 뒤 새로 수집해 주세요.",
        "setup" to "기기 등록이 거부되었습니다. '기기 초기화'로 다시 등록하거나 잠시 뒤 다시 시도해 주세요.",
        "register_limit" to "새 기기 등록이 일시적으로 막혀 있습니다. 잠시 뒤 다시 시도해 주세요.",
        "server" to "해석 서버(gear.dpadpa.com)에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요.",
        "limit" to "요청 크기 또는 사용량 한도입니다. 잠시 뒤 다시 시도해 주세요.",
        "format" to "옮길 수 있는 장비가 없습니다.",
        "save" to "장비 파일을 쓰지 못했습니다. 저장 공간을 확인해 주세요.",
        "restart" to "게임을 다시 실행하지 못했습니다. 직접 끄고 다시 켠 뒤 이어서 해 주세요.",
        "mixed" to "서로 맞지 않는 자료입니다. 한 계정으로 다시 시도해 주세요.",
        "vpn" to "게임 트래픽을 들여다볼 연결을 열지 못했습니다. 알림의 연결 요청을 허용해 주세요.",
        "failure" to "장비 추출에 실패했습니다. 게임과 인터넷 연결을 확인하고 다시 시도해 주세요.",
    )

    /** The sentence for [code]; with the wait the server named, when it named one. */
    fun of(code: String, retryAfter: Int? = null): String {
        val words = VALIDATION[code] ?: said[code] ?: said.getValue("failure")
        return if (retryAfter != null && code == "limit") "$words (${retryAfter}초 뒤에 다시)" else words
    }
}
