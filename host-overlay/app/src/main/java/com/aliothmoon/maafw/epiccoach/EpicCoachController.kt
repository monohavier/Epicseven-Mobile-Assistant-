package com.aliothmoon.maafw.epiccoach

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import com.aliothmoon.maafw.constant.DefaultDisplayConfig
import com.aliothmoon.maafw.domain.RunMode
import com.aliothmoon.maafw.privileged.DISPLAY_CALL_TIMEOUT_MS
import com.aliothmoon.maafw.privileged.PrivilegedServicePort
import com.aliothmoon.maafw.privileged.START_DISPLAY_TIMEOUT_MS
import com.aliothmoon.maafw.privileged.ServiceConnectResult
import com.aliothmoon.maafw.runner.DisplayResolution
import com.aliothmoon.maafw.runner.screenSize
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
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

class EpicCoachController(
    private val servicePort: PrivilegedServicePort,
    private val apiClient: EpicCoachApiClient,
    private val store: EpicCoachStorePort,
    private val appScope: CoroutineScope,
    private val ioDispatcher: CoroutineDispatcher = Dispatchers.IO,
    private val nativeDisplayProvider: () -> DisplayConfigSpec,
    private val frameDecoder: (ByteArray) -> DecodedFrame? = ::decodeAndroidBitmap,
    private val layoutConfig: DraftLayoutConfig = DraftLayoutConfig.default(),
    private val matcher: PortraitMatcher = PortraitMatcher(),
    private val stabilizer: DraftStabilizer = DraftStabilizer(requiredFrames = 2),
    private val captureIntervalMs: Long = 600L,
) {
    constructor(
        context: Context,
        servicePort: PrivilegedServicePort,
        httpClient: OkHttpClient,
        appScope: CoroutineScope,
    ) : this(
        servicePort = servicePort,
        apiClient = EpicCoachApiClient(httpClient),
        store = EpicCoachStore(context),
        appScope = appScope,
        nativeDisplayProvider = { readLandscapeNativeDisplay(context) },
    )

    private val displayLock = Mutex()
    private var captureJob: Job? = null
    private var recommendJob: Job? = null
    private var catalogJob: Job? = null
    private var lastRequestedRecommendKey: String? = null
    private var lastRequestedWinProbKey: String? = null

    private val _uiState = MutableStateFlow(
        EpicCoachUiState(settings = store.loadSettings()),
    )
    val uiState: StateFlow<EpicCoachUiState> = _uiState.asStateFlow()

    val isRunning: Boolean get() = _uiState.value.running

    init {
        loadCachedCatalogAsync()
    }

    private fun loadCachedCatalogAsync() {
        appScope.launch(ioDispatcher) {
            val cached = store.loadBootstrapCache()
            if (cached != null) {
                applyBootstrap(cached)
                indexCachedIcons(cached.heroes)
            }
        }
    }

    fun ensureCatalogLoaded() {
        val current = _uiState.value
        if (current.heroes.isEmpty() && !current.catalogSyncing) {
            refreshCatalog(forceIcons = false)
        }
    }

    fun start(isTasksBusy: Boolean) {
        if (isTasksBusy) {
            _uiState.update {
                it.copy(errorMessage = "작업 탭에서 실행 중인 자동화 스크립트를 먼저 중지해 주세요.")
            }
            return
        }
        appScope.launch(ioDispatcher) {
            displayLock.withLock {
                if (_uiState.value.running || _uiState.value.switchingDisplay) return@withLock
                _uiState.update { it.copy(switchingDisplay = true, errorMessage = null, statusMessage = "원본 해상도 가상 화면을 준비하고 있습니다…") }

                val connect = servicePort.connect()
                if (connect !is ServiceConnectResult.Connected) {
                    _uiState.update {
                        it.copy(
                            switchingDisplay = false,
                            statusMessage = null,
                            errorMessage = "Shizuku/권한 서비스가 연결되지 않았습니다. 홈 탭에서 권한을 먼저 허용해 주세요.",
                        )
                    }
                    return@withLock
                }
                val service = servicePort.serviceOrNull()
                if (service == null) {
                    _uiState.update {
                        it.copy(switchingDisplay = false, statusMessage = null, errorMessage = "특권 서비스에 연결할 수 없습니다.")
                    }
                    return@withLock
                }

                val spec = nativeDisplayProvider()
                val landscapeW = maxOf(spec.width, spec.height).coerceAtLeast(DEFAULT_720P_W)
                val landscapeH = minOf(spec.width, spec.height).coerceAtLeast(DEFAULT_720P_H)
                val dpi = spec.dpi.coerceIn(160, 640)

                val startedOk = try {
                    val modeOk = servicePort.callOrRestart(service, "setVirtualDisplayMode", DISPLAY_CALL_TIMEOUT_MS) {
                        it.setVirtualDisplayMode(RunMode.BACKGROUND.displayMode)
                    }
                    if (!modeOk) {
                        throw IllegalStateException("백그라운드 가상 화면 모드로 전환하지 못했습니다.")
                    }
                    servicePort.callOrRestart(service, "setVirtualDisplayResolution", DISPLAY_CALL_TIMEOUT_MS) {
                        it.setVirtualDisplayResolution(landscapeW, landscapeH, dpi)
                    }
                    val displayId = servicePort.callOrRestart(service, "startVirtualDisplay", START_DISPLAY_TIMEOUT_MS) {
                        it.startVirtualDisplay()
                    }
                    if (displayId == DefaultDisplayConfig.DISPLAY_NONE) {
                        throw IllegalStateException("원본 해상도 가상 화면(${landscapeW}×${landscapeH})을 시작하지 못했습니다.")
                    }
                    moveEpicSevenToVirtualDisplay(service)
                    true
                } catch (e: CancellationException) {
                    restore720pInternal()
                    throw e
                } catch (e: Exception) {
                    Timber.w(e, "EpicCoach start failed; rolling back to 720p")
                    restore720pInternal()
                    _uiState.update {
                        it.copy(
                            running = false,
                            switchingDisplay = false,
                            activeResolution = null,
                            statusMessage = null,
                            errorMessage = e.message ?: "가상 화면 전환에 실패해 720p로 복구했습니다.",
                        )
                    }
                    false
                }

                if (!startedOk) return@withLock

                stabilizer.reset()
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
                launchCaptureLoop()
            }
        }
    }

    fun stop() {
        appScope.launch(ioDispatcher) {
            stopAndRestore720p()
        }
    }

    suspend fun stopAndRestore720p() {
        displayLock.withLock {
            captureJob?.cancel()
            captureJob = null
            val wasRunning = _uiState.value.running || _uiState.value.activeResolution != null
            _uiState.update { it.copy(running = false, switchingDisplay = wasRunning) }
            try {
                if (wasRunning) {
                    restore720pInternal()
                }
            } finally {
                stabilizer.reset()
                _uiState.update {
                    it.copy(
                        running = false,
                        switchingDisplay = false,
                        activeResolution = null,
                        statusMessage = if (wasRunning) "중지됨 — 가상 화면이 720p로 복귀했습니다" else it.statusMessage,
                    )
                }
            }
        }
    }

    private suspend fun restore720pInternal() {
        val service = servicePort.serviceOrNull() ?: return
        runCatching {
            servicePort.callOrRestart(service, "setVirtualDisplayResolution", DISPLAY_CALL_TIMEOUT_MS) {
                it.setVirtualDisplayResolution(DEFAULT_720P_W, DEFAULT_720P_H, DEFAULT_720P_DPI)
            }
        }.onFailure { Timber.w(it, "Failed to restore 720p virtual display") }
    }

    private fun moveEpicSevenToVirtualDisplay(service: com.aliothmoon.maafw.RemoteService) {
        runCatching {
            val pkg = EPIC7_PACKAGES.firstOrNull { service.isPackageInstalled(it) } ?: return
            if (!service.isAppOnVirtualDisplay(pkg)) {
                service.moveAppToVirtualDisplay(pkg)
            }
        }.onFailure { Timber.d(it, "moveEpicSevenToVirtualDisplay skipped") }
    }

    private fun launchCaptureLoop() {
        captureJob?.cancel()
        captureJob = appScope.launch(ioDispatcher) {
            while (isActive && _uiState.value.running) {
                if (_uiState.value.settings.autoRecognizeEnabled && matcher.indexedCount() > 0) {
                    runCatching { recognizeOneFrame() }
                        .onFailure { Timber.d(it, "EpicCoach capture tick skipped") }
                }
                delay(captureIntervalMs)
            }
        }
    }

    private fun recognizeOneFrame() {
        val service = servicePort.serviceOrNull() ?: return
        val jpeg = service.captureFrameJpeg(CAPTURE_JPEG_QUALITY) ?: return
        val frame = frameDecoder(jpeg) ?: return
        val slots = layoutConfig.resolveSlots(frame.width, frame.height)
        if (slots.isEmpty()) return

        val hits = LinkedHashMap<SlotRef, String?>(slots.size)
        for ((ref, rect) in slots) {
            val crop = cropArgb(frame, rect) ?: continue
            val match = matcher.match(crop, rect.width, rect.height)
            hits[ref] = match?.code
        }
        val before = _uiState.value.draftState
        val after = stabilizer.observe(hits, before)
        if (after != before) {
            _uiState.update { it.copy(draftState = after) }
            triggerRemoteEvaluation(after)
        }
    }

    fun newMatch() {
        stabilizer.reset()
        lastRequestedRecommendKey = null
        lastRequestedWinProbKey = null
        _uiState.update {
            it.copy(
                draftState = DraftState(myFirstPick = it.draftState.myFirstPick),
                recommendations = emptyList(),
                winProbability = null,
                errorMessage = null,
            )
        }
    }

    fun setFirstPick(firstPick: Boolean) {
        val next = _uiState.value.draftState.copy(myFirstPick = firstPick, firstPickLocked = true)
        _uiState.update { it.copy(draftState = next) }
        triggerRemoteEvaluation(next)
    }

    fun setSlotManually(ref: SlotRef, heroCode: String?) {
        val next = _uiState.value.draftState.withSlot(ref, heroCode, lock = true)
        _uiState.update { it.copy(draftState = next, errorMessage = null) }
        triggerRemoteEvaluation(next)
    }

    fun clearSlotLock(ref: SlotRef) {
        _uiState.update { it.copy(draftState = it.draftState.unlockSlot(ref)) }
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
            _uiState.update { it.copy(loggingIn = true, errorMessage = null) }
            when (val res = apiClient.loginWithEmail(email, password)) {
                is ApiResult.Success -> {
                    val token = res.data.sessionToken.trim()
                    if (token.isEmpty()) {
                        _uiState.update { it.copy(loggingIn = false, errorMessage = "서버에서 세션 토큰을 받지 못했습니다.") }
                        return@launch
                    }
                    val label = res.data.user?.email?.ifBlank { res.data.user.name }.orEmpty().ifBlank { email.trim() }
                    val updated = _uiState.value.settings.copy(sessionToken = token, userLabel = label)
                    store.saveSettings(updated)
                    _uiState.update {
                        it.copy(
                            settings = updated,
                            loggingIn = false,
                            authExpired = false,
                            statusMessage = "로그인 완료 ($label)",
                        )
                    }
                    refreshCatalog(forceIcons = false)
                }
                is ApiResult.AuthExpired -> _uiState.update { it.copy(loggingIn = false, errorMessage = "이메일 또는 비밀번호를 확인해 주세요.") }
                is ApiResult.RateLimited -> _uiState.update { it.copy(loggingIn = false, errorMessage = res.message) }
                is ApiResult.Failure -> _uiState.update { it.copy(loggingIn = false, errorMessage = res.message) }
            }
        }
    }

    fun applySessionToken(token: String?) {
        val clean = token?.trim().orEmpty()
        if (clean.isEmpty()) return
        if (clean == _uiState.value.settings.sessionToken && !_uiState.value.authExpired) return
        appScope.launch(ioDispatcher) {
            val profile = apiClient.fetchMe(clean)
            val label = when (profile) {
                is ApiResult.Success -> profile.data.email.ifBlank { profile.data.name }.ifBlank { "로그인됨" }
                is ApiResult.AuthExpired -> {
                    _uiState.update { it.copy(authExpired = true, errorMessage = profile.message) }
                    return@launch
                }
                else -> _uiState.value.settings.userLabel.ifBlank { "세션 연동됨" }
            }
            val updated = _uiState.value.settings.copy(sessionToken = clean, userLabel = label)
            store.saveSettings(updated)
            _uiState.update {
                it.copy(
                    settings = updated,
                    authExpired = false,
                    errorMessage = null,
                    statusMessage = "계정 연동 완료 ($label)",
                )
            }
            refreshCatalog(forceIcons = false)
        }
    }

    fun logout() {
        val updated = _uiState.value.settings.copy(sessionToken = "", userLabel = "", modelKey = "free")
        store.saveSettings(updated)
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
        val next = transform(_uiState.value.settings)
        store.saveSettings(next)
        _uiState.update { it.copy(settings = next) }
        lastRequestedRecommendKey = null
        if (_uiState.value.draftState.allyPicks.any { it != null } || _uiState.value.draftState.enemyPicks.any { it != null }) {
            triggerRemoteEvaluation(_uiState.value.draftState)
        }
    }

    fun heroIconFile(code: String): File = store.iconFile(code)

    fun refreshCatalog(forceIcons: Boolean = false) {
        catalogJob?.cancel()
        catalogJob = appScope.launch(ioDispatcher) {
            _uiState.update { it.copy(catalogSyncing = true) }
            val token = _uiState.value.settings.sessionToken.ifBlank { null }
            when (val res = apiClient.fetchBootstrap(token)) {
                is ApiResult.Success -> {
                    val data = res.data
                    store.saveBootstrapCache(data)
                    applyBootstrap(data)
                    downloadAndIndexIcons(data.heroes, forceIcons)
                    _uiState.update { it.copy(catalogSyncing = false) }
                }
                is ApiResult.AuthExpired -> {
                    _uiState.update { it.copy(catalogSyncing = false, authExpired = true, errorMessage = res.message) }
                }
                is ApiResult.RateLimited -> {
                    _uiState.update { it.copy(catalogSyncing = false, errorMessage = res.message) }
                }
                is ApiResult.Failure -> {
                    _uiState.update { it.copy(catalogSyncing = false, errorMessage = "영웅 카탈로그 동기화 실패: ${res.message}") }
                }
            }
        }
    }

    private fun applyBootstrap(data: BootstrapResponse) {
        val byCode = data.heroes.associateBy { it.code.lowercase() }
        val availableKeys = data.availableModels.filter { it.available }.map { it.key }.toSet()
        var nextSettings = _uiState.value.settings
        if (availableKeys.isNotEmpty() && nextSettings.modelKey !in availableKeys) {
            nextSettings = nextSettings.copy(modelKey = data.availableModels.firstOrNull { it.available }?.key ?: "free")
            store.saveSettings(nextSettings)
        }
        _uiState.update {
            it.copy(
                settings = nextSettings,
                effectiveTier = data.effectiveTier,
                heroes = data.heroes,
                heroByCode = byCode,
                availableModels = data.availableModels,
                quota = data.recommendQuota,
            )
        }
    }

    private fun indexCachedIcons(heroes: List<HeroInfo>) {
        var count = 0
        for (hero in heroes) {
            val bytes = store.readIconBytes(hero.code) ?: continue
            val decoded = frameDecoder(bytes) ?: continue
            val vec = matcher.extractVector(decoded.pixels, decoded.width, decoded.height) ?: continue
            matcher.indexHero(hero.code.lowercase(), vec)
            count += 1
        }
        _uiState.update { it.copy(indexedHeroCount = count) }
    }

    private suspend fun downloadAndIndexIcons(heroes: List<HeroInfo>, forceIcons: Boolean) {
        val gate = Semaphore(ICON_DOWNLOAD_CONCURRENCY)
        withContext(ioDispatcher) {
            heroes.map { hero ->
                async {
                    val code = hero.code.lowercase()
                    val existing = if (forceIcons) null else store.readIconBytes(code)
                    val bytes = existing ?: run {
                        if (hero.icon.isBlank()) return@async
                        gate.withPermit {
                            apiClient.downloadBytes(hero.icon)?.also { store.writeIconBytes(code, it) }
                        }
                    } ?: return@async
                    val decoded = frameDecoder(bytes) ?: return@async
                    val vec = matcher.extractVector(decoded.pixels, decoded.width, decoded.height) ?: return@async
                    matcher.indexHero(code, vec)
                }
            }.awaitAll()
        }
        _uiState.update { it.copy(indexedHeroCount = matcher.indexedCount()) }
    }

    private fun triggerRemoteEvaluation(state: DraftState) {
        val settings = _uiState.value.settings
        val recKey = "${state.signature()}|${settings.modelKey}|${settings.rosterMode}|${settings.prebanRecommendationEnabled}|${settings.recommendK}"
        val wpReq = DraftRequestBuilder.buildWinProbabilityRequest(state)
        val wpKey = wpReq?.let { state.signature() }

        val needRecommend = state.inferStep().phase != DraftPhase.COMPLETE && recKey != lastRequestedRecommendKey
        val needWinProb = wpReq != null && wpKey != lastRequestedWinProbKey
        if (!needRecommend && !needWinProb) return

        if (needRecommend) lastRequestedRecommendKey = recKey
        if (needWinProb) lastRequestedWinProbKey = wpKey

        recommendJob?.cancel()
        recommendJob = appScope.launch(ioDispatcher) {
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
                    is ApiResult.Success -> {
                        _uiState.update {
                            it.copy(
                                recommendations = res.data.results.take(settings.recommendK),
                                quota = res.data.quota ?: it.quota,
                                errorMessage = null,
                            )
                        }
                    }
                    is ApiResult.AuthExpired -> {
                        _uiState.update { it.copy(authExpired = true, errorMessage = res.message) }
                    }
                    is ApiResult.RateLimited -> {
                        _uiState.update { it.copy(errorMessage = res.message) }
                    }
                    is ApiResult.Failure -> {
                        _uiState.update { it.copy(errorMessage = "추천 조회 실패: ${res.message}") }
                    }
                }
            }

            if (needWinProb) {
                when (val res = apiClient.winProbability(token, wpReq)) {
                    is ApiResult.Success -> {
                        _uiState.update { it.copy(winProbability = res.data) }
                    }
                    is ApiResult.AuthExpired -> {
                        _uiState.update { it.copy(authExpired = true, errorMessage = res.message) }
                    }
                    is ApiResult.RateLimited -> {
                        _uiState.update { it.copy(errorMessage = res.message) }
                    }
                    is ApiResult.Failure -> {
                        _uiState.update { it.copy(errorMessage = "승률 조회 실패: ${res.message}") }
                    }
                }
            }

            _uiState.update { it.copy(loadingRecommend = false) }
        }
    }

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

    companion object {
        const val DEFAULT_720P_W = 1280
        const val DEFAULT_720P_H = 720
        const val DEFAULT_720P_DPI = 240
        private const val CAPTURE_JPEG_QUALITY = 80
        private const val ICON_DOWNLOAD_CONCURRENCY = 8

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
                val pixels = IntArray(bmp.width * bmp.height)
                bmp.getPixels(pixels, 0, bmp.width, 0, 0, bmp.width, bmp.height)
                DecodedFrame(bmp.width, bmp.height, pixels)
            } finally {
                bmp.recycle()
            }
        }
    }
}
