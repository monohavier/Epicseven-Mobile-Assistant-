# 참조 및 라이선스

2026-11-27에 GitHub에서 직접 확인한 값이다. `upstream.lock`이 빌드에 쓰는 고정값이다.

| 프로젝트 | 저장소 | 확인한 버전 | 라이선스 |
|---|---|---|---|
| EAB | https://github.com/pelierze/EAB | 감사 때 `2dff89ccbf78ba8c9bb49fddc33f55f0a98cad85` (v1.7.8, 2026-11-16). v0.3.10(2026-12-13)에 `f611afa5c0369e688421bc9ecaee20bd2f362312` (v1.8.6, 2026-12-12)까지 다시 읽었다: 이벤트 봇(v1.8.0–v1.8.3)과 차원탐사 수정(v1.7.9)을 옮겼다. v0.3.14(2026-12-30)에 **EAB v1.9.2**(`b5f2d99`, 2026-12-27)을 읽어 장비 추출을 모두 다시 썼다 — 아래. 같은 날 v1.8.6→v1.9.2 사이의 장비 외 변경(이벤트 v1.8.11·v1.8.12, 상점 v1.8.11, 차원탐사 v1.9.0·v1.9.2)도 읽어 이벤트·상점의 것을 포트에 옮겼다(설계 §10) | GPL-3.0-only |
| Fribbels Epic 7 Gear Optimizer | https://github.com/fribbels/Fribbels-Epic-7-Optimizer | 2026-12-13에 읽음(저장소 복제본, 커밋 고정 없음) | **라이선스 없음** — 루트에 `LICENSE`가 없고 GitHub 분류도 없다. 코드도 데이터 파일(`herodata.json` 등)도 가져오지 않았다. 장비 탭은 이 저장소의 코드이고, Fribbels에서 읽은 것은 **저장 파일의 꼴**(`{"heroes":[…],"items":[…]}`, 스캐너의 `gear.txt`)과 `StatCalculator.java`·`enums/Set.java`에 적힌 **게임의 세트 보너스 수치**(공개된 사실)뿐이다. 같은 날 GitHub에서 찾아 본 다른 옵티마이저([Sod3n/e7-gear](https://github.com/Sod3n/e7-gear) MIT, [E7 Forge](https://github.com/Mystic7AuDJa/e7-forge) GPL-3.0-or-later 등)에서도 코드를 가져오지 않았다 |
| e7gear (에픽세븐 장비 연구소) | https://github.com/E7gear/e7gear.github.io → https://e7gear.github.io/ | 2026-12-13에 읽음: 2026-12-11 배포 `31a1277889ce22ba952f2ba22f6291300bcf5441`와 그 날 04:06 UTC 배포 `fcbf1da259`(현재 `main`; 조직 `E7gear`의 공개 저장소는 이것 하나, 만든이 `Jaeones`) | **라이선스 없음** — 저장소 설명이 "빌드 결과물만 배포"이고 GitHub 분류도 없으며 `LICENSE`도 없다. 빌드용 소스 트리(빌드 설정·원본 JS·소스 맵)는 없다. **다만 판별 엔진의 파이썬 소스 27파일(7,054줄)과 API 중계 `web_api.py`는 `engine-bundle.json` 안에 글자 그대로 있고**, 기준 데이터 11파일(61.7MB)도 그 안에 있다. 사이트는 GitHub Pages라 서버가 없고 이 엔진을 브라우저의 Pyodide로 돌린다. 프론트엔드에 남은 `/api/*` 호출로 보아 만든이가 로컬에서 돌리는 서버 프로그램이 있지만 그것은 공개되지 않았다. v0.3.11(사용자: "… 이게 자동으로 장비 처분하는 깃허브거든? 이 코드도 추가하자"): **게임 안에서 파는 도구가 아니다** — 화면 캡처·직접 입력·옵티마이저 파일을 받아 보관·점수 미달·처분 목록을 주는 판별 사이트이고, 바닥글에 "실제 강화·판매는 게임에서 직접 결정하세요."라고 쓰여 있다. **코드도 자료도 가져오지 않았다** — 소스가 공개되어 있어도 라이선스가 없으면 저작자의 허락 없이는 가져올 수 없다. v0.3.11까지는 코드도 자료도 가져오지 않았고, 읽은 것은 사이트가 옵티마이저 파일을 받는 조건(32MB 이하, `items` 배열, 주 옵션은 부위가 받는 것, 부옵션 넷 이하·겹침 없음 등)뿐이었으며 장비 탭의 직접 추가 규칙에 그 사실만 썼다. 이 앱이 내보낸 파일이 실제 사이트의 "옵티마이저 파일로 일괄 판별"에 들어가는지도 확인했다(`docs/TEST_REPORT.md` v0.3.11 절). **v0.3.12(사용자: "이 코드도 추가하자", 허락에 대해: "만든이가 포팅해달라고 부탁해서 하고있는건데 … 그냥 공적으로 게임에서 널리 사용되라고 만든거지"): 판별 엔진을 앱 안에서 돌린다.** 허락은 만든이의 것으로, 프로젝트 소유자가 2026-12-13에 확인했다. `resource-project/agent/eabmobile/e7gear/vendor/`에 **코드 27파일을 한 글자도 바꾸지 않고** 두었고(파일마다 sha256은 `provenance.json`에 있고 `tests/test_e7gear_engine.py`가 대조한다), 기준 데이터는 11파일 21.3MB — `app/data/meta_targets.json`만 엔진이 읽는 칸으로 줄였다(59,937,217 → 19,466,150바이트; 결과가 같음을 원본 엔진과 대조). 출처·허락·저작권은 같은 폴더의 `NOTICE.md`에 적었다. 가져오지 않은 것은 사이트의 자바스크립트(목록·검색·필터·정렬의 뜻은 자료로 읽어 Kotlin으로 다시 썼다), 영웅 초상·장비 아이콘, 판별 엔진이 아니라 사이트 화면에 속한 기능(영웅 자동 세팅, 목표 스펙 계산, 단일 장비 판별, 판별 설정, 판별 기록)이다. 저장소에 `LICENSE` 파일이 없으니 만든이가 하나 두면 좋겠다(허락이 있으므로 이 앱의 배포를 막는 것은 아니다). 사이트가 Fribbels의 그림을 그대로 싣는다는 적시가 그 저장소의 `SOURCES.md`에 있다 |
| MaaFwApp (호스트) | https://github.com/Aliothmoon/MaaFwApp | `1736e50deef562dc7bc0addf7c232a64897b55ac` (main, 2026-11-24) | AGPL-3.0 |
| MaaFramework | https://github.com/MaaXYZ/MaaFramework | v5.16.1 (2026-11-13), 최신 안정 | LGPL-3.0 |
| MaaAgentCoreAndroid | https://github.com/Aliothmoon/MaaAgentCoreAndroid | `3.13.15-maafw5.16.1` (CPython 3.13.15, NumPy 2.3.2) | **자체 라이선스 명시 없음** — `LICENSE` 파일이 없고 README에는 구성 요소 목록만 있다(CPython PSF, MaaFramework LGPL-3.0, StrEnum MIT). 2026-11-29 확인 |
| Shizuku | https://github.com/RikkaApps/Shizuku | v13.6.0 (2025-05-25) — 에뮬레이터 검증 때만 adb로 설치·실행. 호스트 APK가 `assets/shizuku.apk`로 따로 싣는다 | 저장소 고지 확인 필요 |
| MaaCommonAssets (OCR 모델) | https://github.com/MaaXYZ/MaaCommonAssets | `dabcd4681ac990dc4361de26416d986abd80e4aa` (2026-07-02), `OCR/ppocr_v4` | MIT (저장소). 모델은 PaddleOCR PP-OCRv4, Apache-2.0 |
| 한국어 OCR 인식 모델 | https://github.com/RapidAI/RapidOCR (v3.9.2) `onnx/PP-OCRv4/rec/korean_PP-OCRv4_rec_mobile.onnx`. EAB 고정 커밋의 `assets/ocr/`에서 받는다 | SHA-256 `ab151ba9…ad7426` (`OCR_KO_REC_*`) | Apache-2.0 (PaddleOCR 모델, RapidOCR). 고지 `LICENSE-PaddleOCR.txt`, `LICENSE-RapidOCR.txt` |
| PaddleOCR 한국어 사전 | https://github.com/PaddlePaddle/PaddleOCR `ppocr/utils/dict/korean_dict.txt` | 태그 `v2.7.0`, SHA-256 `aa1fdc8a…0b0a20` (`OCR_KO_KEYS_*`) | Apache-2.0 |
| Google Play 패키지 | `com.stove.epic7.google` | - | - |

## 문서

- 호스트 통합: `INTEGRATION.md`, `pi-profile.sample.yaml` (MaaFwApp 저장소 루트)
- PI V2: `docs/en_us/3.3-ProjectInterfaceV2.md` 및 `tools/interface.schema.json` (MaaFramework). 스키마는 `tests/maaengine/fixtures/`에 복사해 두었다.
- Pipeline: `docs/en_us/3.1-PipelineProtocol.md` 및 `tools/pipeline.schema.json`
- Python 샘플: `sample/python/demo1.py`, `demo3_agent.py` (MaaFramework). `docs/en_us/1.1-QuickStarted.md`의 Python 코드는 오래된 의사 코드다.

## 고지 의무

- EAB의 로직을 이식한 `resource-project/agent/eabmobile/shop/runner.py`, `eabmobile/penguin/runner.py`, `eabmobile/maa/penguin_perception.py`와 EAB 템플릿에서 변환한 `resource-project/resource/image/shop/`, `image/penguin/`, `shop_templates.npz`, `penguin_templates.npz`는 EAB의 파생물이다. `resource-project/LICENSE`는 GPL-3.0 본문이다. v0.3.10: 차원탐사(`eabmobile/exploration/`, `maa/node_perception.py`, `exploration_templates.npz`, `image/exploration/`)와 이벤트(`eabmobile/event/`, `maa/event_perception.py`, `maa/data/event_templates.npz` — EAB의 `images/event/minigame/templates` 11장을 BGR 배열로, `event/data/event_layout.json`·`event_config.json`은 EAB의 것을 바이트 그대로)도 같다. `tools/convert_event.py`가 EAB 체크아웃에서 만든다.
- v0.3.14: EAB v1.9.2의 장비 추출(`gear_access.py`, `gear_enrollment.py`, `gear_signing.py`, `gear_export.py`, `gear_format.py`, `tools/gear_pktmon.py`)은 **읽기만** 하고 코틀린으로 모두 다시 썼다(`host-overlay/…/gearopt/extract/`). 가져온 것은 `src/gear_catalog.py`의 **정적 표 두 개**(아이템 코드→부위·레벨 460개, 영웅 코드→영문 이름 396개)뿐이다 — 게임의 사실인 자료다(EAB는 "Fribbels 코드 표"라 적었다). `tools/gear_tables.py`가 `ast.literal_eval`로 값만 꺼내 `GearTables.kt`를 쓰고, 머리말에 커밋과 파일 sha256을 적는다. EAB는 GPL-3.0이고 이 프로젝트는 AGPL-3.0이다 — 표의 출처와 라이선스를 생성 파일 머리말·여기·README에 밝힌다.
- 장비 추출이 말하는 해석 서버 `https://gear.dpadpa.com`은 EAB 만든이의 것이고 EAB 클라이언트를 위해 놓였다. **이 앱이 쓰는 것에 대한 만든이의 허락은 아직 없다**(2026-12-30). 개발과 시험은 가짜 서버로만 했다 — 한 번은 실수로 진짜 서버에 기기 등록이 나갔다(설계 §9.9, TEST_REPORT v0.3.14).
- 장비 탭(`host-overlay/…/gearopt/`)은 EAB와 Fribbels 어느 쪽의 파생물도 아니다. 호스트 APK 안에서 호스트(AGPL-3.0)와 함께 쓰이므로 APK 전체는 여전히 AGPL-3.0이다.
- v0.3.14 (장비 외): EAB v1.8.11(상점 `_refresh_shop`의 단추 재시도·로딩 대기·늦은 확인창·예상 시간, 이벤트 캡처 재시도)과 v1.8.12(이벤트 업그레이드 판정)의 **동작**을 읽기만 하고 이 프로젝트의 포트(`shop/runner.py`, `event/runner.py`)에 다시 썼다. 가져온 코드는 없다. `event/data/event_layout.json`은 EAB v1.9.2의 `screen_layout.json`을 바이트 그대로(비용 영역이 빠진 것). 차원탐사의 STOVE PC 클라이언트 보정(`_stove_viewport`)과 캡처 가장자리 잘림 감지는 데스크톱 전용이라 옮기지 않았다.
- v0.3.15: 상점 `_refresh`가 스크롤을 되돌리기 전에 늦게 뜬 갱신 확인창을 새 캡처로 한 번 더 보는 것은 EAB v1.9.2 `_refresh_shop_with_recovery`의 **동작**을 다시 읽어 이 프로젝트의 포트에 더한 것이다(가져온 코드 없음). 장비 추출의 고침 열 가지는 이 프로젝트의 결함이다 — EAB의 `collect`·`ensure_registered`는 취소를 보는 자리를 가리키기 위해 읽기만 했고(가져온 코드 없음; ⑧~⑩은 에뮬레이터에서 찾은 것), EAB v1.9.2의 새 읽을 것은 없었다.
- v0.3.12: `resource-project/agent/eabmobile/e7gear/vendor/`의 e7gear 판별 엔진(코드 27파일, 자료 11파일)은 **만든이 Jaeones의 저작물**이며 저작권은 만든이에게 있다. 저장소에 라이선스 파일이 없어 이 프로젝트의 `LICENSE`(AGPL-3.0)나 `resource-project/LICENSE`(GPL-3.0)는 이 폴더에 적용되지 않는다. 싣게 된 근거는 만든이의 허락(프로젝트 소유자가 2026-12-13에 확인)이고, APK 안의 `pi/agent/eabmobile/e7gear/vendor/NOTICE.md`·`provenance.json`에 그 사실이 함께 들어간다. 허락은 말로 전해진 것이라 배포 전에 만든이에게 글로 남겨 달라고 부탁하는 것이 좋겠다. 이 앱이 쓰는 것은 `e7gear/runner.py`(이 프로젝트의 코드)를 거쳐 엔진을 바이트 그대로 물어보는 것뿐이고, 사이트의 글자 가운데 가져온 것은 탭 이름·정렬 이름·필터 이름과 엔진 자신의 결과 문구뿐이다.
- 호스트 APK는 MaaFwApp(AGPL-3.0)과 MaaFramework(LGPL-3.0)를 포함한다.
- `resource-project/resource/model/ocr/`은 MaaFramework 내장 인식기가 쓰는 PP-OCRv4 모델이다. 기본 3개(영어·숫자)는 PaddleOCR(Apache-2.0) 모델을 MaaCommonAssets(MIT)가 ONNX 로 변환한 것이다. `ko/`는 로비의 상점 글자를 읽는 한국어 모델이다: 인식 모델은 EAB 와 같은 파일(RapidOCR 변환, Apache-2.0)이고 사전은 PaddleOCR 의 것이다. 고지는 같은 폴더의 `NOTICE.txt`, `LICENSE-PaddleOCR.txt`, `LICENSE-RapidOCR.txt`에 있고 APK에 함께 들어간다. URL과 SHA-256은 `upstream.lock`의 `OCR_*`, `OCR_KO_*`에 고정돼 있다.
- 게임 화면에서 잘라낸 템플릿과 테스트 자료(`tests/maaengine/fixtures/friendship_sold_20261023.npz`, `penguin_english_shop_20261024.npz`, `penguin_listing_s080.npz`, `exploration/` 30장)의 재배포 권리는 별도로 확인해야 한다. 펭귄 2개는 EAB 저장소의 `tests/fixtures/penguin/english_shop_20261024.npz`와 그 80% 축소본이고, `exploration/`은 EAB의 `tests/fixtures/exploration` 28장과 raw 상점 화면 2장이다. v0.3.10: `exploration/english_battle_setup_issue33_20261210.npz`는 EAB의 같은 이름 픽스처이고(전투 시작 화면 1장), `event/minigame_ko_en_20261211.npz`는 EAB `images/event/minigame/raw`의 미니게임 화면 23장(한국어·영어)을 손실 없는 WebP 바이트로 담은 것이다.
- **최종 통합 라이선스는 AGPL-3.0이다** (2026-11-29, v0.2.14): APK는 AGPL-3.0인 MaaFwApp의 2차 저작물이라 저장소 루트 `LICENSE`를 호스트의 AGPL-3.0 원문으로 두었고, README에 전체가 AGPL-3.0임을 적었다. EAB에서 파생한 부분은 GPL-3.0-only(`resource-project/LICENSE`) 그대로이며, AGPLv3 작업물에 포함될 수 있다(GPLv3 13절). MaaAgentBinary(프레임워크 배포물 안의 구성 요소)도 AGPL-3.0이다. 확인한 값: EAB `LICENSE`·README "GPL-3.0-only", GitHub 분류 GPL-3.0; MaaFramework(저장소가 `MaaXYZ/MaaFramework`로 옮겨짐) GitHub 분류·배지 LGPL-3.0; MaaFwApp `LICENSE`·README AGPL-3.0; MaaAssistantArknights 본체 AGPL-3.0(쓰지 않음); Shizuku Apache-2.0. MaaAgentCoreAndroid는 배포 전 만든이에게 재배포 조건을 확인하는 것이 좋겠다.

## 런처 아이콘과 앱 이름

앱 이름 "에픽세븐 어시스턴트"는 `profiles/prototype.yaml`의 `app.label`과 `interface.json`의 `label`에 있다. 런처 아이콘은 사용자가 준 이미지(`에픽세븐 투명 배경 아이콘.png`, 프로젝트 루트)를 512×512 로 줄인 `host-overlay/icon/epic-seven-assistant.png`에서 `tools/make_launcher_icons.py`(Pillow)로 만든 것이다. 호스트(MaaFwApp)의 아이콘 파일과 같은 이름·크기로 덮어쓰며, 적응형 아이콘의 XML 과 스플래시 테마는 호스트의 것이다. 이미지의 이용 권리는 배포 전에 확인한다.

## 호스트 UI 한국어 번역

`host-overlay/app/src/main/res/values-ko/strings.xml`은 MaaFwApp(AGPL-3.0)의 영어 문구를 한국어로 옮긴 파생물이다. 호스트 커밋을 올리면 `tools/check_korean_overlay.py`가 빠진 문구를 알려 준다.

## 호스트 코드 패치

`host-overlay/patches/0001-eab-ui.patch`는 MaaFwApp(AGPL-3.0)의 다음 파일을 바꾼다: `ui/settings/SettingsScreen.kt`(언어 메뉴에 한국어), `res/xml/locales_config.xml`(`ko` 추가), `ui/tasks/TasksScreen.kt`·`ui/tasks/TaskWorkspace.kt`(스크립트 패널 삽입·옵션 창 연결), `project/PiInstaller.kt`와 그 단위 테스트(리소스 재해제 표식에 PI 아카이브 CRC 추가, v0.1.5). 패치와 `EabScriptLauncher.kt`는 이 저장소에 있으므로 APK에 맞는 해당 소스는 이 저장소와 고정 호스트 커밋으로 재현된다.

v0.3.10 기준 패치는 `0001`(한국어·스크립트 패널), `0002`·`0003`(쓰지 않는 화면 빼기), `0004`(재설치 항목 빼기), `0006`(가상 화면 제자리 리사이즈), `0007`(가상 화면 입력기 정책·키보드 넘기기), `0008`(장비 탭: `ui/AppRoot.kt`의 탭 목록과 페이지, `di/ViewModelModule.kt`의 Koin 정의 — `GearFiles`, v0.3.12부터 `GearJudgeDoors`와 장비 탭의 뷰 모델), `0009`(v0.3.14: `AndroidManifest.xml`에 장비 추출의 VPN 서비스 `GearCaptureService` 선언과 앱의 `networkSecurityConfig` — 루프백만 평문 http를 허용하는 `eab_gear_network_security.xml`은 오버레이에; `ViewModelModule.kt`에 `GearExtractDoors`)이다. `0005`(에픽코치 탭)는 v0.3.10부터 스택에서 빠졌고 번호는 비워 둔다. 패치가 고치는 `KeyboardHandoverActivity.kt`와 패치가 더하는 호스트 시험은 패치 안에 있다.

## 정정

- MAA-Meow(`Aliothmoon/MAA-Meow`)는 MaaFwApp에 넣는 PI 리소스가 아니라 MAA 코어를 직접 돌리는 별도 앱이다. 프로파일이나 `interface.json`의 참고 사례가 아니다. 실제 예시는 호스트 저장소의 `app/src/test/fixtures/PI/M9A/interface.json`이다.
