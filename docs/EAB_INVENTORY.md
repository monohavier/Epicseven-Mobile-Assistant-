# EAB upstream 감사 (dependency inventory)

대상: `pelierze/EAB` `2dff89ccbf78ba8c9bb49fddc33f55f0a98cad85` (main, 2026-11-16, v1.7.8, "Warn before starting Secret Shop at a different resolution"). GPL-3.0-only. 경로는 EAB 저장소 루트 기준이다.

조사 방법: 소스 정적 읽기. EAB 코드는 실행하지 않았다. 표시가 없는 항목은 정적 분석 결과이고, "확인" 표시는 원본에서 직접 대조했다.

## 1. 메타데이터

| 항목 | 값 |
|---|---|
| 언어·버전 | Python, 개발 목표 3.12 (`hashlib.file_digest` 사용 → 3.11 이상) |
| 진입점 | `main.py` (tkinter GUI), `updater_main.py`, `legacy_launcher.py`, `update_cleanup.py` |
| 배포 | PyInstaller one-folder, GitHub Releases ZIP (약 204MB) |
| 설정 | JSON (`remote_script.json`: 기본값·임계값·대기 시간, 시작 시 원격에서 받음), `%LOCALAPPDATA%\SecretShopBot-E7\settings.json` |
| i18n | 한국어 문자열을 키로 하는 ko→en 사전. 로그는 한국어 |
| 템플릿 | 379개 PNG (1280×720 기준 잘라내기), 마스크는 PNG 알파 또는 `images/buttons/template_masks.json` |
| 테스트 | `tests/` 91개 unittest 파일, 약 918개 메서드. CI 없음. 테스트용 화면 30개 npz |

## 2. 의존성

| 라이브러리 | 고정 버전 | 용도 | Android arm64 |
|---|---|---|---|
| opencv-python | 4.8.1.78 | `matchTemplate`, HSV, Canny, 윤곽, 연결 성분, 리사이즈, PNG 코덱 | 사용 불가 (cp313 wheel 없음) |
| numpy | 1.26.4 | 배열·마스크 통계 | 가능 (코어에 2.3.2 포함) |
| rapidocr-onnxruntime | 1.4.4 | 숫자·"MAX"·"1/1" OCR (recognition 전용) | 사용 안 함 (onnxruntime 필요) |
| Pillow | 10.2.0 | GUI 아이콘만 | 불필요 |
| tkinter | 표준 라이브러리 | GUI 전체 | Android에 없음, 불필요 |
| adb.exe + DLL | 외부 | 에뮬레이터 캡처·입력 | 불필요 |

Windows 전용 API는 GUI(`src/gui.py`), STOVE 백엔드(`src/backend/*`, `src/finder/`), 업데이터(`updater_main.py` 등)에만 있다: `ctypes.windll.user32/gdi32/kernel32/ntdll/shell32/shcore`, COM(`ole32`), Job 객체. 세 봇은 이 중 어느 것도 import하지 않는다 (확인: `src/secret_shop_bot.py:16-22`, `src/penguin_bot.py:12-16`, `src/chaos/exploration.py:11-19`).

## 3. 봇이 쓰는 디바이스 인터페이스

봇은 `self.adb.*`로 다섯 메서드만 쓴다 (확인): `tap(x, y, delay)`, `swipe(x1, y1, x2, y2, duration, delay)`, `screenshot(path)`, `capture_frame()`, `get_screen_size()`. 구현은 adb.exe 서브프로세스(`src/adb_controller.py`)이고 이를 `eabmobile`의 `Device` 포트로 대체한다.

- 해상도 처리 없음. 템플릿과 탭은 raw 픽셀이라 1280×720 필수. 탐사는 다른 크기면 거부.
- 스와이프 길이는 150~200ms로 고정. 에뮬레이터 포트 목록·MuMu 루트 스와이프 등 에뮬레이터 가정이 있다.

## 4. 인식

| 항목 | 내용 |
|---|---|
| 기본 매처 | `cv2.matchTemplate` TM_CCOEFF_NORMED. 마스크 있을 때 점수 = `min(shape, color)`, `color = 1 − sqrt(SQDIFF/(마스크 픽셀 수×3))/255` (`src/image_matcher.py:107-126`) |
| 마스크 | PNG 알파 또는 `template_masks.json`의 제외 사각형. 버튼 라벨 글자를 잘라 어떤 언어든 맞게 한다 |
| 임계값 | 상점: 아이템 0.95, 버튼 0.92, 구입 버튼 후보 0.82. 펭귄 0.90. 탐사 표식 0.78~0.95 |
| OCR | RapidOCR recognition 전용. 상점에서는 수량 판독의 보수용일 뿐이고 1차는 글리프 모양 비교 (`src/shop_purchase_observer.py:66-103`) |
| 색상 검사 | HSV 범위, 밝기 마스크, 스크롤 전후 평균 차이, Otsu |
| 미사용 자산 | 한국어 OCR 모델 `assets/ocr/*.onnx` (코드 참조 없음) |

포트에서도 같은 식을 쓴다. `shape`은 MaaFramework TemplateMatch(같은 OpenCV 호출, 초록 마스크)에서 가져오고 `color`만 NumPy로 계산한다. 임계값을 그대로 옮긴다.

## 5. 비밀상점

파일: `src/secret_shop_bot.py` (`run` 323-439, `_scan_shop_page` 516-598, `_purchase_item` 600-743, `_find_purchase_button_on_item_line` 759-817, `_refresh_shop` 819-864, `_refresh_shop_with_recovery` 866-890), `src/shop_purchase_observer.py`.

### 옵션

| 옵션 | 기본값 | 뜻 |
|---|---|---|
| Refresh Count | 100 | 스캔 회차. 유료 갱신은 회차 − 1 |
| Skystones to Use | 300 | 갱신 횟수와 3개/갱신으로 양방향 동기화. 100회차면 297 소비 |
| Free Refresh Only | 끔 | 유료 갱신 없이 15분마다 스캔, 중지까지 |
| Max Purchase Verify Retries | 3 | 구매 완료 확인 횟수 (+ 최대 3회 읽기 전용 재확인) |
| Buy Friendship Points | 끔 | 우정 포인트를 구매 대상에 추가 |
| 임계값 6개 | 95/95/95/92/92/92 | 메달·책갈피·우정·구입·구매·갱신 |
| Debug Mode, MuMu Mode | 끔 | 진단 기록, 루트 스와이프 |

없는 것: 골드 한도, 잔액(골드·하늘석) 읽기, 아이템별 상한 (확인: 상점 코드에 잔액 관련 코드 없음).

### 알고리즘 (유료 모드)

```
회차 n (1..N):
  1페이지 스캔: 사용 아이템 각각 전체 화면 탐색 (아이템당 최고 1건)
  발견한 각 아이템 구매()
  아래로 스와이프 (x=0.75W, y=0.75H→0.25H, 200ms), 0.5초 대기
  2페이지 스캔: 스크롤 전 프레임과 비교, 변화 없으면 아래 2회·위 2회 재스크롤
  발견한 각 아이템 구매()
  n < N 이면 갱신()
```

### 구매 하나

```
아이템을 ±24px에서 다시 찾고 같은 행의 구입 버튼을 찾아 수량(1/1, 0/1)을 읽는다
  수량 0/1 → 건너뜀      버튼·수량 미확인 → 3회 재확인 → 실패 시 실행 중지
구입 버튼 탭 → 구매 버튼 대기 (최대 4회 캡처) → 구매 탭
확인 (최대 재시도 횟수 + 3): 같은 아이템 위치에서 수량이 0/1이고
  수량 픽셀이 max(6, 1.5%) 이상 바뀌어야 성공 → (W/4, H/2) 탭으로 팝업 닫기
실패 시 (W/4, H/2) 탭 후 실행 중지
```

- 상점 화면 명시 확인 없음. 갱신 버튼이 없어서 실패하는 방식뿐이다. 무료 갱신 모드는 확인이 전혀 없다.
- 팝업은 (W/4, H/2) 눈먼 탭과 추가 재확인으로 처리.
- 같은 페이지에 같은 아이템이 두 개여도 하나만 구매한다.

### 포트와 차이 (EAB Mobile `eabmobile/shop/runner.py`)

| 항목 | EAB | 포트 |
|---|---|---|
| 시작 확인 | 없음 | 갱신 버튼으로 상점 화면 확인 |
| 골드·하늘석 한도 | 없음 | 탭 전에 검사, 초과 시 정상 종료 |
| 거래 기록 | 없음 | 지출 탭 전에 저널 `pending` 기록 |
| 확인 실패 | 전부 실패 | 수량 그대로면 `rejected`, 읽을 수 없으면 `uncertain` |
| 중지 | 팝업 닫는 탭을 함 | 중지 확인 후 입력 없음 |
| 실패 뒤 팝업 닫기 | 탭 | 하지 않음 |
| 갱신 복구 | 갱신 버튼을 탭한 뒤에도 재시도 | 탭하기 전에 실패했을 때만 재시도 |
| 캡처 실패 | "없음" 처리 | 3회 재시도 후 `ERR_CAPTURE` |

## 6. 펭귄 구매

`src/penguin_bot.py` (570 lines), `tests/test_penguin_visual_anchors.py`, `tests/test_penguin_button_masks.py`. v0.1.4에서 이식했다.

- 옵션: GUI의 "구매 사이클 횟수" 하나(기본 10, 1 이상의 정수). 그 외 없음.
- 고정 좌표(1280×720): 알 중심 x 42~344. 구매 버튼은 알 아래 80~260px, 알 중심 ±145px 안의 스티그마 아이콘. 50/50 텍스트 (540,380)~(740,470), +1 (780,430)~(880,520), 최종 구매의 스티그마 아이콘 (580,550)~(940,630). Max 상자는 +1 오른쪽 110px 안.
- 인식: 알 10단계 축척(0.55~1.0), 스티그마 아이콘 3단계(0.95~1.05), 임계값 0.90 고정. Max 상자만 `template_masks.json`으로 글자 부분을 제외한 마스크를 쓰고 점수는 min(모양, 색). 나머지는 마스크 없는 3채널 템플릿이라 점수는 모양만. OCR 없음. 스티그마 잔액·가격을 읽지 않음.
- 회차: 알 → 구매 버튼 → 구매 팝업(최종 구매 버튼이 보일 때까지 4회) → 50/50이 아니면 Max → 50/50 재확인(4회) → 최종 구매 → 완료 팝업(닫기 화살표가 보일 때까지 5회) → 닫기. 화면 확인은 각 3회, 회차 실패는 3회 재시도, 간격 0.7초. 탭마다 0.3초.
- 실제 캡처: `tests/fixtures/penguin/english_shop_20261024.npz`(성장 제단의 펭귄 둥지 목록, 50/50 구매 팝업). `egg.png`는 이 목록에서 자른 것이라 점수 1.0. 최종 구매의 스티그마 아이콘은 0.95 축척에서 0.9315로 임계값에 가깝다.
- 축소 템플릿은 `cv2.resize(INTER_AREA)`. OpenCV의 `INTER_AREA`는 정수 배율이 아니면 면적 평균이 아니다(면적 평균과 픽셀당 최대 65단계 차이). 같은 템플릿을 만들려면 EAB 고정 OpenCV(4.8.1.78)가 필요하다.

### 포트와 차이 (EAB Mobile `eabmobile/penguin/runner.py`)

| 항목 | 원본 | 포트 |
|---|---|---|
| 최종 구매 뒤 결과 미확인 | 회차를 다시 시도한다. 앞선 구매가 됐는지 모른 채 목록의 구매 버튼을 다시 누른다 | 저널에 `uncertain`로 기록하고 `ERR_TRANSACTION_UNKNOWN`으로 중지 |
| 지출 기록 | 없음 | 최종 구매 탭 전에 `purchase` 기록 (가격은 0) |
| 시작 화면 | 확인 없이 바로 알을 찾는다 | 펭귄 알이 없으면 누르지 않고 `ERR_UNKNOWN_SCREEN` |
| 중지 | 대기 중 0.1초마다 확인 | 같음. 더해 중지 뒤와 오래된 프레임에 대한 입력을 거부 |
| 알 탐색 범위 | 화면 전체 | x 0~(344+알 폭). 찾는 집합은 같다 |
| 구매 횟수 상한 | 없음(1 이상) | 1~9999 (옵션 입력 검증) |

## 7. 차원 탐사 (요약)

`src/chaos/` (`exploration.py` 1743 lines, `bot.py`, `node_observer.py`, `event_flow.py`). 로그라이크형 탐사: 4개 직업 티켓으로 영웅 모집 → 노드 맵 진행 → 보스 클리어.

- 옵션: 직업별 영웅, 순위업 우선순위, 자동 모집 대체, 미등록 이벤트 처리(기본 무작위), 미인식 이벤트 저장, "미래 투자"만 구매, 목표 클리어 수.
- 인식: 노드 표식 238개, 모집 표식 59개, OCR(순위 숫자·상점 가격·보스 수).
- 관측마다 30초 안에 같은 프레임 2장 필요. 탭 전에 다시 캡처해 대상이 변하지 않았는지 확인.
- 규칙 기반 이벤트 선택기는 런타임 호출자가 없다 (실행 시 `random.choice`).

## 8. 그 외 기능

JSON 스텝 매크로, 이미지 테스트, STOVE 창 관리, 2세션, 자동 업데이트(GitHub 릴리스, SHA 검증), 바로가기 이전, 원격 설정 동기화, 진단 보고서.

## 9. 이식 난점

| 항목 | 내용 |
|---|---|
| OpenCV 의존 | 템플릿 매칭 외에 HSV·Canny·윤곽·글리프 논리. MaaFramework 파이프라인 노드로는 직접 제공되지 않음 → NumPy 커스텀 또는 TemplateMatch |
| 해상도 | 전부 1280×720 고정 |
| 눈먼 탭 | 상점 (W/4, H/2), 탐사 고정 4곳 |
| 시간 가정 | 입력마다 0.2~1.0초 고정 대기. ADB 프로세스 왕복 가정 |
| 임포트 | `from src.…` 루트 기준 |
| 언어 | 버튼 템플릿은 글자를 마스크. 로그·UI 키는 한국어 |
| 실제 화면 자료 | EAB 테스트의 상점 실제 화면은 행 1장 (`tests/fixtures/shop_purchase/friendship_sold_20261023.npz`) |

## 10. 포트가 가져간 것과 가져가지 않은 것

가져감: 세 아이템 템플릿, 버튼 템플릿 5개, 수량 글리프 판독 알고리즘, 상점 회차·구매·확인·갱신 절차, 대기 시간 기본값, 임계값. 펭귄: 알·스티그마·+1·Max·50/50·닫기 템플릿(축척 포함)과 회차 절차, 대기·재시도 값 (v0.1.4).

가져가지 않음: GUI, 원격 설정, 디버그 기록, OCR, 탐사, MuMu/에뮬레이터 처리.
