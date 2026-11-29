# EAB Mobile Prototype · v0.2.12

에픽세븐 EAB의 Android 포팅 프로젝트입니다. **APK에는 실제 재화를 소비하는 비밀상점 자동화와 펭귄런(실험), 차원탐사가 들어 있습니다.** 아직 실기기에서 검증하지 않았으므로 최소 지출로 한 번만 시험하세요. 보호 기능 우회는 구현하지 않습니다.

## 사용 방법

앱 UI는 한국어다(시스템 언어가 한국어일 때). 자세한 것은 `docs/BUILD.md`의 "사용 방법".

1. Shizuku 권한 허용, 실행 모드는 백그라운드, 해상도는 720P.
2. 작업 탭의 스크립트 목록에서 **게임 실행**의 실행 버튼. 게임은 앱 안 **미리보기**에 뜨고, 타이틀 화면의 **Tap** 문구를 앱이 눌러 **로비**까지 들어간다.
3. **비밀상점 자동 구매**의 실행 버튼. 게임이 타이틀·로비·상점 어디에 있든 앱이 화면의 글자를 읽어 **비밀상점까지 들어간 뒤** 산다. 로비에 잠시 두면 글자가 사라지는데, 그런 화면에서는 가운데를 한 번 눌러 글자를 되살린다(v0.2.2). 펭귄런은 미리보기에서 상점의 **펭귄 둥지 탭**을 직접 연 뒤 실행한다.
4. **차원탐사**의 실행 버튼. 게임이 타이틀·로비·전투 메뉴·탐사 화면 어디에 있든 앱이 화면의 글자를 읽어 **전투 → 차원탐사까지 들어간 뒤** 시작한다(v0.2.1). 네 영웅을 영입하고(이미 영입했으면 건너뛴다) 노드를 골라 들어가며, 목표 완주 횟수만큼 반복한다. 난이도는 게임에 지금 설정된 것을 쓴다.
5. 멈추려면 중지.

스크립트마다 버튼이 따로 있어서 구성 만들기나 작업 추가는 필요 없습니다.

앱은 **홈·작업·설정** 세 탭입니다(v0.2.4). 예약 탭, 작업 추가·구성 선택 단추, 작업 행의 이름 바꾸기·복제·제거·순서 바꾸기, 홈의 업데이트(소스·MirrorChyan CDK·채널·확인), 설정의 업데이트·백업 및 복원은 화면에서 뺐고, 시작할 때 업데이트 확인도 하지 않습니다.

옵션을 먼저 정합니다. 비밀상점은 행의 **옵션** 버튼에서 구매 대상(체크박스)과 갱신 횟수, 무료 갱신만을 정합니다. 하늘석 상한·골드 상한·구매 확인 횟수는 없습니다(v0.2.2). 골드와 하늘석 잔액은 앱이 비밀상점 화면 위쪽에서 읽어 그 안에서만 쓰고, 못 읽으면 사지 않고 멈춘다. 펭귄런은 같은 자리에서 구매 횟수(기본 10)를 정합니다. 펭귄런은 스티그마를 소비합니다. 차원탐사는 같은 자리에서 직업별 영웅(기사·전사·정령사·도적)과 직업별 랭크업 우선순위(1~4순위·제외), 코스트 초과 시 대체 영웅 자동 영입, 미래 투자만 구매, 목표 완주 횟수(기본 1)를 정한다(원본 EAB의 옵션 그대로). 차원탐사는 상점에서 미래 투자를 살 때 파편을 소비한다.

## 구성

| 위치 | 내용 |
|---|---|
| `resource-project/agent/eabmobile/` | 프로덕션 코드. 기기 무관 코어(상태머신·거래 저널·한도·세션 기반·상점·펭귄 러너·차원탐사 모집·노드 진행·이벤트 흐름)와 MaaFramework 어댑터(진입, OCR, NumPy 매칭, 화면 분류) |
| `resource-project/resource/` | PI 파이프라인, EAB에서 변환한 상점·펭귄·차원탐사 템플릿과 배치, MaaFramework OCR 모델(PP-OCRv4 영어·한국어) |
| `resource-project/interface.json` | Project Interface V2 작업·옵션 |
| `resource-project/agent/engine.py`, `demo/` | 기존 모의 시뮬레이터와 브라우저 데모 (Android UI와 별개) |
| `scripts/build_android.sh`, `upstream.lock` | 고정 버전 APK 빌드 |
| `host-overlay/` | 호스트 앱 UI의 한국어 번역, 언어 메뉴·스크립트 패널 패치, 런처 아이콘 (빌드 때 호스트에 적용했다가 원복) |
| `tools/` | 템플릿 변환, 런처 아이콘 생성, OpenCV 대조, 계획 추출 |

## 테스트

```bash
python3 -m unittest discover -s tests -v          # 표준 라이브러리만: 535개 중 346개 실행 (실제 엔진 테스트는 건너뜀)

python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
EAB_CHECKOUT=/path/to/EAB .venv/bin/python -m unittest discover -s tests -v   # 실제 MaaFramework 엔진 포함: 535개 전부
# 차원탐사 재생 시험은 pelierze/EAB 체크아웃의 실제 화면이 필요하다 (EAB_CHECKOUT 없이는 건너뜀)
```

## 모의 데모

Python 3.10 이상, 외부 패키지 불필요.

```bash
python3 demo/server.py
```

브라우저에서 http://127.0.0.1:8765 접속. 루프백에서만 수신하고 실제 게임과 연동하지 않습니다.

## Android APK

JDK 17, Android SDK, Python 3.12 이상(또는 3.11.4 이상)이 필요합니다. 준비와 설치 방법은 `docs/BUILD.md`.

```bash
export JAVA_HOME=/opt/homebrew/opt/openjdk@17
export ANDROID_HOME=/opt/homebrew/share/android-commandlinetools
bash scripts/build_android.sh
adb install -r dist/app-debug.apk
```

빌드 결과와 버전은 `dist/`에 기록됩니다. v0.1.5부터는 이전 빌드 위에 `adb install -r`로 덮어설치할 수 있습니다(설정은 유지, 바뀐 리소스만 다시 풀림).

APK는 `dist/app-debug.apk`(v0.2.12, 171.0MB). 검증 범위와 미검증 항목은 `docs/TEST_REPORT.md`.

## 문서

- `docs/SPECIFICATION.md`: 개발 명세서 v1.2
- `docs/EAB_INVENTORY.md`: EAB 원본 감사 (기능·의존성·알고리즘)
- `docs/BUILD.md`: 빌드, 설치, 실기기 체크리스트
- `docs/TEST_REPORT.md`: 검증 결과와 미검증 항목
- `docs/REVIEW.md`: 명세 v1.0 → v1.1 리뷰 기록
- `docs/UPSTREAM.md`: 참조 저장소와 라이선스
- `docs/EAB_EXPLORATION_AUDIT.md`: EAB 차원탐사 읽기 전용 감사
- `docs/superpowers/specs/2026-11-27-m1-foundation-design.md`: 설계 (1~14절 기반·비밀상점·펭귄런, 15절 차원탐사, 16절 v0.1.6)
- `docs/superpowers/plans/2026-11-27-m1-foundation.md`: 구현 계획 (코드 포함)

## 라이선스와 운영정책

EAB에서 파생한 로직과 템플릿은 GPL-3.0-only입니다 (`resource-project/LICENSE`). 호스트와 프레임워크의 라이선스와 고지 의무는 `docs/UPSTREAM.md`를 참조하세요. 개인 계정 및 게임 재화를 사용한 자동화는 운영정책상 제재 또는 손실 위험이 있습니다.
