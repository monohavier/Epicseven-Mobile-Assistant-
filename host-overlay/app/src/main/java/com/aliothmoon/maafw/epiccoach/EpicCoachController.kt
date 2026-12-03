package com.aliothmoon.maafw.epiccoach

import android.content.Context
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
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.sync.withPermit
import okhttp3.OkHttpClient
import timber.log.Timber
import java.io.File
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference

data class DisplayConfigSpec(
    val width: Int,
    val height: Int,
    val dpi: Int,
)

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
)

/**
 * The RTA live-draft helper: switches the virtual display to the phone's own landscape resolution while it runs, reads
 * the draft slots off it, and asks epic7coach.com what to pick. It sends no touch to the game.
 *
 * Three things hold it together:
 * - every call into the privileged service is time-limited, so a hung Shizuku service can never keep "stop" or a
 *   script start waiting for good;
 * - the scripts read a 1280x720 screen, so the display is put back to that one whenever this helper stops, rolls back,
 *   or a script run begins by any path;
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
    private val matcher: PortraitMatcher = PortraitMatcher(),
    private val stabilizer: DraftStabilizer = DraftStabilizer(requiredFrames = 2),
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
    private val iconMutex = Mutex()
    private val persistMutex = Mutex()
    private val frameBuffers = ReusableFrameBuffers()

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
                        it.copy(running = false, activeResolution = null, errorMessage = e.message ?: START_FAILED_MESSAGE)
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
            captureJob?.cancel()
            captureJob = null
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
                endSession(status)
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
        val landscapeW = maxOf(spec.width, spec.height).coerceAtLeast(standard.width)
        val landscapeH = minOf(spec.width, spec.height).coerceAtLeast(standard.height)
        val dpi = spec.dpi.coerceIn(160, 640)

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
        } catch (e: CancellationException) {
            rollBack(service, displayWasOpen)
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

        synchronized(draftLock) { stabilizer.reset() }
        _uiState.update {
            it.copy(
                running = true,
                switchingDisplay = false,
                activeResolution = DisplayResolution(landscapeW, landscapeH),
                statusMessage = "실행 중 (${landscapeW}×${landscapeH}) — 게임에 터치는 보내지 않습니다",
                errorMessage = null,
            )
        }
        ensureCatalogLoaded()
        launchIconIndexing()
        launchCaptureLoop()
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
     * (changing the resolution rebuilds the display, and a rebuild that fails leaves none), and with the game on it,
     * because the rebuild ends whatever was shown.
     */
    private suspend fun restoreStandard(service: RemoteService, displayWasOpen: Boolean) {
        val standard = standardDisplay()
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
     * longer ours to change. [statusMessage] replaces the current one; null keeps it.
     */
    private fun endSession(statusMessage: String?) {
        captureJob?.cancel()
        captureJob = null
        frameBuffers.clear()
        synchronized(draftLock) { stabilizer.reset() }
        lastRequestedRecommendKey = null
        lastRequestedWinProbKey = null
        _uiState.update {
            it.copy(
                running = false,
                switchingDisplay = false,
                activeResolution = null,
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
                if (_uiState.value.settings.autoRecognizeEnabled && matcher.indexedCount() > 0) {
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
        val slots = layoutConfig.resolveSlots(frame.width, frame.height)
        if (slots.isEmpty()) return

        val hits = LinkedHashMap<SlotRef, String?>(slots.size)
        for ((ref, rect) in slots) {
            val crop = cropArgb(frame, rect) ?: continue
            hits[ref] = matcher.match(crop, rect.width, rect.height)?.code
        }
        synchronized(draftLock) {
            val before = _uiState.value.draftState
            val after = stabilizer.observe(hits, before)
            if (after != before) {
                _uiState.update { if (it.draftState == before) it.copy(draftState = after) else it }
                if (_uiState.value.draftState == after) triggerRemoteEvaluation(after)
            }
        }
    }

    fun newMatch() {
        // An answer still on its way belongs to the match that just ended
        evaluationGeneration.incrementAndGet()
        recommendJob?.cancel()
        recommendJob = null
        lastRequestedRecommendKey = null
        lastRequestedWinProbKey = null
        synchronized(draftLock) {
            stabilizer.reset()
            _uiState.update {
                it.copy(
                    draftState = DraftState(
                        myFirstPick = it.draftState.myFirstPick,
                        firstPickLocked = it.draftState.firstPickLocked,
                    ),
                    recommendations = emptyList(),
                    winProbability = null,
                    loadingRecommend = false,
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
            _uiState.update { it.copy(draftState = updated, errorMessage = null) }
            updated
        }
        triggerRemoteEvaluation(next)
    }

    fun clearSlotLock(ref: SlotRef) {
        synchronized(draftLock) {
            _uiState.update { it.copy(draftState = it.draftState.unlockSlot(ref)) }
        }
    }

    fun requestRecommendationNow() {
        lastRequestedRecommendKey = null
        lastRequestedWinProbKey = null
        triggerRemoteEvaluation(_uiState.value.draftState)
    }

    fun clearError() {
        _uiState.update { it.copy(errorMessage = null) }
    }

    fun loginWithEmail(email: String, password: String) {
        if (email.isBlank() || password.isBlank()) {
            _uiState.update { it.copy(errorMessage = "이메일과 비밀번호를 모두 입력해 주세요.") }
            return
        }
        appScope.launch(ioDispatcher) {
            try {
                _uiState.update { it.copy(loggingIn = true, errorMessage = null) }
                when (val res = apiClient.loginWithEmail(email, password)) {
                    is ApiResult.Success -> {
                        val token = res.data.sessionToken.trim()
                        if (token.isEmpty()) {
                            _uiState.update { it.copy(errorMessage = "서버에서 세션 토큰을 받지 못했습니다.") }
                            return@launch
                        }
                        val label = res.data.user?.email?.ifBlank { res.data.user.name }.orEmpty().ifBlank { email.trim() }
                        val updated = _uiState.value.settings.copy(sessionToken = token, userLabel = label)
                        persistSettings(updated)
                        rejectedToken = null
                        _uiState.update {
                            it.copy(settings = updated, authExpired = false, statusMessage = "로그인 완료 ($label)")
                        }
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
        val updated = _uiState.value.settings.copy(sessionToken = token, userLabel = label)
        persistSettings(updated)
        rejectedToken = null
        _uiState.update {
            it.copy(
                settings = it.settings.copy(sessionToken = token, userLabel = label),
                authExpired = false,
                errorMessage = null,
                statusMessage = "계정 연동 완료 ($label)",
            )
        }
        refreshCatalog(forceIcons = false)
    }

    fun logout() {
        verifyingToken = null
        rejectedToken = null
        val updated = _uiState.value.settings.copy(sessionToken = "", userLabel = "", modelKey = "free")
        settingsTouched = true
        persistSettings(updated)
        _uiState.update {
            it.copy(
                settings = updated,
                effectiveTier = "guest",
                authExpired = false,
                statusMessage = "로그아웃되었습니다 (게스트 모드)",
            )
        }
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
            lastRequestedRecommendKey = null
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
        val generation = catalogGeneration.incrementAndGet()
        catalogJob?.cancel()
        catalogJob = appScope.launch(ioDispatcher) {
            _uiState.update { it.copy(catalogSyncing = true) }
            try {
                val token = _uiState.value.settings.sessionToken.ifBlank { null }
                when (val res = apiClient.fetchBootstrap(token)) {
                    is ApiResult.Success -> {
                        store.saveBootstrapCache(res.data)
                        applyBootstrap(res.data)
                        ensureIconsIndexed(forceIcons)
                    }

                    is ApiResult.AuthExpired -> {
                        rejectedToken = token
                        _uiState.update { it.copy(authExpired = true, errorMessage = res.message) }
                    }

                    is ApiResult.RateLimited -> _uiState.update { it.copy(errorMessage = res.message) }
                    is ApiResult.Failure -> _uiState.update { it.copy(errorMessage = "영웅 카탈로그 동기화 실패: ${res.message}") }
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Timber.w(e, "EpicCoach catalog refresh failed")
                _uiState.update { it.copy(errorMessage = "영웅 카탈로그 동기화 실패: ${e.message ?: e::class.java.simpleName}") }
            } finally {
                // A refresh that was replaced leaves the flag to the one that replaced it
                if (generation == catalogGeneration.get()) _uiState.update { it.copy(catalogSyncing = false) }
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
            val vector = matcher.extractVector(decoded.pixels, decoded.width, decoded.height) ?: continue
            if (fresh != null) store.writeIconBytes(code, fresh)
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
    private suspend fun downloadIcons(heroes: List<HeroInfo>, onDownloaded: (String, ByteArray) -> Unit) {
        if (heroes.isEmpty()) return
        val gate = Semaphore(ICON_DOWNLOAD_CONCURRENCY)
        coroutineScope {
            heroes.map { hero ->
                async {
                    val bytes = try {
                        gate.withPermit { apiClient.downloadBytes(hero.icon) }
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: Exception) {
                        Timber.d(e, "EpicCoach: icon of %s was not downloaded", hero.code)
                        null
                    }
                    if (bytes != null) onDownloaded(hero.code.lowercase(), bytes)
                }
            }.awaitAll()
        }
    }

    private fun triggerRemoteEvaluation(state: DraftState) {
        val settings = _uiState.value.settings
        val recKey = "${state.signature()}|${settings.modelKey}|${settings.rosterMode}|" +
            "${settings.prebanRecommendationEnabled}|${settings.recommendK}"
        val wpReq = DraftRequestBuilder.buildWinProbabilityRequest(state)
        val wpKey = wpReq?.let { state.signature() }

        val needRecommend = state.inferStep().phase != DraftPhase.COMPLETE && recKey != lastRequestedRecommendKey
        val needWinProb = wpReq != null && wpKey != lastRequestedWinProbKey
        if (!needRecommend && !needWinProb) return

        // Noted before the request goes out: a failed one is not sent again for the same state by itself
        if (needRecommend) lastRequestedRecommendKey = recKey
        if (needWinProb) lastRequestedWinProbKey = wpKey

        val generation = evaluationGeneration.incrementAndGet()
        recommendJob?.cancel()
        recommendJob = appScope.launch(ioDispatcher) {
            try {
                _uiState.update { it.copy(loadingRecommend = true) }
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
                if (needWinProb && wpReq != null && generation.isCurrent()) {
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
                // A request that was replaced leaves the spinner to the request that replaced it
                if (generation.isCurrent()) _uiState.update { it.copy(loadingRecommend = false) }
            }
        }
    }

    private fun Int.isCurrent(): Boolean = this == evaluationGeneration.get()

    private fun cropArgb(frame: DecodedFrame, rect: PixelRect): IntArray? {
        val w = rect.width
        val h = rect.height
        if (w <= 0 || h <= 0 || rect.right > frame.width || rect.bottom > frame.height) return null
        val out = IntArray(w * h)
        for (y in 0 until h) {
            val srcOffset = (rect.top + y) * frame.width + rect.left
            System.arraycopy(frame.pixels, srcOffset, out, y * w, w)
        }
        return out
    }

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
        private const val BUSY_MESSAGE = "작업 탭에서 실행 중인 자동화 스크립트를 먼저 중지해 주세요."
        private const val START_FAILED_MESSAGE = "가상 화면 전환에 실패해"
        private const val RUN_BEGAN_MESSAGE =
            "스크립트가 시작되어 에픽코치를 시작하지 않았습니다. 스크립트가 끝나면 다시 시작해 주세요."

        private val EPIC7_PACKAGES = listOf(
            "com.stove.epic7.google",
            "com.stove.epic7.kr",
            "com.stove.epic7.onestore",
            "com.stove.epic7.amazon",
        )

        private fun readLandscapeNativeDisplay(context: Context): DisplayConfigSpec {
            val res = screenSize(context)
            val dpi = context.resources.displayMetrics.densityDpi.coerceIn(160, 640)
            return DisplayConfigSpec(
                width = maxOf(res.width, res.height),
                height = minOf(res.width, res.height),
                dpi = dpi,
            )
        }

        private fun decodeAndroidBitmap(bytes: ByteArray): DecodedFrame? {
            val opts = BitmapFactory.Options().apply { inPreferredConfig = Bitmap.Config.ARGB_8888 }
            val bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts) ?: return null
            return try {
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
            val frame = DecodedFrame(bmp.width, bmp.height, pixelsOf(bmp, pool.pixelsFor(bmp.width * bmp.height)))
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
