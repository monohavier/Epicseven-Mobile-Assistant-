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
  - `AppRoot.kt`: `TopDestination.EpicCoach` 탭 추가, `previewContent`를 `Tasks`와 `EpicCoach`가 안전하게 배타 공유(`beyondViewportPageCount = 1`이므로 현재 페이지 1곳에서만 `movableContentOf` 호출), `effectivePreviewResolution = epicCoachState.activeResolution ?: state.previewResolution` 전달, 작업 탭 시작 시 에픽코치 실행 중이면 먼저 중지(720p 복귀 보장).
  - `ViewModelModule.kt`: `EpicCoachController` 싱글턴 등록 (`androidContext()`, `PrivilegedServicePort`, `OkHttpClient`).
- **신규 코드 격리 (`host-overlay/app/src/main/java/com/aliothmoon/maafw/epiccoach/`)**:
  모든 신규 로직과 Compose 화면은 오버레이 패키지에 독립 모듈로 작성한다. 호스트 리소스 검사(`tools/check_korean_overlay.py`)와 충돌하지 않도록 전용 문자열은 `host-overlay/app/src/main/res/values/eab_epiccoach_strings.xml`에 둔다.

### 컴포넌트 경계

| 단위 | 파일 | 책임 | 의존성 |
|---|---|---|---|
| 도메인 모델 · 상태 머신 | `DraftModels.kt` | 영웅 정보, 드래프트 상태(선/후픽·프리밴·픽·최종밴·수동 잠금), `/api/recommend`·`/api/draft/win-probability` 요청 빌더 및 응답 모델 | 순수 Kotlin + `kotlinx.serialization` (Android 의존 없음 → JVM 단위 테스트 가능) |
| 레이아웃 · 앵커 계산 | `DraftLayoutConfig.kt` | 높이(`H`) 기준 배율 + 좌측(아군)·중앙(프리밴/단계)·우측(적군) 앵커로 임의 화면비(16:9, 19.5:9, 20:9 등)의 슬롯 ROI 계산. JSON 직렬화 지원 | 순수 Kotlin (JVM 단위 테스트 가능) |
| 초상화 벡터 매처 | `PortraitMatcher.kt` | `112×112` 원형 영웅 아이콘을 32×32 원형 마스크 내부 정규화 RGB+에지 벡터(L2 정규화)로 변환하고 코사인 유사도 + 2위 마진으로 영웅 판별 | 순수 Kotlin (픽셀 배열 입력 → JVM 단위 테스트 가능) |
| 안정화 상태 추적기 | `DraftStabilizer.kt` | 슬롯별 2프레임 연속 일치 안정화, 수동 잠금 슬롯 보호, 상태 변경 해시(API 중복 호출 방지) | 순수 Kotlin (JVM 단위 테스트 가능) |
| 에픽코치 HTTP 클라이언트 | `EpicCoachApiClient.kt` | `GET /api/bootstrap`, `POST /api/auth/email/login`, `GET /api/me`, `POST /api/recommend`, `POST /api/draft/win-probability`, 아이콘 다운로드. 401/403/429/`blocked_until` 처리 및 쿨다운 준수 | `OkHttpClient`, `kotlinx.serialization` |
| 로컬 저장소 · 캐시 | `EpicCoachStore.kt` | 세션 토큰·선택 모델·로스터 모드·프리밴 추천 설정 저장(`SharedPreferences`), 영웅 카탈로그 JSON 및 `cXXXX_s.png` 디스크 캐시 | Android `Context` |
| 해상도 · 캡처 런타임 | `EpicCoachController.kt` | 가상 화면 해상도 전환(원본 ↔ 720p 복귀 보장), 게임 이동(`moveAppToVirtualDisplay`), 0.6초 주기 `captureFrameJpeg(80)` → 인식 → API 호출 → `StateFlow<EpicCoachUiState>` 방출 | `PrivilegedServicePort`, `EpicCoachApiClient`, `EpicCoachStore`, `PortraitMatcher`, `DraftStabilizer` |
| UI (탭 · 옵션 · 웹뷰) | `EpicCoachScreen.kt`, `EpicCoachOptionsSheet.kt`, `EpicCoachWebViewDialog.kt`, `HeroPickerSheet.kt` | 미리보기 + 시작/중지/새판/옵션 바, 슬롯 칩 + 수동 영웅 검색 시트, Top 5 추천 + 승률 게이지, 이메일 로그인 + WebView 공식 페이지(Google/Patreon/로스터/프리밴 세팅) | Compose Material3 |

## 3. 데이터 흐름 및 핵심 규칙

### 3.1 가상 화면 해상도 전환 (원본 ↔ 720p)
1. **시작 (`start()`)**:
   - 작업 탭 실행기(`SessionUiState.runner.phase.isBusy`)가 동작 중이면 거부하고 안내 메시지 표시.
   - `PrivilegedServicePort.connect()`로 Shizuku/Root 서비스 연결 확인.
   - 폰 물리 해상도 `screenSize(context)`에서 가로 크기 `(max(w, h), min(w, h))`와 기기 `densityDpi`를 계산.
   - `service.setVirtualDisplayMode(DisplayMode.BACKGROUND)` → `service.setVirtualDisplayResolution(nativeW, nativeH, nativeDpi)` → `service.startVirtualDisplay()`.
   - 설치된 에픽세븐 패키지(`com.stove.epic7.google` 등)가 가상 화면에 없으면 `moveAppToVirtualDisplay` 시도.
   - `activeResolution = DisplayResolution(nativeW, nativeH)`를 노출해 `AppRoot`의 `rememberMovablePreview`가 `SurfaceView` 크기와 터치 좌표계를 원본 비율에 맞춘다.
2. **중지 (`stop()`) — 무조건 720p 복귀**:
   - 캡처 코루틴 즉시 취소.
   - `finally` 경로에서 `service.setVirtualDisplayResolution(1280, 720, 240)` 호출 후 `activeResolution = null`로 되돌린다.
   - 작업 탭 자동화 시작 직전에도 `epicCoachController.isRunning`이면 `stop()`을 먼저 호출해 720p가 깨지지 않게 보호한다.

### 3.2 로그인 및 옵션 동기화 (이메일 + Google)
- 에픽코치는 이메일·Google 로그인 모두 동일한 Bearer 토큰(`localStorage["e7_google_session_token"]`)을 사용한다.
- **이메일 로그인**: 옵션 시트에서 이메일·비밀번호로 `POST /api/auth/email/login` 호출 → `session_token` 저장 → `/api/bootstrap`·`/api/me` 조회.
- **Google 로그인 및 공식 세팅 WebView**:
  - 옵션 시트의 `[공식 사이트 열기 (Google 로그인 · 로스터 · 프리밴 세팅)]`으로 `https://epic7coach.com` WebView 표시(`domStorageEnabled = true`, `javaScriptEnabled = true`, `supportMultipleWindows = true` + `WebChromeClient.onCreateWindow` 팝업 다이얼로그 지원).
  - 이미 저장된 토큰이 있으면 페이지 로드 시 `localStorage.setItem("e7_google_session_token", token)` 주입.
  - WebView에서 로그인·설정 변경 후 닫거나 페이지 전환 시 `evaluateJavascript("localStorage.getItem('e7_google_session_token')")`로 토큰을 동기화하고 `/api/bootstrap`을 재조회해 `available_models`와 쿼터를 갱신.
  - **Google WebView 정책 대응(정직한 처리)**: Android WebView는 Google 정책(`403 disallowed_useragent`)으로 Google 로그인 팝업이 차단될 수 있다. User-Agent를 위조하지 않고, 차단 오류나 팝업 실패 시 옵션 화면에 **"Chrome 브라우저에서 로그인하거나 에픽코치 이메일 로그인(또는 세션 토큰 붙여넣기)을 사용하세요"** 안내와 외부 브라우저 열기·세션 토큰 직접 입력 칸을 함께 제공한다. (Patreon 구독자도 이메일 로그인이나 토큰 연동으로 유료 모델 사용 가능.)

### 3.3 영웅 카탈로그 & 초상화 매칭
- 최초 실행(또는 수동 갱신) 시 `GET /api/bootstrap` → 394명 메타데이터 저장 → 누락된 `/images/cXXXX_s.png`만 동시 8스레드로 내부 캐시에 저장.
- `PortraitMatcher`:
  - `112×112` 아이콘과 화면 슬롯 크롭을 모두 `32×32`로 리샘플링.
  - 반지름 `0.42 × 32` 내부(원형 테두리·배지 제외)의 픽셀만 사용해 평균·표준편차 정규화 RGB 벡터 + 가로/세로 Sobel 경계 크기 벡터를 합쳐 L2 정규화.
  - 빈 슬롯 판별: 원형 내부 밝기 분산이 낮거나 채도/경계 에너지가 임계값 미만이면 빈 슬롯으로 처리(오탐 방지).
  - 매칭 통과 기준: 최고 유사도 `>= 0.72`이고 1위−2위 마진 `>= 0.04`(또는 1위 `>= 0.85`). 394명 전체 대조에 슬롯 1칸당 < 1ms.
- `DraftStabilizer`:
  - 매 프레임(0.6초 간격) 슬롯별 매칭 결과를 받아, **2프레임 연속 같은 영웅 코드**일 때만 확정 반영.
  - 사용자가 수동 교정한 슬롯(또는 선/후픽 토글)은 `locked` 표시되어 자동 인식이 덮어쓰지 않음. `[새 판]` 버튼이 모든 슬롯과 잠금을 초기화.

### 3.4 에픽코치 API 호출 및 오류 처리
- `DraftState.signature()`가 바뀔 때만 API 호출(불필요한 쿼터 소모 방지):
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
