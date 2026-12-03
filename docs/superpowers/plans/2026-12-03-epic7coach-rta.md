# 에픽코치 실시간 아레나(RTA) 라이브 드래프트 도우미 구현 계획 (1단계)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 앱 하단에 `에픽코치` 탭을 추가하고, 시작 시 가상 화면을 폰 물리 가로 해상도로 전환(중지 시 720p 자동 복귀)하며, 이메일·WebView 하이브리드 로그인/세팅, 영웅 394명 카탈로그 캐시·초상화 벡터 매칭, 에픽코치 추천 Top 5 + 승률 패널 및 수동 슬롯 교정까지 1단계 기능을 구현·검증한다.

**Architecture:** MaaFramework Python 에이전트를 거치지 않고 호스트 앱 Kotlin(`host-overlay/.../epiccoach/`) 안에서 완결한다. `PrivilegedServicePort`로 `setVirtualDisplayResolution`과 `captureFrameJpeg(80)`을 직접 호출하고, `OkHttpClient` + `kotlinx.serialization`으로 `https://epic7coach.com/api/*`와 통신하며, `AppRoot.kt`의 기존 `movableContentOf` 미리보기를 `작업` 탭과 배타 공유한다. 호스트 원본 수정은 최소 패치 `0005-eab-epiccoach.patch` 한 파일로 격리한다.

**Tech Stack:** Kotlin, Jetpack Compose Material3, OkHttp 4, kotlinx.serialization, Coroutines/StateFlow, Koin, Android WebView, JUnit 4 + MockK + kotlinx-coroutines-test.

## Global Constraints

- 게임에 자동 터치 입력 0회(읽기 전용), 메모리/패킷 변조 없음.
- 시작 시 가상 화면을 폰 물리 가로 해상도(`max(w,h) × min(w,h)`, 기기 `densityDpi`)로 전환하고, 중지·오류·작업 탭 자동화 시작 시 무조건 `1280×720 @ 240dpi`로 복귀.
- 기존 자동화 스크립트(게임 실행·비밀상점·펭귄런·차원탐사) 동작과 속도에 영향 0.
- `tools/check_korean_overlay.py`를 깨지 않도록 전용 문자열은 `host-overlay/app/src/main/res/values/eab_epiccoach_strings.xml`에 분리.
- Google OAuth WebView 차단(`disallowed_useragent`)을 User-Agent 위조로 우회하지 않고, 이메일 로그인 + WebView 공식 페이지 + Chrome/토큰 연동 안내로 정직하게 지원.
- 새 Gradle 외부 의존성을 추가하지 않는다(호스트에 이미 포함된 `okhttp`, `kotlinx.serialization`, `koin`, `mockk`, `junit`만 사용).
- 커밋·푸시는 사용자 요청 전까지 하지 않는다.

---

### Task 1: 도메인 모델 · 드래프트 상태 머신 · API DTO (`DraftModels.kt`)

**Files:**
- Create: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/DraftModels.kt`
- Test: `host-overlay/app/src/test/java/com/aliothmoon/maafw/epiccoach/DraftModelsTest.kt`

**Interfaces:**
- Produces:
  - `HeroInfo(code, name, nameKo, star, role, attribute, icon)`
  - `ModelInfo(key, label, group, available, elite)`
  - `QuotaInfo(dailyLimit, usedToday, remainingToday, isLimited)`
  - `DraftSlotKind` (`ALLY_PREBAN`, `ENEMY_PREBAN`, `ALLY_PICK`, `ENEMY_PICK`, `ALLY_FINAL_BAN`, `ENEMY_FINAL_BAN`)
  - `SlotRef(kind: DraftSlotKind, index: Int)`
  - `DraftPhase` (`PREBAN`, `PICK`, `FINAL_BAN`, `COMPLETE`)
  - `DraftState` with `inferStep(): DraftStepInfo`, `withSlot(ref, code, lock)`, `signature()`, `isWinProbabilityReady()`
  - `RecommendRequest`, `RecommendResponse`, `RecommendedHero`, `WinProbabilityRequest`, `WinProbabilityResponse`, `BootstrapResponse`, `EmailLoginRequest`, `EmailLoginResponse`, `UserProfileResponse`
  - `DraftRequestBuilder.buildRecommendRequest(state, modelKey, rosterMode, prebanEnabled, k): RecommendRequest`
  - `DraftRequestBuilder.buildWinProbabilityRequest(state): WinProbabilityRequest?`
  - `HangulSearch.matches(hero: HeroInfo, query: String): Boolean` (한글·초성·영문·코드 검색)

- [ ] **Step 1: Write failing JVM unit test (`DraftModelsTest.kt`)**
  - Test `inferStep()` for:
    - First pick (`myFirstPick = true`): 0 picks → `PICK`, `actor = "me"`, `globalStep = 1`; 1 ally + 0 enemy → `actor = "enemy"`, `globalStep = 2`; 1 ally + 2 enemy → `actor = "me"`, `globalStep = 4`; 5 ally + 5 enemy → `FINAL_BAN`, `actor = "me"`, `globalStep = null`; with both final bans → `COMPLETE`.
    - Second pick (`myFirstPick = false`): 0 picks → `actor = "enemy"`, `globalStep = 1`; 0 ally + 1 enemy → `actor = "me"`, `globalStep = 2`.
  - Test `buildRecommendRequest()` produces exact JSON keys (`my_first_pick`, `blue_picks`, `red_picks`, `blue_bans`, `red_bans`, `phase`, `actor`, `global_step`, `k`, `model_key`, `model_tier`, `model_version`, `roster_mode`, `preban_recommendation_enabled`).
  - Test `buildWinProbabilityRequest()` returns `null` until 2+2 prebans, 5+5 picks, and both final bans are set, and excludes each side's banned hero from the 4-hero `ally_team` / `enemy_team`.
  - Test `HangulSearch.matches()` matches full Korean (`아비게일`), Chosung (`ㅇㅂㄱㅇ`), English (`abigail`), and code (`c1144`).
- [ ] **Step 2: Run `:app:testDebugUnitTest --tests "*.DraftModelsTest"` to confirm compile fail (TDD red)**
- [ ] **Step 3: Implement `DraftModels.kt`**
- [ ] **Step 4: Run `:app:testDebugUnitTest --tests "*.DraftModelsTest"` and verify PASS**

---

### Task 2: 와이드 폰 레이아웃 (`DraftLayoutConfig.kt`) · 초상화 매처 (`PortraitMatcher.kt`) · 2프레임 안정화 (`DraftStabilizer.kt`)

**Files:**
- Create: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/DraftLayoutConfig.kt`
- Create: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/PortraitMatcher.kt`
- Create: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/DraftStabilizer.kt`
- Test: `host-overlay/app/src/test/java/com/aliothmoon/maafw/epiccoach/RecognitionCoreTest.kt`

**Interfaces:**
- Consumes: `DraftSlotKind`, `SlotRef`, `DraftState` (Task 1)
- Produces:
  - `NormalizedRect(x, y, w, h)` + `AnchorMode` (`LEFT`, `CENTER`, `RIGHT`) + `SlotSpec(ref, anchor, offsetXRatioH, yRatioH, sizeRatioH)`
  - `PixelRect(left, top, right, bottom)`
  - `DraftLayoutConfig.resolveSlots(width: Int, height: Int): Map<SlotRef, PixelRect>`
  - `PortraitMatcher.extractVector(argb: IntArray, width: Int, height: Int): FloatArray?` (returns `null` when empty/low-energy)
  - `PortraitMatcher.indexHero(code: String, vector: FloatArray)` / `match(argb, w, h): MatchResult?` (`code`, `score`, `margin`)
  - `DraftStabilizer(requiredFrames: Int = 2)`: `observe(frameHits: Map<SlotRef, String?>, current: DraftState): DraftState`, `reset()`

- [ ] **Step 1: Write failing JVM unit tests (`RecognitionCoreTest.kt`)**
  - `DraftLayoutConfig`: on 16:9 (`1920×1080`) and 20:9 (`2400×1080`), left slots stay left-anchored, center preban slots stay centered around `width / 2`, right slots stay right-anchored inside bounds, and all slot rectangles have identical square height scaling (`sizeRatioH * height`).
  - `PortraitMatcher`: indexing synthetic multi-pattern circular portraits distinguishes exact hero even with brightness/contrast shift and border noise; returns `null` for uniform/empty slots; rejects ambiguous ties below margin.
  - `DraftStabilizer`: single-frame hit does NOT update `DraftState`; 2 consecutive identical frames DO update `DraftState`; manually locked slot in `DraftState.lockedSlots` is NEVER overwritten by automatic observations; `reset()` clears pending streaks.
- [ ] **Step 2: Run `:app:testDebugUnitTest --tests "*.RecognitionCoreTest"` (TDD red)**
- [ ] **Step 3: Implement `DraftLayoutConfig.kt`, `PortraitMatcher.kt`, `DraftStabilizer.kt`**
- [ ] **Step 4: Run `:app:testDebugUnitTest --tests "*.RecognitionCoreTest"` and verify PASS**

---

### Task 3: 에픽코치 API 클라이언트 (`EpicCoachApiClient.kt`) & 로컬 저장소 (`EpicCoachStore.kt`)

**Files:**
- Create: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/EpicCoachApiClient.kt`
- Create: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/EpicCoachStore.kt`
- Test: `host-overlay/app/src/test/java/com/aliothmoon/maafw/epiccoach/EpicCoachApiClientTest.kt`

**Interfaces:**
- Consumes: Task 1 DTOs
- Produces:
  - `ApiResult<T>` (`Success(data)`, `AuthExpired(message)`, `RateLimited(message, blockedUntilMs)`, `Failure(statusCode, message)`)
  - `EpicCoachApiClient(httpClient: OkHttpClient, baseUrl: String = "https://epic7coach.com", clockMs: () -> Long)`
    - `fetchBootstrap(token: String?): ApiResult<BootstrapResponse>`
    - `loginWithEmail(email: String, password: String): ApiResult<EmailLoginResponse>`
    - `fetchMe(token: String): ApiResult<UserProfileResponse>`
    - `recommend(token: String?, request: RecommendRequest): ApiResult<RecommendResponse>`
    - `winProbability(token: String?, request: WinProbabilityRequest): ApiResult<WinProbabilityResponse>`
    - `downloadBytes(pathOrUrl: String): ByteArray?`
  - `EpicCoachSettings(sessionToken, userEmail, modelKey, rosterMode, prebanRecommendationEnabled, recommendK, autoRecognizeEnabled)`
  - `EpicCoachStore(context: Context)`: load/save `EpicCoachSettings`, read/write cached `bootstrap.json`, read/write `icons/<code>.png`.

- [ ] **Step 1: Write failing JVM unit tests (`EpicCoachApiClientTest.kt`) using OkHttp Interceptor mock**
  - Sends `Authorization: Bearer <token>` and `X-E7-Client-Trace-ID` when token present; omits `Authorization` when anonymous.
  - Parses `/api/bootstrap`, `/api/auth/email/login`, `/api/recommend`, `/api/draft/win-probability`.
  - Handles `401` → `ApiResult.AuthExpired`.
  - Handles `403`/`429` with `blocked_until` → returns `ApiResult.RateLimited` and short-circuits subsequent `/api/recommend` calls until `blockedUntilMs` passes.
- [ ] **Step 2: Run `:app:testDebugUnitTest --tests "*.EpicCoachApiClientTest"` (TDD red)**
- [ ] **Step 3: Implement `EpicCoachApiClient.kt` and `EpicCoachStore.kt`**
- [ ] **Step 4: Run `:app:testDebugUnitTest --tests "*.EpicCoachApiClientTest"` and verify PASS**

---

### Task 4: 해상도 전환 · 캡처 · 실시간 인식 컨트롤러 (`EpicCoachController.kt`)

**Files:**
- Create: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/EpicCoachController.kt`
- Test: `host-overlay/app/src/test/java/com/aliothmoon/maafw/epiccoach/EpicCoachControllerTest.kt`

**Interfaces:**
- Consumes: Tasks 1–3, `PrivilegedServicePort`, `DisplayResolution`, `screenSize`
- Produces:
  - `EpicCoachUiState`: `running`, `activeResolution: DisplayResolution?`, `settings`, `catalogReady`, `catalogCount`, `catalogSyncing`, `availableModels`, `quota`, `draftState`, `recommendations: List<RecommendedHero>`, `winProbability: WinProbabilityResponse?`, `loadingRecommend`, `statusMessage`, `errorMessage`, `authExpired`
  - `EpicCoachController`: `uiState: StateFlow<EpicCoachUiState>`, `start(isTasksBusy: Boolean)`, `stop()`, `newMatch()`, `setFirstPick(firstPick: Boolean)`, `setSlotManually(ref: SlotRef, heroCode: String?)`, `clearSlotLock(ref: SlotRef)`, `loginWithEmail(email, password)`, `applySessionToken(token: String?)`, `logout()`, `updateSettings(...)`, `refreshCatalog(forceIcons: Boolean = false)`, `heroIconFile(code: String): File`, `requestRecommendationNow()`

- [ ] **Step 1: Write failing JVM unit tests (`EpicCoachControllerTest.kt`) with MockK**
  - `start(isTasksBusy = true)` rejects without calling `setVirtualDisplayResolution`.
  - `start(isTasksBusy = false)` connects privileged service, calls `setVirtualDisplayResolution(2400, 1080, 420)` (landscape native), calls `startVirtualDisplay()`, and sets `uiState.activeResolution = DisplayResolution(2400, 1080)`.
  - `stop()` cancels capture loop, calls `setVirtualDisplayResolution(1280, 720, 240)` and sets `uiState.activeResolution = null` and `running = false`.
  - If `startVirtualDisplay()` fails (returns `-1`), `start()` rolls back `setVirtualDisplayResolution(1280, 720, 240)` and clears `activeResolution`.
  - `setSlotManually()` updates `draftState`, locks the slot, and triggers `/api/recommend` once; calling again with same signature does NOT re-call `/api/recommend`.
- [ ] **Step 2: Run `:app:testDebugUnitTest --tests "*.EpicCoachControllerTest"` (TDD red)**
- [ ] **Step 3: Implement `EpicCoachController.kt`**
- [ ] **Step 4: Run `:app:testDebugUnitTest --tests "*.EpicCoachControllerTest"` and verify PASS**

---

### Task 5: Compose UI (`EpicCoachScreen`, `EpicCoachOptionsSheet`, `EpicCoachWebViewDialog`, `HeroPickerSheet`) & 리소스

**Files:**
- Create: `host-overlay/app/src/main/res/values/eab_epiccoach_strings.xml`
- Create: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/HeroPickerSheet.kt`
- Create: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/EpicCoachWebViewDialog.kt`
- Create: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/EpicCoachOptionsSheet.kt`
- Create: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/EpicCoachScreen.kt`

**Interfaces:**
- Consumes: `EpicCoachController`, `EpicCoachUiState`, `HeroInfo`, `DraftState`, `HangulSearch`
- Produces: `@Composable fun EpicCoachScreen(controller, tasksBusy, previewContent, previewSurfaceReady, onEnterFullscreen, modifier)`

- [ ] **Step 1: Create `eab_epiccoach_strings.xml` (`nav_epiccoach` = "에픽코치")**
- [ ] **Step 2: Implement `HeroPickerSheet.kt`** — ModalBottomSheet with search TextField (Korean + Chosung + English), "비우기" button, lazy grid of hero icons + names.
- [ ] **Step 3: Implement `EpicCoachWebViewDialog.kt`** — Dialog hosting Android `WebView` for `https://epic7coach.com`, supporting `onCreateWindow` popup, injecting saved `e7_google_session_token`, syncing token back via `evaluateJavascript` on page finish / close, and surfacing a clear hint if Google blocks embedded WebView (`disallowed_useragent`).
- [ ] **Step 4: Implement `EpicCoachOptionsSheet.kt`** — Login status + quota card, Email/Password login form, `[공식 사이트 열기 (Google 로그인 · 로스터 · 프리밴)]` button, expandable `[세션 토큰 직접 붙여넣기 / Chrome 열기]` fallback, Model selector, Roster mode selector, Preban recommendation switch, Auto-recognition switch, Catalog cache status & sync button.
- [ ] **Step 5: Implement `EpicCoachScreen.kt`** — Shared preview area (aspect-ratio aware + fullscreen button), `[시작/중지]` · `[새 판]` · `[옵션]` controls, First/Second pick toggle + phase badge, interactive Preban (2+2) / Ally (5) / Enemy (5) / Final Ban (1+1) chips (tap → `HeroPickerSheet`), Top 5 Recommendation cards (icon + name + percentage bar), Win Probability bar, status/error banners.

---

### Task 6: 호스트 패치 (`0005-eab-epiccoach.patch`) · 빌드 스크립트 · 전체 테스트 & APK 빌드 검증

**Files:**
- Create: `host-overlay/patches/0005-eab-epiccoach.patch`
- Modify: `scripts/build_android.sh` (`restore_host` + `STATE` hash)
- Modify: `tests/test_host_patches.py` (add 5th patch assertions)
- Modify: `resource-project/interface.json`, `README.md` (version `v0.3.0`)
- Modify (docs): `docs/BUILD.md`, `docs/SPECIFICATION.md`, `docs/TEST_REPORT.md`

- [ ] **Step 1: Generate clean `0005-eab-epiccoach.patch` against MaaFwApp with patches `0001..0004` applied**
  - `AppRoot.kt`: add `EpicCoach(R.string.nav_epiccoach, Icons.Outlined.AutoAwesome, Icons.Filled.AutoAwesome)` to `TopDestination`, inject `epicCoachController: EpicCoachController = koinInject()`, use `effectivePreviewResolution = epicCoachState.activeResolution ?: state.previewResolution`, gate `previewContent` exclusively between `Tasks` and `EpicCoach` pages (`beyondViewportPageCount = 1` safe!), render `EpicCoachScreen`, and auto-stop EpicCoach if `SessionIntent.Start` is triggered while EpicCoach is running.
  - `ViewModelModule.kt`: register `single { EpicCoachController(androidContext(), get(), get(), get(named<AppCoroutineScope>())) }`.
- [ ] **Step 2: Update `scripts/build_android.sh`** so `restore_host` cleans `epiccoach/` & `eab_epiccoach_strings.xml` and `STATE` hashes all `host-overlay/` files.
- [ ] **Step 3: Update `tests/test_host_patches.py` to test `0005-eab-epiccoach.patch` (all 5 patches apply cleanly in order to host checkout copy).**
- [ ] **Step 4: Run Gradle JVM unit tests (`:app:testDebugUnitTest --tests "com.aliothmoon.maafw.epiccoach.*"`) with patches + overlay applied, verifying 100% PASS.**
- [ ] **Step 5: Run Python test suite (`tests/test_host_patches.py`, `tests/test_build_script.py`, `tests/test_resources.py`, `tests/test_readme.py`) and verify PASS.**
- [ ] **Step 6: Run `bash scripts/build_android.sh --release` and `bash scripts/build_android.sh` (debug) and verify both APKs build cleanly with R8 keep checks, Korean overlay check, and zero APK waste.**

### Task 7: 감사 수정 — 멈춤 위험·상태 고착·토큰·부하 (2026-12-03, 사용자: "결함·오류·멈출 만한 여지·부하 살펴봐봐")

설계: `docs/superpowers/specs/2026-12-03-epic7coach-rta-design.md` §5 (표 15줄).

**Files:**
- Modify: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/EpicCoachController.kt` (전부 다시 씀)
- Modify: `EpicCoachApiClient.kt`, `EpicCoachStore.kt`, `PortraitMatcher.kt`, `EpicCoachWebViewDialog.kt`, `EpicCoachScreen.kt`
- Create: `ReusableFrameBuffers.kt`, `WebViewTokenBridge.kt`
- Modify: `host-overlay/patches/0005-eab-epiccoach.patch` (`/tmp/eab-scratch/make-patch-0005.py`로 다시 만듦: `AppRoot`는 해상도만 구독, `SessionViewModel.start()`가 시작 보호, `ViewModelModule`에 `runnerPort`)
- Modify (tests): `EpicCoachControllerTest.kt`(20개로 다시 씀), `EpicCoachApiClientTest.kt`(+4), 새 `EpicCoachStoreTest.kt`(7), `PortraitMatcherIndexTest.kt`(3), `WebViewTokenBridgeTest.kt`(4), 공용 `TestPortraits.kt`; `tests/test_host_patches.py`(17개)

- [x] **Step 1: RED.** 새 동작의 테스트를 먼저 쓰고 현재 코드에서 실패하는 것을 본다(50개 중 31개 실패 — 먼저 49개 중 30개, 화면 전환 중 시작된 스크립트 1개 더).
- [x] **Step 2: 권한 서비스 호출은 전부 시간 제한**(`callOrRestart`): 시작·중지·롤백·캡처. 걸린 호출은 롤백으로 끝나고 깃발이 남지 않는다.
- [x] **Step 3: 720p 복귀 뒤 게임을 다시 올린다.** 해상도 변경은 가상 화면을 다시 만들어 게임을 끝낸다. 열려 있던 화면이면 살림을 확인하고 `moveAppToVirtualDisplay`. 실패한 시작도 같은 길로 되돌린다.
- [x] **Step 4: 모든 스크립트 시작 경로에서 먼저 멈춘다.** 작업 탭 감싸기를 걷어내고 `SessionViewModel.start()`에 둔다(플로팅 창·"그래도 시작" 대화상자 포함). 컨트롤러는 러너 단계와 권한 서비스 상태를 감시해 스스로 물러난다.
- [x] **Step 5: 겹친 추천 요청.** API 클라이언트를 취소 가능한 `suspend`로, 컨트롤러는 세대 번호. `loadingRecommend`·`catalogSyncing`·`loggingIn`은 `finally`.
- [x] **Step 6: 토큰.** `OptionSecretCipher`로 봉인, 설정 읽기·쓰기는 IO, 생성자는 디스크를 건드리지 않음. WebView는 열려 있는 동안 토큰을 읽고 문자열은 JSON 인용.
- [x] **Step 7: 부하.** 색인은 처음 시작할 때, 다운로드 4개씩·디코딩 한 줄로, 깨진 아이콘은 보관하지 않음, 프레임 버퍼 재사용, 매처 플랫 인덱스, 루트는 해상도만 구독, 호출별 전체 시간 제한, 설정 변경은 요청이 바뀔 때만.
- [x] **Step 8: GREEN.** Kotlin 50개, `tests/test_host_patches.py` 17개, 표준 라이브러리 651개 통과; 릴리스·디버그 APK 빌드.
- [ ] **Step 9: 실기기 확인(폰 연결 필요).** 시작·중지·중지 뒤 720p 화면에 게임 복귀, 플로팅 창에서 스크립트 시작 시 먼저 멈추는지, WebView 로그인, 프레임 재사용.
