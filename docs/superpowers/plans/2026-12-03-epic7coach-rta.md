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

### Task 8: 재시작 없는 해상도 전환 · 드래프트 화면 판별 (2026-12-03, v0.3.1, 사용자: "처음부터 다시뜨는 문제는 좋은 해결방법 없어? 화면판별방법은 생각해둔거 없고?")

설계: `docs/superpowers/specs/2026-12-03-epic7coach-rta-design.md` §6 (6.1 제자리 리사이즈, 6.2 등록 화면 비교).

**Files:**
- Create: `host-overlay/patches/0006-eab-vd-resize-in-place.patch` (`/tmp/eab-scratch/make-patch-0006.py`로 만듦: 호스트 `VirtualDisplayManager.setResolution`이 제자리 리사이즈를 먼저, 실패하면 `restart()`; 호스트 단위 테스트 3개)
- Create: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/ScreenTemplateGate.kt`
- Modify: `EpicCoachController.kt`(dpi 정책·재생성 토글·화면 게이트·`registerDraftScreen`/`clearDraftScreens`), `EpicCoachStore.kt`(설정 `resizeWithoutRestart`, 등록 화면 파일), `EpicCoachScreen.kt`(카메라 단추·판별 상태 줄), `EpicCoachOptionsSheet.kt`(토글·화면 판별 구절)
- Modify (tests): 새 `ScreenTemplateGateTest.kt`(18), `EpicCoachControllerTest.kt`(+7 → 27), `EpicCoachStoreTest.kt`(+2 → 9), `tests/test_host_patches.py`(+2 → 19)
- Modify: `resource-project/interface.json`, `README.md` (version `v0.3.1`)

- [x] **Step 1: 조사.** `VirtualDisplay.resize(int,int,int)`·`setSurface`는 공개 API다(SDK 37 `android.jar`에 있고 숨은 클래스는 없다). 호스트의 네이티브 캡처는 `AImageReader`라 크기가 다르면 새로 만들어야 한다(`setupNativeCapturer`가 먼저 옛 것을 놓는다). 유니티 기본 매니페스트는 `screenSize|smallestScreenSize`(버전에 따라 `density`도)를 스스로 받는다. scrcpy 4.0의 "flex"도 같은 길이다.
- [x] **Step 2: 호스트 패치.** `changeSizeInUse(재시도 실패 시 재생성)` + `resizeInPlace`(새 면 → `setSurface` → `resize`, 강제 크기 기기는 재적용). 호스트 JVM 테스트 11개(새 3개).
- [x] **Step 3: 게이트 순수 로직.** `ScreenTemplateGate`(12×7 블록·8×8 휘도·코사인 0.85·비율 0.5·최소 16블록·최대 8개·이진 저장). 테스트 18개. 한 가지 배움: 테스트용 노이즈 무늬(`x*K1 xor y*K2 xor seed*K3`의 위 비트)가 씨앗마다 95% 같게 나와 게이트가 아니라 테스트 영상이 문제였다 — 씨앗마다 다른 사인 무늬로 바꿨다.
- [x] **Step 4: 컨트롤러·저장소.** 설정(기본 켬), dpi 정책(`configChanges & CONFIG_DENSITY`), 토글이 꺼지면 `stopVirtualDisplay()` 먼저, 틱마다 게이트 평가(다른 화면이면 안정화 기록을 지우고 건너뜀), 등록(실행 중일 때만, 시간 제한 통로), 지우기, 시작 때 저장된 등록 읽기. 테스트 7개.
- [x] **Step 5: UI.** 화면 바에 카메라 단추(실행 중에만), 상태 줄(일치율 포함), 옵션 시트에 토글과 화면 판별 구절.
- [x] **Step 6: GREEN·빌드.** Kotlin 77개 + 호스트 `VirtualDisplayManagerTest` 11개, `tests/test_host_patches.py` 19개, 표준 라이브러리 653개(228 건너뜀) 통과. 릴리스·디버그 APK v0.3.1 빌드, DEX에서 새 문자열·클래스 확인.
- [ ] **Step 7: 실기기 확인(폰 연결 필요).** 시작·중지 때 게임이 제목 화면으로 돌아가지 않는지, 중지 뒤 720p 화면에서 게임이 그대로인지, 240dpi로 둔 화면의 게임 모습, 미리보기가 제자리 리사이즈 뒤에도 나오는지, 드래프트 화면 등록 뒤 일치율(드래프트 화면과 로비에서), 문턱값 맞추기.

### Task 9: 실제 화면으로 좌표 보정 · 픽 칸 읽기 (2026-12-03, v0.3.1, 사용자: "검색을 통해서 찾을수 있을걸?")

설계: `docs/superpowers/specs/2026-12-03-epic7coach-rta-design.md` §7.

**Files:**
- Delete: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/DraftStabilizer.kt` (2프레임 안정화는 컨트롤러의 줄별 연속 카운트가 대신)
- Modify: `DraftLayoutConfig.kt` (줄 밴드는 높이 기준, `PickCardReader` — 빈 슬롯 투표로 열을 찾고 그 안에서 줄마다 카드/빈 슬롯), `DraftModels.kt` (`unknownPicks`), `EpicCoachController.kt` (읽기 경로·연속 카운트·열 기억·미입력 픽이 있는 동안 요청 보류·등록 없으면 투표 둘 이상), `EpicCoachScreen.kt` ("픽됨 · 탭해서 선택" 강조·상태 줄에 빈 칸 수), `EpicCoachOptionsSheet.kt` (설명 문구)
- Modify (tests): 새 `PickCardReaderTest.kt`(12)와 `TestDraftFrames.kt`(합성 드래프트 화면·로비), `RecognitionCoreTest.kt`(줄 밴드 2개 + 매처), `DraftModelsTest.kt`(+1 → 6), `EpicCoachControllerTest.kt`(인식 테스트를 카드 읽기 8개로 다시 씀 → 33)
- Modify (docs): 설계 §2·§3.3·§4·§6.2·§7, `docs/TEST_REPORT.md`, `docs/SPECIFICATION.md`, `docs/BUILD.md`, `README.md`

- [x] **Step 1: 이미지 확보.** 유튜브 검색 → 썸네일 56장, 이미지 검색 172장(각각 새 빈 디렉터리, 스크립트는 다른 디렉터리, 여는 파이썬은 `-I`). 연락판(4×4 썸네일)으로 훑어 드래프트 화면 4장(1560×720·1216×681·912×511·1280×720 레터박스)과 드래프트가 아닌 화면 6장(로비 2·경기 결과 팝업·영웅 목록·편성 화면)을 골랐다. **20:9 드래프트 화면은 없다.**
- [x] **Step 2: 측정.** 픽은 원형 슬롯이 아니라 가로로 긴 카드 5장씩(첫 줄 `0.167H`, 간격 `0.139H`, 높이 `0.116H`). 아군 열 여백은 비율에 따라 달라진다(16:9 `0.02H` → 2.167:1 `0.101H`), 적군 열은 오른쪽에서 `0.425H`로 항상 같다(친구 목록 패널). 빈 슬롯은 회색(명도 0.12~0.14)에 위·아래 검은 틈. 프리밴은 하단 중앙의 원형 아이콘. 카드의 영웅 그림은 카탈로그 아이콘과 **다른 그림**(아이콘 392개로 여러 축척 찾기: 5장 중 2장만 1위) → 카드에서 영웅을 자동으로 알아내는 것은 포기하고 "어느 줄이 채워졌는지"만 읽는다.
- [x] **Step 3: 규칙 보정(파이썬 쌍둥이).** ① 밴드 안의 색 수 + 가는 색 지우기: 링의 파란 호를 카드로, 적군 카드를 빈 것으로 봄. ② 어두운 회색만으로 빈 슬롯: 로비의 남색 배경이 드래프트 화면으로 판정됨. ③ 빈 슬롯 투표 + 줄 바로 위의 고정 띠가 검정: 로비는 걸러지만 `0.02H` 내려앉은 줄을 놓침. ④ **빈 슬롯 투표 + 검은 틈을 창에서 찾기 + 열 안에서만 판정**: 실제 10장을 모두 맞힘.
- [x] **Step 4: 코틀린.** `DraftLayoutConfig`를 줄 배치로 다시 쓰고 `PickCardReader`(투표·열·줄 읽기·열 기억)를 넣었다. `DraftState.unknownPicks`(차례 계산에는 픽으로, 요청 본문에는 넣지 않음). 컨트롤러: 카드 2프레임 연속 → 미입력 픽, 빈 칸 3프레임 연속 → 지움, 직접 넣은 영웅은 안 지움, 미입력 픽이 있는 동안 사이트에 묻지 않음, 등록한 화면이 없으면 투표 둘 이상인 프레임만. UI: 칸 강조와 "픽됨 · 탭해서 선택", 상태 줄에 "빈 칸 N개".
- [x] **Step 5: 테스트.** 합성 영상으로 Kotlin 96개 통과. 그리고 **실제 사진 10장을 코틀린 리더에 직접 돌렸다**(임시 테스트, 사진은 저장소 밖에 두고 테스트 파일은 지웄): 드래프트 3장은 카드·빈 칸을 전부 맞힘(912×511의 아군 열은 일러스트가 덮어 그 프레임에서는 못 찾음 — 앞 프레임의 열 기억으로 커버), 드래프트가 아닌 7장은 투표 0~1개로 읽지 않음. 배운 것: 매 틱 `triggerRemoteEvaluation`을 부르면 빈 드래프트로 요청이 나간다(상태가 바뀔 때만 불러야 한다 — 테스트가 잡았다), `when (val x = …)`의 `x`는 `when` 안에서만 보인다, 백틱 테스트 이름에는 `:`를 못 넣는다, 블록 `{`를 지울 때 짝 `}`도 지운다(안 지우면 `companion`이 파일 수준으로 나와 참조가 전부 깨진다).
- [x] **Step 6: 빌드·문서.** Kotlin 96개, 파이썬 653개(228 건너뜀), 릴리스·디버그 APK 다시 빌드.
- [ ] **Step 7: 실기기 확인(폰 연결 필요).** 드래프트 화면에서 상태 줄 "빈 칸 N개"가 둘 이상인지, 카드가 놓이면 "픽됨 · 탭해서 선택"이 뜨는지, 발광 테두리·"Ban Protection" 슬롯이 빈 것으로 보이는지, 로비에서 아무것도 뜨지 않는지, 20:9에서 아군 열 자리(빈 칸이 0~1개면 `PickCardReader.ALLY_EDGE_SLOPE`·`ALLY_EDGE_OFFSET` 조정), 마지막 1~2픽은 화면 등록으로 읽히는지.

### Task 10: 픽 칸 읽기 보강 — 등록 없이 마지막 픽·카메라 열 학습/저장·실제 세션 검증 (2026-12-04, v0.3.1, 사용자: "좀더 다시 보강해봐.")

설계: `docs/superpowers/specs/2026-12-03-epic7coach-rta-design.md` §8.

**Files:**
- Modify: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/DraftLayoutConfig.kt` (`Column`/`Columns` `data class` 및 이진 `encode`/`decode`, 틈 덮인 줄 합류, `Reading.blocks`, `locateColumns()`, `locate()`의 `chosen = emptyList()`·`chosenAnchor` 수정, 학습 열에 맞춘 탐색 창 확장)
- Modify: `EpicCoachStore.kt` (`readRegisteredColumns`/`writeRegisteredColumns` → `screens/{W}x{H}.cols`, `deleteScreenTemplates()`에 함께 삭제)
- Modify: `EpicCoachController.kt` (`registeredColumns` 유지·복원·새 판 유지·좌/우 단계별 병합, `onDraft = verdict is DraftScreen || byShape`, 상태 메시지 3단계)
- Modify: `EpicCoachScreen.kt`, `EpicCoachOptionsSheet.kt` (안내 문구 반영)
- Modify (tests): `PickCardReaderTest.kt`(+4 → 16), `EpicCoachStoreTest.kt`(+1 → 10), `EpicCoachControllerTest.kt`(+5 → 38), `TestDraftFrames.kt`(`enemyInnerRight`·`lobbyWithCards`)
- Modify (docs): 설계 §8, `docs/TEST_REPORT.md`, `docs/SPECIFICATION.md`, `docs/BUILD.md`, `README.md`

- [x] **Step 1: 추가 표본 확보·측정.** 에뮬레이터 "Your Turn" 화면(`1652×952`) 확보, 넓은 비율 후보 21장(160장 추가 스캔) 확인(새 20:9 픽 화면 없음), 카드 아이콘 상위 3후보 측정(5장 중 ~1장 → 미채택).
- [x] **Step 2: 열 찾기·블록 판정 강화.** 틈 덮인 줄 합류(검은 틈이 확인된 앵커 옆), `Reading.blocks`(카드·빈 슬롯 + 바깥 60% 검은 틈, 양쪽 합 `≥ 6`), `locate()`의 `chosen = emptyList()` 초기화 버그·`chosenAnchor` 수정.
- [x] **Step 3: 카메라 등록 열 학습·영구 저장·판정 보정.** `locateColumns()` + `Columns.encode/decode` + `EpicCoachStore` `.cols` 저장(`newMatch()`·재시작 유지, `clearDraftScreens()` 삭제), 학습 열에 맞춘 `read()` 탐색 창 확장. 실제 사진 `035` vs `055` 템플릿 일치율 `0.095` 측정 결과를 반영해 `onDraft = (verdict is DraftScreen) || byShape`로 보정.
- [x] **Step 4: 검증.** Kotlin JVM 단위 테스트 **106개 전부 통과**, 실제 사진 세션·`locateColumns`·`ScreenTemplateGate` 복합 검증을 코틀린 리더로 직접 통과(`ZzRealFramesVerifyTest` 임시 실행 후 삭제), 파이썬 표준 라이브러리 653개(425 실행·228 건너뜀) 통과, plan-sync 109/109 일치.
- [x] **Step 5: 빌드·문서.** 릴리스·디버그 APK v0.3.1 재빌드 및 문서 갱신.
- [ ] **Step 6: 실기기 확인(폰 연결 필요).** 20:9 폰에서 기본 감지 또는 카메라 등록 1회로 열 학습→새 판·재시작 뒤 유지, 1픽→10픽까지 등록 없이/등록 후 모두 끊김 없이 읽히는지, 폰 JPEG 80 색상/검정 분포.


### Task 11: 코드 리뷰 — 등록이 폰에서 사라지던 것·경쟁 상태·사용자 입력을 덮어쓰던 것·로그인 연동 (2026-12-04, v0.3.1, 사용자: "커밋후에 코드 리뷰 및 결함찾기도 한번 하자")

설계: `docs/superpowers/specs/2026-12-03-epic7coach-rta-design.md` §9.

**Files:**
- Modify: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/EpicCoachController.kt` (캡처 크기로 읽기·지연 로드 `expectedCapturedSize`/`ensureScreenStateLoaded`, `running` 직전 재확인, 취소 롤백 `NonCancellable`, `recommendLock`·`catalogLock`, `endSession`의 `cancelAndJoin`, `newMatch` 전체를 `draftLock` 안으로, `columnsGeneration`·`registrationGeneration`, 등록 커밋의 `CommittedRegistration`, 잠긴 칸·`>= CARD_FRAMES`, 설정 `clearSiteTokenOnOpen`, 오래된 상태 요청 가드)
- Modify: `DraftLayoutConfig.kt` (`Column.fits`, `decode` 상한, 크기 검사를 `Long`으로), `DraftModels.kt` (밴 검증), `ScreenTemplateGate.kt` (`replaceWith`·`isFinite`), `PortraitMatcher.kt`, `ReusableFrameBuffers.kt`, `EpicCoachStore.kt` (고유 tmp·실패 시 삭제, 설정 `clear_site_token_on_open`), `WebViewTokenBridge.kt` (`clearScript`, 저장소 변경 이벤트, 못 읽으면 `null`, `SiteTokenSync`), `EpicCoachWebViewDialog.kt` (`https`+URL 검사, `SiteTokenSync` 배선, `onPageStarted`, 로그인 복귀 페이지, 팝업 `key`·`destroy`), `EpicCoachScreen.kt`, `EpicCoachOptionsSheet.kt`, `HeroPickerSheet.kt` (아이콘 갱신·문구·단추 조건)
- Modify: `scripts/build_android.sh` (동기화 사본 검사: 캐시 폴더 제외, 파이프 없음 — `2026-11-27-m1-foundation.md`의 블록도 같은 글로)
- Modify (tests): 새 `SiteTokenSyncTest.kt`(8), `EpicCoachControllerTest.kt`(+9 → 50; 하네스 `onBoundedCall`·`onCaptureCall`·`ensureActive`), `EpicCoachStoreTest.kt`(+3 → 13), `WebViewTokenBridgeTest.kt`(+2 → 7), `PickCardReaderTest.kt`(+2 → 18), `ScreenTemplateGateTest.kt`(+1 → 19), `DraftModelsTest.kt`(+1 → 7)
- Modify (docs): 설계 §7·§8 정정과 §9, `docs/TEST_REPORT.md`, `docs/SPECIFICATION.md`, `docs/BUILD.md`

- [x] **Step 1: 조사.** 호스트 패치 `0006`과 오버레이 전체를 두 갈래로 검토했다. 컨트롤러 diff를 처음부터 다시 읽으며 리뷰 첫 판에서 놓친 것을 찾았다: 사이트 저장소의 옛 토큰이 앱 세션을 덮어쓰는 것, 로그아웃 깃발이 프로세스와 함께 사라지는 것. epic7coach.com의 공개 스크립트를 읽기만 해(실행·포함 없음) 토큰을 저장하는 때·이벤트·로그인 중단 조건을 확인하고 그 근거로 정책을 정했다.
- [x] **Step 2: 수정 + 테스트.** 결함 29건(§9.1). 테스트 하네스의 시간 제한 통로가 호스트처럼 취소된 호출자에게 답하지 않게 해야 취소 롤백 테스트가 뜻을 가졌다. 배운 것: 코루틴 안에서 `loggingIn`을 올리면 두 번 누르기가 둘 다 지나간다(동기 가드), 저장은 비동기라 가짜 시계를 한 번 돌려야 저장소 값을 볼 수 있다, 읽기 실패와 "없음"은 스크립트가 `null`과 빈 문자열로 가려야 한다, `polled(null)` 가드는 `handOver`가 이미 하던 일이라 지웠다(되돌려도 아무 테스트가 실패하지 않는 줄은 남기지 않는다).
- [x] **Step 3: 검증.** Kotlin JVM 136개 전부 통과, 되돌리기 검증 14회(정확히 해당 테스트만 실패), Node로 실제 스크립트 11가지, 파이썬 653개(228 건너뜀), plan-sync 109/109.
- [x] **Step 4: 빌드.** 첫 시도가 `exit 141`로 죽어 원인을 찾았다: iCloud가 만든 캐시 사본 895개와 빌드 스크립트의 `find | head -5`. 캐시 사본만 지우고 검사를 고쳤다(임시 트리 네 경우). 릴리스·디버그 APK v0.3.1 재빌드 — 릴리스 95,366,075바이트 sha256 `f7e015a2…`, 디버그 171,788,064바이트 sha256 `3c9a2c83…`.
- [ ] **Step 5: 실기기 확인(폰 연결 필요).** ① 가로 1280px보다 넓은 폰에서 카메라 등록 → 중지 → 다시 시작해 "등록 N개"가 그대로인지, 앱을 완전히 끄고 다시 열어도 그런지. ② 로그아웃 → 앱을 완전히 끔 → 다시 열어 "공식 사이트 열기": 사이트가 로그아웃 상태로 열리고 앱도 게스트인지. ③ 이메일로 로그인 → "공식 사이트 열기": 앱 계정이 그대로인지, "로그인 만료" 오류가 뜨지 않는지. ④ 사이트 안에서 다른 계정으로 로그인: 앱이 따라가는지. ⑤ Google 로그인(팝업)이 사이트에서 끝까지 되는지. ⑥ 시작 직후 권한을 끄는 등 서비스를 끊었을 때 "실행 중"이 남지 않는지. ⑦ API 34~35에서 잠든 화면(§9.3).

### Task 12: 영웅 카탈로그 동기화 실패 — 희귀도 없는 항목이 전체를 막던 것 (2026-12-04, v0.3.1, 사용자: "영웅 카탈로그 동기화 실패 제이슨 토큰오류나")

설계: `docs/superpowers/specs/2026-12-03-epic7coach-rta-design.md` §9.1의 30번.

**Files:**
- Modify: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/DraftModels.kt` (`HeroInfo.star: Int?`)
- Modify: `EpicCoachApiClient.kt` (`coerceInputValues`, `decodeBootstrap` — 목록을 항목별로, 할당량은 읽히면)
- Modify (tests): `EpicCoachApiClientTest.kt`(+3 → 11), `EpicCoachStoreTest.kt`(+1 → 14), `EpicCoachControllerTest.kt`(가짜 사이트에 희귀도 없는 영웅)
- Modify (docs): 설계 §9, `docs/TEST_REPORT.md`, `docs/SPECIFICATION.md`, `docs/BUILD.md`

- [x] **Step 1: 재현.** 로그를 받지 않고 실제 `/api/bootstrap`을 받아 확인: 영웅 394명 중 `m0063`·`m0171`의 `star`가 `null`. 옛 코드에 넣으니 폰과 같은 `Unexpected JSON token … $.heroes[238].star`.
- [x] **Step 2: 수정.** `star` null 가능, `coerceInputValues`, 항목별 디코딩(하나도 안 읽히거나 목록이 아닐 때만 오류). "비어 있지 않은" 조건을 빠뜨렸다가 기존 테스트가 잡았다.
- [x] **Step 3: 검증.** Kotlin 140개 통과, 실제 응답으로 394명 전부 읽힘, 되돌리기 3회.
- [x] **Step 4: 빌드.** 릴리스·디버그 APK 재빌드(`docs/BUILD.md`).
- [ ] **Step 5: 실기기 확인.** 폰에서 카탈로그가 동기화되어 영웅 선택창에 394명이 뜨는지, 로그인 상태에서도 되는지.

### Task 13: 픽 카드의 그림으로 영웅 가려내기 · 선픽/후픽 자동 판별 (2026-12-05, v0.3.2, 사용자: "자동으로 영웅을 인식 못하는데? 선픽후픽도 못하고")

설계: `docs/superpowers/specs/2026-12-03-epic7coach-rta-design.md` §10.

**Files:**
- Create: `host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/CardFaceMatcher.kt` (`CardFaceZone`·`CardFaceMatch`·`CardFaceMatching`·`CardFaceMatcher`)
- Modify: `DraftModels.kt` (`inferredFirstPick`), `EpicCoachStore.kt` (얼굴 그림 보관), `EpicCoachController.kt` (얼굴 그림 색인, 카드 큐·매치·적용, 제안, 선픽 추론), `EpicCoachScreen.kt` (상태 줄·"자동" 표시), `HeroPickerSheet.kt` ("카드로 보임")
- Create (tests): `CardFaceMatcherTest.kt`(10). Modify (tests): `EpicCoachControllerTest.kt`(+10 → 60), `DraftModelsTest.kt`(+1 → 8), `EpicCoachStoreTest.kt`(+1 → 15), `TestDraftFrames.kt`
- Modify (docs): 설계 §10, 계획 Task 13, `docs/TEST_REPORT.md`, `docs/SPECIFICATION.md`, `docs/BUILD.md`, `README.md`, `resource-project/interface.json`(v0.3.2)

- [x] **Step 1: 무엇이 그려져 있는지.** 검색으로 얻은 드래프트 화면 4장(카드 16장)을 ×5~×8 확대해 아트와 나란히 비교: 카드의 그림은 넓은 얼굴 그림 `assets/face/<code>_l.png`(아이콘이 이미 오는 저장소), 아군은 뒤집힘, 배치는 영웅마다 다름(크기 0.92~1.04 × 카드 높이, 바깥 2픽셀 안쪽~8픽셀 바깥, 아래 0~10픽셀/720px), 별점은 안쪽 아래(바깥에서 0.50~0.72 그림 너비, 높이 0.80 아래 — 실제 카드 15장을 눈금에 겹쳐 확인).
- [x] **Step 2: Python 참조 구현과 판정값.** 아트 394장·카드 16장을 폰 캡처 크기로. 눈으로 확정한 9장은 1.61~1.92, 그림이 목록에 없는 카드의 틀린 아트가 1.57~1.59 → 임계값 1.65·0.25(내리지 않는다). 촘촘한 격자·반픽셀·부분 덮임·부드러운 밴드는 틀린 아트를 더 올려(1.59~1.87) 기각.
- [x] **Step 3: Kotlin 매처.** 1단계 모든 아트 16×9 색 → 상위 48, 2단계 반해상도 격자·두 밴드. 포트에서 결함 둘(상위 12곳 목록이 최고를 밀어냄, 구역 축소가 픽셀을 더 포함) → Python과 ±0.03.
- [x] **Step 4: 컨트롤러 연결.** 얼굴 그림 색인(처음에 4.3MB 내려받고 `epiccoach/faces/`에 보관), 카드를 프레임에서 잘라 큐로(곧바로, 10프레임 뒤부터 다시, 세 번까지), 캡처 고리 밖의 디스패처에서 한 장씩, 드래프트에 있는 영웅은 제외, 확신이면 잠금 없이 채우고 "자동", 아니면 "카드로 보임" 후보, 늦은 결과는 버림(세대·실행 중·미입력 픽), 선픽/후픽은 픽 수에서(1-2-2-2-2-1, 홀수 픽 뒤에만, 3프레임 연속).
- [x] **Step 5: 검증.** Kotlin JVM 162개 통과(매처 10, 컨트롤러 60, 모델 8, 저장소 15). 최종 소스로 실제 데이터: 진짜 9장 모두 1등, 확신 7장, 확신 오답 0, 카드당 120~133ms. 되돌리기 검증 16건 모두 적발(처음에 2건이 빠져 있어 테스트를 보강).
- [x] **Step 6: 빌드.** 릴리스·디버그 APK(`docs/BUILD.md`).
- [ ] **Step 7: 실기기 확인.** 폰에서 픽 카드가 자동으로 채워지는지("· 자동"), 확신이 없는 카드를 탭하면 "카드로 보임"이 뜨는지, 선픽/후픽이 실제 드래프트에서 맞게 바뀌는지, 카드당 걸리는 시간, 20:9 픽 화면의 실제 카드 배치.

### Task 14: 두 번째 점검 — 카드의 위 끝을 프레임에서 읽기 · 선픽이 정해지기 전에는 사이트에 묻지 않기 · 검증 정정 (2026-12-05, v0.3.3, 사용자: "커밋하고 지금 좀더 보완할점 없는지 살펴봐")

설계: `docs/superpowers/specs/2026-12-03-epic7coach-rta-design.md` §10.7.

**Files:**
- Modify: `CardFaceMatcher.kt` (`CardFaceZone.cardTop`), `EpicCoachController.kt` (`queueCards`의 위 끝, `evaluationOwed`·`firstPickPending`과 그 풀기 두 곳, 매치 작업 종료를 자물쇠 안에서, 얼굴 그림 재시도, 색인의 취소 재던지기)
- Modify (tests): `CardFaceMatcherTest.kt`(+1 → 11), `EpicCoachControllerTest.kt`(+6 → 66), `TestDraftFrames.kt` (`isDraftBackground`)
- Modify (docs): 설계 §10 정정·§10.7, 계획 Task 14, `docs/TEST_REPORT.md`, `docs/SPECIFICATION.md`, `docs/BUILD.md`, `README.md`, `resource-project/interface.json`(v0.3.3)

- [x] **Step 1: 세로 감도와 실제 어긋남.** Python 참조 구현으로 카드를 일부러 어긋나게 자름: 세로 ±3픽셀 7~8/9 확신, ±6픽셀 2~4/9, ±9픽셀 1등 상실. 실제 화면의 카드 위는 레이아웃 줄과 −2.2~+2.6픽셀(폰 캡처 크기) 어긋남.
- [x] **Step 2: 위 끝 찾기.** 다섯 줄(카드 바깥쪽 끝에서 0.5~1.7 × 카드 높이)에서 어두운 틈 뒤 처음 밝은 세 줄, 중앙값. 실제 16장에서 눈으로 찾은 위와 1.8픽셀 안. 아트 394장을 카드에 얹어 본 결과 그림이 맨 위까지 어두운 아트가 6~7장 → 찾는 범위를 `rowTop + 0.07 × 카드 높이`로 제한(맞거나 포기).
- [x] **Step 3: 추천 보류.** 프레임들이 선픽을 확정하기 전(`firstPickPending`)에는 사이트에 묻지 않고 `evaluationOwed`로 남김. 확정·포기한 프레임이나 드래프트 아닌 프레임에서 한 번 묻는다.
- [x] **Step 4: 작은 것 셋.** 매치 작업 종료를 자물쇠 안에서(큐 비우기와 함께), 얼굴 그림 한 번 더 받기, 색인의 취소 예외 재던지기.
- [x] **Step 5: 검증 정정.** 편성 A1 `c1118`·055 A0 `c2131`은 진짜 매치, 표본 셋(편성 E1·E3, 055 E2)은 카드 아님, 검증용 바깥쪽 끝이 2~9픽셀 틀렸었음(학습한 열 끝은 맞음). 진짜 11장 → 모두 1등·10장 확신, 진짜 아닌 최대 1.29. 격자·임계값은 그대로.
- [x] **Step 6: 검증·빌드.** Kotlin JVM 169개 통과(매처 11, 컨트롤러 66). 되돌리기 검증 27건 모두 적발. 최종 소스로 실제 데이터: 진짜 11장 모두 1등, 확신 10장, 확신 오답 0, 카드당 121~140ms. 릴리스·디버그 APK(`docs/BUILD.md`).
- [ ] **Step 7: 실기기 확인.** 픽 카드가 자동으로 채워지는지, 적군이 먼저 픽하는 판에서 1픽 추천이 선픽 확정 뒤에 나오는지(요청이 낭비되지 않는지), 카드당 걸리는 시간, 20:9 픽 화면의 실제 카드 배치.
