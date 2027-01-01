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

### Task 12: v0.3.11 — 멈추지 않게: 이벤트의 알 수 없는 화면, 장비 탭의 결함, e7gear (설계 §7)

사용자: "커밋후 푸쉬하고 저번처럼 절대 멈추지 않게 작업하고 옵티마이저도 결함이 있는지 확인해봐", 그리고 "https://github.com/E7gear/e7gear.github.io/tree/main 그리고 옵티마이저로 나온 텍스트파일로 이게 자동으로 장비 처분하는 깃허브거든? 이 코드도 추가하자". 속도는 건드리지 않는다 — 어느 길에도 대기를 더하지 않고, 더 길어진 대기는 멈추지 않게 하는 쪽(알 수 없는 화면을 끝내지 않고 기다림) 하나다.

**Files:**
- Modify: `resource-project/agent/eabmobile/event/runner.py` (`UNKNOWN_AFTER_SEEN = 90`, `_run`의 `seen`), `resource-project/interface.json` (v0.3.11, 이벤트 설명)
- Create: `host-overlay/app/src/test/java/com/aliothmoon/maafw/gearopt/NumberFieldTest.kt`, `AndroidGearFilesTest.kt`, `GearSlotsTest.kt`
- Modify (코틀린 오버레이 `gearopt/`): `Optimizer.kt`, `FribbelsFormat.kt`, `GearFiles.kt`, `AndroidGearFiles.kt`, `GearOptimizerViewModel.kt`, `GearControls.kt`, `GearOptimizerScreen.kt`, `GearEditors.kt`, `GearModel.kt`, `StatCalculator.kt`, `GearFormat.kt`
- Modify (시험): `tests/test_event_runner.py`, `tests/maaengine/test_event.py`, `tests/test_readme.py`, `FribbelsFormatTest.kt`, `OptimizerTest.kt`, `GearOptimizerViewModelTest.kt`, `GearFormatTest.kt`

- [x] **Step 1:** v0.3.4~v0.3.10을 커밋해 푸시 — `3740fb4`(코드)·`74f7652`(문서), `origin/v0.3.0-epiccoach`.
- [x] **Step 2 (이벤트):** 시험을 먼저 써서 빨강을 보이고(들어 본 뒤 EAB 한도를 넘어도 끝나지 않음·기다리는 동안 아무것도 누르지 않음·3분 뒤 끝남·조각을 건너서도 기다림, 실제 엔진 끝까지 1개), `seen`과 `UNKNOWN_AFTER_SEEN`을 넣어 초록. 돌려막기 네 가지 4/4 적발.
- [x] **Step 3 (장비 — 죽거나 멈추던 길 여덟):** 저장 실패·보관함 읽기 실패·겹치는 저장·깊이 묶인 글·정렬 도중의 중지·내보내기 거절·너무 큰 파일·숫자가 아닌 값. 시험을 먼저 써서 14개가 빨강(`StackOverflowError`, `mostInHand 3`, 처리되지 않은 예외, 중지 뒤 14.2초)인 것을 보이고 고쳐 초록.
- [x] **Step 4 (장비 — 틀리게 보이던 것):** 옛 결과 표시, 스낵바(`snapshotFlow`), id `"007"`, 긴 영웅 목록(창), 빈 칸은 빈 칸. **첫 수정(메뉴 안 `LazyColumn`)은 JVM을 전부 통과했지만 에뮬레이터에서 앱을 죽였다**(M3 메뉴의 intrinsic 측정) → `AlertDialog`로.
- [x] **Step 5 (e7gear):** 저장소를 읽음 — 빌드 결과물만, 라이선스 없음, 게임 안에서 팔지 않는 판별 사이트. 코드도 자료도 가져오지 않음. 내보내기 파일이 실제 사이트의 "옵티마이저 파일로 일괄 판별"에 들어가는지 확인(장비 600개 → "판별 완료 600/600", 보관 455·점수 미달 24·처분 121). 사이트가 파일을 거절하는 조건을 읽어 직접 추가의 주 옵션·부옵션을 부위별로 제한(`GearSlotsTest`).
- [x] **Step 6 (숫자 칸 — 에뮬레이터가 찾은 것):** 최종 빌드로 영웅 편집기를 다시 밟다가 칸이 천 단위 쉼표로 잠기는 것을 찾음(v0.3.10 APK에서도 직접 확인). `NumberFieldTest` 8개를 먼저 써서 전부 빨강(`"1,002"`, `"3"`, `"2,500"`) → `FieldText`(쉼표 없이 보이기·밖의 값이 다를 때만 따라가기·쉼표 벗기기)로 초록, 가중치 0은 빈 칸.
- [x] **Step 7 (확인):** 장비 JVM 72개, 전체 JVM 1588개(실패 2는 기존), 전체 파이썬 772개(813초), 돌려막기 장비 29개·이벤트 4개 모두 적발. 최종 APK 릴리스 95,419,471바이트 sha256 `0c4f8569…a34c`, 디버그 172,534,292바이트 sha256 `aa318cf6…1825`. 에뮬레이터(릴리스) 여섯 번 빌드해 매번 다시 봄 — `docs/TEST_REPORT.md` v0.3.11 절.
- [x] **Step 8 (문서):** README(버전·이벤트·장비 탭의 e7gear 문장), `docs/BUILD.md`, `docs/TEST_REPORT.md`, `docs/SPECIFICATION.md`, `docs/UPSTREAM.md`, 설계 §7, 이 문서. 계획 블록(`runner.py`·`test_event_runner.py`·`test_event.py`) 동기화.

### Task 13: v0.3.12 — e7gear 일괄 판별 엔진을 앱 안으로 (설계 §8)

사용자: "https://github.com/E7gear/e7gear.github.io/tree/main 그리고 옵티마이저로 나온 텍스트파일로 이게 자동으로 장비 처분하는 깃허브거든? 이 코드도 추가하자", 그리고 Task 12 Step 5에서 라이선스 없음을 이유로 가져오지 않았다가 다시 물었을 때 "만든이가 포팅해달라고 부탁해서 하고있는건데 … 그냥 공적으로 게임에서 널리 사용되라고 만든거지". **설계 §7.4와 Task 12 Step 5의 "가져오지 않는다"는 여기서 뒤집힌다** — 허락은 사용자의 말로 확인했다(2026-12-13). 자동화 스크립트의 인식·대기·속도는 건드리지 않는다: 도구 하나를 더한 것이고, 판별은 게임 화면을 보지도 누르지도 않는다.

**Files:**
- Create: `tools/vendor_e7gear.py` (가져오는 도구), `tools/e7gear_answers.py` (원본 묶음에서 황금 표본의 답을 받는다)
- Create: `resource-project/agent/eabmobile/e7gear/__init__.py`, `e7gear/runner.py` (`JudgeRunner`: 요청 검사, 사이트의 다섯 함수 옮김, 조각마다 판별, 진행·결과 파일, 이어서, 같은 날, `run` 도장), `e7gear/vendor/` (코드 27파일 7,054줄, 자료 11파일, `provenance.json`, `NOTICE.md`)
- Create: `resource-project/resource/pipeline/gearjudge.json` (노드 `GearJudgeSlice` 하나, `next`는 자기 자신)
- Modify: `resource-project/agent/eabmobile/maa/action.py` (`GearJudgeSlice`), `machine.py` (`GearJudgeStats`과 요약 줄), `main.py` (동작 등록), `resource-project/interface.json` (v0.3.12: 작업 `GearJudge`, 프리셋 `ScriptGearJudge`), `host-overlay/.../ui/tasks/EabScriptLauncher.kt` (판별의 프리셋을 작업 목록에서 뺀다)
- Create (코틀린 오버레이 `gearopt/`): `GearJudge.kt` (요청 문장, 진행·결과 읽기, 목록 규칙), `GearJudgeList.kt` (찾기·거르기·정렬·쪽), `GearJudgeDoor.kt` (문의 인터페이스), `GearJudgeHost.kt` (PI 폴더의 파일, 세션 규칙, 되돌릴 구성, Koin), `GearJudgeScreen.kt` (일괄 판별 칸과 결과 창)
- Modify (코틀린 오버레이 `gearopt/`): `GearModel.kt` (`StatValue.modified`, `GearMarks`), `FribbelsFormat.kt`, `GearFiles.kt` (`judgment.json`·`judge-return.txt`, 저장된 등급), `AndroidGearFiles.kt` (`writeWhole`), `GearOptimizerViewModel.kt`, `GearOptimizerScreen.kt`, `host-overlay/patches/0008-eab-gear-optimizer.patch` (`GearJudgeDoors` 등록)
- Create (시험): `tests/fixtures/e7gear-corpus.json`, `tests/fixtures/e7gear-golden.json`, `tests/test_e7gear_engine.py` (11), `tests/test_e7gear_judge.py` (60), `tests/test_vendor_e7gear.py` (15), `tests/maaengine/test_gearjudge.py` (8), `GearJudgeTest.kt` (12), `GearJudgeListTest.kt` (13), `GearJudgeViewModelTest.kt` (31), `GearJudgeHostTest.kt` (8)
- Modify (시험): `FribbelsFormatTest.kt` (+2), `GearKoinWiringTest.kt`, `tests/test_host_patches.py`, `tests/maaengine/test_interface_schema.py`, `tests/test_resources.py` (+1), `tests/test_readme.py` (+2)
- Modify (문서): README, `docs/SPECIFICATION.md` (FR-09), `docs/UPSTREAM.md`, `docs/BUILD.md`, `docs/TEST_REPORT.md`, 설계 §8, 이 문서

- [x] **Step 1 (가져오기 — 시험 먼저):** 저장소의 묶음 구조를 확인하고(설계 §8.1), `test_e7gear_engine`·`test_vendor_e7gear`을 먼저 쓴 다음(파일마다 sha256, 27파일, `eval`·`exec`·서브프로세스·네트워크 없음, 가져오는 규칙, `NOTICE.md`), `tools/vendor_e7gear.py`로 가져왔다. `meta_targets.json`은 엔진이 읽는 칸만 남겼다(59,937,217 → 19,466,150바이트) — 칸은 코드를 읽어 적은 목록과 실제로 돌려 본 추적 둘로 찾았고(코드만으로는 한 칸을 빠뜨렸다), 원본과 줄인 것을 나란히 돌려 일괄 판별·영웅 집중 판별·프로필 조회는 바이트 단위로 같음을 보았다(§8.2).
- [x] **Step 2 (사이트와 같게):** 사이트 탭의 결과 카드 600개를 읽어 두고(보관 455·점수 미달 24·처분 121), 압축된 자바스크립트에서 장비 하나에 대해 하는 일(`ri`·`Pr`·`$r`·`Qr`·`gi`)을 읽어 `runner.py`로 옮겼다. 대조하며 세 가지를 고쳤다: 세 탭은 파이썬의 다섯 분류와 다르다, `modification_state`는 값이 있을 때만 보낸다, 설정은 두 칸만 보낸다. 600개 전부 같다(§8.3).
- [x] **Step 3 (러너·파이프라인·인터페이스):** `JudgeRunner`는 요청을 검사하고(등급·지문·20,000개·85레벨 이상), 조각마다 200초까지 넷씩 판별하며 조각마다 진행을 파일에 적는다. 같은 보관함·같은 등급·같은 날에 끝난 판별은 그대로 주고(`fresh`이면 처음부터), 멈춘 판별은 멈춘 곳부터 이어 간다. 노드는 `DirectHit` + `GearJudgeSlice` 하나. 시험 `test_e7gear_judge` 60개, 실제 엔진 끝까지 `test_gearjudge` 8개.
- [x] **Step 4 (코틀린):** 요청 문장은 내보내기와 같게(`GearJudge.request`), 결과는 `progress.json`·`results.jsonl`에서 읽는다(끊긴 줄·다른 요청의 결과·엔진이 답하지 않은 장비는 버림). 찾기·거르기·정렬·20개씩 쪽은 사이트와 같은 뜻. 판별은 호스트의 실행 세션을 써서 다른 스크립트와 같은 길로 돈다. JVM 66개를 먼저 쓰고 초록.
- [x] **Step 5 (에뮬레이터가 찾은 넷):** 거르기 패널이 목록 위 화면 밖에 열림, 호스트의 눈 보호 질문과 취소 뒤에 남는 판별 설정, 세션의 말을 탭이 듣지 못함, 다시 판별 뒤 약 3초 동안 보이던 지난번 숫자. 각각 시험을 먼저 써서 빨강을 보이고 고쳤다(설계 §8.10, `docs/TEST_REPORT.md` v0.3.12 절).
- [x] **Step 6 (돌려막기·전체 시험):** 고침과 지킨 것을 하나씩 지워 보았다 — Kotlin 61개, 파이썬 77개(러너와 동작 44, 가져오는 도구 23, 가져온 엔진 10) **모두 적발**. Kotlin의 넷째 돌림에서 하나가 남았다(이번 판별의 진행을 본 뒤에도 "아무것도 적지 않음" 깃발을 되돌리지 않음): 그 길을 노린 시험이 진행 파일의 `fingerprint` 키를 지워 읽을 수 없는 갈래로 가고 있었다. 읽을 수 있지만 다른 요청의 진행이라는 시험을 더해(`GearJudgeViewModelTest` 30 → 31) 다섯째 돌림에서 61/61. 그 전의 Kotlin 돌림은 `--no-watch-fs` 없이 돌아 믿지 않고 버렸다(그 가운데 하나를 멈추다가 오버레이 파일 한 줄이 지워진 채 남아 되살렸다). 최종 트리에서 장비 JVM 138개, JVM 전체 1654개(실패 2는 기존), 실제 엔진 파이썬 전체 869개(870초), 기본 `python3` 869개 가운데 608개 실행·통과·261개 건너뜀 — `docs/TEST_REPORT.md` v0.3.12 절.
- [x] **Step 7 (빌드·에뮬레이터·문서):** 릴리스를 네 번 빌드해 그때마다 에뮬레이터(API 34)의 릴리스에서 보았다 — 보관함 600개가 21초에 455·24·121(사이트와 같다), 중지·이어서·다시 판별·앱 강제 종료 뒤 이어서·보관함 바뀜·재시작 뒤 보존, 그리고 첫 빌드가 보여 준 네 결함. 최종 트리에서 다시 빌드한 `dist/app-release.apk` 96,373,455바이트 sha256 `7b54ff4c…faf4`는 세 번째 빌드와 바이트 단위로 같고, `dist/app-debug.apk` 173,760,584바이트 sha256 `2a00c450…c0ec`. 최종 APK를 다시 올려 다시 판별을 0/600부터 끝까지 돌려 같은 결과를 보았다. 문서: README(일괄 판별 문단·라이선스), `docs/SPECIFICATION.md`(FR-09), `docs/UPSTREAM.md`, `docs/BUILD.md`(빌드 결과·사용법·다시 가져오기·JVM 시험), `docs/TEST_REPORT.md`, 설계 §8.10, 이 문서. 계획 블록(새 파일 아홉, 바뀐 파일 아홉) 동기화.

### Task 14: v0.3.13 — 결함 조사 둘째 돌림: 끊긴 결과 파일, 닫힌 동안 끝난 판별, 조각 사이에 멈춘 옛 세션, 매 번 읽는 결과; 옵티마이저 대조 (설계 §8.11)

사용자: "결함을 계속 조사해서 수정해줘", 이어 "옵티마이저 기능은 잘돌아가? 고치지않은건 고쳐야되고". 읽기로 모은 열 후보를 하나씩 돌려 보아 넷이 결함이었다(§8.11의 표; 둘은 첫 돌림에서 남은 한계로 두었다가 다시 보아 결함이 되었다). 스크립트의 인식·대기·속도는 건드리지 않았다.

**Files:**
- Modify: `resource-project/agent/eabmobile/e7gear/runner.py` (`_lines()`가 못 읽는 글자를 바꿔 읽는다)
- Modify: `resource-project/agent/eabmobile/maa/action.py` (`ScriptSlice`·`GearJudgeSlice`: 60초 부르지 않은 세션은 조각 사이에 끝난 것으로 보고 버린다)
- Modify (코틀린 오버레이 `gearopt/`): `GearOptimizerViewModel.kt` (`openJudgeDoor()`가 열릴 때 읽은 판별을 `show()`로 보여 주며 말한다)
- Modify (시험): `tests/test_e7gear_judge.py` (+6), `tests/test_slice_sessions.py` (새 파일, +4), `GearJudgeViewModelTest.kt` (+8), `tests/test_readme.py` (버전과 v0.3.13의 말)
- Modify: `resource-project/interface.json` (v0.3.13), README(현재 버전·일괄 판별 문단의 두 문장)
- Modify (문서): `docs/SPECIFICATION.md` (FR-09의 이어하기·검증 표), `docs/BUILD.md`, `docs/TEST_REPORT.md`, 설계 §8.11, 이 문서

- [x] **Step 1 (읽기·후보):** v0.3.12의 것을 끝까지 다시 읽음(러너·동작·목록·판별 읽기·화면·뷰 모델·호스트 연결·파일·옵티마이저) — 열 후보. 엔진에 이상한 형태 36가지를 직접 물어 "거절하는 장비"는 없는 길임을 보고(모두 `review`), 공통 기준·id 겹침·숫자가 아닌 값·옵티마이저의 정지·다른 러너의 반복문도 돌려 보아 결함이 아님을 확인.
- [x] **Step 2 (결함 ①, 시험 먼저):** 끊긴 글자의 결과 파일로 시험을 쓰니 세 경우 모두 `FAILED`·"'utf-8' codec can't decode…" → `errors='replace'`로 초록. 돌려막기를 준비하다 시험이 붙잡지 못할 변형 둘을 찾아 시험을 더함(온전하지 않은 줄 뒤에 온전한 줄이 더 있을 때 처음부터, U+2028가 든 줄).
- [x] **Step 3 (결함 ②, 시험 먼저):** 탭이 닫힌 동안 끝난 판별(실패·멈춤·끊김·보관 기록만·잘 끝남)의 시험. 첫 빨강은 시험의 JSON 실수였음을 진단 줄로 찾아 시험을 고치고, 원본 코드에서 **다시** 빨강(`judgeNotice` null)을 보인 뒤 `show()`로 초록. 진행 중인 판별을 열면 말하지 않는 시험을 더함.
- [x] **Step 4 (돌려막기·전체 시험):** Python 7개 중 5개 적발(살아남은 둘은 동등 변형), Kotlin 12개 모두 적발(매번 컴파일됨을 확인; 도구의 첫 돌림은 `HOME` 누락으로 시작도 하지 않아 `REFUSED`로 거부되었고 버렸다). 최종 트리에서 장비 JVM 140개, JVM 전체 1656개(실패 2는 기존), 기본 `python3` 872개(611 실행·261 건너뜀), 실제 엔진 파이썬 전체 872개(916초) — `docs/TEST_REPORT.md` v0.3.13 절.
- [x] **Step 5 (빌드·에뮬레이터·문서 — ①·②만 고친 첫 빌드):** `dist/app-release.apk` 96,373,547바이트 sha256 `0cd61295…1068`, `dist/app-debug.apk` 173,759,396바이트 sha256 `213c0700…d5b`. 에뮬레이터(API 34)에서 옛 빌드(v0.3.12)로 둘을 재현한 뒤 새 빌드로 고쳐진 것을 봄 — 끊긴 결과 파일에서 **이어서 판별** 196/600 → 21초에 455·24·121(결과 파일은 12-13과 바이트 동일), 실패·중단의 말이 열릴 때 보임. 문서: README, `docs/SPECIFICATION.md`, `docs/BUILD.md`, `docs/TEST_REPORT.md`, 설계 §8.11, 이 문서. 계획 블록(`runner.py`·`test_e7gear_judge.py`·`interface.json`·`test_readme.py`) 동기화.
- [x] **Step 6 (옵티마이저 대조):** 사용자의 "옵티마이저 기능은 잘돌아가?" — 에뮬레이터의 릴리스에서 견본 600장비로 딜러·서포터 프리셋을 돌리고, 앱의 코드와 따로 짠 정확한 계산(`optimizer-oracle.py`, 임시 파일: 세트 배치 전부와 부위 배정 열거, 상한 없는 낙관값으로 가지치기)과 대조 — 상위 7·상위 10의 점수와 순서가 모두 같다. 도구 쪽의 잘못을 고칠 때마다 차이가 좁혀졌고, 처음의 "동점"은 기기에 남아 있던 사용자 지정 가중치 때문이었다.
- [x] **Step 7 (결함 ③·④, 시험 먼저):** ③ `test_e7gear_judge` 셋과 새 `test_slice_sessions` 넷을 쓰니 원본에서 옛 요청을 끝까지 판별(`('abc', 12, 'done') != ('later', 8, 'done')`)하고 `[2] != [1, 1]` → `_called_at`·`_left_behind()`로 초록. ④ 뷰 모델 시험 여섯을 쓰니 원본에서 매 차례 읽고 59차례 뒤에도 보관 파일이 없었다(v0.3.12의 잠복 결함 — 보는 횟수를 느린 보기에서만 셈) → `polls++`를 매 차례로, `readJudgeFiles(reuse)`, `KEEP_EVERY = 60`으로 초록. 돌려막기: Python 11개 모두, Kotlin 14개 중 첫 돌림에 셋이 살아남아 실제 차이임을 확인하고 시험 셋을 더해 모두 적발.
- [x] **Step 8 (최종 트리의 전체 시험·빌드·에뮬레이터·문서):** 최종 트리에서 기본 `python3` 879개(611 실행·268 건너뜀, 75초), JVM 전체 1662개(실패 2는 기존; 장비 146개), 실제 엔진 파이썬 전체 879개(845초). `dist/app-release.apk` 96,372,571바이트 sha256 `60d57417…2be1`, `dist/app-debug.apk` 173,760,336바이트 sha256 `cca6aed1…8a22`(둘을 함께 168초). 에뮬레이터(API 34)에 올려 2,400장비 보관함으로 판별 중 `judgment.json`이 41초에 "진행 중 940/2400"로 생기고 30초 뒤 덮여지는 것(④)과 1820·96·484, 600장비의 455·24·121(결과 파일은 바이트 동일), 옵티마이저 0.0초·1위 1,214.36을 봄. 문서 2차: README, `docs/SPECIFICATION.md`, `docs/BUILD.md`, `docs/TEST_REPORT.md`, 설계 §8.11, 이 문서. 계획 블록(`maa/action.py`·`tests/test_e7gear_judge.py`) 동기화, `tests/test_slice_sessions.py` 블록 추가.

### Task 15: v0.3.14 — EAB의 장비 추출을 앱 안으로: 게임 응답 수집과 해석 서버 (설계 §9)

사용자가 "EAB 장비관련 모든 내용을 스크립트화 해서 반영해 놔"라고 하고, 방식은 **"패킷방식"**을 골랐다. 상류 v1.9.2를 읽어 장비 내용의 전부를 표로 적었다(§9.1). EAB의 코드는 읽기만 하고 모두 다시 쓴다(정적 표 두 개만 자료로 가져온다, §9.5). 진짜 서버에는 닿하지 않는다(§9.2 — 지켜지지 않은 한 번은 §9.9).

**Files:**
- Create (코틀린 오버레이 `gearopt/extract/`): `GearApi.kt`, `GearProofOfWork.kt`, `GearSigning.kt`, `GearDevice.kt`, `GearBlocks.kt`, `GearCatalog.kt`, `GearTables.kt`(생성), `GearExportFormat.kt`, `Ip4.kt`, `TcpConnection.kt`, `Upstream.kt`, `TunRelay.kt`, `ResponseRecorder.kt`, `GearExtract.kt`(코스 `GearExtract`·메시지 `GearMessages`·파일 `ExtractFiles`), `GearAndroid.kt`(키스토어·등록 파일·동의 표식·`VpnSockets`·`GearCaptureHolder`·`GearGameRestart`·`AndroidExtractDoors`·`ServiceCapture`·디버그 빌드만의 `GearDebug`), `GearCaptureService.kt`(VpnService)
- Create (코틀린 오버레이 `gearopt/`): `GearExtractScreen.kt`(장비 추출 구역)
- Create: `tools/gear_tables.py` (EAB 체크아웃의 표 두 개를 읽어 `GearTables.kt`를 쓴다)
- Modify (코틀린 오버레이 `gearopt/`): `FribbelsFormat.kt`, `GearModel.kt`, 새 `IngameScore.kt`, `GearJudgeList.kt`, `GearJudgeScreen.kt`, `GearOptimizerViewModel.kt`(추출 상태·함수·`GearExtractDoors`), `GearOptimizerScreen.kt`(추출 구역·동의 창·연결 동의 런처)
- Create: `host-overlay/patches/0009-eab-gear-extract.patch` (`AndroidManifest.xml`: `GearCaptureService`의 선언 — `BIND_VPN_SERVICE`·specialUse, 앱의 `networkSecurityConfig`; `di/ViewModelModule.kt`: `GearExtractDoors`), `host-overlay/app/src/main/res/xml/eab_gear_network_security.xml`(루프백만 평문 http)
- Modify: `scripts/build_android.sh` (복원 목록에 위 xml)
- Create·Modify (시험): `GearProofOfWorkTest.kt`, `GearSigningTest.kt`, `GearApiTest.kt`(가짜 서버 `FakeGearServer.kt`), `GearBlocksTest.kt`, `GearCatalogTest.kt`, `GearExportFormatTest.kt`, `Ip4Test.kt`, `ResponseRecorderTest.kt`, `TcpConnectionTest.kt`, `TunRelayTest.kt`, `GearExtractTest.kt`, `GearGameRestartTest.kt`, `GearExtractViewModelTest.kt`, `GearKoinWiringTest.kt`(추출의 문), `FribbelsFormatTest.kt`, `GearJudgeListTest.kt`, `GearOptimizerViewModelTest.kt`, `IngameScoreTest.kt`
- Modify: `tests/test_host_patches.py`(아홉 번째 패치), 새 `tests/test_gear_tables.py`
- Modify: `resource-project/interface.json` (v0.3.14), README, `tests/test_readme.py`, `docs/UPSTREAM.md`, `NOTICE`
- Modify (문서): `docs/SPECIFICATION.md`(범위 문장과 FR-08·FR-09·FR-10), `docs/BUILD.md`, `docs/TEST_REPORT.md`, 설계 §9(§9.9는 구현 뒤에), 이 문서

- [x] **Step 1 (장비 탭의 파일·표시, 시험 먼저):** EAB 꼴로 지은 파일로 능력치 없는 영웅·`l`·`storage`·`ingameEquippedId`·점수 추정의 시험을 쓰고 원본에서 빨강을 본 뒤 고친다.
- [x] **Step 2 (서버 규격):** 가짜 서버(PoW 확인·서명 검증·본문 확인)와 함께 `GearProofOfWork`·`GearSigning`·`GearDevice`·`GearApi`·`GearBlocks`·`GearCatalog`·`GearExportFormat`을 시험 먼저. (돌려막기 77건 중 76 잡힘, 1 동치)
- [x] **Step 3 (수집):** `Ip4`·`TcpConnection`·`Upstream`·`TunRelay`·`ResponseRecorder`를 가짜 TUN·진짜 로컬 소켓으로 시험 먼저. (돌려막기 60건 중 59 잡힘, 1 동치)
- [x] **Step 4 (앱):** 매니페스트 패치, `GearCaptureService`, `GearExtract` 흐름, 장비 탭의 추출 구역(동의 창·상태·끝내기·결과·기기 초기화).
- [x] **Step 5 (검증·문서):** 돌려막기, 전체 JVM·파이썬, 빌드, 에뮬레이터(VPN 동의·중계·기록·가짜 서버까지), 문서, 계획 블록. — 에뮬레이터에서 파서의 부호 읽기와 tun 읽기의 끊김을 찾아 고쳤다(설계 §9.9).

### Task 16: v0.3.14 — 상류 v1.8.7~v1.9.2의 장비 외 변경: 이벤트 v1.8.12, 상점 v1.8.11 (설계 §10)

v1.9.2를 읽으며 장비에만 집중하다 검증 중에 찾았다. 커밋 30개를 파일별로 읽어 표로 적었고(설계 §10), 이 프로젝트가 옮긴 스크립트에 해당하는 것만 옮긴다. 시험 먼저.

**Files:**
- Modify: `resource-project/agent/eabmobile/event/runner.py` (`_perform_upgrade`: 변화가 1초간 유지되어야 셈), `resource-project/agent/eabmobile/event/data/event_layout.json` (EAB v1.9.2의 `screen_layout.json` 바이트 그대로), `resource-project/agent/eabmobile/maa/event_perception.py` (비용 색 카운트 둘과 감지 제거)
- Modify: `resource-project/agent/eabmobile/shop/runner.py` (`_find_refresh_button`·`_wait_for_loading_to_clear`·늦은 확인창·`_say_time_left`·`wall`), `resource-project/agent/eabmobile/shop/perception.py` (`dimmed`), `resource-project/agent/eabmobile/maa/perception.py` (`dimmed`), `resource-project/agent/eabmobile/settings.py` (`Timings` 넷, `DIMMED_MEAN`)
- Modify (시험): `tests/test_event_runner.py`, `tests/test_event_perception.py`, `tests/test_event_data.py`, `tests/maaengine/test_event.py`, `tests/test_runner.py`, `tests/maaengine/test_perception.py`, `tests/test_slice_sessions.py`·`tests/test_e7gear_judge.py` (60초를 실제 초로)
- Modify (문서): 설계 §10, README, `docs/UPSTREAM.md`, `docs/SPECIFICATION.md`(FR-01·FR-07), `docs/TEST_REPORT.md`, 이 문서

- [x] **Step 1 (이벤트 v1.8.12):** EAB의 바뀐 시험을 옮겨 빨강 7건 → 초록. 빨간 비용 감지 제거, 레이아웃 파일을 v1.9.2의 것으로(바이트 동일 시험 포함). 실제 엔진 시험 열여섯 초록. 돌려막기 12건 → 10 잡힘·동치 둘.
- [x] **Step 2 (상점 v1.8.11):** 단추 세 번·로딩 대기·늦은 확인창·예상 시간. 빨강 6건 → 초록. 실제 인식기의 `dimmed` 시험. 돌려막기 23건 → 21 잡힘·동치 둘.
- [x] **Step 3 (v0.3.13 돌려막기 도구 재검증):** 묵은 `.pyc` 허점을 고치고(`-B`) 두 도구를 다시 돌려 조각의 세션 규칙 한 건이 살아남았음을 찾아 시험을 실제 초로 고정(11/11).
- [x] **Step 4:** 문서, 계획 블록 동기화.

### Task 17: v0.3.15 — 결함 조사 셋째 돌림: 장비 추출의 취소·남은 시간·단추·취소 뒤의 옛 코스, 내보내기의 빈 옵션·착용자, 상점 복구 전 늦은 확인창; 검토 둘 (설계 §11)

에뮬레이터의 못 본 길(`onRevoke`, 5분)을 걷다 ①을, 검토자 둘(코틀린·파이썬, 읽기 전용)에게 맡겼다가 ②·③·⑤·⑥·⑦을 찾았고 ④는 취소 시험을 쓰다가 찾았다. ⑧~⑩은 ①②를 에뮬레이터에서 v0.3.15 디버그 빌드로 보던 중 찾았다 — 취소 12초 뒤에 빨간 "연결하지 못했습니다"가 취소의 알림을 덮었다. 지적은 코드로 하나하나 확인한 뒤 받았다. 시험 먼저.

**Files:**
- Modify: `host-overlay/app/src/main/java/com/aliothmoon/maafw/gearopt/extract/GearExtract.kt` (`Capture.recordingLeft()`, `capture.start`를 `try/finally` 안으로, `ensureRegistered` 뒤 취소 검사), `extract/ResponseRecorder.kt` (`recordingLeft()`), `extract/GearAndroid.kt` (holder·service capture의 `recordingLeft()`), `extract/GearExportFormat.kt` (빈 `op`, null `p`), `extract/GearCatalog.kt` (빈 코드)
- Modify: `host-overlay/app/src/main/java/com/aliothmoon/maafw/gearopt/GearOptimizerViewModel.kt` (취소 신호, `endsTheRecording`, 취소의 말, `loaded` 검사, LAZY 시작, `news()`·`going()`), `gearopt/GearExtractScreen.kt` (단추 이름·안내)
- Modify: `resource-project/agent/eabmobile/shop/runner.py` (`_refresh`의 `_delayed_confirmation`, `_refresh_once`의 `_confirm_refresh` 분리)
- Modify (시험): `gearopt/extract/GearExtractTest.kt`, `extract/ResponseRecorderTest.kt`, `extract/GearExportFormatTest.kt`, `extract/FakeGearServer.kt` (`holdChallenge`·`holdGear`), `gearopt/GearExtractViewModelTest.kt` (실제 IO 디스패처·`awaitReal`, 캡처의 `holdBlocks`), `tests/test_runner.py` (`RefreshFinding` +2, 고리 둘)
- Modify (환경·문서): `.gitignore`(`.venv` — 가상 환경은 iCloud 밖 `~/.cache/eab-mobile/venv`, 저장소의 `.venv`은 심볼릭 링크), `.gitattributes`(가져온 e7gear 엔진은 바이트 그대로 — `-text`; 시험 `tests/test_vendor_e7gear.py` +2), README, `docs/BUILD.md`, 설계 §10 정정·§11, `docs/TEST_REPORT.md`, `docs/SPECIFICATION.md`, `resource-project/interface.json`(v0.3.15), 이 문서

- [x] **Step 1 (①남은 시간):** 진짜 기록기를 얹은 코스를 벽시계로 돌리는 시험 → 빨강(-1.79e12 ms) → `recordingLeft()` → 초록. 기록기 시험 하나 더.
- [x] **Step 2 (②③④취소·단추·읽기 전):** 시험 A(시작이 끊긴 캡처도 `stop()`)·B(실제 IO 스레드, 질문이 나가 있는 동안 취소 → `/v1/challenge`만)·C(해석 중 단추 → 파일 없음)·D(읽기 전 시작 금지) → 각각 빨강 → 초록. B의 첫 원고는 `init`이 상태를 통째로 바꾸는 데 걸려(D의 원인) 틀린 자리에서 빨강이었고, 타임라인을 찍어 원인을 가렸다.
- [x] **Step 3 (⑤⑥내보내기):** 빈 `op`·null `p`·빈 코드 → 빨강 → 초록.
- [x] **Step 4 (⑦상점):** 마지막 보기 뒤 뜬 확인창 → 스크롤 없이 확인(빨강: 스크롤 둘) → `_delayed_confirmation()` → 초록. 고리: 새 캡처인지(프레임 번호), 어두운 동안 누르지 않음, 늦은 확인의 기록-먼저(멈춤 직후 UNCERTAIN).
- [x] **Step 5:** 돌려막기 — JVM 13건 모두 잡힘(9번은 변형 문구가 컴파일이 안 돼 고쳐 다시), 상점 5건 모두 잡힘(한 건은 "새 프레임" 고리를 더해 잡힘). 전체, 빌드, 에뮬레이터.
- [x] **Step 6 (⑧⑨⑩취소 뒤의 옛 코스):** 시험 E(질문이 취소 뒤 거절 → 취소의 알림 그대로)·F(해석 중 취소 뒤 늦은 거절 → 그대로)·G(취소 직후 다시 시작 → 새 코스의 끝내기로 파일)·H(등록 응답을 기다리던 중의 취소 → 카탈로그·캡처·재시작 없음, 등록은 남음)·I(취소 뒤 예상 못 한 예외 → 알림 그대로) → E·F·G·H 빨강(F·G는 에뮬레이터에서 본 것, G는 "새 코스의 파일을 기다리다 시간 초과") → 취소된 코스는 실패를 말하지 않고(`news()`), `finally`는 탭의 코스일 때만 비우고(`going()`, LAZY 시작), 코스는 등록 뒤 바로 취소를 본다 → 초록.
- [x] **Step 7:** 돌려막기 둘째 — 6건 중 5건 잡힘(실패 알림 지킴 둘, `finally` 지킴, 취소 신호, 등록 뒤 검사). 살아남은 하나는 LAZY 시작(코스가 자기를 탭의 코스로 알기 전에 달리지 않게 하는 순서 보장 — 시험 스케줄러에서는 `launch`가 늘 나중에 돌아 드러나지 않는다). "예상 못 한 예외" 지킴은 첫 돌림에 시험이 없어 살아남아 I를 더해 잡았다.
- [x] **Step 8:** 전체(JVM 1813·실패 2 기존·건너뜀 3, 파이썬 910), 빌드 둘(07:51Z·07:52Z — 그날 첫 빌드는 ⑧~⑩ 전의 것이라 다시), 에뮬레이터에서 ⑧⑨ 다시 봄, 문서(설계 §11의 표·남은 한계, TEST_REPORT v0.3.15 절과 v0.3.14 정정, BUILD 빌드 결과·시험 수, README·명세, UPSTREAM).
- [x] **Step 9 (커밋 직전):** v0.3.11~v0.3.15를 처음 커밋하려다 git이 가져온 e7gear 엔진 파일 열여섯의 CRLF를 LF로 바꿔 담는 것을 봄(`.gitattributes`의 `* text=auto`; 일하는 사본은 그대로라 시험에 안 보임). 시험 둘(저장소의 파일 == 출처 기록, git이 그대로 두는지) → 빨강 → `-text` 규칙과 다시 담기 → 초록, 커밋 트리의 38개 파일을 출처 기록과 대조.

### Task 18: v0.3.16 — 취소를 요청까지: 기다리던 요청을 끊는 것, 카탈로그·캡처 뒤의 취소; 등록은 끊지 않기 (설계 §12)

사용자: "계속해서 고쳐놔". §11의 남은 한계 (1) — 취소한 코스의 요청이 기기의 잠금을 쥔 채 응답 제한까지 살아 있어, 취소 뒤 곧 다시 시작한 코스가 "기기 등록 중…"에서 기다리는 것 — 부터. 시험 먼저.

**Files:**
- Modify: `host-overlay/app/src/main/java/com/aliothmoon/maafw/gearopt/extract/GearApi.kt` (`GearHttp.request(…, abandoned)`, `RequestWatcher`), `extract/GearDevice.kt` (질문·해석에 `cancelled`를 넘기고 등록에는 넘기지 않는다), `extract/GearExtract.kt` (끊긴 요청은 취소 예외로, 카탈로그 뒤·게임 재시작 전의 취소 검사)
- Modify (시험): `gearopt/extract/GearApiTest.kt` (+3), `extract/GearExtractTest.kt` (+5 — 요청으로 막힌 코스는 IO 디스패처로, 취소 깃발은 원자적), `extract/FakeGearServer.kt` (`holdCatalog`·`holdRegister`, 동시 실행기, 네 hold 모두 첫 요청만), `gearopt/GearExtractViewModelTest.kt` (+1)
- Modify (판·문서): `resource-project/interface.json`(v0.3.16), `tests/test_readme.py`, README, `docs/SPECIFICATION.md`, 설계 §12, `docs/TEST_REPORT.md`, `docs/BUILD.md`, 이 문서

- [x] **Step 1 (⑪⑬요청 끊기):** 시험 — 질문·해석·카탈로그를 기다리던 중 취소 → 코스가 4초 안에 취소로 끝남(응답 제한 12·30·8초를 앉아 기다리지 않음)·카탈로그 뒤에는 캡처·재시작 없음, 감시 스레드가 남지 않음, 취소 직후 다시 시작한 코스가 5초 안에 캡처에 도달 → 단계 A(취소 신호를 연결만 한 상태)로 빨강(12·30·8초 기다림, 새 코스는 10초에 시간 초과) → 감시 스레드와 뒤의 검사 → 초록. 첫 빨강은 코스 시험이 `runBlocking` 한 스레드에서 막힌 요청 때문에 관찰을 못 했고, 둘째는 가짜 서버가 한 번에 요청 하나만 받아 새 코스의 질문이 못 받아졌다 — 둘 다 시험 쪽을 고쳤다(설계 §12).
- [x] **Step 2 (⑫등록은 끊지 않음·⑭재시작 전):** 돌려막기 셋째 돌림에서 "등록도 끊기" 변형이 살아남아 마련을 다시 보았다 — 등록은 서버에 상태를 남기는 요청이라 끊지 않고 응답을 저장한다. 시험 둘(등록 응답을 기다리던 중 취소 → 응답을 받아 저장하고 취소로 끝남; 캡처 시작 직후 취소 → 재시작 0) → 빨강(등록 지워짐 / 재시작 1회) → 초록.
- [x] **Step 3:** 돌려막기 — 셋째 돌림 10건 중 9건 잡힘(살아남은 하나는 ⑫로 마련이 바뀌었고, 바뀐 마련 둘의 변형을 다시 돌려 잡힘). 전체, 빌드, 에뮬레이터, 문서.
- [x] **Step 4 (검토):** 읽기 전용 검토 하나 — 치명적 없음, 중요 하나(⑮ 감시 스레드가 한 번만 끊고 떠나 접속 전의 취소를 놓침)를 시험부터(`RequestWatcher`를 `internal`로 꺼내 "참인 동안 여러 번 끊는가" → 빨강 "dropped 1 times") 고침, 변형으로 다시 잡힘. 사소한 셋 반영(`holdGear` 통일, 시험의 `cancel` 원자화, 감시자 만들기 `try` 안). 전체 12건 모두 잡힘.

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

The run ends by a stop or by an error, never by a decision (EAB's MinigameAction.STOP is never decided). The one way
it differs from EAB is how long a screen that cannot be named is looked at (UNKNOWN_AFTER_SEEN). Nothing here reads
the clock or the screen by itself: the session's device and clock do.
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
# EAB ends a run after `max_consecutive_unknown` looks at a screen it cannot name (its event_config.json: five, two
# seconds apart). That is kept for a run that has not yet seen the minigame: started somewhere else, it ends at once.
# Once the minigame has been seen, a screen that cannot be named is most often something over it that goes by itself
# (a reconnecting notice, an animation), so nothing is pressed and the run keeps looking this many times before it ends.
UNKNOWN_AFTER_SEEN = 90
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
        seen = False                           # whether the minigame has been seen in this run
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
                eabs = self.config['max_consecutive_unknown']
                if seen and unknown == eabs + 1:
                    logger.info('알 수 없는 화면이 %d번 이어지고 있습니다. 아무것도 누르지 않고 %d번까지 기다립니다.',
                                unknown, UNKNOWN_AFTER_SEEN)
                # the minigame not yet seen: EAB's limit. Seen: what cannot be named is waited for (UNKNOWN_AFTER_SEEN)
                if unknown > (max(eabs, UNKNOWN_AFTER_SEEN) if seen else eabs):
                    logger.error('미니게임 화면을 연속으로 판별하지 못해 중지합니다.')
                    raise EabError(Reason.ERR_UNKNOWN_SCREEN,
                                   f'미니게임 화면을 연속으로 {unknown}번 판별하지 못했습니다. 아르티나 키우기 메인 화면이 맞는지 '
                                   f'확인해 주세요.')
            else:
                unknown = 0
                seen = True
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
        """The leftmost card, as often as it takes, at the most EAB's number per visit. A tap counts as an upgrade
        only when its card's change is still there a second after it was first seen (EAB v1.8.12: a change seen
        once was counted, and a cost in red closed the drawer). A tap with no lasting change closes the drawer at
        EAB's deadline, and so does the end of the visit."""
        current = observation
        for _ in range(self.config['max_upgrades_per_visit']):
            before = self.perception.first_upgrade_card(self._last.image)
            self._tap(frame, current.confirm_button_pos or self._point('upgrade_first_button'))
            deadline = self.clock.now() + self.config['upgrade_effect_timeout_sec']
            confirm_at = None                 # when a change first seen may count: a second after it was first seen
            while True:
                latest, latest_frame = self._look()
                state = latest.screen_state
                now = self.clock.now()
                if state is ScreenState.UPGRADE_OPEN:
                    changed = self.perception.card_changed(before, self.perception.first_upgrade_card(latest_frame.image))
                    if not changed:
                        confirm_at = None
                    elif confirm_at is None:
                        confirm_at = now + UPGRADE_SETTLE
                    elif now >= confirm_at:
                        self.status.stats.upgrades_completed += 1
                        self._upgrades_in_cycle += 1
                        logger.info('업그레이드 1회를 완료했습니다. (누적 %d회)', self.status.stats.upgrades_completed)
                        current, frame = latest, latest_frame
                        break
                elif state is ScreenState.UNKNOWN:
                    confirm_at = None         # what came over the drawer tells nothing: the change must show itself again
                else:
                    # a popup, or the main screen: the loop's to deal with, and nothing is counted for it
                    if state in MAIN_STATES:
                        self._complete_upgrade_cycle()
                    return latest, latest_frame
                # A change first seen near the deadline still needs its full second to settle (EAB).
                if confirm_at is not None:
                    yield
                    self._sleep(confirm_at - now)
                elif now >= deadline:
                    if state is not ScreenState.UPGRADE_OPEN:
                        return latest, latest_frame
                    logger.info('업그레이드 카드 변화가 유지되지 않아 창을 닫습니다.')
                    return (yield from self._close_upgrade_and_backoff())
                else:
                    yield
                    self._sleep(min(self.timings.poll, deadline - now))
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
CHALLENGE_GREEN = ((35, 85),)
# EAB's six colour counts, as (region kind, hue, saturation, value). (EAB v1.8.12 took the cost's two out: a tap that
# cannot be paid for is known by the card not changing, not by the colour of its cost.)
COUNTS = {
    'red': (RED, 120, 90),
    'cyan': (CYAN, 140, 150),
    'fire': (FIRE, 110, 200),
    'fever_border': (FEVER_BORDER, 140, 180),
    'arrow': (ARROW, 110, 160),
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
               'upgrade_first_card': {'roi', 'min_change_diff'},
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
        # nine regions: EAB v1.8.12 took the cost's (`upgrade_first_cost`) out — a cost in red no longer closes the drawer
        self.assertEqual(set(current['color_regions']), {'bag_full_badge', 'stamina_working', 'fever_ready_flame', 'fever_active_border',
                                                       'upgrade_available_arrow', 'upgrade_new_badge', 'upgrade_first_card',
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
                    # the drawer's cost is not read for its colour (EAB v1.8.12 took that reading out)
                    self.assertNotIn('first_upgrade_red_cost', obs.details)
                    self.assertEqual(obs.confirm_button_pos, (148, 628))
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

    def test_a_cost_in_red_alone_does_not_change_the_card(self):
        """EAB v1.8.12: the cost's colour is not read — a tap that cannot be paid for is known by the card not
        changing, never by a colour that may be something else."""
        drawer = self.frames['upgradelist'].copy()
        drawer[620:638, 130:195] = (30, 30, 220)
        obs = self.see.classify(drawer)
        self.assertEqual(obs.screen_state, ScreenState.UPGRADE_OPEN)
        self.assertEqual(obs.confirm_button_pos, (148, 628))
        self.assertNotIn('first_upgrade_red_cost', obs.details)
        before = self.see.first_upgrade_card(self.frames['upgradelist'])
        self.assertFalse(self.see.card_changed(before, self.see.first_upgrade_card(drawer)))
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
from eabmobile.event.runner import SLICE_SECONDS, UNKNOWN_AFTER_SEEN, EventRunner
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


def drawer(card):
    """The upgrade drawer. A cost in red is not looked for (EAB v1.8.12 took that reading out): a tap that cannot be
    paid for simply leaves the card as it was."""
    return on(S.UPGRADE_OPEN, confirm_button_pos=FIRST, details={'card': card})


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
        assert self.captures < 200_000, 'the run makes no progress: looked at the screen 200,000 times'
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
    def one_visit(self, effect=True, visits=30):
        """A game that shows the arrow, a drawer whose first card changes when tapped (`effect`), and closes to a
        main screen without the arrow."""
        game = Game(main(arrow=True))
        cards = [0]

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                if effect:
                    cards[0] += 1
                game.screen = drawer(cards[0])
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        return game, dict(event_config(), max_upgrades_per_visit=visits)

    def taps_of(self, game, point):
        return [t for x, y, t in game.taps if (x, y) == point]

    def test_upgrades_are_made_from_the_left_as_long_as_they_take_until_the_visit_s_limit(self):
        # each one counts a second after its change was first seen (EAB v1.8.12: the change must last); the next is
        # tapped the moment the one before counted, and with the visit's limit reached the drawer closes at once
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

    def test_a_change_that_does_not_last_a_second_is_not_an_upgrade(self):
        # the card changes the moment it is tapped and is itself again soon after: an animation, not an upgrade
        # (EAB v1.8.12 counted a change seen once). Not counted; the drawer is closed at EAB's deadline, saying so.
        game, config = self.one_visit(visits=30)
        tapped_at = []

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                tapped_at.append(game.clock.now())
                game.screen = lambda: drawer(1 if game.clock.now() - tapped_at[-1] < 0.6 else 0)
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        with self.assertLogs('eabmobile.event', level='INFO') as logs:
            runner, _ = self.play(game, config=config, stop_at=12)
        self.assertEqual(game.taps, [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (UPGRADE_CLOSE[0], UPGRADE_CLOSE[1], 4.5)])
        self.assertEqual(runner.status.stats.upgrades_completed, 0)
        self.assertTrue(any('변화가 유지되지 않아' in line for line in logs.output), logs.output)

    def test_a_change_first_seen_at_the_deadline_still_gets_its_full_second(self):
        # the card changes just before the look that would close the drawer (the deadline): the whole second is
        # given from there (EAB: "a change first seen near the deadline still needs a full second to settle")
        game, config = self.one_visit(visits=1)
        tapped_at = []

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                tapped_at.append(game.clock.now())
                game.screen = lambda: drawer(1 if game.clock.now() - tapped_at[-1] >= 3.8 else 0)
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        runner, _ = self.play(game, config=config, stop_at=12)
        # looks fall at 1.0, 1.4, …, 4.2, then at the deadline 4.5 (3.8 s after the tap was 4.3): first seen there,
        # counted at 5.5
        self.assertEqual(game.taps, [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (UPGRADE_CLOSE[0], UPGRADE_CLOSE[1], 5.5)])
        self.assertEqual(runner.status.stats.upgrades_completed, 1)

    def test_an_unknown_screen_while_the_change_is_confirmed_undoes_the_confirmation(self):
        # the card had changed, then a screen that cannot be named came over, and the card is itself again: nothing
        # is counted on the strength of that one change (EAB v1.8.12)
        game, config = self.one_visit(visits=30)

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                since = game.captures

                def later():
                    looks = game.captures - since
                    return drawer(1) if looks == 1 else UNKNOWN if looks == 2 else drawer(0)
                game.screen = later
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        runner, _ = self.play(game, config=config, stop_at=12)
        self.assertEqual(game.taps, [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (UPGRADE_CLOSE[0], UPGRADE_CLOSE[1], 4.5)])
        self.assertEqual(runner.status.stats.upgrades_completed, 0)

    def test_after_a_screen_that_cannot_be_named_the_change_is_given_a_new_second(self):
        # changed, then what cannot be named, then changed again: the second runs from that second seeing (EAB
        # v1.8.12) — the one change seen before what came over is not half a confirmation
        game, config = self.one_visit(visits=1)

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                since = game.captures

                def later():
                    return UNKNOWN if game.captures - since == 2 else drawer(1)
                game.screen = later
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        runner, _ = self.play(game, config=config, stop_at=12)
        # looks: changed at 1.0, unknown at 2.0, changed at 2.4 — the second starts there —, counted at 3.4
        self.assertEqual(game.taps, [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (UPGRADE_CLOSE[0], UPGRADE_CLOSE[1], 3.4)])
        self.assertEqual(runner.status.stats.upgrades_completed, 1)

    def test_a_drawer_that_gives_way_to_the_main_screen_after_an_upgrade_still_completes_the_cycle(self):
        # the second tap closed the drawer by itself (no close of ours): the visit still counts as a cycle, so the
        # challenge a failure had put off is opened again (EAB)
        ready_arrow = main(challenge=True, arrow=True)
        game = Game(on(S.CHALLENGE_FAILED, confirm_button_pos=RESULT_FAIL), stop_at=12)
        taps = []

        def tapped(x, y):
            if (x, y) == RESULT_FAIL:
                game.screen = ready_arrow
            elif (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                taps.append(FIRST)
                game.screen = main(challenge=True) if len(taps) == 2 else drawer(1)
            elif (x, y) == CHALLENGE:
                game.screen = on(S.CHALLENGE_OPEN, confirm_button_pos=CLOSE, details={'popup_challenge_ready': False})
        game.on_tap = tapped
        runner, _ = self.play(game, config=dict(event_config(), max_upgrades_per_visit=2))
        self.assertEqual(self.points(game)[:5], [RESULT_FAIL, UPGRADE, FIRST, FIRST, CHALLENGE])
        self.assertEqual((runner.status.stats.challenges_failed, runner.status.stats.challenges_started, runner.status.stats.upgrades_completed), (1, 0, 1))

    def test_a_popup_on_the_look_at_the_deadline_is_handed_over_and_the_drawer_is_not_closed(self):
        # at the deadline the drawer's close is pressed only while the drawer is what is on show (EAB v1.8.12):
        # a popup that came over it is the loop's, and nothing is pressed where the drawer's close would be
        game, config = self.one_visit(visits=30)
        tapped_at = []

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                tapped_at.append(game.clock.now())
                game.screen = lambda: on(S.REWARD_POPUP, confirm_button_pos=CLOSE) if game.clock.now() - tapped_at[-1] >= 3.9 else drawer(0)
            elif (x, y) == CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        runner, _ = self.play(game, config=config, stop_at=8)
        self.assertEqual(game.taps[:3], [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (CLOSE[0], CLOSE[1], 4.5)])
        self.assertEqual(self.taps_of(game, UPGRADE_CLOSE), [])
        self.assertEqual(runner.status.stats.upgrades_completed, 0)

    def test_a_screen_that_cannot_be_named_on_the_look_at_the_deadline_is_the_loop_s(self):
        # the same for what cannot be named: handed to the loop, which waits for it; the drawer's close is not
        # pressed over it (before EAB v1.8.12 it was)
        game, config = self.one_visit(visits=30)
        tapped_at = []

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                tapped_at.append(game.clock.now())
                game.screen = lambda: UNKNOWN if game.clock.now() - tapped_at[-1] >= 3.9 else drawer(0)
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        runner, _ = self.play(game, config=config, stop_at=8)
        self.assertEqual(game.taps, [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5)])
        self.assertGreaterEqual(runner.status.stats.unknown, 1)
        self.assertEqual(runner.status.stats.upgrades_completed, 0)

    def test_a_popup_over_the_drawer_while_the_change_is_confirmed_is_handed_over_and_not_counted(self):
        # the popup ends the visit's upgrades at once and is the loop's to deal with; the drawer is not closed (EAB)
        game = Game(main(arrow=True), stop_at=6)

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == FIRST:
                game.screen = on(S.REWARD_POPUP, confirm_button_pos=CLOSE)
            elif (x, y) == CLOSE:
                game.screen = MAIN
        game.on_tap = tapped
        runner, _ = self.play(game)
        self.assertEqual(game.taps[:3], [(UPGRADE[0], UPGRADE[1], 0.0), (FIRST[0], FIRST[1], 0.5), (CLOSE[0], CLOSE[1], 1.0)])
        self.assertEqual(runner.status.stats.upgrades_completed, 0)
        self.assertEqual(self.taps_of(game, UPGRADE_CLOSE), [])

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

    def test_after_a_drawer_where_nothing_could_be_paid_for_was_closed_it_opens_again_after_three_sells(self):
        # nothing can be paid for: the tap leaves the card as it was, and the drawer is closed at EAB's deadline
        arrow = main(arrow=True)
        game = Game(arrow)

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) in (UPGRADE_CLOSE, SELL_ALL):
                game.screen = arrow
            elif (x, y) == BAG:
                game.screen = STORAGE
        game.on_tap = tapped
        runner, _ = self.play(game, settings=EventSettings(bag_check_minutes=0.05), stop_at=19)   # a check every 3 s
        opened = self.times(game, UPGRADE)
        self.assertEqual(len(opened), 2)
        self.assertAlmostEqual(opened[0], 0.0)
        # the drawer stayed open to 4.5 (the deadline); bag checks fell at 5.0, 10.0 and 15.0, the third sale was made
        # at 15.5, and the drawer comes before the missions of that sale (EAB's order)
        self.assertAlmostEqual(opened[1], 16.0, delta=0.2)
        self.assertEqual((runner.status.stats.upgrades_completed, runner.status.stats.bag_clears), (0, 3))

    def test_the_n_badge_opens_the_drawer_before_a_full_bag_is_emptied(self):
        game = Game(on(S.BAG_FULL, upgrade_new_badge=True, upgrade_button_pos=UPGRADE), stop_at=8)

        def tapped(x, y):
            if (x, y) == UPGRADE:
                game.screen = drawer(0)
            elif (x, y) == UPGRADE_CLOSE:
                game.screen = on(S.BAG_FULL)
        game.on_tap = tapped
        self.play(game)
        self.assertEqual(self.points(game)[:4], [UPGRADE, FIRST, UPGRADE_CLOSE, BAG])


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

    def test_a_screen_that_cannot_be_named_for_longer_than_eabs_limit_does_not_end_a_run_that_has_seen_the_minigame(self):
        # a reconnecting notice that stays a minute: EAB would have ended the run at the sixth look
        game = Game(lambda: UNKNOWN if 2 <= game.captures <= 31 else MAIN, stop_at=400)
        runner, _ = self.play(game, settings=EventSettings(bag_check_minutes=100))
        self.assertEqual((runner.status.state, runner.status.reason), (RunState.CANCELLED, Reason.USER_STOP))
        self.assertEqual((runner.status.stats.unknown, game.taps), (30, []))
        self.assertAlmostEqual(game.clock.now(), 400, delta=0.11)

    def test_nothing_is_pressed_while_the_screen_cannot_be_named_however_long_it_lasts(self):
        game = Game(lambda: UNKNOWN if game.captures >= 2 else MAIN, stop_at=400)
        runner, _ = self.play(game, settings=EventSettings(bag_check_minutes=1))
        self.assertEqual(game.taps, [])   # the bag check fell due at 60 seconds, on a screen that is not one to press on
        self.assertEqual((runner.status.state, runner.status.reason), (RunState.FAILED, Reason.ERR_UNKNOWN_SCREEN))
        self.assertIn('아르티나 키우기', runner.status.detail)

    def test_a_run_that_has_seen_the_minigame_ends_after_three_minutes_of_screens_it_cannot_name(self):
        game = Game(lambda: UNKNOWN if game.captures >= 2 else MAIN)
        runner, _ = self.play(game, settings=EventSettings(bag_check_minutes=100))
        self.assertEqual((runner.status.state, runner.status.reason), (RunState.FAILED, Reason.ERR_UNKNOWN_SCREEN))
        self.assertEqual((game.captures, game.taps), (UNKNOWN_AFTER_SEEN + 2, []))
        self.assertAlmostEqual(game.clock.now(), 2 * (UNKNOWN_AFTER_SEEN + 1), delta=0.5)   # looked at every two seconds

    def test_the_wait_for_the_screen_to_come_back_is_kept_across_a_slice(self):
        # the minigame is seen for 200 seconds, then a minute and a half of what is not named; the slice ends inside it
        game = Game(lambda: UNKNOWN if 101 <= game.captures <= 190 else MAIN, stop_at=500)
        runner, calls = self.play(game, settings=EventSettings(bag_check_minutes=100))
        self.assertEqual((runner.status.reason, game.taps), (Reason.USER_STOP, []))
        self.assertEqual(calls, 2)   # handed back at 240 and 480 seconds, and the count of looks was kept across both
        self.assertEqual(runner.status.stats.unknown, 90)
        self.assertAlmostEqual(game.clock.now(), 500, delta=0.11)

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
    """EAB's drawer after an upgrade took: its first card another one (brighter here). The cost's colour is not
    read (EAB v1.8.12): what tells the upgrade is the card having changed and staying so."""
    drawer = event_screens()['upgradelist'].copy()
    card = region('upgrade_first_card')
    drawer[card] = np.clip(drawer[card].astype(np.int16) + 40, 0, 255).astype(np.uint8)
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
        # `unknown`: what is none of the minigame's screens (the engine's own noisy backdrop)
        self.screens = {**event_screens(), 'quiet': quiet_screen(), 'upgraded': upgraded_drawer(), 'unknown': background()}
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
        # the cost's colour is not read any more (EAB v1.8.12): the change of the card is what tells the upgrade
        self.assertNotIn('first_upgrade_red_cost', reader.classify(world.screens['upgraded']).details)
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

    def test_an_upgrade_that_took_is_counted_and_the_drawer_is_closed_when_the_next_tap_has_no_effect(self):
        """The first tap changes the card and it stays so: counted a second after the change was first seen (EAB
        v1.8.12). The next tap leaves the card as it is: the drawer is closed at EAB's deadline."""
        self.world('upgradeenable', home='upgradeenable', upgrade_takes=True)
        job = self.run_until(lambda: self.engine.device.captures >= 40)
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER[:2] + [FIRST, UPGRADE_CLOSE])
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

    def test_a_screen_it_cannot_name_is_waited_for_once_the_minigame_was_seen(self):
        """v0.3.11 (user: "절대 멈추지 않게 작업하고"). The main screen, then forty looks at what is none of the minigame's
        screens (a reconnecting notice that stays: EAB's bot ends the run at the sixth), then the main screen again:
        nothing is pressed meanwhile, and the run goes on where the screen is."""
        self.world('quiet', later={'quiet': (2, 'unknown'), 'unknown': (39, 'maxbag')})   # forty looks at what is not named
        job = self.run_until(lambda: self.engine.device.clicks().count(SELL_ALL) >= 1)
        self.stop(job)
        self.assertEqual(self.engine.device.clicks(), THE_DRAWER + [BAG, SELL_ALL])
        self.assertEqual(self.finish()['stats']['unknown'], 40)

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

<!-- file: resource-project/agent/eabmobile/e7gear/__init__.py -->
```python
"""e7gear's "보유 장비 일괄 판별" in this app: the site's judgment engine (vendor/, its code untouched) and the runner that
feeds it the way the site does (runner.py). Nothing here touches the game."""
```

<!-- file: resource-project/agent/eabmobile/e7gear/runner.py -->
```python
"""e7gear's "보유 장비 일괄 판별" as this app runs it. The site feeds its engine each gear through a function of its
own script and sorts what comes back into three tabs with two more; those are written again here, read from the
site's script (index-DUg1bVa-.js of its 2026-12-13 deploy: `ri`, `Pr`, `$r`, `Qr`, `gi`), so that a gear gets here
what it gets there. The engine itself sits untouched under vendor/ and is asked through its JSON door, the way
the site's worker asks it.

A judgment is one request (the app's `request.json`), judged slice by slice: a call of the action judges for at
most SLICE_SECONDS, notes how far it got (`progress.json`; one line a gear in `results.jsonl`) and returns, and
the host calls again. A judgment cut off — a stop, the agent dying — goes on from where it stopped while the
box, the grade and the day are the same; a box judged today is not judged again (the same inputs give the same
answers for a day)."""
import itertools
import json
import logging
import math
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..errors import EabError, Reason, StopRequested
from ..machine import GearJudgeStats, RunState, RunStatus
from ..report import failure

logger = logging.getLogger('eabmobile')

GRADES = ('warlord', 'emperor', 'legend')
GRADE_LABELS = {'warlord': '워로드', 'emperor': '엠페러', 'legend': '레전드'}
# The site's names (its `Un`, `Wn`, `Kn`, `br`): a gear, a set, a stat and a rank by what a Fribbels file calls them.
SLOT = {'Weapon': '무기', 'Helmet': '투구', 'Armor': '갑옷', 'Necklace': '목걸이', 'Ring': '반지', 'Boots': '신발'}
SET = {'HealthSet': '체력', 'DefenseSet': '방어', 'AttackSet': '공격', 'SpeedSet': '속도', 'CriticalSet': '치명', 'HitSet': '적중',
       'DestructionSet': '파멸', 'LifestealSet': '흡혈', 'CounterSet': '반격', 'ResistSet': '저항', 'UnitySet': '협공',
       'RageSet': '분노', 'ImmunitySet': '면역', 'PenetrationSet': '관통', 'RevengeSet': '복수', 'InjurySet': '상처',
       'ProtectionSet': '수호', 'TorrentSet': '격류', 'ReversalSet': '역습', 'RiposteSet': '응수', 'WarfareSet': '개전',
       'PursuitSet': '추격', 'WeakeningSet': '약화', 'FervorSet': '혼신'}
STAT = {'Attack': '공격력', 'AttackPercent': '공격력%', 'Health': '생명력', 'HealthPercent': '생명력%', 'Defense': '방어력',
        'DefensePercent': '방어력%', 'Speed': '속도', 'CriticalHitChancePercent': '치명확률%',
        'CriticalHitDamagePercent': '치명피해%', 'EffectivenessPercent': '효과적중%', 'EffectResistancePercent': '효과저항%'}
RANK = {'Normal': '일반', 'Good': '고급', 'Rare': '희귀', 'Heroic': '영웅', 'Epic': '전설'}

# One call of a custom action may last ten minutes at most (MaaRunner). A slice keeps well inside it.
SLICE_SECONDS = 200.0
CHUNK = 4                   # the site asks for four gears at a time
MOST_ITEMS = 20_000         # the app sends at most this many; the site's own limit is a hundred thousand
LEAST_LEVEL = 85            # the site judges gear of level 85 or more only
OUT_OF_MEMORY = '메모리가 부족해 판별을 시작하지 못했습니다. 다른 앱을 끄고 다시 시도하세요.'
TAB_LABELS = {'keep': '보관할 장비', 'below_score': '점수 미달 장비', 'dispose': '처분할 장비'}

# The site's common floor for gear at +0 (`Yr`, `Xr`, `Kr`, `qr`, `Jr`).
FLOOR_REQUIRED_USEFUL = {'전설': 3, '영웅': 3}
FLOOR_LEAST_ROLL_SUM = 2.5
ROLL_UNITS = {'공격력%': 6, '생명력%': 6, '방어력%': 6, '효과적중%': 6, '효과저항%': 6, '치명확률%': 4, '치명피해%': 5.5, '속도': 3}
ROLE_GROUPS = (('딜러', ('공격력%', '치명확률%', '치명피해%', '속도', '생명력%')),
               ('서포터·탱커', ('생명력%', '효과적중%', '효과저항%', '속도', '방어력%')))
SET_EXCLUSIONS = {'치명': ('효과적중%',), '적중': ('치명확률%', '치명피해%')}


class RequestError(ValueError):
    """요청이 이 앱이 쓰는 꼴이 아니다."""


def _number(value):
    """JavaScript's Number() of what a file may hold; None where that is NaN."""
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, str):
        try:
            return float(value.strip() or 'nan')
        except ValueError:
            return None
    if value is None:
        return 0.0
    return None


def _truthy(value):
    """JavaScript's truth of a JSON value: a word, a list or an object is true; 0, '' and null are not."""
    if value is None or value is False:
        return False
    if value is True:
        return True
    if isinstance(value, (int, float)):
        return value != 0 and not (isinstance(value, float) and math.isnan(value))
    if isinstance(value, str):
        return value != ''
    return True


def _named(value):
    """The site's `Sr`: not null and not only blanks."""
    return value is not None and str(value).strip() != ''


def _owner_id(item):
    """The site's `Dr`: the first owner field that says anything, else an in-game id that is not 0."""
    for key in ('equippedById', 'ownerId', 'equippedBy'):
        if _named(item.get(key)):
            return item[key]
    in_game = item.get('ingameEquippedId')
    if _named(in_game) and re.fullmatch(r'undefined|null|none|0', str(in_game).strip(), re.I) is None:
        return in_game
    return None


def _gear_score(value):
    """The site's `ti`: a finite number above zero, or None."""
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0:
        return value
    return None


def to_engine_item(item):
    """The site's `ri(e, false)`: what it sends the engine for a gear of a file. A key the site has no name for is
    not sent at all — `undefined` does not survive JSON — and `modification_state` is sent only when the file has
    it: the engine reads a missing key and a null differently (11 of the 600 gears of the reference box changed
    sides when a null was sent)."""
    main = item.get('main') if isinstance(item.get('main'), dict) else {}
    level = item.get('level')
    number = _number(level)
    substats = []
    for sub in item.get('substats') or []:
        sub = sub if isinstance(sub, dict) else {}
        sent = {}
        if sub.get('type') in STAT:
            sent['stat'] = STAT[sub['type']]
        if 'value' in sub:
            sent['value'] = sub['value']
        if isinstance(sub.get('modified'), bool):
            sent['modified'] = sub['modified']
        substats.append(sent)
    sent = {'set': SET.get(item.get('set')) or '', 'growth_level': level if number is not None and number > 0 else None,
            'gear_score': _gear_score(item.get('gear_score')), 'substats': substats}
    for key, name in (('slot', SLOT.get(item.get('gear'))), ('grade', RANK.get(item.get('rank'))),
                      ('mainstat', STAT.get(main.get('type')))):
        if name is not None:
            sent[key] = name
    for key, value in (('enhancement', item.get('enhance')), ('mainstat_value', main.get('value')),
                       ('modification_state', item.get('modification_state'))):
        if (key == 'modification_state' and key in item) or value is not None:
            sent[key] = value
    return sent


def select(items):
    """The gears the site judges: those of level 85 or more (`e.level >= 85`, a missing level being no level)."""
    chosen = []
    for item in items:
        level = _number(item.get('level')) if item.get('level') is not None else None
        if level is not None and level >= LEAST_LEVEL:
            chosen.append(item)
    return chosen


def is_locked(item):
    """The site's `!!(e.locked || e.lock)`."""
    return _truthy(item.get('locked')) or _truthy(item.get('lock'))


def is_equipped(item):
    """The site's `Pr(e).equipped`: worn when the file names an owner — an id or a name with a letter in it, a word
    that only says the owner is unknown included."""
    return item.get('ownerUnresolved') is True or bool(_named(item.get('equippedByName')) or _named(_owner_id(item)))


def useful_counts(item):
    """The site's `Qr`: of the two lists of useful substats, the one with more of them (then the greater roll sum,
    then the greater name) — `[count, roll sum, name]`, or None when neither was met (the site's null)."""
    best = None
    excluded = SET_EXCLUSIONS.get(item.get('set')) or ()
    substats = item.get('substats') if isinstance(item.get('substats'), list) else []
    for name, stats in ROLE_GROUPS:
        useful = [sub for sub in substats
                  if isinstance(sub, dict) and sub.get('stat') in stats and sub['stat'] not in excluded
                  and isinstance(sub.get('value'), (int, float)) and not isinstance(sub.get('value'), bool)
                  and math.isfinite(sub['value']) and sub['value'] > 0]
        total = 0.0   # added one to the next, as the site does
        for sub in useful:
            total += sub['value'] / ROLL_UNITS[sub['stat']]
        count = [len(useful), math.floor(total * 100 + 0.5) / 100, name]   # Math.round(x * 100) / 100
        if best is None or count[0] > best[0] or (count[0] == best[0] and (count[1] > best[1] or (count[1] == best[1] and count[2] > best[2]))):
            best = count
    return best


def common_floor(item, result=None):
    """The site's `$r`: why a piece of gear at +0 fails the common floor for useful options (None when it does not
    fall under it at all or stands on it). Only legendary and heroic gear at +0, none the engine recommended
    outright, no speed boot, none with a speed substat."""
    substats = item.get('substats') if isinstance(item.get('substats'), list) else []
    if (item.get('enhancement') != 0 or item.get('grade') not in FLOOR_REQUIRED_USEFUL
            or (result or {}).get('classification') == 'recommend'
            or (item.get('slot') == '신발' and item.get('mainstat') == '속도')
            or any(isinstance(sub, dict) and sub.get('stat') == '속도' for sub in substats)):
        return None
    count, roll_sum, name = useful_counts(item)
    needed = FLOOR_REQUIRED_USEFUL[item['grade']]
    if count < needed:
        return f'공통 유효옵 기준 미달: {name} 기준 유효 부옵 {count}개 (필요 {needed}개)'
    if roll_sum < FLOOR_LEAST_ROLL_SUM:
        return f'공통 유효옵 기준 미달: {name} 기준 유효 부옵 롤 합 {roll_sum} (필요 {FLOOR_LEAST_ROLL_SUM})'
    return None


def settle(item, result):
    """The site's `gi(e, t, true)`: under which of its three tabs a gear goes with what the engine answered. The
    engine's own five kinds come out of here as three: what it did not put up for disposal is kept, unless the
    common floor puts it up; what it put up for disposal is kept when the file says the gear is locked or worn."""
    if not result:
        return None
    if result.get('category') == 'below_score':
        return result
    locked, worn = is_locked(item), is_equipped(item)
    if result.get('category') != 'dispose':
        short = common_floor(to_engine_item(item), result) if not locked and not worn else None
        if short:
            return dict(result, category='dispose', action='처분 후보', tone='stop',
                        reason=f'{short}. 영웅별 판정: {result.get("action") or "보관"}')
        return dict(result, category='keep')
    if not locked and not worn:
        return result
    said = ' · '.join(word for word, on in (('잠금', locked), ('착용 중', worn)) if on)
    return dict(result, category='keep', action='보관', tone='keep', reason=f'파일에 {said} 상태가 기록되어 있습니다.')


def read_request(text):
    """The app's request: `{"version": 1, "grade", "fingerprint", "items": [...]}`, the gears as this app writes a
    Fribbels file, and `fresh` (true) when the app asks for the box to be judged again rather than given back what was
    judged today (its engine may have changed with an update). [RequestError] when it is anything else."""
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise RequestError('판별 요청이 JSON이 아닙니다.') from exc
    if not isinstance(document, dict) or document.get('version') != 1 or isinstance(document.get('version'), bool):
        raise RequestError('판별 요청의 version이 1이 아닙니다.')
    grade = document.get('grade')
    if grade not in GRADES:
        raise RequestError('판별 요청의 grade가 워로드·엠페러·레전드 중 하나가 아닙니다.')
    fingerprint = document.get('fingerprint')
    if not isinstance(fingerprint, str) or not fingerprint.strip():
        raise RequestError('판별 요청에 fingerprint가 없습니다.')
    items = document.get('items')
    if not isinstance(items, list) or not 1 <= len(items) <= MOST_ITEMS or any(not isinstance(item, dict) for item in items):
        raise RequestError(f'판별 요청의 items는 장비 1~{MOST_ITEMS}개의 목록이어야 합니다.')
    fresh = False if document.get('fresh') is None else document.get('fresh')
    if not isinstance(fresh, bool):
        raise RequestError('판별 요청의 fresh는 참이나 거짓이어야 합니다.')
    return {'version': 1, 'grade': grade, 'fingerprint': fingerprint, 'items': items, 'fresh': fresh}


def today():
    """The day the engine judges by: Korea's (its `judge_date`)."""
    return datetime.now(timezone(timedelta(hours=9))).date().isoformat()


VENDOR = Path(__file__).parent / 'vendor'
_ENGINE = None


class Engine:
    """The vendored e7gear engine, loaded the first time it is asked for it (its catalog is 19.5 MB of JSON)."""

    def __init__(self, folder=None):
        self._folder = Path(folder) if folder else VENDOR
        self._api, self._profiles = None, None

    def _load(self):
        if self._api is None:
            # The engine imports its own modules as `app.…`: its folder has to be on the path as it is on the site's.
            if str(self._folder) not in sys.path:
                sys.path.append(str(self._folder))
            import web_api
            self._api = web_api

    def dispatch_json(self, path, body_json):
        """The engine's own JSON door, as the site's worker calls it: a request as JSON text in, the answer as JSON
        text out. The batch judgment takes `/api/hero-specs` and `/api/evaluate-inventory`."""
        self._load()
        return self._api.dispatch_json(path, body_json)

    def answer(self, path, body):
        """The same with Python values on both sides."""
        return json.loads(self.dispatch_json(path, json.dumps(body, ensure_ascii=False)))

    def profiles(self):
        """The hero builds the site judges by (`/api/hero-specs` with nothing saved: its packaged ones)."""
        if self._profiles is None:
            self._profiles = self.answer('/api/hero-specs', {})['profiles']
        return self._profiles

    def judge(self, items, settings):
        """`/api/evaluate-inventory` without a hero: one answer a gear, None for one it does not answer."""
        return self.answer('/api/evaluate-inventory', {'items': items, 'hero': None, 'recheck': False, 'settings': settings})['results']


def default_engine():
    """One engine for the process: loaded once, it stays loaded between a run's slices and between runs."""
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = Engine()
    return _ENGINE


def _id_text(value):
    """The site's `String(e.id)`."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _write_whole(path, text):
    """Written beside the file and moved over it in one step: the app may read at any moment."""
    temporary = path.with_name(path.name + '.tmp')
    with temporary.open('w', encoding='utf-8') as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def _read_json(path):
    try:
        document = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


_RUNS = itertools.count(1)


def run_stamp():
    """What tells the progress of one judgment from that of an earlier one: when it began, in UTC, and a number."""
    return f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')}Z#{next(_RUNS)}"


class JudgeRunner:
    """One judgment of one request, advanced slice by slice (the shape the other scripts' runners have: `terminal`,
    `advance()`, `status`, and a `stopping` the action rebinds on every call). Every progress it writes carries `run`,
    the judgment's own: the app shows what was written last, and so must be able to tell what this judgment wrote
    from what stood there before it began."""

    def __init__(self, request, folder, engine=None, clock=time.monotonic, run=None):
        self.grade, self.fingerprint, self.fresh = request['grade'], request['fingerprint'], request.get('fresh', False)
        self.items = select(request['items'])
        self.folder, self._engine, self._clock = Path(folder), engine or default_engine(), clock
        self.run = run or run_stamp()
        self.status = RunStatus(session=f'gearjudge-{self.fingerprint[:12]}', kind='gearjudge',
                                stats=GearJudgeStats(total=len(self.items)))
        self._done, self._settings, self._day = 0, None, today()
        self.stopping = lambda: False

    @property
    def terminal(self) -> bool:
        return self.status.terminal

    def advance(self) -> bool:
        """Judge for one slice. True when the host should call again."""
        if self.terminal:
            return False
        try:
            self._slice()
        except StopRequested:
            self.status.finish(Reason.USER_STOP)
            logger.info('사용자 중지')
        except EabError as exc:
            self.status.detail = (exc.detail or exc.reason.value)[:300]
            self.status.finish(exc.reason)
            logger.error('%s', exc)
        except MemoryError:
            self._fail(OUT_OF_MEMORY)
        except Exception as exc:  # noqa: BLE001 - anything unexpected must still end the judgment
            self._fail(str(exc) or repr(exc))
            failure('장비 판별 실패', exc)   # one line: the host hides an agent's output after 15 lines in 2 seconds
        if self.terminal:
            self._note_progress()
            logger.info('종료: %s', self.status.summary())
        return not self.terminal

    def _fail(self, detail: str) -> None:
        self.status.detail = detail[:300]
        self.status.finish(Reason.ERR_AGENT)

    def _slice(self) -> None:
        if self._settings is None:
            self._open()
            if self.status.terminal:
                return
        deadline = self._clock() + SLICE_SECONDS
        while self._done < len(self.items):
            if self.stopping():
                raise StopRequested()
            chunk = self.items[self._done:self._done + CHUNK]
            self._take(chunk, self._engine.judge([to_engine_item(item) for item in chunk], self._settings))
            self._note_progress()
            if self._done < len(self.items) and self._clock() >= deadline:
                logger.info('판별 중… %d/%d', self._done, len(self.items))
                return
        self.status.finish(Reason.TARGET_REACHED)

    def _open(self) -> None:
        """What an earlier call or run left: a box judged today is given back as it was (unless the app asked to judge
        again), one cut off is gone on with, anything else is judged from the first gear."""
        progress, total = _read_json(self.folder / 'progress.json'), len(self.items)
        same = (progress is not None and progress.get('version') == 1 and progress.get('fingerprint') == self.fingerprint
                and progress.get('grade') == self.grade and progress.get('judged_on') == self._day and progress.get('total') == total
                and type(progress.get('done')) is int and 0 <= progress['done'] <= total)
        lines = self._lines() if same else []
        if same and not self.fresh and progress['status'] == 'done' and progress['done'] == total and len(lines) >= total:
            self._count(lines[:total])
            self._done = total
            self.status.finish(Reason.TARGET_REACHED)
            logger.info('오늘 이미 판별한 보관함입니다(장비 %d개, %s): 그 결과를 그대로 드립니다.', total, GRADE_LABELS[self.grade])
            return
        if same and 0 < progress['done'] < total and len(lines) >= progress['done']:
            self._done, kept = progress['done'], self._keep_lines(progress['done'])
            self._count(kept)
            logger.info('장비 판별을 이어 갑니다: %d/%d(%s)', self._done, total, GRADE_LABELS[self.grade])
        else:
            self._done = 0
            self._keep_lines(0)
            logger.info('장비 판별: 85레벨 이상 장비 %d개, 목표 실레나 등급 %s', total, GRADE_LABELS[self.grade])
        # Where this judgment stands is written before the engine is loaded (a second or three): what stood in the
        # file until then is the last judgment's, and the app shows it as this one's.
        self.status.state = RunState.RUNNING
        self._note_progress()
        # The site sends no saved settings on top of these two: the engine fills its own defaults in.
        self._settings = {'rta_target_grade': self.grade,
                          'hero_specs': json.loads(json.dumps(self._engine.profiles(), ensure_ascii=False))}

    def _take(self, chunk, results) -> None:
        """One answer a gear, a line each, in the order asked (the site refuses a short answer the same way)."""
        if not isinstance(results, list) or len(results) != len(chunk):
            raise EabError(Reason.ERR_AGENT, '일부 장비의 판별 결과를 받지 못했습니다.')
        with (self.folder / 'results.jsonl').open('a', encoding='utf-8') as handle:
            for item, result in zip(chunk, results):
                line = {'id': _id_text(item.get('id'))}
                settled = settle(item, result)
                if settled is None:
                    line['skipped'] = True   # the engine did not answer: in none of the tabs, as on the site
                else:
                    line.update(settled)
                    setattr(self.status.stats, settled['category'], getattr(self.status.stats, settled['category']) + 1)
                handle.write(json.dumps(line, ensure_ascii=False) + '\n')
                self._done += 1
            handle.flush()
            os.fsync(handle.fileno())

    def _lines(self) -> list:
        """The result lines whole ones first; a line cut off half way (the agent dying as it wrote) ends them. One cut
        inside a multibyte letter leaves bytes that are not UTF-8: read as the unreadable sign, the line is still only a
        line cut off half way (read strictly it would be an error, and one every later judgment would fail on)."""
        lines = []
        try:
            text = (self.folder / 'results.jsonl').read_text(encoding='utf-8', errors='replace')
        except OSError:
            return lines
        for line in text.split('\n'):
            if not line.strip():
                continue
            try:
                lines.append(json.loads(line))
            except ValueError:
                break
        return lines

    def _keep_lines(self, count: int) -> list:
        """The result file cut down to its first `count` lines; those lines."""
        kept = self._lines()[:count]
        _write_whole(self.folder / 'results.jsonl', ''.join(json.dumps(line, ensure_ascii=False) + '\n' for line in kept))
        return kept

    def _count(self, lines) -> None:
        for name in ('keep', 'below_score', 'dispose'):
            setattr(self.status.stats, name, sum(1 for line in lines if line.get('category') == name))

    def _note_progress(self) -> None:
        state = {RunState.RUNNING: 'running', RunState.COMPLETED: 'done', RunState.CANCELLED: 'cancelled', RunState.FAILED: 'failed'}
        progress = {'version': 1, 'fingerprint': self.fingerprint, 'grade': self.grade, 'judged_on': self._day,
                    'total': len(self.items), 'done': self._done,
                    'status': state.get(self.status.state, 'failed'),
                    'counts': {name: getattr(self.status.stats, name) for name in ('keep', 'below_score', 'dispose')},
                    'run': self.run}
        if self.status.state is RunState.FAILED:
            progress['message'] = self.status.detail
        _write_whole(self.folder / 'progress.json', json.dumps(progress, ensure_ascii=False))
```

<!-- file: resource-project/resource/pipeline/gearjudge.json -->
```json
{
  "GearJudgeSlice": {
    "recognition": "DirectHit",
    "action": "Custom",
    "custom_action": "GearJudgeSlice",
    "pre_delay": 0,
    "post_delay": 0,
    "rate_limit": 0,
    "timeout": -1,
    "next": ["GearJudgeSlice"]
  }
}
```

<!-- file: tools/vendor_e7gear.py -->
```python
"""Take e7gear's judgment engine (https://e7gear.github.io/, the repository E7gear/e7gear.github.io) into this app.

Usage: python3 tools/vendor_e7gear.py <engine-bundle.json> [--commit COMMIT] [--deployed-at TEXT]
                                      [--golden CORPUS.json FIXTURE.json [--python PYTHON]]

The site has no build tree: its `engine-bundle.json` is `{schema_version: 1, files: {path: text}}`, and in it the
engine's Python (27 files: 26 under app/ and web_api.py) and its data (11 JSON files) as plain text. This writes them to
resource-project/agent/eabmobile/e7gear/vendor/:
  - the code letter for letter (the engine imports its own modules as `app.…`, so its folder is what goes on the path);
  - the data as it is, except `app/data/meta_targets.json`, which keeps only what the engine reads: 59.9 MB became
    19.5 MB, and with it the engine's memory after loading 445 MB became 183 MB (a desktop Python 3.14). The rules
    are in `slim()` below. They were read off the engine's code and then checked two ways: by tracing which keys the
    engine asks for (1,500 gears over the three grades, 1,200 hero-focus and 180 single-gear requests; not one key it
    asked for is missing from the slimmed file), and by running the original and the slimmed engine side by side on
    400 gears over the three grades and every request shape — the batch judgment, the hero-focus judgment and the
    hero profiles came out byte for byte the same; the single-gear and settings answers differed only in keys of the
    catalog they echo whole (a value, a length or a type differing nowhere), and the app sends neither;
  - `provenance.json`: the repository, the deploy, the bundle's hash, each file's hash and kind (a test reads it);
  - `NOTICE.md`: whose code it is and where the permission to take it comes from.

--golden writes the answers of the ORIGINAL bundle (extracted as it is into a new empty directory, run with
tools/e7gear_answers.py under `python -I`) for the gears of CORPUS.json: the fixture the tests hold the vendored
engine to. The permission to take the engine is the maker's, relayed by this project's owner on 2026-12-13 (the
maker had asked for the port); the repository carries no LICENSE file.
"""
import argparse
import datetime
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'e7gear' / 'vendor'
MAKER = 'Jaeones'
REPOSITORY = 'E7gear/e7gear.github.io'
PERMISSION = ('만든이의 허락이다. 이 프로젝트의 소유자가 2026-12-13에 확인했다(만든이가 포팅을 부탁했다). '
              '저장소에는 LICENSE 파일이 없다.')

# What the engine reads of a stat's row, of an official target, of a histogram, of a display bin and of a tail supplement.
STAT_ROW = ('p25', 'p50', 'p75', 'target', 'target_source', 'rta_rank_verified', 'sample_count', 'reference_range')
OFFICIAL_TARGET = ('source', 'target', 'display_value', 'quantile', 'display_bin', 'displayed_observation_count', 'grade')
HISTOGRAM = ('status', 'counts', 'display_boundaries', 'displayed_observation_count', 'grade', 'scope', 'quantile', 'display_bin')
DISPLAY_BIN = ('index', 'lower_display_bound', 'upper_display_bound', 'tail_handling_unverified')
TAIL = ('status', 'target', 'display_ceiling', 'used_sample_count', 'minimum_samples', 'target_source')
# What `_effective_reference` reads of a grade profile — or of a build that stands in for one.
REFERENCE = ('official_grade', 'status', 'priority_source', 'target_policy', 'sample_count', 'assessment_weights', 'target_values')
# The same, after it has copied a build that has grade profiles of its own: the profile's values replace these four, so
# at the build level they are never read there (where there is no profile, the build is the profile and they stay).
REPLACED_BY_PROFILE = ('official_targets', 'official_distributions', 'tail_supplements', 'target_policy')


class VendorError(ValueError):
    """The bundle is not the site's engine bundle."""


def _pick(record, fields):
    return {key: record[key] for key in fields if key in record}


def _bin(entry, fields):
    out = _pick(entry, fields)
    if isinstance(out.get('display_bin'), dict):
        out['display_bin'] = _pick(out['display_bin'], DISPLAY_BIN)
    return out


def _reference(reference, sample_source):
    out = _pick(reference, REFERENCE)
    if isinstance(reference.get('stats'), dict):
        out['stats'] = {stat: _pick(row, STAT_ROW) for stat, row in reference['stats'].items() if isinstance(row, dict)}
    if isinstance(reference.get('official_targets'), dict):
        out['official_targets'] = {stat: _bin(row, OFFICIAL_TARGET) for stat, row in reference['official_targets'].items()}
    if isinstance(reference.get('official_distributions'), dict):
        out['official_distributions'] = {stat: _bin(row, HISTOGRAM) for stat, row in reference['official_distributions'].items()}
    if isinstance(reference.get('tail_supplements'), dict):
        out['tail_supplements'] = {stat: _pick(row, TAIL) for stat, row in reference['tail_supplements'].items()}
    basis = reference.get('priority_basis')
    if isinstance(basis, dict):
        out['priority_basis'] = {}
        if isinstance(basis.get('role'), dict):
            out['priority_basis']['role'] = _pick(basis['role'], ('source', 'applied_weights', 'minimum_weights'))
        floor = basis.get('prevalence_floor')
        if isinstance(floor, dict) and 'raised' in floor:
            out['priority_basis']['prevalence_floor'] = {'raised': floor['raised']}
    if sample_source and isinstance(reference.get('sample_source'), dict):
        out['sample_source'] = _pick(reference['sample_source'], ('observed_at', 'window_start', 'window_end', 'source_url'))
    return out


def _build(build):
    out = _pick(build, ('set_combination', 'official_grade', 'official', 'warnings'))
    out.update(_reference(build, sample_source=True))
    profiles = build.get('grade_profiles')
    if isinstance(profiles, dict) and profiles:
        for key in REPLACED_BY_PROFILE:
            out.pop(key, None)
        out['grade_profiles'] = {grade: _reference(profile, sample_source=False)
                                 for grade, profile in profiles.items() if isinstance(profile, dict)}
    return out


def _hero(hero):
    out = _pick(hero, ('name', 'code', 'english_name', 'reference_only', 'observed_at', 'base_stats', 'builds'))
    if isinstance(hero.get('usage'), list):
        # official_snapshot reads the three rates of a grade; what the file says of the set data it never asks for.
        out['usage'] = [_pick(entry, ('grade', 'pick_pct', 'win_pct', 'ban_pct')) for entry in hero['usage'] if isinstance(entry, dict)]
    priorities = hero.get('official_priorities')
    if isinstance(priorities, dict):
        # apply_priority_cap reads one number of each stat; the histograms and weights beside it are never read.
        out['official_priorities'] = {
            grade: {'stats': {stat: {'relative_concentration': row['relative_concentration']}
                              for stat, row in (entry.get('stats') or {}).items()
                              if isinstance(entry, dict) and isinstance(row, dict) and 'relative_concentration' in row}}
            for grade, entry in priorities.items()}
    out['builds'] = [_build(build) for build in hero.get('builds', []) if isinstance(build, dict)]
    return out


def slim(document):
    """The catalog with only what the engine reads, in the order it had. The hero's own `grade_profiles` (6.6 MB no
    code reads) and the display-only fields of every statistics row go; so do the four fields a build's grade profile
    replaces."""
    out = _pick(document, ('schema_version', 'target_policy', 'observed_at', 'patch', 'sources'))
    out['heroes'] = {code: _hero(hero) for code, hero in document['heroes'].items()}
    return out


def taken(files):
    """The bundle's members this app takes, with their kind: the engine's code and its data, nothing of the site."""
    for name, text in sorted(files.items()):
        if name.endswith('.py') and (name == 'web_api.py' or name.startswith('app/')):
            yield name, text, 'code'
        elif name.startswith('app/data/') and name.endswith('.json'):
            yield name, text, 'data'


def check(bundle):
    files = bundle.get('files') if isinstance(bundle, dict) else None
    if not isinstance(files, dict) or bundle.get('schema_version') != 1:
        raise VendorError('engine-bundle.json는 {schema_version: 1, files: {경로: 글자}}이어야 합니다.')
    if 'web_api.py' not in files or 'app/data/meta_targets.json' not in files:
        raise VendorError('묶음에 web_api.py나 app/data/meta_targets.json이 없습니다: 사이트의 engine-bundle.json이 아닙니다.')
    try:
        catalog = json.loads(files['app/data/meta_targets.json'])
    except ValueError as exc:
        raise VendorError('app/data/meta_targets.json이 JSON이 아닙니다.') from exc
    if not isinstance(catalog, dict) or not isinstance(catalog.get('heroes'), dict):
        raise VendorError('app/data/meta_targets.json에 heroes 사전이 없습니다.')
    return catalog


def notice(provenance):
    source = provenance['source']
    catalog = provenance['catalog']
    return f'''# e7gear 판별 엔진

이 폴더의 `web_api.py`와 `app/`는 **e7gear**(https://e7gear.github.io/, 저장소 `{source['repository']}`, 만든이 {MAKER})의
장비 판별 엔진이다. 에픽세븐 어시스턴트가 사이트의 "보유 장비 일괄 판별"을 앱 안에서 하게 한다.

- 가져온 것: 사이트의 `engine-bundle.json` — 배치 `{source['commit']}`({source['deployed_at']}), 묶음 sha256 `{source['bundle_sha256']}`.
- **코드는 한 글자도 바꾸지 않았다.** 파일마다의 sha256은 `provenance.json`에 있고 시험이 대조한다.
- 자료 11파일 가운데 `app/data/meta_targets.json`만 엔진이 읽는 칸으로 줄였다({catalog['original_bytes']:,}바이트 → {catalog['slim_bytes']:,}바이트; 결과가 같음을 원본 엔진과 대조했다). 나머지는 그대로다.
- **허락**: {PERMISSION}
- 이 코드의 저작권은 만든이에게 있다. 이 프로젝트의 `LICENSE`는 이 폴더의 코드와 자료에 적용되지 않는다.
- 사이트의 그림(영웅 초상·장비 아이콘)과 자바스크립트는 가져오지 않았다.
- 사이트가 바뀌면 `tools/vendor_e7gear.py <engine-bundle.json>`을 다시 돌린다(`docs/BUILD.md`).
'''


def take(bundle_path, out, source):
    """Write the engine and its data to `out` with the provenance and the notice; the provenance."""
    raw = Path(bundle_path).read_bytes()
    try:
        bundle = json.loads(raw)
    except ValueError as exc:
        raise VendorError('engine-bundle.json이 JSON이 아닙니다.') from exc
    catalog = check(bundle)
    out = Path(out)
    files, original = {}, None
    for name, text, kind in taken(bundle['files']):
        if name == 'app/data/meta_targets.json':
            original = len(text.encode('utf-8'))
            data = json.dumps(slim(catalog), ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            kind = 'data-slimmed'
        else:
            data = text.encode('utf-8')
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        files[name] = {'kind': kind, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    kept = set(files) | {'provenance.json', 'NOTICE.md'}
    for stale in out.rglob('*'):   # what an earlier vendoring left and this one does not bring
        if stale.is_file() and str(stale.relative_to(out)) not in kept and '__pycache__' not in stale.parts:
            stale.unlink()
    provenance = {
        'source': {'repository': source.get('repository', REPOSITORY), 'commit': source['commit'], 'deployed_at': source['deployed_at'],
                   'bundle_bytes': len(raw), 'bundle_sha256': hashlib.sha256(raw).hexdigest()},
        'vendored_on': datetime.date.today().isoformat(),
        'permission': PERMISSION,
        'catalog': {'original_bytes': original, 'slim_bytes': files['app/data/meta_targets.json']['bytes']},
        'files': files,
    }
    (out / 'provenance.json').write_text(json.dumps(provenance, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    (out / 'NOTICE.md').write_text(notice(provenance), encoding='utf-8')
    return provenance


def golden(bundle_path, corpus, fixture, python):
    """The ORIGINAL engine's answers for the gears of the corpus: the site's files as they are, in a new empty
    directory of their own, asked by tools/e7gear_answers.py under `python -I`."""
    bundle = json.loads(Path(bundle_path).read_bytes())
    check(bundle)
    original = Path(tempfile.mkdtemp(prefix='e7gear-original-'))
    try:
        for name, text, _ in taken(bundle['files']):
            path = original / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode('utf-8'))
        subprocess.run([python, '-I', str(ROOT / 'tools' / 'e7gear_answers.py'), str(original), str(corpus), str(fixture)], check=True)
    finally:
        shutil.rmtree(original, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--commit', required=True, help="the site repository's commit the bundle was deployed from")
    parser.add_argument('--deployed-at', default='', help='when it was deployed, as the site says')
    parser.add_argument('--out', type=Path, default=OUT)
    parser.add_argument('--golden', nargs=2, type=Path, metavar=('CORPUS', 'FIXTURE'),
                        help='also write the original engine\'s answers for these gears to this fixture')
    parser.add_argument('--python', default=sys.executable, help='the interpreter that runs the original engine')
    args = parser.parse_args()
    provenance = take(args.bundle, args.out, {'commit': args.commit, 'deployed_at': args.deployed_at})
    print('%d files (%d code, %d data, 1 data slimmed %s -> %s) -> %s' % (
        len(provenance['files']), sum(1 for f in provenance['files'].values() if f['kind'] == 'code'),
        sum(1 for f in provenance['files'].values() if f['kind'] == 'data'),
        f"{provenance['catalog']['original_bytes']:,}", f"{provenance['catalog']['slim_bytes']:,}", args.out))
    if args.golden:
        golden(args.bundle, *args.golden, args.python)
        print('the original engine\'s answers ->', args.golden[1])


if __name__ == '__main__':
    main()
```

<!-- file: tools/e7gear_answers.py -->
```python
"""What e7gear's engine answers for a fixed set of gears, asked the way the app asks it (the site's two requests, through
the engine's own JSON door). Used twice on the same gears: once on the site's engine bundle as it is, which writes the
answers this project keeps (tests/fixtures/e7gear-golden.json), and once by the tests on the vendored engine — the two
have to be the same.

Usage: python3 -I tools/e7gear_answers.py <engine folder> <corpus.json> <out.json>
The folder holds `web_api.py` and `app/` as the site's bundle does. Run it with -I from somewhere else.
"""
import json
import sys

GRADES = ('warlord', 'emperor', 'legend')


def answers(dispatch_json, corpus):
    """`dispatch_json(path, body_json)` is the engine's own door; `corpus` a list of engine items."""
    out = {'hero_specs': json.loads(dispatch_json('/api/hero-specs', '{}'))}
    for grade in GRADES:
        settings = {'rta_target_grade': grade, 'hero_specs': out['hero_specs']['profiles']}
        results = []
        for at in range(0, len(corpus), 4):
            body = json.dumps({'items': corpus[at:at + 4], 'hero': None, 'recheck': False, 'settings': settings}, ensure_ascii=False)
            results.extend(json.loads(dispatch_json('/api/evaluate-inventory', body))['results'])
        out[grade] = results
    return out


def main(engine_folder, corpus_path, out_path):
    sys.path.insert(0, engine_folder)
    import web_api
    corpus = json.load(open(corpus_path, encoding='utf-8'))
    with open(out_path, 'w', encoding='utf-8') as handle:
        json.dump(answers(web_api.dispatch_json, corpus), handle, ensure_ascii=False, sort_keys=True)
    print('answers for %d gears x %d grades -> %s' % (len(corpus), len(GRADES), out_path))


if __name__ == '__main__':
    main(*sys.argv[1:4])
```

<!-- file: tests/test_e7gear_engine.py -->
```python
"""The vendored e7gear engine (resource-project/agent/eabmobile/e7gear/vendor/): the code is the site's, letter for
letter; it imports nothing beyond the standard library and itself, evaluates nothing, starts nothing, reaches no
network and writes nothing that a judgment can reach; and it answers what the site's own engine, run as it is on
these same gears, answered (tests/fixtures/e7gear-golden.json, written by tools/vendor_e7gear.py from the original
bundle). The catalog it loads is the slimmed one (tools/vendor_e7gear.py `slim`), so this is also the proof that the
slimming changed no answer."""
import ast, hashlib, json, re, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'e7gear' / 'vendor'
FIXTURES = ROOT / 'tests' / 'fixtures'
sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
sys.path.insert(0, str(ROOT / 'tools'))
from e7gear_answers import GRADES, answers
from eabmobile.e7gear.runner import Engine

PROVENANCE = json.loads((VENDOR / 'provenance.json').read_text(encoding='utf-8'))
FILES = PROVENANCE['files']
CODE = sorted(name for name, entry in FILES.items() if entry['kind'] == 'code')
STDLIB = {'__future__', 'calendar', 'collections', 'copy', 'datetime', 'functools', 'hashlib', 'itertools', 'json',
          'math', 'pathlib', 're', 'typing', 'unicodedata'}
# The three functions of the engine that write a file — a hero profile a visitor of the site's local server saves.
WRITERS = ('save_default_profile', 'save_user_profile', 'delete_profile')


def tree(name):
    return ast.parse((VENDOR / name).read_text(encoding='utf-8'), filename=name)


def imported(name):
    """The top-level module of every import of one file."""
    for node in ast.walk(tree(name)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split('.')[0]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module.split('.')[0]


def plain_calls(name):
    """The names a file calls as plain functions: `eval(...)`, `open(...)` — not `re.compile(...)`."""
    return {node.func.id for node in ast.walk(tree(name)) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}


def method_calls(name):
    """The names of the methods a file calls on something: `x.system(...)`, `(...).write_text(...)`."""
    return {node.func.attr for node in ast.walk(tree(name)) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}


class Untouched(unittest.TestCase):
    def test_every_file_is_what_the_site_shipped(self):
        for name, entry in FILES.items():
            data = (VENDOR / name).read_bytes()
            self.assertEqual((hashlib.sha256(data).hexdigest(), len(data)), (entry['sha256'], entry['bytes']), name)

    def test_the_engine_is_27_files_and_the_code_was_not_touched(self):
        self.assertEqual(len(CODE), 27)
        self.assertEqual(len(FILES), 38)
        self.assertEqual(FILES['app/data/meta_targets.json']['kind'], 'data-slimmed')
        self.assertEqual([name for name, entry in FILES.items() if entry['kind'] == 'data-slimmed'], ['app/data/meta_targets.json'])

    def test_nothing_else_is_in_the_folder(self):
        present = sorted(str(path.relative_to(VENDOR)) for path in VENDOR.rglob('*') if path.is_file() and '__pycache__' not in path.parts)
        self.assertEqual(present, sorted(list(FILES) + ['NOTICE.md', 'provenance.json']))

    def test_the_source_is_named(self):
        source = PROVENANCE['source']
        self.assertEqual((source['repository'], source['commit'], source['bundle_bytes']), ('E7gear/e7gear.github.io', 'fcbf1da25972b9a5f0dae94ee863834c51fdb17a', 67725016))
        self.assertEqual(source['bundle_sha256'], '1f98a0208ec8bd8fd2013d5f33f8f4451f19c9c0758b0a9db6baf3ae12985074')
        self.assertEqual(PROVENANCE['catalog']['original_bytes'], 59937217)
        self.assertLess(PROVENANCE['catalog']['slim_bytes'], PROVENANCE['catalog']['original_bytes'] * 0.34)
        self.assertIn('LICENSE', PROVENANCE['permission'])
        self.assertIn('만든이', PROVENANCE['permission'])


class Harmless(unittest.TestCase):
    def test_it_imports_only_the_standard_library_and_itself(self):
        for name in CODE:
            self.assertFalse(set(imported(name)) - STDLIB - {'app'}, name)

    def test_it_evaluates_nothing_and_opens_no_file(self):
        for name in CODE:
            made = plain_calls(name)
            self.assertFalse(made & {'eval', 'exec', 'compile', '__import__', 'open', 'input', 'breakpoint'}, name)

    def test_it_starts_nothing_and_reaches_nowhere(self):
        outward = {'system', 'popen', 'fork', 'spawn', 'socket', 'connect', 'urlopen', 'request', 'run', 'Popen', 'load', 'loads_env'}
        for name in CODE:
            self.assertFalse(method_calls(name) & outward, name)
            self.assertFalse(plain_calls(name) & outward, name)

    def test_what_writes_is_three_functions_of_one_file_and_no_judgment_reaches_them(self):
        writes = {'write_text', 'write_bytes', 'unlink', 'mkdir', 'rename', 'rmdir', 'touch'}
        for name in CODE:
            made = method_calls(name) | plain_calls(name)
            if name == 'app/user_specs.py':
                self.assertTrue(made & writes)
                continue
            self.assertFalse(made & writes, name)
            text = (VENDOR / name).read_text(encoding='utf-8')
            self.assertEqual([word for word in WRITERS if re.search(r'\b%s\b' % word, text)], [], name)
        defined = {node.name for node in ast.walk(tree('app/user_specs.py')) if isinstance(node, ast.FunctionDef)}
        self.assertTrue(set(WRITERS) <= defined)


class SameAnswers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = json.loads((FIXTURES / 'e7gear-corpus.json').read_text(encoding='utf-8'))
        cls.golden = json.loads((FIXTURES / 'e7gear-golden.json').read_text(encoding='utf-8'))

    def test_the_gear_the_answers_were_taken_for_is_kept(self):
        self.assertEqual(len(self.corpus), 40)
        self.assertEqual(sorted(self.golden), sorted(list(GRADES) + ['hero_specs']))

    def test_it_answers_what_the_site_shipped_engine_answered(self):
        got = answers(Engine().dispatch_json, self.corpus)
        for label in ('hero_specs',) + GRADES:
            self.assertEqual(json.dumps(got[label], ensure_ascii=False, sort_keys=True),
                             json.dumps(self.golden[label], ensure_ascii=False, sort_keys=True), label)

    def test_the_gear_and_the_grades_between_them_meet_all_five_kinds(self):
        """So that the golden answers are a real check: an answer for all but the gears with no level or an unknown
        stat (they get None — the site leaves them out of every tab), and each of the engine's five kinds in them."""
        got = answers(Engine().dispatch_json, self.corpus)
        for grade in GRADES:
            self.assertGreaterEqual(sum(r is not None for r in got[grade]), 35, grade)
        kinds = {r['category'] for grade in GRADES for r in got[grade] if r}
        self.assertEqual(kinds, {'keep', 'conditional', 'review', 'below_score', 'dispose'})


if __name__ == '__main__':
    unittest.main()
```

<!-- file: tests/test_e7gear_judge.py -->
```python
"""e7gear's batch judgment as the app runs it (agent/eabmobile/e7gear/runner.py): what the site's script does to an
item before and after the engine answers (`ri`, `Pr`, `$r`, `Qr`, `gi`, read from index-DUg1bVa-.js of the
2026-12-13 deploy and written again here), the request the app sends, and the slices that judge it. The engine is
answered from a table here; the vendored engine itself is in tests/test_e7gear_engine.py."""
import json, sys, tempfile, unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'resource-project' / 'agent'))
from eabmobile.e7gear import runner as judge
from eabmobile.e7gear.runner import JudgeRunner, RequestError, read_request, settle, to_engine_item
from eabmobile.machine import GearJudgeStats, RunState
from eabmobile.errors import Reason
try:
    from eabmobile.maa.action import GearJudgeSlice, IDLE_SECONDS
    WHY = None
except ImportError as exc:   # the engine's Python package is not here: the tests of the action wait for it
    GearJudgeSlice, IDLE_SECONDS, WHY = None, 0.0, str(exc)


def item(**fields):
    """An item as this app writes it (Fribbels' shape): a legendary speed set ring at +15."""
    gear = {'gear': 'Ring', 'rank': 'Epic', 'set': 'SpeedSet', 'level': 85, 'enhance': 15, 'id': 7,
            'main': {'type': 'AttackPercent', 'value': 50}, 'substats': [{'type': 'CriticalHitChancePercent', 'value': 20}]}
    gear.update(fields)
    return gear


def answer(category='review', action='확인 필요', tone='hold', **more):
    """What the engine answers for one item in the batch; `classification` is there unless the engine had none."""
    result = {'category': category, 'action': action, 'tone': tone, 'reason': '근거', 'heroes': []}
    result.update(more)
    return result


KEEP = answer('keep', '보관 추천', 'keep', classification='recommend')


def useful(*subs, **fields):
    """A legendary item at +0 (the only stage the site's common floor looks at) with the given substats."""
    gear = dict(item(rank='Epic', enhance=0, set='AttackSet', gear='Weapon', main={'type': 'Attack', 'value': 100}),
                substats=[{'type': name, 'value': value} for name, value in subs])
    gear.update(fields)
    return gear


class FakeEngine:
    """Answers like the engine does, from a table by a gear's place in the box (1, 2, …: the engine is not told ids);
    a place that is not in the table gets `default`. `ranges()` says which places each call was asked about."""

    def __init__(self, answers=None, default=KEEP, error=None):
        self.answers, self.default, self.error = {str(key): value for key, value in (answers or {}).items()}, default, error
        self.calls, self.sent, self.ranges_, self.place = [], [], [], 0

    def profiles(self):
        return [{'hero': '영웅 1', 'set_combination': '속도+속도', 'stats': {}}]

    def today(self):
        return '2026-12-13'

    def judge(self, items, settings):
        first = self.place + 1
        self.calls.append(settings)
        self.sent.append(items)
        if self.error:
            raise self.error
        answers = []
        for _ in items:
            self.place += 1
            answers.append(self.answers.get(str(self.place), self.default))
        self.ranges_.append([first, self.place])
        return answers

    def ranges(self):
        return [list(pair) for pair in self.ranges_]


class Clock:
    """A clock the test moves: every reading is `step` seconds later than the one before."""

    def __init__(self, step=1.0):
        self.now, self.step = 0.0, step

    def __call__(self):
        self.now += self.step
        return self.now


def request(count, grade='warlord', fingerprint='abc', level=85, fresh=None):
    items = [dict(item(id=n + 1), level=level) for n in range(count)]
    asked = {'version': 1, 'grade': grade, 'fingerprint': fingerprint, 'items': items}
    if fresh is not None:
        asked['fresh'] = fresh
    return json.dumps(asked, ensure_ascii=False)


class Folder:
    """A request on disk and the runner over it."""

    def __init__(self, test, text, engine=None, step=1.0, run='run-1'):
        self.root = Path(tempfile.mkdtemp())
        test.addCleanup(lambda: [p.unlink() for p in self.root.iterdir()] and self.root.rmdir())
        (self.root / 'request.json').write_text(text, encoding='utf-8')
        self.engine = engine or FakeEngine()
        self.clock = Clock(step)
        self.run = run
        day = patch.object(judge, 'today', lambda: '2026-12-13'); day.start(); test.addCleanup(day.stop)
        self.runner = JudgeRunner(read_request(text), self.root, engine=self.engine, clock=self.clock, run=run)
        self.folder = self.root

    def progress(self):
        path = self.root / 'progress.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None

    def lines(self):
        # split on the newline alone, as the runner does: a U+2028 in a reason is a character of its line
        path = self.root / 'results.jsonl'
        return [json.loads(line) for line in path.read_text(encoding='utf-8').split('\n') if line.strip()] if path.exists() else []


class WhatTheSiteSends(unittest.TestCase):
    def test_an_item_becomes_what_the_site_sends(self):
        """`ri(e, false)`: the site's names, the level as the growth level, no gear score when the file has none, and
        no `modification_state` key at all — the engine reads a missing key and a null differently (11 of the 600
        gears of the reference box changed sides when a null was sent)."""
        self.assertEqual(to_engine_item(item()), {
            'slot': '반지', 'set': '속도', 'grade': '전설', 'growth_level': 85, 'enhancement': 15,
            'mainstat': '공격력%', 'mainstat_value': 50, 'gear_score': None,
            'substats': [{'stat': '치명확률%', 'value': 20}]})

    def test_only_what_the_file_says_goes_with_it(self):
        gear = item(gear_score=71.4, modification_state='unmodified', level=90, enhance=9,
                    substats=[{'type': 'Speed', 'value': 4, 'modified': True}, {'type': 'Health', 'value': 120, 'modified': False},
                              {'type': 'Attack', 'value': 9}, {'type': 'HealthPercent', 'value': 5}])
        self.assertEqual(to_engine_item(gear), {
            'slot': '반지', 'set': '속도', 'grade': '전설', 'growth_level': 90, 'enhancement': 9,
            'mainstat': '공격력%', 'mainstat_value': 50, 'gear_score': 71.4,
            'substats': [{'stat': '속도', 'value': 4, 'modified': True}, {'stat': '생명력', 'value': 120, 'modified': False},
                         {'stat': '공격력', 'value': 9}, {'stat': '생명력%', 'value': 5}],
            'modification_state': 'unmodified'})

    def test_a_gear_score_that_is_not_a_positive_number_is_sent_as_none(self):
        """`ti(e)`: a finite number above zero, or null."""
        for score in (None, 0, -5, 'abc', float('nan'), float('inf')):
            self.assertIs(to_engine_item(item(gear_score=score))['gear_score'], None, score)
        self.assertEqual(to_engine_item(item(gear_score=88))['gear_score'], 88)

    def test_a_gear_that_is_not_at_a_max_level_has_no_growth_level(self):
        self.assertIsNone(to_engine_item(item(level=0))['growth_level'])
        self.assertIsNone(to_engine_item(item(level=None))['growth_level'])

    def test_a_modified_flag_goes_only_when_the_file_says_yes_or_no(self):
        subs = to_engine_item(item(substats=[{'type': 'Speed', 'value': 4, 'modified': 1}, {'type': 'Speed', 'value': 4, 'modified': 'no'}]))['substats']
        self.assertEqual(subs, [{'stat': '속도', 'value': 4}, {'stat': '속도', 'value': 4}])

    def test_only_gear_of_level_85_or_more_is_judged(self):
        chosen = judge.select([item(id=1, level=85), item(id=2, level=0), item(id=3, level=44), item(id=4, level=90)])
        self.assertEqual([gear['id'] for gear in chosen], [1, 4])


class WhoWearsItAndWhoLockedIt(unittest.TestCase):
    def test_lock_is_what_the_site_counts_as_true(self):
        """`!!(e.locked || e.lock)`: JavaScript's truth — a word is true, a zero is not."""
        for locked, lock, expected in ((True, None, True), (None, True, True), ('false', None, True), (1, None, True), ([], None, True),
                                       (False, None, False), (0, None, False), ('', None, False), (None, None, False), (False, False, False)):
            self.assertIs(judge.is_locked(item(locked=locked, lock=lock)), expected, (locked, lock))

    def test_equipped_is_an_owner_the_file_names(self):
        """`Pr(e).equipped`: an owner id or a name with a letter in it — the site counts a gear as worn on any of them, a
        word that only says the owner is unknown included. A blank is no owner; of an in-game id, 0 is none too."""
        for fields, expected in (({'equippedById': 'h1'}, True), ({'ownerId': 'h1'}, True), ({'equippedBy': 'h1'}, True),
                                 ({'equippedByName': '고독한 늑대 페이라'}, True), ({'equippedById': ' ', 'ingameEquippedId': 'x9'}, True),
                                 ({'equippedByName': '미확인'}, True), ({'equippedByName': '12345'}, True), ({'ownerUnresolved': True}, True),
                                 ({'equippedById': '', 'ingameEquippedId': '0'}, False), ({'equippedByName': '  '}, False),
                                 ({'equippedById': 'undefined'}, True), ({'equippedById': None}, False), ({}, False)):
            self.assertIs(judge.is_equipped(item(**fields)), expected, fields)


class TheCommonFloor(unittest.TestCase):
    def test_three_useful_substats_are_needed_of_a_plus_zero_legendary(self):
        reason = judge.common_floor(to_engine_item(useful(('AttackPercent', 8), ('CriticalHitChancePercent', 5), ('Health', 100))), answer())
        self.assertEqual(reason, '공통 유효옵 기준 미달: 딜러 기준 유효 부옵 2개 (필요 3개)')

    def test_or_a_roll_sum_of_two_and_a_half(self):
        gear = useful(('AttackPercent', 5), ('CriticalHitChancePercent', 3), ('CriticalHitDamagePercent', 3))   # 0.83 + 0.75 + 0.55
        self.assertEqual(judge.common_floor(to_engine_item(gear), answer()), '공통 유효옵 기준 미달: 딜러 기준 유효 부옵 롤 합 2.13 (필요 2.5)')
        gear = useful(('AttackPercent', 6), ('CriticalHitChancePercent', 4), ('CriticalHitDamagePercent', 6))    # 1 + 1 + 1.09
        self.assertIsNone(judge.common_floor(to_engine_item(gear), answer()))

    def test_the_roll_sum_is_shown_with_two_decimals(self):
        gear = useful(('AttackPercent', 5), ('CriticalHitDamagePercent', 4), ('CriticalHitChancePercent', 3))   # 0.83 + 0.73 + 0.75
        self.assertEqual(judge.common_floor(to_engine_item(gear), answer()), '공통 유효옵 기준 미달: 딜러 기준 유효 부옵 롤 합 2.31 (필요 2.5)')

    def test_the_basis_with_more_useful_substats_wins_and_a_tie_goes_to_the_supporter(self):
        """`Qr`: the dealer's list and the supporter's; more substats, then the greater roll sum, then the greater name."""
        gear = useful(('HealthPercent', 6), ('EffectivenessPercent', 6), ('EffectResistancePercent', 6))
        self.assertIsNone(judge.common_floor(to_engine_item(gear), answer()))
        gear = useful(('HealthPercent', 6), ('HealthPercent', 3))                               # in both lists, and in neither again: a tie
        self.assertEqual(judge.common_floor(to_engine_item(gear), answer()), '공통 유효옵 기준 미달: 서포터·탱커 기준 유효 부옵 2개 (필요 3개)')
        gear = useful(('HealthPercent', 5), ('EffectivenessPercent', 6), ('EffectResistancePercent', 5))
        self.assertIsNone(judge.common_floor(to_engine_item(gear), answer()))

    def test_the_stat_a_set_gives_does_not_count(self):
        """`Jr`: on a critical set effectiveness is left out, on a hit set critical chance and damage are."""
        gear = useful(('CriticalHitDamagePercent', 5), ('CriticalHitDamagePercent', 5), ('EffectivenessPercent', 6), set='CriticalSet')
        self.assertEqual(judge.common_floor(to_engine_item(gear), answer()), '공통 유효옵 기준 미달: 딜러 기준 유효 부옵 2개 (필요 3개)')
        gear = useful(('CriticalHitChancePercent', 4), ('CriticalHitDamagePercent', 5), ('EffectivenessPercent', 6), set='HitSet')
        self.assertEqual(judge.common_floor(to_engine_item(gear), answer()), '공통 유효옵 기준 미달: 서포터·탱커 기준 유효 부옵 1개 (필요 3개)')

    def test_a_substat_counts_only_with_a_positive_number(self):
        gear = useful(('AttackPercent', 0), ('CriticalHitDamagePercent', -5), ('CriticalHitChancePercent', '6'), ('CriticalHitChancePercent', 6), ('AttackPercent', 8))
        self.assertEqual(judge.common_floor(to_engine_item(gear), answer()), '공통 유효옵 기준 미달: 딜러 기준 유효 부옵 2개 (필요 3개)')

    def test_the_floor_looks_at_plus_zero_legendary_and_heroic_gear_only(self):
        """Not a speed boot, not a gear with a speed substat, not one the engine recommended outright."""
        for gear in (useful(enhance=3), useful(rank='Heroic', enhance=12), useful(rank='Rare'),
                     item(enhance=0, set='AttackSet', substats=[{'type': 'Speed', 'value': 2}]),
                     item(enhance=0, gear='Boots', main={'type': 'Speed', 'value': 40}, set='AttackSet')):
            self.assertIsNone(judge.common_floor(to_engine_item(gear), answer()), gear['substats'])
        self.assertIsNone(judge.common_floor(to_engine_item(useful()), KEEP))   # what the engine recommended outright stands
        self.assertEqual(judge.common_floor(to_engine_item(useful(('CriticalHitChancePercent', 4), rank='Heroic')), answer()),
                         '공통 유효옵 기준 미달: 딜러 기준 유효 부옵 1개 (필요 3개)')
        speed = to_engine_item(useful(('CriticalHitChancePercent', 4), ('Speed', 0)))
        self.assertIsNone(judge.common_floor(speed, answer()))   # a speed substat at all, at 0 too, is a use of its own


class WhatTheThreeTabsSay(unittest.TestCase):
    def test_below_score_is_left_as_it_is(self):
        below = answer('below_score', '보관 보류', 'hold', classification='conditional')
        self.assertEqual(settle(item(), below), below)

    def test_everything_else_the_engine_did_not_put_up_for_disposal_is_kept(self):
        for result in (KEEP, answer('conditional', '보관 보류'), answer('review', '확인 필요'), answer('review', '보류')):
            self.assertEqual(settle(item(enhance=15), result), dict(result, category='keep'))

    def test_a_plus_zero_gear_under_the_floor_is_put_up_for_disposal_with_its_reason(self):
        settled = settle(useful(('CriticalHitChancePercent', 4)), answer('keep', '보관 추천', 'keep', classification='conditional'))
        self.assertEqual((settled['category'], settled['action'], settled['tone'], settled['classification']), ('dispose', '처분 후보', 'stop', 'conditional'))
        self.assertEqual(settled['reason'], '공통 유효옵 기준 미달: 딜러 기준 유효 부옵 1개 (필요 3개). 영웅별 판정: 보관 추천')

    def test_a_disposal_that_has_no_action_named_says_kept(self):
        settled = settle(useful(substats=[]), {'category': 'keep', 'reason': 'r'})
        self.assertTrue(settled['reason'].endswith('영웅별 판정: 보관'))

    def test_a_locked_or_worn_gear_is_never_put_up_for_disposal(self):
        for fields, said in (({'locked': True}, '잠금'), ({'equippedById': 'h1'}, '착용 중'), ({'lock': True, 'equippedById': 'h1'}, '잠금 · 착용 중')):
            dispose = answer('dispose', '처분 후보', 'stop', classification='stop')
            settled = settle(useful(substats=[{'type': 'AttackPercent', 'value': 5}], **fields), dispose)
            self.assertEqual(settled, dict(dispose, category='keep', action='보관', tone='keep', reason=f'파일에 {said} 상태가 기록되어 있습니다.'))

    def test_the_floor_is_not_even_looked_at_for_a_locked_or_worn_gear(self):
        held = answer('keep', '보관 보류', 'hold')   # not recommended outright: this small a gear would go under the floor
        self.assertEqual(settle(useful(), held)['category'], 'dispose')
        for fields in ({'locked': True}, {'lock': 1}, {'equippedByName': '영웅'}, {'equippedById': 'h1'}, {'ownerUnresolved': True}):
            self.assertEqual(settle(useful(**fields), held), dict(held, category='keep'), fields)

    def test_an_item_the_engine_did_not_answer_comes_back_as_it_went(self):
        self.assertIsNone(settle(item(), None))


class TheRequest(unittest.TestCase):
    def test_a_request_names_its_version_grade_fingerprint_and_items(self):
        read = read_request(request(3, grade='legend', fingerprint='f' * 64))
        self.assertEqual((read['version'], read['grade'], read['fingerprint'], [gear['id'] for gear in read['items']]), (1, 'legend', 'f' * 64, [1, 2, 3]))

    def test_anything_else_is_refused(self):
        base = json.loads(request(2))
        cases = {'another version': dict(base, version=2), 'no version': {k: v for k, v in base.items() if k != 'version'},
                 'a grade that is not one of the three': dict(base, grade='champion'), 'no grade': dict(base, grade=None),
                 'no fingerprint': dict(base, fingerprint=''), 'a fingerprint that is not a word': dict(base, fingerprint=7),
                 'no items': dict(base, items=[]), 'items that are not a list': dict(base, items={}),
                 'an item that is not an object': dict(base, items=[base['items'][0], 5]),
                 'more items than one judgment takes': dict(base, items=[base['items'][0]] * (judge.MOST_ITEMS + 1)),
                 'not an object': [1, 2]}
        for name, document in cases.items():
            with self.subTest(name), self.assertRaises(RequestError):
                read_request(json.dumps(document))
        with self.assertRaises(RequestError):
            read_request('{not json')
        for fresh in ('yes', 1):
            with self.subTest(fresh=fresh), self.assertRaises(RequestError):
                read_request(request(2, fresh=fresh))

    def test_a_request_may_ask_to_judge_again_rather_than_take_todays_answer(self):
        self.assertIs(read_request(request(2))['fresh'], False)
        self.assertIs(read_request(request(2, fresh=True))['fresh'], True)


class OneJudgement(unittest.TestCase):
    def test_the_engine_is_asked_in_the_sites_chunks_with_the_sites_settings(self):
        folder = Folder(self, request(9))
        folder.runner.advance()
        self.assertEqual(folder.engine.ranges(), [[1, 4], [5, 8], [9, 9]])
        settings = folder.engine.calls[0]
        # what goes to the engine is the site's form of a gear, never the file's
        document = json.loads(request(9))
        for sent, at in zip(folder.engine.sent, range(0, 9, 4)):
            self.assertEqual(sent, [to_engine_item(item) for item in document['items'][at:at + 4]])
        self.assertEqual(sorted(settings), ['hero_specs', 'rta_target_grade'])
        self.assertEqual(settings['rta_target_grade'], 'warlord')
        self.assertEqual(settings['hero_specs'], folder.engine.profiles())

    def test_the_grade_of_the_request_is_the_grade_judged(self):
        folder = Folder(self, request(2, grade='emperor'))
        folder.runner.advance()
        self.assertEqual(folder.engine.calls[0]['rta_target_grade'], 'emperor')

    def test_only_gear_of_level_85_or_more_is_sent_to_the_engine(self):
        text = request(4)
        document = json.loads(text)
        document['items'][1]['level'], document['items'][3]['level'] = 0, 70
        folder = Folder(self, json.dumps(document))
        folder.runner.advance()
        self.assertEqual(folder.engine.ranges(), [[1, 2]])   # the second and the fourth gear are under level 85

    def test_what_comes_back_is_what_the_app_shows_one_line_per_gear(self):
        hero = {'name': '혼돈의 로자리아', 'build': '반격 탱커', 'action': '보관 추천', 'sets': '반격+생명', 'reason': '이유', 'attainment': 71.5}
        folder = Folder(self, request(2), FakeEngine({1: answer(heroes=[hero]), 2: answer('dispose', '처분 후보', 'stop', classification='stop')}))
        folder.runner.advance()
        self.assertEqual(folder.lines(), [dict(answer(heroes=[hero]), category='keep', id='1'), dict(answer('dispose', '처분 후보', 'stop', classification='stop'), id='2')])

    def test_progress_is_written_as_it_goes(self):
        folder = Folder(self, request(5))
        folder.runner.advance()
        self.assertEqual(folder.progress(), {'version': 1, 'fingerprint': 'abc', 'grade': 'warlord', 'judged_on': '2026-12-13', 'total': 5, 'done': 5,
                                            'status': 'done', 'counts': {'keep': 5, 'below_score': 0, 'dispose': 0}, 'run': 'run-1'})

    def test_the_progress_is_there_before_the_engine_is_asked_for_anything(self):
        """The app shows what the agent wrote last. Until this judgment has written, what stands in the file is the last
        judgment's, and the app would show it as this one's for as long as the engine takes to load."""
        seen = []

        class Looking(FakeEngine):
            def profiles(inner):
                seen.append(('profiles', folder.progress(), len(folder.lines())))
                return super().profiles()

            def judge(inner, items, settings):
                seen.append(('judge', folder.progress(), len(folder.lines())))
                return super().judge(items, settings)
        folder = Folder(self, request(20), engine=Looking(), step=6.0)
        with patch.object(judge, 'SLICE_SECONDS', 13.0):
            for _ in range(20):
                if not folder.runner.advance():
                    break
        self.assertEqual([what for what, _, _ in seen][:2], ['profiles', 'judge'])
        self.assertEqual(seen[0][1:], ({'version': 1, 'fingerprint': 'abc', 'grade': 'warlord', 'judged_on': '2026-12-13', 'total': 20, 'done': 0,
                                        'status': 'running', 'counts': {'keep': 0, 'below_score': 0, 'dispose': 0}, 'run': 'run-1'}, 0))
        self.assertEqual(seen[1][1]['run'], 'run-1')
        self.assertEqual({progress['run'] for _, progress, _ in seen}, {'run-1'})

    def test_each_judgment_has_a_run_of_its_own(self):
        """A judgment gone on with, and a box judged today given back as it was, are judgments too: each writes the
        progress with a run of its own, so that the app can tell what was written before from what was written now."""
        folder = Folder(self, request(12))
        folder.runner.stopping = lambda: folder.runner._done >= 8   # (the stop is looked for between two chunks)
        folder.runner.advance()
        self.assertEqual((folder.progress()['status'], folder.progress()['done'], folder.progress()['run']), ('cancelled', 8, 'run-1'))
        gone = JudgeRunner(read_request(request(12)), folder.root, engine=folder.engine, clock=folder.clock, run='run-2')
        gone.advance()
        self.assertEqual((folder.progress()['status'], folder.progress()['done'], folder.progress()['run']), ('done', 12, 'run-2'))
        self.assertEqual(len(folder.engine.calls), 3)   # two chunks before the stop, the one that was left after
        calls = len(folder.engine.calls)
        again = JudgeRunner(read_request(request(12)), folder.root, engine=folder.engine, clock=folder.clock, run='run-3')
        again.advance()
        self.assertEqual((folder.progress()['status'], folder.progress()['done'], folder.progress()['run'], folder.progress()['counts']['keep']), ('done', 12, 'run-3', 12))
        self.assertEqual(len(folder.engine.calls), calls)   # the day's answer, not judged again

    def test_no_two_judgments_have_the_same_run(self):
        one, two, three = Folder(self, request(4), run=None), Folder(self, request(4), run=None), Folder(self, request(4), run='said')
        self.assertNotEqual(one.runner.run, two.runner.run)
        for folder in (one, two):
            self.assertRegex(folder.runner.run, r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z#\d+$')   # when it began, in UTC, and a number
        self.assertEqual(three.runner.run, 'said')

        class Frozen(datetime):
            """`datetime` as the runner sees it for a moment: every now() is one told moment."""
            @classmethod
            def now(cls, tz=None):
                moment = datetime(2026, 12, 13, 12, 0, 0, 123456, tzinfo=timezone.utc)
                return moment.astimezone(tz) if tz else moment.astimezone(ZoneInfo('Asia/Seoul'))   # asked of no zone: the clock's own
        with patch.object(judge, 'datetime', Frozen):
            self.assertEqual(JudgeRunner(read_request(request(1)), one.root, engine=FakeEngine()).run.split('#')[0], '2026-12-13T12:00:00.123456Z')

    def test_a_slice_stops_at_its_time_and_the_next_one_goes_on(self):
        folder = Folder(self, request(20), step=6.0)
        with patch.object(judge, 'SLICE_SECONDS', 13.0):
            self.assertTrue(folder.runner.advance())
            after_first = folder.progress()
            self.assertEqual((after_first['status'], after_first['done'] > 0, after_first['done'] < 20, folder.runner.status.state), ('running', True, True, RunState.RUNNING))
            for _ in range(20):
                if not folder.runner.advance():
                    break
        self.assertEqual((folder.progress()['done'], folder.progress()['status'], folder.runner.status.state), (20, 'done', RunState.COMPLETED))
        self.assertEqual(len(folder.lines()), 20)
        self.assertFalse(folder.runner.advance())   # nothing more to do

    def test_a_stop_ends_the_judgment_as_cancelled_and_keeps_what_was_done(self):
        folder = Folder(self, request(12))
        stop_at = {'at': 0}

        def stopping():
            stop_at['at'] += 1
            return stop_at['at'] > 2
        folder.runner.stopping = stopping
        folder.runner.advance()
        progress = folder.progress()
        self.assertEqual((progress['status'], progress['done'], len(folder.lines())), ('cancelled', 8, 8))
        self.assertEqual((folder.runner.status.state, folder.runner.status.reason), (RunState.CANCELLED, Reason.USER_STOP))
        self.assertEqual(folder.runner.status.summary(), 'CANCELLED USER_STOP · 판별 8/12 · 보관 8 · 점수 미달 0 · 처분 0')
        self.assertFalse(folder.runner.advance())

    def test_a_judgment_cut_off_in_the_middle_goes_on_from_where_it_stopped(self):
        folder = Folder(self, request(10))
        (folder.root / 'progress.json').write_text(json.dumps({'version': 1, 'fingerprint': 'abc', 'grade': 'warlord', 'judged_on': '2026-12-13',
                                                               'total': 10, 'done': 4, 'status': 'running'}), encoding='utf-8')
        (folder.root / 'results.jsonl').write_text('{"id": "1"}\n{"id": "2"}\n{"id": "3"}\n{"id": "4"}\n{"id": "5"}\n{"id"', encoding='utf-8')   # a line half written when it was cut off
        folder.engine.place = 4   # the run that was cut off had been answered for the first four gears
        folder.runner.advance()
        self.assertEqual(folder.engine.ranges(), [[5, 8], [9, 10]])
        self.assertEqual([line['id'] for line in folder.lines()], ['1', '2', '3', '4', '5', '6', '7', '8', '9', '10'])
        self.assertEqual(folder.progress()['status'], 'done')

    def test_a_line_cut_inside_a_letter_ends_the_results_and_no_judgment_is_lost_to_it(self):
        """A write torn inside a multibyte letter (the phone losing power as the agent wrote) leaves bytes that are not
        UTF-8 at the end of the file. They are the end of the results, as a line cut anywhere else is — not an
        unreadable file, which every later judgment, of this box or another, would fail on."""
        torn = ''.join('{"id": "%d", "reason": "근거"}\n' % n for n in range(1, 5)).encode('utf-8') + '{"id": "5", "reason": "'.encode('utf-8') + '근'.encode('utf-8')[:2]
        for fingerprint, done, asked in (('abc', 4, [[5, 8], [9, 10]]), ('abc', 0, [[1, 4], [5, 8], [9, 10]]), ('other', None, [[1, 4], [5, 6]])):
            with self.subTest(fingerprint=fingerprint, done=done):
                folder = Folder(self, request(10 if fingerprint == 'abc' else 6, fingerprint=fingerprint))
                (folder.root / 'progress.json').write_text(json.dumps({'version': 1, 'fingerprint': 'abc', 'grade': 'warlord', 'judged_on': '2026-12-13',
                                                                       'total': 10, 'done': done, 'status': 'running'}), encoding='utf-8')
                (folder.root / 'results.jsonl').write_bytes(torn)
                folder.engine.place = done or 0   # the run that was cut off had been answered for the gears before
                folder.runner.advance()
                self.assertEqual(folder.runner.status.state, RunState.COMPLETED, folder.runner.status.detail)
                self.assertEqual(folder.engine.ranges(), asked)
                self.assertEqual([line['id'] for line in folder.lines()], [str(n) for n in range(1, 11 if fingerprint == 'abc' else 7)])
                self.assertEqual(folder.progress()['status'], 'done')

    def test_a_line_cut_off_half_way_ends_the_results_even_when_whole_lines_follow_it(self):
        """What stands after a line that is not whole was written after a write was torn: which gear each was the
        answer of cannot be known (the progress says four were done, and four whole lines there are — two before the
        torn one and two after). The results end at the torn line, and the box is judged from the first gear: nothing
        is lined up with a gear by where it stands."""
        whole = [json.dumps({'id': str(n), 'category': 'keep', 'old': True}, ensure_ascii=False) for n in range(1, 6)]
        text = '\n'.join(whole[:2] + ['{"id": "3", "reason": "' + '\ud800'] + whole[2:]) + '\n'   # \ud800 alone: not UTF-8, whatever wrote it meant
        folder = Folder(self, request(10))
        (folder.root / 'progress.json').write_text(json.dumps({'version': 1, 'fingerprint': 'abc', 'grade': 'warlord', 'judged_on': '2026-12-13',
                                                               'total': 10, 'done': 4, 'status': 'running'}), encoding='utf-8')
        (folder.root / 'results.jsonl').write_bytes(text.encode('utf-8', errors='surrogatepass'))
        folder.runner.advance()
        self.assertEqual((folder.runner.status.state, folder.engine.ranges()), (RunState.COMPLETED, [[1, 4], [5, 8], [9, 10]]))
        self.assertEqual([line['id'] for line in folder.lines()], [str(n) for n in range(1, 11)])
        self.assertFalse(any(line.get('old') for line in folder.lines()), folder.lines())   # none of the file's own lines was kept

    def test_a_line_with_the_line_separator_in_it_is_one_line(self):
        """The engine's words are written as they are (`ensure_ascii=False`): a U+2028 in a reason is a character of its
        line, not the end of it, and a judgment gone on with keeps every line."""
        folder = Folder(self, request(8), FakeEngine({2: answer('keep', '보관 추천', 'keep', classification='recommend', reason='첫째\u2028둘째')}))
        folder.runner.stopping = iter([False, True]).__next__   # stopped after the first chunk of four
        folder.runner.advance()
        JudgeRunner(read_request(request(8)), folder.root, engine=folder.engine).advance()
        self.assertEqual(folder.engine.ranges(), [[1, 4], [5, 8]])
        self.assertEqual([line['id'] for line in folder.lines()], [str(n) for n in range(1, 9)])
        self.assertEqual(folder.lines()[1]['reason'], '첫째\u2028둘째')

    def test_a_changed_box_or_grade_starts_over(self):
        for change in ({'fingerprint': 'other'}, {'grade': 'emperor'}, {'judged_on': '2026-12-12'}):
            folder = Folder(self, request(6))
            old = dict({'version': 1, 'fingerprint': 'abc', 'grade': 'warlord', 'judged_on': '2026-12-13', 'total': 6, 'done': 4, 'status': 'running'}, **change)
            (folder.root / 'progress.json').write_text(json.dumps(old), encoding='utf-8')
            (folder.root / 'results.jsonl').write_text('{"id": "1"}\n' * 4, encoding='utf-8')
            folder.runner.advance()
            self.assertEqual(folder.engine.ranges(), [[1, 4], [5, 6]], change)
            self.assertEqual(len(folder.lines()), 6)

    def test_a_progress_that_promises_more_lines_than_there_are_starts_over(self):
        folder = Folder(self, request(6))
        (folder.root / 'progress.json').write_text(json.dumps({'version': 1, 'fingerprint': 'abc', 'grade': 'warlord', 'judged_on': '2026-12-13',
                                                               'total': 6, 'done': 4, 'status': 'running'}), encoding='utf-8')
        (folder.root / 'results.jsonl').write_text('{"id": "1"}\n{"id": "2"}\n', encoding='utf-8')
        folder.runner.advance()
        self.assertEqual(folder.engine.ranges(), [[1, 4], [5, 6]])

    def test_a_box_judged_today_is_not_judged_again(self):
        folder = Folder(self, request(4))
        folder.runner.advance()
        again = JudgeRunner(read_request(request(4)), folder.root, engine=folder.engine)
        again.advance()
        self.assertEqual(len(folder.engine.calls), 1)
        self.assertEqual((folder.progress()['status'], again.status.state, len(folder.lines())), ('done', RunState.COMPLETED, 4))

    def test_a_request_asked_to_judge_again_does_not_take_todays_answer(self):
        """The app asks so when its engine may have changed with an update: what was judged today is judged again."""
        folder = Folder(self, request(4))
        folder.runner.advance()
        self.assertEqual(len(folder.engine.calls), 1)
        JudgeRunner(read_request(request(4, fresh=True)), folder.root, engine=folder.engine).advance()
        self.assertEqual(len(folder.engine.calls), 2)
        self.assertEqual([line['id'] for line in folder.lines()], ['1', '2', '3', '4'])
        self.assertEqual(folder.progress()['status'], 'done')

    def test_asking_to_judge_again_still_goes_on_from_where_a_stop_left_it(self):
        folder = Folder(self, request(8))
        first = JudgeRunner(read_request(request(8, fresh=True)), folder.root, engine=folder.engine, clock=folder.clock)
        first.stopping = iter([False, True]).__next__
        first.advance()
        self.assertEqual((first.status.state, folder.progress()['done']), (RunState.CANCELLED, 4))
        JudgeRunner(read_request(request(8, fresh=True)), folder.root, engine=folder.engine).advance()
        self.assertEqual(folder.engine.ranges(), [[1, 4], [5, 8]])
        self.assertEqual(folder.progress()['status'], 'done')

    def test_a_box_judged_today_is_given_back_with_its_counts_reckoned_from_its_lines(self):
        folder = Folder(self, request(4), FakeEngine({1: answer('below_score', '보관 보류', 'hold', classification='conditional'),
                                                      2: answer('dispose', '처분 후보', 'stop', classification='stop'), 3: None}))
        folder.runner.advance()
        again = JudgeRunner(read_request(request(4)), folder.root, engine=folder.engine)
        again.advance()
        self.assertEqual((again.status.stats.keep, again.status.stats.below_score, again.status.stats.dispose), (1, 1, 1))
        self.assertEqual(folder.progress()['counts'], {'keep': 1, 'below_score': 1, 'dispose': 1})

    def test_a_judgment_gone_on_with_reckons_its_counts_from_its_lines(self):
        folder = Folder(self, request(6), FakeEngine({1: answer('below_score', '보관 보류', 'hold', classification='conditional'),
                                                      2: answer('dispose', '처분 후보', 'stop', classification='stop'), 3: None}))
        first = JudgeRunner(read_request(request(6)), folder.root, engine=folder.engine)
        first.stopping = iter([False, True]).__next__   # stopped after one chunk
        first.advance()
        self.assertEqual((first.status.state, first.status.stats.keep, first.status.stats.below_score, first.status.stats.dispose), (RunState.CANCELLED, 1, 1, 1))
        folder.engine.place = 4   # the fake counts places from the first gear of a box: the first four were asked
        again = JudgeRunner(read_request(request(6)), folder.root, engine=folder.engine)
        again.advance()
        self.assertEqual((again.status.stats.keep, again.status.stats.below_score, again.status.stats.dispose), (3, 1, 1))
        self.assertEqual(folder.progress()['counts'], {'keep': 3, 'below_score': 1, 'dispose': 1})

    def test_a_box_judged_yesterday_is_judged_again(self):
        folder = Folder(self, request(4))
        folder.runner.advance()
        with patch.object(judge, 'today', lambda: '2026-12-14'):
            JudgeRunner(read_request(request(4)), folder.root, engine=folder.engine).advance()
        self.assertEqual(len(folder.engine.calls), 2)

    def test_a_box_judged_today_is_not_judged_again_even_if_the_engine_cannot_be_loaded(self):
        """The day is read without the engine: what was judged today is given back without the 19.5 MB catalog."""
        folder = Folder(self, request(4))
        folder.runner.advance()
        broken = FakeEngine(error=MemoryError()); broken.profiles = lambda: (_ for _ in ()).throw(MemoryError())
        again = JudgeRunner(read_request(request(4)), folder.root, engine=broken)
        again.advance()
        self.assertEqual((again.status.state, len(folder.lines())), (RunState.COMPLETED, 4))

    def test_a_gear_the_engine_does_not_answer_is_counted_and_marked(self):
        folder = Folder(self, request(3), FakeEngine({2: None}))
        folder.runner.advance()
        self.assertEqual([(line['id'], line.get('skipped')) for line in folder.lines()], [('1', None), ('2', True), ('3', None)])
        self.assertEqual(folder.progress()['done'], 3)

    def test_a_count_of_each_tab_is_kept_as_it_goes(self):
        folder = Folder(self, request(4), FakeEngine({1: answer('below_score', '보관 보류', 'hold', classification='conditional'),
                                                      3: answer('dispose', '처분 후보', 'stop', classification='stop')}))
        folder.runner.advance()
        self.assertEqual(folder.progress()['counts'], {'keep': 2, 'below_score': 1, 'dispose': 1})

    def test_the_engine_refusing_is_its_words(self):
        folder = Folder(self, request(4), FakeEngine(error=ValueError('한 요청에 장비 1~8개의 입력이 필요합니다.')))
        folder.runner.advance()
        status = folder.runner.status
        self.assertEqual((status.state, status.reason, status.detail), (RunState.FAILED, Reason.ERR_AGENT, '한 요청에 장비 1~8개의 입력이 필요합니다.'))
        self.assertEqual((folder.progress()['status'], folder.progress()['message']), ('failed', '한 요청에 장비 1~8개의 입력이 필요합니다.'))
        self.assertFalse(folder.runner.advance())

    def test_running_out_of_memory_is_said_so(self):
        folder = Folder(self, request(4), FakeEngine(error=MemoryError()))
        folder.runner.advance()
        self.assertEqual(folder.runner.status.detail, judge.OUT_OF_MEMORY)
        self.assertEqual(folder.progress()['status'], 'failed')

    def test_anything_else_the_engine_raises_is_one_line_in_the_log_and_a_failure(self):
        folder = Folder(self, request(4), FakeEngine(error=KeyError('공격력')))
        folder.runner.advance()
        self.assertEqual((folder.runner.status.state, folder.runner.status.detail), (RunState.FAILED, "'공격력'"))

    def test_a_short_answer_from_the_engine_fails_the_judgment_without_writing_the_chunk(self):
        """Three answers for four gears are not lined up with the gears by guesswork: the chunk is refused whole."""
        engine = FakeEngine()
        asked = engine.judge
        engine.judge = lambda items, settings: asked(items, settings)[:len(items) - 1]
        folder = Folder(self, request(8), engine)
        folder.runner.advance()
        self.assertEqual((folder.runner.status.state, folder.runner.status.detail), (RunState.FAILED, '일부 장비의 판별 결과를 받지 못했습니다.'))
        self.assertEqual((folder.progress()['status'], folder.progress()['done'], folder.lines()), ('failed', 0, []))

    def test_the_day_of_a_judgment_is_koreas(self):
        moment = datetime(2026, 12, 13, 17, 30, tzinfo=timezone.utc)   # half past two in the morning of the 14th in Korea
        with patch.object(judge, 'datetime', wraps=datetime) as hands:
            hands.now.side_effect = lambda tz=None: moment.astimezone(tz) if tz else moment
            self.assertEqual(judge.today(), '2026-12-14')

    def test_the_id_of_a_result_line_is_the_sites_text_of_the_id(self):
        """The site's `String(e.id)`: a whole number a file wrote as 12.0 is "12"."""
        document = json.loads(request(2))
        document['items'][0]['id'], document['items'][1]['id'] = 12.0, 'a7'
        folder = Folder(self, json.dumps(document))
        folder.runner.advance()
        self.assertEqual([line['id'] for line in folder.lines()], ['12', 'a7'])


@unittest.skipUnless(WHY is None, WHY or 'maa required (.venv)')
class TheSliceAction(unittest.TestCase):
    class Tasker:
        def __init__(self):
            self.stopping, self.done = False, []

    class Context:
        def __init__(self):
            self.tasker = TheSliceAction.Tasker()

        def run_action_direct(self, kind, action):
            self.tasker.done.append(kind.name)

    def folder(self, text=None):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: [p.unlink() for p in (root / 'e7gear').iterdir()] and (root / 'e7gear').rmdir() and root.rmdir())
        (root / 'e7gear').mkdir()
        if text is not None:
            (root / 'e7gear' / 'request.json').write_text(text, encoding='utf-8')
        return root

    def action(self, root, engine):
        """The action as the agent makes it, its log in the folder of the test: a test writes nothing where it runs from."""
        return GearJudgeSlice(data_dir=root, log_path=root / 'eabmobile.log', engine=engine)

    def test_the_action_judges_slice_by_slice_and_stops_the_task_when_done(self):
        root, engine, context = self.folder(request(12)), FakeEngine(), self.Context()
        clock = Clock(step=1.0)
        action = GearJudgeSlice(data_dir=root, log_path=root / 'eabmobile.log', engine=engine, clock=clock)
        with patch.object(judge, 'SLICE_SECONDS', 1.5):
            self.assertIs(action.run(context, None), True)
            self.assertEqual((context.tasker.done, json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))['done']), ([], 8))
            for _ in range(10):
                if context.tasker.done:
                    break
                self.assertIs(action.run(context, None), True)
        self.assertEqual(context.tasker.done, ['StopTask'])
        self.assertEqual(len(engine.calls), 3)
        self.assertIn('COMPLETED TARGET_REACHED · 판별 12/12 · 보관 12 · 점수 미달 0 · 처분 0', (root / 'eabmobile.log').read_text(encoding='utf-8'))

    def test_slices_that_follow_at_once_are_one_judgment(self):
        """The host calls again the moment a slice returns: slices that follow at once are one judgment — one run from
        the first gear to the last, gone on with from where the last stopped."""
        root, engine, context = self.folder(request(12)), FakeEngine(), self.Context()
        clock = Clock(step=1.0)
        action = GearJudgeSlice(data_dir=root, log_path=root / 'eabmobile.log', engine=engine, clock=clock)
        runs = set()
        with patch.object(judge, 'SLICE_SECONDS', 1.5):
            for _ in range(10):
                if context.tasker.done:
                    break
                self.assertIs(action.run(context, None), True)
                runs.add(json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))['run'])
        self.assertEqual(context.tasker.done, ['StopTask'])
        self.assertEqual(len(engine.calls), 3)
        self.assertEqual(len(runs), 1)
        self.assertEqual(engine.ranges(), [[1, 4], [5, 8], [9, 12]])

    def test_a_runner_leftByATaskThatEndedBetweenTwoSlicesIsNotGoneOnWith(self):
        """A task that ended between two slices (a stop landing in the moment after a slice returned) leaves its runner
        going. The next task is another one: it begins a new judgment of the request on disk, with a run of its own,
        going on from what the files say — not with the earlier one's gears."""
        root, engine, context = self.folder(request(12)), FakeEngine(), self.Context()
        clock = Clock(step=1.0)
        action = GearJudgeSlice(data_dir=root, log_path=root / 'eabmobile.log', engine=engine, clock=clock)
        with patch.object(judge, 'SLICE_SECONDS', 0.0):
            self.assertIs(action.run(context, None), True)   # one chunk of four judged, and the task ends there
        first_run = json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))['run']
        self.assertEqual(engine.ranges(), [[1, 4]])
        (root / 'e7gear' / 'request.json').write_text(request(8, fingerprint='later'), encoding='utf-8')   # what the next task is asked of
        engine.place = 0
        clock.now += 61   # past the idle while (sixty seconds: v0.3.13's rule), in real seconds
        context = self.Context()
        with patch.object(judge, 'SLICE_SECONDS', 1.5):
            for _ in range(10):
                if context.tasker.done:
                    break
                self.assertIs(action.run(context, None), True)
        self.assertEqual(context.tasker.done, ['StopTask'])
        self.assertEqual(engine.ranges(), [[1, 4], [1, 4], [5, 8]])
        progress = json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))
        self.assertEqual((progress['fingerprint'], progress['total'], progress['status']), ('later', 8, 'done'))
        self.assertNotEqual(progress['run'], first_run)

    def test_the_same_box_askedOfAgainIsGoneOnWithFromWhatTheFilesSay(self):
        """The next task asking of the same box, the new runner finds what the earlier one wrote and judges the rest only."""
        root, engine, context = self.folder(request(12)), FakeEngine(), self.Context()
        clock = Clock(step=1.0)
        action = GearJudgeSlice(data_dir=root, log_path=root / 'eabmobile.log', engine=engine, clock=clock)
        with patch.object(judge, 'SLICE_SECONDS', 0.0):
            self.assertIs(action.run(context, None), True)
        first_run = json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))['run']
        clock.now += 61   # past the idle while (sixty seconds: v0.3.13's rule), in real seconds
        context = self.Context()
        with patch.object(judge, 'SLICE_SECONDS', 1.5):
            for _ in range(10):
                if context.tasker.done:
                    break
                self.assertIs(action.run(context, None), True)
        self.assertEqual(context.tasker.done, ['StopTask'])
        self.assertEqual(engine.ranges(), [[1, 4], [5, 8], [9, 12]])
        self.assertEqual([json.loads(line)['id'] for line in (root / 'e7gear' / 'results.jsonl').read_text(encoding='utf-8').split('\n') if line.strip()],
                         [str(n) for n in range(1, 13)])
        self.assertNotEqual(json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))['run'], first_run)

    def test_a_stop_is_seen_between_two_chunks(self):
        root, engine, context = self.folder(request(12)), FakeEngine(), self.Context()
        action = self.action(root, engine)
        with patch.object(judge, 'SLICE_SECONDS', 0.0):
            self.assertIs(action.run(context, None), True)
            context.tasker.stopping = True
            self.assertIs(action.run(context, None), True)
        self.assertEqual(len(engine.calls), 1)
        self.assertEqual(json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))['status'], 'cancelled')
        self.assertEqual(context.tasker.done, ['StopTask'])

    def test_no_request_fails_the_task_without_loading_the_engine(self):
        root, engine = self.folder(), FakeEngine()
        self.assertIs(self.action(root, engine).run(self.Context(), None), False)
        self.assertEqual(engine.calls, [])

    def test_a_request_that_cannot_be_read_fails_the_task(self):
        root = self.folder('{"version": 1, "grade": "champion", "items": []}')
        self.assertIs(self.action(root, FakeEngine()).run(self.Context(), None), False)

    def test_a_failed_judgment_fails_the_task_and_is_not_stopped_as_if_it_ended(self):
        root, context = self.folder(request(4)), self.Context()
        action = self.action(root, FakeEngine(error=ValueError('깨진 요청')))
        self.assertIs(action.run(context, None), False)
        self.assertEqual(context.tasker.done, [])
        self.assertEqual(json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))['status'], 'failed')

    def test_a_second_task_judges_the_request_it_is_given(self):
        """The action lives as long as the agent does: a judgment that ended is not handed back to the next task."""
        root, engine, context = self.folder(request(4)), FakeEngine(), self.Context()
        action = self.action(root, engine)
        self.assertIs(action.run(context, None), True)
        first_run = json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))['run']
        (root / 'e7gear' / 'request.json').write_text(request(6, fingerprint='next'), encoding='utf-8')
        engine.place = 0   # the fake counts places from the first gear of a box
        context = self.Context()
        self.assertIs(action.run(context, None), True)
        self.assertEqual(engine.ranges(), [[1, 4], [1, 4], [5, 6]])
        self.assertEqual(context.tasker.done, ['StopTask'])
        progress = json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))
        self.assertEqual(progress['total'], 6)
        self.assertNotEqual(progress['run'], first_run)   # the next task is a judgment of its own, not the last one gone on
        self.assertIsInstance(first_run, str)


class Statistics(unittest.TestCase):
    def test_the_status_counts_the_three_tabs(self):
        stats = GearJudgeStats(total=600)
        stats.keep, stats.below_score, stats.dispose = 455, 24, 121
        self.assertEqual(stats.judged, 600)
        from eabmobile.machine import RunStatus
        self.assertEqual(RunStatus('s', kind='gearjudge', stats=stats).summary(), 'IDLE - · 판별 600/600 · 보관 455 · 점수 미달 24 · 처분 121')


if __name__ == '__main__':
    unittest.main()
```

<!-- file: tests/test_vendor_e7gear.py -->
```python
"""tools/vendor_e7gear.py — what it takes out of the site's engine bundle and how it slims the one big data file. A
bundle small enough to read stands in for the real one (67.7 MB); the real one was vendored with the same code and
checked against the original engine (docs/SPECIFICATION.md / TEST_REPORT.md v0.3.12)."""
import hashlib, json, re, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import vendor_e7gear as vendor

WEB_API = '"""Browser-only bridge."""\nimport json\nfrom app.evaluator import evaluate_item\n'
EVALUATOR = 'from copy import deepcopy\nfrom .meta_targets import CATALOG\n\nRULES = {}\n'
META_TARGETS = 'import json\nfrom pathlib import Path\n\nDATA_PATH = Path(__file__).parent / "data" / "meta_targets.json"\n'


def profile(**fields):
    """A grade profile as the catalog carries it: what the engine reads and, round it, what it only displays."""
    row = {'p25': 100, 'p50': 120, 'p75': 142, 'target': 142, 'target_source': 'official_display', 'rta_rank_verified': True,
           'sample_count': 80, 'reference_range': {'source': 'official_display', 'lower': 142, 'upper': 158},
           'importance': 3, 'priority_source': 'x', 'tail_supplement_status': 'ok', 'range_scope': 'scope'}
    row.update(fields)
    return row


def catalog():
    """Two heroes, each a build with grade profiles of its own and one without."""
    def build(official_grade, profiles, **extra):
        return dict({'set_combination': '속도+속도', 'official': [{'grade': 'warlord', 'use_pct': 37.5}], 'official_grade': official_grade,
                     'key': 'k', 'sets': ['SpeedSet'], 'selection': {}, 'collection_status': 'ok', 'window_start': 'w', 'window_end': 'w',
                     'source_url': 'u', 'sample_assessment_weights': {}, 'sample_priority_basis': {}, 'sample_source': {'observed_at': 'o', 'junk': 1},
                     'status': 'ready', 'priority_source': 'official_rta_distribution', 'target_policy': 'official_grade_distribution_first_v1',
                     'sample_count': 80, 'assessment_weights': {'속도': 3}, 'target_values': {'속도': 142},
                     'stats': {'속도': profile(), '공격력%': profile()},
                     'official_targets': {'속도': {'source': 'official_display', 'target': 142, 'display_value': 142, 'quantile': .75,
                                               'display_bin': {'index': 2, 'lower_display_bound': 142, 'upper_display_bound': 158,
                                                               'tail_handling_unverified': False, 'junk': 1},
                                               'displayed_observation_count': 3216, 'grade': 'warlord', 'hero_code': 'c1', 'season': 's'}},
                     'official_distributions': {'속도': {'status': 'available', 'counts': [1] * 10, 'display_boundaries': list(range(11)),
                                                         'displayed_observation_count': 10, 'grade': 'warlord', 'scope': 'hero_grade_all_sets_and_artifacts',
                                                         'quantile': .75, 'display_bin': {'index': 2, 'lower_display_bound': 2, 'upper_display_bound': 3,
                                                                                         'tail_handling_unverified': False},
                                                         'hero_code': 'c1', 'season': 's'}},
                     'tail_supplements': {'속도': {'status': 'resolved_whole_sample', 'target': 142, 'display_ceiling': 142, 'used_sample_count': 80,
                                                   'minimum_samples': 30, 'target_source': 'official_display', 'official_weight': 1, 'resolved_weight': 1}},
                     'priority_basis': {'role': {'source': 's', 'applied_weights': {'속도': 2}, 'minimum_weights': {'속도': 2}, 'junk': 1},
                                        'prevalence_floor': {'raised': {'속도': 2}, 'policy': 'p'}, 'sample': {}},
                     'warnings': ['w']}, **extra, grade_profiles=profiles)
    with_profiles = build('warlord', {'warlord': {'official_grade': 'warlord', 'status': 'ready', 'priority_source': 'official_rta_distribution',
                                                  'target_policy': 'official_grade_distribution_first_v1', 'sample_count': 80,
                                                  'sample_source': {'observed_at': 'p', 'window_start': 'w', 'window_end': 'w', 'source_url': 'u'},
                                                  'assessment_weights': {'속도': 3}, 'target_values': {'속도': 142},
                                                  'stats': {'속도': profile()},
                                                  'official_targets': {'속도': {'source': 'official_display', 'target': 142, 'display_value': 142,
                                                                                'quantile': .75, 'display_bin': {'index': 2, 'lower_display_bound': 142,
                                                                                                                'upper_display_bound': 158,
                                                                                                                'tail_handling_unverified': False},
                                                                                'displayed_observation_count': 3216, 'grade': 'warlord', 'hero_code': 'c1'}},
                                                  'official_distributions': {'속도': {'status': 'available', 'counts': [1] * 10, 'display_boundaries': list(range(11)),
                                                                                      'displayed_observation_count': 10, 'grade': 'warlord',
                                                                                      'scope': 'hero_grade_all_sets_and_artifacts', 'quantile': .75,
                                                                                      'display_bin': {'index': 2, 'lower_display_bound': 2, 'upper_display_bound': 3,
                                                                                                      'tail_handling_unverified': False}}},
                                                  'tail_supplements': {'속도': {'status': 'resolved_whole_sample', 'target': 142, 'display_ceiling': 142,
                                                                                'used_sample_count': 80, 'minimum_samples': 30, 'target_source': 'official_display'}}}},
                          official_targets={'속도': {'source': 'official_display', 'target': 99}},     # copied, then thrown away
                          official_distributions={'속도': {'status': 'stale'}}, tail_supplements={'속도': {'status': 'stale'}}, target_policy='stale')
    without = build(None, {})
    hero = {'name': '영웅', 'code': 'c1', 'english_name': 'Hero', 'reference_only': False, 'observed_at': 'o', 'base_stats': {'속도': 100},
            'usage': [{'grade': 'warlord', 'pick_pct': 1, 'win_pct': 2, 'ban_pct': 3, 'set_data_status': 'x', 'set_data_notice': 'y'}],
            'official_priorities': {'warlord': {'available': True, 'status': 'x', 'stats': {'속도': {'relative_concentration': 1.5, 'weights': {}, 'counts': []}}}},
            'grade_profiles': {'warlord': {}}, 'fetch_failure': None, 'collection_status': 'ok', 'sample_source': {}, 'priority_notice': 'n',
            'sources': {}, 'official_source': {}, 'builds': [with_profiles, without]}
    return {'schema_version': 1, 'target_policy': 'p', 'observed_at': 'o', 'patch': 'x', 'sources': {'fribbels': {'url': 'u'}, 'official': {'url': 'u2'}},
            'refresh_id': 'r', 'collection': {}, 'heroes': {'c1': hero, 'c2': dict(hero, name='둘')}}


def bundle():
    return {'schema_version': 1, 'files': {
        'web_api.py': WEB_API, 'app/__init__.py': '', 'app/evaluator.py': EVALUATOR, 'app/meta_targets.py': META_TARGETS,
        'app/data/meta_targets.json': json.dumps(catalog(), ensure_ascii=False), 'app/data/rules.json': '{"builds": []}',
        'assets/index-abc.js': 'alert(1)', 'assets/heroes/c1.png': 'not really', 'vendor/pyodide.js': 'x',
        'index.html': '<html>', 'README.md': '# site', 'scripts/build.py': 'print(1)', 'deploy.py': 'print(2)'}}


class TheSlimmedCatalog(unittest.TestCase):
    def setUp(self):
        self.slim = vendor.slim(catalog())

    def test_the_heroes_keep_their_order_and_what_the_engine_reads_of_them(self):
        self.assertEqual(list(self.slim['heroes']), ['c1', 'c2'])
        hero = self.slim['heroes']['c1']
        self.assertEqual(sorted(hero), ['base_stats', 'builds', 'code', 'english_name', 'name', 'observed_at', 'official_priorities', 'reference_only', 'usage'])
        self.assertEqual(hero['usage'], [{'grade': 'warlord', 'pick_pct': 1, 'win_pct': 2, 'ban_pct': 3}])
        self.assertEqual(hero['official_priorities'], {'warlord': {'stats': {'속도': {'relative_concentration': 1.5}}}})
        self.assertEqual((self.slim['target_policy'], self.slim['sources']), ('p', {'fribbels': {'url': 'u'}, 'official': {'url': 'u2'}}))
        self.assertNotIn('refresh_id', self.slim)

    def test_a_build_keeps_what_is_read_directly_and_what_its_profile_does_not_bring(self):
        with_profiles, without = self.slim['heroes']['c1']['builds']
        self.assertEqual((with_profiles['set_combination'], with_profiles['official'], with_profiles['official_grade'], with_profiles['warnings']),
                         ('속도+속도', [{'grade': 'warlord', 'use_pct': 37.5}], 'warlord', ['w']))
        for unread in ('key', 'sets', 'selection', 'collection_status', 'window_start', 'window_end', 'source_url', 'sample_assessment_weights',
                       'sample_priority_basis'):
            self.assertNotIn(unread, with_profiles, unread)
        self.assertEqual(with_profiles['sample_source'], {'observed_at': 'o'})
        self.assertEqual(with_profiles['priority_basis'], {'role': {'source': 's', 'applied_weights': {'속도': 2}, 'minimum_weights': {'속도': 2}},
                                                           'prevalence_floor': {'raised': {'속도': 2}}})
        self.assertEqual((with_profiles['assessment_weights'], with_profiles['target_values'], with_profiles['status']), ({'속도': 3}, {'속도': 142}, 'ready'))
        # apply_priority_cap looks at these two before anything else
        self.assertEqual((with_profiles['priority_source'], with_profiles['sample_count']), ('official_rta_distribution', 80))
        profile = with_profiles['grade_profiles']['warlord']
        self.assertEqual((profile['priority_source'], profile['sample_count']), ('official_rta_distribution', 80))
        self.assertNotIn('sample_source', profile)   # of a build's: the engine reads it of a build only

    def test_what_a_grade_profile_replaces_is_dropped_at_the_build_but_kept_where_there_is_no_profile(self):
        """`_effective_reference` copies a build and throws these four away when the build has grade profiles: there they
        are never read. A build without profiles stands in for one, and there they are what is read."""
        with_profiles, without = self.slim['heroes']['c1']['builds']
        for key in ('official_targets', 'official_distributions', 'tail_supplements', 'target_policy'):
            self.assertNotIn(key, with_profiles, key)
            self.assertIn(key, without, key)
        # what a profile may fail to bring stays where the build had it, slimmed like a profile's
        self.assertEqual(sorted(with_profiles['stats']['속도']), ['p25', 'p50', 'p75', 'reference_range', 'rta_rank_verified', 'sample_count', 'target', 'target_source'])
        self.assertIn('stats', without)
        self.assertEqual(with_profiles['grade_profiles']['warlord']['official_targets']['속도']['target'], 142)

    def test_a_stat_keeps_its_numbers_and_loses_what_is_only_shown(self):
        row = self.slim['heroes']['c1']['builds'][0]['grade_profiles']['warlord']['stats']['속도']
        self.assertEqual(row, {'p25': 100, 'p50': 120, 'p75': 142, 'target': 142, 'target_source': 'official_display', 'rta_rank_verified': True,
                               'sample_count': 80, 'reference_range': {'source': 'official_display', 'lower': 142, 'upper': 158}})

    def test_an_official_target_a_histogram_and_a_tail_keep_what_is_checked(self):
        profile = self.slim['heroes']['c1']['builds'][0]['grade_profiles']['warlord']
        self.assertEqual(profile['official_targets']['속도'], {'source': 'official_display', 'target': 142, 'display_value': 142, 'quantile': .75,
                                                               'display_bin': {'index': 2, 'lower_display_bound': 142, 'upper_display_bound': 158,
                                                                               'tail_handling_unverified': False},
                                                               'displayed_observation_count': 3216, 'grade': 'warlord'})
        histogram = profile['official_distributions']['속도']
        self.assertEqual((histogram['counts'], histogram['display_boundaries'], histogram['scope'], sorted(histogram)),
                         ([1] * 10, list(range(11)), 'hero_grade_all_sets_and_artifacts',
                          ['counts', 'display_bin', 'display_boundaries', 'displayed_observation_count', 'grade', 'quantile', 'scope', 'status']))
        # target_source is read (official_display_target): the list written from the code alone had lost it
        self.assertEqual(profile['tail_supplements']['속도'], {'status': 'resolved_whole_sample', 'target': 142, 'display_ceiling': 142,
                                                             'used_sample_count': 80, 'minimum_samples': 30, 'target_source': 'official_display'})

    def test_the_original_is_not_changed(self):
        original = catalog()
        vendor.slim(original)
        self.assertIn('grade_profiles', original['heroes']['c1'])
        self.assertIn('refresh_id', original)


class TakingTheBundle(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: [p.unlink() for p in self.root.rglob('*') if p.is_file()] and [d.rmdir() for d in sorted(self.root.rglob('*'), reverse=True) if d.is_dir()] and self.root.rmdir())
        self.bundle_file = self.root / 'bundle.json'
        self.bundle_file.write_text(json.dumps(bundle(), ensure_ascii=False), encoding='utf-8')
        self.out = self.root / 'vendor'
        self.provenance = vendor.take(self.bundle_file, self.out, {'repository': 'E7gear/e7gear.github.io', 'commit': 'fcbf1da259', 'deployed_at': '2026-12-13 04:06 UTC'})

    def test_the_code_is_copied_letter_for_letter(self):
        self.assertEqual((self.out / 'web_api.py').read_text(encoding='utf-8'), WEB_API)
        self.assertEqual((self.out / 'app' / 'evaluator.py').read_text(encoding='utf-8'), EVALUATOR)
        self.assertEqual((self.out / 'app' / '__init__.py').read_text(encoding='utf-8'), '')

    def test_nothing_but_the_code_and_the_data_is_taken(self):
        taken = sorted(str(path.relative_to(self.out)) for path in self.out.rglob('*') if path.is_file())
        self.assertEqual(taken, ['NOTICE.md', 'app/__init__.py', 'app/data/meta_targets.json', 'app/data/rules.json', 'app/evaluator.py',
                                 'app/meta_targets.py', 'provenance.json', 'web_api.py'])

    def test_the_small_data_files_are_copied_as_they_are(self):
        self.assertEqual((self.out / 'app' / 'data' / 'rules.json').read_text(encoding='utf-8'), '{"builds": []}')

    def test_the_catalog_is_the_slimmed_one(self):
        slim = json.loads((self.out / 'app' / 'data' / 'meta_targets.json').read_text(encoding='utf-8'))
        self.assertNotIn('refresh_id', slim)
        self.assertEqual(slim, vendor.slim(catalog()))

    def test_every_file_is_listed_with_its_hash_and_its_kind(self):
        files = self.provenance['files']
        self.assertEqual(sorted(files), ['app/__init__.py', 'app/data/meta_targets.json', 'app/data/rules.json', 'app/evaluator.py', 'app/meta_targets.py', 'web_api.py'])
        for name, entry in files.items():
            data = (self.out / name).read_bytes()
            self.assertEqual((entry['sha256'], entry['bytes']), (hashlib.sha256(data).hexdigest(), len(data)), name)
        self.assertEqual({name: entry['kind'] for name, entry in files.items()},
                         {'app/__init__.py': 'code', 'app/evaluator.py': 'code', 'app/meta_targets.py': 'code', 'web_api.py': 'code',
                          'app/data/rules.json': 'data', 'app/data/meta_targets.json': 'data-slimmed'})

    def test_the_source_is_named(self):
        raw = self.bundle_file.read_bytes()
        self.assertEqual(self.provenance['source'], {'repository': 'E7gear/e7gear.github.io', 'commit': 'fcbf1da259', 'deployed_at': '2026-12-13 04:06 UTC',
                                                     'bundle_bytes': len(raw), 'bundle_sha256': hashlib.sha256(raw).hexdigest()})
        original, slim = len(bundle()['files']['app/data/meta_targets.json'].encode()), (self.out / 'app' / 'data' / 'meta_targets.json').stat().st_size
        self.assertEqual(self.provenance['catalog'], {'original_bytes': original, 'slim_bytes': slim})

    def test_the_notice_names_the_maker_and_where_the_permission_comes_from(self):
        notice = (self.out / 'NOTICE.md').read_text(encoding='utf-8')
        self.assertIn('E7gear/e7gear.github.io', notice)
        self.assertIn('fcbf1da259', notice)
        self.assertIn('Jaeones', notice)
        self.assertIn('2026-12-13', notice)
        self.assertIn('LICENSE', notice)
        self.assertIn(vendor.PERMISSION, notice)
        self.assertIn('만든이의 허락', notice)
        self.assertNotIn('프로젝트의 LICENSE는 이 폴더의 코드와 자료에 적용되지 않는다.', '')

    def test_what_an_earlier_vendoring_left_and_this_one_does_not_bring_is_removed(self):
        stale = [self.out / 'app' / 'gone.py', self.out / 'gone.txt', self.out / 'app' / 'data' / 'gone.json']
        for path in stale:
            path.write_text('stale', encoding='utf-8')
        vendor.take(self.bundle_file, self.out, {'repository': 'E7gear/e7gear.github.io', 'commit': 'fcbf1da259', 'deployed_at': '2026-12-13 04:06 UTC'})
        self.assertEqual([path.exists() for path in stale], [False, False, False])
        self.assertEqual((self.out / 'web_api.py').read_text(encoding='utf-8'), WEB_API)

    def test_a_bundle_that_is_not_the_sites_shape_is_refused(self):
        for broken in ({'files': {}}, {'schema_version': 2, 'files': {'web_api.py': ''}}, {'schema_version': 1, 'files': {'x.txt': ''}},
                       {'schema_version': 1, 'files': {'app/data/meta_targets.json': '{"heroes": "x"}'}}):
            with self.subTest(broken), self.assertRaises(vendor.VendorError):
                vendor.take(_write(self.root, 'bad.json', broken), self.root / 'elsewhere', {'repository': 'r'})


def _write(root, name, document):
    path = root / name
    path.write_text(json.dumps(document), encoding='utf-8')
    return path


class TheVendoredEngineInTheRepository(unittest.TestCase):
    """What the repository holds under e7gear/vendor is what provenance.json names — byte for byte, CRLF line endings
    included. (v0.3.15: the repository's `* text=auto` turned nineteen of the maker's files to LF in git's index the
    day they were first committed; the working copy kept the bytes, so nothing showed.)"""
    VENDOR = Path('resource-project/agent/eabmobile/e7gear/vendor')
    KEPT = re.compile(r'(?m)^\s*resource-project/agent/eabmobile/e7gear/vendor/\*\*\s+-text\s*$')

    def setUp(self):
        self.repo = Path(__file__).resolve().parents[1]
        self.vendor = self.repo / self.VENDOR
        self.provenance = json.loads((self.vendor / 'provenance.json').read_text(encoding='utf-8'))

    def test_every_file_is_what_the_provenance_names_and_nothing_else_is_there(self):
        for name, entry in self.provenance['files'].items():
            data = (self.vendor / name).read_bytes()
            self.assertEqual((entry['sha256'], entry['bytes']), (hashlib.sha256(data).hexdigest(), len(data)), name)
        held = sorted(str(path.relative_to(self.vendor)) for path in self.vendor.rglob('*') if path.is_file() and '__pycache__' not in path.parts)
        self.assertEqual(held, sorted([*self.provenance['files'], 'provenance.json', 'NOTICE.md']))

    def test_git_keeps_them_as_they_are(self):
        self.assertRegex((self.repo / '.gitattributes').read_text(encoding='utf-8'), self.KEPT)
        try:                                     # an exported copy without git has no index to ask
            listed = subprocess.run(['git', 'ls-files', '--eol', '-z', '--', str(self.VENDOR)], cwd=self.repo, capture_output=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            return
        fields = listed.split(b'\0')                                  # "i/<eol> w/<eol> attr/<attrs>\0<path>\0…"
        for info, path in zip(fields[0::2], fields[1::2]):
            index, tree = info.split()[:2]
            self.assertEqual(index[2:], tree[2:], path.decode())        # the index holds what the working copy holds


if __name__ == '__main__':
    unittest.main()
```

<!-- file: tests/maaengine/test_gearjudge.py -->
```python
"""End to end on the real engine: the shipped GearJudge task — the pipeline node that loops into itself, GearJudgeSlice
with the vendored e7gear engine — the request the gear tab writes and the files the tab reads back. Nothing is pressed:
the judgment of the gear box does not touch the game."""
import json, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests' / 'maaengine')); sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
try:
    import numpy as np
    from harness import DATA, Engine, background
    from eabmobile.e7gear import runner as judge
    from eabmobile.e7gear.runner import settle, to_engine_item
    from eabmobile.maa.action import GearJudgeSlice
    WHY = None if DATA.exists() else 'run tools/convert_templates.py first'
except ImportError as exc:
    np = None; WHY = str(exc)

SLOTS = [('Weapon', 'Attack', 500), ('Helmet', 'Health', 2970), ('Armor', 'Defense', 602),
         ('Necklace', 'AttackPercent', 60), ('Ring', 'EffectivenessPercent', 60), ('Boots', 'Speed', 45)]
SETS = ['SpeedSet', 'AttackSet', 'CriticalSet', 'HitSet', 'ResistSet', 'DestructionSet', 'HealthSet', 'PenetrationSet']


def gear(n, **fields):
    """A legendary (every fifth a heroic) gear of the box as this app writes it; +15 unless told otherwise."""
    slot, main, value = SLOTS[n % 6]
    subs = [{'type': 'CriticalHitChancePercent', 'value': 3 + n % 20}, {'type': 'AttackPercent', 'value': 4 + n % 5},
            {'type': 'HealthPercent', 'value': 4 + (n + 1) % 5}]
    if slot != 'Boots':   # speed is a boot's main option only
        subs.insert(0, {'type': 'Speed', 'value': 2 + n % 23})
    item = {'gear': slot, 'rank': 'Heroic' if n % 5 == 0 else 'Epic', 'set': SETS[n % len(SETS)], 'level': 85, 'enhance': 15,
            'id': n + 1, 'main': {'type': main, 'value': value}, 'substats': subs[:3 + n % 2]}
    item.update(fields)
    return item


@unittest.skipUnless(np is not None and WHY is None, WHY or '.venv with maafw and numpy required')
class GearJudgeEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.engine = Engine(background())
        self.engine.resource.register_custom_action('GearJudgeSlice', GearJudgeSlice(data_dir=self.root, log_path=self.root / 'eabmobile.log'))
        self.folder = self.root / 'e7gear'
        self.log = self.root / 'eabmobile.log'

    def ask(self, items, grade='warlord', fresh=False):
        """What the gear tab writes before it starts the task."""
        self.folder.mkdir(exist_ok=True)
        asked = {'version': 1, 'grade': grade, 'fingerprint': 'f' * 64, 'items': items}
        if fresh:
            asked['fresh'] = True
        (self.folder / 'request.json').write_text(json.dumps(asked, ensure_ascii=False), encoding='utf-8')

    def progress(self):
        path = self.folder / 'progress.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None

    def lines(self):
        path = self.folder / 'results.jsonl'
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []

    def run_by_itself(self):
        """The task ends without anybody's help. A watchdog stops it after a minute and the test fails if it had to:
        a task that loops into itself must never be one that only a stop can end."""
        fired = []
        watchdog = threading.Timer(60, lambda: (fired.append(True), self.engine.tasker.post_stop()))
        watchdog.daemon = True
        watchdog.start()
        try:
            detail = self.engine.run('GearJudgeSlice')
        finally:
            watchdog.cancel()
        self.assertEqual(fired, [], '과업이 저절로 끝나지 않아 감시 개가 멈췄다')
        return detail

    def what_the_site_would_say(self, items, grade='warlord'):
        """The same gears asked of the engine the way the site does and sorted by its script: an oracle of its own."""
        engine = judge.Engine()
        answers = []
        for at in range(0, len(items), 4):
            answers += engine.judge([to_engine_item(item) for item in items[at:at + 4]], {'rta_target_grade': grade, 'hero_specs': engine.profiles()})
        return [dict(settle(item, answer), id=str(item['id'])) for item, answer in zip(items, answers)]

    def test_the_task_judges_the_box_and_ends_by_itself_without_a_tap(self):
        items = [gear(n) for n in range(8)] + [gear(100, level=44), gear(101, level=0)]
        self.ask(items)
        detail = self.run_by_itself()
        self.assertTrue(detail.status.succeeded, detail.status)
        self.assertEqual(self.engine.device.inputs, [])
        self.assertEqual((self.progress()['status'], self.progress()['total'], self.progress()['done']), ('done', 8, 8))
        self.assertEqual(self.lines(), self.what_the_site_would_say(items[:8]))
        self.assertIn('[EAB] COMPLETED TARGET_REACHED · 판별 8/8', self.log.read_text(encoding='utf-8'))

    def test_the_grade_of_the_request_is_judged(self):
        items = [gear(n) for n in range(6)]
        self.ask(items, grade='legend')
        self.assertTrue(self.run_by_itself().status.succeeded)
        self.assertEqual(self.lines(), self.what_the_site_would_say(items, 'legend'))

    def test_a_stop_ends_the_judgment_and_keeps_what_was_done(self):
        self.ask([gear(n) for n in range(400)])
        job = self.engine.tasker.post_task('GearJudgeSlice', [])
        until = time.monotonic() + 30
        while time.monotonic() < until and not (self.progress() and self.progress()['done'] >= 8):
            time.sleep(0.005)
        self.assertTrue(self.engine.tasker.post_stop().wait().succeeded)
        job.wait()
        progress = self.progress()
        self.assertEqual(progress['status'], 'cancelled')
        self.assertGreaterEqual(progress['done'], 8); self.assertLess(progress['done'], 400)
        lines = self.lines()
        self.assertEqual(len(lines), progress['done'])
        time.sleep(0.3)
        self.assertEqual(len(self.lines()), len(lines))   # nothing is judged after the stop
        self.assertFalse(self.engine.tasker.running)
        self.assertIn('[EAB] CANCELLED USER_STOP · 판별', self.log.read_text(encoding='utf-8'))

    def test_slice_boundaries_re_enter_through_the_pipeline(self):
        """Every slice hands control back to the host, which calls again through `next`: a slice per chunk still judges all."""
        self.ask([gear(n) for n in range(24)])
        with patch.object(judge, 'SLICE_SECONDS', 0.0):
            detail = self.run_by_itself()
        self.assertTrue(detail.status.succeeded)
        self.assertEqual((self.progress()['done'], len(self.lines())), (24, 24))

    def test_a_box_judged_today_is_given_back_without_asking_the_engine(self):
        self.ask([gear(n) for n in range(8)])
        self.assertTrue(self.run_by_itself().status.succeeded)
        before = self.lines()
        with patch.object(judge.default_engine(), 'judge', side_effect=AssertionError('the engine was asked again')):
            self.assertTrue(self.run_by_itself().status.succeeded)
        self.assertEqual(self.lines(), before)

    def test_asking_to_judge_again_judges_again_today(self):
        items = [gear(n) for n in range(8)]
        self.ask(items)
        self.assertTrue(self.run_by_itself().status.succeeded)
        before = self.lines()
        self.ask(items, fresh=True)   # the day's answer is still on disk, and it is not to be given back
        real, asked = judge.default_engine().judge, []
        with patch.object(judge.default_engine(), 'judge', side_effect=lambda chunk, settings: asked.append(len(chunk)) or real(chunk, settings)):
            self.assertTrue(self.run_by_itself().status.succeeded)
        self.assertEqual(asked, [4, 4])
        self.assertEqual(self.lines(), before)

    def test_a_judgment_cut_off_goes_on_from_where_it_stopped(self):
        """The agent died after four gears (its progress still says running): the next run judges the other twelve only."""
        items = [gear(n) for n in range(16)]
        self.ask(items)
        self.folder.mkdir(exist_ok=True)
        (self.folder / 'progress.json').write_text(json.dumps({'version': 1, 'fingerprint': 'f' * 64, 'grade': 'warlord', 'judged_on': judge.today(),
                                                               'total': 16, 'done': 4, 'status': 'running'}), encoding='utf-8')
        (self.folder / 'results.jsonl').write_text(''.join(json.dumps(line) + '\n' for line in self.what_the_site_would_say(items[:4])), encoding='utf-8')
        real, asked = judge.default_engine().judge, []
        with patch.object(judge.default_engine(), 'judge', side_effect=lambda chunk, settings: asked.append(len(chunk)) or real(chunk, settings)):
            self.assertTrue(self.run_by_itself().status.succeeded)
        self.assertEqual(asked, [4, 4, 4])
        self.assertEqual(self.lines(), self.what_the_site_would_say(items))

    def test_a_request_that_is_not_what_the_tab_writes_fails_the_task(self):
        self.ask([gear(0)])
        (self.folder / 'request.json').write_text('{"version": 1, "grade": "champion", "items": [1]}', encoding='utf-8')
        detail = self.run_by_itself()   # a task that fails ends too: it is not left looping into itself
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.inputs, [])


if __name__ == '__main__':
    unittest.main()
```

<!-- file: tests/test_slice_sessions.py -->
```python
"""The sessions of the slices (agent/eabmobile/maa/action.py: `ScriptSlice`, the shape of the shop, the exploration,
the event and the penguin nest): a script is one action and keeps its session across the host's calls — but only while
the task that runs it goes on. The host calls again the moment a slice returns; a session not called for
`IDLE_SECONDS` was left by a task that ended between two slices (a stop landing in the moment after one returned),
and the next task begins a session of its own."""
import sys, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'resource-project' / 'agent'))
try:
    from eabmobile.maa.action import IDLE_SECONDS, ScriptSlice
    from eabmobile.machine import RunState
    WHY = None
except ImportError as exc:   # the engine's Python package is not here: these tests wait for it
    ScriptSlice, IDLE_SECONDS, RunState, WHY = object, 0.0, None, str(exc)


class Session:
    """A session that goes on for two slices and ends on the third."""

    def __init__(self):
        self.calls = 0
        self.status = SimpleNamespace(summary=lambda: 'COMPLETED · 가짜 2회', state=RunState.COMPLETED)

    @property
    def terminal(self):
        return self.calls >= 3

    def advance(self):
        self.calls += 1
        return not self.terminal


class Adapter:
    def bind(self, *bindings):
        self.bindings = bindings


class Context:
    class tasker:
        controller, stopping = object(), False

    def __init__(self):
        self.done = []

    def run_recognition_direct(self, *args):
        return None

    def run_action_direct(self, kind, do):
        self.done.append(kind.name)


class AScript(ScriptSlice):
    """The shape of every script's slice, with nothing of a device or a journal in it."""

    def __init__(self):
        super().__init__()
        self.sessions, self.lines = [], []

    def _start(self, context, argv):
        self._device, self._perception = Adapter(), Adapter()
        self.sessions.append(Session())
        self._runner = self.sessions[-1]

    def _log(self, line):
        self.lines.append(line)


@unittest.skipUnless(WHY is None, WHY or 'maa required (.venv)')
class TheSessionsOfSlices(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        clock = patch('time.monotonic', lambda: self.now[0])
        clock.start()
        self.addCleanup(clock.stop)
        self.action = AScript()

    def test_slices_that_follow_at_once_are_one_session(self):
        context = Context()
        for _ in range(3):
            self.assertIs(self.action.run(context, None), True)
        self.assertEqual((len(self.action.sessions), self.action.sessions[0].calls, context.done), (1, 3, ['StopTask']))

    def test_a_session_called_again_within_the_idle_while_is_the_same(self):
        # the while is sixty seconds (v0.3.13's choice): in real seconds, not as a multiple of the constant — a
        # constant of forever would then pass here too (v0.3.14 found the tests tied to the constant that way)
        self.assertEqual(IDLE_SECONDS, 60.0)
        context = Context()
        self.assertIs(self.action.run(context, None), True)
        self.now[0] += 59
        self.assertIs(self.action.run(context, None), True)
        self.assertEqual((len(self.action.sessions), self.action.sessions[0].calls), (1, 2))

    def test_a_session_left_by_a_task_that_ended_between_two_slices_is_not_gone_on_with(self):
        """The task that ran the first slice ended there, and a long while after it another task begins: it begins a
        session of its own (the settings it was asked with, from its first step) — the earlier one's is not gone on with."""
        context = Context()
        self.assertIs(self.action.run(context, None), True)
        self.now[0] += 61
        self.assertIs(self.action.run(Context(), None), True)
        self.assertEqual([session.calls for session in self.action.sessions], [1, 1])

    def test_a_session_that_ended_is_handed_to_no_task_whatever_the_while(self):
        context = Context()
        for _ in range(3):
            self.action.run(context, None)
        self.now[0] += 1
        self.assertIs(self.action.run(Context(), None), True)
        self.assertEqual([session.calls for session in self.action.sessions], [3, 1])


if __name__ == '__main__':
    unittest.main()
```
