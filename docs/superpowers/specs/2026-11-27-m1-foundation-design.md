# EAB Mobile · M1 기반 + 비밀상점 포팅 설계

작성일: 2026-11-27 · 기준 명세: `docs/SPECIFICATION.md` v1.1 · 이 문서가 승인되면 명세는 v1.2로 갱신한다.

## 1. 목표와 범위

사용자가 승인한 4단계를 이번 라운드에서 구현한다.

| 단계 | 결과물 | 검증 수단 |
|---|---|---|
| 1. 빌드·문서 | 수정된 빌드 스크립트, APK, 명세 v1.2, EAB 감사 문서 | 실제 Gradle 빌드 |
| 2. 프로덕션 코어 | 상태머신, 거래 저널, 한도, 오류 분류, Device·Perception 포트 | 표준 라이브러리 단위 테스트 |
| 3. 비밀상점 포팅 | EAB v1.7.8 알고리즘 이식, MaaFramework 인식 어댑터 | 데스크톱 실제 엔진 + 가짜 디바이스 |
| 4. Android 연결 | `interface.json` 작업·옵션, 파이프라인, 에이전트 진입점 | 데스크톱 실제 엔진, 실기기는 미검증 |

범위 밖 (이 라운드): 펭귄 구매(→ 13절, v0.1.4에서 이식), 차원 탐사, 잔액·가격 OCR, 예약·기록 UI, 실기기 게이트 통과(사용자가 실기기에서 진행).

## 2. Upstream 확정 사실

| 항목 | 값 |
|---|---|
| EAB | `pelierze/EAB` `2dff89c` (v1.7.8, 2026-11-16), GPL-3.0-only |
| MaaFwApp | `Aliothmoon/MaaFwApp` `1736e50` (main, 2026-11-24), AGPL-3.0 |
| MaaFramework | `MaaXYZ/MaaFramework` v5.16.1 (2026-11-13) |
| 에이전트 코어 | `Aliothmoon/MaaAgentCoreAndroid` `3.13.15-maafw5.16.1`, CPython 3.13.15, NumPy 2.3.2 |
| 대상 ABI·화면 | arm64-v8a, 가상 디스플레이 1280×720 @240dpi, Android 10 이상 |

### 2.1 명세를 바꾸는 제약

| 발견 | 근거 | 반영 |
|---|---|---|
| 호스트와 프레임워크에 일시정지·재개가 없다 | MaaFwApp AIDL `startRun`/`stopRun`/`isRunning` | FR-05에서 PAUSED 제거, 중지만 |
| 중지는 플래그이고 실행 중인 코드를 끊지 않는다 | `context.tasker.stopping` 폴링만 가능 | 모든 입력 직전에 중지 확인 |
| CustomAction 호출 하나당 10분 제한 | `AGENT_REQUEST_TIMEOUT_MILLIS = 10 * 60_000` | 실행을 조각으로 나눠 재진입 |
| OpenCV를 Android 에이전트에 넣을 수 없다 | arm64 cp313 OpenCV wheel 없음 | 인식은 MaaFramework 내장 인식 + NumPy |
| 템플릿 마스크는 초록색 마스크만 지원 | `green_mask`, 알파 채널은 미처리 | 템플릿 변환 스크립트 |
| 가상 디스플레이는 Android 10 이상 | `BackgroundModePrecheck` API 29 미만 거부 | Android 9는 포그라운드 전용 |
| 에이전트 코어 기본 태그가 5.13.0 | `build_agent_bundle.py` `CORE_TAG` | 프레임워크 태그와 연동 |
| 호스트 빌드 스크립트는 Python 3.11.4 이상 필요 | `tar.extractall(filter="tar")` | 인터프리터 사전 검사 |

### 2.2 데스크톱 스파이크로 확인한 사실

실제 엔진 maafw 5.16.1 + `CustomController` 가짜 디바이스로 확인했다. 운영 체제는 macOS, Python 3.14.5, NumPy 2.3.2.

| 확인 항목 | 결과 |
|---|---|
| 캡처 왕복 | 디바이스가 돌려준 프레임과 픽셀 단위 일치, 모양 (720, 1280, 3) uint8 |
| CustomAction 안에서 인식 | `context.run_recognition_direct` 정상. 정확한 위치, 점수 1.0 |
| CustomAction 안에서 `tasker.post_recognition` | 응답 없음. 작업 워커가 하나라 자기 자신 뒤에 대기한다. 사용 금지 |
| 옵션 패치 | 오버라이드 JSON 배열이 노드에 반영되고 `argv.custom_action_param`으로 전달된다 |
| 중지 전파 | 최초 스파이크는 "플래그 관측까지 약 0.11초, 입력 0건"을 기록했지만 그 테스트 디바이스는 `click` 콜백이 호출되지 않는 상태였다(아래 줄). 엔드투엔드 테스트에서 다시 측정: 요청 후 0.008~0.014초에 종료, 중지 뒤 입력 0건 |
| 테스트용 CustomController | 바인딩의 기본 `get_features`가 터치 누름/뗌을 선호해서 `click`·`swipe` 콜백이 호출되지 않는다. 테스트 하네스는 `get_features`를 0으로 둔다 |
| CustomAction 내부 예외 | 태스크가 성공으로 처리되고 파이프라인이 계속된다. 직접 잡아야 한다 |
| `False` 반환 | 태스크가 failed로 끝나고 재진입하지 않는다 |
| `StopTask` 직접 호출 후 `True` 반환 | 태스크가 succeeded로 끝난다. `stopping` 플래그는 바뀌지 않는다 |
| 파이프라인 파일 | 같은 노드 이름이 파일 간에 중복되면 파이프라인 로드 전체가 실패한다 |
| 소요 시간 | 전체 화면 인식 약 63ms, ROI 인식 약 5.5ms. 클릭 왕복 54ms는 터치 경로(내부 50ms 대기 포함)의 값이라 쓰지 않는다 |

## 3. 명세 v1.2 변경 내용

1. FR-05: PAUSING/PAUSED를 제거한다. STOPPING은 중지 플래그 관측 후 입력을 멈추고 마무리하는 내부 상태로 둔다.
2. FR-05 시뮬레이터 문단은 현행 유지. 브라우저 데모는 호스트 기능 증거가 아니다.
3. §3 G4: "OpenCV/NumPy/Pillow import"를 "NumPy import + MaaFramework 인식"으로 바꾼다.
4. §2 기술 구성: 인식은 MaaFramework 내장 인식(TemplateMatch)과 NumPy 커스텀 판독으로 한다.
5. §1·§8: 백그라운드 모드는 Android 10 이상. Android 9는 포그라운드 전용.
6. FR-01: 아래 5.2의 upstream 감사 결과로 옵션을 확정한다.
7. §7: 에이전트 코어 태그를 프레임워크 태그와 묶고, 다운로드 SHA-256과 버전을 기록한다.
8. §2.1: 에이전트는 CustomAction 하나가 4분 미만으로 실행하고 파이프라인 `next`로 재진입한다.

## 4. 아키텍처

### 4.1 실행 구조

```
호스트(MaaFwApp)                     에이전트 프로세스(CPython 3.13)
─────────────────                    ─────────────────────────────
태스크 SecretShop 시작
  → 파이프라인 SecretShopLaunch (StartApp)
  → SecretShopBegin (DirectHit + Custom "SecretShopSlice")
        ── IPC ──▶                    SecretShopSlice.run(context, argv)
                                        설정 로드 → SecretShopRunner.advance(마감 240초)
                                        context.tasker.controller로 캡처·입력
                                        context.run_recognition_direct로 인식
                                        ── IPC ──▶                    return True  (계속)
  → next: SecretShopBegin (재진입)     StopTask 후 True (정상 종료)
                                       return False    (오류 종료, 태스크 failed)
```

선택한 방식은 에이전트가 루프를 주도하는 방식이다. 검토한 대안은 8절에 적는다.

### 4.2 패키지 구조

```
resource-project/
  interface.json                PI V2 작업·옵션
  LICENSE                       GPL-3.0 (EAB 파생물)
  agent/
    main.py                     진입점. CustomAction 등록 + AgentServer 기동
    engine.py                   기존 모의 시뮬레이터 (데모·스모크용, 변경 없음)
    eabmobile/
      errors.py                 Reason, Outcome, EabError
      settings.py               상점 설정, 아이템 목록, 가격표, 시간 상수
      journal.py                거래 저널
      machine.py                실행 상태와 통계 (상점·펭귄)
      session.py                SessionRunner: 세션·저널·중지·캡처·입력의 공통 기반
      ports.py                  Frame, Device, StopSignal, Clock 프로토콜
      shop/
        perception.py           ShopPerception 프로토콜, Match, Listing, Baseline
        runner.py               SecretShopRunner (EAB 알고리즘 이식)
      penguin/                  펭귄런 (v0.1.4)
        settings.py             PenguinSettings, EAB 고정값, PenguinTimings
        perception.py           PenguinPerception 프로토콜, Hit
        runner.py               PenguinRunner (EAB 알고리즘 이식)
      maa/
        device.py               MaaDevice  (context.tasker.controller 어댑터)
        glyph.py                구매 횟수 표시 글리프 판독 (NumPy)
        perception.py           MaaShopPerception (TemplateMatch + 글리프 + 색상 하한)
        penguin_perception.py   MaaPenguinPerception (축척별 TemplateMatch)
        action.py               ScriptSlice, SecretShopSlice, PenguinSlice, 설정 로드, 예외 처리
  resource/
    pipeline/probe.json         기존 유지
    pipeline/shop.json          SecretShopLaunch, SecretShopBegin, 옵션 운반 노드
    pipeline/penguin.json       PenguinPrepare, PenguinLaunch, PenguinBegin
    image/shop/*.png            EAB 템플릿에서 변환한 초록 마스크 PNG
    image/penguin/*.png         펭귄 템플릿 17개 (알 10·스티그마 3 축척, +1, Max, 50/50, 닫기)
tools/
  convert_templates.py          EAB 템플릿 변환 (개발 시만 사용)
tests/
  test_*.py                     표준 라이브러리 단위 테스트
  maaengine/                    실제 MaaFramework 엔진 테스트. maa가 없으면 건너뛴다
scripts/
  build_android.sh              고정 버전 빌드
  verify_downloads.py           다운로드 해시·코어 연동 검사
upstream.lock                   호스트 커밋·프레임워크 태그·NDK 고정
requirements-dev.txt            개발 전용 의존성
```

`eabmobile`의 코어(`errors`, `settings`, `journal`, `machine`, `session`, `ports`, `shop/runner`, `penguin/*`)는 표준 라이브러리만 쓴다. NumPy와 `maa`는 `eabmobile/maa/`와 `shop/perception.py`의 구현체에서만 import한다.

의존성 방향: `shop/runner` → `ports`, `shop/perception`(프로토콜), `journal`, `machine`, `settings`, `session`. `penguin/runner` → `ports`, `penguin/perception`, `penguin/settings`, `journal`, `machine`, `session`. `maa/*` → 위 모든 것. 코어는 `maa`를 모른다.

번들에 들어가는 의존성은 없다 (`resource-project/requirements.txt`는 주석만). 개발 전용 의존성은 루트의 `requirements-dev.txt`에 둔다: `maafw==5.16.1`, `numpy==2.3.2`, `Pillow`(템플릿 변환용), `jsonschema`(PI·파이프라인 스키마 검증용). `.venv`에만 설치하고 APK에는 들어가지 않는다. OpenCV는 넣지 않는다(7.3).

## 5. 구성 요소 설계

### 5.1 오류와 종료 사유 (`errors.py`)

`Reason`은 명세 §6 코드와 아래를 더한다.

| 분류 | Reason | 뜻 |
|---|---|---|
| 정상 완료 | `TARGET_REACHED` | 목표 회차를 모두 스캔했다 |
| 정상 완료 | `SKYSTONE_LIMIT` | 하늘석 상한 때문에 다음 유료 갱신을 할 수 없다 |
| 정상 완료 | `GOLD_LIMIT` | 골드 상한 때문에 다음 구매를 할 수 없다 |
| 사용자 중지 | `USER_STOP` | 사용자가 중지했다 |
| 오류 | `ERR_UNKNOWN_SCREEN` | 상점 화면이 아니거나 예상한 버튼이 없다 |
| 오류 | `ERR_RECOGNITION` | 아이템·버튼·수량을 식별하지 못했다 |
| 오류 | `ERR_TRANSACTION_UNKNOWN` | 구매 결과를 확인할 수 없다 |
| 오류 | `ERR_CAPTURE` | 캡처 실패 (재시도 후) |
| 오류 | `ERR_DISPLAY` | 프레임이 1280×720이 아니다 |
| 오류 | `ERR_CONTROLLER` | 입력이 거부되거나 실패했다 |
| 오류 | `ERR_AGENT` | 내부 오류 (오래된 프레임 사용, 설정 불일치 등) |

명세의 나머지 코드(`ERR_PERMISSION`, `ERR_GAME_LAUNCH`, `ERR_OCR`, `ERR_NETWORK` 등)는 정의만 하고 이번 라운드에서는 발생 경로가 없다.

`Outcome`은 `COMPLETED`(정상 완료), `CANCELLED`(사용자 중지), `FAILED`(오류)이다.

### 5.2 설정 (`settings.py`)

| 필드 | 범위 | 기본값 | 뜻 |
|---|---|---|---|
| `refresh_count` | 1~1000 정수 | 100 | 스캔 회차 수. 유료 갱신은 `refresh_count - 1`회 |
| `max_skystones` | 0~3000 정수 | 300 | 유료 갱신에 쓸 수 있는 하늘석 상한. 갱신당 3 |
| `max_gold` | 0~1,000,000,000 정수 | 2,000,000 | 확정된 골드 지출 상한 |
| `buy_mystic` | bool | True | 신비의 메달 구매 |
| `buy_covenant` | bool | True | 성약의 책갈피 구매 |
| `buy_friendship` | bool | False | 우정 포인트 구매 |
| `free_refresh_only` | bool | False | 유료 갱신 없이 15분마다 스캔 |
| `verify_retries` | 1~10 정수 | 3 | 구매 완료 확인 횟수 |

- 타입을 엄격히 검사한다. `True`를 정수로 받지 않는다. 구매 대상이 하나도 없으면 거부한다.
- 허용 유료 갱신 수는 `min(refresh_count - 1, max_skystones // 3)`이다. 기본값에서 99회, 하늘석 297개로 EAB 기본 동작과 같다.

가격표. 골드 한도는 이 표 기준 확정 지출 합계에 적용한다.

| 아이템 | 골드 | 회당 수량 | 비고 |
|---|---|---|---|
| `mystic_medal` | 280,000 | 50 | |
| `covenant_bookmark` | 184,000 | 5 | |
| `friendship_point` | 18,000 | 50 | EAB의 실제 상점 행(`tests/maaengine/fixtures/friendship_sold_20261023.npz`)에서 읽은 값 |

가격과 수량은 EAB 소스에 없다. 우정 포인트만 실제 화면에서 읽었고 나머지는 일반적으로 알려진 값이다. 2단계 OCR에서 검증할 때까지 가정으로 표시한다.

EAB 옵션 중 이번 범위에서 제외하는 것: 여섯 개의 임계값(고정값 사용), 디버그 모드, MuMu 모드, 원격 설정(기본값 고정).

### 5.3 상태 머신 (`machine.py`)

```
IDLE → CHECKING → INITIALIZING → READY → RUNNING → STOPPING → terminal
                                              └───────────────→ terminal
```

| 상태 | 하는 일 |
|---|---|
| CHECKING | 첫 조각에서 캡처하고 갱신 버튼이 보이는지 확인한다. 없으면 `ERR_UNKNOWN_SCREEN` |
| INITIALIZING | 설정 검증, 저널 열기, 이전 세션의 미결 거래 정리, 세션 시작 기록 |
| READY | 첫 회차 직전 |
| RUNNING | 회차 루프 |
| STOPPING | 중지 플래그를 봤다. 입력을 멈추고 미결 거래를 정리한다 |
| terminal | COMPLETED, CANCELLED, FAILED |

- 종료 사유와 Outcome의 대응은 5.1표와 같다.
- 중지 시점에 미결(pending) 구매가 없으면 `CANCELLED` / `USER_STOP`.
- 중지 시점에 미결 구매가 있으면 그 거래를 `uncertain`로 기록하고 `CANCELLED` / `USER_STOP`으로 끝낸다. 중지 확인 후 어떤 입력도 하지 않는다. 이 점은 EAB와 다르다 (EAB는 중지 시 팝업을 닫는 탭을 한다).
- 실행 도중 설정을 바꿀 수 없다. 설정은 첫 조각에서 한 번 읽어 고정한다.

### 5.4 거래 저널 (`journal.py`)

- 파일: `<데이터 디렉터리>/config/eabmobile/journal.jsonl`. 데이터 디렉터리는 `PI_USER_DATA_DIR`, 없으면 현재 작업 디렉터리.
- 한 줄에 JSON 객체 하나를 덧붙인다. 쓸 때마다 flush와 fsync를 한다. 깨진 줄은 무시한다.
- 종류는 `purchase`와 `refresh`, 세션 이벤트(`session`).
- 거래 상태는 `pending` → `confirmed` 또는 `rejected` 또는 `uncertain`.

| 상태 | 뜻 |
|---|---|
| `pending` | 실제로 재화가 빠져나가는 탭 직전에 기록하고 디스크에 먼저 쓴다. 구매는 구매 버튼, 갱신은 확인 버튼이다 |
| `confirmed` | 같은 상품의 수량 표시가 1/1 → 0/1로 바뀐 것을 확인했다 |
| `rejected` | 확인을 마쳤는데 수량 표시가 여전히 1/1이다. 구매가 일어나지 않았다 (잔액 부족 추정) |
| `uncertain` | 확인을 마쳤는데 수량을 읽을 수 없거나 상품을 찾지 못했다. 중지·예외로 확인을 끝내지 못한 경우도 포함 |

- 레코드 필드: `ts`, `session`, `seq`, `tx`, `kind`, `item`, `frame`, `cost_gold`, `cost_skystones`, `status`.
- 세션 시작 때 이전 세션의 `pending`을 모두 `uncertain`로 기록한다. 재시도하지 않는다.
- 확인을 마치고 난 뒤 `rejected` 또는 `uncertain`이면 `ERR_TRANSACTION_UNKNOWN`(FAILED)으로 실행을 끝낸다. 자동 재시도하지 않는다. "미확인 거래" 집계는 `uncertain`만 센다.
- 중지나 예외로 확인이 끊긴 `uncertain`은 5.3의 종료 규칙을 따른다 (중지면 CANCELLED, 예외면 FAILED).
- 갱신은 확인 버튼 탭이 받아들여지면 `confirmed`로 기록한다. EAB와 같고, 갱신 후 실제 재화 변화는 2단계 OCR에서 확인한다. 갱신 버튼을 탭한 뒤 확인 버튼을 탭하기 전에 멈추면 아무것도 기록하지 않는다 (재화가 나가지 않았다).
- 파일이 5MB를 넘으면 `journal.1.jsonl`로 돌린다.
- 계정 식별자와 화면 이미지는 기록하지 않는다.

### 5.5 Device 포트 (`ports.py`)

```python
Frame(seq, captured_at, width, height, image)

Device.capture() -> Frame
Device.tap(x, y, frame)
Device.swipe(x1, y1, x2, y2, duration_ms, frame)
Device.stop_requested() -> bool
Device.sleep(seconds)
```

- `capture()`은(는) 실패하면 0.3초 간격으로 3회까지 다시 시도하고, 그래도 실패하면 `ERR_CAPTURE`.
- 프레임 크기가 1280×720이 아니면 `ERR_DISPLAY`.
- `tap`과 `swipe`은(는) 가장 최근 캡처한 프레임만 받는다. 다른 프레임이면 `ERR_AGENT`. 오래된 프레임에 대한 입력을 막는다.
- `tap`과 `swipe`은(는) 입력 직전에 `stop_requested()`를 확인하고 참이면 `StopRequested`를 던진다. 러너와 디바이스가 둘 다 확인한다.
- `MaaDevice`: `context.tasker.controller`를 감싼다. 캡처는 `post_screencap().wait().get()`, 입력은 `post_click`/`post_swipe`. 입력 결과가 실패했을 때 중지 중이면 `StopRequested`, 아니면 `ERR_CONTROLLER`. 프레임워크는 중지가 요청된 뒤의 입력을 버리기 때문이다. 좌표는 캡처 좌표계 그대로 쓴다.

### 5.6 Perception 포트 (`shop/perception.py`)

```python
Match(box, score)
Listing(item, box, button, state)          # state: 'available' | 'sold'
Baseline(item, item_box, button_box, counter_mask, item_image)

find_item(frame, item, around=None) -> Match | None       # around가 있으면 ±24px만 탐색
find_button(frame, name, roi=None) -> Match | None        # buy, confirm, refresh
find_listing(frame, item, around) -> Listing | None       # 같은 행의 구입 버튼과 수량 상태
purchase_outcome(frame, baseline) -> 'sold' | 'available' | 'unknown'
region_changed(before, after) -> bool                     # 스크롤·갱신 전후 비교
```

구현은 둘이다.

- `FakePerception`: 테스트가 응답을 미리 준비한다.
- `MaaShopPerception`: `context.run_recognition_direct`로 TemplateMatch를 돌리고, NumPy로 나머지를 계산한다.

`MaaShopPerception`의 판정은 EAB `ImageMatcher.match_template`와 같은 식이다.

- EAB의 점수 = `min(shape, color)`. `shape`는 마스크를 쓴는 `TM_CCOEFF_NORMED`, `color = 1 - sqrt(SQDIFF / (마스크 픽셀 수 × 3)) / 255`.
- 포트의 점수 = `min(MaaFramework TemplateMatch 점수, color)`. TemplateMatch는 같은 OpenCV 호출이므로 `shape`와 같다. `color`는 일치 위치의 잘라낸 영역에서 NumPy로 계산한다 (영역이 작아 저렴).
- 따라서 EAB의 임계값을 그대로 쓴다: 아이템 0.95, 버튼 0.92, 구입 버튼 후보 0.82, 확인용 버튼 모양 0.80.
- 수량 표시("1/1", "0/1")는 EAB와 같이 글리프 모양 비교로 읽는다. Otsu 이진화, 연결 성분 3개 추출, 20×28 리샘플, Dice 계수 0.80 이상이고 격차 0.12 이상. OCR은 쓰지 않는다. EAB에서 OCR은 보수용이었다.
- EAB의 `shape_only` 판정은 TemplateMatch가 밝기·대비 변화에 불변이므로 같은 호출로 대체한다. 판매 완료로 어두워진 아이템도 위치를 찾을 수 있다.
- EAB의 `stable_inner`(안쪽 12%~88% × 12%~80% 잘라내기)는 변환 스크립트가 미리 만든 `*_inner.png`로 대체한다.

### 5.7 비밀상점 러너 (`shop/runner.py`)

EAB `SecretShopBot.run`의 알고리즘을 이식한다. 회차 하나는 다음과 같다.

```
회차 n (1..N):
  중지 확인
  [1페이지] 캡처 → 사용 아이템 각각 전체 화면 탐색 (아이템당 최고 1건)
  발견한 각 아이템: 구매()
  아래로 스와이프 (x=0.75W, y=0.75H→0.25H, 200ms), 0.5초 대기
  [2페이지] 캡처 → 스크롤 전 프레임과 비교 → 변화가 없으면 아래 2회, 위 2회 재스크롤
             → 탐색 → 발견한 각 아이템: 구매()
  n < N 이고 유료 갱신 허용 수가 남았으면 갱신()
```

구매 하나의 절차와 EAB와의 차이는 6절 표와 같다.

### 5.8 실행 조각 (`maa/action.py`)

`ScriptSlice.run`(`SecretShopSlice`와 `PenguinSlice`의 기반, 13절)은 한 번에 다음 중 하나까지 실행하고 반환한다.

- 종료 상태에 도달
- 중지 플래그 관측
- 조각 시간 경과. 유료 모드는 조각 시작 후 240초, 무료 모드는 60초 대기. 회차 경계에서만 확인하고 거래 중간에는 끊지 않는다

유료 모드에서 조각 하나의 최대 시간은 240초 + 한 회차이다. 호스트 제한 10분보다 훨씬 작다. 조각은 항상 최소 한 회차를 진행한다. 예산이 0이어도 회차 없이 재진입만 반복하지 않게 한다.

러너의 모든 대기는 0.1초 단위로 쪼개 중지를 확인한다. 긴 고정 대기(최대 2초)가 중지 반응을 늦추지 않게 한다.

| 종료 상태 | 반환 | 호스트에 보이는 태스크 상태 |
|---|---|---|
| 계속 진행 | `True` | 다음 조각이 바로 시작된다 |
| COMPLETED, CANCELLED | `StopTask` 직접 호출 후 `True` | succeeded |
| FAILED | `False` | failed |

- 조각 사이의 상태는 에이전트 프로세스 안에만 둔다. 저널은 디스크에 있다.
- 종료 상태를 본 뒤 같은 태스크가 다시 시작되면 새 세션을 시작한다.
- 결과 요약 줄(상태, 사유, 갱신 수, 하늘석, 골드, 아이템별 수량, 미확인 거래)을 표준 출력과 `debug/eabmobile.log`에 남긴다. 호스트 로그 내보내기의 `logs.include`(`debug/**/*.log`)에 포함된다.
- `run` 안의 모든 예외를 잡는다. 예외는 `ERR_AGENT`로 기록하고 `False`를 반환한다. 예외를 새어 나가면 태스크가 성공으로 처리된다.
- 무료 갱신 모드: 조각 하나는 60초 이하 대기(0.2초마다 중지 확인)와 스캔 한 회차로 이루어진다. 다음 스캔 시각은 회차 시작 시각 + 15분이다. 대기를 `run` 안에서 조금씩 쓰는 이유는 조각이 10분을 넘지 않게 하면서 중지에 즉시 응답하기 위해서이다.

설정 전달. `interface.json`의 옵션이 노드의 `custom_action_param`으로 들어온다.

- 숫자 세 개는 `input` 옵션 하나가 `SecretShopBegin` 노드에 쓴다: `{"refresh_count": "{refresh_count}", ...}`.
- 스위치 네 개는 각각 자기 전용 노드의 `attach`에 쓴다: `SecretShopOptBuyMystic` 등. 여러 옵션이 같은 노드의 한 키를 덮어쓰면 나중 것이 앞선 것을 통째로 대체하기 때문에 노드를 나눈다. 운반 필드가 `custom_action_param`이 아닌 이유는 파이프라인 스키마가 그것을 `action: Custom` 노드에만 허용하기 때문이다.
- 에이전트는 두 곳을 합쳐 `ShopSettings`를 만든다. 없는 필드는 기본값.

### 5.9 Android 연결

`interface.json`에 추가하는 것:

| 항목 | 내용 |
|---|---|
| 태스크 `SecretShop` | 진입점 `SecretShopLaunch`, 옵션 다섯 개 |
| 옵션 `ShopNumbers` | `input`. `refresh_count`, `max_skystones`, `max_gold` |
| 옵션 `ShopBuyMystic` 등 | `switch` (Yes/No) 네 개 |

`resource/pipeline/shop.json`의 노드:

| 노드 | 내용 |
|---|---|
| `SecretShopLaunch` | `StartApp` (`com.stove.epic7.google`), `next: SecretShopBegin` |
| `SecretShopBegin` | `DirectHit` + `Custom SecretShopSlice`, `next: 자기 자신`, `timeout: -1` |
| `SecretShopOptBuy*` | 옵션 운반 노드. 실행되지 않는다 |

- 상점 화면까지의 이동은 사용자가 미리 해 둔다. EAB와 같다. 상점 화면이 아니면 CHECKING에서 안전하게 멈춘다.
- 기존 `LaunchProbe`, `AgentProbe`는 그대로 둔다. `AgentProbe`가 G2 게이트용 스모크다.
- 프로파일 `exclude`로 `__pycache__`와 `.pyc`를 패키지에서 뺀다. 로컬 테스트가 만든 바이트코드는 기기의 CPython 3.13에 쓸모없다.
- `resource-project/LICENSE`에 GPL-3.0 본문을 넣고 `interface.json`의 `license`와 프로파일 `include`에 추가한다. EAB 로직과 템플릿의 파생물이므로 GPL-3.0-only를 따라야 한다.

### 5.10 빌드 파이프라인 (`scripts/build_android.sh`)

| 변경 | 내용 |
|---|---|
| 인터프리터 | `tarfile.data_filter`가 있는 Python을 `python3`, `python3.14`, `python3.13`, `python3.12` 순으로 찾는다. `PYTHON` 환경변수로 지정 가능 |
| 버전 고정 | `upstream.lock`에 호스트 커밋과 프레임워크 태그를 둔다. 환경변수가 우선한다 |
| 코어 연동 | `--core-tag "3.13.15-maafw${MAAFW_TAG#v}"`. GitHub에 릴리스가 없으면 빌드 전에 실패한다. `AGENT_CORE_TAG`로 재정의 가능 |
| 코어 확인 | 번들 `agent-core.json`의 `provides.maafw`가 프레임워크 태그와 다르면 실패한다 |
| 사전 검사 | JDK(17 권장, 다르면 경고), SDK 루트, `platforms;android-37.0`, `cmake;3.22.1` (호스트 소스에서 읽음), NDK 설치 여부 |
| 해시 | 호스트 캐시에 내려받은 아카이브의 SHA-256을 GitHub 릴리스의 `digest`와 비교한다 |
| `local.properties` | `pi.profile`, `build.debugAbi`, `build.releaseAbi`, `build.ndkVersion` 줄을 정규식으로 지운 뒤 다시 쓴다 |
| 기록 | `dist/build-versions.txt`에 호스트 커밋, 프레임워크 태그, 코어 태그, Python, JDK, NDK, APK SHA-256을 남긴다 |
| NDK | `upstream.lock`의 `NDK_VERSION`을 `build.ndkVersion`으로 넘긴다. AGP 9.2.1이 이 호스트 커밋에서 기본으로 고르는 28.2.13676358 |
| 안내 | 끝에 "설치 전 앱 데이터 삭제 또는 앱 제거"를 출력한다 |

### 5.11 템플릿 변환 (`tools/convert_templates.py`)

- 입력: EAB clone 경로 (인자로 받는다). EAB 코드는 실행하지 않는다.
- 출력: `resource-project/resource/image/shop/`.
- 규칙: 마스크 = 알파가 0이 아닌 픽셀에서 `template_masks.json`의 제외 사각형을 뺀 것. 마스크 바깥은 초록 (0, 255, 0)으로 칠하고 3채널 PNG로 저장한다. 인식 때 `green_mask=True`.
- 대상: 아이템 3개, 버튼 5개(`buy`, `confirm`, `refresh`, `purchase`, `purchase_disabled`), 아이템 안쪽 잘라내기 3개.
- 개발용 의존성 Pillow는 `.venv`에만 설치한다.
- `--part penguin`(13절): `images/penguin/`의 알 10단계·스티그마 3단계 축척과 +1·Max·50/50·닫기. 축척은 EAB와 같은 OpenCV로 만들어 이 부분에만 `opencv-python-headless`(EAB 고정 4.8.1.78)가 필요하다. APK에는 들어가지 않는다.

## 6. 구매 절차와 EAB와의 차이

| 단계 | EAB | 포트 |
|---|---|---|
| 구입 전 확인 | 아이템을 ±24px에서 다시 찾고 같은 행의 버튼과 수량을 읽는다. 3회까지 읽기 전용 재확인 | 같음 |
| 수량 0/1 | 건너뛴다 (성공 처리) | 같음. 통계에 `skipped`로 센다 |
| 버튼·수량 미확인 | 실행 실패 | `ERR_RECOGNITION`으로 종료 |
| 골드 한도 | 없음 | 탭 전에 `확정 골드 + 가격 > max_gold`이면 `GOLD_LIMIT`으로 정상 종료. 입력 없음 |
| 구입 탭 → 구매 버튼 대기 | 4회 캡처. 못 찾으면 (W/4, H/2) 탭으로 닫고 실패 | 같음. 열어둔 팝업은 우리가 연 것이므로 닫는 탭을 유지하고 `ERR_UNKNOWN_SCREEN`으로 종료한다 |
| 중지 시 팝업 닫기 | 탭한다 | 하지 않는다. 중지 확인 후 입력 금지 |
| 구매 탭 | 없음 | 탭 전에 저널에 `pending`을 기록하고 fsync |
| 완료 확인 | 최대 `verify_retries` + 3회 (아이템을 못 찾을 때만 추가). 수량 0/1이고 마스크 픽셀이 `max(6, 1.5%)` 이상 바뀌어야 성공 | 같음 |
| 확인 결과 | 미확인이면 실패 | 수량이 여전히 1/1이면 `rejected`, 읽을 수 없으면 `uncertain`. 둘 다 `ERR_TRANSACTION_UNKNOWN`으로 종료 |
| 성공 후 팝업 닫기 | (W/4, H/2) 탭 | 같음 (EAB 현장 검증 동작 유지) |
| 실패 후 팝업 닫기 | (W/4, H/2) 탭 | 하지 않는다. 화면 상태를 모르는 채 입력하지 않는다 || 갱신 | 갱신 버튼 → 확인 버튼 5회 대기 → 탭. 실패하면 위로 스크롤 후 1회 재시도 | 탭을 한 번도 하지 않았을 때만 재시도한다. 갱신 버튼은 탭했는데 확인 버튼을 못 찾으면 `ERR_UNKNOWN_SCREEN`으로 종료 |
| 하늘석 한도 | 횟수 × 3으로만 계산 | 갱신 전에 `유료 갱신 수 + 1 > 허용 수`이면 `SKYSTONE_LIMIT`으로 정상 종료 |
| 캡처 실패 | "없음"으로 취급 | 3회 재시도 후 `ERR_CAPTURE` |
| 2페이지 스크롤 | 회차 시작 프레임으로 스와이프 | 구매 뒤의 최신 프레임으로 스와이프. 스크롤 판정은 회차 시작 프레임의 이미지와 비교 |
| 구매 버튼 탐색 | 전체 화면 | 방금 탭한 구입 버튼 상자 밖에서만 찾는다. 그 안의 수량 상자가 구매 버튼 템플릿과 0.928로 일치한다 |
| 대기 | 고정 대기 | 0.1초 단위로 쪼개 중지 확인 |
| 상점 화면 확인 | 없음 (갱신 버튼이 없을 때만 실패) | 시작할 때 갱신 버튼으로 확인 |

시간 상수는 EAB 기본값을 그대로 쓴다: 구입 탭 후 0.5초, 구매 버튼 대기 0.5초 간격, 확인 간격 0.3초, 가림 재확인 1.0초, 스크롤 후 0.5초, 갱신 확인 대기 0.5초 + 0.3초 간격, 갱신 후 1.0초, 팝업 닫기 0.3초.

## 7. 테스트

### 7.1 표준 라이브러리 단위 테스트 (기본 `python3`으로 실행)

가짜 디바이스·가짜 인식·가짜 시계로 러너와 코어를 검증한다.

| 구분 | 사례 |
|---|---|
| 정상 | 목표 도달, 하늘석 한도, 골드 한도(구매 호출 없이 종료) |
| 거래 | `rejected`와 `uncertain` 뒤 입력 0건·재시도 0건, 구매 탭 전 `pending` 기록 순서 |
| 중지 | 탭 직전 중지(입력 0건), 거래 중 중지(`uncertain` 기록), stop 이후 `post_*` 호출 없음 |
| 안전장치 | 오래된 프레임 거부, 1280×720 아닌 프레임, 캡처 실패 3회 후 `ERR_CAPTURE` |
| 인식 실패 | 상점 화면 아님, 버튼·수량 미확인 |
| 저널 | 이전 세션 `pending`을 `uncertain`로 정리, 덧붙인 줄의 내구성, 크기 상한 |
| 설정 | 범위·타입 거부, 구매 대상 없음 |
| 무료 갱신 | 60초 조각 대기, 15분 주기 |

### 7.2 실제 엔진 테스트 (`.venv`으로 실행, `maa`가 없으면 건너뜀)

- `SecretShopSlice`를 실제 `Resource`에 등록하고 실제 태스크로 돈다.
- 옵션 패치 → 설정 로드.
- 조각 재진입, `StopTask` 정상 종료, `False` 오류 종료.
- 중지 전파: `post_stop()` 뒤 입력 0건, 정지까지 시간 측정.
- 예외 안전성: `run` 안에서 예외가 나도 태스크가 failed로 끝난다.
- 인식: 변환한 EAB 템플릿으로 합성 화면과 EAB의 실제 상점 프레임 1장(`friendship_sold_20261023.npz`)에 대해 위치·점수·수량 상태를 확인한다.
- 펭귄(13절): EAB의 실제 영어 캡처 2장(`penguin_english_shop_20261024.npz`)으로 앵커 위치가 EAB 테스트의 기대값과 같은지, `PenguinSlice`로 클릭 순서가 EAB 테스트와 같은지 확인한다.

### 7.3 점수 일치 검증

EAB의 `shape` 항(마스크 TM_CCOEFF_NORMED)을 NumPy로 독자적으로 구현해 같은 위치의 MaaFramework 점수와 비교한다 (`test_perception.py::test_score_is_the_masked_ncc_eab_computes`). OpenCV는 쓰지 않는다: MaaFramework가 자체 OpenCV를 내장해서 한 프로세스에 같이 로드하면 안전하지 않다. 측정 결과 6종 템플릿에서 오차 3e-7 이내. EAB 패키지 코드는 실행하지 않는다.

### 7.4 명세 §8 항목별 상태

| 검수 | 이번 라운드에서 검증되는 곳 |
|---|---|
| API/PI | PI 스키마 파일로 정적 검증. 실제 호스트 파서는 실기기 필요 |
| Agent | 데스크톱 실제 엔진. 실기기 ABI·런타임은 실기기 필요 |
| Display | 실기기 필요 |
| 구매 | 데스크톱 (가짜 디바이스) |
| 한도 | 단위 테스트 |
| 중지 | 데스크톱에서 시간 측정. 실기기 목표 2초는 실기기 필요 |
| 호환성 | 실기기 필요 |
| 안정성 | 실기기 필요 |
| 업데이트 | 저널 정리 동작은 단위 테스트. 실제 업데이트는 실기기 필요 |

### 7.5 실기기 체크리스트

`docs/BUILD.md`를 갱신하고 사용자와 함께 진행한다. G0(APK 설치·Shizuku), G1(가상 디스플레이 렌더링), G2(에이전트 스모크), G3(캡처·입력), G4(NumPy·인식), G5(권한 소실·화면 꺼짐).

## 8. 검토한 대안

| 대안 | 결정 | 이유 |
|---|---|---|
| 파이프라인이 각 단계를 주도하고 에이전트는 작은 CustomAction만 제공 | 기각 | 구매 확인 루프·저널·한도가 JSON과 코드에 나뉘어 테스트가 어렵다. EAB 동작을 1:1로 옮기기도 어렵다 |
| OpenCV를 Android용으로 직접 빌드 | 기각 | 빌드·유지 비용이 크고 프레임워크가 최적화된 TemplateMatch를 이미 제공한다 |
| 잔액·가격 OCR을 이번 라운드에 포함 | 기각 | 실제 화면 자료가 1장뿐이고 OCR 모델도 번들에 없다 |
| 갱신 후 상점 내용이 바뀌었는지 확인 | 기각 | 같은 상품이 다시 나오면 오탐으로 실행을 멈춘다. 갱신 실패는 하늘석을 더 많이 센 방향이라 안전하다 |
| 성공·실패 모든 경우에 EAB의 (W/4, H/2) 탭 유지 | 부분 채택 | 성공 뒤와 우리가 연 팝업은 유지. 중지 뒤와 실패 뒤에는 하지 않는다 |
| 한 조각에서 전체 실행 | 기각 | 호스트가 호출 하나를 10분으로 제한한다 |

## 9. 리스크와 미검증 항목

| 항목 | 내용 | 대응 |
|---|---|---|
| 실기기 미검증 | APK 설치, Shizuku, 가상 디스플레이, 캡처·입력, 에이전트 런타임 | 7.5 체크리스트 |
| 인식 정확도 | 실제 상점 화면 자료가 1장. 한국어 클라이언트 자료 없음 | 합성 화면으로 시작, 실제 한·영 스크린샷 확보 후 회귀 데이터 보강 |
| 가격·수량 가정 | 골드 가격과 수량을 소스에서 확인하지 못했다 | 2단계 OCR에서 검증 |
| 잔액 부족 화면 | 게임이 보여 주는 화면을 모른다 | 수량이 그대로면 `rejected`로 기록하고 종료 |
| 팝업 닫기 탭 | (W/4, H/2)는 EAB 현장 동작. 실제 화면 검증 필요 | 성공 경로만 유지 |
| 구매 버튼 오탐 | 대화상자가 없을 때 구매 버튼 템플릿이 행의 수량 상자에 0.928로 일치한다(EAB도 같은 템플릿·임계값) | 방금 탭한 구입 버튼 상자 안의 후보는 무시 |
| 실제 게임 화면 자료 부족 | 사용 가능한 행·구매 대화상자·팝업은 합성 화면으로만 검증 | 실제 한국어·영어 스크린샷 확보 후 회귀 데이터 보강 |
| 에이전트 모드 전달 경로 | `run_recognition_direct`, `run_action_direct`(StopTask), `get_node_data`, `stopping`이 에이전트 프로세스에서 호스트로 전달되는지 소스로 확인했다 (`RemoteContext.cpp`, `RemoteTasker.cpp`, `RemoteResource.cpp`). 실행으로 확인한 것은 데스크톱 모드뿐이다 | 실기기 G2·G4에서 실행 확인 |
| 화면 꺼짐 | Android 10~12에서 가상 디스플레이가 메인 화면 전원을 따르는 것으로 보임 (호스트 문구 기반) | G5 |
| 라이선스 | EAB GPL-3.0-only 파생, 호스트 AGPL-3.0, 게임 이미지 재배포 권리 | 배포 전 검토. `docs/UPSTREAM.md`에 명시 |

## 10. 기기 피드백 반영 (v0.1.1)

v0.1.0 debug APK를 사용자가 폰에 설치한 뒤 (1) 화면이 중국어다, (2) 자체 점검만 동작하고 게임 시작·비밀상점은 아니다, (3) 한국어 번역을 전부 하라고 보고했다. 기기 로그는 받지 않았고, 기기 없이 확인할 수 있는 것만 확인해 고쳤다.

| 보고 | 확인한 사실 | 변경 |
|---|---|---|
| 중국어로 보인다 | 호스트 언어 리소스가 중국어·영어 둘뿐이다. 화면 문구는 시스템 언어를 따른다(`LocalizedTextRenderer`가 `currentTag()`를 씀). "영어가 아니면 중국어"로 박힌 `projectLocaleTag`는 PI 번역 언어에만 쓰인다 | `host-overlay/app/src/main/res/values-ko/strings.xml`에 문구 960개·복수형 14개 번역. 빌드 때 호스트에 복사했다가 지움. `tools/check_korean_overlay.py`로 원문과 대조 |
| 게임 시작이 조용히 안 될 수 있다 | 시작 인텐트를 못 만들면 호스트가 경고만 남기고 false를 돌려준다. 구글 플레이 패키지명만 확인됐고 다른 스토어 패키지명은 확인되지 않았다 | `GamePrepare` 노드를 `StartApp` 앞에 둠. 순수 함수 `eabmobile/game.py`가 `pm list packages` 출력에서 패키지를 고른다. 확실하지 않으면 기본값 유지 |
| 해상도 프리셋에 따라 인식이 어긋날 수 있다 | 캡처 크기 설정은 에이전트 모드에서도 전달된다(`RemoteController.cpp`) | `GamePrepare`가 짧은 변 720을 명시적으로 설정. 실제 엔진 테스트에서 1080P → 1280×720, 탭 좌표 역변환 확인 |
| 무엇을 어떻게 실행해야 하는지 알 수 없다 | 미리보기가 터치를 가상 디스플레이로 전달한다. 가상 디스플레이에 이미 떠 있는 앱은 다시 죽지 않는다 | 작업 이름을 "1단계 · 게임 실행"·"2단계 · 비밀상점 자동 구매"로, 환영 메시지에 네 단계 사용 순서를 적음. 작업 진입점을 `GameLaunchPrepare`·`SecretShopPrepare`로 |

검증: 호스트의 실제 `ProjectLoader`를 단위 테스트로 돌려 소스 폴더와 APK 내용 모두 오류·경고 없이 로딩됨을 확인했다. APK의 네이티브 라이브러리 의존성 127건은 모두 충족된다. 빌드 스크립트는 APK의 언어 구성에 `ko`가 있는지 확인한다.

남은 것: 기기에서 실제로 무엇이 어긋났는지는 로그 없이 모른다. 가상 디스플레이에서 게임이 제대로 그려지는지, 실제 게임 화면에서 인식이 맞는지는 여전히 미검증이다. 상점 화면까지 가는 자동화는 없어 사용자가 미리보기 안에서 직접 이동해야 한다.

## 11. 전용 앱 UI (v0.1.2)

v0.1.1을 쓴 사용자가 (1) 언어 설정에서 한국어를 골라야 하겠다, (2) 전용 앱이니 "구성 만들기 → 작업 추가 → 시작" 대신 스크립트마다 실행 버튼을 따로 두자고 했다. 이건 설계 8절에서 기각했던 "파이프라인·호스트 UI를 그대로 쓴다"와 반대되는 요구다. 사용자가 전용 앱을 원하므로 호스트의 화면 코드를 최소한으로 바꾸는 쪽으로 갈아탔다.

| 확인한 사실 | 근거 |
|---|---|
| 언어 선택 메뉴는 `SettingsScreen.kt`에 네 항목(따라 시스템·중국어·영어)으로 박혀 있고 그 외 값은 영어로 간주한다 | `LanguageChoice` |
| 호스트가 시작하며 AppCompat 의 저장된 언어로 앱 언어를 되돌린다(`autoStoreLocales=true`). 시스템 언어가 한국어가 아닌 기기에서는 언어 메뉴에서 한국어를 골라야 한다 | 에뮬레이터에서 adb로 넣은 앱 언어가 지워짐 |
| 시작은 구성 저장소의 활성 구성을 읽고, 구성 만들기·선택은 같은 저장소를 순차적으로 갱신한다 | `RunLauncher.launch`, `UserConfigurationStore.update`, `for (intent in intents) handle(intent)` |
| PI `preset[]`이 구성 템플릿이다. `CreateFromTemplate`은 구성을 만들어 활성화한다 | `SessionViewModel` |

설계: `host-overlay/app/src/main/java/com/aliothmoon/maafw/ui/tasks/EabScriptLauncher.kt`(패널)와 `host-overlay/patches/0001-eab-ui.patch`(호스트 기존 파일 세 곳). 패널은 `state.templates`를 순서대로 보여 주고, 버튼 하나가 "구성이 없으면 만들기 → 있으면 선택 → 시작"을 순서대로 보낸다. 실행 중에는 그 스크립트의 버튼만 "중지"로 누를 수 있다. 이식되지 않은 펭귄런·차원탐사는 "준비 중"으로 고정해 둔다(펭귄런은 v0.1.4(13절), 차원탐사는 v0.2.0(15절)에서 실행 버튼으로 바뀌었고 "준비 중" 행은 없다).

빌드 스크립트는 패치를 `git apply`로 적용하고 끝나면 `git checkout`으로 원복한다. 소스 상태의 해시가 바뀌면 증분 Kotlin·dex 산출물을 먼저 지운다(꼬임을 한 번 겪음).

검증은 에뮬레이터(Android 14, arm64)로 했다: 언어 메뉴에서 한국어를 고르면 화면 전체가 한국어가 되고, 스크립트 버튼이 구성을 만들고 전환하며 중복이 없다. 실행 중 "중지"로 바뀌는 것과 중지로 멈추는 것은 에뮬레이터에서 Shizuku가 없어 확인하지 못했다.

| 대안 | 결정 | 이유 |
|---|---|---|
| 호스트 UI를 그대로 두고 안내문만 한국어로 | v0.1.1에서 시도, 사용자가 거부 | 구성·작업 추가 단계가 전용 앱에 맞지 않음 |
| 패널이 작업 목록(구성 편집·로그)을 대체 | 기각 | 실행 로그 패널이 그 안에 있어 지우면 로그를 볼 수 없음 |
| 버튼 하나로 "만들기 + 시작"을 같은 틱에 보내기 | 채택 | 명령이 순차 처리되고 시작이 저장소를 읽으므로 안전. 첫 사용에 한 번만 만들어짐 |

## 12. 스크립트 옵션 (v0.1.3)

사용자가 원본 EAB 비밀상점의 옵션·체크박스를 언급하며 "옵션을 고르고 버튼을 누르는 게 맞다"고 했다. 원본(`docs/EAB_INVENTORY.md` §5)과 대조해 다음을 정했다.

| 원본 | 결정 |
|---|---|
| 구매 아이템 + Buy Friendship Points (체크박스) | PI `checkbox` 옵션 하나("구매 대상")로 세 아이템을 모두 둔다. 스위치 세 개보다 원본에 가깝다 |
| Max Purchase Verify Retries | 숫자 입력 `verify_retries` (1~10, 기본 3). 에이전트에는 이미 있던 값 |
| 임계값 6개 | 노출하지 않는다. 실제 화면 자료가 1장뿐이라 사용자가 조절할 근거가 없다 |
| MuMu 모드 | 해당 없음(에뮬레이터 전용) |

전달: 체크박스는 선택한 선택지만 각자의 운반 노드에 `attach` 패치를 보낸다. 운반 노드의 기본값은 모두 `false`로 바꿨다(기본값이 `true`이면 끌 수 없다). 하나도 선택되지 않은 채로 실행되면 옵션을 적용하지 않은 클라이언트로 보고 기본 구매 대상을 쓴다. 호스트는 `min_count: 1`으로 하나 이상을 강제한다.

UI: 스크립트 행에 옵션 버튼. `TaskWorkspace`에 `openOptionsForInstanceId`를 추가해 바깥에서 특정 작업의 옵션 창을 열 수 있게 했고, `TasksContent`가 "구성 활성화 → 첫 작업의 옵션 창"을 잇는다. 옵션 창 맨 아래의 "여기서부터 실행"은 구성에 작업이 하나뿐이므로 그 스크립트만 실행한다.

검증: 호스트 실제 파서 진단 0건, 에뮬레이터에서 옵션 창과 체크박스 동작 확인 (`docs/img/secret-shop-options.png`).

빌드 환경: 이 컴퓨터의 iCloud 동기화가 빌드 트리에 "이름 2.ext" 사본을 만들어 빌드가 깨졌다. 호스트 체크아웃을 `~/.cache/eab-mobile`로 옮기고, 빌드 스크립트가 소스의 중복 사본을 찾으면 멈춘다.

## 13. 펭귄런 이식 (v0.1.4)

사용자가 펭귄런·차원탐사로 계속 진행하라고 했다. 원본 EAB `src/penguin_bot.py`(570줄)와 테스트 둘(`test_penguin_visual_anchors.py`, `test_penguin_button_masks.py`)을 읽고 옮겼다. 원본의 펭귄 설정은 "구매 사이클 횟수"(기본 10) 하나뿐이라 옵션도 숫자 입력 하나("구매 횟수")다.

| 확인한 사실 | 근거 |
|---|---|
| 알·스티그마 아이콘·+1·50/50·닫기 템플릿은 마스크 없는 3채널이다. Max 상자만 `template_masks.json`으로 글자 부분을 제외하고 점수가 min(모양, 색)이다 | `images/penguin/`, `ImageMatcher._load_template`, `match_template` |
| 축척 템플릿은 `cv2.resize`로 만든다. 3채널은 1보다 작으면 `INTER_AREA`, 크면 `INTER_CUBIC` | `PenguinBot._load_template` |
| OpenCV의 `INTER_AREA`는 정수 배율이 아니면 면적 평균이 아니다. 공식을 NumPy로 옮긴 결과와 실제 OpenCV가 픽셀당 최대 65단계 달랐다. 4.8.1과 4.14.0은 같은 결과를 낸다 | OpenCV 두 버전으로 실험 |
| EAB 저장소에 실제 영어 캡처 2장(펭귄 둥지 목록, 50/50 구매 팝업)이 있고 테스트가 기대 박스와 클릭 좌표를 적어 둔다 | `tests/fixtures/penguin/english_shop_20261024.npz` |
| 최종 구매의 스티그마 아이콘은 0.95 축척에서 0.9315다. 임계값 0.90까지 0.03이라 축척 템플릿이 정확해야 한다 | 같은 캡처에 OpenCV로 계산 |

설계:

- `penguin/settings.py`: `PenguinSettings(cycle_count)`와 EAB 고정값(축척, ROI, 임계값 0.90), `PenguinTimings`.
- `penguin/perception.py`: `Hit`과 `PenguinPerception` 프로토콜. 알, 구매 버튼, +1, Max, 50/50, 최종 구매, 닫기.
- `penguin/runner.py`: `PenguinRunner`. 회차·재시도·대기는 EAB와 같다. 실패 경로는 회차 안에서 원본처럼 되돌리고, 지출 뒤의 실패만 예외로 올린다.
- `maa/penguin_perception.py`: MaaFramework에 축척 매개변수가 없어 축척마다 `TemplateMatch`를 한 번 돌린다. 알 탐색은 x 0~(344+알 폭) 띠로 좁혔다(찾는 집합은 화면 전체와 같다). 색 항은 Max 상자에만 적용한다.
- `session.py`의 `SessionRunner`: 두 러너가 공유하는 세션 상태·저널·중지·캡처 재시도·최신 프레임 검사. `maa/action.py`의 `ScriptSlice`가 조각 액션의 공통 부분이다.
- PI: 작업 `PenguinRun`(진입 `PenguinPrepare`), 프리셋 `ScriptPenguin`, 입력 옵션 `PenguinNumbers`. 파이프라인 `penguin.json`은 `PenguinPrepare → PenguinLaunch → PenguinBegin`(자기 자신으로 되돌아옴).

원본과 다른 점은 명세 FR-02와 `docs/EAB_INVENTORY.md` §6에 있다. 핵심은 하나다. 최종 구매 탭 뒤에 완료 팝업을 읽지 못하면 다시 시도하지 않는다. 원본은 회차를 다시 돌려 앞선 구매가 어떻게 됐는지 모른 채 목록의 구매 버튼을 다시 누른다. 포트는 그 구매를 `uncertain`로 기록하고 중지한다.

검증: 전체 수트 161개 통과(펭귄 러너 21, 실제 캡처 인식 9, 엔드투엔드 11). EAB 실제 캡처에서 EAB 테스트의 기대 위치와 클릭 순서가 그대로 나온다. 축척 템플릿 17개는 EAB 로더가 읽는 값과 픽셀이 같다. 호스트 실제 `ProjectLoader` 진단 0건. 에뮬레이터에서 펭귄런 행과 옵션 창(`docs/img/penguin-options.png`).

| 대안 | 결정 | 이유 |
|---|---|---|
| 축척 템플릿을 NumPy로 재현 | 기각 | OpenCV `INTER_AREA`와 일치하지 않아 EAB와 다른 템플릿이 된다 |
| 축척을 버리고 1.0만 쓰기 | 기각 | 더 작게 그려지는 기기들을 위한 원본의 장치다. 720P 캡처만 놓고 보면 1.0은 1.0, 0.95는 0.8955다 |
| 화면을 축소해 1.0 템플릿에 맞추기 | 기각 | 원본과 계산이 달라 EAB 캡처로 패리티를 증명할 수 없다 |
| 결과 미확인 때 원본처럼 재시도 | 기각 | 지출 뒤 상태를 모른 채 입력하는 것은 6절의 fail-closed 원칙에 어긋난다 |
| 러너 공통 코드를 복제 | 기각 | 중지·저널 안전 속성이 스크립트마다 같아야 한다 |

실행 중 고친 것: 조각이 마감 뒤에 시작되면 아무 회차도 돌지 않고 `True`를 돌려줘 호스트가 빈 조각을 반복했다. 조각은 최소 한 회차를 진행한다. 알 탐색 띠를 x≤344로만 잡으면 띠 가장자리의 알을 놓쳤다. 알 폭만큼 넓혔다.

남은 것: 차원 탐사. 펭귄런의 실기기·한국어 클라이언트 검증.

## 14. 덮어설치 (v0.1.5)

v0.1.4까지는 빌드를 올릴 때마다 "기존 앱을 먼저 삭제"라고 안내해야 했다. 호스트 `PiInstaller`는 앱 외부 디렉터리의 표식(`pi.version`)이 `BuildConfig.VERSION_CODE`와 같은지로 프로젝트 리소스를 다시 풀지를 정하는데, 이 값은 호스트 저장소의 커밋 수(고정 커밋 `1736e50`에서는 539)라서 이 앱에서는 늘 같았다. 프로젝트(PI)가 바뀌어도 앱은 모르고, 사용자가 삭제하지 않고 덮어쓰면 옛 리소스 위에서 돌았다. 삭제하면 구성·옵션·언어 선택까지 지워진다.

| 확인한 사실 | 근거 |
|---|---|
| 표식 내용은 `versionCode.toString()`이고, 같으면 `ensureInstalled`가 바로 돌아온다 | `PiInstaller.isCurrentInstall` |
| 업그레이드 경로(`wipe = false`)는 패키지가 가져온 루트 항목만 바꾸고 그 밖(`config/`, `debug/` 등 agent 데이터)은 남긴다 | `PiInstaller.install`, `pi.roots` |
| `AssetPiPackage.archiveCrc()`는 APK 중앙 디렉터리에서 `assets/pi.zip`의 CRC를 읽는다. 스트리밍이 아니라 싸다 | `AssetPiPackage` |
| 단위 테스트의 가짜 패키지는 CRC가 없다(`null`) | `MapPiPackage`, `ZipPiPackage` |

설계: 표식 내용을 `installKey`로 바꿨다. CRC가 있으면 `"$versionCode:$crc"`, 없으면 종전대로 `versionCode`. CRC는 프로세스마다 한 번만 읽는다(`by lazy`). CRC가 없는 가짜 패키지에서는 종전 동작과 같으므로 호스트 테스트 29개는 그대로 통과한다. 옛 표식(`"539"`)은 새 형식과 다르므로 v0.1.4 이하에서 올려오는 첫 실행은 한 번 다시 풀고, 그때 구성은 남는다.

패치에 테스트 둘을 함께 넣었다: versionCode가 같고 CRC가 바뀌면 다시 풀고 패키지 밖 항목은 남기며 CRC가 같으면 다시 풀지 않는다 / versionCode만 적힌 옛 표식은 미설치로 본다. 변경을 빼면 둘이 실패하고 넣으면 통과한다(31개).

| 대안 | 결정 | 이유 |
|---|---|---|
| `interface.json`의 버전 문자열을 표식에 쓰기 | 기각 | 버전을 올리는 것을 잊으면 조용히 옛 리소스가 남는다. CRC는 내용을 따라간다 |
| 빌드 스크립트가 `versionCode`를 프로젝트 버전으로 덮어쓰기 | 기각 | `build-logic`까지 패치해야 하고 역시 번호를 올려야 한다 |
| 매번 APK를 증분 빌드해 `versionCode`를 올리기 | 기각 | 고정 커밋 원칙과 어긋난다 |

## 15. 차원탐사 이식 (v0.2.0)

원본은 EAB `src/chaos/` 4,205줄(파일 15개)과 배치 JSON 두 개다. 읽기 전용 감사 보고서 `docs/EAB_EXPLORATION_AUDIT.md`가 모든 사실(옵션·화면 26종·흐름·노드 선택·모집·OCR·템플릿 297개·대기 시간·중지·통계·위험 요소)을 파일과 줄 번호와 함께 적어 두므로, 여기서는 결정만 쓴다. 펭귄런(13절)의 5.7배 되는 분량이고 OpenCV 연산이 많아 단계를 나눈다.

### 15.1 범위

| | 결정 |
|---|---|
| 옮긴다 | 시작·테마·영웅 모집, 노드 선택과 일곱 종 노드 내부, 전투 대기와 자동 전투 한 번, 전리품·랭크업·상점 구매, 이벤트 흐름, 요약의 보스 수 판독, 목표 완주 횟수 반복 |
| 뺀다 | 일시정지·재개(호스트에 없음, 명세 FR-05), 디버그 캡처·실패 보고서·"미확인 이벤트 저장"(파일을 남기는 기능), 쓰이지 않는 `event_choice`·`hero_departure`·사용하지 않는 템플릿 |
| 원본과 같게 둔다 | 이벤트 선택은 무작위(원본도 등록된 이벤트에 규칙을 쓰지 않는다), 패배·미완주 회차는 다음 회차를 돈다(`repeat_on_failure` 항상 켜짐), 모든 좌표는 1280×720 고정 |

### 15.2 옵션 → PI

원본 GUI의 아홉 개 중 여덟 개를 옵션으로 둔다. 디버그 모드는 뺀다.

| 원본 GUI | PI 옵션 | 종류 · 기본값 |
|---|---|---|
| 기사·전사·정령사·도적 영웅 | `ExplorationHeroKnight` 등 넷 | `select`. 선택지는 원본 목록(기사 3·전사 1·정령사 2·도적 3). 기본은 원본 GUI 기본값(그림자 로제·불사형 오공·데스티나·구원자 아딘) |
| 랭크업 우선순위(1~4순위·제외) | `ExplorationRankKnight` 등 넷 | `select`. 기본은 원본(전사 1·도적 2·기사 3·정령사 제외) |
| 코스트 초과 시 대체 영웅 자동 영입 | `ExplorationFallback` | `switch`, 예 |
| 미래 투자만 구매 | `ExplorationBuyInvestment` | `switch`, 예(원본 GUI 기본값) |
| 목표 완주 횟수 | `ExplorationNumbers.target_clears` | `input`, 1 이상, 기본 1 |

전달 방식은 12절과 같다. 선택지마다 전용 운반 노드의 `attach`에 값을 쓴다. 원본 GUI는 "1순위"가 겹치면 다른 직업을 밀어 내지만, 포트는 겹침을 허용하고 원본 봇이 하는 대로 클래스 순서로 안정 정렬한다(원본도 나머지 겹침은 풀지 않는다).

### 15.3 구조

| 계층 | 파일 | 하는 일 |
|---|---|---|
| 영상 도구 | `eabmobile/maa/cv.py` | 에이전트에 OpenCV가 없으므로 원본이 쓰는 연산만 NumPy로: 회색·HSV 변환, Sobel·Canny, 팽창, 선형·면적 리사이즈, 적응 임계값, 연결 성분과 윤곽 사각형, 상관. OpenCV 4.8.1의 공개 소스 산술을 따른다 |
| 자료 | `maa/data/exploration_templates.npz`, `exploration/data/*.json` | 항목 308개(마커 297개를 원본이 로드할 때 자르는 대로, 금지 아이콘·직업 아이콘·테마 카드)와 메뉴 윤곽 모형. 배치 JSON 두 개는 원본 것을 그대로 싣는다. 축척은 실행 시점에 `resized()`로 만든다. `resource/image/exploration/*.png`는 변환 도구가 함께 내는 사람이 볼 수 있는 판이며 APK에서는 뺀다 |
| 매칭 코어 | `maa/matching.py` | 점수 지도를 NumPy로 계산한다(FFT 상관, 누적합 창 합). MaaFramework TemplateMatch는 쓰지 않는다: 봉우리 목록의 억제 창이 원본의 2배여서 원본의 "정확히 하나" 규칙을 재현할 수 없다(계획 26작업). 색 오차·고정 위치 비교·활성/비활성 비교·봉우리 규칙도 NumPy |
| 인식 | `maa/node_perception.py`(`NodePerception`), `maa/recruitment_perception.py`(`RecruitmentPerception`), `maa/noncombat.py` | 원본 `NodeObserver`·`RecruitmentObserver`의 화면 분류와 조회. `maa/exploration_perception.py`는 두 이름을 다시 내보낸다 |
| 러너 | `exploration/flow.py`(`FlowRunner`), `exploration/recruitment.py`(`PartyRecruitment`), `exploration/progression.py`(`NodeProgression`), `exploration/events.py`(`EventHandlers`), `exploration/settings.py`, `exploration/runner.py`(`ExplorationRunner`) | 원본 `PartyRecruitmentBot`, `NodeProgressionBot`, 이벤트 흐름, 반복 묶음. `SessionRunner` 위에서 돈다 |
| OCR | `maa/ocr.py`(16절) | 상점 가격·잔액, 보스 수, 영웅 순위. 모두 한글 모델(`ko`)로 읽는다: 영어 인식 모델은 같은 숫자를 0.9 미만의 확신으로 읽어(가격 50 → `' 50'` 0.855) 구매 확정이 일어나지 않는다 |
| 연결 | `maa/action.py`의 `ExplorationSlice`·`load_exploration_settings`, `maa/entry.py`의 `ExplorationNavigate`, PI 작업 `Exploration`(진입 `ExplorationPrepare`), 파이프라인 `pipeline/exploration.json`, 프리셋 `ScriptExploration` | 11절·12절과 같은 방식. 로비의 "전투" → 전투 메뉴의 "차원탐사"까지 글자를 읽어 들어간다(17절, v0.2.1) |

매칭 규칙은 원본과 같다. 최고 점수가 임계값 이상이고 색 오차(평균 절대 차이/255)가 한계 이하일 때만 적중이다. 마스크된 템플릿의 점수는 6절의 min(모양, 색)이다. 영역 크기가 템플릿과 같은 마스크 템플릿은 탐색 없이 그 위치만 비교한다.

### 15.4 원본과 다른 점

| 항목 | 원본 | 포트 |
|---|---|---|
| 조각 | 없음(한 스레드가 끝까지) | 호스트의 10분 제한이 있어 조각으로 나눈다. 봇의 호출 스택을 흐름(제너레이터)으로 옮긴다: 관찰 뒤 아무것도 하지 않았으면 `POLL`, 입력 뒤에는 `STEP`을 양보하고, 러너는 `STEP`에서 조각 시간(240초)이 지났으면 반납했다가 다음 조각에 이어 간다. 입력과 그 직전 확인 사이에는 양보가 없다(계획 28작업) |
| 상점 구매 기록 | 없음 | 구매 확정 탭 전에 `purchase` 기록을 `pending`로 쓴다(가격은 OCR로 읽은 값, 상세에 "파편 N"). 잔액 숫자가 바뀌고 안정되면 `confirmed`, 결과를 읽지 못하면 `uncertain`(원본처럼 다시 누르지 않고 멈춘다), 탭 뒤 게임의 재화 부족 안내가 보이면 `rejected` |
| 중지 | 탭 직전마다 확인 | 같음. 더해 중지 뒤·오래된 프레임에 대한 입력을 거부한다(6절) |
| 시작 화면 | 3×30초 기다림. 로비 → 전투 → 차원 탐사 메뉴는 사용자가 연다 | 포트는 그 길을 읽어 들어간다(17절, v0.2.1). 그 뒤의 3×30초 기다림은 같다. 인식 시간 초과면 실패로 끝난다 |
| 파일 기록 | 캡처·실패 보고서·미확인 이벤트 저장 | 하지 않는다. 결과는 로그와 저널 |
| 휴식 노드에서 전원 MAX | 원본은 실패로 끝난다(테스트 없음) | 같게 둔다. 랭크업 대상이 없으면 원본의 오류 문구로 실패 |

입력 이력 플래그(스토리 건너뛰기 확인·상점 나가기 확인·보급 나가기 확인·영웅 보상 건너뛰기 확인·이벤트 도입·검증된 노드·이벤트 맥락·거절한 선택지)는 원본의 무장·해제 순서를 그대로 옮긴다. 글자 없는 확인·취소 단추는 맥락 없이 인식되므로, 이 플래그들이 "확인"을 누를 수 있는 유일한 근거다.

### 15.5 검증

- 영상 도구: 개발 기계에서 OpenCV 4.8.1과 비교한다(원본 템플릿과 실제 캡처 272장). 회색·HSV·선형 리사이즈·연결 성분은 비트 단위 일치가 목표, Canny·적응 임계값은 판정 일치가 목표. 결과는 `docs/TEST_REPORT.md`에 적는다. 이 비교에는 OpenCV가 있어서 평소 테스트 수트에는 넣지 않는다.
- 인식·러너: EAB 실제 캡처 28장과 테스트의 기대값(`EAB_EXPLORATION_AUDIT.md` 12절)을 실제 엔진 대조에 쓴다. 순수 논리 테스트(회차 계산·팝업 재시도·같은 페이지 반복·구매 규칙·필터 재시도·영웅 모집 재시도·랭크 우선순위)는 행동 규격으로 옮긴다.
- 엔드투엔드: 실제 캡처를 순서대로 내보내는 가짜 화면으로 출하 파이프라인·`ExplorationSlice`·저널을 돈다. 에뮬레이터에서도 같은 방식으로 돌린다(가짜 게임이 캡처를 가상 화면에 띄운다, 15.7).

### 15.6 단계

| 작업 | 내용 | 완료 조건 |
|---|---|---|
| 20 | `maa/cv.py` | OpenCV 대조 결과 기록, 단위 테스트 |
| 25 | 템플릿·배치 자료 변환 | 297개 픽셀 동일 확인, 리소스 시험 |
| 26 | 매칭 코어 | 원본 `matches`·고정 위치·축척 규칙 대조 |
| 27 | 화면 분류·조회 | 실제 캡처 28장의 분류·좌표가 원본 기대값과 같음 |
| 28 | 모집 러너·설정·통계 | 모집 재시도·필터·코스트 초과 규칙 시험 |
| 29 | 노드 진행 러너·이벤트 흐름·반복 | 순수 논리 시험, 실제 캡처 재생 |
| 30 | PI·파이프라인·패널·문서·APK v0.2.0 | 에뮬레이터 확인, 실기기는 미검증 |
| 31 | 로비 → 전투 → 차원탐사 진입 (v0.2.1, 17절) | 에뮬레이터 확인, 실기기·실제 게임 화면은 미검증 |

계획의 21~24작업은 그 사이에 들어온 v0.1.6 요청(16절)이 썼다. 차원탐사 단계는 25~31작업이고 모두 끝났다. 32작업(18절)은 사용자 보고 셋이다.

남은 것: 실기기(속도·발열), 한국어 클라이언트 화면 전체(원본 템플릿은 한국어 클라이언트에서 잘랐지만 실제 캡처 자료는 영어 판이 많다), 영어 판에서의 상점 구매(원본에도 자료가 없다), 240초 조각 경계와 모집·노드 지도·전투·이벤트 화면의 기기 재생.

### 15.7 30단계에서 확인한 것

| 항목 | 내용 |
|---|---|
| 시작 위치 | v0.2.0에서는 원본처럼 탐사 시작 화면에서만 시작했다(로비 진입 없음). 사용자가 "로비에서 전투 → 차원탐사 메뉴를 들어가야 한다, 자동화 하자"고 알려 와 v0.2.1에서 읽는 진입을 넣었다(17절). 위 연결·시작 화면 행은 고쳤다 |
| 실행된 적 없는 테스트 | 옵션 → 설정 테스트와 파이프라인 스키마 검사는 실제 엔진이 필요해 표준 라이브러리 실행에서는 건너뛰어진다. 표준 실행의 결과만 보고 끝냈다가 엔진 전체 실행에서 셋이 실패했다(파이프라인 파일 목록에 `exploration.json` 누락, 테스트의 호출 인자·순위 기대값 오류). 구현은 원본과 같았고 테스트를 고쳤다. 건너뛰어진 테스트는 통과가 아니다 |
| 기기 위의 인식 | 에뮬레이터에서 NumPy 매칭과 한글 OCR이 데스크톱과 같은 판정을 냈다: 정산 요약의 보스 수 3, 상점의 가격 50·잔액 223, 탭 좌표도 데스크톱 재생과 같다 |
| 속도 | 프레임당 캡처+분류 0.6초(아는 화면)~3.7초(모르는 화면을 찾을 때). 데스크톱의 0.02~0.41초보다 3~6배 느리다. 원본의 대기 시간(3회×30초)은 이 속도에서도 한 번에 10~40프레임을 본다 |
| 재생 방법 | 가짜 게임(`upstream/scratch/stubgame/`)에 `screens.txt` 기능: 자기 외부 파일 폴더의 PNG를 가상 화면에 전체로 띄우고 탭마다 다음 장면. 폴더를 adb로 미리 만들면 shell 소유가 되어 앱이 읽지 못한다(앱이 직접 만들게 한다). StartApp이 저장된 상태로 되살리므로 항상 첫 장면부터 시작하게 했다 |


## 16. 스크롤 인식, 이름·아이콘, 진입 (v0.1.6)

사용자 보고와 요청 세 가지를 v0.1.6에 넣었다. 상세와 코드는 계획 21~23작업에 있다.

### 16.1 스크롤 뒤 상품이 잘 인식되지 않던 것

로그는 요청하지 않고(사용자 지침) 데스크톱 실제 엔진에서 재현했다. 원인은 셋이다.

| 원인 | 근거 | 결정 |
|---|---|---|
| 가상 화면이 1280×720이 아니면 캡처가 720P로 줄어들고, 상품 아이콘의 전체 크기 점수가 0.94~0.96(임계값 0.95)에 걸린다 | 재표본화 배율 1.2~2.0에서 측정. 반 해상도에서는 0.96~0.98 | 전체 크기로 못 찾으면 반 해상도 비교(2×2 평균, 위상 이동 4종)로 후보를 찾고 그 주변 ±24px을 전체 크기로 다시 본다. 임계값은 바꾸지 않는다 |
| 구매 횟수 표시(1/1, 0/1)의 글리프 판독이 1.2배 재표본화에서 실패한다 | 같은 표시를 OCR로 읽으면 정확하다 | 글리프가 모호하면 OCR(`only_rec`, 0.90 이상, `1/1`·`0/1`만)로 다시 읽는다 |
| 포트는 EAB보다 캡처가 빨라 목록이 움직이는 사이에 스캔할 수 있다 | 스크롤 직후 두 프레임의 차이 | 스크롤 뒤 연속 두 프레임의 평균 절대 차이가 1.5 미만일 때까지 0.2초 간격으로 최대 10회 기다린다 |

| 대안 | 결정 | 이유 |
|---|---|---|
| 상품 임계값을 낮춘다 | 기각 | 원본의 오탐 방지값을 흔든다. 판매 완료 행의 전체 아이콘은 0.88이라 0.93만 돼도 구매 대상으로 잘못 본다 |
| 캡처를 720P보다 크게 받는다 | 기각 | 템플릿이 1280×720이고 프리셋이 720P다. 캡처 크기는 사용자 설정을 따른다 |

### 16.2 앱 이름과 런처 아이콘

이름은 프로파일 `app.label` 하나로 런처·홈 화면 둘 다 바뀐다. 아이콘은 호스트의 파일과 같은 이름·크기의 산출물을 오버레이에 두고 빌드의 단순 복사로 교체한다(호스트 패치가 아니라 오버레이 자원).

| 확인한 사실 | 근거 |
|---|---|
| `HomeScreen.kt`가 `app.label`을 제목으로 보인다. 런처 이름은 같은 값으로 만들어진다 | 호스트 소스, `aapt2 dump badging`의 `application-label-ko` |
| 적응형 아이콘의 캔버스는 108dp인데 런처가 보여 주는 원형은 약 2/3(안전 영역 66dp)이다 | 에뮬레이터 런처에서 92%로 둔 작품의 글자 양 끝이 잘림. 마스크 세 종(원형 67%·안전 영역 61%·스퀘클)으로 92/70/64/60% 비교 |
| Android 12 스플래시는 `ic_launcher`(레거시 비트맵)를 원형으로 자른다 | 에뮬레이터 스플래시 캡처 |

결정: 적응형 앞면은 작품 64% + 같은 작품을 확대해 흐리게 한 배경(반지름 캔버스/16). 글자가 세 마스크 모두에서 완전하고, 마스크가 클수록 흐린 하늘이 채운다. 레거시·원형·스플래시 비트맵은 작품 70%(한 변 0.707의 정사각형이 원에 들어간다). 배경색은 작품 위쪽 줄의 평균색.

### 16.3 진입: Tap 문구 → 로비 → 비밀상점

원본 EAB는 사용자가 비밀상점을 직접 연다. 전용 앱에서는 화면의 글자를 읽어 들어간다. 규칙은 순수 모듈 `eabmobile/entry.py`(표준 라이브러리만), 읽기·누르기·대기는 `maa/entry.py`.

| 결정 | 이유 |
|---|---|
| 누르는 것은 읽은 글자 상자의 중심만. 읽지 못한 화면에서는 누르지 않는다 | 잘못된 곳을 눌러 구매 창을 열지 않게 |
| 순서는 비밀 상점 → 상점 → Tap 문구. Tap 문구는 상점 글자가 없을 때만 | 로비의 안내 문구에 "tap"이 있을 수 있다 |
| 같은 글자는 3초 뒤에, 최대 3번 | 타이틀 문구는 불러오는 동안 두세 번 필요할 수 있다. 상점 글자를 연달아 누르는 일은 없다 |
| 한국어 모델 `model/ocr/ko`를 추가한다 | 영어 PP-OCRv4 인식 모델에는 한글이 없다(`keys.txt` 190바이트). 원본 EAB가 쓰는 같은 파일을 쓴다 |
| `EnterLobby`는 못 들어가도 성공으로 끝낸다. `ShopNavigate` 뒤에는 러너가 화면을 검사한다 | 게임 실행 자체는 성공했고, 비밀상점이 아니면 러너가 `ERR_UNKNOWN_SCREEN`으로 멈춘다(fail-closed) |
| 캡처 실패는 다시 시도, 중지는 `StopTask` | 6절의 중지 규칙과 같다 |
| 한글 모델을 기본(가격용) 모델로 쓰지 않는다 | 숫자 판독의 임계값은 영어 모델로 검증했다. 진입 글자에만 `ko`를 지정한다 |

검증은 시스템 글꼴로 그린 타이틀·로비·상점 탭 화면으로 한다(실제 로비 화면 자료는 없다). 에뮬레이터(Shizuku를 adb로 띄우고 가짜 게임을 설치)에서 Android 위에서 한글 모델이 로드되고 Tap 문구를 읽어 누르고 로비를 인식하는 것까지 실제로 돌아가는 것을 확인했다(계획 24작업). 에뮬레이터에서는 템플릿 매칭이 죽는다: MaaFramework의 OpenCV(KleidiCV)가 게스트가 표시하는 SVE2를 믿고 SVE2 커널을 실행하는데 에뮬레이터가 그것을 실행시키지 못한다(`SIGILL`). 실제 폰은 실행 시점 검출로 SVE2가 없으면 NEON 커널을 쓴다. 미검증: 실제 게임의 타이틀 문구 모양·위치, 로비의 "상점" 글자 크기, 실기기에서의 OCR 속도.

## 17. 차원탐사 진입: 로비 → 전투 → 차원탐사 (v0.2.1)

사용자: "로비에서 전투 -> 차원탐사 메뉴를 들어가야 차원탐사야. 이것도 반영돼 있는지 확인하고 반영이 안 돼 있다면 자동화 하자." v0.2.0까지 포트는 원본처럼 탐사 시작 화면(또는 노드 지도)에서만 시작했고, 로비에서 그 화면까지 가는 길은 없었다.

### 17.1 확인한 사실

| 사실 | 근거 |
|---|---|
| 원본 EAB에도 로비·전투 메뉴 화면의 자료가 없다. 원본 README는 "원하는 난이도를 설정하고 `탐사 시작` 버튼이 보이는 화면을 엽니다"라고 안내한다 | `README.ko.md` 80행. `images/` 345장 가운데 해당 화면 없음 |
| 탐사 시작 화면은 **"차원탐사"라는 제목**과 "탐사 시작" 버튼을 보인다 | EAB `entry_after_defeat_live.png`를 한국어 모델로 읽음: `['테마레엘', 'Lv19', '차원탐사', …, '탐사시작', …]`. 분류는 `exploration_entry` |
| EAB의 실제 캡처 242장(1280×720)에 "전투"만 적힌 줄과 "tap"이 든 줄은 없고, "차원탐사"는 시작 화면 두 장에만 있다 | 242장을 전부 분류하고 읽음 |
| 비용 | 탐사 화면이 아닌 화면 하나의 분류 0.36초, 탐사 화면 판별(분류+비전투 노드+모집 진입) 0.5초, OCR 0.2초(데스크톱). 에뮬레이터에서는 화면 하나에 2.7초 |

### 17.2 결정

| | 결정 |
|---|---|
| 방법 | 16.3절과 같은 읽는 진입: 타이틀 "Tap" → 로비 "전투" → 전투 메뉴 "차원탐사". 읽은 글자 상자의 중심만 누르고, 같은 글자는 3초 뒤 다시 최대 3번 |
| 순서 | **매 화면을 먼저 탐사 화면인지 보고, 아니어야 글자를 읽는다.** 판별은 실행부의 첫 확인(`ExplorationRunner._stages`)과 같은 함수 `exploration_screen(see, party, frame)` 하나다. 시작 화면의 제목이 메뉴의 글자와 같아서, 글자를 먼저 읽고 누르면 탐사 시작 화면에서 "차원탐사"를 누른다. 정의가 하나라 진입과 실행부가 어긋날 수 없다 |
| 순수 규칙의 방어 | 글자 규칙도 "탐사 시작" 버튼이 보이는 화면에서는 아무것도 누르지 않는다(`shows_exploration_start`) |
| "전투" | 줄 전체가 "전투"(영어 "Battle")여야 한다. 전투 메뉴에도 "전투"라는 제목이 있을 수 있어 "차원탐사"를 먼저 찾는다 |
| 못 들어가면 | 120초 뒤 경고만 남기고 본 실행으로 넘어간다(13·16절과 같음). 본 실행이 3×30초 더 탐사 화면을 기다리므로 그 사이 미리보기에서 직접 들어가면 이어서 간다. 비밀상점(90초)보다 긴 것은 화면마다 분류가 들어가서다 |
| 기각 | 고정 좌표 누르기: 읽지 않고 누르고, 레이아웃·팝업에 따라 엉뚱한 것을 누른다. 템플릿: 로비·전투 메뉴 캡처가 없다 |

### 17.3 구조

- `eabmobile/entry.py`: `battle_point`, `exploration_point`, `shows_exploration_start`, `exploration_next_tap`.
- `exploration/progression.py`: `exploration_screen`. `exploration/recruitment.py`: `PartyRecruitment.entry_of(see, screen)`(관찰자만 받는 정적 함수)에 `entry`가 맡긴다. 진입이 러너 없이 같은 판별을 쓰기 위해서다.
- `maa/entry.py`: `_Entry._capture`·`_lines`·`_walk`(읽고 → 왔는지 보고 → 누르는 반복). `ShopNavigate`가 이 반복을 쓰고(15개의 기존 시험이 그대로 통과), `ExplorationNavigate`가 그 위에 있다.
- 파이프라인 `ExplorationLaunch` → `ExplorationNavigate` → `ExplorationBegin`. `main.py`에 등록. 인터페이스 v0.2.1.

### 17.4 검증

- 순수 규칙 8개(`tests/test_entry.py`), 실제 엔진 9개(`tests/maaengine/test_exploration_entry.py`): 시스템 글꼴로 그린 타이틀·로비·전투 메뉴와 EAB의 실제 캡처. 타이틀에서 세 번(정확한 글자·위치), 로비에서 두 번, 메뉴에서 한 번, 띄어쓰기가 있어도 찾음, **탐사 자체의 화면(시작·지도·상점·정산)에서는 0번**, 같은 화면이 남으면 최대 3번, 못 가는 화면에서는 시간 초과까지 0번, 타이틀에서 시작한 전체 실행이 `COMPLETED TARGET_REACHED`(누름 넷 = 진입 셋 + 정산 닫기), 진입 중 중지 뒤 입력 0.
- 에뮬레이터(가짜 게임에 전투 메뉴를 더함): 타이틀에서 21초, 로비에서 16초 만에 `COMPLETED TARGET_REACHED`. 전투 메뉴 화면에 "전투" 제목과 "차원탐사"가 함께 있어도 "차원탐사"를 눌렀다.

### 17.5 미검증

- 실제 게임의 로비 "전투" 글자와 전투 메뉴 "차원탐사" 글자의 모양·위치(시스템 글꼴 화면과 가짜 게임으로만 확인). 실제 게임에서 글자를 읽지 못하면 진입은 못 하고 120+90초 뒤 입력 없이 끝난다(그동안 미리보기에서 직접 들어가면 실행된다).
- 영어 화면의 이름("Battle", "Dimensional Exploration")은 추정.
- 로비에 팝업이 가리면 누르지 않는다(비밀상점 진입과 같다).

## 18. 로비의 대기 상태, 잔액 자동 인식, 비밀상점 속도 (v0.2.2)

사용자 보고 셋(2026-11-28~29). (1) "로비에서 어느 정도 대기시간이 있으면 글씨들이 사라지면서 그냥 그림만 남거든? … 그 상태에서 터치하면 다시 돌아와." (2) "비밀상점은 횟수만 설정할 수 있게 되고 … 비밀상점에서는 골드랑 다이아가 항상 같은 위치에 있거든? … 옵션에서 다이아랑 골드는 자동인식 … 횟수만 입력하게 하면 될 것 같아." (3) "인식을 실패하면 안 되는데 속도가 빨랐으면 좋겠다."

### 18.1 로비의 대기 상태

| | 결정 |
|---|---|
| 사실 | 로비에 잠시 두면 글자가 모두 사라지고 그림만 남는다. 진입 세 종(게임 실행·비밀상점·차원탐사)은 글자를 읽어 누르므로 그 화면에서 길을 찾지 못했다 |
| 규칙 | **글자가 하나도 없는 화면**이면 화면 가운데를 한 번 눌러 글자를 되살린다(세 진입 공통, `_Entry._wake`). 되살리기 누름도 글자 누름과 같은 규칙: 3초 뒤 다시, 최대 3번 |
| "글자가 없다"는 뜻 | 2글자 이상의 줄을 신뢰도 0.6 이상으로 읽은 것이 없을 때(`entry.readable`). 글자 없는 시험 화면을 OCR이 `하` 한 글자로 읽은 것이 계기. 로비의 가장 짧은 표시도 "영웅"·"전투" 두 글자 |
| 누르지 않는 것 | 글자가 하나라도 있는 화면(길이 없는 메뉴·팝업)은 이전처럼 누르지 않는다. 차원탐사 진입은 탐사 화면인지 먼저 보고(17절) 나서만 |
| 기각 | 로비를 다른 방법으로 알아보기(템플릿·위치): 로비 캡처가 없고 배치가 바뀔 수 있다(사용자 말) |

### 18.2 잔액 자동 인식

| | 결정 |
|---|---|
| 사실 | 사용자가 준 실제 비밀상점 화면(1920×1200): 위쪽에 골드 `2,985,147`(x 779~874), 하늘석 `10,115`(x 939~1009). 720P로 줄이면 둘 다 0.98 이상으로 읽힘. 로비에는 골드가 보이지 않는다(사용자 확인) |
| 옵션 | `ShopNumbers`는 갱신 횟수 하나. 하늘석·골드 상한과 구매 확인 횟수 입력은 없앰. 구매 대상 체크박스와 무료 갱신만 스위치는 그대로 |
| 읽는 때·곳 | 실행이 갱신 버튼을 확인한 직후, 머리글 띠 `BALANCE_ROI` = (700, 8, 340, 56). 숫자가 정확히 두 개(쉼표 무시, 0.9 이상)일 때만 왼쪽이 골드, 오른쪽이 하늘석 |
| 못 읽으면 | 0.4초 간격 5회. 끝내 못 읽으면 지출 전에 `ERR_RECOGNITION`. 원본의 기본값(300·2,000,000)으로 대신하지 않는다: 옵션이 없으니 사용자가 고칠 수도 없는 잘못된 한도보다 멈추는 것이 낫다 |
| 한도의 뜻 | `max_gold`·`max_skystones`는 None(화면에서 읽음) 또는 코드로 준 값. 러너가 시작할 때 채우고 세션 기록에 남긴다 |
| 옛 설정 | v0.2.2 전에 저장된 구성이 보내는 `max_gold` 등은 `load_settings`가 무시 |
| 주의 | 이 화면으로는 원본 EAB의 갱신 버튼 템플릿 점수가 0.914(임계값 0.92)다 — 1.5배 렌더를 줄인 것이라 원본 720P 캡처와 글자가 다르다. 위치와 OCR의 근거로만 쓴다 |

### 18.3 비밀상점 속도

측정(데스크톱 실제 엔진, 실제 대기 시간): 상품 2건을 사는 한 주기 9.40초 = 고정 대기 7.7초 + 템플릿 일치 1.4초(83회) + 캡처. 버튼 검색은 화면 전체를 큰 템플릿으로 검색해 한 번에 0.26초.

| | 결정 | 인식률을 지키는 방식 |
|---|---|---|
| 대기 | 캡처 **뒤**의 대기(0.2~0.3초)는 이미 찍힌 프레임을 쓰므로 지움. 탭·스크롤 뒤에는 0.1초 간격으로 보다가(`_poll`) 바뀌고 멈추면 바로 다음 단계(`_wait_list`). 상한은 원본의 고정 대기 시간 | 읽기·임계값·횟수는 같다. 구매 탭 뒤 "아직 판매 중"은 0.5초 뒤부터 믿고 그 뒤로도 세 번 읽어야 거절. 판매 완료는 보이는 즉시 |
| 버튼 | 처음 한 번은 화면 전체(EAB와 같음), 그 뒤에는 그 자리 ±12px. 없으면 화면 전체 | 찾는 결과는 같다 |
| 구입 버튼 열 | 같은 식: 열 ±12px, 행의 나머지는 비었을 때만 | 같다 |
| 반 해상도 | 전체 크기 점수 0.80 이상일 때만 | 실제 상품 0.95+, 없는 상품 0.27~0.58, 어두운 판매 완료 행 0.837 |
| 기각 | 상품 검색을 목록 영역으로 좁히기: 놓치면 조용히 못 사게 되므로. 임계값 낮추기: 사용자가 "인식 실패는 안 된다"고 했다 | |

결과: 한 주기 9.40초 → 3.44~3.58초(2.7배). 기존 러너 테스트 29개가 그대로 통과하고, 느린 기기(확인창이 두 번째에, 새 목록이 세 번째에, 스크롤이 네 번째에 멈춤)와 주기 시간의 테스트를 더했다.

### 18.4 검증·미검증

`docs/TEST_REPORT.md` "로비의 대기 상태·잔액 자동 인식·비밀상점 속도". 에뮬레이터: 글자 없는 로비에서 차원탐사 진입과 게임 실행. 미검증: 실기기, 원본 720P 캡처에서의 버튼 위치와 잔액 읽기, 폰에서의 실제 속도(비밀상점 경로는 에뮬레이터의 SVE2 문제로 못 돌린다).

### 18.5 v0.2.2가 실기기에서 3초 만에 실패하던 것 (v0.2.3)

사용자: "출력이 너무 많아 표시를 멈춥니다 하고 그냥 실행이 안 되자나; 작업 실패 3초걸림 이렇게 멈춰버리고."

| | 내용 |
|---|---|
| 원인 | 18.2에서 읽은 하늘석 잔액(10,115)을 입력용 한도의 범위 검사(0~3000)에 통과시켜 `ValueError` → 조각이 `ERR_AGENT`로 끝남(1.9초). 예외 추적이 호스트의 출력 제한(에이전트 출력 2초에 15줄, `RunLogComposer.kt`)을 넘어 "출력이 너무 많아 표시를 멈췄습니다"가 뜨고 원인은 보이지 않았다 |
| 찾은 방법 | 호스트 소스에서 홍수 기준을 읽고(15줄은 추적 하나), 3초 안에 끝나는 실패 경로를 좁히고, 사용자의 실제 화면을 데스크톱 실제 엔진에서 돌려 재현 |
| 한도의 범위 | 화면에서 읽은 값은 0 이상이면 된다. 입력값(`refresh_count`·`verify_retries`)의 범위만 남는다 |
| 잔액 읽기의 모델 | 한글 모델 먼저, 영어 모델은 대비. 포트의 다른 숫자가 모두 그렇고 에뮬레이터에서 확인된 것도 한글 모델이다 |
| 실패 보고 | `report.failure(what, exc)`: 작업 로그에는 예외 종류·메시지·이 코드의 마지막 프레임(파일:줄) 한 줄, 추적 전체는 로거 `eabmobile.trace`로 `debug/eabmobile.log`에만(전파 없음). `logger.exception`을 쓰던 네 곳(세션·조각·게임 준비·진입)이 이것을 쓴다 |
| 교훈 | (1) 읽은 값에 입력용 검사를 그대로 쓰지 않는다. (2) 테스트에 사용자의 실제 값(잔액 10,115)을 넣는다 — v0.2.2의 시험은 모두 300 이하였다. (3) 에뮬레이터에서 돌리지 못하는 경로(비밀상점)는 실제 화면으로 데스크톱 실제 엔진에서 끝까지 돌린 다음 내보낸다 |

## 19. 화면 단순화 (v0.2.4)

사용자: "예약 탭 없애야 되고, 작업 추가 및 스크립트 선택하는 버튼도 없애는게 맞는거 같아. 업데이트 소스, 미러찬 cdk, 업데이트 채널 이 부분도 안 쓸 거라서 안 보이는 게 맞아. 설정에 백업 및 복원도 안 보이게 … 업데이트 부분도 기본값을 시작시 업데이트 확인 false로 해두고 안 보이게 해줘."

| | 결정 |
|---|---|
| 방법 | 11절과 같이 호스트 패치. 둘째 패치 `host-overlay/patches/0002-eab-ui-simplify.patch`(9개 파일)가 첫 패치 뒤에 적용된다. 호스트 체크아웃은 고정 커밋 그대로 |
| 예약 탭 | `AppRoot.kt`의 `TopDestination`에서 `Schedule`을 빼고 페이지 본문의 가지를 지운다. 예약 기능 코드·화면은 NavHost에 그대로 남는다(탭에서만 못 간다) |
| 작업 탭 | `TasksContentComponents.kt`의 구성 선택 줄에서 구성 선택 카드와 작업 추가 단추를 빼고 로그 단추만 오른쪽에 남긴다(떠 있는 창에서는 줄 자체를 그리지 않는다). 빈 목록 안내문의 작업 추가 단추도 뺀다 |
| 작업 행 (요청 밖, 보고함) | 구성을 다시 만들 화면이 없어지면 행의 [제거] 하나로 스크립트의 작업이 사라지고 되돌릴 수 없다. 그래서 이름 바꾸기·복제·제거·순서 바꾸기를 `TaskRow.kt`에서 뺐다. 체크박스와 행을 눌러 옵션을 여는 것은 그대로 |
| 홈 | `HomeScreen.kt`의 개요 카드에서 `UpdateSection` 호출을 지운다(소스·CDK·채널·확인이 모두 그 안) |
| 설정 | `SettingsScreen.kt`에서 업데이트·백업 섹션 호출을 지운다. `SettingSearch.kt`의 검색 항목 다섯 개(업데이트 둘, 백업 셋)도 지운다 — 숨긴 설정이 검색에 나와 없는 자리로 가게 되지 않게 |
| 시작할 때 업데이트 확인 | 기본값을 `"false"`로(`AppSettings.kt`, `SettingsContracts.kt`). 그리고 `AppSettingsManager`가 저장된 값 대신 항상 false를 넣는다: 단추가 없으니 예전 버전이 저장한 true를 사용자가 끌 수 없다. 이 빌드는 호스트 업데이터로 갱신하지 않는다(이 APK를 표준 호스트로 덮어쓰게 된다) |
| 검증 | `tests/test_host_patches.py`: 패치의 줄 단위 내용, 그리고 호스트 체크아웃이 있으면 임시 작업 트리에 순서대로 적용한 결과. 에뮬레이터에서 세 탭과 각 화면 |

### 18.6 새로고침 뒤 1페이지를 놓치던 것 (v0.2.5)

사용자: "이번에는 너무 빨라서 그런가 스크롤 넘기기 전의 것들을 놓치는데? 인식률 높아야 된다고 했자나; 야 새로고침 후에 어느정도 대기시간 있는거 계산 안할래?"

| | 내용 |
|---|---|
| 원인 | 18.3의 "고정 대기 → 상태 확인 대기"를 목록을 찾기 전에도 적용했다(새로고침 뒤 1.8초 → 0.3초, 스크롤 뒤 약 1.0초 → 0.3초). 새로고침이 진행되는 동안 목록 자리가 잠시 멈춰 보이는 다른 그림이 "바뀌었고 멈춤"으로 보여 1페이지를 일찍 스캔한다. 원본은 1.8초를 고정으로 기다린다 |
| 결정 | 대기는 두 종류로 나눈다. **목록에서 상품을 찾기 전**에는 원본의 고정 대기를 지킨다(새로고침 확인 뒤 1.8초, 스크롤 뒤 0.8초, 그 위에 두 번 연속 같은 프레임). 실행이 막 시작된 첫 목록도 멈춘 뒤 찾는다. **무엇을 찾아 그 프레임으로 누르는 대기**(대화상자의 단추)는 상태 확인 방식을 쓴다 — 찾지 못하면 누르지 않으므로 빨라도 인식이 달라지지 않는다. 구매 결과는 원본처럼 0.5초 뒤부터 읽는다 |
| 갱신 기록 | 확인 탭 0.3초 뒤 확정으로 닫고 나머지 1.5초를 기다린다(원본과 같은 때). 기다림이 끝난 뒤 닫으면 그 사이의 중지에 미확인으로 남는다 |
| 속도 | 한 주기 9.40초(v0.1.6) → 5.83초. v0.2.2의 3.44초는 이 놓침이 있던 값 |
| 교훈 | 원본의 고정 대기는 "느린 기기를 위한 여유"가 아니라 그 게임의 전환 시간에 맞춘 값이다. 줄일 수 있는 것은 찾은 결과로 누르는 대기뿐이고, 찾는 쪽의 대기는 그대로 둔다 |

### 18.7 목록이 준비됐는지 능동적으로 확인 (v0.2.6)

사용자: "대기 조절 말고 제대로 됐는지 능동적으로 확인하는 식의 방법은 없을까 한번 고민해봐."

| | 내용 |
|---|---|
| 신호 | 화면에서 읽을 수 있는 네 가지: 갱신 확인창이 사라졌음, 목록의 구입 단추가 보임(2개 이상. 주신 실제 화면에서는 오른쪽 열 x 1063에 4개, 한 번 확인하는 데 데스크톱 44~185ms), 새로고침 전의 목록과 다름, 두 화면이 같음. 합성 전환에서 서로 다른 중간 상태를 막는다 |
| 한계 | 새로고침 진행 중인 실제 화면이 없어 네 신호가 실제 중간 상태를 전부 가려내는지는 증명할 수 없다. "멈춤"은 항목 영역 평균이라 아이콘 몇 개 밝아지는 정도는 못 잡는다 |
| 결정 | 확인을 **대기를 줄이는** 데 쓰지 않고 **대기를 늘리는** 데만 쓴다: 원본의 고정 대기(새로고침 뒤 1.8초, 스크롤 뒤 0.8초)를 지키고, 그 뒤에도 네 신호가 성립하지 않으면 최대 3초 더 기다린 다음 경고하고 진행한다. 느린 기기에서 놓침을 막고, 인식이 나빠질 경로는 없다 |
| 측정 | 대기하는 동안 0.1초 간격으로 보므로 목록이 처음 준비된 시각을 알게 된다 → 새로고침마다 로그에 `목록은 X.X초에 준비됨`. 사용자 기기의 실제 숫자가 쌓이면 대기를 그에 맞춰 줄일 수 있다(18.6의 교훈: 찾는 쪽의 대기는 실측 없이 줄이지 않는다) |
| 구현 | `MaaShopPerception.buttons_shown`·`refresh_confirmation_shown`(계약 `ShopPerception`에 추가), `BUTTON_STRIP`·`BUTTONS_SHOWN_MIN`, 러너 `_not_ready`·`_wait_list(settle, limit)`. 시험용 상점에 판매 완료 단추 하나를 더해 준비 경로가 엔진 테스트에서도 돌게 함 |

### 18.8 새로고침 뒤 대기를 실측에 맞춰 줄임 (v0.2.7)

사용자: "목록은 0.5 ~ 0.6초에 준비됨이네 렉있으면 1초도 가능하고"

| | 내용 |
|---|---|
| 실측 | 사용자가 잰 목록 준비 시간: 새로고침 뒤 0.5~0.6초, 렉일 때 1.0초. 원본의 1.8초(확인 탭 0.3초 + 1.5초)는 가장 느린 경우의 두 배 가까이 된다 |
| 결정 | 새로고침 뒤 최소 대기를 1.8 → **1.3초**(확인 탭 0.3초 + 1.0초)로 줄인다. 가장 느린 경우(1.0초)에 30% 여유. 18.7의 네 신호는 여전히 필수라, 대기가 짧아졌어도 중간 화면 위에서 상품을 찾지 않고 신호가 늦으면 종전대로 최대 3초 더 기다린다. 18.6의 교훈("찾는 쪽의 대기는 실측 없이 줄이지 않는다")에 따라 실측이 있는 곳만 줄였다 |
| 스크롤 뒤 | 0.8초 그대로(실측이 없다). 다음에 스크롤 준비 시각을 같은 방식으로 로그에 남겨 잰다 |
| 구현 | `Timings.refresh_settle` 1.5 → 1.0(코드 변경은 이 한 줄). `interface.json` v0.2.7 |
| 테스트 | `tests/test_runner.py`: 새로고침 뒤 1.3초 전에는 목록을 보지 않음(1.3~1.6초 사이에 봄), 준비가 안 되는 기기는 1.3+3.0초 뒤 경고, 한 주기 5.0~8.2초 |
| 속도 | 한 주기 5.83초(v0.2.5·v0.2.6) → **5.38초**(갱신 → 1페이지 → 스크롤 → 2페이지, 2건 구매, 데스크톱 실제 엔진·실제 대기) |
| 미검증 | 실기기. 1.3초로 1페이지를 놓치지 않는지는 기기에서 돌려 봐야 안다. 대기 뒤에도 신호가 안 보이면 로그에 `목록 준비 신호 없음(이유)`가 남는다 |

### 18.9 스크롤 뒤 준비 시각을 로그에 남김 (v0.2.8)

한 주기의 남은 대기 가운데 스크롤 뒤(0.8초 × 3)가 새로고침 뒤(1.3초 × 2)만큼 크다. 18.8처럼 줄이려면 실측이 먼저다.

| | 내용 |
|---|---|
| 결정 | 동작은 바꾸지 않는다. 2페이지로 스크롤할 때마다 `스크롤 — 목록은 X.X초에 준비됨`(스크롤 동작부터 세어 스와이프 시간 포함) 또는 `스크롤 — 목록 준비 신호 없음(이유)`를 로그에 남긴다. 회차마다 한 줄 |
| 측정식의 허점 | 테스트를 쓰다가 찾았다. 18.7의 준비 시각은 "처음 준비로 보인 순간"이었는데, 첫 화면은 비교할 이전 화면이 없어 "멈춤"을 통과하고, 잠시 도착한 것처럼 보였다가 다시 움직이는 목록이 0.0초로 적혔다. 상품을 찾는 시점(대기 뒤 네 신호)은 안전하지만 로그 숫자가 너무 이르게 나와 측정값을 그르친다 → **대기가 끝날 때까지 준비 상태로 이어진 구간의 시작**으로 바꿨다. 새로고침 줄에도 같이 적용 |
| 가짜 세계 | 세 번 움직이는 목록 → 0.4초, 두 번은 도착처럼 보이고 세 번 움직이는 목록 → 0.6초. 옛 측정식으로는 둘 다 0.0초 |
| 구현 | `shop/runner.py`: `_wait_list`의 `ready_since`, `_scroll_to_page2`의 로그 한 줄. `interface.json` v0.2.8 |
| 다음 | 그 기기의 `스크롤 — 목록은 X.X초에 준비됨` 숫자가 나오면 스크롤 뒤 0.8초를 그에 맞춰 줄인다(18.6의 교훈대로 실측 전에는 줄이지 않는다) |
| 속도 | 한 주기 5.40초(v0.2.7의 5.38초와 같음) |
| 미검증 | 실기기의 스크롤 준비 시간 |

## 20. 펭귄런·차원탐사의 대기 (v0.2.9)

사용자: "차원탐사도 비슷한 방식으로 대기시간을 좀 줄여볼수 있나? 펭귄런이랑"

### 20.1 측정 먼저 (대기 시간만 합산, 화면을 읽는 시간 제외)

| | 원본(EAB) 값 | 한 번에 걸리는 대기 | 근거 |
|---|---|---|---|
| 펭귄런 한 회차 | 알 밑 구매 0.3+0.5, 최종 구매 0.3+0.8, 닫기 0.3+0.5(최대 단추 0.3+0.4) | **2.7초**(최대 단추를 누르면 3.4초) | `penguin/settings.py` `PenguinTimings` |
| 차원탐사 모집(영웅 4명) | 누른 뒤 0.3 × 27, 같은 화면 두 번 확인 0.3 × 36, **속성 필터 뒤 1초 × 8**, 목록·버튼 확인 0.3 × 8 | **29.3초** | EAB의 4직업 재생(`tests/test_recruitment_flow.py` PartyFlow)에 원본 값을 넣고 가짜 시계로 합산 |
| 차원탐사 노드 하나(전투 아님) | 누른 뒤 0.5, 두 번 확인 0.5, 아직 바뀌기 전 다시 보기 0.5 | 전리품 팝업 3.0초, 상점 나가기 4.5초, 이벤트 결과 2장 6.0초 | EAB 실제 화면 재생(`tests/maaengine/test_exploration_run.py`의 재생 도구)에 원본 값을 넣고 합산 |
| 첫 전투 | 화면 변화가 없는 지 12초를 확인한 뒤 자동 전투를 한 번 켬(2초 간격으로 보므로 12~14초) | 12~14초, 실행당 한 번(회차 사이에 이어짐) | `battle()` |
| 화면 한 번 읽기 | 분류 35~42ms(데스크톱 실제 엔진), 펭귄런 21~124ms | 폰에서는 더 걸림(측정 없음) | `/tmp/eab-scratch/time-reading.py` |

### 20.2 대기는 세 종류다

| 종류 | 뜻 | 어느 것 | 다루기 |
|---|---|---|---|
| K1 | 무언가를 누른 뒤 "그것이 가져올 화면"을 보기 전에 묵히는 시간 | 펭귄런의 0.5·0.4·0.8·0.5, 모집의 필터 뒤 1초, 노드의 누른 뒤 0.5 | **찾을 때까지 보는 것으로 바꾼다**(비밀상점 18.3의 대화상자 단추와 같은 길). 찾은 그 화면으로만 누르므로 인식이 달라지지 않는다 |
| K2 | 아직 화면이 바뀌기 전일 때 다시 보러 오는 간격 | 노드의 0.5 | 줄여도 되는지 보는 기준(같은 값 두 번)과 무관하다 → 0.2초 |
| K3 | 인식의 기준 그 자체: 같은 값이 두 번 연속 보여야 함(간격 포함), 스크롤 뒤 정지, 전투 정체 12초 | 노드 0.5(모집은 0.3), 영웅 목록 스크롤 0.5, 12초 | **원본 값을 지킨다**(18.6의 교훈: 찾는 쪽의 기준은 실측 없이 줄이지 않는다). 대신 기기에서 숫자가 나오게 로그를 남긴다 |

### 20.3 후보 셋

| 후보 | 내용 | 평가 |
|---|---|---|
| A. K2만 | 노드의 다시 보는 간격만 0.5→0.2 | 안전하지만 노드당 0.3초 안팎. 펭귄런은 그대로 |
| **B. K1 + K2 (선택)** | 펭귄런의 고정 대기 넷을 "찾으면 바로"(안정 확인 포함)로, 모집 필터 1초를 "열리는 순간까지"로, 노드의 누른 뒤 0.5→0.3·다시 보기 0.5→0.2. K3는 그대로 두고 실측 로그 추가 | 인식 기준은 하나도 약해지지 않는다. 펭귄런 회차당 25~40%, 모집 약 5~6초, 노드당 20~25% |
| C. B + K3까지 | 노드의 두 번 확인 간격 0.5→0.3, 첫 전투 12초 단축 | 노드당 35%까지. 하지만 화면이 잠깐 멈춰 있다 바뀌는 구간(0.3~0.8초)과 전투 시작 애니메이션 중의 입력을 실기기 화면으로 본 적이 없다 → 잘못되면 실패(멈춤)로 나타난다. 실측 뒤로 미룬다 |

### 20.4 펭귄런 (B)

| | 내용 |
|---|---|
| 착각 위험을 먼저 확인 | EAB 실제 화면 네 장(목록·팝업·최대 이하 팝업·결과)에서 "다음 단계의 요소"가 이전 화면에 하나도 겹치지 않는다: 목록에서 팝업의 구입 단추 없음, 팝업에서 결과 화살표 없음(`FINAL_BUY_ROI` y 550~631이 목록의 구매 단추 y 512~560와 어긋난다). 즉 누른 뒤 바로 찾아도 옛 화면을 새 화면으로 착각하지 않는다 |
| 누른 뒤 | `tap_delay` 0.3초는 그대로(첫 화면을 보기 전의 여유). 그뒤 0.1초 간격으로 찾는다. 찾는 창은 원본이 기다리던 총시간과 같다: 구매 팝업 2.3초(원본 0.5 + 0.7×3), 최대 뒤 2.2초(0.4 + 0.7×3), 결과 3.3초(0.8 + 0.7×4), 목록 1.6초(0.5 + 0.7×2). 그리고 원본이 보던 횟수(3~5회)는 최소한으로 본다: 원본은 횟수 기준이라 읽기가 느린 기기에서도 그만큼은 보고, 이식이 원본보다 못해져서는 안 된다(엔진 테스트는 대기를 2%로 줄여 돌리는데, 두 번 연속 확인에는 실제 인식 두 번이 필요했다) |
| 안정 확인 | 누르는 데 쓰이는 요소는 **두 번 연속 같은 자리**(±6px)에서 보여야 한다. 사용자 기기는 화면 전환에 0.5~1.0초가 걸리므로(18.8) 처음 맞는 화면이 팝업이 올라오는 중일 수 있다 → 그 위치로 누르면 엉뚱한 곳을 누른다. 원본에는 이 확인이 없고 긴 대기로 대신했다 |
| 홍수 규칙 | 호스트는 2초에 15줄을 넘으면 표시를 멈춘다(18.5). 0.1초 간격으로 보면 "다시 확인합니다"가 1초에 10줄씩 쌓인다 → 보고마다 적는 줄은 없애고, 1.5초 넘게 늦게 나타난 때만 한 줄 적는다 |
| 로그 | `펭귄 구매 완료 (3/10, 2.1초)` — 회차 시간. `구매 팝업이(를) 누른 뒤 1.8초 만에 확인했습니다`(1.5초 넘을 때만, 화면이 자리 잡은 대기에만) |
| 파일 | `penguin/settings.py` `PenguinTimings`(`after_*`, `*_attempts`, `retry_interval` → `poll_interval`, `list_wait`, `popup_wait`, `max_wait`, `result_wait`, `settle_px`, `cycle_retry_delay`), `penguin/runner.py` `_wait_for(…, seconds, looks, ready, settled)` |

### 20.5 차원탐사 (B)

| | 내용 |
|---|---|
| 흐름(`exploration/flow.py`) | `_tap`: 누른 뒤 `after_tap_seconds` 0.3(원본 0.5; 모집은 원본부터 0.3). `_wait`: 아무것도 안 보이면 `idle_seconds` 0.2 뒤에 다시, 뭔가 보였으면(두 번째 확인까지) 원본 `poll_seconds` 그대로, 판독 보류도 원본 그대로. 둘 다 `poll_seconds`보다 길지 않다(시험 도구가 0으로 두는 값과 충돌하지 않게) |
| 모집 필터(`recruitment.py`) | 누른 뒤 1초를 묵히고 "열림/선택 완료"를 보던 것 → `_wait(…, until=…, within=…)`으로 그 상태가 **실제로 바뀔 때까지** 본다(3초 안). 느린 기기에서 1초 만에 "변화 없음" 경고를 내고 시도 횟수를 낭비하던 것이 사라진다. 바뀌지 않으면 종전대로 경고하고 다음 시도 |
| 배치 파일 | `node_layout.json`·`recruitment_layout.json`은 EAB 것을 그대로 옮긴 것이라 손대지 않는다. 새 값은 `ExplorationTimings`의 기본값 |
| 첫 전투 12초 | 그대로. 대신 `첫 전투: 전투 시작 4.2초 뒤부터 화면 변화가 없어 12초 더 기다린 뒤 자동 전투를 켭니다`를 적어, 그 기기에서 멈춤이 몇 초에 시작했는지 알게 한다 |
| 노드 시간 | 노드가 끝날 때마다 `노드 3 처리: 14.2초 — 화면 읽기 11회(판단 6.1초) · 대기 5.3초 · 입력 4회 · 흔들림 0회`. 읽기가 지배하면 다음 최적화는 인식 속도, 대기가 지배하면 K3를 줄일 근거. "흔들림"은 한 번 보인 값이 두 번째 확인 전에 바뀌거나 사라진 횟수(두 번 확인 규칙이 실제로 일한 횟수) |
| 회차·모집 시간 | `탐사 회차 결과: 1회차 완주 (완주 1/1회, 패배·미완주 0회, 75초)`, `영웅 모집 완료 — N초` |
| 실행 중 찾아 고친 것 | 흔들림 판정식이 "아무것도 아님"을 값으로 세었고, 입력 수는 별도 카운터 대신 실행의 클릭 수로 세게 했다 |

### 20.6 결과·미검증

| | 결과 |
|---|---|
| 펭귄런 (실제 엔진, 실제 대기, 데스크톱, 5회차) | 한 회차 **1.88초**(원본의 고정 대기만 2.7초), 최대 단추를 누르는 회차 **2.39초**(3.4초). 2초에 가장 많이 쓴 로그 11줄(호스트 한도 15) |
| 모집 (영웅 4명, 원본 값으로 가짜 시계 합산) | 대기 29.3초 → **21.3초** |
| 노드 (EAB 실제 화면 재생) | 화면이 바로 바뀌는 기계: 전리품 팝업 3.0→2.8초, 상점 나가기 4.5→4.1초. 화면 바뀜에 0.6초 걸리는 기계: 4.0→3.5초, 6.5→5.4초, 이벤트 결과 7.5→6.8초 |
| 테스트 먼저 | 펭귄런 5개, `tests/test_flow_timing.py` 9개. 열네 개 모두 구현 전에 실패하는 것을 보았다. 표준 라이브러리 516개(328개 실행), 실제 엔진 516개 전부 통과(359초) |
| 미검증 | 실기기의 실제 절감량: 폰에서 화면을 읽는 시간과 전환 시간을 재지 못했다. 노드 시간·흔들림·첫 전투·회차 시간 로그가 그 기기의 숫자를 보여주면 뒤에서 후보 C(K3 단축)를 다시 본다 |

## 21. 화면 단순화 두 번째 (v0.2.10)

사용자: "스크립트 아래칸에 체크박스 리스트도 안보이게 해주고 홈에서 서버 프로토타입 이부분도 안보이게 해줘 또 설정에서 백그라운드 모드 해상도 선택도 못하게 해줘. 고정으로"

| | 결정 |
|---|---|
| 방법 | 19절과 같이 호스트 패치. 셋째 패치 `host-overlay/patches/0003-eab-ui-simplify-more.patch`(6개 파일)가 둘째 패치 뒤에 적용된다. 둘째 패치는 손대지 않는다(그때의 기록을 남긴다) |
| 셋을 찾은 곳 | "체크박스 리스트"는 `TaskWorkspace.kt`의 `TaskWorkspaceBody`가 그리는 `TaskList`(활성 구성의 작업마다 `TaskRow` 하나, 체크박스는 작업의 켜짐·꺼짐). "서버 프로토타입"은 홈의 `ResourceCard`(제목 "서버", 항목은 `interface.json`의 리소스 `Prototype` 하나). "백그라운드 모드 해상도"는 `SettingsScreen.kt`의 `SettingAnchors.RESOLUTION` 행(`AppSettings.resolutionPreset`, 720P·1080P) |
| 작업 탭 | 로그가 닫혀 있을 때 아무 목록도 그리지 않는다(`else -> Unit`). 로그 단추는 그대로. 스크립트가 하나뿐인 구성의 목록은 이름을 되풀이했고, 체크박스는 작업을 끌 수 있었다 |
| 끄고 시작하지 않게 | 체크박스가 없으면 끈 것을 다시 켤 곳이 없다 → 꺼 둔 작업이 있는 스크립트는 "실행 가능한 작업이 없습니다"로 영영 막힌다. `EabScriptLauncher.kt`(오버레이)의 실행 버튼이 그 구성의 꺼진 작업마다 `ToggleTask(…, true)`를 보내고 나서 `Start()`를 보낸다 |
| 홈 | `SettingSearchTarget(SettingAnchors.RESOURCE) { ResourceCard(...) }` 호출을 지운다. 카드 함수와 검색 앵커는 코드에 남는다(호스트의 다른 경로가 쓸 수 있어 손대지 않는다). 검색 항목 `settings_resource`는 지운다 |
| 해상도 | 선택 행과 검색 항목을 지운다. `AppSettings.resolutionPreset`의 기본값 `""`(목록의 첫 항목) → `"720P"`. `AppSettingsManager`가 설정을 읽을 때 저장된 값 대신 `FIXED_RESOLUTION_PRESET`("720P")를 넣고, `setResolutionPreset`도 그것만 저장한다. 버린 후보: 행을 남기고 비활성화 → 자리만 차지하고 값은 어차피 하나 |
| 빌드 스크립트를 고친 것 | `build_android.sh`는 패치를 적용하기 전에 **모든** 패치를 패치 없는 원본에 대해 `--check`했다. 첫 둘은 서로 다른 곳을 고쳐 통과했지만 셋째는 둘째가 지운 줄 옆을 고치므로 원본에는 검사가 안 된다 → 하나를 검사하고 적용한 뒤 다음을 검사하게 바꿨다(중간에 실패하면 종료 트랩이 원복한다) |
| 검증 | `tests/test_host_patches.py` 13개: 셋째 패치의 줄 단위 내용, 적용 순서(임시 작업 트리), 빌드 스크립트의 검사·적용 방식, 런처가 꺼진 작업을 켬. 빌드(Kotlin 컴파일). 에뮬레이터(Android 14): 작업 탭에 체크박스 목록 없음, 홈에 서버 카드 없음, 설정 맨 아래까지 해상도 행 없음, "게임 실행"으로 가상 화면 `MaaFwVirtualDisplay` 1280×720 240dpi가 뜨고 5초에 완료 |

## 22. 렉일 때 늦게 뜨는 화면 (v0.2.11)

사용자: "항상 그런건 아닌데 비상런 300번당 한번정도씩 갱신 > 확인에서 확인창이 렉때문에 늦게떠서 이후에 갱신이 안되서 작업실패뜨더라"

| | 내용 |
|---|---|
| 원인 | 18.3에서 대화상자 단추를 "0.3초 뒤부터 0.1초 간격으로 찾아 보이는 즉시"로 바꿀 때 창을 3초로 두었다. 원본 EAB는 확인 버튼을 **5회** 본다(첫 0.5초, 회차 사이 0.3초, 매번 스크린샷) — 기기에서는 4~7초. 즉 포트가 원본보다 못해진 것이고, 렉일 때 확인창이 그보다 늦게 뜨면 "두 번 누르면 어디에 떨어질지 모르니" 실패로 끝났다. 재현: 가짜 세계에서 확인창을 6초 뒤에 띄우면 `ERR_UNKNOWN_SCREEN`, 갱신 0회 |
| 같은 종류 | 구매 창의 구매 버튼도 같은 3초 창. 구매 결과의 "아직 판매 중" 판정은 0.5초 뒤부터 0.3초 간격 세 번(1.1초)이면 거절로 끝내는데, 원본의 창은 0.7 + 3×0.7 = 2.8초다. 렉일 때 늦게 보이는 결과를 거절로 오판할 수 있다 |
| 결정 | 기다리는 동안 아무것도 소비하지 않는 대기는 넉넉하게. `dialog_wait` 3 → 15초(갱신 확인 버튼, 구매 버튼). 확인을 누른 뒤 확인창이 남아 있으면(누른 것이 늦게 처리됨) 목록 대기도 15초까지, 한 번 늘어나면 그 끝까지. "아직 판매 중"은 세 번 연속이고 누른 뒤 2.8초가 지났어야 믿음(`verify_reject_after`) |
| 누르지 않은 것 | 갱신을 다시 누르는 회복(원본은 2초 뒤 스크롤을 되돌리고 다시 누른다)은 두지 않았다: 늦게 뜬 확인창이 그 사이에 뜨면 두 번째 누르기가 확인창 위에 떨어지고, 그 자리가 확인 버튼과 겹치면 기록 없이 하늘석이 나간다. 기록은 확인을 누르기 직전에 쓰는 규칙(7절)을 지키는 쪽을 택했다. 15초가 지나도 안 뜨면 종전대로 실패 |
| 비용 | 평소(바로 뜨는 기계)에는 없음: 한 주기 5.27초(변경 전 5.30초와 같음). 처음에 "확인창이 닫혔는지"를 따로 한 번 더 캡처해 0.17초가 늘었는데, 목록 대기 안에서 처리하게 바꿔 없앴다 |
| 로그 | 1.5초 넘게 늦게 뜨면 `갱신 확인 버튼이(를) 누른 뒤 4.2초 만에 보았습니다` |
| 검증 | 러너 테스트 4개 더(확인창 6초 뒤, 구매 버튼 5초 뒤, 결과 2.0초 뒤, 확인창이 누른 뒤 6초 동안 남음) — 넷 다 구현 전에 실패하는 것을 보았다. 가짜 세계에 초 단위 지연(`confirm_delay`·`buy_delay`·`sold_after`·`confirm_close_delay`) |
| 미검증 | 실기기에서 그 렉이 다시 일어났을 때 15초 안에 뜨는지. 사용자의 실패가 다른 경로("상점 갱신 복구 실패")였다면 이 고침으로 안 나을 수 있다 |

## 23. 연달아 하는 확인의 재사용, 흔들림의 단계, 리소스 다시 풀기 (v0.2.12)

사용자: "차원 탐사도 대기가 11초 13초 흔들림 2회 이렇고 입력 5회 이런느낌? 이런식으로 나온다 말이지 좋은 방법 없을지 고민해봐 앞에서 비상런에서 봤듯이 생각보다 여러가지 경우의 수가 나오긴해 그리고 설정에서 프로젝트 리소스 - 리소스다시풀기 이것도 없애놓자.."

| | 내용 |
|---|---|
| 무엇이 11~13초인가 | 노드의 대기는 네 종류다: (1) 두 번 확인 간격 0.5초 × 확인 수, (2) 누른 뒤 0.3초 × 입력 수, (3) 화면이 바뀌기를 기다리는 시간(기계), (4) 전투 중 2초 간격으로 보는 시간(전투 자체의 길이). 사용자 기기의 노드 줄은 대기 11~13초·입력 5회·흔들림 2회였다(읽기·판단 수는 전해지지 않았다) |
| 측정 | EAB 실제 화면 재생에서 확인이 입력 없이 바로 전 확인 뒤에 이어지는 것은 절반가량이었다: 전리품 팝업 5회 중 3회, 상점 나가기 7회 중 3회, 이벤트 결과 10회 중 5회, 이벤트 전투 18회 중 8회(지도 화면 확인 → 노드 후보 확인, 화면 확인 → 단추 확인처럼 같은 화면을 두 번씩 본다) |
| 후보 | A. 두 번 확인 간격(0.5초)을 줄인다: 노드당 가장 크지만 20.2의 K3다. 흔들림이 노드당 2회라는 것은 그 기기에서 한 번 보였다 바뀌는 화면이 실제로 있다는 뜻이라, 간격 없이는 줄일 수 없다. **B. (택) 입력 없이 이어지는 확인은 전 확인이 본 두 화면을 다시 쓴다**: 규칙을 건드리지 않고 그 대기의 절반을 없앤다. C. 전투 중 보는 간격(2초)을 줄인다: 전투당 평균 0.5초, 읽기가 두 배 → 버림 |
| B의 규칙 | `_reused_looks`: 마지막 입력 뒤의 최근 세 번 화면(`_looks`) 중 마지막 것과 `poll_seconds` 이상 떨어진 가장 가까운 것을 짝으로, 이 확인의 판정을 두 화면에 돌려 같으면 카운트를 1로 시작 → 첫 새 화면이 같아야 끝(세 번). 입력이 있었거나 마지막 화면 뒤에 잠을 잤으면 쓰지 않는다. 두 판정이 다르면 흔들림(먼저 것에 값이 있었을 때만)으로 세고 직접 두 번 본다. 판정할 수 없는 화면(RecognitionPending)이면 직접 본다. `until`/`within` 대기(필터)에는 쓰지 않는다 |
| 느린 기기 | 판정 한 번이 `poll_seconds` 이상 걸리면 두 번 더 판정하는 것이 0.5초를 넘어 손해다 → 첫 판정을 재서 그렇면 노드가 끝날 때까지 다시 시도하지 않는다(`_reuse_worth`, `_account`에서 되살림) |
| 시계를 더 읽지 않기 | 처음엔 판정·캡처 시간을 재고 화면에 시각을 찍었다. 그러자 시계를 읽을 때마다 시간이 가는 가짜 시계의 노드 흐름 테스트(EAB 것을 옮긴 것, 제한 시간 0.01초)가 시간 초과로 깨졌다 → 간격과 "방금"은 잠든 초(`_slept`)로만 세고, 재사용 경로에서만 시계를 읽는다. 또 0.7−0.2가 0.5보다 약간 작아 가까운 짝을 놓치고 더 오래된 화면("아직 아무것도 아님")을 짝으로 삼는 부동소수점 문제를 테스트가 잡았다 → 1e-9의 여유 |
| 흔들림의 단계 | 노드 줄의 `흔들림` 뒤에 괄호로 단계 이름(시도 횟수 `(n/m)`은 뗀)과 횟수: `흔들림 2회(탐사 화면 확인 1, 전투 시작 1)`. 어떤 확인이 흔들리는지 알면 다음 단계(K3의 간격)를 실측으로 정할 수 있다. 재사용 수도 `재사용 N`으로 적는다 |
| 버린 것 | 판정 시간·캡처 시간의 이동 평균과 `judge ≥ capture + poll` 비교: 정상 경로의 시계 읽기를 늘렸고 캡처 시간은 결국 조건에서 빠졌다 |
| 측정 (EAB 실제 화면, 실제 구현, 대기 합계) | 전리품 팝업 2.8 → 1.3초, 상점 나가기 4.1 → 2.1초, 이벤트 결과 5.6 → 3.6초, 이벤트 전투 24.5 → 21.0초(전투 14초 포함). 화면이 0.6초 걸리는 기계: 4.7 → 2.7초(상점 나가기) |
| 리소스 다시 풀기 | 넷째 패치 `0004-eab-ui-no-reinstall.patch`(2줄): `SettingsScreen.kt`의 `PiSection(onIntent)` 호출과 `SettingSearch.kt`의 항목. 섹션에는 그 한 줄만 있었다. 리소스는 아카이브 CRC가 바뀌면 저절로 다시 풀린다(v0.1.5) |
| 검증 | `tests/test_flow_timing.py` 8개 더(바로 뒤의 확인, 이어지는 확인, 입력 뒤, 잠 뒤, 판정 불일치, 판정 불가, 느린 판정, 로그 줄), 실제 엔진 재생 1개(같은 입력, 더 적은 읽기), 패치 테스트 3개 더(넷째 패치·네 개 순서 적용). 에뮬레이터: 설정 맨 아래까지 "프로젝트 리소스" 없음 |
| 미검증 | 실기기의 재사용 수(느린 판정으로 0일 수 있다: 로그의 `재사용`이 알려준다)와 흔들림의 단계 |

## 24. 차원탐사: 로비에서 들어가는 길을 걷어내다 (v0.2.13)

사용자: "차원탐사는 설명을 바꾸고 로비에서 진입하는 기능 없앨려고해.. (경로가 알고보니 더복잡해서 . 설명을 탐사 시작이 보이는 상태에서 시작하도록 잘적어두면될듯?)"

| | 내용 |
|---|---|
| 배경 | 17절(v0.2.1)에서 로비의 "전투" → 전투 메뉴의 "차원탐사"를 화면의 글자로 읽어 들어가는 `ExplorationNavigate`를 두었다. 사용자가 실제 게임에서 보니 그 길이 모델보다 복잡하다. 원본 EAB는 이 화면을 사용자가 직접 연다 |
| 후보 | A. 진입을 옵션으로 두고 기본은 끈다: 원본 EAB에 없는 옵션이고(옵션은 원본과 같게 둔다는 원칙), 길이 복잡하면 켰을 때 틀리는 것은 마찬가지 → 버림. **B. (택) 걷어내고 설명으로 한다**: 노드·액션·등록·규칙을 지우고, 작업·프리셋 설명과 환영 메시지에 "탐사 시작 화면을 직접 열어 두세요"라고 쓴다. 실패 때의 메시지도 같은 말을 하게 한다 |
| 지운 것 | `pipeline/exploration.json`의 `ExplorationNavigate` 노드(`ExplorationLaunch` → `ExplorationBegin`), `maa/entry.py`의 `ExplorationNavigate`, `maa/action.py`·`agent/main.py`의 등록, 순수 규칙 `battle_point`·`exploration_point`·`shows_exploration_start`·`exploration_next_tap`과 상수 다섯. 테스트: 순수 규칙 8개, 실제 엔진 진입 12개 → 새 엔진 테스트 2개 |
| 남은 것 | 실행부의 첫 확인(탐사 시작 화면·노드 지도·진행 중인 노드 화면이면 바로 시작)은 v0.2.0 그대로. `exploration_screen`은 실행부만 쓴다. 탐사 중이던 노드에서 멈춘 실행을 이어 가는 길도 그대로 |
| 메시지 | 탐사 화면이 아닌 채로 3×30초가 지나면 `탐사 시작 화면이 아닙니다. 차원탐사 시작 화면("탐사 시작" 버튼이 보이는 화면)을 미리보기에 열어 둔 뒤 실행해 주세요.`(`ERR_RECOGNITION`). 전엔 "현재 탐사 화면 안정화 대기 (3/3): 대기 시간 초과. 화면 또는 대상 영웅을 확인해 주세요."였다 |
| 설명 | 작업 설명·프리셋 설명·환영 메시지 4번: 시작 전에 탐사 시작 화면을 직접 열어 두고, 로비에서 들어가는 길은 누르지 않으며, 그 밖의 화면이면 약 90초 뒤 아무것도 누르지 않고 실패로 끝난다. 환영 메시지의 옛 문구 둘(해상도를 720P로 두라 — v0.2.10부터 고정, 비밀상점 옵션에 "구매 대상" — v0.2.2부터 갱신 횟수만)도 고쳤다 |
| 검증 | 순수 규칙(진입 규칙 없음), 자원(파이프라인에 노드 없음·등록 목록·설명 세 곳에 "탐사 시작"과 "직접"이 있고 "전투 메뉴"이 없음), 흐름(탐사 화면 아님 → 입력 0, 열어 둘 화면을 말하며 끝남), 실제 엔진(로비 글자 화면 → 입력 0·메시지; EAB의 영입 완료 시작 화면 `full_party.png` → 입장 → 정산 닫기 → `COMPLETED TARGET_REACHED`). 에뮬레이터: 가짜 게임이 로비 → 105초 동안 StubTap 0회, 1분 38초 만에 새 메시지로 실패; 정산 화면 → 닫기 1회, `[차원탐사, 완료, 11초]` |
| 미검증 | 실기기에서 "게임이 이미 탐사 시작 화면에 떠 있는 상태에서 실행"할 때 `StartApp`이 화면을 그대로 두는지(에뮬레이터의 가짜 게임은 StartApp에 첫 화면으로 되돌아가는 습성이 있어 이 경로는 데스크톱 실제 엔진으로만 봤다) |

## 25. 릴리스 빌드와 README (v0.2.14)

사용자: "릴리즈 빌드도 해주고 리드미 이제 정리하자. 설명에 실기기 써도 된다고 써놔도 될거같아 내가 테스트 다했으니까 그리고 리드미에다가 설치법은 1. Shizuku 설치 2. Install with Option으로 apk 설치한다고도 적어놓으면 될거 같고 최소한 EAB와 MAA 사용했으니까 깃허브 링크도 해주자"

| | 내용 |
|---|---|
| 상황 | 프로젝트가 git 저장소가 됐다(초기 커밋, GitHub 원격 `monohavier/Epicseven-Mobile-Assistant-`). 커밋·푸시는 요청받지 않아 하지 않는다. 지금까지 `dist/app-debug.apk`만 있었다 |
| 호스트에 있는 것 | `AndroidApplicationConventionPlugin`: `assembleRelease`는 R8(`proguard-android-optimize` + keep 규칙 검사 `verifyReleaseR8Keeps`)이고, 키스토어를 환경변수 `KEYSTORE_PATH`·`KEYSTORE_PASSWORD`·`KEY_ALIAS`·`KEY_PASSWORD`로 주면 `signingConfigs.release`로 서명한다. 버전 이름은 `build.versionName`(`local.properties`)으로 고정할 수 있다(없으면 호스트의 git describe → `0.2.3-alpha.113`) |
| 후보 | A. 릴리스를 디버그 키로 서명해 지금 설치된 디버그 빌드 위에 바로 덮어쓴다: 디버그 키는 기계마다 다르고 비밀이 아니어 배포 빌드의 키로 쓰면 안 된다 → 버림. **B. (택)** 전용 키를 첫 릴리스 빌드 때 만들어 프로젝트 밖에 두고, 디버그에서 릴리스로 갈 때 한 번 삭제 후 설치한다 |
| 구현 | `scripts/build_android.sh`: 첫 인자 `--release`(기본 debug) → `assemble$TASK`. 키스토어 `~/.cache/eab-mobile/keystore/release.jks`(PKCS12, RSA 4096, 10950일 유효), 암호는 `secrets.token_urlsafe(24)`, `signing.properties`(0600)에 두고 gradle에 환경변수로 넘긴다. `build.versionName`은 `interface.json`의 버전에서 `v`를 뗀 것. `build-versions.txt`에 `variant`·`version_name`·`signing_cert_sha256`(`apksigner verify --print-certs`)를 더하고 종류별로 `build-versions-<variant>.txt`도 남긴다(디버그를 나중에 빌드해도 릴리스 기록이 지워지지 않게). `.gitignore`에 `*.jks`·`*.keystore`·`keystore/`·`signing.properties` |
| 안내 문구 | `interface.json` 환영 첫 줄: "실험 단계입니다. 실제 기기에서의 동작은 아직 검증 중입니다" → "게임 실행·비밀상점·펭귄런·차원탐사 모두 실기기에서 테스트했습니다. 자동화는 계정 제재의 사유가 될 수 있으니 주의하세요." |
| README | GitHub용으로 다시 씀: 소개·경고·기능 표(스크립트마다 "시작하기 전에")·요구 사항·설치(1. Shizuku, 2. Install with Option으로 APK)·사용 방법·업데이트(서명)·직접 빌드(디버그·릴리스, 키 백업)·테스트·구성·함께 쓰는 오픈소스(EAB·MaaFramework·MaaFwApp·MaaAgentCoreAndroid·Shizuku·PaddleOCR 링크)·라이선스. "Install with Option"은 사용자의 말을 그대로 썼다(무엇을 가리키는지는 묻지 않았다) |
| 검증 | 테스트 먼저: `tests/test_build_script.py` 6개, `tests/test_readme.py` 5개, `tests/test_resources.py`의 환영 문구 — 열한 개가 구현 전에 실패하는 것을 보았다. 빌드: 릴리스 2분 16초, 90.7MB(디버그 171.0MB — DEX 84 → 7MB), 서명 v2, `versionName=0.2.14`, `application-debuggable` 없음, R8 keep 검사 통과, 에이전트·인터페이스·파이프라인이 소스와 같음. 에뮬레이터: 디버그 위에 릴리스 설치는 `INSTALL_FAILED_UPDATE_INCOMPATIBLE`, 삭제 후 설치 성공, Shizuku 권한 허용 → 서비스 Ready, "게임 실행" `[Completed, 4s]`(가상 화면 1280×720), 차원탐사 정산 화면 `[Completed, 10s]`, 홈 버전 0.2.14. 디버그 빌드도 바뀐 스크립트로 다시 빌드해 확인 |
| 미검증 | 실기기의 릴리스 빌드(지금까지 실기기 테스트는 디버그 빌드). "Install with Option"으로의 설치. GitHub Releases에 올리는 일(사용자 몫: `dist/app-release.apk`를 릴리스 자산으로) |
| 라이선스 확인 (같은 날, 사용자: "maa랑 eab둘다 gpl이야? 라이선스 확인만 한번해줘" → "넣어주면 될듯") | EAB GPL-3.0-only(`LICENSE`·README), MaaFramework LGPL-3.0(저장소가 `MaaXYZ/MaaFramework`로 옮겨짐), 호스트 MaaFwApp AGPL-3.0, MAA 본체 AGPL-3.0(안 씀), Shizuku Apache-2.0, MaaAgentCoreAndroid는 `LICENSE` 없음(README에 구성 요소 목록만). 둘 다 GPL은 아니다. APK는 호스트의 2차 저작물이라 전체가 AGPL-3.0이어야 하는데 루트 `LICENSE`는 EAB의 GPL v3 원문이었고 README에는 EAB의 GPL만 적혀 있었다 → 루트 `LICENSE`를 호스트의 AGPL-3.0 원문으로, README·`docs/UPSTREAM.md`·명세서에 전체가 AGPL-3.0이고 EAB에서 온 부분은 GPL-3.0-only(포함 가능)임을 적었다. "최종 통합 라이선스는 아직 확정하지 않았다"는 문장은 확정으로 바꿨다 |
## 26. 차원탐사: 화면 읽기를 싸게 (v0.2.15)

사용자: "차원탐사가 너무 느린 문제는 어떻게 해결해야될거같아?" → "읽기 싸게 만드는게 좋을거같은데?" — 앞선 분석에서 읽기(한 번 볼 때의 템플릿 탐색)가 노드 시간의 큰 몫이라고 본 뒤의 선택이다.

| | 내용 |
|---|---|
| 재기 (데스크톱, 실제 엔진 없이 NumPy만, EAB의 실제 화면 140장) | 화면 한 번 읽기(`classify`) 평균 175ms, 지도 370ms(137회 탐색), 전투 318ms(133회), 지도에서 노드를 고르면 금지 아이콘 3종×5배율을 화면 전체에서 찾는 15회(한 번에 31ms)와 화살표·노드 마커 7회가 더해져 **706ms → 지도 한 번에 1.08초**. 작은 영역(0.03MP)의 탐색은 한 번에 1.9ms인데 절반이 상자합(적분)이고, 마스크 있는 탐색은 7.1ms. 노드마다 12~53번을 읽는다. 찾기 이외의 고정 비용: 레벨업 프레임을 배율 5개로 매번 리사이즈(한 번에 1.9ms), 전리품 소비 쟁반의 윤곽 검출(약 4ms, 분류마다) |
| 후보 1 (버림): MaaFramework TemplateMatch를 거르개로 | EAB 화면 140장 × 마커 238개 = 33,320쌍을 견줘 보았다: 겹침 억제가 달라도 "임계값 이상인가"는 완벽했다 — EAB 규칙의 적중 684개를 여유 0~0.05 어디서도 하나도 버리지 않고, 여유 0으로 적중 아닌 것의 99.6 %를 덜어냈다. 그러나 **비용이 문제다**: 호출의 고정 비용은 0.2ms로 작지만 탐색이 면적에 비례해 화면 전체에서 한 번에 38ms — 같은 면적의 NumPy보다 느리고, 작업 안에서 직접 호출해도 탐색 한 번에 3.29ms로 NumPy(3.39ms)와 같다. 마커 238개를 한 번에 묻으면 16초. 폰에서의 비율은 알 수 없다. 템플릿 PNG를 APK에 실어야 하는 비용까지 하면 이득이 없다 |
| 후보 2 (버림): 노드 마커를 화살표 주변만 찾기 | 짝이 될 수 있는 창만 보면 7회의 큰 탐색이 거의 공짜가 된다. 그러나 EAB의 봉우리 규칙은 "더 높은 봉우리 주변 반 템플릿을 제외"하므로 창 바깥의 봉우리가 안쪽 결과를 바꿀 수 있고, 그 연쇄는 어떤 유한한 창으로도 가둘 수 없다(반 템플릿 간격으로 이어진 봉우리 줄). 아주 드물지만 답이 달라질 수 있고, 노드 선택은 가장 민감한 곳이라 버렸다 |
| 후보 3 (버림): 낮은 해상도로 거르기 | 엄밀한 상한은 없다. 2배 줄인 상관은 네 가지 정렬을 모두 봐야 모든 창을 덮고, 그 비용은 전체 탐색과 같다. 한 정렬만 보는 것은 경험적 여유에 기울 뿐이다 → "인식을 실패하면 안 된다"에 비해 이득이 작다 |
| 후보 4 (버림): 탐색끼리 스레드 병렬 | 채널 3스레드 풀이 이미 쓰이고 있어 병렬은 3배가 한계다: 화면 전체 15회를 3스레드로 돌려도 496→428ms뿐 |
| **택한 것의 근거** | 모든 찾기는 **자기 영역의 픽셀만** 읽는다(`matches`·`score_map`·`color_error` 모두 `screen[y:y+h, x:x+w]` 안). 따라서 같은 영역이 같은 픽셀을 보이면 답은 같다 — 가정이 없는 항등식이다. 대기 중인 화면은 거의 멈춰 있고, 두 번 연속 봐야 하는 규칙(v0.2.9) 때문에 같은 화면을 여러 번 읽는다 |
| 구현 1: 찾은 것을 기억 | `NodePerception._matches`: 영역 픽셀의 BLAKE2b(128비트) 지문을 프레임마다 영역별로 한 번 찍어(`_shown`, 영역 뷰는 연속 복사 뒤에 — 뷰에 `tobytes()`를 바로 쓰면 픽셀 하나씩 읽어 190µs~1.4ms, 복사하면 3µs), 열쇠 `(템플릿 지문, 마스크 지문, 영역, 임계값, 색 오차)`로 `(지문, 답, 답을 낸 프레임)`을 찾기마다 최근 4장(`REMEMBERED_SHOWINGS`, 깜빡이는 두 상태), 전체 4096개(`REMEMBERED_SEARCHES`, LRU) 기억. 템플릿 지문은 배열 신원별로 한 번(`_digest_of`, 512개). 기억에서 답한 수를 `remembered`에 세고 노드 줄 로그에 `기억 N회`로 적는다(`flow.py` `_remembered`) |
| 구현 2: 만들어 두는 것 | EAB가 배율을 바꿔 찾는 템플릿(레벨업 프레임·닫기 화살표 `_scaled_pairs`, 금지 아이콘 `_scaled_pixels`, 티켓 아이콘 `_resized`)은 한 번만 리사이즈. 결정에는 무관(같은 배열) |
| 구현 3: 템플릿 아닌 읽기도 같은 방식 | 전리품 소비 쟁반의 윤곽(`loot_consume_pluses`·`loot_consume_choices`), 메뉴 선택지의 상관(`_menu_option_bounds`), 랭크 메뉴의 행(`_rank_menu_rows`), 티켓 아이콘(`_ticket_icon`)을 `_read(screen, what, region, reader)`로: `reader`는 샘플만 보고 답은 영역 지문으로 기억 |
| 구현 4: 큰 영역은 바뀐 곳 주변만 다시 | 20만 픽셀 이상 영역(`REVISED_AREA`)은 찾기가 **임계값 이상의 위치와 점수(후보)**도 남긴다(`matching.search`, 상한 1024개). 프레임이 기억한 프레임과 다르면 두 프레임의 차이의 상자(`_changed`)를 구하고, 그 상자에 닿을 수 있는 모든 창(상자 + 템플릿 도달범위)만 다시 계산한다 — 그 창 밖은 보인 것이 같으니 지도가 같고 후보도 그대로다. 바깥 후보(그대로)와 안쪽 후보(새로)를 합쳐 EAB의 봉우리 규칙(`matching.take_peaks` — `peaks`도 이제 같은 함수)을 적용하고 색 오차를 본다: **답은 전체 탐색과 같다**. 다시 볼 면적이 영역의 10 %(`REVISED_SHARE`)를 넘으면 전체 탐색. 비교 기준 프레임은 6장(`KEPT_FRAMES`, 약 16MB) |
| matching 코어 | `candidates(scores, threshold)`(반올림한 점수로 임계값 이상의 위치, 점수·행·열 순)와 `take_peaks(candidates, tw, th, limit)`(봉우리 규칙)를 분리하고 `peaks`는 그 둘로, `search`는 `matches`와 후보를 함께 돌려준다. 테스트는 처음의 "지도에서 한 번에 한 최댓값" 구현을 그대로 두고 셋을 견준다 |
| 결과 (데스크톱) | 같은 픽셀 다시 읽기: 평균 226 → **6.4ms**, 지도 1066 → **13ms**(탐색 0회). 노드 재생 4가지의 계산 시간: 정지 화면 **78~84 % 감소**(전투 이벤트 26.0 → 4.7초, 전리품 팝업 8.9 → 1.8초, 정산 9.5 → 1.5초, 상점 11.6 → 2.6초), 화면 가운데 24×24가 매 번 깜빡여도 **76~82 % 감소**(26.0 → 5.2초). 탭의 위치와 순서는 끄고 켠 두 실행이 같다 |
| 확인 | 테스트 먼저: `tests/test_exploration_perception.py` `Rules` 6개(영역 픽셀로 기억·안 판 밖 한 픽셀·깜빡임 두 상태, 금지 아이콘 같은 화면 한 번, 배율 템플릿 한 번, 템플릿 아닌 읽기, 큰 영역 바뀐 곳 주변만 — 전체 탐색과 같은 답, 지도 화살표·마스크 마커), `tests/test_flow_timing.py` 1개(로그의 기억 수), `tests/test_matching.py` 1개(후보와 희소 봉우리가 지도의 봉우리와 같다). 모두 구현 전에 실패하는 것을 보았다. 표준 라이브러리 536개(352개 실행) 통과, 실제 엔진 536개 전부 통과(257초). 릴리스·디버그 APK v0.2.15 빌드(APK 안의 에이전트 44개 파일이 소스와 같음). 에뮬레이터(arm64)에서 EAB의 실제 화면으로 전투 노드 하나: 판단 52.7초(v0.2.14 코드로 만든 APK) → 10.5~11.7초, 단계 순서 같음 |
| 미검증 | 실기기에서 화면이 얼마나 멈춰 있는가(게임의 움직이는 부분이 많으면 기억이 덜 된다). 노드 줄 로그의 `기억 N회`가 그 기기의 값을 보여준다. 데스크톱의 배율이 폰에서 그대로인지는 모른다(같은 알고리즘·같은 NumPy라 비율은 비슷할 것) |

## 27. 차원탐사: 찾기를 MaaFramework의 매처에 맡기다 (v0.2.16)

사용자: "비상런처럼 maa 라이브러리 쓰면 안돼? 그리고 maa framework꺼 사용하면서 원본 알고리즘보다 더 개선할수는 없어? 지금 너무 느려서 좀 생각을 많이해서 만져야될거같은데" — 바로 앞에 폰의 로그 한 줄("노드1 처리 198.9초, 화면 읽기 52회, 판단 181.5초, 재사용 0, 기억 2039회")과 "노드인식·전투 시작 버튼·레벨업 후 터치하여 닫기·계속 탐사하기가 엄청 느리다"가 있었다.

| | 내용 |
|---|---|
| 폰의 로그가 말하는 것 | 읽기 한 번에 판단 3.5초. 에뮬레이터에서 같은 코드로 0.2초(기억 4871회)였으니 두 가지가 다르다: 폰에서는 탐색 하나가 훨씬 느리고, 기억은 절반밖에 되지 않는다(화면의 움직이는 부분). 재사용 0은 판단이 폴(0.5초)만큼 걸려(v0.2.12) 끈 것이다. 어느 쪽이든 **한 번의 탐색 자체가 기기에서 느린 것**이 근원이다 |
| 재기 (에뮬레이터 arm64, APK에 든 파이썬 3.13.15·NumPy 2.3.2를 셸에서 직접) | 작은 영역(0.03MP)의 탐색 6.3~7.4ms(Mac 1.8~2.2), 마스크 있는 것 12.2ms(Mac 3.4), 화면 전체 72ms(Mac 34). 분류 한 번: 전투 1.08초, 전투 준비 1.05초, 지도 1.19초 + 노드 선택 1.49초. 작은 배열의 NumPy 호출 하나가 24~26µs(Mac 3.7µs) — 6배. 탐색 하나가 NumPy 호출 60번으로 이루어지니 기기에서는 호출당 비용이 지배한다 |
| 왜 MaaFramework인가 | 비밀상점은 이미 `context.run_recognition_direct(TemplateMatch)`로 네이티브(OpenCV) 매칭을 쓰고 폰에서 잘 돈다. 설계 26에서 거르개로는 버렸지만 그건 Mac에서의 비용(3.29 vs 3.39ms)을 본 것이고, 기기에서는 NumPy가 6~17배 느려 사정이 반대다. 에이전트는 호스트 앱과 **별개 프로세스**(AgentServer)라 프레임워크의 계산은 호스트 쪽에서 한다: 비밀상점과 같은 길(작업의 `context`)로 묻되, 호출마다 화면 전체(2.7MB)를 넘기지 않고 **영역의 픽셀만 잘라 보낸다** |
| 처음 빌드가 틀린 것 | v0.2.16의 첫 빌드는 "에이전트 프로세스 안에 전용 Resource·Tasker를 만들어 직접 묻는다"고 설계했다. 데스크톱 하네스(진짜 `libMaaFramework`가 로드되는 곳)에서는 됐다. 그러나 에이전트 프로세스가 로드하는 것은 `libMaaAgentServer`(프록시)이고, 거기서 `MaaResourceCreate`·`MaaTaskerCreate`는 "MaaAgentServer Not implement this API, Please use MaaFramework"를 찍고 null을 돌려주는 스텁이다(`source/MaaAgentServer/API/MaaAgentServerNotImpl.cpp`). 매처는 "Failed to create resource"를 남기고 NumPy로 돌아갔다. 에뮬레이터 확인에서는 Apple 가드가 이미 NumPy로 보내 이 경로가 실행되지 않았고, 폰에서 v0.2.16은 전부 NumPy였다 — 사용자가 "작동은 잘하는데 알고리즘적으로 너무 느린 것 같다"고 한 것이 그것이다. 에뮬레이터에서 가드를 빼고 앱 안에서 돌려 보고서야 찾았다 |
| 프레임워크의 TemplateMatch (v5.16.1 소스) | 영역 안에서 점수 0.5 이상인 위치를 모두 모아, 점수 내림차순으로 하나를 남기고 그와 겹친 면적이 자기 넓이의 1/5 이상인 더 낮은 것들을 버린다(NMS; `VisionUtils.hpp` `NMS(results, 0.2, greater)`). 점수 0.1 미만은 돌려주지 않고, 0.5 이상이 없으면 최고 위치 하나만 돌려준다. `green_mask`는 템플릿의 순수 초록(0,255,0) 픽셀을 제외하는 마스크이고, 초록이 없으면 마스크 없는 경로를 쓴다 |
| EAB의 규칙과 어떻게 맞추나 | EAB(`matching.matches`): 임계값 이상의 봉우리를 점수 순으로, 봉우리 주변 반 템플릿(행·열 모두) 안은 제외, 최대 100개; 마스크 템플릿의 점수는 모양 점수와 색 항(1−RMSE/255) 중 작은 것; 색 오차가 큰 봉우리는 찾은 것이 아니다. 프레임워크의 억제는 EAB보다 넓어(1축으로 0.8배까지) 그 목록을 그대로 쓸 수 없다. 그래서 **영역의 최고 위치**만을 묻는다: 첫 봉우리 = 영역 전체의 최고, 다음 봉우리 = 첫 봉우리의 EAB 상자를 덜어낸 나머지 사각형들의 최고, … (봉우리마다 조각 ≤ 4개). 조각은 픽셀이 아니라 **위치**의 사각형이라 프레임워크에는 템플릿 크기만큼 늘려 넘긴다(처음에 픽셀 사각형으로 잘라 전리품 세 장을 한 장으로 찾은 적이 있다). 모양 점수는 프레임워크의 것, 색 항·색 오차는 그 위치에서 NumPy로 계산한다. 아무것도 없으면 질문 1번, 찾은 뒤에만 몇 번 더(읽기 한 번에 130영역 중 찾는 것은 몇 개) |
| NumPy로 돌아가는 경우 | 마스크 템플릿인데 모양은 임계값을 넘고 EAB 점수(색 항)는 넘지 않을 때 — EAB의 봉우리가 어디 있는지는 지도를 봐야 안다 → `None`을 돌려 NumPy가 찾게 한다(33,320쌍 중 46, 0.14 %). 마스크 템플릿이 영역과 같은 크기일 때(EAB는 그 자리에서 비교한다) → NumPy(2,940쌍). 프레임워크를 시작하지 못하거나 묻다가 실패하면 → 한 번만 경고하고 이 뒤로 쭉 NumPy |
| 어디서 못 도나 | Apple Mac의 안드로이드 에뮬레이터에서는 **호스트 프로세스**(`com.aliothmoon.maafw.eabprototype:shizuku_service`)의 OpenCV가 SVE 명령(`cnth`)을 골라 SIGILL로 죽는다 — 가드를 빼고 앱 안에서 돌렸을 때 첫 매칭에서 죽는 것을 logcat으로 보았다(셸의 파이썬에서 죽은 것과 같은 명령). 그래서 `/proc/cpuinfo`의 `CPU implementer`가 Apple(0x61)이면 매처를 만들지 않는 가드는 필요하고 맞다. 이 에뮬레이터에서는 비밀상점의 TemplateMatch도 못 돈다. 폰(스냅드래곤)은 비밀상점이 그 경로로 잘 돌므로 괜찮다. `EAB_MATCHER=native|numpy`로 덮어쓸 수 있다(테스트용) |
| 구현 | `maa/native.py`: `NativeMatcher.search`가 `matching.matches`와 같은 답을 돌려준다(`None`은 NumPy로). `NativeMatcher.bind(recognize)`: `ScriptSlice`가 호출마다 새 `context`를 넘기면 `NodePerception.bind`가 OCR 판독기와 함께 매처도 그 `run_recognition_direct`에 묶는다. 질문마다 묻는 사각형의 픽셀만 `ascontiguousarray`로 잘라 `roi=(0,0,w,h)`로 보내고 결과에 영역의 원점을 더한다. 템플릿은 자원의 `image/eabmobile-cache/<지문>.png`로 처음 물을 때 씀(`cv.imencode_png`; 폴더는 모듈 위치에서 `resource-project/resource`, 기기에서는 프로젝트 폴더) — `.gitignore`와 APK 프로파일에서 제외. 전용 Resource·Tasker와 `EAB_MATCH_DIR`은 없어졌다. 200번 묻고 나서 로그에 "화면 찾기: MaaFramework 매처, 한 번에 평균 X ms", 첫 질문에 "MaaFramework 매처로 찍습니다" |
| 큰 영역: 띠 (사용자: "동일한 동작을 기대하면서 알고리즘을 개선할수 없을까") | 묻는 비용은 바인딩 overhead(0.1ms)가 아니라 OpenCV 매칭 그 자체다(Mac: 작은 영역 1ms, 화면 전체 25~37ms, 마스크 550×325 35ms). 한꺼번에 게시해도 병렬 이득이 없다(1.0~1.4배: 큰 영역은 OpenCV 안이 이미 다중 스레드). 지도 한 번 읽기가 화면 전체 질문 39번(약 1.1초)이고, 그중 18번은 둘째 봉우리를 찾으려고 남은 영역을 네 번씩 크게 다시 묻는 것. 6만 픽셀 이상(`BAND_AREA`)은 `_bands`로 바꿨다: 영역을 한 번 묻는다 → 프레임워크 목록의 모든 결과 주변의 띠(0.8배 상자에서 EAB 상자를 뺀 네 조각, `_without`)를 좁게 묻는다 → 새로 나온 결과마다 같은 식(재귀) → 모든 결과에 EAB의 봉우리 규칙을 파이썬에서 적용 → 규칙으로 지워진 결과는 그 상자에서 지운 쪽 상자를 뺀 쪽조각을 묻는다(그 결과가 가렸을 수 있는 봉우리를 위해). 정확성은 데이터가 아니라 두 억제의 모양으로 보인다: 가려진 곳은 반드시 나열된 결과의 0.8배 상자 안에 있고, EAB 상자 안에 있는 것만 제외되며, EAB 상자 안을 가린 결과가 EAB 규칙으로 지워지면 그 쪽조각을 묻는다. 작은 영역은 그대로 조각 절차(`_peaks`). 지도(Mac): 화살표 10→2, 노드 후보 18→9, 노드 선택 33→24 큰 질문, 991→794ms |
| 검증 | 스크래치 감사(설계 직후, 작업 안에서 `context` 경로로): EAB 실제 화면 140장 × 마커 238개 = 33,320쌍 — 불일치 0, NumPy로 돌아감 46(0.14 %), 그 자리 비교 2,940. 처음엔 조각을 픽셀 사각형으로 잘라 전리품 세 장(`loot_reroll`, 띠가 템플릿보다 낮음)을 한 장으로 찾았다 — 조각은 위치의 사각형이어야 하고 프레임워크에는 템플릿 크기만큼 늘려 넘긴다. **출시 버전 매처**(띠 포함, 실제 프레임워크에 바인딩)로 다시: 노드 33,320쌍 — 답한 것 30,334, NumPy로 2,986(46 + 그 자리 2,940), 불일치 0, 질문 31,964번(Mac 한 번에 2.98ms); 모집 화면 47장 × 파티 4가지 6,956번 — 불일치 0(동점 2), 질문 8,810번. 테스트 먼저: `tests/test_native_matcher.py` 26개(가짜 응답기: 한 복사, 좁은 띠의 세 복사, 억제로 합쳐질 봉우리들, 없음·영역 밖, 잡음 낀 복사들 = NumPy 규칙, 색 오차, 마스크의 색 항 → None, 같은 크기 영역 → None; 모집 규칙 `unique`(비용: 영역 한 번 + 띠 네 조각)·`best`·`portrait`·`peak`; 큰 영역의 띠 절차 다섯 개 — 지도에 그린 봉우리들이 억제에 가려도 EAB 규칙대로, EAB 규칙이 지우는 결과 뒤의 봉우리, 마스크의 색 항 → CANNOT, 영역은 한 번만 크게, 작은 영역은 조각 그대로; PNG 왕복·초록 마스크; implementer 판독과 결정), `tests/test_exploration_perception.py` 1개, `tests/test_recruitment_perception.py` 1개, `tests/maaengine/test_native_engine.py` 7개(실제 프레임워크에 바인딩: 16장 × 마커 전부 = NumPy, 템플릿 PNG 한 번만, 관찰자의 분류·컨트롤·지도·금지 항목 = NumPy, 못 도는 매처 → NumPy, EAB 노드 재생 4가지의 탭·결과 같음, 영웅 모집 화면 13장 × 파티 2가지), `tests/maaengine/test_exploration_slice.py` 1개(출하 파이프라인 속 조각이 매처에 묻는다). 표준 라이브러리 572개(378개 실행) 통과, 실제 엔진 572개 전부 통과(485초) |
| 영웅 모집 (사용자: "영웅 모집단계도 고쳐놔야되는거아닌가") | `RecruitmentPerception`도 같은 매처에 맡긴다: `find_unique`·`find_best`(제외 구역 밖의 최고)·`find_portrait`(여러 외관의 봉우리 가운데 최상단·최좌측)·테마 카드의 최고 점수(`peak`, 0.1 미만은 프레임워크가 안 주므로 NumPy)를 `NativeMatcher.unique/best/portrait/peak`로. 마커의 영역이 화면 전체라 질문 하나가 비싸다(Mac 16ms) → `unique`는 영역을 **한 번** 묻고 프레임워크의 목록을 쓴다: 임계값 이상이 둘 이상이면 EAB에도 둘 이상(모호), 하나면 프레임워크의 억제(넓이의 1/5)가 가렸을 수 있는 띠 — EAB 상자(절반)와 0.8배 사이 — 만 좁은 네 조각으로 묻는다(남은 영역을 네 번 크게 묻지 않는다). `ThemeSelection`과 `_find_template`에 같은 프레임 동안의 기억(역할 아이콘마다 필터 패널을 다시 찾지 않게; "없다"도 기억). 조각의 매처 한 개를 노드·모집이 같이 쓴다 |
| 남은 것 | 대기(두 번 연속 보기 0.5초 등)는 EAB 규칙 그대로다 |
| 폰에서의 확인 | 사용자가 수정본(v0.2.16, `efd44cb4…`)을 폰에서 돌려 "전반적으로 잘 개선된게 느껴져 커밋하고 릴리즈 배포하자"고 했다(2026-11-30). 정확한 수치(판단 시간, 매처 한 번의 평균)는 아직 없다 |
| 미검증 | 폰에서 매처 한 번의 비용과 실제 노드 시간의 정확한 값: 에뮬레이터에서는 죽으므로 사용자 폰의 로그("한 번에 평균 X ms", 노드 줄의 판단)로 본다. 남은 비용의 구조(읽기마다 EAB의 팝업 확인 130여 번, 대기 0.3 + 0.5초)는 "동일한 동작"에서 그대로다 |

## 28. 펭귄런: 묻는 것을 싸게 (v0.2.17)

사용자: "펭귄런도 비슷하게 개선작업해줘" — 바로 앞에서 차원탐사의 찾기를 MaaFramework의 매처에 맡겼다(설계 27). 펭귄런은 처음(v0.1.4)부터 작업의 `context`로 프레임워크에 묻고 있었다. 그래서 여기서 본 것은 "무엇으로 찾나"가 아니라 **어떻게 묻나**였다.

| | 내용 |
|---|---|
| 재기 (실제 엔진, EAB의 실제 캡처를 흘리는 가짜 게임, 한 회차, 출시본 v0.2.16의 인식 코드) | 50/50 회차 49번, 최대 미만 회차(+1을 누르고 Max) 61번의 질문. 질문마다 화면 전체(1280×720×3 = 2.77MB)를 호스트에 넘겼다 — 프레임워크에는 `roi`를 알려 주었지만 넘기는 것은 영역이 아니라 화면이었다. 회차당 135.5MB·168.7MB. 알의 열 배율을 세 번 보기마다 각각 물었고(30번), 스티그마의 세 배율도 자리마다 각각(구매 버튼 3, 팝업마다 3) |
| 발견한 결함: 영역 상수의 형식 | EAB의 `PLUS_ONE_ROI`·`FIFTY_ROI`·`FINAL_BUY_ROI`는 (x1, y1, x2, y2)인데 프레임워크는 (x, y, w, h)를 받는다. 처음 이식이 상수를 그대로 넘겨서 +1은 (780, 430)에서 화면 끝까지 500×290(EAB는 100×90), 50/50은 740×340(EAB는 200×90), 최종 구매는 700×170(EAB는 360×80)을 찾고 있었다. 실제 화면의 답은 같았다(닻은 모두 EAB의 영역 안에 있다). 그러나 영역 밖(1000, 600)에 그린 +1이 찾아졌다. `_region()`으로 EAB의 영역 그대로 |
| 구현 1: 영역의 픽셀만 | 질문마다 사각형을 `ascontiguousarray`로 잘라 `roi=(0,0,w,h)`로 보내고, 돌아온 상자에 영역의 원점을 더한다(설계 27의 매처와 같은 방식). 화면 전체를 찾는 것은 닫기 화살표만 남는다 |
| 구현 2: 배율을 한 번에 | 프레임워크는 한 질문에 여러 템플릿을 받아 한 목록(점수 순)으로 답한다. 목록의 첫 결과는 모든 배율을 통틀어 최고다(억제는 최고를 지우지 않는다). 알: 첫 결과가 임계값 이상이고, 왼쪽 열 범위 안이고, 같은 점수가 목록에 없으면 그것이 EAB의 답 — 결과는 상자만 말하므로 배율은 폭으로 읽는다(알 0.65배율과 스티그마 0.95배율이 폭 37으로 같아, 묻은 템플릿들 사이에서 읽는다). 범위 밖이거나 동점이 있으면 배율마다 따로 묻는다(EAB가 하는 대로: 동점에서는 앞의 배율이 이긴다). 스티그마(알 아래의 구매 버튼·최종 구매)도 같은 식 |
| 구현 3: 없으면 없는 대로 | 목록에 임계값 이상이 없으면 어느 배율에도 없다(억제된 결과는 자기를 지운 것보다 낮다). 처음엔 "임계값 이상이 목록에 없다"도 배율마다 다시 묻게 두어 목록이 떠오르기를 기다리는 화면이 11번이었다 → 1번 |
| 구현 4: 같은 캡처, 같은 질문은 한 번 | 조각 호출마다 새 `context`가 오르는 것은 그대로다. 같은 이미지에 대한 같은 질문(템플릿들, 영역)은 그 이미지를 읽는 동안 한 번만 묻는다: 팝업의 +1은 팝업의 모든 조회가 먼저 보고(`max_box`·`final_buy`), 최종 구매는 한 캡처에서 두 번 본다 |
| 구현 5: 영역에 안 맞는 배율은 묻지 않는다 | EAB는 템플릿이 영역보다 크면 그 배율을 건너뛴다(알이 화면 아래에 있으면 구매 버튼의 영역이 스티그마 1.0·1.05배율보다 낮아진다). 프레임워크에 그 배율을 보내면 "templ size is too large" 오류 줄만 남고 답은 없다 → 맞는 배율만 묻는다 |
| 동점에 대하여 | 같은 배율의 두 자리가 같은 점수면 목록에 둘 다 보인다(→ 배율마다 묻기)거나 겹쳐 하나가 가려진다. 가려진 경우 종전 이식(v0.1.4부터)도 프레임워크의 목록만 보았으므로 그대로다. 다른 배율끼리 같은 점수로 겹쳐 가려지려면 서로 다른 두 템플릿의 최고 점수가 비트 단위로 같아야 한다(완전일치 1.0은 화면에 있는 그 배율 하나에서만 일어난다) — EAB 실제 화면 8장과 합성 화면에서 보이지 않았다 |
| 대기는 그대로 | 누른 뒤 0.3초와 "두 번 연속 같은 자리"(v0.2.9), 목록의 세 보기는 EAB 규칙이다. 묻는 횟수를 줄이는 동안 답이 바뀌지 않아야 하므로 건드리지 않았다 |
| 검증 | 테스트 먼저: `tests/test_penguin_questions.py`(새 파일, 9개. 가짜 인식기가 묻는 것을 전부 기록 — 알의 배율이 한 질문, 영역의 픽셀만 보내고 상자는 화면 좌표로, 범위 밖·동점 → 배율마다, 스티그마 한 질문과 동점, 같은 캡처 한 번, 마스크 점수는 min(모양, 색), 없으면 한 질문, 폭이 같은 배율, 영역에 안 맞는 배율), `tests/maaengine/test_penguin_perception.py`에 `AskedTheCheapWay` 3개(실제 프레임워크로 EAB 실제 화면 8장 — 세 개의 알·열 밖의 알·빈 화면, 팝업의 닻, 한 회차의 질문 수와 픽셀 수). 출시본과 작업 트리로 같은 회차를 실제 엔진에서: **50/50 회차 49 → 12번, 45.2 → 2.9MP(135.5 → 8.6MB); 최대 미만 회차 61 → 19번, 56.2 → 3.0MP(168.7 → 8.9MB); 클릭 같음**. 구현 중 제품 코드를 두 번 고쳤다(크기 표의 열쇠를 템플릿 이름으로, 가로·세로 순서). 표준 라이브러리 584개(378개 실행) 통과, 실제 엔진 584개 전부 통과(482초) |
| 남은 것 | 회차의 남은 픽셀(2.86MP)은 닫기 화살표 두 번의 화면 전체 탐색(1.84MP — EAB가 화면 전체에서 찾는다)과 알의 세 보기(401×720 띠, 0.87MP — EAB의 탐색 범위와 "두 번 연속" 규칙)다 |
| 미검증 | 폰에서 질문 한 번의 비용(브리지 전송 + 호스트의 OpenCV). 줄어든 양은 질문 수와 바이트로만 쟀다. 앱의 로그 `펭귄 구매 완료 (N/M, X.X초)`가 그 기기의 회차 시간이다 |

## 29. 차원탐사v2: 반 해상도로 찾기와 대기 겹치기 (v0.2.18)

사용자: "차원탐사많이 개선됬어. 여전히 근데 사실 노드찾기나 화면인식 이런거에 개선의 여지가 많이 보이더라고 좋은방법 있는지 말해봐." → 재기와 방법을 말한 뒤 → "스크립트를 하나 추가하자 기존꺼는 잘돌아가니까 차원탐사(기존)으로 냅두고 차원탐사v2(불안정)으로 하나 추가해서 가보는게 어때?"

| | 내용 |
|---|---|
| 재기 (실제 엔진, Mac, EAB의 실제 화면) | 화면 한 번 읽기(분류) 0.38~0.40초, 질문 136~143개: 작은 영역 약 110개가 3분의 1(하나에 1.2ms, 대부분 질문당 고정 비용), 대화 확인 `story_confirm`·`story_cancel`(마스크) 두 번이 5분의 1(37ms씩), 지도에서는 화살표 두 번(화면 전체) 65ms. **노드 선택 0.95초**, 그중 화면 전체 탐색 24개가 0.88초 — 금지 아이콘 3종×5배율 15개가 약 0.55초, 노드 아이콘·화살표 9개가 약 0.33초. 질문 하나의 비용은 약 0.8ms의 고정 비용과 픽셀당 37ns(마스크 없음), 마스크는 픽셀당 0.2µs로 다섯 배; 화면 전체는 템플릿 크기와 상관없이 30~40ms. EAB와 답이 같은 범위 안에서 더 줄일 것은 거의 없다: 질문 합치기는 매칭 시간을 줄이지 않고(템플릿 수×면적) 전송만, 영역을 지도 판으로 좁히면 답이 바뀌고 20% 정도, 마스크 매칭은 OpenCV가 위치마다 따로 계산하는 구조 |
| 버린 것 | 병렬 질문(설계 27: 이득 없음). 글자 템플릿(상점 표지 등 세 개)의 반 해상도: 점수가 0.75~0.78까지 떨어져 여유가 없다 → 종전대로. 화살표(23px)의 반 해상도: 후보가 많아 확인 질문이 늘어 이득이 없었다(지도에서 97ms → 104ms) → 종전대로. 두 보기 사이의 픽셀 비교로 바뀐 곳만 다시 묻기(설계 26의 확장): 영역 지문 기억이 이미 같은 일을 한다 |
| 택한 것 1: 반 해상도로 찾기 | 화면과 템플릿을 2×2 블록의 평균으로 절반으로 줄여 한 번 묻는다(비용의 4분의 1: 28~37ms → 8~9ms). 거기서 0.7(`HALF_KEEP`) 이상인 곳마다 그 자리의 두 배 주변으로 템플릿+12px(`HALF_REACH` 6)의 창을 원 해상도로 묻는다. 창에서 임계값 이상인 것이 띠 절차(설계 27)의 씨앗이 되고 나머지(띠, EAB 규칙, 쪽조각)는 그대로다. 종전의 첫 질문이 주던 "영역의 목록"을 창들이 대신하는 셈이라, 가정은 하나: 임계값 이상인 자리는 반 해상도에서 근처에 0.7 이상의 봉우리가 있다는 것. 대상은 30만 픽셀 이상(`QUICK_AREA`)의 마스크 없는 템플릿, 그중 노드 관찰자가 지도의 찾기(노드 마커와 금지 항목)에만 켠다 |
| 가정의 측정 (EAB 실제 화면 140장 × 화면 전체 마커 12개 = 1,680질문, 실제 엔진) | 원 해상도의 임계값 이상 봉우리 104개가 모두 반 해상도에서 ±6px 안에 0.7 이상으로 있었다: 노드 아이콘·화살표 최저 0.891(노드 전투·보급 0.904, 화살표 0.891~0.895, 나머지 0.93~0.98). 글자 템플릿은 0.748~0.788. 반 해상도 기준선을 0.7로 두면 여유 0.19. 가장 가까운 픽셀만의 절반(`[::2, ::2]`)으로는 아이콘 최저 0.868 — 평균을 택했다. 반 해상도 후보 수(질문당): 노드 마커 0.7에서 6.5, 0.8에서 0.7; 금지 아이콘 0.6에서 0.21. 지도 한 장에서 노드 선택 0.95 → 0.25~0.32초, 봉우리 같음 |
| 택한 것 2: 대기 겹치기 | 규칙(같은 값이 `poll_seconds`만큼 떨어진 두 보기에)은 그대로. 지금은 첫 보기 판단 → poll 잠 → 두 번째 보기라 두 보기가 "판단 + poll"만큼 떨어진다. 보기를 판단하는 데 쓴 시간을 그 뒤의 대기에 셈하면(남는 것만 잔다) 두 보기가 poll(또는 그 이상)만큼 떨어진다 — EAB의 `sleep(0.5)`가 보기 사이에 있던 것과 같다. 아무것도 보이지 않을 때의 0.2초도 같은 식. 보기 재사용(설계 23)은 그대로 양립: 두 보기의 거리는 "입력 없이 흐른 시간"으로 재고, "마지막 보기 뒤에 잤는가"는 잠으로 따로 본다. 폰에서 판단이 0.5초 넘게 걸리는 읽기마다 최대 0.5초가 준다(추정: 흐름에서 재지 않았다) |
| 연결 | 차원탐사는 그대로, 옆에 **차원탐사v2**(사용자에게 처음 내보낸 이름은 "차원탐사v2(불안정)"이었다): PI 작업 `ExplorationV2`(진입 `ExplorationV2Prepare`), 프리셋 `ScriptExplorationV2`, 파이프라인 `ExplorationV2Prepare → ExplorationV2Launch → ExplorationV2Begin`(`ExplorationSliceV2`). 옵션 10개는 차원탐사의 것(운반 노드 `ExplorationOpt*`)을 그대로 쓰고, 숫자 옵션만 `ExplorationV2Numbers`(호스트가 노드의 `custom_action_param`을 통째로 바꾸므로 v2의 Begin 노드에 닿는 것이 따로 있어야 한다). 호스트의 스크립트 패널은 프리셋에서 자라서 다섯째 행이 저절로 생기고, 옵션 단추는 `SCRIPTS_WITH_OPTIONS`에 이름을 더했다. 옵션은 차원탐사와 따로 저장된다. 환영 메시지에 한 줄 |
| 발견해 고친 것 | `GAME_NODES`(설치된 게임 패키지를 StartApp 노드에 덮어쓰는 목록)에 `ExplorationLaunch`가 빠져 있었다: 구글 패키지가 아닌 게임이 설치된 기기에서 차원탐사의 StartApp은 기본 패키지를 썼다. 사용자의 폰(구글 패키지)은 영향이 없었다. 두 노드를 더했다 |
| 구현 | `maa/native.py`: `half_of`(정수 평균), `QUICK_AREA`·`HALF_KEEP`·`HALF_REACH`, `peaks`·`search`의 `quick`, `_bands(quick)`(씨앗만 다르다), `_quick_places`, `_half_crop`(화면의 반은 한 번, 영역의 자르기도 한 번), `_small_of`(템플릿의 반은 한 번), `halves` 수. `maa/node_perception.py`: `NodePerception(quick=)`, `_quickly()` 컨텍스트(`forbidden`, `candidates`의 노드 마커; 겹치면 이전 값을 복원), 기억의 열쇠에 `quick`. `exploration/flow.py`: `FlowRunner(overlap=)`, `_judged`, 보기의 네 번째 항(잠), `_wait`가 판단 시간을 재고 대기에서 뺀다. `ExplorationRunner(overlap=)`. `maa/action.py`: `ExplorationSliceV2`(빠른 길 + 겹침, 첫 로그 줄; 매처가 없는 기기면 그렇다고 적는다) |
| 검증 | 테스트 먼저: `tests/test_native_matcher.py` `TheQuickWay` 6개(반 해상도 질문 → 세 곳의 창, 전체 질문은 없음; 반 해상도가 묻어 버린 두 봉우리를 띠가 찾음; 0.7 미만은 다시 보지 않음; 마스크·작은 영역은 종전대로; 화면의 반은 한 번; `half_of`), `tests/test_exploration_perception.py` 1개(관찰자: 금지 항목·노드 마커만 quick, 화살표·분류는 종전대로, 답은 NumPy 규칙과 같음), `tests/test_flow_timing.py` `OverlappingTheWait` 5개(확인 보기가 첫 보기에서 poll 뒤, 판단이 poll보다 길면 바로, 빈 화면의 0.2초도 겹침, 재사용 양립, 한 번 보이고 사라진 값은 여전히 흔들림), `tests/test_resources.py` 1개(연결), `tests/test_readme.py` 1개, `tests/maaengine/test_exploration_slice.py` 1개(v2 조각이 quick·overlap으로 같은 결과), `tests/maaengine/test_native_engine.py` `TheQuickWayPlaysTheSame` 2개(실제 프레임워크: 금지 항목 — 지도·전리품·상점·보스 화면과 열 번째마다, 140장 전부는 감사에서; 후보·선택 — 지도 8장 전부; 노드 재생 4가지의 클릭·결과). 감사: EAB 실제 화면 140장 전부에서 화살표·금지 항목 quick = 정확(불일치 0), 지도 8장에서 분류·화살표·금지 항목·후보·선택이 모두 같다. 지도 한 장(Mac): 금지 항목 582 → 165ms, 노드 후보 334 → 175ms, 노드 선택 898 → 305ms, 지도 한 번 방문(분류 2회 + 선택) 1194 → 633ms. 표준 라이브러리 601개(391개 실행) 통과, 실제 엔진 601개 전부 통과(558초) |
| 답이 달라질 수 있는 경우 | 반 해상도로 찾기는 측정으로만 보장된다. (1) 임계값 이상인 자리의 반 해상도 점수가 0.7 미만 — 140장에서 없었다, 아이콘 여유 0.19. (2) 그 자리의 반 해상도 봉우리가 이웃의 봉우리에 묻히고 그 이웃이 원 해상도에서는 임계값 미만 — 띠를 묻는 씨앗이 없어 놓친다; 140장에서 없었다. (3) 금지 아이콘은 EAB 캡처에 한 장도 없어 실제 화면으로 재지 못했다(재생과 합성 화면으로만). 놓치면 노드를 덜 찾는 쪽이다(없는 노드를 누르지는 않는다: 원 해상도의 점수와 색 오차는 그대로 본다). 겹치기에는 그런 경우가 없다: 규칙은 같고 잠만 짧다 |
| 폰에서의 확인과 이름 (사용자: "(불안정) 떼도될거같아 잘되네 다시 빌드해서 릴리즈에도 올리고 커밋도 해주라") | 사용자가 폰에서 v0.2.18 빌드(`95bc8d3b…`, 이름이 "차원탐사v2(불안정)"이던 것)을 돌려 보고 잘 된다고 했다(2026-11-30). 그 말에 따라 이름·설명·환영 메시지·README에서 "(불안정)"과 "실험"을 떼고, 첫 줄을 "다섯 스크립트 모두 실기기에서 테스트했습니다"로 바꾸고, 다시 빌드해 릴리즈 v0.2.18로 올렸다. 코드는 그대로다 — 다시 빌드한 APK 안의 에이전트 파일 가운데 바뀐 것은 `maa/action.py`의 스크립트 이름과 로그 줄뿐이다. 폰에서의 정확한 수치(노드당 판단·대기 시간)는 받지 못했다. 사용자의 폰에는 옛 이름 "차원탐사v2(불안정)"로 만들어진 구성이 하나 남는다(호스트가 구성을 라벨로 찾므로 새 이름으로 다시 만들어진다); 지워도 되는 것이다 |
| 미검증 | 폰에서의 시간(반 해상도의 이득, 겹치기의 이득)과 금지 아이콘이 있는 실제 지도. 이 에뮬레이터에서는 호스트의 OpenCV가 죽어 앱 안에서 돌려 보지 못한다. 앱의 로그 `노드 N 처리: T초 — 화면 읽기 R회(판단 Y초 …) · 대기 Z초`가 차원탐사와 차원탐사v2에서 어떻게 다른지를 보여준다 |

## 30. 비밀상점: 잔액 자동 인식을 끄고 한도를 직접 정하기 (v0.2.19)

사용자: "그것도 하고 비상런에서 다이아랑 골드 인식 잘못해서 멈추는 오류가 있더라고 옵션에 수동입력란을 추가하고 자동인식 체크하도록 만들어줘" → "다하면 곧바로 메인 pr하고 릴리즈에 올려도 놔줘 비상런때문에 빨리 패치할필요가 있어서"

| | 내용 |
|---|---|
| 무엇이 있었나 | v0.2.2부터 하늘석·골드 한도는 사용자가 정하지 않고 비밀상점 화면 위쪽의 두 숫자를 OCR로 읽는다(설계 19). 사용자의 기기에서 두 숫자가 틀리게 읽혀 실행이 멈췄다. 어떤 화면에서 어떻게 틀렸는지는 받지 못했다(사용자에게 로그를 요구하지 않는다). 그래서 읽는 쪽을 짐작으로 고치는 대신, 읽지 않고도 돌 수 있는 길을 옵션으로 두었다. 원본 EAB도 하늘석은 "사용 하늘석: 300개"처럼 직접 정한다(골드 한도는 원본에 없다) |
| 옵션 | (1) 스위치 **잔액 자동 인식**(켜짐이 기본 — 지금까지의 동작 그대로). 끄면 화면의 잔액을 읽지 않는다. (2) 숫자 상자 **사용 하늘석**·**사용 골드**(기본 300과 10,000,000, 0 이상의 정수) — 갱신 횟수와 같은 입력 옵션 `ShopNumbers`에 넣었다: 호스트가 노드의 `custom_action_param`을 통째로 바꾸므로 입력 옵션을 하나 더 두면 뒤의 것이 앞의 것을 지운다. 자동 인식이 켜져 있으면 두 값은 쓰이지 않고, 꺼져 있으면 이번 실행의 한도다(0이면 그 재화를 쓰지 않는다 — 하늘석 0은 유료 갱신 없음, 원본의 "자연 갱신만"과 같다). 하나만 적혀 있으면 나머지 하나는 전처럼 화면에서 읽는다(러너의 규칙 그대로, 바꾸지 않았다) |
| 연결 | 운반 노드 `SecretShopOptAutoBalance`(`attach: {auto_balance: true}` — 켜진 것이 기본이므로 다른 운반 노드와 달리 출하 값이 켜짐). 스위치의 예·아니요 두 경우가 모두 그 값을 덮어쓴다. `ShopSettings.auto_balance: bool = True`(저널의 settings에 남는다). `load_settings`: 스위치가 꺼져 있으면 두 상자의 값을 정수로(숫자든 상자의 문자열이든) 넘기고, 아니면 빼고 전처럼 화면에서 읽는다. 꺼져 있는데 아무것도 적혀 있지 않으면(옵션을 보내지 않는 호스트) 전처럼 읽는다. 읽지 못했을 때의 오류 문구에 이 길을 적었고, 직접 정한 한도로 돌 때 로그에 그렇게 적는다 |
| 검증 | 테스트 먼저: `tests/test_settings.py` 1개(기본 켜짐, bool만), `tests/test_load_settings.py` 3개(꺼짐과 숫자·문자열, 꺼짐과 빈 상자 → 화면, 못 쓴 값은 시작 전에 거절), `tests/test_resources.py`(상자 셋이 한 객체로, 스위치의 두 경우, 출하 값, 환영 메시지의 길 안내), `tests/test_readme.py` 1개, `tests/maaengine/test_action.py` 1개(실제 엔진: 꺼짐과 두 값을 보내고 읽을 수 없는 머리글로 두 품목을 사고 끝남, 골드 100,000이면 `GOLD_LIMIT`, 켜짐이면 전처럼 `ERR_RECOGNITION`). 하네스 `host_patches`가 스위치의 경우를 항상 보내게 했다(호스트가 그렇게 한다 — 처음엔 꺼짐일 때만 보내게 두었다가, 앞선 실행의 덮어쓰기가 자원에 남아 틀렸다). 표준 라이브러리 607개(393개 실행) 통과, 실제 엔진 607개 전부 통과(551초) |
| 미검증 | 사용자의 기기에서 왜 틀리게 읽혔는가. 자동 인식의 규칙은 바꾸지 않았다. 에뮬레이터의 옵션 창에 상자 셋과 켜진 스위치가 보인다(TEST_REPORT) |

## 31. 차원탐사v2: 같은 화면을 다시 읽을 때 이벤트 마커를 나중에 보기 (v0.2.20)

사용자: "v2에서 이제야 속도가 괜찮아졌는데 조금만 더 빨라지면 완전 매끄럽다고 느낄거같은데 좋은 방법 있을까? v2에서 폰에서 잘돌아가는거 확인했어." → "그것도 하고 …" (같은 날, 비밀상점 패치(설계 30)와 함께)

| | 내용 |
|---|---|
| 재기 | v2에서 노드 선택은 0.3초, 대기는 판단과 겹친다. 남는 것은 화면 한 번 읽기(분류)다. 전투 준비·노드 상세·지도·전투 화면은 EAB의 조건 순서에서 뒤쪽이라, 읽을 때마다 그 앞의 조건을 전부 부정해야 한다: 전투 134질문, 전투 준비 123, 지도 143. 분류를 if 사슬에서 표로 펴 보니 가장 큰 덩어리가 이벤트 마커(`known_event_candidates`: 이벤트마다 상태 마커와 선택지 마커)라는 것이 보였다 — 이벤트 결과 화면은 34질문에서 끝나고 전투 준비는 123질문이니, 그 사이의 89질문(72 %)이 이벤트 마커다. 조건의 순서는 EAB의 규칙이라 바꾸지 않는다 |
| 버린 것 | (1) 대화 확인 두 번(마스크 매칭)의 반 해상도: 마스크가 픽셀의 43 %만 남기는 가는 무늬라 2×2 블록으로 줄이면 온전히 남는 블록이 없다(0 %). 마스크 없이 줄이면 한글 클라이언트의 글자에서 놓친다(마스크는 그것을 위해 있고, 글자 템플릿의 반 해상도 점수는 0.75까지 떨어졌다: 설계 29). 한글 대화 화면 캡처가 없어 재지도 못한다. (2) 질문을 한 번에 게시: 에이전트 쪽 라이브러리에 비동기 `MaaTaskerPostRecognition`이 있지만 질문마다 왕복이 남아 기껏해야 2배 미만이고 구현이 복잡하다(질문 순서 예측, 결과 대기). (3) 같은 영역의 질문 합치기: 매칭 시간은 그대로고 왕복만 하나 줄어든다. (4) 프레임 전체가 같을 때의 빠른 길: 멈춰 있지 않은 화면에서는 거의 없다 |
| 택한 것: 힌트 | 관찰자가 전번에 알아낸 화면의 종류를 기억한다(v2만, `NodePerception(hint=True)`). 그 종류가 EAB가 이벤트 마커 **뒤에** 찾는 것들(전투 준비, 노드 상세와 그 상태들, 지도, 전투)이면 이벤트 마커를 맨 마지막으로 미룬다. 같은 화면을 다시 읽거나 그 계열의 다른 화면으로 바뀐 첫 읽기에서 마커 수십 개를 묻지 않는다. 그 앞의 조건(팝업·구매 확인·패배·정산·진입·미보상·랭크 보상·모집 보상·경고·대화 확인·레벨업·랭크 결과·전리품·승리·상점·휴식·보급·랭크 메뉴·스토리·이벤트 결과)과 뒤의 조건들(전투 준비, 노드 상세, "알 수 없는 상세 패널은 None", 지도, 전투)의 순서는 그대로다 |
| 답이 달라질 수 있는 경우 | 화면이 알려진 이벤트이면서 동시에 그 계열 화면일 때: EAB는 이벤트(또는 알 수 없는 이벤트 결과)라고 하고, v2는 전번 종류가 그 계열이었을 때 그 계열이라고 한다. 전번 종류가 그 계열이 아니면(팝업, 승리, 휴식 메뉴 등) EAB와 같다. 안전장치들은 그대로 앞에 있다: 부분적으로 보이는 모달(None), 랭크 결과의 닫기 화살표(None), "행동 프레임이 보이는 알 수 없는 상세 패널에서는 노드를 고르지 않는다"(None) |
| 구현 | `NodePerception.CONDITIONS`: EAB의 조건 가지수 그대로 표로(각 조건은 화면 이름 또는 `MISS`; 승리·랭크 완료와 이벤트·알 수 없는 이벤트 결과는 EAB처럼 한 조건 안에서 갈린다 — 두 엔트리로 쪼개면 같은 조회를 두 번 부르게 된다). `classify`는 표를 차례로 돌며 답을 `_hint`에 남긴다. `_after_events()`(이벤트 마커 뒤의 종류들), `_events_last()`. `ExplorationSliceV2`가 `hint=True`로 만들고 첫 로그 줄에 적는다 |
| 검증 | 테스트 먼저: `tests/test_exploration_perception.py` `ClassifyingByTable` 5개 — 녹화 화면 전부(28자료 46프레임)에서 표가 if 사슬(EAB의 것을 테스트에 그대로 옮긴 것)과 같은 답·같은 조회 순서; 힌트로 다시 읽은 화면이 같은 이름이고 이벤트 마커를 묻지 않음; 그 계열의 다른 화면으로 바뀐 첫 읽기도 마커를 묻지 않음; 하나의 관찰자가 차례로 읽은 답 = 새 관찰자의 답; 달라질 수 있는 한 곳. `tests/maaengine/test_native_engine.py` `TheHintReadsTheSame` 2개 — 실제 프레임워크로 하나의 관찰자가 EAB 실제 화면 140장을 차례로 읽은 답 = 새 관찰자의, 노드 재생 4가지(quick + hint)의 클릭·결과 같음. 측정(Mac, 실제 엔진, 한 관찰자가 같은 화면을 8번 읽는데 가운데 240×240이 매 번 바뀌는 동작하는 화면의 모형): 전투 170 → **118ms**, 전투 준비 171 → **119ms**, 지도 233 → **182ms**; 완전히 멈춰 있으면 8 → 5ms. 표준 라이브러리 614개(393개 실행) 통과, 실제 엔진 614개 전부 통과(698초) |
| 남은 것 | 전투 화면의 118ms 중 74ms가 대화 확인 두 번(마스크), 지도의 182ms 중 65ms가 화살표 두 번(화면 전체). 이 에이전트 구조(질문마다 호스트와 두 번 왕복)로는 싸게 묻는 길을 찾지 못했다 |
| 미검증 | 폰에서 얼마나 줄어나는가: 질문 하나의 왕복 비용을 모르고, 왕복이 비쌀수록 이득은 크다. 동작하는 실제 화면에서 어느 정도의 질문이 기억에 걸리는지도 그 기기의 일이다 |

## 32. 차원탐사 하나, 실행은 옵션 창부터, 그리고 어디서 누르는지 (v0.2.21)

사용자: "차원탐사 속도 개선 패치가 잘 먹어서 차원탐사 그냥 버전 스크립트를 제거하고 v2를 해놓대. 시작 누를경우 옵션창이 먼저 열리게 해주겠어? 그리고 경고문구로 옵션 선택 영웅이 없을경우 시작이 안된다랑 탐사시작버튼 앞에서 눌러야된다고도 적어야될거같아. 사람들이 이거햇갈려서"

| | 내용 |
|---|---|
| 스크립트 하나 | 차원탐사v2로 시험한 세 가지 — 반 해상도로 찾기(설계 29), 대기 겹치기(29), 분류의 힌트(31) — 가 차원탐사의 것이다. `ExplorationSlice`이 관찰자를 `quick=True, hint=True`로, 러너를 `overlap=True`로 만든다. `ExplorationSliceV2`와 그 등록, 파이프라인의 `ExplorationV2*` 세 노드, PI 작업 `ExplorationV2`, 프리셋 `ScriptExplorationV2`, 숫자 옵션 `ExplorationV2Numbers`를 지웠다. 이름은 "차원탐사", PI 작업 `Exploration`과 프리셋 `ScriptExploration`도 그대로라 전부터 쓰던 구성이 그대로 쓰이고 빨라진다. 폰에 남은 "차원탐사v2" 구성은 가리키는 템플릿이 없어진 것이니 지워도 된다 |
| 실행하면 옵션 창이 먼저 | `EabScriptLauncher.kt`의 `SCRIPTS_OPTIONS_FIRST = setOf("ScriptExploration")`. 그 행의 **실행**은 구성을 만들거나 고르고(전과 같은 절차) 옵션 창을 연다 — 옵션 단추가 하던 일 — 그리고 거기서 **여기서부터 실행**을 눌러야 시작한다. 그 행에는 옵션 단추가 따로 없다(같은 일을 두 번 두지 않는다). 다른 스크립트는 전과 같다. 사용자가 이것을 원한 이유는 영웅 옵션을 정하지 않은 채 시작하는 일을 막기 위해서다 |
| 경고 문구 | 늘 보이는 곳부터. (1) 스크립트 패널의 행 이름 아래(`SCRIPT_NOTES`): "'탐사 시작' 버튼이 보이는 화면에서 실행하세요. 실행을 누르면 옵션 창이 먼저 열립니다." — 옵션 창의 작업 설명은 접혀 있어 사람들이 못 본다. (2) 영웅 옵션 넷의 설명(칩 아래 보인다): "고른 영웅이 게임의 모집 목록에 없으면 탐사를 시작하지 못하고 실패로 끝납니다." (3) 작업·프리셋 설명, 환영 메시지 4·5번, README의 표와 줄: 세 가지를 다 — '탐사 시작' 버튼이 보이는 화면에서, 실행을 누르면 옵션 창이 먼저, 고른 영웅이 모집 목록에 있어야. 사용자의 "옵션 선택 영웅이 없을 경우"는 목록에 없는 경우로 적었다: '코스트 초과 시 대체 영웅 자동 영입'이 켜져 있으면(기본) 다른 영웅으로 대신하고, 꺼져 있으면 실패로 끝난다(그 옵션의 설명 그대로) |
| 검증 | 테스트 먼저: `tests/test_resources.py`(v2의 작업·프리셋·옵션·노드·등록이 어디에도 없음, Begin 노드는 `ExplorationSlice`, 경고 문구가 작업 설명·영웅 옵션 넷·환영 메시지에, 프리셋 넷), `tests/test_readme.py`(표 네 행, 차원탐사 행에 "옵션 창이 먼저", 모집 목록 줄), `tests/test_host_patches.py`(런처: `SCRIPTS_OPTIONS_FIRST`, 행 주석, 옵션 단추 없음, 실행이 옵션을 여는 가지), `tests/maaengine/test_exploration_slice.py`(조각이 quick·hint·overlap로 같은 결과, `ExplorationSliceV2` 없음). 표준 라이브러리 615개(394개 실행) 통과, 실제 엔진 615개 전부 통과(771초) |
| 미검증 | 새로 생긴 것은 없다. 쓰이는 방식(반 해상도·대기 겹치기·힌트)은 v0.2.18~v0.2.20에서 사용자 폰으로 확인된 것이다 |

## 33. 펭귄런: 구매 뒤 닫기 터치가 묻혀 멈추던 것 — 속도는 그대로, 안 닫히면 다시 누르기 (v0.2.22)

사용자: "펭귄런 관련해서 멈추더라고 보니까 구매후에 터치한번하는거에서 반응속도에 따라 멈추는듯" → 첫 형태(EAB의 1.1초 대기를 되돌림)를 올리려던 참에 "그렇다고 펭귄런 속도를 느려지게 하면 어떻게해.. 속도는 유지됬어야지 이것도 … 속도는 절대 건들지않고 멈출수있는거 방지를 해야지"

| | 내용 |
|---|---|
| 있었던 일 | 최종 구매 뒤 완료 팝업의 닫기 화살표를 한 번 누르고 다음 회차로 넘어간다. 그 누름이 게임에 걸리지 않으면 팝업이 남아 알을 가리고, 다음 회차는 1.6초 동안 알을 찾다 실패하고 회차 재시도 3번(0.7초 간격) 뒤 "3회 재시도 후에도 진행하지 못해 중지"(`ERR_RECOGNITION`)로 끝난다. 화면은 받지 못했다(사용자에게 로그를 요구하지 않는다). 코드에서 세 가지 가능성을 봤다. (1) 누름이 너무 이르다: v0.2.9가 고정 대기를 없애면서 닫기 화살표도 최종 구매 0.3초 뒤부터 0.1초 간격으로 보고, 두 번 연속 제자리이면 바로 누른다(0.4~0.6초). EAB는 0.8초 더 자고(탭 안의 0.3초와 합해 1.1초) 스크린샷을 떠서 누른다. 완료 팝업은 떠오르는 동안 화살표가 보여도 입력을 받지 않는 경우가 있고, 그러면 빠른 누름은 묻힌다 — "반응 속도에 따라"라는 관찰과 맞다. (2) 누름이 가끔 전달되지 않는다. (3) 팝업이 움직이는 중이라 위치가 틀리다 — 두 번 연속 같은 자리 규칙이 막는다. 어느 것이든 열매는 같다: 팝업이 남는데 아무도 다시 닫지 않는다 |
| 첫 형태 (버림): EAB의 대기를 되돌림 | `result_settle = 1.1`로 최종 구매 뒤 그 시간 전에는 닫기를 누르지 않게 했다. 누름이 묻히는 일은 줄겠지만 회차마다 0.7초가 더 걸린다 — 사용자가 거절했다: 속도는 건드리지 않고 멈출 수 있는 것만 막아야 한다 |
| 두 번째 형태 (버림): 1초 뒤 다시 누르기 | 목록을 기다리는 보기에서 화살표가 1.0초 넘게 제자리에 보이면 바로 다시 누르게 했다가, 반응이 1.5초 늦은 기기의 재생(가짜 세계의 `lag = 1.5`)에서 닫히는 중인 팝업을 다시 눌러 닫힘이 밀리고 세 번 누른 뒤 멈추는 것을 보고 버렸다. 느린 기기에서 두 번 누르지 않으려면 모든 탭에 주는 시간, 곧 목록의 평소 대기가 다 지나야 한다 |
| 고친 것 | 닫기 화살표는 전처럼 두 번 연속 제자리이면 바로 누른다. 누른 뒤 목록을 기다리는 같은 보기에서(추가 캡처 없음) 화살표도 함께 본다 — 알이 없을 때만 `find_close` 한 질문. 목록의 평소 대기(`list_wait` 1.6초)가 다 지났는데 마지막 두 보기에서 화살표가 제자리에 있으면 누름이 묻힌 것 → 그 캡처의 화살표를 다시 누른다. `close_attempts = 3`까지(첫 누름 포함; EAB가 회차을 3번 재시도하는 수). 3번 다 안 닫히면 `ERR_RECOGNITION`("구매 완료 팝업이 닫히지 않아 중지합니다…"). 화살표가 없으면(늦게 닫혔다, 목록에 알이 없는 다른 까닭) 전처럼 회차 실패 → 회차 재시도. 마지막 회차의 닫기가 묻히면 전처럼 팝업이 하나 남는다(실행이 끝난 뒤라 다음 단계가 없다) |
| 속도 | 평소 회차는 v0.2.21과 같다: 실제 엔진 재생에서 질문 12·19개, 클릭 같음(닫기 뒤 첫 보기에 목록이 돌아와 화살표 질문이 없다). 목록이 0.3초 안에 돌아오지 않을 때만 보기마다 작은 질문 하나. 더해진 대기는 없다. 누름이 묻힌 회차만 1.9초(탭의 0.3초 + 목록의 1.6초) 뒤에 다시 누른다 — 전에는 거기서 멈췄다 |
| 왜 안전한가 | 다시 누르는 것은 닫기 화살표뿐이다: 산 뒤를 확인하는 누름이 아니라 팝업을 닫는 누름이고, 눌러서 소모되는 것은 없다. 다시 누르는 순간은 첫 누름 뒤 목록의 평소 대기가 다 지나고(모든 탭에 주는 시간) 화살표가 마지막 두 보기에서 제자리에 보인 뒤다 — 그 시간 안에 닫히는 팝업은 전부터 가정하고 있었다(알을 그만큼 기다린다). 최종 구매·최대 버튼은 건드리지 않았다. 저널은 그대로다(최종 탭 전에 `purchase`, 결과를 읽으면 `confirmed`) |
| 검증 | 테스트 먼저(`tests/test_penguin_runner.py`, 가짜 세계에 `result_ready`·`closes_in`): 닫기는 전처럼 0.4초(두 보기)에 누름; 첫 누름을 게임이 0.9초 동안 받지 않으면 목록의 대기가 지난 뒤(1.9초) 다시 눌러 끝까지 감(누름 = 회차 + 다시 누른 수, 같은 것을 두 번 사지 않음, 닫힌 팝업을 누르지 않음, 로그 줄); 천천히 닫히는 팝업(0.9초)과 반응이 1.5초 늦은 기기는 다시 누르지 않음; 절대 안 닫히면 3번 누르고 산 것을 세고 중지(저널 `confirmed`); 첫 알이 안 보이는 시작은 팝업을 닫을 일이 아님; 팝업은 닫혔는데 알이 제 까닭에 없으면 전처럼 회차 실패·재시도. 실제 엔진(`tests/maaengine/test_penguin.py` 2개, 하네스의 `close_ignored`): 첫 닫기를 무시하는 게임에서 둘 다 사고 `TARGET_REACHED`(`[목록, 최종, 닫기, 닫기, 목록, 최종, 닫기]`), 절대 안 닫히면 `[목록, 최종, 닫기×3]`에 `ERR_RECOGNITION`. 표준 라이브러리 622개(399개 실행) 통과, 실제 엔진 622개 전부 통과(791초) |
| 구현 중 고친 것 | 마지막 중지에서 구매를 한 번 더 세었다(회차가 끝날 때 이미 센다) → 뺐다. 화살표를 못 찾은 쪽을 계속 돌게 두었다 → 무한 반복이 될 수 있어 바로 회차 실패로 돌아간다. 테스트의 기대치 실수 셋(시작 화면에서 이미 알이 없는 세계, 마지막 회차의 닫기는 다시 누를 다음 단계가 없다, 세계가 닫기의 반응 지연을 따르지 않았다) |
| 미검증 | 사용자의 폰에서 게임이 어떤 이유로 누름을 받지 않았는지(화면 없음). 고침은 그 이유가 무엇이든(너무 이른 누름, 전달되지 않은 누름) 멈추지 않게 한다. 같은 종류의 위험이 최대 버튼 누름에도 이론상 있다(받지 않으면 전처럼 회차 재시도 뒤 중지); 보고되지 않아 두었다 |

## 34. 차원탐사: 묻힌 터치·클릭 직전 판독 보류로 멈추던 것 — 속도는 그대로 (v0.2.23)

사용자: "차원탐사도 혹시 멈출수 있는 경우를 찾아봐" → "차탐도 속도 느려지면안돼 속도는 절대 건들지않고 멈출수있는거 방지를 해야지"

| | 내용 |
|---|---|
| 감사 결과 1: 묻힌 터치 | 차원탐사의 탭 약 35곳을 모두 점검했다. 팝업 닫기 11곳(`_dismiss_popup`), 보급 전리품 획득(`supply`), 영웅 모집의 속성 필터(3회)·영입 확정(`confirm_recruitment`, 2회)·뒤로가기(6회)는 EAB가 이미 재시도한다. 그 밖의 단일 탭 28곳(`_guarded_tap` 경로 전반, 탐사 입장, 노드 선택·진입, 랭크업 영웅 행, 전리품 카드·수령, 보급 경고 취소·떠나기·미획득 확인, 상점 상품 열기, 이벤트 소모 슬롯·경고 취소·선택지·영웅 행·설명창·결과 넘기기·영웅 보상 건너뛰기 확인, 영웅 모집의 시작·해금 팝업·서약서·직업 영입권·필터 닫기·초상화 선택, 첫 전투 자동 전투 켜기)은 한 번 누름이 묻히면 다음 대기가 30~90초 시간 초과로 멈춘다 |
| 감사 결과 2: 클릭 직전 `RecognitionPending` | `_wait` 안에서는 `RecognitionPending`을 잡아 다시 본다. 그러나 `_wait` 밖의 클릭 직전 확인 4곳(`select_node`의 `choose`, `rankup`의 `rank_target`, `loot`의 `choice`/`confirmed`, `purchase_future_investment`의 `shop_investment_offer`)에서는 잡지 않아 단 한 프레임의 판독 보류로 `ERR_AGENT(내부 오류)`가 날 수 있었다 |
| 고친 것 1: 묻힌 터치 재입력 | `ExplorationTimings.retap_after = 3.0`, `retaps = 2`(EAB가 팝업 닫기와 모집 확정에 쓰는 3초·2회 재시도와 같음). `FlowRunner._tap(..., again=None)`·`_point(..., again=None)`은 옵트인된 탭의 `(상자, 시각, 횟수, again, 연속확인, 설정)`을 기억한다. `_wait`와 영웅 모집의 자체 대기 루프(`wait_hero_portrait`, `wait_recruit_action`)는 `_watch_untaken`을 호출한다. **탭 뒤 3.0초가 지나기 전에는 `again(screen)`을 호출조차 하지 않는다.** 3.0초 뒤에도 다음 화면이 안 나오고 `again(screen)`이 두 번 연속 참이면 같은 자리를 다시 누르고(최대 2번 더, 총 3번) 마감 시각을 갱신한다; 3번 다 안 바뀌면 경고 후 감시를 끄고 시간 초과로 끝낸다. 새 `_tap`, `_swipe`, 대기 완료·시간 초과는 감시를 지운다. 첫 전투 자동 전투(`battle()`)는 `auto_controls`가 보이지 않고 진행이 없을 때만 3초 간격으로 최대 3번까지 누르고, `auto_controls`가 한 번이라도 보이면 다시 누르지 않는다 |
| 고친 것 2: 클릭 직전 판독 보류 | 위 4곳에서 첫 확인 프레임이 맞으면 추가 작업 없이 바로 누른다. `RecognitionPending`이 떴을 때만 `_wait` 재확인(최대 `recognition_attempts` 3회)하고, 계속 보류이면 `ERR_AGENT` 대신 `RecognitionTimeout`(`ERR_RECOGNITION`)으로 0회 입력 안전 종료한다. 화면이 실제로 바뀐 경우의 기존 예외는 그대로 둔다 |
| 속도 | 정상 전환(3초 미만)에서는 `again(screen)` 호출 0회, 추가 대기 0초, 추가 캡처 0회. 실제 엔진 EAB 화면 재생에서 정상 실행의 탭·캡처 수·대기 합이 v0.2.22와 완전히 같다 |
| 왜 안전한가 | 파편을 소비하는 상점 미래 투자 구매 확정(`open_purchase` 뒤), 랭크업 확정 버튼, 전리품 소모 확정 버튼, 이벤트 영웅 실행·승인 확인은 옵트인하지 않는다. 팝업 닫기(`_guarded_tap(..., followups=...)`)와 보급 전리품·모집 영입 확정도 EAB 자체 재시도에 맡기고 옵트인하지 않는다. `again(screen)` 안의 예외는 `StopRequested` 외 모두 `False`로 처리해 오입력을 막는다 |
| 검증 | 테스트 먼저: `tests/test_untaken_taps.py` 22개(3초 뒤 2회 연속 확인 후 재입력, 정상 전환 1.4초 동안 `again` 호출 0회, 1회만 보이면 재입력 0, 최대 3번 뒤 시간 초과, 미옵트인, `again` 예외, 중지 요청, 스와이프 초기화, `_guarded_tap` 전투 시작/팝업 닫기, 전투 자동 3개, 영웅 모집 3개, 클릭 직전 `RecognitionPending` 5개), `tests/test_node_flow.py` 1개 갱신, `tests/maaengine/test_exploration_run.py` `UntakenTapReplays` 5개(실제 EAB 화면에서 상점 나가기·이벤트 결과 넘기기·전투 시작/계속 탐사 묻힘 복구, 미래 투자 확정 탭 묻힘 시 재입력 0·`uncertain`, 정상 재생 시 캡처·대기 0차이). 표준 라이브러리 649개(421개 실행) 통과, 실제 엔진 649개 전부 통과(713초) |
| 구현 중 고친 것 | `FlowRunner._wait`에서 `_capture_image()`를 `try` 밖으로 옮겼다가 `test_flow_timing`의 판독 보류 테스트가 실패해 `try` 안으로 되돌렸다. `event_hero_menu`의 실행 버튼(`selection[1]`)은 EAB의 미인식 결과 비재시도 원칙에 맞춰 제외 목록에 넣었다. `UntakenTapReplays` 작성 중 기존 `Replay._guard`가 `ReplayOver()`를 `raise`하지 않고 반환하던 것을 발견해 `live_replay`에서는 정확히 `raise`하게 했다 |
| 미검증 | 실기기에서의 실제 묻힘 빈도와 3초 간격의 체감(데스크톱 실제 엔진 재생과 가짜 시계로만 검증). 에뮬레이터에서는 호스트 OpenCV 문제로 차원탐사를 돌릴 수 없다(설계 27) |
