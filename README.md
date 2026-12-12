# 에픽세븐 어시스턴트 · Epicseven Mobile Assistant

에픽세븐(Epic Seven) 자동화 봇 [EAB](https://github.com/pelierze/EAB)를 안드로이드 앱으로 옮긴 비공식 앱입니다. [MaaFwApp](https://github.com/Aliothmoon/MaaFwApp)를 바탕으로 [MaaFramework](https://github.com/MaaAssistantArknights/MaaFramework)로 돌아가고, 게임은 폰 화면이 아니라 앱 안의 **가상 화면(미리보기)**에 뜹니다. 스크립트마다 실행 버튼이 하나씩 있고, 구성 만들기는 필요 없습니다.

> [!WARNING]
> 실제 재화를 소비합니다. 비밀상점은 하늘석과 골드를, 펭귄런은 스티그마를, 차원탐사는 파편을 씁니다. 게임 운영정책상 자동화는 계정 제재의 사유가 될 수 있습니다. 보호 기능 우회는 구현하지 않습니다.

다섯 스크립트 가운데 넷은 **실기기에서 테스트했습니다**(한국어 클라이언트). 이벤트(아르티나 키우기)만 아직 실기기에서 확인하지 못했습니다. 현재 버전 v0.3.10.

## 기능

| 스크립트 | 하는 일 | 시작하기 전에 | 옵션 |
|---|---|---|---|
| **게임 실행** | 미리보기에 게임을 띄우고, 타이틀 화면의 **Tap** 문구를 눌러 로비까지 들어간다 | — | 없음 |
| **비밀상점 자동 구매** | 게임이 타이틀·로비·상점 어디에 있든 화면의 글자를 읽어 비밀상점까지 들어간 뒤, 원하는 상품을 사고 목록을 갱신한다 | — | 갱신 횟수, 무료 갱신만, 잔액 자동 인식, 하늘석·골드 한도 |
| **펭귄런** | 상점의 펭귄 둥지에서 펭귄 알을 최대 수량(50)씩 산다 | 미리보기에서 **펭귄 둥지 탭**을 직접 연다 | 구매 횟수 |
| **차원탐사** | 영웅 4명을 영입하고(이미 영입했으면 건너뛴다) 노드를 골라 들어가며, 목표 완주 횟수만큼 반복한다. 노드 찾기와 화면 읽기를 빠르게 했다 | 미리보기에서 **차원탐사 시작 화면**('탐사 시작' 버튼이 보이는 화면)을 직접 연다. **실행을 누르면 옵션 창이 먼저 열린다** | 직업별 영웅·랭크업 우선순위 등 11개 |
| **이벤트 (아르티나 키우기)** | 기간 한정 미니게임. 가방이 차면 보관함을 열어 일괄 판매하고, 피버 버튼을 누르고, 가능하면 업그레이드와 도전하기를 한다. 들어가는 길은 누르지 않는다 | 미리보기에서 **미니게임 메인 화면**을 직접 연다 | 가방 확인 주기, 피버 자동 사용, 자동 업그레이드, 자동 도전하기 |

- 비밀상점의 골드·하늘석 한도는 기본으로 앱이 비밀상점 화면 위쪽의 잔액을 읽어 그 안에서만 씁니다. 잔액이 틀리게 읽혀 멈추면 옵션에서 **잔액 자동 인식**을 끄고 사용 하늘석·사용 골드를 직접 적으세요.
- 차원탐사는 로비에서 들어가는 길을 누르지 않습니다. 탐사 시작 화면이 아니면 약 90초를 기다린 뒤 아무것도 누르지 않고 실패로 끝납니다.
- **차원탐사를 시작하려면** 옵션에서 고른 영웅이 게임의 모집 목록에 있어야 합니다. 목록에 없으면 탐사를 시작하지 못하고 실패로 끝납니다('코스트 초과 시 대체 영웅 자동 영입'을 켜 두면 다른 영웅으로 대신합니다). 실행은 '탐사 시작' 버튼이 보이는 화면에서 누르세요. v0.3.10부터 EAB v1.7.9의 수정을 받아, 각인 배치 때문에 편성 아이콘이 어두워진 전투 시작 화면도 알아봅니다(EAB 문제 33: 예전에는 여기서 멈췄다).
- **이벤트**는 EAB v1.8.0–v1.8.3의 이벤트 봇을 옮긴 것입니다. 미니게임 메인 화면이 아니면 아무것도 누르지 않고 실패로 끝나고, 이벤트 기간이 끝나 미니게임을 열 수 없으면 쓸 수 없습니다.
- 앱은 **홈·작업·장비·설정** 네 탭이며 한국어입니다. 예약 탭, 업데이트, 백업 같은 쓰지 않는 화면은 뺐습니다. v0.3.10에서 **에픽코치 탭은 빼 두었습니다**(도우미의 코드와 시험은 남아 있고 탭만 없습니다).

**장비 탭 (v0.3.10).** 자동화 스크립트가 아니라 도구입니다. [Fribbels](https://github.com/fribbels/Fribbels-Epic-7-Optimizer) 저장 파일(`.json`)이나 장비 스캐너의 `gear.txt`를 가져오거나 장비·영웅을 직접 입력한 뒤, 영웅과 목표(딜러·브루저·탱커·서포터·속도, 또는 가중치를 직접)를 고르고 **최적화**를 누르면 여섯 슬롯의 조합 가운데 점수가 높은 순서로 10·25·50개를 능력치와 세트와 함께 보여 줍니다. 최소 능력치와 필수 4세트를 정할 수 있고, 다른 영웅이 착용 중인 장비는 기본으로 뺍니다. 찾는 데 20초가 넘게 걸리면 찾은 것까지 보이고 다 끝내지 못했다고 알립니다. 게임을 건드리지 않고 패킷도 읽지 않습니다. Fribbels에는 라이선스가 없어 코드와 자료는 가져오지 않았고, 저장 파일의 꼴과 세트 보너스 수치만 읽었습니다.

## 요구 사항

- Android 10 이상, arm64 기기 (백그라운드 모드가 가상 디스플레이를 씁니다)
- [Shizuku](https://github.com/RikkaApps/Shizuku)
- 화면 해상도는 1280×720로 고정돼 있습니다 (인식이 그 크기로 됩니다). 폰 화면 자체는 어떤 해상도든 됩니다.

## 설치

1. [Shizuku](https://github.com/RikkaApps/Shizuku)를 설치하고 실행합니다. 무선 디버깅으로 직접 시작하거나, 컴퓨터에 연결해 시작할 수 있습니다 ([Shizuku 사용 방법](https://github.com/RikkaApps/Shizuku/wiki)).
2. **Install with Option**으로 APK를 설치합니다. APK는 [Releases](https://github.com/monohavier/Epicseven-Mobile-Assistant-/releases)의 `app-release.apk`입니다.

처음 실행하면 홈 탭에서 Shizuku 권한을 허용합니다. 실행 모드는 **백그라운드 모드**로 둡니다. 언어는 설정 탭에서 고르며, 시스템 언어가 한국어면 기본이 한국어입니다.

## 사용 방법

작업 탭에서 스크립트 행의 **옵션**을 정한 뒤 행의 **실행**을 누릅니다. 차원탐사는 행의 **실행**을 누르면 옵션 창이 먼저 열리니, 영웅을 골라 **여기서부터 실행**을 누릅니다. 멈추려면 **중지**를 누릅니다. 다른 스크립트가 실행 중일 때는 그 스크립트의 중지만 누를 수 있습니다.

- **게임 실행**을 먼저 누르면 미리보기에 게임이 뜨고 로비까지 들어갑니다.
- 펭귄런·차원탐사·이벤트는 위 표의 "시작하기 전에"대로 미리보기에서 직접 화면을 연 뒤 실행합니다.
- **장비 탭**은 파일을 가져오거나 직접 입력한 뒤 **최적화**를 누릅니다. 게임과 상관없이 어디서나 쓸 수 있습니다.
- 실패로 끝나면 작업 탭의 **로그** 버튼으로 이유를 볼 수 있습니다. 무엇을 소비하는 스크립트는 결과를 확인하지 못하면 다시 누르지 않고 멈춥니다.
- 로비에 잠시 두면 글자가 사라지고 그림만 남습니다. 비밀상점 진입 중에는 앱이 화면 가운데를 한 번 눌러 글자를 되살립니다.

자세한 설명과 스크린샷은 [`docs/BUILD.md`](docs/BUILD.md)의 "사용 방법"에 있습니다.

## 업데이트

같은 서명 키로 만든 릴리스끼리는 그냥 덮어설치됩니다(옵션과 설정은 유지). 디버그 빌드에서 릴리스로 옮길 때는 서명이 달라 먼저 삭제해야 합니다.

## 직접 빌드

JDK 17, Android SDK(platform·build-tools·NDK·CMake), Python 3.12 이상(또는 3.11.4 이상)이 필요합니다. 준비는 [`docs/BUILD.md`](docs/BUILD.md)를 보세요.

```bash
bash scripts/build_android.sh              # dist/app-debug.apk (디버그 서명)
bash scripts/build_android.sh --release    # dist/app-release.apk (R8 축소, 릴리스 서명)
```

릴리스 서명 키는 첫 `--release` 빌드 때 `~/.cache/eab-mobile/keystore/`에 자동으로 만들어집니다. 프로젝트 폴더 밖에 두는 이유는 커밀될 수 없게 하기 위해서이며, **이 키를 잃으면 덮어설치되는 업데이트를 만들 수 없으니 백업해 두세요.** 다른 컴퓨터에서 같은 키로 빌드하려면 그 폴더의 `release.jks`와 `signing.properties`를 옮기면 됩니다.

### 테스트

```bash
python3 -m unittest discover -s tests -v          # 표준 라이브러리만
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
EAB_CHECKOUT=/path/to/EAB .venv/bin/python -m unittest discover -s tests -v   # 실제 MaaFramework 엔진 포함
```

차원탐사·이벤트 재생 시험과 EAB 자료와의 대조는 [pelierze/EAB](https://github.com/pelierze/EAB) 체크아웃의 실제 화면이 필요합니다(`EAB_CHECKOUT` 없이는 건너뜁니다). 장비 탭과 호스트 화면의 Kotlin 시험은 호스트 체크아웃이 있어야 합니다([`docs/BUILD.md`](docs/BUILD.md)).

## 프로젝트 구성

| 위치 | 내용 |
|---|---|
| `resource-project/agent/eabmobile/` | 자동화 본체 (Python). 상점·펭귄런·차원탐사·이벤트 러너와 MaaFramework 어댑터 |
| `resource-project/resource/` | 파이프라인, EAB에서 변환한 템플릿, OCR 모델(PP-OCRv4 한국어·영어) |
| `resource-project/interface.json` | 작업·옵션 정의 (Project Interface V2) |
| `host-overlay/` | 호스트 앱의 한국어 번역, 화면 패치, 런처 아이콘, 스크립트 패널, 장비 옵티마이저(순수 Kotlin) |
| `scripts/build_android.sh` | APK 빌드 (고정 버전의 호스트·프레임워크 위에 얹음) |
| `tests/`, `tools/` | 테스트, 템플릿 변환·아이콘 생성 도구 |
| `docs/` | 명세, 빌드·설치, 검증 결과, 설계와 구현 계획 |

## 함께 쓰는 오픈소스

- [EAB](https://github.com/pelierze/EAB) — 자동화 로직과 템플릿의 원본 (Epic Seven Assistant Bot)
- [MaaFramework](https://github.com/MaaAssistantArknights/MaaFramework) — 이미지 인식·입력 제어 프레임워크 (MAA)
- [MaaFwApp](https://github.com/Aliothmoon/MaaFwApp) — 안드로이드 호스트 앱
- [MaaAgentCoreAndroid](https://github.com/Aliothmoon/MaaAgentCoreAndroid) — 안드로이드용 Python 에이전트 런타임
- [Shizuku](https://github.com/RikkaApps/Shizuku) — 권한 있는 프로세스 실행
- [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) — PP-OCRv4 글자 인식 모델

## 라이선스

**이 저장소와 APK 전체는 호스트 MaaFwApp의 라이선스를 따라 GNU AGPL v3.0 (AGPL-3.0)입니다.** 루트의 [`LICENSE`](LICENSE)가 그 원문입니다.

- EAB에서 파생한 로직과 템플릿은 GPL-3.0-only입니다 ([`resource-project/LICENSE`](resource-project/LICENSE)). AGPLv3 작업물에 포함될 수 있는 라이선스입니다.
- MaaFramework는 LGPL-3.0입니다.
- 장비 옵티마이저의 코드는 이 저장소의 것이다. Fribbels에는 라이선스가 없어 그 코드·자료를 가져오지 않았고, 저장 파일의 꼴과 게임의 세트 보너스 수치(공개된 사실)만 읽었다.
- 구성 요소별 라이선스와 고지는 [`docs/UPSTREAM.md`](docs/UPSTREAM.md)를 보세요.

이 앱은 비공식 앱이며, 게임사와 EAB·MAA 개발자에게는 속하지 않습니다.
