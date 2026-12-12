package com.aliothmoon.maafw.gearopt

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerializationException
import timber.log.Timber
import java.io.IOException

enum class Phase { Idle, Running, Done }

/** A file the user picked, read, waiting to be put into the box or in place of it. */
data class PendingImport(val imported: FribbelsFormat.Imported, val summary: String)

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
) {
    /** The hero chosen, or the first one there is. */
    val hero: Hero? get() = heroes.firstOrNull { it.id == heroId } ?: heroes.firstOrNull()

    val constraints: Constraints get() = Constraints(minimums, requiredSet, excludeEquipped)

    fun toSettings(): SavedSettings = SavedSettings(
        heroId = heroId,
        preset = preset?.name,
        weights = if (preset == null) StatType.entries.map { weights[it] } else null,
        minimums = minimums.entries.associate { it.key.name to it.value },
        requiredSet = requiredSet?.name,
        excludeEquipped = excludeEquipped,
        count = count,
    )

    companion object {
        fun fromSaved(box: Box, problem: String?, saved: SavedSettings?): GearOptimizerUiState {
            val preset = saved?.preset?.let { name -> Preset.entries.firstOrNull { it.name == name } }
            val own = saved?.weights?.takeIf { it.size == StatType.entries.size }?.map { maxOf(0.0, it) }
            val minimums = saved?.minimums?.mapNotNull { (name, value) -> StatType.fromJson(name)?.let { it to value } }?.toMap()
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
            )
        }
    }
}

/** The "장비" tab: the box (kept in Fribbels' format), the choices, and one search at a time on a thread of its own. */
class GearOptimizerViewModel(
    private val files: GearFiles,
    private val io: CoroutineDispatcher = Dispatchers.IO,
    private val compute: CoroutineDispatcher = Dispatchers.Default,
) : ViewModel() {
    private val store = GearBoxStore(files)
    private val _uiState = MutableStateFlow(GearOptimizerUiState())
    val uiState: StateFlow<GearOptimizerUiState> = _uiState.asStateFlow()
    private var job: Job? = null

    init {
        viewModelScope.launch {
            val (loaded, saved) = withContext(io) { store.load() to store.loadSettings() }
            _uiState.value = GearOptimizerUiState.fromSaved(loaded.box, loaded.problem, saved)
        }
    }

    /** A change of the choices: what was found is out of date, and the choices are kept. */
    private fun set(change: (GearOptimizerUiState) -> GearOptimizerUiState) {
        _uiState.update { change(it).copy(stale = it.result != null) }
        val settings = _uiState.value.toSettings()
        viewModelScope.launch { withContext(io) { store.saveSettings(settings) } }
    }

    private fun changeBox(edit: (Box) -> Box) {
        val state = _uiState.value
        val box = edit(Box(state.heroes, state.gears))
        _uiState.update { it.copy(heroes = box.heroes, gears = box.gears, problem = null, stale = it.result != null) }
        viewModelScope.launch { withContext(io) { store.save(box) } }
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
    fun setWeight(type: StatType, value: Double) = set { it.copy(preset = null, weights = it.weights.with(type, value.coerceAtLeast(0.0))) }

    fun setMinimum(type: StatType, value: Double?) = set { state ->
        state.copy(minimums = if (value == null || value <= 0.0) state.minimums - type else state.minimums + (type to value))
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
                say("이 영웅의 기본 공격력·생명력·방어력이 0이라 순위를 매길 수 없습니다. 목록에서 지우고 다시 추가해 주세요.")
            state.gears.isEmpty() -> say("장비가 없습니다. 저장 파일을 가져오거나 장비를 직접 추가해 주세요.")
            state.weights.isNothing() -> say("가중치가 모두 0이라 순위를 매길 수 없습니다. 목표를 골라 주세요.")
            else -> {
                job?.cancel()
                val constraints = state.constraints
                val weights = state.weights.madeNonNegative()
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
                    _uiState.update { it.copy(phase = Phase.Done, progress = 1f, result = result, resultHero = hero, stale = false) }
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

    fun addHero(hero: Hero) = changeBox { box ->
        val id = if (hero.id.isBlank() || box.heroes.any { it.id == hero.id }) nextHeroId(box.heroes) else hero.id
        box.copy(heroes = box.heroes + hero.copy(id = id))
    }

    /** A hero gone leaves what it wore on nobody. */
    fun removeHero(id: String) = changeBox { box ->
        box.copy(heroes = box.heroes.filterNot { it.id == id }, gears = box.gears.map { if (it.wornBy == id) it.copy(equippedById = null) else it })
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
                            "파일: 영웅 ${imported.box.heroes.size}명 · 장비 ${imported.box.gears.size}개" +
                                (if (imported.skippedItems + imported.skippedHeroes > 0) {
                                    ", 읽지 못한 것 장비 ${imported.skippedItems}개·영웅 ${imported.skippedHeroes}명 (${imported.notes.joinToString(", ")})"
                                } else "") +
                                "\n현재 보관함: 영웅 ${state.heroes.size}명 · 장비 ${state.gears.size}개",
                        ),
                    )
                }
            } catch (broken: SerializationException) {
                say("저장 파일을 읽지 못했습니다. Fribbels 저장 파일(.json)이나 스캐너의 gear.txt가 맞는지 확인해 주세요.")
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
        val text = FribbelsFormat.write(box)
        viewModelScope.launch {
            try {
                withContext(io) { files.writePicked(uri, text) }
                say("내보냈습니다. 영웅 ${box.heroes.size}명 · 장비 ${box.gears.size}개.")
            } catch (notWritten: IOException) {
                say("내보내지 못했습니다. 다시 선택해 주세요.")
            }
        }
    }

    /** The phone has no file picker to open (some stripped ROMs). */
    fun noFilePicker() = say("이 기기에서는 파일 선택기를 열 수 없습니다.")

    fun consumeMessage() = _uiState.update { it.copy(message = null) }

    private fun say(text: String) = _uiState.update { it.copy(message = text) }

    companion object {
        val COUNTS = listOf(10, 25, 50)
    }
}
