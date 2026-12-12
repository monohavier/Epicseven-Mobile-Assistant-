# v0.3.10 구현 계획 — 에픽코치 탭 제거 · 상류 EAB v1.7.9·v1.8.x 반영 · 장비 옵티마이저 (2026-12-13)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

사용자(2026-12-13): "에픽코치 탭을 일단 없애고 EAB에 새로 업데이트된 스크립트가 있을꺼야 해당스크립트를 조사하고 추가하고 장비 옵티마이저 기능을 그냥 넣으려고해. 옵티마이저도 깃허브 한번 찾아봐. 그렇게 두가지 상세하게 하려고해"

설계: `docs/superpowers/specs/2026-12-13-eab-v18-event-gear-optimizer-design.md`. 이 문서는 구현이 끝난 뒤 실제로 한 일과 그것을 확인한 방법으로 적었다(모든 단계 완료).

**Goal:** (1) 에픽코치 탭을 "일단" 뺀다. (2) 상류 EAB가 v1.7.8(이 포트가 감사한 버전)에서 v1.8.6까지 바꾼 것 가운데 포트에 들어올 것을 넣는다 — v1.7.9의 전투 준비 화면 수정과 v1.8.0~v1.8.3의 이벤트 탭 "아르티나 키우기". (3) 장비 옵티마이저를 넣는다: 깃허브의 옵티마이저를 조사하고, 코드는 가져오지 않고 자체 코틀린 엔진과 Fribbels 저장 파일 꼴로 만든다.

**Architecture:** 이벤트는 다른 스크립트와 같은 꼴이다 — 순수 파이썬의 설정·정책·러너(`agent/eabmobile/event/`), NumPy 화면 판별(`maa/event_perception.py`), 조각 `EventSlice`(`maa/action.py`), PI 작업 `Event`·프리셋 `ScriptEvent`·옵션 넷. 장비 옵티마이저는 호스트 앱 안의 순수 코틀린 패키지 `host-overlay/.../gearopt/`(모델·계산·점수·탐색·파일·뷰 모델·화면)이고, 호스트와 만나는 곳은 패치 `0008` 두 파일(탭과 페이지, Koin 정의 두 줄)이다.

**Tech Stack:** Python 3.13(에이전트), NumPy, unittest, MaaFramework v5.16.1 실제 엔진(데스크톱), Kotlin 2.3.21·Jetpack Compose Material3 1.4.0·kotlinx-serialization 1.11.0·Koin 4.2.1·JUnit 4·MockK·kotlinx-coroutines-test, Android 에뮬레이터(API 34).

## Global Constraints

- 게임 클라이언트·메모리·패킷을 건드리지 않는다. 장비 탭은 게임에 터치하지 않고 어디로도 보내지 않는다. 패킷 캡처 가져오기는 하지 않는다.
- 다른 저장소의 코드는 읽기만 한다(project policy). 상류 EAB는 파일과 데이터를 읽고 코드를 실행하지 않는다. 내려받은 것은 빈 디렉터리에 두고 읽는 파이썬은 `-I`로 돌린다.
- 자동화 스크립트의 인식·대기·속도를 바꾸지 않는다(사용자: "속도는 절대 건드리지 않고"). 이벤트의 대기도 EAB 값 그대로다. 오늘 바꾼 자동화 쪽은 EAB v1.7.9의 전투 준비 화면 마커뿐이다.
- 옵션은 원본 EAB와 같게. 사용자에게 기기 로그를 요구하지 않는다. 사용자에게 되묻지 않고 진행한다.
- 호스트 체크아웃(`~/.cache/eab-mobile/MaaFwApp`, 고정 `1736e50…`)은 빌드와 JVM 시험 뒤에 언제나 깨끗하고 detached여야 한다.
- 화면은 호스트의 `MaaButton`/`MaaOutlinedButton`을 쓴다(호스트 시험 `ButtonPrimitiveBoundaryTest`).
- 서명 키(`~/.cache/eab-mobile/keystore/`)와 남의 저작물은 저장소에 넣지 않는다. 커밋·푸시는 사용자가 요청할 때만 한다.

---

### Task 1: 에픽코치 탭 제거 (설계 §1)

**Files:**
- Delete: `host-overlay/patches/0005-eab-epiccoach.patch` (되살리기: `git checkout 77679d8 -- host-overlay/patches/0005-eab-epiccoach.patch`)
- Modify (tests): `tests/test_host_patches.py` (`EpicCoachPatch` → `EpicCoachTabTakenOff`: 패치 묶음에 0005가 없다, 적용된 `AppRoot.kt`에 탭 항목·페이지가 없다, `SessionViewModel.start()`에 에픽코치 중지가 없다, `ViewModelModule`에 도우미 정의가 없다, 패치 번호 0005는 비어 있다)
- 그대로: `host-overlay/.../epiccoach/` 14파일과 단위 시험, 패치 `0006`·`0007`, 빌드 스크립트의 `restore_host` 목록

- [x] **Step 1:** 패치 묶음에서 0005를 뺀다. 패치 0006·0007이 0005가 손대지 않은 파일만 바꾸는지 확인하고 0005 없이 차례로 적용해 본다.
- [x] **Step 2:** 시험을 0005가 없다는 사실로 바꾼다.
- [x] **Step 3:** 확인. `tests.test_host_patches` 통과. JVM 전체에서 에픽코치 시험 236개가 패치 없이도 돈다(코드는 오버레이에 그대로).
- [x] **Step 4 (뒤에 정정):** 설계 §1.2의 "릴리스 빌드에서는 R8이 참조되지 않는 클래스를 지운다"는 절반만 맞았다. 릴리스 APK의 dex를 읽으니 화면·컨트롤러·저장소·API 클라이언트는 지워졌지만 `@Serializable` 자료 클래스 16개(직렬화기·Companion 포함 48개 항목)는 남아 있다 — 호스트 `proguard-rules.pro`의 `-keep,includedescriptorclasses class com.aliothmoon.maafw.**$$serializer { *; }` 때문이다. 문자열 자원 `nav_epiccoach`("에픽코치")도 오버레이의 `eab_epiccoach_strings.xml`이 빌드에 복사되는 동안 자원 표에 남는다. 탭도 페이지도 없고 이 클래스들은 만들어지지 않는다.

### Task 2: 전투 준비 화면을 글자 없는 마커 둘로 알아본다 (설계 §2, EAB v1.7.9·이슈 33)

**Files:**
- Modify: `tools/convert_exploration.py` (픽셀이 같은 PNG는 다시 쓰지 않는다; 지우는 것은 EAB에 더 없는 항목), `resource-project/agent/eabmobile/maa/node_perception.py` (`setup_manage_symbol`·`setup_cp_symbol` 둘이 보일 때만 전투 준비)
- Modify (data): `exploration/data/node_layout.json`(EAB 것과 바이트 동일), `maa/data/exploration_templates.npz`(349 → 350 배열), `resource/image/exploration/`(308 → 309 PNG)
- Add: `tests/maaengine/fixtures/exploration/english_battle_setup_issue33_20261210.npz` (EAB의 테스트 자료 한 장)
- Modify (tests): `tests/test_exploration_data.py`, `tests/test_exploration_templates.py`, `tests/test_exploration_perception.py`

- [x] **Step 1:** 재현. 이슈 33 화면을 포트의 관찰자에 보이면 `classify`가 `None`(마커 `setup_symbol` 점수 < 0.90).
- [x] **Step 2:** EAB v1.8.6(`f611afa5c036`)에서 템플릿을 다시 만들고 판별식을 바꾼다.
- [x] **Step 3:** 확인. 견본 23장의 분류는 전과 같고 이슈 33 화면은 `battle_setup`(시작 버튼 글자를 지워도 그렇다). 관리 아이콘이나 CP 아이콘을 지운 화면은 전투 준비가 아니다. `tools/check_exploration_templates_against_opencv.py`: 309개 항목의 BGR 값 12,102,969개가 EAB 로더(OpenCV 4.8.1)와 동일.

### Task 3: 이벤트 — 설정·정책·자료 (설계 §3.1~3.2)

**Files:**
- Create: `resource-project/agent/eabmobile/event/__init__.py`, `settings.py` (`EventSettings` 여섯 옵션과 `from_param`), `policy.py` (`EventPolicy.decide`: 가방 확인 시계, 피버·업그레이드·도전의 보류), `perception.py` (`Observation`·`ScreenState`·`Action`·`EventPerception`), `layout.py` (`event_layout`·`event_config`)
- Create: `resource-project/agent/eabmobile/event/data/event_layout.json`, `event_config.json` (EAB의 `screen_layout.json`·`event_config.json`과 바이트 동일)
- Create: `tools/convert_event.py` (EAB 템플릿 11개 → `maa/data/event_templates.npz` 12배열: 마커 11개의 `_bgr`와 `sell_all_button_mask`)
- Create (tests): `tests/test_event_settings.py`(7), `tests/test_event_policy.py`(15), `tests/test_event_data.py`(8)

- [x] **Step 1:** 상류 조사(설계 §3.1): `src/event/`를 읽는다 — `events/minigame/{bot,observer,policy,executor,config,models,diagnostics}.py`, 배치·상수 JSON, 템플릿 12개, 테스트 1,475줄, 실제 화면 23장.
- [x] **Step 2:** 설정·정책을 옮기고 시험을 쓴다(규칙마다 하나: 팝업·열린 창, 주기, 가방 가득, 피버와 휴식·보류, 업그레이드 화살표·`N` 배지·판매 횟수 뒤 재시도, 도전과 사이클, 규칙의 순서).
- [x] **Step 3:** 변환 도구로 템플릿과 JSON을 만들고 EAB 것과 바이트·픽셀이 같은지 시험한다.
- [x] **Step 4:** 확인. 30개 통과.

### Task 4: 이벤트 — 화면 판별 (설계 §3.1의 표)

**Files:**
- Create: `resource-project/agent/eabmobile/maa/event_perception.py` (`EventScreenReader.classify`: EAB `classify_frame`을 NumPy로)
- Create (tests): `tests/test_event_perception.py`(8), `tests/maaengine/fixtures/event/minigame_ko_en_20261211.npz` (EAB의 실제 화면 23장, 한국어·영어)

- [x] **Step 1:** 순서대로: 보관함 창(모서리 템플릿 + "일괄 판매" 제자리 비교) → 업그레이드 서랍(첫 항목 비용의 빨강·노랑 픽셀) → 도전 팝업(초록 점 넷) → 도전 결과/실패 → 도전 진행 중 → 메인 계열(가방 가득·피버 테두리·스테미나 청록, 피버 준비·화살표·`N` 배지·도전 점) → 레벨업 배너 → 알 수 없는 화면. 글자를 읽지 않는다.
- [x] **Step 2:** EAB의 실제 화면 23장을 관찰자에 보이고 상태·좌표·점수가 EAB 관찰자와 같은지 본다(한국어·영어).
- [x] **Step 3:** 확인. 8개 통과.

### Task 5: 이벤트 — 러너·조각·파이프라인·인터페이스·런처

**Files:**
- Create: `resource-project/agent/eabmobile/event/runner.py` (`EventRunner(SessionRunner)`: EAB `MinigameEventBot.run`과 처리기들을 흐름으로; 조각 `SLICE_SECONDS = 240`)
- Modify: `resource-project/agent/eabmobile/maa/action.py` (`EventSlice`), `agent/main.py` (등록), `machine.py` (`EventStats`와 요약 줄), `tests/maaengine/harness.py` (`FakeDevice.event`)
- Create: `resource-project/resource/pipeline/event.json` (`EventPrepare` → `EventLaunch` → `EventBegin`; 옵션 노드 셋)
- Modify: `resource-project/interface.json` (v0.3.10; 작업 `Event`, 프리셋 `ScriptEvent`, 옵션 `EventNumbers`·`EventAutoFever`·`EventAutoUpgrade`·`EventAutoChallenge`)
- Modify: `host-overlay/app/src/main/java/com/aliothmoon/maafw/ui/tasks/EabScriptLauncher.kt` (`ScriptEvent` 행의 옵션 단추와 안쪽 말)
- Create (tests): `tests/test_event_runner.py`(35), `tests/maaengine/test_event.py`(15); Modify: `tests/maaengine/test_interface_schema.py`, `tests/test_resources.py`

- [x] **Step 1:** 러너: 조각마다 최대 240초, 모든 대기가 0.1초마다 중지를 보고, 방금 캡처한 프레임에 대해서만 입력한다(`MaaDevice`). 처리기: `_check_bag`·`_clear_bag`·`_activate_fever`·`_verify_fever`·`_close_popup`·`_open_upgrade`·`_perform_upgrade`·`_complete_upgrade_cycle`·`_close_upgrade_and_backoff`·`_open_challenge`·`_start_challenge`·`_claim_mission`.
- [x] **Step 2:** 파이프라인·인터페이스·런처를 다른 스크립트와 같은 꼴로 잇는다. 옵션 순서와 기본값은 EAB GUI와 같다.
- [x] **Step 3:** 순수 시험(가짜 장치·시계) 35개: 조각 길이와 이어 달리기, 대기 중 중지, 보관함(빈 보관함, 저절로 닫힘, 안 닫히는 판매 창), 피버(준비·효과 없음 20초·휴식·끄기·단추가 사라짐), 레벨업 팝업, 서랍(화살표·빨간 비용·왼쪽부터·효과 없는 탭 3.5초·그 위의 팝업·판매 3회 뒤), `N` 배지, 도전(넷 아님 15초·시작 안 됨·실패 뒤 사이클·0사이클), 알 수 없는 화면 여섯(다섯 번 연속 뒤 끝), 캡처 실패(3회 뒤 끝, 한 번은 재시도), 중지 직후 입력 없음, 화면 밖 좌표 거부, 누를 수 있는 좌표가 EAB 것, 저널.
- [x] **Step 4:** 확인. 스키마 통과(MaaFramework v5.16.1), 자원 교차 참조 통과.

### Task 6: 이벤트 — 실제 엔진 끝까지 (설계 §5)

- [x] **Step 1:** `tests/maaengine/test_event.py` — 실제 MaaFramework 파이프라인·`EventSlice`로 EAB의 실제 화면 23장을 대본(`ScriptedEvent`: 모루는 화살표·`N` 배지가 있는 메인 화면이라면 어디서든 서랍을 열고, 서랍은 왔던 화면으로 닫히고, 보관함·팝업·도전 결과는 메인으로)에 따라 재생한다.
- [x] **Step 2:** 15개: 파생 화면, `N` 배지 → 서랍 → 피버 → 미션 5회(입력 9회), 가방 가득 판매, 효과 없는 서랍 닫기, 올라간 업그레이드, 도전 열기·시작·결과, 실패의 "돌아가기", 레벨업, 미니게임 아님 → `ERR_UNKNOWN_SCREEN`(입력 0), 캡처 실패 → `ERR_CAPTURE`, 스위치·숫자가 옵션 노드를 거쳐 간다, 거절되는 숫자는 세션 없이 실패, 조각 경계 재진입, 중지 뒤 입력 없음.
- [x] **Step 3:** 전체 파이썬: `EAB_CHECKOUT=/tmp/eab-full-2026-12-13/EAB .venv/bin/python -m unittest discover -s tests -p "test_*.py"` — 결과는 Task 11.

### Task 7: 장비 — 모델·능력치 계산·점수·제약 (설계 §4.3~4.5)

**Files:**
- Create: `host-overlay/app/src/main/java/com/aliothmoon/maafw/gearopt/GearModel.kt` (`Slot` 6, `StatType` 12, `GearSet` 24와 보너스, `StatValue`, `Gear`, `Hero`, `Box`), `StatCalculator.kt` (단위: 퍼센트는 그대로, 고정 공격력·생명력·방어력은 영웅 기본값의 %), `Scoring.kt` (`Weights`·`Preset` 다섯·`Constraints`·`Score.of`)
- Create (tests): `TestGears.kt` (견본과 규칙을 다시 쓴 독립 계산), `StatCalculatorTest.kt`(5), `GearFormatTest.kt`(4)

- [x] **Step 1:** 깃허브 조사(설계 §4.1): Fribbels(라이선스 없음), Sod3n/e7-gear(MIT, 안드로이드 코틀린, 패킷 캡처와 엮임), E7 Forge(GPL-3.0), 장비 연구소 등. 결정: 자체 엔진 + Fribbels 파일 꼴(§4.2).
- [x] **Step 2:** 세트 보너스 수치는 Fribbels `StatCalculator.java`를 읽어 옮긴다(코드와 데이터 파일은 가져오지 않는다). Unity는 없음(`?`).
- [x] **Step 3:** 점수 = Σ 능력치 가중치 × 단위. 능력치마다 제 가중치(공격력과 공격력%는 따로, 영웅 기본 능력치 포함), 치명타 확률·효과 저항은 100%까지만, 가중치는 음수 불가.
- [x] **Step 4:** 확인. `StatCalculatorTest` 5개. 에뮬레이터에서 찾은 뒤 더한 것: 고정값은 영웅 기본값의 %이므로 기본 공격력·생명력·방어력이 0인 영웅은 점수를 매길 수 없다 — `StatCalculator.canScore`.

### Task 8: 장비 — 탐색 (설계 §4.6)

**Files:**
- Create: `host-overlay/app/src/main/java/com/aliothmoon/maafw/gearopt/Optimizer.kt` (`Optimizer.search(Request) → Result`): 지배 가지치기 → 세트 패턴 열거 → 패턴마다 깊이 우선 탐색
- Create (tests): `OptimizerTest.kt`(11) — 600시드 전수 대조, 300시드 "지배당하는 장비까지 세도 최고는 같다", 착용 중 제외, 필수 세트·최솟값, 지배 쌍, 치명 상한, 시계·노드 한도·취소, 빈 슬롯, 음수 가중치, 600장 시간, 기본값이 0인 영웅은 거절(`IllegalArgumentException`)

- [x] **Step 1:** 전수 대조 시험을 먼저 쓴다(빨강).
- [x] **Step 2:** 엔진을 쓰고 시험이 찾은 결함 여섯을 고친다 — (1) 한 조합이 두 패턴에서 나옴(4피스 세트의 남는 조각 넷이 그 세트를 완성) → 남는 4피스 조각은 세트마다 셋까지, (2) 결과의 장비 순서가 탐색 순 → 슬롯 순, (3) 상한에 영웅·세트 보너스의 상수 점수가 빠짐 → `base`, (4) `Score.of`가 퍼센트를 두 번 셈 → 능력치마다 한 번, (5) 패턴의 4피스 조각 수가 짝 루프에 지워짐 → `if (set != four)`, (6) 최솟값이 잎에서 확인되지 않음 → `floorsReached()`.
- [x] **Step 3:** 확인. 10개 통과. 측정은 Task 11.

### Task 9: 장비 — 파일·보관·뷰 모델·표시 (설계 §4.7)

**Files:**
- Create: `FribbelsFormat.kt` (항목마다 관대히 읽기: 모르는 슬롯·세트·능력치는 세지 않고 수를 말함; 같은 꼴로 쓰기), `GearFiles.kt` (`GearFiles` 인터페이스, `SavedSettings`, `GearBoxStore`), `AndroidGearFiles.kt`, `GearOptimizerViewModel.kt`, `GearFormat.kt`
- Create (tests): `FribbelsFormatTest.kt`(7), `GearOptimizerViewModelTest.kt`(17), `GearFormatTest.kt`(4)

- [x] **Step 1:** 가져오기는 합치기/덮어쓰기를 묻고, 덮어쓰기 전까지 아무것도 바꾸지 않는다. 보관은 `files/gearopt/box.json`·`settings.json`(임시 파일 + 이름 바꾸기). 에뮬레이터에서 내보낸 파일을 읽고 정한 것: 영웅의 `rarity`는 Fribbels처럼 숫자로 내보내고(글자로 적힌 것은 글자로), 손으로 넣은 장비에는 `rank`를 쓰지 않고(처음엔 "직접 입력"이라는 표식이 파일에 나갔다), 공격력·생명력·방어력이 없거나 0인 영웅은 가져오지 않고 그 수를 말한다.
- [x] **Step 2:** 뷰 모델: 영웅·목표·가중치·최솟값·필수 세트·착용 중 제외·결과 수, 최적화(`Dispatchers.Default`, 시간 예산 20초)와 중지, 선택을 바꾸면 결과에 "옛 것" 표시, 추가·제거, 가져오기·내보내기.
- [x] **Step 3:** 확인. 28개 통과. 장비 한 줄은 "주 옵션 공격력 23% · 부옵션 방어력 +32%"(단위는 한 번만 — 처음엔 "공격력 % 23"·"방어력 % +32%"였다).

### Task 10: 장비 — 화면과 패치 0008 (설계 §4.8)

**Files:**
- Create: `GearControls.kt` (`ValueField`·`ChoiceField` 등), `GearOptimizerScreen.kt` (보관함·최적화·결과 구획, 가져오기·내보내기 `ActivityResultContracts`, 가져오기 대화상자, 목록·편집 대화상자), `GearEditors.kt`
- Create: `host-overlay/app/src/main/res/values/eab_gear_strings.xml` (`nav_gear` = 장비)
- Create: `host-overlay/patches/0008-eab-gear-optimizer.patch` (`AppRoot.kt`: 탭 항목 `Gear`와 페이지; `ViewModelModule.kt`: Koin 정의 두 줄)
- Modify: `scripts/build_android.sh` (`restore_host`가 `eab_gear_strings.xml`과 `gearopt` 둘을 치운다), `tests/test_host_patches.py` (`GearOptimizerTabPatch` 5개, 순서 검사)

- [x] **Step 1:** 화면을 쓴다. 단추는 호스트의 `MaaButton`/`MaaOutlinedButton`.
- [x] **Step 2:** 패치를 만든다(앞 패치 일곱을 적용하고 `git add -A`한 바탕에서 `git diff`). `tests.test_host_patches`가 묶음과 내용을 고정한다.
- [x] **Step 3 (에뮬레이터가 찾은 결함):** 첫 빌드는 **작업 탭을 열면 앱이 죽었다.** `single { AndroidGearFiles(context = androidContext()) }`가 정의를 구현 클래스 `AndroidGearFiles`로 등록하는데 뷰 모델은 인터페이스 `GearFiles`를 찾는다(Koin: `No definition found for type '…GearFiles'`). 호스트의 페이지 넘기기가 `beyondViewportPageCount = 1`이라 작업 탭을 열면 옆 페이지(장비)도 만들어진다. 고침: `single<GearFiles> { … }`. 시험 `GearKoinWiringTest`(호스트 `viewModelModule`로 뷰 모델을 실제로 만든다; `UpdateModuleTest`와 같은 방식)를 먼저 써서 죽음을 JVM에서 재현하고(빨강) 고친 뒤 통과(파랑). 패치 시험에도 "인터페이스로 등록"을 고정했다.
- [x] **Step 4:** 확인. JVM 장비 45개, 패치 시험 37개. 고침을 지워 보는 검사(돌려막기): Koin 인터페이스 등록을 빼면 1개 실패, 영웅 기본값·가져오기·`rarity`·장비 줄을 함께 지우면 7개 실패 — 전부 적발.
- [x] **Step 5 (에뮬레이터가 찾은 나머지):** 기본값 0인 영웅(영웅 직접 추가는 셋이 0보다 커야 누른다·최적화는 말하고 찾지 않는다), `rarity` 숫자, `rank` 없음, 장비 줄 표기. 네 번 빌드하여 매번 에뮬레이터의 릴리스에서 다시 보았다.

### Task 11: 검증·빌드·에뮬레이터·문서 (설계 §5·§6)

- [x] **Step 1:** JVM 전체 `com.aliothmoon.maafw.*` — 결과는 `docs/TEST_REPORT.md` v0.3.10 절.
- [x] **Step 2:** 빌드 `scripts/build_android.sh --release`와 (디버그) — 최종 `dist/app-release.apk` 95,409,259바이트 sha256 `f2bf11b6…f62d`, `dist/app-debug.apk` 172,490,416바이트 sha256 `e9b66f47…c1a0`. APK: `aapt2 dump badging`, `apksigner verify --verbose --print-certs`, `scripts/apk_waste.py`, PI 아카이브 안(`interface.json` v0.3.10, 이벤트 코드·템플릿, 탐사 템플릿 350, `pipeline/event.json`), dex의 정의 클래스 목록.
- [x] **Step 3:** 에뮬레이터(API 34)에 v0.3.9 릴리스 위에 v0.3.10 릴리스를 덮어설치하고 화면을 본다 — 결과는 `docs/TEST_REPORT.md` v0.3.10 절.
- [x] **Step 4:** 전체 파이썬(상류 EAB 전체 복제본을 `EAB_CHECKOUT`으로) — 최종 트리에서 765개 통과(785.0초). JVM 전체 1561개 중 실패 2(커밋된 v0.3.9에서도 같은 메시지로 실패하는 호스트 규칙 검사 둘 — 임시 워크트리에서 따로 확인).
- [x] **Step 5:** 문서: README, `docs/SPECIFICATION.md`(FR-07·FR-08, 탭), `docs/BUILD.md`(패치 표·사용법·템플릿·빌드 결과), `docs/TEST_REPORT.md`, `docs/UPSTREAM.md`, `docs/EAB_EXPLORATION_AUDIT.md`, 설계 §6, 이 문서. 계획 블록(`2026-11-27-m1-foundation.md`) 동기화.

---

## 코드

이 문서의 `<!-- file: 경로 -->` 코드 블록은 소스 그대로다(`python3 tools/plan_extract.py <이 파일> [경로 필터...]`로 다시 쓸 수 있다). 바뀐 기존 파일의 블록은 `2026-11-27-m1-foundation.md`에 있고 그쪽에서 동기화했다. 코틀린 오버레이(`gearopt/`, `EabScriptLauncher.kt`)는 에픽코치 계획과 같이 블록으로 두지 않는다.

<!-- file: resource-project/agent/eabmobile/event/__init__.py -->
```python
"""The 2026-12 minigame event ("아르티나 키우기"), ported from EAB src/event (v1.8.3)."""
```

<!-- file: resource-project/agent/eabmobile/event/settings.py -->
```python
"""Validated, immutable event settings: EAB's "이벤트" tab (gui.py _create_event_widgets, _start_event_bot). The waits
and retries EAB keeps in event_config.json are not options there and are not here (layout.event_config)."""
import math
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class EventSettings:
    bag_check_minutes: float = 5.0     # "가방 확인 주기" (분); EAB takes any number above 0
    auto_fever: bool = True            # "피버 버튼 자동 사용 (휴식 중 자동 대기)"
    auto_upgrade: bool = True          # "자동 업그레이드 (가능 시 왼쪽부터 진행)"
    upgrade_retry_sells: int = 3       # "업그레이드 재시도 판매 횟수" (회); 0: never tried again
    auto_challenge: bool = True        # "자동 도전하기 (초록불 4개 시 진입)"
    challenge_retry_upgrades: int = 1  # "도전 재시도 업그레이드 사이클"; 0: not challenged again after a failure

    def __post_init__(self):
        minutes = self.bag_check_minutes
        if (isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or not math.isfinite(minutes)
                or minutes <= 0):
            raise ValueError('가방 확인 주기는 0보다 큰 숫자여야 합니다.')
        for name in ('upgrade_retry_sells', 'challenge_retry_upgrades'):
            value = getattr(self, name)
            if type(value) is not int or not 0 <= value <= 999:
                raise ValueError(f'{name}: 0~999 정수 필요')
        for name in ('auto_fever', 'auto_upgrade', 'auto_challenge'):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f'{name}: boolean 필요')

    @property
    def bag_check_interval_sec(self) -> float:
        return self.bag_check_minutes * 60.0

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_param(cls, data) -> 'EventSettings':
        """The settings as the host sends them: the numbers as strings from the input boxes (minutes may have a
        decimal point), JSON booleans or their words from the switches. Anything else is refused (ValueError)."""
        data = data or {}
        if not isinstance(data, dict) or set(data) - set(cls().__dict__):
            raise ValueError('알 수 없는 이벤트 옵션이 있습니다.')
        values = {}
        if 'bag_check_minutes' in data:
            minutes = data['bag_check_minutes']
            if isinstance(minutes, bool) or isinstance(minutes, str) and not minutes.strip():
                raise ValueError('가방 확인 주기는 0보다 큰 숫자여야 합니다.')
            try:
                values['bag_check_minutes'] = float(minutes)
            except (TypeError, ValueError):
                raise ValueError('가방 확인 주기는 0보다 큰 숫자여야 합니다.') from None
        for name in ('upgrade_retry_sells', 'challenge_retry_upgrades'):
            if name in data:
                value = data[name]
                if isinstance(value, bool) or isinstance(value, float) or not str(value).strip().isdigit() or int(value) > 999:
                    raise ValueError(f'{name}: 0~999 정수 필요')
                values[name] = int(value)
        for name in ('auto_fever', 'auto_upgrade', 'auto_challenge'):
            if name in data:
                values[name] = cls._switch(data[name])
        return cls(**values)

    @staticmethod
    def _switch(value) -> bool:
        """A switch as the host sends it: a JSON boolean, or yes/no, on/off, true/false."""
        if isinstance(value, bool):
            return value
        words = {'true': True, 'yes': True, 'on': True, 'false': False, 'no': False, 'off': False}
        if isinstance(value, str) and value.strip().lower() in words:
            return words[value.strip().lower()]
        raise ValueError('스위치 값은 예/아니요여야 합니다.')
```

<!-- file: resource-project/agent/eabmobile/event/policy.py -->
```python
"""The decisions of the event runner: EAB MinigamePolicy (src/event/events/minigame/policy.py). Standard library only.
EAB's STOP is not made here: a run ends by a stop or by an error, never by a decision."""
from typing import NamedTuple

from .perception import Action, Observation, ScreenState
from .settings import EventSettings

MAIN_STATES = (ScreenState.MAIN_ACTIVE, ScreenState.MAIN_RESTING, ScreenState.MAIN_FEVER_ACTIVE, ScreenState.BAG_FULL)


class Decision(NamedTuple):
    """What to do next, and why (the reason goes to the log)."""
    action: Action
    reason: str


class EventPolicy:
    """Schedules the bag checks, the fever, the upgrades and the challenges; each with its waits."""

    def __init__(self, settings: EventSettings, start_time=None):
        self.config = settings
        self.last_bag_check_at = start_time
        self.fever_backoff_until = None
        self.upgrade_waiting_for_sells = False
        self.sells_since_upgrade_close = 0
        self.upgrade_new_checked = False
        self.challenge_backoff_until = None
        self.challenge_waiting_for_upgrades = False
        self.upgrade_cycles_since_challenge_fail = 0

    def is_bag_check_due(self, now: float) -> bool:
        """EAB: the periodic bag check is due once its interval has passed since the last check. Before the first
        decision it is not due (last_bag_check_at may still be None; decide sets it)."""
        if self.last_bag_check_at is None:
            return False
        return (now - self.last_bag_check_at) >= self.config.bag_check_interval_sec

    def seconds_until_next_bag_check(self, now: float) -> float:
        if self.last_bag_check_at is None:
            return self.config.bag_check_interval_sec
        return max(0.0, self.config.bag_check_interval_sec - (now - self.last_bag_check_at))

    def mark_bag_checked(self, now: float) -> None:
        self.last_bag_check_at = now

    def is_fever_in_backoff(self, now: float) -> bool:
        return self.fever_backoff_until is not None and now < self.fever_backoff_until

    def mark_fever_no_effect(self, now: float, seconds: float) -> None:
        """A tap that did not activate the fever (the character rests): no tap again for `seconds`."""
        self.fever_backoff_until = now + seconds

    def clear_fever_backoff(self) -> None:
        self.fever_backoff_until = None

    def is_upgrade_in_backoff(self) -> bool:
        """EAB: the upgrade drawer is not opened again until enough bag sells were made since it was closed."""
        return self.upgrade_waiting_for_sells

    def mark_upgrade_unavailable(self) -> None:
        self.upgrade_waiting_for_sells = True
        self.sells_since_upgrade_close = 0

    def record_bag_sell(self) -> bool:
        """A bag sell was made. True when the upgrade's wait is over (the drawer is looked at again)."""
        if not self.upgrade_waiting_for_sells:
            return False
        if self.config.upgrade_retry_sells <= 0:
            return False
        self.sells_since_upgrade_close += 1
        if self.sells_since_upgrade_close >= self.config.upgrade_retry_sells:
            self.upgrade_waiting_for_sells = False
            self.sells_since_upgrade_close = 0
            self.upgrade_new_checked = False
            return True
        return False

    def clear_upgrade_backoff(self) -> None:
        self.upgrade_waiting_for_sells = False
        self.sells_since_upgrade_close = 0
        self.upgrade_new_checked = False

    def mark_upgrade_new_checked(self) -> None:
        """The drawer was opened for the N badge: not again while the badge stays."""
        self.upgrade_new_checked = True

    def is_challenge_in_backoff(self, now: float) -> bool:
        """EAB: no challenge again while the wait after the last one lasts, nor after a failure until the upgrades."""
        return self.challenge_waiting_for_upgrades or (
            self.challenge_backoff_until is not None and now < self.challenge_backoff_until)

    def mark_challenge_backoff(self, now: float, seconds: float) -> None:
        self.challenge_backoff_until = now + seconds

    def mark_challenge_failed(self, now: float, seconds: float) -> None:
        """The promotion challenge failed: none again until the configured number of upgrade cycles was completed."""
        self.challenge_waiting_for_upgrades = True
        self.upgrade_cycles_since_challenge_fail = 0
        self.challenge_backoff_until = now + seconds

    def record_upgrade_cycle_completed(self) -> bool:
        """A visit to the drawer with at least one upgrade ended. True when a failed challenge may be tried again."""
        if not self.challenge_waiting_for_upgrades:
            return False
        if self.config.challenge_retry_upgrades <= 0:
            return False
        self.upgrade_cycles_since_challenge_fail += 1
        if self.upgrade_cycles_since_challenge_fail >= self.config.challenge_retry_upgrades:
            self.challenge_waiting_for_upgrades = False
            self.upgrade_cycles_since_challenge_fail = 0
            self.challenge_backoff_until = None
            return True
        return False

    def clear_challenge_backoff(self) -> None:
        self.challenge_backoff_until = None
        self.challenge_waiting_for_upgrades = False
        self.upgrade_cycles_since_challenge_fail = 0

    def decide(self, observation: Observation, now: float) -> Decision:
        """EAB MinigamePolicy.decide: the next action, the first of EAB's rules that holds."""
        if self.last_bag_check_at is None:
            self.last_bag_check_at = now

        state = observation.screen_state

        if state in (ScreenState.CONFIRM_POPUP, ScreenState.REWARD_POPUP, ScreenState.CHALLENGE_RESULT,
                     ScreenState.CHALLENGE_FAILED):
            return Decision(Action.CLOSE_POPUP, state.value)

        if state == ScreenState.BAG_OPEN:
            return Decision(Action.CLEAR_BAG, 'bag_open')

        if state == ScreenState.UPGRADE_OPEN:
            return Decision(Action.PERFORM_UPGRADE, 'upgrade_open')

        if state == ScreenState.CHALLENGE_OPEN:
            return Decision(Action.START_CHALLENGE, 'challenge_open')

        if state == ScreenState.CHALLENGE_RUNNING:
            return Decision(Action.WAIT, 'challenge_running')

        if state == ScreenState.UNKNOWN:
            return Decision(Action.WAIT, 'unknown_screen')

        if state in MAIN_STATES and not observation.upgrade_new_badge:
            self.upgrade_new_checked = False

        if (self.config.auto_upgrade and observation.upgrade_new_badge
                and state in (ScreenState.MAIN_ACTIVE, ScreenState.MAIN_RESTING, ScreenState.BAG_FULL)
                and not self.upgrade_new_checked and not self.is_upgrade_in_backoff()):
            return Decision(Action.OPEN_UPGRADE, 'upgrade_new_badge')

        if state == ScreenState.BAG_FULL or observation.bag_full_indicator:
            return Decision(Action.CHECK_BAG, 'bag_full_detected')

        if self.is_bag_check_due(now):
            return Decision(Action.CHECK_BAG, 'periodic_bag_check')

        if self.config.auto_fever and observation.fever_ready and state != ScreenState.MAIN_FEVER_ACTIVE:
            if observation.is_resting or state == ScreenState.MAIN_RESTING:
                return Decision(Action.WAIT, 'resting_skip_fever')
            if self.is_fever_in_backoff(now):
                return Decision(Action.WAIT, 'fever_backoff')
            return Decision(Action.ACTIVATE_FEVER, 'fever_ready')

        if (self.config.auto_challenge and observation.challenge_ready
                and state in (ScreenState.MAIN_ACTIVE, ScreenState.MAIN_RESTING) and not self.is_challenge_in_backoff(now)):
            return Decision(Action.OPEN_CHALLENGE, 'challenge_ready')

        if (self.config.auto_upgrade and observation.upgrade_available
                and state in (ScreenState.MAIN_ACTIVE, ScreenState.MAIN_RESTING) and not self.is_upgrade_in_backoff()):
            return Decision(Action.OPEN_UPGRADE, 'upgrade_available')

        return Decision(Action.WAIT, 'idle')
```

<!-- file: resource-project/agent/eabmobile/event/perception.py -->
```python
"""What the event runner needs to see: EAB's observation of a minigame screen (src/event/events/minigame/models.py).
Tests answer from scripts; EventScreenReader (maa/event_perception.py) answers from the screen. Standard library only."""
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Protocol, Tuple

Point = Tuple[int, int]


class ScreenState(str, Enum):
    """The screens inside the minigame event, told apart without their lettering."""
    UNKNOWN = 'unknown'
    MAIN_ACTIVE = 'main_active'
    MAIN_RESTING = 'main_resting'
    MAIN_FEVER_ACTIVE = 'main_fever_active'
    BAG_FULL = 'bag_full'
    BAG_OPEN = 'bag_open'
    UPGRADE_OPEN = 'upgrade_open'
    CHALLENGE_OPEN = 'challenge_open'
    CHALLENGE_RUNNING = 'challenge_running'
    CHALLENGE_RESULT = 'challenge_result'
    CHALLENGE_FAILED = 'challenge_failed'
    CONFIRM_POPUP = 'confirm_popup'
    REWARD_POPUP = 'reward_popup'


class Action(str, Enum):
    """What the policy asks of the runner (EAB MinigameAction, without STOP: a run ends by a stop or an error)."""
    WAIT = 'wait'
    CHECK_BAG = 'check_bag'
    CLEAR_BAG = 'clear_bag'
    ACTIVATE_FEVER = 'activate_fever'
    OPEN_UPGRADE = 'open_upgrade'
    PERFORM_UPGRADE = 'perform_upgrade'
    OPEN_CHALLENGE = 'open_challenge'
    START_CHALLENGE = 'start_challenge'
    CLOSE_POPUP = 'close_popup'


@dataclass
class Observation:
    """One frame, in 1280x720 pixels. The positions are where what was seen lies (EAB leaves them None unless seen)."""
    screen_state: ScreenState = ScreenState.UNKNOWN
    fever_ready: bool = False
    is_resting: bool = False
    bag_full_indicator: bool = False
    upgrade_available: bool = False
    upgrade_new_badge: bool = False
    challenge_ready: bool = False
    fever_button_pos: Optional[Point] = None
    bag_button_pos: Optional[Point] = None
    upgrade_button_pos: Optional[Point] = None
    challenge_button_pos: Optional[Point] = None
    confirm_button_pos: Optional[Point] = None
    details: dict = field(default_factory=dict)


class EventPerception(Protocol):
    def classify(self, image) -> Observation: ...

    def first_upgrade_card(self, image): ...

    def card_changed(self, before, after) -> bool: ...
```

<!-- file: resource-project/agent/eabmobile/event/layout.py -->
```python
"""EAB's two files of the event, as it ships them (converted by tools/convert_event.py): the screen layout (the
markers with their regions and thresholds, the colour regions, the points) and the event's constants (EAB's
event_config.json: the waits and the retries, none of them an option in EAB's GUI). Standard library only."""
import json
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / 'data'


@lru_cache(maxsize=None)
def event_layout() -> dict:
    return json.loads((DATA / 'event_layout.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=None)
def event_config() -> dict:
    return json.loads((DATA / 'event_config.json').read_text(encoding='utf-8'))
```

<!-- file: resource-project/agent/eabmobile/event/runner.py -->
```python
"""One run of the minigame event on the host: EAB's MinigameEventBot (src/event/events/minigame/bot.py) as a flow.

EAB's bot is a loop that blocks on its waits. Here every wait is a generator that yields before it sleeps, so that
the runner hands control back to the host when a slice's time is up and resumes where it was: the host limits one
call to ten minutes, and a stop is seen within 0.1 seconds. A tap is never sent right after a yield: what follows a
yield is a sleep or another look, so handing control back costs a run nothing in freshness. The one place EAB taps
without looking first is kept as it is — the mission box, five times on the frame that showed the main screen.

The run ends by a stop or by an error, never by a decision (EAB's MinigameAction.STOP is never decided). Nothing here
reads the clock or the screen by itself: the session's device and clock do.
"""
import logging
import uuid
from dataclasses import dataclass

from ..errors import EabError, Reason
from ..journal import Journal
from ..machine import RunState, RunStatus
from ..ports import Clock, Device
from ..session import SessionRunner
from .layout import event_config, event_layout
from .perception import Action, EventPerception, ScreenState
from .policy import MAIN_STATES, EventPolicy
from .settings import EventSettings

logger = logging.getLogger('eabmobile.event')

SLICE_SECONDS = 240.0  # the host allows ten minutes a call; four leaves room for the job in hand
UPGRADE_SETTLE = 1.0   # EAB UPGRADE_SETTLE_DELAY_SEC: after an upgrade took, before the drawer is read again
A_POPUP = (ScreenState.REWARD_POPUP, ScreenState.CONFIRM_POPUP)
AFTER_THE_BAG_TAP = (ScreenState.BAG_OPEN,) + A_POPUP
AFTER_THE_ANVIL_TAP = (ScreenState.UPGRADE_OPEN,) + A_POPUP
AFTER_THE_CHALLENGE_TAP = (ScreenState.CHALLENGE_OPEN,) + A_POPUP
BACK_FROM_A_POPUP = MAIN_STATES + A_POPUP
CHALLENGE_BEGUN = (ScreenState.CHALLENGE_RUNNING, ScreenState.CHALLENGE_RESULT, ScreenState.CHALLENGE_FAILED) \
    + A_POPUP + MAIN_STATES


@dataclass(frozen=True)
class EventTimings:
    """Waits in seconds. EAB's."""
    capture_retries: int = 3
    capture_retry_interval: float = 0.3
    tap_delay: float = 0.5   # after every tap (EAB ADBController.tap)
    poll: float = 0.4        # between two looks at a screen that is changing (EAB TRANSITION_POLL_SLICE_SEC)
    mission_tap_delay: float = 0.0   # EAB tap_mission has no delay of its own; two taps are mission_tap_interval apart


class EventRunner(SessionRunner):
    """`perception` classifies the frames (EventPerception); `config` is EAB's event_config.json (the waits)."""

    def __init__(self, settings: EventSettings, device: Device, perception: EventPerception, journal: Journal, clock: Clock,
                 status=None, timings=None, config=None):
        super().__init__(device, perception, journal, clock,
                         status or RunStatus(session=uuid.uuid4().hex[:12], kind='event'), timings or EventTimings())
        self.settings = settings
        self.config = config or event_config()
        self.points = event_layout()['points']
        self.policy = EventPolicy(self.settings)
        self._flow = None
        self._upgrades_in_cycle = 0
        self._mission_claim_pending = False
        self._rest_skip_said = False

    def _slice(self):
        if self.status.state is RunState.IDLE:
            self._begin()
        if self._hand(self._flow, self.clock.now() + SLICE_SECONDS):
            self.status.finish(Reason.USER_STOP)   # the loop ends by a stop only

    def _begin(self):
        self.status.state = RunState.RUNNING
        stale = self.journal.start_session(self.status.session, self.settings.as_dict())
        if stale:
            logger.warning('이전 세션에서 끝내지 못한 거래 %d건을 uncertain로 기록했습니다.', stale)
        logger.info('이벤트(아르티나 키우기) 자동화를 시작합니다.')
        self._flow = self._run()

    def _hand(self, flow, deadline):
        """Run `flow` until it ends or a yield falls at or after `deadline`. True when the flow ended."""
        while True:
            try:
                next(flow)
            except StopIteration:
                return True
            if self.clock.now() >= deadline:
                return False

    def _look(self):
        """EAB _observe: a capture, and what the reader makes of it: (the observation, its frame)."""
        frame = self._capture()
        self._guard()
        return self.perception.classify(frame.image), frame

    def _tap(self, frame, point, delay=None):
        """A tap at `point` on the frame just captured, then EAB's delay. Every input is counted."""
        self._guard()
        if point is None:
            raise EabError(Reason.ERR_AGENT, '탭할 좌표가 없습니다.')
        x, y = int(point[0]), int(point[1])
        if not (0 <= x < 1280 and 0 <= y < 720):
            raise EabError(Reason.ERR_AGENT, f'탭 좌표가 화면 밖입니다: ({x}, {y})')
        self.device.tap(x, y, frame)
        self.status.stats.clicks += 1
        self._sleep(self.timings.tap_delay if delay is None else delay)

    def _point(self, key):
        """A fixed point of EAB's layout."""
        coords = self.points.get(key)
        if not coords or len(coords) != 2:
            raise EabError(Reason.ERR_AGENT, f'레이아웃 좌표가 없습니다: {key}')
        return (int(coords[0]), int(coords[1]))

    # ---- the loop (EAB run) ----

    def _run(self):
        unknown = 0
        pending = None
        while True:
            self._guard()
            if pending is None:
                observation, frame = self._look()
                self._guard()
            else:
                observation, frame = pending       # what a wait ended on, moments ago
            pending = None
            state = observation.screen_state
            if state is ScreenState.UNKNOWN:
                unknown += 1
                self.status.stats.unknown += 1
                if unknown > self.config['max_consecutive_unknown']:
                    logger.error('미니게임 화면을 연속으로 판별하지 못해 중지합니다.')
                    raise EabError(Reason.ERR_UNKNOWN_SCREEN,
                                   f'미니게임 화면을 연속으로 {unknown}번 판별하지 못했습니다. 아르티나 키우기 메인 화면이 맞는지 '
                                   f'확인해 주세요.')
            else:
                unknown = 0
                if state in MAIN_STATES:
                    self._complete_upgrade_cycle()
            action, reason = self.policy.decide(observation, self.clock.now())

            if action is Action.CLOSE_POPUP:
                self._rest_skip_said = False
                pending = yield from self._close_popup(observation, frame, reason)
            elif action is Action.CLEAR_BAG:
                self._rest_skip_said = False
                pending = yield from self._clear_bag(observation, frame)
            elif action is Action.CHECK_BAG:
                self._rest_skip_said = False
                pending = yield from self._check_bag(observation, frame)
            elif action is Action.OPEN_UPGRADE:
                self._rest_skip_said = False
                pending = yield from self._open_upgrade(observation, frame, reason)
            elif action is Action.PERFORM_UPGRADE:
                self._rest_skip_said = False
                pending = yield from self._perform_upgrade(observation, frame)
            elif action is Action.OPEN_CHALLENGE:
                self._rest_skip_said = False
                pending = yield from self._open_challenge(observation, frame)
            elif action is Action.START_CHALLENGE:
                self._rest_skip_said = False
                pending = yield from self._start_challenge(observation, frame)
            elif action is Action.ACTIVATE_FEVER:
                self._rest_skip_said = False
                yield from self._activate_fever(observation, frame)
            elif reason == 'resting_skip_fever':
                self.status.stats.fever_rest_skips += 1
                if not self._rest_skip_said:
                    logger.info('캐릭터 휴식 상태가 감지되어 피버 버튼 클릭을 건너뜁니다.')
                    self._rest_skip_said = True
                pending = yield from self._idle(observation)
            else:
                self._rest_skip_said = False
                pending = yield from self._idle(observation)

    def _idle(self, observation):
        """EAB: the mission box if a claim is owed, else EAB's wait between two looks."""
        if self._claim_mission_due(observation, self.clock.now()):
            yield from self._claim_mission()
            return None
        yield
        self._sleep(self.config['poll_interval_sec'])
        return None

    def _wait_for_states(self, targets, timeout):
        """EAB _wait_for_states, as a flow: the last look — one that shows a screen of `targets`, or the one taken
        when the time was up. Two looks are EAB's 0.4 seconds apart."""
        deadline = self.clock.now() + max(0.0, float(timeout))
        while True:
            latest = self._look()
            if latest[0].screen_state in targets:
                return latest
            now = self.clock.now()
            if now >= deadline:
                return latest
            yield
            self._sleep(min(self.timings.poll, max(0.0, deadline - now)))

    def _after_a_tap(self, shown):
        """What EAB does with what followed one of its opening taps: it is looked at where it stands; a screen that
        is none of those gets EAB's 0.4 seconds first."""
        following = yield from self._wait_for_states(shown, self.config['bag_transition_timeout_sec'])
        if following[0].screen_state not in shown:
            yield
            self._sleep(self.timings.poll)
        return following

    # ---- the handlers (EAB _handle_*) ----

    def _check_bag(self, observation, frame):
        self.status.stats.bag_checks += 1
        self._tap(frame, observation.bag_button_pos or self._point('bag_area'))
        return (yield from self._after_a_tap(AFTER_THE_BAG_TAP))

    def _clear_bag(self, observation, frame):
        """Sell All; a storage that is empty is closed without selling."""
        sell_active = observation.details.get('sell_button_active', True)
        if not sell_active:
            yield
            self._sleep(self.timings.poll)
            self._guard()
            recheck = self._look()
            if recheck[0].screen_state in MAIN_STATES:
                self.policy.mark_bag_checked(self.clock.now())
                return recheck
            if recheck[0].screen_state is not ScreenState.BAG_OPEN:
                return recheck
            observation, frame = recheck
            sell_active = observation.details.get('sell_button_active', True)

        if not sell_active:
            logger.info('보관함이 비어 있어 일괄 판매 없이 창을 닫습니다.')
            self._tap(frame, self._point('modal_close'))
            following = yield from self._wait_for_states(MAIN_STATES, self.config['bag_transition_timeout_sec'])
            self.policy.mark_bag_checked(self.clock.now())
            return following

        self._tap(frame, observation.confirm_button_pos or self._point('sell_all_button'))
        following = yield from self._wait_for_states(MAIN_STATES, self.config['bag_transition_timeout_sec'])
        if following[0].screen_state in MAIN_STATES:
            self.status.stats.bag_clears += 1
            self.policy.mark_bag_checked(self.clock.now())
            if self.policy.record_bag_sell():
                logger.info('장비 일괄 판매 %d회가 누적되어 업그레이드 확인을 다시 활성화합니다.',
                            self.config['upgrade_retry_sell_count'])
            self._mission_claim_pending = True
            logger.info('보관함 일괄 판매 완료 후 메인 화면으로 복귀했습니다.')
            return following

        if following[0].screen_state is ScreenState.BAG_OPEN:
            logger.info('일괄 판매 후 보관함 창이 남아 있어 닫기 영역을 누릅니다.')
            self._tap(following[1], self._point('modal_close'))
            following = yield from self._wait_for_states(MAIN_STATES, self.config['bag_transition_timeout_sec'])
        self.policy.mark_bag_checked(self.clock.now())
        return following

    def _activate_fever(self, observation, frame):
        """The fever button, then whether the fever came on. A tap that did nothing holds the next one back."""
        self.status.stats.fever_attempts += 1
        self._tap(frame, observation.fever_button_pos or self._point('fever_button'))
        if (yield from self._verify_fever(self.config['fever_verify_timeout_sec'])):
            self.status.stats.fever_activations += 1
            self.policy.clear_fever_backoff()
            self._mission_claim_pending = True
            logger.info('피버 버튼을 발동했습니다.')
        else:
            self.status.stats.fever_no_effect_backoffs += 1
            self.policy.mark_fever_no_effect(self.clock.now(), self.config['fever_rest_backoff_sec'])
            logger.info('피버 발동이 확인되지 않아 휴식/미발동 상태로 판단하고 %s초 동안 재시도를 보류합니다.',
                        self.config['fever_rest_backoff_sec'])

    def _verify_fever(self, timeout):
        """EAB verify_fever_activated: True once the fever runs, or once the button went out; False at the timeout."""
        deadline = self.clock.now() + max(0.0, float(timeout))
        while True:
            observation, _ = self._look()
            state = observation.screen_state
            if state is ScreenState.MAIN_FEVER_ACTIVE:
                return True
            if state in (ScreenState.MAIN_ACTIVE, ScreenState.MAIN_RESTING) and not observation.fever_ready:
                return True
            now = self.clock.now()
            if now >= deadline:
                return False
            yield
            self._sleep(min(self.timings.poll, max(0.0, deadline - now)))

    def _close_popup(self, observation, frame, reason):
        """A reward, a level-up, a challenge's result or its failure: the button that was seen, else the close area."""
        if reason == 'challenge_failed':
            logger.info('승급 도전 실패 팝업이 감지되어 돌아가기 버튼을 누릅니다.')
            self.status.stats.challenges_failed += 1
        elif reason == 'challenge_result':
            logger.info('승급 도전 성공 팝업을 닫습니다.')
        else:
            logger.info('안내/레벨업 팝업을 닫습니다.')
        self._tap(frame, observation.confirm_button_pos or self._point('modal_close'))
        following = yield from self._wait_for_states(BACK_FROM_A_POPUP, self.config['bag_transition_timeout_sec'])
        if reason == 'challenge_failed':
            self.policy.mark_challenge_failed(self.clock.now(), self.config['challenge_backoff_sec'])
            if self.config['challenge_retry_upgrade_count'] == 0:
                logger.info('도전 재시도 업그레이드 사이클이 0회로 설정되어 이후 자동 도전하기를 재시도하지 않습니다.')
            else:
                logger.info('업그레이드 사이클 %d회 완료 전까지 자동 도전하기를 보류합니다.',
                            self.config['challenge_retry_upgrade_count'])
        elif reason == 'challenge_result':
            self.policy.clear_challenge_backoff()
        return following

    def _open_upgrade(self, observation, frame, reason):
        if reason == 'upgrade_new_badge':
            self.policy.mark_upgrade_new_checked()
            logger.info('새 업그레이드 표시(N)가 감지되어 작업 전 업그레이드 창 진입을 시도합니다.')
        else:
            logger.info('업그레이드 가능 화살표가 감지되어 업그레이드 창을 엽니다.')
        self._tap(frame, observation.upgrade_button_pos or self._point('upgrade_icon'))
        return (yield from self._after_a_tap(AFTER_THE_ANVIL_TAP))

    def _complete_upgrade_cycle(self):
        """A look at a main screen ends a visit in which at least one upgrade was made (EAB)."""
        if self._upgrades_in_cycle <= 0:
            return
        self._upgrades_in_cycle = 0
        if self.policy.record_upgrade_cycle_completed():
            logger.info('업그레이드 사이클 %d회가 완료되어 자동 도전하기를 다시 활성화합니다.',
                        self.config['challenge_retry_upgrade_count'])

    def _close_upgrade_and_backoff(self):
        self._tap(self._last, self._point('upgrade_close'))
        following = yield from self._wait_for_states(MAIN_STATES, self.config['bag_transition_timeout_sec'])
        self.policy.mark_upgrade_unavailable()
        self._complete_upgrade_cycle()
        if self.config['upgrade_retry_sell_count'] == 0:
            logger.info('업그레이드 재시도 판매 횟수가 0회로 설정되어 이후 자동 업그레이드를 재시도하지 않습니다.')
        else:
            logger.info('장비 일괄 판매 %d회 완료 후 업그레이드를 다시 확인합니다.', self.config['upgrade_retry_sell_count'])
        return following

    def _perform_upgrade(self, observation, frame):
        """The leftmost card, as often as it takes, at the most EAB's number per visit; the drawer is closed when the
        cost shows red, when a tap has no effect, or at the end."""
        current = observation
        for _ in range(self.config['max_upgrades_per_visit']):
            if current.details.get('first_upgrade_red_cost', False):
                logger.info('업그레이드 비용 부족(빨간색 표시)으로 업그레이드 창을 닫습니다.')
                return (yield from self._close_upgrade_and_backoff())
            before = self.perception.first_upgrade_card(self._last.image)
            self._tap(frame, current.confirm_button_pos or self._point('upgrade_first_button'))
            deadline = self.clock.now() + self.config['upgrade_effect_timeout_sec']
            left_drawer = False
            while True:
                latest, latest_frame = self._look()
                state = latest.screen_state
                if state in A_POPUP:
                    return latest, latest_frame
                if state is not ScreenState.UPGRADE_OPEN:
                    left_drawer = True
                else:
                    changed = self.perception.card_changed(before, self.perception.first_upgrade_card(latest_frame.image))
                    if left_drawer or changed:
                        yield
                        self._sleep(UPGRADE_SETTLE)
                        latest, latest_frame = self._look()
                        if latest.screen_state in A_POPUP:
                            return latest, latest_frame
                        self.status.stats.upgrades_completed += 1
                        self._upgrades_in_cycle += 1
                        logger.info('업그레이드 1회를 완료했습니다. (누적 %d회)', self.status.stats.upgrades_completed)
                        if latest.screen_state is not ScreenState.UPGRADE_OPEN:
                            if latest.screen_state in MAIN_STATES:
                                self._complete_upgrade_cycle()
                            return latest, latest_frame
                        current, frame = latest, latest_frame
                        break
                now = self.clock.now()
                if now >= deadline:
                    logger.info('업그레이드 반응이 없어(비용 부족) 업그레이드 창을 닫습니다.')
                    return (yield from self._close_upgrade_and_backoff())
                yield
                self._sleep(min(self.timings.poll, max(0.0, deadline - now)))
        return (yield from self._close_upgrade_and_backoff())

    def _open_challenge(self, observation, frame):
        logger.info('도전하기 버튼(초록불 4개)이 활성화되어 도전하기 팝업을 엽니다.')
        self._tap(frame, observation.challenge_button_pos or self._point('challenge_top_button'))
        following = yield from self._wait_for_states(AFTER_THE_CHALLENGE_TAP, self.config['bag_transition_timeout_sec'])
        if following[0].screen_state not in AFTER_THE_CHALLENGE_TAP:
            self.policy.mark_challenge_backoff(self.clock.now(), self.config['challenge_backoff_sec'])
            yield
            self._sleep(self.timings.poll)
        return following

    def _start_challenge(self, observation, frame):
        """The popup's own button, and only with its four lights on. A challenge that does not begin is not pressed
        again at once (EAB's wait)."""
        popup_ready = bool(observation.details.get('popup_challenge_ready', observation.challenge_ready))
        backoff = self.config['challenge_backoff_sec']
        if not popup_ready:
            logger.info('도전하기 팝업의 초록불 4개가 확인되지 않아 팝업을 닫습니다.')
            self._tap(frame, observation.confirm_button_pos or self._point('modal_close'))
            following = yield from self._wait_for_states(MAIN_STATES, self.config['bag_transition_timeout_sec'])
            self.policy.mark_challenge_backoff(self.clock.now(), backoff)
            return following

        logger.info('도전하기 팝업에서 하단 도전하기 버튼(초록불 4개 확인)을 클릭합니다.')
        self._tap(frame, observation.confirm_button_pos or self._point('challenge_popup_button'))
        started_at = self.clock.now()
        deadline = started_at + self.config['challenge_start_timeout_sec']
        saw_leave = False
        while True:
            latest, latest_frame = self._look()
            state = latest.screen_state
            if state is not ScreenState.CHALLENGE_OPEN:
                saw_leave = True
            if state in CHALLENGE_BEGUN:
                self.status.stats.challenges_started += 1
                self.policy.mark_challenge_backoff(self.clock.now(), backoff)
                if state is ScreenState.CHALLENGE_RUNNING:
                    logger.info('도전하기가 시작되었습니다. 완료될 때까지 대기합니다.')
                else:
                    logger.info('도전하기 진입 요청을 완료했습니다. (누적 %d회)', self.status.stats.challenges_started)
                return latest, latest_frame
            now = self.clock.now()
            if not saw_leave and (now - started_at) >= self.config['bag_transition_timeout_sec']:
                break
            if now >= deadline:
                if saw_leave:
                    self.status.stats.challenges_started += 1
                    self.policy.mark_challenge_backoff(now, backoff)
                    logger.info('도전하기 시작 후 화면 전환을 계속 확인합니다.')
                    return None
                break
            yield
            self._sleep(min(self.timings.poll, max(0.0, deadline - now)))

        logger.info('도전하기 버튼 클릭 후 화면 전환이 확인되지 않아 팝업을 닫습니다.')
        self._tap(self._last, self._point('modal_close'))
        following = yield from self._wait_for_states(MAIN_STATES, self.config['bag_transition_timeout_sec'])
        self.policy.mark_challenge_backoff(self.clock.now(), backoff)
        return following

    def _claim_mission_due(self, observation, now) -> bool:
        """EAB _should_claim_mission_now: a claim is owed (after a sale or a fever) and the screen is a main one; not
        when the fever could be used instead."""
        if not self._mission_claim_pending or self.config['mission_tap_count'] <= 0:
            return False
        if observation.screen_state not in (ScreenState.MAIN_ACTIVE, ScreenState.MAIN_RESTING):
            return False
        fever_imminent = (self.settings.auto_fever and observation.fever_ready
                          and not self.policy.is_fever_in_backoff(now))
        return not fever_imminent

    def _claim_mission(self):
        """EAB _handle_claim_mission: the top-right mission box, EAB's number of taps, on the frame that showed the
        main screen (EAB does not look between the taps either)."""
        self._mission_claim_pending = False
        count = self.config['mission_tap_count']
        for index in range(count):
            self._tap(self._last, self._point('mission_box'), self.timings.mission_tap_delay)
            if index + 1 < count:
                yield
                self._sleep(self.config['mission_tap_interval_sec'])
        self.status.stats.mission_claims += 1
        logger.info('우상단 미션 박스를 %d회 클릭했습니다.', count)
```

<!-- file: resource-project/agent/eabmobile/maa/event_perception.py -->
```python
"""The event port's reader: EAB's minigame observer (src/event/events/minigame/observer.py, classify_frame) in NumPy.
The screen is told by its icons and its colours, never by its lettering, so the Korean and the English game read the
same. The templates are what tools/convert_event.py made of EAB's (maa/data/event_templates.npz); the regions,
thresholds and points are EAB's screen_layout.json (event/data/event_layout.json)."""
from pathlib import Path

import numpy as np

from ..event.layout import event_layout
from ..event.perception import Observation, ScreenState
from . import cv
from .matching import matches_fixed_mask, ncc_map

ARCHIVE = Path(__file__).resolve().parent / 'data' / 'event_templates.npz'


def load_templates(archive=ARCHIVE) -> dict:
    """The templates of the event: <marker>_bgr, and <marker>_mask where EAB excludes part of the marker."""
    with np.load(archive) as data:
        return {name: data[name] for name in data.files}


def _crop(frame, roi):
    x, y, w, h = (int(value) for value in roi)
    return frame[y:y + h, x:x + w]


def _hsv(bgr):
    return cv.bgr2hsv(bgr)


def _count(hsv, hue, saturation, value):
    """The pixels whose hue is in `hue` (a range, with the wrap-around of red given as a second range), and whose
    saturation and value are at least the given ones."""
    low, high = hue[0]
    inside = (hsv[:, :, 0] >= low) & (hsv[:, :, 0] <= high)
    if len(hue) > 1:
        low, high = hue[1]
        inside |= (hsv[:, :, 0] >= low) & (hsv[:, :, 0] <= high)
    return int((inside & (hsv[:, :, 1] >= saturation) & (hsv[:, :, 2] >= value)).sum())


RED = ((0, 10), (170, 255))
CYAN, FIRE, FEVER_BORDER, ARROW = ((82, 105),), ((0, 32),), ((0, 30),), ((0, 25), (170, 255))
COST_YELLOW, COST_RED, CHALLENGE_GREEN = ((15, 38),), ((0, 10), (168, 255)), ((35, 85),)
# EAB's eight colour counts, as (region kind, hue, saturation, value)
COUNTS = {
    'red': (RED, 120, 90),
    'cyan': (CYAN, 140, 150),
    'fire': (FIRE, 110, 200),
    'fever_border': (FEVER_BORDER, 140, 180),
    'arrow': (ARROW, 110, 160),
    'cost_yellow': (COST_YELLOW, 100, 150),
    'cost_red': (COST_RED, 110, 120),
    'challenge_green': (CHALLENGE_GREEN, 80, 80),
}


SCORE_KEY = {'challenge_fail_back_button': 'challenge_fail_back'}


class EventScreenReader:
    """Classifies 1280x720 BGR frames with EAB's rules. The layout and the templates are read once."""

    def __init__(self, arrays=None, layout=None):
        self.layout = layout if layout is not None else event_layout()
        self.arrays = arrays if arrays is not None else load_templates()

    def bind(self, *adapters) -> None:
        """Every call of a slice arrives with a new context and re-binds what the runner holds (ScriptSlice._slice).
        Nothing is asked of MaaFramework here — the markers are read in NumPy — so there is nothing to re-bind."""

    @staticmethod
    def _count(kind, bgr):
        hue, saturation, value = COUNTS[kind]
        return _count(_hsv(bgr), hue, saturation, value)

    def _match(self, frame, name):
        """EAB _match_marker: the best score of the marker's template in the marker's region, and the centre of the
        match on the screen."""
        roi = self.layout['markers'][name]['roi']
        template = self.arrays[name + '_bgr']
        scores = ncc_map(_crop(frame, roi), template)
        index = int(np.argmax(scores))
        my, mx = divmod(index, scores.shape[1])
        return (float(scores.flat[index]),
                (int(roi[0] + mx + template.shape[1] // 2), int(roi[1] + my + template.shape[0] // 2)))

    def _masked(self, frame, name):
        """EAB _matches_masked_marker: the marker compared where it lies (its region is its own size), without a search."""
        marker = self.layout['markers'][name]
        template = self.arrays[name + '_bgr']
        sample = _crop(frame, marker['roi'])
        if sample.shape[:2] != template.shape[:2]:
            return False
        return matches_fixed_mask(sample, template, self.arrays.get(name + '_mask'),
                                  float(marker.get('threshold', 0.88)), float(marker.get('max_error', 0.10)))

    def _measure_dots(self, frame, cfg):
        """EAB _measure_challenge_dots: whether all four lights of a Challenge button are on, and their pixel counts."""
        if not cfg:
            return False, []
        minimum = int(cfg.get('min_pixels_per_dot', 50))
        counts = [self._count('challenge_green', _crop(frame, slot)) for slot in (cfg.get('slots') or [])]
        return len(counts) == 4 and all(count >= minimum for count in counts), counts

    def first_upgrade_card(self, image):
        """The leftmost card of the upgrade drawer (a copy), or None without a frame."""
        if image is None or not isinstance(image, np.ndarray) or image.size == 0:
            return None
        cfg = self.layout.get('color_regions', {}).get('upgrade_first_card')
        if not cfg:
            return None
        return _crop(np.asarray(image)[:, :, :3], cfg['roi']).copy()

    def card_changed(self, before, after):
        """Whether the leftmost card looks different after the tap than before (EAB card_changed)."""
        if before is None or after is None or before.shape != after.shape:
            return False
        minimum = float(self.layout.get('color_regions', {}).get('upgrade_first_card', {}).get('min_change_diff', 8.0))
        return float(np.abs(before.astype(np.float32) - after.astype(np.float32)).mean()) >= minimum

    def _point(self, key):
        coords = self.layout.get('points', {}).get(key)
        if not coords or len(coords) != 2:
            raise ValueError(f'레이아웃 좌표가 누락되었습니다: {key}')
        return (int(coords[0]), int(coords[1]))

    def _levelup_banner(self, frame, details):
        """The forge's level-up popup: a white band across the screen over a dimmed game, its top dimmed too."""
        cfg = self.layout.get('popup_regions', {}).get('levelup_banner')
        if not cfg:
            return False
        white = float((_crop(frame, cfg['white_band_roi']).min(axis=2) > 225).mean())
        below = float(_crop(frame, cfg['below_band_roi']).mean())
        top = float(_crop(frame, cfg['top_dim_roi']).mean())
        details['levelup_white_frac'] = round(white, 4)
        details['levelup_below_mean'] = round(below, 2)
        details['levelup_top_mean'] = round(top, 2)
        return white >= float(cfg['min_white_fraction']) and below <= float(cfg['max_below_mean']) and top <= float(cfg['max_top_mean'])

    def classify(self, image, timestamp=0.0):
        """EAB classify_frame: the state of a 1280x720 BGR screen (a fourth channel is dropped; another size is read as
        it lies). The first of EAB's conditions that holds."""
        if image is None or not isinstance(image, np.ndarray) or image.size == 0:
            raise ValueError('빈 프레임은 판별할 수 없습니다.')
        frame = np.asarray(image)
        if frame.ndim == 3 and frame.shape[2] == 4:
            frame = frame[:, :, :3]
        markers = self.layout['markers']
        regions = self.layout['color_regions']

        # every marker but the sell-all button, which is compared where it lies (EAB asks no score of it)
        scores, found = {}, {}
        for name in markers:
            if name != 'sell_all_button':
                scores[name], found[name] = self._match(frame, name)

        def seen(name):
            return scores[name] >= float(markers[name].get('threshold', 0.85))

        # EAB names the failure button's score `challenge_fail_back_score`
        details = {SCORE_KEY.get(name, name) + '_score': round(scores[name], 4) for name in scores}
        chest_ok, coin_ok = seen('bag_chest'), seen('coin_icon')
        corner_ok = seen('storage_modal_corner')
        upgrade_corner_ok = seen('upgrade_drawer_corner')
        challenge_corner_ok = seen('challenge_modal_corner')
        running_ok = seen('challenge_running_gem')
        retry_icon_ok = seen('challenge_retry_icon')
        result_corner_ok = seen('challenge_result_corner')
        watermark_ok = seen('challenge_result_watermark')
        fail_back_ok = seen('challenge_fail_back_button')
        on_main = chest_ok and coin_ok

        if corner_ok:
            sell_active = self._masked(frame, 'sell_all_button')
            details['sell_button_active'] = sell_active
            if sell_active or not on_main:
                confirm = self._point('sell_all_button') if sell_active else self._point('modal_close')
                return Observation(screen_state=ScreenState.BAG_OPEN, confirm_button_pos=confirm, details=details)

        if upgrade_corner_ok and not on_main:
            cost = regions.get('upgrade_first_cost')
            if cost:
                red_px = self._count('cost_red', _crop(frame, cost['roi']))
                yellow_px = self._count('cost_yellow', _crop(frame, cost['roi']))
                details['upgrade_cost_red_px'] = red_px
                details['upgrade_cost_yellow_px'] = yellow_px
                details['first_upgrade_red_cost'] = (red_px >= int(cost.get('min_red_pixels', 35))) and (red_px >= yellow_px)
            return Observation(screen_state=ScreenState.UPGRADE_OPEN, confirm_button_pos=self._point('upgrade_first_button'),
                               details=details)

        if challenge_corner_ok and not corner_ok and not upgrade_corner_ok and not on_main:
            popup_ready, popup_counts = self._measure_dots(frame, regions.get('challenge_popup_dots'))
            details['challenge_popup_dots'] = popup_counts
            details['popup_challenge_ready'] = popup_ready
            return Observation(screen_state=ScreenState.CHALLENGE_OPEN, challenge_ready=popup_ready,
                               confirm_button_pos=self._point('challenge_popup_button') if popup_ready else self._point('modal_close'),
                               details=details)

        if result_corner_ok and watermark_ok and not corner_ok and not upgrade_corner_ok and not challenge_corner_ok and not on_main:
            return Observation(screen_state=ScreenState.CHALLENGE_RESULT, confirm_button_pos=self._point('challenge_result_confirm'),
                               details=details)

        if result_corner_ok and fail_back_ok and not watermark_ok and not corner_ok and not upgrade_corner_ok \
                and not challenge_corner_ok and not on_main:
            return Observation(screen_state=ScreenState.CHALLENGE_FAILED, confirm_button_pos=found['challenge_fail_back_button'],
                               details=details)

        if (running_ok or retry_icon_ok) and not on_main:
            return Observation(screen_state=ScreenState.CHALLENGE_RUNNING, details=details)

        if on_main:
            bag_full_cfg = regions['bag_full_badge']
            stamina_cfg = regions['stamina_working']
            fever_cfg = regions['fever_ready_flame']
            fever_active_cfg = regions.get('fever_active_border')
            upgrade_arrow_cfg = regions.get('upgrade_available_arrow')
            upgrade_new_cfg = regions.get('upgrade_new_badge')

            red_px = self._count('red', _crop(frame, bag_full_cfg['roi']))
            cyan_px = self._count('cyan', _crop(frame, stamina_cfg['roi']))
            fire_px = self._count('fire', _crop(frame, fever_cfg['roi']))
            fever_active_px = self._count('fever_border', _crop(frame, fever_active_cfg['roi'])) if fever_active_cfg else 0
            upgrade_arrow_px = self._count('arrow', _crop(frame, upgrade_arrow_cfg['roi'])) if upgrade_arrow_cfg else 0
            upgrade_new_badge_px = self._count('arrow', _crop(frame, upgrade_new_cfg['roi'])) if upgrade_new_cfg else 0

            bag_full = red_px >= int(bag_full_cfg['min_pixels'])
            is_working = cyan_px >= int(stamina_cfg['min_pixels'])
            fever_active = bool(fever_active_cfg) and fever_active_px >= int(fever_active_cfg['min_pixels'])
            fever_ready = (not fever_active) and (fire_px >= int(fever_cfg['min_pixels']))
            upgrade_available = bool(upgrade_arrow_cfg) and upgrade_arrow_px >= int(upgrade_arrow_cfg['min_pixels'])
            upgrade_new_badge = bool(upgrade_new_cfg) and upgrade_new_badge_px >= int(upgrade_new_cfg['min_pixels'])
            challenge_ready, top_counts = self._measure_dots(frame, regions.get('challenge_top_dots'))

            details.update({
                'bag_full_red_px': red_px,
                'stamina_cyan_px': cyan_px,
                'fever_fire_px': fire_px,
                'fever_active_border_px': fever_active_px,
                'upgrade_arrow_px': upgrade_arrow_px,
                'upgrade_new_badge_px': upgrade_new_badge_px,
                'challenge_top_dots': top_counts,
            })

            if bag_full:
                state = ScreenState.BAG_FULL
            elif fever_active:
                state = ScreenState.MAIN_FEVER_ACTIVE
            elif is_working:
                state = ScreenState.MAIN_ACTIVE
            else:
                state = ScreenState.MAIN_RESTING

            return Observation(
                screen_state=state,
                fever_ready=fever_ready,
                is_resting=(state == ScreenState.MAIN_RESTING),
                bag_full_indicator=bag_full,
                upgrade_available=upgrade_available,
                upgrade_new_badge=upgrade_new_badge,
                challenge_ready=challenge_ready,
                fever_button_pos=self._point('fever_button'),
                bag_button_pos=self._point('bag_area'),
                upgrade_button_pos=self._point('upgrade_icon') if (upgrade_available or upgrade_new_badge) else None,
                challenge_button_pos=self._point('challenge_top_button') if challenge_ready else None,
                details=details,
            )

        if self._levelup_banner(frame, details):
            return Observation(screen_state=ScreenState.REWARD_POPUP, confirm_button_pos=self._point('modal_close'),
                               details=details)

        return Observation(screen_state=ScreenState.UNKNOWN, details=details)
```

<!-- file: tools/convert_event.py -->
```python
"""Convert EAB's minigame event templates for this project.

Usage: python tools/convert_event.py --eab /path/to/EAB

EAB's event observer (src/event/events/minigame/observer.py) reads each marker of its screen layout as BGR with its
alpha ignored, and turns the marker's `exclusions` into holes of a mask (src/chaos/template_masks.py
apply_exclusions). This writes that result once, so that the agent needs no image decoder:
  resource-project/agent/eabmobile/maa/data/event_templates.npz   <marker>_bgr (HxWx3 uint8) per marker, <marker>_mask
                                                                   (bool) where a marker has exclusions
  resource-project/agent/eabmobile/event/data/event_layout.json   EAB's screen_layout.json, unchanged
  resource-project/agent/eabmobile/event/data/event_config.json   EAB's event_config.json, unchanged
The markers are matched in NumPy only (their regions are small), so no PNG is written for MaaFramework.
Reads EAB data files only; never imports or runs EAB code. Needs numpy and Pillow.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'maa' / 'data' / 'event_templates.npz'
DATA = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'event' / 'data'
PACKAGE = Path('src/event/events/minigame')


def read_bgr(path):
    """EAB's read_image with IMREAD_COLOR: 8-bit BGR, the alpha channel dropped."""
    with Image.open(path) as image:
        rgb = np.asarray(image.convert('RGB'))
    return np.ascontiguousarray(rgb[:, :, ::-1])


def cut(source, definition, name):
    """EAB's loader for one event marker: the image as it is, the exclusion rectangles as holes of a mask."""
    height, width = source.shape[:2]
    mask = np.ones((height, width), bool)
    for x, y, w, h in definition.get('exclusions', []):
        if min(x, y) < 0 or min(w, h) <= 0 or x + w > width or y + h > height:
            raise SystemExit(f'exclusion outside the marker: {name}')
        mask[y:y + h, x:x + w] = False
    if not mask.any():
        raise SystemExit(f'empty mask: {name}')
    return source, mask


def convert(eab):
    """The arrays of the archive; the two layout files are copied as they are."""
    layout = json.loads((eab / PACKAGE / 'screen_layout.json').read_text(encoding='utf-8'))
    arrays = {}
    for name, marker in layout['markers'].items():
        bgr, mask = cut(read_bgr(eab / marker['file']), marker, name)
        arrays[f'{name}_bgr'] = bgr
        if not mask.all():
            arrays[f'{name}_mask'] = mask
        print(f'{name}: {bgr.shape[1]}x{bgr.shape[0]}' + ('' if mask.all() else f', excluded {1 - mask.mean():.0%}'))
    DATA.mkdir(parents=True, exist_ok=True)
    for source, target in (('screen_layout.json', 'event_layout.json'), ('event_config.json', 'event_config.json')):
        data = (eab / PACKAGE / source).read_bytes()
        if not (DATA / target).exists() or (DATA / target).read_bytes() != data:
            (DATA / target).write_bytes(data)
    return arrays


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--eab', required=True, help='path to a checkout of pelierze/EAB')
    args = parser.parse_args()
    arrays = convert(Path(args.eab))
    np.savez_compressed(ARCHIVE, **arrays)
    print('wrote', ARCHIVE.relative_to(ROOT), f'({len(arrays)} arrays, {ARCHIVE.stat().st_size // 1024} KB)')


if __name__ == '__main__':
    main()
```

<!-- file: resource-project/resource/pipeline/event.json -->
```json
{
  "EventPrepare": {
    "recognition": "DirectHit",
    "action": "Custom",
    "custom_action": "GamePrepare",
    "next": [
      "EventLaunch"
    ]
  },
  "EventLaunch": {
    "recognition": "DirectHit",
    "action": "StartApp",
    "package": "com.stove.epic7.google",
    "post_delay": 2000,
    "next": [
      "EventBegin"
    ]
  },
  "EventBegin": {
    "recognition": "DirectHit",
    "action": "Custom",
    "custom_action": "EventSlice",
    "pre_delay": 0,
    "post_delay": 0,
    "rate_limit": 0,
    "timeout": -1,
    "next": [
      "EventBegin"
    ]
  },
  "EventOptAutoFever": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {
      "auto_fever": true
    }
  },
  "EventOptAutoUpgrade": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {
      "auto_upgrade": true
    }
  },
  "EventOptAutoChallenge": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {
      "auto_challenge": true
    }
  }
}
```

<!-- file: tests/test_event_settings.py -->
```python
"""The event's settings: EAB's "이벤트" tab (gui.py _start_event_bot) as the host sends them. Standard library only."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'resource-project' / 'agent'))
from eabmobile.event.settings import EventSettings
from eabmobile.event.layout import event_config


class Defaults(unittest.TestCase):
    def test_eab_s_defaults(self):
        settings = EventSettings()
        self.assertEqual(settings, EventSettings(bag_check_minutes=5.0, auto_fever=True, auto_upgrade=True,
                                                 upgrade_retry_sells=3, auto_challenge=True, challenge_retry_upgrades=1))
        self.assertEqual(settings.bag_check_interval_sec, 300.0)

    def test_the_constants_that_are_not_options_are_eab_s(self):
        """EAB's event_config.json: what the runner waits and how often it retries. Not options in EAB's GUI."""
        config = event_config()
        self.assertEqual({key: config[key] for key in (
            'auto_fever', 'auto_upgrade', 'auto_challenge', 'bag_check_interval_sec', 'poll_interval_sec', 'fever_rest_backoff_sec',
            'fever_verify_timeout_sec', 'bag_transition_timeout_sec', 'upgrade_retry_sell_count', 'upgrade_effect_timeout_sec',
            'max_upgrades_per_visit', 'challenge_backoff_sec', 'challenge_start_timeout_sec', 'challenge_retry_upgrade_count',
            'mission_tap_count', 'mission_tap_interval_sec', 'max_consecutive_unknown', 'end_time')}, {
            'auto_fever': True, 'auto_upgrade': True, 'auto_challenge': True, 'bag_check_interval_sec': 300.0,
            'poll_interval_sec': 2.0, 'fever_rest_backoff_sec': 20.0, 'fever_verify_timeout_sec': 3.0,
            'bag_transition_timeout_sec': 5.0, 'upgrade_retry_sell_count': 3, 'upgrade_effect_timeout_sec': 3.5,
            'max_upgrades_per_visit': 30, 'challenge_backoff_sec': 15.0, 'challenge_start_timeout_sec': 10.0,
            'challenge_retry_upgrade_count': 1, 'mission_tap_count': 5, 'mission_tap_interval_sec': 0.5,
            'max_consecutive_unknown': 5, 'end_time': None})
        self.assertEqual((config['poll_interval_sec'], config['max_consecutive_unknown']), (2.0, 5))


class FromTheHost(unittest.TestCase):
    def test_the_numbers_come_as_strings_and_the_switches_as_words(self):
        settings = EventSettings.from_param({'bag_check_minutes': '2.5', 'upgrade_retry_sells': '0', 'challenge_retry_upgrades': '2',
                                             'auto_fever': 'No', 'auto_upgrade': False, 'auto_challenge': 'true'})
        self.assertEqual(settings, EventSettings(bag_check_minutes=2.5, upgrade_retry_sells=0, challenge_retry_upgrades=2,
                                                 auto_fever=False, auto_upgrade=False, auto_challenge=True))

    def test_nothing_sent_is_eab_s_defaults(self):
        self.assertEqual(EventSettings.from_param({}), EventSettings())
        self.assertEqual(EventSettings.from_param(None), EventSettings())

    def test_what_eab_s_dialog_would_refuse_is_refused_before_anything_is_pressed(self):
        for data in ({'bag_check_minutes': '0'}, {'bag_check_minutes': '-1'}, {'bag_check_minutes': '다섯'}, {'bag_check_minutes': ''},
                     {'bag_check_minutes': 'nan'}, {'bag_check_minutes': 'inf'}, {'bag_check_minutes': True},
                     {'upgrade_retry_sells': '-1'}, {'upgrade_retry_sells': '1.5'}, {'upgrade_retry_sells': 'a'},
                     {'upgrade_retry_sells': '1000'}, {'challenge_retry_upgrades': '-2'}, {'challenge_retry_upgrades': True},
                     {'auto_fever': 'maybe'}, {'auto_fever': 1}, {'auto_challenge': None}, {'unknown': 1}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                EventSettings.from_param(data)

    def test_a_minute_may_be_a_fraction_but_not_infinite(self):
        self.assertEqual(EventSettings.from_param({'bag_check_minutes': '0.5'}).bag_check_interval_sec, 30.0)
        self.assertEqual(EventSettings(bag_check_minutes=0.25).bag_check_interval_sec, 15.0)
        for value in (float('inf'), float('nan'), 0, -0.0, True, '5'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                EventSettings(bag_check_minutes=value)

    def test_the_journal_gets_them_as_a_dict(self):
        self.assertEqual(EventSettings(upgrade_retry_sells=0).as_dict(), EventSettings().as_dict() | {'upgrade_retry_sells': 0})


if __name__ == '__main__':
    unittest.main()
```

<!-- file: tests/test_event_policy.py -->
```python
"""The event's decisions (eabmobile/event/policy.py): EAB's MinigamePolicy, rule by rule. Standard library only."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'resource-project' / 'agent'))
from eabmobile.event.perception import Action, Observation, ScreenState as S
from eabmobile.event.policy import EventPolicy
from eabmobile.event.settings import EventSettings

ACTIVE = dict(fever_button_pos=(1031, 650), bag_button_pos=(892, 650))


def on(state, **flags):
    return Observation(screen_state=state, **ACTIVE, **flags)


class Screens(unittest.TestCase):
    def setUp(self):
        self.policy = EventPolicy(EventSettings(), start_time=0.0)

    def decide(self, observation, now=10.0):
        return self.policy.decide(observation, now).action

    def test_a_popup_is_closed_and_an_open_window_is_worked_where_it_stands(self):
        for state in (S.CONFIRM_POPUP, S.REWARD_POPUP, S.CHALLENGE_RESULT, S.CHALLENGE_FAILED):
            with self.subTest(state=state):
                self.assertEqual(self.policy.decide(Observation(screen_state=state), 0.0), (Action.CLOSE_POPUP, state.value))
        self.assertEqual(self.decide(Observation(screen_state=S.BAG_OPEN)), Action.CLEAR_BAG)
        self.assertEqual(self.decide(Observation(screen_state=S.UPGRADE_OPEN)), Action.PERFORM_UPGRADE)
        self.assertEqual(self.decide(Observation(screen_state=S.CHALLENGE_OPEN)), Action.START_CHALLENGE)
        self.assertEqual(self.policy.decide(Observation(screen_state=S.CHALLENGE_RUNNING), 0.0).reason, 'challenge_running')
        self.assertEqual(self.policy.decide(Observation(), 0.0), (Action.WAIT, 'unknown_screen'))

    def test_the_bag_is_looked_at_when_its_interval_has_passed(self):
        self.assertEqual(self.decide(on(S.MAIN_ACTIVE), now=299.9), Action.WAIT)
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE), 300.0), (Action.CHECK_BAG, 'periodic_bag_check'))
        self.assertEqual(self.policy.seconds_until_next_bag_check(0.0), 300.0)
        self.policy.mark_bag_checked(300.0)
        self.assertEqual(self.decide(on(S.MAIN_ACTIVE), now=599.0), Action.WAIT)
        self.assertEqual(self.decide(on(S.MAIN_ACTIVE), now=600.0), Action.CHECK_BAG)
        self.assertEqual(self.policy.seconds_until_next_bag_check(350.0), 250.0)
        self.assertEqual(self.policy.seconds_until_next_bag_check(650.0), 0.0)

    def test_the_interval_is_the_option_s(self):
        policy = EventPolicy(EventSettings(bag_check_minutes=1), start_time=0.0)
        self.assertEqual(policy.decide(on(S.MAIN_ACTIVE), 59.0).action, Action.WAIT)
        self.assertEqual(policy.decide(on(S.MAIN_ACTIVE), 60.0).action, Action.CHECK_BAG)

    def test_a_full_bag_is_emptied_at_once_whatever_the_clock_says(self):
        self.assertEqual(self.policy.decide(on(S.BAG_FULL), 1.0), (Action.CHECK_BAG, 'bag_full_detected'))
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE, bag_full_indicator=True), 1.0).action, Action.CHECK_BAG)
        self.assertEqual(self.policy.decide(on(S.MAIN_FEVER_ACTIVE, bag_full_indicator=True), 1.0).action, Action.CHECK_BAG)

    def test_the_fever_is_used_when_ready_unless_the_character_rests(self):
        ready = on(S.MAIN_ACTIVE, fever_ready=True)
        self.assertEqual(self.policy.decide(ready, 1.0), (Action.ACTIVATE_FEVER, 'fever_ready'))
        self.assertEqual(self.policy.decide(on(S.BAG_FULL, fever_ready=True), 1.0).action, Action.CHECK_BAG)   # the bag first
        self.assertEqual(self.policy.decide(on(S.MAIN_RESTING, fever_ready=True), 1.0), (Action.WAIT, 'resting_skip_fever'))
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE, fever_ready=True, is_resting=True), 1.0).reason, 'resting_skip_fever')
        # while the fever runs the button is not pressed again, ready or not
        self.assertEqual(self.decide(on(S.MAIN_FEVER_ACTIVE, fever_ready=True)), Action.WAIT)
        off = EventPolicy(EventSettings(auto_fever=False), start_time=0.0)
        self.assertEqual(off.decide(ready, 1.0), (Action.WAIT, 'idle'))

    def test_a_fever_that_did_not_start_is_not_tried_again_until_its_backoff_is_over(self):
        self.policy.mark_fever_no_effect(10.0, 20.0)
        self.assertTrue(self.policy.is_fever_in_backoff(29.9)); self.assertFalse(self.policy.is_fever_in_backoff(30.0))
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE, fever_ready=True), 20.0), (Action.WAIT, 'fever_backoff'))
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE, fever_ready=True), 30.0).action, Action.ACTIVATE_FEVER)
        self.policy.mark_fever_no_effect(40.0, 20.0); self.policy.clear_fever_backoff()
        self.assertFalse(self.policy.is_fever_in_backoff(41.0))

    def test_the_upgrade_drawer_opens_for_an_arrow(self):
        arrow = on(S.MAIN_ACTIVE, upgrade_available=True)
        self.assertEqual(self.policy.decide(arrow, 1.0), (Action.OPEN_UPGRADE, 'upgrade_available'))
        self.assertEqual(self.decide(on(S.MAIN_FEVER_ACTIVE, upgrade_available=True)), Action.WAIT)
        off = EventPolicy(EventSettings(auto_upgrade=False), start_time=0.0)
        self.assertEqual(off.decide(arrow, 1.0), (Action.WAIT, 'idle'))

    def test_the_n_badge_opens_the_drawer_once_before_anything_else(self):
        """EAB v1.8.2: "메인 화면 왼쪽 모루 아이콘에 N 배지가 표시되면 가방 판매나 피버 발동 등 다른 작업보다 먼저". Once
        while the badge stays; again when it went away and came back; not during the sell-count wait."""
        badge = on(S.BAG_FULL, upgrade_new_badge=True, fever_ready=True)
        self.assertEqual(self.policy.decide(badge, 1.0), (Action.OPEN_UPGRADE, 'upgrade_new_badge'))
        self.policy.mark_upgrade_new_checked()
        self.assertEqual(self.policy.decide(badge, 2.0), (Action.CHECK_BAG, 'bag_full_detected'))   # the bag comes next
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE, upgrade_new_badge=True), 3.0).action, Action.WAIT)
        self.policy.decide(on(S.MAIN_ACTIVE), 4.0)   # the badge is gone: the next one is looked at again
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE, upgrade_new_badge=True), 5.0).action, Action.OPEN_UPGRADE)
        self.assertEqual(self.decide(on(S.MAIN_FEVER_ACTIVE, upgrade_new_badge=True)), Action.WAIT)
        off = EventPolicy(EventSettings(auto_upgrade=False), start_time=0.0)
        self.assertEqual(off.decide(on(S.MAIN_ACTIVE, upgrade_new_badge=True), 1.0), (Action.WAIT, 'idle'))

    def test_after_the_drawer_was_closed_for_lack_of_gold_it_opens_again_after_the_configured_sells(self):
        self.policy.mark_upgrade_unavailable()
        self.assertTrue(self.policy.is_upgrade_in_backoff())
        self.assertEqual(self.decide(on(S.MAIN_ACTIVE, upgrade_available=True)), Action.WAIT)
        self.assertEqual(self.decide(on(S.MAIN_ACTIVE, upgrade_new_badge=True)), Action.WAIT)
        self.assertFalse(self.policy.record_bag_sell()); self.assertFalse(self.policy.record_bag_sell())
        self.assertTrue(self.policy.record_bag_sell())   # the third sell (EAB's default of 3)
        self.assertFalse(self.policy.is_upgrade_in_backoff())
        self.assertFalse(self.policy.upgrade_new_checked)
        self.assertFalse(self.policy.record_bag_sell())   # not waiting any more: nothing to unlock
        zero = EventPolicy(EventSettings(upgrade_retry_sells=0), start_time=0.0)
        zero.mark_upgrade_unavailable()
        self.assertFalse(zero.record_bag_sell()); self.assertTrue(zero.is_upgrade_in_backoff())
        one = EventPolicy(EventSettings(upgrade_retry_sells=1), start_time=0.0)
        one.mark_upgrade_unavailable()
        self.assertTrue(one.record_bag_sell())

    def test_the_challenge_is_opened_when_its_four_lights_are_on(self):
        ready = on(S.MAIN_ACTIVE, challenge_ready=True)
        self.assertEqual(self.policy.decide(ready, 1.0), (Action.OPEN_CHALLENGE, 'challenge_ready'))
        self.assertEqual(self.policy.decide(on(S.MAIN_RESTING, challenge_ready=True), 1.0).action, Action.OPEN_CHALLENGE)
        self.assertEqual(self.decide(on(S.MAIN_FEVER_ACTIVE, challenge_ready=True)), Action.WAIT)
        self.assertEqual(self.decide(on(S.BAG_FULL, challenge_ready=True)), Action.CHECK_BAG)   # the bag first
        off = EventPolicy(EventSettings(auto_challenge=False), start_time=0.0)
        self.assertEqual(off.decide(ready, 1.0), (Action.WAIT, 'idle'))

    def test_the_challenge_waits_after_it_was_opened_and_longer_after_a_failure(self):
        ready = on(S.MAIN_ACTIVE, challenge_ready=True)
        self.policy.mark_challenge_backoff(10.0, 15.0)
        self.assertTrue(self.policy.is_challenge_in_backoff(24.9))
        self.assertEqual(self.policy.decide(ready, 24.9), (Action.WAIT, 'idle'))   # passed over like an idle screen
        self.assertEqual(self.policy.decide(ready, 25.0).action, Action.OPEN_CHALLENGE)
        self.policy.mark_challenge_failed(30.0, 15.0)
        self.assertEqual(self.policy.decide(ready, 100.0), (Action.WAIT, 'idle'))   # the wait outlasts its seconds
        self.assertTrue(self.policy.record_upgrade_cycle_completed())   # one cycle with an upgrade (the default)
        self.assertFalse(self.policy.record_upgrade_cycle_completed())   # not waiting any more
        self.assertEqual(self.policy.decide(ready, 100.0).action, Action.OPEN_CHALLENGE)

    def test_after_a_failure_with_zero_cycles_the_challenge_is_not_tried_again(self):
        self.policy = EventPolicy(EventSettings(challenge_retry_upgrades=0), start_time=0.0)
        self.policy.mark_challenge_failed(30.0, 15.0)
        self.assertFalse(self.policy.record_upgrade_cycle_completed())
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE, challenge_ready=True), 100.0).action, Action.WAIT)
        self.policy.clear_challenge_backoff()   # a challenge that succeeded
        self.assertEqual(self.policy.decide(on(S.MAIN_ACTIVE, challenge_ready=True), 100.0).action, Action.OPEN_CHALLENGE)

    def test_two_cycles_when_so_configured(self):
        self.policy = EventPolicy(EventSettings(challenge_retry_upgrades=2), start_time=0.0)
        self.policy.mark_challenge_failed(30.0, 15.0)
        self.assertFalse(self.policy.record_upgrade_cycle_completed())
        self.assertTrue(self.policy.record_upgrade_cycle_completed())

    def test_the_order_of_eab_s_rules(self):
        """EAB's order: a full bag, the bag's interval, the fever, the challenge, the upgrade arrow. A fever that is
        ready but held back (its own wait) holds the whole screen back: EAB returns there, it does not go on."""
        busy = on(S.MAIN_ACTIVE, fever_ready=True, challenge_ready=True, upgrade_available=True)
        self.assertEqual(self.policy.decide(busy, 300.0), (Action.CHECK_BAG, 'periodic_bag_check'))
        self.assertEqual(self.policy.decide(busy, 1.0).action, Action.ACTIVATE_FEVER)
        held = on(S.MAIN_ACTIVE, fever_ready=True, challenge_ready=True, upgrade_available=True)
        self.policy.mark_fever_no_effect(0.0, 100.0)
        self.assertEqual(self.policy.decide(held, 1.0), (Action.WAIT, 'fever_backoff'))
        resting = on(S.MAIN_RESTING, fever_ready=True, challenge_ready=True, upgrade_available=True)
        self.assertEqual(self.policy.decide(resting, 1.0), (Action.WAIT, 'resting_skip_fever'))
        no_fever = on(S.MAIN_ACTIVE, challenge_ready=True, upgrade_available=True)
        self.assertEqual(self.policy.decide(no_fever, 1.0).action, Action.OPEN_CHALLENGE)
        self.policy.mark_challenge_backoff(0.0, 100.0)
        self.assertEqual(self.policy.decide(no_fever, 1.0), (Action.OPEN_UPGRADE, 'upgrade_available'))
        self.policy.mark_upgrade_unavailable()
        self.assertEqual(self.policy.decide(no_fever, 1.0), (Action.WAIT, 'idle'))

    def test_the_first_decision_starts_the_bag_clock(self):
        policy = EventPolicy(EventSettings())
        self.assertFalse(policy.is_bag_check_due(1000.0))
        policy.decide(on(S.MAIN_ACTIVE), 100.0)
        self.assertFalse(policy.is_bag_check_due(399.9)); self.assertTrue(policy.is_bag_check_due(400.0))


if __name__ == '__main__':
    unittest.main()
```

<!-- file: tests/test_event_data.py -->
```python
"""The event port's data (tools/convert_event.py): EAB's screen layout and config as EAB ships them, and the archive
the agent reads — EAB's marker images as BGR with EAB's exclusions as holes of a mask. The parts that need EAB's
checkout (EAB_CHECKOUT=/path/to/EAB) compare with EAB's own files and are skipped without it."""
import json, os, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys_path = ROOT / 'resource-project' / 'agent'
import sys
sys.path.insert(0, str(sys_path))
DATA = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'event' / 'data'
ARCHIVE = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'maa' / 'data' / 'event_templates.npz'
EAB = Path(os.environ['EAB_CHECKOUT']) if os.environ.get('EAB_CHECKOUT') else None
PACKAGE = Path('src/event/events/minigame')
try:
    import numpy as np
    from PIL import Image
    from eabmobile.maa.event_perception import ARCHIVE as READ_BY_AGENT, load_templates
    WHY = None
except ImportError as exc:
    np = None; WHY = str(exc)

BUTTONS = ('bag_chest', 'coin_icon', 'sell_all_button', 'challenge_fail_back_button')
STATES = ('storage_modal_corner', 'upgrade_drawer_corner', 'challenge_modal_corner', 'challenge_running_gem',
          'challenge_result_corner', 'challenge_result_watermark', 'challenge_retry_icon')
MARKERS = ('bag_chest', 'coin_icon', 'sell_all_button', 'storage_modal_corner', 'upgrade_drawer_corner',
           'challenge_modal_corner', 'challenge_running_gem', 'challenge_result_corner', 'challenge_result_watermark',
           'challenge_retry_icon', 'challenge_fail_back_button')
FILES = {name: f'images/event/minigame/templates/buttons/{name}.png' for name in BUTTONS} \
      | {name: f'images/event/minigame/templates/states/{name}.png' for name in STATES}
REGION_KEYS = {'bag_full_badge': {'roi', 'min_pixels'}, 'stamina_working': {'roi', 'min_pixels'},
               'fever_ready_flame': {'roi', 'min_pixels'}, 'fever_active_border': {'roi', 'min_pixels'},
               'upgrade_available_arrow': {'roi', 'min_pixels'}, 'upgrade_new_badge': {'roi', 'min_pixels'},
               'upgrade_first_cost': {'roi', 'min_red_pixels'}, 'upgrade_first_card': {'roi', 'min_change_diff'},
               'challenge_top_dots': {'slots', 'min_pixels_per_dot'}, 'challenge_popup_dots': {'slots', 'min_pixels_per_dot'}}
POINTS = {'bag_area': [892, 650], 'fever_button': [1031, 650], 'sell_all_button': [640, 626], 'modal_close': [640, 692],
          'mission_box': [1116, 131], 'upgrade_icon': [66, 456], 'upgrade_first_button': [148, 628],
          'upgrade_close': [320, 180], 'challenge_top_button': [640, 130], 'challenge_popup_button': [640, 632],
          'challenge_result_confirm': [640, 518], 'challenge_fail_back': [580, 516]}
CONFIG = {'event_id': 'minigame', 'enabled': True, 'auto_fever': True, 'auto_upgrade': True, 'auto_challenge': True,
          'bag_check_interval_sec': 300.0, 'poll_interval_sec': 2.0, 'fever_rest_backoff_sec': 20.0,
          'fever_verify_timeout_sec': 3.0, 'bag_transition_timeout_sec': 5.0, 'upgrade_backoff_sec': 30.0,
          'upgrade_retry_sell_count': 3, 'upgrade_effect_timeout_sec': 3.5, 'max_upgrades_per_visit': 30,
          'challenge_backoff_sec': 15.0, 'challenge_start_timeout_sec': 10.0, 'challenge_retry_upgrade_count': 1,
          'mission_tap_count': 5, 'mission_tap_interval_sec': 0.5, 'max_consecutive_unknown': 5, 'end_time': None}


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def layout():
    return load(DATA / 'event_layout.json')


def config():
    return load(DATA / 'event_config.json')


def inside(roi):
    x, y, w, h = roi
    return 0 <= x and 0 <= y and 0 < w and 0 < h and x + w <= 1280 and y + h <= 720


class Layout(unittest.TestCase):
    def test_the_layout_is_eab_s(self):
        self.assertEqual(layout()['reference_resolution'], [1280, 720])
        self.assertEqual(set(layout()), {'reference_resolution', 'markers', 'color_regions', 'popup_regions', 'points'})

    def test_the_eleven_markers_and_their_regions(self):
        """The regions lie on a 1280x720 screen and hold their image (the sell-all button is compared where it lies:
            its region is the image's own size)."""
        markers = layout()['markers']
        self.assertEqual(tuple(markers), MARKERS)
        for name, marker in markers.items():
            self.assertEqual(set(marker), {'file', 'roi', 'threshold'} | ({'exclusions', 'max_error'} if name == 'sell_all_button' else set()), name)
            self.assertEqual(marker['file'], FILES[name], name)
            self.assertTrue(inside(marker['roi']), name)
            self.assertEqual(marker['threshold'], 0.88 if name == 'sell_all_button' else 0.85, name)
        self.assertEqual(markers['sell_all_button']['roi'], [495, 592, 290, 68])
        self.assertEqual(markers['sell_all_button']['exclusions'], [[55, 14, 180, 40]])
        self.assertEqual(markers['sell_all_button']['max_error'], 0.10)

    def test_the_colour_regions_the_popup_and_the_points(self):
        current = layout()
        self.assertEqual(set(current['color_regions']), {'bag_full_badge', 'stamina_working', 'fever_ready_flame', 'fever_active_border',
                                                       'upgrade_available_arrow', 'upgrade_new_badge', 'upgrade_first_cost', 'upgrade_first_card',
                                                       'challenge_top_dots', 'challenge_popup_dots'})
        self.assertEqual({name: set(region) for name, region in current['color_regions'].items()}, REGION_KEYS)
        for name, region in current['color_regions'].items():
            if 'roi' in region:
                self.assertTrue(inside(region['roi']), name)
            else:
                self.assertEqual(len(region['slots']), 4, name)
                for slot in region['slots']:
                    self.assertTrue(inside(slot), (name, slot))
        self.assertEqual(set(current['popup_regions']), {'levelup_banner'})
        banner = current['popup_regions']['levelup_banner']
        for key in ('white_band_roi', 'below_band_roi', 'top_dim_roi'):
            self.assertTrue(inside(banner[key]), key)
        self.assertEqual(current['points'], POINTS)
        for name, (x, y) in current['points'].items():
            self.assertTrue(0 <= x < 1280 and 0 <= y < 720, name)

    def test_the_two_points_that_belong_to_a_marker_lie_inside_it(self):
        current = layout()
        for point, marker in (('sell_all_button', 'sell_all_button'), ('challenge_fail_back', 'challenge_fail_back_button')):
            x, y, w, h = current['markers'][marker]['roi']
            px, py = current['points'][point]
            self.assertTrue(x <= px < x + w and y <= py < y + h, point)

    def test_the_config_is_eab_s(self):
        self.assertEqual(config(), CONFIG)


@unittest.skipUnless(EAB is not None, 'EAB_CHECKOUT: a checkout of pelierze/EAB')
class AgainstEab(unittest.TestCase):
    def test_the_two_files_are_eab_s_bytes(self):
        for source, target in (('screen_layout.json', 'event_layout.json'), ('event_config.json', 'event_config.json')):
            self.assertEqual((DATA / target).read_bytes(), (EAB / PACKAGE / source).read_bytes(), target)


@unittest.skipUnless(np is not None, WHY or 'numpy and Pillow required')
class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with np.load(ARCHIVE) as archive:
            cls.arrays = {name: archive[name] for name in archive.files}

    def test_every_marker_has_its_image_and_only_the_sell_all_button_a_mask(self):
        self.assertEqual(READ_BY_AGENT, ARCHIVE)
        self.assertEqual(set(self.arrays), {name + '_bgr' for name in MARKERS} | {'sell_all_button_mask'})
        self.assertEqual(set(load_templates()), set(self.arrays))
        for name in MARKERS:
            pixels = self.arrays[name + '_bgr']
            self.assertEqual((pixels.dtype, pixels.ndim), (np.uint8, 3), name)
            height, width = pixels.shape[:2]
            x, y, w, h = layout()['markers'][name]['roi']
            self.assertGreaterEqual((w, h), (width, height), name)   # the region is looked through for the image
            if name == 'sell_all_button':
                self.assertEqual((w, h), (width, height))            # compared where it lies, without a search
                mask = self.arrays['sell_all_button_mask']
                self.assertEqual((mask.dtype, mask.shape), (bool, (height, width)))
                expected = np.ones((height, width), bool)
                ex, ey, ew, eh = layout()['markers']['sell_all_button']['exclusions'][0]
                expected[ey:ey + eh, ex:ex + ew] = False
                self.assertTrue((mask == expected).all())


@unittest.skipUnless(np is not None and EAB is not None, WHY or 'EAB_CHECKOUT: a checkout of pelierze/EAB')
class ImagesAgainstEab(unittest.TestCase):
    def test_the_marker_images_are_eab_s(self):
        """EAB read each marker with IMREAD_COLOR: 8-bit BGR, the alpha channel dropped."""
        with np.load(ARCHIVE) as archive:
            for name in MARKERS:
                with Image.open(EAB / layout()['markers'][name]['file']) as image:
                    expected = np.ascontiguousarray(np.asarray(image.convert('RGB'))[:, :, ::-1])
                self.assertEqual(archive[name + '_bgr'].shape, expected.shape, name)
                self.assertTrue((archive[name + '_bgr'] == expected).all(), name)


if __name__ == '__main__':
    unittest.main()
```

<!-- file: tests/test_event_perception.py -->
```python
"""The event port's reader (maa/event_perception.py) on EAB's real captures of the 2026-12 minigame event: every
expectation is one of EAB's own tests (EAB tests/event/test_minigame_event.py,
TestMinigameObserverLanguageIndependent). The screens are EAB's fixture
tests/fixtures/event/minigame_ko_en_20261211.npz, 23 Korean and English screens, kept here losslessly (WebP) in
tests/maaengine/fixtures/event/. NumPy and Pillow are needed; the engine is not."""
import io, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
try:
    import numpy as np
    from PIL import Image
    from eabmobile.maa.event_perception import EventScreenReader
    from eabmobile.event.perception import ScreenState
    WHY = None
except ImportError as exc:
    np = None; WHY = str(exc)

FIXTURE = ROOT / 'tests' / 'maaengine' / 'fixtures' / 'event' / 'minigame_ko_en_20261211.npz'


def frames():
    """EAB's 23 screens as BGR arrays, decoded from the lossless WebP they are kept as."""
    with np.load(FIXTURE, allow_pickle=False) as packed:
        return {key: np.ascontiguousarray(np.asarray(Image.open(io.BytesIO(packed[key].tobytes())).convert('RGB'))[:, :, ::-1])
                for key in packed.files}


# (state, fever ready, resting, bag full) for each of EAB's screens
SCREENS = {
    'main': (ScreenState.MAIN_ACTIVE, False, False, False),
    'fever': (ScreenState.MAIN_ACTIVE, True, False, False),
    'main_eng1': (ScreenState.MAIN_ACTIVE, True, False, False),
    'main_eng2': (ScreenState.MAIN_ACTIVE, True, False, False),
    'maxbag': (ScreenState.BAG_FULL, False, False, True),
    'rest1': (ScreenState.MAIN_RESTING, True, True, False),
    'rest2': (ScreenState.MAIN_RESTING, True, True, False),
    'sellingitem': (ScreenState.BAG_OPEN, False, False, False),
    'sellingitem_eng1': (ScreenState.BAG_OPEN, False, False, False),
    'levelup_eng1': (ScreenState.REWARD_POPUP, False, False, False),
    'levelup_ko': (ScreenState.REWARD_POPUP, False, False, False),
    'fever_active_eng1': (ScreenState.MAIN_FEVER_ACTIVE, False, False, False),
    'upgradeenable': (ScreenState.MAIN_ACTIVE, False, False, False),
    'upgradelist': (ScreenState.UPGRADE_OPEN, False, False, False),
    'challenge_main_en': (ScreenState.MAIN_RESTING, False, True, False),
    'challenge_main_ko': (ScreenState.MAIN_RESTING, False, True, False),
    'challenge_popup_en': (ScreenState.CHALLENGE_OPEN, False, False, False),
    'challenge_popup_ko': (ScreenState.CHALLENGE_OPEN, False, False, False),
    'challenge_running_1': (ScreenState.CHALLENGE_RUNNING, False, False, False),
    'challenge_running_2': (ScreenState.CHALLENGE_RUNNING, False, False, False),
    'challenge_running_lightning': (ScreenState.CHALLENGE_RUNNING, False, False, False),
    'challenge_result_ko': (ScreenState.CHALLENGE_RESULT, False, False, False),
    'challenge_fail_ko': (ScreenState.CHALLENGE_FAILED, False, False, False),
}
N_BADGE = ('fever', 'main_eng1', 'main_eng2', 'maxbag', 'rest1', 'rest2', 'challenge_main_en', 'challenge_main_ko')
CHALLENGE_READY = ('challenge_main_en', 'challenge_main_ko', 'main_eng1', 'main_eng2')
NO_CHALLENGE = ('main', 'fever', 'maxbag', 'rest1', 'upgradeenable')


@unittest.skipUnless(np is not None, WHY or 'numpy and Pillow required')
class RealScreens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.see = EventScreenReader()
        cls.frames = frames()

    def test_every_screen_is_what_eab_s_observer_makes_of_it_whatever_the_language(self):
        self.assertEqual(set(self.frames), set(SCREENS))
        for key, (state, fever, resting, bag_full) in SCREENS.items():
            with self.subTest(key=key):
                obs = self.see.classify(self.frames[key])
                self.assertEqual(obs.screen_state, state)
                self.assertEqual((obs.fever_ready, obs.is_resting, obs.bag_full_indicator), (fever, resting, bag_full))
                if state is ScreenState.BAG_OPEN:
                    self.assertTrue(obs.details.get('sell_button_active'))
                if state is ScreenState.REWARD_POPUP:
                    self.assertEqual(obs.confirm_button_pos, (640, 692))
                if state is ScreenState.CHALLENGE_RESULT:
                    self.assertEqual(obs.confirm_button_pos, (640, 518))
                if state is ScreenState.CHALLENGE_FAILED:
                    self.assertEqual(obs.confirm_button_pos, (580, 516))
                if key == 'upgradeenable':
                    self.assertTrue(obs.upgrade_available); self.assertFalse(obs.upgrade_new_badge)
                if key in N_BADGE:
                    self.assertFalse(obs.upgrade_available); self.assertTrue(obs.upgrade_new_badge)
                    self.assertEqual(obs.upgrade_button_pos, (66, 456))
                if key in ('main', 'fever_active_eng1'):
                    self.assertFalse(obs.upgrade_new_badge)
                if key == 'upgradelist':
                    self.assertFalse(obs.details.get('first_upgrade_red_cost'))
                if key in CHALLENGE_READY:
                    self.assertTrue(obs.challenge_ready); self.assertEqual(obs.challenge_button_pos, (640, 130))
                if key in NO_CHALLENGE:
                    self.assertFalse(obs.challenge_ready); self.assertIsNone(obs.challenge_button_pos)
                if key in ('challenge_popup_en', 'challenge_popup_ko'):
                    self.assertTrue(obs.challenge_ready); self.assertTrue(obs.details.get('popup_challenge_ready'))
                    self.assertEqual(obs.confirm_button_pos, (640, 632))

    def test_the_main_screen_s_points_are_eab_s(self):
        obs = self.see.classify(self.frames['main'])
        self.assertEqual((obs.bag_button_pos, obs.fever_button_pos), ((892, 650), (1031, 650)))
        upgrade = self.see.classify(self.frames['upgradeenable'])
        self.assertEqual((upgrade.upgrade_button_pos, upgrade.challenge_button_pos), ((66, 456), None))
        drawer = self.see.classify(self.frames['upgradelist'])
        self.assertEqual(drawer.confirm_button_pos, (148, 628))

    def test_the_result_and_the_failure_do_not_depend_on_their_lettering(self):
        result = self.frames['challenge_result_ko'].copy()
        result[150:200, 440:840] = 0; result[210:245, 560:720] = 255; result[500:536, 580:700] = 0
        obs = self.see.classify(result)
        self.assertEqual((obs.screen_state, obs.confirm_button_pos), (ScreenState.CHALLENGE_RESULT, (640, 518)))
        failed = self.frames['challenge_fail_ko'].copy()
        failed[150:200, 440:840] = 0; failed[285:405, 340:940] = 255; failed[550:575, 530:760] = 0
        obs = self.see.classify(failed)
        self.assertEqual((obs.screen_state, obs.confirm_button_pos), (ScreenState.CHALLENGE_FAILED, (580, 516)))

    def test_the_challenge_needs_all_four_green_lights_on_its_own_button(self):
        popup = self.frames['challenge_popup_ko'].copy()
        popup[650:669, 666:685] = (50, 50, 50)   # the fourth light of the bottom button
        obs = self.see.classify(popup)
        self.assertEqual(obs.screen_state, ScreenState.CHALLENGE_OPEN)
        self.assertFalse(obs.challenge_ready); self.assertFalse(obs.details.get('popup_challenge_ready'))
        self.assertEqual(obs.confirm_button_pos, (640, 692))   # closed, not started

    def test_a_cost_in_red_and_a_card_that_changed(self):
        drawer = self.frames['upgradelist'].copy()
        drawer[620:638, 130:195] = (30, 30, 220)
        obs = self.see.classify(drawer)
        self.assertEqual(obs.screen_state, ScreenState.UPGRADE_OPEN)
        self.assertTrue(obs.details.get('first_upgrade_red_cost'))
        before = self.see.first_upgrade_card(self.frames['upgradelist'])
        self.assertFalse(self.see.card_changed(before, self.see.first_upgrade_card(self.frames['upgradelist'].copy())))
        replaced = self.frames['upgradelist'].copy()
        replaced[360:660, 46:252] = replaced[360:660, 252:458]   # the next card has moved into the first place
        self.assertTrue(self.see.card_changed(before, self.see.first_upgrade_card(replaced)))
        self.assertFalse(self.see.card_changed(before, None))

    def test_the_sell_all_button_is_known_by_its_frame_not_its_lettering(self):
        for key in ('sellingitem', 'sellingitem_eng1'):
            with self.subTest(key=key):
                frame = self.frames[key].copy(); frame[606:646, 550:730] = 0
                obs = self.see.classify(frame)
                self.assertEqual(obs.screen_state, ScreenState.BAG_OPEN)
                self.assertTrue(obs.details.get('sell_button_active'))
                self.assertEqual(obs.confirm_button_pos, (640, 626))

    def test_a_screen_that_is_none_of_them_is_unknown(self):
        obs = self.see.classify(np.zeros((720, 1280, 3), np.uint8))
        self.assertEqual(obs.screen_state, ScreenState.UNKNOWN)
        self.assertIsNone(obs.confirm_button_pos)

    def test_the_scores_and_counts_are_reported_for_the_log(self):
        """EAB keeps every score and pixel count in `details`; a run that stops on a screen is read from them."""
        obs = self.see.classify(self.frames['main'])
        self.assertGreaterEqual(obs.details['bag_chest_score'], .85)
        self.assertGreaterEqual(obs.details['coin_icon_score'], .85)
        # ten marker scores and the seven measures of the main screen
        self.assertEqual(set(obs.details),
                         {'bag_chest_score', 'coin_icon_score', 'storage_modal_corner_score', 'upgrade_drawer_corner_score',
                          'challenge_modal_corner_score', 'challenge_running_gem_score', 'challenge_retry_icon_score',
                          'challenge_result_corner_score', 'challenge_result_watermark_score', 'challenge_fail_back_score',
                          'bag_full_red_px', 'stamina_cyan_px', 'fever_fire_px', 'fever_active_border_px', 'upgrade_arrow_px',
                          'upgrade_new_badge_px', 'challenge_top_dots'})
        self.assertEqual(len(obs.details['challenge_top_dots']), 4)
        full = self.see.classify(self.frames['maxbag'])
        self.assertGreaterEqual(full.details['bag_full_red_px'], 1200)
        self.assertLess(self.see.classify(self.frames['main']).details['bag_full_red_px'], 1200)


if __name__ == '__main__':
    unittest.main()
```

<!-- file: tests/test_event_runner.py -->
```python
"""The event port's runner (eabmobile/event/runner.py) on a scripted game: what each capture shows is decided by the
test, and every tap is written down with the time it was made. The expectations are EAB's bot's behaviour (EAB
tests/event/test_minigame_event.py, TestMinigameEventBot) and this port's own rules: a tap only on the frame just
captured, a stop seen at once, a capture tried three times, a slice at most four minutes. Standard library only."""
import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'resource-project' / 'agent'))
from eabmobile.errors import Reason
from eabmobile.event.layout import event_config, event_layout
from eabmobile.event.perception import Observation, ScreenState as S
from eabmobile.event.runner import SLICE_SECONDS, EventRunner
from eabmobile.event.settings import EventSettings
from eabmobile.journal import Journal
from eabmobile.machine import RunState
from eabmobile.ports import Frame

BAG, FEVER, MISSION = (892, 650), (1031, 650), (1116, 131)
SELL_ALL, CLOSE, UPGRADE, FIRST, UPGRADE_CLOSE = (640, 626), (640, 692), (66, 456), (148, 628), (320, 180)
CHALLENGE, START, RESULT_OK, RESULT_FAIL = (640, 130), (640, 632), (640, 518), (580, 516)


def on(state, **flags):
    return Observation(screen_state=state, fever_button_pos=FEVER, bag_button_pos=BAG, **flags)


MAIN, RESTING, RUNNING, UNKNOWN = on(S.MAIN_ACTIVE), on(S.MAIN_RESTING), on(S.CHALLENGE_RUNNING), Observation()
STORAGE = on(S.BAG_OPEN, confirm_button_pos=SELL_ALL, details={'sell_button_active': True})
EMPTY_STORAGE = on(S.BAG_OPEN, details={'sell_button_active': False})


def drawer(card, red=False):
    return on(S.UPGRADE_OPEN, confirm_button_pos=FIRST, details={'card': card, 'first_upgrade_red_cost': red})


def main(challenge=False, arrow=False, badge=False, fever=False):
    return on(S.MAIN_ACTIVE, challenge_ready=challenge, challenge_button_pos=CHALLENGE if challenge else None,
              upgrade_available=arrow, upgrade_new_badge=badge, upgrade_button_pos=UPGRADE if arrow or badge else None,
              fever_ready=fever)


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


class Game:
    """The minigame. `screen` is what every capture shows: an observation, or a function giving it (it may raise).
    `on_tap(x, y)` is told of every tap. `stop_at` is the second from which the user's stop is asked for."""

    def __init__(self, screen, stop_at=None):
        self.clock = Clock()
        self.screen, self.taps, self.captures, self.stop_at = screen, [], 0, stop_at
        self.last = self.on_tap = None

    def capture(self):
        self.captures += 1
        shown = self.screen() if callable(self.screen) else self.screen
        if isinstance(shown, Exception):
            raise shown
        self.last = Frame(self.captures, self.clock.now(), 1280, 720, shown)
        return self.last

    def tap(self, x, y, frame):
        assert frame is self.last, 'a tap on a frame other than the last capture'
        self.taps.append((x, y, round(self.clock.now(), 3)))
        if self.on_tap:
            self.on_tap(x, y)

    def swipe(self, *args):
        raise AssertionError('the event never swipes')

    def stop_requested(self):
        return self.stop_at is not None and self.clock.now() >= self.stop_at


class See:
    """The reader of a scripted game: the frame's token is the observation; a drawer's first card is its number."""

    @staticmethod
    def classify(image):
        return image

    @staticmethod
    def first_upgrade_card(image):
        return image.details.get('card', 0)

    @staticmethod
    def card_changed(before, after):
        return before != after


class Run(unittest.TestCase):
    """One run of a scripted game, slice by slice as the host calls, until it ends."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.journal = Journal(Path(self._tmp.name) / 'journal.jsonl')

    def tearDown(self):
        self._tmp.cleanup()

    def play(self, game, settings=None, config=None, slices=2000, stop_at=None):
        """The runner after its run ended, and how many slices the host was given. `stop_at`: the second at which
        the user presses stop."""
        if stop_at is not None:
            game.stop_at = stop_at
        runner = EventRunner(settings or EventSettings(), game, See(), self.journal, game.clock, config=config)
        calls = 0
        while runner.advance():
            calls += 1
            self.assertLess(calls, slices, 'the run does not end')
        return runner, calls

    def points(self, game):
        return [(x, y) for x, y, _ in game.taps]

    def times(self, game, point):
        return [t for x, y, t in game.taps if (x, y) == point]


class TheLoop(Run):
    def test_nothing_to_do_is_nothing_pressed(self):
        game = Game(MAIN, stop_at=100)
        runner, _ = self.play(game)
        self.assertEqual((runner.status.state, runner.status.reason), (RunState.CANCELLED, Reason.USER_STOP))
        self.assertEqual(game.taps, [])
        # looked at every two seconds (EAB's poll) for a hundred seconds, and the stop ended it there
        self.assertAlmostEqual(game.clock.now(), 100, delta=0.11)
        self.assertAlmostEqual(game.captures * 2, 100, delta=2.1)

    def test_a_slice_is_at_most_four_minutes_and_the_run_goes_on_where_it_was(self):
        game = Game(MAIN, stop_at=1000)
        runner, calls = self.play(game, settings=EventSettings(bag_check_minutes=100))   # nothing due: the idle loop
        self.assertEqual((calls, game.taps), (4, []))   # handed back at 240, 480, 720 and 960 seconds; ended at 1000
        self.assertEqual(runner.status.reason, Reason.USER_STOP)   # the loop has no end but a stop

    def test_control_is_handed_back_in_the_middle_of_a_wait_and_what_follows_is_still_right(self):
        """A challenge run lasts minutes; the slices end inside the wait, and the result is still closed on a fresh look."""
        game = Game(lambda: RUNNING if game.clock.now() < 600 else on(S.CHALLENGE_RESULT, confirm_button_pos=RESULT_OK), stop_at=620)
        game.on_tap = lambda x, y: setattr(game, 'screen', MAIN) if (x, y) == RESULT_OK else None
        runner, calls = self.play(game, settings=EventSettings(bag_check_minutes=100))
        self.assertEqual(game.taps, [(RESULT_OK[0], RESULT_OK[1], 600.0)])
        self.assertEqual(calls, 2)   # handed back at 240 and 480 seconds, inside the wait
        self.assertEqual(runner.status.reason, Reason.USER_STOP)

    def test_a_stop_in_the_middle_of_a_long_wait_ends_the_run_at_once(self):
        game = Game(RUNNING, stop_at=600.5)
        runner, _ = self.play(game)
        self.assertEqual((runner.status.state, game.taps), (RunState.CANCELLED, []))
        self.assertLessEqual(game.clock.now(), 600.7)

    def test_a_ended_runner_stays_ended(self):
        game = Game(MAIN, stop_at=0)
        runner = EventRunner(EventSettings(), game, See(), self.journal, game.clock)
        self.assertFalse(runner.advance())
        self.assertTrue(runner.terminal)
        self.assertFalse(runner.advance())
        self.assertEqual(len(self.journal.read()), 2)   # the session's start and its finish


class TheBag(Run):
    def sold(self):
        game = Game(MAIN)
        game.on_tap = lambda x, y: setattr(game, 'screen', STORAGE if (x, y) == BAG else MAIN if (x, y) in (SELL_ALL, CLOSE) else game.screen)
        return game

    def test_the_bag_is_looked_at_when_its_interval_has_passed_sold_and_the_missions_claimed(self):
        game = self.sold()
        runner, _ = self.play(game, settings=EventSettings(bag_check_minutes=1), stop_at=200)
        taps = game.taps
        self.assertEqual((taps[0][:2], taps[0][2]), (BAG, 60.0))
        self.assertEqual((taps[1][:2], taps[1][2]), (SELL_ALL, 60.5))
        # the mission box five times, half a second apart, on the frame that showed the main screen again
        self.assertEqual(taps[2:7], [(MISSION[0], MISSION[1], 61.0 + 0.5 * index) for index in range(5)])
        # the interval is counted from the sale, so the next look is a minute after it
        self.assertEqual([t for x, y, t in taps if (x, y) == BAG], [60.0, 121.0, 182.0])
        stats = runner.status.stats
        self.assertEqual((stats.bag_checks, stats.bag_clears, stats.mission_claims, stats.clicks), (3, 3, 3, 21))
        self.assertIn('가방 확인 3 · 일괄 판매 3 · 피버 0 · 업그레이드 0 · 도전 0(실패 0) · 미션 3 · 입력 21회', runner.status.summary())

    def test_a_full_bag_is_emptied_at_once(self):
        game = self.sold()
        game.screen = on(S.BAG_FULL)
        game.on_tap = lambda x, y: setattr(game, 'screen', STORAGE if (x, y) == BAG else MAIN)
        self.play(game, stop_at=10)
        self.assertEqual(game.taps[:2], [(BAG[0], BAG[1], 0.0), (SELL_ALL[0], SELL_ALL[1], 0.5)])

    def test_an_empty_storage_is_looked_at_again_then_closed_without_selling(self):
        game = Game(EMPTY_STORAGE, stop_at=20)
        game.on_tap = lambda x, y: setattr(game, 'screen', MAIN)
        runner, _ = self.play(game)
        self.assertEqual(game.taps, [(CLOSE[0], CLOSE[1], 0.4)])   # EAB looks again 0.4 s later first
        self.assertEqual((runner.status.stats.bag_clears, runner.status.stats.clicks), (0, 1))

    def test_a_storage_that_closed_by_itself_meanwhile_is_left_alone(self):
        game = Game(lambda: EMPTY_STORAGE if game.captures < 2 else MAIN, stop_at=20)
        runner, _ = self.play(game)
        self.assertEqual(game.taps, [])

    def test_a_sell_all_window_that_stays_is_closed_and_sold_again(self):
        """EAB: the window is looked for for five seconds; still there, the close area is pressed; still there, the
        next look sells again."""
        game = Game(STORAGE, stop_at=12)
        self.play(game)
        self.assertEqual([(x, y) for x, y, _ in game.taps[:3]], [SELL_ALL, CLOSE, SELL_ALL])
        self.assertAlmostEqual(game.taps[1][2] - game.taps[0][2], 5.5, delta=0.01)
        self.assertAlmostEqual(game.taps[2][2] - game.taps[1][2], 5.5, delta=0.01)


class TheFever(Run):
    def test_the_fever_button_is_pressed_when_ready_and_the_missions_claimed_once_the_fever_is_over(self):
        game = Game(main(fever=True), stop_at=20)
        game.on_tap = lambda x, y: setattr(game, 'screen', lambda: on(S.MAIN_FEVER_ACTIVE) if game.clock.now() < 10 else MAIN) \
            if (x, y) == FEVER else None
        runner, _ = self.play(game)
        # the main screen is looked at every two seconds (seen at 10.5), then the box five times, half a second apart
        self.assertEqual(game.taps, [(FEVER[0], FEVER[1], 0.0)] + [(MISSION[0], MISSION[1], 10.5 + 0.5 * index) for index in range(5)])
        self.assertEqual((runner.status.stats.fever_attempts, runner.status.stats.fever_activations), (1, 1))

    def test_a_button_that_went_out_counts_as_activated(self):
        game = Game(main(fever=True), stop_at=10)
        game.on_tap = lambda x, y: setattr(game, 'screen', MAIN) if (x, y) == FEVER else None
        runner, _ = self.play(game)
        self.assertEqual((runner.status.stats.fever_activations, runner.status.stats.mission_claims), (1, 1))
        self.assertEqual(game.taps[0], (FEVER[0], FEVER[1], 0.0))
        self.assertAlmostEqual(game.taps[1][2], 0.5)

    def test_a_fever_that_did_not_start_waits_out_its_twenty_seconds_before_it_is_tried_again(self):
        game = Game(main(fever=True), stop_at=70)
        runner, _ = self.play(game)
        taps = self.times(game, FEVER)
        self.assertEqual(len(taps), 3)
        self.assertAlmostEqual(taps[1] - taps[0], 23.3, delta=2.1)   # 0.5 after the tap, 3 s of looking, then 20 s
        self.assertAlmostEqual(taps[2] - taps[1], 23.3, delta=2.1)
        self.assertEqual((runner.status.stats.fever_no_effect_backoffs, runner.status.stats.fever_activations), (3, 0))
        self.assertEqual(self.times(game, MISSION), [])

    def test_the_fever_is_not_used_while_the_character_rests(self):
        game = Game(on(S.MAIN_RESTING, fever_ready=True), stop_at=10)
        runner, _ = self.play(game)
        self.assertEqual(game.taps, [])
        self.assertAlmostEqual(runner.status.stats.fever_rest_skips, 5, delta=1)

    def test_the_fever_option_off(self):
        game = Game(main(fever=True), stop_at=10)
        self.play(game, settings=EventSettings(auto_fever=False))
        self.assertEqual(game.taps, [])


class Popups(Run):
    def test_a_level_up_popup_is_closed_by_the_close_area(self):
        game = Game(on(S.REWARD_POPUP, confirm_button_pos=CLOSE), stop_at=5)
        game.on_tap = lambda x, y: setattr(game, 'screen', MAIN)
        self.play(game)
        self.assertEqual(game.taps, [(CLOSE[0], CLOSE[1], 0.0)])


class Upgrades(Run):
    def one_visit(self, red=False, effect=True, visits=30):
        """A game that shows the arrow, a drawer whose first card changes when tapped (`effect`), and closes to a
        main screen without the arrow."""
        game = Game(main(arrow=True))
        cards = [0]

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0, red)
            elif (x, y) == FIRST:
                if effect:
                    cards[0] += 1
                game.screen = drawer(cards[0], red)
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        return game, dict(event_config(), max_upgrades_per_visit=visits)

    def test_the_drawer_opens_for_the_arrow_and_a_cost_in_red_closes_it(self):
        game, config = self.one_visit(red=True)
        runner, _ = self.play(game, config=config, stop_at=30)
        self.assertEqual(game.taps, [(UPGRADE[0], UPGRADE[1], 0.0), (UPGRADE_CLOSE[0], UPGRADE_CLOSE[1], 0.5)])
        self.assertEqual(runner.status.stats.upgrades_completed, 0)

    def test_upgrades_are_made_from_the_left_as_long_as_they_take_until_the_visit_s_limit(self):
        game, config = self.one_visit(visits=2)
        runner, _ = self.play(game, config=config, stop_at=12)
        self.assertEqual(game.taps, [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (FIRST[0], FIRST[1], 2.0),
                                    (UPGRADE_CLOSE[0], UPGRADE_CLOSE[1], 3.5)])
        self.assertEqual(runner.status.stats.upgrades_completed, 2)

    def test_a_tap_without_effect_closes_the_drawer_after_eab_s_three_and_a_half_seconds(self):
        game, config = self.one_visit(effect=False)
        runner, _ = self.play(game, config=config, stop_at=12)
        # EAB's three and a half seconds are counted from after the tap's own delay, and looked at every 0.4: 4.5
        self.assertEqual(game.taps, [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (UPGRADE_CLOSE[0], UPGRADE_CLOSE[1], 4.5)])
        self.assertEqual(runner.status.stats.upgrades_completed, 0)

    def test_a_popup_that_comes_up_over_the_drawer_is_closed_first(self):
        game = Game(main(arrow=True), stop_at=6)

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                game.screen = on(S.REWARD_POPUP, confirm_button_pos=CLOSE)
            elif (x, y) == CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        self.play(game)
        self.assertEqual([(x, y, t) for x, y, t in game.taps[:3]], [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (CLOSE[0], CLOSE[1], 1.0)])

    def test_after_the_drawer_was_closed_for_lack_of_gold_it_opens_again_after_three_sells(self):
        arrow = main(arrow=True)
        game = Game(arrow)

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0, red=True)
            elif (x, y) in (UPGRADE_CLOSE, SELL_ALL):
                game.screen = arrow
            elif (x, y) == BAG:
                game.screen = STORAGE
        game.on_tap = tapped
        runner, _ = self.play(game, settings=EventSettings(bag_check_minutes=0.05), stop_at=15)   # a check every 3 s
        opened = self.times(game, UPGRADE)
        self.assertEqual(len(opened), 2)
        self.assertAlmostEqual(opened[0], 0.0)
        # the third sale was made at 13.5: the drawer comes before the missions of that sale (EAB's order)
        self.assertAlmostEqual(opened[1], 14.0, delta=0.2)
        self.assertEqual((runner.status.stats.upgrades_completed, runner.status.stats.bag_clears), (0, 3))

    def test_the_n_badge_opens_the_drawer_before_a_full_bag_is_emptied(self):
        game = Game(on(S.BAG_FULL, upgrade_new_badge=True, upgrade_button_pos=UPGRADE), stop_at=3)

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0, red=True)
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = on(S.BAG_FULL)
        game.on_tap = tapped
        self.play(game)
        self.assertEqual(self.points(game)[:3], [UPGRADE, UPGRADE_CLOSE, BAG])


class Challenges(Run):
    def test_a_challenge_is_opened_started_and_its_result_closed(self):
        ready = main(challenge=True)
        game = Game(ready)

        def tapped(x, y):
            if (x, y) == CHALLENGE:
                game.screen = on(S.CHALLENGE_OPEN, challenge_ready=True, confirm_button_pos=START, details={'popup_challenge_ready': True})
            elif (x, y) == START:
                game.screen = lambda: RUNNING if game.clock.now() < 10 else on(S.CHALLENGE_RESULT, confirm_button_pos=RESULT_OK)
            elif (x, y) == RESULT_OK:
                game.screen = MAIN   # the lights are off again until the challenge is charged
        game.on_tap = tapped
        runner, _ = self.play(game, stop_at=20)
        # looked at every two seconds: the result, on screen from the tenth second, is seen at eleven
        self.assertEqual(game.taps, [(CHALLENGE[0], CHALLENGE[1], 0.0), (START[0], START[1], 0.5), (RESULT_OK[0], RESULT_OK[1], 11.0)])
        self.assertEqual((runner.status.stats.challenges_started, runner.status.stats.challenges_failed), (1, 0))

    def test_a_popup_without_its_four_lights_is_closed_and_the_challenge_left_alone_for_fifteen_seconds(self):
        ready = main(challenge=True)
        game = Game(ready)

        def tapped(x, y):
            if (x, y) == CHALLENGE:
                game.screen = on(S.CHALLENGE_OPEN, confirm_button_pos=CLOSE, details={'popup_challenge_ready': False})
            elif (x, y) == CLOSE:
                game.screen = ready
        game.on_tap = tapped
        self.play(game, stop_at=20)
        self.assertEqual(self.points(game)[:3], [CHALLENGE, CLOSE, CHALLENGE])
        self.assertAlmostEqual(game.taps[2][2] - game.taps[1][2], 16.5, delta=0.6)

    def test_a_challenge_that_does_not_begin_is_closed_and_not_pressed_again_at_once(self):
        popup = on(S.CHALLENGE_OPEN, challenge_ready=True, confirm_button_pos=START, details={'popup_challenge_ready': True})
        game = Game(popup, stop_at=12)
        self.play(game)
        self.assertEqual(self.points(game)[:2], [START, CLOSE])
        # EAB's five seconds are counted from after the tap's own delay (0.5), and looked at every 0.4: 5.7
        self.assertAlmostEqual(game.taps[1][2] - game.taps[0][2], 5.7, delta=0.01)
        self.assertEqual(self.points(game)[2], START)   # after EAB's wait it is tried again

    def test_a_failed_challenge_is_not_tried_again_until_an_upgrade_was_made(self):
        ready_arrow = main(challenge=True, arrow=True)
        game = Game(on(S.CHALLENGE_FAILED, confirm_button_pos=RESULT_FAIL), stop_at=12)

        def tapped(x, y):
            if (x, y) == RESULT_FAIL:
                game.screen = ready_arrow
            elif (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                game.screen = drawer(1)
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = main(challenge=True)
            elif (x, y) == CHALLENGE:
                game.screen = on(S.CHALLENGE_OPEN, confirm_button_pos=CLOSE, details={'popup_challenge_ready': False})
        game.on_tap = tapped
        runner, _ = self.play(game, config=dict(event_config(), max_upgrades_per_visit=1))
        self.assertEqual(self.points(game)[:5], [RESULT_FAIL, UPGRADE, FIRST, UPGRADE_CLOSE, CHALLENGE])
        self.assertEqual((runner.status.stats.challenges_failed, runner.status.stats.challenges_started, runner.status.stats.upgrades_completed), (1, 0, 1))

    def test_with_zero_cycles_a_failed_challenge_is_not_tried_again(self):
        game = Game(on(S.CHALLENGE_FAILED, confirm_button_pos=RESULT_FAIL), stop_at=12)

        def tapped(x, y):
            if (x, y) == RESULT_FAIL:
                game.screen = main(challenge=True, arrow=True)
            elif (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                game.screen = drawer(1)
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = main(challenge=True)
        game.on_tap = tapped
        runner, _ = self.play(game, settings=EventSettings(challenge_retry_upgrades=0), config=dict(event_config(), max_upgrades_per_visit=1))
        self.assertEqual(self.points(game), [RESULT_FAIL, UPGRADE, FIRST, UPGRADE_CLOSE])
        self.assertEqual(runner.status.stats.challenges_started, 0)


class WhatEndsARun(Run):
    def test_six_unknown_screens_in_a_row_end_the_run(self):
        game = Game(UNKNOWN)
        runner, _ = self.play(game)
        self.assertEqual((runner.status.state, runner.status.reason), (RunState.FAILED, Reason.ERR_UNKNOWN_SCREEN))
        self.assertIn('아르티나 키우기', runner.status.detail)
        self.assertEqual((game.captures, runner.status.stats.unknown, game.taps), (6, 6, []))

    def test_a_known_screen_between_unknown_ones_starts_the_count_anew(self):
        game = Game(lambda: MAIN if game.captures % 5 == 0 else UNKNOWN, stop_at=100)
        runner, _ = self.play(game)
        self.assertEqual(runner.status.reason, Reason.USER_STOP)
        self.assertGreaterEqual(runner.status.stats.unknown, 30)   # four unknown looks to every known one, never six

    def test_a_capture_that_fails_three_times_ends_the_run(self):
        game = Game(RuntimeError('캡처 실패'))
        runner, _ = self.play(game)
        self.assertEqual((runner.status.state, runner.status.reason), (RunState.FAILED, Reason.ERR_CAPTURE))
        self.assertEqual(game.captures, 3)

    def test_a_capture_that_fails_once_is_tried_again(self):
        game = Game(lambda: RuntimeError('캡처 실패') if game.captures == 1 else MAIN, stop_at=5)
        runner, _ = self.play(game)
        self.assertEqual((runner.status.reason, game.captures >= 4), (Reason.USER_STOP, True))

    def test_a_stop_right_after_a_look_presses_nothing(self):
        game = Game(on(S.REWARD_POPUP, confirm_button_pos=CLOSE), stop_at=0.1)
        game.clock.sleep(0.1)   # the stop falls due between the look and the tap
        runner, _ = self.play(game)
        self.assertEqual((runner.status.reason, game.taps), (Reason.USER_STOP, []))

    def test_a_point_outside_the_screen_is_refused_before_anything_is_pressed(self):
        game = Game(on(S.REWARD_POPUP, confirm_button_pos=(1300, 10)), stop_at=1)
        runner, _ = self.play(game)
        self.assertEqual((runner.status.state, runner.status.reason, game.taps), (RunState.FAILED, Reason.ERR_AGENT, []))


class WhatIsPressed(Run):
    def test_every_point_the_runner_can_press_is_eab_s(self):
        points = {tuple(value) for value in event_layout()['points'].values()}
        self.assertEqual(points, {BAG, FEVER, SELL_ALL, CLOSE, MISSION, UPGRADE, FIRST, UPGRADE_CLOSE, CHALLENGE, START, RESULT_OK, RESULT_FAIL})

    def test_the_journal_has_the_session_with_its_settings(self):
        game = Game(MAIN, stop_at=1)
        self.play(game, settings=EventSettings(upgrade_retry_sells=0))
        records = self.journal.read()
        self.assertEqual([record.get('event') for record in records], ['start', 'finish'])
        self.assertEqual(records[0]['settings'], EventSettings(upgrade_retry_sells=0).as_dict())
        self.assertEqual(records[1]['result']['kind'], 'event')
        self.assertEqual(records[1]['result']['reason'], 'USER_STOP')


if __name__ == '__main__':
    unittest.main()
```

<!-- file: tests/maaengine/test_event.py -->
```python
"""End to end on the real engine: the shipped event pipeline, EAB's real screens of the minigame (23, Korean and
English), EventSlice with EventScreenReader, the options as the host sends them, and the journal. The waits are cut
to 2% (fast_timings, and EAB's config with them), so a run takes seconds instead of minutes."""
import functools, io, json, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests' / 'maaengine')); sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
try:
    import numpy as np
    from PIL import Image
    from harness import DATA, Engine, background, fast_timings
    from eabmobile.event.layout import event_config, event_layout
    from eabmobile.event import runner as runner_module
    from eabmobile.event.perception import ScreenState
    from eabmobile.event.runner import EventTimings
    from eabmobile.maa.action import EventSlice, GamePrepare
    from eabmobile.maa.event_perception import EventScreenReader
    WHY = None if DATA.exists() else 'run tools/convert_templates.py first'
except ImportError as exc:
    np = None; WHY = str(exc)

FIXTURE = ROOT / 'tests' / 'maaengine' / 'fixtures' / 'event' / 'minigame_ko_en_20261211.npz'
BAG, FEVER, MISSION = (892, 650), (1031, 650), (1116, 131)
SELL_ALL, CLOSE, UPGRADE, FIRST, UPGRADE_CLOSE = (640, 626), (640, 692), (66, 456), (148, 628), (320, 180)
CHALLENGE, START, RESULT_OK, FAIL_BACK = (640, 130), (640, 632), (640, 518), (580, 516)
THE_DRAWER = [UPGRADE, FIRST, UPGRADE_CLOSE]      # opened, its first card tapped to no effect, closed
THE_MISSIONS = [MISSION] * 5


@functools.lru_cache(maxsize=1)
def event_screens():
    """EAB's 23 screens as BGR arrays, decoded once from the lossless WebP they are kept as."""
    with np.load(FIXTURE, allow_pickle=False) as packed:
        return {key: np.ascontiguousarray(np.asarray(Image.open(io.BytesIO(packed[key].tobytes())).convert('RGB'))[:, :, ::-1])
                for key in packed.files}


def region(key):
    x, y, w, h = event_layout()['color_regions'][key]['roi']
    return slice(y, y + h), slice(x, x + w)


def quiet_screen():
    """EAB's main screen with the arrow on, with the arrow's region taken from EAB's other main screen (it has no
    arrow there): a main screen with nothing to do."""
    screens = event_screens()
    quiet = screens['upgradeenable'].copy()
    quiet[region('upgrade_available_arrow')] = screens['main_eng1'][region('upgrade_available_arrow')]
    return quiet


def upgraded_drawer():
    """EAB's drawer after an upgrade took: its first card another one (brighter here), and the cost red."""
    drawer = event_screens()['upgradelist'].copy()
    card = region('upgrade_first_card')
    drawer[card] = np.clip(drawer[card].astype(np.int16) + 40, 0, 255).astype(np.uint8)
    drawer[region('upgrade_first_cost')] = (0, 0, 255)
    return drawer


def fast_config():
    """EAB's event_config.json with every wait at 2%."""
    return {name: value * 0.02 if isinstance(value, float) else value for name, value in event_config().items()}


def event_patches(minutes='5', sells='3', cycles='1', fever=True, upgrade=True, challenge=True):
    """MaaFwApp 가 태스크에 넘기는 것: 수치 상자 셋이 한 객체로, 스위치마다 예/아니요 중 하나가 덮어쓰기 객체로."""
    return [
        {'EventBegin': {'custom_action_param': {'bag_check_minutes': minutes, 'upgrade_retry_sells': sells,
                                                'challenge_retry_upgrades': cycles}}},
        {'EventOptAutoFever': {'attach': {'auto_fever': fever}}},
        {'EventOptAutoUpgrade': {'attach': {'auto_upgrade': upgrade}}},
        {'EventOptAutoChallenge': {'attach': {'auto_challenge': challenge}}},
    ]


class ScriptedEvent:
    """Replays EAB's real screens of the minigame and reacts to taps the way the game does. The anvil icon opens the
    drawer from any main screen that shows its arrow or its N badge; the drawer closes back onto the screen it came
    from; the bag's window, a popup and a challenge's result close onto `home`; the fever runs for a few captures
    and ends on `home`. A screen named in `later` gives way after so many captures. Drives end-to-end runs."""

    MAIN = {'main', 'main_eng1', 'main_eng2', 'fever', 'maxbag', 'rest1', 'rest2', 'upgradeenable', 'quiet',
            'challenge_main_en', 'challenge_main_ko', 'fever_active_eng1'}
    FEVER_READY = {'fever', 'main_eng1', 'main_eng2', 'rest1', 'rest2'}
    CHALLENGE_READY = {'main_eng1', 'main_eng2', 'challenge_main_en', 'challenge_main_ko'}
    ANVIL = MAIN - {'quiet'}

    def __init__(self, device, first, home='quiet', later=None, upgrade_takes=False):
        self.screens = {**event_screens(), 'quiet': quiet_screen(), 'upgraded': upgraded_drawer()}
        self.screen = first
        self.home = home
        self.later = {'fever_active_eng1': (3, None), **(later or {})}    # screen -> (captures shown, what follows; None is home)
        self.upgrade_takes = upgrade_takes
        self.shown = 0
        self.came_from = None
        device.event = self

    def show(self, screen):
        self.screen, self.shown = screen, 0

    def render(self):
        self.shown += 1
        if self.screen in self.later:
            count, following = self.later[self.screen]
            if self.shown > count:
                self.show(following or self.home)
        return self.screens[self.screen].copy()

    def on_input(self, event):
        if event[0] != 'click':
            return
        point = tuple(event[1:3])
        if self.screen in ('upgradelist', 'upgraded') and point == UPGRADE_CLOSE:
            self.show(self.came_from or self.home)
        elif self.screen == 'upgradelist' and point == FIRST and self.upgrade_takes:
            self.show('upgraded')
        elif self.screen in self.ANVIL and point == UPGRADE:
            self.came_from = self.screen
            self.show('upgradelist')
        elif self.screen in self.MAIN and point == BAG:
            self.show('sellingitem')
        elif self.screen == 'sellingitem' and point == SELL_ALL:
            self.show(self.home)
        elif self.screen in self.FEVER_READY and point == FEVER:
            self.show('fever_active_eng1')
        elif self.screen in self.CHALLENGE_READY and point == CHALLENGE:
            self.show('challenge_popup_ko')
        elif self.screen == 'challenge_popup_ko' and point == START:
            self.show('challenge_running_1')
        elif self.screen == 'challenge_result_ko' and point == RESULT_OK:
            self.show(self.home)
        elif self.screen == 'challenge_fail_ko' and point == FAIL_BACK:
            self.show(self.home)
        elif self.screen in ('levelup_ko', 'levelup_eng1') and point == CLOSE:
            self.show(self.home)


A_CHALLENGE_RUN = {'challenge_running_1': (3, 'challenge_running_2'), 'challenge_running_2': (3, 'challenge_result_ko')}


@unittest.skipUnless(np is not None and WHY is None, WHY or '.venv with maafw and numpy required')
class EventEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.engine = Engine(background())
        self.engine.resource.register_custom_action('GamePrepare', GamePrepare())
        self.engine.resource.register_custom_action('EventSlice', EventSlice(data_dir=root, log_path=root / 'eabmobile.log'))
        self.journal, self.log = root / 'config' / 'eabmobile' / 'journal.jsonl', root / 'eabmobile.log'
        for patcher in (patch.object(runner_module, 'EventTimings', lambda: fast_timings(EventTimings)),
                        patch.object(runner_module, 'event_config', fast_config)):
            patcher.start(); self.addCleanup(patcher.stop)

    def world(self, first, home='quiet', later=None, upgrade_takes=False):
        """A new game on the same device: what the runs before pressed is forgotten with it."""
        device = self.engine.device
        device.inputs, device.timeline, device.start_app_intents = [], [], []
        return ScriptedEvent(device, first, home, later, upgrade_takes)

    def run_until(self, condition, patches=None):
        job = self.engine.tasker.post_task('EventPrepare', patches if patches is not None else event_patches())
        until = time.monotonic() + 30
        while not condition() and time.monotonic() < until:
            time.sleep(0.005)
        return job

    def stop(self, job):
        """Stops a run that must still be going: one that had failed by itself before is a failed test."""
        self.assertTrue(self.engine.tasker.post_stop().wait().succeeded)
        job.wait()
        self.assertEqual((self.finish()['state'], self.finish()['reason']), ('CANCELLED', 'USER_STOP'))

    def finish(self):
        records = (json.loads(line) for line in self.journal.read_text(encoding='utf-8').splitlines())
        return [record for record in records if record.get('event')][-1]['result']

    def log_text(self):
        return self.log.read_text(encoding='utf-8')

    def test_the_derived_screens_read_as_intended(self):
        """What the two screens made here for the scripted game read as (the real ones are test_event_perception's)."""
        reader = EventScreenReader()
        world = ScriptedEvent(self.engine.device, 'quiet')
        quiet = reader.classify(world.screens['quiet'])
        self.assertIs(quiet.screen_state, ScreenState.MAIN_ACTIVE)
        self.assertFalse(quiet.fever_ready or quiet.is_resting or quiet.bag_full_indicator
                         or quiet.upgrade_available or quiet.upgrade_new_badge or quiet.challenge_ready)
        self.assertIs(reader.classify(world.screens['upgraded']).screen_state, ScreenState.UPGRADE_OPEN)
        self.assertTrue(reader.classify(world.screens['upgraded']).details['first_upgrade_red_cost'])
        self.assertTrue(reader.card_changed(reader.first_upgrade_card(world.screens['upgradelist']),
                                            reader.first_upgrade_card(world.screens['upgraded'])))

    def test_the_n_badge_opens_the_drawer_first_then_the_fever_runs_and_the_missions_are_claimed(self):
        """EAB's Korean screen with the fever ready and the N badge on the anvil (v1.8.2: the badge comes first): the
        drawer, its first card to no effect, closed back onto the same screen; the fever button; the fever runs (EAB's
        English screen); the main screen comes back and the mission box is tapped five times."""
        self.world('fever')
        job = self.run_until(lambda: self.engine.device.clicks().count(MISSION) >= 5)
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER + [FEVER] + THE_MISSIONS)
        self.assertEqual(self.engine.device.start_app_intents, ['com.stove.epic7.google'])
        result = self.finish()
        self.assertEqual((result['kind'], result['state'], result['reason']), ('event', 'CANCELLED', 'USER_STOP'))
        self.assertEqual((result['stats']['fever_activations'], result['stats']['mission_claims']), (1, 1))
        self.assertIn('[EAB] CANCELLED USER_STOP · 가방 확인 0 · 일괄 판매 0 · 피버 1 · 업그레이드 0 · 도전 0(실패 0) · 미션 1 · 입력 9회',
                      self.log_text())

    def test_a_full_bag_is_sold_and_the_missions_claimed(self):
        self.world('maxbag')
        job = self.run_until(lambda: self.engine.device.clicks().count(MISSION) >= 5)
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER + [BAG, SELL_ALL] + THE_MISSIONS)
        stats = self.finish()['stats']
        self.assertEqual((stats['bag_checks'], stats['bag_clears'], stats['mission_claims']), (1, 1, 1))

    def test_the_arrow_opens_the_drawer_which_is_closed_when_a_tap_has_no_effect(self):
        """EAB's screen with the arrow: the first card is the same after the tap (EAB's screen, replayed), the drawer
        is closed, and EAB's wait for three sales keeps the arrow from opening it again."""
        self.world('upgradeenable', home='upgradeenable')
        job = self.run_until(lambda: self.engine.device.captures >= 40)
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER)
        self.assertEqual(self.finish()['stats']['upgrades_completed'], 0)

    def test_an_upgrade_that_took_is_counted_and_the_drawer_is_closed_on_a_red_cost(self):
        self.world('upgradeenable', home='upgradeenable', upgrade_takes=True)
        job = self.run_until(lambda: self.engine.device.captures >= 40)
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER)
        self.assertEqual(self.finish()['stats']['upgrades_completed'], 1)

    def test_a_challenge_is_opened_started_and_its_result_closed(self):
        """EAB's Korean main screen with the four lights on (and the N badge), the popup with its four lights on, a
        run (two of EAB's screens), the result."""
        self.world('challenge_main_ko', later=A_CHALLENGE_RUN)
        job = self.run_until(lambda: RESULT_OK in self.engine.device.clicks())
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER + [CHALLENGE, START, RESULT_OK])
        stats = self.finish()['stats']
        self.assertEqual((stats['challenges_started'], stats['challenges_failed']), (1, 0))

    def test_a_failed_challenge_s_back_button_is_pressed_where_it_was_seen(self):
        self.world('challenge_fail_ko')
        job = self.run_until(lambda: self.engine.device.clicks())
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), [FAIL_BACK])
        self.assertEqual(self.finish()['stats']['challenges_failed'], 1)

    def test_a_level_up_popup_is_closed(self):
        self.world('levelup_ko')
        job = self.run_until(lambda: self.engine.device.clicks())
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), [CLOSE])

    def test_a_screen_that_is_not_the_minigame_ends_the_run_without_a_tap(self):
        detail = self.engine.run('EventPrepare', event_patches())   # the noisy backdrop: none of the minigame's screens
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.clicks(), [])
        result = self.finish()
        self.assertEqual((result['state'], result['reason'], result['stats']['unknown']), ('FAILED', 'ERR_UNKNOWN_SCREEN', 6))
        self.assertIn('아르티나 키우기', result['detail'])

    def test_a_capture_that_keeps_failing_ends_the_run(self):
        self.world('quiet')
        self.engine.device.fail_captures = 10
        detail = self.engine.run('EventPrepare', event_patches())
        self.assertTrue(detail.status.failed)
        self.assertEqual((self.finish()['reason'], self.engine.device.clicks()), ('ERR_CAPTURE', []))

    def test_the_switches_travel_through_the_option_nodes(self):
        """Fever off: the ready fever is not used (the N badge's drawer still is). Upgrade off: neither the arrow nor
        the badge opens the drawer, and a full bag is sold straight away. Challenge off: the four lights are left."""
        self.world('fever')
        job = self.run_until(lambda: self.engine.device.clicks().count(UPGRADE_CLOSE) >= 1)
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER)
        self.world('maxbag')
        job = self.run_until(lambda: self.engine.device.clicks().count(MISSION) >= 5, event_patches(upgrade=False))
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), [BAG, SELL_ALL] + THE_MISSIONS)
        self.world('challenge_main_ko', later=A_CHALLENGE_RUN)
        job = self.run_until(lambda: self.engine.device.clicks().count(UPGRADE_CLOSE) >= 1, event_patches(challenge=False))
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER)

    def test_the_numbers_travel_through_the_option_nodes(self):
        """One sale (the option) lets the arrow open the drawer again; EAB claims the missions only on a screen it
        has nothing else to do on, so they come after that visit."""
        self.world('maxbag', home='upgradeenable')
        job = self.run_until(lambda: self.engine.device.clicks().count(MISSION) >= 5, event_patches(sells='1'))
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER + [BAG, SELL_ALL] + THE_DRAWER + THE_MISSIONS)
        self.assertEqual(self.finish()['stats']['bag_clears'], 1)

    def test_a_number_eab_s_dialog_would_refuse_fails_the_task_before_anything_is_pressed(self):
        self.world('maxbag')
        with self.assertLogs('eabmobile', level='ERROR') as said:
            detail = self.engine.run('EventPrepare', event_patches(minutes='0'))
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.clicks(), [])
        self.assertIn('가방 확인 주기는 0보다 큰 숫자여야 합니다', ' '.join(said.output))
        self.assertFalse(self.journal.exists())   # nothing began: there is no session to record

    def test_slice_boundaries_re_enter_through_the_pipeline(self):
        """Every yield hands control back to the host, which calls again: the sale and its missions still come out
        right, blind mission taps after a hand-back included."""
        self.world('maxbag')
        with patch.object(runner_module, 'SLICE_SECONDS', 0.0):
            job = self.run_until(lambda: self.engine.device.clicks().count(MISSION) >= 5)
            self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER + [BAG, SELL_ALL] + THE_MISSIONS)
        self.assertEqual(self.finish()['stats']['bag_clears'], 1)

    def test_nothing_is_sent_after_the_stop(self):
        self.world('fever')
        job = self.run_until(lambda: len(self.engine.device.clicks()) >= 3)
        self.stop(job)
        sent = list(self.engine.device.inputs); time.sleep(0.3)
        self.assertEqual(self.engine.device.inputs, sent)
        self.assertFalse(self.engine.tasker.running)


if __name__ == '__main__':
    unittest.main()
```

