package com.aliothmoon.maafw.epiccoach

import android.content.Context
import android.content.pm.ActivityInfo
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import com.aliothmoon.maafw.RemoteService
import com.aliothmoon.maafw.constant.DefaultDisplayConfig
import com.aliothmoon.maafw.domain.RunMode
import com.aliothmoon.maafw.privileged.DISPLAY_CALL_TIMEOUT_MS
import com.aliothmoon.maafw.privileged.PrivilegedServicePort
import com.aliothmoon.maafw.privileged.PrivilegedServiceState
import com.aliothmoon.maafw.privileged.START_DISPLAY_TIMEOUT_MS
import com.aliothmoon.maafw.privileged.ServiceConnectResult
import com.aliothmoon.maafw.runner.DisplayResolution
import com.aliothmoon.maafw.runner.RunnerPort
import com.aliothmoon.maafw.runner.RunnerState
import com.aliothmoon.maafw.runner.ResolutionPresets
import com.aliothmoon.maafw.runner.isBusy
import com.aliothmoon.maafw.runner.screenSize
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.getAndUpdate
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import timber.log.Timber
import java.io.File
import java.util.Locale
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicIntegerArray
import java.util.concurrent.atomic.AtomicReference

data class DisplayConfigSpec(
    val width: Int,
    val height: Int,
    val dpi: Int,
)

/** A registered draft screen as it stands in memory, waiting to be put to disk: [generation] is the one it was made under. */
private class CommittedRegistration(
    val count: Int,
    val generation: Int,
    val templates: ByteArray,
    val columns: PickCardReader.Columns,
)

/**
 * A card cut out of a frame, waiting for the matcher: [generation] is the one the rows were read under. [settling]:
 * the face arts were still coming in when it was cut, so it is matched against part of the index only.
 */
private class CardRequest(val generation: Int, val ref: SlotRef, val zone: CardFaceZone, val settling: Boolean)

data class DecodedFrame(
    val width: Int,
    val height: Int,
    val pixels: IntArray,
)

data class EpicCoachUiState(
    val running: Boolean = false,
    val switchingDisplay: Boolean = false,
    val activeResolution: DisplayResolution? = null,
    val settings: EpicCoachSettings = EpicCoachSettings(),
    val effectiveTier: String = "guest",
    val heroes: List<HeroInfo> = emptyList(),
    val heroByCode: Map<String, HeroInfo> = emptyMap(),
    val availableModels: List<ModelInfo> = emptyList(),
    val quota: QuotaInfo? = null,
    val catalogSyncing: Boolean = false,
    val indexedHeroCount: Int = 0,
    val draftState: DraftState = DraftState(),
    val recommendations: List<RecommendedHero> = emptyList(),
    val winProbability: WinProbabilityResponse? = null,
    val loadingRecommend: Boolean = false,
    val loggingIn: Boolean = false,
    val authExpired: Boolean = false,
    val statusMessage: String? = null,
    val errorMessage: String? = null,
    /** How many draft screens are registered for the size of the frames being captured. */
    val screenTemplates: Int = 0,
    /** False while a registered screen says the game shows something other than the draft. */
    val onDraftScreen: Boolean = true,
    /** How much of the last frame agreed with the registered screen it was closest to; null when there is nothing to compare. */
    val screenMatchRatio: Float? = null,
    /** How many empty pick slots the last frame showed where the draft has them: the draft screen's own mark. */
    val emptySlotsSeen: Int = 0,
    /** How many pick rows the last frame showed a card in, their heroes told or not: with [emptySlotsSeen] what the reader makes of the screen. */
    val cardsSeen: Int = 0,
    /** How many of the catalog's face arts the card matcher holds (design §10). */
    val indexedFaceCount: Int = 0,
    /**
     * False while the face arts of the catalog are still being fetched and indexed for this session. From the first
     * arts on cards are matched all the same, with what of the index there is; until this is true what a card is
     * filled with is a guess, looked at again once the arts are in (design §16).
     */
    val faceArtsReady: Boolean = false,
    /**
     * For a pick slot whose card the matcher could not tell for sure, the heroes its picture fits best, best first:
     * the picker offers them first (design §10).
     */
    val cardSuggestions: Map<SlotRef, List<String>> = emptyMap(),
    /** Pick slots the card matcher filled by itself, for the screen to mark as such until the user edits them. */
    val autoFilledSlots: Set<SlotRef> = emptySet(),
    /**
     * Of [autoFilledSlots], those filled with the matcher's best guess rather than a hero it is sure of: for the screen
     * to mark as such until the user edits them or a later frame settles the card (design §15).
     */
    val guessedSlots: Set<SlotRef> = emptySet(),
    /**
     * Whether the game's input fields bring up the phone's keyboard right now (design §11): false while the helper was
     * asked for it and the system would not allow it, null while it is switched off or the helper is not running.
     */
    val gameKeyboard: Boolean? = null,
)

/**
 * The RTA live-draft helper: switches the virtual display to the phone's own landscape resolution while it runs, reads
 * the draft slots off it, and asks epic7coach.com what to pick. It sends no touch to the game.
 *
 * Four things hold it together:
 * - every call into the privileged service is time-limited, so a hung Shizuku service can never keep "stop" or a
 *   script start waiting for good;
 * - the scripts read a 1280x720 screen, so the display is put back to that one whenever this helper stops, rolls back,
 *   or a script run begins by any path;
 * - the display is resized where it stands, never rebuilt while the setting is on: a rebuild ends what ran on it, and
 *   sent the game back to its title screen at every switch;
 * - the virtual display lives in the privileged process, so when that service goes, this helper is no longer running.
 */
class EpicCoachController(
    private val servicePort: PrivilegedServicePort,
    private val apiClient: EpicCoachApiClient,
    private val store: EpicCoachStorePort,
    private val appScope: CoroutineScope,
    private val ioDispatcher: CoroutineDispatcher = Dispatchers.IO,
    private val nativeDisplayProvider: () -> DisplayConfigSpec,
    /** Decodes icon files; may be called from several threads at once. */
    private val frameDecoder: (ByteArray) -> DecodedFrame? = ::decodeAndroidBitmap,
    /** Decodes captured frames into buffers handed out again; only ever called from the capture coroutine. */
    private val pooledFrameDecoder: (ByteArray, ReusableFrameBuffers) -> DecodedFrame? = ::decodeAndroidBitmapInto,
    private val layoutConfig: DraftLayoutConfig = DraftLayoutConfig.default(),
    /** Reads which pick rows hold a card; the pictures on them are not told apart (design §7). */
    private val cardReader: PickCardReader = PickCardReader(layoutConfig),
    /** Brings the matcher's index level with the catalog; the index serves the hero picker's icons, not the reading. */
    private val matcher: PortraitMatcher = PortraitMatcher(),
    /** Tells the hero on a pick card from the picture on it (design §10); a fake stands in for it in the tests. */
    private val cardFaces: CardFaceMatching = CardFaceMatcher(),
    /** Matches the cards one at a time away from the capture loop; nothing but this dispatcher ever runs a match. */
    private val cardMatchDispatcher: CoroutineDispatcher = Dispatchers.Default.limitedParallelism(1),
    /**
     * The screens the user registered as the draft. Until there are, a frame is read when it shows the draft's empty
     * slots where the layout has them.
     */
    private val screenGate: ScreenTemplateGate = ScreenTemplateGate(),
    /** Whether Epic Seven takes a density change without its activity being started over (its manifest lists it). */
    private val densityChangeHandled: () -> Boolean = { false },
    private val captureIntervalMs: Long = 600L,
    /**
     * How many [captureIntervalMs] pass between two frames while nothing moves: [idleCaptureFactor] on the draft
     * screen once [AWAKE_TICKS] frames in a row showed the same picks, [awayCaptureFactor] on any other screen. A
     * capture is the costliest thing the helper does — the whole display is copied, scaled and encoded, in the
     * privileged process and again in this one — so it is made where it tells (design §14).
     */
    private val idleCaptureFactor: Int = 3,
    private val awayCaptureFactor: Int = 4,
    private val faceDownloadConcurrency: Int = ICON_DOWNLOAD_CONCURRENCY,
    private val faceRetryMs: Long = FACE_RETRY_MS,
    private val faceWave: Int = FACE_WAVE,
    private val faceLookEvery: Int = INDEX_LOOK_EVERY,
    /** The host's runner: a script run that begins by any path while this helper is on makes it step aside. */
    private val runnerState: StateFlow<RunnerState>? = null,
    /** The display the scripts read, and the one every stop goes back to. */
    private val standardDisplay: () -> DisplayConfigSpec = { DisplayConfigSpec(1280, 720, 240) },
    private val displayCallTimeoutMs: Long = DISPLAY_CALL_TIMEOUT_MS,
    private val startDisplayTimeoutMs: Long = START_DISPLAY_TIMEOUT_MS,
) {
    constructor(
        context: Context,
        servicePort: PrivilegedServicePort,
        httpClient: OkHttpClient,
        appScope: CoroutineScope,
        runnerPort: RunnerPort? = null,
    ) : this(
        servicePort = servicePort,
        apiClient = EpicCoachApiClient(httpClient),
        store = EpicCoachStore(context),
        appScope = appScope,
        nativeDisplayProvider = { readLandscapeNativeDisplay(context) },
        densityChangeHandled = { gameHandlesDensityChange(context) },
        runnerState = runnerPort?.state,
        standardDisplay = {
            // The host runs its scripts on its fixed "720P" preset, resolved the way the host resolves it
            ResolutionPresets.resolve(STANDARD_PRESET_ID).let {
                DisplayConfigSpec(it.resolution.width, it.resolution.height, it.dpi)
            }
        },
    )

    private val displayLock = Mutex()

    /**
     * Taken by whoever changes the draft. The capture loop reads a state and writes the one it derived from that
     * read; a manual edit that landed in between would be written over.
     */
    private val draftLock = Any()
    private val recommendLock = Any()
    private val catalogLock = Any()
    private val iconMutex = Mutex()
    private val faceMutex = Mutex()

    /**
     * The face indexing of the running session — its pass and its asking-again — ended when the helper stops, whatever
     * it is in the middle of: a pass left waiting on the line would have the next session's wait behind it.
     */
    @Volatile
    private var faceIndexJob: Job? = null
    private val persistMutex = Mutex()
    private val screenStoreMutex = Mutex()
    private val frameBuffers = ReusableFrameBuffers()

    /**
     * Frame dimensions for which [screenGate] and [registeredColumns] were last loaded from [store]. Because the host's
     * `captureFrameJpeg` downscales long edges above [HOST_CAPTURE_MAX_EDGE], actual captured frames can differ from
     * the virtual display size, so [recognizeOneFrame] lazily reloads whenever the frame size changes. Guarded by [draftLock].
     */
    private var loadedScreenWidth = 0
    private var loadedScreenHeight = 0

    /**
     * Column positions learned from a registered draft screen of one frame size: kept across matches and restarts
     * until cleared, so an unseen screen aspect does not need registering on every match. Guarded by [draftLock].
     */
    private var registeredColumns = PickCardReader.Columns.NONE
    private var registeredColumnsWidth = 0
    private var registeredColumnsHeight = 0

    /**
     * Where the two pick columns were found on the frames of this match, for a side with no empty slot left to
     * show where its column is. Guarded by [draftLock]; reset to [registeredColumns] on a new match.
     */
    private var knownColumns = PickCardReader.Columns.NONE
    private var columnsFrameWidth = 0
    private var columnsFrameHeight = 0

    /** Under [draftLock]: bumped whenever columns are reset, cleared, reloaded, or registered, so an in-flight frame does not clobber them. */
    private var columnsGeneration = 0

    /**
     * Under [draftLock]. The slots filled with a guess while the face arts were still coming in: guessed against part
     * of the index, so the next look gives them the best there is by then, sure or not — until the arts are in
     * (design §16).
     */
    private val unsettledGuesses = mutableSetOf<SlotRef>()

    /**
     * Under [draftLock]. A slot was filled or changed by a card matched since the matcher last ran out of cards: the
     * site is asked for the draft as it stands then, once — several slots changing on one frame is one question, not
     * one per slot (each asking is one of the day's).
     */
    private var evaluationAsked = false

    /** Under [draftLock]: how many frames in a row each pick row has shown a card, and an empty slot. */
    private val cardStreaks = IntArray(PICK_KINDS.size * PICK_ROWS)
    private val emptyStreaks = IntArray(PICK_KINDS.size * PICK_ROWS)

    /**
     * Under [draftLock]: how many times the card now in each pick row was handed to the matcher, and how many frames
     * must pass before it is handed again.
     */
    private val cardAttempts = IntArray(PICK_KINDS.size * PICK_ROWS)
    private val cardRetryIn = IntArray(PICK_KINDS.size * PICK_ROWS)

    /** Under [draftLock]: bumped whenever the rows are read from scratch, so that a match of a card no longer there writes nothing. */
    private var cardsGeneration = 0

    /** Cards waiting for the matcher, first in first out. Only touched under [draftLock]. */
    private val cardQueue = ArrayDeque<CardRequest>()
    private var cardMatchJob: Job? = null

    /** Under [draftLock]: false until the face arts there are going to be are indexed; from then on cards are matched. */
    private var facesReady = false

    /**
     * What each place of the face arts has answered so far: one more for an art it gave, one less for one it did not.
     * The places are asked in this order, so a place the line cannot reach is left for last after its first failure.
     */
    private val facePlaceRecord = AtomicIntegerArray(FACE_ART_URLS.size)

    /** Under [draftLock]: the first pick the picks of the last frames point to, and for how many frames in a row. */
    private var firstPickVote: Boolean? = null
    private var firstPickFrames = 0

    /**
     * Under [draftLock]: an evaluation put off — because the frames were still making sure whose first pick it is, or
     * because the face arts were still coming in and the cards on the page were guesses against part of the index; the
     * first frame of the draft that is sure, and has the arts, asks for it. A new match drops it with the draft it
     * was for; a stop does not, the draft staying on the page.
     */
    private var evaluationOwed = false

    /**
     * Under [draftLock]: whether what is put off is put off for the face arts. That question is a frame of the
     * draft's to ask, whenever the arts come in: a frame of another screen asking for it would spend one of the
     * site's questions on a draft the game has left for good.
     */
    private var owedForArts = false

    /**
     * Under [draftLock]: frames still to be read at the quickest cadence. Put back to [AWAKE_TICKS] whenever the
     * screen becomes the draft or the picks move; every frame on the draft screen that shows the same picks uses one up.
     */
    private var awakeTicks = AWAKE_TICKS

    /** Under [draftLock]: whether the frame read last was the draft screen. Its changing wakes the quick cadence like a pick. */
    private var wasOnDraft = true

    /**
     * Under [draftLock]: what the frame before showed of each pick row, a card or an empty slot. A row that shows
     * another of them is a pick coming before it is noted, which takes a second frame.
     */
    private val lastFilled = BooleanArray(PICK_KINDS.size * PICK_ROWS)
    private val lastEmpty = BooleanArray(PICK_KINDS.size * PICK_ROWS)

    /**
     * Under [draftLock]: bumped whenever the registered screens are forgotten or the helper stops, so that a
     * registration still capturing its frame writes nothing from before that moment.
     */
    private var registrationGeneration = 0

    private var captureJob: Job? = null
    private var recommendJob: Job? = null

    /** Capture intervals to wait after the frame read last; see [idleCaptureFactor]. */
    @Volatile
    private var nextCaptureFactor = 1
    private var catalogJob: Job? = null
    private val catalogGeneration = AtomicInteger()

    /** Bumped whenever a newer draft state is sent; an answer that comes back for an older one is dropped. */
    private val evaluationGeneration = AtomicInteger()
    private val initJob: Job
    private val pendingSettings = AtomicReference<EpicCoachSettings?>(null)

    @Volatile
    private var settingsTouched = false

    @Volatile
    private var lastRequestedRecommendKey: String? = null

    @Volatile
    private var lastRequestedWinProbKey: String? = null

    /** The token being verified right now, and one the site has refused: neither is asked about again while it stands. */
    @Volatile
    private var verifyingToken: String? = null

    @Volatile
    private var rejectedToken: String? = null

    /**
     * Raised by every login, adoption of a token and logout: a token check that started before the last of them
     * adopts nothing — the session it would have set is not the one the user asked for last.
     */
    private val tokenEpoch = AtomicInteger()

    private val _uiState = MutableStateFlow(EpicCoachUiState())
    val uiState: StateFlow<EpicCoachUiState> = _uiState.asStateFlow()

    val isRunning: Boolean get() = _uiState.value.running

    /** On, or on its way on: what a script start has to stop first to be sure of its 720p screen. */
    val isActive: Boolean get() = _uiState.value.running || _uiState.value.switchingDisplay

    init {
        initJob = appScope.launch(ioDispatcher) {
            val loaded = store.loadSettings()
            if (!settingsTouched) _uiState.update { it.copy(settings = loaded) }
            // Only the catalog text here. Indexing the portraits is work for the moment the helper is first started.
            store.loadBootstrapCache()?.let { applyBootstrap(it) { settings -> store.saveSettings(settings) } }
        }
        watchPrivilegedService()
        watchRunner()
    }

    /** The catalog for the hero picker, from disk or, when there is none, from the site. */
    fun ensureCatalogLoaded() {
        appScope.launch(ioDispatcher) {
            initJob.join()
            if (_uiState.value.heroes.isEmpty() && !_uiState.value.catalogSyncing) {
                refreshCatalog(forceIcons = false)
            }
        }
    }

    fun start(isTasksBusy: Boolean) {
        if (isTasksBusy || runnerBusy()) {
            _uiState.update { it.copy(errorMessage = BUSY_MESSAGE) }
            return
        }
        appScope.launch(ioDispatcher) {
            displayLock.withLock {
                if (_uiState.value.running || _uiState.value.switchingDisplay) return@withLock
                if (runnerBusy()) {
                    _uiState.update { it.copy(errorMessage = BUSY_MESSAGE) }
                    return@withLock
                }
                _uiState.update {
                    it.copy(switchingDisplay = true, errorMessage = null, statusMessage = "원본 해상도 가상 화면을 준비하고 있습니다…")
                }
                try {
                    startNative()
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    Timber.w(e, "EpicCoach start failed")
                    _uiState.update {
                        it.copy(
                            running = false,
                            activeResolution = null,
                            statusMessage = null,
                            errorMessage = e.message ?: START_FAILED_MESSAGE,
                        )
                    }
                } finally {
                    // Whatever went wrong, the buttons must work again
                    _uiState.update { if (it.switchingDisplay) it.copy(switchingDisplay = false) else it }
                }
            }
        }
    }

    fun stop() {
        appScope.launch(ioDispatcher) {
            stopAndRestore720p()
        }
    }

    /** Ends the session and puts the virtual display back for the scripts. Safe to call when not running. */
    suspend fun stopAndRestore720p() {
        displayLock.withLock {
            val wasRunning = _uiState.value.running || _uiState.value.activeResolution != null
            val pendingCapture = captureJob
            captureJob = null
            pendingCapture?.cancel()
            _uiState.update { it.copy(running = false, switchingDisplay = wasRunning) }
            var status = if (wasRunning) "중지됨 — 가상 화면이 720p로 복귀했습니다" else null
            try {
                if (wasRunning) {
                    val service = servicePort.serviceOrNull()
                    if (service == null) {
                        Timber.w("EpicCoach stop: privileged service gone; the display is recreated at 720p on the next connect")
                        status = "중지됨 — 권한 서비스가 없어 가상 화면은 다음 연결 때 720p로 열립니다"
                    } else {
                        try {
                            val displayOpen = displayAlive(service)
                            restoreStandard(service, displayOpen)
                        } catch (e: CancellationException) {
                            throw e
                        } catch (e: Exception) {
                            Timber.w(e, "EpicCoach stop: restoring 720p failed")
                            status = "중지됨 — 권한 서비스가 응답하지 않아 다시 시작했습니다 (가상 화면은 720p로 다시 열립니다)"
                        }
                    }
                }
            } finally {
                endSession(status, pendingCapture)
            }
        }
    }

    private fun runnerBusy(): Boolean = runnerState?.value?.phase?.isBusy == true

    private suspend fun startNative() {
        val connect = servicePort.connect()
        if (connect !is ServiceConnectResult.Connected) {
            _uiState.update {
                it.copy(
                    statusMessage = null,
                    errorMessage = "Shizuku/권한 서비스가 연결되지 않았습니다. 홈 탭에서 권한을 먼저 허용해 주세요.",
                )
            }
            return
        }
        val service = servicePort.serviceOrNull()
        if (service == null) {
            _uiState.update { it.copy(statusMessage = null, errorMessage = "특권 서비스에 연결할 수 없습니다.") }
            return
        }

        val spec = nativeDisplayProvider()
        val standard = standardDisplay()
        val settings = _uiState.value.settings
        val landscapeW = maxOf(spec.width, spec.height).coerceAtLeast(standard.width)
        val landscapeH = minOf(spec.width, spec.height).coerceAtLeast(standard.height)
        // Only a game that takes a density change itself is given one. For any other the display keeps its dpi: a
        // change of size alone is what the game survives, a change of density would start its activity over.
        val dpi = if (densityChangeHandled()) spec.dpi.coerceIn(160, 640) else standard.dpi

        // Whether the user had a display open before we touched anything: a rollback must not close it for good
        val displayWasOpen = try {
            displayAlive(service)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            false
        }

        // What the system made of the game's keyboard (design §11): told once the display is up
        var keyboard: Boolean? = null
        try {
            val modeOk = call(service, "setVirtualDisplayMode") {
                it.setVirtualDisplayMode(RunMode.BACKGROUND.displayMode)
            }
            if (!modeOk) {
                throw IllegalStateException("백그라운드 가상 화면 모드로 전환하지 못했습니다.")
            }
            // Rebuilding the display is what the setting asks for when it is off, and a rebuild ends what ran on it
            if (!settings.resizeWithoutRestart) {
                call(service, "stopVirtualDisplay") { it.stopVirtualDisplay() }
            }
            // The keyboard is asked for before the display is made (design §11): the input method only serves the
            // display that holds the top focus, and whether a display can hold it is settled when it is made. A
            // display already up that cannot is made anew by this ask, which starts what ran on it over
            setGameKeyboard(service, settings.gameKeyboard)
            call(service, "setVirtualDisplayResolution") {
                it.setVirtualDisplayResolution(landscapeW, landscapeH, dpi)
            }
            val displayId = call(service, "startVirtualDisplay", startDisplayTimeoutMs) { it.startVirtualDisplay() }
            if (displayId == DefaultDisplayConfig.DISPLAY_NONE) {
                throw IllegalStateException("원본 해상도 가상 화면(${landscapeW}×${landscapeH})을 시작하지 못했습니다.")
            }
            // Asked again now that the display is up: this answer tells whether the system will show the keyboard
            keyboard = setGameKeyboard(service, settings.gameKeyboard)
            // A run that began meanwhile does not wait for this start, and the script needs its 720p screen
            if (runnerBusy()) throw IllegalStateException(RUN_BEGAN_MESSAGE)
            moveGameToDisplay(service)
            // Load screens and learned columns for the expected captured size (host downscales long edges to 1280px),
            // falling back to the unscaled display size; recognizeOneFrame also lazily reloads if actual frames differ.
            loadInitialScreensForDisplay(landscapeW, landscapeH)
            // Re-check watchers right before marking running, in case the runner started or the service dropped mid-start
            if (runnerBusy()) throw IllegalStateException(RUN_BEGAN_MESSAGE)
            if (servicePort.serviceState.value != PrivilegedServiceState.Connected) {
                throw IllegalStateException("권한 서비스 연결이 끊겨 에픽코치를 시작하지 못했습니다.")
            }
        } catch (e: CancellationException) {
            withContext(NonCancellable) { rollBack(service, displayWasOpen) }
            throw e
        } catch (e: Exception) {
            Timber.w(e, "EpicCoach start failed; rolling back to 720p")
            rollBack(service, displayWasOpen)
            _uiState.update {
                it.copy(
                    running = false,
                    activeResolution = null,
                    statusMessage = null,
                    errorMessage = e.message ?: "$START_FAILED_MESSAGE 720p로 복구했습니다.",
                    gameKeyboard = null,
                )
            }
            return
        }

        _uiState.update {
            it.copy(
                running = true,
                switchingDisplay = false,
                activeResolution = DisplayResolution(landscapeW, landscapeH),
                statusMessage = "실행 중 (${landscapeW}×${landscapeH}) — 게임에 터치는 보내지 않습니다",
                errorMessage = null,
                screenTemplates = screenGate.registered,
                onDraftScreen = true,
                screenMatchRatio = null,
                emptySlotsSeen = 0,
                cardsSeen = 0,
                faceArtsReady = false,
                gameKeyboard = keyboard,
            )
        }
        ensureCatalogLoaded()
        launchIconIndexing()
        launchFaceIndexing()
        launchCaptureLoop()
    }

    /**
     * Loads any saved screens and columns for the display's expected captured JPEG size (long edge capped at
     * [HOST_CAPTURE_MAX_EDGE]), falling back to the raw display size when none exist at the scaled size.
     */
    private suspend fun loadInitialScreensForDisplay(displayW: Int, displayH: Int) {
        val (capW, capH) = expectedCapturedSize(displayW, displayH)
        screenStoreMutex.withLock {
            var targetW = capW
            var targetH = capH
            var storedScreens = store.readScreenTemplates(capW, capH)
            var storedColumnsBytes = store.readRegisteredColumns(capW, capH)
            if (storedScreens == null && storedColumnsBytes == null && (capW != displayW || capH != displayH)) {
                val rawScreens = store.readScreenTemplates(displayW, displayH)
                val rawColumns = store.readRegisteredColumns(displayW, displayH)
                if (rawScreens != null || rawColumns != null) {
                    targetW = displayW
                    targetH = displayH
                    storedScreens = rawScreens
                    storedColumnsBytes = rawColumns
                }
            }
            val storedColumns = storedColumnsBytes?.let { PickCardReader.Columns.decode(it) } ?: PickCardReader.Columns.NONE
            synchronized(draftLock) {
                screenGate.replaceWith(storedScreens?.let { ScreenTemplateGate.decode(it) } ?: ScreenTemplateGate())
                registeredColumns = storedColumns
                registeredColumnsWidth = if (storedColumns.isEmpty) 0 else targetW
                registeredColumnsHeight = if (storedColumns.isEmpty) 0 else targetH
                loadedScreenWidth = targetW
                loadedScreenHeight = targetH
                resetReader()
            }
        }
    }

    /** Lazily reloads screens and columns when captured frames arrive at a different size than loaded at start. */
    private suspend fun ensureScreenStateLoaded(width: Int, height: Int) {
        screenStoreMutex.withLock {
            val alreadyLoaded = synchronized(draftLock) {
                !_uiState.value.running || (loadedScreenWidth == width && loadedScreenHeight == height)
            }
            if (alreadyLoaded) return@withLock
            val storedScreens = store.readScreenTemplates(width, height)
            val storedColumns = store.readRegisteredColumns(width, height)?.let { PickCardReader.Columns.decode(it) }
                ?: PickCardReader.Columns.NONE
            val count = synchronized(draftLock) {
                if (!_uiState.value.running || (loadedScreenWidth == width && loadedScreenHeight == height)) {
                    return@synchronized null
                }
                screenGate.replaceWith(storedScreens?.let { ScreenTemplateGate.decode(it) } ?: ScreenTemplateGate())
                registeredColumns = storedColumns
                registeredColumnsWidth = if (storedColumns.isEmpty) 0 else width
                registeredColumnsHeight = if (storedColumns.isEmpty) 0 else height
                loadedScreenWidth = width
                loadedScreenHeight = height
                resetReader()
                screenGate.registered
            } ?: return@withLock
            _uiState.update { if (it.running) it.copy(screenTemplates = count) else it }
        }
    }

    private suspend fun rollBack(service: RemoteService, displayWasOpen: Boolean) {
        try {
            restoreStandard(service, displayWasOpen)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // A rollback that fails means the privileged service was restarted: its next display is 720p by default
            Timber.w(e, "EpicCoach rollback to 720p failed")
        }
    }

    /**
     * Puts the virtual display back the way the scripts read it: [standardDisplay], open when it was open before
     * (with the setting off it is rebuilt, and a rebuild that fails leaves none), and with the game on it, because
     * a rebuild ends whatever was shown.
     */
    private suspend fun restoreStandard(service: RemoteService, displayWasOpen: Boolean) {
        // The scripts' display keeps its keyboard hidden (design §11), whatever the helper had asked for
        hideGameKeyboard(service)
        val standard = standardDisplay()
        if (!_uiState.value.settings.resizeWithoutRestart) {
            call(service, "stopVirtualDisplay") { it.stopVirtualDisplay() }
        }
        call(service, "setVirtualDisplayResolution") {
            it.setVirtualDisplayResolution(standard.width, standard.height, standard.dpi)
        }
        if (!displayWasOpen) return
        val displayId = call(service, "startVirtualDisplay", startDisplayTimeoutMs) { it.startVirtualDisplay() }
        if (displayId == DefaultDisplayConfig.DISPLAY_NONE) return
        try {
            moveGameToDisplay(service)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Timber.d(e, "EpicCoach: the game was not brought back onto the 720p display")
        }
    }

    /** Brings Epic Seven onto the virtual display when it is installed. Throws when the service call fails. */
    private suspend fun moveGameToDisplay(service: RemoteService) {
        val pkg = EPIC7_PACKAGES.firstOrNull { candidate -> call(service, "isPackageInstalled") { it.isPackageInstalled(candidate) } }
            ?: return
        val onDisplay = call(service, "isAppOnVirtualDisplay") { it.isAppOnVirtualDisplay(pkg) }
        if (!onDisplay) {
            call(service, "moveAppToVirtualDisplay") { it.moveAppToVirtualDisplay(pkg) }
        }
    }

    /** Whether the privileged process has a virtual display up right now. */
    private suspend fun displayAlive(service: RemoteService): Boolean =
        call(service, "getVirtualDisplayFlagTier") { it.virtualDisplayFlagTier } >= 0

    /**
     * Asks the virtual display for the game's keyboard ([on]) and tells whether it can come up now: false when it is
     * switched off, and also when the system would not allow it. Every change asks, so that a display rebuilt later
     * starts out the way the helper last asked: the host makes a display able to hold the top focus only when the
     * keyboard was asked for by then (design §11). Nothing here throws: a privileged service that will not have it
     * costs the keyboard, not what is going on.
     */
    private suspend fun setGameKeyboard(service: RemoteService, on: Boolean): Boolean? {
        val policy = if (on) IME_POLICY_FALLBACK_DISPLAY else IME_POLICY_HIDE
        val allowed = try {
            call(service, "setVirtualDisplayImePolicy") { it.setVirtualDisplayImePolicy(policy) }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // A privileged process from before this call existed answers with an error
            Timber.w(e, "EpicCoach: the game's keyboard could not be ${if (on) "asked for" else "hidden"}")
            false
        }
        if (on && !allowed) Timber.w("EpicCoach: the system will not show the keyboard for the game's input fields")
        return if (on) allowed else null
    }

    /** Hidden again for the scripts (design §11). Nothing here throws: stopping has to go on. */
    private suspend fun hideGameKeyboard(service: RemoteService) {
        setGameKeyboard(service, on = false)
    }

    /**
     * The keyboard setting changed while running: asked for in its turn among the display changes, with the setting as
     * it stands by then, and by a helper that still runs.
     */
    private fun applyGameKeyboardSoon() {
        appScope.launch(ioDispatcher) {
            displayLock.withLock {
                val state = _uiState.value
                if (!state.running) return@withLock
                val service = servicePort.serviceOrNull() ?: return@withLock
                val keyboard = setGameKeyboard(service, state.settings.gameKeyboard)
                _uiState.update { if (it.running) it.copy(gameKeyboard = keyboard) else it }
            }
        }
    }

    /**
     * Ends the session without asking anything of the privileged service: for when the display is already gone, or no
     * longer ours to change. [statusMessage] replaces the current one; null keeps it. Waits for any in-flight capture
     * tick to finish before clearing [frameBuffers] so pooled bitmaps/arrays are never accessed concurrently.
     */
    private suspend fun endSession(statusMessage: String?, pendingCapture: Job? = null) {
        val job = pendingCapture ?: captureJob
        captureJob = null
        withContext(NonCancellable) { job?.cancelAndJoin() }
        // The session's face indexing ends with it, any pass it is in the middle of too (design §17)
        faceIndexJob?.cancel()
        frameBuffers.clear()
        synchronized(draftLock) {
            // A registration still capturing its frame is not to register a screen on a helper that has stopped
            registrationGeneration++
            loadedScreenWidth = 0
            loadedScreenHeight = 0
            registeredColumns = PickCardReader.Columns.NONE
            registeredColumnsWidth = 0
            registeredColumnsHeight = 0
            facesReady = false
            resetReader()
        }
        synchronized(recommendLock) {
            lastRequestedRecommendKey = null
            lastRequestedWinProbKey = null
        }
        _uiState.update {
            it.copy(
                running = false,
                switchingDisplay = false,
                activeResolution = null,
                onDraftScreen = true,
                screenMatchRatio = null,
                emptySlotsSeen = 0,
                cardsSeen = 0,
                gameKeyboard = null,
                statusMessage = statusMessage ?: it.statusMessage,
                // No pass is going on any more: the page's word on the cards is not to say one is
                faceArtsReady = true,
            )
        }
        // The draft stays on the page, and with it what the helper filled by itself and what of that was a guess
        // ([EpicCoachUiState.autoFilledSlots], [EpicCoachUiState.guessedSlots], the picker's candidates): shown as such,
        // and handed to the matcher again once the helper runs — a guess made against part of the index is one still
        // ([unsettledGuesses]). A new match forgets them with the draft, a manual choice its own slot
        synchronized(draftLock) { evaluationAsked = false }
    }

    private fun stepAside(statusMessage: String) {
        appScope.launch(ioDispatcher) {
            displayLock.withLock { endSession(statusMessage) }
        }
    }

    /** The virtual display lives in the privileged process: once that is gone, none of this helper's display is left. */
    private fun watchPrivilegedService() {
        appScope.launch {
            servicePort.serviceState.collect { state ->
                if (state != PrivilegedServiceState.Connected && _uiState.value.running) {
                    stepAside("권한 서비스 연결이 끊겨 에픽코치가 중지되었습니다. 다시 시작해 주세요 (가상 화면은 720p로 다시 열립니다).")
                }
            }
        }
    }

    /**
     * A script run sets the display to 720p itself before it starts; when one begins while the helper is on, the
     * helper only stops. The display is the runner's from then on.
     */
    private fun watchRunner() {
        val runner = runnerState ?: return
        appScope.launch {
            runner.map { it.phase.isBusy }.distinctUntilChanged().collect { busy ->
                if (busy && _uiState.value.running) {
                    stepAside("자동화 스크립트가 시작되어 에픽코치를 멈췄습니다 (가상 화면은 스크립트용 720p).")
                }
            }
        }
    }

    private fun launchCaptureLoop() {
        captureJob?.cancel()
        captureJob = appScope.launch(ioDispatcher) {
            while (isActive && _uiState.value.running) {
                if (_uiState.value.settings.autoRecognizeEnabled) {
                    try {
                        recognizeOneFrame()
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: Exception) {
                        // No frame this tick: the display may be switching or the service restarting. The next tick looks again.
                        Timber.d(e, "EpicCoach capture tick skipped")
                    }
                }
                // While the picks may still be moving every interval is read; then every third, and off the draft
                // screen every fourth, where a capture could only find the draft again
                delay(captureIntervalMs * (if (_uiState.value.settings.autoRecognizeEnabled) nextCaptureFactor else awayCaptureFactor))
            }
        }
    }

    private suspend fun recognizeOneFrame() {
        // No frame this time: the next interval is the shortest, for the frame may come back with the picks moved
        nextCaptureFactor = 1
        val service = servicePort.serviceOrNull() ?: return
        val jpeg = call(service, "captureFrameJpeg") { it.captureFrameJpeg(CAPTURE_JPEG_QUALITY) } ?: return
        val frame = pooledFrameDecoder(jpeg, frameBuffers) ?: return

        val sizeMatchesLoaded = synchronized(draftLock) {
            loadedScreenWidth == frame.width && loadedScreenHeight == frame.height
        }
        if (!sizeMatchesLoaded) ensureScreenStateLoaded(frame.width, frame.height)

        val (known, colGen) = synchronized(draftLock) {
            // Columns are pixels of one frame size; those found on another size are of no use here
            val cols = if (columnsFrameWidth == frame.width && columnsFrameHeight == frame.height) {
                knownColumns
            } else {
                PickCardReader.Columns.NONE
            }
            cols to columnsGeneration
        }
        val reading = cardReader.read(frame.pixels, frame.width, frame.height, known)

        // The draft screen is known by its own make: empty slots where the draft has them (two at least: a dark
        // background elsewhere can look like one) — and, once both columns are known, by its rows being solid blocks
        // with the black gaps between them, which is what is left to go by when the last slots are taken. A registered
        // screen also marks the frame as the draft when its columns are momentarily obscured, without blocking later
        // phases whose hero art and scrolled hero list no longer resemble the registered snapshot.
        val verdict = screenGate.evaluate(frame.pixels, frame.width, frame.height)
        val byShape = reading.slotsSeen >= MIN_SLOTS_SEEN || (reading.bothColumns && reading.blocks >= MIN_BLOCKS)
        val onDraft = verdict is ScreenVerdict.DraftScreen || byShape
        if (!onDraft) synchronized(draftLock) { clearStreaks() }
        // The match share is rounded to whole percent (two decimals): a StateFlow emits nothing for a state equal
        // to the last, and with the share to four decimals no two frames of one screen were equal, so every frame
        // drew the interface again
        val matchRatio = ((verdict as? ScreenVerdict.DraftScreen)?.ratio ?: (verdict as? ScreenVerdict.OtherScreen)?.ratio)
            ?.let { Math.round(it * 100) / 100f }
        _uiState.update {
            if (!it.running) {
                it
            } else {
                it.copy(onDraftScreen = onDraft, screenMatchRatio = matchRatio, emptySlotsSeen = reading.slotsSeen, cardsSeen = reading.cardsSeen)
            }
        }
        if (!onDraft) {
            // The vote on whose first pick it is starts over, and what was put off until it was made is asked for
            val owed = synchronized(draftLock) {
                clearStreaks()
                firstPickVote = null
                firstPickFrames = 0
                countFrames(onDraft, moved = false)
                // Coming back to the draft is a change of screen, and every row is read anew from then
                lastFilled.fill(false)
                lastEmpty.fill(false)
                // What was put off for the face arts is a draft frame's to ask, whenever the arts come in: a draft
                // the game has left for good is not worth one of the site's questions
                if (owedForArts) false else evaluationOwed.also { evaluationOwed = false }
            }
            nextCaptureFactor = cadenceFor(onDraft)
            if (owed && _uiState.value.running) triggerRemoteEvaluation(_uiState.value.draftState)
            return
        }

        var owedNow = false
        val after = synchronized(draftLock) {
            if (!_uiState.value.running) return@synchronized null
            val before = _uiState.value.draftState
            var next = applyReading(reading, before)
            // Whose first pick it is, while the user has not set that: the picks themselves say, once they can
            if (!next.firstPickLocked) next = inferFirstPick(next, reading)
            var moved = next != before
            // A card where the frame before showed none, or a slot where it showed a card, is a pick coming even before
            // it is noted on the second frame: that frame is one interval later, not three
            for (k in PICK_KINDS.indices) {
                for (row in 0 until PICK_ROWS) {
                    val i = k * PICK_ROWS + row
                    val filled = reading.filled(PICK_KINDS[k], row)
                    val empty = reading.empty(PICK_KINDS[k], row)
                    if (filled != lastFilled[i] || empty != lastEmpty[i]) moved = true
                    lastFilled[i] = filled
                    lastEmpty[i] = empty
                }
            }
            // Kept only from the draft screen, and only if no clear/register/newMatch changed columns mid-frame
            if (colGen == columnsGeneration) {
                val columns = reading.columns(known)
                // A column found for the first time moves the picks as far as the cadence goes: it is what lets them be read
                moved = moved || columns != known
                knownColumns = columns
                columnsFrameWidth = frame.width
                columnsFrameHeight = frame.height
                // By these columns the cards taken on this frame, and those still without a hero, go to the matcher
                queueCards(frame, before, next, knownColumns)
            }
            countFrames(onDraft, moved)
            forgetSuggestions(next)
            // An evaluation put off — until the frames had made sure whose first pick it is, or until the face arts
            // were in: asked for now that they have
            if (evaluationOwed && !firstPickPending(next)) {
                evaluationOwed = false
                owedForArts = false
                owedNow = true
            }
            if (next == before) {
                null
            } else {
                _uiState.update { if (it.running && it.draftState == before) it.copy(draftState = next) else it }
                // Only what the state now holds is worth asking about: a manual edit may have landed in between
                if (_uiState.value.draftState == next) next else null
            }
        }
        nextCaptureFactor = cadenceFor(onDraft)
        if (after != null) {
            askForFrame(after)
        } else if (owedNow && _uiState.value.running) {
            askForFrame(_uiState.value.draftState)
        }
    }

    /**
     * Asks the site for [state], as a frame of the draft left it — unless the face arts are still coming in: the cards
     * on the page are guesses against part of the index by then, and the draft is still going to change. The question
     * is put off ([evaluationOwed]), and the first frame of the draft after the arts are in asks for the draft as it
     * stands then.
     * What the user enters by hand is asked for all the same, arts or no arts yet ([setSlotManually]).
     */
    private fun askForFrame(state: DraftState) {
        if (!_uiState.value.faceArtsReady) {
            holdEvaluationForArts()
            return
        }
        if (_uiState.value.running) triggerRemoteEvaluation(state)
    }

    /** Whether a pass of the face arts is going on: the cards on the page are guesses against part of the index then. */
    private fun artsComingIn(): Boolean = _uiState.value.running && !_uiState.value.faceArtsReady

    /** The question at hand waits for the face arts; a frame of the draft asks for it once they are in. */
    private fun holdEvaluationForArts() {
        synchronized(draftLock) {
            evaluationOwed = true
            owedForArts = true
        }
    }

    /**
     * Under [draftLock]. The quickest cadence is kept for [AWAKE_TICKS] frames after the screen became the draft or
     * the picks moved; a frame on the draft screen that shows the same picks uses one of them up.
     */
    private fun countFrames(onDraft: Boolean, moved: Boolean) {
        if (moved || onDraft != wasOnDraft) {
            awakeTicks = AWAKE_TICKS
        } else if (awakeTicks > 0) {
            awakeTicks--
        }
        wasOnDraft = onDraft
    }

    /** Capture intervals until the next frame: the fewest while the picks may still be moving, then [idleCaptureFactor]; [awayCaptureFactor] off the draft. */
    private fun cadenceFor(onDraft: Boolean): Int = synchronized(draftLock) {
        if (!onDraft) awayCaptureFactor else if (awakeTicks > 0) 1 else idleCaptureFactor
    }

    /** Under [draftLock]: the frames point to another first pick than the one gone by, and are not sure of it yet. */
    private fun firstPickPending(state: DraftState): Boolean =
        !state.firstPickLocked && firstPickVote != null && firstPickVote != state.myFirstPick

    /**
     * Notes what [reading] shows of the pick rows: a row that has held a card for [CARD_FRAMES] and whose hero is
     * not entered becomes an unknown pick; one that has shown an empty slot for [EMPTY_FRAMES] is no longer taken.
     * A slot with a hero in it is never emptied by what the screen shows.
     */
    private fun applyReading(reading: PickCardReader.Reading, before: DraftState): DraftState {
        var after = before
        for (k in PICK_KINDS.indices) {
            val kind = PICK_KINDS[k]
            for (row in 0 until PICK_ROWS) {
                val i = k * PICK_ROWS + row
                val ref = SlotRef(kind, row)
                cardStreaks[i] = if (reading.filled(kind, row)) cardStreaks[i] + 1 else 0
                emptyStreaks[i] = if (reading.empty(kind, row)) emptyStreaks[i] + 1 else 0
                // A slot the user emptied by hand is locked: "this row is no pick". The screen does not fill it again
                // until they hand it back with auto restore, however the card on it flickers
                val handedBack = ref !in after.lockedSlots
                if (handedBack && cardStreaks[i] >= CARD_FRAMES && after.slotValue(ref) == null) {
                    after = after.withUnknownPick(ref, true)
                }
                if (emptyStreaks[i] >= EMPTY_FRAMES && ref in after.unknownPicks) {
                    after = after.withUnknownPick(ref, false)
                }
            }
        }
        return after
    }

    /** Under [draftLock]: resets auto-detected columns back to any registered ones and clears streaks in progress. */
    private fun resetReader() {
        knownColumns = registeredColumns
        columnsFrameWidth = registeredColumnsWidth
        columnsFrameHeight = registeredColumnsHeight
        columnsGeneration++
        // Cards cut before this moment belong to rows read by other columns, or to another match
        cardsGeneration++
        cardQueue.clear()
        cardAttempts.fill(0)
        cardRetryIn.fill(0)
        firstPickVote = null
        firstPickFrames = 0
        // The first frames of a session are read as quickly as any: the draft may be on the screen already
        awakeTicks = AWAKE_TICKS
        wasOnDraft = true
        lastFilled.fill(false)
        lastEmpty.fill(false)
        clearStreaks()
    }

    /**
     * Under [draftLock]. Whose first pick it is, when the user has not set it ([DraftState.firstPickLocked]): the picks
     * tell it after an odd number of them ([DraftState.inferredFirstPick]). The answer is taken once it holds for
     * [FIRST_PICK_FRAMES] frames in a row, each with both columns read and every unnamed pick still showing its
     * card, so that a card seen on one frame does not set it, and a side left unread says nothing (design §10.5).
     * What the user chose ([setFirstPick]) is never touched.
     */
    private fun inferFirstPick(state: DraftState, reading: PickCardReader.Reading): DraftState {
        // Only what a frame that read both columns holds: a side that was not read has picks that are not on the page,
        // and the other side's count alone would tell whose first pick it is from a draft that is not this one
        val tell = if (reading.bothColumns && state.unknownPicks.all { reading.filled(it.kind, it.index) }) state.inferredFirstPick() else null
        if (tell == null) {
            firstPickVote = null
            firstPickFrames = 0
        } else if (tell != firstPickVote) {
            firstPickVote = tell
            firstPickFrames = 1
        } else {
            firstPickFrames++
        }
        if (tell == null || firstPickFrames < FIRST_PICK_FRAMES || tell == state.myFirstPick) return state
        return state.copy(myFirstPick = tell)
    }

    /**
     * Under [draftLock]. Hands the matcher the face of every card that is noted as taken and whose hero is not entered
     * ([DraftState.unknownPicks]): a card noted on this frame at once, and a card still without a hero again after
     * [CARD_RETRY_FRAMES] frames, up to [CARD_ATTEMPTS] times in all — a later frame may show it clearer. A row that
     * is no longer an unnamed pick starts over when it becomes one again. A slot filled with a guess goes to the
     * matcher again the same way, for a frame that is sure of its hero to settle it ([applyCardMatch]). Only a frame
     * that ends two in a row showing the card hands it over, as the first one does: a card that flickered out or is
     * still coming in is matched on no frame, whatever the one before showed. From the first wave of face arts on a
     * card is matched with what of the index there is (design §16); while the arts are still coming in, what it is
     * filled with is a guess, marked as such ([CardRequest.settling]).
     */
    private fun queueCards(frame: DecodedFrame, before: DraftState, after: DraftState, columns: PickCardReader.Columns) {
        if (!facesReady || cardFaces.indexedCount() == 0) return
        val height = frame.height.toFloat()
        val guessed = _uiState.value.guessedSlots
        val settling = !_uiState.value.faceArtsReady
        for (k in PICK_KINDS.indices) {
            val kind = PICK_KINDS[k]
            val ally = kind == DraftSlotKind.ALLY_PICK
            val outerEdge = (if (ally) columns.ally else columns.enemy)?.edge(ally) ?: continue
            for (row in 0 until PICK_ROWS) {
                val i = k * PICK_ROWS + row
                val ref = SlotRef(kind, row)
                if (ref !in after.unknownPicks && ref !in guessed) {
                    cardAttempts[i] = 0
                    cardRetryIn[i] = 0
                    continue
                }
                if (ref !in before.unknownPicks && ref !in guessed) {
                    cardAttempts[i] = 0
                    cardRetryIn[i] = 0
                }
                if (cardRetryIn[i] > 0) {
                    cardRetryIn[i]--
                    continue
                }
                if (cardAttempts[i] >= CARD_ATTEMPTS) continue
                // Only a frame that ends two in a row showing the card hands it over, as the first one does: a card that
                // flickered out or is still coming in is matched on no frame, whatever the one before showed
                if (cardStreaks[i] < CARD_FRAMES) continue
                // A filled card's outer edge is its slot's and its height the row's; its top is read off the frame,
                // for the layout's rows are only within a few pixels of the cards (design §10)
                val rowTop = (layoutConfig.firstRowTop + row * layoutConfig.rowPitch) * height
                val cardHeight = layoutConfig.rowHeight * height
                val top = CardFaceZone.cardTop(
                    frame.pixels,
                    frame.width,
                    frame.height,
                    ally,
                    outerEdge,
                    rowTop,
                    cardHeight,
                    (layoutConfig.rowPitch - layoutConfig.rowHeight) * height,
                ) ?: rowTop
                val zone = CardFaceZone.cut(frame.pixels, frame.width, frame.height, ally, outerEdge, top, cardHeight) ?: continue
                cardAttempts[i]++
                cardRetryIn[i] = CARD_RETRY_FRAMES
                cardQueue.addLast(CardRequest(cardsGeneration, ref, zone, settling))
            }
        }
        launchCardMatching()
    }

    /**
     * Under [draftLock]: starts the one coroutine that works the queued cards off, unless it is already running. The
     * cards queued with one frame change their slots one after another, and the site is asked for what they made of
     * the draft once they all have ([evaluationAsked]).
     */
    private fun launchCardMatching() {
        if (cardMatchJob?.isActive == true) return
        // Whether the site is to be asked for the draft as the cards of the frame leave it: taken with the last card
        var ask = false
        cardMatchJob = appScope.launch(cardMatchDispatcher) {
            while (true) {
                // The next card — or, with the last one, the job given up and the flag for the site taken — all under one
                // lock: a card queued while this coroutine is on its way out finds no job and gets a new one, instead of
                // waiting for the next frame, and the flag is left to no second worker started in between
                val request = synchronized(draftLock) {
                    val next = cardQueue.removeFirstOrNull()
                    if (next == null) {
                        cardMatchJob = null
                        ask = evaluationAsked
                        evaluationAsked = false
                    }
                    next
                } ?: break
                val excluded = synchronized(draftLock) { enteredHeroes(_uiState.value.draftState, request.ref) }
                val match = try {
                    cardFaces.match(request.zone, excluded)
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    // One card the matcher could not work leaves the others to it: the user enters this one
                    Timber.w(e, "EpicCoach: a card could not be matched")
                    null
                }
                applyCardMatch(request, match)
            }
            // The cards cut from a frame are all in: the site is asked for the draft as it stands now, once
            if (ask && _uiState.value.running) {
                triggerRemoteEvaluation(_uiState.value.draftState)
            }
        }
    }

    /**
     * Notes what the matcher made of a card cut under [CardRequest.generation], and fills the slot with the hero its
     * picture fits best, unlocked for the user to change. A match sure of its hero owns the slot. One that is not
     * fills it all the same, as a guess: marked as such, with its best candidates kept for the picker to offer first
     * — a pick left without a name would keep the site from being asked at all (design §15). A hero the catalog does
     * not have is passed over for the next candidate; with none, the slot is left to the user. A match made while the
     * arts were still coming in is a guess too, sure or not: the index it was told against was not whole yet, and
     * the next look gives the slot the best there is by then, sure or not, until the arts are in (design §16). Any
     * other guess is looked at again on later frames and changed by a sure match alone. The site is not asked for a
     * fill made while the arts were still coming in: it is asked for the draft as it stands once they are in — and
     * asked once the cards cut from one frame are all matched ([launchCardMatching]), not once per slot. A match of a
     * card cut before the draft moved on — another match, the slot filled or emptied by hand, the helper stopped —
     * writes nothing.
     */
    private fun applyCardMatch(request: CardRequest, match: CardFaceMatch?) {
        synchronized(draftLock) {
            if (request.generation != cardsGeneration || !_uiState.value.running) return@synchronized null
            val current = _uiState.value
            val before = current.draftState
            val guessed = request.ref in current.guessedSlots
            // A guess is still matched; a slot that is neither a guess nor an unnamed pick is not this card's any more
            if (!guessed && request.ref !in before.unknownPicks) return@synchronized null
            val heroes = current.heroByCode
            val known: (String) -> String? = { code -> code.lowercase().takeIf { it in heroes } }
            val found = match
            val sure = if (found != null && found.confident && !request.settling) known(found.code) else null
            // A match that is not sure of its hero, or sure of one the catalog does not have: the best of the rest
            val best = sure
                ?: sequenceOf(found?.code, *found?.candidates?.map { it.first }?.toTypedArray().orEmpty())
                    .filterNotNull()
                    .mapNotNull(known)
                    .firstOrNull()
            // What is entered: a sure hero; for a card not entered yet the best guess; for a guess made against part
            // of the index the best there is now
            val code = sure ?: if (guessed && request.ref !in unsettledGuesses) null else best
            if (code != null) {
                val updated = before.withSlot(request.ref, code, lock = false)
                val offered = match?.candidates?.map { it.first.lowercase() }?.filter { it in heroes }.orEmpty()
                _uiState.update {
                    if (it.running && it.draftState == before) {
                        it.copy(
                            draftState = updated,
                            cardSuggestions = if (sure != null || offered.isEmpty()) it.cardSuggestions - request.ref else it.cardSuggestions + (request.ref to offered),
                            autoFilledSlots = it.autoFilledSlots + request.ref,
                            guessedSlots = if (sure != null) it.guessedSlots - request.ref else it.guessedSlots + request.ref,
                        )
                    } else {
                        it
                    }
                }
                // Only what the state now holds is worth asking about: a manual edit may have landed in between
                if (_uiState.value.draftState == updated) {
                    // A guess made while the arts were still coming in is against part of the index: the next look updates it
                    if (sure != null || !request.settling) unsettledGuesses -= request.ref else unsettledGuesses += request.ref
                    updated
                } else {
                    null
                }
            } else {
                // Nothing the catalog has goes in: the candidates are the user's to choose from, if there are any
                val offered = match?.candidates?.map { it.first.lowercase() }?.filter { it in heroes }.orEmpty()
                _uiState.update {
                    if (!guessed && it.draftState == before) {
                        it.copy(cardSuggestions = if (offered.isEmpty()) it.cardSuggestions - request.ref else it.cardSuggestions + (request.ref to offered))
                    } else {
                        it
                    }
                }
                null
            }
        } ?: return
        // Not while the arts are still coming in: the fill is made against part of the index, and once they are in
        // the card is looked at again and the draft as it stands then is asked for
        if (request.settling) return
        synchronized(draftLock) { evaluationAsked = true }
    }

    /** Under [draftLock]: the suggestions of pick slots that hold neither an unnamed card nor a guess are dropped. */
    private fun forgetSuggestions(state: DraftState) {
        val current = _uiState.value
        val stale = current.cardSuggestions.keys.filterNot { it in state.unknownPicks || it in current.guessedSlots }
        if (stale.isEmpty()) return
        _uiState.update { it.copy(cardSuggestions = it.cardSuggestions - stale.toSet()) }
    }

    /**
     * The heroes entered anywhere in the draft but in the pick slot [slot] itself: a card is never matched against
     * them, the game shows none twice. What its own slot holds is left among the candidates — a card looked at again
     * for a guess is to be confirmed or bettered with every hero to choose from, not made to give way to the second
     * best for want of its own (design §16).
     */
    private fun enteredHeroes(state: DraftState, slot: SlotRef): Set<String> = buildSet {
        for (code in state.allyPrebans + state.enemyPrebans) {
            code?.takeIf { it.isNotBlank() }?.let { add(it.lowercase()) }
        }
        for (kind in PICK_KINDS) {
            val picks = if (kind == DraftSlotKind.ALLY_PICK) state.allyPicks else state.enemyPicks
            for (i in picks.indices) {
                if (SlotRef(kind, i) == slot) continue
                picks[i]?.takeIf { it.isNotBlank() }?.let { add(it.lowercase()) }
            }
        }
        for (code in listOfNotNull(state.allyFinalBan, state.enemyFinalBan)) {
            if (code.isNotBlank()) add(code.lowercase())
        }
    }

    private fun clearStreaks() {
        cardStreaks.fill(0)
        emptyStreaks.fill(0)
    }

    fun newMatch() {
        synchronized(draftLock) {
            resetReader()
            synchronized(recommendLock) {
                // An answer still on its way belongs to the match that just ended
                evaluationGeneration.incrementAndGet()
                recommendJob?.cancel()
                recommendJob = null
                lastRequestedRecommendKey = null
                lastRequestedWinProbKey = null
            }
            _uiState.update {
                it.copy(
                    draftState = DraftState(
                        myFirstPick = it.draftState.myFirstPick,
                        // Another draft has another first pick to be found from its picks: the last answer is only the
                        // one to go by until then, not a lock
                        firstPickLocked = false,
                    ),
                    recommendations = emptyList(),
                    winProbability = null,
                    loadingRecommend = false,
                    cardSuggestions = emptyMap(),
                    autoFilledSlots = emptySet(),
                    guessedSlots = emptySet(),
                    errorMessage = null,
                )
            }
            unsettledGuesses.clear()
            // What was put off, and the ask a match still in hand would make, was the last draft's question
            evaluationAsked = false
            evaluationOwed = false
            owedForArts = false
        }
    }

    fun setFirstPick(firstPick: Boolean) {
        val next = synchronized(draftLock) {
            val updated = _uiState.value.draftState.copy(myFirstPick = firstPick, firstPickLocked = true)
            _uiState.update { it.copy(draftState = updated) }
            updated
        }
        triggerRemoteEvaluation(next)
    }

    fun setSlotManually(ref: SlotRef, heroCode: String?) {
        val next = synchronized(draftLock) {
            val updated = _uiState.value.draftState.withSlot(ref, heroCode, lock = true)
            val clearWinProb = !updated.isWinProbabilityReady()
            _uiState.update {
                it.copy(
                    draftState = updated,
                    winProbability = if (clearWinProb) null else it.winProbability,
                    cardSuggestions = it.cardSuggestions - ref,
                    autoFilledSlots = it.autoFilledSlots - ref,
                    guessedSlots = it.guessedSlots - ref,
                    errorMessage = null,
                )
            }
            unsettledGuesses -= ref
            updated
        }
        triggerRemoteEvaluation(next)
    }

    /** Hands a slot back to the screen ("자동 복귀"): the rows are counted again from now, so a card has to show twice. */
    fun clearSlotLock(ref: SlotRef) {
        synchronized(draftLock) {
            _uiState.update { it.copy(draftState = it.draftState.unlockSlot(ref)) }
            // Start the row's count over: frames seen while the slot was locked do not make a pick the moment it is handed back
            for (k in PICK_KINDS.indices) {
                if (PICK_KINDS[k] == ref.kind && ref.index in 0 until PICK_ROWS) {
                    cardStreaks[k * PICK_ROWS + ref.index] = 0
                    emptyStreaks[k * PICK_ROWS + ref.index] = 0
                }
            }
        }
    }

    fun requestRecommendationNow() {
        val state = _uiState.value.draftState
        if (state.unknownPicks.isNotEmpty()) {
            _uiState.update { it.copy(statusMessage = "미입력 픽 칸을 먼저 탭해 영웅을 선택해 주세요.") }
            return
        }
        // One answer at a time: a second tap while the first is waited for would spend another of the day's questions
        // on the same draft
        if (_uiState.value.loadingRecommend) return
        // The cards on the page are guesses against part of the index while the arts come in: asked for as they stand
        // once they are in, like any other question put off for them
        if (artsComingIn()) {
            holdEvaluationForArts()
            // The question put off is a draft frame's to ask: on another screen none may come for it
            _uiState.update { it.copy(statusMessage = "카드 그림을 받는 중입니다 — 다 받은 뒤 추천을 묻습니다. 드래프트 화면이 아니면 다시 눌러 주세요") }
            return
        }
        synchronized(recommendLock) {
            lastRequestedRecommendKey = null
            lastRequestedWinProbKey = null
        }
        triggerRemoteEvaluation(state)
    }

    fun clearError() {
        _uiState.update { it.copy(errorMessage = null) }
    }

    /**
     * Keeps what the virtual display shows right now as a draft screen. From then on a frame moves the slots only
     * when it is that screen (or another registered one); the registration is kept for the next time.
     */
    fun registerDraftScreen() {
        appScope.launch(ioDispatcher) {
            if (!_uiState.value.running) {
                _uiState.update { it.copy(errorMessage = NOT_RUNNING_MESSAGE) }
                return@launch
            }
            // Capturing takes a moment, in which the helper may be stopped or the screens cleared: what is found is
            // then not registered
            val generation = synchronized(draftLock) { registrationGeneration }
            val frame = try {
                val service = servicePort.serviceOrNull()
                    ?: throw IllegalStateException(REGISTER_FAILED_MESSAGE)
                val jpeg = call(service, "captureFrameJpeg") { it.captureFrameJpeg(CAPTURE_JPEG_QUALITY) }
                    ?: throw IllegalStateException(REGISTER_FAILED_MESSAGE)
                jpeg.let(frameDecoder) ?: throw IllegalStateException(REGISTER_FAILED_MESSAGE)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Timber.w(e, "EpicCoach: the draft screen could not be captured to register it")
                _uiState.update { it.copy(errorMessage = REGISTER_FAILED_MESSAGE) }
                return@launch
            }
            // The one moment the user says that this is the draft screen: the columns are looked for wherever they are
            // on it, for a screen whose shape the layout's guess at them does not fit, and kept across matches/restarts
            val found = cardReader.locateColumns(frame.pixels, frame.width, frame.height)
            // One serialized commit across memory, disk, and UI: a stop or clear that lands during the capture or
            // before disk persistence cannot be written over by this registration
            screenStoreMutex.withLock {
                val committed = synchronized(draftLock) {
                    if (!_uiState.value.running || generation != registrationGeneration) return@synchronized null
                    registrationGeneration++
                    val count = screenGate.register(frame.pixels, frame.width, frame.height)
                    loadedScreenWidth = frame.width
                    loadedScreenHeight = frame.height
                    if (registeredColumnsWidth != frame.width || registeredColumnsHeight != frame.height) {
                        registeredColumns = PickCardReader.Columns.NONE
                        registeredColumnsWidth = frame.width
                        registeredColumnsHeight = frame.height
                    }
                    registeredColumns = PickCardReader.Columns(
                        ally = found.ally ?: registeredColumns.ally,
                        enemy = found.enemy ?: registeredColumns.enemy,
                    )
                    if (columnsFrameWidth != frame.width || columnsFrameHeight != frame.height) {
                        knownColumns = PickCardReader.Columns.NONE
                        columnsFrameWidth = frame.width
                        columnsFrameHeight = frame.height
                    }
                    knownColumns = PickCardReader.Columns(
                        ally = found.ally ?: knownColumns.ally,
                        enemy = found.enemy ?: knownColumns.enemy,
                    )
                    columnsGeneration++
                    CommittedRegistration(count, registrationGeneration, screenGate.encode(), registeredColumns)
                } ?: return@withLock
                store.writeScreenTemplates(frame.width, frame.height, committed.templates)
                if (!committed.columns.isEmpty) {
                    store.writeRegisteredColumns(frame.width, frame.height, committed.columns.encode())
                }
                val stillCurrent = synchronized(draftLock) {
                    _uiState.value.running && committed.generation == registrationGeneration
                }
                if (!stillCurrent) return@withLock
                val placed = listOfNotNull(committed.columns.ally, committed.columns.enemy).size
                _uiState.update {
                    it.copy(
                        screenTemplates = committed.count,
                        onDraftScreen = true,
                        errorMessage = null,
                        statusMessage = when (placed) {
                            2 -> "드래프트 화면을 등록했습니다 (${committed.count}개). 픽 열 자리도 찾았습니다. 다음 판과 재시작 뒤에도 기억합니다."
                            1 -> "드래프트 화면을 등록했습니다 (${committed.count}개). 픽 열 한 곳만 찾았습니다 — 다른 쪽 빈 칸이 둘 이상 보일 때 " +
                                "카메라 단추를 한 번 더 눌러 주세요."
                            else -> "드래프트 화면을 등록했습니다 (${committed.count}개). 픽 열 자리는 찾지 못했습니다 — 빈 칸이 둘 이상 보이는 " +
                                "드래프트 화면에서 카메라 단추를 한 번 더 눌러 주세요."
                        },
                    )
                }
            }
        }
    }

    /** Forgets the registered draft screens and learned column positions. */
    fun clearDraftScreens() {
        val clearedGeneration = synchronized(draftLock) {
            // A registration that is capturing right now writes nothing once it is done
            registrationGeneration++
            screenGate.clear()
            registeredColumns = PickCardReader.Columns.NONE
            registeredColumnsWidth = 0
            registeredColumnsHeight = 0
            resetReader()
            registrationGeneration
        }
        _uiState.update {
            it.copy(
                screenTemplates = 0,
                onDraftScreen = true,
                screenMatchRatio = null,
                statusMessage = "등록한 드래프트 화면과 픽 열 자리를 지웠습니다 (빈 슬롯이 둘 이상 보이거나 열이 잡힌 드래프트 화면만 읽습니다).",
            )
        }
        appScope.launch(ioDispatcher) {
            screenStoreMutex.withLock {
                // Only delete from disk if no newer registration happened after this clear
                val stillCleared = synchronized(draftLock) { clearedGeneration == registrationGeneration }
                if (stillCleared) store.deleteScreenTemplates()
            }
        }
    }

    /** The site's stored token is gone: the app's logout no longer owes the site anything. */
    fun markWebViewTokenCleared() {
        if (!_uiState.value.settings.clearSiteTokenOnOpen) return
        settingsTouched = true
        var saved = _uiState.value.settings
        _uiState.update {
            val updated = it.settings.copy(clearSiteTokenOnOpen = false)
            saved = updated
            it.copy(settings = updated)
        }
        persistSettings(saved)
    }

    fun loginWithEmail(email: String, password: String) {
        if (email.isBlank() || password.isBlank()) {
            _uiState.update { it.copy(errorMessage = "이메일과 비밀번호를 모두 입력해 주세요.") }
            return
        }
        // Guard against rapid double-taps synchronously before launching the coroutine
        val prior = _uiState.getAndUpdate { if (it.loggingIn) it else it.copy(loggingIn = true, errorMessage = null) }
        if (prior.loggingIn) return
        appScope.launch(ioDispatcher) {
            try {
                when (val res = apiClient.loginWithEmail(email, password)) {
                    is ApiResult.Success -> {
                        val token = res.data.sessionToken.trim()
                        if (token.isEmpty()) {
                            _uiState.update { it.copy(errorMessage = "서버에서 세션 토큰을 받지 못했습니다.") }
                            return@launch
                        }
                        val label = res.data.user?.email?.ifBlank { res.data.user.name }.orEmpty().ifBlank { email.trim() }
                        tokenEpoch.incrementAndGet()
                        settingsTouched = true
                        rejectedToken = null
                        var saved = _uiState.value.settings
                        _uiState.update {
                            val updated = it.settings.copy(sessionToken = token, userLabel = label)
                            saved = updated
                            it.copy(settings = updated, authExpired = false, statusMessage = "로그인 완료 ($label)")
                        }
                        persistSettings(saved)
                        refreshCatalog(forceIcons = false)
                    }

                    is ApiResult.AuthExpired -> _uiState.update { it.copy(errorMessage = "이메일 또는 비밀번호를 확인해 주세요.") }
                    is ApiResult.RateLimited -> _uiState.update { it.copy(errorMessage = res.message) }
                    is ApiResult.Failure -> _uiState.update { it.copy(errorMessage = res.message) }
                }
            } finally {
                _uiState.update { it.copy(loggingIn = false) }
            }
        }
    }

    /** Takes over the token the official site's page handed to us, after checking it with the site. */
    fun applySessionToken(token: String?) {
        val clean = token?.trim().orEmpty()
        if (clean.isEmpty()) return
        // The token we already have, the one being checked right now, and one the site refused: none is asked about again
        if (clean == _uiState.value.settings.sessionToken || clean == verifyingToken || clean == rejectedToken) return
        val epoch = tokenEpoch.get()
        verifyingToken = clean
        appScope.launch(ioDispatcher) {
            try {
                when (val profile = apiClient.fetchMe(clean)) {
                    is ApiResult.Success -> {
                        if (verifyingToken != clean || tokenEpoch.get() != epoch) return@launch // the session moved on meanwhile
                        val label = profile.data.email.ifBlank { profile.data.name }.ifBlank { "로그인됨" }
                        adoptToken(clean, label)
                    }

                    is ApiResult.AuthExpired -> {
                        if (verifyingToken != clean || tokenEpoch.get() != epoch) return@launch // the session moved on meanwhile
                        rejectedToken = clean
                        _uiState.update { it.copy(authExpired = true, errorMessage = profile.message) }
                    }

                    else -> {
                        // The site could not be reached to vouch for it; it came from the site's own page, so keep it
                        if (verifyingToken != clean || tokenEpoch.get() != epoch) return@launch
                        adoptToken(clean, _uiState.value.settings.userLabel.ifBlank { "세션 연동됨" })
                    }
                }
            } finally {
                if (verifyingToken == clean) verifyingToken = null
            }
        }
    }

    private fun adoptToken(token: String, label: String) {
        tokenEpoch.incrementAndGet()
        settingsTouched = true
        rejectedToken = null
        var saved = _uiState.value.settings
        _uiState.update {
            val updated = it.settings.copy(sessionToken = token, userLabel = label)
            saved = updated
            it.copy(
                settings = updated,
                authExpired = false,
                errorMessage = null,
                statusMessage = "계정 연동 완료 ($label)",
            )
        }
        persistSettings(saved)
        refreshCatalog(forceIcons = false)
    }

    fun logout() {
        tokenEpoch.incrementAndGet()
        verifyingToken = null
        rejectedToken = null
        settingsTouched = true
        var saved = _uiState.value.settings
        _uiState.update {
            // The token stays in the site's own storage, which would log the app back in when the site is next
            // opened: the site is asked to forget it first. A login made meanwhile does not cancel that.
            val updated = it.settings.copy(
                sessionToken = "",
                userLabel = "",
                modelKey = "free",
                clearSiteTokenOnOpen = it.settings.clearSiteTokenOnOpen || it.settings.isLoggedIn,
            )
            saved = updated
            it.copy(
                settings = updated,
                effectiveTier = "guest",
                authExpired = false,
                statusMessage = "로그아웃되었습니다 (게스트 모드)",
            )
        }
        persistSettings(saved)
        refreshCatalog(forceIcons = false)
    }

    fun updateSettings(transform: (EpicCoachSettings) -> EpicCoachSettings) {
        var before = _uiState.value.settings
        var after = before
        _uiState.update {
            before = it.settings
            after = transform(before)
            it.copy(settings = after)
        }
        settingsTouched = true
        persistSettings(after)
        // The game's keyboard (design §11): a change made while running takes effect at once
        if (before.gameKeyboard != after.gameKeyboard && _uiState.value.running) applyGameKeyboardSoon()
        // Only a change that alters the request is worth another recommendation (they are counted per day)
        if (!before.sameRecommendationRequestAs(after)) {
            synchronized(recommendLock) { lastRequestedRecommendKey = null }
            if (_uiState.value.draftState.allyPicks.any { it != null } || _uiState.value.draftState.enemyPicks.any { it != null }) {
                // Not while the face arts are still coming in (a helper that runs; one that is down has no pass going on):
                // the cards on the page are guesses against part of the index by then, and the draft is asked for as it
                // stands once they are in
                if (artsComingIn()) holdEvaluationForArts() else triggerRemoteEvaluation(_uiState.value.draftState)
            }
        }
    }

    /** Writes [settings] on the IO dispatcher, after the stored ones were read, and never older over newer. */
    private fun persistSettings(settings: EpicCoachSettings) {
        pendingSettings.set(settings)
        appScope.launch(ioDispatcher) {
            persistMutex.withLock {
                initJob.join()
                while (true) {
                    val next = pendingSettings.getAndSet(null) ?: break
                    store.saveSettings(next)
                }
            }
        }
    }

    fun heroIconFile(code: String): File = store.iconFile(code)

    /** Asks the site for the catalog; returns the job that does it. */
    fun refreshCatalog(forceIcons: Boolean = false): Job {
        synchronized(catalogLock) {
            val generation = catalogGeneration.incrementAndGet()
            catalogJob?.cancel()
            _uiState.update { it.copy(catalogSyncing = true) }
            val job = appScope.launch(ioDispatcher) {
                try {
                    val token = _uiState.value.settings.sessionToken.ifBlank { null }
                    when (val res = apiClient.fetchBootstrap(token)) {
                        is ApiResult.Success -> if (generation == catalogGeneration.get()) {
                            store.saveBootstrapCache(res.data)
                            applyBootstrap(res.data)
                            ensureIconsIndexed(forceIcons)
                            // The arts of the catalog are the helper's own to bring in while it runs ([launchFaceIndexing]):
                            // a pass made here would only wait behind its, and hold this refresh — and the options'
                            // "syncing" — for as long as that pass lasts on a line that gives nothing. While the helper
                            // is down it is this refresh that brings them in, for the next start
                            if (!_uiState.value.running) ensureFacesIndexed()
                        }

                        is ApiResult.AuthExpired -> if (generation == catalogGeneration.get()) {
                            rejectedToken = token
                            _uiState.update { it.copy(authExpired = true, errorMessage = res.message) }
                        }

                        is ApiResult.RateLimited -> if (generation == catalogGeneration.get()) {
                            _uiState.update { it.copy(errorMessage = res.message) }
                        }

                        is ApiResult.Failure -> if (generation == catalogGeneration.get()) {
                            _uiState.update { it.copy(errorMessage = "영웅 카탈로그 동기화 실패: ${res.message}") }
                        }
                    }
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    Timber.w(e, "EpicCoach catalog refresh failed")
                    if (generation == catalogGeneration.get()) {
                        _uiState.update { it.copy(errorMessage = "영웅 카탈로그 동기화 실패: ${e.message ?: e::class.java.simpleName}") }
                    }
                } finally {
                    // A refresh that was replaced leaves the flag to the one that replaced it
                    synchronized(catalogLock) {
                        if (generation == catalogGeneration.get()) _uiState.update { it.copy(catalogSyncing = false) }
                    }
                }
            }
            catalogJob = job
            return job
        }
    }

    private fun applyBootstrap(data: BootstrapResponse, save: (EpicCoachSettings) -> Unit = ::persistSettings) {
        val byCode = data.heroes.associateBy { it.code.lowercase() }
        val availableKeys = data.availableModels.filter { it.available }.map { it.key }
        val fallbackModel = availableKeys.firstOrNull() ?: "free"
        var modelToPersist: String? = null
        _uiState.update {
            val settings = if (availableKeys.isNotEmpty() && it.settings.modelKey !in availableKeys) {
                modelToPersist = fallbackModel
                it.settings.copy(modelKey = fallbackModel)
            } else {
                it.settings
            }
            it.copy(
                settings = settings,
                effectiveTier = data.effectiveTier,
                heroes = data.heroes,
                heroByCode = byCode,
                availableModels = data.availableModels,
                quota = data.recommendQuota,
            )
        }
        // The chosen model is gone (a lapsed tier, say): the first one there is, is kept instead
        modelToPersist?.let { model -> save(_uiState.value.settings.copy(modelKey = model)) }
    }

    private fun launchIconIndexing() {
        appScope.launch(ioDispatcher) {
            initJob.join()
            runCatching { ensureIconsIndexed(forceIcons = false) }
                .onFailure { Timber.w(it, "EpicCoach icon indexing failed") }
        }
    }

    /**
     * Brings the card matcher's index level with the catalog when the helper is started (design §10), and, while the
     * helper runs, again every [faceRetryMs] for as long as some art is missing or no whole pass has been made (design
     * §16): a line that was down, a place that would not answer, or a pass that failed when the helper started is no
     * reason to leave a hero's cards guessed at all session. The helper's stop ends it — the job is cancelled
     * ([endSession]), a pass it is in the middle of with it (design §17): a loop left over by a session would ask a
     * second time beside the new session's, and a pass left waiting on the line would have the next session's wait
     * behind it.
     *
     * The first pass waits for the catalog when the start found none on disk — with no heroes to fetch for, it would
     * be over at once and say nothing about the arts. What is waited for is the catalog itself, not its icons: those
     * can take minutes on a slow line, and the cards are matched without them.
     */
    private fun launchFaceIndexing() {
        faceIndexJob = appScope.launch(ioDispatcher) {
            initJob.join()
            if (_uiState.value.heroes.isEmpty() && !_uiState.value.catalogSyncing) refreshCatalog(forceIcons = false)
            _uiState.map { it.heroes.isNotEmpty() || !it.catalogSyncing }.first { it }
            var first = true
            while (isActive) {
                if (!first) {
                    delay(faceRetryMs)
                    if (faceArtsMissing() == 0) continue
                }
                first = false
                try {
                    ensureFacesIndexed()
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    // With what there is: asked over again one wait later, like an art that did not come
                    Timber.w(e, "EpicCoach face indexing failed")
                }
            }
        }
    }

    /**
     * Brings the matcher's index level with the catalog. Icons that are missing are downloaded first, a few at a
     * time; then every icon is decoded and indexed one after another, so that the first sync is not a burst on every
     * core while the game is running. A file is kept only once its bytes have decoded.
     */
    private suspend fun ensureIconsIndexed(forceIcons: Boolean) = iconMutex.withLock {
        val heroes = _uiState.value.heroes
        val missing = heroes.filter { hero ->
            hero.icon.isNotBlank() && !matcher.isIndexed(hero.code.lowercase()) &&
                (forceIcons || store.readIconBytes(hero.code.lowercase()) == null)
        }
        val downloaded = ConcurrentHashMap<String, ByteArray>()
        downloadIcons(missing) { code, bytes -> downloaded[code] = bytes }

        var indexed = 0
        var sinceProgress = 0
        for (hero in heroes) {
            val code = hero.code.lowercase()
            if (matcher.isIndexed(code)) {
                indexed++
                continue
            }
            val fresh = downloaded[code]
            val bytes = fresh ?: store.readIconBytes(code) ?: continue
            val decoded = try {
                frameDecoder(bytes)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                null
            }
            if (decoded == null) {
                // Not an image: never written, so it is fetched again next time — unless an earlier session kept it
                // before it was damaged, which file is dropped for that
                if (fresh == null) store.dropIconBytes(code)
                continue
            }
            // Valid image bytes are kept for HeroAvatar even when the portrait matcher skips indexing a low-contrast icon
            if (fresh != null) store.writeIconBytes(code, fresh)
            val vector = matcher.extractVector(decoded.pixels, decoded.width, decoded.height) ?: continue
            matcher.indexHero(code, vector)
            indexed++
            if (++sinceProgress >= INDEX_PROGRESS_EVERY) {
                sinceProgress = 0
                reportIndexed()
            }
        }
        reportIndexed()
    }

    private fun reportIndexed() {
        _uiState.update { it.copy(indexedHeroCount = matcher.indexedCount()) }
    }

    /** Downloads the icons of [heroes], at most [ICON_DOWNLOAD_CONCURRENCY] at a time; a failed one is simply absent. */
    private suspend fun downloadIcons(heroes: List<HeroInfo>, onDownloaded: (String, ByteArray) -> Unit) =
        downloadAll(heroes.map { it.code.lowercase() to it.icon }, onDownloaded)

    /** Downloads [paths], at most [ICON_DOWNLOAD_CONCURRENCY] at a time; a failed one is simply absent. */
    private suspend fun downloadAll(paths: List<Pair<String, String>>, onDownloaded: (String, ByteArray) -> Unit) {
        if (paths.isEmpty()) return
        val gate = Semaphore(ICON_DOWNLOAD_CONCURRENCY)
        coroutineScope {
            paths.map { (key, path) ->
                async {
                    val bytes = try {
                        gate.withPermit { apiClient.downloadBytes(path) }
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: Exception) {
                        Timber.d(e, "EpicCoach: %s was not downloaded", path)
                        null
                    }
                    if (bytes != null) onDownloaded(key, bytes)
                }
            }.awaitAll()
        }
    }

    private suspend fun ensureFacesIndexed() = faceMutex.withLock { indexFaceArts() }

    /**
     * Brings the card matcher's index level with the catalog, as [ensureIconsIndexed] does the icons — in waves
     * (design §16): what is on disk first, then what the line gives, [faceWave] arts at a time, and each wave is
     * indexed as soon as it is there. Cards are matched from the first art on, with what of the index there is by
     * then, so that a card is not left without a name while the rest comes down; what is filled before the pass is
     * over is a guess, looked at again as more arts come in ([waveIndexed]) and once more when the pass is over
     * ([applyCardMatch]). A file is kept only once its bytes have decoded and is a face art. Whatever could not be
     * had is simply left out: its cards are guessed at like any other, and it is asked for again while the helper
     * runs ([launchFaceIndexing]).
     *
     * A whole pass says the arts are in as far as they can be had — and only a whole one: a pass that had no catalog
     * to go by (the first run after the install, the site's catalog coming in after the start), one cut short — by a
     * newer catalog refresh, by the helper's stop — or one that failed does not get to [whole], and says nothing.
     * Until a whole pass is over, a card is filled with a guess and the site is not asked for it (design §17).
     */
    private suspend fun indexFaceArts() {
        val had = cardFaces.indexedCount()
        var whole = false
        try {
            val codes = _uiState.value.heroes.map { it.code.lowercase() }.filter { ART_CODE.matches(it) }
            var lookedAt = cardFaces.indexedCount()
            // What is on disk, before anything is asked of the line: a start is not held up by the line
            val onDisk = codes.filterNot { cardFaces.isIndexed(it) }.associateWith { store.readFaceBytes(it) }
            for (wave in onDisk.keys.chunked(faceWave)) {
                indexFaces(wave, bytes = { onDisk[it] }, drop = store::dropFaceBytes)
                lookedAt = waveIndexed(lookedAt)
            }
            // Art by art, each asked of its places in turn until one gives it; and all of it once more for what
            // still did not come
            repeat(FACE_ART_ROUNDS) {
                val rest = codes.filter { !cardFaces.isIndexed(it) && store.readFaceBytes(it) == null }
                for (wave in rest.chunked(faceWave)) {
                    val downloaded = ConcurrentHashMap<String, ByteArray>()
                    downloadFaceArts(wave) { code, bytes -> downloaded[code] = bytes }
                    indexFaces(
                        wave,
                        { downloaded[it] ?: store.readFaceBytes(it) },
                        { code, bytes -> store.writeFaceBytes(code, bytes) },
                        drop = store::dropFaceBytes,
                    )
                    lookedAt = waveIndexed(lookedAt)
                }
            }
            whole = true
        } finally {
            // With what there is: the rows noted already are handed over by the next frame. The cards guessed at
            // against less than there is now — the index grew, or a guess was made before it was whole — are
            // looked at once more, however the pass ended
            if (cardFaces.indexedCount() > had || synchronized(draftLock) { unsettledGuesses.isNotEmpty() }) lookAtGuessesAgain(CARD_ATTEMPTS)
            synchronized(draftLock) { facesReady = true }
            if (whole && _uiState.value.heroes.isNotEmpty()) {
                _uiState.update { it.copy(faceArtsReady = true) }
            }
        }
    }

    /**
     * Indexes the arts of [codes] that [bytes] gives, one after another — and [keep]s each one indexed, as what is
     * on disk already is not kept again. What is not an image, or not a face art, is neither indexed nor kept, and
     * [drop]ped: what the line just gave was never on disk, but a file an earlier session kept may have been damaged
     * since, and is to be fetched again rather than left to fail every session.
     */
    private fun indexFaces(
        codes: List<String>,
        bytes: (String) -> ByteArray?,
        keep: (String, ByteArray) -> Unit = { _, _ -> },
        drop: (String) -> Unit = {},
    ) {
        var sinceProgress = 0
        for (code in codes) {
            if (cardFaces.isIndexed(code)) continue
            val data = bytes(code) ?: continue
            val decoded = try {
                frameDecoder(data)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                null
            }
            if (decoded == null || !cardFaces.indexArt(code, decoded.width, decoded.height, decoded.pixels)) {
                drop(code)
                continue
            }
            try {
                keep(code, data)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                // Indexed for this session all the same: a disk that is full costs the cache, not the art, nor the rest of
                // the wave
                Timber.w(e, "EpicCoach: the face art of %s could not be kept", code)
            }
            if (++sinceProgress >= INDEX_PROGRESS_EVERY) {
                sinceProgress = 0
                reportFacesIndexed()
            }
        }
        reportFacesIndexed()
    }

    /**
     * A wave of arts is indexed: cards are matched from the first art on, and every guess has one more go once
     * [faceLookEvery] arts have come in since it last had one — not with every wave, or the names on the screen would
     * change from one moment to the next. Returns what there is now, to count from.
     */
    private fun waveIndexed(lookedAt: Int): Int {
        val now = cardFaces.indexedCount()
        if (now > 0) synchronized(draftLock) { facesReady = true }
        if (now - lookedAt < faceLookEvery) return lookedAt
        lookAtGuessesAgain(1)
        return now
    }

    /** How many heroes of the catalog have no art in the card matcher's index. */
    private fun faceArtsMissing(): Int {
        val faces = cardFaces
        return _uiState.value.heroes.count { ART_CODE.matches(it.code) && !faces.isIndexed(it.code.lowercase()) }
    }

    /** Downloads the arts of [codes], at most [faceDownloadConcurrency] at a time; one that no place gives is absent. */
    private suspend fun downloadFaceArts(codes: List<String>, onDownloaded: (String, ByteArray) -> Unit) {
        if (codes.isEmpty()) return
        val gate = Semaphore(faceDownloadConcurrency)
        coroutineScope {
            codes.map { code ->
                async {
                    val bytes = gate.withPermit { fetchFaceArt(code) }
                    if (bytes != null) onDownloaded(code, bytes)
                }
            }.awaitAll()
        }
    }

    /**
     * The art of [code] from the first of its places that gives it; null when none does. The places are asked in the
     * order of [facePlaceRecord]: one art is not left without while a place the line cannot reach waits out its time
     * limit, and a place that refused goes behind one that answered.
     */
    private suspend fun fetchFaceArt(code: String): ByteArray? {
        for (place in FACE_ART_URLS.indices.sortedByDescending { facePlaceRecord[it] }) {
            val url = String.format(Locale.ROOT, FACE_ART_URLS[place], code)
            val bytes = try {
                apiClient.downloadBytes(url, patient = false)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Timber.d(e, "EpicCoach: %s was not downloaded", url)
                null
            }
            facePlaceRecord.addAndGet(place, if (bytes != null) 1 else -1)
            if (bytes != null) return bytes
        }
        return null
    }

    /**
     * Hands the slots filled with a guess back to the matcher as if their cards had just been noted, for [attempts]
     * more goes each: the index is not what it was when they were guessed at (design §15.1, §16).
     */
    private fun lookAtGuessesAgain(attempts: Int) {
        synchronized(draftLock) {
            for (ref in _uiState.value.guessedSlots) {
                val i = PICK_KINDS.indexOf(ref.kind) * PICK_ROWS + ref.index
                if (i in cardAttempts.indices) {
                    cardAttempts[i] = CARD_ATTEMPTS - attempts
                    cardRetryIn[i] = 0
                }
            }
        }
    }

    private fun reportFacesIndexed() {
        _uiState.update { it.copy(indexedFaceCount = cardFaces.indexedCount()) }
    }

    private fun triggerRemoteEvaluation(state: DraftState) {
        // A pick whose hero is not entered makes this another draft: the site is asked once it is
        if (state.unknownPicks.isNotEmpty()) return
        synchronized(draftLock) {
            // The picks point to another first pick than the one gone by and the frames are making sure of it: asked
            // for now, this would be another draft's question and one request of the day's spent on it. The frame that
            // is sure asks for it — or the one that gives up ([evaluationOwed])
            if (firstPickPending(state)) {
                evaluationOwed = true
                return
            }
            evaluationOwed = false
            owedForArts = false
        }
        val settings = _uiState.value.settings
        val recKey = "${state.signature()}|${settings.modelKey}|${settings.rosterMode}|" +
            "${settings.prebanRecommendationEnabled}|${settings.recommendK}"
        val wpReq = DraftRequestBuilder.buildWinProbabilityRequest(state)
        val wpKey = wpReq?.let { state.signature() }

        synchronized(recommendLock) {
            // The draft moved on between the caller reading it and getting here (a manual edit, a new match): what it
            // asks for is another draft's answer, and whoever moved it asks for their own
            if (state.signature() != _uiState.value.draftState.signature()) return
            val needRecommend = state.inferStep().phase != DraftPhase.COMPLETE && recKey != lastRequestedRecommendKey
            val needWinProb = wpReq != null && wpKey != lastRequestedWinProbKey
            if (!needRecommend && !needWinProb) return

            // Noted before the request goes out: a failed one is not sent again for the same state by itself
            if (needRecommend) lastRequestedRecommendKey = recKey
            if (needWinProb) lastRequestedWinProbKey = wpKey

            val generation = evaluationGeneration.incrementAndGet()
            recommendJob?.cancel()
            _uiState.update { it.copy(loadingRecommend = true) }
            recommendJob = appScope.launch(ioDispatcher) {
                try {
                    val token = settings.sessionToken.ifBlank { null }

                    if (needRecommend) {
                        val req = DraftRequestBuilder.buildRecommendRequest(
                            state = state,
                            modelKey = settings.modelKey,
                            rosterMode = settings.rosterMode,
                            prebanRecommendationEnabled = settings.prebanRecommendationEnabled,
                            k = settings.recommendK,
                        )
                        when (val res = apiClient.recommend(token, req)) {
                            is ApiResult.Success -> if (generation.isCurrent()) {
                                _uiState.update {
                                    it.copy(
                                        recommendations = res.data.results.take(settings.recommendK),
                                        quota = res.data.quota ?: it.quota,
                                        errorMessage = null,
                                    )
                                }
                            }

                            is ApiResult.AuthExpired -> if (generation.isCurrent() && token.isSessionCurrent()) {
                                rejectedToken = token
                                _uiState.update { it.copy(authExpired = true, errorMessage = res.message) }
                            }

                            is ApiResult.RateLimited -> if (generation.isCurrent()) {
                                _uiState.update { it.copy(errorMessage = res.message) }
                            }

                            is ApiResult.Failure -> if (generation.isCurrent()) {
                                _uiState.update { it.copy(errorMessage = "추천 조회 실패: ${res.message}") }
                            }
                        }
                    }

                    // Not worth asking once a newer state has been sent while the recommendation was being answered
                    if (needWinProb && generation.isCurrent()) {
                        when (val res = apiClient.winProbability(token, wpReq)) {
                            is ApiResult.Success -> if (generation.isCurrent()) {
                                _uiState.update { it.copy(winProbability = res.data) }
                            }

                            is ApiResult.AuthExpired -> if (generation.isCurrent() && token.isSessionCurrent()) {
                                rejectedToken = token
                                _uiState.update { it.copy(authExpired = true, errorMessage = res.message) }
                            }

                            is ApiResult.RateLimited -> if (generation.isCurrent()) {
                                _uiState.update { it.copy(errorMessage = res.message) }
                            }

                            is ApiResult.Failure -> if (generation.isCurrent()) {
                                _uiState.update { it.copy(errorMessage = "승률 조회 실패: ${res.message}") }
                            }
                        }
                    }
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    Timber.w(e, "EpicCoach evaluation failed")
                    if (generation.isCurrent()) {
                        _uiState.update { it.copy(errorMessage = "추천 조회 실패: ${e.message ?: e::class.java.simpleName}") }
                    }
                } finally {
                    // Only the request that is still current owns the spinner; an older one leaves it to the newer
                    synchronized(recommendLock) {
                        if (generation.isCurrent()) _uiState.update { it.copy(loadingRecommend = false) }
                    }
                }
            }
        }
    }

    private fun Int.isCurrent(): Boolean = this == evaluationGeneration.get()

    /**
     * Whether a request sent with [this] token still speaks for the session in use: one sent with a token that a
     * logout, or another login, has left behind since is not answered to — its being refused says nothing of the
     * session the user has now.
     */
    private fun String?.isSessionCurrent(): Boolean = this == null || this == _uiState.value.settings.sessionToken

    /** One privileged call with a time limit: a service that hangs is restarted by the host instead of keeping us. */
    private suspend fun <T> call(
        service: RemoteService,
        name: String,
        timeoutMs: Long = displayCallTimeoutMs,
        block: (RemoteService) -> T,
    ): T = servicePort.callOrRestart(service, name, timeoutMs, block)

    companion object {
        /** The one preset the host runs its scripts on, whatever the user once picked (the choice is not shown). */
        private const val STANDARD_PRESET_ID = "720P"
        private const val CAPTURE_JPEG_QUALITY = 80
        private const val ICON_DOWNLOAD_CONCURRENCY = 4
        private const val INDEX_PROGRESS_EVERY = 16

        /**
         * The wide face art of a hero in the open collection epic7coach.com itself loads its icons from when it has
         * none of its own (its bundle asks for `assets/face/<code>_s.png` there); a draft card shows the `_l` art.
         * Then that repository as two other services serve it: without the arts no card is told, and the user would
         * only see every pick left to them. The first is GitHub's own and the quickest where the line reaches it, but
         * a line that does not reach it waits the whole time limit for every art; the second refuses about a twelfth
         * of the arts (the repository is over that service's size limit, so only what its caches still hold is
         * given); the third is slower than both and gave every art asked of it (2026-12-06; design §16).
         */
        private val FACE_ART_URLS = listOf(
            "https://raw.githubusercontent.com/CeciliaBot/E7Assets-Temp/main/assets/face/%s_l.png",
            "https://cdn.jsdelivr.net/gh/CeciliaBot/E7Assets-Temp@main/assets/face/%s_l.png",
            "https://cdn.statically.io/gh/CeciliaBot/E7Assets-Temp/main/assets/face/%s_l.png",
        )

        /** How often what did not come is asked for again, every place in its turn. */
        private const val FACE_ART_ROUNDS = 2

        /**
         * How many face arts are fetched before the ones that came are indexed: small, so that the cards are matched
         * soon after the helper starts; the arts of a wave are fetched [ICON_DOWNLOAD_CONCURRENCY] at a time.
         */
        private const val FACE_WAVE = 24

        /**
         * How many more face arts must come in for every guess to be looked at once more while the arts are still
         * coming in: about six looks over a first run's 394, and once more when the pass is over whatever came.
         */
        private const val INDEX_LOOK_EVERY = 64

        /** How long the helper waits before asking again, while it runs, for an art that did not come. */
        private const val FACE_RETRY_MS = 20_000L

        /** What a hero's code is made of; any other is no code to name a file by. */
        private val ART_CODE = Regex("[A-Za-z0-9_-]+")


        /** Frames in a row at the quickest cadence after the screen became the draft or the picks moved; see [idleCaptureFactor]. */
        private const val AWAKE_TICKS = 12

        /**
         * The host's `WindowManager.DISPLAY_IME_POLICY_*` for the virtual display: the phone's keyboard shows on the
         * app's own screen and types into the game; or the host's default, none for a virtual display at all (design §11).
         */
        private const val IME_POLICY_FALLBACK_DISPLAY = 1
        private const val IME_POLICY_HIDE = 2

        /** Times at most a card still without a hero is handed to the matcher. */
        private const val CARD_ATTEMPTS = 3

        /** Frames between two goes at the same card. */
        private const val CARD_RETRY_FRAMES = 10

        /** Frames in a row the picks must point to the same first pick before it is taken. */
        private const val FIRST_PICK_FRAMES = 3

        private val PICK_KINDS = arrayOf(DraftSlotKind.ALLY_PICK, DraftSlotKind.ENEMY_PICK)
        private const val PICK_ROWS = 5

        /** Frames in a row a row must hold a card before it is noted as taken: one frame may be the card flying in. */
        private const val CARD_FRAMES = 2

        /** Frames in a row a row must show an empty slot before a pick noted there is dropped. */
        private const val EMPTY_FRAMES = 3

        /** Empty slots a frame must show, when no screen is registered, to be read as the draft screen. */
        private const val MIN_SLOTS_SEEN = 2

        /**
         * Rows of solid blocks with the black gap beside them a frame must show, once both columns are known, to be
         * read as the draft screen with no empty slot left to tell it by.
         */
        private const val MIN_BLOCKS = 6

        /** Matches the host `RemoteServiceImpl.JPEG_MAX_EDGE`: captured JPEGs downscale long edges above 1280 px. */
        private const val HOST_CAPTURE_MAX_EDGE = 1280
        private const val BUSY_MESSAGE = "작업 탭에서 실행 중인 자동화 스크립트를 먼저 중지해 주세요."
        private const val START_FAILED_MESSAGE = "가상 화면 전환에 실패했습니다."
        private const val RUN_BEGAN_MESSAGE =
            "스크립트가 시작되어 에픽코치를 시작하지 않았습니다. 스크립트가 끝나면 다시 시작해 주세요."
        private const val NOT_RUNNING_MESSAGE = "시작을 먼저 눌러 주세요. 드래프트 화면은 에픽코치가 실행 중일 때 등록합니다."
        private const val REGISTER_FAILED_MESSAGE = "가상 화면을 캡처하지 못해 드래프트 화면을 등록하지 못했습니다. 다시 눌러 주세요."

        private val EPIC7_PACKAGES = listOf(
            "com.stove.epic7.google",
            "com.stove.epic7.kr",
            "com.stove.epic7.onestore",
            "com.stove.epic7.amazon",
        )

        /**
         * Whether Epic Seven's activity takes a density change itself. Unity's manifest lists every configuration the
         * player handles, `density` among them in the Unity versions that do. False when the game is not installed
         * or cannot be asked.
         */
        private fun gameHandlesDensityChange(context: Context): Boolean = runCatching {
            val pm = context.packageManager
            EPIC7_PACKAGES.any { pkg ->
                val launch = pm.getLaunchIntentForPackage(pkg)?.component ?: return@any false
                @Suppress("DEPRECATION")
                pm.getActivityInfo(launch, 0).configChanges and ActivityInfo.CONFIG_DENSITY != 0
            }
        }.getOrDefault(false)

        private fun readLandscapeNativeDisplay(context: Context): DisplayConfigSpec {
            val res = screenSize(context)
            val dpi = context.resources.displayMetrics.densityDpi.coerceIn(160, 640)
            return DisplayConfigSpec(
                width = maxOf(res.width, res.height),
                height = minOf(res.width, res.height),
                dpi = dpi,
            )
        }

        internal fun expectedCapturedSize(displayW: Int, displayH: Int): Pair<Int, Int> {
            val maxEdge = maxOf(displayW, displayH)
            if (maxEdge <= HOST_CAPTURE_MAX_EDGE) return displayW to displayH
            val scale = HOST_CAPTURE_MAX_EDGE.toFloat() / maxEdge
            return (displayW * scale).toInt().coerceAtLeast(1) to (displayH * scale).toInt().coerceAtLeast(1)
        }

        private fun decodeAndroidBitmap(bytes: ByteArray): DecodedFrame? {
            val opts = BitmapFactory.Options().apply { inPreferredConfig = Bitmap.Config.ARGB_8888 }
            val bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts) ?: return null
            return try {
                val pixelCount = bmp.width.toLong() * bmp.height.toLong()
                if (bmp.width <= 0 || bmp.height <= 0 || pixelCount > Int.MAX_VALUE) return null
                DecodedFrame(bmp.width, bmp.height, pixelsOf(bmp))
            } finally {
                bmp.recycle()
            }
        }

        /**
         * Decodes into the pool's bitmap and pixel array, so that a capture tick leaves little for the collector.
         * Falls back to a fresh bitmap when the frame no longer fits the old one, as after a change of display size.
         */
        private fun decodeAndroidBitmapInto(bytes: ByteArray, pool: ReusableFrameBuffers): DecodedFrame? {
            val bmp = decodeIntoPool(bytes, pool) ?: return null
            val pixelCount = bmp.width.toLong() * bmp.height.toLong()
            if (bmp.width <= 0 || bmp.height <= 0 || pixelCount > Int.MAX_VALUE) return null
            val frame = DecodedFrame(bmp.width, bmp.height, pixelsOf(bmp, pool.pixelsFor(pixelCount.toInt())))
            // Kept for the next tick and never recycled: nothing but this decoder ever holds it
            pool.reusableBitmap = bmp
            return frame
        }

        private fun decodeIntoPool(bytes: ByteArray, pool: ReusableFrameBuffers): Bitmap? {
            pool.reusableBitmap?.let { reusable ->
                try {
                    val opts = BitmapFactory.Options().apply {
                        inBitmap = reusable
                        inMutable = true
                        inPreferredConfig = Bitmap.Config.ARGB_8888
                    }
                    BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts)?.let { return it }
                } catch (e: Exception) {
                    Timber.d(e, "EpicCoach: decoding into the previous frame's bitmap failed; a new one is used")
                }
            }
            val opts = BitmapFactory.Options().apply {
                inPreferredConfig = Bitmap.Config.ARGB_8888
                inMutable = true
            }
            return BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts)
        }

        private fun pixelsOf(bmp: Bitmap, into: IntArray = IntArray(bmp.width * bmp.height)): IntArray {
            val pixels = if (into.size >= bmp.width * bmp.height) into else IntArray(bmp.width * bmp.height)
            bmp.getPixels(pixels, 0, bmp.width, 0, 0, bmp.width, bmp.height)
            return pixels
        }
    }
}
