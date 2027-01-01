package com.aliothmoon.maafw.gearopt

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.aliothmoon.maafw.gearopt.extract.Capture
import com.aliothmoon.maafw.gearopt.extract.ExtractFiles
import com.aliothmoon.maafw.gearopt.extract.GearApi
import com.aliothmoon.maafw.gearopt.extract.GearDevice
import com.aliothmoon.maafw.gearopt.extract.GearExtract
import com.aliothmoon.maafw.gearopt.extract.GearMessages
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerializationException
import timber.log.Timber
import java.io.IOException
import java.util.concurrent.ConcurrentHashMap

enum class Phase { Idle, Running, Done }

/** v0.3.12: a judgment going on. */
sealed interface JudgeRun {
    /** Asked for; the task has not been seen going on yet (the session may still be asking the user something). */
    data object Starting : JudgeRun

    /** The task is going on. How far it got is in the judgment beside it. */
    data object Going : JudgeRun
}

/** What the button that starts the judgment says, as e7gear's does. */
enum class JudgeButton(val label: String) {
    Start("일괄 판별 시작"), GoOn("이어서 판별"), Again("다시 판별");
}

/** A file the user picked, read, waiting to be put into the box or in place of it. */
data class PendingImport(val imported: FribbelsFormat.Imported, val summary: String)

/** v0.3.14: what the tab's extraction needs of the device (설계 §9.3) — the registration and the server, the capture,
 *  the files, the game's restart and the user's consent — behind one door, so that the tab runs EAB's course in the
 *  JVM's tests with all of it played by hand. */
interface GearExtractDoors {
    val device: GearDevice
    val api: GearApi
    val files: ExtractFiles

    /** Whether the user agreed to the extraction before; [agree] keeps that they did now. */
    fun consented(): Boolean
    fun agree()

    /** The capture of this device; it says itself, when it starts, when the connection could not be opened. */
    fun capture(): Capture

    /** Restarts the game through a privileged shell: false when that failed, null when there is no shell to do it with. */
    suspend fun restartGame(): Boolean?
}

/** v0.3.14: an extraction going on — where EAB's course is. */
sealed interface ExtractRun {
    data object Registering : ExtractRun
    /** Waiting for the game's first response, until [until] (the clock of the wall). */
    data class Waiting(val until: Long) : ExtractRun
    /** The first response came; five minutes of recording from then, until [until]. */
    data class Recording(val until: Long) : ExtractRun
    data object Processing : ExtractRun

    /** Whether the button is 끝내기 — it ends a capture: from the waiting on. Before that, and while the answer is
     *  waited for (v0.3.15: there it ended nothing), it is 취소: only the course ends. */
    val endsTheRecording: Boolean get() = this is Waiting || this is Recording
}

data class GearOptimizerUiState(
    /** False until the box was read. */
    val loaded: Boolean = false,
    val heroes: List<Hero> = emptyList(),
    val gears: List<Gear> = emptyList(),
    val heroId: String? = null,
    /** Null once the weights are the user's own. */
    val preset: Preset? = Preset.Dealer,
    val weights: Weights = Preset.Dealer.weights,
    val minimums: Map<StatType, Double> = emptyMap(),
    val requiredSet: GearSet? = null,
    val excludeEquipped: Boolean = true,
    val count: Int = 10,
    val phase: Phase = Phase.Idle,
    /** How much of the search is done, from 0 to 1. */
    val progress: Float = 0f,
    val result: Result? = null,
    /** The hero [result] was searched for. */
    val resultHero: Hero? = null,
    /** The choices changed after [result] was made. */
    val stale: Boolean = false,
    val pendingImport: PendingImport? = null,
    /** Something to show once. */
    val message: String? = null,
    /** The box on the phone could not be read, or parts of it could not. */
    val problem: String? = null,
    // v0.3.12: e7gear's judgment of the box
    val judgeGrade: JudgeGrade = JudgeGrade.Warlord,
    /** What keeps the judgment from starting; null when nothing does. */
    val judgeBlocked: String? = null,
    /** A judgment going on, or asked for and not yet seen going on. */
    val judgeRun: JudgeRun? = null,
    /** The last judgment: the agent's files as they were last read. */
    val judgment: Judgment? = null,
    val judgeButton: JudgeButton = JudgeButton.Start,
    /** The judgment's results, each with the gear of the box it was judged of, in the order of the box. */
    val judgeLines: List<Judged> = emptyList(),
    /** How many results are of gears that are gone from the box or changed since they were judged. */
    val judgeMissing: Int = 0,
    /** A line that stays: why a judgment did not start, was stopped, was cut off or failed. */
    val judgeNotice: String? = null,
    // v0.3.14: EAB's gear extraction
    /** An extraction going on. */
    val extractRun: ExtractRun? = null,
    /** The first extraction's consent is being asked. */
    val extractConsent: Boolean = false,
    /** The system is to be asked for the connection's leave; cleared by [GearOptimizerViewModel.vpnAsked]. */
    val extractVpn: Boolean = false,
    /** The device is registered with the decode server, so "기기 초기화" has something to do. */
    val extractRegistered: Boolean = false,
    /** A line that stays: how the last extraction ended, or why it did not start. */
    val extractNotice: String? = null,
    /** That line is of something that went wrong. */
    val extractNoticeBad: Boolean = false,
) {
    /** The hero chosen, or the first one there is. */
    val hero: Hero? get() = heroes.firstOrNull { it.id == heroId } ?: heroes.firstOrNull()

    val constraints: Constraints get() = Constraints(minimums, requiredSet, excludeEquipped, inGameHeroIds = heroes.map { it.id }.toSet())

    fun toSettings(): SavedSettings = SavedSettings(
        heroId = heroId,
        preset = preset?.name,
        weights = if (preset == null) StatType.entries.map { weights[it] } else null,
        minimums = minimums.entries.associate { it.key.name to it.value },
        requiredSet = requiredSet?.name,
        excludeEquipped = excludeEquipped,
        count = count,
        judgeGrade = judgeGrade.key,
    )

    companion object {
        fun fromSaved(box: Box, problem: String?, saved: SavedSettings?): GearOptimizerUiState {
            val preset = saved?.preset?.let { name -> Preset.entries.firstOrNull { it.name == name } }
            // a choice kept by hand is read as it is; what is not a finite number (a file changed outside the app) counts for nothing
            val own = saved?.weights?.takeIf { it.size == StatType.entries.size }?.map { if (it.isFinite()) maxOf(0.0, it) else 0.0 }
            val minimums = saved?.minimums?.mapNotNull { (name, value) ->
                StatType.fromJson(name)?.let { it to value }?.takeIf { it.second.isFinite() }
            }?.toMap()
            return GearOptimizerUiState(
                loaded = true,
                heroes = box.heroes,
                gears = box.gears,
                problem = problem,
                heroId = saved?.heroId,
                preset = if (own != null) null else (preset ?: Preset.Dealer),
                weights = if (own != null) Weights.of(own.toDoubleArray()) else (preset ?: Preset.Dealer).weights,
                minimums = minimums ?: emptyMap(),
                requiredSet = saved?.requiredSet?.let { GearSet.fromJson(it) },
                excludeEquipped = saved?.excludeEquipped ?: true,
                count = saved?.count?.takeIf { it in GearOptimizerViewModel.COUNTS } ?: 10,
                judgeGrade = JudgeGrade.entries.firstOrNull { it.key == saved?.judgeGrade } ?: JudgeGrade.Warlord,
            )
        }
    }
}

/** The "장비" tab: the box (kept in Fribbels' format), the choices, one search at a time on a thread of its own, and
 *  (v0.3.12) e7gear's judgment of the box, run by the agent. */
class GearOptimizerViewModel(
    private val files: GearFiles,
    private val io: CoroutineDispatcher = Dispatchers.IO,
    private val compute: CoroutineDispatcher = Dispatchers.Default,
    /** v0.3.12: the judgment's door — the agent's folder and the run session — made when the tab opens (null: there is
     *  none, and the judgment is said to be missing). */
    private val judge: ((CoroutineScope) -> GearJudgeDoor)? = null,
    /** v0.3.14: the extraction's door (null: there is none, and the extraction is said to be missing). */
    private val extract: GearExtractDoors? = null,
) : ViewModel() {
    private val store = GearBoxStore(files)
    private val _uiState = MutableStateFlow(GearOptimizerUiState())
    val uiState: StateFlow<GearOptimizerUiState> = _uiState.asStateFlow()
    private var job: Job? = null
    /** Changed by every change of the choices and of the box: a search that ends after one of them was made for what
     *  there was before it. */
    private var inputs = 0L
    private val keeping = Mutex()
    /** How many keeps of each file were asked for so far. */
    private val asked = ConcurrentHashMap<String, Long>()
    private val judgeStore = GearJudgeStore(files)
    private var door: GearJudgeDoor? = null
    /** v0.3.12: what tells the gears of the box apart, once worked out; [toldFor] is the gears they were worked out for. */
    private var told = GearJudge.Told(emptyMap(), "")
    private var toldFor: List<Gear>? = null
    /** Looking at the agent's files while a judgment goes on, or looks cut off. */
    private var watching: Job? = null
    /** Ends a start that is never seen going on. */
    private var givingUp: Job? = null
    /** What was read last of the agent's files: the results are read again only once the progress changed. */
    private var lastProgress: String? = null
    private var lastResults: String? = null

    /** The judgment that stood in the agent's files when this one was asked for: what is still written with its `run`
     *  was not written by this one, and is not shown as this one's. Null when nothing is told apart so. */
    private var earlierRun: String? = null

    /** Whether the last look at the agent's files found only what the earlier judgment wrote. */
    private var onlyEarlier = false

    init {
        viewModelScope.launch {
            // a file that cannot be read at all (not one that is merely unreadable) is said, and the tab opens just the
            // same: nothing here may end the app
            val loaded = try {
                withContext(io) { store.load() }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (failed: Exception) {
                Timber.w(failed, "the gear box could not be read")
                GearBoxStore.Loaded(Box(), "저장된 보관함을 읽지 못했습니다. 파일을 다시 가져와 주세요.")
            }
            val saved = try {
                withContext(io) { store.loadSettings() }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (failed: Exception) {
                Timber.w(failed, "the gear choices could not be read")
                null
            }
            _uiState.value = GearOptimizerUiState.fromSaved(loaded.box, loaded.problem, saved)
            followTheBox()
            openJudgeDoor()
            extractRegistered()
        }
    }

    /** Keeps one file as it is now. The keeps are made one at a time and in the order asked, so that two that overlap
     *  cannot spoil each other's; one that a newer keep of the same file has overtaken is not made, the newer one having
     *  all it would have written. A keep that fails is said: what was changed stays in hand, and is lost only if the
     *  app goes before the phone takes it again. */
    private fun keep(file: String, what: String, save: suspend () -> Unit) {
        val mine = (asked[file] ?: 0L) + 1
        asked[file] = mine
        viewModelScope.launch {
            keeping.withLock {
                if (asked[file] != mine) return@withLock
                try {
                    save()
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (failed: Exception) {
                    Timber.w(failed, "$file could not be kept")
                    say("$what 저장하지 못했습니다. 앱을 끄면 방금 바꾼 것이 사라집니다.")
                }
            }
        }
    }

    /** A change of the choices: what was found is out of date, and the choices are kept. */
    private fun set(change: (GearOptimizerUiState) -> GearOptimizerUiState) {
        inputs++
        _uiState.update { change(it).copy(stale = it.result != null) }
        val settings = _uiState.value.toSettings()
        keep(GearFiles.SETTINGS, "선택을") { withContext(io) { store.saveSettings(settings) } }
    }

    private fun changeBox(edit: (Box) -> Box) {
        inputs++
        val state = _uiState.value
        val box = edit(Box(state.heroes, state.gears))
        _uiState.update { it.copy(heroes = box.heroes, gears = box.gears, problem = null, stale = it.result != null) }
        keep(GearFiles.BOX, "보관함을") { withContext(io) { store.save(box) } }
    }

    /** An id no gear has yet: the next number after the last one that is a number. */
    private fun nextGearId(gears: List<Gear>): String {
        var next = (gears.mapNotNull { it.id.toIntOrNull() }.maxOrNull() ?: 0) + 1
        while (gears.any { it.id == next.toString() }) next++
        return next.toString()
    }

    private fun nextHeroId(heroes: List<Hero>): String {
        var next = heroes.size
        while (heroes.any { it.id == "hero$next" }) next++
        return "hero$next"
    }

    fun chooseHero(id: String) = set { it.copy(heroId = id) }

    fun applyPreset(preset: Preset) = set { it.copy(preset = preset, weights = preset.weights) }

    /** A weight of the user's own: no preset is in use after it. */
    fun setWeight(type: StatType, value: Double) =
        set { it.copy(preset = null, weights = it.weights.with(type, if (value.isFinite()) value.coerceAtLeast(0.0) else 0.0)) }

    fun setMinimum(type: StatType, value: Double?) = set { state ->
        state.copy(minimums = if (value == null || !value.isFinite() || value <= 0.0) state.minimums - type else state.minimums + (type to value))
    }

    fun setRequiredSet(set: GearSet?) = set { it.copy(requiredSet = set) }

    fun setExcludeEquipped(on: Boolean) = set { it.copy(excludeEquipped = on) }

    fun setCount(count: Int) = set { it.copy(count = count) }

    /** Looks for the best builds with what is chosen; a search that is going on is replaced. */
    fun optimize() {
        val state = _uiState.value
        val hero = state.hero
        when {
            !state.loaded -> return
            hero == null -> say("영웅이 없습니다. 저장 파일을 가져오거나 영웅을 직접 추가해 주세요.")
            !StatCalculator.canScore(hero) ->
                say("이 영웅은 기본 공격력·생명력·방어력이 없어 순위를 매길 수 없습니다. '영웅 직접 추가'에서 같은 이름으로 능력치를 넣어 주세요.")
            state.gears.isEmpty() -> say("장비가 없습니다. 저장 파일을 가져오거나 장비를 직접 추가해 주세요.")
            state.weights.isNothing() -> say("가중치가 모두 0이라 순위를 매길 수 없습니다. 목표를 골라 주세요.")
            else -> {
                job?.cancel()
                val constraints = state.constraints
                val weights = state.weights.madeNonNegative()
                val lookedFor = inputs
                _uiState.update { it.copy(phase = Phase.Running, progress = 0f, stale = false) }
                job = viewModelScope.launch {
                    // the engine refuses what it cannot score (said above first); a stop is not caught here
                    val result = try {
                        withContext(compute) {
                            val scope = this
                            Optimizer.search(Request(hero, state.gears, weights, constraints, state.count), cancelled = { !scope.isActive }) { searched, total ->
                                _uiState.update { if (it.phase == Phase.Running) it.copy(progress = searched.toFloat() / total) else it }
                            }
                        }
                    } catch (refused: IllegalArgumentException) {
                        _uiState.update { it.copy(phase = Phase.Idle, progress = 0f) }
                        say(refused.message ?: "이 영웅으로는 순위를 매길 수 없습니다.")
                        return@launch
                    }
                    // what came out was looked for with the choices and the box as they were when it began
                    _uiState.update { it.copy(phase = Phase.Done, progress = 1f, result = result, resultHero = hero, stale = lookedFor != inputs) }
                }
            }
        }
    }

    /** Ends the search that is going on; an older result stays. */
    fun cancel() {
        job?.cancel()
        job = null
        _uiState.update { if (it.phase == Phase.Running) it.copy(phase = if (it.result == null) Phase.Idle else Phase.Done) else it }
    }

    fun addGear(gear: Gear) = changeBox { box ->
        val id = if (gear.id.isBlank() || box.gears.any { it.id == gear.id }) nextGearId(box.gears) else gear.id
        box.copy(gears = box.gears + gear.copy(id = id))
    }

    fun removeGear(id: String) = changeBox { box -> box.copy(gears = box.gears.filterNot { it.id == id }) }

    /** Adds a hero. v0.3.14: a hero of the same name that cannot be scored is filled in instead of added to — EAB's
     *  files bring their heroes without stats, and the gear they wear stays on them by their id. */
    fun addHero(hero: Hero) = changeBox { box ->
        val without = box.heroes.firstOrNull { it.name.equals(hero.name.trim(), ignoreCase = true) && !StatCalculator.canScore(it) }
        val id = when {
            without != null -> without.id
            hero.id.isBlank() || box.heroes.any { it.id == hero.id } -> nextHeroId(box.heroes)
            else -> hero.id
        }
        box.copy(heroes = if (without != null) box.heroes.map { if (it.id == id) hero.copy(id = id) else it } else box.heroes + hero.copy(id = id))
    }

    /** A hero gone leaves what it wore on nobody. */
    fun removeHero(id: String) = changeBox { box ->
        box.copy(heroes = box.heroes.filterNot { it.id == id }, gears = box.gears.map { if (it.wornBy == id) it.withoutOwner() else it })
    }

    /** Reads a Fribbels save file (or its scanner's file); what is to become of it is asked before anything changes. */
    fun importFile(uri: String) {
        viewModelScope.launch {
            try {
                val text = withContext(io) { files.readPicked(uri) }
                val imported = withContext(compute) { FribbelsFormat.parse(text) }
                _uiState.update { state ->
                    state.copy(
                        pendingImport = PendingImport(
                            imported,
                            "파일: 영웅 ${imported.box.heroes.size}명" +
                                imported.box.heroes.count { !StatCalculator.canScore(it) }.takeIf { it > 0 }?.let { "(능력치 없음 ${it}명)" }.orEmpty() +
                                " · 장비 ${imported.box.gears.size}개" +
                                (if (imported.skippedItems + imported.skippedHeroes > 0) {
                                    ", 읽지 못한 것 장비 ${imported.skippedItems}개·영웅 ${imported.skippedHeroes}명 (${imported.notes.joinToString(", ")})"
                                } else "") +
                                "\n현재 보관함: 영웅 ${state.heroes.size}명 · 장비 ${state.gears.size}개",
                        ),
                    )
                }
            } catch (broken: SerializationException) {
                say("저장 파일을 읽지 못했습니다. Fribbels 저장 파일(.json)이나 스캐너의 gear.txt가 맞는지 확인해 주세요.")
            } catch (tooLarge: FileTooLargeException) {
                say("파일이 너무 커서 장비 저장 파일이 아닌 것 같습니다(${tooLarge.mostBytes / (1024 * 1024)}MB까지). 다시 선택해 주세요.")
            } catch (unreadable: IOException) {
                say("파일을 열지 못했습니다. 다시 선택해 주세요.")
            } catch (interrupted: CancellationException) {
                throw interrupted
            } catch (other: Exception) {
                Timber.w(other, "gear box import failed")
                say("파일을 읽지 못했습니다: ${other.message ?: other.javaClass.simpleName}")
            }
        }
    }

    /** Puts what was read into the box, or in place of it. */
    fun confirmImport(replace: Boolean) {
        val pending = _uiState.value.pendingImport ?: return
        changeBox { box ->
            val incoming = pending.imported.box
            if (replace) {
                incoming
            } else {
                // the same id is the same hero or the same gear, as the file has it now
                Box(
                    box.heroes.filter { old -> incoming.heroes.none { it.id == old.id } } + incoming.heroes,
                    box.gears.filter { old -> incoming.gears.none { it.id == old.id } } + incoming.gears,
                )
            }
        }
        _uiState.update { it.copy(pendingImport = null) }
        say(if (replace) "보관함을 바꿨습니다." else "보관함에 합쳤습니다.")
    }

    fun dismissImport() = _uiState.update { it.copy(pendingImport = null) }

    /** Writes the box where the user picked, in Fribbels' format. */
    fun exportTo(uri: String) {
        val box = Box(_uiState.value.heroes, _uiState.value.gears)
        viewModelScope.launch {
            try {
                // the file is made off the main thread: a box of a thousand gears takes a moment to write out
                withContext(io) { files.writePicked(uri, FribbelsFormat.write(box)) }
                say("내보냈습니다. 영웅 ${box.heroes.size}명 · 장비 ${box.gears.size}개.")
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (notWritten: Exception) {
                // the place refused (a grant that ran out, a provider that went), or the disk is full
                Timber.w(notWritten, "gear box export failed")
                say("내보내지 못했습니다. 다시 선택해 주세요.")
            }
        }
    }

    // ---- v0.3.14: EAB's gear extraction ----

    private var extractJob: Job? = null

    /** The user's 끝내기 of the extraction going on. */
    private var ending: CompletableDeferred<Unit>? = null

    /** Starts an extraction: the first one asks the consent, then the system's leave for the connection. Not before
     *  the box is read (v0.3.15): the state that reading leaves behind takes the whole state's place, and a course
     *  begun before it would run on with nothing on the tab to end it — the tab's button waits for that too. */
    fun startExtraction() {
        val doors = extract ?: return extractNotice("이 기기에서는 장비 추출을 할 수 없습니다.")
        if (!_uiState.value.loaded || _uiState.value.extractRun != null) return
        if (!doors.consented()) return _uiState.update { it.copy(extractConsent = true) }
        _uiState.update { it.copy(extractVpn = true) }
    }

    /** The user agreed to the extraction: kept, and the system is asked. */
    fun agreeExtraction() {
        val doors = extract ?: return
        doors.agree()
        _uiState.update { it.copy(extractConsent = false, extractVpn = true) }
    }

    fun refuseExtraction() = _uiState.update { it.copy(extractConsent = false) }

    /** The system's leave was asked for; the screen calls it once it launched the system's own dialog or saw that
     *  none is needed. */
    fun vpnAsked() = _uiState.update { it.copy(extractVpn = false) }

    /** The system's answer to the leave; with it, EAB's course begins. */
    fun vpnAnswered(granted: Boolean) {
        val doors = extract ?: return
        _uiState.update { it.copy(extractVpn = false) }
        if (!granted) return extractNotice(GearMessages.of("vpn"), bad = true)
        if (!_uiState.value.loaded || _uiState.value.extractRun != null) return
        val capture = try {
            doors.capture()
        } catch (unavailable: Exception) {
            Timber.w(unavailable, "the gear capture could not be made")
            return extractNotice(GearMessages.of("vpn"), bad = true)
        }
        val end = CompletableDeferred<Unit>()
        ending = end
        _uiState.update { it.copy(extractRun = ExtractRun.Registering, extractNotice = null, extractNoticeBad = false) }
        val course = GearExtract(doors.device, doors.api)
        // v0.3.15: begun lazily, so that the course knows itself as the one the tab shows before it runs. A course
        // cancelled while one of its requests was still out ends a while later; a failure it finds then is not news (its
        // 취소 already said its word), and nothing of it may touch a course begun after it — its tab, its 끝내기
        extractJob = viewModelScope.launch(start = CoroutineStart.LAZY) {
            // v0.3.15: the course sees a 취소 at its next look, as EAB's sees its cancel event — v0.3.14 passed it
            // `false`, so a registration cancelled went on to its end (to the real server) behind the user's back
            val courseJob = checkNotNull(coroutineContext[Job])
            fun news() = courseJob.isActive                    // a course not cancelled: what it found is shown
            fun going() = extractJob === courseJob              // the course the tab shows, not one ended by its 취소
            try {
                val outcome = withContext(io) {
                    course.run(capture, doors.files, { withContext(io) { doors.restartGame() } }, end, { !courseJob.isActive }, onStep = { step ->
                        _uiState.update { it.copy(extractRun = step.shown()) }
                    })
                }
                val imported = withContext(compute) { FribbelsFormat.parse(outcome.document.toString()) }
                _uiState.update { state ->
                    state.copy(
                        extractRun = null,
                        extractNotice = "장비 파일을 만들었습니다: ${outcome.fileName}",
                        extractNoticeBad = false,
                        pendingImport = PendingImport(imported, extractionSummary(outcome, imported, state)),
                    )
                }
            } catch (failed: GearExtract.Failed) {
                if (news()) {
                    _uiState.update { it.copy(extractRun = null, extractNotice = GearMessages.of(failed.code, failed.retryAfter), extractNoticeBad = true) }
                }
            } catch (interrupted: CancellationException) {
                throw interrupted                               // the tab was emptied by the 취소; a later course is not its to touch
            } catch (failed: Exception) {
                Timber.w(failed, "gear extraction failed")
                if (news()) {
                    _uiState.update { it.copy(extractRun = null, extractNotice = GearMessages.of("failure"), extractNoticeBad = true) }
                }
            } finally {
                if (going()) {
                    ending = null
                    extractJob = null
                }
                extractRegistered()
            }
        }
        extractJob!!.start()
    }

    /** The button under a course. 끝내기 while the capture runs: the recording stops and what was recorded is sent.
     *  취소 before it (only the course ends) and, v0.3.15, while the answer is waited for (it is not waited for, and no
     *  file is made — the button ended nothing there before). */
    fun stopExtraction() {
        val run = _uiState.value.extractRun ?: return
        if (run.endsTheRecording) {
            ending?.complete(Unit)
            return
        }
        extractJob?.cancel()
        val said = if (run is ExtractRun.Processing) {
            "해석 결과를 기다리지 않고 끝냈습니다. 이미 보낸 응답은 되돌리지 못하며 파일은 만들지 않습니다."
        } else {
            "수집을 시작하기 전에 끝냈습니다."
        }
        _uiState.update { it.copy(extractRun = null, extractNotice = said) }
    }

    /** "기기 초기화": the registration is forgotten; the next extraction registers anew. Not while one goes on. */
    fun resetDevice() {
        val doors = extract ?: return extractNotice("이 기기에서는 장비 추출을 할 수 없습니다.")
        if (_uiState.value.extractRun != null) return
        viewModelScope.launch {
            // the registration, the key and its alias are gone from the keystore: nothing stays that could sign
            val had = withContext(io) { runCatching { doors.device.reset() }.getOrDefault(false) }
            _uiState.update {
                it.copy(
                    extractRegistered = false,
                    extractNotice = if (had) "기기 등록을 지웠습니다. 다음 장비 추출에 다시 등록합니다." else "지울 기기 등록이 없습니다.",
                )
            }
        }
    }

    fun dismissExtractNotice() = _uiState.update { it.copy(extractNotice = null) }

    private fun extractNotice(text: String, bad: Boolean = false) = _uiState.update { it.copy(extractNotice = text, extractNoticeBad = bad) }

    private fun extractRegistered() {
        val doors = extract ?: return
        viewModelScope.launch {
            val ready = withContext(io) { runCatching { doors.device.registered() != null }.getOrDefault(false) }
            _uiState.update { it.copy(extractRegistered = ready) }
        }
    }

    private fun GearExtract.Step.shown(): ExtractRun = when (this) {
        GearExtract.Step.Registering -> ExtractRun.Registering
        is GearExtract.Step.Waiting -> ExtractRun.Waiting(until)
        is GearExtract.Step.Recording -> ExtractRun.Recording(until)
        GearExtract.Step.Processing -> ExtractRun.Processing
    }

    /** What is asked of the user about the file the extraction made, as a picked file is (the same dialog). */
    private fun extractionSummary(outcome: GearExtract.Outcome, imported: FribbelsFormat.Imported, state: GearOptimizerUiState): String =
        "추출한 파일: ${outcome.fileName}\n영웅 ${imported.box.heroes.size}명" +
            imported.box.heroes.count { !StatCalculator.canScore(it) }.takeIf { it > 0 }?.let { "(능력치 없음 ${it}명)" }.orEmpty() +
            " · 장비 ${imported.box.gears.size}개" +
            (if (outcome.skippedItems + outcome.skippedHeroes > 0) ", 해석 서버가 옮기지 못한 것 장비 ${outcome.skippedItems}개·영웅 ${outcome.skippedHeroes}명" else "") +
            (if (imported.skippedItems + imported.skippedHeroes > 0) ", 읽지 못한 것 장비 ${imported.skippedItems}개·영웅 ${imported.skippedHeroes}명" else "") +
            (if (outcome.excludedUnverified) "\n게임의 응답으로 확인되지 않은 자료는 보내지 않았습니다." else "") +
            "\n현재 보관함: 영웅 ${state.heroes.size}명 · 장비 ${state.gears.size}개"

    // ---- v0.3.12: e7gear's judgment ----

    fun chooseJudgeGrade(grade: JudgeGrade) {
        _uiState.update { it.copy(judgeGrade = grade) }
        val settings = _uiState.value.toSettings()
        keep(GearFiles.SETTINGS, "선택을") { withContext(io) { store.saveSettings(settings) } }
        followJudgeResults()
    }

    /** Asks the agent to judge the box as it is now, for the grade chosen. What was judged of the same box and grade
     *  is gone on with, unless it was judged whole — then it is judged again. */
    fun startJudgment() {
        val opened = door ?: return
        val state = _uiState.value
        if (!state.loaded || state.judgeRun != null || state.judgeBlocked != null) return
        val gears = GearJudge.judged(state.gears)
        when {
            gears.isEmpty() -> return say("85레벨 이상 장비가 없습니다. 판별은 85레벨 이상 장비만 합니다.")
            gears.size > GearJudge.MOST_ITEMS -> return say("장비가 너무 많아 한 번에 판별할 수 없습니다(최대 ${GearJudge.MOST_ITEMS}개).")
        }
        val goesOn = state.judgeButton == JudgeButton.GoOn
        _uiState.update { it.copy(judgeRun = JudgeRun.Starting, judgeNotice = null) }
        viewModelScope.launch {
            try {
                withContext(io) {
                    // the request is whole before the task is started: the agent reads it when the task begins
                    opened.files.write(GearJudge.request(gears, state.judgeGrade, fresh = state.judgeButton == JudgeButton.Again))
                    // what the agent wrote until now is an earlier judgment's: for as long as it stands there, this
                    // judgment has not written yet, and it is not shown as this one's going on or done
                    earlierRun = GearJudge.readProgress(opened.files.progress())?.run
                    lastProgress = null
                    lastResults = null
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (failed: Exception) {
                Timber.w(failed, "the judgment request could not be written")
                _uiState.update { it.copy(judgeRun = null) }
                return@launch say("판별 요청을 쓰지 못했습니다. 저장 공간이 남아 있는지 확인한 뒤 다시 눌러 주세요.")
            }
            // what was judged of another box, another grade, or judged whole, is not shown as the new judgment's
            if (!goesOn) _uiState.update { it.copy(judgment = null) }
            followJudgeResults()
            givingUp = viewModelScope.launch {
                delay(START_TIMEOUT_MS)
                if (_uiState.value.judgeRun is JudgeRun.Starting) endStart("판별이 시작되지 않았습니다. 확인 창이 떠 있으면 닫고 다시 눌러 주세요.", refused = false)
            }
            opened.session.start()
        }
    }

    /** Stops the judgment that is going on; what was judged is kept, and the next start goes on from there. */
    fun stopJudgment() {
        if (_uiState.value.judgeRun is JudgeRun.Going) door?.session?.stop()
    }

    /** Opens the judgment's door: what the app kept and what is on disk are read, and the session is followed. */
    private fun openJudgeDoor() {
        val make = judge
        val opened = try {
            make?.invoke(viewModelScope)
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (failed: Exception) {
            // nothing here may end the app: the judgment is said to be missing and the rest of the tab goes on
            Timber.w(failed, "the judgment's door could not be opened")
            null
        }
        if (opened == null) {
            _uiState.update { it.copy(judgeBlocked = NO_JUDGE_DOOR) }
            return
        }
        door = opened
        viewModelScope.launch { opened.session.blocked.collect { why -> _uiState.update { it.copy(judgeBlocked = why) } } }
        viewModelScope.launch {
            // what the session said ends the start for good: nothing more will come of it
            opened.session.notices.collect { said -> if (_uiState.value.judgeRun is JudgeRun.Starting) endStart(said, refused = true) }
        }
        viewModelScope.launch {
            opened.session.judging.collect { on ->
                if (on) {
                    judgeSeenGoingOn()
                } else if (_uiState.value.judgeRun is JudgeRun.Going) {
                    finishJudge()
                }
            }
        }
        viewModelScope.launch {
            // what ended while the tab was closed (the app closed with it) is said of as it would have been had the tab
            // watched it end: a failure in its words, where a stop or a cut-off goes on from
            readKept()?.let(::show)
            followJudgeResults()
            // the agent's files say the last word: they are at least as new as what the app kept
            val onDisk = readJudgeFiles()
            if (onDisk != null) {
                show(onDisk)
                followJudgeResults()
            }
            if (_uiState.value.judgeRun == null && cutOff(onDisk)) watchJudge(slowly = true)
        }
    }

    /** A judgment read as the tab opens, said of as its end would have been said had the tab watched it ([noticeOf]) —
     *  unless one is going on, which says of itself. */
    private fun show(judgment: Judgment) {
        _uiState.update { it.copy(judgment = judgment, judgeNotice = if (it.judgeRun == null) noticeOf(judgment) else it.judgeNotice) }
    }

    /** The tab stops waiting for a start. [refused]: the session said it did not begin, and nothing more will come
     *  of it — so the session may put back what it changed. A start merely not seen going on for a while is not that:
     *  a question of the session's may still be open, and what comes of it is followed like any start. */
    private fun endStart(notice: String, refused: Boolean) {
        givingUp?.cancel()
        if (refused) {
            earlierRun = null
            door?.session?.settle()
        }
        _uiState.update { it.copy(judgeRun = null, judgeNotice = notice) }
    }

    private fun judgeSeenGoingOn() {
        if (_uiState.value.judgeRun is JudgeRun.Going) return
        givingUp?.cancel()
        _uiState.update { it.copy(judgeRun = JudgeRun.Going, judgeNotice = null) }
        watchJudge(slowly = false)
    }

    /** The task is no longer going on: what the agent wrote last is taken and kept, and said how it ended. */
    private suspend fun finishJudge() {
        val judged = readJudgeFiles()
        watching?.cancel()
        // the task is no longer going on and the agent wrote nothing of this judgment: what stands in its files is
        // still the earlier judgment's, and is neither shown nor kept as this one's result
        val silentEnd = judged == null && onlyEarlier
        _uiState.update { it.copy(judgeRun = null, judgment = judged ?: it.judgment, judgeNotice = if (silentEnd) WROTE_NOTHING else noticeOf(judged)) }
        earlierRun = null
        door?.session?.settle()
        followJudgeResults()
        judged?.let(::keepJudgment)
        // the task ended with the agent's word still "running": it may be dead, or judging on where the session cannot see it
        if (cutOff(judged)) watchJudge(slowly = true)
    }

    /** Looks at the agent's files until the judgment ends. Slowly, and for half a minute at most, when it only looks
     *  cut off: files that do not change are left alone; files that do mean the agent is judging on, and it is
     *  followed as any judgment that goes on. */
    private fun watchJudge(slowly: Boolean) {
        watching?.cancel()
        val opened = door ?: return
        watching = viewModelScope.launch {
            var polls = 0
            while (true) {
                val was = _uiState.value.judgment
                // the slow looks (a judgment that only looks cut off) are two seconds apart already: every one reads
                val onDisk = readJudgeFiles(reuse = !slowly && polls % RESULTS_EVERY != 0)
                if (onDisk != null && onDisk != was) {
                    _uiState.update { it.copy(judgment = onDisk) }
                    followJudgeResults()
                }
                // what was judged so far is kept from time to time while it goes on, so that little is lost if the app goes
                if (onDisk != null && onDisk.status == RUNNING && polls % KEEP_EVERY == KEEP_EVERY - 1) keepJudgment(onDisk)
                val sessionSeesIt = opened.session.judging.value
                if (onDisk != null && !sessionSeesIt && onDisk.status != RUNNING) return@launch finishJudge()
                if (slowly && onDisk != null && onDisk.status == RUNNING && (was == null || onDisk.done > was.done)) return@launch judgeSeenGoingOn()
                polls++
                if (slowly && polls >= SLOW_POLLS) return@launch
                delay(if (slowly) SLOW_POLL_MS else POLL_MS)
            }
        }
    }

    /** The agent's files as one judgment; null when there is none whole, and null while what stands in them is still
     *  what the earlier judgment wrote ([earlierRun]). The results are read again only once the progress changed, and —
     *  while the judgment goes on and [reuse] is set — not at this look at all: what was read stands until a look that
     *  reads. A file that cannot be read is nothing, and is said in the log. */
    private suspend fun readJudgeFiles(reuse: Boolean = false): Judgment? {
        val opened = door ?: return null
        return try {
            withContext(io) {
                val progress = opened.files.progress()
                val state = GearJudge.readProgress(progress)
                if (progress == null || state == null) {
                    onlyEarlier = false
                    return@withContext null
                }
                // written with the earlier judgment's run: this judgment has not written yet
                if (state.run != null && state.run == earlierRun) {
                    onlyEarlier = true
                    return@withContext null
                }
                onlyEarlier = false
                // While the judgment goes on the results are not read at every look ([reuse]): the file is whole every
                // time (600 gears are 200 KB, 20,000 are 7 MB) and how far it got is in the progress. A look that goes
                // on with what was read keeps the progress it was read with, so that the look that reads sees the change.
                if (!reuse || lastResults == null || state.status != RUNNING) {
                    if (progress != lastProgress || lastResults == null) lastResults = opened.files.results()
                    lastProgress = progress
                }
                GearJudge.of(opened.files.request(), state, lastResults)
            }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (failed: Exception) {
            onlyEarlier = false
            Timber.w(failed, "the judgment's files could not be read")
            null
        }
    }

    private suspend fun readKept(): Judgment? = try {
        withContext(io) { judgeStore.load() }
    } catch (cancelled: CancellationException) {
        throw cancelled
    } catch (failed: Exception) {
        Timber.w(failed, "the judgment kept by the app could not be read")
        null
    }

    private fun keepJudgment(judgment: Judgment) {
        keep(GearFiles.JUDGMENT, "판별 결과를") { withContext(io) { judgeStore.save(judgment) } }
    }

    private fun cutOff(judgment: Judgment?): Boolean = judgment != null && judgment.status == RUNNING && judgment.done < judgment.total

    /** What is said of a judgment once its task is no longer going on. */
    private fun noticeOf(judged: Judgment?): String? = when {
        judged == null -> "판별 결과를 읽지 못했습니다. 다시 시작해 주세요."
        judged.status == "done" -> null
        judged.status == "cancelled" -> "판별을 멈췄습니다(${judged.done}/${judged.total}개까지)." + goOnFrom(judged)
        judged.status == "failed" -> "판별에 실패했습니다: ${judged.message ?: "이유를 알 수 없습니다."}"
        else -> "판별이 중단되었습니다(${judged.done}/${judged.total}개까지)." + goOnFrom(judged)
    }

    private fun goOnFrom(judgment: Judgment): String =
        if (judgment.done < judgment.total) " '이어서 판별'을 누르면 멈춘 곳부터 이어 갑니다." else " '이어서 판별'을 눌러 다시 판별해 주세요."

    /** Works out what tells the gears of the box apart whenever the box changes; it takes a moment for a large one. */
    private fun followTheBox() {
        viewModelScope.launch {
            _uiState.map { it.gears }.distinctUntilChanged().collect { gears ->
                val workedOut = withContext(compute) { GearJudge.told(gears) }
                told = workedOut
                toldFor = gears
                followJudgeResults()
            }
        }
    }

    /** Lists the results with the gears they were judged of, and says what the start button does. */
    private fun followJudgeResults() {
        val state = _uiState.value
        if (state.gears !== toldFor) return   // not worked out for these gears yet; it will be asked for then
        val judgment = state.judgment
        val lines = GearJudgeList.join(state.gears, told, judgment)
        _uiState.update { current ->
            if (current.gears !== state.gears || current.judgment !== state.judgment || current.judgeGrade !== state.judgeGrade) current
            else current.copy(
                judgeLines = lines,
                judgeMissing = (judgment?.results?.count { it.category != null } ?: 0) - lines.size,
                judgeButton = when {
                    judgment == null || judgment.fingerprint != told.box || judgment.grade != state.judgeGrade.key -> JudgeButton.Start
                    judgment.status == "done" && judgment.done >= judgment.total -> JudgeButton.Again
                    else -> JudgeButton.GoOn
                },
            )
        }
    }

    /** The phone has no file picker to open (some stripped ROMs). */
    fun noFilePicker() = say("이 기기에서는 파일 선택기를 열 수 없습니다.")

    fun consumeMessage() = _uiState.update { it.copy(message = null) }

    private fun say(text: String) = _uiState.update { it.copy(message = text) }

    companion object {
        val COUNTS = listOf(10, 25, 50)

        const val NO_JUDGE_DOOR = "이 빌드에서는 일괄 판별을 쓸 수 없습니다."
        const val WROTE_NOTHING = "판별이 끝났지만 에이전트가 이번 판별의 진행을 적지 않았습니다. 작업 탭의 로그를 확인한 뒤 다시 시작해 주세요."
        private const val RUNNING = "running"
        private const val POLL_MS = 500L
        /** Between two looks that read the results while the judgment goes on (the progress is read at every look). */
        private const val RESULTS_EVERY = 4
        /** Between two looks at files that only look cut off. */
        private const val SLOW_POLL_MS = 2_000L
        /** How many slow looks there are before files that do not change are left alone. */
        private const val SLOW_POLLS = 15
        /** How long a start may take to be seen going on: the session may be asking the user something first. */
        private const val START_TIMEOUT_MS = 30_000L
        /** Between two keeps of a judgment going on: sixty looks, half a minute (the kept file is the whole results). */
        private const val KEEP_EVERY = 60
    }
}
