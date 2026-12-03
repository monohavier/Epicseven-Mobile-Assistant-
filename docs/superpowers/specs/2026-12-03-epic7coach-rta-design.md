# 에픽코치 실시간 아레나(RTA) 라이브 드래프트 도우미 설계 (v0.3.0)

작성일: 2026-12-03  
상태: 사용자 승인 완료 (1단계 기반·UI 구현 → 2단계 실레나 화면 캘리브레이션)

## 1. 목적 및 범위

에픽세븐 어시스턴트 앱 하단에 **`에픽코치`** 탭을 추가해, 사용자가 앱 안 가상 화면(미리보기)에서 실시간 아레나(RTA)를 직접 플레이할 때 **게임에 터치를 보내지 않고** 화면만 읽어 선/후픽·프리밴·픽 슬롯을 인식하고 [Epic7Coach](https://epic7coach.com)의 픽/밴 추천과 실시간 승률을 띄워 주는 보조 도구를 만든다.

### 사용자 확정 요구사항
- **진입 위치**: 하단 내비게이션 바 4번째 탭(`홈 · 작업 · 에픽코치 · 설정`).
- **가상 화면 해상도 전환**:
  - **스타트**: 가상 화면 해상도를 폰 물리 원본 해상도(가로: `max(w, h) × min(w, h)`, 기기 `densityDpi`)로 전환.
  - **중지 / 오류 / 앱 종료 / 작업 탭 자동화 시작**: 가상 화면 해상도를 **720p(`1280 × 720`, `240 dpi`)**로 무조건 복귀.
- **로그인·세팅 (하이브리드)**:
  - **이메일 로그인 + Google 로그인 둘 다 지원**하고, 모델·내 영웅 로스터·프리밴 프리셋 등 세부 세팅은 에픽코치 공식 페이지를 앱 안 WebView로 열어 그대로 설정.
  - 실제 실행 중에는 미리보기 아래 **간결한 네이티브 추천 패널** 표시.
- **추천 패널 범위**:
  - 선/후픽 + 현재 단계(프리밴 / 픽 / 최종밴) + 인식된 프리밴(2+2)·픽(5+5) 슬롯(오인식 시 탭으로 즉시 수동 교정 & 잠금)
  - 에픽코치 **추천 영웅 Top 5** (`/api/recommend`)
  - 4~5픽·최종밴 완성 시 **실시간 승률 예측** (`/api/draft/win-probability`)
- **안전 원칙**: 게임에 자동 터치 입력 0회(읽기 전용), 게임 메모리/패킷 변조 없음, 비공식 외부 API 실패 시 재시도 폭주 금지.

## 2. 아키텍처 (안 1: Kotlin 단독 런타임)

MaaFramework Python 에이전트(10분 CustomAction 슬라이스·IPC)를 거치지 않고, 호스트 앱(Kotlin) 안에서 완결한다.

- **호스트 패치 최소화 (`host-overlay/patches/0005-eab-epiccoach.patch`)**:
  - `AppRoot.kt`: `TopDestination.EpicCoach` 탭 추가, `previewContent`를 `Tasks`와 `EpicCoach`가 안전하게 배타 공유(`beyondViewportPageCount = 1`이므로 현재 페이지 1곳에서만 `movableContentOf` 호출). 화면 루트는 도우미 상태 전체를 받지 않고 **활성 해상도 하나만** 받는다(`uiState.map { it.activeResolution }.distinctUntilChanged()`, 2026-12-03 감사) — 추천·인식·스피너가 바뀔 때마다 루트가 다시 조립되지 않게. `effectivePreviewResolution = epicCoachResolution ?: state.previewResolution`.
  - `ViewModelModule.kt`: `EpicCoachController` 싱글턴 등록 (`androidContext()`, `PrivilegedServicePort`, `OkHttpClient`, `AppCoroutineScope`, `RunnerPort`).
  - `SessionViewModel.kt` (2026-12-03 감사): **스크립트 시작의 유일한 통로**인 `start()` 앞에서 `epicCoachController.isActive`이면 `stopAndRestore720p()`를 먼저 기다린다. 작업 탭만 감싸던 처음 구현은 플로팅 창의 실행 버튼과 "그래도 시작" 대화상자를 놓쳤다. 파라미터는 `EpicCoachController? = null`(호스트 단위 테스트가 뷰 모델을 손으로 만들므로).
- **신규 코드 격리 (`host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/`)**:
  모든 신규 로직과 Compose 화면은 오버레이 패키지에 독립 모듈로 작성한다. 호스트 리소스 검사(`tools/check_korean_overlay.py`)와 충돌하지 않도록 전용 문자열은 `host-overlay/app/src/main/res/values/eab_epiccoach_strings.xml`에 둔다.

### 컴포넌트 경계

| 단위 | 파일 | 책임 | 의존성 |
|---|---|---|---|
| 도메인 모델 · 상태 머신 | `DraftModels.kt` | 영웅 정보, 드래프트 상태(선/후픽·프리밴·픽·최종밴·수동 잠금), `/api/recommend`·`/api/draft/win-probability` 요청 빌더 및 응답 모델 | 순수 Kotlin + `kotlinx.serialization` (Android 의존 없음 → JVM 단위 테스트 가능) |
| 레이아웃 · 앵커 계산 | `DraftLayoutConfig.kt` | 높이(`H`) 기준 배율 + 좌측(아군)·중앙(프리밴/단계)·우측(적군) 앵커로 임의 화면비(16:9, 19.5:9, 20:9 등)의 슬롯 ROI 계산. JSON 직렬화 지원 | 순수 Kotlin (JVM 단위 테스트 가능) |
| 초상화 벡터 매처 | `PortraitMatcher.kt` | `112×112` 원형 영웅 아이콘을 32×32 원형 마스크 내부 정규화 RGB+에지 벡터(L2 정규화)로 변환하고 코사인 유사도 + 2위 마진으로 영웅 판별. 색인은 한 이어진 배열로 묶어 두고(플랫 인덱스) 색인이 바뀐 뒤 첫 대조 때 한 번 다시 묶는다 — 칸마다 수백 개의 작은 배열 목록을 만들지 않는다 | 순수 Kotlin (픽셀 배열 입력 → JVM 단위 테스트 가능) |
| 안정화 상태 추적기 | `DraftStabilizer.kt` | 슬롯별 2프레임 연속 일치 안정화, 수동 잠금 슬롯 보호, 상태 변경 해시(API 중복 호출 방지) | 순수 Kotlin (JVM 단위 테스트 가능) |
| 에픽코치 HTTP 클라이언트 | `EpicCoachApiClient.kt` | `GET /api/bootstrap`, `POST /api/auth/email/login`, `GET /api/me`, `POST /api/recommend`, `POST /api/draft/win-probability`, 아이콘 다운로드(1MB 상한). 401/403/429/`blocked_until` 처리 및 쿨다운 준수. 모든 호출은 `suspend` + `call.enqueue`라 **코루틴을 취소하면 HTTP 호출도 취소**되고, 호출 전체 시간 제한(`ApiTimeouts`: 보통 30초·추천 75초·다운로드 20초, DNS까지 포함)이 있다 | `OkHttpClient`(호스트 클라이언트에서 파생, 연결 풀 공유), `kotlinx.serialization` |
| 로컬 저장소 · 캐시 | `EpicCoachStore.kt` | 세션 토큰은 호스트의 `OptionSecretCipher`(AndroidKeyStore AES-GCM)로 **봉인해** 저장(봉인하지 못하면 아예 저장하지 않음, 깨진 값은 로그아웃으로), 선택 모델·로스터 모드·프리밴 추천 설정(`SharedPreferences`), 영웅 카탈로그 JSON 및 `cXXXX_s.png` 디스크 캐시(임시 파일 뒤 이름 바꾸기). 생성자와 `iconFile()`은 디스크를 건드리지 않는다 | Android `Context` |
| 해상도 · 캡처 런타임 | `EpicCoachController.kt` | 가상 화면 해상도 전환(원본 ↔ 720p 복귀 보장), 게임 이동(`moveAppToVirtualDisplay`), 0.6초 주기 `captureFrameJpeg(80)` → 인식 → API 호출 → `StateFlow<EpicCoachUiState>` 방출. **권한 서비스 호출은 전부 `callOrRestart`로 시간 제한**(15초, 화면 만들기 30초), 권한 서비스 상태·러너 단계를 감시, 겹친 추천 요청은 세대 번호로 버림, 캡처 프레임은 `ReusableFrameBuffers`로 재사용 | `PrivilegedServicePort`, `EpicCoachApiClient`, `EpicCoachStore`, `PortraitMatcher`, `DraftStabilizer`, `ReusableFrameBuffers`, `RunnerPort` |
| UI (탭 · 옵션 · 웹뷰) | `EpicCoachScreen.kt`, `EpicCoachOptionsSheet.kt`, `EpicCoachWebViewDialog.kt`, `HeroPickerSheet.kt`, `WebViewTokenBridge.kt`(자바스크립트 조각·결과 판독, 안드로이드 의존 없음) | 미리보기 + 시작/중지/새판/옵션 바, 슬롯 칩 + 수동 영웅 검색 시트, Top 5 추천 + 승률 게이지, 이메일 로그인 + WebView 공식 페이지(Google/Patreon/로스터/프리밴 세팅) | Compose Material3 |

## 3. 데이터 흐름 및 핵심 규칙

### 3.1 가상 화면 해상도 전환 (원본 ↔ 720p)
1. **시작 (`start()`)**:
   - 스크립트 실행 중(작업 탭 깃발 또는 러너 단계 `isBusy`)이면 거부하고 안내 메시지 표시. 잠금(`displayLock`) 안에서 러너 단계를 한 번 더 본다.
   - `PrivilegedServicePort.connect()`로 Shizuku/Root 서비스 연결 확인.
   - 폰 물리 해상도 `screenSize(context)`에서 가로 크기 `(max(w, h), min(w, h))`와 기기 `densityDpi`를 계산.
   - 바꾸기 전에 가상 화면이 열려 있었는지(`getVirtualDisplayFlagTier() >= 0`) 적어 둔다.
   - `setVirtualDisplayMode(BACKGROUND)` → `setVirtualDisplayResolution(nativeW, nativeH, nativeDpi)` → `startVirtualDisplay()` → 설치된 에픽세븐을 가상 화면으로(`moveAppToVirtualDisplay`). **이 호출들 모두 `callOrRestart`(시간 제한)**이다.
   - `activeResolution = DisplayResolution(nativeW, nativeH)`를 노출해 `AppRoot`의 `rememberMovablePreview`가 `SurfaceView` 크기와 터치 좌표계를 원본 비율에 맞춘다.
2. **중지 (`stopAndRestore720p()`) — 무조건 720p 복귀**:
   - 캡처 코루틴 즉시 취소, 프레임 버퍼 해제.
   - `setVirtualDisplayResolution(1280, 720, 240)`(호스트의 고정 프리셋 `720P`를 호스트와 같은 방법으로 풀어 쓴다). **해상도를 바꾸면 가상 화면이 다시 만들어져** 그 위에 떠 있던 게임이 끝나므로, 열려 있던 화면이면 `startVirtualDisplay()`로 살림을 확인하고 `moveAppToVirtualDisplay`로 게임을 다시 올린다. 사용자가 홈 탭에서 가상 화면을 닫아 두었으면 열지 않는다.
3. **실패·롤백**: 시작 중 어느 호출이 실패하거나 시간 제한을 넘기면(권한 프로세스가 호스트에 의해 재시작됨) 720p로 되돌리고, 시작 전에 열려 있던 화면이면 720p 화면을 다시 열고 게임을 올린다. 끝에 `switchingDisplay`·`running`·`activeResolution`을 반드시 지운다(`finally`).
4. **스크립트 시작 보호**: 모든 스크립트 시작이 지나가는 `SessionViewModel.start()`가 `isActive`(실행 중 또는 전환 중)이면 먼저 `stopAndRestore720p()`를 기다린다(§2). 스크립트 쪽(`prepareAndStart`)도 늘 자기 해상도를 다시 건다.
5. **도우미가 스스로 물러나는 때** (디스플레이를 건드리지 않는다 — 그 화면은 더 이상 도우미 것이 아니다):
   - 권한 서비스가 `Connected`가 아니게 되면 — 가상 화면은 권한 프로세스 안에 있어 프로세스와 함께 사라진다.
   - 러너 단계가 `isBusy`가 되면(위 통로를 우연히 비낀 시작) — 러너가 720p로 맞춘 뒤 시작한다.

### 3.2 로그인 및 옵션 동기화 (이메일 + Google)
- 에픽코치는 이메일·Google 로그인 모두 동일한 Bearer 토큰(`localStorage["e7_google_session_token"]`)을 사용한다.
- **이메일 로그인**: 옵션 시트에서 이메일·비밀번호로 `POST /api/auth/email/login` 호출 → `session_token` 저장 → `/api/bootstrap`·`/api/me` 조회.
- **Google 로그인 및 공식 세팅 WebView**:
  - 옵션 시트의 `[공식 사이트 열기 (Google 로그인 · 로스터 · 프리밴 세팅)]`으로 `https://epic7coach.com` WebView 표시(`domStorageEnabled = true`, `javaScriptEnabled = true`, `supportMultipleWindows = true` + `WebChromeClient.onCreateWindow` 팝업 다이얼로그 지원).
  - 이미 저장된 토큰이 있으면 페이지 로드 시 `localStorage.setItem("e7_google_session_token", token)` 주입.
  - 사이트가 토큰을 쓰는 순간에는 페이지 넘김이 없고, 대화상자가 닫히면 WebView가 바로 사라지므로 **열려 있는 동안 0.5초마다** `localStorage`를 읽어 달라진 토큰을 넘긴다(닫을 때 비동기로 읽으면 결과가 사라진 WebView와 함께 유실된다 — 2026-12-03 감사). 토큰은 `/api/me`로 확인한 뒤 받아들이고, 같은 토큰·확인 중인 토큰·거절된 토큰은 다시 묻지 않는다. 받아들이면 `/api/bootstrap`을 재조회해 `available_models`와 쿼터를 갱신한다.
  - 자바스크립트에 넣는 문자열은 모두 JSON 인용(`WebViewTokenBridge`)이고 WebView는 파일·콘텐츠 접근과 위치 정보를 끈다. Google 차단 안내는 주소에 `disallowed_useragent`가 있거나 `accounts.google.com`의 본문 자체가 실패했을 때만 띄운다.
  - **Google WebView 정책 대응(정직한 처리)**: Android WebView는 Google 정책(`403 disallowed_useragent`)으로 Google 로그인 팝업이 차단될 수 있다. User-Agent를 위조하지 않고, 차단 오류나 팝업 실패 시 옵션 화면에 **"Chrome 브라우저에서 로그인하거나 에픽코치 이메일 로그인(또는 세션 토큰 붙여넣기)을 사용하세요"** 안내와 외부 브라우저 열기·세션 토큰 직접 입력 칸을 함께 제공한다. (Patreon 구독자도 이메일 로그인이나 토큰 연동으로 유료 모델 사용 가능.)

### 3.3 영웅 카탈로그 & 초상화 매칭
- 최초 실행(또는 수동 갱신) 시 `GET /api/bootstrap` → 394명 메타데이터 저장. 누락된 `/images/cXXXX_s.png`는 **한 번에 4개까지** 내려받고(1MB 상한, 이미지가 아닌 것은 받지 않음), 이어서 **한 줄로 차례차례** 디코딩·색인한다 — 첫 동기화 때 모든 코어가 한꺼번에 쓰이며 게임이 밀리는 일이 없게. 디코딩이 된 것만 디스크에 남긴다.
- **색인은 앱을 켤 때 하지 않고 도우미를 처음 시작할 때** 한다. 전에는 앱을 켤 때마다 초상화 394장을 디코딩·색인했다(에픽코치 탭을 한 번도 열지 않아도).
- `PortraitMatcher`:
  - `112×112` 아이콘과 화면 슬롯 크롭을 모두 `32×32`로 리샘플링.
  - 반지름 `0.42 × 32` 내부(원형 테두리·배지 제외)의 픽셀만 사용해 평균·표준편차 정규화 RGB 벡터 + 가로/세로 Sobel 경계 크기 벡터를 합쳐 L2 정규화.
  - 빈 슬롯 판별: 원형 내부 밝기 분산이 낮거나 채도/경계 에너지가 임계값 미만이면 빈 슬롯으로 처리(오탐 방지).
  - 매칭 통과 기준: 최고 유사도 `>= 0.72`이고 1위−2위 마진 `>= 0.04`(또는 1위 `>= 0.85`). 394명 전체 대조에 슬롯 1칸당 < 1ms.
- `DraftStabilizer`:
  - 매 프레임(0.6초 간격) 슬롯별 매칭 결과를 받아, **2프레임 연속 같은 영웅 코드**일 때만 확정 반영. 캡처 루프는 "상태를 읽고 거기서 나온 상태를 쓰므로" 수동 수정과 같은 자물쇠(`draftLock`)를 쓴다 — 사이에 끼인 수동 수정이 덮어써지지 않게.
- **캡처 한 번의 비용**: `captureFrameJpeg`는 권한 프로세스가 원본 프레임을 긴변 1280으로 줄여 JPEG(품질 80)로 돌려준다. 앱 쪽은 그 JPEG을 **전 프레임의 비트맵·픽셀 배열에 그대로** 디코딩한다(`ReusableFrameBuffers`, `BitmapFactory.inBitmap`). 전에는 0.6초마다 수 MB의 픽셀 배열과 비트맵을 새로 만들어 가비지로 남겼다.
  - 사용자가 수동 교정한 슬롯(또는 선/후픽 토글)은 `locked` 표시되어 자동 인식이 덮어쓰지 않음. `[새 판]` 버튼이 모든 슬롯과 잠금을 초기화.

### 3.4 에픽코치 API 호출 및 오류 처리
- `DraftState.signature()`가 바뀔 때만 API 호출(불필요한 쿼터 소모 방지). 요청에 영향을 주지 않는 설정(자동 인식 on/off)은 다시 묻지 않고, 모델·로스터 모드·프리밴 추천·K가 달라질 때만 다시 묻는다.
- **겹친 요청**: 새 상태를 보낼 때마다 세대 번호를 올리고 앞선 요청을 취소한다(HTTP 호출까지 취소). 늦게 돌아온 옛 답은 세대가 다르면 버리므로 새 추천을 덮어쓰지 못하고, 스피너는 살아 있는 마지막 요청만 끈다:
  - **픽/밴 추천 (`POST /api/recommend`)**:
    - 본문: `my_first_pick`, `blue_picks`, `red_picks`, `blue_bans`, `red_bans`, `phase` (`"pick"` | `"ban"`), `actor` (`"me"` | `"enemy"`), `global_step` (`1..10` or `null`), `k` (기본 `5`), `model_key`, `model_tier`, `model_version: "latest"`, `roster_mode`, `preban_recommendation_enabled`, `warfare_rule_enabled: false`, `warfare_rule_id: 0`, `warfare_rule_key: "unknown"`, `excluded_hero_ids: []`, `unavailable_hero_ids: []`.
    - 헤더: 로그인 시 `Authorization: Bearer <token>`, `Content-Type: application/json`, `X-E7-Client-Trace-ID`.
  - **실시간 승률 (`POST /api/draft/win-probability`)**:
    - 아군/적군 5픽 + 프리밴 2+2 + 최종밴 완성 시 호출(4인 최종 팀과 `ally_pick_order`, `enemy_pick_order`, `preban_ally`, `preban_enemy`, `ban_by_ally`, `ban_by_enemy`, `first_pick_side`).
- **오류·차단 처리**:
  - `401`: "세션이 만료되었습니다. 옵션에서 다시 로그인해 주세요." 표시 후 토큰 만료 상태 전환(재시도 안 함).
  - `403` / `429` + `blocked_until`: 해당 시각까지 API 호출 일시 중단하고 패널에 사유·해제 시각 표시(프런트엔드 `zb` 쿨다운 규칙과 동일).
  - 네트워크 오류: 마지막 정상 추천 결과를 유지하면서 상단에 경고 배지만 표시.

## 4. 2단계 출하 계획 및 미검증 범위

### 1단계 (이번 구현 — 즉시 동작 가능)
- 하단 `에픽코치` 탭, `AppRoot` 미리보기 배타 공유, 시작 시 원본 가로 해상도 전환 ↔ 중지 시 720p 자동 복귀.
- 이메일 로그인 + WebView 공식 사이트 연동 + 세션 토큰 입력 대체 경로 + 모델/로스터/프리밴 세팅.
- 영웅 394명 카탈로그 캐시, `PortraitMatcher`, `DraftLayoutConfig`, `DraftStabilizer`, `EpicCoachApiClient`.
- 추천 Top 5 + 승률 패널 + 슬롯 탭 수동 교정(`HeroPickerSheet`, 초성/한글/영문 검색) + `[새 판]` + `[자동 인식 켜기/끄기]` 토글.
- JVM 단위 테스트(드래프트 상태 머신, `/api/recommend`·`/api/draft/win-probability` 요청/응답 파싱, `PortraitMatcher` 394명 구별/빈 슬롯/노이즈 내성, `DraftStabilizer` 2프레임 안정화·수동 잠금, `DraftLayoutConfig` 16:9/20:9 좌표 계산, 해상도 720p 복귀) + 호스트 패치 테스트(`tests/test_host_patches.py`).

### 2단계 (실레나 화면 확보 후 캘리브레이션)
- 현재 저장소에는 실레나 드래프트 스크린샷이 0장이다. 1단계의 `DraftLayoutConfig`에는 16:9 및 와이드 비율 기준 초기 기본값을 두고, 실제 실레나 드래프트 화면(프리밴·선픽/후픽 1~5픽·최종밴 — 사용자 폰 원본 해상도 포함)을 확보한 뒤 앵커 좌표·선/후픽 마커·스킨 초상화 예외를 정확히 보정하고 실제 화면 회귀 테스트를 추가한다.
- 1단계 상태에서도 자동 인식 결과 중 틀린 슬롯은 한 번의 탭으로 즉시 교정하거나 수동으로 채워 실시간 추천·승률을 바로 사용할 수 있다.

## 5. 감사 수정 (2026-12-03, 사용자: "결함·오류·멈출 만한 여지·부하 살펴봐봐")

1단계 구현을 처음부터 다시 읽고 호스트(Shizuku 권한 프로세스·가상 화면·러너)의 동작과 대조해 찾은 것들. 각각 실패하는 테스트를 먼저 쓰고(끝에 50개가 된 테스트 가운데 31개가 처음에 실패) 고쳤다.

| # | 있던 것 | 왜 문제인가 | 고친 것 |
|---|---|---|---|
| 1 | 시작·중지 중 `isPackageInstalled`·`isAppOnVirtualDisplay`·`moveAppToVirtualDisplay`를 시간 제한 없이 직접 호출 | `moveAppToVirtualDisplay`는 권한 프로세스 안에서 1초씩 잠들고 시스템 호출로 얼마든지 멈출 수 있는데, 이 동안 `displayLock`을 쥔다. 한 번 걸리면 **중지 단추와 스크립트 시작이 영영 풀리지 않는다** | 전부 `callOrRestart`. 걸리면 호스트가 권한 프로세스를 재시작하고 시작은 롤백된다 |
| 2 | 캡처 `captureFrameJpeg`도 무제한 직접 호출 | 권한 프로세스가 멈추면 IO 스레드 하나가 영영 묶인다 | `callOrRestart`(15초). 끊기면 다음 틱에서 다시 본다 |
| 3 | 720p 복귀가 `setVirtualDisplayResolution`만 불렀다 | 해상도를 바꾸면 가상 화면이 **다시 만들어져 게임이 사라진다**(`VD_DESTROY_CONTENT`). 시작이 실패해 되돌릴 때는 화면이 아예 닫힌 채 남았다. 중지 뒤 미리보기가 검은 화면이고, 이어서 돌린 비밀상점이 90초를 기다리다 실패한다 | 열려 있던 화면이면 살림을 확인하고 게임을 다시 올린다(`startVirtualDisplay` + `moveAppToVirtualDisplay`) |
| 4 | 스크립트 시작 보호가 작업 탭의 `onIntent`만 감쌌다 | 호스트에는 **플로팅 창의 실행 버튼**과 "그래도 시작" 대화상자가 따로 있다. 이길로 시작하면 에픽코치가 "실행 중"으로 남아 네이티브 해상도를 가리키고 캡처 루프가 스크립트와 같이 돈다 | 유일한 통로인 `SessionViewModel.start()`에서 먼저 멈춘다. 러너 단계 감시가 뒷받침 |
| 5 | 권한 서비스가 죽어도 상태가 그대로였다 | 가상 화면은 권한 프로세스와 함께 사라지는데 앱은 "실행 중(원본 해상도)"이라고 한다. 다시 연결되면 미리보기 비율·터치 좌표가 틀어진다 | 서비스 상태를 감시해 `Connected`가 아니면 스스로 멈춘다 |
| 6 | 겹친 추천 요청에 옛 답이 새 답을 덮어썼다 | 차단 호출은 취소되지 않고, 돌아온 뒤 결과를 무조건 쓴다 | 코루틴 취소가 HTTP 호출까지 취소 + 세대 번호로 판정. `loadingRecommend`·`catalogSyncing`·`loggingIn`은 `finally`에서, 대체된 요청은 자기 깃발만 내린다 |
| 7 | `connect()`가 예외를 던지면 `switchingDisplay`가 고착 | 시작·중지 단추가 둘 다 눌리지 않는다 | `start()`가 예외를 받아 메시지로 바꾸고 `finally`에 깃발을 지운다 |
| 8 | 설정을 아무거나 바꿔도 추천을 다시 요청 | 자동 인식 on/off만으로도 하루 쿼터를 한 번 쓴다 | 요청을 바꾸는 설정(모델·로스터 모드·프리밴 추천·K)일 때만 |
| 9 | 세션 토큰 평문 `SharedPreferences` | 설계는 암호화 저장을 말했는데 구현은 평문이었다 | 호스트 `OptionSecretCipher`(AndroidKeyStore)로 봉인. 읽기·쓰기·키스토어는 전부 IO 스레드 |
| 10 | WebView 토큰 동기화가 닫을 때 비동기로 읽었다 | WebView가 바로 파괴되어 **Google 로그인 토큰이 유실될 수 있다** | 열려 있는 동안 0.5초마다 읽는다. 자바스크립트 문자열 JSON 인용, 파일 접근 차단, 차단 안내는 확실할 때만 |
| 11 | 네트워크 호출에 전체 시간 제한 없음 | 호스트 클라이언트는 연결 30초·읽기 60초뿐이고 DNS는 그 범위 밖. 서버가 잠잠하면 스피너가 오래 돈다 | 호출 종류별 전체 시간 제한 |
| 12 | 앱을 켤 때마다 초상화 394장을 색인 | 에픽코치를 안 써도 매번 CPU를 쓴다. 첫 동기화 때 394장을 모든 코어에서 동시에 디코딩(게임 밀림) | 처음 시작할 때 색인, 다운로드는 4개씩, 디코딩은 한 줄로. 깨진 아이콘은 디스크에 두지 않음 |
| 13 | 0.6초마다 프레임 크기의 픽셀 배열·비트맵을 새로 할당 | 초당 수 MB 가비지 | 프레임 버퍼 재사용. 매처 색인을 이어진 배열로 |
| 14 | 루트(`AppRoot`)가 도우미 상태 전체를 구독 | 추천·인식·스피너가 바뀔 때마다 루트 재구성 | 활성 해상도만 구독 |
| 15 | 생성자에서 `mkdirs`·`loadSettings`(UI 스레드) | 앱 첫 조립 때 디스크·키스토어 | 생성자는 디스크를 건드리지 않고 설정은 IO에서 읽는다 |

남은 한계(2단계 또는 실기기 확인 대상):

- **드래프트 화면 판별이 없다.** 실행 중에는 0.6초마다 슬롯 자리를 읽으므로, 드래프트 화면이 아닌 다른 화면에 그 자리에 초상화가 있으면 픽으로 적히고 추천을 묻는다(하루 쿼터 소모). 1단계 좌표는 보정 전이라 실제 화면에서 자리가 맞는지도 아직 모른다. 실제 드래프트 화면을 확보한 뒤 2단계에서 드래프트 화면 판별과 좌표 보정을 함께 넣는다. 그 전에는 **새 판**으로 지우고 쓴다.
- **해상도를 바꿀 때마다 게임이 다시 시작된다**(타이틀로 돌아감). 안드로이드 가상 화면의 해상도 변경은 화면을 다시 만들고, 그 위의 액티비티는 끝난다. 시작할 때와 중지할 때 한 번씩이다.
- **Google 로그인은 WebView 안에서 Google 정책에 막힐 수 있다**(`disallowed_useragent`). 그때는 이메일 로그인이나 Chrome 로그인 뒤 토큰 붙여넣기. 확실한 길은 사이트의 데스크톱 앱 로그인(`api/desktop/auth/authorize`)이지만 별도 조사가 필요하다.
- **게스트는 하루 추천 3회**다(사이트 정책). 슬롯이 바뀔 때마다 한 번씩이므로 로그인 없이는 한 판을 끝까지 따라가지 못한다.
- **실기기 확인 없음.** 폰이 연결되어 있지 않아 JVM 테스트·빌드·DEX 확인까지만 했다. 시작·중지·중지 뒤 게임 복귀·플로팅 창에서 스크립트 시작·WebView 로그인은 폰에서 봐야 한다. 프레임 재사용(`inBitmap`)은 폰에서 되지 않으면 새 비트맵으로 되돌리는 길을 함께 넣었다.
