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

/** A card cut out of a frame, waiting for the matcher: [generation] is the one the rows were read under. */
private class CardRequest(val generation: Int, val ref: SlotRef, val zone: CardFaceZone)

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
    /** How many of the catalog's face arts the card matcher holds (design §10). */
    val indexedFaceCount: Int = 0,
    /** False while the face arts of the catalog are still being fetched and indexed; the cards are matched only from then on. */
    val faceArtsReady: Boolean = false,
    /**
     * For a pick slot whose card the matcher could not tell for sure, the heroes its picture fits best, best first:
     * the picker offers them first (design §10).
     */
    val cardSuggestions: Map<SlotRef, List<String>> = emptyMap(),
    /** Pick slots the card matcher filled by itself, for the screen to mark as such until the user edits them. */
    val autoFilledSlots: Set<SlotRef> = emptySet(),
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

    /** Under [draftLock]: the first pick the picks of the last frames point to, and for how many frames in a row. */
    private var firstPickVote: Boolean? = null
    private var firstPickFrames = 0

    /**
     * Under [draftLock]: an evaluation put off because the frames were still making sure whose first pick it is; the
     * first frame that is sure — or that gives up — asks for it.
     */
    private var evaluationOwed = false

    /**
     * Under [draftLock]: bumped whenever the registered screens are forgotten or the helper stops, so that a
     * registration still capturing its frame writes nothing from before that moment.
     */
    private var registrationGeneration = 0

    private var captureJob: Job? = null
    private var recommendJob: Job? = null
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
            call(service, "setVirtualDisplayResolution") {
                it.setVirtualDisplayResolution(landscapeW, landscapeH, dpi)
            }
            val displayId = call(service, "startVirtualDisplay", startDisplayTimeoutMs) { it.startVirtualDisplay() }
            if (displayId == DefaultDisplayConfig.DISPLAY_NONE) {
                throw IllegalStateException("원본 해상도 가상 화면(${landscapeW}×${landscapeH})을 시작하지 못했습니다.")
            }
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
                faceArtsReady = false,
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
     * Ends the session without asking anything of the privileged service: for when the display is already gone, or no
     * longer ours to change. [statusMessage] replaces the current one; null keeps it. Waits for any in-flight capture
     * tick to finish before clearing [frameBuffers] so pooled bitmaps/arrays are never accessed concurrently.
     */
    private suspend fun endSession(statusMessage: String?, pendingCapture: Job? = null) {
        val job = pendingCapture ?: captureJob
        captureJob = null
        withContext(NonCancellable) { job?.cancelAndJoin() }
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
                cardSuggestions = emptyMap(),
                autoFilledSlots = emptySet(),
                statusMessage = statusMessage ?: it.statusMessage,
            )
        }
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
                delay(captureIntervalMs)
            }
        }
    }

    private suspend fun recognizeOneFrame() {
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
        val matchRatio = (verdict as? ScreenVerdict.DraftScreen)?.ratio ?: (verdict as? ScreenVerdict.OtherScreen)?.ratio
        _uiState.update {
            if (!it.running) {
                it
            } else {
                it.copy(
                    onDraftScreen = onDraft,
                    screenMatchRatio = matchRatio,
                    emptySlotsSeen = reading.slotsSeen,
                )
            }
        }
        if (!onDraft) {
            // The vote on whose first pick it is starts over, and what was put off until it was made is asked for
            val owed = synchronized(draftLock) {
                clearStreaks()
                firstPickVote = null
                firstPickFrames = 0
                evaluationOwed.also { evaluationOwed = false }
            }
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
            // Kept only from the draft screen, and only if no clear/register/newMatch changed columns mid-frame
            if (colGen == columnsGeneration) {
                knownColumns = reading.columns(known)
                columnsFrameWidth = frame.width
                columnsFrameHeight = frame.height
                // By these columns the cards taken on this frame, and those still without a hero, go to the matcher
                queueCards(frame, before, next, knownColumns)
            }
            forgetSuggestions(next)
            // An evaluation put off until the frames had made sure whose first pick it is: made now that they have
            if (evaluationOwed && !firstPickPending(next)) {
                evaluationOwed = false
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
        if (after != null) {
            triggerRemoteEvaluation(after)
        } else if (owedNow && _uiState.value.running) {
            triggerRemoteEvaluation(_uiState.value.draftState)
        }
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
        clearStreaks()
    }

    /**
     * Under [draftLock]. Whose first pick it is, when the user has not set it ([DraftState.firstPickLocked]): the picks
     * tell it after an odd number of them ([DraftState.inferredFirstPick]). The answer is taken once it holds for
     * [FIRST_PICK_FRAMES] frames in a row, each with every unnamed pick still showing its card, so that a card seen
     * on one frame does not set it. What the user chose ([setFirstPick]) is never touched.
     */
    private fun inferFirstPick(state: DraftState, reading: PickCardReader.Reading): DraftState {
        val tell = if (state.unknownPicks.all { reading.filled(it.kind, it.index) }) state.inferredFirstPick() else null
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
     * is no longer an unnamed pick starts over when it becomes one again. Nothing is matched before the face arts
     * are indexed; a row noted before then is picked up by the next frame.
     */
    private fun queueCards(frame: DecodedFrame, before: DraftState, after: DraftState, columns: PickCardReader.Columns) {
        if (!facesReady || cardFaces.indexedCount() == 0) return
        val height = frame.height.toFloat()
        for (k in PICK_KINDS.indices) {
            val kind = PICK_KINDS[k]
            val ally = kind == DraftSlotKind.ALLY_PICK
            val outerEdge = (if (ally) columns.ally else columns.enemy)?.edge(ally) ?: continue
            for (row in 0 until PICK_ROWS) {
                val i = k * PICK_ROWS + row
                val ref = SlotRef(kind, row)
                if (ref !in after.unknownPicks) {
                    cardAttempts[i] = 0
                    cardRetryIn[i] = 0
                    continue
                }
                if (ref !in before.unknownPicks) {
                    cardAttempts[i] = 0
                    cardRetryIn[i] = 0
                }
                if (cardRetryIn[i] > 0) {
                    cardRetryIn[i]--
                    continue
                }
                if (cardAttempts[i] >= CARD_ATTEMPTS) continue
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
                cardQueue.addLast(CardRequest(cardsGeneration, ref, zone))
            }
        }
        launchCardMatching()
    }

    /** Under [draftLock]: starts the one coroutine that works the queued cards off, unless it is already running. */
    private fun launchCardMatching() {
        if (cardMatchJob?.isActive == true) return
        cardMatchJob = appScope.launch(cardMatchDispatcher) {
            while (true) {
                // Taken, and the job given up, under one lock: a card queued while this coroutine is on its way out
                // finds no job and gets a new one, instead of waiting for the next frame
                val request = synchronized(draftLock) {
                    cardQueue.removeFirstOrNull() ?: run {
                        cardMatchJob = null
                        null
                    }
                } ?: break
                val excluded = synchronized(draftLock) { enteredHeroes(_uiState.value.draftState) }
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
        }
    }

    /**
     * Notes what the matcher made of a card cut under [CardRequest.generation]. Sure of the hero: the slot is filled
     * with it, unlocked for the user to change. Not sure: its best candidates are kept for the picker to offer.
     * A match of a card cut before the draft moved on — another match, the slot filled or emptied by hand, the helper
     * stopped — writes nothing.
     */
    private fun applyCardMatch(request: CardRequest, match: CardFaceMatch?) {
        val filled = synchronized(draftLock) {
            if (request.generation != cardsGeneration || !_uiState.value.running) return@synchronized null
            val before = _uiState.value.draftState
            if (request.ref !in before.unknownPicks) return@synchronized null
            val heroes = _uiState.value.heroByCode
            val sure = match?.takeIf { it.confident }?.code?.lowercase()?.takeIf { it in heroes }
            if (sure != null) {
                val updated = before.withSlot(request.ref, sure, lock = false)
                _uiState.update {
                    if (it.running && it.draftState == before) {
                        it.copy(draftState = updated, cardSuggestions = it.cardSuggestions - request.ref, autoFilledSlots = it.autoFilledSlots + request.ref)
                    } else {
                        it
                    }
                }
                // Only what the state now holds is worth asking about: a manual edit may have landed in between
                if (_uiState.value.draftState == updated) updated else null
            } else {
                val offered = match?.candidates?.map { it.first.lowercase() }?.filter { it in heroes }.orEmpty()
                _uiState.update {
                    if (it.draftState != before) {
                        it
                    } else {
                        it.copy(cardSuggestions = if (offered.isEmpty()) it.cardSuggestions - request.ref else it.cardSuggestions + (request.ref to offered))
                    }
                }
                null
            }
        } ?: return
        triggerRemoteEvaluation(filled)
    }

    /** Under [draftLock]: the suggestions of pick slots that no longer hold an unnamed card are dropped. */
    private fun forgetSuggestions(state: DraftState) {
        val stale = _uiState.value.cardSuggestions.keys.filterNot { it in state.unknownPicks }
        if (stale.isEmpty()) return
        _uiState.update { it.copy(cardSuggestions = it.cardSuggestions - stale.toSet()) }
    }

    /** The heroes entered anywhere in the draft: a card is never matched against them, the game shows none twice. */
    private fun enteredHeroes(state: DraftState): Set<String> = buildSet {
        for (code in state.allyPrebans + state.enemyPrebans + state.allyPicks + state.enemyPicks) {
            code?.takeIf { it.isNotBlank() }?.let { add(it.lowercase()) }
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
                    errorMessage = null,
                )
            }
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
                    errorMessage = null,
                )
            }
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
        verifyingToken = clean
        appScope.launch(ioDispatcher) {
            try {
                when (val profile = apiClient.fetchMe(clean)) {
                    is ApiResult.Success -> {
                        if (verifyingToken != clean) return@launch // logged out meanwhile
                        val label = profile.data.email.ifBlank { profile.data.name }.ifBlank { "로그인됨" }
                        adoptToken(clean, label)
                    }

                    is ApiResult.AuthExpired -> {
                        if (verifyingToken != clean) return@launch // logged out meanwhile
                        rejectedToken = clean
                        _uiState.update { it.copy(authExpired = true, errorMessage = profile.message) }
                    }

                    else -> {
                        // The site could not be reached to vouch for it; it came from the site's own page, so keep it
                        if (verifyingToken != clean) return@launch
                        adoptToken(clean, _uiState.value.settings.userLabel.ifBlank { "세션 연동됨" })
                    }
                }
            } finally {
                if (verifyingToken == clean) verifyingToken = null
            }
        }
    }

    private fun adoptToken(token: String, label: String) {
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
        // Only a change that alters the request is worth another recommendation (they are counted per day)
        if (!before.sameRecommendationRequestAs(after)) {
            synchronized(recommendLock) { lastRequestedRecommendKey = null }
            if (_uiState.value.draftState.allyPicks.any { it != null } || _uiState.value.draftState.enemyPicks.any { it != null }) {
                triggerRemoteEvaluation(_uiState.value.draftState)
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

    fun refreshCatalog(forceIcons: Boolean = false) {
        synchronized(catalogLock) {
            val generation = catalogGeneration.incrementAndGet()
            catalogJob?.cancel()
            _uiState.update { it.copy(catalogSyncing = true) }
            catalogJob = appScope.launch(ioDispatcher) {
                try {
                    val token = _uiState.value.settings.sessionToken.ifBlank { null }
                    when (val res = apiClient.fetchBootstrap(token)) {
                        is ApiResult.Success -> if (generation == catalogGeneration.get()) {
                            store.saveBootstrapCache(res.data)
                            applyBootstrap(res.data)
                            ensureIconsIndexed(forceIcons)
                            ensureFacesIndexed()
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

    /** Brings the card matcher's index level with the catalog when the helper is started (design §10). */
    private fun launchFaceIndexing() {
        appScope.launch(ioDispatcher) {
            initJob.join()
            try {
                ensureFacesIndexed()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                // With what there is: the cards of the arts it could not get are the user's
                Timber.w(e, "EpicCoach face indexing failed")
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
            } ?: continue // not an image: never written, so it is fetched again next time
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

    /**
     * Indexes the wide face art of every hero of the catalog, as [ensureIconsIndexed] does the icons: the arts that
     * are missing are downloaded first, a few at a time — from the open collection the site itself falls back to for
     * its icons — then every art is decoded and indexed one after another. A file is kept only once its bytes have
     * decoded and is a face art. Whatever could not be had is simply left out: its cards are left to the user, and
     * it is fetched again next time. From then on the cards on the screen are matched.
     */
    private suspend fun ensureFacesIndexed() {
        faceMutex.withLock {
            try {
                val heroes = _uiState.value.heroes.filter { it.code.isNotBlank() }
                val missing = heroes.filter { hero ->
                    val code = hero.code.lowercase()
                    ART_CODE.matches(code) && !cardFaces.isIndexed(code) && store.readFaceBytes(code) == null
                }
                val downloaded = ConcurrentHashMap<String, ByteArray>()
                val wanted = missing.map { it.code.lowercase() to faceArtUrl(it.code.lowercase()) }
                downloadAll(wanted) { code, bytes -> downloaded[code] = bytes }
                // One more go at what did not come: a request lost on a phone's line is no reason to leave a hero's
                // cards to the user until the helper is started again
                downloadAll(wanted.filterNot { downloaded.containsKey(it.first) }) { code, bytes -> downloaded[code] = bytes }

                var sinceProgress = 0
                for (hero in heroes) {
                    val code = hero.code.lowercase()
                    if (!ART_CODE.matches(code) || cardFaces.isIndexed(code)) continue
                    val fresh = downloaded[code]
                    val bytes = fresh ?: store.readFaceBytes(code) ?: continue
                    val decoded = try {
                        frameDecoder(bytes)
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: Exception) {
                        null
                    } ?: continue // not an image: never written, so it is fetched again next time
                    // Nor is what decoded but is no face art
                    if (!cardFaces.indexArt(code, decoded.width, decoded.height, decoded.pixels)) continue
                    if (fresh != null) store.writeFaceBytes(code, fresh)
                    if (++sinceProgress >= INDEX_PROGRESS_EVERY) {
                        sinceProgress = 0
                        reportFacesIndexed()
                    }
                }
                reportFacesIndexed()
            } finally {
                // With what there is: the rows noted already are handed over by the next frame
                synchronized(draftLock) { facesReady = true }
                _uiState.update { it.copy(faceArtsReady = true) }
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

                            is ApiResult.AuthExpired -> if (generation.isCurrent()) {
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

                            is ApiResult.AuthExpired -> if (generation.isCurrent()) {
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
         */
        private const val FACE_ART_URL = "https://raw.githubusercontent.com/CeciliaBot/E7Assets-Temp/main/assets/face/%s_l.png"

        /** What a hero's code is made of; any other is no code to name a file by. */
        private val ART_CODE = Regex("[A-Za-z0-9_-]+")

        private fun faceArtUrl(code: String): String = String.format(Locale.ROOT, FACE_ART_URL, code)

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
