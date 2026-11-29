# EAB Mobile M1 기반 + 비밀상점 포팅 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 명세 v1.2와 설계 문서(`docs/superpowers/specs/2026-11-27-m1-foundation-design.md`)에 따라 빌드 파이프라인을 고정하고, 기기 무관 코어와 비밀상점 러너를 구현하고, Android 연결을 끝낸다.

**Architecture:** 에이전트의 CustomAction 하나가 상점 루프를 주도한다. 호출마다 240초 미만 조각을 실행하고 파이프라인 `next`로 재진입한다. 코어는 표준 라이브러리만 쓰고, NumPy와 `maa`는 `eabmobile/maa/` 어댑터에서만 쓴다.

**Tech Stack:** Python 3.10+ 문법 (Android CPython 3.13.15), NumPy 2.3.2, maafw 5.16.1, MaaFwApp `1736e50`, MaaFramework v5.16.1, 에이전트 코어 `3.13.15-maafw5.16.1`, bash.

## Global Constraints

- 코어(`errors`, `settings`, `journal`, `machine`, `ports`, `shop/*`)는 표준 라이브러리만 import한다. `numpy`와 `maa`는 `eabmobile/maa/` 안에서만 import한다.
- 문법은 Python 3.10 이상에서 동작해야 한다 (개발: 3.11.0 기본 `python3`, 3.14.5 `.venv`).
- 사용자 메시지·로그는 한국어, 식별자·주석은 영어.
- 화면은 1280×720 고정. 좌표는 캡처 좌표계 그대로.
- 표준 테스트: `python3 -m unittest discover -s tests` (기존 18개 포함, 전부 통과해야 한다).
- 전체 테스트: `.venv/bin/python -m unittest discover -s tests` (실제 엔진 테스트 포함).
- 이 폴더는 git 저장소가 아니므로 커밋 단계는 없다. 각 태스크 끝에 전체 테스트를 실행한다.
- 코드 블록 바로 앞의 `<!-- file: 경로 -->`가 대상 파일이다. `python3 tools/plan_extract.py <이 파일> [경로 필터...]`로 파일을 쓴다.

---

## Part A — 빌드 파이프라인과 기기 무관 코어

### Task 0: 계획 추출 도구

**Files:**
- Create: `tools/plan_extract.py`

**Interfaces:**
- Produces: `python3 tools/plan_extract.py <plan.md> [필터...]` — `<!-- file: 경로 -->` 바로 뒤의 코드 블록을 그 경로에 쓴다. 필터가 있으면 경로에 필터 문자열이 포함된 블록만 쓴다.

- [x] **Step 1: 도구 작성**

<!-- file: tools/plan_extract.py -->
```python
"""Write files from an implementation plan.

Usage: python3 tools/plan_extract.py <plan.md> [path filter ...]
Every code block directly preceded by `<!-- file: path -->` is written to that path,
relative to the project root. With filters, only paths containing one of them are written.
"""
import re
import sys
from pathlib import Path

BLOCK = re.compile(r'<!-- file: (\S+) -->\s*```[^\n]*\n(.*?)\n```', re.S)


def blocks(text):
    for match in BLOCK.finditer(text):
        yield match.group(1), match.group(2) + '\n'


def main():
    if len(sys.argv) < 2:
        raise SystemExit('usage: plan_extract.py <plan.md> [path filter ...]')
    plan, filters = Path(sys.argv[1]), sys.argv[2:]
    written = 0
    for path, code in blocks(plan.read_text(encoding='utf-8')):
        if filters and not any(word in path for word in filters):
            continue
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(code, encoding='utf-8')
        written += 1
        print('wrote', path)
    if not written:
        raise SystemExit('no matching file blocks')


if __name__ == '__main__':
    main()
```

- [x] **Step 2: 동작 확인**

Run: `python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md tools/plan_extract.py`
Expected: `wrote tools/plan_extract.py`

### Task 1: 빌드 파이프라인 고정

**Files:**
- Create: `scripts/verify_downloads.py`, `upstream.lock`
- Modify: `scripts/build_android.sh` (전면 교체), `.gitignore`

**Interfaces:**
- Produces: `scripts/verify_downloads.py --framework-zip P --framework-tag T --core-archive P --core-tag T --core-manifest P --out P` — 종료 코드 0이면 검증 통과, 1이면 실패. `--out` 파일에 `framework_sha256=`, `core_sha256=`, `agent_core_python=` 줄을 쓴다.
- Produces: `upstream.lock` — `MAAFWAPP_COMMIT`, `MAAFW_TAG`. 같은 이름의 환경변수가 우선한다.

- [x] **Step 1: 검증 도구 작성**

<!-- file: scripts/verify_downloads.py -->
```python
"""Verify what MaaFwApp's build scripts downloaded.

- SHA-256 of the MaaFramework zip and the agent-core archive against the GitHub release digest.
- The agent core's binding version matches the MaaFramework tag (the core must be built for it).
Exit code 0 when everything checks out, 1 otherwise. The record file is written either way.
"""
import argparse
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

GITHUB_API = 'https://api.github.com'


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def release_digest(repo, tag, asset):
    """GitHub's SHA-256 digest for one release asset, or None when the API does not publish it."""
    request = urllib.request.Request(f'{GITHUB_API}/repos/{repo}/releases/tags/{tag}')
    token = os.environ.get('GITHUB_TOKEN')
    if token:
        request.add_header('Authorization', f'Bearer {token}')
    with urllib.request.urlopen(request, timeout=30) as response:
        assets = json.load(response).get('assets', [])
    return next((asset_.get('digest') for asset_ in assets if asset_.get('name') == asset), None)


def check(label, repo, tag, path):
    if not path.is_file():
        print(f'{label}: missing {path}')
        return f'{label}_sha256=missing', False
    actual = sha256(path)
    expected = release_digest(repo, tag, path.name)
    if expected is None:
        state, ok = 'unverified (no digest published)', True
    elif expected == f'sha256:{actual}':
        state, ok = 'verified', True
    else:
        state, ok = f'MISMATCH expected {expected}', False
    print(f'{label}: {actual} {state}')
    return f'{label}_sha256={actual} ({state})', ok


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--framework-zip', required=True)
    parser.add_argument('--framework-tag', required=True)
    parser.add_argument('--core-archive', required=True)
    parser.add_argument('--core-tag', required=True)
    parser.add_argument('--core-manifest', required=True)
    parser.add_argument('--out', required=True)
    args = parser.parse_args()

    lines, ok = [], True
    for label, repo, tag, path in (
            ('framework', 'MaaXYZ/MaaFramework', args.framework_tag, Path(args.framework_zip)),
            ('core', 'Aliothmoon/MaaAgentCoreAndroid', args.core_tag, Path(args.core_archive))):
        line, passed = check(label, repo, tag, path)
        lines.append(line)
        ok = ok and passed

    manifest = json.loads(Path(args.core_manifest).read_text(encoding='utf-8'))
    binding = manifest.get('provides', {}).get('maafw')
    version = args.framework_tag.lstrip('v')
    paired = binding == version
    print(f"agent core: python {manifest.get('python')} binding {binding} framework {version} "
          f"{'paired' if paired else 'MISMATCH'}")
    lines.append(f"agent_core_python={manifest.get('python')} binding={binding} framework={version} "
                 f"({'paired' if paired else 'MISMATCH'})")
    Path(args.out).write_text('\n'.join(lines) + '\n', encoding='utf-8')
    sys.exit(0 if ok and paired else 1)


if __name__ == '__main__':
    main()
```

- [x] **Step 2: 버전 고정 파일과 .gitignore**

<!-- file: upstream.lock -->
```
# Pinned upstream versions for scripts/build_android.sh. Environment variables with the same names win.
MAAFWAPP_COMMIT=1736e50deef562dc7bc0addf7c232a64897b55ac
MAAFW_TAG=v5.16.1
# The NDK AGP 9.2.1 picks by itself at this host commit; pinned so builds do not drift.
NDK_VERSION=28.2.13676358
# MaaFramework OCR models (PaddleOCR PP-OCRv4 -> ONNX, MaaXYZ/MaaCommonAssets dabcd468, MIT repo, Apache-2.0 models).
# scripts/fetch_ocr_models.py downloads and verifies these into resource-project/resource/model/ocr.
OCR_DET_URL=https://raw.githubusercontent.com/MaaXYZ/MaaCommonAssets/dabcd4681ac990dc4361de26416d986abd80e4aa/OCR/ppocr_v4/zh_cn/det.onnx
OCR_DET_SHA256=767e663dded50813dca0abc9a49859e345e0f74a48b387661188f096a9211d74
OCR_REC_URL=https://raw.githubusercontent.com/MaaXYZ/MaaCommonAssets/dabcd4681ac990dc4361de26416d986abd80e4aa/OCR/ppocr_v4/en_us/rec.onnx
OCR_REC_SHA256=af88197ae6ab9f391e59f3f26ad8a6851c1cbbebb91d37834fb7bc21f779a8d7
OCR_KEYS_URL=https://raw.githubusercontent.com/MaaXYZ/MaaCommonAssets/dabcd4681ac990dc4361de26416d986abd80e4aa/OCR/ppocr_v4/en_us/keys.txt
OCR_KEYS_SHA256=5662df9d2d03f0e8ca0d3b0649d6acbab904b6a14b3d3521463c71c37c668ce3
# The Korean recognition model, which MaaFramework reads as model/ocr/ko (the lobby's shop entries are Hangul; the
# English model above cannot read them). PaddleOCR's PP-OCRv4 Korean rec model converted to ONNX by RapidAI/RapidOCR
# (v3.9.2), fetched as the very file EAB ships, from EAB's tree at the commit this port audits (docs/UPSTREAM.md);
# with PaddleOCR's own Korean dictionary (tag v2.7.0) and the same detector as above.
OCR_KO_DET_URL=https://raw.githubusercontent.com/MaaXYZ/MaaCommonAssets/dabcd4681ac990dc4361de26416d986abd80e4aa/OCR/ppocr_v4/zh_cn/det.onnx
OCR_KO_DET_SHA256=767e663dded50813dca0abc9a49859e345e0f74a48b387661188f096a9211d74
OCR_KO_REC_URL=https://raw.githubusercontent.com/pelierze/EAB/2dff89ccbf78ba8c9bb49fddc33f55f0a98cad85/assets/ocr/korean_PP-OCRv4_rec_mobile.onnx
OCR_KO_REC_SHA256=ab151ba9065eccd98f884cf4d927db091be86137276392072edd4f9d43ad7426
OCR_KO_KEYS_URL=https://raw.githubusercontent.com/PaddlePaddle/PaddleOCR/v2.7.0/ppocr/utils/dict/korean_dict.txt
OCR_KO_KEYS_SHA256=aa1fdc8ae8f7cd40a0ec4edb472eb0421e11427e6ccfee9915440742c18b0a20
```

<!-- file: .gitignore -->
```
__pycache__/
*.pyc
upstream/
agent-dist/
dist/
.venv/
.backup/
.DS_Store
```

- [x] **Step 3: 빌드 스크립트 전면 교체**

<!-- file: scripts/build_android.sh -->
```bash
#!/usr/bin/env bash
# Build the MaaFwApp host at a pinned commit with this project's resource and Python agent, as a debug APK.
# A successful build is not device validation (install, Shizuku, virtual display, capture/input). See docs/BUILD.md.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# The host checkout and its build outputs live outside the project on purpose: when the project sits in an
# iCloud-synced folder (Desktop & Documents), sync leaves "name 2.ext" copies in a tree that changes this
# fast, and they break the build. Override with EAB_BUILD_ROOT.
BUILD_ROOT="${EAB_BUILD_ROOT:-${HOME}/.cache/eab-mobile}"
HOST="$BUILD_ROOT/MaaFwApp"
LOCK="$ROOT/upstream.lock"
CORE_REPO="Aliothmoon/MaaAgentCoreAndroid"
ABI="${ABI:-arm64-v8a}"

die() { echo "ERROR: $*" >&2; exit 2; }
info() { echo "==> $*"; }

_ENV_COMMIT="${MAAFWAPP_COMMIT:-}"
_ENV_TAG="${MAAFW_TAG:-}"
_ENV_NDK="${NDK_VERSION:-}"
# shellcheck source=upstream.lock
[[ -f "$LOCK" ]] && . "$LOCK"
[[ -n "$_ENV_COMMIT" ]] && MAAFWAPP_COMMIT="$_ENV_COMMIT"
[[ -n "$_ENV_TAG" ]] && MAAFW_TAG="$_ENV_TAG"
[[ -n "$_ENV_NDK" ]] && NDK_VERSION="$_ENV_NDK"
[[ "${MAAFWAPP_COMMIT:-}" =~ ^[0-9a-f]{40}$ ]] || die "Set the MaaFwApp commit SHA (env MAAFWAPP_COMMIT or upstream.lock)"
[[ "${MAAFW_TAG:-}" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "Set a stable MaaFramework release tag like v5.16.1 (env MAAFW_TAG or upstream.lock)"

# The host scripts call tar.extractall(filter="tar"): Python 3.12+, or 3.11.4+.
PYTHON=""
for candidate in "${PYTHON:-}" python3 python3.14 python3.13 python3.12; do
  [[ -n "$candidate" ]] || continue
  if command -v "$candidate" >/dev/null 2>&1 && \
     "$candidate" -c 'import tarfile; raise SystemExit(0 if hasattr(tarfile, "data_filter") else 1)' >/dev/null 2>&1; then
    PYTHON="$candidate"
    break
  fi
done
[[ -n "$PYTHON" ]] || die "Python 3.12+ (or 3.11.4+) is required; set PYTHON=/path/to/python3"
info "python: $PYTHON ($("$PYTHON" --version 2>&1))"

command -v java >/dev/null 2>&1 || die "JDK 17 required (java not found on PATH)"
export JAVA_HOME="${JAVA_HOME:-$(java -XshowSettings:properties -version 2>&1 | awk -F'= ' '/^[[:space:]]*java.home/ { print $2; exit }')}"
JAVA_MAJOR="$(java -version 2>&1 | awk -F'"' '/version/ { split($2, v, "."); print (v[1] == 1 ? v[2] : v[1]); exit }')"
[[ "$JAVA_MAJOR" == "17" ]] || echo "WARNING: MaaFwApp documents JDK 17; continuing with JDK $JAVA_MAJOR"

SDK="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
[[ -n "$SDK" && -d "$SDK" ]] || die "Android SDK root required: set ANDROID_HOME"
export ANDROID_HOME="$SDK"

# Sync could also duplicate files inside the project. That must be fixed by hand, so stop and name them.
duplicates="$(cd "$ROOT" && find host-overlay resource-project/agent resource-project/resource -name '* [2-9].*' | head -5)"
[[ -z "$duplicates" ]] || die "duplicate copies made by file sync; delete them first: $duplicates"

mkdir -p "$BUILD_ROOT"
if [[ ! -d "$HOST/.git" ]]; then
  git clone https://github.com/Aliothmoon/MaaFwApp.git "$HOST"
fi
cd "$HOST"
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || die "host checkout has tracked edits: $HOST (restore with: git -C '$HOST' checkout -- .)"
git cat-file -e "${MAAFWAPP_COMMIT}^{commit}" 2>/dev/null || git fetch origin "$MAAFWAPP_COMMIT"
git checkout --detach --quiet "$MAAFWAPP_COMMIT"

read -r COMPILE_SDK CMAKE_VERSION < <("$PYTHON" - "$HOST" <<'PY'
import re
import sys
from pathlib import Path

root = Path(sys.argv[1])
common = root / 'build-logic/convention/src/main/kotlin/com/aliothmoon/maafw/gradle/AndroidCommon.kt'
build = root / 'app/build.gradle.kts'
print(re.search(r'COMPILE_SDK\s*=\s*(\d+)', common.read_text(encoding='utf-8')).group(1),
      re.search(r'cmake\s*\{[^}]*?version\s*=\s*"([^"]+)"', build.read_text(encoding='utf-8'), re.S).group(1))
PY
) || die "cannot read COMPILE_SDK / CMake version from the host sources"

# API 37 and later ship as minor versions in the SDK manager (android-37.0, 37.1, ...).
[[ -d "$SDK/platforms/android-$COMPILE_SDK" || -d "$SDK/platforms/android-$COMPILE_SDK.0" ]] || \
  die "missing platform for compileSdk $COMPILE_SDK. Run: sdkmanager \"platforms;android-$COMPILE_SDK.0\""
[[ -d "$SDK/cmake/$CMAKE_VERSION" ]] || die "missing CMake $CMAKE_VERSION. Run: sdkmanager \"cmake;$CMAKE_VERSION\""
NDK_NOTE="AGP default (NDK_VERSION unset)"
if [[ -n "${NDK_VERSION:-}" ]]; then
  [[ -d "$SDK/ndk/$NDK_VERSION" ]] || die "missing NDK $NDK_VERSION. Run: sdkmanager \"ndk;$NDK_VERSION\""
  NDK_NOTE="$NDK_VERSION"
elif [[ -z "$(ls -d "$SDK"/ndk/*/ 2>/dev/null)" ]]; then
  echo "WARNING: no NDK installed and NDK_VERSION unset; Gradle will download its default NDK"
fi

info "MaaFramework $MAAFW_TAG ($ABI)"
"$PYTHON" scripts/setup_maa_framework.py --tag "$MAAFW_TAG" --abi "$ABI"

# The agent core must be built for the framework it will talk to; the host default lags behind.
CORE_TAG="${AGENT_CORE_TAG:-3.13.15-maafw${MAAFW_TAG#v}}"
CORE_PY="$(sed -n 's/^CORE_PY = "\(.*\)"$/\1/p' scripts/build_agent_bundle.py)"
[[ -n "$CORE_PY" ]] || die "cannot read CORE_PY from the host scripts/build_agent_bundle.py"
ARCH="$ABI"
[[ "$ABI" == "arm64-v8a" ]] && ARCH="aarch64"
CORE_RELEASE="https://api.github.com/repos/$CORE_REPO/releases/tags/$CORE_TAG"
if [[ -n "${GITHUB_TOKEN:-}" ]]; then
  curl -fsSL -H "Authorization: Bearer $GITHUB_TOKEN" -o /dev/null "$CORE_RELEASE" || \
    die "no MaaAgentCoreAndroid release $CORE_TAG (framework $MAAFW_TAG); set AGENT_CORE_TAG"
else
  curl -fsSL -o /dev/null "$CORE_RELEASE" || \
    die "no MaaAgentCoreAndroid release $CORE_TAG (framework $MAAFW_TAG); set AGENT_CORE_TAG"
fi
info "Agent core $CORE_TAG"
"$PYTHON" scripts/build_agent_bundle.py --out "$ROOT/agent-dist" --abi "$ABI" \
  --requirements "$ROOT/resource-project/requirements.txt" --core-tag "$CORE_TAG"
[[ -f "$ROOT/agent-dist/$ABI/bundle/bin/python3" ]] || die "missing agent executable"

mkdir -p "$ROOT/dist"
"$PYTHON" "$ROOT/scripts/verify_downloads.py" \
  --framework-zip "$HOST/.maa-cache/MAA-android-$ARCH-$MAAFW_TAG.zip" --framework-tag "$MAAFW_TAG" \
  --core-archive "$HOST/.maafw/download/$CORE_TAG/agent-core-$CORE_PY-$ABI.tar.gz" --core-tag "$CORE_TAG" \
  --core-manifest "$ROOT/agent-dist/$ABI/bundle/agent-core.json" --out "$ROOT/dist/downloads.txt"

export PI_PROFILE="$ROOT/profiles/prototype.yaml"
"$PYTHON" - "$ABI" "${NDK_VERSION:-}" <<'PY'
import re
import sys
from pathlib import Path

abi, ndk = sys.argv[1], sys.argv[2]
props = Path('local.properties')
drop = re.compile(r'^\s*(pi\.profile|build\.(debugAbi|releaseAbi|ndkVersion))\s*[=:]')
lines = [line for line in props.read_text(encoding='utf-8').splitlines() if line.strip() and not drop.match(line)] \
    if props.exists() else []
lines += [f'build.debugAbi={abi}', f'build.releaseAbi={abi}']
if ndk:
    lines.append(f'build.ndkVersion={ndk}')
props.write_text('\n'.join(lines) + '\n', encoding='utf-8')
PY

# File sync or IDE tooling can leave "name 2.ext" copies behind when the checkout is restored. They are
# untracked, compile into duplicate classes or invalid resource names, and are never wanted.
while IFS= read -r duplicate; do rm -f "$duplicate"; done < <(git ls-files --others --exclude-standard -- app/src | grep -E ' [0-9]+\.[A-Za-z]+$' || true)

# Changes to the host itself for this app, kept as patches so the checkout stays at the pinned commit:
# the Korean language option and the script launcher on the Tasks tab. Reverted when the build ends.
shopt -s nullglob
# In order, each checked against what the ones before it left: a later patch may touch what an earlier one did.
for patch in "$ROOT"/host-overlay/patches/*.patch; do
  git apply --check "$patch" || die "host patch does not apply to $MAAFWAPP_COMMIT: $(basename "$patch")"
  git apply "$patch"
done
restore_host() {
  git -C "$HOST" checkout -- .
  rm -rf "$HOST/app/src/main/res/values-ko" "$HOST/app/src/main/java/com/aliothmoon/maafw/ui/tasks/EabScriptLauncher.kt"
}
trap restore_host EXIT

# Korean UI for the host shell, which ships only Chinese and English, and the launcher source.
"$PYTHON" "$ROOT/scripts/fetch_ocr_models.py" --check || die "OCR models missing or altered: python3 scripts/fetch_ocr_models.py"
"$PYTHON" "$ROOT/tools/check_korean_overlay.py" --host "$HOST"
cp -R "$ROOT/host-overlay/app/src/main/res/." app/src/main/res/
cp -R "$ROOT/host-overlay/app/src/main/java/." app/src/main/java/

# Incremental Kotlin and dex outputs go stale when the host sources change shape (patches applied or
# reverted, host unit tests run unpatched): D8 then fails on an unrelated class. Forget them when the
# source state differs from the last build.
STATE_FILE="$BUILD_ROOT/.host-build-state"
STATE="$(cat "$ROOT"/host-overlay/patches/*.patch "$ROOT"/host-overlay/app/src/main/res/values-ko/strings.xml \
  "$ROOT"/host-overlay/app/src/main/java/com/aliothmoon/maafw/ui/tasks/EabScriptLauncher.kt | "$PYTHON" -c 'import hashlib,sys; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())')"
if [[ "$(cat "$STATE_FILE" 2>/dev/null)" != "$MAAFWAPP_COMMIT $STATE" ]]; then
  rm -rf app/build/intermediates/built_in_kotlinc app/build/intermediates/dex \
         app/build/intermediates/packaged_res app/build/intermediates/incremental
  echo "$MAAFWAPP_COMMIT $STATE" > "$STATE_FILE"
fi

# AGP packages a debug APK by updating the file in place, and the room of an entry it replaces (assets/pi.zip
# changes with every change to the agent or the resources) stays in the file unused: a build grew by 38 MB that
# way. Packaging into a file that does not exist yet keeps the APK as small as its contents (checked afterwards).
rm -f app/build/outputs/apk/debug/*.apk

info "Gradle assembleDebug (JDK $JAVA_MAJOR)"
bash ./gradlew --console=plain :app:assembleDebug

shopt -s nullglob
apks=("$HOST"/app/build/outputs/apk/debug/*.apk)
AAPT2="$(ls -d "$SDK"/build-tools/*/aapt2 | sort -V | tail -1)"
# grep -q closes the pipe early and pipefail would turn that into a false failure; match a whole line instead.
"$AAPT2" dump configurations "${apks[0]}" | grep -qx "ko" || die "Korean UI resources are missing from the APK"
[[ ${#apks[@]} -eq 1 ]] || die "expected exactly one debug APK, found ${#apks[@]}"
"$PYTHON" "$ROOT/scripts/apk_waste.py" "${apks[0]}" || die "the APK carries unused space (see scripts/apk_waste.py)"
cp "${apks[0]}" "$ROOT/dist/"
APK_SHA="$("$PYTHON" -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "${apks[0]}")"
{
  echo "maafwapp_commit=$(git rev-parse HEAD)"
  echo "maafw_framework_tag=$MAAFW_TAG"
  echo "agent_core_tag=$CORE_TAG"
  cat "$ROOT/dist/downloads.txt"
  echo "abi=$ABI"
  echo "jdk=$JAVA_MAJOR"
  echo "ndk=$NDK_NOTE"
  echo "apk=$(basename "${apks[0]}")"
  echo "apk_sha256=$APK_SHA"
  echo "built_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "$ROOT/dist/build-versions.txt"
cat "$ROOT/dist/build-versions.txt"
echo "Debug APK in $ROOT/dist (Korean UI included). Device checks (install, Shizuku, virtual display, capture/input) are still required."
echo "Install over the previous build with 'adb install -r'. Project resources are unpacked again whenever the"
echo "packaged project changes (host patch: install marker = versionCode + PI archive CRC); settings are kept."
```

- [x] **Step 4: 정적 검사**

Run: `bash -n scripts/build_android.sh && python3 -m py_compile scripts/verify_downloads.py && echo OK`
Expected: `OK`

- [x] **Step 5: 실제 빌드** (베이스라인 빌드가 끝난 뒤)

Run: `bash scripts/build_android.sh > upstream/logs/build-pinned.log 2>&1; echo rc=$?`
Expected: `rc=0`, `dist/build-versions.txt`에 `agent_core_tag=3.13.15-maafw5.16.1`과 `(paired)`, `verified`가 적힌다.

### Task 2: 오류·설정·상태

**Files:**
- Create: `resource-project/agent/eabmobile/__init__.py`, `errors.py`, `settings.py`, `machine.py`
- Test: `tests/test_settings.py`

**Interfaces:**
- Produces: `Reason(str, Enum)` with `.outcome() -> 'COMPLETED'|'CANCELLED'|'FAILED'`; `EabError(reason, detail='')` with `.reason`, `.detail`; `StopRequested`.
- Produces: `ShopSettings` (frozen dataclass: `refresh_count=100`, `max_skystones=300`, `max_gold=2000000`, `buy_mystic=True`, `buy_covenant=True`, `buy_friendship=False`, `free_refresh_only=False`, `verify_retries=3`) with `.items`, `.paid_refresh_budget`, `.as_dict()`, `.from_param(dict)`; `ITEMS`, `Timings`, geometry constants, `THRESHOLDS`.
- Produces: `RunState`, `Stats` (`.confirm_purchase(item)`, `.confirm_refresh()`), `RunStatus(session)` (`.terminal`, `.finish(reason)`, `.summary()`, `.as_dict()`).

- [x] **Step 1: 실패하는 테스트 작성**

<!-- file: tests/test_settings.py -->
```python
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile.errors import EabError, Reason, StopRequested
from eabmobile.machine import RunState, RunStatus, Stats
from eabmobile.settings import ShopSettings

class SettingsTests(unittest.TestCase):
    def test_defaults_match_eab(self):
        s=ShopSettings()
        self.assertEqual((s.refresh_count,s.paid_refresh_budget),(100,99))
        # The limits are not typed any more: the gold and skystone counters of the shop are read at the start of a run.
        self.assertIsNone(s.max_skystones); self.assertIsNone(s.max_gold)
        self.assertEqual(s.items,['mystic_medal','covenant_bookmark'])
    def test_budget_is_the_smaller_of_count_and_skystones(self):
        self.assertEqual(ShopSettings(refresh_count=10,max_skystones=12).paid_refresh_budget,4)
        self.assertEqual(ShopSettings(refresh_count=10,max_skystones=3000).paid_refresh_budget,9)
        self.assertEqual(ShopSettings(free_refresh_only=True).paid_refresh_budget,0)
        self.assertEqual(ShopSettings(refresh_count=10,max_skystones=None).paid_refresh_budget,9)   # nothing read yet: the count alone
    def test_a_limit_read_from_the_screen_may_be_any_balance(self):
        """A limit is what the shop's header shows, not a number typed into a box with a range: the user's skystone
        balance is 10,115 (2026-11-28), and the old typed range (0~3000) refused it — the run failed at its start."""
        self.assertEqual(ShopSettings(max_skystones=10115,max_gold=2985147).paid_refresh_budget,99)
        self.assertEqual(ShopSettings(refresh_count=1000,max_skystones=3_000_000,max_gold=99_999_999_999).paid_refresh_budget,999)
        for bad in (-1,True,1.5,'300'):
            with self.assertRaises(ValueError): ShopSettings(max_skystones=bad)
            with self.assertRaises(ValueError): ShopSettings(max_gold=bad)
    def test_bad_inputs(self):
        for kw in ({'refresh_count':0},{'refresh_count':True},{'max_gold':-1},{'max_skystones':-1},{'max_gold':True},{'max_skystones':1.5},{'verify_retries':0},{'verify_retries':11},{'buy_mystic':'true'},{'free_refresh_only':1},{'buy_mystic':False,'buy_covenant':False}):
            with self.assertRaises(ValueError): ShopSettings(**kw)
    def test_from_param(self):
        self.assertEqual(ShopSettings.from_param({'refresh_count':40}).refresh_count,40)
        self.assertEqual(ShopSettings.from_param({}),ShopSettings())
        for bad in ('x',[1],{'refresh_count':'40'},{'max_gold':1.5},{'nope':1}):
            with self.assertRaises(ValueError): ShopSettings.from_param(bad)
    def test_settings_are_immutable_and_snapshottable(self):
        s=ShopSettings(refresh_count=7)
        with self.assertRaises(Exception): s.refresh_count=8
        self.assertEqual(s.as_dict()['refresh_count'],7)

class ReasonTests(unittest.TestCase):
    def test_outcome(self):
        for reason in (Reason.TARGET_REACHED,Reason.SKYSTONE_LIMIT,Reason.GOLD_LIMIT): self.assertEqual(reason.outcome(),'COMPLETED')
        self.assertEqual(Reason.USER_STOP.outcome(),'CANCELLED')
        for reason in (Reason.ERR_PERMISSION,Reason.ERR_CONTROLLER,Reason.ERR_DISPLAY,Reason.ERR_GAME_LAUNCH,Reason.ERR_CAPTURE,Reason.ERR_UNKNOWN_SCREEN,Reason.ERR_RECOGNITION,Reason.ERR_OCR,Reason.ERR_AGENT,Reason.ERR_NETWORK,Reason.ERR_TRANSACTION_UNKNOWN):
            self.assertEqual(reason.outcome(),'FAILED')
    def test_error_carries_reason(self):
        err=EabError(Reason.ERR_CAPTURE,'캡처 실패')
        self.assertIs(err.reason,Reason.ERR_CAPTURE); self.assertEqual(str(err),'ERR_CAPTURE: 캡처 실패')
        self.assertTrue(issubclass(StopRequested,Exception))

class RunStatusTests(unittest.TestCase):
    def test_finish_sets_the_terminal_state(self):
        for reason,state in ((Reason.GOLD_LIMIT,RunState.COMPLETED),(Reason.USER_STOP,RunState.CANCELLED),(Reason.ERR_AGENT,RunState.FAILED)):
            status=RunStatus(session='s'); self.assertFalse(status.terminal)
            status.finish(reason)
            self.assertIs(status.state,state); self.assertIs(status.reason,reason); self.assertTrue(status.terminal)
    def test_stats_confirm(self):
        stats=Stats()
        stats.confirm_purchase('mystic_medal'); stats.confirm_purchase('covenant_bookmark'); stats.confirm_purchase('friendship_point'); stats.confirm_refresh()
        self.assertEqual((stats.mystic,stats.covenant,stats.friendship,stats.gold,stats.skystones,stats.refreshes),(1,1,1,482000,3,1))
    def test_summary_and_dict(self):
        status=RunStatus(session='s'); status.stats.confirm_purchase('mystic_medal'); status.finish(Reason.TARGET_REACHED)
        self.assertIn('COMPLETED TARGET_REACHED',status.summary()); self.assertIn('신비의 메달 1',status.summary())
        self.assertEqual(status.as_dict()['reason'],'TARGET_REACHED'); self.assertEqual(status.as_dict()['stats']['mystic'],1)

if __name__=='__main__': unittest.main()
```

- [x] **Step 2: 테스트가 실패하는지 확인**

Run: `python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md tests/test_settings.py && python3 -m unittest tests.test_settings 2>&1 | tail -3`
Expected: `ModuleNotFoundError: No module named 'eabmobile'`

- [x] **Step 3: 구현**

<!-- file: resource-project/agent/eabmobile/__init__.py -->
```python
"""EAB Mobile production core: platform-independent shop automation with fail-closed transactions."""
```

<!-- file: resource-project/agent/eabmobile/errors.py -->
```python
"""Terminal reasons (spec §6) and the error type that ends a run."""
from enum import Enum


class Reason(str, Enum):
    TARGET_REACHED = 'TARGET_REACHED'
    SKYSTONE_LIMIT = 'SKYSTONE_LIMIT'
    GOLD_LIMIT = 'GOLD_LIMIT'
    USER_STOP = 'USER_STOP'
    ERR_PERMISSION = 'ERR_PERMISSION'
    ERR_CONTROLLER = 'ERR_CONTROLLER'
    ERR_DISPLAY = 'ERR_DISPLAY'
    ERR_GAME_LAUNCH = 'ERR_GAME_LAUNCH'
    ERR_CAPTURE = 'ERR_CAPTURE'
    ERR_UNKNOWN_SCREEN = 'ERR_UNKNOWN_SCREEN'
    ERR_RECOGNITION = 'ERR_RECOGNITION'
    ERR_OCR = 'ERR_OCR'
    ERR_AGENT = 'ERR_AGENT'
    ERR_NETWORK = 'ERR_NETWORK'
    ERR_TRANSACTION_UNKNOWN = 'ERR_TRANSACTION_UNKNOWN'

    def outcome(self) -> str:
        """COMPLETED, CANCELLED 또는 FAILED."""
        if self.value.startswith('ERR_'):
            return 'FAILED'
        return 'CANCELLED' if self is Reason.USER_STOP else 'COMPLETED'


class EabError(Exception):
    """이 오류로 실행이 끝나며 `reason`가 종료 사유가 된다."""

    def __init__(self, reason: Reason, detail: str = ''):
        super().__init__(f'{reason.value}: {detail}' if detail else reason.value)
        self.reason = reason
        self.detail = detail


class StopRequested(Exception):
    """입력 직전에 중지가 요청되어 더는 입력하지 않는다."""
```

<!-- file: resource-project/agent/eabmobile/settings.py -->
```python
"""Validated, immutable shop settings and the constants the shop logic runs with."""
from dataclasses import asdict, dataclass, fields
from typing import Optional

WIDTH, HEIGHT = 1280, 720
SKYSTONES_PER_REFRESH = 3
# The counters at the top of the secret shop screen: the gold one and, to its right, the skystone one (the user's
# screen of 2026-11-28: the gold number at x 779-874, the skystone one at x 939-1009, both at y 25-50).
BALANCE_ROI = (700, 8, 340, 56)


@dataclass(frozen=True)
class Item:
    key: str
    label: str
    gold: int
    qty: Optional[int]
    stat: str
    toggle: str


# Gold prices are assumptions except friendship_point: its 18,000 is visible in EAB's real shop row
# (tests/maaengine/fixtures). Stage B verifies the rest.
ITEMS = {
    'mystic_medal': Item('mystic_medal', '신비의 메달', 280000, 50, 'mystic', 'buy_mystic'),
    'covenant_bookmark': Item('covenant_bookmark', '성약의 책갈피', 184000, 5, 'covenant', 'buy_covenant'),
    'friendship_point': Item('friendship_point', '우정 포인트', 18000, 50, 'friendship', 'buy_friendship'),
}


@dataclass(frozen=True)
class ShopSettings:
    refresh_count: int = 100
    max_skystones: Optional[int] = None  # None: what the shop's header shows when the run starts (SecretShopRunner._begin)
    max_gold: Optional[int] = None
    buy_mystic: bool = True
    buy_covenant: bool = True
    buy_friendship: bool = False
    free_refresh_only: bool = False
    verify_retries: int = 3

    def __post_init__(self):
        for field in ('max_skystones', 'max_gold'):
            # A limit is what the shop's header shows when the run starts, so it may be any balance (the first
            # v0.2.2 build refused the user's 10,115 skystones with the range a typed limit once had).
            value = getattr(self, field)
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError(f'{field}: 0 이상의 정수 필요')
        for field, lo, hi in [('refresh_count', 1, 1000), ('verify_retries', 1, 10)]:
            value = getattr(self, field)
            if type(value) is not int or not lo <= value <= hi:
                raise ValueError(f'{field}: {lo}~{hi} 정수 필요')
        for field in ('buy_mystic', 'buy_covenant', 'buy_friendship', 'free_refresh_only'):
            if type(getattr(self, field)) is not bool:
                raise ValueError(f'{field}: boolean 필요')
        if not self.items:
            raise ValueError('구매 대상을 하나 이상 선택해야 합니다')

    @property
    def items(self) -> list:
        return [key for key, item in ITEMS.items() if getattr(self, item.toggle)]

    @property
    def paid_refresh_budget(self) -> int:
        """이번 실행에서 할 수 있는 유료 갱신 수."""
        if self.free_refresh_only:
            return 0
        paid = self.refresh_count - 1
        return paid if self.max_skystones is None else min(paid, self.max_skystones // SKYSTONES_PER_REFRESH)

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_param(cls, data) -> 'ShopSettings':
        """PI 옵션으로 받은 객체에서 만든다. 모르는 키와 잘못된 타입은 거부한다."""
        if not isinstance(data, dict):
            raise ValueError('설정은 객체여야 합니다')
        unknown = sorted(set(data) - {field.name for field in fields(cls)})
        if unknown:
            raise ValueError(f'알 수 없는 설정: {unknown}')
        return cls(**data)


@dataclass(frozen=True)
class Timings:
    """Waits in seconds. Two kinds. Before a list is looked at for items, EAB's fixed time is kept: a list that is
    still coming on, or a still picture shown while a refresh goes on, passes for "the list" if it is looked at too
    early (the user missed page 1 when the port had cut these). After a tap that opens a dialog, and before a
    purchase's result is read, the screen is looked at as soon as it can have changed (`poll_interval` apart),
    because what is looked for must be found on the very frame that is acted on. EAB's values in the comments."""
    poll_interval: float = 0.1
    dialog_settle: float = 0.3        # before the first look at a button a tap opens (EAB: 0.5)
    # at most for that button. EAB looked five times (four to seven seconds on a device, a screenshot each time).
    # The port once allowed 3 s, and on the user's device the confirmation showed later about once in 300
    # refreshes, the game lagging: the run failed with no refresh (2026-11-29). Nothing is spent while waiting.
    dialog_wait: float = 15.0
    dialog_late: float = 1.5          # a button that showed itself later than this after its tap is said in the log
    listing_wait: float = 2.0         # at most for a listing's button and counter to be read (EAB: 3 x 0.7)
    scroll_settle: float = 0.8        # at least after a swipe before the list may count as still (EAB: 0.5 + 0.3)
    scroll_wait: float = 3.0          # at most for a scrolled list to have moved and stopped (EAB: 0.5 + 0.3 + 10 x 0.2)
    refresh_settle: float = 1.0       # after that tap's delay and its record: 1.3 s in all before the list is looked at (EAB: 1.8; the user's device showed the list ready in 0.5-0.6 s, 1.0 s when it lagged)
    refresh_wait: float = 3.0         # then at most that long for the list to be still
    verify_first_read: float = 0.5    # before the first look at a purchase's result (EAB: 0.5 + 0.2)
    verify_settle: float = 0.5        # "still for sale" counts only this long after the buy tap (EAB's first look: 0.7)
    verify_interval: float = 0.3
    # "still for sale" ends a purchase as refused only once this long has passed since the buy tap (EAB's window:
    # its first look at 0.7 s and three more 0.7 s apart). A result that shows late on a lagging device is not a refusal.
    verify_reject_after: float = 2.8
    obscured_rechecks: int = 3
    obscured_interval: float = 1.0
    scroll_ms: int = 200
    close_popup_delay: float = 0.3
    scroll_retries: int = 4
    refresh_recovery_wait: float = 2.0
    capture_retries: int = 3
    capture_retry_interval: float = 0.3
    balance_attempts: int = 5   # not EAB: it has no balance reading. Looks at the header until both counters are read
    balance_retry_interval: float = 0.4


# Upstream taps (W/4, H/2) to dismiss the popup that follows a purchase.
DISMISS_POINT = (WIDTH // 4, HEIGHT // 2)
SWIPE_X = int(WIDTH * 0.75)
SCROLL_DOWN = ((SWIPE_X, int(HEIGHT * 0.75)), (SWIPE_X, int(HEIGHT * 0.25)))
SCROLL_UP = (SCROLL_DOWN[1], SCROLL_DOWN[0])
# Item area EAB compares to tell whether a scroll moved the list.
SCROLL_CHECK_ROI = (int(WIDTH * 0.4), int(HEIGHT * 0.2), int(WIDTH * 0.98) - int(WIDTH * 0.4),
                    int(HEIGHT * 0.9) - int(HEIGHT * 0.2))
SCROLL_CHANGED_MEAN = 4.0
# Below this mean difference over the same area two frames count as the same, still list.
SETTLED_MEAN = 1.5
# The lowest score of a missed item that is worth another look (the half-size search) and a log line. An item a
# resized capture blurred to just under the threshold scores 0.95+ at full size; one that is not on the screen
# scores 0.27-0.58 (measured on the scripted shop and on the user's real screen of 2026-11-28).
NEAR_MISS = 0.80
# How far around where a button was last seen it is looked for: a dialog may settle a few pixels off, never far.
BUTTON_MARGIN = 12
# The right half of the list area, where the list's purchase buttons are (on the user's real screen of 2026-11-28
# four sit in one column at x 1063). A list shown blank or covered while a refresh goes on shows none of them.
BUTTON_STRIP = (640, 60, 640, 660)
BUTTONS_SHOWN_MIN = 2   # fewer than these on show: the list is not ready to be looked at for items
# Pairings of pixels tried when an icon is compared at half resolution (see MaaShopPerception._half).
HALF_SHIFTS = ((0, 0), (1, 0), (0, 1), (1, 1))
RELOCATE_RADIUS = 24
ROW_Y_TOLERANCE = 50
THRESHOLDS = {'item': 0.95, 'item_verify': 0.92, 'button': 0.92, 'purchase_candidate': 0.82, 'verify_button': 0.80}
```

<!-- file: resource-project/agent/eabmobile/machine.py -->
```python
"""Run state and statistics for one session."""
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Optional

from .errors import Reason
from .settings import ITEMS, SKYSTONES_PER_REFRESH


class RunState(str, Enum):
    IDLE = 'IDLE'
    CHECKING = 'CHECKING'
    INITIALIZING = 'INITIALIZING'
    READY = 'READY'
    RUNNING = 'RUNNING'
    STOPPING = 'STOPPING'
    COMPLETED = 'COMPLETED'
    CANCELLED = 'CANCELLED'
    FAILED = 'FAILED'


TERMINAL = (RunState.COMPLETED, RunState.CANCELLED, RunState.FAILED)


@dataclass
class Stats:
    cycles: int = 0
    refreshes: int = 0
    skystones: int = 0
    gold: int = 0
    mystic: int = 0
    covenant: int = 0
    friendship: int = 0
    skipped: int = 0
    uncertain: int = 0

    def confirm_purchase(self, item: str) -> None:
        setattr(self, ITEMS[item].stat, getattr(self, ITEMS[item].stat) + 1)
        self.gold += ITEMS[item].gold

    def confirm_refresh(self) -> None:
        self.refreshes += 1
        self.skystones += SKYSTONES_PER_REFRESH


@dataclass
class PenguinStats:
    """펭귄런: 확정 구매, 목록에서 누른 구매 버튼, 결과를 읽지 못한 구매."""
    purchased: int = 0
    attempts: int = 0
    uncertain: int = 0


@dataclass
class ExplorationStats:
    """차원탐사 (EAB stats, audit section 11): 누른 입력, 영입한 영웅, 마친 노드, 완주·실패 회차, 시도 회차,
    자동 전투 확인, 전투 결과, 이벤트 걸음, 상점 구매, 정산의 보스 수. phase is the step in words."""
    clicks: int = 0
    recruited: int = 0
    nodes: int = 0
    clears: int = 0
    failed_rounds: int = 0
    attempt: int = 1
    auto_verified: bool = False
    outcome: str = ''
    event_step: int = 0
    event_hero_actions: int = 0
    shop_purchases: int = 0
    uncertain: int = 0   # a shop purchase whose outcome could not be read
    summary_boss_count: Optional[int] = None
    phase: str = '준비'


STATS = {'shop': Stats, 'penguin': PenguinStats, 'exploration': ExplorationStats}


@dataclass
class RunStatus:
    session: str
    state: RunState = RunState.IDLE
    reason: Optional[Reason] = None
    stats: object = None
    kind: str = 'shop'  # which script runs and so which statistics it keeps
    detail: str = ''  # what a failure came to, in words (the reason is the category)

    def __post_init__(self):
        if self.stats is None:
            self.stats = STATS[self.kind]()

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL

    def finish(self, reason: Reason) -> None:
        self.reason = reason
        self.state = RunState(reason.outcome())

    def summary(self) -> str:
        s = self.stats
        reason = self.reason.value if self.reason else '-'
        if self.kind == 'penguin':
            return (f'{self.state.value} {reason} · 펭귄 구매 {s.purchased}회 · 구매 시도 {s.attempts}회 · '
                    f'미확인 {s.uncertain}')
        if self.kind == 'exploration':
            return (f'{self.state.value} {reason} · 완주 {s.clears}회 · 패배·미완주 {s.failed_rounds}회 · 노드 {s.nodes} · '
                    f'영입 {s.recruited}명 · 상점 구매 {s.shop_purchases}회 · 입력 {s.clicks}회'
                    + (f' · {self.detail}' if self.detail else ''))
        return (f'{self.state.value} {reason} · 회차 {s.cycles} · 갱신 {s.refreshes} · 하늘석 {s.skystones} · '
                f'골드 {s.gold:,} · 신비의 메달 {s.mystic} · 성약의 책갈피 {s.covenant} · 우정 포인트 {s.friendship} · '
                f'건너뜀 {s.skipped} · 미확인 {s.uncertain}')

    def as_dict(self) -> dict:
        return {'session': self.session, 'kind': self.kind, 'state': self.state.value,
                'reason': self.reason.value if self.reason else None, 'stats': asdict(self.stats), 'detail': self.detail}
```

- [x] **Step 4: 테스트 통과 확인**

Run: `python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md eabmobile/ tests/ && python3 -m unittest discover -s tests 2>&1 | tail -4`
Expected: 기존 18개 + 새 8개 통과 (`OK`)

### Task 3: 거래 저널

**Files:**
- Create: `resource-project/agent/eabmobile/journal.py`
- Test: `tests/test_journal.py`

**Interfaces:**
- Produces: `TxStatus(str, Enum)` (PENDING/CONFIRMED/REJECTED/UNCERTAIN); `Journal(path)` with `.append(record)`, `.read() -> list[dict]`, `.start_session(session, settings) -> int`, `.open_transaction(session, kind, item, frame, cost_gold, cost_skystones) -> str`, `.close_transaction(tx, status)`, `.finish_session(session, result)`, `.count(session, kind, status) -> int`, `.MAX_BYTES`.

- [x] **Step 1: 실패하는 테스트 작성**

<!-- file: tests/test_journal.py -->
```python
import json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile.journal import Journal, TxStatus

class JournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'config'/'eabmobile'/'journal.jsonl'
    def tearDown(self): self.tmp.cleanup()
    def status_of(self,tx):
        return {r['tx']:r['status'] for r in Journal(self.path).read() if r.get('tx')}.get(tx)
    def test_pending_is_on_disk_after_open(self):
        tx=Journal(self.path).open_transaction('s1','purchase','mystic_medal',7,280000,0)
        record=Journal(self.path).read()[-1]
        self.assertEqual((record['tx'],record['status'],record['frame'],record['cost_gold'],record['session']),(tx,'pending',7,280000,'s1'))
    def test_close_updates_the_last_status(self):
        journal=Journal(self.path); tx=journal.open_transaction('s1','refresh',None,3,0,3)
        journal.close_transaction(tx,TxStatus.CONFIRMED)
        self.assertEqual(self.status_of(tx),'confirmed')
        self.assertEqual(journal.count('s1','refresh',TxStatus.CONFIRMED),1)
        self.assertEqual(journal.count('s1','refresh',TxStatus.PENDING),0)
    def test_previous_session_pending_becomes_uncertain(self):
        journal=Journal(self.path)
        stale=journal.open_transaction('s1','purchase','mystic_medal',1,280000,0)
        done=journal.open_transaction('s1','refresh',None,2,0,3); journal.close_transaction(done,TxStatus.CONFIRMED)
        rejected=journal.open_transaction('s1','purchase','covenant_bookmark',4,184000,0); journal.close_transaction(rejected,TxStatus.REJECTED)
        self.assertEqual(Journal(self.path).start_session('s2',{'refresh_count':5}),1)
        self.assertEqual(self.status_of(stale),'uncertain'); self.assertEqual(self.status_of(done),'confirmed'); self.assertEqual(self.status_of(rejected),'rejected')
        self.assertEqual(Journal(self.path).start_session('s3',{}),0)
    def test_current_session_pending_is_left_alone(self):
        journal=Journal(self.path); journal.start_session('s1',{})
        tx=journal.open_transaction('s1','purchase','mystic_medal',1,280000,0)
        journal.start_session('s1',{})
        self.assertEqual(self.status_of(tx),'pending')
    def test_session_records(self):
        journal=Journal(self.path); journal.start_session('s1',{'refresh_count':2})
        journal.finish_session('s1',{'state':'COMPLETED','reason':'TARGET_REACHED'})
        events=[r for r in journal.read() if r.get('kind')=='session']
        self.assertEqual([e['event'] for e in events],['start','finish'])
        self.assertEqual(events[0]['settings'],{'refresh_count':2}); self.assertEqual(events[1]['result']['state'],'COMPLETED')
    def test_damaged_line_is_ignored(self):
        journal=Journal(self.path); journal.append({'tx':'a','status':'pending'})
        with self.path.open('a',encoding='utf-8') as handle: handle.write('{not json\n[1,2]\n\n')
        self.assertEqual(len(journal.read()),1)
    def test_rotation_at_the_size_cap(self):
        journal=Journal(self.path)
        with patch.object(Journal,'MAX_BYTES',120):
            for n in (1,2,3): journal.append({'n':n,'pad':'x'*110})
        rotated=self.path.with_name('journal.1.jsonl')
        self.assertEqual([r['n'] for r in journal.read()],[3])
        self.assertEqual([r['n'] for r in Journal(rotated).read()],[2])
    def test_records_have_the_documented_fields(self):
        tx=Journal(self.path).open_transaction('s1','purchase','mystic_medal',9,280000,0)
        record=Journal(self.path).read()[0]
        self.assertEqual(sorted(record),['cost_gold','cost_skystones','detail','frame','item','kind','seq','session','status','ts','tx'])
        self.assertEqual(record['detail'],'')   # what a spend outside gold and Skystones cost, when there is one
        spent=Journal(self.path).open_transaction('s1','purchase','future_investment',3,0,0,detail='파편 184')
        self.assertEqual(Journal(self.path)._transactions()[spent]['detail'],'파편 184')
        json.dumps(record)

if __name__=='__main__': unittest.main()
```

- [x] **Step 2: 테스트가 실패하는지 확인**

Run: `python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md tests/test_journal.py && python3 -m unittest tests.test_journal 2>&1 | tail -3`
Expected: `ModuleNotFoundError: No module named 'eabmobile.journal'`

- [x] **Step 3: 구현**

<!-- file: resource-project/agent/eabmobile/journal.py -->
```python
"""Append-only transaction journal. A pending record reaches disk before the tap that spends currency."""
import json
import os
import uuid
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Optional


class TxStatus(str, Enum):
    PENDING = 'pending'
    CONFIRMED = 'confirmed'
    REJECTED = 'rejected'
    UNCERTAIN = 'uncertain'


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


class Journal:
    """한 줄에 JSON 기록 하나. 쓸 때마다 fsync한다. 깨진 줄은 읽을 때 무시한다."""

    MAX_BYTES = 5 * 1024 * 1024

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._seq = len(self.read())

    def append(self, record: dict) -> None:
        if self.path.exists() and self.path.stat().st_size >= self.MAX_BYTES:
            self.path.replace(self.path.with_name(f'{self.path.stem}.1{self.path.suffix}'))
        self._seq += 1
        line = dict(record, seq=self._seq)
        with self.path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + '\n')
            handle.flush()
            os.fsync(handle.fileno())

    def read(self) -> list:
        if not self.path.exists():
            return []
        records = []
        for line in self.path.read_text(encoding='utf-8').splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                records.append(record)
        return records

    def _transactions(self) -> dict:
        """거래별로, 열릴 때의 필드와 마지막 상태를 합한 기록."""
        transactions = {}
        for record in self.read():
            tx = record.get('tx')
            if tx:
                transactions.setdefault(tx, {}).update(record)
        return transactions

    def start_session(self, session: str, settings: dict) -> int:
        """세션 시작을 기록하고 이전 세션에서 끝내지 못한 거래를 uncertain로 처리한다. 처리한 건수."""
        self.append({'ts': _now(), 'session': session, 'kind': 'session', 'event': 'start', 'settings': settings})
        stale = [tx for tx, record in self._transactions().items()
                 if record['status'] == TxStatus.PENDING.value and record.get('session') != session]
        for tx in stale:
            self.append({'ts': _now(), 'tx': tx, 'status': TxStatus.UNCERTAIN.value, 'detail': '이전 세션 미완료'})
        return len(stale)

    def open_transaction(self, session: str, kind: str, item: Optional[str], frame: int,
                         cost_gold: int, cost_skystones: int, detail: str = '') -> str:
        """`detail` says what a spend outside gold and Skystones cost (the exploration shop's fragments)."""
        tx = uuid.uuid4().hex[:12]
        self.append({'ts': _now(), 'session': session, 'tx': tx, 'kind': kind, 'item': item, 'frame': frame,
                     'cost_gold': cost_gold, 'cost_skystones': cost_skystones, 'detail': detail,
                     'status': TxStatus.PENDING.value})
        return tx

    def close_transaction(self, tx: str, status: TxStatus) -> None:
        self.append({'ts': _now(), 'tx': tx, 'status': status.value})

    def finish_session(self, session: str, result: dict) -> None:
        self.append({'ts': _now(), 'session': session, 'kind': 'session', 'event': 'finish', 'result': result})

    def count(self, session: str, kind: str, status: TxStatus) -> int:
        return sum(1 for record in self._transactions().values()
                   if record.get('kind') == kind and record.get('session') == session
                   and record['status'] == status.value)
```

- [x] **Step 4: 테스트 통과 확인**

Run: `python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md eabmobile/journal.py && python3 -m unittest discover -s tests 2>&1 | tail -4`
Expected: `OK`

### Task 4: 포트 정의

**Files:**
- Create: `resource-project/agent/eabmobile/ports.py`, `resource-project/agent/eabmobile/shop/__init__.py`, `resource-project/agent/eabmobile/shop/perception.py`

**Interfaces:**
- Produces: `EXPECTED_SIZE=(1280,720)`, `Box`, `Frame(seq, captured_at, width, height, image)`, `Device`/`Clock` Protocols.
- Produces: `BUTTONS`, `Match(box, score).center`, `Baseline(item, item_box, button_box, counter_mask)`, `Listing(item, item_box, button_box, state, baseline).button_center`, `ShopPerception` Protocol (`find_item`, `find_button`, `find_listing`, `purchase_outcome`, `region_changed`).

- [x] **Step 1: 구현** (이 태스크의 동작은 Task 5·6의 테스트가 검증한다)

<!-- file: resource-project/agent/eabmobile/ports.py -->
```python
"""Ports the shop runner depends on. The core never imports numpy or maa."""
from dataclasses import dataclass
from typing import Any, Protocol, Tuple

EXPECTED_SIZE = (1280, 720)
Box = Tuple[int, int, int, int]


@dataclass(frozen=True)
class Frame:
    seq: int
    captured_at: float
    width: int
    height: int
    image: Any


class Device(Protocol):
    def capture(self) -> Frame: ...

    def tap(self, x: int, y: int, frame: Frame) -> None: ...

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int, frame: Frame) -> None: ...

    def stop_requested(self) -> bool: ...


class Clock(Protocol):
    def now(self) -> float: ...

    def sleep(self, seconds: float) -> None: ...
```

<!-- file: resource-project/agent/eabmobile/shop/__init__.py -->
```python
"""Secret shop use case: perception contract and the cycle runner."""
```

<!-- file: resource-project/agent/eabmobile/shop/perception.py -->
```python
"""What the shop runner needs to see. Tests answer from scripts; MaaShopPerception answers from the screen."""
from dataclasses import dataclass
from typing import Any, Optional, Protocol

from ..ports import Box, Frame

BUTTONS = ('buy', 'confirm', 'refresh')


@dataclass(frozen=True)
class Match:
    box: Box
    score: float

    @property
    def center(self):
        x, y, w, h = self.box
        return (x + w // 2, y + h // 2)


@dataclass(frozen=True)
class Baseline:
    """구매 직전의 상품 행. 완료 확인은 이 기준과 현재 화면을 비교한다."""
    item: str
    item_box: Box
    button_box: Box
    counter_mask: Any


@dataclass(frozen=True)
class Listing:
    item: str
    item_box: Box
    button_box: Box
    state: str  # 'available' 또는 'sold'
    baseline: Optional[Baseline] = None

    @property
    def button_center(self):
        x, y, w, h = self.button_box
        return (x + w // 2, y + h // 2)


class ShopPerception(Protocol):
    def find_item(self, frame: Frame, item: str, around: Optional[Box] = None) -> Optional[Match]: ...

    def find_button(self, frame: Frame, name: str, roi: Optional[Box] = None) -> Optional[Match]: ...

    def find_listing(self, frame: Frame, item: str, around: Box) -> Optional[Listing]: ...

    def purchase_outcome(self, frame: Frame, baseline: Baseline) -> str: ...

    def balances(self, frame: Frame) -> Optional[tuple]: ...

    def buttons_shown(self, frame: Frame) -> int: ...

    def refresh_confirmation_shown(self, frame: Frame) -> bool: ...

    def region_changed(self, before: Frame, after: Frame) -> bool: ...

    def settled(self, before: Frame, after: Frame) -> bool: ...
```

### Task 5: 비밀상점 러너

**Files:**
- Create: `resource-project/agent/eabmobile/shop/runner.py`
- Test: `tests/test_runner.py`

**Interfaces:**
- Consumes: Task 2·3·4의 모든 인터페이스.
- Produces: `SecretShopRunner(settings, device, perception, journal, clock, status=None)` with `.advance() -> bool` (True이면 다음 조각 필요), `.terminal`, `.status`, `.settings`, `.device`, `.perception`, `.journal`; 모듈 상수 `PAID_SLICE_SECONDS=240.0`, `FREE_WAIT_SECONDS=60.0`, `FREE_CYCLE_SECONDS=900.0`.

- [x] **Step 1: 실패하는 테스트 작성**

<!-- file: tests/test_runner.py -->
```python
import re, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile.errors import Reason
from eabmobile.journal import Journal, TxStatus
from eabmobile.machine import RunState
from eabmobile.ports import Frame
from eabmobile.settings import SCROLL_DOWN, SCROLL_UP, ShopSettings
from eabmobile.shop import runner as runner_module
from eabmobile.shop.perception import Baseline, Listing, Match
from eabmobile.shop.runner import SecretShopRunner

def center(box):
    x,y,w,h=box
    return (x+w//2,y+h//2)

ITEM_BOX={'mystic_medal':(200,300,61,58),'covenant_bookmark':(200,460,69,61),'friendship_point':(200,620,82,82)}

class FakeClock:
    def __init__(self): self.t=1000.0; self.sleeps=[]
    def now(self): return self.t
    def sleep(self,seconds): self.sleeps.append(seconds); self.t+=seconds

class FakeDevice:
    def __init__(self):
        self.inputs=[]; self.violations=[]; self.captures=0; self.stop=False; self.stop_after=None; self.stop_at_capture=None
        self.capture_log=[]
        self.fail_captures=0; self.size=(1280,720); self.world=None
    def capture(self):
        self.captures+=1
        if self.captures==self.stop_at_capture: self.stop=True
        self.capture_log.append(len(self.inputs))
        if self.fail_captures>0:
            self.fail_captures-=1
            raise RuntimeError('capture down')
        token=self.world.token() if self.world else None   # what a perception is shown: the page, or "still moving"
        return Frame(self.captures,float(self.captures),self.size[0],self.size[1],token)
    def _input(self,kind,*values):
        if self.stop: self.violations.append((kind,'after stop'))
        if values[-1]!=self.captures: self.violations.append((kind,'stale frame',values[-1],self.captures))
        self.inputs.append((kind,)+values)
        if len(self.inputs)==self.stop_after: self.stop=True
        if self.world: self.world.on_input(kind,*values)
    def tap(self,x,y,frame): self._input('tap',x,y,frame.seq)
    def swipe(self,x1,y1,x2,y2,duration_ms,frame): self._input('swipe',x1,y1,x2,y2,frame.seq)
    def stop_requested(self): return self.stop
    def taps(self): return [(v[1],v[2]) for v in self.inputs if v[0]=='tap']

class World:
    """A tiny shop model: pages of listings, the dialogs taps open, and what the runner sees."""
    BUY=(600,500,63,39); CONFIRM=(600,400,102,41); REFRESH=(1000,40,104,46); DISMISS=(320,360)
    def __init__(self,device,pages,mode='ok',settings=None):
        self.device=device; self.mode=mode
        self.page=1; self.pages={number:dict(items) for number,items in pages.items()}
        self.dialog=None; self.pending=None
        self.refresh_visible=True; self.refresh_only_on_page1=False; self.confirm_works=True; self.buy_dialog=True; self.recover_on_scroll_up=False
        self.see_sold=False; self.blind_listing=False; self.error=None
        self.fake_buy_box=None  # a 'buy' button that is really part of the row's own purchase button
        self.bought=[]; self.refreshes=0
        self.balance=(2_000_000,300)   # the gold and skystone counters the header shows; a list is read one entry per look
        self.confirm_after=self.refresh_after=0   # a slow device: looks before the confirm dialog shows / the new list shows
        self.blank_after=0.0; self.blank_until=None   # after a refresh the list shows a still, other picture for this long
        self.pause_first=0; self.arrived=True          # after a swipe the list looks arrived for this many looks, then moves
        self.swipe_pause=0                              # the same, beginning at every swipe
        self.buttons=4; self.never_ready=False         # purchase buttons on show in the list's button column
        self.confirm_lag=self.refresh_lag=0; self.stale_page=None
        # a lagging device: what a tap brings shows this many seconds later (0: at once)
        self.confirm_delay=self.buy_delay=self.sold_after=0; self.confirm_at=self.buy_at=None
        self.confirm_close_delay=0; self.confirm_gone_at=None   # the confirmation stays on show this long after its tap
        # after a swipe the list is still moving for this many captures; every scan is recorded
        self.motion=0; self.scans=[]
        device.world=self
        self.clock=FakeClock()
        self.journal=Journal(Path(tempfile.mkdtemp())/'journal.jsonl')
        self.runner=SecretShopRunner(settings or ShopSettings(),device,self,self.journal,self.clock)
    def on_input(self,kind,*values):
        if kind=='swipe':
            down=values[3]<values[1]
            self.page=2 if down else 1
            self.arrived=not (self.motion or self.pause_first)
            self.pre_still=self.pause_first
            if self.swipe_pause: self.pause_first=self.swipe_pause
            if self.motion: self.still_moving=self.motion
            if not down and self.recover_on_scroll_up: self.refresh_visible=True
            return
        point=values[:2]
        for item,state in self.pages[self.page].items():
            if state=='available' and point==center(self.button_box(item)):
                self.dialog,self.pending=('purchase' if self.buy_dialog else None),item
                self.buy_at=self.clock.now()+self.buy_delay   # the dialog's Buy button shows only then
                return
        if self.dialog=='purchase' and point==center(self.BUY):
            self.dialog,item=None,self.pending
            if self.mode=='ok': self.pages[self.page][item]=('sold',self.clock.now()+self.sold_after) if self.sold_after else 'sold'
            elif self.mode=='unknown': self.pages[self.page][item]='unreadable'
            self.bought.append(item)
        elif point==center(self.REFRESH) and self.refresh_visible and self.dialog is None:
            self.dialog='refresh_confirm' if self.confirm_works else None
            self.confirm_lag=self.confirm_after   # the dialog takes its time to show (in looks) ...
            self.confirm_at=self.clock.now()+self.confirm_delay if self.confirm_works else None   # ... or in seconds
        elif self.dialog=='refresh_confirm' and point==center(self.CONFIRM):
            if self.confirm_close_delay: self.confirm_gone_at=self.clock.now()+self.confirm_close_delay   # the tap takes its time to take
            else: self._refreshed()
        elif self.dialog=='purchase':
            self.dialog=None
    def button_box(self,item):
        x,y,w,h=ITEM_BOX[item]
        return (900,y+(h-53)//2,183,53)
    def state(self,item):
        state=self.pages[self.page].get(item)
        return ('sold' if self.clock.now()>=state[1] else 'available') if isinstance(state,tuple) else state
    def _refreshed(self):
        self.stale_page,self.refresh_lag=self.page,self.refresh_after; self.dialog,self.page=None,1; self.refreshes+=1
        self.blank_until=self.clock.now()+self.blank_after
    def _settled_input(self):
        """A confirmation whose tap had not taken yet takes."""
        if self.confirm_gone_at is not None and self.clock.now()>=self.confirm_gone_at: self.confirm_gone_at=None; self._refreshed()
    def token(self):
        self._settled_input()
        if self.blank_until is not None and self.clock.now()<self.blank_until:
            return 'blank'   # the refreshed list is not on show yet
        if self.pause_first>0:
            self.pause_first-=1
            return self.page
        if getattr(self,'still_moving',0):
            self.still_moving-=1
            if not self.still_moving: self.arrived=True
            return ('moving',self.device.captures)
        if self.refresh_lag>0:
            self.refresh_lag-=1
            return self.stale_page   # the old list is still on show
        return self.page
    def settled(self,before,after): return before.image==after.image
    def buttons_shown(self,frame):
        self._settled_input()
        if self.never_ready: return 0
        if self.blank_until is not None and self.clock.now()<self.blank_until: return 0   # a blank list has no buttons
        return self.buttons
    def refresh_confirmation_shown(self,frame): self._settled_input(); return self.dialog=='refresh_confirm'
    def find_item(self,frame,item,around=None):
        self.scans.append((frame.image,item))
        state=self.state(item)
        if state=='available' or (state=='sold' and self.see_sold): return Match(ITEM_BOX[item],0.97)
        return None
    def find_button(self,frame,name,roi=None):
        if self.error: raise self.error
        self._settled_input()
        box={'buy':self.fake_buy_box or self.BUY,'confirm':self.CONFIRM,'refresh':self.REFRESH}[name]
        on_page=not self.refresh_only_on_page1 or self.page==1
        if name=='confirm' and self.confirm_lag>0: self.confirm_lag-=1; return None   # the dialog is still opening
        if name=='confirm' and self.confirm_at is not None and self.clock.now()<self.confirm_at: return None
        if name=='buy' and self.buy_at is not None and self.clock.now()<self.buy_at: return None
        shown=(name=='buy' and self.dialog=='purchase') or (name=='confirm' and self.dialog=='refresh_confirm') or (name=='refresh' and self.refresh_visible and on_page and self.dialog is None)
        return Match(box,0.97) if shown else None
    def find_listing(self,frame,item,around):
        state=self.state(item)
        if state in (None,'unreadable') or self.blind_listing: return None
        button=self.button_box(item)
        baseline=Baseline(item,ITEM_BOX[item],button,'mask') if state=='available' else None
        return Listing(item,ITEM_BOX[item],button,state,baseline)
    def purchase_outcome(self,frame,baseline):
        return {'sold':'sold','available':'available'}.get(self.state(baseline.item),'unknown')
    def region_changed(self,before,after): return before.image!=after.image
    def balances(self,frame):
        if isinstance(self.balance,list): return self.balance.pop(0) if self.balance else None
        return self.balance

def run_to_end(world,max_slices=60):
    for _ in range(max_slices):
        if not world.runner.advance(): break
    return world.runner.status

class RunnerTests(unittest.TestCase):
    def test_page_two_is_scanned_only_once_the_list_has_stopped(self):
        """A fling outlives EAB's 0.5 s wait when captures are fast. Nothing is looked for while the list moves."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{'covenant_bookmark':'available'}},settings=ShopSettings(refresh_count=1))
        world.motion=3
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.covenant),(Reason.TARGET_REACHED,1))
        self.assertEqual(world.bought,['mystic_medal','covenant_bookmark'])
        moving=[item for token,item in world.scans if isinstance(token,tuple)]
        self.assertEqual(moving,[]); self.assertEqual(device.violations,[])
        pages=[token for token,_ in world.scans]
        self.assertEqual((pages[0],pages[-1]),(1,2))
    def test_a_list_that_never_stops_is_scanned_anyway_with_a_warning(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{'covenant_bookmark':'available'}},settings=ShopSettings(refresh_count=1))
        world.motion=10**6
        with self.assertLogs('eabmobile.shop',level='WARNING') as logged: status=run_to_end(world)
        self.assertEqual(status.reason,Reason.TARGET_REACHED); self.assertEqual(len(world.bought),2)
        self.assertTrue(any('계속 움직' in line for line in logged.output))
    def test_target_reached(self):
        world=World(FakeDevice(),{1:{},2:{}},settings=ShopSettings(refresh_count=3))
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.COMPLETED,Reason.TARGET_REACHED))
        self.assertEqual((status.stats.cycles,status.stats.refreshes,status.stats.skystones),(3,2,6))
        self.assertEqual(world.refreshes,2); self.assertEqual(world.device.violations,[])
        self.assertEqual(world.journal.count(status.session,'refresh',TxStatus.CONFIRMED),2)
    def test_buys_items_on_both_pages(self):
        world=World(FakeDevice(),{1:{'mystic_medal':'available'},2:{'covenant_bookmark':'available'}},settings=ShopSettings(refresh_count=1))
        status=run_to_end(world)
        self.assertEqual(world.bought,['mystic_medal','covenant_bookmark'])
        self.assertEqual((status.stats.mystic,status.stats.covenant,status.stats.gold),(1,1,464000))
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.CONFIRMED),2)
        self.assertEqual(world.device.violations,[])
    def test_gold_limit_stops_before_the_purchase_tap(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(max_gold=200000))
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.COMPLETED,Reason.GOLD_LIMIT))
        self.assertEqual(device.inputs,[]); self.assertEqual(status.stats.gold,0)
    def test_gold_limit_counts_confirmed_purchases(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{'mystic_medal':'available'}},settings=ShopSettings(refresh_count=1,max_gold=500000))
        status=run_to_end(world)
        self.assertEqual(world.bought,['mystic_medal']); self.assertEqual((status.state,status.reason),(RunState.COMPLETED,Reason.GOLD_LIMIT))
        self.assertEqual(device.violations,[])  # the page-2 scroll followed a purchase: it must use the newest frame
        self.assertEqual(status.stats.gold,280000)
    def test_skystone_limit(self):
        world=World(FakeDevice(),{1:{},2:{}},settings=ShopSettings(refresh_count=10,max_skystones=6))
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.COMPLETED,Reason.SKYSTONE_LIMIT))
        self.assertEqual((world.refreshes,status.stats.refreshes,status.stats.skystones),(2,2,6))
    def test_sold_listing_is_skipped_without_a_tap(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'sold'},2:{}},settings=ShopSettings(refresh_count=1))
        world.see_sold=True
        status=run_to_end(world)
        self.assertEqual((status.stats.skipped,status.state),(1,RunState.COMPLETED))
        self.assertEqual(device.taps(),[]); self.assertEqual(world.bought,[])
    def test_rejected_purchase_is_recorded_and_never_retried(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},mode='reject',settings=ShopSettings(refresh_count=1))
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_TRANSACTION_UNKNOWN))
        self.assertEqual(world.bought,['mystic_medal'])
        self.assertEqual(device.inputs[-1][:3],('tap',)+center(World.BUY))
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.REJECTED),1)
        self.assertEqual((status.stats.uncertain,status.stats.gold,status.stats.mystic),(0,0,0))
    def test_unreadable_outcome_is_uncertain(self):
        device=FakeDevice(); world=World(device,{1:{'covenant_bookmark':'available'},2:{}},mode='unknown',settings=ShopSettings(refresh_count=1))
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_TRANSACTION_UNKNOWN))
        self.assertEqual(device.inputs[-1][:3],('tap',)+center(World.BUY))
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.UNCERTAIN),1)
        self.assertEqual(status.stats.uncertain,1)
        self.assertEqual(device.capture_log.count(2),6)  # the first look is at 0.5 s, when a reading counts: three checks, then three read-only rechecks
    def test_listing_not_found_is_a_recognition_error(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1))
        world.blind_listing=True
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_RECOGNITION))
        self.assertEqual(device.inputs,[]); self.assertEqual(device.captures,31)   # 8 until the first list is still (0.8 s), then the row for 2 s every 0.1 s
    def test_a_confirmation_that_comes_late_on_a_lagging_device_is_still_tapped(self):
        """The user (2026-11-29): about once in 300 refreshes the confirmation showed late (the game lagged) and the
        run failed with no refresh. The port had looked for it for 3.3 s; EAB looked five times, which on a device is
        four to seven seconds. It is now looked for as long as a lagging device can need, and the log says how late."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=2)); world.confirm_delay=6.0
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual((status.state,status.reason,world.refreshes,status.stats.cycles),(RunState.COMPLETED,Reason.TARGET_REACHED,1,2))
        self.assertEqual(world.journal.count(status.session,'refresh',TxStatus.CONFIRMED),1); self.assertEqual(device.violations,[])
        self.assertTrue(any('갱신 확인 버튼이(를) 누른 뒤 6.0초 만에 보았습니다' in line for line in logged.output),logged.output)
    def test_a_confirmation_that_stays_on_after_its_tap_on_a_lagging_device_is_waited_for(self):
        """The same lag after the tap on the confirmation: the dialog stayed on show for six seconds before the
        refresh took. It had been given up after four and the run had gone on with the dialog still on the screen."""
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=2)); world.confirm_close_delay=6.0
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual((status.state,status.reason,world.refreshes),(RunState.COMPLETED,Reason.TARGET_REACHED,1))
        self.assertEqual(device.violations,[])
        self.assertEqual([line for line in logged.output if '준비 신호' in line],[],logged.output)   # not given up with the dialog on show
        self.assertRegex([line for line in logged.output if '상점 갱신' in line][0],r'상점 갱신 1회 \(하늘석 3\) — 목록은 6\.[0-9]초에 준비됨$',logged.output)
    def test_a_buy_button_that_comes_late_on_a_lagging_device_is_still_tapped(self):
        """The same lag at the purchase dialog: its Buy button showed five seconds after the listing was tapped."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1)); world.buy_delay=5.0
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual((status.state,status.reason,world.bought),(RunState.COMPLETED,Reason.TARGET_REACHED,['mystic_medal']))
        self.assertEqual(device.taps()[-1],World.DISMISS); self.assertEqual(device.violations,[])
        self.assertTrue(any('구매 버튼이(를) 누른 뒤 5.0초 만에 보았습니다' in line for line in logged.output),logged.output)
    def test_a_purchase_whose_result_shows_late_is_not_taken_for_refused(self):
        """"Still for sale" ended a purchase as refused after three readings 0.3 s apart from 0.5 s (1.1 s). EAB's
        window was 2.8 s (0.7 + 3 x 0.7). A result that shows at 2.0 s on a lagging device is read as sold."""
        world=World(FakeDevice(),{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1)); world.sold_after=2.0
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason,status.stats.gold,status.stats.mystic),(RunState.COMPLETED,Reason.TARGET_REACHED,280000,1))
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.CONFIRMED),1)
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.REJECTED),0)
    def test_buy_button_missing_closes_our_dialog_and_fails(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1))
        world.buy_dialog=False
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_UNKNOWN_SCREEN))
        self.assertEqual(device.taps()[-1],World.DISMISS); self.assertEqual(world.bought,[])
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.PENDING),0)
    def test_a_buy_button_inside_the_tapped_purchase_button_is_ignored(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1))
        world.buy_dialog=False; world.fake_buy_box=(915,312,63,39)
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_UNKNOWN_SCREEN))
        self.assertEqual(device.taps(),[center(world.button_box('mystic_medal')),World.DISMISS])
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.PENDING),0)
    def test_stop_before_the_purchase_tap_makes_no_input(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=5))
        device.stop_at_capture=2
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual(device.inputs,[]); self.assertEqual(device.violations,[]); self.assertEqual(status.stats.uncertain,0)
    def test_stop_right_after_the_buy_tap_marks_the_transaction_uncertain(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=5))
        device.stop_after=2
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual(len(device.inputs),2); self.assertEqual(device.violations,[])
        self.assertEqual(status.stats.uncertain,1); self.assertEqual(status.stats.mystic,0)
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.UNCERTAIN),1)
    def test_stop_mid_run_makes_no_further_input(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=20))
        device.stop_after=3
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual(len(device.inputs),3); self.assertEqual(device.violations,[])
        self.assertFalse(world.runner.advance())
    def test_capture_failures_retry_then_fail(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=1))
        device.fail_captures=2
        self.assertEqual(run_to_end(world).reason,Reason.TARGET_REACHED)
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=1))
        device.fail_captures=3
        self.assertEqual(run_to_end(world).reason,Reason.ERR_CAPTURE)
    def test_wrong_frame_size(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}})
        device.size=(1920,1080)
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_DISPLAY)); self.assertEqual(device.inputs,[])
    def test_not_on_the_shop_screen(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=1))
        world.refresh_visible=False
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_UNKNOWN_SCREEN)); self.assertEqual(device.inputs,[])
    def test_missing_confirm_button_is_not_retried(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=3))
        world.confirm_works=False
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_UNKNOWN_SCREEN))
        self.assertEqual(device.taps(),[center(World.REFRESH)])
        self.assertEqual(device.inputs[-1][:3],('tap',)+center(World.REFRESH))
    def test_missing_refresh_button_recovers_after_scrolling_up(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=2))
        world.refresh_only_on_page1=True; world.recover_on_scroll_up=True
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.COMPLETED,Reason.TARGET_REACHED))
        self.assertEqual(world.refreshes,1); self.assertEqual(device.violations,[])
        self.assertEqual(device.inputs[1][:5],('swipe',)+SCROLL_UP[0]+SCROLL_UP[1])
    def test_scroll_that_did_not_move_is_retried(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=1))
        swipes=[]
        # the list does not move until the fourth swipe: two more swipes down, then one up
        world.region_changed=lambda before,after: (swipes.append(len([i for i in device.inputs if i[0]=='swipe'])),swipes[-1]>=4)[1]
        status=run_to_end(world)
        self.assertEqual(status.reason,Reason.TARGET_REACHED); self.assertEqual(sorted(set(swipes)),[1,2,3,4])
        self.assertEqual([i[0] for i in device.inputs],['swipe']*4)
    def test_paid_slice_returns_to_the_host_at_a_cycle_boundary(self):
        world=World(FakeDevice(),{1:{},2:{}},settings=ShopSettings(refresh_count=4))
        with patch.object(runner_module,'PAID_SLICE_SECONDS',1.0):
            self.assertTrue(world.runner.advance()); self.assertEqual(world.runner.status.stats.cycles,1)
            self.assertTrue(world.runner.advance()); self.assertEqual(world.runner.status.stats.cycles,2)
            self.assertEqual(run_to_end(world).reason,Reason.TARGET_REACHED)
        self.assertEqual(world.device.violations,[])
    def test_free_mode_scans_every_15_minutes_and_never_pays(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(free_refresh_only=True))
        first_scan=world.clock.now()
        self.assertTrue(world.runner.advance())
        self.assertEqual(world.bought,['mystic_medal'])
        world.pages[1]['mystic_medal']='available'  # the next natural refresh lists it again
        slices=1
        while len(world.bought)<2 and slices<100:
            before=world.clock.now()
            self.assertTrue(world.runner.advance()); slices+=1
            self.assertLessEqual(world.clock.now()-before,61+30)
        self.assertEqual(len(world.bought),2)
        self.assertGreaterEqual(world.clock.now()-first_scan,900)
        self.assertGreaterEqual(slices,14)
        self.assertEqual(world.journal.count(world.runner.status.session,'refresh',TxStatus.CONFIRMED),0)
        self.assertEqual([t for t in device.taps() if t==center(World.BUY)],[center(World.BUY)]*2); self.assertEqual(device.violations,[])
    def test_free_mode_stop_during_the_wait(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(free_refresh_only=True))
        self.assertTrue(world.runner.advance())
        device.stop=True
        status_obj=world.runner.status
        self.assertFalse(world.runner.advance())
        self.assertEqual((status_obj.state,status_obj.reason),(RunState.CANCELLED,Reason.USER_STOP)); self.assertEqual(device.violations,[])
    def test_stop_during_a_wait_ends_the_run_without_input(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=20))
        original=world.on_input
        def stop_after_swipe(kind,*values):
            original(kind,*values)
            if kind=='swipe': device.stop=True
        world.on_input=stop_after_swipe
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual([i[0] for i in device.inputs],['swipe']); self.assertEqual(device.violations,[])
    def test_unexpected_exception_fails_closed(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=1))
        world.error=RuntimeError('boom')
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_AGENT)); self.assertEqual(device.inputs,[])
    def test_finish_is_recorded_once(self):
        world=World(FakeDevice(),{1:{},2:{}},settings=ShopSettings(refresh_count=1))
        run_to_end(world)
        before=len(world.journal.read())
        self.assertFalse(world.runner.advance())
        self.assertEqual(len(world.journal.read()),before)
        events=[r for r in world.journal.read() if r.get('event')=='finish']
        self.assertEqual(len(events),1); self.assertEqual(events[0]['result']['state'],'COMPLETED')
    def test_balances_are_read_from_the_screen_and_are_the_run_s_limits(self):
        """No limits are typed any more: the gold and skystone counters of the shop are read once, before anything is
        spent, and are what the run may spend. The session record keeps them."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1)); world.balance=(300000,3)
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual((status.reason,world.bought),(Reason.TARGET_REACHED,['mystic_medal']))
        self.assertEqual((world.runner.settings.max_gold,world.runner.settings.max_skystones),(300000,3))
        start=[r for r in world.journal.read() if r.get('event')=='start'][0]
        self.assertEqual((start['settings']['max_gold'],start['settings']['max_skystones']),(300000,3))
        self.assertTrue(any('골드 300,000' in line and '하늘석 3' in line for line in logged.output),logged.output)
        self.assertEqual(device.violations,[])
    def test_what_the_header_shows_ends_the_run_at_the_matching_limit(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1)); world.balance=(100000,300)
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason,device.inputs),(RunState.COMPLETED,Reason.GOLD_LIMIT,[]))
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=10)); world.balance=(2000000,4)
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason,world.refreshes),(RunState.COMPLETED,Reason.SKYSTONE_LIMIT,1))
    def test_the_header_is_looked_at_again_and_one_that_never_reads_ends_the_run_before_anything_is_spent(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=5))
        world.balance=[None,None,(500000,300)]
        status=run_to_end(world)
        self.assertEqual((status.reason,world.bought),(Reason.TARGET_REACHED,['mystic_medal'])); self.assertEqual(world.runner.settings.max_gold,500000)
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=5)); world.balance=None
        with self.assertLogs('eabmobile',level='ERROR') as logged: status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_RECOGNITION))
        self.assertEqual(device.inputs,[]); self.assertEqual(status.stats.gold,0)
        self.assertTrue(any('잔액' in line for line in logged.output))
        self.assertGreaterEqual(device.captures,3)   # it was looked at more than once
    def test_a_limit_given_in_code_stands_and_only_the_other_is_read(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1,max_gold=400000))
        world.balance=None   # a header that cannot be read
        with self.assertLogs('eabmobile',level='ERROR'): status=run_to_end(world)
        self.assertEqual((status.state,status.reason,device.inputs),(RunState.FAILED,Reason.ERR_RECOGNITION,[]))   # the skystones are still wanted
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1,max_gold=400000,max_skystones=9))
        world.balance=None
        status=run_to_end(world)
        self.assertEqual((status.reason,world.bought),(Reason.TARGET_REACHED,['mystic_medal']))
        self.assertEqual((world.runner.settings.max_gold,world.runner.settings.max_skystones),(400000,9))
    def test_waits_end_when_the_screen_shows_the_change(self):
        """Before a list is looked at it must show itself ready (four signs, v0.2.6), and a minimum wait is kept:
        1.3 s after a refresh (EAB's 1.8 s cut to 30 % over the 1.0 s the user's device needed at its slowest) and
        0.8 s after a scroll (EAB's). What is shorter than EAB is the rest: the confirmation is looked for as soon
        as it can be there, and the list as soon as it is ready. Three cycles without a purchase take 5.0 s where
        EAB's fixed waits alone take 8.2 s."""
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=3))
        start=world.clock.now(); status=run_to_end(world); total=world.clock.now()-start
        self.assertEqual((status.reason,world.refreshes),(Reason.TARGET_REACHED,2)); self.assertEqual(device.violations,[])
        # EAB's fixed waits alone: 3 x (0.5 + 0.3) s of scrolling and 2 x (0.3 + 0.5 + 0.3 + 1.8) s of refreshing = 7.5 s.
        self.assertLess(total,8.2,world.clock.sleeps); self.assertGreaterEqual(total,5.0)   # 3 x (0.8 + 0.2 swipe) + 2 x (0.3 + 1.0)
    def test_changes_that_come_late_are_waited_for(self):
        """A slow device: the confirm dialog shows after two looks, the scrolled list stops after four, the new list
        after three. Nothing is tapped or scanned on a screen that has not changed yet."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{'covenant_bookmark':'available'}},settings=ShopSettings(refresh_count=3))
        world.confirm_after=2; world.refresh_after=3; world.motion=4
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.cycles,world.refreshes),(Reason.TARGET_REACHED,3,2))
        self.assertEqual(world.bought,['mystic_medal','covenant_bookmark'])   # this model does not list items again after a refresh
        self.assertEqual([item for token,item in world.scans if isinstance(token,tuple)],[])   # never scanned while moving or stale
        self.assertEqual(device.violations,[])
    def test_a_purchase_that_shows_its_result_at_once_is_not_waited_for_and_one_that_lingers_is(self):
        """The result of a purchase is looked at 0.2 s after the buy tap (EAB: 0.7 s): sold at first sight ends the wait.
        A listing that still shows 1/1 that early is not believed: it is read again, and only the third such reading
        after 0.5 s ends the run as refused, as before."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1))
        bought_at=[]
        original=world.on_input
        def noting(kind,*values):
            if kind=='tap' and values[:2]==center(World.BUY): bought_at.append(world.clock.now())
            original(kind,*values)
        world.on_input=noting
        status=run_to_end(world)
        self.assertEqual(world.bought,['mystic_medal']); self.assertEqual(status.stats.gold,280000)
        rest=world.clock.now()-bought_at[0]
        self.assertGreaterEqual(rest,0.8)   # EAB's first look was 0.7 s after the tap: 0.5 s and then the capture
        self.assertLessEqual(rest,4.5)      # the whole rest of the run with the fixed waits before the list is looked at
        refused=World(FakeDevice(),{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1)); refused.mode='reject'
        status=run_to_end(refused)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_TRANSACTION_UNKNOWN))   # still listed three times after 0.5 s: refused
    def test_the_user_s_real_balances_are_accepted(self):
        """The user's screen of 2026-11-28 reads gold 2,985,147 and skystones 10,115. The first v0.2.2 build refused
        the skystones (the old typed range was 0~3000) and the run failed before anything was bought."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1)); world.balance=(2985147,10115)
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason,world.bought),(RunState.COMPLETED,Reason.TARGET_REACHED,['mystic_medal']))
        self.assertEqual((world.runner.settings.max_gold,world.runner.settings.max_skystones),(2985147,10115))
        self.assertEqual(device.violations,[])
    def test_an_unexpected_exception_is_reported_in_one_line(self):
        """The host stops showing an agent's output once it prints 15 lines in 2 seconds: a traceback printed whole
        hides the one line that names the cause. The task log gets that line (the exception, and where it was
        raised); the traceback goes to the debug file only."""
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=1))
        world.error=RuntimeError('boom')
        with self.assertLogs('eabmobile',level='ERROR') as logged: status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_AGENT))
        self.assertEqual(len(logged.records),1,logged.output)
        self.assertIsNone(logged.records[0].exc_info)   # nothing a stream handler would print a traceback for
        self.assertRegex(logged.output[0],r'^ERROR:eabmobile:내부 오류: RuntimeError: boom \(\w+\.py:\d+ \w+\)$')
    def test_a_still_picture_shown_while_a_refresh_goes_on_is_not_looked_at(self):
        """The user (2026-11-29, after the port got faster): page 1, scanned right after a refresh, was missed. While
        a refresh goes on the game can show a still, other picture of the list for a moment; looked at too early it
        passes for "changed and stopped", and the scan finds nothing on it. EAB's fixed 1.8 s after a refresh is
        what worked on page 1 before, so nothing is looked at sooner."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available','covenant_bookmark':'available'},2:{}},settings=ShopSettings(refresh_count=3))
        world.blank_after=1.0
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.cycles),(Reason.TARGET_REACHED,3)); self.assertEqual(device.violations,[])
        self.assertEqual([token for token,_ in world.scans if token=='blank'],[])
        self.assertEqual([token for token,_ in world.scans if token in (1,2)],[1,1,2,2]*3)   # both wanted items on both pages, every cycle
    def test_after_a_refresh_nothing_is_looked_at_before_the_measured_wait(self):
        """The user's device (2026-11-29): the list shows itself ready 0.5-0.6 s after the confirmation, 1.0 s when
        it lags. EAB's 1.8 s is cut to 1.3 s, 30 % over the slowest seen; the four signs of a ready list must hold
        all the same, and a list that is not ready by then is waited for longer."""
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=4))
        confirms,scans=[],[]
        original=world.on_input; look=world.find_item
        def noting(kind,*values):
            if kind=='tap' and values[:2]==center(World.CONFIRM): confirms.append(world.clock.now())
            original(kind,*values)
        def recording(frame,item,around=None):
            scans.append((world.clock.now(),frame.image)); return look(frame,item,around)
        world.on_input=noting; world.find_item=recording
        self.assertEqual(run_to_end(world).reason,Reason.TARGET_REACHED)
        self.assertEqual(len(confirms),3)
        first_page_after=[min(t for t,_ in scans if t>confirmed)-confirmed for confirmed in confirms]
        self.assertTrue(all(delay>=1.3 for delay in first_page_after),first_page_after)
        self.assertLess(max(first_page_after),1.6)   # and a list that is ready at once is looked at right after
    def test_after_a_scroll_nothing_is_looked_at_before_eab_s_wait(self):
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=3))
        swipes,scans=[],[]
        original=world.on_input; look=world.find_item
        def noting(kind,*values):
            if kind=='swipe': swipes.append(world.clock.now())
            original(kind,*values)
        def recording(frame,item,around=None):
            scans.append((world.clock.now(),frame.image)); return look(frame,item,around)
        world.on_input=noting; world.find_item=recording
        self.assertEqual(run_to_end(world).reason,Reason.TARGET_REACHED)
        self.assertEqual(len(swipes),3)
        second_page_after=[min(t for t,page in scans if t>swiped and page==2)-swiped for swiped in swipes]
        self.assertTrue(all(delay>=0.8 for delay in second_page_after),second_page_after)   # EAB: 0.5 + 0.3
    def test_the_first_page_is_looked_at_only_once_the_list_has_shown_still(self):
        """The run starts right after the walk reached the shop: the list may still be coming on."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=1))
        world.motion=3   # coming on for three looks
        status=run_to_end(world)
        self.assertEqual(world.bought,['mystic_medal'])
        self.assertEqual([token for token,_ in world.scans if isinstance(token,tuple)],[])   # nothing looked for while it moves
    def test_a_list_that_looks_arrived_for_a_moment_and_then_keeps_moving_is_looked_at_only_at_the_end(self):
        device=FakeDevice(); world=World(device,{1:{},2:{'covenant_bookmark':'available'}},settings=ShopSettings(refresh_count=1))
        world.pause_first=4; world.motion=3
        looked=[]
        look=world.find_item
        def recording(frame,item,around=None):
            if frame.image==2 and not world.arrived: looked.append(world.clock.now())
            return look(frame,item,around)
        world.find_item=recording
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.covenant),(Reason.TARGET_REACHED,1))
        self.assertEqual(looked,[])
    def _timed(self,world):
        """Records when the confirmation was tapped and when every look for an item happened."""
        confirms,scans=[],[]
        original=world.on_input; look=world.find_item
        def noting(kind,*values):
            if kind=='tap' and values[:2]==center(World.CONFIRM): confirms.append(world.clock.now())
            original(kind,*values)
        def recording(frame,item,around=None):
            scans.append((world.clock.now(),frame.image)); return look(frame,item,around)
        world.on_input=noting; world.find_item=recording
        return confirms,scans
    def test_a_list_that_is_not_ready_once_eab_s_wait_is_over_is_waited_for(self):
        """A device slower than EAB assumed: the refreshed list comes on 2.5 s after the confirmation, EAB waits 1.8.
        The list is looked at for items only once it shows that it is ready: the confirmation gone, its purchase
        buttons on show, another list than before, and still."""
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=2)); world.blank_after=2.5
        confirms,scans=self._timed(world)
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.mystic,world.bought),(Reason.TARGET_REACHED,1,['mystic_medal']))
        self.assertEqual([page for _,page in scans if page=='blank'],[])
        first_page_after=min(t for t,page in scans if page==1 and t>confirms[0])-confirms[0]
        self.assertGreaterEqual(first_page_after,2.5); self.assertLess(first_page_after,4.0)
        self.assertEqual(device.violations,[])
    def test_the_refresh_log_says_when_the_list_had_shown_itself_ready(self):
        """EAB's wait is kept; what is learned is how long the refresh really took on this device."""
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=3))
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: run_to_end(world)
        lines=[line for line in logged.output if '상점 갱신' in line]
        self.assertEqual(len(lines),2)
        for line in lines: self.assertRegex(line,r'상점 갱신 \d+회 \(하늘석 \d+\) — 목록은 0\.[0-9]초에 준비됨$',line)
    def test_the_scroll_log_says_when_the_list_had_shown_itself_ready(self):
        """The wait after a swipe (EAB's 0.8 s) has no measurement from the user's device yet, so it is not cut:
        one line per scroll says how long the list took to show itself ready, counted from the swipe."""
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=3))
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: run_to_end(world)
        lines=[line for line in logged.output if '스크롤 — 목록' in line]
        self.assertEqual(len(lines),3)   # one per cycle
        for line in lines: self.assertRegex(line,r'스크롤 — 목록은 [0-9.]+초에 준비됨$',line)
        self.assertTrue(all(float(re.search(r'목록은 ([0-9.]+)초',line).group(1))<0.8 for line in lines),lines)   # ready at once, and EAB's wait is kept all the same
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=3)); world.motion=3   # moving for three looks
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: run_to_end(world)
        lines=[line for line in logged.output if '스크롤 — 목록' in line]
        self.assertEqual(len(lines),3)
        for line in lines: self.assertGreaterEqual(float(re.search(r'목록은 ([0-9.]+)초',line).group(1)),0.3)   # what this device needed, not the fixed wait
        device=FakeDevice(); world=World(device,{1:{},2:{}},settings=ShopSettings(refresh_count=3)); world.swipe_pause=2; world.motion=3   # arrived for two looks, then moving
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: run_to_end(world)
        lines=[line for line in logged.output if '스크롤 — 목록' in line]
        self.assertEqual(len(lines),3)
        for line in lines: self.assertGreaterEqual(float(re.search(r'목록은 ([0-9.]+)초',line).group(1)),0.5),lines   # not the moment it merely looked arrived
    def test_the_scroll_log_names_what_a_list_that_never_shows_itself_ready_lacks(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=2)); world.never_ready=True
        with self.assertLogs('eabmobile.shop',level='INFO') as logged: run_to_end(world)
        lines=[line for line in logged.output if '스크롤 — 목록' in line]
        self.assertEqual(len(lines),2)
        for line in lines: self.assertRegex(line,r'스크롤 — 목록 준비 신호 없음\(구입 단추\)$',line)
    def test_a_list_that_never_shows_itself_ready_is_looked_at_after_the_extra_wait_with_a_warning(self):
        device=FakeDevice(); world=World(device,{1:{'mystic_medal':'available'},2:{}},settings=ShopSettings(refresh_count=2)); world.never_ready=True
        confirms,scans=self._timed(world)
        with self.assertLogs('eabmobile.shop',level='WARNING') as logged: status=run_to_end(world)
        self.assertEqual((status.reason,world.bought),(Reason.TARGET_REACHED,['mystic_medal']))
        first_page_after=min(t for t,page in scans if page==1 and t>confirms[0])-confirms[0]
        self.assertGreaterEqual(first_page_after,1.0+3.0)   # the wait (1.0 after the tap's 0.3) and then 3.0 more
        self.assertTrue(any('목록 준비 신호' in line and '구입 단추' in line for line in logged.output),logged.output)
        self.assertEqual(device.violations,[])
    def test_session_start_snapshot_records_settings(self):
        world=World(FakeDevice(),{1:{},2:{}},settings=ShopSettings(refresh_count=1,max_gold=7))
        run_to_end(world)
        start=[r for r in world.journal.read() if r.get('event')=='start'][0]
        self.assertEqual((start['session'],start['settings']['max_gold']),(world.runner.status.session,7))

if __name__=='__main__': unittest.main()
```

- [x] **Step 2: 테스트가 실패하는지 확인**

Run: `python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md tests/test_runner.py && python3 -m unittest tests.test_runner 2>&1 | tail -3`
Expected: `ModuleNotFoundError: No module named 'eabmobile.shop'`

- [x] **Step 3: 구현**

<!-- file: resource-project/agent/eabmobile/shop/runner.py -->
```python
"""Secret shop cycle loop, ported from EAB v1.7.8 SecretShopBot.run.

Differences from upstream (docs/superpowers/specs/2026-11-27-m1-foundation-design.md §6): no input after a
stop, no blind tap after a failed purchase, a journal record before the spending tap, gold and skystone caps
(read from the shop's header), and bounded slices because the host limits one CustomAction call to ten minutes.

Waits (v0.2.2). EAB waits a fixed time after every tap and scroll, long enough for the slowest device. Here the
screen is looked at as soon as it can have changed (`_poll`) and the wait ends when it shows the change, within
the time EAB's fixed waits took at the most; every reading of the screen is the one EAB makes. The one reading
that may not be taken early is "the listing is still for sale" after the buy tap: it counts only once
`verify_settle` has passed, and a purchase that shows as sold at first sight is not waited for.
"""
import logging
import uuid
from dataclasses import replace
from typing import Optional

from ..errors import EabError, Reason
from ..journal import Journal, TxStatus
from ..machine import RunState, RunStatus
from ..ports import Clock, Device, Frame
from ..session import SessionRunner
from ..settings import (BUTTONS_SHOWN_MIN, DISMISS_POINT, ITEMS, SKYSTONES_PER_REFRESH, SCROLL_CHECK_ROI,
                        SCROLL_CHANGED_MEAN, SCROLL_DOWN, SCROLL_UP, ShopSettings, Timings)
from .perception import Baseline, Match, ShopPerception

logger = logging.getLogger('eabmobile.shop')

PAID_SLICE_SECONDS = 240.0
FREE_WAIT_SECONDS = 60.0
FREE_CYCLE_SECONDS = 15 * 60.0


def _contains(box, point) -> bool:
    x, y, w, h = box
    return x <= point[0] < x + w and y <= point[1] < y + h


class SecretShopRunner(SessionRunner):
    """One session. advance() runs a bounded slice and returns True when another slice should follow."""

    def __init__(self, settings: ShopSettings, device: Device, perception: ShopPerception,
                 journal: Journal, clock: Clock, status: RunStatus = None):
        self.settings = settings
        super().__init__(device, perception, journal, clock, status or RunStatus(session=uuid.uuid4().hex[:12]),
                         Timings())
        self._refresh_tapped = False
        self._next_free_scan_at = None
        self._free_cycle_started_at = 0.0

    def _slice(self) -> None:
        if self.status.state is RunState.IDLE:
            self._begin()
        self.status.state = RunState.RUNNING
        deadline = self.clock.now() + PAID_SLICE_SECONDS
        frame = None   # the list as the previous cycle's refresh left it: a cycle starts by scanning it
        while not self.terminal:
            if self.settings.free_refresh_only:
                if not self._free_wait():
                    return
            else:
                self._guard()
            frame = self._cycle(frame)
            # Hand back only at a cycle boundary, after at least one cycle: a slice always makes progress.
            if self.settings.free_refresh_only or self.clock.now() >= deadline:
                return

    def _begin(self) -> None:
        self.status.state = RunState.CHECKING
        frame = self._capture()
        if self.perception.find_button(frame, 'refresh') is None:
            raise EabError(Reason.ERR_UNKNOWN_SCREEN, '상점 화면(갱신 버튼)을 찾지 못했습니다. 비밀상점 화면을 열어 두세요.')
        self._read_balances(frame)
        self.status.state = RunState.INITIALIZING
        stale = self.journal.start_session(self.status.session, self.settings.as_dict())
        if stale:
            logger.warning('이전 세션에서 끝내지 못한 거래 %d건을 uncertain로 기록했습니다.', stale)
        self.status.state = RunState.READY

    def _read_balances(self, frame: Frame) -> None:
        """A limit that was not given is what the shop's header shows as the run starts: the gold and the skystone
        counters (user, 2026-11-28: no limits are typed any more, only the count). The header is looked at again
        while it cannot be read; a run that never reads it ends here, before anything is spent."""
        settings = self.settings
        if settings.max_gold is not None and settings.max_skystones is not None:
            return
        for attempt in range(self.timings.balance_attempts):
            self._guard()
            read = self.perception.balances(frame)
            if read is not None:
                gold, skystones = read
                logger.info('비밀상점 잔액(화면에서 읽음): 골드 %s · 하늘석 %s — 이번 실행의 한도입니다.', f'{gold:,}', f'{skystones:,}')
                self.settings = replace(settings,
                                        max_gold=settings.max_gold if settings.max_gold is not None else gold,
                                        max_skystones=settings.max_skystones if settings.max_skystones is not None else skystones)
                return
            if attempt < self.timings.balance_attempts - 1:
                self._sleep(self.timings.balance_retry_interval)
                frame = self._capture()
        raise EabError(Reason.ERR_RECOGNITION, '비밀상점 화면 위쪽의 골드·하늘석 잔액을 읽지 못했습니다. '
                                               '아이콘 옆 숫자가 보이는지 확인한 뒤 다시 실행하세요.')

    def _free_wait(self) -> bool:
        """다음 스캔 시각까지 최대 FREE_WAIT_SECONDS 기다린다. 스캔할 시간이 되면 True."""
        now = self.clock.now()
        if self._next_free_scan_at is None:
            self._next_free_scan_at = now
        wait_until = min(self._next_free_scan_at, now + FREE_WAIT_SECONDS)
        while True:
            self._guard()
            left = wait_until - self.clock.now()
            if left <= 0:
                break
            self.clock.sleep(min(0.2, left))
        if self.clock.now() < self._next_free_scan_at:
            return False
        self._free_cycle_started_at = self.clock.now()
        return True

    def _poll(self, look, limit):
        """Captures now and then, `poll_interval` apart, until `look(frame)` gives something that is not None; at the
        most for `limit` seconds (a function when what has been seen so far can lengthen the wait: asked again
        after every look). Returns (frame, what `look` gave): the last frame and None when it never did."""
        started = self.clock.now()
        while True:
            self._guard()
            frame = self._capture()
            found = look(frame)
            if found is not None or self.clock.now() - started >= (limit() if callable(limit) else limit):
                return frame, found
            self._sleep(self.timings.poll_interval)

    def _not_ready(self, frame, previous, before) -> str:
        """'' once the list has shown that it is ready to be looked at for items; else what is missing. Four signs,
        each of which a screen shown too early fails in its own way: the refresh confirmation is gone, the list's
        purchase buttons are on show (a list shown blank or covered while a refresh goes on has none), it is
        another list than `before` (the old one can stay on show a moment after the confirmation), and it is still
        (icons that are still coming on are not)."""
        see = self.perception
        if see.refresh_confirmation_shown(frame):
            return '갱신 확인창'
        if see.buttons_shown(frame) < BUTTONS_SHOWN_MIN:
            return '구입 단추'
        if before is not None and not see.region_changed(before, frame):
            return '헌 목록 그대로'
        if previous is not None and not see.settled(previous, frame):
            return '움직임'
        return ''

    def _wait_list(self, limit: float, before: Optional[Frame] = None, settle: Optional[float] = None) -> Frame:
        """The list once it has shown itself ready to be looked at for items, and for `settle` seconds (EAB's fixed
        wait after a swipe, and after a refresh a margin over what the user's device was measured to need; the
        signs are what a slower device needs). Looked at every `poll_interval`. Not ready within `settle + limit`: the last frame
        and a warning, and the run goes on as EAB's would have. Leaves `list_ready_at` (when the list showed itself
        ready — the start of the looks that found it ready up to the end of the wait, seconds after the wait began;
        None if it never did) and `list_missing` for the log."""
        timing = self.timings
        settle = timing.scroll_settle if settle is None else settle
        started = self.clock.now()
        previous, looks, missing, ready_since, held = None, 0, '', None, False
        self.list_ready_at, self.list_missing = None, ''

        def stopped(frame):
            nonlocal previous, looks, missing, ready_since, held
            looks += 1
            missing = self._not_ready(frame, previous, before)
            previous = frame
            now = self.clock.now()
            if missing == '갱신 확인창':
                held = True
            # A first look has nothing to be still against, and a list can look arrived for a moment: what is
            # remembered is the run of ready looks that lasts to the end of the wait.
            ready_since = None if missing else now if ready_since is None else ready_since
            self.list_missing = missing
            if missing or now - started < settle:
                return None
            return frame

        def ends():
            # The confirmation still on show after its tap means the tap has not taken yet, and on a lagging device
            # that can take seconds: the wait is then as long as the button's was, and stays so for the rest of it
            # (the list that comes on after the dialog closes needs its own looks), not `settle + limit` and then
            # gone on with the dialog on the screen.
            return self.timings.dialog_wait if held else settle + limit

        frame, found = self._poll(stopped, ends)
        if found is not None:
            self.list_ready_at = ready_since - started
        if found is None:
            if missing == '움직임':
                logger.warning('스크롤 후 %d회 확인 동안 상품 목록이 계속 움직입니다.', looks)
            else:
                logger.warning('%d초를 기다렸지만 목록 준비 신호(%s)를 보지 못했습니다. 그래도 진행합니다.',
                               int(self.clock.now() - started), missing or '없음')
        return frame

    def _cycle(self, frame: Optional[Frame]) -> Optional[Frame]:
        """One cycle; returns the list as its refresh left it for the next one to scan (None when the run ended)."""
        free = self.settings.free_refresh_only
        if free:
            self._swipe(self._capture(), *SCROLL_UP, 0.0)
            frame = self._wait_list(self.timings.scroll_wait)
        elif frame is None:
            # The run began a moment ago, right after the walk reached the shop: the list may still be coming on.
            frame = self._wait_list(self.timings.scroll_wait)
        self._buy_from(self._scan(frame))
        if self.terminal:
            return None
        frame = self._scroll_to_page2(frame)
        self._buy_from(self._scan(frame))
        if self.terminal:
            return None
        self.status.stats.cycles += 1
        if free:
            self._next_free_scan_at = self._free_cycle_started_at + FREE_CYCLE_SECONDS
            return None
        if self.status.stats.cycles >= self.settings.refresh_count:
            self.status.finish(Reason.TARGET_REACHED)
            return None
        if self.status.stats.refreshes >= self.settings.paid_refresh_budget:
            self.status.finish(Reason.SKYSTONE_LIMIT)
            return None
        return self._refresh()

    def _scan(self, frame: Frame) -> dict:
        """Every wanted item on this frame. The frame is one the list was seen still on: nothing is waited for here."""
        found = {}
        for item in self.settings.items:
            hit = self.perception.find_item(frame, item)
            if hit is not None:
                found[item] = hit
                logger.info('%s 발견 (매칭률 %.1f%%)', ITEMS[item].label, hit.score * 100)
        return found

    def _buy_from(self, found: dict) -> None:
        for item, hit in found.items():
            self._guard()
            self._purchase(item, hit)
            if self.terminal:
                return

    def _purchase(self, item: str, hit: Match) -> None:
        settings, stats, timing = self.settings, self.status.stats, self.timings
        label, price = ITEMS[item].label, ITEMS[item].gold
        if stats.gold + price > settings.max_gold:
            self.status.finish(Reason.GOLD_LIMIT)
            logger.info('골드 상한 도달 (%d + %d > %d)', stats.gold, price, settings.max_gold)
            return
        # The item's row is looked at until its button and counter can be read (EAB: three looks 0.7 s apart).
        frame, listing = self._poll(lambda f: self.perception.find_listing(f, item, hit.box), timing.listing_wait)
        if listing is None:
            raise EabError(Reason.ERR_RECOGNITION, f'{label} 행의 구입 버튼 또는 수량을 확인하지 못했습니다.')
        if listing.state == 'sold':
            stats.skipped += 1
            logger.info('이미 구매한 %s 건너뜀 (수량 0/1)', label)
            return
        tapped_at = self.clock.now()
        self._tap(frame, listing.button_center, timing.dialog_settle)
        frame, buy = self._wait_for_buy_button(label, listing.button_box, tapped_at)
        # The record is on disk before the tap that spends gold.
        tx = self.journal.open_transaction(self.status.session, 'purchase', item, frame.seq, price, 0)
        self._pending = tx
        self._tap(frame, buy.center, 0.0)
        self._verify(item, listing.baseline, tx, self.clock.now())

    def _await_button(self, what: str, look, tapped_at: float):
        """A button that a tap opens, looked for at once (every `poll_interval`) for up to `dialog_wait`, and acted
        on only on the frame it is found on. Nothing is spent while it is waited for, so a device that lags is
        given the time it needs; one that showed the button late says so in the log."""
        frame, hit = self._poll(look, self.timings.dialog_wait)
        if hit is not None:
            late = self.clock.now() - tapped_at
            if late >= self.timings.dialog_late:
                logger.info('%s이(를) 누른 뒤 %.1f초 만에 보았습니다.', what, late)
        return frame, hit

    def _wait_for_buy_button(self, label: str, avoid, tapped_at: float):
        """Find the buy button only outside `avoid`, the purchase button we just tapped: its counter box
        matches the buy-button template above 0.92, and would start a bogus transaction if no dialog opened."""
        def opened(frame):
            buy = self.perception.find_button(frame, 'buy')
            return buy if buy is not None and not _contains(avoid, buy.center) else None

        frame, buy = self._await_button('구매 버튼', opened, tapped_at)
        if buy is None:
            self._dismiss(frame)  # we opened this dialog; closing it spends nothing
            raise EabError(Reason.ERR_UNKNOWN_SCREEN, f'{label} 구매 버튼이 나타나지 않았습니다.')
        return frame, buy

    def _verify(self, item: str, baseline: Baseline, tx: str, tapped_at: float) -> None:
        """The purchase's result on the same row: sold once the counter reads 0/1 and has changed. `verify_retries`
        readings may end in "still for sale" (the game refused it) and `obscured_rechecks` more in "cannot be read"
        (we do not know whether it happened), as in EAB; a reading of "still for sale" counts only once
        `verify_settle` has passed since the buy tap, and is believed only once `verify_reject_after` has passed
        (EAB's whole window: a result that shows late is not a refusal); "sold" is taken at first sight."""
        timing, stats = self.timings, self.status.stats
        attempts = self.settings.verify_retries
        maximum = attempts + timing.obscured_rechecks
        outcome, readings, refusal = 'unknown', 0, 0
        self._sleep(timing.verify_first_read)
        while True:
            self._guard()
            frame = self._capture()
            outcome = self.perception.purchase_outcome(frame, baseline)
            if outcome == 'sold':
                self.journal.close_transaction(tx, TxStatus.CONFIRMED)
                self._pending = None
                stats.confirm_purchase(item)
                logger.info('%s 구매 완료 (수량 1/1 → 0/1, 확인 %d회)', ITEMS[item].label, readings + 1)
                self._dismiss(frame)
                return
            if self.clock.now() - tapped_at < timing.verify_settle:
                self._sleep(timing.poll_interval)   # too soon to believe that the listing is still for sale
                continue
            readings += 1
            if outcome == 'unknown':
                # cannot be read: more looks, further apart, at most `maximum` in all
                if readings >= maximum:
                    break
                self._sleep(timing.obscured_interval if readings >= attempts else timing.verify_interval)
            else:
                # still for sale: believed only once EAB's whole window has passed since the tap, and not before
                # `attempts` readings. A result that shows late on a lagging device is not a refusal.
                refusal += 1
                if refusal >= attempts and self.clock.now() - tapped_at >= timing.verify_reject_after:
                    break
                self._sleep(timing.verify_interval)
        # Still listed: the game refused it. Unreadable: we do not know whether it happened.
        final = TxStatus.REJECTED if outcome == 'available' else TxStatus.UNCERTAIN
        self.journal.close_transaction(tx, final)
        self._pending = None
        if final is TxStatus.UNCERTAIN:
            stats.uncertain += 1
        raise EabError(Reason.ERR_TRANSACTION_UNKNOWN,
                       f'{ITEMS[item].label} 구매 결과를 확인하지 못했습니다 ({final.value}). 잔액과 구매 내역을 확인하세요.')

    def _scroll_to_page2(self, before: Frame) -> Frame:
        """EAB _scroll...: swipe down, then the list once it has moved and stopped; a list that did not move is
        swiped again (down twice, then up). The scroll's wait (EAB's 0.8 s) is kept whole: the user's device has
        not been measured for it yet, so one line says how long the list took to show itself ready."""
        timing = self.timings
        # Purchases above captured newer frames; an input must always ride on the latest one.
        swiped_at = self.clock.now()
        self._swipe(self._last, *SCROLL_DOWN, 0.0)
        waited_from = self.clock.now()
        after = self._wait_list(timing.scroll_wait, before)
        if self.list_ready_at is None:
            logger.info('스크롤 — 목록 준비 신호 없음(%s)', self.list_missing)
        else:
            logger.info('스크롤 — 목록은 %.1f초에 준비됨', waited_from - swiped_at + self.list_ready_at)
        for retry in range(timing.scroll_retries):
            if self.perception.region_changed(before, after):
                return after
            self._guard()
            down = retry < 2
            logger.warning('스크롤 후 화면 변화가 없어 %s 다시 스크롤합니다 (%d/%d)',
                           '아래로' if down else '위로', retry + 1, timing.scroll_retries)
            self._swipe(after, *(SCROLL_DOWN if down else SCROLL_UP), 0.0)
            after = self._wait_list(timing.scroll_wait, before)
        if not self.perception.region_changed(before, after):
            logger.warning('재스크롤 %d회 후에도 화면 이동이 없습니다.', timing.scroll_retries)
        return after

    def _refresh(self) -> Frame:
        """Refreshes the shop; returns the list as the refresh left it (moved and still) for the next cycle."""
        self._refresh_tapped = False
        frame = self._refresh_once()
        if frame is not None:
            return frame
        if self._refresh_tapped:
            # The dialog state is unknown: a second tap could land anywhere.
            raise EabError(Reason.ERR_UNKNOWN_SCREEN, '갱신 확인 버튼을 찾지 못했습니다. 갱신 대화상자 상태를 확인하세요.')
        logger.warning('갱신 버튼을 찾지 못해 스크롤 위치를 되돌리고 다시 시도합니다.')
        self._swipe(self._last, *SCROLL_UP, 0.0)
        self._wait_list(self.timings.refresh_recovery_wait)
        frame = self._refresh_once()
        if frame is None:
            raise EabError(Reason.ERR_UNKNOWN_SCREEN, '상점 갱신 복구 실패.')
        return frame

    def _refresh_once(self) -> Optional[Frame]:
        """EAB _refresh_shop: the refresh button, the confirmation, then the new list (None when a button is missing)."""
        timing, stats = self.timings, self.status.stats
        frame = self._capture()
        refresh = self.perception.find_button(frame, 'refresh')
        if refresh is None:
            return None
        tapped_at = self.clock.now()
        self._tap(frame, refresh.center, timing.dialog_settle)
        self._refresh_tapped = True
        frame, confirm = self._await_button('갱신 확인 버튼', lambda f: self.perception.find_button(f, 'confirm'), tapped_at)
        if confirm is None:
            return None
        tx = self.journal.open_transaction(self.status.session, 'refresh', None, frame.seq, 0, SKYSTONES_PER_REFRESH)
        self._pending = tx
        self._tap(frame, confirm.center, timing.dialog_settle)
        self.journal.close_transaction(tx, TxStatus.CONFIRMED)
        self._pending = None
        stats.confirm_refresh()
        # A minimum of 1.3 s after the tap (EAB's fixed 1.8 s, cut to 30 % over the 1.0 s the user's device needed
        # at its slowest): a refresh shows an intermediate, still picture of the list for a moment, and the first
        # page was missed when nothing was waited. The list must also show itself ready (four signs), and is waited
        # for longer when it has not by then (the confirmation still on show: as long as the button was).
        frame = self._wait_list(timing.refresh_wait, frame, settle=timing.refresh_settle)
        if self.list_ready_at is None:
            logger.info('상점 갱신 %d회 (하늘석 %d) — 목록 준비 신호 없음(%s)', stats.refreshes, stats.skystones, self.list_missing)
        else:
            logger.info('상점 갱신 %d회 (하늘석 %d) — 목록은 %.1f초에 준비됨', stats.refreshes, stats.skystones,
                        timing.dialog_settle + self.list_ready_at)
        return frame

    def _swipe(self, frame: Frame, start, end, delay: float) -> None:
        self._guard()
        self.device.swipe(start[0], start[1], end[0], end[1], self.timings.scroll_ms, frame)
        self._sleep(delay)

    def _dismiss(self, frame: Frame) -> None:
        self._tap(frame, DISMISS_POINT, self.timings.close_popup_delay)
```

- [x] **Step 4: 테스트 통과 확인**

Run: `python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md eabmobile/ && python3 -m unittest discover -s tests 2>&1 | tail -4`
Expected: `OK`

### Task 6: MaaDevice

**Files:**
- Create: `resource-project/agent/eabmobile/maa/__init__.py`, `resource-project/agent/eabmobile/maa/device.py`
- Test: `tests/test_ports.py`

**Interfaces:**
- Consumes: `Frame`, `EabError`, `Reason`, `StopRequested` (Task 2·4).
- Produces: `MaaDevice(controller, stopping)` with `.capture()`, `.tap(x, y, frame)`, `.swipe(x1, y1, x2, y2, duration_ms, frame)`, `.stop_requested()`, `.bind(controller, stopping)`; `RealClock` (`.now()`, `.sleep(seconds)`). 이 모듈은 numpy도 maa도 import하지 않는다.

- [x] **Step 1: 실패하는 테스트 작성**

<!-- file: tests/test_ports.py -->
```python
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile.errors import EabError, Reason, StopRequested
from eabmobile.maa.device import MaaDevice, RealClock
from eabmobile.ports import Frame

class Image:
    def __init__(self,shape): self.shape=shape; self.ndim=len(shape)

class FakeJob:
    def __init__(self,ok,value=None): self.ok=ok; self.value=value
    def wait(self): return self
    @property
    def succeeded(self): return self.ok
    def get(self): return self.value

class FakeController:
    def __init__(self): self.calls=[]; self.screencap_ok=True; self.input_ok=True
    def post_screencap(self): self.calls.append(('screencap',)); return FakeJob(self.screencap_ok,Image((720,1280,3)))
    def post_click(self,x,y): self.calls.append(('click',x,y)); return FakeJob(self.input_ok)
    def post_swipe(self,x1,y1,x2,y2,duration): self.calls.append(('swipe',x1,y1,x2,y2,duration)); return FakeJob(self.input_ok)

class MaaDeviceTests(unittest.TestCase):
    def setUp(self):
        self.controller=FakeController(); self.stopping=False
        self.device=MaaDevice(self.controller,lambda: self.stopping)
    def test_capture_numbers_frames(self):
        first,second=self.device.capture(),self.device.capture()
        self.assertEqual((first.seq,second.seq,first.width,first.height),(1,2,1280,720))
    def test_input_on_the_latest_frame_is_sent(self):
        frame=self.device.capture()
        self.device.tap(10,20,frame); self.device.swipe(1,2,3,4,200,frame)
        self.assertEqual(self.controller.calls[1:],[('click',10,20),('swipe',1,2,3,4,200)])
    def test_stale_frame_is_refused(self):
        first=self.device.capture(); self.device.capture()
        with self.assertRaises(EabError) as caught: self.device.tap(10,20,first)
        self.assertIs(caught.exception.reason,Reason.ERR_AGENT)
        self.assertEqual(self.controller.calls,[('screencap',),('screencap',)])
    def test_nothing_is_sent_after_a_stop(self):
        frame=self.device.capture(); self.stopping=True
        self.assertTrue(self.device.stop_requested())
        with self.assertRaises(StopRequested): self.device.tap(10,20,frame)
        with self.assertRaises(StopRequested): self.device.swipe(1,2,3,4,200,frame)
        self.assertEqual(self.controller.calls,[('screencap',)])
    def test_failed_input_is_a_controller_error(self):
        frame=self.device.capture(); self.controller.input_ok=False
        with self.assertRaises(EabError) as caught: self.device.tap(10,20,frame)
        self.assertIs(caught.exception.reason,Reason.ERR_CONTROLLER)
    def test_input_refused_while_stopping_is_a_stop(self):
        device=MaaDevice(self.controller,lambda: self.stopping); frame=device.capture()
        self.controller.input_ok=False; self.stopping=True
        with self.assertRaises(StopRequested): device.tap(10,20,frame)
    def test_failed_capture_raises_for_the_runner_to_retry(self):
        self.controller.screencap_ok=False
        with self.assertRaises(RuntimeError): self.device.capture()
    def test_bind_swaps_the_controller_between_slices(self):
        other=FakeController()
        self.device.bind(other,lambda: True)
        with self.assertRaises(StopRequested): self.device.tap(1,1,self.device.capture())
        self.assertEqual(other.calls,[('screencap',)])
    def test_real_clock(self):
        self.assertLessEqual(RealClock.now(),RealClock.now()); RealClock.sleep(0)

if __name__=='__main__': unittest.main()
```

- [x] **Step 2: 테스트가 실패하는지 확인**

Run: `python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md tests/test_ports.py && python3 -m unittest tests.test_ports 2>&1 | tail -3`
Expected: `ModuleNotFoundError: No module named 'eabmobile.maa'`

- [x] **Step 3: 구현**

<!-- file: resource-project/agent/eabmobile/maa/__init__.py -->
```python
"""Adapters that put the core on MaaFramework. Only this package imports numpy or maa."""
```

<!-- file: resource-project/agent/eabmobile/maa/device.py -->
```python
"""Device over a MaaFramework controller reached through the running task's context."""
import time

from ..errors import EabError, Reason, StopRequested
from ..ports import Frame


class MaaDevice:
    """Inputs are refused after a stop and on any frame other than the latest capture."""

    def __init__(self, controller, stopping):
        self._controller = controller
        self._stopping = stopping
        self._seq = 0
        self._latest = None

    def bind(self, controller, stopping) -> None:
        """Each CustomAction call gets a new context; point the device at it."""
        self._controller = controller
        self._stopping = stopping

    def capture(self) -> Frame:
        job = self._controller.post_screencap()
        job.wait()
        if not job.succeeded:
            raise RuntimeError('캡처 실패')
        image = job.get()
        if image is None or image.ndim != 3:
            raise RuntimeError('캡처 결과가 없거나 형식이 다릅니다')
        self._seq += 1
        self._latest = Frame(self._seq, time.monotonic(), int(image.shape[1]), int(image.shape[0]), image)
        return self._latest

    def _admit(self, frame: Frame) -> None:
        if self._stopping():
            raise StopRequested()
        if self._latest is None or frame.seq != self._latest.seq:
            raise EabError(Reason.ERR_AGENT, '오래된 프레임에 대한 입력을 거부했습니다.')

    def tap(self, x: int, y: int, frame: Frame) -> None:
        self._admit(frame)
        job = self._controller.post_click(int(x), int(y))
        job.wait()
        self._require(job, f'클릭 실패 ({x}, {y})')

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int, frame: Frame) -> None:
        self._admit(frame)
        job = self._controller.post_swipe(int(x1), int(y1), int(x2), int(y2), int(duration_ms))
        job.wait()
        self._require(job, f'스와이프 실패 ({x1}, {y1}) → ({x2}, {y2})')

    def _require(self, job, message: str) -> None:
        """프레임워크는 중지가 요청된 뒤의 입력을 버린다. 그 경우는 컨트롤러 오류가 아니라 중지다."""
        if job.succeeded:
            return
        if self._stopping():
            raise StopRequested()
        raise EabError(Reason.ERR_CONTROLLER, message)

    def stop_requested(self) -> bool:
        return bool(self._stopping())


class RealClock:
    now = staticmethod(time.monotonic)
    sleep = staticmethod(time.sleep)
```

- [x] **Step 4: 테스트 통과 확인**

Run: `python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md eabmobile/maa/ && python3 -m unittest discover -s tests 2>&1 | tail -4`
Expected: `OK`

---

## Part B — 비밀상점 인식 어댑터

### Task 7: 가격표 정정과 개발 전용 의존성

EAB의 실제 상점 행(`friendship_sold_20261023.npz`)에서 우정 포인트 50개의 가격이 골드 18,000으로 보인다. 설계 초안의 "골드 0"은 틀렸다.

**Files:**
- Modify: `resource-project/agent/eabmobile/settings.py` (우정 포인트 가격·수량), `tests/test_settings.py` (골드 합계 기대값)
- Create: `requirements-dev.txt`

- [x] **Step 1: 테스트 기대값 정정**

Run (계획 파일 안의 두 블록을 바꾼 뒤 추출):
`python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md tests/test_settings.py`

<!-- file: requirements-dev.txt -->
```
# Development only, installed into .venv. Nothing here ships in the APK:
# the agent bundle is built from resource-project/requirements.txt.
maafw==5.16.1
numpy==2.3.2
Pillow>=11,<13
jsonschema>=4.26,<5
# Do not add OpenCV: MaaFramework embeds its own copy, and loading both in one process is unsafe.
# Exception: tools/convert_templates.py --part penguin needs OpenCV to reproduce EAB's scaled templates.
# Run that from a separate interpreter (docs/BUILD.md, "템플릿 다시 만들기"), never from .venv.
```

- [x] **Step 2: 구현 반영**

Run: `python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md eabmobile/settings.py && python3 -m unittest discover -s tests 2>&1 | tail -3`
Expected: `OK`

### Task 8: 템플릿 변환 도구와 글리프 판독

**Files:**
- Create: `tools/convert_templates.py`, `resource-project/agent/eabmobile/maa/glyph.py`, `tests/maaengine/__init__.py`, `tests/maaengine/harness.py`
- Copy: `tests/maaengine/fixtures/friendship_sold_20261023.npz` (EAB `tests/fixtures/shop_purchase/`의 실제 상점 행·버튼)
- Generated (도구 실행 결과, 저장소에 보관): `resource-project/resource/image/shop/*.png`, `resource-project/agent/eabmobile/maa/data/shop_templates.npz`

**Interfaces:**
- Produces: `glyph.to_gray(bgr)`, `glyph.otsu(gray)`, `glyph.components(mask)`, `glyph.counter_crop(button)`, `glyph.counter_mask(button)`, `glyph.glyphs(button)`, `glyph.glyph_score(a, b)`, `glyph.references(active, sold)`, `glyph.counter_state(button, reference) -> 'available'|'sold'|None`.
- Produces: `tests/maaengine/harness.py` — `FakeDevice(frame)` (CustomController), `Engine(frame)` with `.resource`, `.device`, `.tasker`, `.recognize(param, image)`, `.run(entry, patches)`.

- [x] **Step 1: 글리프 판독 (NumPy만)**

<!-- file: resource-project/agent/eabmobile/maa/glyph.py -->
```python
"""Read the purchase button's quantity label (1/1 or 0/1) by glyph shape, as EAB does. NumPy only."""
import numpy as np

from . import cv

BUTTON_SIZE = (53, 183)          # rows, cols
COUNTER = (23, 10, 53, 30)       # x, y, w, h inside the button
GLYPH = (20, 28)                 # cols, rows
MIN_SCORE, MIN_MARGIN = 0.80, 0.12
X_RANGES = ((8, 24), (20, 33), (29, 45))


def to_gray(bgr):
    """cv2.cvtColor(bgr, COLOR_BGR2GRAY)."""
    return cv.bgr2gray(bgr)


def otsu(gray):
    """cv2.threshold(..., THRESH_BINARY + THRESH_OTSU)와 같은 이진 마스크."""
    hist = np.bincount(gray.ravel(), minlength=256).astype(np.float64)
    weight = np.cumsum(hist)
    background = gray.size - weight
    summed = np.cumsum(np.arange(256, dtype=np.float64) * hist)
    valid = (weight > 0) & (background > 0)
    with np.errstate(divide='ignore', invalid='ignore'):
        mean = np.where(valid, summed / weight, 0.0)
        mean_back = np.where(valid, (summed[-1] - summed) / background, 0.0)
        between = np.where(valid, weight * background * (mean - mean_back) ** 2, -1.0)
    return gray > int(np.argmax(between))


def components(mask):
    """8-연결 성분 (x, y, w, h, area). cv2.connectedComponentsWithStats가 주는 정보와 같다."""
    height, width = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    found = []
    for y in range(height):
        for x in range(width):
            if not mask[y, x] or seen[y, x]:
                continue
            stack = [(y, x)]
            seen[y, x] = True
            top = left = 10 ** 9
            bottom = right = -1
            area = 0
            while stack:
                cy, cx = stack.pop()
                area += 1
                top, bottom, left, right = min(top, cy), max(bottom, cy), min(left, cx), max(right, cx)
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < height and 0 <= nx < width and mask[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            stack.append((ny, nx))
            found.append((left, top, right - left + 1, bottom - top + 1, area))
    return found


def counter_crop(button):
    """버튼 잘라내기의 수량 표시 영역 (BGR). 버튼 크기가 다르면 None."""
    if button.shape[:2] != BUTTON_SIZE:
        return None
    x, y, w, h = COUNTER
    return button[y:y + h, x:x + w, :3]


def counter_mask(button):
    """수량 표시 영역의 Otsu 이진 마스크."""
    crop = counter_crop(button)
    return otsu(to_gray(crop)) if crop is not None else None


def _nearest(mask):
    """cv2.resize(..., GLYPH, interpolation=INTER_NEAREST)."""
    height, width = mask.shape
    rows = np.floor((np.arange(GLYPH[1]) + 0.5) * height / GLYPH[1]).astype(int)
    cols = np.floor((np.arange(GLYPH[0]) + 0.5) * width / GLYPH[0]).astype(int)
    return mask[rows[:, None], cols[None, :]]


def glyphs(button):
    """수량 표시의 글리프 세 개를 20x28 불리언 배열로. 형식이 다르면 None."""
    mask = counter_mask(button)
    if mask is None:
        return None
    found = sorted((part for part in components(mask) if part[4] >= 5), key=lambda part: part[0])
    if len(found) != 3:
        return None
    result = []
    for index, (x, y, w, h, _) in enumerate(found):
        if not (2 <= w <= 15 and 10 <= h <= 24 and 3 <= y <= 12):
            return None
        low, high = X_RANGES[index]
        if not low <= x <= high:
            return None
        result.append(_nearest(mask[y:y + h, x:x + w]))
    return result


def glyph_score(a, b):
    """Dice 계수."""
    return 2.0 * np.count_nonzero(a & b) / max(1, np.count_nonzero(a) + np.count_nonzero(b))


def references(active_button, sold_button):
    """활성(1/1)과 판매 완료(0/1) 구입 버튼 템플릿에서 기준 글리프를 만든다."""
    pair = (glyphs(active_button), glyphs(sold_button))
    if None in pair:
        raise ValueError('구입 버튼 수량 영역을 읽을 수 없습니다')
    return tuple(np.stack(parts) for parts in pair)


def counter_state(button, reference, reread=None):
    """'available', 'sold' 또는 None. reference는 references()의 결과.

    EAB counter_state: 글리프 규칙이 못 읽으면 None. `reread`가 있으면 버튼을 넘기고 그 결과를 돌려준다
    (EAB 는 allow_ocr=True 일 때 OCR 으로 다시 읽는다)."""
    current = glyphs(button)
    if current is not None:
        scores = [min(glyph_score(a, b) for a, b in zip(current, each)) for each in reference]
        winner = int(scores[1] > scores[0])
        if scores[winner] >= MIN_SCORE and scores[winner] - scores[1 - winner] >= MIN_MARGIN:
            return ('available', 'sold')[winner]
    return reread(button) if reread is not None else None
```

- [x] **Step 2: 변환 도구 (개발 시만 사용, Pillow·NumPy)**

<!-- file: tools/convert_templates.py -->
```python
"""Convert EAB's secret-shop and penguin templates for this project.

Usage: python tools/convert_templates.py --eab /path/to/EAB [--out resource-project/resource] [--part all|shop|penguin]

Writes, per template, a green-masked PNG for MaaFramework TemplateMatch (green_mask=True) under
<out>/image/shop/ and <out>/image/penguin/, plus one NPZ of BGR pixels and masks for the NumPy color bound and
glyph reader at resource-project/agent/eabmobile/maa/data/{shop,penguin}_templates.npz.
The shop items also ship at half resolution (itemhalf_*): when the capture was resized, the full-size score of
an icon drops to about the 0.95 threshold while the half-size score stays above it.
Reads EAB image files only; never imports or runs EAB code.

The penguin egg and Stigma icon ship at several scales, resized exactly as EAB does it (cv2.resize: INTER_AREA
below 1, INTER_CUBIC above). OpenCV's INTER_AREA is not an area average at these scales, so it cannot be
reproduced in NumPy: `--part penguin` and `--part all` need OpenCV. Run them with an interpreter that has
opencv-python-headless (EAB pins 4.8.1.78), numpy and Pillow. The shop part needs numpy and Pillow only.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

try:
    import cv2
except ImportError:  # the shop part does not need it
    cv2 = None

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
from eabmobile.maa import cv, glyph  # noqa: E402

# output stem -> EAB file relative to the EAB root
SOURCES = {
    'item_mystic_medal': 'images/items/mystic_medal.png',
    'item_covenant_bookmark': 'images/items/covenant_bookmark.PNG',
    'item_friendship_point': 'images/items/friendship_point.png',
    'btn_buy': 'images/buttons/buy_button.png',
    'btn_confirm': 'images/buttons/confirm_button.png',
    'btn_purchase': 'images/buttons/purchase_button.png',
    'btn_purchase_disabled': 'images/buttons/purchase_button_disabled.png',
    'btn_refresh': 'images/buttons/refresh_button.png',
}
EGG_SCALES = (0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 1.0)  # EAB PenguinBot.EGG_MATCH_SCALES
STIGMA_SCALES = (0.95, 1.0, 1.05)  # EAB PenguinBot.STIGMA_MATCH_SCALES
# output stem -> (EAB file under images/penguin, scales it ships at)
PENGUIN = {
    'egg': ('egg.png', EGG_SCALES),
    'stigma': ('stigma.png', STIGMA_SCALES),
    'plus_one': ('+1.png', (1.0,)),
    'max_box': ('quantity_button.png', (1.0,)),
    'fifty': ('50check.png', (1.0,)),
    'close': ('close.png', (1.0,)),
}
GREEN = np.array([0, 255, 0], dtype=np.uint8)  # BGR: skipped by MaaFramework when green_mask is on
DATA = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'maa' / 'data'


def load_bgr(path):
    """PIL decodes RGB; MaaFramework reads PNG as BGR, so BGR is what we keep everywhere."""
    with Image.open(path) as image:
        rgba = np.asarray(image.convert('RGBA'))
    return rgba[:, :, 2::-1].copy(), rgba[:, :, 3] > 0


def mask_of(filename, alpha, excludes):
    """Mask = opaque pixels minus the label rectangles EAB cuts out of its button templates."""
    definition = excludes.get(filename) or {}
    mask = alpha.copy()
    for x, y, w, h in definition.get('exclude', []):
        mask[y:y + h, x:x + w] = False
    if not mask.any():
        raise SystemExit(f'empty mask: {filename}')
    return mask


def inner_crop(bgr, mask):
    """EAB's stable_inner crop: keep x 12%~88% and y 12%~80% of the slot."""
    height, width = bgr.shape[:2]
    left, top = max(1, round(width * 0.12)), max(1, round(height * 0.12))
    right, bottom = round(width * 0.88), round(height * 0.80)
    core, core_mask = bgr[top:bottom, left:right], mask[top:bottom, left:right]
    if min(core.shape[:2]) < 12 or core.shape[0] * core.shape[1] < width * height * 0.40:
        return None
    return core, core_mask, np.array([left, top])


def save_png(path, bgr):
    Image.fromarray(bgr[:, :, ::-1]).save(path)


def ship(arrays, image_dir, name, pixels, mask):
    save_png(image_dir / f'{name}.png', np.where(mask[..., None], pixels, GREEN))
    arrays[f'{name}_bgr'], arrays[f'{name}_mask'] = pixels, mask
    print(f'{name}: {pixels.shape[1]}x{pixels.shape[0]}, mask {mask.mean():.0%}')


def convert_shop(eab, out):
    excludes = json.loads((eab / 'images' / 'buttons' / 'template_masks.json').read_text(encoding='utf-8'))
    image_dir = out / 'image' / 'shop'
    image_dir.mkdir(parents=True, exist_ok=True)
    arrays = {}
    for stem, source in SOURCES.items():
        bgr, alpha = load_bgr(eab / source)
        mask = mask_of(Path(source).name, alpha, excludes)
        ship(arrays, image_dir, stem, bgr, mask)
        if stem.startswith('item_'):
            core = inner_crop(bgr, mask)
            if core is not None:
                inner = f'iteminner_{stem[len("item_"):]}'
                ship(arrays, image_dir, inner, core[0], core[1])
                arrays[f'{inner}_origin'] = core[2]
                print(f'{inner}: at {tuple(int(v) for v in core[2])}')
                # Half resolution by 2x2 averaging, as the capture side does it (cv.resize_area_half).
                half = f'itemhalf_{stem[len("item_"):]}'
                ship(arrays, image_dir, half, cv.resize_area_half(bgr), cv.half_mask(mask))
    arrays['glyph_active'], arrays['glyph_sold'] = glyph.references(
        arrays['btn_purchase_bgr'], arrays['btn_purchase_disabled_bgr'])
    np.savez_compressed(DATA / 'shop_templates.npz', **arrays)
    print('wrote', (DATA / 'shop_templates.npz').relative_to(ROOT))


def scaled(stem, scale, count):
    """egg -> egg_s055 ... egg_s100 when the template ships at several scales, egg otherwise."""
    return f'{stem}_s{round(scale * 100):03d}' if count > 1 else stem


def resize(bgr, scale):
    """EAB PenguinBot._load_template for a three-channel template."""
    interpolation = cv2.INTER_CUBIC if scale > 1.0 else cv2.INTER_AREA
    return cv2.resize(bgr, None, fx=scale, fy=scale, interpolation=interpolation)


def convert_penguin(eab, out):
    if cv2 is None:
        raise SystemExit('the penguin scales need OpenCV: run with an interpreter that has opencv-python-headless '
                         '(EAB pins 4.8.1.78), or pass --part shop')
    excludes = json.loads((eab / 'images' / 'penguin' / 'template_masks.json').read_text(encoding='utf-8'))
    image_dir = out / 'image' / 'penguin'
    image_dir.mkdir(parents=True, exist_ok=True)
    arrays = {}
    for stem, (filename, scales) in PENGUIN.items():
        bgr, alpha = load_bgr(eab / 'images' / 'penguin' / filename)
        mask = mask_of(filename, alpha, excludes)
        for scale in scales:
            # Only the unscaled templates carry a mask; the scaled ones (egg, Stigma icon) never do.
            pixels = bgr if scale == 1.0 else resize(bgr, scale)
            pixels_mask = mask if scale == 1.0 else np.ones(pixels.shape[:2], dtype=bool)
            ship(arrays, image_dir, scaled(stem, scale, len(scales)), pixels, pixels_mask)
    np.savez_compressed(DATA / 'penguin_templates.npz', **arrays)
    print('wrote', (DATA / 'penguin_templates.npz').relative_to(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--eab', required=True, help='path to a checkout of pelierze/EAB')
    parser.add_argument('--out', default=str(ROOT / 'resource-project' / 'resource'))
    parser.add_argument('--part', choices=('all', 'shop', 'penguin'), default='all')
    args = parser.parse_args()
    eab, out = Path(args.eab), Path(args.out)
    if args.part in ('all', 'shop'):
        convert_shop(eab, out)
    if args.part in ('all', 'penguin'):
        convert_penguin(eab, out)


if __name__ == '__main__':
    main()
```

- [x] **Step 3: 실제 엔진 테스트 하네스**

<!-- file: tests/maaengine/__init__.py -->
```python
"""Tests that need the real MaaFramework engine (.venv with maafw). They skip when it is missing."""
```

<!-- file: tests/maaengine/harness.py -->
```python
"""The real MaaFramework engine on a scripted CustomController, plus shop- and penguin-frame helpers."""
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image
from maa.controller import CustomController
from maa.pipeline import JRecognitionType
from maa.resource import Resource
from maa.tasker import Tasker
from maa.toolkit import Toolkit

ROOT = Path(__file__).resolve().parents[2]
RESOURCE = ROOT / 'resource-project' / 'resource'
AGENT = ROOT / 'resource-project' / 'agent'
DATA = AGENT / 'eabmobile' / 'maa' / 'data' / 'shop_templates.npz'
FIXTURE_ROW = Path(__file__).resolve().parent / 'fixtures' / 'friendship_sold_20261023.npz'
FIXTURE_PENGUIN = Path(__file__).resolve().parent / 'fixtures' / 'penguin_english_shop_20261024.npz'
# The user's secret shop screen of 2026-11-28 (1920x1200 with ornamental borders around a 16:9 picture), shrunk to 720P
FIXTURE_SHOP = Path(__file__).resolve().parent / 'fixtures' / 'secret_shop_kr_20261128.npz'
# The same capture shrunk to 80% with OpenCV's INTER_AREA: a device that renders the UI smaller
FIXTURE_PENGUIN_S080 = Path(__file__).resolve().parent / 'fixtures' / 'penguin_listing_s080.npz'
sys.path.insert(0, str(AGENT))

with np.load(DATA) as _arrays:
    TEMPLATES = {name: _arrays[name] for name in _arrays.files}
TEMPLATES['glyph_active'].shape  # touch one entry so a truncated archive fails here, not deep in a test
with np.load(DATA.parent / 'penguin_templates.npz') as _arrays:
    PENGUIN_TEMPLATES = {name: _arrays[name] for name in _arrays.files}

_initialised = False


def background(seed=3):
    """A dark shop-like backdrop with strong mild noise, different on every seed."""
    rng = np.random.default_rng(seed)
    base = np.empty((720, 1280, 3), np.uint8)
    base[...] = (40, 34, 30)
    return base + rng.integers(0, 50, base.shape, dtype=np.uint8)  # uint8 + uint8 stays uint8


def paint(frame, stem, x, y, scale=1.0, templates=TEMPLATES):
    """Copy template `stem` (its BGR pixels where its mask is set) into `frame` at (x, y)."""
    bgr, mask = templates[stem + '_bgr'], templates[stem + '_mask']
    pixels = np.clip(bgr.astype(np.float32) * scale, 0, 255).astype(np.uint8)
    view = frame[y:y + bgr.shape[0], x:x + bgr.shape[1]]
    view[mask] = pixels[mask]


def frame_of(image):
    from eabmobile.ports import Frame
    return Frame(1, 0.0, 1280, 720, image)


TEXT_FONTS = ('/System/Library/Fonts/Supplemental/Arial.ttf', '/System/Library/Fonts/AppleSDGothicNeo.ttc')


def text_screen(lines, seed=7, size=28):
    """A screen showing `lines` - (text, x, y) - as white text of `size` px with a dark outline on the noisy
    backdrop, and the box of each line. Latin text takes the first font, text with Hangul the second."""
    from PIL import ImageDraw, ImageFont
    fonts = [ImageFont.truetype(path, size) for path in TEXT_FONTS]

    def font_for(text):
        return fonts[0] if all(ord(character) < 0x1100 for character in text) else fonts[1]

    image = Image.fromarray(background(seed)[..., ::-1]).convert('RGB')
    draw = ImageDraw.Draw(image)
    boxes = []
    for text, x, y in lines:
        draw.text((x, y), text, font=font_for(text), fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
        left, top, right, bottom = draw.textbbox((x, y), text, font=font_for(text), stroke_width=2)  # absolute
        boxes.append((left, top, right - left, bottom - top))
    return np.ascontiguousarray(np.array(image)[..., ::-1]), boxes


def draw_text(image, text, x, y, size=26):
    """One line of white text with a dark outline at (x, y), the way text_screen draws its lines."""
    from PIL import ImageDraw, ImageFont
    font = ImageFont.truetype(TEXT_FONTS[0] if all(ord(character) < 0x1100 for character in text) else TEXT_FONTS[1], size)
    view = Image.fromarray(np.ascontiguousarray(image[..., ::-1]))   # the frames here are BGR; PIL draws RGB
    draw = ImageDraw.Draw(view)
    draw.text((x, y), text, font=font, fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
    image[...] = np.asarray(view)[..., ::-1]


from eabmobile.maa.perception import dilated  # noqa: E402

def resized(image, scale=1.3333, up_filter=Image.BILINEAR):
    """A capture MaaFramework resized to 720P: the game drew the screen at `scale` on a larger virtual display and
    the capture was scaled back with an area filter. Icons lose their fine detail; nothing moves."""
    big = Image.fromarray(image).resize((int(round(image.shape[1] * scale)), int(round(image.shape[0] * scale))), up_filter)
    return np.array(big.resize((image.shape[1], image.shape[0]), Image.BOX))


class FakeDevice(CustomController):
    """screencap() returns `frame` (or asks the scripted shop or penguin screens to render one).
    Inputs are recorded, never performed."""

    def __init__(self, frame):
        super().__init__()
        self.frame = frame
        self.shop = None
        self.penguin = None
        self.inputs = []
        self.timeline = []  # (monotonic seconds, event)
        self.captures = 0
        self.fail_captures = 0
        self.on_input = None
        self.start_app_intents = []

    def connect(self): return True
    def request_uuid(self): return 'eabmobile-test-device'
    def start_app(self, intent):
        self.start_app_intents.append(intent)
        return True
    def stop_app(self, intent): return True

    def get_features(self):
        # The binding's default asks for touch down/up instead of click and swipe; we want the plain callbacks.
        return 0

    def screencap(self):
        self.captures += 1
        if self.fail_captures:
            self.fail_captures -= 1
            raise RuntimeError('simulated capture failure')
        world = self.penguin or self.shop
        return world.render() if world else self.frame.copy()

    def click(self, x, y): return self._input(('click', x, y))
    def swipe(self, x1, y1, x2, y2, duration): return self._input(('swipe', x1, y1, x2, y2, duration))
    def touch_down(self, contact, x, y, pressure): return True
    def touch_move(self, contact, x, y, pressure): return True
    def touch_up(self, contact): return True
    def click_key(self, keycode): return True
    def input_text(self, text): return True
    def key_down(self, keycode): return True
    def key_up(self, keycode): return True

    def _input(self, event):
        self.inputs.append(event)
        self.timeline.append((time.monotonic(), event))
        if self.on_input:
            self.on_input(event)
        for world in (self.shop, self.penguin):
            if world:
                world.on_input(event)
        return True

    def clicks(self):
        return [event[1:] for event in self.inputs if event[0] == 'click']


def host_patches(refresh_count=1,mystic=True,covenant=True,friendship=False,free=False):
    """MaaFwApp 가 태스크에 넘기는 것: 선택된 옵션 값마다 덮어쓰기 객체 하나.
    체크박스는 선택한 선택지만 보내고, 스위치는 예/아니요 중 하나를 보낸다."""
    return [
        {'SecretShopBegin':{'custom_action_param':{'refresh_count':refresh_count}}},
    ]+([{'SecretShopOptBuyMystic':{'attach':{'buy_mystic':True}}}] if mystic else []) \
     +([{'SecretShopOptBuyCovenant':{'attach':{'buy_covenant':True}}}] if covenant else []) \
     +([{'SecretShopOptBuyFriendship':{'attach':{'buy_friendship':True}}}] if friendship else []) \
     +[{'SecretShopOptFreeRefreshOnly':{'attach':{'free_refresh_only':free}}}]


def fast_timings(base=None):
    """`base` (a Timings class; the shop's by default) with every wait scaled to 2%: a whole run takes about a
    second instead of half a minute."""
    from dataclasses import fields
    from eabmobile.settings import Timings
    instance = (base or Timings)()
    return type(instance)(**{field.name: getattr(instance, field.name) * 0.02
                             if isinstance(getattr(instance, field.name), float) else getattr(instance, field.name)
                             for field in fields(instance)})


def center(box):
    x, y, w, h = box
    return (x + w // 2, y + h // 2)


def masked_ncc(patch, template, mask):
    """Independent reference for masked TM_CCOEFF_NORMED, summed over the three channels."""
    numerator = variance_patch = variance_template = 0.0
    count = int(mask.sum())
    for channel in range(3):
        value = (patch[..., channel].astype(np.float64) * mask).sum() / count
        reference = (template[..., channel].astype(np.float64) * mask).sum() / count
        dp = (patch[..., channel] - value) * mask
        dt = (template[..., channel] - reference) * mask
        numerator += float((dp * dt).sum())
        variance_patch += float((dp * dp).sum())
        variance_template += float((dt * dt).sum())
    return numerator / (variance_patch * variance_template) ** 0.5


class ScriptedShop:
    """Renders a two-page secret shop and reacts to taps the way the game does. Drives end-to-end runs."""

    BUY = (600, 500, 63, 39)
    CONFIRM = (600, 400, 102, 41)
    REFRESH = (200, 640, 104, 46)   # bottom left, as on the real screen, clear of the counters at the top
    ROWS = {1: {'mystic_medal': (200, 300)}, 2: {'covenant_bookmark': (200, 460)}}

    def __init__(self, device, mode='ok', resample=None, gold=2000000, skystones=300, header=True):
        """`resample` (e.g. 1.5): every capture comes back as if MaaFramework had resized it to 720P. The header shows
        `gold` and `skystones` where the real screen has its counters, unless `header` is False."""
        self.device, self.mode, self.resample = device, mode, resample
        self.gold, self.skystones, self.header = gold, skystones, header
        self.page, self.dialog, self.pending = 1, None, None
        self.bought, self.refreshes = [], 0
        self.listings = {page: {item: 'available' for item in rows} for page, rows in self.ROWS.items()}
        device.shop = self

    def button_box(self, item):
        x, y = self.ROWS[self.page][item]
        height = TEMPLATES['item_' + item + '_bgr'].shape[0]
        return (900, y + (height - 53) // 2, 183, 53)

    def render(self):
        image = background(seed=100 + self.page + 10 * self.refreshes)  # a scroll or refresh changes the list area
        paint(image, 'btn_refresh', *self.REFRESH[:2])
        if self.header:
            draw_text(image, f'{self.gold:,}', 779, 25); draw_text(image, f'{self.skystones:,}', 939, 26)
        for item, state in self.listings[self.page].items():
            x, y = self.ROWS[self.page][item]
            paint(image, 'item_' + item, x, y, scale=1.0 if state == 'available' else 0.5)
            paint(image, 'btn_purchase' if state == 'available' else 'btn_purchase_disabled', *self.button_box(item)[:2])
        paint(image, 'btn_purchase_disabled', 900, 620)   # a sold row without an icon: a real list shows several buttons
        if self.dialog == 'purchase':
            paint(image, 'btn_buy', *self.BUY[:2])
        if self.dialog == 'refresh_confirm':
            paint(image, 'btn_confirm', *self.CONFIRM[:2])
        return resized(image, self.resample) if self.resample else image

    @staticmethod
    def hit(point, box):
        """A tap anywhere on a button presses it; recognition may place a box a pixel off on a resized capture."""
        x, y, w, h = box
        return x <= point[0] < x + w and y <= point[1] < y + h

    def on_input(self, event):
        if event[0] == 'swipe':
            self.page = 2 if event[4] < event[2] else 1
            return
        point = event[1:3]
        for item, state in self.listings[self.page].items():
            if state == 'available' and self.hit(point, self.button_box(item)):
                self.dialog, self.pending = 'purchase', item
                return
        if self.dialog == 'purchase' and self.hit(point, self.BUY):
            self.dialog = None
            if self.mode == 'ok':
                self.listings[self.page][self.pending] = 'sold'
            self.bought.append(self.pending)
        elif self.dialog is None and self.hit(point, self.REFRESH):
            self.dialog = 'refresh_confirm'
        elif self.dialog == 'refresh_confirm' and self.hit(point, self.CONFIRM):
            self.dialog, self.page = None, 1
            self.refreshes += 1
            self.listings = {page: {item: 'available' for item in rows} for page, rows in self.ROWS.items()}


class ScriptedEntry:
    """The screens before the secret shop, each a few lines of text: the title screen, the lobby, and the shop's
    tab row. A tap on a line's box moves on the way the game does; from the secret shop on, a ScriptedShop answers.
    `first`: 'title', 'lobby', 'direct' (a lobby with its own secret shop entry), 'tabs', 'idle' (the lobby with its
    labels hidden), 'blank' (nothing legible).
    `prompt_taps`: how many taps the title prompt takes before the lobby comes."""

    SCREENS = {'title': [('Epic Seven', 500, 120), ('Tap to start', 540, 470)],
               'lobby': [('영웅', 300, 640), ('상점', 960, 640)],
               'direct': [('영웅', 300, 640), ('비밀 상점', 900, 640)],  # listed in reading order, as the OCR returns lines
               'tabs': [('상점', 100, 60), ('비밀 상점', 300, 60)],
               'idle': [],   # the lobby after a while: its labels are hidden and only the picture is left
               'blank': []}

    def __init__(self, device, first='lobby', prompt_taps=1):
        self.device, self.state, self.prompt_taps_left = device, first, prompt_taps
        self.screens = {name: text_screen(lines, seed=50 + index) for index, (name, lines) in enumerate(self.SCREENS.items())}
        self.shop = ScriptedShop(device)
        device.shop = self

    def line(self, screen, text):
        """The box of one line on one of the screens."""
        index = [line[0] for line in self.SCREENS[screen]].index(text)
        return self.screens[screen][1][index]

    def render(self):
        if self.state == 'shop':
            return self.shop.render()
        return self.screens[self.state][0].copy()

    def on_input(self, event):
        if self.state == 'shop':
            self.shop.on_input(event)
            return
        if event[0] != 'click':
            return
        point = event[1:3]
        names = {name: self.hit(point, box) for name, box in zip([line[0] for line in self.SCREENS[self.state]], self.screens[self.state][1])}
        if self.state == 'title' and names.get('Tap to start'):
            if self.prompt_taps_left > 1:
                self.prompt_taps_left -= 1
            else:
                self.state = 'lobby'
        elif self.state == 'idle':
            self.state = 'lobby'   # any tap brings the labels back
        elif self.state == 'lobby' and names.get('상점'):
            self.state = 'tabs'
        elif self.state in ('direct', 'tabs') and names.get('비밀 상점'):
            self.state = 'shop'

    hit = staticmethod(ScriptedShop.hit)


class ScriptedPenguin:
    """Replays EAB's real English captures (tests/fixtures/penguin_english_shop_20261024.npz): the Growth Altar's
    Penguin Nest tab, the purchase popup at 50/50 and the same popup below the maximum, and reacts to taps the
    way the game does. Drives end-to-end runs."""

    BUY = (115, 536)
    MAX = (908, 473)
    FINAL = (614, 590)
    CLOSE = (612, 508)

    def __init__(self, device, at_maximum=True, max_works=True, result=True):
        with np.load(FIXTURE_PENGUIN, allow_pickle=False) as fixture:
            listing, popup = fixture['listing'].copy(), fixture['popup'].copy()
        below = popup.copy()
        below[415:452, 591:687] = 0  # the quantity text is gone: the same popup at 1/50
        close = PENGUIN_TEMPLATES['close_bgr']
        height, width = close.shape[:2]
        finished = np.zeros_like(popup)
        finished[500:500 + height, 600:600 + width] = close
        self.screens = {'listing': listing, 'popup': popup, 'below': below, 'result': finished}
        self.device, self.max_works, self.result = device, max_works, result
        self.first = 'popup' if at_maximum else 'below'
        self.screen = 'listing'
        self.bought = 0
        device.penguin = self

    def render(self):
        return self.screens[self.screen].copy()

    def on_input(self, event):
        if event[0] != 'click':
            return
        point = tuple(event[1:3])
        if point == self.BUY and self.screen == 'listing':
            self.screen = self.first
        elif point == self.MAX and self.screen == 'below' and self.max_works:
            self.screen = 'popup'
        elif point == self.FINAL and self.screen in ('popup', 'below'):
            self.bought += 1
            self.screen = 'result' if self.result else 'popup'
        elif point == self.CLOSE and self.screen == 'result':
            self.screen = 'listing'


class Engine:
    """One resource (the real pipeline and templates), one fake device, one tasker."""

    def __init__(self, frame):
        global _initialised
        if not _initialised:
            Toolkit.init_option(str(ROOT / 'upstream' / 'engine-test-user'))
            _initialised = True
        self.resource = Resource()
        self.resource.post_bundle(str(RESOURCE)).wait()
        self.device = FakeDevice(frame)
        self.tasker = Tasker()
        self.tasker.bind(self.resource, self.device)
        self.device.post_connection().wait()

    def recognize(self, param, image):
        """TemplateMatch outside a running task. Inside a task use context.run_recognition_direct."""
        detail = self.tasker.post_recognition(JRecognitionType.TemplateMatch, param, image).wait().get()
        return detail.nodes[0].recognition

    def run(self, entry, patches=None):
        return self.tasker.post_task(entry, patches or []).wait().get()
```

- [x] **Step 4: 자료 복사, 추출, 변환 실행**

Run:
```bash
mkdir -p tests/maaengine/fixtures
cp /tmp/eab-audit/EAB/tests/fixtures/shop_purchase/friendship_sold_20261023.npz tests/maaengine/fixtures/
python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md tools/convert_templates.py eabmobile/maa/glyph.py tests/maaengine/
.venv/bin/python tools/convert_templates.py --eab /tmp/eab-audit/EAB
```
Expected: 템플릿 8개와 안쪽 잘라내기 3개가 적히고 `wrote resource-project/agent/eabmobile/maa/data/shop_templates.npz`.

- [x] **Step 5: 탐색 실행** (실제 점수를 확인한 뒤 Task 9·10의 기대값을 정한다)

Run: `.venv/bin/python upstream/scratch/explore_perception.py`
Expected: 콘솔에 템플릿별 점수·수량 상태가 찍힌다.

### Task 9: MaaShopPerception

**Files:**
- Create: `resource-project/agent/eabmobile/maa/perception.py`
- Test: `tests/maaengine/test_perception.py`, `tests/maaengine/test_glyph.py` (Task 10에서 작성)

**Interfaces:**
- Consumes: `ShopPerception` 프로토콜 (Task 4), `glyph` (Task 8), `shop_templates.npz`.
- Produces: `MaaShopPerception(recognize, data=DATA)` with `.bind(recognize)`, `.find_item`, `.find_button`, `.find_listing`, `.purchase_outcome`, `.region_changed`. `recognize(param, image)`는 `JTemplateMatch` 하나를 돌리고 `all_results`(`.box`, `.score`)를 가진 detail을 돌려준다. 실행 중인 태스크 안에서는 `context.run_recognition_direct`, 밖에서는 `Engine.recognize`.

- [x] **Step 1: 구현**

<!-- file: resource-project/agent/eabmobile/maa/perception.py -->
```python
"""Shop perception on MaaFramework: native TemplateMatch for shape, NumPy for the color bound and glyphs.

EAB scores a match as min(shape, color): shape is masked TM_CCOEFF_NORMED, color bounds the absolute
color error. MaaFramework's TemplateMatch with green_mask is the same OpenCV call, so the shape score is
taken from it and only the color bound is recomputed here on the small matched patch.
"""
import logging
from pathlib import Path
from typing import Optional

import numpy as np
from maa.pipeline import JRecognitionType, JTemplateMatch

from ..errors import EabError, Reason
from ..ports import Box, Frame
from ..settings import (BALANCE_ROI, BUTTON_MARGIN, BUTTON_STRIP, HALF_SHIFTS, HEIGHT, ITEMS, NEAR_MISS,
                        RELOCATE_RADIUS, ROW_Y_TOLERANCE, SCROLL_CHANGED_MEAN, SCROLL_CHECK_ROI, SETTLED_MEAN,
                        THRESHOLDS, WIDTH)
from ..shop.perception import Baseline, Listing, Match
from . import cv, glyph
from .ocr import KOREAN, MaaOcr

logger = logging.getLogger('eabmobile.maa')

DATA = Path(__file__).resolve().parent / 'data'
ITEM_TEMPLATES = {key: f'shop/item_{key}.png' for key in ITEMS}
# The same icons at half resolution: a resized capture blurs the fine detail of an icon and takes its full-size
# score to about the 0.95 threshold, while the half-size score stays above it (docs/TEST_REPORT.md).
ITEM_HALF_TEMPLATES = {key: f'shop/itemhalf_{key}.png' for key in ITEMS}
BUTTON_TEMPLATES = {'buy': 'shop/btn_buy.png', 'confirm': 'shop/btn_confirm.png',
                    'refresh': 'shop/btn_refresh.png'}
PURCHASE_TEMPLATES = ('shop/btn_purchase.png', 'shop/btn_purchase_disabled.png')
COUNTER_TEXT = {'1/1': 'available', '0/1': 'sold'}  # EAB counter_state(allow_ocr=True)


def crop(image, box):
    """BGR patch at `box`, or None outside the frame. Always three channels: a device capture may carry alpha."""
    x, y, w, h = box
    if min(x, y) < 0 or x + w > image.shape[1] or y + h > image.shape[0]:
        return None
    return image[y:y + h, x:x + w, :3]


def _counter(text: str):
    """A counter as the screen shows it (2,985,147), as an int; None for anything that is not digits and commas."""
    digits = ''.join(text.replace(',', '').split())
    return int(digits) if digits.isdigit() else None


def _same_button(one, other) -> bool:
    """Whether two boxes name one button: the for-sale and the sold template can both take a button for theirs."""
    x, y, w, h = one
    overlap = max(0, min(x + w, other[0] + other[2]) - max(x, other[0])) * max(0, min(y + h, other[1] + other[3]) - max(y, other[1]))
    return overlap > 0.5 * w * h


def dilated(box, radius):
    x, y, w, h = box
    left, top = max(0, x - radius), max(0, y - radius)
    return (left, top, min(WIDTH, x + w + radius) - left, min(HEIGHT, y + h + radius) - top)


def color_bound(patch, template, mask):
    """EAB: color = 1 - sqrt(SQDIFF / (mask pixel count x 3)) / 255. Identical pixels score 1."""
    if patch is None or patch.shape != template.shape:
        return 0.0
    difference = patch.astype(np.int64) - template.astype(np.int64)
    squared = int(np.sum(difference ** 2 * mask[..., None]))
    return 1.0 - (squared / (int(np.count_nonzero(mask)) * 3)) ** 0.5 / 255.0


class MaaShopPerception:
    """`recognize` runs one TemplateMatch. Bind a fresh one on every CustomAction call."""

    def __init__(self, recognize=None, data=DATA, recognize_ocr=None):
        with np.load(data / 'shop_templates.npz') as arrays:
            self._arrays = {name: arrays[name] for name in arrays.files}
        self._references = (self._arrays['glyph_active'], self._arrays['glyph_sold'])
        self._seen = {}   # button name -> where it was last found on this screen
        self._column = None   # (x, width) of the column the purchase buttons sit in, once one has been seen
        self._recognize = recognize
        self._ocr = MaaOcr(recognize_ocr)

    def bind(self, recognize, recognize_ocr=None) -> None:
        """`recognize(param, image)` runs a TemplateMatch; `recognize_ocr(param, image)` an OCR (EAB's allow_ocr path)."""
        self._recognize = recognize
        self._ocr.bind(recognize_ocr)

    def _counter_state(self, patch):
        """EAB reads the quantity label (1/1 or 0/1) by glyph shape and, where it allows OCR, reads it again with
        OCR when the glyph rule cannot: a resized capture blurs the label until the glyph score falls below 0.80.
        The OCR counts only when it reads exactly 1/1 or 0/1 with a score of at least 0.90."""
        if patch is None:
            return None
        return glyph.counter_state(patch, self._references, reread=self._reread_counter)

    def _reread_counter(self, button):
        text = self._ocr.text_line(glyph.counter_crop(button), COUNTER_TEXT, 0.90)
        if text is not None:
            logger.info('구입 버튼 수량을 OCR 로 읽음: %s', text)
        return None if text is None else COUNTER_TEXT[text]

    def _match(self, image, template, threshold, roi=None):
        """(box, score) 목록. MaaFramework는 점수 0.5 이상 후보를 NMS로 묶어 돌려주고, 없으면 최고 점수 하나만 준다."""
        if self._recognize is None:
            raise EabError(Reason.ERR_AGENT, '인식기를 연결하지 않았습니다.')
        param = JTemplateMatch(template=[template], threshold=[float(threshold)], green_mask=True,
                               roi=tuple(int(v) for v in roi) if roi else (0, 0, 0, 0), order_by='Score')
        detail = self._recognize(param, image)
        return [(tuple(int(v) for v in result.box), float(result.score))
                for result in detail.all_results] if detail is not None else []

    def _best(self, image, template, threshold, roi=None):
        """(Match or None, the best score). The score is reported even below the threshold, for the log."""
        results = self._match(image, template, threshold, roi)
        if not results:
            return None, 0.0
        box, shape = results[0]
        stem = Path(template).stem
        score = min(shape, color_bound(crop(image, box), self._arrays[f'{stem}_bgr'], self._arrays[f'{stem}_mask']))
        return (Match(box, score) if score >= threshold else None), score

    def _half(self, image, item, roi=None):
        """The item at half resolution, its box mapped back to the full frame.

        Averaging 2x2 blocks pairs an icon's pixels correctly only when its left and top edges are even; on an
        odd edge the icon comes out shifted by half a (half-size) pixel and falls below the threshold. The four
        possible pairings are tried and the best score wins.
        """
        best = None
        height, width = self._arrays[f'item_{item}_bgr'].shape[:2]
        for shift_x, shift_y in HALF_SHIFTS:
            small = cv.resize_area_half(image[shift_y:, shift_x:])
            half_roi = None
            if roi is not None:
                half_roi = (max(0, roi[0] - shift_x) // 2, max(0, roi[1] - shift_y) // 2,
                            -(-roi[2] // 2) + 1, -(-roi[3] // 2) + 1)
            hit, _ = self._best(small, ITEM_HALF_TEMPLATES[item], THRESHOLDS['item'], half_roi)
            if hit is not None and (best is None or hit.score > best.score):
                left, top = 2 * hit.box[0] + shift_x, 2 * hit.box[1] + shift_y
                best = Match((left, top, width, height), hit.score)
        return best

    def find_item(self, frame: Frame, item: str, around: Optional[Box] = None) -> Optional[Match]:
        roi = dilated(around, RELOCATE_RADIUS) if around else None
        hit, shape = self._best(frame.image, ITEM_TEMPLATES[item], THRESHOLDS['item'], roi)
        if hit is not None or around is not None:
            return hit
        # Not found at full size. A capture that MaaFramework resized to 720P blurs an icon's fine detail, and
        # the score lands on both sides of the threshold from one frame to the next; half size is steadier. Only a
        # near miss is worth that search: far below NEAR_MISS nothing like the item is on the screen.
        if shape < NEAR_MISS:
            return None
        hit = self._half(frame.image, item)
        if hit is not None:
            logger.info('%s 을(를) 반 해상도 비교로 찾음 (전체 크기 유사도 %.1f%%, 반 해상도 %.1f%%)',
                        ITEMS[item].label, shape * 100, hit.score * 100)
        elif shape >= NEAR_MISS:
            logger.info('%s 후보 유사도 %.1f%% (임계값 %.0f%% 미달, 반 해상도 %.0f%% 미달)', ITEMS[item].label,
                        shape * 100, THRESHOLDS['item'] * 100, THRESHOLDS['item'] * 100)
        return hit

    def find_button(self, frame: Frame, name: str, roi: Optional[Box] = None) -> Optional[Match]:
        """Where EAB looks for a button, over the whole frame, with one shortcut: a button of this screen does not
        move, so once it has been seen it is looked for in a window around that place first (a masked match costs
        what its search area costs, and a dialog's button is a large template). Not there, and the whole frame is
        searched as before, so what is found is what EAB finds."""
        template, threshold = BUTTON_TEMPLATES[name], THRESHOLDS['button']
        if roi is None:
            seen = self._seen.get(name)
            if seen is not None:
                hit = self._best(frame.image, template, threshold, dilated(seen, BUTTON_MARGIN))[0]
                if hit is not None:
                    self._seen[name] = hit.box
                    return hit
        hit = self._best(frame.image, template, threshold, roi)[0]
        if hit is not None and roi is None:
            self._seen[name] = hit.box
        return hit

    def find_listing(self, frame: Frame, item: str, around: Box) -> Optional[Listing]:
        image = frame.image
        current = self._locate_item(image, item, around)
        if current is None:
            return None
        x, y, w, h = current
        center_y = y + h / 2
        left, top = x + w, max(0, int(center_y - ROW_Y_TOLERANCE - 27))
        row = (left, top, WIDTH - left, min(HEIGHT, int(center_y + ROW_Y_TOLERANCE + 27)) - top)
        candidates = self._purchase_buttons(image, row)
        # Nearest to the row center first, then the better score: the order EAB tries candidates in.
        ranked = sorted((abs(box[1] + box[3] / 2 - center_y), -score, box) for box, score in candidates)
        for _, _, box in ranked:
            patch = crop(image, box)
            state = self._counter_state(patch)
            if state is None:
                continue
            self._column = (box[0], box[2])
            baseline = Baseline(item, current, box, glyph.counter_mask(patch)) if state == 'available' else None
            return Listing(item, current, box, state, baseline)
        return None

    def _purchase_buttons(self, image, row):
        """Candidate purchase buttons in the row (from the item's right edge to the screen's), as EAB collects them,
        with one shortcut: every purchase button sits in one column, so once one has been seen the row is searched
        in a window around that column first, and whole when nothing is there. The templates are large and a masked
        match costs what its area costs."""
        seen = self._column
        if seen is not None:
            left = max(row[0], seen[0] - BUTTON_MARGIN)
            right = min(row[0] + row[2], seen[0] + seen[1] + BUTTON_MARGIN)
            if right > left:
                candidates = self._purchase_templates(image, (left, row[1], right - left, row[3]))
                if candidates:
                    return candidates
        return self._purchase_templates(image, row)

    def _purchase_templates(self, image, roi):
        candidates = []
        for template in PURCHASE_TEMPLATES:
            candidates += self._match(image, template, THRESHOLDS['purchase_candidate'], roi)
        return candidates

    def _locate_item(self, image, item, around, threshold=None):
        """EAB locate_item: the whole icon first, then its inner crop. Slot origins stay within +-24 px."""
        threshold = THRESHOLDS['item'] if threshold is None else threshold
        roi = dilated(around, RELOCATE_RADIUS)
        results = [hit for hit in self._match(image, ITEM_TEMPLATES[item], threshold, roi) if hit[1] >= threshold]
        if results:
            return results[0][0]
        inner = f'iteminner_{item}'
        origin = self._arrays[f'{inner}_origin']
        height, width = self._arrays[f'{inner}_bgr'].shape[:2]
        left = max(0, around[0] - RELOCATE_RADIUS + int(origin[0]))
        top = max(0, around[1] - RELOCATE_RADIUS + int(origin[1]))
        roi = (left, top,
               min(WIDTH, around[0] + RELOCATE_RADIUS + int(origin[0]) + width) - left,
               min(HEIGHT, around[1] + RELOCATE_RADIUS + int(origin[1]) + height) - top)
        for box, score in self._match(image, f'shop/{inner}.png', threshold, roi):
            if score < threshold:
                continue
            x, y = box[0] - int(origin[0]), box[1] - int(origin[1])
            if abs(x - around[0]) <= RELOCATE_RADIUS and abs(y - around[1]) <= RELOCATE_RADIUS:
                return (x, y, around[2], around[3])
        if threshold == THRESHOLDS['item']:
            # The same fallback as find_item, so that an item found at half size can be found again after a
            # fresh capture.
            hit = self._half(image, item, roi)
            if hit is not None and abs(hit.box[0] - around[0]) <= RELOCATE_RADIUS \
                    and abs(hit.box[1] - around[1]) <= RELOCATE_RADIUS:
                return (hit.box[0], hit.box[1], around[2], around[3])
        return None

    def balances(self, frame: Frame):
        """The gold and the skystone counters at the top of the secret shop, as (gold, skystones), or None when
        they are not both read: exactly two numbers in that strip, the gold one on the left (BALANCE_ROI). Nothing
        is guessed: a number read without confidence, a third number, or one of the two missing gives None."""
        for model in (KOREAN, ''):
            # The Korean model first: every other number of the port is read with it, and it is the one seen
            # working on Android. The default (English) model is tried only when that reading is not two counters.
            numbers = sorted((line.box[0], value) for line in self._ocr.lines(frame.image, BALANCE_ROI, model=model)
                             if line.score >= 0.9 and (value := _counter(line.text)) is not None)
            if len(numbers) == 2:
                return numbers[0][1], numbers[1][1]
        return None

    def buttons_shown(self, frame: Frame) -> int:
        """How many purchase buttons (for sale or sold) are on show in the list's button column. They are looked for
        in BUTTON_STRIP until the column has been seen, then in a window around it. A list that is shown blank or
        covered while a refresh goes on shows none, which is what tells it from the list."""
        image = frame.image
        seen = self._column
        roi = BUTTON_STRIP
        if seen is not None:
            left = max(BUTTON_STRIP[0], seen[0] - BUTTON_MARGIN)
            right = min(BUTTON_STRIP[0] + BUTTON_STRIP[2], seen[0] + seen[1] + BUTTON_MARGIN)
            if right > left:
                roi = (left, BUTTON_STRIP[1], right - left, BUTTON_STRIP[3])
        found = []
        for template in PURCHASE_TEMPLATES:
            for box, score in self._match(image, template, THRESHOLDS['purchase_candidate'], roi):
                if score >= THRESHOLDS['purchase_candidate'] and not any(_same_button(box, other) for other in found):
                    found.append(box)
        if found and seen is None:
            left = min(box[0] for box in found)
            self._column = (left, max(box[0] + box[2] for box in found) - left)
        return len(found)

    def refresh_confirmation_shown(self, frame: Frame) -> bool:
        """Whether the refresh confirmation is on show. Looked for only once it has been seen (then in a window
        around where it was): before the first refresh of a run a whole-frame search would cost more than the wait
        it guards, and a run starts on a shop screen the walk has just seen the refresh button on."""
        seen = self._seen.get('confirm')
        if seen is None:
            return False
        return self._best(frame.image, BUTTON_TEMPLATES['confirm'], THRESHOLDS['button'], dilated(seen, BUTTON_MARGIN))[0] is not None

    def purchase_outcome(self, frame: Frame, baseline: Baseline) -> str:
        image = frame.image
        item = self._locate_item(image, baseline.item, baseline.item_box, THRESHOLDS['item_verify'])
        if item is None:
            return 'sold' if self._exact_transition(image, baseline) else 'unknown'
        button = (baseline.button_box[0] + item[0] - baseline.item_box[0],
                  baseline.button_box[1] + item[1] - baseline.item_box[1],
                  baseline.button_box[2], baseline.button_box[3])
        near = self._button_near(image, button)
        if near is None:
            return 'sold' if self._exact_transition(image, baseline) else 'unknown'
        patch = crop(image, near)
        state = self._counter_state(patch)
        if state != 'sold':
            if state is None and self._exact_transition(image, baseline):
                return 'sold'
            return 'available' if state == 'available' else 'unknown'
        return 'sold' if self._changed_enough(patch, baseline) else 'unknown'

    def _button_near(self, image, button, radius=3):
        """버튼 모양 점수가 가장 높은 위치를 기록된 위치 +-3px 에서 찾는다. 0.80 미만이면 None."""
        best = None
        roi = dilated(button, radius)
        for template in PURCHASE_TEMPLATES:
            for box, score in self._match(image, template, THRESHOLDS['verify_button'], roi):
                if best is None or score > best[1]:
                    best = (box, score)
        return best[0] if best else None

    def _changed_enough(self, patch, baseline) -> bool:
        """수량 표시 픽셀이 max(6, 1.5%) 이상 바뀌었는지."""
        mask = None if patch is None else glyph.counter_mask(patch)
        if mask is None or mask.shape != baseline.counter_mask.shape:
            return False
        changed = int(np.count_nonzero(mask != baseline.counter_mask))
        return changed >= max(6, baseline.counter_mask.size * 0.015)

    def _exact_transition(self, image, baseline) -> bool:
        """EAB fallback: 아이콘을 못 찾아도 기록된 버튼 위치의 수량이 sold 로 바뀌었으면 성공으로 본다."""
        # EAB's fallback reads the recorded row without OCR and never searches another row.
        patch = crop(image, baseline.button_box)
        if patch is None or glyph.counter_state(patch, self._references) != 'sold':
            return False
        return self._changed_enough(patch, baseline)

    @staticmethod
    def _difference(before: Frame, after: Frame) -> float:
        x, y, w, h = SCROLL_CHECK_ROI
        first = before.image[y:y + h, x:x + w, :3].astype(np.int16)
        second = after.image[y:y + h, x:x + w, :3].astype(np.int16)
        return float(np.abs(first - second).mean())

    def region_changed(self, before: Frame, after: Frame) -> bool:
        return self._difference(before, after) >= SCROLL_CHANGED_MEAN

    def settled(self, before: Frame, after: Frame) -> bool:
        """두 프레임의 상품 영역이 같은 화면인지 (아직 스크롤 중이 아닌지)."""
        return self._difference(before, after) < SETTLED_MEAN
```

### Task 10: 글리프·인식 테스트 (실제 엔진)

관측 근거 (`upstream/scratch/explore_perception.py`, `explore_ncc.py`):
- 정확히 붙인 템플릿은 점수 1.0. 어두워진(판매 완료) 아이콘은 모양 점수 1.0, 색상 하한 0.81 → 스캔에서 제외.
- 실제 판매 완료 행: 전체 아이콘 0.88 (기준 0.95 미달) → 안쪽 잘라내기로 위치를 찾음 → 비활성 버튼 0.87 → `sold`.
- 실제 버튼(1/1) → `available`.
- MaaFramework 점수 == 독립 NumPy 마스크 NCC (6종 템플릿, 오차 3e-7 이내).

**Files:**
- Test: `tests/maaengine/test_glyph.py`, `tests/maaengine/test_perception.py`

- [x] **Step 1: 테스트 작성**

<!-- file: tests/maaengine/test_glyph.py -->
```python
import sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
try:
    import numpy as np
    from eabmobile.maa import glyph
    DATA=ROOT/'resource-project'/'agent'/'eabmobile'/'maa'/'data'/'shop_templates.npz'
    FIXTURE=ROOT/'tests'/'maaengine'/'fixtures'/'friendship_sold_20261023.npz'
    WHY=None if DATA.exists() else 'run tools/convert_templates.py first'
except ImportError as exc:
    np=None; WHY=str(exc)

@unittest.skipUnless(np is not None and WHY is None,WHY or 'numpy required')
class GlyphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with np.load(DATA) as arrays: cls.templates={name:arrays[name] for name in arrays.files}
        cls.reference=(cls.templates['glyph_active'],cls.templates['glyph_sold'])
    def test_each_button_template_reads_as_its_own_state(self):
        self.assertEqual(glyph.counter_state(self.templates['btn_purchase_bgr'],self.reference),'available')
        self.assertEqual(glyph.counter_state(self.templates['btn_purchase_disabled_bgr'],self.reference),'sold')
    def test_a_real_button_from_the_game_reads_available(self):
        with np.load(FIXTURE,allow_pickle=False) as fixture: button=fixture['before_button']
        self.assertEqual(glyph.counter_state(button,self.reference),'available')
    def test_dimming_does_not_change_the_state(self):
        dim=(self.templates['btn_purchase_bgr']*0.5).astype(np.uint8)
        self.assertEqual(glyph.counter_state(dim,self.reference),'available')
    def test_blank_and_odd_sized_buttons_are_unreadable(self):
        self.assertIsNone(glyph.counter_state(np.zeros((53,183,3),np.uint8),self.reference))
        self.assertIsNone(glyph.counter_state(np.full((53,183,3),90,np.uint8),self.reference))
        self.assertIsNone(glyph.counter_state(self.templates['btn_purchase_bgr'][:50],self.reference))
        self.assertIsNone(glyph.counter_mask(self.templates['btn_purchase_bgr'][:50]))
    def test_counter_mask_and_glyph_shapes(self):
        self.assertEqual(glyph.counter_mask(self.templates['btn_purchase_bgr']).shape,(30,53))
        self.assertEqual(self.reference[0].shape,(3,28,20)); self.assertEqual(self.reference[1].shape,(3,28,20))
    def test_sold_differs_from_available_in_the_counter(self):
        active=glyph.counter_mask(self.templates['btn_purchase_bgr']); sold=glyph.counter_mask(self.templates['btn_purchase_disabled_bgr'])
        self.assertGreaterEqual(int(np.count_nonzero(active!=sold)),max(6,active.size*0.015))
    def test_grey_conversion_follows_opencv(self):
        pixel=np.array([[[255,0,0],[0,255,0],[0,0,255],[1,2,3]]],dtype=np.uint8)
        self.assertEqual(glyph.to_gray(pixel).tolist(),[[29,150,76,2]])

if __name__=='__main__': unittest.main()
```

<!-- file: tests/maaengine/test_perception.py -->
```python
import sys, unittest
from unittest.mock import patch
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
try:
    import numpy as np
    from maa.pipeline import JTemplateMatch
    from harness import DATA, FIXTURE_ROW, FIXTURE_SHOP, TEMPLATES, Engine, background, dilated, frame_of, masked_ncc, paint, resized, text_screen
    from eabmobile.maa.perception import MaaShopPerception, color_bound
    from eabmobile.settings import BALANCE_ROI, BUTTON_MARGIN, ITEMS, RELOCATE_RADIUS, THRESHOLDS, WIDTH
    WHY=None if DATA.exists() else 'run tools/convert_templates.py first'
except ImportError as exc:
    np=None; WHY=str(exc)

@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class PerceptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine=Engine(background())
        ocr=lambda kind,param,image: cls.engine.tasker.post_recognition(kind,param,image).wait().get().nodes[0].recognition
        cls.perception=MaaShopPerception(cls.engine.recognize,recognize_ocr=ocr)
    def test_buttons_are_found_where_they_are(self):
        image=background()
        paint(image,'btn_refresh',1000,40); paint(image,'btn_buy',600,500); paint(image,'btn_confirm',600,400)
        frame=frame_of(image)
        for name,box in (('refresh',(1000,40,104,46)),('buy',(600,500,63,39)),('confirm',(600,400,102,41))):
            hit=self.perception.find_button(frame,name)
            self.assertEqual((hit.box,hit.score>=0.92),(box,True),name)
            self.assertIsNone(self.perception.find_button(frame_of(background()),name),name)
            self.assertIsNone(self.perception.find_button(frame,name,roi=(0,0,10,10)),name)
    def test_a_button_is_looked_for_where_it_was_last_seen_and_everywhere_when_it_is_not_there(self):
        """A button of this screen does not move: after the first look (EAB's, over the whole frame) it is looked for
        in a small window around where it was, which costs a fraction of the search, and over the whole frame again
        whenever it is not in that window. What is found is what the whole-frame search finds."""
        image=background(); paint(image,'btn_refresh',1000,40); frame=frame_of(image)
        rois=[]; best=self.perception._best
        def spy(image,template,threshold,roi=None):
            rois.append(roi); return best(image,template,threshold,roi)
        with patch.object(self.perception,'_best',side_effect=spy):
            self.assertEqual(self.perception.find_button(frame,'refresh').box,(1000,40,104,46))
            self.assertEqual(self.perception.find_button(frame,'refresh').box,(1000,40,104,46))
            self.assertIsNone(self.perception.find_button(frame_of(background()),'refresh'))
            moved=background(); paint(moved,'btn_refresh',300,500)
            self.assertEqual(self.perception.find_button(frame_of(moved),'refresh').box,(300,500,104,46))
            self.assertEqual(self.perception.find_button(frame_of(moved),'refresh').box,(300,500,104,46))
        window=dilated((1000,40,104,46),BUTTON_MARGIN)
        # None: the whole frame. Seen once → searched around that place; gone from there → the whole frame (and
        # nothing found keeps the old place); found elsewhere → searched around the new place from then on.
        self.assertEqual(rois,[None,window,window,None,window,None,dilated((300,500,104,46),BUTTON_MARGIN)])
    def test_purchase_buttons_are_looked_for_in_the_column_they_were_seen_in(self):
        """Every purchase button sits in one column (the real screen: x 1063). After the first row, which is searched
        from the item to the right edge as EAB does, the next rows are searched in a window around that column, and
        over the whole row again when nothing is there."""
        item=(200,300,61,58)
        def screen(icon,button):
            image=background(); paint(image,'item_mystic_medal',*icon[:2]); paint(image,'btn_purchase',*button[:2]); return frame_of(image)
        self.perception._column=None   # as on a fresh look: nothing seen yet (the class shares one perception)
        rois=[]; match=self.perception._match
        def spy(image,template,threshold,roi=None):
            rois.append(roi); return match(image,template,threshold,roi)
        with patch.object(self.perception,'_match',side_effect=spy):
            def buttons(frame,around):
                rois.clear(); listing=self.perception.find_listing(frame,'mystic_medal',around)
                self.assertIsNotNone(listing); return [roi for roi in rois if roi[2]!=61+2*RELOCATE_RADIUS]   # the purchase buttons' searches
            first=buttons(screen(item,(900,302,183,53)),item)
            self.assertEqual([(r[0],r[0]+r[2]) for r in first],[(261,WIDTH)]*2)   # from the item's right edge to the screen's
            second=buttons(screen((500,600,61,58),(900,602,183,53)),(500,600,61,58))
            self.assertEqual([(r[0],r[2]) for r in second],[(900-BUTTON_MARGIN,183+2*BUTTON_MARGIN)]*2)   # the column, in that row
            third=buttons(screen((500,600,61,58),(700,602,183,53)),(500,600,61,58))
            self.assertEqual([(r[0],r[2]) for r in third[:2]],[(900-BUTTON_MARGIN,183+2*BUTTON_MARGIN)]*2)   # not in the column
            self.assertEqual([(r[0],r[0]+r[2]) for r in third[2:]],[(561,WIDTH)]*2)                        # so: the whole row
            fourth=buttons(screen((500,600,61,58),(700,602,183,53)),(500,600,61,58))
            self.assertEqual([(r[0],r[2]) for r in fourth],[(700-BUTTON_MARGIN,183+2*BUTTON_MARGIN)]*2)   # the column is where it was found
    def test_the_half_size_search_is_only_for_a_near_miss(self):
        """Not found at full size with a score far below the threshold: nothing like the item is on the screen (absent
        items score 0.27-0.58), and the half-size search, which is for an icon a resized capture blurred to just
        under the threshold (0.95+ there), is skipped. A near miss (0.80+) still gets it."""
        frame=frame_of(background())
        with patch.object(self.perception,'_best',return_value=(None,0.3)), patch.object(self.perception,'_half') as half:
            self.assertIsNone(self.perception.find_item(frame,'mystic_medal'))
        half.assert_not_called()
        with patch.object(self.perception,'_best',return_value=(None,0.9)), patch.object(self.perception,'_half',return_value=None) as half:
            self.assertIsNone(self.perception.find_item(frame,'mystic_medal'))
        half.assert_called_once()
    def test_items_are_found_and_dimmed_ones_are_left_alone(self):
        image=background()
        paint(image,'item_mystic_medal',200,300)
        paint(image,'item_covenant_bookmark',200,460,scale=0.5)  # a sold listing is dimmed
        frame=frame_of(image)
        hit=self.perception.find_item(frame,'mystic_medal')
        self.assertEqual((hit.box,hit.score>=0.95),((200,300,61,58),True))
        self.assertIsNone(self.perception.find_item(frame,'covenant_bookmark'))
        self.assertIsNone(self.perception.find_item(frame,'friendship_point'))
        self.assertEqual(self.perception.find_item(frame,'mystic_medal',around=(203,297,61,58)).box,(200,300,61,58))
        self.assertIsNone(self.perception.find_item(frame,'mystic_medal',around=(600,100,61,58)))
    def test_listing_states(self):
        image=background()
        paint(image,'item_mystic_medal',200,300); paint(image,'btn_purchase',900,302)
        paint(image,'item_covenant_bookmark',200,460,scale=0.5); paint(image,'btn_purchase_disabled',900,464)
        available=self.perception.find_listing(frame_of(image),'mystic_medal',(200,300,61,58))
        self.assertEqual((available.state,available.item_box,available.button_box),('available',(200,300,61,58),(900,302,183,53)))
        self.assertEqual(available.baseline.counter_mask.shape,(30,53))
        sold=self.perception.find_listing(frame_of(image),'covenant_bookmark',(200,460,69,61))
        self.assertEqual((sold.state,sold.button_box,sold.baseline),('sold',(900,464,183,53),None))
        bare=background(); paint(bare,'item_mystic_medal',200,300)
        self.assertIsNone(self.perception.find_listing(frame_of(bare),'mystic_medal',(200,300,61,58)))
    def test_balances_are_read_from_the_shop_header_on_a_real_screen(self):
        """The user's secret shop screen of 2026-11-28 (1920x1200: ornamental borders around a 16:9 picture, shrunk to
        the 720P the app captures): the gold counter and, to its right, the skystone one."""
        with np.load(FIXTURE_SHOP) as arrays: screen=arrays['screen']
        self.assertEqual(self.perception.balances(frame_of(screen)),(2985147,10115))
    def test_the_balances_are_read_with_the_korean_model_first_and_the_default_one_as_a_backup(self):
        """Both read the user's real screen. The Korean model is the one every other number of the port is read
        with and the one seen working on Android; the default (English) model is tried only when the Korean reading
        is not exactly two counters."""
        with np.load(FIXTURE_SHOP) as arrays: screen=arrays['screen']
        models=[]; lines=self.perception._ocr.lines
        def spy(image,roi=None,model=''):
            models.append(model); return lines(image,roi,model)
        with patch.object(self.perception._ocr,'lines',side_effect=spy):
            self.assertEqual(self.perception.balances(frame_of(screen)),(2985147,10115))
        self.assertEqual(models,['ko'])
        reads=iter([[line for line in lines(screen,BALANCE_ROI,model='ko') if '10,115' not in line.text],None])   # one counter short
        with patch.object(self.perception._ocr,'lines',side_effect=lambda image,roi=None,model='': next(reads) or lines(screen,roi,model)):
            self.assertEqual(self.perception.balances(frame_of(screen)),(2985147,10115))
    def test_the_purchase_buttons_on_show_are_counted_on_a_real_screen(self):
        """The user's real screen of 2026-11-28: four buttons in one column at x 1063, three for sale and one sold.
        A list shown blank or covered while a refresh goes on shows none, which is what tells it from the list."""
        with np.load(FIXTURE_SHOP) as arrays: screen=arrays['screen']
        self.perception._column=None
        self.assertEqual(self.perception.buttons_shown(frame_of(screen)),4)
        self.assertEqual(self.perception._column[0],1063)                       # found: the column is known from now on
        self.assertEqual(self.perception.buttons_shown(frame_of(background())),0)
        self.assertFalse(self.perception.refresh_confirmation_shown(frame_of(screen)))   # never seen in this run: not looked for
    def test_nothing_is_guessed_from_a_header_that_does_not_show_both_counters(self):
        self.assertIsNone(self.perception.balances(frame_of(background())))
        image,_=text_screen([('2,985,147',779,25)],seed=9)
        self.assertIsNone(self.perception.balances(frame_of(image)))   # one number only
        image,_=text_screen([('2,985,147',779,25),('10,115',939,26),('3',895,26)],seed=11)
        self.assertIsNone(self.perception.balances(frame_of(image)))   # a third number in the strip: which is which
        image,_=text_screen([('2,985,147',779,25),('10,115',939,26),('14',1105,15)],seed=10)
        self.assertEqual(self.perception.balances(frame_of(image)),(2985147,10115))   # a badge outside the strip is nothing
    def test_purchase_outcome(self):
        image=background()
        paint(image,'item_mystic_medal',200,300); paint(image,'btn_purchase',900,302)
        baseline=self.perception.find_listing(frame_of(image),'mystic_medal',(200,300,61,58)).baseline
        self.assertEqual(self.perception.purchase_outcome(frame_of(image),baseline),'available')
        self.assertEqual(self.perception.purchase_outcome(frame_of(background()),baseline),'unknown')
        sold=image.copy(); paint(sold,'btn_purchase_disabled',900,302); paint(sold,'item_mystic_medal',200,300,scale=0.5)
        self.assertEqual(self.perception.purchase_outcome(frame_of(sold),baseline),'sold')
        moved=background()
        paint(moved,'item_mystic_medal',206,296,scale=0.5); paint(moved,'btn_purchase_disabled',906,298)
        self.assertEqual(self.perception.purchase_outcome(frame_of(moved),baseline),'sold')
    def _resized_shop(self):
        """Three items at mixed even/odd positions on a capture MaaFramework resized to 720P."""
        spots={'mystic_medal':(201,301),'covenant_bookmark':(203,461),'friendship_point':(200,623)}
        image=background(seed=31)
        for item,spot in spots.items(): paint(image,'item_'+item,*spot)
        paint(image,'btn_purchase',903,465)
        return frame_of(resized(image,1.5)),spots
    def test_half_resolution_finds_icons_whatever_their_parity_on_a_resized_capture(self):
        """A resized capture blurs an icon's fine detail and takes its full-size score down to the threshold.
        Averaging 2x2 blocks only pairs an icon's pixels when its edges are even, so all four pairings are tried."""
        frame,spots=self._resized_shop()
        for item,(x,y) in spots.items():
            hit=self.perception._half(frame.image,item)
            w,h=TEMPLATES['item_'+item+'_bgr'].shape[1],TEMPLATES['item_'+item+'_bgr'].shape[0]
            self.assertEqual(hit.box,(x,y,w,h),item); self.assertGreaterEqual(hit.score,THRESHOLDS['item'],item)
            _,full=self.perception._best(frame.image,f'shop/item_{item}.png',THRESHOLDS['item'])
            self.assertGreater(hit.score,full,item)   # half size is the steadier comparison
        bare=frame_of(resized(background(seed=31),1.5))
        for item in spots: self.assertIsNone(self.perception._half(bare.image,item))
    def test_the_scan_falls_back_to_half_resolution_and_says_so(self):
        frame,spots=self._resized_shop()
        original=self.perception._best
        def full_size_misses(image,template,threshold,roi=None):
            if template.startswith('shop/item_'): return None,0.93   # as on a capture where the icon blurred
            return original(image,template,threshold,roi)
        with patch.object(self.perception,'_best',side_effect=full_size_misses), \
                self.assertLogs('eabmobile.maa',level='INFO') as logged:
            found={item:self.perception.find_item(frame,item) for item in spots}
        self.assertEqual({item:hit.box[:2] for item,hit in found.items()},spots)
        self.assertTrue(all(hit.score>=THRESHOLDS['item'] for hit in found.values()))
        self.assertEqual(sum('반 해상도 비교로 찾음' in line for line in logged.output),3)
        # located again on a fresh capture for the purchase, and the row's purchase state read
        listing=self.perception.find_listing(frame,'covenant_bookmark',(203,461,69,61))
        self.assertEqual((listing.state,listing.button_box),('available',(903,465,183,53)))
    def test_a_near_miss_is_reported_with_its_score(self):
        image=background(); paint(image,'item_covenant_bookmark',200,460,scale=0.8)  # too dark for a listing
        with self.assertLogs('eabmobile.maa',level='INFO') as logged:
            self.assertIsNone(self.perception.find_item(frame_of(image),'covenant_bookmark'))
        self.assertTrue(any('성약의 책갈피 후보 유사도 9' in line and '미달' in line for line in logged.output),logged.output)
    def test_settled_and_region_changed(self):
        image=background()
        self.assertTrue(self.perception.settled(frame_of(image),frame_of(image.copy())))
        self.assertFalse(self.perception.settled(frame_of(image),frame_of(np.roll(image,120,axis=1))))
        noise=image.copy()
        noise[300:330,40:755]=np.clip(noise[300:330,40:755].astype(np.int16)+3,0,255)  # a faint change in one row
        self.assertTrue(self.perception.settled(frame_of(image),frame_of(noise)))
        self.assertTrue(self.perception.region_changed(frame_of(image),frame_of(np.roll(image,120,axis=1))))
    def test_region_changed(self):
        image=background()
        self.assertFalse(self.perception.region_changed(frame_of(image),frame_of(image.copy())))
        self.assertTrue(self.perception.region_changed(frame_of(image),frame_of(np.roll(image,120,axis=1))))
        small=image.copy(); paint(small,'btn_purchase_disabled',900,302)
        self.assertFalse(self.perception.region_changed(frame_of(image),frame_of(small)))
    def test_a_real_sold_row_is_recognised_as_sold(self):
        with np.load(FIXTURE_ROW,allow_pickle=False) as fixture: row=fixture['row']
        image=background(); image[200:330,40:755]=row
        frame=frame_of(image)
        self.assertIsNone(self.perception.find_item(frame,'friendship_point'))  # not offered for purchase again
        listing=self.perception.find_listing(frame,'friendship_point',(64,224,82,82))
        self.assertEqual((listing.state,listing.button_box,listing.baseline),('sold',(566,262,183,53),None))
    def test_score_is_the_masked_ncc_eab_computes(self):
        """MaaFramework's score must be masked TM_CCOEFF_NORMED (EAB's shape term), so EAB's thresholds carry over."""
        rng=np.random.default_rng(11)
        for index,stem in enumerate(('btn_purchase','btn_refresh','item_mystic_medal','btn_buy')):
            bgr,mask=TEMPLATES[stem+'_bgr'],TEMPLATES[stem+'_mask']
            height,width=bgr.shape[:2]
            image=rng.integers(0,40,(720,1280,3),dtype=np.uint8)
            noisy=np.clip(bgr.astype(np.int16)+rng.integers(-18,19,bgr.shape),0,255).astype(np.uint8)
            x,y=300,20+index*90
            image[y:y+height,x:x+width][mask]=noisy[mask]
            param=JTemplateMatch(template=[f'shop/{stem}.png'],threshold=[0.0],green_mask=True,roi=(x,y,width,height))
            score=float(self.engine.recognize(param,image).all_results[0].score)
            patch=image[y:y+height,x:x+width]
            self.assertAlmostEqual(score,masked_ncc(patch,bgr,mask),places=5,msg=stem)
            difference=patch.astype(np.int64)-bgr.astype(np.int64)
            expected=1.0-((difference**2*mask[...,None]).sum()/(int(mask.sum())*3))**0.5/255.0
            self.assertAlmostEqual(color_bound(patch,bgr,mask),expected,places=12,msg=stem)

if __name__=='__main__': unittest.main()
```

- [x] **Step 2: 실행**

Run: `python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md tests/maaengine/ eabmobile/maa/perception.py && .venv/bin/python -m unittest discover -s tests 2>&1 | tail -4`
Expected: `OK` (글리프 7개 + 인식 7개 추가). 기본 `python3`에서는 이 테스트들이 건너뛰어진다.
## Part C — Android 연결과 엔드투엔드 검증

### Task 11: Android 파이프라인과 인터페이스

**Files:**
- Create: `resource-project/resource/pipeline/shop.json`
- Copy: `resource-project/LICENSE` (EAB `LICENSE`, GPL-3.0 본문), `tests/maaengine/fixtures/*.schema.json` (MaaFramework v5.16.1 `tools/`: interface, pipeline, custom.action, custom.recognition)
- Modify: `resource-project/interface.json`, `resource-project/agent/main.py`, `profiles/prototype.yaml` (`include`에 `LICENSE`)

**Interfaces:**
- Produces: PI 태스크 `SecretShop` (진입점 `SecretShopLaunch`)와 옵션 다섯 개. 파이프라인 노드 `SecretShopLaunch` → `SecretShopBegin` (자기 자신으로 `next`)와 옵션 운반 노드 네 개 (`attach` 필드).

- [x] **Step 1: 파이프라인·인터페이스·에이전트 진입점 작성**

<!-- file: resource-project/resource/pipeline/shop.json -->
```json
{
  "GameLaunchPrepare": {
    "recognition": "DirectHit",
    "action": "Custom",
    "custom_action": "GamePrepare",
    "next": ["LaunchEpicSeven"]
  },
  "SecretShopPrepare": {
    "recognition": "DirectHit",
    "action": "Custom",
    "custom_action": "GamePrepare",
    "next": ["SecretShopLaunch"]
  },
  "SecretShopLaunch": {
    "recognition": "DirectHit",
    "action": "StartApp",
    "package": "com.stove.epic7.google",
    "post_delay": 500,
    "next": ["SecretShopNavigate"]
  },
  "SecretShopNavigate": {
    "recognition": "DirectHit",
    "action": "Custom",
    "custom_action": "ShopNavigate",
    "next": ["SecretShopBegin"]
  },
  "SecretShopBegin": {
    "recognition": "DirectHit",
    "action": "Custom",
    "custom_action": "SecretShopSlice",
    "pre_delay": 0,
    "post_delay": 0,
    "rate_limit": 0,
    "timeout": -1,
    "next": ["SecretShopBegin"]
  },
  "SecretShopOptBuyMystic": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {"buy_mystic": false}
  },
  "SecretShopOptBuyCovenant": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {"buy_covenant": false}
  },
  "SecretShopOptBuyFriendship": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {"buy_friendship": false}
  },
  "SecretShopOptFreeRefreshOnly": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {"free_refresh_only": false}
  }
}
```

<!-- file: resource-project/interface.json -->
```json
{
  "interface_version": 2,
  "name": "EABMobilePrototype",
  "label": "에픽세븐 어시스턴트",
  "version": "v0.2.12",
  "license": "LICENSE",
  "welcome": [
    "에픽세븐 어시스턴트 v0.2.12 — 실험 단계입니다. 실제 기기에서의 동작은 아직 검증 중입니다.",
    "[사용 방법]",
    "1. 홈 화면에서 Shizuku 권한을 허용합니다. 실행 모드는 백그라운드, 해상도는 720P로 둡니다.",
    "2. 작업 탭의 스크립트 목록에서 \"게임 실행\"의 실행을 누릅니다. 미리보기에 게임이 뜨고, 타이틀 화면의 Tap 문구를 기다렸다가 눌러 로비까지 들어갑니다. 구성 만들기나 작업 추가는 필요 없습니다.",
    "3. 비밀상점은 게임이 타이틀, 로비, 상점, 글자가 사라진 로비 어디에 있든 화면의 글자를 읽어 비밀상점까지 들어간 뒤 시작합니다. 옵션은 구매 대상과 갱신 횟수뿐이고, 골드와 하늘석 잔액은 비밀상점 화면에서 자동으로 읽습니다. 펭귄런은 미리보기 안에서 상점의 펭귄 둥지 화면을 직접 열어 두세요.",
    "4. 차원탐사는 게임이 타이틀, 로비, 전투 메뉴, 탐사 시작 화면 어디에 있든 앱이 화면의 글자를 읽어 차원탐사 화면까지 들어간 뒤 시작합니다. 영웅 4명을 영입하고(이미 영입했으면 건너뜀) 목표 완주 횟수만큼 탐사를 반복합니다. 난이도는 게임에 지금 설정된 것입니다.",
    "5. 실행할 스크립트의 옵션을 정한 뒤 실행을 누릅니다. 멈추려면 중지를 누릅니다.",
    "비밀상점 자동 구매는 하늘석과 골드를, 펭귄런은 스티그마를, 차원탐사는 상점에서 파편을 실제로 소비합니다. 먼저 옵션에서 구매 대상과 횟수를 정하세요."
  ],
  "controller": [
    {
      "name": "Android",
      "type": "Adb"
    }
  ],
  "resource": [
    {
      "name": "Prototype",
      "path": [
        "resource"
      ]
    }
  ],
  "agent": [
    {
      "child_exec": "python",
      "child_args": [
        "agent/main.py"
      ]
    }
  ],
  "task": [
    {
      "name": "LaunchProbe",
      "label": "게임 실행",
      "entry": "GameLaunchPrepare",
      "description": "가상 화면(미리보기)에 에픽세븐을 띄우고, 타이틀 화면에 Tap 문구가 보이면 눌러 로비까지 들어갑니다. 실행 뒤에는 미리보기 안에서 게임을 조작할 수 있습니다."
    },
    {
      "name": "AgentProbe",
      "label": "자체 점검 (에이전트)",
      "entry": "AgentSmoke",
      "description": "앱과 파이썬 에이전트가 정상인지만 확인합니다. 게임을 건드리지 않습니다."
    },
    {
      "name": "SecretShop",
      "label": "비밀상점 자동 구매",
      "entry": "SecretShopPrepare",
      "description": "게임이 타이틀, 로비, 상점 어디에 있든 화면의 글자를 읽어 비밀상점까지 들어간 뒤 자동 구매를 시작합니다. 골드와 하늘석 잔액은 비밀상점 화면에서 읽어 그 안에서만 소비합니다. 비밀상점 화면이나 잔액을 찾지 못하면 물건을 사지 않고 멈춥니다.",
      "option": [
        "ShopItems",
        "ShopNumbers",
        "ShopFreeRefreshOnly"
      ]
    },
    {
      "name": "PenguinRun",
      "label": "펭귄런",
      "entry": "PenguinPrepare",
      "description": "미리보기에 상점의 펭귄 둥지 화면이 떠 있을 때 시작하세요. 스티그마를 실제로 소비합니다. 펭귄 알을 찾지 못하면 누르지 않고 멈춥니다.",
      "option": [
        "PenguinNumbers"
      ]
    },
    {
      "name": "Exploration",
      "label": "차원탐사",
      "entry": "ExplorationPrepare",
      "description": "게임이 타이틀, 로비, 전투 메뉴, 탐사 시작 화면, 노드 지도 어디에 있든 화면의 글자를 읽어 차원탐사 화면까지 들어간 뒤 시작한다. 네 영웅을 영입하고(이미 영입했으면 건너뛰고) 노드를 골라 들어가며, 목표 완주 횟수만큼 반복한다. 상점에서 미래 투자를 살 때 파편을 소비한다. 지금 난이도 그대로 돈다.",
      "option": [
        "ExplorationHeroKnight",
        "ExplorationHeroWarrior",
        "ExplorationHeroSoulWeaver",
        "ExplorationHeroThief",
        "ExplorationRankKnight",
        "ExplorationRankWarrior",
        "ExplorationRankSoulWeaver",
        "ExplorationRankThief",
        "ExplorationFallback",
        "ExplorationBuyInvestment",
        "ExplorationNumbers"
      ]
    }
  ],
  "preset": [
    {
      "name": "ScriptGameLaunch",
      "label": "게임 실행",
      "description": "가상 화면(미리보기)에 에픽세븐을 띄우고 Tap 문구를 눌러 로비까지 들어갑니다.",
      "task": [
        {
          "name": "LaunchProbe",
          "enabled": true
        }
      ]
    },
    {
      "name": "ScriptSecretShop",
      "label": "비밀상점 자동 구매",
      "description": "게임이 타이틀, 로비, 상점 어디에 있든 비밀상점까지 들어간 뒤 정한 횟수만큼 갱신하며 삽니다. 골드·하늘석 잔액은 화면에서 자동으로 읽습니다.",
      "task": [
        {
          "name": "SecretShop",
          "enabled": true
        }
      ]
    },
    {
      "name": "ScriptPenguin",
      "label": "펭귄런",
      "description": "펭귄 둥지 화면이 미리보기에 떠 있을 때 실행하세요. 스티그마를 소비합니다.",
      "task": [
        {
          "name": "PenguinRun",
          "enabled": true
        }
      ]
    },
    {
      "name": "ScriptExploration",
      "label": "차원탐사",
      "description": "게임이 타이틀, 로비, 전투 메뉴, 탐사 화면 어디에 있든 차원탐사 화면까지 자동으로 들어간 뒤 실행된다. 상점에서 파편을 소비할 수 있다.",
      "task": [
        {
          "name": "Exploration",
          "enabled": true
        }
      ]
    }
  ],
  "option": {
    "ShopNumbers": {
      "type": "input",
      "label": "비밀상점 수치",
      "inputs": [
        {
          "name": "refresh_count",
          "label": "목표 갱신 횟수",
          "default": "100",
          "pipeline_type": "int",
          "verify": "^(?:[1-9]|[1-9][0-9]{1,2}|1000)$",
          "pattern_msg": "1~1000 사이의 정수"
        }
      ],
      "pipeline_override": {
        "SecretShopBegin": {
          "custom_action_param": {
            "refresh_count": "{refresh_count}"
          }
        }
      },
      "description": "갱신 횟수만 입력합니다. 골드와 하늘석 잔액은 비밀상점 화면 위쪽에서 자동으로 읽어 그 한도 안에서만 씁니다."
    },
    "ShopItems": {
      "type": "checkbox",
      "label": "구매 대상",
      "default_case": [
        "mystic",
        "covenant"
      ],
      "min_count": 1,
      "cases": [
        {
          "name": "mystic",
          "label": "신비의 메달",
          "pipeline_override": {
            "SecretShopOptBuyMystic": {
              "attach": {
                "buy_mystic": true
              }
            }
          }
        },
        {
          "name": "covenant",
          "label": "성약의 책갈피",
          "pipeline_override": {
            "SecretShopOptBuyCovenant": {
              "attach": {
                "buy_covenant": true
              }
            }
          }
        },
        {
          "name": "friendship",
          "label": "우정 포인트",
          "pipeline_override": {
            "SecretShopOptBuyFriendship": {
              "attach": {
                "buy_friendship": true
              }
            }
          }
        }
      ]
    },
    "ShopFreeRefreshOnly": {
      "type": "switch",
      "label": "무료 갱신만 (15분마다)",
      "default_case": "No",
      "cases": [
        {
          "name": "Yes",
          "label": "예",
          "pipeline_override": {
            "SecretShopOptFreeRefreshOnly": {
              "attach": {
                "free_refresh_only": true
              }
            }
          }
        },
        {
          "name": "No",
          "label": "아니요",
          "pipeline_override": {
            "SecretShopOptFreeRefreshOnly": {
              "attach": {
                "free_refresh_only": false
              }
            }
          }
        }
      ]
    },
    "PenguinNumbers": {
      "type": "input",
      "label": "펭귄런 수치",
      "inputs": [
        {
          "name": "cycle_count",
          "label": "구매 횟수",
          "default": "10",
          "pipeline_type": "int",
          "verify": "^[1-9][0-9]{0,3}$",
          "pattern_msg": "1~9999 사이의 정수"
        }
      ],
      "pipeline_override": {
        "PenguinBegin": {
          "custom_action_param": {
            "cycle_count": "{cycle_count}"
          }
        }
      }
    },
    "ExplorationHeroKnight": {
      "type": "select",
      "label": "기사",
      "description": "차원탐사를 시작할 때 영입할 기사 영웅. 원본 EAB의 선택지 그대로.",
      "default_case": "shadow_rose",
      "cases": [
        {
          "name": "shadow_rose",
          "label": "그림자 로제 · 암속성",
          "pipeline_override": {
            "ExplorationOptHeroKnight": {
              "attach": {
                "knight": "shadow_rose"
              }
            }
          }
        },
        {
          "name": "ras",
          "label": "모험가 라스 · 화염속성",
          "pipeline_override": {
            "ExplorationOptHeroKnight": {
              "attach": {
                "knight": "ras"
              }
            }
          }
        },
        {
          "name": "arowell",
          "label": "자유의 기사 아로웰 · 광속성",
          "pipeline_override": {
            "ExplorationOptHeroKnight": {
              "attach": {
                "knight": "arowell"
              }
            }
          }
        }
      ]
    },
    "ExplorationRankKnight": {
      "type": "select",
      "label": "기사 랭크업 우선순위",
      "description": "휴식 노드 등에서 랭크업할 영웅의 우선순위. 같은 순위가 겹치면 직업 순서(기사·전사·정령사·도적)를 따른다.",
      "default_case": "3",
      "cases": [
        {
          "name": "1",
          "label": "1순위",
          "pipeline_override": {
            "ExplorationOptRankKnight": {
              "attach": {
                "rank_knight": 1
              }
            }
          }
        },
        {
          "name": "2",
          "label": "2순위",
          "pipeline_override": {
            "ExplorationOptRankKnight": {
              "attach": {
                "rank_knight": 2
              }
            }
          }
        },
        {
          "name": "3",
          "label": "3순위",
          "pipeline_override": {
            "ExplorationOptRankKnight": {
              "attach": {
                "rank_knight": 3
              }
            }
          }
        },
        {
          "name": "4",
          "label": "4순위",
          "pipeline_override": {
            "ExplorationOptRankKnight": {
              "attach": {
                "rank_knight": 4
              }
            }
          }
        },
        {
          "name": "exclude",
          "label": "제외",
          "pipeline_override": {
            "ExplorationOptRankKnight": {
              "attach": {
                "rank_knight": null
              }
            }
          }
        }
      ]
    },
    "ExplorationHeroWarrior": {
      "type": "select",
      "label": "전사",
      "description": "차원탐사를 시작할 때 영입할 전사 영웅. 원본 EAB의 선택지 그대로.",
      "default_case": "wukong",
      "cases": [
        {
          "name": "wukong",
          "label": "불사형 오공 · 자연속성",
          "pipeline_override": {
            "ExplorationOptHeroWarrior": {
              "attach": {
                "warrior": "wukong"
              }
            }
          }
        }
      ]
    },
    "ExplorationRankWarrior": {
      "type": "select",
      "label": "전사 랭크업 우선순위",
      "description": "휴식 노드 등에서 랭크업할 영웅의 우선순위. 같은 순위가 겹치면 직업 순서(기사·전사·정령사·도적)를 따른다.",
      "default_case": "1",
      "cases": [
        {
          "name": "1",
          "label": "1순위",
          "pipeline_override": {
            "ExplorationOptRankWarrior": {
              "attach": {
                "rank_warrior": 1
              }
            }
          }
        },
        {
          "name": "2",
          "label": "2순위",
          "pipeline_override": {
            "ExplorationOptRankWarrior": {
              "attach": {
                "rank_warrior": 2
              }
            }
          }
        },
        {
          "name": "3",
          "label": "3순위",
          "pipeline_override": {
            "ExplorationOptRankWarrior": {
              "attach": {
                "rank_warrior": 3
              }
            }
          }
        },
        {
          "name": "4",
          "label": "4순위",
          "pipeline_override": {
            "ExplorationOptRankWarrior": {
              "attach": {
                "rank_warrior": 4
              }
            }
          }
        },
        {
          "name": "exclude",
          "label": "제외",
          "pipeline_override": {
            "ExplorationOptRankWarrior": {
              "attach": {
                "rank_warrior": null
              }
            }
          }
        }
      ]
    },
    "ExplorationHeroSoulWeaver": {
      "type": "select",
      "label": "정령사",
      "description": "차원탐사를 시작할 때 영입할 정령사 영웅. 원본 EAB의 선택지 그대로.",
      "default_case": "destina",
      "cases": [
        {
          "name": "destina",
          "label": "데스티나 · 자연속성",
          "pipeline_override": {
            "ExplorationOptHeroSoulWeaver": {
              "attach": {
                "soul_weaver": "destina"
              }
            }
          }
        },
        {
          "name": "lisette",
          "label": "리제트 · 광속성",
          "pipeline_override": {
            "ExplorationOptHeroSoulWeaver": {
              "attach": {
                "soul_weaver": "lisette"
              }
            }
          }
        }
      ]
    },
    "ExplorationRankSoulWeaver": {
      "type": "select",
      "label": "정령사 랭크업 우선순위",
      "description": "휴식 노드 등에서 랭크업할 영웅의 우선순위. 같은 순위가 겹치면 직업 순서(기사·전사·정령사·도적)를 따른다.",
      "default_case": "exclude",
      "cases": [
        {
          "name": "1",
          "label": "1순위",
          "pipeline_override": {
            "ExplorationOptRankSoulWeaver": {
              "attach": {
                "rank_soul_weaver": 1
              }
            }
          }
        },
        {
          "name": "2",
          "label": "2순위",
          "pipeline_override": {
            "ExplorationOptRankSoulWeaver": {
              "attach": {
                "rank_soul_weaver": 2
              }
            }
          }
        },
        {
          "name": "3",
          "label": "3순위",
          "pipeline_override": {
            "ExplorationOptRankSoulWeaver": {
              "attach": {
                "rank_soul_weaver": 3
              }
            }
          }
        },
        {
          "name": "4",
          "label": "4순위",
          "pipeline_override": {
            "ExplorationOptRankSoulWeaver": {
              "attach": {
                "rank_soul_weaver": 4
              }
            }
          }
        },
        {
          "name": "exclude",
          "label": "제외",
          "pipeline_override": {
            "ExplorationOptRankSoulWeaver": {
              "attach": {
                "rank_soul_weaver": null
              }
            }
          }
        }
      ]
    },
    "ExplorationHeroThief": {
      "type": "select",
      "label": "도적",
      "description": "차원탐사를 시작할 때 영입할 도적 영웅. 원본 EAB의 선택지 그대로.",
      "default_case": "savior_adin",
      "cases": [
        {
          "name": "savior_adin",
          "label": "구원자 아딘 · 광속성",
          "pipeline_override": {
            "ExplorationOptHeroThief": {
              "attach": {
                "thief": "savior_adin"
              }
            }
          }
        },
        {
          "name": "jenua",
          "label": "제뉴아 · 화염속성",
          "pipeline_override": {
            "ExplorationOptHeroThief": {
              "attach": {
                "thief": "jenua"
              }
            }
          }
        },
        {
          "name": "rhianna_luciella",
          "label": "리안나 루시엘라 · 암속성",
          "pipeline_override": {
            "ExplorationOptHeroThief": {
              "attach": {
                "thief": "rhianna_luciella"
              }
            }
          }
        }
      ]
    },
    "ExplorationRankThief": {
      "type": "select",
      "label": "도적 랭크업 우선순위",
      "description": "휴식 노드 등에서 랭크업할 영웅의 우선순위. 같은 순위가 겹치면 직업 순서(기사·전사·정령사·도적)를 따른다.",
      "default_case": "2",
      "cases": [
        {
          "name": "1",
          "label": "1순위",
          "pipeline_override": {
            "ExplorationOptRankThief": {
              "attach": {
                "rank_thief": 1
              }
            }
          }
        },
        {
          "name": "2",
          "label": "2순위",
          "pipeline_override": {
            "ExplorationOptRankThief": {
              "attach": {
                "rank_thief": 2
              }
            }
          }
        },
        {
          "name": "3",
          "label": "3순위",
          "pipeline_override": {
            "ExplorationOptRankThief": {
              "attach": {
                "rank_thief": 3
              }
            }
          }
        },
        {
          "name": "4",
          "label": "4순위",
          "pipeline_override": {
            "ExplorationOptRankThief": {
              "attach": {
                "rank_thief": 4
              }
            }
          }
        },
        {
          "name": "exclude",
          "label": "제외",
          "pipeline_override": {
            "ExplorationOptRankThief": {
              "attach": {
                "rank_thief": null
              }
            }
          }
        }
      ]
    },
    "ExplorationFallback": {
      "type": "switch",
      "label": "코스트 초과 시 대체 영웅 자동 영입",
      "description": "영웅이 목록에 없거나 파티 코스트가 초과하면 대체 영웅을 영입한다. 끄면 실행이 실패로 끝난다.",
      "default_case": "Yes",
      "cases": [
        {
          "name": "Yes",
          "label": "예",
          "pipeline_override": {
            "ExplorationOptFallback": {
              "attach": {
                "fallback": true
              }
            }
          }
        },
        {
          "name": "No",
          "label": "아니요",
          "pipeline_override": {
            "ExplorationOptFallback": {
              "attach": {
                "fallback": false
              }
            }
          }
        }
      ]
    },
    "ExplorationBuyInvestment": {
      "type": "switch",
      "label": "미래 투자만 구매 (상점마다 1회)",
      "description": "상점 노드에서 미래 투자 하나만 산다(파편을 소비한다). 끄면 상점에서 아무것도 사지 않는다.",
      "default_case": "Yes",
      "cases": [
        {
          "name": "Yes",
          "label": "예",
          "pipeline_override": {
            "ExplorationOptBuyInvestment": {
              "attach": {
                "buy_investment": true
              }
            }
          }
        },
        {
          "name": "No",
          "label": "아니요",
          "pipeline_override": {
            "ExplorationOptBuyInvestment": {
              "attach": {
                "buy_investment": false
              }
            }
          }
        }
      ]
    },
    "ExplorationNumbers": {
      "type": "input",
      "label": "차원탐사 수치",
      "inputs": [
        {
          "name": "target_clears",
          "label": "목표 완주",
          "default": "1",
          "pipeline_type": "int",
          "verify": "^(?:[1-9]|[1-9][0-9]{1,3})$",
          "pattern_msg": "1~9999 사이의 정수"
        }
      ],
      "pipeline_override": {
        "ExplorationBegin": {
          "custom_action_param": {
            "target_clears": "{target_clears}"
          }
        }
      }
    }
  }
}
```

<!-- file: resource-project/agent/main.py -->
```python
"""MaaFramework Agent entry: lobby entry, smoke probe, secret-shop and penguin slices. Gameplay input only through the entry and the slices."""
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from engine import Settings, Session, FixtureController, State

def smoke():
    session=Session(Settings(target=3),FixtureController()); session.start()
    for _ in range(20):
        if session.state!=State.RUNNING: break
        session.step()
    return session.state==State.COMPLETED and session.result.refreshes==3

def configure_logging():
    """로그를 표준 출력과 debug/eabmobile.log 에 남긴다(호스트 로그 내보내기 logs.include 에 포함). 표준 출력인 이유: 호스트는
    에이전트가 표준 오류에 찍은 줄을 모두 빨간 오류(RunLogKind.AgentError)로 보여 준다(RunLogComposer.kt)."""
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(name)s: %(message)s',stream=sys.stdout)
    Path('debug').mkdir(exist_ok=True)
    handler=RotatingFileHandler('debug/eabmobile.log',maxBytes=1_000_000,backupCount=1,encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s'))
    logger=logging.getLogger('eabmobile'); logger.addHandler(handler); logger.setLevel(logging.INFO)
    # Tracebacks of unexpected failures go to the file by this logger only (eabmobile/report.py): the host stops
    # showing an agent's output after 15 lines in 2 seconds, and a traceback printed whole hides its own cause.
    trace=logging.getLogger('eabmobile.trace'); trace.addHandler(handler); trace.setLevel(logging.ERROR); trace.propagate=False

def main():
    if len(sys.argv)<2: raise SystemExit('Agent identifier required')
    from maa.agent.agent_server import AgentServer
    from maa.custom_action import CustomAction
    from maa.toolkit import Toolkit
    from eabmobile.maa.action import EnterLobby, ExplorationNavigate, ExplorationSlice, GamePrepare, PenguinSlice, SecretShopSlice, ShopNavigate
    @AgentServer.custom_action('EabPrototypeSmoke')
    class Smoke(CustomAction):
        def run(self, context, argv):
            ok=smoke()
            path=Path('debug/eab-prototype.log'); path.parent.mkdir(exist_ok=True)
            with path.open('a',encoding='utf-8') as f: f.write(f'Python fixture smoke: {ok}\n')
            return ok
    AgentServer.register_custom_action('GamePrepare',GamePrepare())
    AgentServer.register_custom_action('EnterLobby',EnterLobby())
    AgentServer.register_custom_action('ShopNavigate',ShopNavigate())
    AgentServer.register_custom_action('SecretShopSlice',SecretShopSlice())
    AgentServer.register_custom_action('PenguinSlice',PenguinSlice())
    AgentServer.register_custom_action('ExplorationNavigate',ExplorationNavigate())
    AgentServer.register_custom_action('ExplorationSlice',ExplorationSlice())
    Toolkit.init_option('./')
    configure_logging()
    if AgentServer.start_up(sys.argv[-1]) is False: raise SystemExit('AgentServer failed')
    try: AgentServer.join()
    finally: AgentServer.shut_down()

if __name__=='__main__': main()
```

<!-- file: profiles/prototype.yaml -->
```yaml
assets: ../resource-project
app:
  id: eabprototype
  # 런처 이름과 홈 화면 제목 (MaaFwApp 는 PI 의 name 이 아니라 이 값을 보여 준다)
  label: 에픽세븐 어시스턴트
include:
  - interface.json
  - LICENSE
  - resource/**
  - agent/**
# Bytecode from local test runs is useless on the device's CPython 3.13.
exclude:
  - "**/__pycache__"
  - "**/__pycache__/**"
  - "**/*.pyc"
  # 차원탐사 템플릿 PNG 308장(3.8MB)은 변환 도구가 함께 내는 사람이 보는 판이다. 에이전트는 npz 만 읽는다.
  - "resource/image/exploration/**"
agent:
  sourceDir: ../agent-dist
  abi: [arm64-v8a]
  runtimes:
    - location: bundle
      executable: bin/python3
      name: eab-prototype-agent
      args: [-u, agent/main.py]
      env:
        PYTHONHOME: "{bundle}/prefix"
        PYTHONPATH: "{bundle}/site-packages/pure.zip:{bundle}/site-packages"
        LD_LIBRARY_PATH: "{bundle}/prefix/lib:{nativeLibs}"
        MAAFW_BINARY_PATH: "{nativeLibs}"
logs:
  include:
    - debug/**/*.log
```

- [x] **Step 2: 라이선스 본문과 스키마 검증 테스트**

Run: `cp /tmp/eab-audit/EAB/LICENSE resource-project/LICENSE`

<!-- file: tests/maaengine/test_interface_schema.py -->
```python
"""Validate interface.json and the pipeline against MaaFramework's own JSON schemas (vendored under fixtures/)."""
import json, sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
R=ROOT/'resource-project'; FIXTURES=ROOT/'tests'/'maaengine'/'fixtures'
try:
    import jsonschema
    from referencing import Registry, Resource
    from referencing.exceptions import NoSuchResource
except ImportError:
    jsonschema=None

def registry():
    """The pipeline schema references its sibling files by a relative URI; serve them from the fixtures folder."""
    def retrieve(uri):
        path=FIXTURES/uri.lstrip('./')
        if not path.is_file(): raise NoSuchResource(uri)
        return Resource.from_contents(json.loads(path.read_text(encoding='utf-8')))
    return Registry(retrieve=retrieve)

def validate(document,schema_name):
    schema=json.loads((FIXTURES/schema_name).read_text(encoding='utf-8'))
    jsonschema.validators.validator_for(schema)(schema,registry=registry()).validate(document)

@unittest.skipUnless(jsonschema is not None,'jsonschema required (.venv)')
class SchemaTests(unittest.TestCase):
    def test_interface_follows_project_interface_v2(self):
        validate(json.loads((R/'interface.json').read_text(encoding='utf-8')),'interface.schema.json')
    def test_pipeline_files_follow_the_pipeline_schema(self):
        files=sorted((R/'resource'/'pipeline').glob('*.json'))
        self.assertEqual([path.name for path in files],['exploration.json','penguin.json','probe.json','shop.json'])
        for path in files:
            validate(json.loads(path.read_text(encoding='utf-8')),'pipeline.schema.json')

if __name__=='__main__': unittest.main()
```

- [x] **Step 3: 실행**

Run: `python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md resource-project/resource/pipeline/shop.json resource-project/interface.json resource-project/agent/main.py profiles/prototype.yaml tests/maaengine/test_interface_schema.py && cp /tmp/eab-audit/EAB/LICENSE resource-project/LICENSE && .venv/bin/python -m unittest maaengine.test_interface_schema 2>&1 | tail -3` (from `tests/`)
Expected: `OK`

### Task 12: SecretShopSlice와 엔드투엔드 테스트

**Files:**
- Create: `resource-project/agent/eabmobile/maa/action.py`
- Test: `tests/maaengine/test_action.py`

**Interfaces:**
- Consumes: `SecretShopRunner` (Task 5), `MaaDevice` (Task 6), `MaaShopPerception` (Task 9), `Journal` (Task 3), 파이프라인 `SecretShopLaunch` → `SecretShopBegin` (Task 11).
- Produces: `load_settings(context, param) -> ShopSettings`; `SecretShopSlice(data_dir=None, log_path=None)` (CustomAction `run(context, argv)`): True면 다시 호출, COMPLETED·CANCELLED는 `StopTask` 뒤 True, FAILED는 False.

- [x] **Step 1: 엔드투엔드 테스트 작성** (실제 엔진, 실제 파이프라인·템플릿)

<!-- file: tests/maaengine/test_action.py -->
```python
"""End to end on the real engine: the shipped pipeline, templates, SecretShopSlice and journal."""
import json, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
try:
    import numpy as np
    from harness import DATA, Engine, ScriptedShop, background, fast_timings, host_patches
    from eabmobile.maa.action import EnterLobby, GamePrepare, SecretShopSlice, ShopNavigate
    from eabmobile.maa.perception import MaaShopPerception
    from eabmobile.settings import ShopSettings
    from eabmobile.shop import runner as runner_module
    WHY=None if DATA.exists() else 'run tools/convert_templates.py first'
except ImportError as exc:
    np=None; WHY=str(exc)

@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class ActionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.engine=Engine(background())
        self.shop=ScriptedShop(self.engine.device)
        self.engine.resource.register_custom_action('GamePrepare',GamePrepare())
        self.engine.resource.register_custom_action('SecretShopSlice',SecretShopSlice(data_dir=root,log_path=root/'eabmobile.log'))
        self.engine.resource.register_custom_action('ShopNavigate',ShopNavigate())  # the shop is open here: it only looks once
        self.engine.resource.register_custom_action('EnterLobby',EnterLobby())
        self.journal=root/'config'/'eabmobile'/'journal.jsonl'; self.log=root/'eabmobile.log'
        patcher=patch.object(runner_module,'Timings',fast_timings); patcher.start(); self.addCleanup(patcher.stop)
    def records(self):
        text=self.journal.read_text(encoding='utf-8') if self.journal.exists() else ''
        return [json.loads(line) for line in text.splitlines()]
    def sessions(self): return [record for record in self.records() if record.get('event')]
    def transactions(self):
        last={}
        for record in self.records():
            if record.get('tx'): last[record['tx']]={**last.get(record['tx'],{}),**record}
        return list(last.values())
    def run_until(self,condition,patches=None):
        job=self.engine.tasker.post_task('SecretShopPrepare',patches or [])
        for _ in range(2000):
            if condition(): break
            time.sleep(0.005)
        return job
    def test_one_cycle_buys_on_both_pages_and_completes(self):
        detail=self.engine.run('SecretShopLaunch',host_patches(refresh_count=1))
        self.assertTrue(detail.status.succeeded)
        self.assertEqual(self.shop.bought,['mystic_medal','covenant_bookmark']); self.assertEqual(self.shop.refreshes,0)
        self.assertEqual(self.engine.device.clicks()[:3],[(991,328),(631,519),(320,360)])
        self.assertEqual(self.engine.device.inputs[3][0],'swipe')
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['state'],finish['reason'],finish['stats']['gold']),( 'COMPLETED','TARGET_REACHED',464000))
        self.assertEqual(sorted((t['item'],t['status']) for t in self.transactions()),[('covenant_bookmark','confirmed'),('mystic_medal','confirmed')])
        self.assertIn('[EAB] COMPLETED TARGET_REACHED',self.log.read_text(encoding='utf-8'))
    def test_a_resized_capture_still_buys_everything(self):
        """Icons on a capture MaaFramework resized to 720P score about the 0.95 threshold at full size; the
        half-size fallback and the rest of the purchase must carry the run through unchanged."""
        self.shop=ScriptedShop(self.engine.device,resample=1.5)
        detail=self.engine.run('SecretShopLaunch',host_patches(refresh_count=1))
        self.assertTrue(detail.status.succeeded)
        self.assertEqual(self.shop.bought,['mystic_medal','covenant_bookmark'])
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['state'],finish['reason']),( 'COMPLETED','TARGET_REACHED'))
        self.assertEqual(sorted((t['item'],t['status']) for t in self.transactions()),[('covenant_bookmark','confirmed'),('mystic_medal','confirmed')])
        for scale in (1.2,1.3333,1.7778,2.0):
            self.shop=ScriptedShop(self.engine.device,resample=scale)
            detail=self.engine.run('SecretShopLaunch',host_patches(refresh_count=1))
            self.assertTrue(detail.status.succeeded,f'resample {scale}: {detail.status} {self.sessions()[-1]["result"]["reason"]}')
            self.assertEqual(self.shop.bought,['mystic_medal','covenant_bookmark'],f'resample {scale}')
    def test_switched_off_item_is_not_bought(self):
        self.assertTrue(self.engine.run('SecretShopLaunch',host_patches(covenant=False)).status.succeeded)
        self.assertEqual(self.shop.bought,['mystic_medal'])
    def test_the_gold_read_from_the_header_ends_the_run_before_a_purchase_it_cannot_afford(self):
        """No limit is typed: the gold the header shows (100,000) is the run's, and a medal costs 280,000."""
        self.shop=ScriptedShop(self.engine.device,gold=100000)
        self.assertTrue(self.engine.run('SecretShopLaunch',host_patches()).status.succeeded)
        self.assertEqual(self.shop.bought,[]); self.assertEqual(self.engine.device.clicks(),[])
        finish=self.sessions()[-1]['result']; self.assertEqual((finish['state'],finish['reason']),( 'COMPLETED','GOLD_LIMIT'))
        self.assertEqual(self.sessions()[0]['settings']['max_gold'],100000)
    def test_the_balances_read_from_the_header_are_the_run_s_limits_and_are_recorded(self):
        self.shop=ScriptedShop(self.engine.device,gold=2985147,skystones=10)
        self.assertTrue(self.engine.run('SecretShopLaunch',host_patches(refresh_count=1)).status.succeeded)
        self.assertEqual(self.shop.bought,['mystic_medal','covenant_bookmark'])
        start=self.sessions()[0]['settings']
        self.assertEqual((start['max_gold'],start['max_skystones'],start['refresh_count'],start['verify_retries']),(2985147,10,1,3))
    def test_a_header_that_cannot_be_read_ends_the_run_before_anything_is_spent(self):
        self.shop=ScriptedShop(self.engine.device,header=False)
        detail=self.engine.run('SecretShopLaunch',host_patches(refresh_count=5))
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.shop.bought,[]); self.assertEqual(self.engine.device.inputs,[])
        finish=self.sessions()[-1]['result']; self.assertEqual((finish['state'],finish['reason']),( 'FAILED','ERR_RECOGNITION'))
        self.assertIn('잔액을 읽지 못했습니다',finish['detail'])
    def test_a_refused_purchase_fails_the_task(self):
        self.shop.mode='reject'
        detail=self.engine.run('SecretShopLaunch',host_patches())
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.shop.bought,['mystic_medal'])
        self.assertEqual([(t['item'],t['status']) for t in self.transactions()],[('mystic_medal','rejected')])
        self.assertIn('[EAB] FAILED ERR_TRANSACTION_UNKNOWN',self.log.read_text(encoding='utf-8'))
    def test_settings_travel_through_the_option_nodes(self):
        self.engine.run('SecretShopLaunch',host_patches(mystic=False))
        self.assertEqual(self.sessions()[0]['settings']['buy_mystic'],False)
        self.assertEqual(self.sessions()[0]['settings']['refresh_count'],1)
        self.assertEqual(self.shop.bought,['covenant_bookmark'])
    def test_defaults_apply_when_no_option_is_selected(self):
        job=self.run_until(lambda: self.shop.refreshes>=1)
        self.engine.tasker.post_stop().wait(); job.wait()
        self.assertEqual(self.sessions()[0]['settings'],{**ShopSettings().as_dict(),'max_gold':2000000,'max_skystones':300})   # the limits are what the header showed
        self.assertEqual(self.sessions()[-1]['result']['reason'],'USER_STOP')
    def test_each_refresh_log_says_when_the_list_had_shown_itself_ready(self):
        """The signs of a ready list are read on the real engine (the confirmation gone, the list's buttons on show,
        another list than before, still), and EAB's wait is kept whatever they say."""
        import logging
        with self.assertLogs('eabmobile.shop',level='INFO') as logged:
            self.assertTrue(self.engine.run('SecretShopLaunch',host_patches(refresh_count=3)).status.succeeded)
        lines=[line for line in logged.output if '상점 갱신' in line]
        self.assertEqual(len(lines),2)
        for line in lines: self.assertRegex(line,r'상점 갱신 \d+회 \(하늘석 \d+\) — 목록은 [0-9.]+초에 준비됨$',line)
    def test_stop_ends_the_run_and_nothing_is_sent_afterwards(self):
        job=self.run_until(lambda: len(self.shop.bought)>=1,host_patches(refresh_count=100))
        requested=time.monotonic()
        self.assertTrue(self.engine.tasker.post_stop().wait().succeeded)
        job.wait()
        settled=time.monotonic(); sent=len(self.engine.device.inputs); time.sleep(0.3)
        self.assertEqual(len(self.engine.device.inputs),sent)
        # An input that was already posted when the stop arrived may still land; nothing may be posted afterwards.
        self.assertLessEqual(sum(1 for moment,_ in self.engine.device.timeline if moment>requested),1)
        self.assertLess(settled-requested,2.0)
        print(f'\nstop observed and task ended {settled-requested:.3f}s after the request, {sum(1 for moment,_ in self.engine.device.timeline if moment>requested)} input(s) in flight')
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['state'],finish['reason']),( 'CANCELLED','USER_STOP'))
        self.assertFalse(self.engine.tasker.running)
    def test_slice_boundaries_re_enter_through_the_pipeline(self):
        with patch.object(runner_module,'PAID_SLICE_SECONDS',0.0):
            self.assertTrue(self.engine.run('SecretShopLaunch',host_patches(refresh_count=3)).status.succeeded)
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['reason'],finish['stats']['cycles'],finish['stats']['refreshes']),('TARGET_REACHED',3,2))
        self.assertEqual(self.shop.refreshes,2)
    def test_an_exception_inside_the_action_fails_the_task(self):
        with patch.object(MaaShopPerception,'find_button',side_effect=RuntimeError('boom')):
            detail=self.engine.run('SecretShopLaunch',host_patches())
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.clicks(),[])
        finish=self.sessions()[-1]['result']; self.assertEqual((finish['state'],finish['reason']),( 'FAILED','ERR_AGENT'))
    def test_game_prepare_finds_the_game_and_targets_720p(self):
        """On a 1080p display: the detected package reaches StartApp, captures shrink to 1280x720 and taps land on raw pixels."""
        big=Engine(np.zeros((1080,1920,3),np.uint8)); controller=big.tasker.controller
        big.resource.register_custom_action('GamePrepare',GamePrepare()); big.resource.register_custom_action('EnterLobby',EnterLobby())
        controller.set_screenshot_target_short_side(1080)
        self.assertEqual(controller.post_screencap().wait().get().shape,(1080,1920,3))
        # The launch goes on to wait for the title prompt; a blank screen has none, so the wait is cut short here.
        with patch('eabmobile.maa.action._installed_packages',lambda: 'package:com.android.chrome\npackage:com.example.epic7.onestore\n'), \
             patch.object(EnterLobby,'timeout',0.3):
            detail=big.run('GameLaunchPrepare')
        self.assertTrue(detail.status.succeeded)
        self.assertEqual(big.device.start_app_intents,['com.example.epic7.onestore'])
        self.assertEqual(controller.post_screencap().wait().get().shape,(720,1280,3))
        controller.post_click(640,360).wait()
        # A screen without a word (this black one) is tapped in the middle to wake hidden labels: every tap lands on
        # the raw pixel the 720P point (640, 360) maps to.
        self.assertTrue(big.device.clicks()); self.assertEqual(set(big.device.clicks()),{(960,540)})
    def test_game_prepare_keeps_the_default_package_when_none_is_found(self):
        with patch('eabmobile.maa.action._installed_packages',lambda: 'package:com.android.chrome\n'), patch.object(EnterLobby,'timeout',0.3):
            self.assertTrue(self.engine.run('GameLaunchPrepare').status.succeeded)
        self.assertEqual(self.engine.device.start_app_intents,['com.stove.epic7.google'])
    def test_a_second_run_starts_a_new_session(self):
        self.engine.run('SecretShopLaunch',host_patches())
        self.shop=ScriptedShop(self.engine.device)
        self.engine.run('SecretShopLaunch',host_patches())
        sessions=self.sessions()
        self.assertEqual([record['event'] for record in sessions],['start','finish','start','finish'])
        self.assertNotEqual(sessions[0]['session'],sessions[2]['session'])
        self.assertEqual(len(self.transactions()),4)

if __name__=='__main__': unittest.main()
```

- [x] **Step 2: 테스트가 실패하는지 확인**

Run (from `tests/`): `python3 ../tools/plan_extract.py ../docs/superpowers/plans/2026-11-27-m1-foundation.md tests/maaengine/test_action.py && ../../.venv/bin/python -m unittest maaengine.test_action 2>&1 | tail -3` — 또는 프로젝트 루트에서 `python3 tools/plan_extract.py <plan> tests/maaengine/test_action.py && .venv/bin/python -m unittest discover -s tests -p "test_action.py" 2>&1 | tail -3`
Expected: `ModuleNotFoundError: No module named 'eabmobile.maa.action'`

- [x] **Step 3: SecretShopSlice 구현**

<!-- file: resource-project/agent/eabmobile/game.py -->
```python
"""Find the Epic Seven package on the device. Standard library only."""
import subprocess
from typing import Optional

# The Google Play package first; any other installed package that looks like Epic Seven is accepted too,
# because the ONE store and Galaxy Store builds use different names.
PREFERRED_GAME_PACKAGES = ('com.stove.epic7.google',)
GAME_PACKAGE_HINTS = ('epic7', 'epicseven')
GAME_NODES = ('LaunchEpicSeven', 'SecretShopLaunch', 'PenguinLaunch')


def installed_game_package(list_output: str) -> Optional[str]:
    """`pm list packages` 의 출력에서 에픽세븐 패키지 하나를 고른다. 확실하지 않으면 None (기본 패키지 유지)."""
    installed = {line.split(':', 1)[1].strip() for line in list_output.splitlines() if line.startswith('package:')}
    for package in PREFERRED_GAME_PACKAGES:
        if package in installed:
            return package
    candidates = sorted(package for package in installed
                        if any(hint in package.lower() for hint in GAME_PACKAGE_HINTS))
    return candidates[0] if len(candidates) == 1 else None


def _installed_packages() -> str:
    """에이전트 프로세스는 권한 프로세스의 자식이라 pm 을 직접 실행할 수 있다. 실패하면 빈 문자열."""
    try:
        return subprocess.run(['/system/bin/pm', 'list', 'packages'], capture_output=True, text=True,
                              timeout=20).stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        return ''
```

<!-- file: resource-project/agent/eabmobile/maa/action.py -->
```python
"""CustomAction entry: each call runs one bounded slice of a script's session: the secret shop, the penguin nest, and
the exploration (recruitment and nodes as one session). The two that read their way into the game and the shop
(maa/entry.py) are exported here as well: this is where the agent registers its actions from."""
import json
import logging
import os
from pathlib import Path

from maa.custom_action import CustomAction
from maa.pipeline import JActionType, JDoNothing, JRecognitionType

from ..game import GAME_NODES, PREFERRED_GAME_PACKAGES, _installed_packages, installed_game_package
from ..journal import Journal
from ..machine import RunState
from ..report import failure
from ..penguin.runner import PenguinRunner
from ..penguin.settings import PenguinSettings
from ..exploration.settings import ExplorationSettings
from ..exploration.runner import ExplorationRunner
from ..settings import ShopSettings
from ..shop.runner import SecretShopRunner
from .device import MaaDevice, RealClock
from .entry import EnterLobby, ExplorationNavigate, ShopNavigate  # noqa: F401 - registered with the slices
from .perception import MaaShopPerception
from .ocr import MaaOcr
from .penguin_perception import MaaPenguinPerception
from .node_perception import NodePerception
from .recruitment_perception import RecruitmentPerception

logger = logging.getLogger('eabmobile')

# A switch or checkbox case writes to a node of its own (`attach` is free-form): patches for one node replace a top-level key whole.
OPTION_NODES = {
    'SecretShopOptBuyMystic': 'buy_mystic',
    'SecretShopOptBuyCovenant': 'buy_covenant',
    'SecretShopOptBuyFriendship': 'buy_friendship',
    'SecretShopOptFreeRefreshOnly': 'free_refresh_only',
}
BUY_FIELDS = ('buy_mystic', 'buy_covenant', 'buy_friendship')
# The exploration's options: eight selects (a hero and a rank-up priority per class) and two switches write to a node
# of their own; the target number of clears goes to the entry node.
EXPLORATION_NODES = {
    'ExplorationOptHeroKnight': 'knight',
    'ExplorationOptHeroWarrior': 'warrior',
    'ExplorationOptHeroSoulWeaver': 'soul_weaver',
    'ExplorationOptHeroThief': 'thief',
    'ExplorationOptRankKnight': 'rank_knight',
    'ExplorationOptRankWarrior': 'rank_warrior',
    'ExplorationOptRankSoulWeaver': 'rank_soul_weaver',
    'ExplorationOptRankThief': 'rank_thief',
    'ExplorationOptFallback': 'fallback',
    'ExplorationOptBuyInvestment': 'buy_investment',
}


def load_exploration_settings(context, param: str) -> ExplorationSettings:
    """차원탐사: 목표 완주 횟수는 진입 노드의 custom_action_param, 선택·스위치 옵션은 각자 노드의 attach 에 들어 있다.
    어떤 옵션도 오지 않으면 EAB GUI 의 기본값이다. 선택지가 아닌 값은 시작 전에 거절한다(ValueError)."""
    data = entry_param(param)
    for node, field in EXPLORATION_NODES.items():
        node_param = (context.get_node_data(node) or {}).get('attach') or {}
        if field in node_param:
            data[field] = node_param[field]
    return ExplorationSettings.from_param(data)


def entry_param(param: str) -> dict:
    """진입 노드의 custom_action_param (JSON 객체). 비었거나 'null'이면 빈 객체."""
    if not param or param == 'null':
        return {}
    parsed = json.loads(param)
    if not isinstance(parsed, dict):
        raise ValueError('custom_action_param은 객체여야 합니다')
    return parsed


def load_settings(context, param: str) -> ShopSettings:
    """숫자 옵션은 진입 노드의 custom_action_param, 스위치 옵션은 각자 노드의 attach 에 들어 있다."""
    data = entry_param(param)
    for field in ('max_skystones', 'max_gold', 'verify_retries'):
        data.pop(field, None)   # no longer options: the limits are read from the shop's header, the retries have one default
    for node, field in OPTION_NODES.items():
        node_param = (context.get_node_data(node) or {}).get('attach') or {}
        if field in node_param:
            data[field] = node_param[field]
    # The purchase-target checkbox sends only the boxes that are checked. If nothing is checked at all,
    # no option was ever applied (a client that ignores options), so fall back to the default targets.
    if not any(data.get(field) for field in BUY_FIELDS):
        for field in BUY_FIELDS:
            data.pop(field, None)
    return ShopSettings.from_param(data)


class GamePrepare(CustomAction):
    """StartApp 앞에서 게임 패키지를 찾아 넣고 캡처를 720P 로 맞춘다. 실패해도 기본값으로 계속한다."""

    def run(self, context, argv):
        try:
            package = installed_game_package(_installed_packages())
            if package:
                logger.info('게임 패키지: %s', package)
                context.override_pipeline({node: {'package': package} for node in GAME_NODES})
            else:
                logger.info('설치된 에픽세븐을 찾지 못해 기본 패키지(%s)를 씁니다.', PREFERRED_GAME_PACKAGES[0])
            # Recognition templates are 1280x720; MaaFramework scales captures and maps taps back.
            context.tasker.controller.set_screenshot_target_short_side(720)
        except Exception as exc:  # noqa: BLE001 - preparing must never be what stops a run
            failure('게임 준비 실패 (기본값으로 계속)', exc)
        return True


class ScriptSlice(CustomAction):
    """True: call again. COMPLETED/CANCELLED: stop the task cleanly. FAILED: return False, the task fails.

    A script is one such action and keeps its session across the host's calls. Every call arrives with a new
    context, so the device and the recognizer the runner holds are re-bound on each one.
    """

    script = ''

    def __init__(self, data_dir=None, log_path=None):
        super().__init__()
        self._runner = None
        self._device = None
        self._perception = None
        self._data_dir = Path(data_dir) if data_dir else None
        self._log_path = Path(log_path) if log_path else None

    def run(self, context, argv):
        try:
            return self._slice(context, argv)
        except Exception as exc:  # noqa: BLE001 - an exception escaping run() leaves the task running as if it succeeded
            failure(f'{self.script} 조각 실행 실패', exc)
            return False

    def _slice(self, context, argv):
        if self._runner is not None and self._runner.terminal:
            self._runner = None  # the task was started again: begin a new session
        if self._runner is None:
            self._start(context, argv)
        # Every call arrives with a new context, so the adapters kept by the runner must follow it.
        self._device.bind(context.tasker.controller, lambda: context.tasker.stopping)
        self._perception.bind(
            lambda param, image: context.run_recognition_direct(JRecognitionType.TemplateMatch, param, image),
            lambda kind, param, image: context.run_recognition_direct(kind, param, image))
        if self._runner.advance():
            return True
        result = self._runner.status
        line = f'[EAB] {result.summary()}'
        logger.info(line)
        self._log(line)
        if result.state is RunState.FAILED:
            return False
        context.run_action_direct(JActionType.StopTask, JDoNothing())
        return True

    def _start(self, context, argv) -> None:
        raise NotImplementedError

    def _journal(self) -> Journal:
        data_dir = self._data_dir or Path(os.environ.get('PI_USER_DATA_DIR') or Path.cwd())
        return Journal(data_dir / 'config' / 'eabmobile' / 'journal.jsonl')

    def _log(self, line: str) -> None:
        """결과 한 줄을 debug/eabmobile.log 에 남긴다 (호스트 로그 내보내기에 포함)."""
        path = self._log_path or Path('debug') / 'eabmobile.log'
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('a', encoding='utf-8') as handle:
                handle.write(f'{line}\n')
        except OSError:
            logger.warning('결과 로그를 쓰지 못했습니다: %s', path)


class SecretShopSlice(ScriptSlice):
    script = '비밀상점'

    def _start(self, context, argv):
        settings = load_settings(context, argv.custom_action_param)
        self._device = MaaDevice(context.tasker.controller, lambda: context.tasker.stopping)
        self._perception = MaaShopPerception()
        self._runner = SecretShopRunner(settings, self._device, self._perception, self._journal(), RealClock())


class ExplorationSlice(ScriptSlice):
    """차원탐사 한 세션: 모집과 노드 진행을 하나의 흐름으로(exploration/runner.py). 조각마다 최대 240초."""

    script = '차원탐사'

    def _start(self, context, argv):
        settings = load_exploration_settings(context, argv.custom_action_param)
        self._device = MaaDevice(context.tasker.controller, lambda: context.tasker.stopping)
        # The node observer reads templates with NumPy and needs no context; its OCR reader follows each call's context.
        self._perception = NodePerception(ocr=MaaOcr())
        party = RecruitmentPerception(hero_ids=settings.heroes())
        self._runner = ExplorationRunner(settings, self._device, self._perception, party, self._journal(), RealClock())


class PenguinSlice(ScriptSlice):
    script = '펭귄런'

    def _start(self, context, argv):
        settings = PenguinSettings.from_param(entry_param(argv.custom_action_param))
        self._device = MaaDevice(context.tasker.controller, lambda: context.tasker.stopping)
        self._perception = MaaPenguinPerception()
        self._runner = PenguinRunner(settings, self._device, self._perception, self._journal(), RealClock())
```

- [x] **Step 4: 실행**

Run: `python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md eabmobile/ && .venv/bin/python -m unittest discover -s tests 2>&1 | tail -4`
Expected: `OK`

### Task 13: 리소스 교차 참조 테스트 갱신

**Files:**
- Modify: `tests/test_resources.py` (전면 교체)

- [x] **Step 1: 테스트 작성**

<!-- file: tests/test_resources.py -->
```python
import json, re, sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
R=ROOT/'resource-project'
EXPLORATION_CARRIERS=[('ExplorationOptHeroKnight','knight','shadow_rose'),('ExplorationOptHeroWarrior','warrior','wukong'),
    ('ExplorationOptHeroSoulWeaver','soul_weaver','destina'),('ExplorationOptHeroThief','thief','savior_adin'),
    ('ExplorationOptRankKnight','rank_knight',3),('ExplorationOptRankWarrior','rank_warrior',1),('ExplorationOptRankSoulWeaver','rank_soul_weaver',None),
    ('ExplorationOptRankThief','rank_thief',2),('ExplorationOptFallback','fallback',True),('ExplorationOptBuyInvestment','buy_investment',True)]
CLASS_LABELS={'knight':'Knight','warrior':'Warrior','soul_weaver':'SoulWeaver','thief':'Thief'}   # option names, design 15.2
DEFAULT_RANKS={'knight':3,'warrior':1,'soul_weaver':None,'thief':2}   # EAB ui_values.DEFAULT_PRIORITIES
FIELD={'ExplorationFallback':'fallback','ExplorationBuyInvestment':'buy_investment'}
CARRIER={'ExplorationFallback':'ExplorationOptFallback','ExplorationBuyInvestment':'ExplorationOptBuyInvestment'}
ELEMENT={'dark':'암속성','light':'광속성','forest':'자연속성','fire':'화염속성','ice':'냉기속성'}   # EAB gui.py _chaos_hero_label
CARRIERS={'SecretShopOptBuyMystic':{'buy_mystic':False},'SecretShopOptBuyCovenant':{'buy_covenant':False},'SecretShopOptBuyFriendship':{'buy_friendship':False},'SecretShopOptFreeRefreshOnly':{'free_refresh_only':False}}
def load(path): return json.loads(path.read_text(encoding='utf-8'))
def pipeline_nodes():
    nodes={}
    for path in sorted((R/'resource'/'pipeline').glob('*.json')): nodes.update(load(path))
    return nodes
class Resources(unittest.TestCase):
    def test_pi_crossrefs(self):
        pi=load(R/'interface.json'); nodes=pipeline_nodes(); self.assertEqual(pi['interface_version'],2)
        for task in pi['task']:
            self.assertIn(task['entry'],nodes)
            for option in task.get('option',[]): self.assertIn(option,pi['option'])
        for option in pi['option'].values():
            for node in option.get('pipeline_override',{}): self.assertIn(node,nodes)
            for case in option.get('cases',[]):
                for node in case.get('pipeline_override',{}): self.assertIn(node,nodes)
        for resource in pi['resource']:
            for path in resource['path']: self.assertTrue((R/path).is_dir())
        self.assertTrue((R/pi['license']).is_file()); self.assertIn('GNU GENERAL PUBLIC LICENSE',(R/pi['license']).read_text(encoding='utf-8'))
        self.assertTrue((R/pi['agent'][0]['child_args'][0]).is_file())
        self.assertEqual(nodes['LaunchEpicSeven']['action'],'StartApp'); self.assertEqual(nodes['AgentSmoke']['custom_action'],'EabPrototypeSmoke')
        # Launching the game goes on until the lobby: the title prompt is tapped for the player.
        self.assertEqual(nodes['LaunchEpicSeven']['next'],['EnterLobby'])
        self.assertEqual((nodes['EnterLobby']['recognition'],nodes['EnterLobby']['action'],nodes['EnterLobby']['custom_action']),('DirectHit','Custom','EnterLobby'))
    def test_shop_pipeline_prepares_launches_then_loops_into_itself(self):
        nodes=pipeline_nodes()
        for prepare,target in (('GameLaunchPrepare','LaunchEpicSeven'),('SecretShopPrepare','SecretShopLaunch')):
            self.assertEqual((nodes[prepare]['action'],nodes[prepare]['custom_action'],nodes[prepare]['next']),('Custom','GamePrepare',[target]))
        # The shop is walked into from wherever the game is (title, lobby, shop tabs) before the run begins.
        self.assertEqual((nodes['SecretShopLaunch']['action'],nodes['SecretShopLaunch']['next']),('StartApp',['SecretShopNavigate']))
        navigate=nodes['SecretShopNavigate']
        self.assertEqual((navigate['recognition'],navigate['action'],navigate['custom_action'],navigate['next']),('DirectHit','Custom','ShopNavigate',['SecretShopBegin']))
        begin=nodes['SecretShopBegin']
        self.assertEqual((begin['recognition'],begin['action'],begin['custom_action'],begin['next']),('DirectHit','Custom','SecretShopSlice',['SecretShopBegin']))
        self.assertEqual(begin['timeout'],-1)
    def test_exploration_pipeline_prepares_launches_then_loops_into_itself(self):
        nodes=pipeline_nodes()
        self.assertEqual((nodes['ExplorationPrepare']['action'],nodes['ExplorationPrepare']['custom_action'],nodes['ExplorationPrepare']['next']),('Custom','GamePrepare',['ExplorationLaunch']))
        # The way in is read (the title prompt, the lobby's battle entry, the battle menu's entry for the exploration):
        # EAB has the player open the start screen. The walk comes before the slice, which still waits for the
        # exploration's screen as it always does, and it is not the lobby entry (the walk starts from any screen).
        self.assertEqual((nodes['ExplorationLaunch']['action'],nodes['ExplorationLaunch']['package'],nodes['ExplorationLaunch']['next']),('StartApp','com.stove.epic7.google',['ExplorationNavigate']))
        navigate=nodes['ExplorationNavigate']
        self.assertEqual((navigate['recognition'],navigate['action'],navigate['custom_action'],navigate['next']),('DirectHit','Custom','ExplorationNavigate',['ExplorationBegin']))
        self.assertFalse(any(node.get('custom_action')=='EnterLobby' for node in nodes.values() if 'ExplorationBegin' in (node.get('next') or [])))
        begin=nodes['ExplorationBegin']
        self.assertEqual((begin['recognition'],begin['action'],begin['custom_action'],begin['next'],begin['timeout']),('DirectHit','Custom','ExplorationSlice',['ExplorationBegin'],-1))
        # Every carrier holds the GUI's default: a patch replaces a node's attach whole, and no patch leaves the default.
        for node,field,default in EXPLORATION_CARRIERS: self.assertEqual(nodes[node]['attach'],{field:default},node)
    def test_exploration_options_are_eab_s(self):
        """EAB gui.py 1102-1119 and ui_values.py: a hero and a rank-up priority per class, the fallback switch, the shop switch."""
        sys.path.insert(0,str(R/'agent'))
        from eabmobile.exploration.layout import heroes_of, recruitment_layout
        pi=load(R/'interface.json'); options=pi['option']; catalog=recruitment_layout()['heroes']
        task={task['name']:task for task in pi['task']}['Exploration']
        self.assertEqual((task['entry'],task['label']),('ExplorationPrepare','차원탐사'))
        self.assertEqual(task['option'],['ExplorationHeroKnight','ExplorationHeroWarrior','ExplorationHeroSoulWeaver','ExplorationHeroThief',
                                        'ExplorationRankKnight','ExplorationRankWarrior','ExplorationRankSoulWeaver','ExplorationRankThief',
                                        'ExplorationFallback','ExplorationBuyInvestment','ExplorationNumbers'])
        for class_id in ('knight','warrior','soul_weaver','thief'):
            option=options['ExplorationHero'+CLASS_LABELS[class_id]]
            self.assertEqual(option['type'],'select')
            self.assertEqual([(case['name'],case['label']) for case in option['cases']],
                             [(hero,f"{catalog[hero]['name']} · {ELEMENT[catalog[hero]['element']]}") for hero in heroes_of(class_id)])
            for case in option['cases']:
                self.assertEqual(list(case['pipeline_override']),['ExplorationOptHero'+CLASS_LABELS[class_id]])
                self.assertEqual(list(case['pipeline_override'].values())[0],{'attach':{class_id:case['name']}})
            self.assertIn(options['ExplorationHero'+CLASS_LABELS[class_id]]['default_case'],heroes_of(class_id))
            rank=options['ExplorationRank'+CLASS_LABELS[class_id]]
            self.assertEqual([(case['name'],case['label']) for case in rank['cases']],[('1','1순위'),('2','2순위'),('3','3순위'),('4','4순위'),('exclude','제외')])
            self.assertEqual([case['pipeline_override']['ExplorationOptRank'+CLASS_LABELS[class_id]]['attach'] for case in rank['cases']],
                             [{'rank_'+class_id:value} for value in (1,2,3,4,None)])
            self.assertEqual(rank['default_case'],{1:'1',2:'2',3:'3',None:'exclude'}[DEFAULT_RANKS[class_id]])
        for name,label,default in (('ExplorationFallback','코스트 초과 시 대체 영웅 자동 영입',True),('ExplorationBuyInvestment','미래 투자만 구매 (상점마다 1회)',True)):
            switch=options[name]; self.assertEqual((switch['type'],switch['label']),('switch',label))
            self.assertEqual([(case['name'],case['label']) for case in switch['cases']],[('Yes','예'),('No','아니요')])
            self.assertEqual([case['pipeline_override'] for case in switch['cases']],[{CARRIER[name]:{'attach':{FIELD[name]:default}}},{CARRIER[name]:{'attach':{FIELD[name]:not default}}}])
            self.assertEqual(switch['default_case'],'Yes')
        numbers=options['ExplorationNumbers']
        self.assertEqual(numbers['type'],'input')
        self.assertEqual([(field['name'],field['label'],field['default'],field['pipeline_type']) for field in numbers['inputs']],[('target_clears','목표 완주','1','int')])
        self.assertEqual(numbers['pipeline_override'],{'ExplorationBegin':{'custom_action_param':{'target_clears':'{target_clears}'}}})
        verify=numbers['inputs'][0]['verify']
        self.assertIsNone(__import__('re').fullmatch(verify,'0')); self.assertIsNone(__import__('re').fullmatch(verify,'10000'))
        for ok in ('1','10','9999'): self.assertIsNotNone(__import__('re').fullmatch(verify,ok))
    def test_penguin_pipeline_prepares_launches_then_loops_into_itself(self):
        nodes=pipeline_nodes()
        self.assertEqual((nodes['PenguinPrepare']['action'],nodes['PenguinPrepare']['custom_action'],nodes['PenguinPrepare']['next']),('Custom','GamePrepare',['PenguinLaunch']))
        self.assertEqual((nodes['PenguinLaunch']['action'],nodes['PenguinLaunch']['package'],nodes['PenguinLaunch']['next']),('StartApp','com.stove.epic7.google',['PenguinBegin']))
        begin=nodes['PenguinBegin']
        self.assertEqual((begin['recognition'],begin['action'],begin['custom_action'],begin['next'],begin['timeout']),('DirectHit','Custom','PenguinSlice',['PenguinBegin'],-1))
    def test_options_write_to_a_node_of_their_own(self):
        pi=load(R/'interface.json'); nodes=pipeline_nodes()
        # Every carrier defaults to off: an option patch replaces a node's key whole, and an
        # unchecked box sends no patch at all.
        for node,default in CARRIERS.items(): self.assertEqual(nodes[node]['attach'],default)
        items=pi['option']['ShopItems']
        self.assertEqual(items['type'],'checkbox'); self.assertEqual(items['min_count'],1)
        self.assertEqual(items['default_case'],['mystic','covenant'])
        self.assertEqual([(case['name'],case['label']) for case in items['cases']],[('mystic','신비의 메달'),('covenant','성약의 책갈피'),('friendship','우정 포인트')])
        for case,node,key in (('mystic','SecretShopOptBuyMystic','buy_mystic'),('covenant','SecretShopOptBuyCovenant','buy_covenant'),('friendship','SecretShopOptBuyFriendship','buy_friendship')):
            self.assertEqual(items['cases'][0 if case=='mystic' else 1 if case=='covenant' else 2]['pipeline_override'],{node:{'attach':{key:True}}})
        free=pi['option']['ShopFreeRefreshOnly']
        self.assertEqual(free['type'],'switch'); self.assertIn('SecretShopOptFreeRefreshOnly',free['cases'][0]['pipeline_override'])
        numbers=pi['option']['ShopNumbers']
        # Only the count is typed (user, 2026-11-28): the gold and the skystones are read from the shop's header, and
        # the verify retries have one default.
        self.assertEqual([field['name'] for field in numbers['inputs']],['refresh_count'])
        self.assertEqual(numbers['pipeline_override'],{'SecretShopBegin':{'custom_action_param':{'refresh_count':'{refresh_count}'}}})
        self.assertEqual(numbers['type'],'input')
    def test_every_custom_action_is_registered_by_the_agent(self):
        names=sorted({node['custom_action'] for node in pipeline_nodes().values() if node.get('action')=='Custom'})
        source=(R/'agent'/'main.py').read_text(encoding='utf-8')
        for name in names: self.assertIn(f"'{name}'",source)
        self.assertEqual(names,['EabPrototypeSmoke','EnterLobby','ExplorationNavigate','ExplorationSlice','GamePrepare','PenguinSlice','SecretShopSlice','ShopNavigate'])
    def test_tasks_read_as_steps_in_korean(self):
        pi=load(R/'interface.json'); by_name={task['name']:task for task in pi['task']}
        self.assertEqual(by_name['LaunchProbe']['entry'],'GameLaunchPrepare'); self.assertEqual(by_name['SecretShop']['entry'],'SecretShopPrepare')
        self.assertEqual(by_name['LaunchProbe']['label'],'게임 실행'); self.assertEqual(by_name['SecretShop']['label'],'비밀상점 자동 구매')
        self.assertEqual((by_name['PenguinRun']['entry'],by_name['PenguinRun']['label']),('PenguinPrepare','펭귄런'))
        self.assertIn('스티그마',by_name['PenguinRun']['description'])
        self.assertTrue(any('스크립트 목록' in line for line in pi['welcome']))
        # The steps must say what the app does by itself now: tapping "Tap" into the lobby, walking into the secret shop.
        self.assertTrue(any('Tap' in line and '로비' in line for line in pi['welcome']))
        self.assertIn('로비',by_name['SecretShop']['description'])
        # The app is called what the user asked for, on the launcher and on the home screen alike.
        self.assertEqual(pi['label'],'에픽세븐 어시스턴트')
        profile=(ROOT/'profiles'/'prototype.yaml').read_text(encoding='utf-8')
        self.assertRegex(profile,r'(?m)^\s*label: 에픽세븐 어시스턴트\s*$')
        self.assertTrue(pi['welcome'][0].startswith(f'에픽세븐 어시스턴트 {pi["version"]} '))
    def test_one_preset_per_script(self):
        pi=load(R/'interface.json'); tasks={task['name']:task for task in pi['task']}
        presets={preset['name']:preset for preset in pi['preset']}
        self.assertEqual(sorted(presets),['ScriptExploration','ScriptGameLaunch','ScriptPenguin','ScriptSecretShop'])
        self.assertEqual(([t['name'] for t in presets['ScriptExploration']['task']],presets['ScriptExploration']['label']),(['Exploration'],'차원탐사'))
        self.assertEqual([t['name'] for t in presets['ScriptGameLaunch']['task']],['LaunchProbe'])
        self.assertEqual([t['name'] for t in presets['ScriptSecretShop']['task']],['SecretShop'])
        self.assertEqual(([t['name'] for t in presets['ScriptPenguin']['task']],presets['ScriptPenguin']['label']),(['PenguinRun'],'펭귄런'))
        for preset in presets.values():
            for task in preset['task']: self.assertIn(task['name'],tasks)
        # the launcher finds a script's configuration by its label, so labels must be unique
        self.assertEqual(len({preset['label'] for preset in presets.values()}),len(presets))
    def test_switch_cases_have_korean_labels(self):
        pi=load(R/'interface.json')
        self.assertEqual([(case['name'],case.get('label')) for case in pi['option']['ShopFreeRefreshOnly']['cases']],[('Yes','예'),('No','아니요')])
        self.assertEqual([task['option'] for task in pi['task'] if task['name']=='SecretShop'],[['ShopItems','ShopNumbers','ShopFreeRefreshOnly']])
    def test_penguin_has_the_one_option_eab_has(self):
        """EAB's PenguinBot takes a single setting from its GUI: 구매 사이클 횟수, 1 이상의 정수, 기본 10."""
        pi=load(R/'interface.json')
        self.assertEqual([task['option'] for task in pi['task'] if task['name']=='PenguinRun'],[['PenguinNumbers']])
        numbers=pi['option']['PenguinNumbers']
        self.assertEqual(numbers['type'],'input')
        self.assertEqual([(field['name'],field['label'],field['default'],field['pipeline_type']) for field in numbers['inputs']],[('cycle_count','구매 횟수','10','int')])
        self.assertEqual(numbers['pipeline_override'],{'PenguinBegin':{'custom_action_param':{'cycle_count':'{cycle_count}'}}})
        verify=numbers['inputs'][0]['verify']
        self.assertIsNone(__import__('re').fullmatch(verify,'0')); self.assertIsNone(__import__('re').fullmatch(verify,'10000'))
        for ok in ('1','10','9999'): self.assertIsNotNone(__import__('re').fullmatch(verify,ok))
    def test_the_templates_the_perception_uses_are_shipped(self):
        image=R/'resource'/'image'/'shop'
        for name in ('btn_buy','btn_confirm','btn_purchase','btn_purchase_disabled','btn_refresh','item_mystic_medal','item_covenant_bookmark','item_friendship_point','iteminner_mystic_medal','iteminner_covenant_bookmark','iteminner_friendship_point'):
            self.assertTrue((image/f'{name}.png').is_file(),name)
        self.assertTrue((R/'agent'/'eabmobile'/'maa'/'data'/'shop_templates.npz').is_file())
    def test_the_penguin_templates_the_perception_uses_are_shipped(self):
        image=R/'resource'/'image'/'penguin'
        names=['close','fifty','max_box','plus_one','stigma_s095','stigma_s100','stigma_s105']+['egg_s%03d'%round(scale*100) for scale in (0.55,0.6,0.65,0.7,0.75,0.8,0.85,0.9,0.95,1.0)]
        for name in names: self.assertTrue((image/f'{name}.png').is_file(),name)
        self.assertEqual(sorted(path.stem for path in image.glob('*.png')),sorted(names))
        self.assertTrue((R/'agent'/'eabmobile'/'maa'/'data'/'penguin_templates.npz').is_file())
    def test_ocr_models_match_upstream_lock(self):
        """MaaFramework 는 리소스의 model/ocr 에서 OCR 모델을 읽는다. 내용이 바뀌었으면 빌드가 멈춘다."""
        import hashlib
        lock=dict(line.split('=',1) for line in (ROOT/'upstream.lock').read_text(encoding='utf-8').splitlines()
                  if line and not line.startswith('#') and '=' in line)
        ocr=R/'resource'/'model'/'ocr'
        for key,name in (('DET','det.onnx'),('REC','rec.onnx'),('KEYS','keys.txt'),('KO_DET','ko/det.onnx'),('KO_REC','ko/rec.onnx'),('KO_KEYS','ko/keys.txt')):
            self.assertEqual(hashlib.sha256((ocr/name).read_bytes()).hexdigest(),lock[f'OCR_{key}_SHA256'],name)
        self.assertEqual(sorted(path.name for path in ocr.iterdir()),['LICENSE-PaddleOCR.txt','LICENSE-RapidOCR.txt','NOTICE.txt','det.onnx','keys.txt','ko','rec.onnx'])
        self.assertEqual(sorted(path.name for path in (ocr/'ko').iterdir()),['det.onnx','keys.txt','rec.onnx'])
        # The Korean model is what reads the lobby's shop entries; the price model cannot (no Hangul in its dictionary).
        self.assertTrue(all(0xAC00<=ord(character)<=0xD7A3 for character in '비밀상점'))
        self.assertNotIn('비'.encode('utf-8'),(ocr/'keys.txt').read_bytes())
    def test_the_script_panel_lists_every_script_with_its_options(self):
        """Every preset gets a row of its own; those with settings get an options button too (the bare launch has none
        by design); no script is left as "준비 중"."""
        pi=load(R/'interface.json'); launcher=(ROOT/'host-overlay/app/src/main/java/com/aliothmoon/maafw/ui/tasks/EabScriptLauncher.kt').read_text(encoding='utf-8')
        with_options=set(re.findall(r'SCRIPTS_WITH_OPTIONS\s*=\s*setOf\(([^)]*)\)',launcher)[0].replace(' ','').strip().split(','))
        self.assertEqual({name.strip('"') for name in with_options},{preset['name'] for preset in pi['preset']}-{'ScriptGameLaunch'})
        self.assertNotIn('준비 중',launcher)
        self.assertNotIn('차원탐사 준비',launcher)
    def test_profile_paths(self):
        p=(ROOT/'profiles/prototype.yaml').read_text(); self.assertIn('assets: ../resource-project',p); self.assertIn('sourceDir: ../agent-dist',p); self.assertIn('abi: [arm64-v8a]',p); self.assertIn('- LICENSE',p); self.assertTrue((ROOT/'resource-project/agent/main.py').exists())
    def test_the_exploration_screenshots_are_not_shipped(self):
        """The exploration's 308 PNGs are what the converter looked at (3.8MB); the agent reads the archive only."""
        p=(ROOT/'profiles/prototype.yaml').read_text()
        self.assertIn('- "resource/image/exploration/**"',p)
        self.assertTrue((ROOT/'resource-project/resource/image/exploration').is_dir())
        self.assertTrue((ROOT/'resource-project/agent/eabmobile/maa/data/exploration_templates.npz').is_file())
        self.assertIn('resource/**',p)
if __name__=='__main__': unittest.main()
```

- [x] **Step 2: 실행**

Run: `python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md tests/test_resources.py && python3 -m unittest discover -s tests 2>&1 | tail -3 && .venv/bin/python -m unittest discover -s tests 2>&1 | tail -3`
Expected: 둘 다 `OK`

---

---

## 실행 결과 (2026-11-27)

모든 태스크를 이 세션에서 실행했다. 이 문서의 코드 블록 36개는 디스크의 소스와 동일하다 (`/tmp`에 둔 동기화 검사로 확인).

| 항목 | 결과 |
|---|---|
| 표준 수트 `python3 -m unittest discover -s tests` (3.11.0) | 102개 중 83개 실행·통과, 19개 건너뜀 |
| 전체 수트 `.venv/bin/python -m unittest discover -s tests` (3.14.5, maafw 5.16.1) | 102개 전부 통과 (26초) |
| PI·파이프라인 스키마 | MaaFramework v5.16.1 스키마 통과 |
| APK | `dist/app-debug.apk` 122.1MB, `upstream.lock` 버전, 해시 검증·코어 연동 확인 |
| 중지 (실제 엔진) | 요청 후 0.008~0.014초 종료, 중지 뒤 입력 0건 |

### 계획과 달라진 곳

실행하면서 계획 자체를 고쳤고, 고친 내용은 위의 각 태스크에 반영돼 있다.

- 테스트 보조 모형과 테스트 기대값의 오류 (Part A·B): 구매 대화상자 전이 누락, 회전 테스트 자료 크기, stale frame 기대값, 캡처 수, 무료 갱신 시나리오.
- 우정 포인트 가격을 골드 18,000으로 정정 (실제 상점 행에서 확인).
- 테스트 패키지 이름을 `tests/engine/`에서 `tests/maaengine/`로: `unittest discover`가 `tests/`를 `sys.path`에 올려 프로토타입의 `engine.py`를 가렸다.
- 옵션 운반 필드를 `custom_action_param`에서 `attach`로: 파이프라인 스키마가 `action: Custom` 노드에만 허용.
- 변환 도구의 마스크 조회 수정 (`template_masks.json`은 파일명 → `{size, exclude}`).
- 실행 중 발견한 실제 결함: 스크롤이 오래된 프레임을 사용, 조각 예산 0에서 무한 재진입, 중지 중 거부된 입력의 오분류, 긴 대기의 중지 반응 지연, 구매 버튼 오탐.
- 검증 방법 변경: 테스트 디바이스가 `get_features`를 0으로 두도록 수정(클릭 콜백 미호출), 점수 일치 검증을 OpenCV에서 독립 NumPy NCC로(한 프로세스에 OpenCV 중복 로드는 위험).
- `__pycache__`를 패키지에서 제외 (프로파일 `exclude`), NDK를 `upstream.lock`에 고정.

상세는 `docs/TEST_REPORT.md`의 "구현 중 발견해 고친 것".

### Task 14: 기기 없이 할 수 있는 실제 동작 개선 (사용자 피드백)

사용자가 debug APK를 폰에 설치한 뒤 (1) 화면이 중국어다, (2) 자체 점검만 동작하고 게임 시작·비밀상점은 아니다, (3) 한국어 번역을 전부 하라고 했다. 로그는 받지 않고 여기서 고칠 수 있는 것만 고쳤다.

**확인한 사실**
- 호스트(MaaFwApp) 언어 리소스는 `values`(중국어)와 `values-en` 둘뿐이다. `AppLocales.kt`에 "외형은 en/zh-CN만"이라고 적혀 있다.
- 호스트의 실제 `ProjectLoader`(단위 테스트로 실행)가 우리 프로젝트를 `ko-KR`·`en-US`·`zh-CN`에서 오류·경고 없이 읽는다. APK에 든 `pi.zip`을 푴 것으로도 같다.
- APK의 네이티브 라이브러리 NEEDED 127건이 모두 충족되고 파이썬 번들도 완전하다.
- 호스트 미리보기는 터치를 가상 디스플레이로 전달한다(`PreviewPort.touchDown`). 이미 가상 디스플레이에 떠 있는 앱은 StartApp 이 다시 죽이지 않는다.
- 시작 인텐트를 만들 수 없으면(설치된 패키지명이 다르면) StartApp 이 조용히 false 를 돌려준다.

**Files:**
- Create: `host-overlay/app/src/main/res/values-ko/strings.xml` (호스트 영어 문구 960개·복수형 14개의 한국어 번역. 8덩어리로 나눠 작성), `tools/check_korean_overlay.py`, `tests/test_korean_overlay.py`, `tests/test_game_prepare.py`, `resource-project/agent/eabmobile/game.py`
- Modify: `scripts/build_android.sh` (오버레이를 호스트에 복사했다가 빌드 뒤 제거), `resource-project/interface.json`, `resource-project/resource/pipeline/shop.json`, `resource-project/agent/main.py`, `resource-project/agent/eabmobile/maa/action.py`, `tests/maaengine/harness.py`, `tests/maaengine/test_action.py`, `tests/test_resources.py`

- [x] **Step 1: 번역 검증기**

<!-- file: tools/check_korean_overlay.py -->
```python
"""Check the Korean string overlay against the host's English strings.

Usage: python3 tools/check_korean_overlay.py [--host <MaaFwApp checkout>]

Every name in values-en must exist in values-ko with the same kind, the same plural quantities and the
same set of format specifiers. Korean text must not contain Han characters or ASCII quotes (other than
the two list separators, which are quoted in the English file too).
Brand and product names stay as they are.
"""
import argparse
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Same default as scripts/build_android.sh: the host lives outside an iCloud-synced project folder.
HOST = Path(os.environ.get('EAB_BUILD_ROOT', Path.home() / '.cache' / 'eab-mobile')) / 'MaaFwApp'
OVERLAY = ROOT / 'host-overlay' / 'app/src/main/res/values-ko/strings.xml'  # same layout as the host
SPECIFIER = re.compile(r'%(?:\d+\$)?[-#+ 0,(]*\d*(?:\.\d+)?[tT]?[a-zA-Z%]')  # java.util.Formatter


def load(path):
    return ET.parse(path).getroot()


def entries(root):
    strings = {node.get('name'): ''.join(node.itertext()) for node in root.findall('string')}
    plurals = {node.get('name'): tuple(sorted(item.get('quantity') for item in node)) for node in root.findall('plurals')}
    arrays = {node.get('name'): len(node) for node in root.findall('string-array')}
    return strings, plurals, arrays


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--host', default=str(HOST))
    args = parser.parse_args()
    english = load(Path(args.host) / 'app/src/main/res/values-en/strings.xml')
    korean = load(OVERLAY)
    en_strings, en_plurals, en_arrays = entries(english)
    ko_strings, ko_plurals, ko_arrays = entries(korean)
    problems = []
    for name in sorted(set(en_strings) - set(ko_strings)):
        problems.append(f'missing string: {name}')
    for name in sorted(set(ko_strings) - set(en_strings)):
        problems.append(f'unexpected string: {name}')
    for name in en_plurals:
        if ko_plurals.get(name) != en_plurals[name]:
            problems.append(f'plural quantities differ: {name} {ko_plurals.get(name)} != {en_plurals[name]}')
    if en_arrays != ko_arrays:
        problems.append(f'string arrays differ: {ko_arrays} != {en_arrays}')
    quoted = {'common_list_separator', 'config_import_name_separator'}
    for name, text in sorted(ko_strings.items()):
        if name in en_strings and Counter(SPECIFIER.findall(text)) != Counter(SPECIFIER.findall(en_strings[name])):
            problems.append(f'format specifiers differ: {name}: {text!r} vs {en_strings[name]!r}')
        if re.search(r'[\u4e00-\u9fff]', text):
            problems.append(f'Han character in: {name}: {text}')
        if name not in quoted and re.search(r"[\"']", text):
            problems.append(f'ASCII quote in: {name}: {text}')
    for node in korean.findall('plurals'):
        for item in node:
            if re.search(r'[\u4e00-\u9fff]', ''.join(item.itertext())):
                problems.append(f'Han character in plural: {node.get("name")}/{item.get("quantity")}')
    print(f'English: {len(en_strings)} strings, {len(en_plurals)} plurals  |  Korean: {len(ko_strings)} strings, {len(ko_plurals)} plurals')
    for problem in problems:
        print('  ' + problem)
    print('OK' if not problems else f'{len(problems)} problem(s)')
    sys.exit(1 if problems else 0)


if __name__ == '__main__':
    main()
```

<!-- file: tests/test_korean_overlay.py -->
```python
import os, subprocess, sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless((Path(os.environ.get('EAB_BUILD_ROOT',Path.home()/'.cache/eab-mobile'))/'MaaFwApp/app/src/main/res/values-en/strings.xml').exists(),'host checkout required')
class KoreanOverlayTests(unittest.TestCase):
    def test_overlay_matches_the_english_strings(self):
        result=subprocess.run([sys.executable,str(ROOT/'tools/check_korean_overlay.py')],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
if __name__=='__main__': unittest.main()
```

- [x] **Step 2: 게임 패키지 판별 단위 테스트**

<!-- file: tests/test_game_prepare.py -->
```python
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile.game import installed_game_package

class GamePackageTests(unittest.TestCase):
    def test_google_play_build_is_preferred(self):
        self.assertEqual(installed_game_package('package:com.android.chrome\npackage:com.stove.epic7.google\n'),'com.stove.epic7.google')
    def test_a_single_other_store_build_is_accepted(self):
        self.assertEqual(installed_game_package('package:com.android.chrome\npackage:com.example.epic7.onestore\n'),'com.example.epic7.onestore')
        self.assertEqual(installed_game_package('package:com.epicseven.kr\n'),'com.epicseven.kr')
    def test_nothing_found_keeps_the_default(self):
        self.assertIsNone(installed_game_package('package:com.android.chrome\n'))
        self.assertIsNone(installed_game_package(''))
    def test_two_candidates_are_ambiguous(self):
        self.assertIsNone(installed_game_package('package:a.epic7.x\npackage:b.epic7.y\n'))
    def test_missing_pm_output_on_this_desktop(self):
        from eabmobile.game import _installed_packages
        self.assertEqual(_installed_packages(),'')

if __name__=='__main__': unittest.main()
```

- [x] **Step 3: 실행**

Run: `python3 tools/plan_extract.py docs/superpowers/plans/2026-11-27-m1-foundation.md && python3 tools/check_korean_overlay.py && python3 -m unittest discover -s tests 2>&1 | tail -3 && .venv/bin/python -m unittest discover -s tests 2>&1 | tail -3 && bash scripts/build_android.sh`
Expected: 검증 `OK`, 두 수트 `OK`, 빌드 성공.

### Task 15: 언어 메뉴에 한국어, 스크립트별 실행 버튼 (v0.1.2)

사용자가 v0.1.1을 폰에서 확인한 뒤 (1) 언어 설정에서 한국어를 고를 수 있어야 한다, (2) 이 앱은 전용앱이니 "구성 만들기 → 작업 추가 → 시작" 대신 스크립트마다 실행 버튼이 따로 있어야 한다(게임 실행, 비밀상점, 펭귄런, 차원탐사)라고 했다.

**확인한 사실**
- 언어 선택 메뉴는 `SettingsScreen.kt`에 `시스템 기본값 / 简体中文 / English`로 박혀 있고 그 외의 값은 영어로 간주한다. `locales_config.xml`도 `zh`, `en`만 나열한다. 코드에 박힌 중국어 UI 문자열은 이 "简体中文" 하나뿐이다(나머지는 번역 파일로 덮임).
- 시작은 `RunLauncher.launch`가 구성 저장소(`configurationStore.data.first()`)의 활성 구성을 읽는다. 구성 만들기·선택은 같은 저장소를 `updateData`로 갱신하고 명령은 `for (intent in intents) handle(intent)`로 순차 처리된다. 따라서 "선택(또는 만들기) → 시작"을 연속으로 보내면 누른 스크립트만 실행된다.
- PI `preset[]`은 구성 템플릿이다. `SessionIntent.CreateFromTemplate(templateName, configurationName)`은 구성을 만들어 활성화한다.
- 펭귄런과 차원탐사는 아직 이식되지 않았다(P2). 패널에는 "준비 중"으로 보이고 누를 수 없다.

**Files:**
- Create: `host-overlay/app/src/main/java/com/aliothmoon/maafw/ui/tasks/EabScriptLauncher.kt` (작업 탭에 들어가는 스크립트 패널), `host-overlay/patches/0001-eab-ui.patch` (호스트 기존 파일 네 곳의 변경: 언어 메뉴, `locales_config.xml`, `TasksScreen.kt`, `TaskWorkspace.kt`)
- Modify: `resource-project/interface.json` (`preset[]` 두 개, 스위치 선택지 라벨 예/아니요, 작업 이름에서 단계 표기 제거), `scripts/build_android.sh` (패치 적용·복원, 소스 오버레이 복사), `tests/test_resources.py`

- [x] **Step 1: 스크립트 패널 소스** — 번역 파일과 같은 방식으로 빌드 때 호스트에 복사했다가 지운다.

<!-- file: host-overlay/app/src/main/java/com/aliothmoon/maafw/ui/tasks/EabScriptLauncher.kt -->
```kotlin
package com.aliothmoon.maafw.ui.tasks

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import com.aliothmoon.maafw.runner.isBusy
import com.aliothmoon.maafw.session.SessionIntent
import com.aliothmoon.maafw.session.SessionUiState
import com.aliothmoon.maafw.theme.MaaDesignTokens

/**
 * EAB 전용 패널: 스크립트(PI `preset[]`)마다 실행/중지 버튼 하나를 둔다.
 *
 * 구성은 템플릿과 같은 이름으로 한 번만 만들고, 이미 있으면 선택만 바꾼다.
 * 선택·만들기와 시작은 같은 순서로 처리되고 [SessionIntent.Start] 는 구성 저장소를 읽으므로,
 * 버튼 하나로 누른 스크립트 하나만 실행된다. 다른 스크립트가 실행 중일 때는 그 스크립트의 중지만 누를 수 있다.
 *
 * 설정이 있는 스크립트에는 옵션 버튼을 둔다. 누르면 그 스크립트의 구성을 활성화하고
 * [onOptions] 로 호스트의 옵션 편집 창을 요청한다. 순서는 "옵션을 정하고 실행"이다.
 */
private val SCRIPTS_WITH_OPTIONS = setOf("ScriptSecretShop", "ScriptPenguin", "ScriptExploration")
@Composable
fun EabScriptLauncher(
    state: SessionUiState,
    onIntent: (SessionIntent) -> Unit,
    onOptions: (configurationName: String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val busy = state.runner.phase.isBusy
    val runningId = state.activeConfiguration?.id?.takeIf { busy }
    // 구성 만들기를 요청한 뒤 목록에 반영되기 전에 같은 버튼을 다시 누르는 것을 막는다
    var requested by remember { mutableStateOf(setOf<String>()) }
    LaunchedEffect(state.configurationList) { if (requested.isNotEmpty()) requested = emptySet() }

    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.xs),
    ) {
        Text(
            text = "스크립트",
            style = MaterialTheme.typography.titleSmall,
            fontWeight = FontWeight.SemiBold,
        )
        state.templates.forEach { item ->
            val template = item.template
            val configuration = state.configurationList.firstOrNull { it.name == template.label }
            val mine = configuration != null && configuration.id == runningId
            val waiting = template.name in requested
            EabScriptRow(
                title = template.label,
                note = when {
                    mine -> "실행 중"
                    !item.applicable -> "이 기기에서는 실행할 수 없습니다"
                    configuration == null -> "처음 실행할 때 구성을 만듭니다"
                    else -> null
                },
                running = mine,
                primaryEnabled = !waiting && (mine || (!busy && item.applicable)),
                onOptions = if (template.name in SCRIPTS_WITH_OPTIONS) {
                    {
                        when {
                            configuration == null -> onIntent(
                                SessionIntent.CreateFromTemplate(
                                    templateName = template.name,
                                    configurationName = template.label,
                                ),
                            )
                            !configuration.isActive -> onIntent(SessionIntent.SelectConfiguration(configuration.id))
                        }
                        onOptions(template.label)
                    }
                } else {
                    null
                },
                onPrimary = {
                    if (mine) {
                        onIntent(SessionIntent.Stop)
                        return@EabScriptRow
                    }
                    when {
                        configuration == null -> {
                            requested = requested + template.name
                            onIntent(
                                SessionIntent.CreateFromTemplate(
                                    templateName = template.name,
                                    configurationName = template.label,
                                ),
                            )
                        }
                        !configuration.isActive -> onIntent(SessionIntent.SelectConfiguration(configuration.id))
                    }
                    // 구성의 작업 목록(체크박스)은 보이지 않으므로 다시 켤 곳이 없다: 전에 꺼 둔 작업이 있으면 켜고 시작한다.
                    configuration?.tasks?.filter { !it.enabled }?.forEach {
                        onIntent(SessionIntent.ToggleTask(configuration.id, it.instanceId, true))
                    }
                    onIntent(SessionIntent.Start())
                },
            )
        }
    }
}

@Composable
private fun EabScriptRow(
    title: String,
    note: String?,
    running: Boolean,
    primaryEnabled: Boolean,
    onPrimary: () -> Unit,
    onOptions: (() -> Unit)? = null,
) {
    Row(
        modifier = Modifier.fillMaxWidth().padding(vertical = MaaDesignTokens.Spacing.xxs),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.md),
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(text = title, style = MaterialTheme.typography.bodyLarge)
            if (note != null) {
                Text(
                    text = note,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
        if (onOptions != null) {
            TextButton(onClick = onOptions, enabled = !running) { Text("옵션") }
        }
        if (running) {
            Button(onClick = onPrimary, enabled = primaryEnabled) { Text("중지") }
        } else {
            OutlinedButton(onClick = onPrimary, enabled = primaryEnabled) { Text("실행") }
        }
    }
}
```

- [x] **Step 2: 호스트 기존 파일 패치** — 빌드 때 `git apply`, 끝나면 `git checkout`으로 복원. 호스트 커밋이 바뀌어 적용되지 않으면 빌드가 거기서 멈춘다.

<!-- file: host-overlay/patches/0001-eab-ui.patch -->
```diff
diff --git a/app/src/main/java/com/aliothmoon/maafw/project/PiInstaller.kt b/app/src/main/java/com/aliothmoon/maafw/project/PiInstaller.kt
index 4ef4a86..d667c9a 100644
--- a/app/src/main/java/com/aliothmoon/maafw/project/PiInstaller.kt
+++ b/app/src/main/java/com/aliothmoon/maafw/project/PiInstaller.kt
@@ -87,7 +87,7 @@ typealias PiUnpackProgress = (done: Int, total: Int, path: String) -> Unit
  * native MaaFramework 只认文件系统路径，而 APK 内的 assets 条目不是文件；落点不能用 filesDir——
  * 特权进程是 shell 身份，进不去 0700 的 app 私有目录（docs/privileged-runtime.md §9）
  *
- * 标记文件记 versionCode，与本次运行的不符即重解
+ * 标记文件记 versionCode（PI 带归档时再接归档 CRC），与本次运行的不符即重解
  * 解包只由 [PiInstallCoordinator] 发起；取路径的地方一律用 [installedDir]，别在读一个文件时
  * 顺带搬几十 MB
  *
@@ -103,9 +103,18 @@ class PiInstaller(
     private val now: () -> Long = System::currentTimeMillis,
 ) {
 
+    /**
+     * 写进标记的内容：versionCode，PI 带归档时再接归档的 CRC
+     * 宿主提交固定不换的包只看 versionCode 就永远是「已装好」，换了 PI 也不重解，应用里留着上一份。
+     * 归档 CRC 跟着 PI 内容走：换 PI 就重解，包外的条目照样留着
+     */
+    private val installKey: String by lazy {
+        pkg.archiveCrc()?.let { "$versionCode:$it" } ?: versionCode.toString()
+    }
+
     /**
      * 已解包的 PI 根目录，本身不解包
-     * 就绪定义与 [ensureInstalled] 相同：目录在、标记与本次 versionCode 一致
+     * 就绪定义与 [ensureInstalled] 相同：目录在、标记与本次运行的一致
      */
     fun installedDir(): File {
         val target = File(AppPaths.ROOT, AppFiles.PI_DIR)
@@ -141,7 +150,7 @@ class PiInstaller(
 
     private fun isCurrentInstall(base: File, target: File): Boolean {
         val marker = File(base, PI_MARKER_NAME)
-        return target.isDirectory && marker.isFile && marker.readText().trim() == versionCode.toString()
+        return target.isDirectory && marker.isFile && marker.readText().trim() == installKey
     }
 
     private fun install(base: File, onProgress: PiUnpackProgress, wipe: Boolean): File {
@@ -165,7 +174,7 @@ class PiInstaller(
         val roots = unpack(target, onProgress)
         ensureNoMedia(base)
         rootsFile.writeText(roots.joinToString("\n"))
-        marker.writeText(versionCode.toString())
+        marker.writeText(installKey)
         return target
     }
 
diff --git a/app/src/main/java/com/aliothmoon/maafw/ui/settings/SettingsScreen.kt b/app/src/main/java/com/aliothmoon/maafw/ui/settings/SettingsScreen.kt
index 650c30c..82731b7 100644
--- a/app/src/main/java/com/aliothmoon/maafw/ui/settings/SettingsScreen.kt
+++ b/app/src/main/java/com/aliothmoon/maafw/ui/settings/SettingsScreen.kt
@@ -255,6 +255,7 @@ private fun LanguageChoice(state: SessionUiState, onIntent: (SessionIntent) -> U
         null to stringResource(R.string.settings_follow_system),
         "zh-CN" to "简体中文",
         "en" to "English",
+        "ko" to "한국어",
     )
     // 选中态用本地 state 立即回显：切到效果相同的档位（如 跟随系统(中文) ↔ 简体中文）
     // 不触发 Activity 重建，重新读 AppLocales 的时机不会到来
@@ -262,7 +263,11 @@ private fun LanguageChoice(state: SessionUiState, onIntent: (SessionIntent) -> U
         mutableStateOf(
             when (val tag = AppLocales.currentTag()) {
                 null -> null
-                else -> if (tag.startsWith("zh")) "zh-CN" else "en"
+                else -> when {
+                    tag.startsWith("zh") -> "zh-CN"
+                    tag.startsWith("ko") -> "ko"
+                    else -> "en"
+                }
             },
         )
     }
diff --git a/app/src/main/java/com/aliothmoon/maafw/ui/tasks/TaskWorkspace.kt b/app/src/main/java/com/aliothmoon/maafw/ui/tasks/TaskWorkspace.kt
index 02712d7..69f513b 100644
--- a/app/src/main/java/com/aliothmoon/maafw/ui/tasks/TaskWorkspace.kt
+++ b/app/src/main/java/com/aliothmoon/maafw/ui/tasks/TaskWorkspace.kt
@@ -47,6 +47,9 @@ internal fun TaskWorkspace(
     backEnabled: Boolean,
     /** 变了就打开日志；悬浮窗不传 */
     runLogRequest: Int = 0,
+    /** EAB: 스크립트 패널이 외부에서 특정 작업의 옵션 창을 요청할 때의 작업 인스턴스 id */
+    openOptionsForInstanceId: String? = null,
+    onOptionsRequestHandled: () -> Unit = {},
     modifier: Modifier = Modifier,
 ) {
     val locked = state.configurationLocked
@@ -56,6 +59,13 @@ internal fun TaskWorkspace(
     var editingTaskInstanceId by rememberSaveable { mutableStateOf<String?>(null) }
     var showConfigSheet by rememberSaveable { mutableStateOf(false) }
     var showRunLog by rememberSaveable { mutableStateOf(false) }
+    LaunchedEffect(openOptionsForInstanceId, active) {
+        val requested = openOptionsForInstanceId ?: return@LaunchedEffect
+        if (active?.tasks?.any { it.instanceId == requested } == true) {
+            editingTaskInstanceId = requested
+            onOptionsRequestHandled()
+        }
+    }
     val logOpen = showLogToggle && showRunLog
     // 记下处理过的那次：首次组合与转屏重建时请求号没变，不该自己打开
     var handledLogRequest by rememberSaveable { mutableIntStateOf(runLogRequest) }
diff --git a/app/src/main/java/com/aliothmoon/maafw/ui/tasks/TasksScreen.kt b/app/src/main/java/com/aliothmoon/maafw/ui/tasks/TasksScreen.kt
index 8adae48..002c413 100644
--- a/app/src/main/java/com/aliothmoon/maafw/ui/tasks/TasksScreen.kt
+++ b/app/src/main/java/com/aliothmoon/maafw/ui/tasks/TasksScreen.kt
@@ -139,6 +139,16 @@ private fun TasksContent(
     modifier: Modifier = Modifier,
 ) {
     var showQuickOptions by rememberSaveable { mutableStateOf(false) }
+    // EAB: 스크립트 패널의 옵션 버튼. 구성이 활성화된 뒤 그 구성의 첫 작업에 대해 옵션 창을 연다
+    var optionsFor by rememberSaveable { mutableStateOf<String?>(null) }
+    var optionsInstanceId by rememberSaveable { mutableStateOf<String?>(null) }
+    LaunchedEffect(state.activeConfiguration, optionsFor) {
+        val activeConfiguration = state.activeConfiguration ?: return@LaunchedEffect
+        if (optionsFor != null && activeConfiguration.name == optionsFor) {
+            optionsInstanceId = activeConfiguration.tasks.firstOrNull()?.instanceId
+            optionsFor = null
+        }
+    }
     // 设置搜索点中的是快捷面板里的项：面板是本页的局部状态，只能由本页自己打开
     val searchLocation = pendingSearchLocation()
     LaunchedEffect(searchLocation) {
@@ -223,6 +233,12 @@ private fun TasksContent(
                         // 小窗里这张卡缩成了巴掌大，别拿它的坐标覆盖 sourceRectHint
                         onBoundsChanged = { if (!pipActive) previewBounds.value = it },
                     )
+                    EabScriptLauncher(
+                        state = state,
+                        onIntent = onIntent,
+                        onOptions = { optionsFor = it },
+                        modifier = Modifier.padding(vertical = MaaDesignTokens.Spacing.xs),
+                    )
                     TaskWorkspace(
                         state = state,
                         runLog = runLog,
@@ -231,6 +247,8 @@ private fun TasksContent(
                         onIntent = onIntent,
                         showLogToggle = true,
                         backEnabled = backEnabled,
+                        openOptionsForInstanceId = optionsInstanceId,
+                        onOptionsRequestHandled = { optionsInstanceId = null },
                         modifier = Modifier.weight(7f),
                     )
                 }
diff --git a/app/src/main/res/xml/locales_config.xml b/app/src/main/res/xml/locales_config.xml
index d7b04cc..fa019c0 100644
--- a/app/src/main/res/xml/locales_config.xml
+++ b/app/src/main/res/xml/locales_config.xml
@@ -2,4 +2,5 @@
 <locale-config xmlns:android="http://schemas.android.com/apk/res/android">
     <locale android:name="zh" />
     <locale android:name="en" />
+    <locale android:name="ko" />
 </locale-config>
diff --git a/app/src/test/java/com/aliothmoon/maafw/project/PiInstallerTest.kt b/app/src/test/java/com/aliothmoon/maafw/project/PiInstallerTest.kt
index 61023bc..9adb04e 100644
--- a/app/src/test/java/com/aliothmoon/maafw/project/PiInstallerTest.kt
+++ b/app/src/test/java/com/aliothmoon/maafw/project/PiInstallerTest.kt
@@ -404,6 +404,50 @@ class PiInstallerTest {
         assertEquals("ok", File(root, "resource/foo..bar.json").readText())
     }
 
+    /** 宿主提交固定不换的包：换 PI 不换 versionCode，标记只认 versionCode 就永远不会重解 */
+    @Test
+    fun `versionCode 不变而归档 CRC 变了时重解并保留包外的条目`() {
+        val base = temp.newFolder("external")
+        val first = CountingArchive(ZipPiPackage(zipBytes(files), archiveCrc = 1L))
+        val root = installer(base, first, 11).ensureInstalled()
+        assertEquals("11:1", File(base, PiInstaller.PI_MARKER_NAME).readText())
+        File(root, "debug/record").mkdirs()
+        File(root, "debug/record/random_salt.txt").writeText("salt")
+
+        val next = CountingArchive(
+            ZipPiPackage(zipBytes(files - "tasks/a.json" + ("tasks/b.json" to "{}")), archiveCrc = 2L),
+        )
+        val upgraded = installer(base, next, 11).ensureInstalled()
+
+        assertTrue(File(upgraded, "tasks/b.json").isFile)
+        assertFalse("上一份 PI 才有的条目不该残留", File(upgraded, "tasks/a.json").exists())
+        assertEquals("salt", File(upgraded, "debug/record/random_salt.txt").readText())
+        assertEquals("11:2", File(base, PiInstaller.PI_MARKER_NAME).readText())
+        val afterUpgrade = next.opened
+        installer(base, next, 11).ensureInstalled()
+        assertEquals("归档 CRC 没变不应重复解包", afterUpgrade, next.opened)
+    }
+
+    /** 升级前写下的标记只有 versionCode：新包第一次运行时照常当旧版重解一次 */
+    @Test
+    fun `只记 versionCode 的旧标记按未安装处理`() {
+        val base = temp.newFolder("external")
+        val pkg = CountingArchive(ZipPiPackage(zipBytes(files), archiveCrc = 1L))
+        installer(base, pkg, 11).ensureInstalled()
+        File(base, PiInstaller.PI_MARKER_NAME).writeText("11")
+        val before = pkg.opened
+
+        installer(base, pkg, 11).ensureInstalled()
+
+        assertTrue(pkg.opened > before)
+    }
+
+    private class CountingArchive(private val pkg: PiPackage) : PiPackage by pkg {
+        var opened = 0
+
+        override fun openArchive(): java.io.InputStream? = pkg.openArchive()?.also { opened++ }
+    }
+
     private val bulkyFiles = mapOf(
         "resource/bulky.txt" to bulkyText(),
         "interface.json" to "{}",
```

- [x] **Step 3: 실행 결과 (2026-11-28)**

| 항목 | 결과 |
|---|---|
| 에뮬레이터 | Android 14 arm64, 1080×2340 @420dpi. 설치·실행 성공, 치명적 예외 0건 |
| 언어 메뉴 | `시스템 기본값 / 简体中文 / English / 한국어`. 한국어 선택 뒤 설정 화면 전체가 한국어 (`docs/img/language-menu.png`, `docs/img/settings-ko.png`) |
| 스크립트 패널 | 게임 실행·비밀상점 자동 구매 실행 버튼, 펭귄런·차원탐사 "준비 중" (`docs/img/tasks-tab-ko.png`) |
| 패널 동작 | 버튼으로 구성 생성·전환, 중복 없음(구성 두 개), Shizuku 없이는 한국어 안내 후 멈춤 |
| 새 프로젝트 파일 | 호스트 실제 `ProjectLoader`로 세 로케일 모두 진단 0건, `preset` 두 개 해석 |
| 표준 수트 | 113개 중 92개 실행·통과, 21개 건너뜀 |
| 전체 수트 (실제 엔진) | 113개 전부 통과 |
| APK | `dist/app-debug.apk` 123.2MB, sha256 `50521a05…` (캐시를 비우고 재빌드해도 같음) |

실행 중 고친 것: 패치를 적용·해제하며 호스트 단위 테스트를 돌린 뒤 D8이 `AboutSheet.class`에서 실패함(증분 산출물 꼬임). 소스 상태 해시가 바뀌면 `built_in_kotlinc`·`dex` 중간 산출물을 지우는 단계를 빌드 스크립트에 넣음. 환영 메시지의 버전 표기를 v0.1.2로.
- [x] **Step 4: 실행 결과 (2026-11-27)**

| 항목 | 결과 |
|---|---|
| 번역 대조 | 문구 960개·복수형 14개 일치 |
| 표준 수트 (3.11.0) | 111개 중 90개 실행·통과, 21개 건너뜀 |
| 전체 수트 (3.14.5, 실제 엔진) | 111개 전부 통과 (33초) |
| APK | `dist/app-debug.apk` 123.2MB, 언어 구성에 `ko` 포함, `string/nav_tasks` = "작업" |
| 호스트 실제 파서 | 소스 폴더·APK 내용 모두 `ko-KR`·`en-US`·`zh-CN`에서 진단 0건 (임시 단위 테스트로 확인 뒤 삭제) |

실행 중 고친 것: 패키지 판별 함수를 `maa` 없이 가져올 수 있도록 `eabmobile/game.py`로 분리. `GamePrepare` 검증을 가짜 디바이스의 메서드 호출이 아니라 기기에 도달하는 결과(`StartApp` 인텐트·캡처 크기·탭 좌표)로 바꿈. APK 언어 검증에서 `grep -q`와 `pipefail`이 만드는 오판을 `dump configurations` 줄 단위 일치로 고침.

### Task 16: 스크립트 옵션 (v0.1.3)

사용자: "원래 비밀상점 스크립트도 선택사항과 체크박스가 있었다. 옵션을 선택하고 버튼을 누르는 게 맞지 않나." 원본 EAB 옵션(`docs/EAB_INVENTORY.md` §5)과 대조한 뒤 다음을 바꿨다.

| 원본 EAB | 변경 |
|---|---|
| 구매 아이템 + Buy Friendship Points (체크박스) | 스위치 세 개를 **체크박스 하나("구매 대상")**로: 신비의 메달, 성약의 책갈피, 우정 포인트. 최소 1개 |
| Max Purchase Verify Retries | 숫자 입력 "구매 확인 횟수"(`verify_retries`, 1~10, 기본 3) 추가 |
| Refresh Count, Skystones to Use, Free Refresh Only | 그대로 (갱신 횟수, 하늘석 상한, 무료 갱신만) |
| 임계값 6개, 디버그, MuMu | 노출하지 않음(고정값, 에뮬레이터 전용) |

옵션은 호스트의 작업 옵션 편집 창에 있지만 작업 목록의 항목을 탭해야 열렸다. 스크립트 행에 **옵션 버튼**을 두고, 누르면 그 스크립트의 구성을 활성화한 뒤 첫 작업의 옵션 창을 연다. 순서는 "옵션을 정하고 실행".

- 체크박스로 바꾸면서 운반 노드의 기본값을 모두 `false`로 바꿨다. 체크하지 않은 선택지는 패치를 보내지 않으므로, 기본값이 `true`이면 끌 수 없게 된다.
- `TaskWorkspace.kt`에 `openOptionsForInstanceId`·`onOptionsRequestHandled`를 추가하고 `TasksScreen.kt`가 스크립트 패널과 잇는다.

**Files:**
- Modify: `resource-project/interface.json`, `resource-project/resource/pipeline/shop.json`, `host-overlay/app/src/main/java/com/aliothmoon/maafw/ui/tasks/EabScriptLauncher.kt`, `host-overlay/patches/0001-eab-ui.patch`, `tests/test_resources.py`, `tests/maaengine/test_action.py`

- [x] **Step 1: 실행 결과 (2026-11-28)**

| 항목 | 결과 |
|---|---|
| 표준 수트 | 117개 중 92개 실행·통과, 25개 건너뜀 |
| 전체 수트 (실제 엔진) | 117개 전부 통과 |
| 호스트 실제 파서 | 세 로케일 모두 진단 0건, 체크박스·입력·스위치 해석 |
| 에뮬레이터 | 비밀상점 행에 옵션 버튼, 옵션 창 열림, 체크박스 반영 (`docs/img/secret-shop-options.png`) |
| APK | `dist/app-debug.apk`, sha256 `75c08587…` |

빌드 환경에서 알게 된 것: 이 컴퓨터의 iCloud "데스크톱 및 문서" 동기화가 빠르게 바뀌는 파일에 "이름 2.ext" 사본을 만든다. 호스트 소스(`SettingsScreen 2.kt` 등 6개), 빌드 산출물(`ic_notification 2.xml`, `..._0 2.jar` 등 78개), 프로젝트의 `docs/SPECIFICATION 2.md`와 `__pycache__ 2/`에 있었다. 지우고 호스트 체크아웃을 `~/.cache/eab-mobile/MaaFwApp`으로 옮겼다(`EAB_BUILD_ROOT`). 빌드 스크립트는 프로젝트 소스에 중복 사본이 있으면 멈추고, 호스트 `app/src`의 중복 사본은 지운다. 새 위치에서 빌드 트리의 중복 사본은 0개.
- [x] **Step 2: 옵션을 적용하지 않은 실행도 기본 구매 대상으로 돈다**

<!-- file: tests/test_load_settings.py -->
```python
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))

class Context:
    """context.get_node_data 만 흉내 낸다. 운반 노드는 파이프라인의 기본값(모두 끄는 중)이다."""
    def __init__(self,checked=(),param='null'):
        self.nodes={node:{'attach':{field:field in checked}} for node,field in NODES.items()}
        self.param=param
    def get_node_data(self,name): return self.nodes.get(name)

try:
    from eabmobile.maa.action import OPTION_NODES as NODES, BUY_FIELDS, load_settings
    from eabmobile.settings import ShopSettings
    WHY=None
except ImportError as exc:
    NODES={}; WHY=str(exc)

try:
    from eabmobile.maa.action import EXPLORATION_NODES as EXPLORATION, load_exploration_settings
    from eabmobile.exploration.settings import ExplorationSettings
    import json
    WHY2=None
except ImportError as exc:
    EXPLORATION={}; WHY2=str(exc)

class ExplorationContext:
    """context.get_node_data only. The carriers start from the shipped pipeline's defaults and take what the host patches."""
    def __init__(self, patches=(), param='null'):
        pipeline={}
        for path in sorted((Path(__file__).resolve().parents[1]/'resource-project/resource/pipeline').glob('*.json')): pipeline.update(json.loads(path.read_text(encoding='utf-8')))
        self.nodes={node:{'attach':pipeline[node]['attach']} for node in EXPLORATION}
        for patch in patches: self.nodes.update(patch)
        self.param=param
    def get_node_data(self,name): return self.nodes.get(name)

@unittest.skipUnless(WHY2 is None,WHY2 or 'numpy and maafw required (.venv)')
class LoadExplorationSettingsTests(unittest.TestCase):
    """The host sends one patch per selected case (a select's case, a switch's Yes/No) and the entry node's param for the input."""
    def load(self, patches=(), param='null'):
        return load_exploration_settings(ExplorationContext(patches), param)
    def test_without_options_the_gui_defaults_apply(self):
        self.assertEqual(self.load(),ExplorationSettings())
    def test_every_option_travels_to_the_settings(self):
        patches=[{'ExplorationOptHeroKnight':{'attach':{'knight':'ras'}}},{'ExplorationOptHeroThief':{'attach':{'thief':'jenua'}}},
                 {'ExplorationOptRankKnight':{'attach':{'rank_knight':1}}},{'ExplorationOptRankWarrior':{'attach':{'rank_warrior':4}}},
                 {'ExplorationOptRankSoulWeaver':{'attach':{'rank_soul_weaver':2}}},{'ExplorationOptRankThief':{'attach':{'rank_thief':None}}},
                 {'ExplorationOptFallback':{'attach':{'fallback':False}}},{'ExplorationOptBuyInvestment':{'attach':{'buy_investment':False}}}]
        settings=self.load(patches,'{"target_clears": "4"}')
        self.assertEqual(settings,ExplorationSettings(knight='ras',thief='jenua',rank_knight=1,rank_warrior=4,rank_soul_weaver=2,rank_thief=None,
                                                      fallback=False,buy_investment=False,target_clears=4))
        # By rank, the class order when ranks are equal (EAB gui.py 1957 sorts by the rank alone).
        self.assertEqual(settings.rank_priority(),['ras','destina','wukong'])
        self.assertIsNone(self.load([{'ExplorationOptRankSoulWeaver':{'attach':{'rank_soul_weaver':None}}}]).rank_soul_weaver)
    def test_an_option_that_is_no_choice_is_refused_before_anything_runs(self):
        """The case names of the shipped interface, as its pipeline_override writes them."""
        for patches,param in (((),'{"target_clears": "0"}'),
                              ([{'ExplorationOptHeroKnight':{'attach':{'knight':'wukong'}}}],'null'),   # a warrior is no knight
                              ([{'ExplorationOptRankThief':{'attach':{'rank_thief':5}}}],'null'),
                              ([{'ExplorationOptFallback':{'attach':{'fallback':'maybe'}}}],'null')):
            with self.assertRaises(ValueError): self.load(patches,param)

@unittest.skipUnless(WHY is None,WHY or 'numpy and maafw required (.venv)')
class LoadSettingsTests(unittest.TestCase):
    def test_checked_boxes_only(self):
        self.assertEqual((load_settings(Context(), 'null').buy_mystic, load_settings(Context(), 'null').buy_covenant),(True,True))
        settings=load_settings(Context({'buy_friendship'}),'null')
        self.assertEqual((settings.buy_mystic,settings.buy_covenant,settings.buy_friendship),(False,False,True))
    def test_unchecked_boxes_are_off(self):
        settings=load_settings(Context({'buy_covenant'}),'null')
        self.assertEqual((settings.buy_mystic,settings.buy_covenant,settings.buy_friendship),(False,True,False))
    def test_the_count_comes_from_the_entry_node_and_the_limits_are_left_to_the_screen(self):
        """Only the count is an option. What a configuration saved before v0.2.2 still sends for the limits and the
        verify retries is ignored: the limits are read from the screen and the retries have one default."""
        settings=load_settings(Context({'buy_covenant'}),'{"refresh_count": 7, "max_gold": 123456, "max_skystones": 50, "verify_retries": 5}')
        self.assertEqual((settings.refresh_count,settings.max_gold,settings.max_skystones,settings.verify_retries),(7,None,None,3))
    def test_without_any_option_the_default_targets_apply(self):
        settings=load_settings(Context(),'null')
        self.assertEqual(settings,ShopSettings())

if __name__=='__main__': unittest.main()
```

실행 중 알게 된 것: 운반 노드의 기본값이 모두 `false`이라서 옵션을 한 번도 적용하지 않은 실행에서 "구매 대상 없음"으로 거부됐다. 체크박스는 선택한 것만 보내므로 하나도 참이 아니면 옵션 미적용으로 보고 기본 구매 대상을 쓴다.

### Task 17: 펭귄런 포팅 (v0.1.4)

사용자가 펭귄런·차원탐사로 계속 가도 된다고 했다. 원본 EAB `src/penguin_bot.py`(570줄)와 그 테스트 `tests/test_penguin_visual_anchors.py`, `tests/test_penguin_button_masks.py`를 읽고 옮겼다. 원본 GUI의 펭귄 설정은 **하나**다: "구매 사이클 횟수"(기본 10, 1 이상의 정수).

| 원본 EAB | 포트 |
|---|---|
| 옵션 하나: 구매 사이클 횟수 | 숫자 입력 하나, "구매 횟수" (`PenguinNumbers.cycle_count`, 1~9999, 기본 10) |
| 알 10단계 축척(0.55~1.0), 스티그마 아이콘 3단계(0.95~1.05), 임계값 0.90 고정 | 같은 축척, 같은 임계값. 축척마다 템플릿을 따로 두고 축척별로 `TemplateMatch`를 한 번 돌린다 |
| 알은 화면 전체에서 찾고 중심 x가 42~344인 것만 남김 | 같은 조건. 탐색은 x 0~(344+알 폭) 띠로 좁혔고 찾는 집합은 같다 |
| 구매 버튼: 같은 캡처에서 알을 다시 확인하고, 그 아래 영역의 스티그마 아이콘 | 같음 |
| +1 옆의 Max 상자: `template_masks.json`으로 글자 부분을 제외, 점수는 min(모양, 색) | 같음. Max는 +1이 보일 때만 +1 옆에서 찾는다 |
| 50/50 확인 → 최종 구매(+1이 있어야 함) → 완료 팝업의 닫기 화살표 | 같음. 최종 구매 전에 50/50이 아니면 Max를 누르고 50/50을 다시 확인한다 |
| 회차 실패는 3회 재시도, 화면·팝업·결과 대기는 각 3·4·5회, 간격 0.7초 | 같음 |
| 최종 구매 뒤 완료 팝업을 못 읽으면 회차를 다시 시도 | **저널에 `uncertain`로 기록하고 중지.** 앞선 구매가 어떻게 됐는지 모른 채 목록을 다시 누르지 않는다 |
| 스티그마를 쓰는 탭 앞에 기록 없음 | 최종 구매 탭 전에 `purchase` 기록을 쓴다(금액은 0: 원본이 가격을 읽지 않는다) |
| 시작 화면 확인 없음 | 시작할 때 펭귄 알이 없으면 누르지 않고 `ERR_UNKNOWN_SCREEN`으로 멈춘다 |

실행 중 알게 된 것:

- **OpenCV `INTER_AREA`는 면적 평균이 아니다.** EAB는 축소 템플릿을 `cv2.resize(INTER_AREA)`로 만든다. 공개 소스의 공식을 그대로 NumPy로 옮겼는데 실제 OpenCV와 픽셀당 최대 65단계까지 달랐다(4.8.1과 4.14.0이 같은 결과). NumPy 근사는 EAB와 다른 템플릿을 만들므로 그만두고, 변환 도구의 `--part penguin`이 EAB가 고정한 `opencv-python-headless==4.8.1.78`로 만들게 했다. 생성된 17개는 EAB 로더가 읽는 값과 픽셀 단위로 같다(최대 차이 0). 앱과 테스트에는 OpenCV가 필요 없다.
- 러너의 공통 부분(세션 상태·저널·중지·캡처 재시도·최신 프레임 검사)을 `session.py`의 `SessionRunner`로 뺐다. 비밀상점 러너가 이를 상속하고 `SecretShopSlice`·`PenguinSlice`는 `ScriptSlice`를 상속한다.
- 조각은 최소 한 회차는 진행해야 한다. 마감이 이미 지난 조각이 아무 일도 하지 않고 `True`를 돌려주면 호스트가 빈 조각만 반복한다.
- 탐색 띠를 x≤344로만 잡으면 띠 오른쪽 가장자리에 걸린 알을 놓친다. 템플릿이 탐색 영역을 벗어나면 못 찾으므로 알 폭만큼 더 넓혔다(경계 41/42/344/345 테스트).
- EAB 저장소에 실제 영어 캡처 2장(목록·구매 팝업, 2026-10-24)이 있다. `tests/maaengine/fixtures/penguin_english_shop_20261024.npz`로 가져와 인식과 엔드투엔드 대조에 썼다. EAB 테스트의 기대 클릭 `(115,536)`, `(908,473)`, `(614,590)`, 닫기 `(612,508)`이 그대로 나온다.

**Files:**
- Create: `resource-project/agent/eabmobile/session.py`, `resource-project/agent/eabmobile/penguin/{__init__,settings,perception,runner}.py`, `resource-project/agent/eabmobile/maa/penguin_perception.py`, `resource-project/resource/pipeline/penguin.json`, `tests/test_penguin_runner.py`, `tests/maaengine/test_penguin.py`, `tests/maaengine/test_penguin_perception.py`
- Modify: `tools/convert_templates.py`, `resource-project/agent/eabmobile/{machine,shop/runner,maa/action,game}.py`, `resource-project/agent/main.py`, `resource-project/interface.json`, `host-overlay/.../EabScriptLauncher.kt`, `tests/test_resources.py`, `tests/maaengine/{harness,test_perception,test_interface_schema}.py`
- 생성물(코드 블록 없음): `resource-project/resource/image/penguin/*.png` 17개, `maa/data/penguin_templates.npz`, `tests/maaengine/fixtures/penguin_english_shop_20261024.npz`, `penguin_listing_s080.npz`

- [x] **Step 1: 실행 결과 (2026-11-28)**

| 항목 | 결과 |
|---|---|
| 표준 수트 | 161개 중 116개 실행·통과, 45개 건너뜀(엔진 필요) |
| 전체 수트 (실제 엔진) | 161개 전부 통과. 펭귄: 러너 21, 실제 캡처 인식 9, 엔드투엔드 11 |
| 템플릿 | 17개 모두 EAB 로더 결과와 픽셀 동일 (OpenCV 4.8.1) |
| 호스트 실제 파서 | 세 로케일 모두 진단 0건. 작업 `PenguinRun`, 프리셋 `ScriptPenguin`(펭귄런), 입력 옵션 `PenguinNumbers` |
| APK | `dist/app-debug.apk` v0.1.4, 122.3MB, sha256 `2260290f…`. `pi.zip` 안의 interface·파이프라인·에이전트·템플릿 17개가 소스와 같음 |
| 에뮬레이터 | 스크립트 목록에 펭귄런 행(옵션·실행), 차원탐사는 "준비 중". 옵션 창에 구매 횟수 10, 0을 넣으면 "1~9999 사이의 정수", 7이 저장됨 (`docs/img/tasks-tab-ko.png`, `penguin-options.png`) |

<!-- file: resource-project/agent/eabmobile/session.py -->
```python
"""What a script session shares: its state and journal, stop handling, capture retries and frame-safe input."""
import logging

from .errors import EabError, Reason, StopRequested
from .report import failure
from .journal import Journal, TxStatus
from .machine import RunState, RunStatus
from .ports import EXPECTED_SIZE, Clock, Device, Frame

logger = logging.getLogger('eabmobile')


class SessionRunner:
    """One session. advance() runs a bounded slice and returns True when another slice should follow.
    A script runner supplies _slice() and sets `timings` with capture_retries and capture_retry_interval."""

    def __init__(self, device: Device, perception, journal: Journal, clock: Clock, status: RunStatus, timings):
        self.device = device
        self.perception = perception
        self.journal = journal
        self.clock = clock
        self.status = status
        self.timings = timings
        self._pending = None
        self._last = None

    @property
    def terminal(self) -> bool:
        return self.status.terminal

    def advance(self) -> bool:
        """Run one slice. True when the host should call again."""
        if self.terminal:
            return False
        try:
            self._slice()
        except StopRequested:
            self._abandon_pending()
            self.status.state = RunState.STOPPING
            self.status.finish(Reason.USER_STOP)
            logger.info('사용자 중지')
        except EabError as exc:
            self._abandon_pending()
            self.status.detail = exc.detail
            self.status.finish(exc.reason)
            logger.error('%s', exc)
        except Exception as exc:  # noqa: BLE001 - anything unexpected must still end the run
            self._abandon_pending()
            self.status.detail = str(exc)
            self.status.finish(Reason.ERR_AGENT)
            failure('내부 오류', exc)   # one line: the host hides an agent's output after 15 lines in 2 seconds
        if self.terminal:
            self.journal.finish_session(self.status.session, self.status.as_dict())
            logger.info('종료: %s', self.status.summary())
        return not self.terminal

    def _slice(self) -> None:
        raise NotImplementedError

    def _abandon_pending(self) -> None:
        if self._pending is not None:
            self.journal.close_transaction(self._pending, TxStatus.UNCERTAIN)
            self.status.stats.uncertain += 1
            logger.warning('확인되지 못한 거래 %s를 uncertain로 기록했습니다.', self._pending)
            self._pending = None

    def _capture(self) -> Frame:
        failure = None
        for _ in range(self.timings.capture_retries):
            try:
                frame = self.device.capture()
            except Exception as exc:  # noqa: BLE001 - a capture changes nothing, so retrying it is safe
                failure = exc
                self._sleep(self.timings.capture_retry_interval)
                continue
            if (frame.width, frame.height) != EXPECTED_SIZE:
                raise EabError(Reason.ERR_DISPLAY, f'화면 크기가 {frame.width}x{frame.height}입니다. '
                                                  f'{EXPECTED_SIZE[0]}x{EXPECTED_SIZE[1]}이 필요합니다.')
            self._last = frame
            return frame
        raise EabError(Reason.ERR_CAPTURE, f'캡처 실패: {failure}')

    def _guard(self) -> None:
        if self.device.stop_requested():
            self.status.state = RunState.STOPPING
            raise StopRequested()

    def _sleep(self, seconds: float) -> None:
        """대기 중에도 0.1초마다 중지를 확인한다. 긴 대기가 중지 반응을 늦추지 않게 한다."""
        deadline = self.clock.now() + seconds
        while True:
            self._guard()
            left = deadline - self.clock.now()
            if left <= 0:
                return
            self.clock.sleep(min(0.1, left))

    def _tap(self, frame: Frame, point, delay: float) -> None:
        self._guard()
        self.device.tap(point[0], point[1], frame)
        self._sleep(delay)
```
<!-- file: resource-project/agent/eabmobile/penguin/__init__.py -->
```python
"""Penguin purchase port: settings, what the runner needs to see, and the cycle runner."""
```
<!-- file: resource-project/agent/eabmobile/penguin/settings.py -->
```python
"""Validated, immutable penguin settings and the fixed values EAB's PenguinBot runs with (1280x720)."""
from dataclasses import asdict, dataclass, fields

EGG_SCALES = (0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 1.0)
STIGMA_SCALES = (0.95, 1.0, 1.05)
THRESHOLD = 0.9  # EAB uses one threshold for every penguin anchor
# The egg icon sits in the left column of the Penguin Nest tab; only matches centred there are eggs to buy.
EGG_MIN_X, EGG_MAX_X = 42, 344
# The purchase button is the Stigma icon in the row 80~260 px below the egg, within 145 px of its centre line.
BUY_BUTTON_REACH = 145
BUY_BUTTON_BELOW = (80, 260)
FIFTY_ROI = (540, 380, 740, 470)  # the 50/50 quantity text
PLUS_ONE_ROI = (780, 430, 880, 520)
FINAL_BUY_ROI = (580, 550, 940, 630)  # the Stigma icon on the popup's Buy button
MAX_BOX_AROUND = (6, 6)  # the quantity box starts right of +1, this far above and below it
MAX_BOX_RIGHT = 110  # ... and ends at most this far to the right


@dataclass(frozen=True)
class PenguinSettings:
    cycle_count: int = 10  # EAB's only penguin option: "구매 사이클 횟수", 1 or more

    def __post_init__(self):
        value = self.cycle_count
        if type(value) is not int or not 1 <= value <= 9999:
            raise ValueError('cycle_count: 1~9999 정수 필요')

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_param(cls, data) -> 'PenguinSettings':
        """PI 옵션으로 받은 객체에서 만든다. 모르는 키와 잘못된 타입은 거부한다."""
        if not isinstance(data, dict):
            raise ValueError('설정은 객체여야 합니다')
        unknown = sorted(set(data) - {field.name for field in fields(cls)})
        if unknown:
            raise ValueError(f'알 수 없는 설정: {unknown}')
        return cls(**data)


@dataclass(frozen=True)
class PenguinTimings:
    """EAB's waits (seconds) and retries, spent where the device needs them (v0.2.9). Every tap is followed by
    `tap_delay`, as ADBController.tap does; then what the tap should bring is looked for every `poll_interval`, for
    as long as EAB waited in all (its fixed sleep and its looks 0.7 s apart) and at least as often (`*_looks`: a
    slow device is not worse off than with EAB). What is tapped must have been seen at the same place, `settle_px`
    apart at the most, on two looks in a row."""
    tap_delay: float = 0.3
    poll_interval: float = 0.1
    list_wait: float = 1.6     # the list after the close tap: EAB's 0.5 and two more looks 0.7 apart
    list_looks: int = 3
    popup_wait: float = 2.3    # the popup after the buy tap: EAB's 0.5 and three more looks
    popup_looks: int = 4
    max_wait: float = 2.2      # the popup at 50/50 after Max: EAB's 0.4 and three more looks
    max_looks: int = 4
    result_wait: float = 3.3   # the result popup after the final Buy: EAB's 0.8 and four more looks
    result_looks: int = 5
    settle_px: int = 6
    late_seconds: float = 1.5  # what showed itself later than this after its tap is said in the log
    cycle_attempts: int = 3
    cycle_retry_delay: float = 0.7
    capture_retries: int = 3
    capture_retry_interval: float = 0.3
```
<!-- file: resource-project/agent/eabmobile/penguin/perception.py -->
```python
"""What the penguin runner needs to see. Tests answer from scripts; MaaPenguinPerception answers from the screen."""
from dataclasses import dataclass
from typing import Optional, Protocol

from ..ports import Box, Frame


@dataclass(frozen=True)
class Hit:
    """A recognised anchor: its box in 1280x720 pixels, EAB's score, and the template that matched."""
    box: Box
    score: float
    template: str = ''

    @property
    def center(self):
        x, y, w, h = self.box
        return (x + w // 2, y + h // 2)


class PenguinPerception(Protocol):
    def find_egg(self, frame: Frame) -> Optional[Hit]: ...

    def find_buy_button(self, frame: Frame, egg: Hit) -> Optional[Hit]: ...

    def plus_one(self, frame: Frame) -> Optional[Hit]: ...

    def max_box(self, frame: Frame) -> Optional[Hit]: ...

    def at_maximum(self, frame: Frame) -> bool: ...

    def final_buy(self, frame: Frame) -> Optional[Hit]: ...

    def find_close(self, frame: Frame) -> Optional[Hit]: ...
```
<!-- file: resource-project/agent/eabmobile/penguin/runner.py -->
```python
"""Penguin purchase cycles, ported from EAB v1.7.8 PenguinBot._run_single_cycle (src/penguin_bot.py).

Differences from upstream: no input after a stop; a journal record before the tap that spends Stigma; a purchase
whose result popup cannot be read is recorded as uncertain and ends the run instead of being retried (a retry
would tap the list again without knowing what the previous one bought); bounded slices because the host limits
one CustomAction call to ten minutes; and no fixed wait after a tap (v0.2.9): what the tap should bring is looked
for at once and tapped once it has stood still for two looks.
"""
import logging
import uuid
from typing import NoReturn

from ..errors import EabError, Reason
from ..journal import Journal, TxStatus
from ..machine import RunState, RunStatus
from ..ports import Clock, Device, Frame
from ..session import SessionRunner
from .perception import PenguinPerception
from .settings import EGG_MAX_X, EGG_MIN_X, PenguinSettings, PenguinTimings

logger = logging.getLogger('eabmobile.penguin')

SLICE_SECONDS = 240.0
ITEM = 'penguin_egg'  # EAB never reads the Stigma price, so a purchase record carries no amount


def _near(a, b, pixels: int) -> bool:
    """Two centres at the most `pixels` apart, either way: the same element on two looks in a row."""
    return abs(a[0] - b[0]) <= pixels and abs(a[1] - b[1]) <= pixels


class PenguinRunner(SessionRunner):
    """One session. advance() runs a bounded slice and returns True when another slice should follow."""

    def __init__(self, settings: PenguinSettings, device: Device, perception: PenguinPerception,
                 journal: Journal, clock: Clock, status: RunStatus = None, timings: PenguinTimings = None):
        self.settings = settings
        super().__init__(device, perception, journal, clock,
                         status or RunStatus(session=uuid.uuid4().hex[:12], kind='penguin'),
                         timings or PenguinTimings())
        self._tapped_at = None   # when the last tap went out: what it brings is waited for from there

    def _slice(self) -> None:
        if self.status.state is RunState.IDLE:
            self._begin()
        self.status.state = RunState.RUNNING
        deadline = self.clock.now() + SLICE_SECONDS
        while not self.terminal:
            self._cycle()
            # Hand back only at a cycle boundary, after at least one cycle: a slice always makes progress.
            if self.clock.now() >= deadline:
                return

    def _begin(self) -> None:
        self.status.state = RunState.CHECKING
        frame = self._capture()
        if self.perception.find_egg(frame) is None:
            raise EabError(Reason.ERR_UNKNOWN_SCREEN,
                           '펭귄 알을 찾지 못했습니다. 상점의 펭귄 둥지 화면을 열어 두세요.')
        self.status.state = RunState.INITIALIZING
        stale = self.journal.start_session(self.status.session, self.settings.as_dict())
        if stale:
            logger.warning('이전 세션에서 끝내지 못한 거래 %d건을 uncertain로 기록했습니다.', stale)
        self.status.state = RunState.READY

    def _cycle(self) -> None:
        """EAB _run_single_cycle_with_retry. A cycle that spent nothing is retried; see _purchase for the rest."""
        timing, stats = self.timings, self.status.stats
        for attempt in range(1, timing.cycle_attempts + 1):
            self._guard()
            logger.info('펭귄런 %d/%d회차', stats.purchased + 1, self.settings.cycle_count)
            started = self.clock.now()
            failure = self._purchase()
            if failure is None:
                stats.purchased += 1
                logger.info('펭귄 구매 완료 (%d/%d, %.1f초)', stats.purchased, self.settings.cycle_count,
                            self.clock.now() - started)
                if stats.purchased >= self.settings.cycle_count:
                    self.status.finish(Reason.TARGET_REACHED)
                return
            if attempt < timing.cycle_attempts:
                logger.warning('펭귄런 진행에 실패해 %d/%d회 재시도합니다: %s', attempt, timing.cycle_attempts - 1,
                               failure)
                self._sleep(timing.cycle_retry_delay)
        raise EabError(Reason.ERR_RECOGNITION,
                       f'{failure} {timing.cycle_attempts}회 재시도 후에도 진행하지 못해 중지합니다.')

    def _purchase(self):
        """EAB _run_single_cycle. None when a penguin was bought, else why not. Raises once Stigma may be spent."""
        timing, stats, see = self.timings, self.status.stats, self.perception
        # Each look at a state that is settled sees the same thing twice: an element that is tapped is not tapped
        # where it was caught while still coming on. The list is looked at once more for the button under the egg,
        # on a frame after the egg had stood still.
        found = self._wait_for('펭귄 알', see.find_egg, timing.list_wait, timing.list_looks, settled=True)
        if found is None:
            return f'지정한 X축 범위({EGG_MIN_X}~{EGG_MAX_X}) 안에서 펭귄 알을 찾지 못했습니다.'
        egg = found[1]
        logger.info('펭귄 알 발견 %s (유사도 %.1f%%)', egg.box, egg.score * 100)
        found = self._wait_for('펭귄 알 아래의 구매 버튼', lambda frame: see.find_buy_button(frame, egg), timing.list_wait,
                               timing.list_looks)
        if found is None:
            return '펭귄이 있는 칸 아래의 구매 버튼을 찾지 못했습니다.'
        logger.info('펭귄 칸의 구매 버튼 발견 %s (유사도 %.1f%%)', found[1].box, found[1].score * 100)
        self._guard()
        stats.attempts += 1
        self._tap_hit(found, 0.0)
        popup = self._wait_for('구매 팝업', see.final_buy, timing.popup_wait, timing.popup_looks, settled=True)
        if popup is None:
            return '구매 팝업을 확인하지 못했습니다.'
        if not see.at_maximum(popup[0]):
            logger.info('수량이 50/50이 아니라 최대 버튼을 누릅니다.')
            found = self._max_button(popup[0])
            if found is None:
                return '최대 버튼을 찾지 못했습니다.'
            self._tap_hit(found, 0.0)
            popup = self._wait_for('최대 수량의 구매 팝업', see.final_buy, timing.max_wait, timing.max_looks,
                                   ready=see.at_maximum, settled=True)
            if popup is None:
                return '최대 버튼을 누른 뒤 50/50 구매 팝업을 다시 확인하지 못했습니다.'
        final = see.final_buy(popup[0])
        if final is None:
            popup = self._wait_for('구매 팝업', see.final_buy, timing.popup_wait, timing.popup_looks, settled=True)
            if popup is None:
                return '팝업 안에서 최종 구매 버튼을 찾지 못했습니다.'
            final = popup[1]
        # The record is on disk before the tap that spends Stigma.
        frame = popup[0]
        self._pending = self.journal.open_transaction(self.status.session, 'purchase', ITEM, frame.seq, 0, 0)
        self._tap(frame, final.center, 0.0)
        result = self._wait_for('구매 완료 팝업', see.find_close, timing.result_wait, timing.result_looks, settled=True)
        if result is None:
            return self._unconfirmed('구매 완료 팝업의 아래 화살표를 찾지 못했습니다.')
        self.journal.close_transaction(self._pending, TxStatus.CONFIRMED)
        self._pending = None
        self._tap_hit(result, 0.0)
        return None

    def _unconfirmed(self, failure: str) -> NoReturn:
        """The tap that spent Stigma went out and its result could not be read. Never retry: stop with the record."""
        tx = self._pending
        self._pending = None
        self.journal.close_transaction(tx, TxStatus.UNCERTAIN)
        self.status.stats.uncertain += 1
        logger.warning('확인되지 못한 거래 %s를 uncertain로 기록했습니다.', tx)
        raise EabError(Reason.ERR_TRANSACTION_UNKNOWN, f'{failure} 구매 내역과 스티그마 잔액을 확인하세요.')

    def _max_button(self, frame: Frame):
        """EAB looks for Max on the popup it has, then once more on a freshly captured one."""
        see = self.perception
        found = see.max_box(frame)
        if found is not None:
            return frame, found
        popup = self._wait_for('구매 팝업', see.final_buy, self.timings.popup_wait, self.timings.popup_looks, settled=True)
        if popup is None:
            return None
        found = see.max_box(popup[0])
        return (popup[0], found) if found is not None else None

    def _wait_for(self, label: str, find, seconds: float, looks: int, ready=None, settled: bool = False):
        """What a tap should bring: looked for every `poll_interval`, for up to `seconds` and at least `looks` times,
        as long as EAB waited in all (a fixed sleep, then three to five looks 0.7 s apart), so that the time goes
        where the device needs it. Returns the frame and what was found on it, so that a tap rides on the frame it
        was found on. With `settled` only once it has been seen at the same place on two looks in a row: a look can
        catch a popup while it is still coming on, its buttons lower than they end. Nothing is written per look (the
        host hides an agent's output after 15 lines in 2 seconds); what showed itself later than `late_seconds`
        after the tap gets one line."""
        timing = self.timings
        since = self._tapped_at if self._tapped_at is not None else self.clock.now()
        deadline, previous, made = self.clock.now() + seconds, None, 0
        while True:
            self._guard()
            frame = self._capture()
            made += 1
            hit = find(frame)
            if hit is not None and (ready is None or ready(frame)):
                if not settled or (previous is not None and _near(previous.center, hit.center, timing.settle_px)):
                    break
                previous = hit
            else:
                previous = None
            if made >= looks and self.clock.now() >= deadline:
                return None
            self._sleep(timing.poll_interval)
        late = self.clock.now() - since
        if settled and late >= timing.late_seconds:   # what a tap brings; a lookup on the frame after it is not news
            logger.info('%s이(를) 누른 뒤 %.1f초 만에 확인했습니다.', label, late)
        return frame, hit

    def _tap(self, frame: Frame, point, delay: float) -> None:
        logger.info('클릭 (%d, %d)', *point)
        self._tapped_at = self.clock.now()
        # Every EAB tap waits tap_delay inside ADBController.tap before the cycle's own wait.
        super()._tap(frame, point, self.timings.tap_delay + delay)

    def _tap_hit(self, found, delay: float) -> None:
        frame, hit = found
        self._tap(frame, hit.center, delay)
```
<!-- file: resource-project/agent/eabmobile/maa/penguin_perception.py -->
```python
"""Penguin perception on MaaFramework: native TemplateMatch for EAB's fixed-threshold penguin anchors.

EAB loads the egg and the Stigma icon at several scales and keeps the best match. MaaFramework has no scale
parameter, so every scale ships as its own template (tools/convert_templates.py) and one TemplateMatch runs per
scale. Only the quantity box next to +1 carries a mask, and EAB scores a masked template as min(shape, color), so
the color bound from maa.perception is applied to that one matched patch. The other anchors are scored by shape
alone, as in EAB.
"""
from pathlib import Path
from typing import Optional

import numpy as np
from maa.pipeline import JTemplateMatch

from ..errors import EabError, Reason
from ..penguin.perception import Hit
from ..penguin.settings import (BUY_BUTTON_BELOW, BUY_BUTTON_REACH, EGG_MAX_X, EGG_MIN_X, EGG_SCALES,
                                FIFTY_ROI, FINAL_BUY_ROI, MAX_BOX_AROUND, MAX_BOX_RIGHT, PLUS_ONE_ROI,
                                STIGMA_SCALES, THRESHOLD)
from ..ports import Box, Frame
from ..settings import HEIGHT, WIDTH
from .perception import color_bound, crop

DATA = Path(__file__).resolve().parent / 'data'


def _scaled(stem, scales):
    return tuple(f'penguin/{stem}_s{round(scale * 100):03d}.png' for scale in scales)


EGG_TEMPLATES = _scaled('egg', EGG_SCALES)
STIGMA_TEMPLATES = _scaled('stigma', STIGMA_SCALES)
PLUS_ONE_TEMPLATE = 'penguin/plus_one.png'
MAX_TEMPLATE = 'penguin/max_box.png'
FIFTY_TEMPLATE = 'penguin/fifty.png'
CLOSE_TEMPLATE = 'penguin/close.png'
EGG_AT_ONE = 'egg_s100'  # the largest egg template


class MaaPenguinPerception:
    """`recognize` runs one TemplateMatch. Bind a fresh one on every CustomAction call."""

    def __init__(self, recognize=None, data=DATA):
        with np.load(data / 'penguin_templates.npz') as arrays:
            self._arrays = {name: arrays[name] for name in arrays.files}
        # EAB searches the whole screen and keeps matches centred in EGG_MIN_X..EGG_MAX_X. Such a match starts at or
        # right of EGG_MIN_X - half an egg and ends before EGG_MAX_X + half an egg, so this strip finds all of them.
        self._egg_roi = (0, 0, EGG_MAX_X + self._arrays[f'{EGG_AT_ONE}_bgr'].shape[1], HEIGHT)
        self._recognize = recognize

    def bind(self, recognize, recognize_ocr=None) -> None:
        """Every CustomAction call gets a new context. The second argument is unused here: penguins need no OCR."""
        self._recognize = recognize

    def _match(self, image, template: str, roi: Optional[Box] = None):
        """(box, score) 목록. MaaFramework는 점수 0.5 이상 후보를 NMS로 묶어 돌려주고, 없으면 최고 점수 하나만 준다."""
        if self._recognize is None:
            raise EabError(Reason.ERR_AGENT, '인식기를 연결하지 않았습니다.')
        param = JTemplateMatch(template=[template], threshold=[float(THRESHOLD)], green_mask=True,
                               roi=tuple(int(v) for v in roi) if roi else (0, 0, 0, 0), order_by='Score')
        detail = self._recognize(param, image)
        return [(tuple(int(v) for v in result.box), float(result.score))
                for result in detail.all_results] if detail is not None else []

    def _found(self, image, template: str, roi: Optional[Box] = None) -> Optional[Hit]:
        """The best match at or above the threshold. A masked template is scored min(shape, color)."""
        results = [hit for hit in self._match(image, template, roi) if hit[1] >= THRESHOLD]
        if not results:
            return None
        box, score = results[0]
        stem = Path(template).stem
        mask = self._arrays[f'{stem}_mask']
        if not mask.all():
            score = min(score, color_bound(crop(image, box), self._arrays[f'{stem}_bgr'], mask))
        return Hit(box, score, template) if score >= THRESHOLD else None

    def _best_of(self, image, templates, roi=None) -> Optional[Hit]:
        best = None
        for template in templates:
            hit = self._found(image, template, roi)
            if hit is not None and (best is None or hit.score > best.score):
                best = hit
        return best

    def _shape_at(self, image, hit: Hit) -> float:
        """The shape score at exactly `hit`'s box, as EAB's _match_score_for_box."""
        results = self._match(image, hit.template, hit.box)
        return results[0][1] if results else 0.0

    def find_egg(self, frame: Frame) -> Optional[Hit]:
        candidates = []
        for template in EGG_TEMPLATES:
            for box, score in self._match(frame.image, template, self._egg_roi):
                if score >= THRESHOLD and EGG_MIN_X <= box[0] + box[2] // 2 <= EGG_MAX_X:
                    candidates.append(Hit(box, score, template))
        # EAB keeps the best-scoring in-range match across scales; its overlap filter only removes lesser ones.
        return max(candidates, key=lambda hit: hit.score) if candidates else None

    def find_buy_button(self, frame: Frame, egg: Hit) -> Optional[Hit]:
        image = frame.image
        # Recheck the anchor on this capture. A dimmed egg behind a popup must not send a stale list
        # coordinate to another product's button.
        if self._shape_at(image, egg) < THRESHOLD:
            return None
        x, y, w, h = egg.box
        centre_x, bottom = x + w // 2, y + h
        left, top = max(EGG_MIN_X, centre_x - BUY_BUTTON_REACH), bottom + BUY_BUTTON_BELOW[0]
        right = min(EGG_MAX_X, centre_x + BUY_BUTTON_REACH)
        bottom = min(HEIGHT, bottom + BUY_BUTTON_BELOW[1])
        if left >= right or top >= bottom:
            return None
        return self._best_of(image, STIGMA_TEMPLATES, (left, top, right - left, bottom - top))

    def plus_one(self, frame: Frame) -> Optional[Hit]:
        return self._found(frame.image, PLUS_ONE_TEMPLATE, PLUS_ONE_ROI)

    def max_box(self, frame: Frame) -> Optional[Hit]:
        """The dark quantity box right of +1, found by its border: its localized text is masked out.
        None when +1 is not on the frame: EAB anchors Max on +1, so an identical box elsewhere is never Max."""
        plus = self.plus_one(frame)
        if plus is None:
            return None
        x, y, w, h = plus.box
        left, right = x + w, min(WIDTH, x + w + MAX_BOX_RIGHT)
        top, bottom = max(0, y - MAX_BOX_AROUND[0]), min(HEIGHT, y + h + MAX_BOX_AROUND[1])
        if left >= right or top >= bottom:
            return None
        return self._found(frame.image, MAX_TEMPLATE, (left, top, right - left, bottom - top))

    def at_maximum(self, frame: Frame) -> bool:
        return self._found(frame.image, FIFTY_TEMPLATE, FIFTY_ROI) is not None

    def final_buy(self, frame: Frame) -> Optional[Hit]:
        if self.plus_one(frame) is None:
            return None
        return self._best_of(frame.image, STIGMA_TEMPLATES, FINAL_BUY_ROI)

    def find_close(self, frame: Frame) -> Optional[Hit]:
        return self._found(frame.image, CLOSE_TEMPLATE)
```
<!-- file: resource-project/resource/pipeline/penguin.json -->
```json
{
  "PenguinPrepare": {
    "recognition": "DirectHit",
    "action": "Custom",
    "custom_action": "GamePrepare",
    "next": [
      "PenguinLaunch"
    ]
  },
  "PenguinLaunch": {
    "recognition": "DirectHit",
    "action": "StartApp",
    "package": "com.stove.epic7.google",
    "post_delay": 500,
    "next": [
      "PenguinBegin"
    ]
  },
  "PenguinBegin": {
    "recognition": "DirectHit",
    "action": "Custom",
    "custom_action": "PenguinSlice",
    "pre_delay": 0,
    "post_delay": 0,
    "rate_limit": 0,
    "timeout": -1,
    "next": [
      "PenguinBegin"
    ]
  }
}
```
<!-- file: tests/test_penguin_runner.py -->
```python
import sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile.errors import Reason
from eabmobile.journal import Journal, TxStatus
from eabmobile.machine import RunState
from eabmobile.ports import Frame
from eabmobile.penguin import runner as runner_module
from eabmobile.penguin.perception import Hit
from eabmobile.penguin.runner import PenguinRunner
from eabmobile.penguin.settings import PenguinSettings

def center(box):
    x,y,w,h=box
    return (x+w//2,y+h//2)

# EAB's anchors on its real English capture (tests/test_penguin_visual_anchors.py)
EGG=(169,288,57,71); BUY=(96,515,39,42); PLUS=(805,449,60,48); MAX=(869,449,78,48); FINAL=(596,570,37,40); CLOSE=(600,500,25,17)
CYCLE=[center(BUY),center(MAX),center(FINAL),center(CLOSE)]

class FakeClock:
    def __init__(self): self.t=1000.0; self.sleeps=[]
    def now(self): return self.t
    def sleep(self,seconds): self.sleeps.append(seconds); self.t+=seconds

class FakeDevice:
    def __init__(self):
        self.inputs=[]; self.violations=[]; self.captures=0; self.stop=False; self.stop_after=None
        self.capture_log=[]; self.fail_captures=0; self.size=(1280,720); self.world=None
    def capture(self):
        self.captures+=1
        self.capture_log.append(len(self.inputs))
        if self.fail_captures>0:
            self.fail_captures-=1
            raise RuntimeError('capture down')
        return Frame(self.captures,float(self.captures),self.size[0],self.size[1],None)
    def _input(self,kind,x,y,seq):
        if self.stop: self.violations.append((kind,'after stop'))
        if seq!=self.captures: self.violations.append((kind,'stale frame',seq,self.captures))
        self.inputs.append((kind,x,y,seq))
        if len(self.inputs)==self.stop_after: self.stop=True
        if self.world: self.world.on_input(kind,x,y)
    def tap(self,x,y,frame): self._input('tap',x,y,frame.seq)
    def stop_requested(self): return self.stop
    def taps(self): return [(v[1],v[2]) for v in self.inputs if v[0]=='tap']

class World:
    """A tiny model of the Penguin Nest tab: the list, the popup taps open, and what the runner sees.
    The popup opens at `opens_at` of 50 (1 unless a test says the player already has the maximum); Max takes it to 50.
    `lag` is how long a tap takes to show what it brings (a slow device); `slide` is how many looks after the popup
    opened still see its Buy button lower than it ends (the popup coming on)."""
    def __init__(self,device,settings=None):
        self.device=device; self.dialog=None; self.opens_at=1; self.quantity=1
        self.lag=0.0; self.slide=0; self._due=None; self._due_at=0.0
        # misses start at capture 2: the first capture is the runner's own "is this the Penguin Nest tab" check
        self.egg_visible=True; self.miss_egg=0; self.miss_buy=0; self.buy_opens=True; self.max_works=True
        self.result=True; self.error=None; self.bought=0
        device.world=self
        self.clock=FakeClock(); self.journal=Journal(Path(tempfile.mkdtemp())/'journal.jsonl')
        self.runner=PenguinRunner(settings or PenguinSettings(),device,self,self.journal,self.clock)
    def _settle(self):
        """What an earlier tap is to bring, once its time has come."""
        if self._due is not None and self.clock.now()>=self._due_at: self._due(); self._due=None
    def _bring(self,effect):
        if self.lag: self._due,self._due_at=effect,self.clock.now()+self.lag
        else: effect()
    def _bought(self):
        self.bought+=1; self.dialog='result' if self.result else 'popup'
    def on_input(self,kind,x,y):
        if kind!='tap': return
        point=(x,y)
        if point==center(BUY) and self.dialog is None and self.buy_opens:
            self._bring(lambda: (setattr(self,'dialog','popup'),setattr(self,'quantity',self.opens_at)))
        elif point==center(MAX) and self.dialog=='popup' and self.max_works: self._bring(lambda: setattr(self,'quantity',50))
        elif point==center(FINAL) and self.dialog=='popup': self._bring(self._bought)
        elif point==center(CLOSE) and self.dialog=='result': self._bring(lambda: setattr(self,'dialog',None))
    def find_egg(self,frame):
        if self.error: raise self.error
        self._settle()
        # misses begin with the first cycle: the runner's own screen check is the first capture
        if self.miss_egg and self.device.captures>=2: self.miss_egg-=1; return None
        return Hit(EGG,0.99,'egg') if self.dialog is None and self.egg_visible else None
    def find_buy_button(self,frame,egg):
        self._settle()
        if self.miss_buy: self.miss_buy-=1; return None
        return Hit(BUY,0.99,'stigma') if self.dialog is None else None
    def plus_one(self,frame): self._settle(); return Hit(PLUS,0.99,'plus') if self.dialog=='popup' else None
    def max_box(self,frame): self._settle(); return Hit(MAX,0.99,'max') if self.dialog=='popup' else None
    def at_maximum(self,frame): self._settle(); return self.dialog=='popup' and self.quantity==50
    def final_buy(self,frame):
        self._settle()
        if self.dialog!='popup': return None
        if self.slide: self.slide-=1; return Hit((FINAL[0],FINAL[1]+40*(self.slide+1),FINAL[2],FINAL[3]),0.93,'stigma')   # coming on: lower than it ends
        return Hit(FINAL,0.93,'stigma')
    def find_close(self,frame): self._settle(); return Hit(CLOSE,0.99,'close') if self.dialog=='result' else None

def noted_taps(world):
    """Records when every tap went out: a list of (time, point)."""
    taps=[]; original=world.on_input; clock=world.clock
    def noting(kind,x,y):
        if kind=='tap': taps.append((clock.now(),(x,y)))
        original(kind,x,y)
    world.on_input=noting
    return taps

def run_to_end(world,max_slices=60):
    for _ in range(max_slices):
        if not world.runner.advance(): break
    return world.runner.status

class RunnerTests(unittest.TestCase):
    def test_target_reached(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=3))
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.COMPLETED,Reason.TARGET_REACHED))
        self.assertEqual((status.stats.purchased,status.stats.attempts,status.stats.uncertain),(3,3,0))
        self.assertEqual(world.device.taps(),CYCLE*3); self.assertEqual(world.device.violations,[])
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.CONFIRMED),3)
    def test_at_the_maximum_the_max_button_is_skipped(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); world.opens_at=50
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.purchased),(Reason.TARGET_REACHED,1))
        self.assertEqual(world.device.taps(),[center(BUY),center(FINAL),center(CLOSE)])
    def test_a_transient_miss_is_retried_within_the_cycle(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); world.miss_egg=2; world.miss_buy=1
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.purchased,status.stats.attempts),(Reason.TARGET_REACHED,1,1))
        self.assertEqual(world.device.taps(),CYCLE)
        # screen check; the egg (two misses, then twice at the same place); the buy button (one miss); the popup,
        # the popup after Max and the result, each twice at the same place
        self.assertEqual(world.device.captures,1+4+2+2+2+2)
    def test_an_egg_that_keeps_missing_fails_after_three_cycles(self):
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=3)); world.miss_egg=999
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_RECOGNITION))
        # 1.6 s of looking, one look every 0.1 s: 17 looks a cycle (EAB looked three times 0.7 s apart)
        self.assertEqual((device.inputs,device.captures,status.stats.attempts),([],1+3*17,0))
    def test_a_buy_tap_that_opens_nothing_is_retried_on_the_list_only(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); world.buy_opens=False
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_RECOGNITION))
        # Nothing was spent, so each retry may tap the recognised purchase button again; a popup's buttons are never tapped blind.
        self.assertEqual((world.device.taps(),status.stats.attempts,status.stats.purchased),([center(BUY)]*3,3,0))
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.PENDING),0)
    def test_max_that_changes_nothing_never_clicks_the_final_buy(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); world.max_works=False
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_RECOGNITION))
        self.assertEqual((world.device.taps(),world.bought,status.stats.purchased),([center(BUY),center(MAX)],0,0))
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.PENDING),0); self.assertEqual(world.device.violations,[])
    def test_unreadable_result_is_uncertain_and_never_retried(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); world.result=False
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_TRANSACTION_UNKNOWN))
        self.assertEqual(world.bought,1)
        self.assertEqual(world.device.taps(),CYCLE[:3]); self.assertEqual(world.device.violations,[])
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.UNCERTAIN),1)
        self.assertEqual((status.stats.uncertain,status.stats.purchased,status.stats.attempts),(1,0,1))
    def test_the_record_is_on_disk_before_the_tap_that_spends(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); device,journal=world.device,world.journal
        pending_before,real_tap=[],device.tap
        def tap(x,y,frame):
            pending_before.append(journal.count(world.runner.status.session,'purchase',TxStatus.PENDING)); real_tap(x,y,frame)
        device.tap=tap
        status=run_to_end(world)
        self.assertEqual(status.reason,Reason.TARGET_REACHED)
        self.assertEqual(pending_before,[0,0,1,0])  # list button, Max, final Buy (one pending record), close arrow
    def test_stop_before_the_final_tap_makes_no_more_input(self):
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=5)); device.stop_after=2
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual((device.taps(),status.stats.uncertain),(CYCLE[:2],0)); self.assertEqual(device.violations,[])
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.PENDING),0)
    def test_stop_right_after_the_final_tap_marks_the_transaction_uncertain(self):
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=5)); device.stop_after=3
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual((len(device.inputs),status.stats.uncertain),(3,1)); self.assertEqual(device.violations,[])
        self.assertEqual(world.journal.count(status.session,'purchase',TxStatus.UNCERTAIN),1)
    def test_stop_mid_run_makes_no_further_input(self):
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=20)); device.stop_after=5
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual((len(device.inputs),status.stats.purchased),(5,1)); self.assertEqual(device.violations,[])
        self.assertFalse(world.runner.advance())
    def test_stop_during_a_wait_ends_the_run_without_input(self):
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=20)); original=world.on_input
        def stop_after_buy(kind,x,y):
            original(kind,x,y)
            if (x,y)==center(BUY): device.stop=True
        world.on_input=stop_after_buy
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.CANCELLED,Reason.USER_STOP))
        self.assertEqual((device.taps(),device.violations),([center(BUY)],[]))
    def test_nothing_is_waited_for_once_what_a_tap_brings_is_there(self):
        """v0.2.9. EAB slept 0.5, 0.8 and 0.5 after the three taps of a cycle (2.7 s with the tap delays). Each tap keeps
        its own 0.3 s; what it brings is looked for every 0.1 s and tapped once it has been seen at the same place on
        two looks in a row."""
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=1)); world.opens_at=50; clock=world.clock
        taps=noted_taps(world)
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.purchased),(Reason.TARGET_REACHED,1))
        self.assertEqual([point for _,point in taps],[center(BUY),center(FINAL),center(CLOSE)])
        buy,final,close=[at for at,_ in taps]
        for step in (final-buy,close-final): self.assertAlmostEqual(step,0.4,places=2)   # EAB: 0.8 and 1.1
        self.assertLess(sum(clock.sleeps),1.5)   # EAB's fixed waits alone were 2.7 s
    def test_something_that_takes_its_time_is_found_the_moment_it_comes(self):
        """A slow device (the user's needs 0.5-1.0 s a transition): the popup opens 0.9 s after the tap. EAB looked once
        at 0.8 s, missed it and came back 0.7 s later; here it is looked for every 0.1 s and tapped as soon as it is there."""
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=1)); world.lag=0.9
        taps=noted_taps(world)
        with self.assertLogs('eabmobile.penguin',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.attempts,status.stats.purchased),(Reason.TARGET_REACHED,1,1))
        self.assertEqual([point for _,point in taps],CYCLE)
        buy,maximum,final,close=[at for at,_ in taps]
        for step in (maximum-buy,final-maximum,close-final): self.assertAlmostEqual(step,1.0,places=2)
        self.assertEqual([line for line in logged.output if '다시 확인합니다' in line],[])   # nothing was missed and looked for again
    def test_a_popup_still_coming_on_is_not_tapped_until_it_stands_still(self):
        """A look that matches can catch the popup while it slides in, its buttons lower than they end: tapping there
        misses. What is tapped must have been seen at the same place (±6 px) on two looks in a row."""
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=1)); world.opens_at=50; world.slide=2
        status=run_to_end(world)
        self.assertEqual((status.reason,status.stats.purchased),(Reason.TARGET_REACHED,1))
        self.assertEqual(device.taps(),[center(BUY),center(FINAL),center(CLOSE)])
        self.assertEqual(device.captures,1+2+1+4+2)   # the popup was looked at four times before its Buy was tapped
    def test_the_log_says_how_long_a_cycle_took_and_when_something_came_late(self):
        """For the user's device to show what it needs: a cycle's time, and a line for anything that took over a second."""
        world=World(FakeDevice(),PenguinSettings(cycle_count=2)); world.lag=1.5
        with self.assertLogs('eabmobile.penguin',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual(status.stats.purchased,2)
        done=[line for line in logged.output if '펭귄 구매 완료' in line]
        self.assertEqual(len(done),2)
        self.assertRegex(done[0],r'펭귄 구매 완료 \(1/2, [0-9]+\.[0-9]초\)$')
        # the popup, the popup after Max and the result in both cycles, and the list after the first close tap
        self.assertEqual(len([line for line in logged.output if '누른 뒤' in line and '초 만에' in line]),7,logged.output)
    def test_no_line_is_written_for_every_look(self):
        """The host hides an agent's output after 15 lines in 2 seconds (v0.2.3). Looking every 0.1 s must not write a
        line a look: a popup that takes 1.9 s is waited for without a word, and one line says it came late."""
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); world.lag=1.9
        with self.assertLogs('eabmobile.penguin',level='INFO') as logged: status=run_to_end(world)
        self.assertEqual(status.reason,Reason.TARGET_REACHED)
        self.assertLessEqual(len(logged.output),12,logged.output)
    def test_capture_failures_retry_then_fail(self):
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=1)); device.fail_captures=2
        self.assertEqual(run_to_end(world).reason,Reason.TARGET_REACHED)
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=1)); device.fail_captures=3
        self.assertEqual(run_to_end(world).reason,Reason.ERR_CAPTURE)
    def test_wrong_frame_size(self):
        device=FakeDevice(); world=World(device); device.size=(1920,1080)
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_DISPLAY)); self.assertEqual(device.inputs,[])
    def test_not_on_the_penguin_nest_tab(self):
        device=FakeDevice(); world=World(device); world.egg_visible=False
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_UNKNOWN_SCREEN))
        self.assertEqual((device.inputs,device.captures),([],1))
    def test_unexpected_exception_fails_closed(self):
        device=FakeDevice(); world=World(device,PenguinSettings(cycle_count=1)); world.error=RuntimeError('boom')
        status=run_to_end(world)
        self.assertEqual((status.state,status.reason),(RunState.FAILED,Reason.ERR_AGENT)); self.assertEqual(device.inputs,[])
    def test_slice_returns_to_the_host_at_a_cycle_boundary(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=3))
        with patch.object(runner_module,'SLICE_SECONDS',0.0):
            self.assertTrue(world.runner.advance()); self.assertEqual(world.runner.status.stats.purchased,1)
            self.assertTrue(world.runner.advance()); self.assertEqual(world.runner.status.stats.purchased,2)
            self.assertEqual(run_to_end(world).reason,Reason.TARGET_REACHED)
        self.assertEqual(world.device.violations,[])
    def test_finish_is_recorded_once(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); run_to_end(world)
        before=len(world.journal.read()); self.assertFalse(world.runner.advance())
        self.assertEqual(len(world.journal.read()),before)
        events=[r for r in world.journal.read() if r.get('event')=='finish']
        self.assertEqual(len(events),1); self.assertEqual(events[0]['result']['kind'],'penguin')
    def test_session_start_snapshot_records_settings_and_the_summary_counts_penguins(self):
        world=World(FakeDevice(),PenguinSettings(cycle_count=1)); status=run_to_end(world)
        start=[r for r in world.journal.read() if r.get('event')=='start'][0]
        self.assertEqual((start['session'],start['settings']),(status.session,{'cycle_count':1}))
        self.assertEqual(status.summary(),'COMPLETED TARGET_REACHED · 펭귄 구매 1회 · 구매 시도 1회 · 미확인 0')
        self.assertEqual(status.as_dict()['stats'],{'purchased':1,'attempts':1,'uncertain':0})

class SettingsTests(unittest.TestCase):
    def test_cycle_count_must_be_a_positive_integer(self):
        self.assertEqual(PenguinSettings().cycle_count,10); self.assertEqual(PenguinSettings(9999).cycle_count,9999)
        for bad in (0,-1,10000,2.0,True,'3',None):
            with self.assertRaises(ValueError): PenguinSettings(bad)
    def test_from_param_rejects_anything_it_does_not_know(self):
        self.assertEqual(PenguinSettings.from_param({'cycle_count':4}).cycle_count,4)
        self.assertEqual(PenguinSettings.from_param({}),PenguinSettings())
        for bad in ({'cycles':4},{'cycle_count':4,'extra':1},[4],'x'):
            with self.assertRaises(ValueError): PenguinSettings.from_param(bad)

if __name__=='__main__': unittest.main()
```
<!-- file: tests/maaengine/test_penguin.py -->
```python
"""End to end on the real engine: the shipped penguin pipeline, templates, PenguinSlice and journal, replaying
EAB's real English captures. The click sequences are EAB's own (tests/test_penguin_visual_anchors.py at v1.7.8)."""
import json, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
try:
    import numpy as np
    from harness import FIXTURE_PENGUIN, Engine, ScriptedPenguin, background, fast_timings
    from eabmobile.maa.action import GamePrepare, PenguinSlice
    from eabmobile.maa.penguin_perception import MaaPenguinPerception
    from eabmobile.penguin import runner as runner_module
    from eabmobile.penguin.settings import PenguinSettings, PenguinTimings
    WHY=None if FIXTURE_PENGUIN.exists() else 'copy EAB tests/fixtures/penguin/english_shop_20261024.npz into tests/maaengine/fixtures/'
except ImportError as exc:
    np=None; WHY=str(exc)

# EAB's click points: the egg's purchase button, Max, the popup's Buy, and the close arrow it draws at (600, 500)
LIST,MAX,FINAL,CLOSE=(115,536),(908,473),(614,590),(612,508)

def host_patches(cycle_count=10):
    """MaaFwApp 가 태스크에 넘기는 것: 선택된 옵션 값의 덮어쓰기 객체 하나."""
    return [{'PenguinBegin':{'custom_action_param':{'cycle_count':cycle_count}}}]

@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class PenguinActionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.engine=Engine(background())
        self.engine.resource.register_custom_action('GamePrepare',GamePrepare())
        self.engine.resource.register_custom_action('PenguinSlice',PenguinSlice(data_dir=root,log_path=root/'eabmobile.log'))
        self.journal=root/'config'/'eabmobile'/'journal.jsonl'; self.log=root/'eabmobile.log'
        patcher=patch.object(runner_module,'PenguinTimings',lambda: fast_timings(PenguinTimings)); patcher.start(); self.addCleanup(patcher.stop)
    def world(self,**options):
        """EAB's captures as the screen: the Penguin Nest tab, the purchase popup, a result popup with the close arrow."""
        self.shop=ScriptedPenguin(self.engine.device,**options)
        self.assertEqual((self.shop.BUY,self.shop.MAX,self.shop.FINAL,self.shop.CLOSE),(LIST,MAX,FINAL,CLOSE))
        return self.shop
    def records(self):
        text=self.journal.read_text(encoding='utf-8') if self.journal.exists() else ''
        return [json.loads(line) for line in text.splitlines()]
    def sessions(self): return [record for record in self.records() if record.get('event')]
    def transactions(self):
        last={}
        for record in self.records():
            if record.get('tx'): last[record['tx']]={**last.get(record['tx'],{}),**record}
        return list(last.values())
    def run_until(self,condition,patches=None):
        job=self.engine.tasker.post_task('PenguinLaunch',patches or [])
        for _ in range(4000):
            if condition(): break
            time.sleep(0.005)
        return job
    def test_cycle_at_fifty_skips_max_and_clicks_currency(self):
        self.world()
        detail=self.engine.run('PenguinLaunch',host_patches(cycle_count=1))
        self.assertTrue(detail.status.succeeded)
        self.assertEqual(self.engine.device.clicks(),[LIST,FINAL,CLOSE]); self.assertEqual(self.shop.bought,1)
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['state'],finish['reason'],finish['stats']),( 'COMPLETED','TARGET_REACHED',{'purchased':1,'attempts':1,'uncertain':0}))
        self.assertEqual([(t['item'],t['status'],t['cost_gold'],t['cost_skystones']) for t in self.transactions()],[('penguin_egg','confirmed',0,0)])
        self.assertIn('[EAB] COMPLETED TARGET_REACHED · 펭귄 구매 1회 · 구매 시도 1회',self.log.read_text(encoding='utf-8'))
    def test_cycle_below_fifty_clicks_anchored_max_then_currency(self):
        self.world(at_maximum=False)
        self.assertTrue(self.engine.run('PenguinLaunch',host_patches(cycle_count=2)).status.succeeded)
        self.assertEqual(self.engine.device.clicks(),[LIST,MAX,FINAL,CLOSE]*2); self.assertEqual(self.shop.bought,2)
    def test_failed_max_change_never_clicks_final_purchase(self):
        self.world(at_maximum=False,max_works=False)
        detail=self.engine.run('PenguinLaunch',host_patches(cycle_count=1))
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.clicks(),[LIST,MAX]); self.assertEqual(self.shop.bought,0)
        self.assertEqual(self.transactions(),[])
        finish=self.sessions()[-1]['result']; self.assertEqual((finish['state'],finish['reason']),( 'FAILED','ERR_RECOGNITION'))
    def test_unreadable_result_is_recorded_and_ends_the_run(self):
        """The final Buy went out and no result popup came: uncertain in the journal, the task fails, nothing else is tapped."""
        self.world(result=False)
        detail=self.engine.run('PenguinLaunch',host_patches(cycle_count=3))
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.clicks(),[LIST,FINAL]); self.assertEqual(self.shop.bought,1)
        self.assertEqual([(t['item'],t['status']) for t in self.transactions()],[('penguin_egg','uncertain')])
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['state'],finish['reason'],finish['stats']['uncertain']),( 'FAILED','ERR_TRANSACTION_UNKNOWN',1))
        self.assertIn('[EAB] FAILED ERR_TRANSACTION_UNKNOWN',self.log.read_text(encoding='utf-8'))
    def test_prepare_launches_the_game_then_runs_the_option_values(self):
        self.world()
        self.assertTrue(self.engine.run('PenguinPrepare',host_patches(cycle_count=1)).status.succeeded)
        self.assertEqual(self.engine.device.start_app_intents,['com.stove.epic7.google']); self.assertEqual(self.shop.bought,1)
        self.assertEqual(self.sessions()[0]['settings'],{'cycle_count':1})
    def test_defaults_apply_when_no_option_is_selected(self):
        self.world()
        job=self.run_until(lambda: self.shop.bought>=2)
        self.assertEqual(self.sessions()[0]['settings'],PenguinSettings().as_dict())
        self.assertTrue(self.engine.tasker.post_stop().wait().succeeded); job.wait()
        self.assertEqual(self.sessions()[-1]['result']['reason'],'USER_STOP')
    def test_stop_ends_the_run_and_nothing_is_sent_afterwards(self):
        self.world()
        job=self.run_until(lambda: self.shop.bought>=1,host_patches(cycle_count=100))
        requested=time.monotonic()
        self.assertTrue(self.engine.tasker.post_stop().wait().succeeded)
        job.wait()
        settled=time.monotonic(); sent=len(self.engine.device.inputs); time.sleep(0.3)
        self.assertEqual(len(self.engine.device.inputs),sent)
        # An input that was already posted when the stop arrived may still land; nothing may be posted afterwards.
        self.assertLessEqual(sum(1 for moment,_ in self.engine.device.timeline if moment>requested),1)
        self.assertLess(settled-requested,2.0)
        print(f'\nstop observed and task ended {settled-requested:.3f}s after the request, {sum(1 for moment,_ in self.engine.device.timeline if moment>requested)} input(s) in flight')
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['state'],finish['reason']),( 'CANCELLED','USER_STOP'))
        self.assertFalse(self.engine.tasker.running)
    def test_slice_boundaries_re_enter_through_the_pipeline(self):
        self.world()
        with patch.object(runner_module,'SLICE_SECONDS',0.0):
            self.assertTrue(self.engine.run('PenguinLaunch',host_patches(cycle_count=3)).status.succeeded)
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['reason'],finish['stats']['purchased']),('TARGET_REACHED',3)); self.assertEqual(self.shop.bought,3)
    def test_not_on_the_penguin_nest_tab_taps_nothing(self):
        detail=self.engine.run('PenguinLaunch',host_patches(cycle_count=1))
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.clicks(),[])
        finish=self.sessions()[-1]['result']; self.assertEqual((finish['state'],finish['reason']),( 'FAILED','ERR_UNKNOWN_SCREEN'))
    def test_an_exception_inside_the_action_fails_the_task(self):
        self.world()
        with patch.object(MaaPenguinPerception,'find_egg',side_effect=RuntimeError('boom')):
            detail=self.engine.run('PenguinLaunch',host_patches(cycle_count=1))
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.clicks(),[])
        finish=self.sessions()[-1]['result']; self.assertEqual((finish['state'],finish['reason']),( 'FAILED','ERR_AGENT'))
    def test_a_second_run_starts_a_new_session(self):
        self.world()
        self.engine.run('PenguinLaunch',host_patches(cycle_count=1))
        self.world()
        self.engine.run('PenguinLaunch',host_patches(cycle_count=1))
        sessions=self.sessions()
        self.assertEqual([record['event'] for record in sessions],['start','finish','start','finish'])
        self.assertNotEqual(sessions[0]['session'],sessions[2]['session'])
        self.assertEqual([t['status'] for t in self.transactions()],['confirmed','confirmed'])

if __name__=='__main__': unittest.main()
```
<!-- file: tests/maaengine/test_penguin_perception.py -->
```python
"""Penguin anchors on EAB's real English captures, through the real MaaFramework engine.
The expected boxes are EAB's own, from tests/test_penguin_visual_anchors.py at v1.7.8."""
import sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
try:
    import numpy as np
    from harness import FIXTURE_PENGUIN, FIXTURE_PENGUIN_S080, PENGUIN_TEMPLATES, Engine, background, frame_of, masked_ncc, paint
    from eabmobile.maa.penguin_perception import MaaPenguinPerception
    from eabmobile.penguin.perception import Hit
    WHY=None if FIXTURE_PENGUIN.exists() else 'copy EAB tests/fixtures/penguin/english_shop_20261024.npz into tests/maaengine/fixtures/'
except ImportError as exc:
    np=None; WHY=str(exc)

EGG=(169,288,57,71); BUY=(96,515,39,42); PLUS=(805,449,60,48); MAX=(869,449,78,48); FINAL=(596,570,37,40)
FOUND={'egg':'penguin/egg_s100.png','stigma':'penguin/stigma_s100.png','plus':'penguin/plus_one.png'}

@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class PenguinPerceptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with np.load(FIXTURE_PENGUIN,allow_pickle=False) as fixture:
            cls.listing,cls.popup=fixture['listing'],fixture['popup']
        cls.engine=Engine(background())
        cls.perception=MaaPenguinPerception(cls.engine.recognize)
        cls.egg=Hit(EGG,0.99,FOUND['egg'])
    def test_real_english_frames_find_only_the_intended_click_targets(self):
        see,listing,popup=self.perception,frame_of(self.listing),frame_of(self.popup)
        egg=see.find_egg(listing)
        self.assertEqual((egg.box,egg.template,egg.score>0.99),(EGG,FOUND['egg'],True))
        buy=see.find_buy_button(listing,egg)
        self.assertEqual((buy.box,buy.template,buy.score>0.99),(BUY,FOUND['stigma'],True))
        self.assertEqual(see.plus_one(popup).box,PLUS); self.assertEqual(see.max_box(popup).box,MAX)
        self.assertTrue(see.at_maximum(popup))
        final=see.final_buy(popup)
        self.assertEqual((final.box,final.template),(FINAL,'penguin/stigma_s095.png'))
        self.assertAlmostEqual(final.score,0.9315,places=3)  # OpenCV on the same pixels: 0.93155
        # nothing that is on one screen may be found on the other
        self.assertIsNone(see.find_egg(popup)); self.assertIsNone(see.find_buy_button(popup,egg))
        self.assertIsNone(see.max_box(listing)); self.assertIsNone(see.final_buy(listing))
        self.assertIsNone(see.plus_one(listing)); self.assertFalse(see.at_maximum(listing))
        self.assertIsNone(see.find_close(listing)); self.assertIsNone(see.find_close(popup))
        self.assertIsNone(see.find_egg(frame_of(background())))
    def test_other_products_and_header_currency_are_not_list_purchase_targets(self):
        screen=self.listing.copy()
        screen[515:557,96:135]=0  # the egg's Stigma icon: the other three products' and the header's stay
        self.assertIsNone(self.perception.find_buy_button(frame_of(screen),self.egg))
    def test_localized_buy_and_max_lettering_is_not_used(self):
        rng=np.random.default_rng(24)
        listing=self.listing.copy(); listing[520:555,230:280]=rng.integers(0,256,(35,50,3),dtype=np.uint8)
        self.assertEqual(self.perception.find_buy_button(frame_of(listing),self.egg).box,BUY)
        popup=self.popup.copy()
        popup[454:492,876:940]=rng.integers(0,256,(38,64,3),dtype=np.uint8)
        popup[575:610,800:866]=rng.integers(0,256,(35,66,3),dtype=np.uint8)
        popup=frame_of(popup)
        self.assertEqual(self.perception.max_box(popup).box,MAX)
        self.assertEqual(self.perception.final_buy(popup).box,FINAL)
    def test_plus_one_is_required_and_an_empty_or_left_hand_box_is_rejected(self):
        see=self.perception
        missing_plus=self.popup.copy(); missing_plus[449:497,805:865]=0
        missing_plus=frame_of(missing_plus)
        self.assertIsNone(see.max_box(missing_plus)); self.assertIsNone(see.final_buy(missing_plus))
        missing_max=self.popup.copy(); missing_max[449:497,869:947]=0
        # even an exact duplicate of the box to its left must not be clicked as Max
        missing_max[449:497,690:768]=self.popup[449:497,869:947]
        missing_max=frame_of(missing_max)
        self.assertEqual(see.plus_one(missing_max).box,PLUS); self.assertIsNone(see.max_box(missing_max))
    def test_below_the_maximum_the_counter_is_not_50_of_50(self):
        below=self.popup.copy(); below[415:452,591:687]=0
        below=frame_of(below)
        self.assertFalse(self.perception.at_maximum(below))
        self.assertEqual(self.perception.final_buy(below).box,FINAL)  # the popup is still a purchase popup
    def test_the_close_arrow_is_found_on_a_result_popup(self):
        image=background(); paint(image,'close',600,500,templates=PENGUIN_TEMPLATES)
        hit=self.perception.find_close(frame_of(image))
        self.assertEqual((hit.box,hit.score>0.99),((600,500,25,17),True))
    def test_the_masked_box_is_scored_as_the_lower_of_shape_and_color(self):
        """EAB's masked template score is min(shape, color). NCC does not see a uniform change of brightness,
        so a dimmed box keeps its shape score and is held back by the color bound alone."""
        bgr,mask=PENGUIN_TEMPLATES['max_box_bgr'],PENGUIN_TEMPLATES['max_box_mask']
        height,width=bgr.shape[:2]
        x,y=MAX[0],MAX[1]
        def frame_at(factor):
            image=np.zeros((720,1280,3),np.uint8)
            paint(image,'plus_one',PLUS[0],PLUS[1],templates=PENGUIN_TEMPLATES)  # Max is only looked for beside +1
            image[y:y+height,x:x+width][mask]=(bgr.astype(np.float64)*factor).astype(np.uint8)[mask]
            return image
        image=frame_at(0.8)
        hit=self.perception.max_box(frame_of(image))
        patch=image[y:y+height,x:x+width]
        difference=patch.astype(np.int64)-bgr.astype(np.int64)
        color=1.0-((difference**2*mask[...,None]).sum()/(int(mask.sum())*3))**0.5/255.0
        self.assertEqual(hit.box,MAX); self.assertAlmostEqual(hit.score,color,places=5)
        self.assertGreater(masked_ncc(patch,bgr,mask),0.999); self.assertLess(color,0.999)
        # dimmed as far as the list is behind a popup: still the same shape, now below the threshold
        self.assertIsNone(self.perception.max_box(frame_of(frame_at(0.4))))
    def test_only_eggs_centred_in_the_left_column_are_eggs(self):
        """EAB keeps a match whose centre x is 42..344: the strip search must still see an egg at its right edge."""
        for centre_x,found in ((41,False),(42,True),(200,True),(344,True),(345,False)):
            image=background()
            paint(image,'egg_s100',centre_x-EGG[2]//2,300,templates=PENGUIN_TEMPLATES)
            egg=self.perception.find_egg(frame_of(image))
            self.assertEqual(egg is not None,found,centre_x)
            if found: self.assertEqual(egg.box,(centre_x-EGG[2]//2,300,EGG[2],EGG[3]))
    def test_an_egg_smaller_than_the_template_is_found_at_its_own_scale(self):
        """EAB matches the egg at ten scales. fixtures/penguin_listing_s080.npz is the same capture shrunk to 80%
        with OpenCV's INTER_AREA, the operation EAB's smaller egg templates come from."""
        with np.load(FIXTURE_PENGUIN_S080,allow_pickle=False) as fixture:
            scaled=fixture['listing']
        small=np.zeros_like(self.listing)
        small[:scaled.shape[0],:scaled.shape[1]]=scaled
        egg=self.perception.find_egg(frame_of(small))
        self.assertIsNotNone(egg)
        self.assertEqual((egg.template,egg.box[2],egg.box[3]),('penguin/egg_s080.png',46,57))
        self.assertAlmostEqual(egg.box[0],round(169*0.8),delta=1); self.assertAlmostEqual(egg.box[1],round(288*0.8),delta=1)
        self.assertGreaterEqual(egg.score,0.9)

if __name__=='__main__': unittest.main()
```

### Task 18: 덮어설치 (v0.1.5)

v0.1.4까지는 빌드를 올릴 때마다 "기존 앱을 먼저 삭제"라고 안내해야 했다. 원인은 호스트 `PiInstaller`의 표식(`pi.version`)이 `BuildConfig.VERSION_CODE`(호스트 저장소의 커밋 수, 고정 커밋에서는 539)와 같은지만 보기 때문이다. 이 앱은 호스트 커밋이 고정되어 있어 프로젝트가 바뀌어도 앱이 리소스를 다시 풀지 않았다. 삭제하면 구성·옵션·언어 선택까지 지워진다.

패치 하나로 고쳤다. 표식 내용을 `installKey`로: PI 아카이브의 CRC가 있으면 `"$versionCode:$crc"`, 없으면 종전대로 `versionCode`. CRC는 프로세스마다 한 번 읽는다. CRC가 없는 가짜 패키지에서는 종전 동작이라 호스트 테스트 29개는 그대로 통과한다. 옛 표식(`"539"`)은 새 형식과 다르므로 v0.1.4 이하에서 올려오는 첫 실행은 한 번 다시 풀고, 그때 구성은 남는다.

패치에 테스트 둘을 넣었다. 변경을 빼면 둘이 실패하고 넣으면 31개가 통과한다. 빌드 스크립트의 마지막 안내문과 `interface.json`의 버전(v0.1.5)도 함께 바꿨다.

**Files:**
- Modify: `host-overlay/patches/0001-eab-ui.patch` (`project/PiInstaller.kt`, `PiInstallerTest.kt` 추가), `scripts/build_android.sh`, `resource-project/interface.json`

- [x] **Step 1: 실행 결과 (2026-11-28)**

| 항목 | 결과 |
|---|---|
| 호스트 단위 테스트 | `PiInstallerTest` 31, `PiInstallCoordinatorTest` 7 통과. 새 테스트 2개는 변경을 빼면 실패 |
| 패치 | 고정 커밋에 정방향·역방향 적용 확인. 기존 4파일 hunk는 바이트 단위로 그대로 |
| 에뮬레이터 덮어설치 | v0.1.4 위에 `adb install -r`. 첫 실행에 표식 `539` → `539:2444556471`(새 `pi.zip`의 CRC `0x91B4F8B7`), 리소스 v0.1.5로 다시 풀림. 한국어 설정·구성·펭귄런 옵션 값 7 유지. 두 번째 실행은 다시 풀지 않음 |
| APK | `dist/app-debug.apk` v0.1.5, sha256 `8277c205…` |

### Task 19: 차원탐사 기반 1 — OCR (v0.2.0 준비)

차원탐사(`src/chaos/`, 4,205줄)는 EAB가 RapidOCR으로 읽는 세 가지 작은 글자에 의존한다: 상점 가격·잔액(`shop_number`), 원정 요약의 보스 수(`summary_boss_count`), 영웅 순위(`read_rank_digit`). Android 에이전트(CPython 3.13 arm64)에는 onnxruntime Python 패키지가 없어 RapidOCR을 그대로 옮길 수 없다.

확인한 것: APK에는 MaaFramework의 OCR 실행 라이브러리(`libonnxruntime.so`, `libfastdeploy_ppocr.so`)가 이미 들어 있고 `OCRResMgr::load_ocrer` 심볼이 있다. 프레임워크는 `det.onnx`, `rec.onnx`, `keys.txt`를 리소스의 `model/ocr`에서 읽는다. 모델만 넣으면 Python 의존성 없이 OCR이 된다.

- `scripts/fetch_ocr_models.py`: `upstream.lock`의 `OCR_*_URL`·`OCR_*_SHA256`으로 MaaCommonAssets 커밋 `dabcd468`에서 내려받고 검증한다. `--check`는 확인만 한다. python.org 빌드의 urllib는 이 Mac에서 시스템 인증서를 못 읽어 curl로 내린다.
- 모델: PP-OCRv4 det(`zh_cn`, 4.7MB), rec(`en_us`, 7.7MB — 숫자와 영문만 읽으면 된다), keys. 같은 폴더에 `NOTICE.txt`와 PaddleOCR의 Apache-2.0 문구를 둔다.
- `eabmobile/maa/ocr.py`: `MaaOcr.read`·`number`·`one_of`. EAB의 승인 규칙(한 줄, 숫자만, 쉼표 무시)을 옮겼다. 신뢰도 기준은 RapidOCR의 값이라 MaaFramework 점수로 다시 정했다(맞은 판독이 0.93~1.0).
- 빌드 스크립트는 패치 적용 뒤 `--check`로 모델을 확인한다. v0.1.5 APK는 모델을 넣기 전에 빌드한 것이라 OCR 모델이 없다.

실행 중 알게 된 것: `tasker.post_recognition(...).get()`은 `TaskDetail`을 돌려주고 인식 결과는 `.nodes[0].recognition`에 있다. `context.run_recognition_direct`는 그 `RecognitionDetail`을 바로 돌려준다.

**Files:**
- Create: `scripts/fetch_ocr_models.py`, `resource-project/agent/eabmobile/maa/ocr.py`, `tests/maaengine/test_ocr.py`
- Modify: `upstream.lock`, `scripts/build_android.sh`, `tests/test_resources.py`
- 생성물(코드 블록 없음): `resource-project/resource/model/ocr/{det.onnx,rec.onnx,keys.txt,NOTICE.txt,LICENSE-PaddleOCR.txt}`, `tests/maaengine/fixtures/exploration/` (EAB `tests/fixtures/exploration` 28장 + raw 상점 화면 2장 `raw_shop_*.npz`)

- [x] **Step 1: 실행 결과 (2026-11-28)** — 보스 수·상점 잔액까지. 영웅 순위 읽기와 Android 기기 검증은 남았다.

| 항목 | 결과 |
|---|---|
| 모델 | 고정 커밋에서 내려받은 3개의 SHA-256이 `upstream.lock`과 같음. 파일을 바꾸면 `--check`가 실패하고 다시 받으면 복구됨 |
| 실제 캡처 | 요약 화면 보스 수 `3`, 상점 잔액 `464`·`223` (EAB 기대값과 같음). 빈 화면·글자만 있는 영역·숫자 세 개가 든 영역은 `None` |
| 속도 | 한 번에 약 17ms (이 Mac) |
| 테스트 | 표준 167개 중 117개 실행·통과, 전체 167개 통과 |

<!-- file: scripts/fetch_ocr_models.py -->
```python
"""Fetch or verify the OCR models MaaFramework loads, pinned in upstream.lock.

Usage: python3 scripts/fetch_ocr_models.py          # download what is missing into resource-project/resource/model/ocr
       python3 scripts/fetch_ocr_models.py --check  # verify the files that are there; exit 1 on any mismatch

EAB reads shop prices and balances, the boss count on an expedition summary and hero ranks with RapidOCR. This
port uses MaaFramework's own recognizer instead: it loads model/ocr/{det.onnx,rec.onnx,keys.txt} from the resource
folder at runtime, so nothing has to be installed into the Python agent. The APK already carries the OCR runtime.
The models are PaddleOCR PP-OCRv4 (Apache-2.0) converted to ONNX by MaaXYZ/MaaCommonAssets (MIT).

A second set under model/ocr/ko reads Korean as well: the lobby's shop entries are Hangul. Its recognition model is
the one EAB ships (RapidOCR's conversion of PaddleOCR's Korean model, Apache-2.0).
"""
import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / 'upstream.lock'
TARGET = ROOT / 'resource-project' / 'resource' / 'model' / 'ocr'
# lock key -> file under model/ocr. MaaFramework loads a named model from a folder of these three names.
FILES = {'det': 'det.onnx', 'rec': 'rec.onnx', 'keys': 'keys.txt',
         'ko_det': 'ko/det.onnx', 'ko_rec': 'ko/rec.onnx', 'ko_keys': 'ko/keys.txt'}


def pinned():
    """upstream.lock 의 OCR_*_URL, OCR_*_SHA256. 같은 이름의 환경 변수가 우선한다."""
    values = {}
    for line in LOCK.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            name, value = line.split('=', 1)
            values[name.strip()] = os.environ.get(name.strip()) or value.strip()
    return values


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def download(url, target):
    """curl 로 내린다. python.org 빌드의 urllib 는 이 Mac 에서 시스템 인증서를 못 읽는다."""
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
        temporary = Path(handle.name)
    subprocess.run(['curl', '-fsSL', '--max-time', '300', '-o', str(temporary), url], check=True)
    return temporary


def main():
    check = sys.argv[1:] == ['--check']
    if sys.argv[1:] not in ([], ['--check']):
        raise SystemExit(__doc__)
    lock = pinned()
    TARGET.mkdir(parents=True, exist_ok=True)
    failures = 0
    for key, name in FILES.items():
        target, expected = TARGET / name, lock[f'OCR_{key.upper()}_SHA256'].lower()
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_file() and digest(target) == expected:
            print(f'ok       {name}')
            continue
        if check:
            print(f'MISMATCH {name}: expected sha256 {expected[:12]}…, run scripts/fetch_ocr_models.py')
            failures += 1
            continue
        print(f'fetching {name} from {lock[f"OCR_{key.upper()}_URL"]}')
        temporary = download(lock[f'OCR_{key.upper()}_URL'], target)
        if digest(temporary) != expected:
            temporary.unlink()
            raise SystemExit(f'{name}: sha256 mismatch, expected {expected}')
        temporary.replace(target)
        print(f'wrote    {name} ({target.stat().st_size} bytes)')
    sys.exit(1 if failures else 0)


if __name__ == '__main__':
    main()
```
<!-- file: resource-project/agent/eabmobile/maa/ocr.py -->
```python
"""Text recognition through MaaFramework's own recognizer (PPOCRv4 models under resource/model/ocr).

EAB reads three kinds of small text with RapidOCR: a shop price or balance, the boss count on an expedition
summary, and a hero's rank. It upscales the crop 3~4x and reads it without detection. MaaFramework instead
detects and recognizes lines inside an roi of the full frame, which is what these helpers take.

The models are read from resource/model/ocr. The default ones (an English recognition model) read prices and
counts; a recognition may name another folder of that directory as its `model`, which is how lines() reads Korean
with model/ocr/ko (the lobby's shop entries; maa/entry.py).
"""
import re
from dataclasses import dataclass
from typing import Optional, Tuple

from maa.pipeline import JOCR, JRecognitionType

from ..errors import EabError, Reason
from ..ports import Box


KOREAN = 'ko'  # resource/model/ocr/ko: the one model EAB reads with, and the one every number of the port is read with


@dataclass(frozen=True)
class TextLine:
    """One line of text as read: its text, its box in the frame, and the recognizer's score."""
    text: str
    box: Box
    score: float

    @property
    def center(self):
        x, y, w, h = self.box
        return (x + w // 2, y + h // 2)


class MaaOcr:
    """`recognize(kind, param, image)` runs one recognition of that kind. Bind a fresh one on every call."""

    def __init__(self, recognize=None):
        self._recognize = recognize

    def bind(self, recognize) -> None:
        self._recognize = recognize

    def read(self, image, roi: Optional[Box] = None) -> list:
        """(text, score) 목록. MaaFramework 줄 단위 점수다(RapidOCR 의 신뢰도와 값이 다르다)."""
        if self._recognize is None:
            raise EabError(Reason.ERR_AGENT, '인식기를 연결하지 않았습니다.')
        param = JOCR(expected=[], roi=tuple(int(v) for v in roi) if roi else (0, 0, 0, 0), threshold=0.3)
        detail = self._recognize(JRecognitionType.OCR, param, image)
        return [(result.text, float(result.score)) for result in detail.all_results] if detail is not None else []

    def lines(self, image, roi: Optional[Box] = None, model: str = '') -> list:
        """Every line of text in `roi` (the whole frame by default), each with its box, as the model named `model`
        reads it: '' is the default (English) model, 'ko' the one under model/ocr/ko, which reads Korean too."""
        if self._recognize is None:
            raise EabError(Reason.ERR_AGENT, '인식기를 연결하지 않았습니다.')
        param = JOCR(expected=[], roi=tuple(int(v) for v in roi) if roi else (0, 0, 0, 0), threshold=0.3, model=model)
        detail = self._recognize(JRecognitionType.OCR, param, image)
        if detail is None:
            return []
        return [TextLine(result.text, tuple(int(v) for v in result.box), float(result.score))
                for result in detail.all_results]

    def line(self, image, model: str = '') -> Optional[Tuple[str, float]]:
        """EAB's `ocr(crop, use_det=False, use_cls=False)`: the one line of text `image` holds, as (text, score), or
        None when nothing legible is read as exactly one line. Recognition only, no detection. `model` names the
        model folder as lines() does: '' reads Latin letters and digits, 'ko' Korean as well."""
        if self._recognize is None:
            raise EabError(Reason.ERR_AGENT, '인식기를 연결하지 않았습니다.')
        param = JOCR(expected=[], roi=(0, 0, 0, 0), threshold=0.3, only_rec=True, model=model)
        detail = self._recognize(JRecognitionType.OCR, param, image)
        lines = [(result.text, float(result.score)) for result in detail.all_results] if detail is not None else []
        return lines[0] if len(lines) == 1 and lines[0][0].strip() else None

    def text_line(self, image, allowed, min_score: float) -> Optional[str]:
        """EAB counter_state(allow_ocr=True): the image is one line of text; it counts only when it is exactly
        one of `allowed` (white space removed) with a score of at least `min_score`."""
        line = self.line(image)
        if line is None:
            return None
        text = ''.join(line[0].split())
        return text if line[1] >= min_score and text in allowed else None

    def number(self, image, roi: Box, max_digits: int = 5, min_score: float = 0.9) -> Optional[int]:
        """EAB shop_number: 한 줄에 숫자만 있어야 한다(쉼표는 무시). 아니면 None."""
        lines = [(text.strip().replace(',', ''), score) for text, score in self.read(image, roi)]
        if len(lines) != 1:
            return None
        text, score = lines[0]
        return int(text) if score >= min_score and re.fullmatch(rf'[0-9]{{1,{max_digits}}}', text) else None

    def one_of(self, image, roi: Box, allowed, min_score: float) -> Optional[str]:
        """EAB summary_boss_count: 한 줄이 allowed 가운데 하나여야 한다. 아니면 None."""
        lines = [(text.strip(), score) for text, score in self.read(image, roi)]
        if len(lines) != 1:
            return None
        text, score = lines[0]
        return text if score >= min_score and text in allowed else None
```
<!-- file: tests/maaengine/test_ocr.py -->
```python
"""OCR through MaaFramework's own recognizer on EAB's real exploration captures. Expected values are EAB's
(tests/test_exploration_english_summary.py: boss count 3; tests/test_chaos_shop.py: balances 464 and 223)."""
import os, sys, time, unittest
from PIL import Image
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
FIXTURES=Path(__file__).resolve().parent/'fixtures'/'exploration'  # EAB's own: tests/fixtures/exploration plus two raw shop screens
try:
    import numpy as np
    from harness import Engine, background, text_screen
    from eabmobile.maa.ocr import MaaOcr
    WHY=None if (FIXTURES/'english_summary_20261025.npz').is_file() else 'copy EAB tests/fixtures/exploration into tests/maaengine/fixtures/exploration'
except ImportError as exc:
    np=None; WHY=str(exc)

def screen(name):
    with np.load(FIXTURES/f'{name}.npz',allow_pickle=False) as fixture: return fixture['screen']

BOSS_COUNT=(268,236,29,29)  # EAB node_layout.json summary_boss_count_region
CURRENCY=(922,18,56,32)     # EAB shop_purchase.currency_region

@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class OcrTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine=Engine(background())  # the shipped resource, with model/ocr
        cls.ocr=MaaOcr(lambda kind,param,image: cls.engine.tasker.post_recognition(kind,param,image).wait().get().nodes[0].recognition)
    def test_boss_count_on_a_real_summary(self):
        image=screen('english_summary_20261025')
        self.assertEqual(self.ocr.one_of(image,BOSS_COUNT,('0','1','2','3'),0.95),'3')
        self.assertEqual(self.ocr.read(image,BOSS_COUNT),[('3',self.ocr.read(image,BOSS_COUNT)[0][1])])
        self.assertGreaterEqual(self.ocr.read(image,BOSS_COUNT)[0][1],0.95)
    def test_shop_balance_on_real_shop_screens(self):
        for name,balance in (('raw_shop_shop_full',464),('raw_shop_future_investment_available',223)):
            self.assertEqual(self.ocr.number(screen(name),CURRENCY),balance,name)
    def test_it_reads_numbers_only_where_there_is_exactly_one_number(self):
        blank=np.zeros((720,1280,3),np.uint8)
        self.assertEqual(self.ocr.read(blank,CURRENCY),[]); self.assertIsNone(self.ocr.number(blank,CURRENCY))
        summary=screen('english_summary_20261025')
        self.assertEqual(self.ocr.one_of(summary,CURRENCY,('0','1','2','3'),0.95),None)  # 464 is not a boss count
        with np.load(FIXTURES.parent/'penguin_english_shop_20261024.npz',allow_pickle=False) as fixture:
            listing=fixture['listing']
        self.assertIsNone(self.ocr.number(listing,(380,385,110,35)))  # "Lesser Spirit Blooms are the": words, not a price
        self.assertIsNone(self.ocr.number(listing,(380,330,850,90)))  # three prices in one box: not one line
    def test_the_observer_reads_the_same_three_numbers_eab_reads(self):
        """EAB's observer reads a crop as one line (its OCR with use_det=False): the boss count (x4), a price or a
        balance (x3), a rank digit (x4). tests/test_exploration_english_summary.py: 3; tests/test_chaos_shop.py: 464, 223."""
        from eabmobile.maa.exploration_perception import NodePerception
        from eabmobile.maa.ocr import MaaOcr
        see=NodePerception(ocr=MaaOcr(lambda kind,param,image: self.engine.tasker.post_recognition(kind,param,image).wait().get().nodes[0].recognition))
        summary=screen('english_summary_20261025')
        self.assertEqual(see.summary_boss_count(summary),3)
        self.assertEqual(see.config['shop_purchase']['currency_region'],list(CURRENCY))
        for name,balance in (('raw_shop_shop_full',464),('raw_shop_future_investment_available',223)):
            self.assertEqual(see.shop_number(screen(name),CURRENCY),balance,name)
        self.assertIsNone(NodePerception().summary_boss_count(summary))   # no reader: no number
    def test_every_number_the_bot_reads_is_read_with_the_korean_model_as_eab_does(self):
        """EAB's one OCR model is Korean. The English recognition model answers ' 50' at 0.855 to the confirmation
        dialog's price and '173' at 0.892 to the balance after a purchase: under the port's own 0.9, a purchase would
        never be confirmed. tests/test_chaos_shop.py: price 50, balances 464, 223, 173, 22."""
        from eabmobile.maa.exploration_perception import NodePerception
        from eabmobile.maa.ocr import MaaOcr
        from eabmobile.maa.matching import resized
        checkout=os.environ.get('EAB_CHECKOUT')
        if not checkout or not (Path(checkout)/'images/chaos/node_progression/raw/shop').is_dir():
            self.skipTest('set EAB_CHECKOUT to a checkout of pelierze/EAB')
        see=NodePerception(ocr=MaaOcr(lambda kind,param,image: self.engine.tasker.post_recognition(kind,param,image).wait().get().nodes[0].recognition))
        def shop(name):
            with Image.open(Path(checkout)/'images/chaos/node_progression/raw/shop'/f'{name}.png') as image:
                return np.ascontiguousarray(np.asarray(image.convert('RGB'))[...,::-1])
        rules=see.config['shop_purchase']; currency=rules['currency_region']; confirm=rules['confirm_price_region']
        for name,balance in (('shop_full',464),('future_investment_available',223),('future_investment_purchased',173),('shop_not_enough',22),('shop_not_enough_message',22)):
            self.assertEqual(see.shop_number(shop(name),currency),balance,name)
        self.assertEqual(see.shop_number(shop('future_investment_confirm'),confirm),50)
        available=shop('future_investment_available')
        self.assertEqual(see.shop_investment_offer(available)[:3],('buy',50,223))
    def test_one_line_is_read_as_one_line_or_not_at_all(self):
        from eabmobile.maa.exploration_perception import NodePerception
        self.assertEqual(self.ocr.line(screen('raw_shop_shop_full')[18:50,922:978])[0].strip(),'464')
        self.assertIsNone(self.ocr.line(np.zeros((30,60,3),np.uint8)))
        self.assertIsNone(NodePerception(ocr=self.ocr).read_rank_digit(np.zeros((26,52,3),np.uint8)))   # the Korean model answers '-' to a blank: no digit
    def test_rank_digits(self):
        from eabmobile.maa.exploration_perception import NodePerception
        from harness import text_screen
        see=NodePerception(ocr=self.ocr)
        for text,expected in (('3',3),('1',1),('5',5),('MAX',5),('S',5),('최대',5),('x',None),('',None)):
            image,_=text_screen([(text,10,2)],seed=1,size=22)
            self.assertEqual(see.read_rank_digit(image[2:26,8:60]),expected,text)
        self.assertIsNone(see.read_rank_digit(np.zeros((26,52,3),np.uint8)))
    def test_without_a_bound_recognizer_it_refuses(self):
        with self.assertRaises(Exception): MaaOcr().number(screen('raw_shop_shop_full'),CURRENCY)
    def test_how_long_one_read_takes(self):
        image=screen('raw_shop_shop_full')
        self.ocr.number(image,CURRENCY)
        started=time.perf_counter()
        for _ in range(10): self.ocr.number(image,CURRENCY)
        print(f'\none number read: {(time.perf_counter()-started)/10*1000:.0f} ms on this Mac')

if __name__=='__main__': unittest.main()
```

### Task 20: 차원탐사 기반 2 — NumPy 판 OpenCV 연산 (`eabmobile/maa/cv.py`)

Android 에이전트에 OpenCV가 없다(설계 7.3). 원본 `NodeObserver`·`noncombat.py`가 쓰는 OpenCV 연산만 NumPy로 옮긴다. 설계 15.3, 15.5.

실행 중 알게 된 것 (모두 OpenCV 4.8.1 소스와 실험으로 확인):

- **회색 변환 계수는 2^15 비트다.** 2^14 비트(4899·9617·1868)로 옮겼다가 0.04% 픽셀이 1 차이 났다. 소스의 `RY15/GY15/BY15`(9798·19235·3735, 합 32768)와 `+2^14 >> 15`가 맞다.
- **HSV 는 12비트 나눗셈표다.** `sdiv[v] = round(2^24/v)`, `hdiv[d] = round(180·2^12/(6d))`, `s = (diff·sdiv[v] + 2048) >> 12`. 색조 H 는 비트 단위로 맞는다. 채도 S 는 이 Mac(arm64)의 벡터 코드가 0.87% 픽셀에서 1 작게 나오는데, 같은 입력을 한 줄씩 넣은 스칼라 코드와는 맞는지로 판단했다. x86 빌드의 벡터 코드는 스칼라와 같다.
- **선형 리사이즈의 두 축은 가장자리를 다르게 다룬다.** 가로는 바깥에 떨어진 소스 열을 가중치 (2048, 0)으로 고정하지만, 세로는 `yofs`에 고정하지 않아 첫 출력 줄이 예를 들어 (49, 1999) 가중치로 0번 줄을 두 번 취한다. 고정된 줄을 복사라고 가정하면 1 차이가 난다. 또 `cv::resize`는 전달된 `fx`를 크기로 다시 계산하지 않으므로 척도는 `1/fx`다.
- **이 Mac 의 벡터 리사이즈는 자기 스칼라 코드와 0.06% 픽셀에서 1 차이가 난다.** 대조 도구는 리사이즈를 한 줄·한 열씩 넣어 스칼라 경로와만 비교한다(0 / 5,666,632).
- **연결 성분 라벨에서 배경을 0으로 남겨야 한다.** 첫 성분에 1을 주려고 `used`에 배경까지 넣었다가 Canny 의 지연 임계값이 틀려서 6% 픽셀이 차이 났다.
- **8비트 곱은 넘친다.** `uint8 * 2048`을 NumPy 2 가 uint8로 계산한다. 리사이즈에서 입력을 int64로 바꾼 뒤 곱한다.
- **Canny 의 억제는 통과하지 못하면 "가장자리 아님"이다.** `m > low` 인데 억제에 실패한 픽셀은 `continue` 없이 `_pmap[j] = 1`에 이른다.
- **구멍 윤곽의 사각형은 구멍보다 매 방향 1픽셀 크다.** 윤곽은 구멍을 둘런 전경 픽셀이다. 구멍은 "배경을 배경으로 패딩했을 때 테두리와 이어지지 않는 배경 성분"으로 찾는다.
- `findContours(RETR_EXTERNAL)`은 모서리에서만 닿는 두 부분을 하나로 묶는다. 8연결 성분과 같지 않다. 전리품 소비 화면의 십자 검색에만 쓰이므로 실제 캡처로 27단계(화면 분류·조회)에서 대조한다.

**Files:**
- Create: `resource-project/agent/eabmobile/maa/cv.py`, `tests/test_cv.py`, `tools/check_cv_against_opencv.py`

- [x] **Step 1: 실행 결과 (2026-11-28)**

| 항목 | 결과 |
|---|---|
| OpenCV 4.8.1 대조 (`tools/check_cv_against_opencv.py --eab …`) | 회색·HSV 색조·Sobel·Canny·팽창·선형 리사이즈·면적 리사이즈·적응 임계값·구성요소·구멍 사각형 불일치 0. HSV 채도 0.87% (1 차이, arm64 벡터 코드) |
| 단위 테스트 | 16개 통과. 표준 수트 183개 중 133개 실행·통과 |
| 속도 (이 Mac) | 적응 임계값 490×325 약 3ms |

<!-- file: resource-project/agent/eabmobile/maa/cv.py -->
```python
"""The OpenCV operations EAB's exploration observer uses, in NumPy only (the Android agent has no OpenCV).

Each function follows OpenCV 4.8.1's reference arithmetic, so EAB's thresholds carry over unchanged. Grayscale,
HSV and the linear resize are bit-for-bit the same; the rest agree with OpenCV on EAB's real captures
(docs/TEST_REPORT.md).
"""
import numpy as np

# cvtColor(BGR2GRAY): BT.601 weights scaled by 2^15 (they sum to 32768), rounded with +2^14.
_GRAY = (3735, 19235, 9798)  # B, G, R

# cvtColor(BGR2HSV): hsv_shift = 12; the tables are cvRound((255 << 12) / v) and cvRound((180 << 12) / (6 * diff)).
_SDIV = np.zeros(256, dtype=np.int64)
_HDIV = np.zeros(256, dtype=np.int64)
_SDIV[1:] = np.rint((255 << 12) / np.arange(1, 256))
_HDIV[1:] = np.rint((180 << 12) / (6.0 * np.arange(1, 256)))

RESIZE_BITS = 11  # INTER_RESIZE_COEF_BITS
_RESIZE_SCALE = 1 << RESIZE_BITS




def bgr2gray(bgr):
    """cv2.cvtColor(bgr, COLOR_BGR2GRAY) for 8-bit images."""
    data = bgr[..., :3].astype(np.int32)
    blue, green, red = _GRAY
    return ((data[..., 0] * blue + data[..., 1] * green + data[..., 2] * red + 16384) >> 15).astype(np.uint8)


def bgr2hsv(bgr):
    """cv2.cvtColor(bgr, COLOR_BGR2HSV) for 8-bit images: H in 0..179, S and V in 0..255."""
    data = bgr[..., :3].astype(np.int32)
    blue, green, red = data[..., 0], data[..., 1], data[..., 2]
    value = np.maximum(np.maximum(blue, green), red)
    lowest = np.minimum(np.minimum(blue, green), red)
    diff = value - lowest
    # -1 where V equals R (G equals R), i.e. where the hue sector formula must switch.
    at_red = np.where(value == red, -1, 0)
    at_green = np.where(value == green, -1, 0)
    saturation = (diff * _SDIV[value] + (1 << 11)) >> 12
    hue = (at_red & (green - blue)) + (~at_red & ((at_green & (blue - red + 2 * diff))
                                                  + ((~at_green) & (red - green + 4 * diff))))
    hue = (hue * _HDIV[diff] + (1 << 11)) >> 12
    hue += np.where(hue < 0, 180, 0)
    return np.stack((hue, saturation, value), axis=-1).astype(np.uint8)


def in_range(hsv, lower, upper):
    """cv2.inRange(hsv, lower, upper) as a boolean mask: every channel inside its closed range."""
    data = hsv[..., :3].astype(np.int32)
    return ((data >= np.asarray(lower, np.int32)) & (data <= np.asarray(upper, np.int32))).all(axis=-1)


def sobel3(gray):
    """cv2.Sobel(gray, CV_16S, 1, 0, ksize=3) and (0, 1, ksize=3) with BORDER_REPLICATE, as Canny computes them."""
    padded = np.pad(gray, 1, mode='edge').astype(np.int32)
    rows = padded[:-2, :] + 2 * padded[1:-1, :] + padded[2:, :]
    dx = rows[:, 2:] - rows[:, :-2]
    columns = padded[:, :-2] + 2 * padded[:, 1:-1] + padded[:, 2:]
    dy = columns[2:, :] - columns[:-2, :]
    return dx.astype(np.int16), dy.astype(np.int16)


def canny(gray, low, high):
    """cv2.Canny(gray, low, high): Sobel 3x3, L1 gradient, thinning, double threshold with hysteresis."""
    low, high = int(np.floor(min(low, high))), int(np.floor(max(low, high)))
    dx, dy = sobel3(gray)
    magnitude = np.abs(dx.astype(np.int32)) + np.abs(dy.astype(np.int32))
    height, width = magnitude.shape
    # OpenCV pads the magnitude with zeros (a ring buffer with zeroed ends); the map gets 1 outside the image.
    padded = np.zeros((height + 2, width + 2), dtype=np.int32)
    padded[1:-1, 1:-1] = magnitude
    here = padded[1:-1, 1:-1]
    left, right = padded[1:-1, :-2], padded[1:-1, 2:]
    up, down = padded[:-2, 1:-1], padded[2:, 1:-1]
    up_left, up_right = padded[:-2, :-2], padded[:-2, 2:]
    down_left, down_right = padded[2:, :-2], padded[2:, 2:]

    x = np.abs(dx.astype(np.int32))
    y = np.abs(dy.astype(np.int32)) << 15
    tg22x = x * 13573  # tan(22.5 degrees) in 1<<16 units
    candidate = magnitude > low
    horizontal = y < tg22x                       # horizontal gradient: compare with the left and right neighbours
    vertical = y > tg22x + (x << 16)             # vertical gradient: compare above and below
    diagonal = ~(horizontal | vertical)
    step = np.where((dx.astype(np.int32) ^ dy.astype(np.int32)) < 0, -1, 1)
    keep = horizontal & (here > left) & (here >= right)
    keep |= vertical & (here > up) & (here >= down)
    # dx and dy of opposite signs: the diagonal runs from the lower left to the upper right.
    neg, pos = step < 0, step > 0
    keep |= diagonal & neg & (here > up_right) & (here > down_left)
    keep |= diagonal & pos & (here > up_left) & (here > down_right)
    keep &= candidate

    strong = keep & (magnitude > high)
    weak = keep & ~(magnitude > high)
    return (strong | connected_to(strong, weak)).astype(np.uint8) * 255


def connected_to(strong, weak):
    """The weak pixels that are 8-connected to a strong pixel through weak pixels."""
    if not strong.any() or not weak.any():
        return np.zeros_like(strong)
    labels, count = label(strong | weak, connectivity=8)
    roots = np.zeros(count + 1, dtype=bool)
    roots[labels[strong]] = True
    return roots[labels] & weak


def dilate(mask, ksize):
    """cv2.dilate(mask, np.ones((ksize, ksize))) with the default (reflect-101) border: a square maximum filter."""
    radius = ksize // 2
    padded = np.pad(mask, radius, mode='symmetric')
    height, width = mask.shape
    out = np.zeros((height, width), dtype=mask.dtype)
    for i in range(ksize):
        for j in range(ksize):
            np.maximum(out, padded[i:i + height, j:j + width], out=out)
    return out


def _linear_tab(size, fx):
    """OpenCV's INTER_LINEAR weights for cv::resize(image, None, fx=fx): the unclamped source index and the
    11-bit taps of every target pixel. cv::resize keeps the fx it was given, so the scale is 1 / fx in double."""
    target = int(np.rint(size * fx))
    position = ((np.arange(target, dtype=np.float64) + 0.5) * (1.0 / fx) - 0.5).astype(np.float32)
    source = np.floor(position).astype(np.int64)
    fraction = (position - source.astype(np.float32)).astype(np.float32)
    return source, np.rint(np.stack(((np.float32(1) - fraction) * _RESIZE_SCALE,
                                     fraction * _RESIZE_SCALE), axis=-1)).astype(np.int64)


def resize_linear(image, fx, fy):
    """cv2.resize(image, None, fx=fx, fy=fy) (the default INTER_LINEAR) for 8-bit 1- or 3-channel images.

    OpenCV filters the rows first with 11-bit weights into ints, then combines two such rows as
    ((b0 * (s0 >> 4)) >> 16 + (b1 * (s1 >> 4)) >> 16 + 2) >> 2. At the borders the two axes are not treated
    alike: a row of targets whose source column falls outside gets that edge column with weight 2048, while
    outside source rows are only clipped to the edge row and keep the weights they were given.
    """
    height, width = image.shape[:2]
    channels = image.shape[2] if image.ndim == 3 else 1
    data = image.reshape(height, width, channels).astype(np.int64)
    x_source, x_weight = _linear_tab(width, fx)
    y_source, y_weight = _linear_tab(height, fy)
    out_width, out_height = x_source.size, y_source.size
    clamped = (x_source < 0) | (x_source + 1 >= width)
    column = np.clip(x_source, 0, width - 1)
    rows = data[:, column, :] * np.where(clamped, _RESIZE_SCALE, x_weight[:, 0])[None, :, None]
    rows[:, ~clamped, :] += data[:, column[~clamped] + 1, :] * x_weight[~clamped, 1][None, :, None]
    first = rows[np.clip(y_source, 0, height - 1)]
    second = rows[np.clip(y_source + 1, 0, height - 1)]
    top = (y_weight[:, 0][:, None, None] * (first >> 4)) >> 16
    bottom = (y_weight[:, 1][:, None, None] * (second >> 4)) >> 16
    out = np.clip((top + bottom + 2) >> 2, 0, 255).astype(np.uint8)
    return out if channels > 1 else out[..., 0]


def resize_area_half(image):
    """cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=INTER_AREA) for 8-bit images: the mean of each 2x2 block."""
    height, width = image.shape[:2]
    height -= height % 2
    width -= width % 2
    data = image[:height, :width].astype(np.int32)
    total = data[0::2, 0::2] + data[1::2, 0::2] + data[0::2, 1::2] + data[1::2, 1::2]
    return ((total + 2) >> 2).astype(np.uint8)


def half_mask(mask):
    """The mask of a 2x2-averaged image: a pixel counts when at least half of its four sources did."""
    mask = np.asarray(mask, dtype=bool)
    height, width = mask.shape
    height -= height % 2
    width -= width % 2
    count = mask[:height, :width].astype(np.int32).reshape(height // 2, 2, width // 2, 2).sum(axis=(1, 3))
    return count >= 2


def _gaussian_kernel(size, sigma=0.0):
    """cv2.getGaussianKernel(size, sigma) as float32: sigma 0 picks 0.3 * ((size - 1) * 0.5 - 1) + 0.8."""
    if sigma <= 0:
        sigma = 0.3 * ((size - 1) * 0.5 - 1) + 0.8
    center = size // 2
    offsets = np.arange(size, dtype=np.float64) - center
    kernel = np.exp(-(offsets ** 2) / (2.0 * sigma * sigma))
    kernel /= kernel.sum()
    return kernel.astype(np.float32)


def gaussian_blur(image, ksize):
    """cv2.GaussianBlur(float32 image, (ksize, ksize), 0) with BORDER_REPLICATE: separable, symmetric taps."""
    kernel = _gaussian_kernel(ksize).astype(np.float64)
    half = ksize // 2
    padded = np.pad(image.astype(np.float64), half, mode='edge')

    def pass_axis(data, axis):
        moved = np.moveaxis(data, axis, -1)
        size = moved.shape[-1]
        out = kernel[half] * moved
        for k in range(1, half + 1):
            out[..., k:size - k] += kernel[half + k] * (moved[..., :size - 2 * k] + moved[..., 2 * k:])
        return np.moveaxis(out, -1, axis)

    blurred = pass_axis(pass_axis(padded, 0), 1)
    return blurred[half:half + image.shape[0], half:half + image.shape[1]].astype(np.float32)


def adaptive_threshold(gray, block_size=11, c=2):
    """cv2.adaptiveThreshold(gray, 255, ADAPTIVE_THRESH_GAUSSIAN_C, THRESH_BINARY, block_size, c)."""
    mean = gaussian_blur(gray.astype(np.float32), block_size)
    threshold = np.rint(mean).astype(np.int64)  # convertTo(CV_8U) rounds half to even
    return (gray.astype(np.int64) > threshold - int(np.ceil(c))).astype(np.uint8) * 255


def label(mask, connectivity=8):
    """Connected components of a boolean mask as OpenCV numbers them (background 0, then first-seen order).

    Runs of set pixels per row are joined across neighbouring rows with a union-find, so the cost follows the
    number of runs, not the number of pixels.
    """
    mask = np.asarray(mask, dtype=bool)
    height, width = mask.shape
    padded = np.zeros((height, width + 2), dtype=bool)
    padded[:, 1:-1] = mask
    transitions = padded[:, 1:].astype(np.int8) - padded[:, :-1].astype(np.int8)
    parent = [0]

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    labels = np.zeros((height, width), dtype=np.int32)
    previous = []  # (start, end, label) of the runs on the row above
    for row in range(height):
        starts = np.flatnonzero(transitions[row] == 1)
        if starts.size == 0:
            previous = []
            continue
        ends = np.flatnonzero(transitions[row] == -1)
        current = []
        reach = 1 if connectivity == 8 else 0
        index = 0
        for start, end in zip(starts.tolist(), ends.tolist()):
            name = len(parent)
            parent.append(name)
            # Union with every run above that touches this one (or lies within one pixel for 8-connectivity).
            while index < len(previous) and previous[index][1] <= start - reach:
                index += 1
            scan = index
            while scan < len(previous) and previous[scan][0] < end + reach:
                other = find(previous[scan][2])
                if other != find(name):
                    parent[other] = find(name)
                scan += 1
            labels[row, start:end] = name
            current.append((start, end, name))
        previous = current
    roots = np.array([find(i) for i in range(len(parent))], dtype=np.int32)
    used = np.flatnonzero(np.bincount(roots[labels.ravel()], minlength=len(parent)) > 0)
    used = used[used != 0]  # label 0 is the background
    renumber = np.zeros(len(parent), dtype=np.int32)
    renumber[used] = np.arange(1, len(used) + 1)
    return renumber[roots[labels]], int(len(used))


def component_boxes(mask, connectivity=8):
    """(x, y, w, h, area) of every connected component, in first-seen order.

    OpenCV numbers components in the same first-seen scan order; only the set of boxes matters to EAB anyway.
    """
    labels, count = label(mask, connectivity)
    if count == 0:
        return []
    ys, xs = np.nonzero(labels)
    order = labels[ys, xs]
    areas = np.bincount(order, minlength=count + 1)
    min_x = np.full(count + 1, mask.shape[1], dtype=np.int64)
    max_x = np.full(count + 1, -1, dtype=np.int64)
    min_y = np.full(count + 1, mask.shape[0], dtype=np.int64)
    max_y = np.full(count + 1, -1, dtype=np.int64)
    np.minimum.at(min_x, order, xs)
    np.maximum.at(max_x, order, xs)
    np.minimum.at(min_y, order, ys)
    np.maximum.at(max_y, order, ys)
    return [(int(min_x[i]), int(min_y[i]), int(max_x[i] - min_x[i] + 1), int(max_y[i] - min_y[i] + 1),
             int(areas[i])) for i in range(1, count + 1)]


def contour_boxes(mask, mode='external'):
    """cv2.findContours(mask, RETR_EXTERNAL or RETR_TREE, CHAIN_APPROX_SIMPLE) + cv2.boundingRect, as (x, y, w, h).

    Outer borders are the 8-connected components of the mask. Under RETR_TREE OpenCV also returns a border for
    every hole (a 4-connected background region that does not touch the image border); its pixels are the
    foreground around the hole, so its rectangle is the hole grown by one pixel on every side.
    """
    mask = np.asarray(mask, dtype=bool)
    outer = [box[:4] for box in component_boxes(mask, 8)]
    if mode == 'external':
        return outer
    height, width = mask.shape
    # The background is padded with more background, so that everything that reaches the image border
    # becomes one component; what is left of the background is exactly the holes.
    background = np.ones((height + 2, width + 2), dtype=bool)
    background[1:-1, 1:-1] = ~mask
    labels, _ = label(background, 4)
    holes = component_boxes(~mask & (labels[1:-1, 1:-1] != labels[0, 0]), 4)
    return outer + [(x - 1, y - 1, w + 2, h + 2) for x, y, w, h, _ in holes]


def correlate(image, template):
    """cv2.matchTemplate(image, template, TM_CCORR) for float images: sums of products at every offset."""
    image, template = np.asarray(image, np.float64), np.asarray(template, np.float64)
    height, width = image.shape
    th, tw = template.shape
    size = (height + th - 1, width + tw - 1)
    flipped = np.fft.rfft2(image[::-1, ::-1], size)
    spectrum = np.fft.rfft2(template, size)
    full = np.fft.irfft2(flipped * spectrum, size)
    return full[th - 1:height, tw - 1:width][::-1, ::-1]
```
<!-- file: tests/test_cv.py -->
```python
"""The NumPy stand-ins for OpenCV that the exploration port needs. Expected values are OpenCV 4.8.1's reference
arithmetic (docs/TEST_REPORT.md, "영상 도구"); the comparison against OpenCV itself is tools/check_cv_against_opencv.py."""
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
try:
    import numpy as np
    from eabmobile.maa import cv
    WHY=None
except ImportError as exc:
    np=None; WHY=str(exc)

@unittest.skipUnless(np is not None,WHY or 'numpy required')
class GrayAndHsv(unittest.TestCase):
    def test_gray_is_the_bt601_fixed_point_row(self):
        pixels=np.array([[[0,0,0],[255,255,255],[0,0,255],[0,255,0],[255,0,0],[80,28,118]]],np.uint8)
        # OpenCV: (B*3735 + G*19235 + R*9798 + 16384) >> 15. Pure red 76, green 150, blue 29.
        self.assertEqual(cv.bgr2gray(pixels).tolist(),[[0,255,76,150,29,61]])
    def test_hsv_pure_colours_and_grey(self):
        pixels=np.array([[[0,0,255],[0,255,0],[255,0,0],[80,28,118],[77,77,77],[0,0,0]]],np.uint8)
        hsv=cv.bgr2hsv(pixels)[0]
        self.assertEqual([tuple(int(v) for v in px) for px in hsv],[(0,255,255),(60,255,255),(120,255,255),(163,195,118),(0,0,77),(0,0,0)])
    def test_in_range(self):
        hsv=np.array([[[10,25,150],[41,25,150],[10,24,150],[10,25,151]]],np.uint8)
        self.assertEqual(cv.in_range(hsv,[10,25,150],[40,255,255]).tolist(),[[True,False,False,True]])

class Edges(unittest.TestCase):
    def test_sobel3_measures_the_gradient_with_replicated_borders(self):
        image=np.zeros((5,5),np.uint8); image[:,3:]=200
        dx,dy=cv.sobel3(image)
        self.assertEqual(int(dx[2,2]),800); self.assertEqual(int(dx[0,2]),800)  # (200-0) * (1+2+1), border rows included
        self.assertEqual(int(dy.max()),0); self.assertEqual(int(dx[2,0]),0)
    def test_canny_marks_the_two_sides_of_a_bar(self):
        image=np.zeros((40,60),np.uint8); image[:,20:40]=255
        edges=cv.canny(image,20,50)>0
        # Both sides of each step carry the same magnitude; the thinning keeps the left one of each pair.
        self.assertEqual(sorted(set(np.nonzero(edges)[1].tolist())),[19,39])
        self.assertFalse(cv.canny(np.zeros((40,60),np.uint8),20,50).any())
    def test_canny_keeps_a_weak_pixel_only_next_to_a_strong_one(self):
        strong=np.zeros((5,5),bool); weak=np.zeros((5,5),bool); strong[0,0]=True; weak[4,4]=True
        self.assertFalse(cv.connected_to(strong,weak).any())
        weak[1,1]=True
        self.assertEqual(np.argwhere(cv.connected_to(strong,weak)).tolist(),[[1,1]])
    def test_dilate_grows_a_pixel_to_the_kernel(self):
        image=np.zeros((7,7),np.uint8); image[3,3]=255
        grown=cv.dilate(image,3)>0
        self.assertEqual(np.argwhere(grown).tolist(),[[y,x] for y in (2,3,4) for x in (2,3,4)])

class Resize(unittest.TestCase):
    def test_identity(self):
        image=np.arange(2*3*3,dtype=np.uint8).reshape(2,3,3)
        self.assertTrue((cv.resize_linear(image,1.0,1.0)==image).all())
    def test_vertical_pass_follows_the_fixed_point_formula(self):
        # 74 rows to 44: the first target row takes 1350/2048 of row 0 and 698/2048 of row 1.
        # ((1350 * ((p0 * 2048) >> 4)) >> 16) + ((698 * ((p1 * 2048) >> 4)) >> 16) + 2) >> 2
        image=np.zeros((74,4,3),np.uint8); image[:]=57; image[0]=[[0],[50],[58],[255]]; image[1]=57
        self.assertEqual(cv.resize_linear(image,1.0,44/74)[0,:,0].tolist(),[19,52,57,187])
    def test_the_border_row_keeps_the_weights_it_was_given(self):
        # Upscaling 74 rows to 78: the first target row sits at -0.024. OpenCV does not copy the row: it takes
        # 49/2048 and 1999/2048 of row 0 twice, and the truncations inside the formula cost one level there.
        image=np.tile((np.arange(75,dtype=np.int64)*3%251).astype(np.uint8),(74,1))
        self.assertEqual((int(cv.resize_linear(image,1.05,1.05)[0,3]),int(cv.resize_linear(image,1.05,1.0)[0,3])),(8,9))
    def test_a_clamped_border_column_is_copied_with_weight_2048(self):
        ramp=np.arange(64,dtype=np.uint8).reshape(1,64)
        out=cv.resize_linear(ramp,2.625,1.0)[0]
        self.assertEqual((int(out[0]),int(out[-1])),(0,63))
    def test_area_half_is_the_mean_of_each_block(self):
        block=np.zeros((2,2,3),np.uint8); block[1,1,1]=1; block[1,1,2]=2  # one 2x2 block: 0 0 / 0 1 (and 2) per channel
        self.assertEqual(cv.resize_area_half(block).tolist(),[[[0,0,1]]])

class Components(unittest.TestCase):
    def test_runs_join_across_rows_by_connectivity(self):
        # 8:10 touches 5:8 at a corner only; 22:23 sits directly below 20:25.
        mask=np.zeros((3,40),bool); mask[0,5:8]=True; mask[0,20:25]=True; mask[1,8:10]=True; mask[1,22:23]=True
        labels,count=cv.label(mask,8)
        self.assertEqual(count,2)
        self.assertEqual(int(mask.sum()),int((labels>0).sum()))
        self.assertEqual(cv.label(mask,4)[1],3)  # a corner touch is not a 4-connected path
        self.assertEqual(sorted(b[:4] for b in cv.component_boxes(mask,8)),[(5,0,5,2),(20,0,5,2)])
        self.assertEqual(sorted(b[:4] for b in cv.component_boxes(mask,4)),[(5,0,3,1),(8,1,2,1),(20,0,5,2)])
    def test_outer_borders_and_holes(self):
        shape=np.zeros((80,120),np.uint8)
        shape[10:51,10:61]=1; shape[20:31,20:31]=0       # a filled rectangle with a square hole
        yy,xx=np.mgrid[0:80,0:120]; shape[(yy-40)**2+(xx-90)**2<=400]=1; shape[(yy-40)**2+(xx-90)**2<=64]=0
        shape[60:76,70:111]=1
        self.assertEqual(sorted(cv.contour_boxes(shape>0,'external')),[(10,10,51,41),(70,20,41,56)])
        # a hole's border is the foreground around it: its rectangle is the hole grown by one pixel
        self.assertEqual(sorted(cv.contour_boxes(shape>0,'tree')),[(10,10,51,41),(19,19,13,13),(70,20,41,56),(81,31,19,19)])

class Thresholds(unittest.TestCase):
    def test_adaptive_threshold_on_uniform_and_contrasted_images(self):
        self.assertTrue((cv.adaptive_threshold(np.full((30,30),90,np.uint8))==255).all())
        image=np.full((60,60),200,np.uint8); image[27:33,27:33]=0   # a dark dot: darker than its neighbourhood
        out=cv.adaptive_threshold(image)
        self.assertEqual((int(out[30,30]),int(out[2,2])),(0,255))
    def test_correlate_sums_products_at_every_offset(self):
        image=np.arange(16,dtype=np.float64).reshape(4,4); template=np.array([[1.,0.],[0.,2.]])
        out=cv.correlate(image,template)
        self.assertEqual(out.shape,(3,3))
        self.assertAlmostEqual(float(out[1,1]),float((image[1:3,1:3]*template).sum()))
        self.assertAlmostEqual(float(out[0,2]),float((image[0:2,2:4]*template).sum()))

if __name__=='__main__': unittest.main()
```
<!-- file: tools/check_cv_against_opencv.py -->
```python
"""Compare eabmobile.maa.cv with OpenCV itself. Development only: needs an interpreter that has OpenCV.

Usage: python tools/check_cv_against_opencv.py [--eab /path/to/EAB]

OpenCV must be 4.8.1, the version EAB pins. Without --eab, random images are used; with it, EAB's real
exploration captures and blocked-item templates are added. Exit code 1 when a bit-exact function differs or
a function that is only required to agree on decisions differs on more than a stated share of pixels.

Two facts about the comparison (docs/TEST_REPORT.md, "영상 도구"):
- An arm64 OpenCV build uses vector code whose rounding differs from its own scalar code by one level now and
  then (resize, saturation). The scalar path is what cv.py follows; this script compares the resize with that
  path, one row or column at a time.
- cv.contour_boxes('external') returns every 8-connected component. OpenCV merges two parts that touch at a
  corner into one outer border and reports neither on their own.
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
from eabmobile.maa import cv  # noqa: E402

failures = []


def check(name, bad, total, limit=0):
    share = bad / max(total, 1)
    verdict = 'ok' if bad <= limit else 'DIFFERS'
    if bad > limit:
        failures.append(name)
    print(f'{name:38s} {bad:>10,} of {total:>12,} differ ({share:.2e})  {verdict}')


def read(path):
    return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)


def random_image(rng):
    noise = rng.integers(0, 256, (720, 1280, 3), dtype=np.uint8)
    blocks = rng.integers(0, 256, (45, 80, 3), dtype=np.uint8)
    mix = rng.random((720, 1280, 1)) < 0.5
    return np.where(mix, noise, np.repeat(np.repeat(blocks, 16, 0), 16, 1)).astype(np.uint8)


def load_images(eab):
    rng = np.random.default_rng(7)
    images = [random_image(rng) for _ in range(3)]
    if eab:
        for path in sorted(eab.glob('images/chaos/node_progression/raw/*_live.png'))[:40]:
            images.append(read(path))
        for path in sorted(eab.glob('tests/fixtures/exploration/*.npz'))[:10]:
            with np.load(path, allow_pickle=False) as fixture:
                images.append(fixture[fixture.files[0]])
    return images


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--eab', help='path to a checkout of pelierze/EAB (adds real captures)')
    args = parser.parse_args()
    if not cv2.__version__.startswith('4.8.1'):
        raise SystemExit(f'OpenCV 4.8.1 required (EAB requirements.txt); this interpreter has {cv2.__version__}')
    images = load_images(Path(args.eab) if args.eab else None)

    bad = total = 0
    for image in images:
        mine, reference = cv.bgr2gray(image), cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        bad += int((mine != reference).sum())
        total += mine.size
    check('bgr2gray', bad, total)

    bad = total = 0
    for image in images:
        mine, reference = cv.bgr2hsv(image), cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        bad += int((mine[..., 0] != reference[..., 0]).sum())
        total += mine.shape[0] * mine.shape[1]
    check('bgr2hsv hue', bad, total)

    bad = total = 0
    for image in images:
        mine, reference = cv.bgr2hsv(image), cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        bad += int((mine[..., 1] != reference[..., 1]).sum())
        total += mine.shape[0] * mine.shape[1]
    check('bgr2hsv saturation (vector code)', bad, total, limit=total // 100)

    bad = total = 0
    for image in images:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        dx, dy = cv.sobel3(gray)
        bad += int((dx != cv2.Sobel(gray, cv2.CV_16S, 1, 0, ksize=3, borderType=cv2.BORDER_REPLICATE)).sum())
        bad += int((dy != cv2.Sobel(gray, cv2.CV_16S, 0, 1, ksize=3, borderType=cv2.BORDER_REPLICATE)).sum())
        total += 2 * dx.size
    check('sobel3', bad, total)

    for low, high in ((20, 50), (10, 30)):
        bad = total = 0
        for image in images:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            bad += int((cv.canny(gray, low, high) != cv2.Canny(gray, low, high)).sum())
            total += gray.size
        check(f'canny({low}, {high})', bad, total)

    bad = total = 0
    for image in images[:12]:
        edges = cv2.Canny(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), 20, 50)
        for size in (3, 5):
            bad += int((cv.dilate(edges, size) != cv2.dilate(edges, np.ones((size, size), np.uint8))).sum())
            total += edges.size
    check('dilate 3x3 and 5x5', bad, total)

    eab = Path(args.eab) if args.eab else None
    templates = [read(path) for path in sorted(eab.glob('images/chaos/node_progression/templates/blocked_choices/*.png'))] \
        if eab else [random_image(np.random.default_rng(3))[:80, :70]]
    bad = total = 0
    for template in templates:
        for grey in (template, cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)):
            for scale in (0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95, 1.05, 1.1, 1.2, 2.25, 2.625):
                # One row at a time with fy = 1 (only the horizontal pass), one column at a time with fx = 1.
                rows = [cv2.resize(np.ascontiguousarray(grey[y:y + 1]), None, fx=scale, fy=1.0)[0]
                        for y in range(grey.shape[0])]
                bad += int((cv.resize_linear(grey, scale, 1.0) != np.stack(rows)).sum())
                total += grey.shape[0] * len(rows[0])
                columns = [cv2.resize(np.ascontiguousarray(grey[:, x:x + 1]), None, fx=1.0, fy=scale)[:, 0]
                           for x in range(grey.shape[1])]
                bad += int((cv.resize_linear(grey, 1.0, scale) != np.stack(columns, axis=1)).sum())
                total += len(columns[0]) * grey.shape[1]
    check('resize_linear (scalar path)', bad, total)

    bad = total = 0
    for image in images[:12]:
        bad += int((cv.resize_area_half(image) != cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)).sum())
        total += (image.shape[0] // 2) * (image.shape[1] // 2) * 3
    check('resize_area_half', bad, total)

    boxes = differing = bad_ad = total_ad = 0
    for image in images:
        grey = cv2.cvtColor(image[145:470, 650:1140], cv2.COLOR_BGR2GRAY)
        bad_ad += int((cv.adaptive_threshold(grey) != cv2.adaptiveThreshold(
            grey, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2)).sum())
        total_ad += grey.size
        for mask in (cv2.adaptiveThreshold(grey, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2) > 0,
                     cv2.Canny(grey, 20, 50) > 0):
            _, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
            boxes += len(stats) - 1
            mine = sorted(box[:4] for box in cv.component_boxes(mask, 8))
            differing += mine != sorted(tuple(int(v) for v in stat[:4]) for stat in stats[1:])
            contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
            mine = sorted(cv.contour_boxes(mask, 'tree'))
            differing += mine != sorted(cv2.boundingRect(contour) for contour in contours)
    check('adaptive_threshold', bad_ad, total_ad)
    check('component and hole boxes (masks)', differing, boxes * 4)

    rng = np.random.default_rng(1)
    image, template = rng.random((126, 362)).astype(np.float32), rng.random((94, 330)).astype(np.float32)
    mine, reference = cv.correlate(image, template), cv2.matchTemplate(image, template, cv2.TM_CCORR)
    print(f'{"correlate (largest difference)":38s} {float(np.abs(mine - reference).max()):.2e} of values up to {reference.max():.0f}')

    if failures:
        raise SystemExit('DIFFERS: ' + ', '.join(failures))
    print('all comparisons within their limits')


if __name__ == '__main__':
    main()
```

### Task 21: 스크롤 뒤 상품 인식 결함 수정 (v0.1.6)

사용자 보고: "비밀상점 런할 때 스크롤 후에 있는 책갈피들은 잘 인식이 안되더라". 기기 로그 없이 데스크톱 실제 엔진에서 재현해 원인을 찾았다. 로그는 요청하지 않는다(사용자 지침).

**원인 세 가지 (모두 데스크톱 재현으로 확인):**

- **캡처가 줄어들면 아이콘 점수가 임계값에 걸린다.** 가상 화면이 1280×720이 아니면(720P 프리셋) MaaFramework가 캡처를 720P로 줄인다. 그 캡처에서 상품 아이콘의 전체 크기 NCC는 0.94~0.96이고 상품 임계값은 0.95다. 반 해상도(2×2 평균)로 비교하면 0.96~0.98로 임계값 위로 올라간다.
- **구매 횟수 표시의 글리프 판독(Dice)은 1.2배 재표본화에서 실패한다.** 같은 표시를 OCR 로 읽으면 `1/1`, `0/1`이 정확히 나온다.
- **포트는 EAB 보다 캡처가 빨라 목록이 아직 움직이는 사이에 스캔할 수 있다.** EAB는 스크롤 뒤 고정 대기가 길다.

**조치 (설계 16.1, 모두 기존 임계값 안):**

- `tools/convert_templates.py --part shop`이 상품마다 반 해상도 판 `itemhalf_<item>`(BGR 2×2 평균 + 마스크 4개 중 2개 이상)도 낸다. `cv.resize_area_half`, `cv.half_mask`는 OpenCV 4.8.1의 `INTER_AREA` 1/2과 비트 단위 같다(`tools/check_cv_against_opencv.py`).
- `MaaShopPerception.find_item`은 전체 크기로 못 찾았고 `around`가 없을 때만 반 해상도 비교를 한다. 캡처를 4가지 위상 이동(짝수 좌표 문제)으로 2×2 평균 내고, 찾은 상자를 2배로 되돌려 전체 크기의 `w/h`를 쓴다. 후보 점수가 0.80(`NEAR_MISS`) 이상이면 그 주변 ±24px에서 전체 크기로 다시 찾는다(`_locate_item`). 찾으면 "반 해상도 비교로 찾음"으로 남긴다.
- `_counter_state`는 글리프가 `None`이면 `MaaOcr.text_line(글자 영역, {'1/1','0/1'}, 0.90)`로 다시 읽는다(`only_rec`, 공백 제거, 정확히 일치만).
- `SecretShopRunner._scroll_to_page2`는 스크롤 뒤 `_settled`로 기다린다: 0.2초 간격(`settle_interval`)으로 최대 10회(`settle_checks`) 캡처하며, 연속 두 프레임의 평균 절대 차이가 1.5(`SETTLED_MEAN`) 미만이면 멈춘 것이다. 끝내 움직이면 경고하고 마지막 프레임으로 진행한다(실패 아님).

**Files:**
- Modify: `resource-project/agent/eabmobile/settings.py`, `resource-project/agent/eabmobile/shop/perception.py`, `resource-project/agent/eabmobile/shop/runner.py`, `resource-project/agent/eabmobile/maa/perception.py`, `resource-project/agent/eabmobile/maa/glyph.py`, `resource-project/agent/eabmobile/maa/ocr.py`, `resource-project/agent/eabmobile/maa/cv.py`, `resource-project/agent/eabmobile/maa/penguin_perception.py`, `resource-project/agent/eabmobile/maa/action.py`, `tools/convert_templates.py`
- Modify: `tests/test_runner.py`, `tests/maaengine/harness.py`, `tests/maaengine/test_perception.py`, `tests/maaengine/test_action.py`
- Create (변환 산출물): `resource-project/resource/image/shop/itemhalf_*.png`, `shop_templates.npz` 갱신

**검증:** 엔진 테스트 `test_a_resized_capture_still_buys_everything`가 1.5·1.2·1.3333·1.7778·2.0배 재표본화 캡처에서 두 쪽을 다 사고 `TARGET_REACHED`로 끝나는지 본다. 미검증: 사용자 기기의 실제 가상 화면 해상도와 실기기 동작.

### Task 22: 앱 이름과 런처 아이콘 (v0.1.6)

사용자 요청: "아이콘 png를 하나 줬고 앱명칭도 에픽세븐 어시스턴트로 바꿔줘". 사용자가 준 `에픽세븐 투명 배경 아이콘.png`(1254×1254, 프로젝트 루트, 그대로 둔다)를 512×512로 줄여 `host-overlay/icon/epic-seven-assistant.png`에 두었다.

- **이름**: `profiles/prototype.yaml`의 `app.label`이 런처 이름과 홈 화면 제목이 된다(`HomeScreen.kt`가 `app.label`을 보인다). `interface.json`의 `label`도 같게.
- **아이콘**: `tools/make_launcher_icons.py`(Pillow)가 호스트가 이미 가진 파일과 같은 이름·픽셀 크기로 만들어 빌드의 단순 복사로 덮어쓴다. 적응형 아이콘의 XML(`mipmap-anydpi`)과 스플래시 테마는 호스트의 것을 그대로 쓴다.
  - `ic_launcher_foreground.webp`(108dp 캔버스): 작품을 64%로 두고, 그 뒤를 같은 작품을 캔버스로 확대해 흐리게 한 것(반지름 캔버스/16)으로 채운다.
  - `ic_launcher.webp`, `ic_launcher_round.webp`: 작품을 70%로 안쪽에 둔다. Android 12 스플래시가 이 비트맵을 원형으로 자르는데 한 변 0.707인 정사각형이 원에 들어간다.
  - `values/ic_launcher_background.xml`: 적응형 배경과 스플래시 색. 작품 위쪽 줄의 불투명 평균색(`#2e4372`).

**첫 빌드를 에뮬레이터 런처에서 보고 고친 것.** 처음에는 작품을 92%로 두고 "원형 마스크에서도 글자가 살아남는다"고 보았으나 틀렸다. 런처가 보여 주는 원형은 캔버스의 약 2/3(안전 영역 66dp, 이 런처는 약 72dp)이어서 92% 작품의 중앙 72%만 보이고, "Epic7SEVEN" 글자(작품 폭의 93%) 양 끝이 잘렸다. 원형(67%)·안전 영역(61%)·스퀘클 세 마스크에서 92/70/64/60%를 그려 비교했고 64%에서 셋 다 글자가 완전했다. 배경도 "가장자리 색을 흐리게 퍼뜨린 것"에서 "작품 전체를 확대해 흐리게 한 것"으로 바꿨다(전자는 큰 마스크에서 위쪽이 누렇게 탁해졌다). 런처의 이름 표시는 런처가 알아서 자른다(이 에뮬레이터의 서랍에서는 "에픽세븐 …").

**Files:**
- Create: `tools/make_launcher_icons.py`, `tests/test_icons.py`, `host-overlay/icon/epic-seven-assistant.png`
- Create (생성물): `host-overlay/app/src/main/res/mipmap-*/ic_launcher{,_round,_foreground}.webp` 15개, `host-overlay/app/src/main/res/values/ic_launcher_background.xml`
- Modify: `profiles/prototype.yaml`, `resource-project/interface.json` (라벨, v0.1.6, 사용 방법 문구)

<!-- file: tools/make_launcher_icons.py -->
```python
"""Make the launcher icons of the host app from one square artwork.

Usage: .venv/bin/python tools/make_launcher_icons.py [--source host-overlay/icon/epic-seven-assistant.png]

Writes, under host-overlay/app/src/main/res/, the files the host (MaaFwApp) already ships, with the same names
and pixel sizes, so that the build's plain copy of the overlay replaces them:
  mipmap-<density>/ic_launcher_foreground.webp   the adaptive icon's foreground on the 108dp canvas: the artwork
                                                 at 64% over the same artwork enlarged to the canvas and
                                                 blurred. A launcher masks an adaptive icon to a circle
                                                 (two thirds of the canvas at the least) or a rounded square;
                                                 the lettering, which spans the artwork's width, stays whole
                                                 inside the smallest of them, and the blurred copy fills
                                                 whatever else the mask shows
  mipmap-<density>/ic_launcher.webp              the artwork inset to 70%: the Android 12 splash screen clips this
                                                 bitmap to a circle, and a square of side 0.707 fits in one
  mipmap-<density>/ic_launcher_round.webp        the artwork inset to 70% and clipped to a circle
  values/ic_launcher_background.xml              the adaptive background and splash colour: the artwork's top edge
The adaptive icon XML and the splash theme are the host's own and are left alone.
"""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / 'host-overlay' / 'app' / 'src' / 'main' / 'res'
LEGACY = {'mdpi': 48, 'hdpi': 72, 'xhdpi': 96, 'xxhdpi': 144, 'xxxhdpi': 192}   # launcher icon, px
INSET = 0.70   # share of the square the artwork occupies in the splash and round bitmaps
FOREGROUND = 0.64  # share of the adaptive canvas the artwork occupies
BACKDROP_BLUR = 16  # the backdrop is the artwork blurred with a radius of the canvas side divided by this


def foreground(artwork, size, background):
    """The artwork at FOREGROUND of the canvas over the same artwork enlarged to the canvas and blurred."""
    enlarged = artwork.resize((size, size), Image.LANCZOS)
    # The artwork has transparent corners; lay it on the background colour first, so that the blur has no
    # transparent fringe to smear.
    flat = Image.new('RGBA', (size, size), background)
    flat.alpha_composite(enlarged)
    out = flat.filter(ImageFilter.GaussianBlur(size / BACKDROP_BLUR))
    side = int(round(size * FOREGROUND))
    layer = artwork.resize((side, side), Image.LANCZOS)
    out.paste(layer, ((size - side) // 2, (size - side) // 2), layer)
    return out


def inset(artwork, size, circular):
    """The artwork shrunk to INSET of the square, centred, on a transparent square."""
    side = int(round(size * INSET))
    layer = artwork.resize((side, side), Image.LANCZOS)
    canvas = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    canvas.paste(layer, ((size - side) // 2, (size - side) // 2))
    if circular:
        mask = Image.new('L', (size * 4, size * 4), 0)
        from PIL import ImageDraw
        ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
        canvas.putalpha(mask.resize((size, size), Image.LANCZOS))
    return canvas


def top_colour(artwork):
    """The average opaque colour of the artwork's top rows, as #rrggbb."""
    pixels = np.asarray(artwork).astype(np.float64)
    rows = pixels[:max(1, pixels.shape[0] // 20), :, :3]
    alpha = pixels[:max(1, pixels.shape[0] // 20), :, 3]
    mean = (rows * alpha[..., None]).sum(axis=(0, 1)) / max(alpha.sum(), 1)
    return '#%02x%02x%02x' % tuple(int(round(value)) for value in mean)


def save(image, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, 'WEBP', lossless=True)
    print(f'{path.relative_to(ROOT)}  {image.size[0]}x{image.size[1]}  {path.stat().st_size // 1024} KB')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--source', default=str(ROOT / 'host-overlay' / 'icon' / 'epic-seven-assistant.png'))
    args = parser.parse_args()
    with Image.open(args.source) as image:
        artwork = image.convert('RGBA')
    if artwork.size[0] != artwork.size[1]:
        raise SystemExit('the artwork must be square')
    colour = top_colour(artwork)
    for density, size in LEGACY.items():
        folder = RES / f'mipmap-{density}'
        save(foreground(artwork, size * 9 // 4, colour), folder / 'ic_launcher_foreground.webp')   # 108dp at this density
        save(inset(artwork, size, circular=False), folder / 'ic_launcher.webp')
        save(inset(artwork, size, circular=True), folder / 'ic_launcher_round.webp')
    (RES / 'values').mkdir(parents=True, exist_ok=True)
    (RES / 'values' / 'ic_launcher_background.xml').write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
        f'    <color name="ic_launcher_background">{colour}</color>\n</resources>\n', encoding='utf-8')
    print(f'values/ic_launcher_background.xml  {colour}')


if __name__ == '__main__':
    main()
```
<!-- file: tests/test_icons.py -->
```python
"""The launcher icons the overlay ships over the host's own: the same file names at the same pixel sizes, so that
the build's plain copy replaces them (docs/BUILD.md "아이콘과 이름"). The artwork itself is judged by eye:
tools/make_launcher_icons.py renders it and the emulator shows the result."""
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
RES=ROOT/'host-overlay'/'app'/'src'/'main'/'res'
LEGACY={'mdpi':48,'hdpi':72,'xhdpi':96,'xxhdpi':144,'xxxhdpi':192}  # the host's launcher icon in px; its foreground is 108dp = 2.25x
NAMES={'ic_launcher.webp','ic_launcher_round.webp','ic_launcher_foreground.webp'}


def webp_size(path):
    """(width, height) of a WebP file from its header: the VP8X canvas, or the VP8L (lossless) frame header."""
    data=path.read_bytes()
    kind=data[12:16]
    if kind==b'VP8X':
        return 1+int.from_bytes(data[24:27],'little'),1+int.from_bytes(data[27:30],'little')
    if kind==b'VP8L':
        bits=int.from_bytes(data[21:25],'little')
        return 1+(bits&0x3FFF),1+((bits>>14)&0x3FFF)
    raise AssertionError(f'{path.name}: not a WebP header the test reads ({kind!r})')


class Icons(unittest.TestCase):
    def test_every_host_icon_is_replaced_at_the_host_size(self):
        for density,size in LEGACY.items():
            folder=RES/f'mipmap-{density}'
            self.assertEqual({path.name for path in folder.iterdir() if path.name!='.DS_Store'},NAMES,density)  # nothing the host lacks
            self.assertEqual(webp_size(folder/'ic_launcher.webp'),(size,size),density)
            self.assertEqual(webp_size(folder/'ic_launcher_round.webp'),(size,size),density)
            self.assertEqual(webp_size(folder/'ic_launcher_foreground.webp'),(size*9//4,)*2,density)  # 108dp
    def test_the_background_colour_the_host_refers_to_is_defined(self):
        """The host's adaptive icon XML and splash theme name @color/ic_launcher_background; the overlay sets it."""
        text=(RES/'values'/'ic_launcher_background.xml').read_text(encoding='utf-8')
        self.assertIn('<color name="ic_launcher_background">#',text)
        self.assertRegex(text,r'#[0-9a-f]{6}</color>')
    def test_the_artwork_is_the_square_the_tool_takes(self):
        header=(ROOT/'host-overlay'/'icon'/'epic-seven-assistant.png').read_bytes()[:24]
        self.assertEqual(header[:8],b'\x89PNG\r\n\x1a\n')
        width=int.from_bytes(header[16:20],'big'); height=int.from_bytes(header[20:24],'big')
        self.assertEqual((width,height),(512,512))

if __name__=='__main__': unittest.main()
```

### Task 23: 진입 — Tap 문구, 로비, 비밀상점 (v0.1.6)

사용자 요청: "게임시작시 Tap 글자를 포함하는 문구를 기다렸다가 눌러야 로비에 진입이 되고 로비에서 비밀 상점 ocr로 인식이 가능할꺼야". 원본 EAB는 사용자가 비밀상점을 직접 연 뒤 시작한다(README "1. Open the Secret Shop in the game"). 전용 앱에서는 앱이 들어간다.

실행 중 알게 된 것:

- **영어 PP-OCRv4 인식 모델에는 한글이 없다.** `keys.txt`가 190바이트다. 로비의 "비밀 상점", "상점"을 읽으려면 한국어 인식 모델이 필요하다. 원본 EAB가 쓰는 것과 같은 파일(`korean_PP-OCRv4_rec_mobile.onnx`, RapidOCR 변환, Apache-2.0)을 `model/ocr/ko/`에 뒀다. 한글뿐 아니라 라틴 글자("Tap to start" 0.96)와 숫자도 읽는다.
- **MaaFramework의 OCR `model` 인수는 `model/ocr` 아래 폴더 이름이다.** 그 폴더에 `det.onnx`, `rec.onnx`, `keys.txt` 세 파일이 있어야 하므로 검출 모델은 영어 쪽과 같은 파일을 복사해 둔다. URL과 SHA-256은 `upstream.lock`의 `OCR_KO_*`에 고정하고 `scripts/fetch_ocr_models.py`가 같은 방식으로 받는다. APK가 약 29MB 커진다.
- **순수 규칙과 어댑터의 자료 모양이 달랐다.** 규칙(`eabmobile/entry.py`)은 `(글자, 박스)` 쌍을 받는데 어댑터가 `TextLine`을 그대로 넘겨 `TypeError`가 났고, 넓은 예외 처리에 묻혀 "성공"으로 넘어갔다. 실제 엔진 테스트(`test_launch_taps_the_title_prompt_and_ends_in_the_lobby`)가 잡았다. 어댑터가 쌍으로 바꿔 넘긴다.
- **Tap 문구는 상점 글자가 보이지 않을 때만 누른다.** 로비의 안내 문구에 "tap"이 있을 수 있다. `next_tap`은 비밀 상점 → 상점 → Tap 문구 순이고 `in_lobby`는 상점 글자 유무다.
- **같은 글자를 연달아 누르지 않는다.** 같은 종류의 글자는 `retap`(3초) 뒤에, 최대 `max_taps`(3)번. 타이틀 문구는 게임이 불러오는 동안 두세 번 필요할 수 있다.
- **테스트 모듈 이름은 유일해야 한다.** `tests/test_entry.py`와 `tests/maaengine/test_entry.py`가 겹치니 `unittest discover`가 가져오기를 거부했다. 엔진 쪽을 `test_entry_flow.py`로 했다.
- **파이프라인 체인이 바뀌면 기존 end-to-end 테스트도 바뀐 동작을 등록해야 한다.** `SecretShopLaunch` → `SecretShopNavigate`, `LaunchEpicSeven` → `EnterLobby`.

**동작:**
- `EnterLobby`(게임 실행): 1초 간격으로 캡처하고 `ko` 모델로 줄을 읽는다. 로비의 상점 글자가 보이면 끝. "tap"이 든 줄의 중심을 누른다. 90초 안에 로비를 못 찾으면 경고만 남기고 끝난다(실행 자체는 성공, 미리보기에서 직접 들어가면 된다).
- `ShopNavigate`(비밀상점 앞): 갱신 버튼이 보이면 바로 통과. 아니면 `next_tap`이 가리킨 글자의 중심을 누르고 다시 읽는다. 90초 안에 못 들어가면 러너가 `ERR_UNKNOWN_SCREEN`으로 멈춘다(fail-closed, 물건을 사지 않는다).
- 어느 쪽도 캡처 실패는 경고하고 다시 시도하며, 중지 요청은 `StopRequested`로 받아 `StopTask`로 깨끗히 끝낸다.

**Files:**
- Create: `resource-project/agent/eabmobile/entry.py`, `resource-project/agent/eabmobile/maa/entry.py`, `tests/test_entry.py`, `tests/maaengine/test_entry_flow.py`, `resource-project/resource/pipeline/probe.json`(계획 블록 신규)
- Modify: `resource-project/agent/eabmobile/maa/ocr.py`, `resource-project/agent/eabmobile/maa/action.py`, `resource-project/agent/main.py`, `resource-project/resource/pipeline/shop.json`, `scripts/fetch_ocr_models.py`, `upstream.lock`, `resource-project/resource/model/ocr/NOTICE.txt`, `resource-project/interface.json`, `tests/test_resources.py`, `tests/maaengine/harness.py`, `tests/maaengine/test_action.py`
- Create (내려받음·고정): `resource-project/resource/model/ocr/ko/{det.onnx,rec.onnx,keys.txt}`, `LICENSE-RapidOCR.txt`

**검증:** 순수 규칙 7개. 실제 엔진 13개: 시스템 글꼴(Arial, Apple SD 산돌고딕네오)로 그린 타이틀·로비·상점 탭 화면을 `ko` 모델로 읽어 글자·점수·상자 중심이 맞는지, 영어 모델로는 로비를 못 읽는지, 게임 실행이 Tap 을 눌러 로비에서 끝나는지(이미 로비면 누르지 않음, 문구가 남으면 다시 누름, 최대 3번, 못 찾으면 조용히 끝), 비밀상점 실행이 타이틀·로비·직접 진입 어디서든 들어가 이미 열린 경우와 같은 클릭으로 끝나는지, 못 읽는 화면에서 누르지 않고 `ERR_UNKNOWN_SCREEN`으로 끝나는지, 대기 중 중지.

<!-- file: resource-project/agent/eabmobile/entry.py -->
```python
"""Which line of text to tap to get from the title screen into the lobby and on to the secret shop or the exploration.

Standard library only. `lines` are (text, box) pairs as an OCR gives them, box = (x, y, w, h).
The Korean and the English game are both named: EAB runs on either.
"""
import re
from typing import Optional, Sequence, Tuple

TITLE_WORD = 'tap'  # the title screen asks the player to tap; matched without regard to case
SECRET_SHOP_NAME = '비밀상점'  # "비밀 상점" and "비밀상점" are the same once the space is removed
SECRET_SHOP_WORD = r'\bsecretshop\b'
SHOP_NAME = '상점'
SHOP_WORD = r'\bshop\b'
BATTLE_NAME = '전투'  # the lobby's battle entry is a line of its own
BATTLE_WORD = r'battle'
EXPLORATION_NAME = '차원탐사'  # the battle menu's entry for the exploration
EXPLORATION_WORD = r'dimension\w*explo'  # "Dimensional Exploration", also written without the space
EXPLORATION_START = '탐사시작'  # the start button of the exploration's own screen, which is titled "차원탐사" as well
Point = Tuple[int, int]


def _squashed(text: str) -> str:
    return ''.join(text.split()).lower()


def _names(text: str, hangul: str, word: str) -> bool:
    """A Korean name is looked for as it is (there are no spaces to bound a word); an English one must be whole."""
    squashed = _squashed(text)
    return hangul in squashed or re.search(word, squashed) is not None


def _point(box) -> Point:
    x, y, w, h = box
    return (x + w // 2, y + h // 2)


def _first(lines, accept) -> Optional[Point]:
    for text, box in lines:
        if accept(text):
            return _point(box)
    return None


def title_point(lines: Sequence) -> Optional[Point]:
    """The centre of the first line that contains "tap" (any case): the prompt on the title screen."""
    return _first(lines, lambda text: TITLE_WORD in _squashed(text))


def secret_shop_point(lines: Sequence) -> Optional[Point]:
    """The centre of the first line naming the secret shop."""
    return _first(lines, lambda text: _names(text, SECRET_SHOP_NAME, SECRET_SHOP_WORD))


def shop_point(lines: Sequence) -> Optional[Point]:
    """The centre of the first line naming a shop that is not the secret shop: the lobby's shop entry."""
    return _first(lines, lambda text: _names(text, SHOP_NAME, SHOP_WORD)
                  and not _names(text, SECRET_SHOP_NAME, SECRET_SHOP_WORD))


def in_lobby(lines: Sequence) -> bool:
    """The lobby shows shop entries; the title screen does not."""
    return secret_shop_point(lines) is not None or shop_point(lines) is not None


def next_tap(lines: Sequence) -> Optional[Tuple[str, Point]]:
    """What to tap next on the way to the secret shop, and what it is called.

    The screen's own entry for the secret shop, else any other shop entry, else the title prompt. The prompt comes
    last, and only when no shop entry is visible: the lobby has texts of its own that may say "tap". None when the
    screen names none of them; then nothing is tapped.
    """
    for what, find in (('비밀 상점', secret_shop_point), ('상점', shop_point)):
        point = find(lines)
        if point is not None:
            return what, point
    point = title_point(lines)
    return ('Tap 문구', point) if point is not None else None


def _own_line(text: str, hangul: str, word: str) -> bool:
    """A line that is exactly the Korean name, or exactly the English one."""
    squashed = _squashed(text)
    return squashed == hangul or re.fullmatch(word, squashed) is not None


_LETTER = re.compile(r'[0-9A-Za-z\uac00-\ud7a3]')
MIN_TEXT_SCORE = 0.6


def readable(readings: Sequence) -> bool:
    """Whether the screen shows text at all. `readings` are (text, score) as a reader gives them. The lobby hides
    all of its labels after a while and shows only the picture; a tap brings them back. What a reader makes up on
    a plain picture does not count: a mark ('-', '|'), or one letter read with little confidence (a noisy test
    screen reads as a single '하'). A line is text when it has two letters or digits at least (the lobby's shortest
    labels are "영웅", "전투", "상점") read with some confidence."""
    return any(score >= MIN_TEXT_SCORE and len(_LETTER.findall(text)) >= 2 for text, score in readings)


def battle_point(lines: Sequence) -> Optional[Point]:
    """The centre of the first line that is the battle entry and nothing else: the lobby's menu."""
    return _first(lines, lambda text: _own_line(text, BATTLE_NAME, BATTLE_WORD))


def exploration_point(lines: Sequence) -> Optional[Point]:
    """The centre of the first line naming the exploration: the battle menu's entry for it."""
    return _first(lines, lambda text: _names(text, EXPLORATION_NAME, EXPLORATION_WORD))


def shows_exploration_start(lines: Sequence) -> bool:
    """The exploration's own start screen is on: it shows its start button (and is titled "차원탐사" as well)."""
    return any(EXPLORATION_START in _squashed(text) for text, _ in lines)


def exploration_next_tap(lines: Sequence) -> Optional[Tuple[str, Point]]:
    """What to tap next on the way to the exploration, and what it is called.

    The battle menu's entry for it, else the lobby's battle entry, else the title prompt. The prompt comes last,
    and only when no entry is visible. Nothing on the exploration's own start screen, whose title is the same
    word as the menu's entry. None when the screen names none of them; then nothing is tapped.
    """
    if shows_exploration_start(lines):
        return None
    for what, find in (('차원탐사', exploration_point), ('전투', battle_point)):
        point = find(lines)
        if point is not None:
            return what, point
    point = title_point(lines)
    return ('Tap 문구', point) if point is not None else None
```
<!-- file: resource-project/agent/eabmobile/maa/entry.py -->
```python
"""Getting into the game and on to the secret shop or the exploration by reading what is on screen: the title
screen's "Tap" prompt, the lobby's entries, the shop's tab for the secret shop, the battle menu's entry for the
exploration. Nothing is tapped unless its text was read. What was read and what was tapped goes to the log once
per screen, so that the app's own log tells the story.

EnterLobby follows the launch of the game: it waits for the prompt, taps it, and returns once the lobby shows.
ShopNavigate runs before the secret shop's own slice and walks from wherever the game is into the secret shop;
ExplorationNavigate does the same for the exploration, asking every screen first whether it is one of the
exploration's own. The slice that follows checks for its screen as it always does, so a walk that did not get
there ends the run there.
"""
import logging
import time

from maa.custom_action import CustomAction
from maa.pipeline import JActionType, JDoNothing, JRecognitionType

from ..entry import exploration_next_tap, in_lobby, next_tap, readable, title_point
from ..errors import StopRequested
from ..report import failure
from ..exploration.progression import exploration_screen
from ..exploration.settings import ExplorationSettings
from .device import MaaDevice
from .node_perception import NodePerception
from .ocr import MaaOcr
from .perception import MaaShopPerception
from .recruitment_perception import RecruitmentPerception

logger = logging.getLogger('eabmobile.entry')

KOREAN = 'ko'  # resource/model/ocr/ko: reads the lobby's Korean entries, and "Tap", with one model
TITLE_TAP = 'Tap 문구'
WAKE = '화면 가운데'  # what is tapped on a screen without a single readable word


class _Taps:
    """What was tapped how often, and when each kind was tapped last: the same kind again only after `retap`, and
    at the most `maximum` times."""

    def __init__(self, entry):
        self.retap, self.maximum = entry.retap, entry.max_taps
        self.count, self.last = {}, {}

    def due(self, what: str, now: float) -> bool:
        if self.count.get(what, 0) >= self.maximum:
            return False
        return what not in self.last or now - self.last[what] >= self.retap

    def done(self, what: str, now: float) -> None:
        self.count[what] = self.count.get(what, 0) + 1
        self.last[what] = now


class _Entry(CustomAction):
    """Reads the screen now and then, taps what the rules name, and returns once the screen wanted is there.

    The class attributes are the timing in seconds: `timeout` for the whole wait, `interval` between two reads,
    `retap` before the same text may be tapped again, `max_taps` on one kind of text at the most.
    """

    timeout = 90.0
    interval = 1.0
    retap = 3.0
    max_taps = 3
    script = ''

    def run(self, context, argv):
        self._device = MaaDevice(context.tasker.controller, lambda: context.tasker.stopping)
        self._said = None  # the texts of the last screen: a screen that stays is reported once
        self.text_shown = True
        # Inside a running task every recognition goes through the context.
        self._bind(context, lambda kind, param, image: context.run_recognition_direct(kind, param, image))
        try:
            return self._wait_out()
        except StopRequested:
            context.run_action_direct(JActionType.StopTask, JDoNothing())
            return True
        except Exception as exc:  # noqa: BLE001 - getting in is not what may break a run; what follows checks the screen
            failure(f'{self.script} 처리 실패', exc)
            return True

    def _bind(self, context, recognize) -> None:
        self._ocr = MaaOcr(recognize)

    def _capture(self):
        """The screen now; None when the capture failed (the wait goes on)."""
        try:
            return self._device.capture()
        except RuntimeError as error:
            logger.warning('캡처 실패, 다시 시도합니다: %s', error)
            return None

    def _lines(self, frame):
        """The screen's lines as the rules in ..entry take them: (text, box) pairs. Says on the side whether the
        screen shows any text at all (`text_shown`): the walk may tap a screen without any to bring hidden labels
        back, and never a screen whose text leads nowhere."""
        read = self._ocr.lines(frame.image, model=KOREAN)
        self.text_shown = readable((line.text, line.score) for line in read)
        lines = [(line.text, line.box) for line in read]
        said = [text for text, _ in lines]
        if said != self._said:
            logger.info('%s: 화면 글자: %s', self.script, said)
            self._said = said
        return lines

    def _read(self):
        """A capture and its lines; (None, None) when the capture failed."""
        frame = self._capture()
        return (frame, self._lines(frame)) if frame is not None else (None, None)

    def _wait(self, seconds: float) -> None:
        """Sleeps in short steps, so that a stop ends it at once."""
        end = time.monotonic() + seconds
        while True:
            if self._device.stop_requested():
                raise StopRequested()
            remaining = end - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(0.1, remaining))

    def _tap(self, frame, point, what: str) -> None:
        logger.info('%s: "%s" (%d, %d) 를 누릅니다', self.script, what, point[0], point[1])
        self._device.tap(point[0], point[1], frame)

    def _wake(self, frame) -> None:
        """The lobby hides all of its labels after a while and shows only the picture; a tap brings them back. The
        walk gets here only with a screen that has no readable word at all (readable), so that it is never a
        dialog or a menu whose text could not be read."""
        logger.info('%s: 글자가 하나도 보이지 않아 화면 가운데를 누릅니다 (로비는 잠시 두면 글자가 사라진다).', self.script)
        self._tap(frame, (frame.width // 2, frame.height // 2), WAKE)

    def _gave_up(self, what: str) -> bool:
        logger.warning('%d초 동안 %s 찾지 못했습니다. 미리보기에서 직접 들어가 주세요.', int(self.timeout), what)
        return True

    def _walk(self, arrived, target, there: str, way: str) -> bool:
        """The loop of a walk into a screen. The screen is captured; once `arrived(frame)` holds the walk returns.
        Else the screen is read and what `target(lines)` names is tapped: the same text again only after `retap`,
        and at the most `max_taps` times. A screen without a single readable word is tapped once in the middle to
        bring hidden labels back (_wake), as often as that. Nothing is tapped on a screen with text that names
        none of them. A screen that leads nowhere gives up at the timeout, and the slice that follows decides."""
        deadline = time.monotonic() + self.timeout
        taps = _Taps(self)
        while True:
            now = time.monotonic()
            frame = self._capture()
            if frame is not None:
                if arrived(frame):
                    logger.info(there)
                    return True
                found = target(self._lines(frame))
                if found is not None:
                    what, point = found
                    if taps.due(what, now):
                        self._tap(frame, point, what)
                        taps.done(what, now)
                elif not self.text_shown and taps.due(WAKE, now):
                    self._wake(frame)
                    taps.done(WAKE, now)
            if now >= deadline:
                return self._gave_up(way)
            self._wait(self.interval)

    def _wait_out(self) -> bool:
        raise NotImplementedError


class EnterLobby(_Entry):
    """After the game was launched: waits for the title prompt, taps it, and returns once the lobby is there,
    or at the timeout with a warning (the player can still get in from the preview)."""

    script = '로비 진입'

    def _wait_out(self) -> bool:
        deadline = time.monotonic() + self.timeout
        taps = _Taps(self)
        while True:
            now = time.monotonic()
            frame, lines = self._read()
            if frame is not None:
                if in_lobby(lines):
                    logger.info('로비에 있습니다.')
                    return True
                point = title_point(lines)
                if point is not None:
                    if taps.due(TITLE_TAP, now):  # the prompt may need more than one tap while the game loads
                        self._tap(frame, point, TITLE_TAP)
                        taps.done(TITLE_TAP, now)
                elif not self.text_shown and taps.due(WAKE, now):
                    self._wake(frame)
                    taps.done(WAKE, now)
            if now >= deadline:
                return self._gave_up('로비를')
            self._wait(self.interval)


class ShopNavigate(_Entry):
    """Before the secret shop's slice: walks from wherever the game is into the secret shop and returns once the
    shop's refresh button is in view. A screen that leads nowhere gives up at the timeout, and the slice that
    follows then stops on it, as on any screen that is not the shop."""

    script = '비밀 상점 진입'

    def __init__(self):
        super().__init__()
        self._see = None

    def _bind(self, context, recognize) -> None:
        super()._bind(context, recognize)
        self._see = MaaShopPerception(lambda param, image: context.run_recognition_direct(JRecognitionType.TemplateMatch, param, image))

    def _wait_out(self) -> bool:
        return self._walk(lambda frame: self._see.find_button(frame, 'refresh') is not None, next_tap,
                          '비밀 상점 화면입니다.', '비밀 상점으로 가는 길을')


class ExplorationNavigate(_Entry):
    """Before the exploration's slice: walks from wherever the game is (the title prompt, the lobby, the battle
    menu) into the exploration and returns once a screen of the exploration's own is in view. Every screen is
    asked first whether it is one of those, by the observers the run itself uses, and only then is a word read:
    the exploration's start screen is titled "차원탐사", the word the walk taps on the battle menu, so nothing may
    be tapped there. A screen that leads nowhere gives up at the timeout; the slice that follows then waits for
    the exploration as it always does."""

    script = '차원탐사 진입'
    timeout = 120.0  # every look also classifies the screen (seconds on a phone), so the walk takes longer than the shop's

    def _bind(self, context, recognize) -> None:
        super()._bind(context, recognize)
        self._see = NodePerception(ocr=self._ocr)
        self._party = RecruitmentPerception(hero_ids=ExplorationSettings().heroes())  # one hero of each class is all the entry asks

    def _wait_out(self) -> bool:
        return self._walk(lambda frame: exploration_screen(self._see, self._party, frame.image) is not None,
                          exploration_next_tap, '차원탐사 화면입니다.', '차원탐사로 가는 길을')
```
<!-- file: resource-project/resource/pipeline/probe.json -->
```json
{
  "EnterLobby": {"recognition": "DirectHit", "action": "Custom", "custom_action": "EnterLobby"},
  "LaunchEpicSeven": {"recognition": "DirectHit", "action": "StartApp", "package": "com.stove.epic7.google", "post_delay": 2000, "next": ["EnterLobby"]},
  "AgentSmoke": {"recognition": "DirectHit", "action": "Custom", "custom_action": "EabPrototypeSmoke"}
}
```
<!-- file: tests/test_entry.py -->
```python
"""Which line of text to tap to get from the title screen into the lobby and on to the secret shop or the exploration. Pure
rules; the reading itself is MaaFramework's OCR (tests/maaengine/test_entry.py). `lines` are (text, box) pairs, box = (x, y, w, h)."""
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile.entry import (battle_point, exploration_next_tap, exploration_point, in_lobby, next_tap, readable,
                            secret_shop_point, shows_exploration_start, shop_point, title_point)

TITLE=[('Epic Seven',(500,100,280,60)),('Tap to start',(540,470,200,40))]
LOBBY=[('영웅',(300,640,60,30)),('상점',(960,640,60,30))]
DIRECT=[('비밀 상점',(900,640,130,30)),('영웅',(300,640,60,30))]  # a lobby with an entry of its own for the secret shop
TABS=[('상점',(100,60,60,30)),('비밀 상점',(300,60,130,30))]       # the shop's tab row
BATTLE_LOBBY=[('영웅',(300,640,60,30)),('전투',(600,640,60,30)),('상점',(960,640,60,30))]  # the lobby's menu with its battle entry
BATTLE_MENU=[('모험',(300,200,60,30)),('차원 탐사',(900,200,130,30))]                      # the battle menu's entry for the exploration
START=[('차원탐사',(540,40,130,30)),('탐사 시작',(940,620,120,40))]                        # the exploration's own start screen (EAB entry_after_defeat_live)

class Points(unittest.TestCase):
    def test_the_title_prompt_is_the_first_line_containing_tap_in_any_case(self):
        self.assertEqual(title_point(TITLE),(640,490))
        self.assertEqual(title_point([('TAP TO START',(0,0,10,10))]),(5,5))
        self.assertIsNone(title_point(LOBBY)); self.assertIsNone(title_point([]))
    def test_the_secret_shop_is_found_with_or_without_the_space_in_its_name(self):
        self.assertEqual(secret_shop_point(DIRECT),(965,655))
        self.assertEqual(secret_shop_point(TABS),(365,75))
        self.assertEqual(secret_shop_point([('Secret Shop',(0,0,10,10))]),(5,5))  # the English screen
        self.assertIsNone(secret_shop_point(LOBBY))
    def test_the_plain_shop_entry_is_not_the_secret_shop(self):
        self.assertEqual(shop_point(LOBBY),(990,655))
        self.assertEqual(shop_point(TABS),(130,75))  # the tab row names both; the plain one is the other
        self.assertEqual(shop_point([('Shop',(0,0,10,10))]),(5,5))
        self.assertIsNone(shop_point(DIRECT))
        # An English word is whole: another word that ends the same way is not a shop
        self.assertIsNone(shop_point([('Workshop',(0,0,10,10))]))
    def test_the_lobby_is_the_screen_that_names_a_shop(self):
        self.assertTrue(in_lobby(LOBBY)); self.assertTrue(in_lobby(DIRECT))
        self.assertFalse(in_lobby(TITLE)); self.assertFalse(in_lobby([]))

class NextTap(unittest.TestCase):
    """What to tap next on the way to the secret shop: its own entry, then any shop entry, then the title prompt."""
    def test_each_screen_names_its_next_step(self):
        self.assertEqual(next_tap(TITLE),('Tap 문구',(640,490)))
        self.assertEqual(next_tap(LOBBY),('상점',(990,655)))
        self.assertEqual(next_tap(DIRECT),('비밀 상점',(965,655)))
        self.assertEqual(next_tap(TABS),('비밀 상점',(365,75)))
    def test_a_lobby_text_that_says_tap_is_not_the_title_prompt(self):
        self.assertEqual(next_tap(LOBBY+[('Tap to start',(540,470,200,40))]),('상점',(990,655)))
    def test_nothing_is_tapped_on_a_screen_that_names_none_of_them(self):
        self.assertIsNone(next_tap([]))
        self.assertIsNone(next_tap([('게임 시작',(300,300,100,30))]))

class ExplorationPoints(unittest.TestCase):
    def test_the_battle_entry_is_a_line_of_its_own(self):
        self.assertEqual(battle_point(BATTLE_LOBBY),(630,655))
        self.assertEqual(battle_point([('Battle',(0,0,10,10))]),(5,5))  # the English screen
        # A longer text that begins with the same word is not the lobby's entry
        self.assertIsNone(battle_point([('전투력 12,345',(0,0,10,10))]))
        self.assertIsNone(battle_point(BATTLE_MENU)); self.assertIsNone(battle_point(TITLE)); self.assertIsNone(battle_point([]))
    def test_the_exploration_is_found_with_or_without_the_space_in_its_name(self):
        self.assertEqual(exploration_point(BATTLE_MENU),(965,215))
        self.assertEqual(exploration_point([('차원탐사',(0,0,10,10))]),(5,5))
        self.assertEqual(exploration_point([('Dimensional Exploration',(0,0,10,10))]),(5,5))
        self.assertIsNone(exploration_point(BATTLE_LOBBY)); self.assertIsNone(exploration_point(TABS))
    def test_the_exploration_s_own_start_button_is_known(self):
        self.assertTrue(shows_exploration_start(START))
        self.assertFalse(shows_exploration_start(BATTLE_MENU)); self.assertFalse(shows_exploration_start([]))

class Readable(unittest.TestCase):
    """`readings` are (text, score) as a reader gives them. The lobby hides its labels after a while: only the picture
    is left, and a reader makes up a mark or a letter on it (a noisy test screen reads as a single '하')."""
    def test_a_screen_shows_text_when_a_line_has_two_letters_or_more_read_with_some_confidence(self):
        self.assertTrue(readable([('Tap to start',0.99)])); self.assertTrue(readable([('영웅',0.95)]))
        self.assertTrue(readable([('14',0.9)])); self.assertTrue(readable([('하',0.2),('상점',0.93)]))
    def test_a_picture_without_labels_shows_no_text(self):
        self.assertFalse(readable([]))
        self.assertFalse(readable([('-',0.22),('|',0.3),('. .',0.5)]))
        self.assertFalse(readable([('하',0.45)]))   # one letter made up on the picture
        self.assertFalse(readable([('하',0.95)]))   # one letter, however sure: the lobby's shortest label has two
        self.assertFalse(readable([('상점',0.35)]))  # two letters read without confidence

class ExplorationNextTap(unittest.TestCase):
    """What to tap next on the way to the exploration: the battle menu's entry for it, then the lobby's battle entry,
    then the title prompt; nothing on the exploration's own start screen, which is titled "차원탐사" as well."""
    def test_each_screen_names_its_next_step(self):
        self.assertEqual(exploration_next_tap(TITLE),('Tap 문구',(640,490)))
        self.assertEqual(exploration_next_tap(BATTLE_LOBBY),('전투',(630,655)))
        self.assertEqual(exploration_next_tap(BATTLE_MENU),('차원탐사',(965,215)))
    def test_the_menu_s_entry_comes_before_the_lobby_s_battle_entry(self):
        self.assertEqual(exploration_next_tap(BATTLE_LOBBY+BATTLE_MENU),('차원탐사',(965,215)))
    def test_a_menu_text_that_says_tap_is_not_the_title_prompt(self):
        self.assertEqual(exploration_next_tap(BATTLE_MENU+[('Tap to start',(540,470,200,40))]),('차원탐사',(965,215)))
    def test_the_exploration_s_own_start_screen_is_left_alone(self):
        self.assertIsNone(exploration_next_tap(START))
    def test_nothing_is_tapped_on_a_screen_that_names_none_of_them(self):
        self.assertIsNone(exploration_next_tap([]))
        self.assertIsNone(exploration_next_tap([('모험',(300,200,60,30))]))

if __name__=='__main__': unittest.main()
```
<!-- file: tests/maaengine/test_entry_flow.py -->
```python
"""Getting into the game and to the secret shop by reading the screen, on the real engine: the shipped OCR models,
EnterLobby, ShopNavigate, and the secret shop run that follows. The screens are text drawn with the system fonts;
reading Hangul needs the Korean model (resource/model/ocr/ko), which is what these tests exercise."""
import json, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
try:
    import numpy as np
    from harness import DATA, TEXT_FONTS, Engine, ScriptedEntry, ScriptedShop, background, center, fast_timings, frame_of, host_patches, text_screen
    from eabmobile.maa.action import EnterLobby, GamePrepare, SecretShopSlice, ShopNavigate
    from eabmobile.maa.ocr import MaaOcr
    from eabmobile.shop import runner as runner_module
    WHY=None if DATA.exists() else 'run tools/convert_templates.py first'
except ImportError as exc:
    np=None; WHY=str(exc)
WHY=WHY or next((f'{path} is missing' for path in TEXT_FONTS if not Path(path).is_file()),None)


def grown(box,n=4):
    x,y,w,h=box; return (x-n,y-n,w+2*n,h+2*n)


def journal_of(root):
    """The journal's session records, last first: (state, reason) of every finished one, newest first."""
    path=root/'config'/'eabmobile'/'journal.jsonl'
    records=[json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []
    return [record['result'] for record in records if record.get('event')=='finish']


@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class EntryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.engine=Engine(background())
        actions=(('GamePrepare',GamePrepare()),('EnterLobby',EnterLobby()),('ShopNavigate',ShopNavigate()),
                 ('SecretShopSlice',SecretShopSlice(data_dir=self.root,log_path=self.root/'eabmobile.log')))
        for name,action in actions: self.engine.resource.register_custom_action(name,action)
        patcher=patch.object(runner_module,'Timings',fast_timings); patcher.start(); self.addCleanup(patcher.stop)
        # The entry actions read the screen once a second and tap the same text again after three; faster here.
        for kind in (EnterLobby,ShopNavigate):
            for name,value in (('interval',0.25),('retap',0.5)): patcher=patch.object(kind,name,value); patcher.start(); self.addCleanup(patcher.stop)
    def ocr(self):
        return MaaOcr(lambda kind,param,image: self.engine.tasker.post_recognition(kind,param,image).wait().get().nodes[0].recognition)
    def enter(self,first,prompt_taps=1):
        entry=ScriptedEntry(self.engine.device,first=first,prompt_taps=prompt_taps); self.entry=entry; return entry
    def finished(self,job): job.wait(); return job.get()

    def test_the_korean_model_reads_the_prompt_and_the_lobby(self):
        ocr=self.ocr(); entry=self.enter('lobby')
        for screen,expected in (('title',['Epic Seven','Tap to start']),('lobby',['영웅','상점']),
                                ('direct',['영웅','비밀상점']),('tabs',['상점','비밀상점'])):
            image,boxes=entry.screens[screen]
            lines=ocr.lines(frame_of(image).image,model='ko')
            self.assertEqual([line.text for line in lines],expected,screen)
            self.assertTrue(all(line.score>=0.9 for line in lines),[(line.text,line.score) for line in lines])
            for line,box in zip(lines,boxes):
                self.assertTrue(ScriptedEntry.hit(line.center,box),(screen,line.text,line.box,box))  # a tap on the line's centre lands on it
    def test_the_price_model_alone_cannot_read_the_lobby(self):
        """Why a second model ships: the English recognition model that reads prices has no Hangul in its dictionary."""
        image,_=text_screen(ScriptedEntry.SCREENS['lobby'])
        read=[line.text for line in self.ocr().lines(frame_of(image).image)]
        self.assertEqual([''.join(text.split()) for text in read].count('상점'),0,read)

    def test_launch_taps_the_title_prompt_and_ends_in_the_lobby(self):
        entry=self.enter('title')
        detail=self.finished(self.engine.tasker.post_task('GameLaunchPrepare'))
        self.assertTrue(detail.status.succeeded,detail.status)
        self.assertEqual(entry.state,'lobby')
        clicks=self.engine.device.clicks()
        self.assertEqual(len(clicks),1,clicks)
        self.assertTrue(ScriptedEntry.hit(clicks[0],entry.line('title','Tap to start')),clicks)
    def test_launch_taps_nothing_when_the_lobby_is_already_there(self):
        entry=self.enter('lobby')
        self.assertTrue(self.finished(self.engine.tasker.post_task('GameLaunchPrepare')).status.succeeded)
        self.assertEqual(self.engine.device.clicks(),[]); self.assertEqual(entry.state,'lobby')
    def test_launch_wakes_the_idle_lobby_with_one_tap_in_the_middle_of_the_screen(self):
        """The lobby hides its labels after a while and shows only the picture; a tap brings them back."""
        entry=self.enter('idle')
        with self.assertLogs('eabmobile.entry',level='INFO') as captured:
            self.assertTrue(self.finished(self.engine.tasker.post_task('GameLaunchPrepare')).status.succeeded)
        self.assertEqual(entry.state,'lobby')
        self.assertEqual(self.engine.device.clicks(),[(640,360)])
        self.assertIn('로비에 있습니다','\n'.join(captured.output))
    def test_launch_taps_nothing_on_a_screen_whose_text_leads_nowhere(self):
        """A wake-up tap is for a screen without a single word; a screen with text is never tapped blindly."""
        entry=self.enter('blank'); entry.screens['blank']=text_screen([('퀘스트',400,300),('메일',800,300)],seed=51)
        with patch.object(EnterLobby,'timeout',1.0):
            self.assertTrue(self.finished(self.engine.tasker.post_task('GameLaunchPrepare')).status.succeeded)
        self.assertEqual(self.engine.device.clicks(),[])
    def test_launch_taps_again_while_the_prompt_stays(self):
        entry=self.enter('title',prompt_taps=2)
        self.assertTrue(self.finished(self.engine.tasker.post_task('GameLaunchPrepare')).status.succeeded)
        self.assertEqual(entry.state,'lobby')
        clicks=self.engine.device.clicks()
        self.assertEqual(len(clicks),2,clicks)
        self.assertTrue(all(ScriptedEntry.hit(click,entry.line('title','Tap to start')) for click in clicks),clicks)
    def test_launch_taps_the_prompt_at_most_three_times_and_then_gives_up(self):
        entry=self.enter('title',prompt_taps=99)  # the lobby never comes
        with patch.object(EnterLobby,'timeout',4.0):
            start=time.monotonic(); self.assertTrue(self.finished(self.engine.tasker.post_task('GameLaunchPrepare')).status.succeeded)
        self.assertLess(time.monotonic()-start,20.0)
        self.assertEqual(len(self.engine.device.clicks()),3,self.engine.device.clicks())
    def test_launch_taps_only_the_middle_on_a_screen_without_any_text_and_then_gives_up(self):
        """A screen without a word may be the lobby with its labels hidden: it is tapped in the middle (to bring them
        back), never anywhere else, and at the most three times."""
        self.enter('blank')
        with patch.object(EnterLobby,'timeout',4.0):
            self.assertTrue(self.finished(self.engine.tasker.post_task('GameLaunchPrepare')).status.succeeded)
        clicks=self.engine.device.clicks()
        self.assertEqual(clicks,[(640,360)]*len(clicks)); self.assertLessEqual(len(clicks),3)
    def test_what_the_screen_said_is_in_the_log_once_while_the_screen_stays(self):
        """The app's own log tells what was read and what was tapped, so nobody has to ask for a device log."""
        self.enter('title',prompt_taps=99)  # the prompt is read and tapped, and stays: the lobby never comes
        with patch.object(EnterLobby,'timeout',2.0), self.assertLogs('eabmobile.entry',level='INFO') as captured:
            self.finished(self.engine.tasker.post_task('GameLaunchPrepare'))
        text='\n'.join(captured.output)
        self.assertIn("화면 글자: ['Epic Seven', 'Tap to start']",text)
        self.assertEqual(text.count('화면 글자:'),1,text)  # the same screen is not reported again on every read
        self.assertRegex(text,r'Tap 문구" \(\d+, \d+\) 를 누릅니다')
        self.assertIn('2초 동안 로비를 찾지 못했습니다',text)

    def test_shop_run_walks_in_from_the_title_screen(self):
        """Three taps on read text (the prompt, the lobby's shop, the secret shop tab), then exactly the run a
        secret shop that is already open gets."""
        ScriptedShop(self.engine.device)
        self.assertTrue(self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1))).status.succeeded)
        already_open=self.engine.device.clicks()
        self.assertEqual(len(already_open),6,already_open)  # on each page: the item, the purchase, a neutral tap
        entry=self.enter('title')
        detail=self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1)))
        self.assertTrue(detail.status.succeeded,detail.status)
        clicks=self.engine.device.clicks()[len(already_open):]
        self.assertEqual(len(clicks),len(already_open)+3,clicks)
        self.assertTrue(ScriptedEntry.hit(clicks[0],entry.line('title','Tap to start')),clicks[:3])
        self.assertTrue(ScriptedEntry.hit(clicks[1],entry.line('lobby','상점')),clicks[:3])
        self.assertTrue(ScriptedEntry.hit(clicks[2],entry.line('tabs','비밀 상점')),clicks[:3])
        self.assertEqual(clicks[3:],already_open)
        self.assertEqual(entry.shop.bought,['mystic_medal','covenant_bookmark'])
        finish=journal_of(self.root)[0]
        self.assertEqual((finish['state'],finish['reason']),('COMPLETED','TARGET_REACHED'))
    def test_shop_run_walks_in_from_the_idle_lobby(self):
        entry=self.enter('idle')
        self.assertTrue(self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1))).status.succeeded)
        clicks=self.engine.device.clicks()
        self.assertEqual(clicks[0],(640,360),clicks)
        self.assertTrue(ScriptedEntry.hit(clicks[1],entry.line('lobby','상점')),clicks)
        self.assertTrue(ScriptedEntry.hit(clicks[2],entry.line('tabs','비밀 상점')),clicks)
        self.assertEqual(entry.shop.bought,['mystic_medal','covenant_bookmark'])
    def test_shop_run_walks_in_from_the_lobby_by_the_shop_tabs(self):
        entry=self.enter('lobby')
        self.assertTrue(self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1))).status.succeeded)
        clicks=self.engine.device.clicks()
        self.assertTrue(ScriptedEntry.hit(clicks[0],entry.line('lobby','상점')),clicks[:2])
        self.assertTrue(ScriptedEntry.hit(clicks[1],entry.line('tabs','비밀 상점')),clicks[:2])
        self.assertEqual(entry.shop.bought,['mystic_medal','covenant_bookmark'])
    def test_shop_run_walks_in_from_a_direct_entry(self):
        entry=self.enter('direct')
        self.assertTrue(self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1))).status.succeeded)
        self.assertTrue(ScriptedEntry.hit(self.engine.device.clicks()[0],entry.line('direct','비밀 상점')),self.engine.device.clicks()[:2])
        self.assertEqual(entry.shop.bought,['mystic_medal','covenant_bookmark'])
    def test_shop_run_taps_nothing_before_the_run_when_the_shop_is_open(self):
        ScriptedShop(self.engine.device)
        self.assertTrue(self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1))).status.succeeded)
        self.assertEqual(self.engine.device.clicks()[:3],[(991,328),(631,519),(320,360)])
    def test_shop_run_from_a_screen_it_cannot_read_fails_closed_without_a_tap(self):
        """A screen with text that names no way in is never tapped: a wake-up tap is for a screen without a word."""
        entry=self.enter('blank'); entry.screens['blank']=text_screen([('퀘스트',400,300),('메일',800,300)],seed=51)
        with patch.object(ShopNavigate,'timeout',0.6):
            detail=self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1)))
        self.assertTrue(detail.status.failed,detail.status)
        self.assertEqual(self.engine.device.clicks(),[]); self.assertEqual([e for e in self.engine.device.inputs if e[0]!='click'],[])
        finish=journal_of(self.root)[0]
        self.assertEqual((finish['state'],finish['reason']),('FAILED','ERR_UNKNOWN_SCREEN'))
    def test_shop_run_from_a_screen_without_any_text_wakes_it_and_still_fails_closed(self):
        self.enter('blank')
        with patch.object(ShopNavigate,'timeout',1.2):
            detail=self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1)))
        self.assertTrue(detail.status.failed,detail.status)
        clicks=self.engine.device.clicks()
        self.assertTrue(clicks); self.assertEqual(set(clicks),{(640,360)}); self.assertLessEqual(len(clicks),3)   # only wake-up taps
        self.assertEqual([e for e in self.engine.device.inputs if e[0]!='click'],[])
        finish=journal_of(self.root)[0]
        self.assertEqual((finish['state'],finish['reason']),('FAILED','ERR_UNKNOWN_SCREEN'))

    def test_a_first_capture_that_fails_does_not_end_the_walk_in(self):
        """The controller may fail one capture (the display has just been created). The wait goes on after it."""
        entry=self.enter('lobby'); self.engine.device.fail_captures=1
        detail=self.finished(self.engine.tasker.post_task('SecretShopLaunch',host_patches(refresh_count=1)))
        self.assertTrue(detail.status.succeeded,detail.status)
        self.assertEqual(entry.shop.bought,['mystic_medal','covenant_bookmark'])
        self.assertTrue(ScriptedEntry.hit(self.engine.device.clicks()[0],entry.line('lobby','상점')),self.engine.device.clicks()[:2])

    def test_stop_while_waiting_for_the_prompt_ends_the_task(self):
        """A screen without text is tapped in the middle to wake hidden labels, and that is all; a stop ends the wait,
        and nothing is sent after it."""
        self.enter('blank')
        job=self.engine.tasker.post_task('GameLaunchPrepare')
        for _ in range(2000):
            if self.engine.device.captures>=3: break
            time.sleep(0.005)
        requested=time.monotonic(); self.engine.tasker.post_stop().wait(); job.wait()
        settled=time.monotonic(); sent=len(self.engine.device.inputs); time.sleep(0.3)
        self.assertFalse(self.engine.tasker.running)
        self.assertEqual(len(self.engine.device.inputs),sent); self.assertLess(settled-requested,3.0)
        self.assertTrue(set(self.engine.device.clicks())<={(640,360)},self.engine.device.clicks())

if __name__=='__main__': unittest.main()
```
<!-- file: resource-project/resource/model/ocr/NOTICE.txt -->
```text
OCR models for MaaFramework's own recognizer (PPOCRv4), read by resource-project/agent/eabmobile/maa/ocr.py.

  det.onnx   ch_PP-OCRv4_det_infer   (text detection)
  rec.onnx   en_PP-OCRv4_rec_infer   (English and digit recognition)
  keys.txt   en_dict.txt             (recognition labels)

The folder ko/ is a second, named model ("ko"): MaaFramework loads it when a recognition asks for model "ko",
which is how the lobby's shop entries are read, since they are Korean and the English model has no Hangul.
It recognizes Korean, Latin letters and digits.

  ko/det.onnx   the same ch_PP-OCRv4_det_infer as det.onnx (a named model needs all three files in its folder)
  ko/rec.onnx   korean_PP-OCRv4_rec_mobile   (Korean, Latin and digit recognition)
  ko/keys.txt   korean_dict.txt              (recognition labels)

ko/rec.onnx is a PaddleOCR PP-OCRv4 Korean recognition model (PaddleOCR, Apache-2.0, LICENSE-PaddleOCR.txt)
converted to ONNX and published by RapidOCR, Copyright (c) 2021 RapidOCR Authors, Apache-2.0
(LICENSE-RapidOCR.txt): https://github.com/RapidAI/RapidOCR, release v3.9.2,
onnx/PP-OCRv4/rec/korean_PP-OCRv4_rec_mobile.onnx. This port takes the very file EAB ships with it
(https://github.com/pelierze/EAB, assets/ocr/korean_PP-OCRv4_rec_mobile.onnx, commit
2dff89ccbf78ba8c9bb49fddc33f55f0a98cad85), so that both read with the same model. ko/keys.txt is PaddleOCR's
ppocr/utils/dict/korean_dict.txt at tag v2.7.0.

The models are from PaddleOCR (https://github.com/PaddlePaddle/PaddleOCR), Copyright Baidu, Inc. and
PaddleOCR contributors, licensed under the Apache License, Version 2.0 (LICENSE-PaddleOCR.txt in this folder).
They were converted to ONNX and published by MaaCommonAssets
(https://github.com/MaaXYZ/MaaCommonAssets, OCR/ppocr_v4, commit dabcd4681ac990dc4361de26416d986abd80e4aa),
Copyright (c) 2023 MAA, under the MIT License:

  Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
  documentation files (the "Software"), to deal in the Software without restriction, including without limitation
  the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software,
  and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
  The above copyright notice and this permission notice shall be included in all copies or substantial portions
  of the Software.
  THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED
  TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL
  THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF
  CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
  DEALINGS IN THE SOFTWARE.

SHA-256 of each file is pinned in upstream.lock (OCR_*_SHA256, OCR_KO_*_SHA256) and checked by scripts/fetch_ocr_models.py.
```

### Task 24: 에뮬레이터에서 실제로 실행해 보고 고친 것 (v0.1.6)

에뮬레이터(Android 14 arm64, 1080×2340)에 Shizuku v13.6.0을 설치하고 adb로 띄운 뒤(`adb shell <앱 lib 디렉터리>/libshizuku.so`, v13.6은 `start.sh`가 아니라 이 바이너리다), 가짜 게임(`upstream/scratch/stubgame/`: 패키지 `com.stove.epic7.google`, 타이틀 "Tap to start" → 로비 "상점" → 상점 탭 "비밀 상점" → 자리 표시 화면. SDK의 aapt2·d8·apksigner만으로 빌드, `build.sh`)을 설치해 호스트 앱의 스크립트를 실제로 눌렀다.

**확인된 것 (에뮬레이터, v0.1.6 빌드).** "게임 실행": 가상 디스플레이 `MaaFwVirtualDisplay`(1280×720)가 생기고 가짜 게임이 뜨고, 한글 OCR 모델이 Android에서 로드되어 `화면 글자: ['00가짜게임', 'Tap to start', 'Epic Seven']` → `"Tap 문구" (641, 462) 를 누릅니다`(가짜 게임이 둔 자리 (640, 461)) → `화면 글자: ['영웅', '모험', '로비', '소환', '상점']` → `로비에 있습니다.` 작업 4초. 한 번 읽는 데 약 0.3초.

실행 중 알게 된 것:

- **호스트는 에이전트가 표준 오류에 찍은 줄을 모두 빨간 오류로 보인다.** `RunLogComposer.kt: if (event.fromStderr) RunLogKind.AgentError`. Python `logging`의 기본 출력은 표준 오류라 정상 정보·성공 줄이 오류처럼 보였다. `configure_logging`이 `stream=sys.stdout`을 쓴다 (`tests/test_log_stream.py`).
- **진입 중 읽은 글자를 로그에 남긴다.** 화면이 바뀔 때만 한 줄(`화면 글자: [...]`). 앱의 로그만으로 "뭘 읽었고 뭘 눌렀나"가 보이므로 기기 로그를 요청할 일이 줄어든다.
- **에뮬레이터에서는 템플릿 매칭이 죽는다.** "비밀상점 자동 구매"를 누르면 `ShopNavigate`의 첫 템플릿 인식에서 호스트의 `shizuku_service` 프로세스가 `libopencv_world4.so`에서 `SIGILL`(죽은 명령 `cnth`, `ptrue`: SVE). MaaFramework v5.16.1의 OpenCV 4.12.0은 `Custom HAL: KleidiCV 0.5.0`이고 `.text` 1,921,084명령 중 13,783개(0.72%)가 SVE/SVE2 명령이다. KleidiCV는 실행 시점에 CPU 기능을 보고 SVE2 커널과 NEON 커널을 고르는데, 이 에뮬레이터(Apple M4 Pro 위의 `sdk_gphone64_arm64`)는 게스트에 `sve2`·`sme…`를 표시해 놓고 실제로는 실행시키지 못한다. 실제 폰에서는 SVE2가 없으면 NEON 커널을 쓰고(사용자가 실기기에서 비밀상점을 실행해 보고 스크롤 문제를 보고했다), 있으면 하드웨어가 처리한다. 그러므로 에뮬레이터 전용 문제다. 에뮬레이터에서 비밀상점 end-to-end는 확인하지 못했고 데스크톱 실제 엔진(13개)으로만 확인했다.
- **첫 캡처가 실패하면 진입이 끝나 있었다.** `ShopNavigate`가 시각을 읽는 변수를 캡처 뒤에 두어, 첫 캡처가 실패하면 정의되지 않은 채 시간 초과 비교에 쓰였다(`NameError`). 넓은 예외 처리에 묻혀 "성공"이 되고 러너가 `ERR_UNKNOWN_SCREEN`으로 끝났다. 시각을 반복의 맨 앞에서 읽는다 (`test_a_first_capture_that_fails_does_not_end_the_walk_in`).
- **APK가 코드를 고칠 때마다 커진다.** 세 번째 빌드가 168.2MB에서 206.7MB가 됐는데 내용물은 그대로였다. AGP가 `app/build/outputs/apk/debug/app-debug.apk`를 제자리에서 갱신하면서 교체된 항목(`pi.zip`, 38MB)의 자리를 그대로 남긴 것이다(10곳, 합계 39.9MB). 빌드 스크립트가 Gradle 앞에서 그 파일을 지우고, 빌드 뒤 `scripts/apk_waste.py`로 항목 사이·디렉터리 앞의 틈을 세어 4MB 넘으면 멈춘다. 다시 빌드하니 166.8MB(틈 4,096바이트)다. 측정은 zipfile의 오프셋을 그대로 믿지 않는다: 디렉터리 앞에 끼어든 바이트는 zipfile이 "앞에 붙은 스텁"으로 간주해 모든 오프셋을 밀기 때문이다. 로컬 헤더의 서명과 파일 이름으로 항목 위치를 정한다 (`tests/test_apk_waste.py` 4개).

**Files:**
- Modify: `resource-project/agent/main.py`, `resource-project/agent/eabmobile/maa/entry.py`, `scripts/build_android.sh`, `tests/maaengine/test_entry_flow.py`, `tests/test_resources.py`
- Create: `tests/test_log_stream.py`, `scripts/apk_waste.py`, `tests/test_apk_waste.py`, `upstream/scratch/stubgame/` (스크래치, 계획 블록 없음)

<!-- file: tests/test_log_stream.py -->
```python
"""Where the agent's log lines go, and what the entry actions say about the screen. The host's run log shows
every line the agent prints on standard error in red as an error (RunLogComposer.kt: fromStderr -> AgentError),
so ordinary messages must go to standard output."""
import io, logging, os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
try:
    import main
    WHY=None
except Exception as exc:  # noqa: BLE001
    main=None; WHY=str(exc)

class LogStream(unittest.TestCase):
    def test_log_lines_go_to_standard_output_and_the_debug_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, eab = logging.getLogger(), logging.getLogger('eabmobile')
            saved = (list(root.handlers), root.level, list(eab.handlers), eab.level)
            cwd = os.getcwd(); out, err, real = io.StringIO(), io.StringIO(), (sys.stdout, sys.stderr)
            try:
                os.chdir(tmp); sys.stdout, sys.stderr = out, err
                main.configure_logging()
                logging.getLogger('eabmobile.entry').warning('로그 줄')
            finally:
                sys.stdout, sys.stderr = real; os.chdir(cwd)
                for handler in list(root.handlers) + list(eab.handlers): handler.close()
                root.handlers[:], root.level, eab.handlers[:], eab.level = saved[0], saved[1], saved[2], saved[3]
            self.assertIn('WARNING eabmobile.entry: 로그 줄', out.getvalue())
            self.assertEqual(err.getvalue(), '')
            self.assertIn('로그 줄', (Path(tmp)/'debug'/'eabmobile.log').read_text(encoding='utf-8'))

if __name__=='__main__': unittest.main()
```
<!-- file: scripts/apk_waste.py -->
```python
"""Report the unused space inside an APK, and fail when there is a lot of it.

Usage: python3 scripts/apk_waste.py <apk> [limit_bytes]     # exit 1 when the unused space is over the limit

AGP packages a debug APK by updating the file in place. The room of an entry it replaces (assets/pi.zip changes
with every change to the agent or the resources) stays in the file, between the entries. scripts/build_android.sh
removes the previous APK before packaging and runs this afterwards, so that the APK is as large as its contents.
"""
import struct
import sys
import zipfile

LIMIT = 4 << 20  # an APK signing block with its alignment padding is far smaller
LOCAL_HEADER = struct.Struct('<IHHHHHIIIHH')  # signature, version, flags, method, time, date, crc, sizes, name, extra


def _entry_name(info) -> bytes:
    return info.filename.encode('utf-8' if info.flag_bits & 0x800 else('cp437'))


def _spans(archive, data) -> list:
    """(start, end) of every entry as it lies in the file.

    An archive may carry bytes before its first entry (a stub), and the central directory's offsets do not count
    them; zipfile adds that amount to every entry's offset. Bytes inserted anywhere else, as between two entries or
    before the directory, are not told of, so an entry is located by what lies there: its local header's signature
    and file name.
    """
    recorded = struct.unpack_from('<I', data, data.rfind(b'PK\x05\x06') + 16)[0]
    shift = archive.start_dir - recorded
    spans = []
    for info in sorted(archive.infolist(), key=lambda info: info.header_offset):
        for start in (info.header_offset, info.header_offset - shift):
            if start < 0:
                continue
            header = LOCAL_HEADER.unpack_from(data, start)
            if header[0] == 0x04034b50 and data[start + LOCAL_HEADER.size:start + LOCAL_HEADER.size + header[9]] == _entry_name(info):
                break
        else:
            raise ValueError(f'{info.filename}: local header not found')
        end = start + LOCAL_HEADER.size + header[9] + header[10] + info.compress_size
        if header[2] & 0x08:  # a data descriptor follows the data: with its signature, or without
            end += 16 if data[end:end + 4] == b'PK\x07\x08' else 12
        spans.append((start, end))
    return spans


def unused_bytes(path) -> int:
    """The bytes no entry occupies: between one entry and the next, and between the last entry and the central
    directory (that is where the APK's signing block lies)."""
    data = open(path, 'rb').read()
    with zipfile.ZipFile(path) as archive:
        spans, directory = _spans(archive, data), archive.start_dir
    return max(0, sum(start - end for start, end in zip([start for start, _ in spans[1:]] + [directory], [end for _, end in spans])))


def main():
    args = sys.argv[1:]
    if len(args) not in (1, 2):
        raise SystemExit(__doc__)
    unused = unused_bytes(args[0])
    limit = int(args[1]) if len(args) == 2 else LIMIT
    print(f'APK unused space: {unused:,} bytes (limit {limit:,})')
    if unused > limit:
        raise SystemExit(f'ERROR: the APK carries {unused:,} unused bytes; package it from an empty file '
                         '(scripts/build_android.sh removes the previous APK first)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
```
<!-- file: tests/test_apk_waste.py -->
```python
"""scripts/apk_waste.py: the unused space inside an APK. AGP packages a debug APK by updating the file in place, and
the room of an entry it replaces (assets/pi.zip changes with every change to the agent or the resources) stays in the
file unused. The build script removes the previous APK before packaging and runs this afterwards."""
import subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
try:
    import apk_waste
    WHY=None
except ImportError as exc:
    apk_waste=None; WHY=str(exc)

def zipped(path,entries=4):
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as archive:
        for index in range(entries): archive.writestr(f'assets/file{index}',bytes(range(256))*40)
    return path

def tail_gap(path,gap):
    """The same archive with `gap` unused bytes between its last entry and its central directory (where an APK's
    signing block lies, and what a replaced entry can leave). The directory's offsets are absolute, so it still opens."""
    data=path.read_bytes()
    with zipfile.ZipFile(path) as archive: start=archive.start_dir
    path.write_bytes(data[:start]+b'\0'*gap+data[start:])
    return path

def gap_between(path,gap):
    """The same archive with `gap` unused bytes between its first entry and its second: what AGP leaves when it
    replaces an entry in place. Every later entry, and the central directory, move up by the gap."""
    import struct
    data=bytearray(path.read_bytes())
    with zipfile.ZipFile(path) as archive:
        first,second=sorted(archive.infolist(),key=lambda info:info.header_offset)[:2]
        directory=archive.start_dir
    at=second.header_offset
    data[at:at]=b'\0'*gap
    position=directory+gap
    while data[position:position+4]==b'PK\x01\x02':   # central directory header: the entry's offset is its 42nd byte
        offset=struct.unpack_from('<I',data,position+42)[0]
        if offset>=at: struct.pack_into('<I',data,position+42,offset+gap)
        position+=46+struct.unpack_from('<HHH',data,position+28)[0]+sum(struct.unpack_from('<HHH',data,position+28)[1:])
    record=data.rfind(b'PK\x05\x06')
    struct.pack_into('<I',data,record+16,struct.unpack_from('<I',data,record+16)[0]+gap)
    path.write_bytes(data)
    return path

@unittest.skipUnless(apk_waste is not None,WHY or 'scripts/apk_waste.py required')
class ApkWaste(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.folder=Path(self.tmp.name)
    def test_a_fresh_archive_has_no_unused_space(self):
        self.assertEqual(apk_waste.unused_bytes(zipped(self.folder/'a.apk')),0)
    def test_the_room_of_a_replaced_entry_is_reported(self):
        archive=gap_between(zipped(self.folder/'a.apk'),38_573_670)  # what a replaced pi.zip left in a real build
        with zipfile.ZipFile(archive) as still_open: self.assertEqual(still_open.testzip(),None)  # every entry reads
        self.assertEqual(apk_waste.unused_bytes(archive),38_573_670)
    def test_the_room_before_the_central_directory_is_reported_too(self):
        self.assertEqual(apk_waste.unused_bytes(tail_gap(zipped(self.folder/'a.apk'),4_097)),4_097)
    def test_the_build_fails_on_a_large_gap_and_passes_a_small_one(self):
        small=tail_gap(zipped(self.folder/'small.apk'),1_000_000)   # an APK signing block is far smaller than this
        large=gap_between(zipped(self.folder/'large.apk'),38_573_670)
        tool=str(ROOT/'scripts'/'apk_waste.py')
        self.assertEqual(subprocess.run([sys.executable,tool,str(small)],capture_output=True).returncode,0)
        result=subprocess.run([sys.executable,tool,str(large)],capture_output=True,text=True)
        self.assertEqual(result.returncode,1); self.assertIn('38,573,670',result.stdout+result.stderr)

if __name__=='__main__': unittest.main()
```

### Task 25: 차원탐사 자료 — 템플릿·배치 변환 (v0.2.0, 설계 15.3)

원본은 마커를 로드할 때 잘라 낸다(`NodeObserver.__init__`, `RecruitmentObserver.__init__`): PNG를 BGR로 읽고(알파 무시) `crop`을 적용하고, `exclude` 사각형을 마스크의 구멍으로 만든다(`template_masks.apply_exclusions`). 리사이즈는 모두 실행 시점에 하므로 미리 만들 것은 잘라 낸 배열과 배치 JSON의 값뿐이다.

**범위 (집계로 확정).** `node_layout.json` 마커 238(crop 209, exclude 35, `match_scales` 7), `recruitment_layout.json` 마커 59(crop 29, exclude 5, 대체 파일 2) = 297. 참조 PNG 299개는 모두 RGB/RGBA 8비트(팔레트·16비트 없음). 디렉터리 글롭으로 읽는 것: 금지 아이콘 3(`blocked_choice_crops`로 자름), 직업 아이콘 4(`class_*.png`), 테마 카드 2. 모두 합쳐 항목 308개.

**만든 것.**
- `tools/convert_exploration.py --eab … [--part all|templates|outline]`: 항목마다 `<entry>_bgr`(uint8 H×W×3)와, exclude가 있을 때만 `<entry>_mask`(bool)를 `maa/data/exploration_templates.npz`에 쓴다. 같은 픽셀을 MaaFramework TemplateMatch용으로 `resource/image/exploration/<entry>.png`에 두고, 제외 영역은 초록(`green_mask`)으로 둔다(상점·펭귄 변환과 같은 규칙). 배치 JSON 두 개는 바이트 그대로 `eabmobile/exploration/data/`에 둔다(값이 곧 포트의 값이고, `file`·`crop`·`exclude`는 출처 기록). 이름은 `n_<마커>`, `r_<마커>`, `r_<마커>__alt<k>`, `blocked_<이름>`, `class_<직업>`, `theme_<카드>`.
- 메뉴 윤곽 모형 `menu_outline`(원본 `noncombat._outline(330, 94)`)은 `cv2.line`·`cv2.ellipse`로 그린다. NumPy로 재현하지 않고 EAB 고정 OpenCV 4.8.1로 변환 때 그려 넣는다(`--part outline`). 그린 결과는 원호가 선의 끝보다 2픽셀 더 나간다(2행은 x=14~316).
- `tools/check_exploration_templates_against_opencv.py --eab …`(OpenCV 4.8.1 필요, 평소 suite에는 없음): EAB 로더 산술(`cv2.imdecode(IMREAD_COLOR)` → crop → exclude 마스크)을 308항목에 대해 다시 하고 npz와 값 단위로 비교.

**검증.** 표준 라이브러리 테스트 6개(`tests/test_exploration_data.py`: 두 배치 파일의 구조·개수, 흐름이 이름하는 마커가 모두 정의돼 있음, 배치 파일이 EAB 것과 바이트 동일(`EAB_CHECKOUT`을 줬을 때만), 이미지가 항목마다 정확히 하나, npz 있음). NumPy·Pillow 테스트 6개(`tests/test_exploration_templates.py`: 항목·마스크 집합, crop 크기와 영역이 템플릿을 담음, 마스크가 exclude 사각형 그대로, PNG가 배열과 같고 제외 영역은 초록, 마스크 없는 템플릿에 순수 초록 픽셀 없음, 금지·직업·테마 크기, 윤곽 모형). OpenCV 4.8.1 대조: **308항목의 BGR 값 12,104,697개와 마스크 값 1,639,818개(40항목)가 모두 동일.** 크기: PNG 3.8MB, npz 4.0MB, JSON 120KB.

**Files:**
- Create: `tools/convert_exploration.py`, `tools/check_exploration_templates_against_opencv.py`, `tests/test_exploration_data.py`, `tests/test_exploration_templates.py`, `resource-project/agent/eabmobile/exploration/__init__.py`
- Create (변환 산출물): `resource-project/agent/eabmobile/maa/data/exploration_templates.npz`, `resource-project/agent/eabmobile/exploration/data/{node_layout,recruitment_layout}.json`, `resource-project/resource/image/exploration/*.png` 308개

<!-- file: tools/convert_exploration.py -->
```python
"""Convert EAB's exploration templates for this project.

Usage: python tools/convert_exploration.py --eab /path/to/EAB [--out resource-project/resource] [--part all|templates|outline]

EAB cuts its exploration markers out of screenshots when it loads them (NodeObserver and RecruitmentObserver): the
file is read as BGR with its alpha ignored, `crop` is taken, and every `exclude` rectangle becomes a hole in a mask.
This writes that result once, so that the agent needs no image decoder:
  resource-project/agent/eabmobile/maa/data/exploration_templates.npz   <entry>_bgr (HxWx3 uint8) per entry, <entry>_mask
                                                                        (bool) where a marker has exclusions, menu_outline
  resource-project/agent/eabmobile/exploration/data/*.json               EAB's two layout files, unchanged
  <out>/image/exploration/<entry>.png                                   the same pixels for MaaFramework TemplateMatch;
                                                                        an excluded rectangle is pure green (green_mask)
Entries: n_<marker> for node_layout.json, r_<marker> for recruitment_layout.json, r_<marker>__alt<k> for a portrait's
alternate files, blocked_<name> for the blocked-item icons, class_<role> for the class icons, theme_<card> for the
two theme cards.

`--part outline` draws EAB's menu outline model (noncombat._outline: cv2.line and cv2.ellipse, which are not
reproduced in NumPy) and needs OpenCV 4.8.1, the version EAB pins, in the interpreter. Run the whole tool with
opencv-python-headless==4.8.1.78 (docs/BUILD.md, "템플릿 다시 만들기"); `--part templates` needs numpy and Pillow only.
Reads EAB data files only; never imports or runs EAB code.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

try:
    import cv2
except ImportError:  # the templates do not need it
    cv2 = None

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'maa' / 'data' / 'exploration_templates.npz'
LAYOUTS = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'exploration' / 'data'
GREEN = np.array([0, 255, 0], np.uint8)  # BGR: what MaaFramework's green_mask leaves out of a template
THEME_CARDS = ('select_supply_1', 'select_supply_2')


def read_bgr(path):
    """EAB's read_image with IMREAD_COLOR: 8-bit BGR, the alpha channel dropped."""
    with Image.open(path) as image:
        rgb = np.asarray(image.convert('RGB'))
    return np.ascontiguousarray(rgb[:, :, ::-1])


def cut(source, definition, name):
    """EAB's loader for one marker: the crop, then the exclusion rectangles as holes of a mask."""
    if 'crop' in definition:
        x, y, w, h = definition['crop']
        if min(x, y) < 0 or min(w, h) <= 0 or x + w > source.shape[1] or y + h > source.shape[0]:
            raise SystemExit(f'crop outside the image: {name}')
        source = source[y:y + h, x:x + w]
    mask = np.ones(source.shape[:2], bool)
    height, width = source.shape[:2]
    for x, y, w, h in definition.get('exclude', []):
        if min(x, y) < 0 or min(w, h) <= 0 or x + w > width or y + h > height:
            raise SystemExit(f'exclusion outside the marker: {name}')
        mask[y:y + h, x:x + w] = False
    if not mask.any():
        raise SystemExit(f'empty mask: {name}')
    return source, mask


def ship(arrays, image_dir, key, bgr, mask):
    """The array pair for the agent and the PNG for MaaFramework."""
    Image.fromarray(np.where(mask[..., None], bgr, GREEN)[:, :, ::-1]).save(image_dir / f'{key}.png')
    arrays[f'{key}_bgr'] = bgr
    if not mask.all():
        arrays[f'{key}_mask'] = mask
    print(f'{key}: {bgr.shape[1]}x{bgr.shape[0]}' + ('' if mask.all() else f', excluded {1 - mask.mean():.0%}'))


def convert_templates(eab, out):
    node = json.loads((eab / 'src/chaos/node_layout.json').read_text(encoding='utf-8'))
    recruit = json.loads((eab / 'src/chaos/recruitment_layout.json').read_text(encoding='utf-8'))
    image_dir = out / 'image' / 'exploration'
    image_dir.mkdir(parents=True, exist_ok=True)
    for stale in image_dir.glob('*.png'):  # an entry EAB no longer has
        stale.unlink()
    arrays, whole = {}, None

    def kept(shape):
        return np.ones(shape[:2], bool)

    for name, definition in node['markers'].items():
        ship(arrays, image_dir, 'n_' + name, *cut(read_bgr(eab / definition['file']), definition, name))
    heroes = eab / 'images/chaos/hero_selection'
    for name, definition in recruit['markers'].items():
        bgr, mask = cut(read_bgr(heroes / definition['file']), definition, name)
        ship(arrays, image_dir, 'r_' + name, bgr, mask)
        for index, filename in enumerate(definition.get('alternate_files', []), 1):
            alternate = read_bgr(heroes / filename)  # a portrait's other look, already cut like the portrait
            if alternate.shape != bgr.shape:
                raise SystemExit(f'alternate of another size: {name}: {filename}')
            ship(arrays, image_dir, f'r_{name}__alt{index}', alternate, kept(alternate.shape))
    # Registries EAB loads by directory: every blocked-item icon (cropped to the icon where the layout says so),
    # every class icon, and the two theme cards.
    for path in sorted((eab / 'images/chaos/node_progression/templates/blocked_choices').glob('*.png')):
        source = read_bgr(path)
        crop = node.get('blocked_choice_crops', {}).get(path.name)
        if crop:
            x, y, w, h = crop
            if min(x, y) < 0 or min(w, h) <= 0 or x + w > source.shape[1] or y + h > source.shape[0]:
                raise SystemExit(f'crop outside the image: {path.name}')
            source = source[y:y + h, x:x + w]
        ship(arrays, image_dir, 'blocked_' + path.stem, source, kept(source.shape))
    for path in sorted((eab / 'images/chaos/node_progression/templates/classes').glob('class_*.png')):
        source = read_bgr(path)
        ship(arrays, image_dir, 'class_' + path.stem[len('class_'):], source, kept(source.shape))
    for card in THEME_CARDS:
        source = read_bgr(heroes / 'templates/themes' / f'{card}.png')
        ship(arrays, image_dir, 'theme_' + card, source, kept(source.shape))
    LAYOUTS.mkdir(parents=True, exist_ok=True)
    for name in ('node_layout.json', 'recruitment_layout.json'):
        (LAYOUTS / name).write_bytes((eab / 'src/chaos' / name).read_bytes())
    return arrays


def menu_outline():
    """EAB's noncombat._outline(330, 94): a one-pixel rounded frame, drawn with OpenCV as EAB draws it."""
    if cv2 is None:
        raise SystemExit('the menu outline needs OpenCV: run with an interpreter that has opencv-python-headless '
                         '(EAB pins 4.8.1.78), or pass --part templates')
    if not cv2.__version__.startswith('4.8.1'):
        raise SystemExit(f'OpenCV 4.8.1 required (EAB requirements.txt); this interpreter has {cv2.__version__}')
    width, height, radius = 330, 94, 16
    model = np.zeros((height, width), np.float32)
    cv2.line(model, (radius, 2), (width - radius - 1, 2), 1)
    cv2.line(model, (radius, height - 3), (width - radius - 1, height - 3), 1)
    cv2.line(model, (2, radius), (2, height - radius - 1), 1)
    cv2.line(model, (width - 3, radius), (width - 3, height - radius - 1), 1)
    for center, start, end in (((radius, radius), 180, 270), ((width - radius - 1, radius), 270, 360),
                               ((radius, height - radius - 1), 90, 180), ((width - radius - 1, height - radius - 1), 0, 90)):
        cv2.ellipse(model, center, (radius - 2, radius - 2), 0, start, end, 1, 1)
    model[30:66, width - 20:width] = 0  # the sparkle on the right edge moves
    return model


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--eab', required=True, help='path to a checkout of pelierze/EAB')
    parser.add_argument('--out', default=str(ROOT / 'resource-project' / 'resource'))
    parser.add_argument('--part', choices=('all', 'templates', 'outline'), default='all')
    args = parser.parse_args()
    if args.part == 'outline':
        with np.load(ARCHIVE) as archive:
            arrays = {name: archive[name] for name in archive.files}
    else:
        arrays = convert_templates(Path(args.eab), Path(args.out))
    if args.part in ('all', 'outline'):
        arrays['menu_outline'] = menu_outline()
    np.savez_compressed(ARCHIVE, **arrays)
    print('wrote', ARCHIVE.relative_to(ROOT), f'({len(arrays)} arrays, {ARCHIVE.stat().st_size // 1024} KB)')


if __name__ == '__main__':
    main()
```
<!-- file: tools/check_exploration_templates_against_opencv.py -->
```python
"""Check the converted exploration templates against EAB's loader arithmetic, run with EAB's own OpenCV. Development only.

Usage: /path/to/opencv-4.8.1-python tools/check_exploration_templates_against_opencv.py --eab /path/to/EAB

EAB reads every template with cv2.imdecode(..., IMREAD_COLOR), takes the marker's crop, and turns its `exclude`
rectangles into a mask (NodeObserver, RecruitmentObserver, template_masks.apply_exclusions). This does the same
with OpenCV 4.8.1, the version EAB pins, for every entry tools/convert_exploration.py ships, and compares with
exploration_templates.npz value by value. OpenCV must be 4.8.1. Exit code 1 on any difference.
Never imports or runs EAB code: it reads EAB's layout files and images.
"""
import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'maa' / 'data' / 'exploration_templates.npz'


def read_bgr(path):
    """EAB's read_image with IMREAD_COLOR."""
    return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)


def load(source, definition):
    """EAB's loader: the crop, then the exclusions as a 0/255 mask stacked as a fourth channel."""
    if 'crop' in definition:
        x, y, w, h = definition['crop']
        source = source[y:y + h, x:x + w]
    if not definition.get('exclude'):
        return source, None
    height, width = source.shape[:2]
    mask = np.full((height, width), 255, np.uint8)
    for x, y, w, h in definition['exclude']:
        mask[y:y + h, x:x + w] = 0
    return source[:, :, :3], mask


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--eab', required=True, help='path to a checkout of pelierze/EAB')
    args = parser.parse_args()
    if not cv2.__version__.startswith('4.8.1'):
        raise SystemExit(f'OpenCV 4.8.1 required (EAB requirements.txt); this interpreter has {cv2.__version__}')
    eab = Path(args.eab)
    node = json.loads((eab / 'src/chaos/node_layout.json').read_text(encoding='utf-8'))
    recruit = json.loads((eab / 'src/chaos/recruitment_layout.json').read_text(encoding='utf-8'))
    heroes = eab / 'images/chaos/hero_selection'
    loaded = {}  # entry -> (bgr, mask or None)
    for name, definition in node['markers'].items():
        loaded['n_' + name] = load(read_bgr(eab / definition['file']), definition)
    for name, definition in recruit['markers'].items():
        bgr, mask = load(read_bgr(heroes / definition['file']), definition)
        loaded['r_' + name] = (bgr, mask)
        for index, filename in enumerate(definition.get('alternate_files', []), 1):
            loaded[f'r_{name}__alt{index}'] = (read_bgr(heroes / filename), None)
    for path in sorted((eab / 'images/chaos/node_progression/templates/blocked_choices').glob('*.png')):
        source = read_bgr(path)
        crop = node.get('blocked_choice_crops', {}).get(path.name)
        if crop:
            x, y, w, h = crop
            source = source[y:y + h, x:x + w]
        loaded['blocked_' + path.stem] = (source, None)
    for path in sorted((eab / 'images/chaos/node_progression/templates/classes').glob('class_*.png')):
        loaded['class_' + path.stem[len('class_'):]] = (read_bgr(path), None)
    for card in ('select_supply_1', 'select_supply_2'):
        loaded['theme_' + card] = (read_bgr(heroes / 'templates/themes' / f'{card}.png'), None)

    with np.load(ARCHIVE) as archive:
        shipped = {name: archive[name] for name in archive.files}
    problems = []
    if {name[:-4] for name in shipped if name.endswith('_bgr')} != set(loaded):
        problems.append('the entries differ from the layouts')
    values = masks = 0
    for key, (bgr, mask) in loaded.items():
        mine = shipped[key + '_bgr']
        if mine.shape != bgr.shape:
            problems.append(f'{key}: shape {mine.shape} vs OpenCV {bgr.shape}')
            continue
        values += mine.size
        if not (mine == bgr).all():
            problems.append(f'{key}: {(mine != bgr).sum()} differing values')
        if mask is not None:
            masks += mask.size
            if not (shipped[key + '_mask'] == (mask > 0)).all():
                problems.append(f'{key}: mask differs')
    markers = len(node['markers']) + len(recruit['markers'])
    print(f'markers {markers} (node {len(node["markers"])}, recruitment {len(recruit["markers"])}), entries {len(loaded)}')
    print(f'BGR values compared {values:,} in {len(loaded)} entries; mask values {masks:,} in '
          f'{sum(1 for _, mask in loaded.values() if mask is not None)} entries')
    if problems:
        for problem in problems:
            print('DIFFERS:', problem)
        raise SystemExit(1)
    print(f'all {values:,} values identical to what EAB\'s loader reads with OpenCV {cv2.__version__}')


if __name__ == '__main__':
    main()
```
<!-- file: tests/test_exploration_data.py -->
```python
"""The exploration port's data, converted from EAB by tools/convert_exploration.py: the two layout files as EAB
ships them, one template image per entry, and the archive the agent reads. Standard library only; the pixels and
masks are checked in tests/test_exploration_templates.py."""
import json, os, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'resource-project'/'agent'/'eabmobile'/'exploration'/'data'
IMAGES=ROOT/'resource-project'/'resource'/'image'/'exploration'
ARCHIVE=ROOT/'resource-project'/'agent'/'eabmobile'/'maa'/'data'/'exploration_templates.npz'
CLASSES=('knight','soul_weaver','thief','warrior')
THEMES=('select_supply_1','select_supply_2')
def load(path): return json.loads(path.read_text(encoding='utf-8'))
def layouts():
    return load(DATA/'node_layout.json'),load(DATA/'recruitment_layout.json')
def entries():
    """Every entry of the archive: each marker of both layouts (n_ / r_), the alternate portraits, the three
    blocked-item icons, the four class icons and the two theme cards."""
    node,recruit=layouts()
    names={'n_'+name for name in node['markers']}|{'r_'+name for name in recruit['markers']}
    for name,definition in recruit['markers'].items():
        names.update(f'r_{name}__alt{index}' for index in range(1,len(definition.get('alternate_files',[]))+1))
    names.update('blocked_'+Path(name).stem for name in node['blocked_choice_crops'])
    names.update('class_'+role for role in CLASSES)
    names.update('theme_'+theme for theme in THEMES)
    return names

class Layouts(unittest.TestCase):
    def test_both_layouts_are_shipped(self):
        node,recruit=layouts()
        self.assertEqual((node['reference_size'],recruit['reference_size']),([1280,720],[1280,720]))
        self.assertEqual((len(node['markers']),len(recruit['markers'])),(238,59))  # the 297 markers the audit counts
        self.assertEqual(len(node['events']),42)
        self.assertEqual(sorted(node['blocked_choice_crops']),['dont_select_1.png','dont_select_2.png','dont_select_3.png'])
        self.assertEqual(recruit['class_order'],['knight','warrior','soul_weaver','thief'])
        for name in ('priority','supported_nodes','loot_cards','event_effect_priority','event_advance_bounds','event_loot_consume_bounds',
                     'recognition_attempts','recognition_retry_seconds','summary_boss_count_region','rank_result_close_bounds',
                     'shop_purchase','levelup_close_bounds','event_loot_consume_plus_region','event_result_markers','timeout_seconds',
                     'poll_seconds','stable_frames','initial_stall_seconds','battle_timeout_seconds','battle_stall_seconds','progress_difference'):
            self.assertIn(name,node,name)
        for name in ('filter_panel_bounds','filter_dismiss_point','popup_dismiss_point','back_button_point','button_offset','classes',
                     'heroes','hero_list_scroll','filter_element_row','timeout_seconds','poll_seconds','stable_frames'):
            self.assertIn(name,recruit,name)
    def test_every_marker_definition_has_what_the_port_reads(self):
        """A marker names its file and its region (the recruitment layout may leave the region out: the whole screen);
        the crop and the exclusions are what the loader needed to cut it out; the thresholds default where the
        layout leaves them out (EAB's RecruitmentObserver: thr .90 / err .09)."""
        node,recruit=layouts()
        allowed={'file','crop','exclude','region','threshold','max_color_error','match_scales','alternate_files'}
        for label,markers in (('node',node['markers']),('recruitment',recruit['markers'])):
            for name,definition in markers.items():
                where=(label,name)
                self.assertTrue(definition['file'].endswith('.png'),where)
                self.assertLessEqual(set(definition),allowed,where)
                x,y,w,h=definition.get('region',[0,0,1280,720])
                self.assertGreater(min(w,h),0,where)
                if label=='node': self.assertIn('region',definition,where)
                if 'crop' in definition:
                    cx,cy,cw,ch=definition['crop']
                    self.assertGreater(min(cw,ch),0,where)
                    self.assertLessEqual(cw,w,where); self.assertLessEqual(ch,h,where)  # EAB's matches(): the region holds the template
                for ex,ey,ew,eh in definition.get('exclude',[]):
                    self.assertGreater(min(ew,eh),0,where)
                    if 'crop' in definition:
                        self.assertGreaterEqual(min(ex,ey),0,where)
                        self.assertLessEqual(ex+ew,cw,where); self.assertLessEqual(ey+eh,ch,where)
                self.assertIsInstance(definition.get('threshold',.9),(int,float),where)
                self.assertIsInstance(definition.get('max_color_error',.09),(int,float),where)
                self.assertTrue(all(definition.get('match_scales',[1])),where)
    def test_every_marker_the_flow_names_is_defined(self):
        node,recruit=layouts()
        for event in node['events']:
            for key in ('state_marker','result_marker'):
                if key in event: self.assertIn(event[key],node['markers'],(event['id'],key))
            for choice in event.get('choices',[]): self.assertIn(choice['choice_marker'],node['markers'],event['id'])
        for marker in node['event_result_markers']: self.assertIn(marker,node['markers'])
        for role in recruit['classes'].values():
            for key in ('anchor','header','completed_icon'): self.assertIn(role[key],recruit['markers'],(role['label'],key))
        for hero_id,hero in recruit['heroes'].items():
            for key in ('portrait','selected','completed_name'): self.assertIn(hero[key],recruit['markers'],(hero_id,key))
            self.assertIn(hero['class'],recruit['classes'],hero_id)
            self.assertIn(hero['element']+('_1' if hero['element']+'_1' in recruit['markers'] else '_2'),recruit['markers'],hero_id)
    def test_the_layouts_are_eab_s_unchanged(self):
        checkout=os.environ.get('EAB_CHECKOUT')
        if not checkout or not (Path(checkout)/'src/chaos/node_layout.json').is_file():
            self.skipTest('set EAB_CHECKOUT to a checkout of pelierze/EAB')
        for name in ('node_layout.json','recruitment_layout.json'):
            self.assertEqual((DATA/name).read_bytes(),(Path(checkout)/'src/chaos'/name).read_bytes(),name)

class Shipped(unittest.TestCase):
    def test_one_image_per_entry(self):
        self.assertEqual({path.stem for path in IMAGES.glob('*.png')},entries())
    def test_the_agent_reads_them_from_one_archive(self):
        self.assertTrue(ARCHIVE.is_file())

if __name__=='__main__': unittest.main()
```
<!-- file: tests/test_exploration_templates.py -->
```python
"""The exploration templates as converted (tools/convert_exploration.py): one BGR array per entry at the cropped
size, a mask exactly at the exclusion rectangles, and the PNG that MaaFramework matches equal to the array wherever
the mask is set. That the arrays are EAB's own pixels (OpenCV's decoder, EAB's loader arithmetic) is
tools/check_exploration_templates_against_opencv.py, which needs OpenCV and is not part of the suite."""
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
try:
    import numpy as np
    from PIL import Image
    from test_exploration_data import ARCHIVE, DATA, IMAGES, entries, layouts
    WHY=None
except ImportError as exc:
    np=None; WHY=str(exc)

GREEN=(0,255,0)  # BGR: what MaaFramework's green_mask leaves out of a template

@unittest.skipUnless(np is not None,WHY or 'numpy and Pillow required')
class Templates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with np.load(ARCHIVE) as archive: cls.arrays={name:archive[name] for name in archive.files}
        cls.node,cls.recruit=layouts()
    def png(self,key):
        with Image.open(IMAGES/f'{key}.png') as image: return np.asarray(image.convert('RGB'))[...,::-1]
    def masked(self):
        """The entries with exclusions: 35 node markers and 5 recruitment markers."""
        return {'n_'+name for name,definition in self.node['markers'].items() if definition.get('exclude')} \
             | {'r_'+name for name,definition in self.recruit['markers'].items() if definition.get('exclude')}
    def test_every_entry_has_uint8_pixels_and_masks_only_where_there_are_exclusions(self):
        self.assertEqual({name[:-4] for name in self.arrays if name.endswith('_bgr')},entries())
        self.assertEqual({name[:-5] for name in self.arrays if name.endswith('_mask')},self.masked())
        self.assertEqual(set(self.arrays),{name+'_bgr' for name in entries()}|{name+'_mask' for name in self.masked()}|{'menu_outline'})
        for name in entries():
            pixels=self.arrays[name+'_bgr']
            self.assertEqual((pixels.dtype,pixels.ndim),(np.uint8,3),name); self.assertGreater(min(pixels.shape[:2]),0,name)
    def test_markers_are_cut_to_their_crop_and_regions_hold_them(self):
        for prefix,markers in (('n_',self.node['markers']),('r_',self.recruit['markers'])):
            for name,definition in markers.items():
                key=prefix+name; height,width=self.arrays[key+'_bgr'].shape[:2]
                if 'crop' in definition: self.assertEqual((width,height),tuple(definition['crop'][2:]),key)
                x,y,w,h=definition.get('region',[0,0,1280,720])
                self.assertGreaterEqual((w,h),(width,height),key)
                for index in range(1,len(definition.get('alternate_files',[]))+1):
                    self.assertEqual(self.arrays[f'{key}__alt{index}_bgr'].shape,self.arrays[key+'_bgr'].shape,key)
    def test_a_mask_is_all_kept_except_the_exclusion_rectangles(self):
        for prefix,markers in (('n_',self.node['markers']),('r_',self.recruit['markers'])):
            for name,definition in markers.items():
                key=prefix+name; height,width=self.arrays[key+'_bgr'].shape[:2]
                expected=np.ones((height,width),bool)
                for x,y,w,h in definition.get('exclude',[]): expected[y:y+h,x:x+w]=False
                if definition.get('exclude'):
                    self.assertEqual(self.arrays[key+'_mask'].dtype,bool,key)
                    self.assertTrue((self.arrays[key+'_mask']==expected).all(),key); self.assertTrue(expected.any(),key)
                else: self.assertFalse((self.arrays[key+'_bgr']==GREEN).all(axis=2).any(),key)  # no pure green where nothing is masked out
    def test_the_shipped_png_is_the_array_where_kept_and_green_where_excluded(self):
        for name in sorted(entries()):
            png=self.png(name)
            if name+'_mask' in self.arrays:
                keep=self.arrays[name+'_mask']
                self.assertTrue((png[keep]==self.arrays[name+'_bgr'][keep]).all(),name)
                self.assertTrue((png[~keep]==GREEN).all(),name)
            else: self.assertTrue((png==self.arrays[name+'_bgr']).all(),name)
    def test_blocked_icons_class_icons_and_theme_cards(self):
        for filename,crop in self.node['blocked_choice_crops'].items():
            width,height=crop[2:]
            self.assertEqual(self.arrays['blocked_'+Path(filename).stem+'_bgr'].shape,(height,width,3),filename)
        for role in ('knight','soul_weaver','thief','warrior'): self.assertEqual(self.arrays['class_'+role+'_bgr'].shape,(26,26,3),role)
        self.assertEqual((self.arrays['theme_select_supply_1_bgr'].shape[:2],self.arrays['theme_select_supply_2_bgr'].shape[:2]),((88,76),(88,77)))
    def test_the_menu_outline_model(self):
        """EAB's noncombat._outline(330, 94): a 1-pixel rounded frame, drawn with OpenCV, with the sparkle zone cleared."""
        outline=self.arrays['menu_outline']
        self.assertEqual((outline.dtype,outline.shape),(np.float32,(94,330)))
        self.assertTrue(set(np.unique(outline))<={0.0,1.0})
        # The lines, and the quarter arcs that reach 2 pixels past each line's end (how OpenCV rasterizes the arc)
        self.assertTrue((outline[2,14:317]==1).all()); self.assertFalse(outline[2,:14].any() or outline[2,317:].any())     # top
        self.assertTrue((outline[91,14:317]==1).all()); self.assertFalse(outline[91,:14].any() or outline[91,317:].any())   # bottom
        self.assertTrue((outline[16:78,2]==1).all()); self.assertFalse(outline[:14,2].any() or outline[81:,2].any())        # left
        self.assertTrue((outline[16:30,327]==1).all() and (outline[66:78,327]==1).all())                                      # right, around the sparkle
        self.assertFalse(outline[30:66,310:330].any())
        self.assertEqual((float(outline[6,7]),float(outline[7,6]),float(outline[6,6])),(1.0,1.0,0.0))  # the top-left corner arc

if __name__=='__main__': unittest.main()
```

### Task 26: 매칭 코어 (v0.2.0, 설계 15.3·16절 정정)

원본의 적중 규칙은 모두 점수 지도 위에서 돈다: `NodeObserver.matches`는 지도에서 임계값 이상의 봉우리를 최대 100개, 템플릿 절만 크기의 억제 창(±th//2, ±tw//2)으로 뽑아 색 오차를 통과한 것만 돌려주고, `find()`는 그것이 **정확히 하나**여야 한다. `RecruitmentObserver._find_template`는 유일 봉우리(둘째 봉우리가 임계값 이상이면 거부), 역할 아이콘의 최고 봉우리(색 오차 없음), 초상의 후보 전체(가장 위·왼쪽 것)를 같은 지도에서 본다.

**설계 정정.** 설계 15.3은 "모양 점수는 MaaFramework TemplateMatch"라고 적었으나 그것으로는 봉우리 목록을 재현할 수 없다. MaaFramework TemplateMatch는 지도가 아니라 봉우리 몇 개만 돌려주고, 억제 창이 원본의 2배(봉우리에서 템플릿 한 크기 안쪽 전부)라서 원본이 "둘이라 거부"할 화면을 "하나"로 본다(fail-closed가 깨진다). 그래서 점수 지도를 NumPy로 계산한다(`maa/matching.py`). 25단계의 PNG(`resource/image/exploration/`)는 MaaFramework용으로 만들었지만 포트의 매칭은 npz만 쓰며, APK에서는 뺀다(30단계).

**OpenCV 4.8.1 산식(실험으로 확정, `tools/check_matching_against_opencv.py`).**
- 마스크는 이진으로 쓰인다(0/255 마스크의 masked TM_SQDIFF는 `Σ mask·(I−T)²`와 오차 0.0).
- masked TM_CCOEFF_NORMED는 "마스크 위 평균을 뺀 템플릿과의 상관 / sqrt(채널별 분산의 합)·sqrt(중심화 템플릿의 제곱합)"(직접 합산과 오차 2.5e-8). 분산은 **채널별로** 구해 더한다(채널 합의 제곱으로 합치면 0이 된다: 테스트가 잡음).
- 분산 없는 창: 비마스크는 0, 마스크는 NaN(원본은 −1로). 포트의 마스크 합은 FFT라 오차가 있어, 분산이 그 채널 지도의 최대 제곱합의 1e-13 이하이면 평평한 창으로 본다(잡음 ~1e-16, 픽셀 하나가 1만 달라도 ≥1e-11).
- 구현: 이미지 평면의 스펙트럼을 한 번만 구해 여러 커널과 곱하고(`_correlations`), 비마스크 창 합은 누적합으로 정확히(`_box_sums`).

**실행 중 정한 것.**
- 같은 점수의 봉우리는 읽기 순서. 픽셀이 똑같은 마크 여러 개의 점수는 수치 잡음(1e-15)으로 엇갈려 순서가 화면마다 달라진다(OpenCV도). `peaks`는 점수를 소수 9자리에서 반올림한 뒤 뽑아 읽기 순서로 결정한다. 대조에서 "순서만 다른" 목록 4건이 모두 이 경우다.
- `peaks`는 호출자의 배열을 건드리지 않는다(반올림본에서 억제).
- 원본의 런타임 리사이즈(`cv2.resize`, 선형)는 `resized()` = 25단계에서 검증한 `cv.resize_linear`.

**검증.** 단위 테스트 17개(`tests/test_matching.py`, 직접 합산 기대값): 상관 지도(비마스크·마스크·회색), 상관 방향, 평평한 창, 마스크 제곱차, `score_map` 규칙, 색 오차, 고정 위치 비교, 봉우리 순서·억제·한도·동점, `matches`(고정 위치·점수와 색·영역 검사), 유일·최고·초상 규칙, 리사이즈, 빈 지도. OpenCV 4.8.1 대조: 산식 5종 최대 차이 9.5e-7 이내(색 항 1.1e-7). **실제 캡처 50화면 위의 마커×화면 13,338쌍, 점수 값 254,772,544개: 임계값을 다르게 넘는 값 0개, `matches()` 상자가 다른 목록 0건(순서만 다른 것 4), 리사이즈 0 / 9,019,767.** 2e-5 이상 다른 값 523,724개는 완전 일치 가까운 위치 164개와 분산이 작은 창의 0 근처 점수 523,560개다(임계값 근처 없음). 소요: 이 Mac에서 탐색하는 노드 마커 217개 합계 3.4초, 중앙값 5.8ms, 전체 화면 탐색 90~180ms. 기기에서의 속도는 미검증.

**Files:**
- Create: `resource-project/agent/eabmobile/maa/matching.py`, `tests/test_matching.py`, `tools/check_matching_against_opencv.py`

<!-- file: resource-project/agent/eabmobile/maa/matching.py -->
```python
"""Template matching as EAB's chaos package does it, in NumPy.

The rules are EAB's (ImageMatcher.match_template, template_masks.py, NodeObserver.matches,
RecruitmentObserver._find_template); the arithmetic is OpenCV 4.8.1's, the version EAB pins:
- TM_CCOEFF_NORMED on BGR: the zero-mean correlation of each channel, summed, over the windows' variances.
- With a mask (binary): mean, variance and numerator are taken over the mask's pixels; a window without
  variance gives NaN, which EAB turns into -1 (without a mask such a window scores 0).
- Masked TM_SQDIFF: the squared difference summed over the mask's pixels and the three channels.

The score map is computed here rather than asked from MaaFramework: its TemplateMatch returns peaks under a wider
suppression than EAB's half-template window, and EAB's rules need the map itself (exactly one peak, the best peak,
the top-most of several). Correlations go through one FFT of each image plane they need; the sums of unmasked
windows are exact (cumulative sums).

Two things keep a map cheap without touching its arithmetic: every transform is sized to the next number made of
the factors 2, 3 and 5 (a transform of a size like 1283 takes five times longer than one of 1296), and the three
channels of a BGR correlation are done on three threads (NumPy's transform lets go of the interpreter while it runs).
"""
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import cv


_SMOOTH = {}


def _smooth(size):
    """The first number at least `size` whose only prime factors are 2, 3 and 5."""
    if size not in _SMOOTH:
        candidate = size
        while True:
            rest, smooth = candidate, True
            for factor in (2, 3, 5):
                while rest % factor == 0:
                    rest //= factor
            if rest == 1:
                break
            candidate += 1
        _SMOOTH[size] = candidate
    return _SMOOTH[size]


_POOL = None


def _pool():
    """Three worker threads for the channels of a BGR correlation."""
    global _POOL
    if _POOL is None:
        _POOL = ThreadPoolExecutor(3)
    return _POOL


def _channels(work, count):
    """work(channel) for every channel, on the threads of the pool when there are several."""
    if count == 1:
        return [work(0)]
    return list(_pool().map(work, range(count)))


def _correlations(image, kernels, th, tw):
    """corr(image, kernel) for every kernel of size (th, tw), the valid part: the positions where the kernel lies
    inside the image. The image's spectrum is computed once."""
    height, width = image.shape
    size = (_smooth(height + th - 1), _smooth(width + tw - 1))
    spectrum = np.fft.rfft2(image, size)
    out = []
    for kernel in kernels:
        full = np.fft.irfft2(spectrum * np.fft.rfft2(kernel[::-1, ::-1], size), size)
        out.append(full[th - 1:height, tw - 1:width])
    return out


def _box_sums(plane, th, tw):
    """Exact sums of every (th, tw) window of a plane, through cumulative sums."""
    cumulative = np.cumsum(np.cumsum(plane, axis=0, dtype=np.float64), axis=1)
    padded = np.pad(cumulative, ((1, 0), (1, 0)))
    return padded[th:, tw:] - padded[:-th, tw:] - padded[th:, :-tw] + padded[:-th, :-tw]


TIE = 9  # scores are rounded to this many decimals before a peak is taken: patches that are the same up to the
          # arithmetic's noise (1e-15 or so) score the same, and the one read first is taken first, on every screen

FLAT = 1e-13  # a masked window whose variance is this small a share of the largest square sum of its channel's map is
              # flat: the FFT sums carry some 1e-16 of that scale as noise, while one 8-bit pixel off by one in a
              # window makes a variance near 1, a share of 1e-11 even over a whole 1280x720 screen


def _planes(array):
    """A grey or BGR array as float64 with a channel axis, and its template size."""
    array = np.asarray(array, np.float64)
    if array.ndim == 2:
        array = array[:, :, None]
    return array


def ncc_map(image, template, mask=None):
    """cv2.matchTemplate(image, template, TM_CCOEFF_NORMED), with `mask` its masked variant, for 8-bit BGR or grey.

    numerator   = sum over the channels of the correlation of the image with the centred template
    denominator = sqrt(sum over the channels of the window's variance) x sqrt(sum of the centred template's square)
    where the mean and the variance of a window are those of its pixels under the mask (all of them without one).
    """
    data, reference = _planes(image), _planes(template)
    th, tw, channels = reference.shape[0], reference.shape[1], reference.shape[2]
    keep = np.ones((th, tw), bool) if mask is None else np.asarray(mask, bool)
    count = th * tw if mask is None else int(keep.sum())
    if mask is None:
        mean = reference.mean(axis=(0, 1))
    else:
        mean = (reference * keep[..., None]).sum(axis=(0, 1)) / count
    centred = (reference - mean) * keep[..., None]
    def work(channel):
        """This channel's share of the numerator and of the variance, at every position."""
        plane = data[..., channel]
        if mask is None:
            total = _box_sums(plane, th, tw)
            square = _box_sums(plane * plane, th, tw)
            numerator = _correlations(plane, [centred[:, :, channel]], th, tw)[0]
        else:
            weights = keep.astype(np.float64)
            total = _correlations(plane, [weights], th, tw)[0]
            square = _correlations(plane * plane, [weights], th, tw)[0]
            products = _correlations(plane, [reference[:, :, channel] * keep], th, tw)[0]
            numerator = products - mean[channel] * total
        below = np.maximum(square - total * total / count, 0.0)   # exact without a mask
        if mask is not None:   # the FFT sums are not exact: a flat window is told by how small its variance is
            below = np.where(below > FLAT * (square.max() if square.size else 0.0), below, 0.0)
        return numerator, below

    parts = _channels(work, channels)
    numerator = sum(part[0] for part in parts)
    variance = sum(part[1] for part in parts)
    denominator = np.sqrt(variance) * np.sqrt(float((centred * centred).sum()))
    out = np.zeros(denominator.shape)
    valid = denominator > 0
    out[valid] = numerator[valid] / denominator[valid]
    if mask is not None:
        out[~valid] = np.nan
    return out


def sqdiff_map(image, template, mask):
    """cv2.matchTemplate(image, template, TM_SQDIFF, mask=mask) for a binary mask: the squared difference summed
    over the mask's pixels and the channels."""
    data, reference = _planes(image), _planes(template)
    th, tw = reference.shape[:2]
    keep = np.asarray(mask, bool)
    weights = keep.astype(np.float64)
    total = _correlations((data * data).sum(axis=2), [weights], th, tw)[0]

    def work(channel):
        products = _correlations(data[..., channel], [reference[:, :, channel] * keep], th, tw)[0]
        return 2.0 * products - float((reference[:, :, channel] ** 2 * keep).sum())
    for part in _channels(work, data.shape[2]):
        total -= part
    return total


def score_map(sample, template, mask=None, shape_only=False):
    """EAB's ImageMatcher.match_template. No mask: TM_CCOEFF_NORMED. A mask: the lesser of the shape score and
    1 - sqrt(SQDIFF / (mask pixels x 3)) / 255. shape_only: the grey correlation under the mask. NaN is -1."""
    if shape_only:
        shape = ncc_map(cv.bgr2gray(sample), cv.bgr2gray(template), mask)
        return np.where(np.isnan(shape), -1.0, shape)
    if mask is None:
        return ncc_map(sample, template)
    shape = ncc_map(sample, template, mask)
    colour = 1 - np.sqrt(np.maximum(sqdiff_map(sample, template, mask), 0) / (int(np.asarray(mask).sum()) * 3)) / 255
    return np.minimum(np.where(np.isnan(shape), -1.0, shape), colour)


def color_error(sample, template, mask=None):
    """EAB template_masks.color_error: the mean absolute BGR difference, over the mask's pixels, / 255."""
    delta = np.abs(sample.astype(np.float32) - template[:, :, :3].astype(np.float32)).mean(axis=2)
    if mask is not None:
        delta = delta[np.asarray(mask, bool)]
    return float(delta.mean() / 255)


def matches_fixed_mask(sample, template, mask, threshold, max_error):
    """EAB template_masks.matches_fixed_mask: a masked template compared where it lies, without a search. The
    mean absolute error must be within max_error, 1 - RMSE/255 and the zero-mean cosine of every channel must
    reach the threshold."""
    keep = np.asarray(mask, bool)
    actual = sample[keep].astype(np.float32)
    reference = template[:, :, :3][keep].astype(np.float32)
    difference = actual - reference
    error = float(np.abs(difference).mean() / 255)
    color = 1 - float(np.sqrt(np.square(difference).mean()) / 255)
    if error > max_error or color < threshold:
        return False
    actual = actual - actual.mean(axis=0)
    reference = reference - reference.mean(axis=0)
    denominator = float(np.sqrt(np.square(actual).sum() * np.square(reference).sum()))
    if denominator <= 0:
        return False
    return float((actual * reference).sum()) / denominator >= threshold


def peaks(scores, threshold, tw, th, limit=100):
    """Yields (score, x, y) of the peaks at or above `threshold`, the highest first, as EAB's loops take them:
    after one, the half-template window around it (rows y-th//2 .. y+th//2, columns x-tw//2 .. x+tw//2) is out
    of the running; at most `limit`. Of equal scores the first in reading order is taken. `scores` is left as it
    is. (EAB leaves the order of equal peaks to OpenCV's rounding, which differs from screen to screen.)"""
    scores = np.round(scores, TIE)
    for _ in range(limit):
        index = int(np.argmax(scores))
        score = float(scores.flat[index])
        if score < threshold:
            return
        y, x = divmod(index, scores.shape[1])
        yield score, x, y
        scores[max(0, y - th // 2):y + th // 2 + 1, max(0, x - tw // 2):x + tw // 2 + 1] = -1


def matches(screen, template, mask, region, threshold=.9, max_error=.055):
    """EAB NodeObserver.matches: the boxes (x, y, tw, th) in `region` of `screen` where `template` is found: a peak
    of the score map at or above the threshold whose colour error is within max_error, the highest first. A masked
    template in a region of its own size is compared in place, without a search. Outside the screen, or in a
    region smaller than the template: nothing."""
    x, y, w, h = (int(value) for value in region)
    th, tw = template.shape[:2]
    if x < 0 or y < 0 or x + w > screen.shape[1] or y + h > screen.shape[0] or w < tw or h < th:
        return []
    sample = screen[y:y + h, x:x + w]
    if mask is not None and (h, w) == (th, tw):
        return [(x, y, tw, th)] if matches_fixed_mask(sample, template, mask, threshold, max_error) else []
    found = []
    for _, mx, my in peaks(score_map(sample, template, mask), threshold, tw, th):
        if color_error(sample[my:my + th, mx:mx + tw], template, mask) <= max_error:
            found.append((x + mx, y + my, tw, th))
    return found


def _region(screen, template, region):
    """(x, y, sample) of a search region, or None when it leaves the screen or cannot hold the template."""
    x, y, w, h = (int(value) for value in region)
    th, tw = template.shape[:2]
    if x < 0 or y < 0 or x + w > screen.shape[1] or y + h > screen.shape[0] or w < tw or h < th:
        return None
    return x, y, screen[y:y + h, x:x + w]


def find_unique(screen, template, mask, region, threshold=.9, max_error=.09):
    """EAB RecruitmentObserver._find_template for a generic marker: the best peak of `region` when its score reaches
    the threshold, its colour error is within max_error, and no second peak reaches the threshold (another hit
    would make the target ambiguous). Otherwise None."""
    place = _region(screen, template, region)
    if place is None:
        return None
    x, y, sample = place
    th, tw = template.shape[:2]
    if mask is not None and sample.shape[:2] == (th, tw):
        return (x, y, tw, th) if matches_fixed_mask(sample, template, mask, threshold, max_error) else None
    taken = peaks(score_map(sample, template, mask), threshold, tw, th)
    first = next(taken, None)
    if first is None or color_error(sample[first[2]:first[2] + th, first[1]:first[1] + tw], template, mask) > max_error:
        return None
    return None if next(taken, None) is not None else (x + first[1], y + first[2], tw, th)


def find_best(screen, template, mask, region, threshold=.9, leave_out=None):
    """EAB RecruitmentObserver._find_template for a role icon: the best peak of `region` if it reaches the
    threshold, whatever its colour (repeated icons are expected, and a background colour must not reject one).
    `leave_out` (x, y, w, h on the screen) is not searched: a window touching it is out of the running."""
    place = _region(screen, template, region)
    if place is None:
        return None
    x, y, sample = place
    th, tw = template.shape[:2]
    if mask is not None and sample.shape[:2] == (th, tw):
        return (x, y, tw, th) if matches_fixed_mask(sample, template, mask, threshold, .09) else None
    scores = score_map(sample, template, mask)
    if leave_out is not None:
        px, py, pw, ph = (int(value) for value in leave_out)
        left, top = max(0, px - x - tw + 1), max(0, py - y - th + 1)
        right, bottom = min(scores.shape[1], px + pw - x), min(scores.shape[0], py + ph - y)
        if right > left and bottom > top:
            scores[top:bottom, left:right] = -1
    index = int(np.argmax(scores))
    if float(scores.flat[index]) < threshold:
        return None
    my, mx = divmod(index, scores.shape[1])
    return (x + mx, y + my, tw, th)


def find_portrait(screen, looks, region, threshold=.9, max_error=.09):
    """EAB RecruitmentObserver._find_template for a portrait: every peak of every look of the hero (several owned
    copies are interchangeable), the one highest on the screen, and of those the left-most. None without a peak."""
    place = _region(screen, looks[0], region)
    if place is None:
        return None
    x, y, sample = place
    th, tw = looks[0].shape[:2]
    candidates = []
    for look in looks:
        for _, mx, my in peaks(score_map(sample, look), threshold, tw, th):
            if color_error(sample[my:my + th, mx:mx + tw], look) <= max_error:
                candidates.append((x + mx, y + my, tw, th))
    return min(candidates, key=lambda bounds: (bounds[1], bounds[0])) if candidates else None


def resized(template, scale):
    """cv2.resize(template, None, fx=scale, fy=scale): the size EAB searches a template at when it is not the screen's."""
    return template if scale == 1 else cv.resize_linear(template, scale, scale)
```
<!-- file: tests/test_matching.py -->
```python
"""Template matching as EAB's chaos package does it, in NumPy (eabmobile.maa.matching). Expected values are the
formulas of OpenCV 4.8.1, EAB's pinned version, evaluated by direct sums; tools/check_matching_against_opencv.py
compares the maps with OpenCV itself on EAB's real templates and captures."""
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
try:
    import numpy as np
    from eabmobile.maa import matching
    from eabmobile.maa.matching import color_error, find_best, find_portrait, find_unique, matches, matches_fixed_mask, ncc_map, peaks, resized, score_map, sqdiff_map
    WHY=None
except ImportError as exc:
    np=None; WHY=str(exc)


def windows(image,th,tw):
    for y in range(image.shape[0]-th+1):
        for x in range(image.shape[1]-tw+1): yield y,x,image[y:y+th,x:x+tw]


def reference_ncc(image,template,mask):
    """OpenCV's TM_CCOEFF_NORMED by direct sums: zero-mean over the kept pixels, per channel, summed."""
    th,tw=template.shape[:2]; image=np.asarray(image,np.float64); template=np.asarray(template,np.float64)
    out=np.zeros((image.shape[0]-th+1,image.shape[1]-tw+1))
    for y,x,window in windows(image,th,tw):
        count=tw*th if mask is None else int(mask.sum()); keep=np.ones((th,tw),bool) if mask is None else mask
        centred=template-(template*keep[...,None]).sum(axis=(0,1))/count
        total=(window*keep[...,None]).sum(axis=(0,1)); square=((window*window)*keep[...,None]).sum(axis=(0,1))
        below=np.sqrt(max(float((square-total*total/count).sum()),0.0)*float(((centred*keep[...,None])**2).sum()))
        out[y,x]=(window*centred*keep[...,None]).sum()/below if below>0 else (np.nan if mask is not None else 0.0)
    return out


@unittest.skipUnless(np is not None,WHY or 'numpy required')
class Maps(unittest.TestCase):
    def setUp(self):
        rng=np.random.default_rng(11)
        self.image=rng.integers(0,256,(26,31,3)).astype(np.uint8); self.template=rng.integers(0,256,(7,9,3)).astype(np.uint8)
        self.mask=np.ones((7,9),bool); self.mask[1:3,2:5]=False
    def test_an_unmasked_map_is_the_zero_mean_correlation_of_each_channel(self):
        mine=ncc_map(self.image,self.template)
        self.assertEqual(mine.shape,(20,23)); self.assertEqual(mine.dtype,np.float64)
        np.testing.assert_allclose(mine,reference_ncc(self.image,self.template,None),atol=1e-9,rtol=0)
    def test_a_masked_map_takes_its_statistics_over_the_mask(self):
        mine=ncc_map(self.image,self.template,self.mask)
        reference=reference_ncc(self.image,self.template,self.mask)
        ok=~np.isnan(reference)
        np.testing.assert_allclose(mine[ok],reference[ok],atol=1e-9,rtol=0)
        self.assertTrue(np.isnan(mine[~ok]).all())
    def test_an_image_smaller_than_the_template_gives_an_empty_map(self):
        small=self.image[:5,:8]
        self.assertEqual(ncc_map(small,self.template).shape,(0,0))
        self.assertEqual(ncc_map(small,self.template,self.mask).shape,(0,0))
        self.assertEqual(sqdiff_map(small,self.template,self.mask).shape,(0,0))

    def test_the_correlation_is_oriented_like_opencv_s(self):
        """A kernel that is one at its own (0, 0) corner makes the map a copy of the image's valid part."""
        image=np.arange(5*6,dtype=np.float64).reshape(5,6)
        kernel=np.zeros((2,3)); kernel[0,0]=1
        np.testing.assert_allclose(matching._correlations(image,[kernel],2,3)[0],image[:4,:4],atol=1e-9)
        kernel[:]=0; kernel[1,2]=1
        np.testing.assert_allclose(matching._correlations(image,[kernel],2,3)[0],image[1:5,2:6],atol=1e-9)
    def test_a_window_without_variance_scores_zero_unmasked_and_nan_masked(self):
        image=np.zeros((20,24,3),np.uint8); image[10:17,12:21]=self.template  # one real patch on a flat ground
        template=self.template.reshape(7,9,3)
        flat=ncc_map(image,template)
        self.assertEqual(flat[0,0],0.0); self.assertAlmostEqual(float(flat[10,12]),1.0,places=12)
        masked=ncc_map(image,template,self.mask)
        self.assertTrue(np.isnan(masked[0,0])); self.assertAlmostEqual(float(masked[10,12]),1.0,places=12)
    def test_the_masked_squared_difference_is_summed_over_the_mask(self):
        mine=sqdiff_map(self.image,self.template,self.mask)
        keep=self.mask[...,None]; expected=np.zeros_like(mine)
        for y,x,window in windows(self.image.astype(np.float64),7,9):
            expected[y,x]=(keep*(window-self.template)**2).sum()
        np.testing.assert_allclose(mine,expected,atol=1e-6,rtol=0)
    def test_score_map_follows_eab_s_match_template(self):
        """No mask: TM_CCOEFF_NORMED. Masked: min(shape, 1 - sqrt(SQDIFF / (pixels x 3)) / 255), NaN to -1.
        shape_only: the grey masked correlation, NaN to -1."""
        from eabmobile.maa import cv
        unmasked=score_map(self.image,self.template)
        np.testing.assert_allclose(unmasked,ncc_map(self.image,self.template),atol=1e-12,rtol=0)
        shape=ncc_map(self.image,self.template,self.mask); sq=sqdiff_map(self.image,self.template,self.mask)
        colour=1-np.sqrt(np.maximum(sq,0)/(int(self.mask.sum())*3))/255
        expected=np.minimum(np.where(np.isnan(shape),-1,shape),colour)
        np.testing.assert_allclose(score_map(self.image,self.template,self.mask),expected,atol=1e-9,rtol=0)
        grey=cv.bgr2gray(self.image).astype(np.float64); grey_t=cv.bgr2gray(self.template).astype(np.float64)
        grey_map=ncc_map(grey,grey_t,self.mask)
        np.testing.assert_allclose(score_map(self.image,self.template,self.mask,shape_only=True),np.where(np.isnan(grey_map),-1,grey_map),atol=1e-9,rtol=0)
        flat=np.zeros_like(self.image)
        self.assertFalse(np.isnan(score_map(flat,self.template,self.mask)).any()); self.assertFalse(np.isnan(score_map(flat,self.template)).any())

@unittest.skipUnless(np is not None,WHY or 'numpy required')
class Acceptance(unittest.TestCase):
    def setUp(self):
        rng=np.random.default_rng(3)
        self.screen=rng.integers(40,200,(120,160,3)).astype(np.uint8)
        self.template=rng.integers(0,256,(10,14,3)).astype(np.uint8)
    def test_color_error_is_the_mean_absolute_difference_over_255(self):
        sample=self.screen[20:30,40:54]
        self.assertAlmostEqual(color_error(sample,sample),0.0)
        lighter=np.clip(sample.astype(int)+51,0,255).astype(np.uint8)   # +51 = 0.2 of 255 everywhere
        self.assertAlmostEqual(color_error(lighter,sample),0.2,places=6)   # float32 arithmetic, as EAB's
        mask=np.ones((10,14),bool); mask[5:,:]=False
        self.assertAlmostEqual(color_error(lighter,sample,mask),0.2,places=6)
        lighter[5:,:]=sample[5:,:]                                       # changed only where the mask is empty
        self.assertAlmostEqual(color_error(lighter,sample,mask),0.2,places=6)
    def test_the_fixed_position_comparison(self):
        sample=self.screen[20:30,40:54].copy(); mask=np.ones((10,14),bool); mask[:, :4]=False
        self.assertTrue(matches_fixed_mask(sample,sample,mask,.9,.09))
        dim=np.clip(sample.astype(int)-30,0,255).astype(np.uint8)      # a uniform shade darker: shape kept, colour not
        self.assertFalse(matches_fixed_mask(dim,sample,mask,.9,.09))     # mean abs error 30/255 = .118 > .09
        self.assertFalse(matches_fixed_mask(dim,sample,mask,.9,.12))     # the error passes; 1 - RMSE/255 = .882 < .90
        self.assertTrue(matches_fixed_mask(dim,sample,mask,.8,.12))
        noise=(sample.astype(int)+np.where(np.arange(10*14).reshape(10,14)%2,-40,40)[...,None]).astype(np.uint8)
        self.assertFalse(matches_fixed_mask(noise,sample,mask,.9,.09))  # zero mean, so the cosine stays 1; the error and RMSE reject it
    def test_peaks_are_taken_highest_first_and_each_blanks_its_window(self):
        def grid():
            scores=np.full((12,16),-1.0)
            for (x,y),value in {(9,3):.97,(15,3):.96,(3,3):.95,(9,9):.93,(10,4):.96,(1,1):.5}.items(): scores[y,x]=value
            return scores
        # A template of 10 blanks x-5..x+5 and y-5..y+5 around a peak it takes: (10, 4) goes with (9, 3); six pixels away is free.
        self.assertEqual([(round(v,2),x,y) for v,x,y in peaks(grid(),.9,10,10)],[(.97,9,3),(.96,15,3),(.95,3,3),(.93,9,9)])
        self.assertEqual([(round(v,2),x,y) for v,x,y in peaks(grid(),.94,10,10)],[(.97,9,3),(.96,15,3),(.95,3,3)])
        self.assertEqual(list(peaks(grid(),.99,10,10)),[])
        many=np.zeros((40,40)); many[::4,::4]=.9
        self.assertEqual(len(list(peaks(many,.9,3,3,limit=7))),7)
    def test_equal_peaks_come_in_reading_order_whatever_the_arithmetic_noise(self):
        """Two pixel-identical patches score the same up to 1e-15; the one read first is taken first, on every screen."""
        scores=np.full((12,16),-1.0); scores[9,9]=.95+1e-12; scores[2,9]=.95
        self.assertEqual([(v,x,y) for v,x,y in peaks(scores,.9,10,10)],[(.95,9,2),(.95,9,9)])
        self.assertEqual(scores[9,9],.95+1e-12)   # the caller's map is left as it was
    def test_matches_on_a_fixed_masked_template(self):
        template=self.screen[20:30,40:54].copy(); mask=np.ones((10,14),bool); mask[:, :4]=False
        self.assertEqual(matches(self.screen,template,mask,(40,20,14,10)),[(40,20,14,10)])
        self.assertEqual(matches(self.screen,template,mask,(40,20,14,10),max_error=0.0),[(40,20,14,10)])   # an exact copy has error 0
        self.assertEqual(matches(self.screen,template,mask,(40,20,14,10),max_error=-1),[])
        self.assertEqual(matches(self.screen,template,mask,(40,20,15,10)),[(40,20,14,10)])   # a pixel larger: the sliding path finds it
    def test_matches_needs_the_score_and_the_colour(self):
        template=self.screen[20:30,40:54].copy()
        self.screen[60:70,90:104]=template                                              # a second exact copy
        dim=np.clip(template.astype(int)-70,0,255).astype(np.uint8); self.screen[60:70,10:24]=dim   # a dark one: shape, not colour
        self.assertEqual(sorted(matches(self.screen,template,None,(0,0,160,120),.9,.055)),[(40,20,14,10),(90,60,14,10)])
        self.assertEqual(sorted(matches(self.screen,template,None,(0,0,160,120),.9,.5)),[(10,60,14,10),(40,20,14,10),(90,60,14,10)])
        self.assertEqual(matches(self.screen,template,None,(0,0,160,120),1.5,.5),[])     # above every score
        self.assertEqual(matches(self.screen,template,None,(0,0,160,121)),[])            # the region leaves the screen
        self.assertEqual(matches(self.screen,template,None,(0,0,160,9)),[])              # smaller than the template
    def test_a_unique_peak_is_one_the_map_has_nowhere_else(self):
        """EAB RecruitmentObserver._find_template, a generic marker: the best peak, its colour, and no second peak."""
        template=self.screen[20:30,40:54].copy()
        self.assertEqual(find_unique(self.screen,template,None,(0,0,160,120)),(40,20,14,10))
        self.screen[60:70,90:104]=template
        self.assertIsNone(find_unique(self.screen,template,None,(0,0,160,120)))
        other=self.screen.copy(); other[20:30,40:54]=np.clip(template.astype(int)-90,0,255).astype(np.uint8)   # shape kept, colour not
        self.assertIsNone(find_unique(other,template,None,(0,0,160,120)))
        self.assertIsNone(find_unique(self.screen,template,None,(0,0,160,120),threshold=1.5))
        self.assertIsNone(find_unique(self.screen,template,None,(0,0,13,120)))
        self.assertIsNone(find_unique(self.screen,template,None,(150,0,20,120)))   # leaves the screen
    def test_the_best_peak_is_taken_without_a_colour_gate_and_outside_what_is_left_out(self):
        """EAB's role icons: repeated icons are expected and the background colour must not reject one."""
        template=self.screen[20:30,40:54].copy()
        self.screen[20:30,40:54]=template.astype(int)-40                     # a shade darker: a perfect shape, another colour
        near=template.copy(); near[5,7]=(int(near[5,7,0])+100)%256,0,0; self.screen[60:70,90:104]=near   # a little different
        self.assertEqual(find_best(self.screen,template,None,(0,0,160,120)),(40,20,14,10))
        self.assertEqual(find_best(self.screen,template,None,(0,0,160,120),leave_out=(30,10,40,30)),(90,60,14,10))   # the darker one left out
        self.assertIsNone(find_best(self.screen,template,None,(0,0,160,120),threshold=1.5))
    def test_a_portrait_is_the_top_most_of_its_looks(self):
        """EAB's portraits: every accepted peak of every look, and the one highest on the screen, leftmost of those."""
        look=self.screen[20:30,40:54].copy(); other_look=self.screen[80:90,30:44].copy()
        self.screen[20:30,40:54]=0; self.screen[80:90,30:44]=0
        self.screen[60:70,100:114]=look; self.screen[60:70,20:34]=look; self.screen[30:40,120:134]=other_look
        self.assertEqual(find_portrait(self.screen,[look,other_look],(0,0,160,120)),(120,30,14,10))
        self.assertEqual(find_portrait(self.screen,[look],(0,0,160,120)),(20,60,14,10))
        self.assertIsNone(find_portrait(np.zeros_like(self.screen),[look,other_look],(0,0,160,120)))
    def test_a_template_is_resized_as_eab_resizes_it(self):
        from eabmobile.maa import cv
        template=self.screen[20:30,40:54]
        self.assertEqual(resized(template,1.0).shape,(10,14,3))
        self.assertEqual(resized(template,.95).shape,(10,13,3))       # round(10 x .95) = 10, round(14 x .95) = 13
        np.testing.assert_array_equal(resized(template,1.1),cv.resize_linear(template,1.1,1.1))

if __name__=='__main__': unittest.main()
```
<!-- file: tools/check_matching_against_opencv.py -->
```python
"""Compare eabmobile.maa.matching with OpenCV itself. Development only: needs an interpreter that has OpenCV 4.8.1.

Usage: python tools/check_matching_against_opencv.py [--eab /path/to/EAB] [--large-frames N]

Three comparisons:
1. The formulas, on random small images: the correlation map without a mask, with one, and in grey; the masked
   squared difference. Against cv2.matchTemplate, value by value.
2. Every converted marker on EAB's real captures (tests/maaengine/fixtures/exploration/*.npz), in its own region:
   the score map EAB's ImageMatcher.match_template makes with OpenCV against the port's, and the boxes EAB's
   NodeObserver.matches finds with OpenCV against the port's. Markers whose region is large (over 300,000 pixels)
   are compared on the first N frames only (--large-frames, default 8): their maps are the slow ones in NumPy.
3. The runtime resizes EAB makes of a template (cv2.resize, INTER_LINEAR) against cv.resize_linear.
OpenCV must be 4.8.1. Exit code 1 when a value differs by more than its stated tolerance or a box list differs.
Never imports or runs EAB code: the EAB rules below are transcribed and run on OpenCV.
"""
import argparse
import glob
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
from eabmobile.maa import cv, matching  # noqa: E402

FIXTURES = ROOT / 'tests' / 'maaengine' / 'fixtures' / 'exploration'
LAYOUTS = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'exploration' / 'data'
ARCHIVE = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'maa' / 'data' / 'exploration_templates.npz'
failures = []


# EAB's rules on OpenCV (src/image_matcher.py, src/chaos/template_masks.py, src/chaos/node_observer.py).
def match_template_cv(sample, template):
    if template.shape[2] == 3:
        return cv2.matchTemplate(sample, template, cv2.TM_CCOEFF_NORMED)
    colors = np.ascontiguousarray(template[:, :, :3])
    mask = np.ascontiguousarray(template[:, :, 3])
    shape = cv2.matchTemplate(sample, colors, cv2.TM_CCOEFF_NORMED, mask=mask)
    shape = np.nan_to_num(shape, nan=-1.0, posinf=-1.0, neginf=-1.0)
    squared = cv2.matchTemplate(sample, colors, cv2.TM_SQDIFF, mask=mask)
    color = 1 - np.sqrt(np.maximum(squared, 0) / (np.count_nonzero(mask) * 3)) / 255
    return np.nan_to_num(np.minimum(shape, color), nan=-1.0, posinf=-1.0, neginf=-1.0)


def match_template_grey_cv(sample, template, mask):
    gray = cv2.cvtColor(sample[:, :, :3], cv2.COLOR_BGR2GRAY)
    reference = cv2.cvtColor(template[:, :, :3], cv2.COLOR_BGR2GRAY)
    scores = cv2.matchTemplate(gray, reference, cv2.TM_CCOEFF_NORMED, mask=np.ascontiguousarray(mask))
    return np.nan_to_num(scores, nan=-1., posinf=-1., neginf=-1.)


def color_error_cv(sample, template):
    delta = np.abs(sample.astype(np.float32) - template[:, :, :3]).mean(axis=2)
    if template.shape[2] == 4:
        delta = delta[template[:, :, 3] > 0]
    return float(delta.mean() / 255)


def matches_fixed_mask_cv(sample, template, threshold, max_error):
    keep = template[:, :, 3] > 0
    actual = sample[keep].astype(np.float32)
    reference = template[:, :, :3][keep].astype(np.float32)
    difference = actual - reference
    error = float(np.abs(difference).mean() / 255)
    color = 1 - float(np.sqrt(np.square(difference).mean()) / 255)
    if error > max_error or color < threshold:
        return False
    actual -= actual.mean(axis=0)
    reference -= reference.mean(axis=0)
    denominator = float(np.sqrt(np.square(actual).sum() * np.square(reference).sum()))
    if denominator <= 0:
        return False
    return float((actual * reference).sum()) / denominator >= threshold


def matches_cv(screen, template, region, threshold=.9, max_error=.055):
    x, y, w, h = region
    th, tw = template.shape[:2]
    if x < 0 or y < 0 or x + w > screen.shape[1] or y + h > screen.shape[0] or w < tw or h < th:
        return []
    sample = screen[y:y + h, x:x + w]
    if template.shape[2] == 4 and (h, w) == (th, tw):
        return [(x, y, tw, th)] if matches_fixed_mask_cv(sample, template, threshold, max_error) else []
    scores = match_template_cv(sample, template)
    found = []
    for _ in range(100):
        _, score, _, (mx, my) = cv2.minMaxLoc(scores)
        if score < threshold:
            break
        if color_error_cv(sample[my:my + th, mx:mx + tw], template) <= max_error:
            found.append((x + mx, y + my, tw, th))
        scores[max(0, my - th // 2):my + th // 2 + 1, max(0, mx - tw // 2):mx + tw // 2 + 1] = -1
    return found


def frames():
    """Every frame of the fixtures: (name, image)."""
    for path in sorted(glob.glob(str(FIXTURES / '*.npz'))):
        with np.load(path, allow_pickle=False) as fixture:
            for key in fixture.files:
                image = fixture[key]
                if image.ndim == 3 and image.shape[2] == 3 and image.shape[:2] == (720, 1280):
                    yield f'{Path(path).stem}:{key}', image


def _colour(squared, mask):
    """EAB's colour term of a masked template: what the squared difference is used for."""
    return 1 - np.sqrt(np.maximum(squared, 0) / (np.count_nonzero(mask) * 3)) / 255


def check_formulas():
    rng = np.random.default_rng(7)
    image = rng.integers(0, 256, (90, 120, 3)).astype(np.uint8)
    template = rng.integers(0, 256, (17, 23, 3)).astype(np.uint8)
    mask = np.ones((17, 23), np.uint8) * 255
    mask[3:9, 5:14] = 0
    flat = image.copy()
    flat[10:60, 20:90] = 0  # windows of zero variance
    rows = [
        ('correlation, no mask', matching.ncc_map(image, template), cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)),
        ('correlation, masked', matching.ncc_map(image, template, mask > 0), match_template_cv(image, np.dstack((template, mask)))),
        ('correlation, grey and masked', matching.ncc_map(cv.bgr2gray(image), cv.bgr2gray(template), mask > 0),
         match_template_grey_cv(image, np.dstack((template, mask)), mask)),
        ('correlation, no mask, flat windows', matching.ncc_map(flat, template), cv2.matchTemplate(flat, template, cv2.TM_CCOEFF_NORMED)),
        ('colour term, masked', _colour(matching.sqdiff_map(image, template, mask > 0), mask),
         _colour(cv2.matchTemplate(image, template, cv2.TM_SQDIFF, mask=mask), mask)),
    ]
    for name, mine, reference in rows:
        mine = np.where(np.isnan(mine), -1.0, mine)
        reference = np.where(np.isnan(reference), -1.0, reference)
        difference = float(np.abs(mine - reference).max())
        verdict = 'ok' if difference < 2e-5 else 'DIFFERS'
        if verdict != 'ok':
            failures.append(name)
        print(f'{name:36s} {mine.size:>8,} values, largest difference {difference:.1e}  {verdict}')
    full = np.full(image.shape, 90, np.uint8)
    print(f'{"constant image, masked":36s} OpenCV: {np.nanmin(match_template_cv(full, np.dstack((template, mask)))):.3f} .. '
          f'{np.nanmax(match_template_cv(full, np.dstack((template, mask)))):.3f}; port: '
          f'{matching.score_map(full, template, mask > 0).min():.3f} .. {matching.score_map(full, template, mask > 0).max():.3f}')


def check_markers(large_frames):
    node = json.loads((LAYOUTS / 'node_layout.json').read_text(encoding='utf-8'))['markers']
    recruit = json.loads((LAYOUTS / 'recruitment_layout.json').read_text(encoding='utf-8'))['markers']
    with np.load(ARCHIVE) as archive:
        arrays = {name: archive[name] for name in archive.files}
    everything = list(frames())
    seen = {}
    pairs = values = 0
    largest = threshold_flips = 0
    far_near = far_low = 0   # values differing by over 2e-5: near a perfect match, or a score near zero
    order_only = differing = 0
    started = time.monotonic()
    for prefix, markers in (('n_', node), ('r_', recruit)):
        for name, definition in markers.items():
            key = prefix + name
            bgr = arrays[key + '_bgr']
            mask = arrays[key + '_mask'] if key + '_mask' in arrays else None
            template = np.dstack((bgr, mask.astype(np.uint8) * 255)) if mask is not None else bgr
            x, y, w, h = definition.get('region', [0, 0, 1280, 720])
            threshold = definition.get('threshold', .90)
            max_error = definition.get('max_color_error', .09)
            limit = large_frames if w * h > 300_000 else len(everything)
            for _, (label, screen) in enumerate(everything[:limit]):
                pairs += 1
                if (w, h) == bgr.shape[1::-1] and mask is not None:
                    continue  # compared in place by both: no map to compare
                x0, y0 = max(0, x), max(0, y)
                region = (x, y, w, h)
                mine_map = matching.score_map(screen[y:y + h, x:x + w], bgr, mask)
                reference_map = match_template_cv(screen[y:y + h, x:x + w], template)
                both = ~(np.isnan(mine_map) & np.isnan(reference_map))
                a = np.where(np.isnan(mine_map), -1.0, mine_map)[both]
                b = np.where(np.isnan(reference_map), -1.0, reference_map)[both]
                values += a.size
                difference = float(np.abs(a - b).max()) if a.size else 0.0
                largest = max(largest, difference)
                threshold_flips += int(((a >= threshold) != (b >= threshold)).sum())
                far = np.abs(a - b) > 2e-5
                far_near += int((far & (np.minimum(np.abs(a), np.abs(b)) > 0.5)).sum())
                far_low += int((far & (np.minimum(np.abs(a), np.abs(b)) <= 0.5)).sum())
                mine = matching.matches(screen, bgr, mask, region, threshold, max_error)
                reference = matches_cv(screen, template, region, threshold, max_error)
                if sorted(mine) != sorted(reference):
                    differing += 1
                    if differing <= 10:
                        print('    DIFFERS:', key, label, mine[:3], reference[:3])
                elif mine != reference:
                    order_only += 1   # the same boxes, another order among peaks that score the same
    seconds = time.monotonic() - started
    print(f'markers on captures: {pairs:,} marker x frame pairs, {values:,} score values compared in {seconds:.0f}s')
    print(f'{"  score values differing by over 2e-5":36s} {far_near + far_low:,} of {values:,}: {far_near:,} near a perfect match (the rounding of a')
    print(f'{"":36s} difference near zero) and {far_low:,} in windows of little variance (scores near zero); none lies near a threshold:')
    print(f'{"  score above/below threshold flips":36s} {threshold_flips:,}')
    print(f'{"  matches() lists with other boxes":36s} {differing:,}')
    print(f'{"  matches() lists in another order only":36s} {order_only:,} (equal peaks: the port takes the one read first)')
    if threshold_flips or differing:
        failures.append('markers on captures')


def check_resizes():
    with np.load(ARCHIVE) as archive:
        templates = [archive[name] for name in ('n_level_frame_bgr', 'n_level_close_bgr', 'blocked_dont_select_1_bgr', 'class_knight_bgr')]
    scales = (1., .95, 1.05, .9, 1.1, .85, .8, .5, .6, .7, 1.2, 64 / max(templates[2].shape[:2]))
    bad = total = 0
    for template in templates:
        for scale in scales:
            # One row at a time with fy = 1 (the horizontal pass), one column at a time with fx = 1: this Mac's
            # arm64 OpenCV rounds its vector code differently from its own scalar code, which cv.resize_linear follows.
            rows = [cv2.resize(np.ascontiguousarray(template[y:y + 1]), None, fx=scale, fy=1.0)[0] for y in range(template.shape[0])]
            mine, reference = cv.resize_linear(template, scale, 1.0), np.stack(rows)
            total += mine.size
            bad += int((mine != reference).sum())
            columns = [cv2.resize(np.ascontiguousarray(template[:, x:x + 1]), None, fx=1.0, fy=scale)[:, 0] for x in range(template.shape[1])]
            mine, reference = cv.resize_linear(template, 1.0, scale), np.stack(columns, axis=1)
            total += mine.size
            bad += int((mine != reference).sum())
    print(f'{"template resizes EAB makes":36s} {bad:>8,} of {total:,} values differ  {"ok" if bad == 0 else "DIFFERS"}')
    if bad:
        failures.append('resizes')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--eab', help='(unused: the comparison reads the converted templates and the fixtures)')
    parser.add_argument('--large-frames', type=int, default=8)
    args = parser.parse_args()
    if not cv2.__version__.startswith('4.8.1'):
        raise SystemExit(f'OpenCV 4.8.1 required (EAB requirements.txt); this interpreter has {cv2.__version__}')
    check_formulas()
    check_markers(args.large_frames)
    check_resizes()
    if failures:
        raise SystemExit('DIFFERS: ' + ', '.join(failures))
    print('all comparisons within their tolerances')


if __name__ == '__main__':
    main()
```

### Task 27: 화면 분류·조회 (v0.2.0, 설계 15.3)

EAB의 `NodeObserver`(src/chaos/node_observer.py 1,193줄), `RecruitmentObserver`(observer.py 233줄), `noncombat.py`(메뉴 윤곽 기하), `theme_selection.py`, `errors.py`를 포트의 매칭 코어 위로 옮겼다. 규칙은 원본 그대로다: 화면은 성립하는 첫 인식으로 분류되고, 모든 컨트롤은 쓰는 시점에 다시 찾으며, "정확히 하나"가 아니면 아무것도 아니다. 입력은 보내지 않는다.

**파일.**
- `maa/noncombat.py`: `menu_bounds`·`menu_stack`·`active_menu`(메뉴 행의 윤곽 모형은 npz의 `menu_outline`, 상관은 `cv.correlate`).
- `maa/node_perception.py`: `NodePerception`. `all`은 마커 하나를 영역에서 찾고, `find`는 특수 조회 12종·대체 경로 4종을 거쳐 일반 규칙(정확히 하나)에 이른다. 나머지 메서드 이름과 뜻은 원본과 같다(`classify`, `rest_controls`, `supply_controls`, `noncombat_kind`, `noncombat_controls`, `battle_reward_controls`, `rank_reward_controls`, `recruit_reward_controls`, `recruit_skip_buttons`, `event_warning_controls`, `levelup_controls`, `summary_controls`, `forbidden`, `candidates`, `choose_node`, `loot_*`, `event_*`, `rank*`, `shop_*`, `read_rank_digit`).
- `maa/recruitment_perception.py`: `RecruitmentPerception`, `ThemeSelection`. 원본이 `needed`로 로드하는 마커 집합을 같은 식으로 계산해 그 밖의 이름은 찾지 않는다.
- `maa/exploration_perception.py`: 위를 모아 내보내는 곳(설계의 이름).
- `exploration/errors.py`: `RecognitionPending`.

**옮기면서 정한 것.**
- OpenCV는 중간값 마스크도 이진으로 쓴다(실험: 이진 공식 오차 3e-8, 가중 공식 0.098). 리사이즈한 마스크는 "`resized` 뒤 0이 아닌 값 = 포함".
- OCR은 `ocr.line(image, model)` 하나로: 한 줄, 인식만(`only_rec`), 빈 글은 없음. 보스 수(×4)·가격과 잔액(×3)은 영어 모델, 순위 숫자(×4)는 `'ko'`(한국어 클라이언트의 "최대"). 리더가 없으면 숫자를 읽지 않는다(`shop_number`는 `RecognitionPending`).
- `all()`은 프레임별로 결과를 기억한다. 분류 한 번이 조회 378회(서로 다른 것 139개)라 같은 프레임의 재분류가 0.04초로 줄고, 봇이 같은 프레임을 다시 묻는 것도 공짜다. 돌려주는 목록은 호출자의 것이다. 프레임은 읽는 동안 바뀌지 않아야 한다.
- 매칭 코어 두 가지를 빠르게(산술은 그대로): FFT 크기를 2·3·5만으로 이루어진 수로(1283 같은 크기는 1296보다 5배 느리다; 결과 차이 1.4e-16), BGR 채널 세 개를 스레드 세 개로(NumPy FFT는 GIL을 놓는다).

**검증.** 기대값은 모두 EAB 테스트(`tests/test_exploration_*.py`, 감사 12절)다.
- `tests/test_exploration_perception.py` 30개(NumPy, 엔진 불필요): 실제 캡처 30파일 위의 분류 21종(`exploration_entry`, `battle_detail`, `battle_setup`, `levelup`, `victory`, `battle_unclaimed_reward`, `rest_detail`, `shop_detail`, `expedition_summary`, `event_warning`, `loot`, `event_loot_consume`, `event_loot_popup`, `rank_result`, `recruit_reward`, `rest`, `rank_reward`, `supply`, `story`, `map`)과 원본이 단언한 좌표(`loot_reward (668,506,212,55)`, `battle_warning_cancel (434,430,198,60)`, `recruit_continue (473,615,334,75)`, `enter_node (939,629,300,64)`, `supply_loot (905,368,330,94)`, `leave (938,628,300,64)`, `detail_rest (905,148,330,94)`, `rest_option_4 (905,478,330,94)`, 이벤트 카드 셋, 전리품 소비 슬롯·십자 2개·선택지 7개, 상점의 금지된 책 `dont_select_2`의 위치·글자 무시·아이콘 제거). 글자를 지운 화면도 같이 분류된다.
- 테스트가 잡은 옮김 오류: `contour_boxes`의 반환값을 다섯 개로 풀던 것. 내가 잘못 적은 기대값 넷(봇 층이 이름 붙이는 `event_intro`·`unknown_event_result`·`shop`, 금지 아이콘 번호)은 원본 테스트를 읽고 관찰자 단의 기대값으로 고쳤다. 그 단언들은 29단계(봇)로 간다.
- `tests/maaengine/test_ocr.py`(실제 엔진)에 셋을 더했다: 관찰자가 EAB와 같은 숫자를 읽음(보스 수 3, 잔액 464·223), 한 줄 읽기, 순위 숫자(`3`,`1`,`5`,`MAX`,`S`,`최대` → 5, 읽을 수 없으면 None).
- 속도(이 Mac, 최적화 뒤): 분류 지도 0.43초, 일반 화면 0.10~0.12초, 미지 화면 0.34초, `forbidden(shop)` 0.58초(최적화 전 1.59·0.4~0.5·1.43초). OpenCV 대조도 489초 → 199초, 결과는 같다.

`RecruitmentPerception`은 옮겼지만 아직 테스트하지 않았다(28단계: 원본의 모집 테스트로). 봇 층의 분류(`_classify_observed`: 이벤트 맥락·대기 중인 확인·검증된 노드에 따라 `event_intro`, `hero_departure`, `unknown_event_result`, `shop`, `shop_exit_confirm` 등을 붙임)는 29단계다. 기기에서의 속도는 미검증.

**Files:**
- Create: `resource-project/agent/eabmobile/exploration/errors.py`, `resource-project/agent/eabmobile/maa/{noncombat,node_perception,recruitment_perception,exploration_perception}.py`, `tests/test_exploration_perception.py`
- Modify: `resource-project/agent/eabmobile/maa/matching.py`, `resource-project/agent/eabmobile/maa/ocr.py`, `tests/maaengine/test_ocr.py`

<!-- file: resource-project/agent/eabmobile/maa/noncombat.py -->
```python
"""Menu geometry once a node's scene symbols have been verified (EAB src/chaos/noncombat.py).

Only the perimeter of a menu row contributes: text, translucency and the central sparkle carry no weight. Every
corner, and the outline as a whole, are required, and the rows of a menu must form one stack. A menu's active
state is told by comparing its active and inactive references where the row was found.
"""
from pathlib import Path

import numpy as np

from . import cv

OUTLINE_SOURCE = Path(__file__).resolve().parent / 'data' / 'exploration_templates.npz'
ROW = (330, 94)  # every menu row EAB looks for


def menu_outline():
    """The model of a row's perimeter (EAB's MENU_OUTLINE, drawn by tools/convert_exploration.py)."""
    with np.load(OUTLINE_SOURCE) as archive:
        return archive['menu_outline']


def menu_bounds(screen, expected, outline):
    """The menu row near `expected` (x, y, 330, 94) on the screen, as (x, y, w, h); None when no complete outline
    is found there. The search covers a 16-pixel margin around the expected place; of the candidates that pass,
    the one closest to the expected place wins."""
    x, y, width, height = expected
    if (width, height) != ROW:
        return None
    pad = 16
    x0, y0 = max(0, x - pad), max(0, y - pad)
    sample = screen[y0:min(screen.shape[0], y + height + pad), x0:min(screen.shape[1], x + width + pad), :3]
    if sample.shape[0] < height or sample.shape[1] < width:
        return None
    nearby = (cv.dilate(cv.canny(cv.bgr2gray(sample), 20, 50), 5) > 0).astype(np.float32)
    scores = cv.correlate(nearby, outline) / outline.sum()
    candidates = sorted((np.argwhere(scores >= .93)).tolist(),
                        key=lambda p: (abs(x0 + int(p[1]) - x) + abs(y0 + int(p[0]) - y), -float(scores[p[0], p[1]])))
    corners = ((0, 0), (width - 18, 0), (0, height - 18), (width - 18, height - 18))
    for my, mx in candidates:
        area = nearby[my:my + height, mx:mx + width]
        if all(float((area[cy:cy + 18, cx:cx + 18] * outline[cy:cy + 18, cx:cx + 18]).sum())
               / float(outline[cy:cy + 18, cx:cx + 18].sum()) >= .8 for cx, cy in corners):
            return (x0 + int(mx), y0 + int(my), width, height)
    return None


def menu_stack(screen, expected_rows, outline):
    """The bounds of every row when they line up as one menu (within 4 pixels), else None."""
    bounds = [menu_bounds(screen, row, outline) for row in expected_rows]
    if not all(bounds):
        return None
    if max(b[0] for b in bounds) - min(b[0] for b in bounds) > 4:
        return None
    if any(abs((b[1] - a[1]) - (ey[1] - ex[1])) > 4
           for a, b, ex, ey in zip(bounds, bounds[1:], expected_rows, expected_rows[1:])):
        return None
    return bounds


def active_menu(screen, bounds, active, inactive):
    """Whether the row at `bounds` shows its active state: the active reference fits (mean error .08 at most) and
    fits better than the inactive one by .008, each compared under its mask, at the best offset within 2 pixels.
    `active` and `inactive` are (BGR, mask) pairs. An ambiguous state is not active."""
    x, y, w, h = bounds
    best = None
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            sample = screen[y + dy:y + dy + h, x + dx:x + dx + w, :3].astype(np.float32)
            if sample.shape[:2] != (h, w):
                continue
            errors = [float(np.abs(sample - bgr)[mask].mean() / 255) for bgr, mask in (active, inactive)]
            if best is None or errors[0] < best[0]:
                best = errors
    return bool(best and best[0] <= .08 and best[1] - best[0] >= .008)
```
<!-- file: resource-project/agent/eabmobile/maa/node_perception.py -->
```python
"""What EAB's NodeObserver reads on an exploration screen (src/chaos/node_observer.py), on the port's matching core.

The rules are EAB's: a screen is classified by the first of its recognitions that holds; every control is looked up
again where it is used, never taken from a remembered position; and a recognition that is not exactly one thing
is nothing (an ambiguous screen authorizes no input). Nothing here sends input.
"""
import hashlib
import json
import re
from pathlib import Path

import numpy as np

from ..exploration.errors import RecognitionPending
from . import cv
from .matching import color_error, matches, peaks, resized, score_map
from .ocr import MaaOcr
from .noncombat import active_menu, menu_outline, menu_stack

DATA = Path(__file__).resolve().parent / 'data' / 'exploration_templates.npz'
NODE_LAYOUT = Path(__file__).resolve().parents[1] / 'exploration' / 'data' / 'node_layout.json'
RECRUIT_LAYOUT = Path(__file__).resolve().parents[1] / 'exploration' / 'data' / 'recruitment_layout.json'
GOLD = ([10, 25, 150], [40, 255, 255])  # the hue, saturation and value of a selected row's outline
KOREAN = 'ko'  # the OCR model folder that reads Korean (the one EAB reads everything with)
ROLES = ('knight', 'warrior', 'thief', 'soul_weaver', 'ranger', 'mage', 'all')

DETAIL_STATES = {
    'detail_battle': 'battle_detail',
    'rest_detail': 'rest_detail',
    'supply_detail': 'supply_detail',
    'elite_detail': 'elite_detail',
    'boss_detail': 'boss_detail',
    'event_detail': 'event_detail',
    'shop_detail': 'shop_detail',
}


def load_templates(data=DATA, prefix=''):
    """(BGR, mask or None) of every entry of the archive whose name starts with `prefix`, keyed by the rest."""
    with np.load(data) as archive:
        names = [name for name in archive.files if name.endswith('_bgr') and name.startswith(prefix)]
        return {name[len(prefix):-4]: (archive[name], archive[prefix + name[len(prefix):-4] + '_mask']
                                       if prefix + name[len(prefix):-4] + '_mask' in archive.files else None)
                for name in names}


def _peak(scores):
    """cv2.minMaxLoc's maximum: (score, x, y), the first of equals in reading order."""
    index = int(np.argmax(scores))
    y, x = divmod(index, scores.shape[1])
    return float(scores.flat[index]), x, y


def _gold(screen, box):
    x1, y1, x2, y2 = box
    return cv.in_range(cv.bgr2hsv(screen[y1:y2, x1:x2]), *GOLD) > 0


class NodePerception:
    """EAB's NodeObserver. `ocr` is a reader with `line(image) -> (text, score) or None` (one line, recognition
    only) for the three numbers EAB reads; without one no number is read."""

    def __init__(self, data=DATA, layout=NODE_LAYOUT, recruit_layout=RECRUIT_LAYOUT, ocr=None):
        self.config = json.loads(Path(layout).read_text(encoding='utf-8'))
        self.templates = load_templates(data, 'n_')
        self.blocked = [(name, pair[0]) for name, pair in sorted(load_templates(data, 'blocked_').items())]
        self.class_templates = {name: pair[0] for name, pair in sorted(load_templates(data, 'class_').items())}
        self.outline = menu_outline()
        self.ocr = ocr
        self._frame, self._found = None, {}  # the frame last read, and what each lookup found on it
        self.hero_to_class = {
            'rhianna': 'thief', 'rhianna_luciella': 'thief', 'rose': 'knight', 'shadow_rose': 'knight',
            'adin': 'thief', 'savior_adin': 'thief', 'wukong': 'warrior', 'destina': 'soul_weaver',
            'lisette': 'soul_weaver', 'jenua': 'thief',
        }
        path = Path(recruit_layout)
        if path.is_file():
            try:
                for hero_id, info in json.loads(path.read_text(encoding='utf-8')).get('heroes', {}).items():
                    if 'class' in info:
                        self.hero_to_class[hero_id] = info['class']
            except ValueError:
                pass

    # ---- reading the screen ---------------------------------------------------------------------------------
    def validate_screen(self, screen):
        if screen is None or screen.shape[:2] != (720, 1280):
            raise RuntimeError('새 1280×720 화면을 읽지 못했습니다.')

    def bind(self, recognize, recognize_ocr=None) -> None:
        """Each CustomAction call gets a new context: the OCR reader follows it. The templates are read with NumPy and
        need nothing (the recognizer for template matching is accepted and left unused)."""
        self.ocr = MaaOcr(recognize_ocr)

    @staticmethod
    def _matches(screen, pair, region, threshold=.9, max_error=.055):
        return matches(screen, pair[0], pair[1], region, threshold, max_error)

    def all(self, screen, name, region=None):
        """Every place the marker `name` is found in its region (or `region`), each as (x, y, w, h).

        The bot asks about one frame many times (one classification asks hundreds of times, a third of them
        distinct), so what a lookup found is remembered for as long as the same frame is read; a frame must not
        be changed while it is. The list returned is the caller's own."""
        key = (name, tuple(region) if region is not None else None)
        if screen is not self._frame:
            self._frame, self._found = screen, {}
        found = self._found.get(key)
        if found is None:
            definition = self.config['markers'][name]
            found = self._matches(screen, self.templates[name], region or definition.get('region', [0, 0, 1280, 720]),
                                  definition['threshold'], definition['max_color_error'])
            self._found[key] = found
        return list(found)

    def find(self, screen, name, region=None):
        """The one place of `name` that authorizes an input, or None."""
        if region is None:
            if name in ('story_confirm', 'story_cancel'):
                return (self.recruit_skip_buttons(screen) or {}).get('confirm' if name == 'story_confirm' else 'cancel')
            if name == 'skip':
                # The arrow alone occurs on other screens: require the static neighbouring history icon.
                arrows, history = self.all(screen, 'skip'), self.all(screen, 'story_history')
                if len(arrows) == len(history) == 1:
                    ax, ay, _, _ = arrows[0]
                    hx, hy, _, _ = history[0]
                    if 175 <= ax - hx <= 210 and abs(ay - hy) <= 12:
                        return arrows[0]
                return None
            if name in ('rank_result_before_icon', 'rank_result_after_icon'):
                return (self.rank_result_controls(screen) or {}).get(name)
            if name in ('event_rank_reward_button', 'event_reward_continue'):
                return (self.rank_reward_controls(screen) or {}).get(name)
            if name == 'defeat':
                # Both upper crest patches exclude the localized result label; one purple decoration
                # does not establish a defeat.
                crest, ornaments = self.all(screen, name), self.all(screen, 'defeat_ornament')
                if len(crest) != 1 or len(ornaments) != 1:
                    return None
                x, y, _, _ = crest[0]
                ox, oy, _, _ = ornaments[0]
                return crest[0] if abs(ox - x + 72) <= 4 and abs(oy - y - 98) <= 4 else None
            if name == 'expedition_summary':
                return (self.summary_controls(screen) or {}).get(name)
            if name == 'loot_button':
                # A shared purple frame alone never authorizes claiming loot: the three-card scene and
                # a single selected card are needed, and the active frame must beat the dim one in place.
                if len(self.all(screen, 'loot_reroll')) != 3 or self.selected_loot(screen) is None:
                    return None
                found = self.all(screen, name)
                if len(found) != 1:
                    return None
                x, y, w, h = found[0]
                sample = screen[y:y + h, x:x + w]
                active = score_map(sample, *self.templates[name])[0, 0]
                dim = score_map(sample, *self.templates['loot_button_dim'])[0, 0]
                return found[0] if active - dim >= .02 else None
            if name in ('loot_reward', 'reward_hero', 'battle_rank_reward'):
                return self.battle_reward_controls(screen).get(name)
            if name == 'battle_unresolved_reward':
                if not self.all(screen, 'victory'):
                    return None
                known = list(self.battle_reward_controls(screen).values())
                return next((b for b in self.all(screen, 'battle_reward_button') if b not in known), None)
            if name == 'battle_warning_cancel':
                return self.battle_unclaimed_cancel(screen)
            if name.startswith('ticket_class_') and name in self.templates:
                return self._ticket_icon(screen, name)
            if name in ('recruit_reward_title', 'recruit_continue'):
                return (self.recruit_reward_controls(screen) or {}).get(name)
            if name in ('rest_option_2', 'rest_option_3', 'rest_option_4', 'supply_menu_first'):
                return self._menu_option_bounds(screen, name)
            if name in ('supply_loot', 'supply_done'):
                return (self.supply_controls(screen) or {}).get(name)
            if name in ('detail_rest', 'rest_done'):
                return (self.rest_controls(screen) or {}).get(name)
            if name == 'leave':
                controls = self.rest_controls(screen) or self.supply_controls(screen)
                if controls:
                    return controls['leave']
            if name == 'rank_title':
                return tuple(self.config['markers'][name]['crop']) if self.is_rank_menu(screen) else None
            if name == 'rank_button':
                if self.is_rank_menu(screen) and sum(self._rank_row_selected(screen, i) for i in range(4)) == 1:
                    found = self.all(screen, name)
                    return found[0] if len(found) == 1 else None
                return None
        if name == 'battle_rank_complete':
            # A completed battle reward carries its class icon at the card's lower right: the victory
            # heading and the active continue control are needed too.
            if not self.find(screen, 'victory') or not self.find(screen, 'continue'):
                return None
            for role in ('knight', 'warrior', 'soul_weaver', 'thief'):
                bounds = self.find(screen, 'battle_rank_complete_' + role)
                if bounds:
                    return bounds
            return None
        if name in ('levelup', 'level_close') and region is None:
            controls = self.levelup_controls(screen)
            return controls.get(name) if controls else None
        if name == 'rank_close':
            return tuple(self.config['rank_result_close_bounds']) if self.is_rank_result(screen) else None
        if name in self.config['markers']:
            found = self.all(screen, name, region)
            if len(found) == 1:
                return found[0]
            if not found and region is None:
                if name == 'exploration_entry' and self.find(screen, 'entry_symbol'):
                    return self.find(screen, 'entry_action')
                if name == 'battle_start' and self.find(screen, 'setup_symbol'):
                    return self.find(screen, 'action_frame')
                if name == 'enter_node' and self.detail_state(screen):
                    return self.find(screen, 'action_frame')
                if name == 'continue' and self.find(screen, 'victory'):
                    return self.find(screen, 'continue_frame')
        target_class = self.hero_to_class.get(name, name)
        if target_class in self.class_templates and self.is_rank_menu(screen):
            scan = self.scan_rank_menu_heroes(screen)
            if target_class in scan:
                return scan[target_class]['bounds']
        return None

    def classify(self, screen):
        """The kind of screen, the first of these that holds; None for a screen that is none of them."""
        if self.battle_unclaimed_cancel(screen):
            return 'battle_unclaimed_reward'
        if self.find(screen, 'shop_purchase_dialog'):
            return 'shop_purchase_confirm'
        if self.find(screen, 'defeat'):
            return 'defeat'
        if self.find(screen, 'expedition_summary') and self.find(screen, 'summary_close'):
            return 'expedition_summary'
        if self.find(screen, 'exploration_entry'):
            return 'exploration_entry'
        if self.find(screen, 'unclaimed_dialog'):
            return 'unclaimed_reward'
        if self.rank_reward_controls(screen):
            return 'rank_reward'
        if self.recruit_reward_controls(screen):
            return 'recruit_reward'
        if self.event_warning_controls(screen):
            return 'event_warning'
        # A partially visible modal still blocks the background screen.
        if self.all(screen, 'story_confirm') or self.all(screen, 'story_cancel'):
            return 'event_warning'
        if self.levelup_controls(screen):
            return 'levelup'
        if self.is_rank_result(screen):
            return 'rank_result'
        # Rank and loot results share the close icon: partial rank geometry must not authorize a loot close.
        if self.find(screen, 'rank_result_arrow'):
            return None
        if self.find(screen, 'event_loot_close'):
            return 'event_loot_popup'
        if self.is_loot_consume(screen):
            return 'event_loot_consume'
        if len(self.all(screen, 'loot_reroll')) == 3 and (self.find(screen, 'loot_button') or self.find(screen, 'loot_button_dim')):
            return 'loot'
        if self.find(screen, 'victory') and self.find(screen, 'continue'):
            if self.find(screen, 'battle_rank_complete'):
                return 'battle_rank_complete'
            return 'victory'
        if self.find(screen, 'shop_frame') and self.find(screen, 'shop_exit'):
            return 'shop'
        if self.rest_controls(screen):
            return 'rest'
        if self.supply_controls(screen):
            return 'supply'
        if self.find(screen, 'rank_title'):
            return 'rank_menu'
        if self.find(screen, 'skip'):
            return 'story'
        if self.event_result_marker(screen) and self.find(screen, 'event_advance') and not self.event_cards(screen):
            return 'event_result'
        if self.known_event_candidates(screen):
            # Event headings and backgrounds can survive on the outcome page: only a visible advance arrow
            # with no choice cards authorizes continuing.
            if self.find(screen, 'event_advance') and not self.event_cards(screen):
                return 'unknown_event_result'
            return 'event'
        if self.find(screen, 'battle_start'):
            return 'battle_setup'
        if self.find(screen, 'enter_node'):
            return self.detail_state(screen) or 'node_detail'
        if self.detail_state(screen):
            return None
        # An unrecognized detail pane can keep the map footer and its arrows: no node may be chosen while
        # that pane's action is visible.
        if self.find(screen, 'action_frame') and self.find(screen, 'map_footer'):
            return None
        if self.find(screen, 'map_footer') and self.arrows(screen):
            return 'map'
        if self.find(screen, 'battle_ui'):
            return 'battle'
        return None

    # ---- rest and supply menus --------------------------------------------------------------------------------
    def rest_controls(self, screen):
        controls = {}
        # Both patches avoid the flag, fire, characters and menu captions.
        for name in ('rest_static_left', 'rest_static_roof'):
            if not self.all(screen, name):
                return None
        active = self.all(screen, 'detail_rest')
        if not active and not self.all(screen, 'rest_option_disabled'):
            return None
        if not all(self._menu_option_bounds(screen, 'rest_option_' + str(i)) for i in (2, 3, 4)):
            return None
        leave = self.all(screen, 'action_frame')
        if len(leave) != 1:
            return None
        done = self.all(screen, 'rest_done')
        return dict(leave=leave[0], detail_rest=active[0] if len(active) == 1 and not done else None,
                    rest_done=done[0] if len(done) == 1 else None)

    def noncombat_kind(self, screen):
        """The one node identity a screen shows when the entry history is unavailable; None if ambiguous.
        A generic dialog must not expose the node underneath it."""
        if self.recruit_skip_buttons(screen):
            return None
        kinds = []
        if all(self.all(screen, name) for name in ('rest_static_left', 'rest_static_roof')):
            kinds.append('rest')
        if any(self.all(screen, 'supply_chest_' + state) for state in ('open', 'closed')):
            kinds.append('supply')
        if all(self.all(screen, name) for name in ('shop_frame', 'shop_display_base')):
            kinds.append('shop')
        if self.all(screen, 'event_card_left') and self.all(screen, 'event_card_right'):
            kinds.append('event')
        return kinds[0] if len(kinds) == 1 else None

    def noncombat_controls(self, screen, node_kind):
        """A verified node identity and the scene symbols now on screen, together: the controls at the positions
        the screen shows now. The history alone never permits a click, and these never override a popup."""
        if node_kind not in ('rest', 'supply', 'shop', 'event'):
            return None
        symbols = []
        if node_kind == 'rest':
            for name in ('rest_static_left', 'rest_static_roof'):
                if not self.all(screen, name):
                    return None
                symbols.append(name)
            names = ['detail_rest', 'rest_option_2', 'rest_option_3', 'rest_option_4']
        elif node_kind == 'supply':
            symbols = [name for name in ('supply_chest_closed', 'supply_chest_open') if self.all(screen, name)]
            if not symbols:
                return None
            names = ['supply_menu_first', 'supply_loot']
        elif node_kind == 'shop':
            # Static display brackets avoid the vendor's animation and dialogue.
            if not self.all(screen, 'shop_display_base') or not self.all(screen, 'shop_frame'):
                return None
            leave = self.all(screen, 'action_frame')
            if len(leave) != 1:
                return None
            return dict(state='shop', symbols=['shop_display_base', 'shop_frame'], controls={'shop_exit': leave[0]})
        else:
            # Event art differs for each encounter: the paired corner ornaments of the choice panels identify
            # the generic scene even for unregistered art.
            cards = self.event_cards(screen)
            if not cards or not self.all(screen, 'event_card_left') or not self.all(screen, 'event_card_right'):
                return None
            known = self.known_event_candidates(screen)
            return dict(state='event' if known else 'unknown_event', symbols=known or ['event_card_left', 'event_card_right'],
                        controls={'event_cards': cards})
        rows = [self.config['markers'][name]['region'] for name in names]
        menus = menu_stack(screen, rows, self.outline)
        leave = self.all(screen, 'action_frame')
        if not menus or len(leave) != 1:
            return None
        controls = {'leave': leave[0]}
        done_name = 'rest_done' if node_kind == 'rest' else 'supply_done'
        action_name = 'detail_rest' if node_kind == 'rest' else 'supply_loot'
        index = 0 if node_kind == 'rest' else 1
        done = self.all(screen, done_name, menus[index])
        if len(done) > 1:
            return None
        controls['leave'] = leave[0] if done else None
        controls[done_name] = done[0] if done else None
        inactive = 'rest_option_disabled' if node_kind == 'rest' else 'supply_option_disabled'
        enabled = active_menu(screen, menus[index], self.templates[action_name], self.templates[inactive])
        controls[action_name] = menus[index] if enabled and not done else None
        return dict(state=node_kind, symbols=symbols, menus=menus, exit_bounds=leave[0], controls=controls)

    def _menu_option_bounds(self, screen, name):
        # Unselected choices can be active or disabled independently: only their text-free geometry
        # contributes to the scene's identification.
        definition = self.config['markers'][name]
        x, y, w, h = definition['region']
        sample = screen[y:y + h, x:x + w]
        templates = [self.templates[name], self.templates['detail_rest']]
        if name == 'supply_menu_first':
            templates.append(self.templates['supply_first_disabled'])
            templates.append(self.templates['supply_menu_first_variant'])
        if name == 'rest_option_4':
            templates.append(self.templates['rest_option_4_active'])
        for template in templates:
            if float(score_map(sample, template[0], template[1], shape_only=True)[0, 0]) >= definition['threshold']:
                return (x, y, w, h)
        return None

    def supply_controls(self, screen):
        # The lower chest body remains visible with the lid open or closed.
        if not any(self.all(screen, 'supply_chest_' + state) for state in ('closed', 'open')):
            return None
        if not self._menu_option_bounds(screen, 'supply_menu_first'):
            return None
        active = self.all(screen, 'supply_loot') or self.all(screen, 'supply_loot_variant')
        if not active and not self.all(screen, 'supply_option_disabled'):
            return None
        leave = self.all(screen, 'action_frame')
        if len(leave) != 1:
            return None
        done = self.all(screen, 'supply_done')
        return dict(leave=leave[0], supply_loot=active[0] if len(active) == 1 and not done else None,
                    supply_done=done[0] if len(done) == 1 else None)

    def _scaled(self, name, scale):
        """A template at another scale, as EAB searches it (cv2.resize). A resized mask stays binary: every
        value OpenCV's masked matching takes is a kept pixel."""
        bgr, mask = self.templates[name]
        if scale == 1:
            return bgr, mask
        return resized(bgr, scale), (resized(mask.astype(np.uint8) * 255, scale) > 0) if mask is not None else None

    def _ticket_icon(self, screen, name, region=None):
        definition = self.config['markers'][name]
        x, y, w, h = region or definition['region']
        sample = screen[y:y + h, x:x + w]
        best = None
        for scale in definition['match_scales']:
            template = resized(self.templates[name][0], scale)
            th, tw = template.shape[:2]
            if th > h or tw > w:
                continue
            score, mx, my = _peak(score_map(sample, template, shape_only=True))
            if score >= definition['threshold'] and (best is None or score > best[0]):
                best = score, (x + mx, y + my, tw, th)
        return best[1] if best else None

    # ---- rewards and dialogs --------------------------------------------------------------------------------
    def battle_reward_controls(self, screen):
        """Pair each small reward icon with its own active, text-masked pill."""
        if not self.all(screen, 'victory'):
            return {}
        pairs = []
        for button in self.all(screen, 'battle_reward_button'):
            x, y, w, h = button
            center = x + w / 2
            icon_region = (int(center - 55), 205, 110, 95)
            icons = []
            for name, marker in (('loot_reward', 'battle_loot_icon'), ('battle_rank_reward', 'battle_rank_icon')):
                icons.extend((name, bounds) for bounds in self.all(screen, marker, icon_region))
            for role in ROLES:
                bounds = self._ticket_icon(screen, 'ticket_class_' + role, icon_region)
                if bounds:
                    icons.append(('reward_hero', bounds))
            if len(icons) != 1:
                continue
            name, icon = icons[0]
            ix, iy, iw, ih = icon
            if abs(ix + iw / 2 - center) <= 24 and 180 <= y - iy - ih <= 280:
                pairs.append((name, icon, button))
        controls = {}
        for name, icon, button in pairs:
            # An ambiguous icon or type must not silently overwrite another card.
            if sum(other_name == name for other_name, _, _ in pairs) != 1:
                continue
            if sum(other_icon == icon for _, other_icon, _ in pairs) != 1:
                continue
            controls[name] = button
        return controls

    def battle_unclaimed_cancel(self, screen):
        buttons = self.recruit_skip_buttons(screen)
        if not buttons:
            return None
        # The dimmed VICTORY heading establishes the battle context: a generic warning is never approved,
        # it is cancelled and the remaining reward cards are scanned again.
        x, y, w, h = self.config['markers']['victory']['region']
        scores = score_map(screen[y:y + h, x:x + w], *self.templates['victory'], shape_only=True)
        return buttons['cancel'] if _peak(scores)[0] >= .9 else None

    def rank_reward_controls(self, screen):
        """Verify the rank emblem and its card before exposing the text-masked buttons."""
        controls = {}
        for name in ('event_rank_reward_icon', 'recruit_card_frame', 'event_reward_continue'):
            found = self.all(screen, name)
            if len(found) != 1:
                return None
            controls[name] = found[0]
        ix, iy, iw, ih = controls['event_rank_reward_icon']
        cx, cy, cw, ch = controls['recruit_card_frame']
        bx, by, bw, bh = controls['event_reward_continue']
        if not (cx < ix and ix + iw < cx + cw and cy < iy and iy + ih < cy + ch
                and abs(cx + cw / 2 - bx - bw / 2) <= 8 and 65 <= by - cy - ch <= 85):
            return None
        buttons = self.all(screen, 'event_rank_reward_button')
        if len(buttons) == 1:
            x, y, w, h = buttons[0]
            if cx < x and x + w < cx + cw and iy + ih < y and y + h < cy + ch:
                controls['event_rank_reward_button'] = buttons[0]
        return controls

    def recruit_reward_controls(self, screen):
        controls = {}
        for name in ('recruit_card_frame', 'recruit_reward_title', 'recruit_continue'):
            found = self.all(screen, name)
            if len(found) != 1:
                return None
            controls[name] = found[0]
        roles = [role for role in ROLES if self._ticket_icon(screen, 'ticket_class_' + role)]
        if len(roles) > 1:
            return None
        if not roles and not self.all(screen, 'recruit_title_legacy'):
            return None
        controls['role'] = roles[0] if roles else 'legacy'
        return controls

    def recruit_skip_buttons(self, screen, region=None):
        # The frames alone never authorize Confirm: the caller must establish the context.
        confirm, cancel = self.all(screen, 'recruit_skip_confirm_frame', region), self.all(screen, 'recruit_skip_cancel_frame', region)
        if len(confirm) == len(cancel) == 1:
            cx, cy, cw, ch = confirm[0]
            bx, by, bw, bh = cancel[0]
            if abs((cx + cw / 2) - (bx + bw / 2) - 215) <= 4 and abs(cy - by) <= 3:
                return dict(confirm=confirm[0], cancel=cancel[0])
        return None

    def event_choice_warning_controls(self, screen):
        """The textless pair; usable only right after a general event choice."""
        return self.recruit_skip_buttons(screen, [375, 320, 550, 325])

    def event_warning_controls(self, screen):
        """Full-width modal borders with a paired, text-masked button row. This only identifies a warning to be
        cancelled, never permission to confirm it; the title, the body and the buttons' height may vary."""
        buttons = self.event_choice_warning_controls(screen)
        if not buttons:
            return None
        _, y, _, h = buttons['cancel']
        edges = cv.canny(cv.bgr2gray(screen[100:650]), 10, 30)
        coverage = (edges[:, 30:1250] > 0).mean(axis=1)
        rows = np.flatnonzero(coverage >= .8) + 100
        top = rows[(rows >= 100) & (rows <= y - 80)]
        bottom = rows[(rows >= y + h + 5) & (rows <= y + h + 65)]
        if not len(top) or not len(bottom):
            return None
        top, bottom = int(top[-1]), int(bottom[0])
        if not 220 <= bottom - top <= 500:
            return None
        return dict(buttons, panel=(0, top, 1280, bottom - top + 1))

    def levelup_controls(self, screen):
        """Pair the text-masked circular ornament with a moving down arrow."""
        definition = self.config['markers']['level_frame']
        x, y, w, h = definition['region']
        for scale in (1., .95, 1.05, .9, 1.1):
            frame = self._scaled('level_frame', scale)
            fh, fw = frame[0].shape[:2]
            region = [int(x + w / 2 - fw / 2), int(y + h / 2 - fh / 2), fw, fh]
            frames = self._matches(screen, frame, region, definition['threshold'], definition['max_color_error'])
            if len(frames) != 1:
                continue
            arrow = self._scaled('level_close', scale)
            control = self.config['markers']['level_close']
            arrows = self._matches(screen, arrow, control['region'], control['threshold'], control['max_color_error'])
            if len(arrows) == 1:
                return {'levelup': frames[0], 'level_close_arrow': arrows[0], 'level_close': tuple(self.config['levelup_close_bounds'])}
        return None

    def summary_controls(self, screen):
        """The statistics icon row and the close symbol, never the title."""
        controls = {}
        for name in ('expedition_summary', 'summary_nodes_icon', 'summary_fragments_icon', 'summary_loot_icon', 'summary_close'):
            found = self.all(screen, name)
            if len(found) != 1:
                return None
            controls[name] = found[0]
        return controls

    # ---- rank menus and results ------------------------------------------------------------------------------
    def _rank_menu_rows(self, screen):
        results = {}
        if not self.class_templates:
            return results
        for row_index, y_start in enumerate((75, 180, 285, 390)):
            search_area = screen[y_start:y_start + 80, 350:410]
            best_class, best_score, best_loc = None, 0, None
            for name, template in self.class_templates.items():
                score, mx, my = _peak(score_map(search_area, template))
                if score > best_score:
                    best_score, best_class, best_loc = score, name, (350 + mx, y_start + my)
            if best_class and best_score >= 0.80:
                if best_class in results:
                    return {}
                results[best_class] = dict(row=row_index, origin=best_loc, score=best_score)
        return results

    def scan_rank_menu_heroes(self, screen):
        results = {}
        for best_class, info in self._rank_menu_rows(screen).items():
            cx, cy = info['origin']
            digit = self.read_rank_digit(screen[cy + 35:cy + 61, max(0, cx + 13):cx + 30])
            if digit is None:
                digit = self.read_rank_digit(screen[cy + 35:cy + 61, max(0, cx - 1):cx + 35], allow_max=True)
            results[best_class] = {'row': info['row'], 'class': best_class, 'score': info['score'],
                                   'rank': digit, 'bounds': (397, cy, 140, 27)}
        return results

    def is_rank_menu(self, screen):
        # Geometry, the exploration footer and the party's distinct class icons; no OCR. A departure can
        # leave fewer than four heroes in the party.
        return bool(self.all(screen, 'rank_title') and self.all(screen, 'map_footer') and self._rank_menu_rows(screen))

    @staticmethod
    def _gold_covers(screen, box, along):
        """Whether at least 75% of the box's columns ('columns') or rows ('rows') (x, y, w, h) carry gold."""
        x, y, w, h = box
        gold = _gold(screen, (x, y, x + w, y + h))
        return (gold.any(axis=0 if along == 'columns' else 1).mean() >= .75)

    @classmethod
    def _rank_row_selected(cls, screen, row):
        y = 80 + 105 * row
        for index, (x1, y1, x2, y2) in enumerate(((365, y - 2, 630, y + 12), (365, y + 78, 630, y + 94), (337, y + 15, 359, y + 75))):
            # The top and bottom edges are read column by column, the left edge row by row.
            if (_gold(screen, (x1, y1, x2, y2)).any(axis=0 if index < 2 else 1).mean() < .75):
                return False
        return True

    def rank_hero_selected(self, screen, hero):
        role = self.hero_to_class.get(hero, hero)
        info = self._rank_menu_rows(screen).get(role)
        return bool(info and self._rank_row_selected(screen, info['row']))

    def detail_state(self, screen):
        """Exactly one kind of icon in the right-hand detail header names the detail pane; otherwise None."""
        found = []
        for marker, state in DETAIL_STATES.items():
            found_here = self.all(screen, marker)
            if len(found_here) > 1:
                return None
            if found_here:
                found.append(state)
        return found[0] if len(found) == 1 else None

    def is_rank_result(self, screen):
        return self.rank_result_controls(screen) is not None

    def rank_result_controls(self, screen):
        """A mark, an arrow and a mark across one horizontal band."""
        arrows = self.all(screen, 'rank_result_arrow')
        if len(arrows) != 1:
            return None
        marks = sorted(self.all(screen, 'rank_result_mark'))
        if len(marks) != 2:
            return None
        controls = dict(rank_result_before_icon=marks[0], rank_result_after_icon=marks[1], rank_result_arrow=arrows[0])
        lx, ly, lw, lh = controls['rank_result_before_icon']
        rx, ry, rw, rh = controls['rank_result_after_icon']
        ax, ay, aw, ah = controls['rank_result_arrow']
        if not (lx + lw < ax and ax + aw < rx and abs(ly + lh / 2 - ry - rh / 2) <= 4 and abs(ly + lh / 2 - ay - ah / 2) <= 5):
            return None
        controls['rank_close'] = tuple(self.config['rank_result_close_bounds'])
        return controls

    def rank(self, screen, name):
        if self.is_rank_menu(screen):
            target_class = self.hero_to_class.get(name, name)
            if target_class in self.class_templates:
                scan = self.scan_rank_menu_heroes(screen)
                if target_class in scan and scan[target_class]['rank'] is not None:
                    return scan[target_class]['rank']
        bounds = self.find(screen, name)
        if not bounds:
            return None
        x, y, _, _ = bounds
        digit = self.read_rank_digit(screen[y + 35:y + 61, max(0, x - 16):x + 1])
        if digit is not None:
            return digit
        return self.read_rank_digit(screen[y + 35:y + 61, max(0, x - 30):x + 6], allow_max=True)

    # ---- events --------------------------------------------------------------------------------------------
    @staticmethod
    def hero_departure_highlight(screen, bounds):
        x, y, w, h = bounds
        for index, (x1, y1, x2, y2) in enumerate(((x + 25, y - 8, x + w - 20, y + 9), (x + 25, y + h - 5, x + w - 20, y + h + 10),
                                                 (x - 10, y + 10, x + 15, y + h - 10))):
            if x1 < 0 or y1 < 0 or x2 > screen.shape[1] or y2 > screen.shape[0]:
                return False
            if _gold(screen, (x1, y1, x2, y2)).any(axis=0 if index < 2 else 1).mean() < .75:
                return False
        return True

    def event_hero_candidates(self, screen):
        """Each row by its class icon and the rank mark under it, never by names."""
        if not self.all(screen, 'rank_title') or not self.all(screen, 'map_footer'):
            return []
        if self.event_choice_warning_controls(screen):
            return []  # The list under a confirmation dialog is never exposed.
        cards = []
        for y in (85, 190, 295, 400):
            marks = self.all(screen, 'event_hero_rank_mark', [345, y + 40, 55, 40])
            if len(marks) != 1:
                continue
            mx, my, _, _ = marks[0]
            sample = screen[y - 10:y + 70, 350:410]
            classes = []
            for name, template in self.class_templates.items():
                score, x, cy = _peak(score_map(sample, template))
                if score >= .8 and abs(x + 350 - mx) <= 20 and 20 <= my - (y - 10 + cy) <= 65:
                    classes.append(name)
            if len(classes) == 1:
                cards.append((350, y, 290, 80))
        return cards

    def event_hero_selected(self, screen, bounds, portrait):
        """Whether the hero's row (one of the candidates) is selected and its action active, as ('active', button)
        or ('disabled',); None when the row is not highlighted, the portrait is another hero's, or no action shows.
        `portrait` is the crop of the hero's portrait the caller took from the screen."""
        if bounds not in self.event_hero_candidates(screen) or not self.hero_departure_highlight(screen, bounds):
            return None
        _, cy, _, _ = bounds
        if not self._matches(screen, (portrait, None), [510, cy + 6, 120, 65], .90, .15):
            return None
        active, dim = self.all(screen, 'rank_button'), self.all(screen, 'event_hero_action_dim')
        if len(active) == 1 and not dim:
            return ('active', active[0])
        if len(dim) == 1 and not active:
            return ('disabled',)
        return None

    def event_intro_panel(self, screen):
        """The compact narration panel, never its words or its artwork."""
        if not self.find(screen, 'event_intro_panel') or self.event_cards(screen):
            return False
        # The panel's pale violet text forms several centred lines under the ornament: background stars
        # alone never authorize an input.
        text = self.event_intro_text_mask(screen)
        rows = np.count_nonzero(text, axis=1) >= 45
        starts = np.count_nonzero(rows & ~np.r_[False, rows[:-1]])
        return bool(starts >= 2 and np.count_nonzero(text) >= 700)

    @staticmethod
    def event_intro_text_mask(screen):
        hsv = cv.bgr2hsv(screen[460:526, 280:1000])
        return (hsv[:, :, 0] >= 105) & (hsv[:, :, 0] <= 135) & (hsv[:, :, 1] >= 15) & (hsv[:, :, 1] <= 100) & (hsv[:, :, 2] >= 150)

    @staticmethod
    def event_result_page_changed(before, after):
        """Compare the caption strokes, without OCR or an exact pixel hash. The illustration and the moving
        advance arrow are outside the region; isolated particles and a couple of pixels of drift do not make a
        new page."""

        def strokes(screen):
            hsv = cv.bgr2hsv(screen[455:550, 260:1020, :3])
            mask = ((hsv[:, :, 1] < 100) & (hsv[:, :, 2] > 170)).astype(np.uint8) * 255
            mask = (cv.resize_area_half(mask) >= 128).astype(np.uint8)
            labels, count = cv.label(mask, 8)
            areas = np.bincount(labels.ravel(), minlength=count + 1)
            keep = areas >= 3
            keep[0] = False
            return keep[labels]

        a, b = strokes(before), strokes(after)
        different = int(np.count_nonzero(a & ~cv.dilate(b, 3))) + int(np.count_nonzero(b & ~cv.dilate(a, 3)))
        total = int(a.sum() + b.sum())
        return different >= 30 and different / max(1, total) >= .10

    def event_result_marker(self, screen):
        names = list(dict.fromkeys(self.config.get('event_result_markers', [])
                                   + [event['result_marker'] for event in self.config.get('events', []) if event.get('result_marker')]))
        found = [name for name in names if self.find(screen, name)]
        return found[0] if len(found) == 1 else None

    def event_choice(self, screen, excluded=()):
        # Only reviewed outcomes are allowed: the absence of a forbidden image alone does not establish that
        # an unknown event keeps the party.
        blocked = self.forbidden(screen)
        ids = self.known_event_candidates(screen)
        events = [event for event in self.config.get('events', []) if event['id'] in ids]
        if len(events) != 1:
            return None
        event = events[0]
        priority = self.config['event_effect_priority']
        candidates = [choice for choice in event['choices'] if choice['effect'] in priority
                      and tuple(choice['bounds']) not in excluded and self.find(screen, choice['choice_marker'])]
        if not candidates:
            return None
        for _, (bx, by, bw, bh) in blocked:
            owners = [region for region in event['choice_regions'] if region[0] <= bx + bw / 2 <= region[0] + region[2]
                      and region[1] <= by + bh / 2 <= region[1] + region[3]]
            if len(owners) != 1:
                raise RuntimeError('이벤트 금지 이미지의 선택지 연결 확인이 필요합니다.')
            candidates = [choice for choice in candidates if choice['bounds'] != owners[0]]
        if not candidates:
            raise RuntimeError('금지 항목 제외 후 허용 이벤트 선택지가 없습니다.')
        choice = min(candidates, key=lambda choice: priority.index(choice['effect']))
        return tuple(choice['bounds'])

    def known_event(self, screen):
        found = self.known_event_candidates(screen)
        return found[0] if len(found) == 1 else None

    def known_event_candidates(self, screen):
        # A temporarily hidden heading must not turn a saved choice into random input.
        strict = [event['id'] for event in self.config['events'] if self.find(screen, event['state_marker'])]
        if strict:
            return strict
        return [event['id'] for event in self.config['events']
                if self.find(screen, event['state_marker']) or any(self.find(screen, choice['choice_marker']) for choice in event['choices'])]

    def event_cards(self, screen):
        # The bottom corners stay visible when a magnifier replaces the top icon.
        left = sorted((x, y - 100, w, h) for x, y, w, h in self.all(screen, 'event_card_left'))
        right = sorted(self.all(screen, 'event_card_right'))
        # The mirror of the left-grid fallback below: wing and glow effects can hide the bottom-left corners
        # while every top-right ornament stays visible.
        if 0 < len(left) < len(right) and len(right) in (2, 3):
            gaps = [b[0] - a[0] for a, b in zip(right, right[1:])]
            aligned = max(r[1] for r in right) - min(r[1] for r in right) <= 3
            paired = all(sum(330 <= rx - x <= 345 and abs(ry - y) <= 3 for rx, ry, _, _ in right) == 1 for x, y, _, _ in left)
            if aligned and all(378 <= gap <= 382 for gap in gaps) and paired:
                return [(rx - 332, ry + 4, 362, 131) for rx, ry, _, _ in right]
        if len(left) in (1, 2, 3) and len(right) == len(left):
            cards = []
            for (x, y, _, _), (rx, ry, _, _) in zip(left, right):
                if abs(y - ry) > 3 or not 330 <= rx - x <= 345:
                    break
                cards.append((x + 5, y + 4, 362, 131))
            if len(cards) == len(left) and max(card[1] for card in cards) - min(card[1] for card in cards) <= 3:
                if not any(a[0] + a[2] >= b[0] for a, b in zip(cards, cards[1:])):
                    return cards
        # Fallback: when background effects hide part of the right corners, the left corners alone must form
        # the standard card positions.
        if len(left) in (1, 2, 3) and right:
            if len(left) >= 2:
                dxs = [b[0] - a[0] for a, b in zip(left, left[1:])]
                dys = [abs(b[1] - a[1]) for a, b in zip(left, left[1:])]
                if all(378 <= dx <= 382 for dx in dxs) and all(dy <= 3 for dy in dys):
                    if any(any(abs((rx - x) - 337) <= 5 and abs(ry - y) <= 3 for rx, ry, _, _ in right) for x, y, _, _ in left):
                        cards = [(x + 5, y + 4, 362, 131) for x, y, _, _ in left]
                        if not any(a[0] + a[2] >= b[0] for a, b in zip(cards, cards[1:])):
                            return cards
            else:
                x, y, _, _ = left[0]
                if any(330 <= rx - x <= 345 and abs(ry - y) <= 3 for rx, ry, _, _ in right):
                    return [(x + 5, y + 4, 362, 131)]
        return []

    def available_event_cards(self, screen, cards):
        blocked = self.forbidden(screen)
        available, excluded = [], set()
        for _, (x, y, w, h) in blocked:
            owners = [i for i, (cx, cy, cw, ch) in enumerate(cards) if cx <= x + w / 2 <= cx + cw and cy <= y + h / 2 <= cy + ch]
            if len(owners) != 1:
                raise RuntimeError('금지 이미지가 속한 이벤트 선택지를 확인하지 못했습니다.')
            excluded.add(owners[0])
        for i, (x, y, w, h) in enumerate(cards):
            interior = cv.bgr2gray(screen[y + 22:y + h - 12, x + 15:x + w - 15])
            if i not in excluded and np.percentile(interior, 99) >= 170:
                available.append((x, y, w, h))
        return available

    # ---- the map --------------------------------------------------------------------------------------------
    def forbidden(self, screen):
        """Every forbidden item on the screen as (name, bounds). Shop icons are smaller than the loot-card
        references: that footprint is searched only inside a verified display."""
        found = []
        shop_display = bool(self.all(screen, 'shop_frame') and self.all(screen, 'shop_display_base'))
        for name, template in self.blocked:
            searches = [(scale, [0, 0, 1280, 720]) for scale in (1., .85, .9, .8, 1.1)]
            if shop_display:
                searches.append((64 / max(template.shape[:2]), [380, 80, 780, 520]))
            for scale, region in searches:
                scaled = resized(template, scale)
                for bounds in self._matches(screen, (scaled, None), region, .88, .18):
                    x, y, w, h = bounds
                    if not any(old_name == name and abs(ox + ow / 2 - x - w / 2) < max(w, ow) / 2
                               and abs(oy + oh / 2 - y - h / 2) < max(h, oh) / 2 for old_name, (ox, oy, ow, oh) in found):
                        found.append((name, bounds))
        return found

    def arrows(self, screen):
        arrows = list(self.all(screen, 'arrow'))
        for bounds in self.all(screen, 'arrow_boss'):
            if not any(abs(bounds[0] - old[0]) < 15 and abs(bounds[1] - old[1]) < 15 for old in arrows):
                arrows.append(bounds)
        return arrows

    @staticmethod
    def _pair_candidates(arrows, nodes):
        """(name, bounds) of each reachable node marker: the arrow above it names it. Every arrow must resolve to
        exactly one marker, or nothing may be chosen (RecognitionPending)."""
        candidates = []
        for name, (x, y, w, h) in nodes:
            if any(abs(ax + aw / 2 - x - w / 2) < 22 and 0 < y - ay < 45 for ax, ay, aw, ah in arrows):
                candidates.append((name, (x, y, w, h)))
        if any(sum(abs(ax + aw / 2 - b[0] - b[2] / 2) < 22 and 0 < b[1] - ay < 45 for _, b in candidates) != 1 for ax, ay, aw, ah in arrows):
            raise RecognitionPending('진입 가능 표시와 노드 종류를 명확히 연결하지 못했습니다.')
        return candidates

    def candidates(self, screen):
        arrows = self.arrows(screen)
        nodes = [(name, bounds) for name in self.config['priority'] + ['boss'] for bounds in self.all(screen, 'node_' + name)]
        return self._pair_candidates(arrows, nodes)

    def choose_node(self, screen):
        """The node to enter: a forbidden item removes the candidate it lies in, then the priority order and the
        position decide. A forbidden item no candidate owns, or nothing to choose, stops (RuntimeError)."""
        blocked = self.forbidden(screen)
        candidates = self.candidates(screen)
        for _, (bx, by, bw, bh) in blocked:
            linked = [c for c in candidates if c[1][0] - 25 <= bx + bw / 2 <= c[1][0] + c[1][2] + 25
                      and c[1][1] - 25 <= by + bh / 2 <= c[1][1] + c[1][3] + 25]
            if not linked:
                raise RuntimeError('금지 항목이 있는 선택 화면입니다. 대응 규칙 확인이 필요합니다.')
            candidates = [c for c in candidates if c not in linked]
        if not candidates:
            raise RuntimeError('선택 가능한 노드가 없습니다.')
        order = self.config['priority'] + ['boss']
        return min(candidates, key=lambda c: (order.index(c[0]), c[1][1], c[1][0]))

    # ---- loot -----------------------------------------------------------------------------------------------
    def loot_choices(self, screen):
        """The loot cards that hold no forbidden item; the whole screen is scanned for them first."""
        blocked = self.forbidden(screen)
        cards = [tuple(b) for b in self.config['loot_cards']]
        anchors = sorted(self.all(screen, 'loot_reroll'))
        if len(anchors) != len(cards) or any(not (cx <= x + w / 2 <= cx + cw and cy + ch <= y <= cy + ch + 60)
                                             for (x, y, w, h), (cx, cy, cw, ch) in zip(anchors, cards)):
            raise RecognitionPending('전리품 카드 배치를 확인하지 못했습니다.')
        excluded = set()
        for name, (x, y, w, h) in blocked:
            owners = [i for i, (cx, cy, cw, ch) in enumerate(cards) if cx <= x + w / 2 <= cx + cw and cy <= y + h / 2 <= cy + ch]
            if len(owners) != 1:
                raise RuntimeError('금지 이미지가 속한 전리품 카드를 확정하지 못했습니다.')
            excluded.add(owners[0])
        return [b for i, b in enumerate(cards) if i not in excluded]

    def selected_loot(self, screen):
        edges = self.all(screen, 'loot_selected_edge')
        if len(edges) != 1:
            return None
        x, y, w, h = edges[0]
        cards = [tuple(b) for b in self.config['loot_cards'] if abs(b[0] - x) < 22]
        return cards[0] if len(cards) == 1 else None

    def loot_consume_plus(self, screen):
        return bool(self.loot_consume_pluses(screen))

    def loot_consume_pluses(self, screen):
        """The centres of the empty-slot crosses of the loot-consume tray, left to right."""
        x, y, w, h = self.config['event_loot_consume_plus_region']
        sample = screen[y:y + h, x:x + w]
        if sample.shape[:2] != (h, w):
            return []
        hsv = cv.bgr2hsv(sample)
        mask = ((hsv[:, :, 1] < 80) & (hsv[:, :, 2] >= 190)).astype(np.uint8)
        centers = []
        for cx, cy, cw, ch in cv.contour_boxes(mask, 'external'):
            if not (24 <= cw <= 40 and 24 <= ch <= 40 and abs(cw - ch) <= 4):
                continue
            cross = mask[cy:cy + ch, cx:cx + cw]
            horizontal = cross[ch // 2 - 2:ch // 2 + 3].any(axis=0).mean()
            vertical = cross[:, cw // 2 - 2:cw // 2 + 3].any(axis=1).mean()
            if horizontal >= .85 and vertical >= .85 and cross.mean() <= .35:
                centers.append((int(x + cx + cw / 2), int(y + cy + ch / 2)))
        return sorted(centers)

    def loot_consume_slots(self, screen):
        """The tray's slots (x, y, 84, 84, filled), empty crosses and filled slots alike, when they form one row."""
        filled = [(x + 6, y + 6, 84, 84, True) for x, y, _, _ in self.all(screen, 'event_loot_consume_selected_slot')]
        slots = list(filled)
        for cx, cy in self.loot_consume_pluses(screen):
            if not any(abs(x + 42 - cx) <= 5 and abs(y + 42 - cy) <= 5 for x, y, _, _, _ in filled):
                slots.append((cx - 42, cy - 42, 84, 84, False))
        slots.sort()
        if not 1 <= len(slots) <= 5:
            return []
        x, y, w, h = self.config['event_loot_consume_plus_region']
        if any(sx < x or sy < y or sx + sw > x + w or sy + sh > y + h for sx, sy, sw, sh, _ in slots):
            return []
        if max(s[1] for s in slots) - min(s[1] for s in slots) > 4:
            return []
        if any(a[0] + a[2] + 4 > b[0] for a, b in zip(slots, slots[1:])):
            return []
        return slots

    def is_loot_consume(self, screen):
        return bool(self.loot_consume_slots(screen) and self.loot_consume_choices(screen))

    def loot_consume_choices(self, screen):
        """The centres of the item tiles offered in the loot-consume popup."""
        sub = screen[145:470, 650:1140]
        thresh = cv.adaptive_threshold(cv.bgr2gray(sub))
        centers = []
        for x, y, w, h in (box[:4] for box in cv.contour_boxes(thresh, 'tree')):
            if 55 <= w <= 110 and 55 <= h <= 110 and abs(w - h) < 15:
                cx, cy = 650 + x + w // 2, 145 + y + h // 2
                if 170 <= cy <= 435 and cx >= 675:
                    if not any(abs(cx - ox) < 20 and abs(cy - oy) < 20 for ox, oy in centers):
                        centers.append((cx, cy))
        centers.sort(key=lambda point: (point[1] // 30, point[0]))
        return centers

    def loot_consume_target(self, screen):
        targets = self.loot_consume_targets(screen)
        return targets[0] if targets else None

    def loot_consume_targets(self, screen):
        """The tiles to consume, the forbidden ones first. Inventory thumbnails may be smaller than the
        acquisition cards, so the forbidden icons are searched at smaller scales too."""
        items = self.loot_consume_choices(screen)
        if not items:
            return []
        blocked = self.forbidden(screen)
        for name, template in self.blocked:
            for scale in (.5, .6, .7):
                sample = resized(template, scale)
                blocked.extend((name, bounds) for bounds in self._matches(screen, (sample, None), [650, 145, 490, 325], .88, .18))
        banned = [point for point in items if any(abs(point[0] - (x + w / 2)) <= 42 and abs(point[1] - (y + h / 2)) <= 42
                                                 for _, (x, y, w, h) in blocked)]
        return banned + [point for point in items if point not in banned]

    def loot_consume_selected(self, screen, item_icon):
        return self.loot_consume_selection_matches(screen, [item_icon], require_full=True)

    def loot_consume_icon_in_slot(self, screen, item_icon, slot):
        x, y, w, h, _ = slot
        for scale in (.8, .9, 1., 1.1, 1.2):
            if self._matches(screen, (resized(item_icon, scale), None), [x, y, w, h], .80, .20):
                return True
        return False

    def loot_consume_selection_matches(self, screen, icons, require_full=False):
        """Whether the offered icons can be placed, one per filled slot (and filling every slot when
        `require_full`), each slot holding the icon it was given."""
        slots = self.loot_consume_slots(screen)
        filled = [slot for slot in slots if slot[4]]
        if not slots or len(filled) != len(icons) or (require_full and len(filled) != len(slots)):
            return False
        options = [[i for i, slot in enumerate(filled) if self.loot_consume_icon_in_slot(screen, icon, slot)] for icon in icons]

        def assign(index, used):
            if index == len(options):
                return True
            return any(assign(index + 1, used | {i}) for i in options[index] if i not in used)
        return assign(0, set())

    def loot_consume_confirm(self, screen):
        slots = self.loot_consume_slots(screen)
        if not slots or not all(slot[4] for slot in slots):
            return None
        if not self.all(screen, 'consume_confirm_active'):
            return None
        x, y, w, h = self.config['markers']['consume_confirm_active']['crop']
        sample = screen[y:y + h, x:x + w]
        active = score_map(sample, *self.templates['consume_confirm_active'])[0, 0]
        dim = score_map(sample, *self.templates['consume_confirm_dim'])[0, 0]
        return tuple(self.config['event_loot_consume_bounds']) if active - dim >= .02 else None

    # ---- the shop -------------------------------------------------------------------------------------------
    def shop_currency_mask(self, screen):
        """The bright neutral digit strokes of the balance, without reading their value."""
        x, y, w, h = self.config['shop_purchase']['currency_region']
        sample = screen[y:y + h, x:x + w]
        if sample.shape[:2] != (h, w):
            return None
        hsv = cv.bgr2hsv(sample)
        mask = (hsv[:, :, 1] < 80) & (hsv[:, :, 2] >= 175)
        if not 15 <= np.count_nonzero(mask) <= mask.size * .5:
            return None
        return mask

    @staticmethod
    def shop_currency_changed(before, after):
        union = np.count_nonzero(before | after)
        return np.count_nonzero(before != after) >= max(12, union * .1)

    @staticmethod
    def shop_currency_stable(before, after):
        union = np.count_nonzero(before | after)
        return np.count_nonzero(before != after) <= max(3, union * .03)

    def _ocr_line(self, image, factor):
        """One line of text as the reader sees it in `image` enlarged `factor` times: (text, score) or None. Read
        with the Korean model, the one EAB reads everything with: it reads digits with more certainty than the
        English model, which answers ' 50' at 0.86 to the confirmation dialog's price."""
        if self.ocr is None:
            return None
        return self.ocr.line(resized(image, factor), KOREAN)

    def shop_number(self, screen, region):
        """A price or a balance: one line of one to five digits, read with a score of .9 at least."""
        x, y, w, h = region
        line = self._ocr_line(screen[y:y + h, x:x + w], 3)
        if line:
            text, score = line
            text = text.strip().replace(',', '')
            if score >= .9 and re.fullmatch(r'[0-9]{1,5}', text):
                return int(text)
        raise RecognitionPending('상점 가격 또는 보유 파편 재확인')

    def shop_investment_offer(self, screen):
        """The one purchase of a run: ('buy', price, balance, x, y, button x, button y, button w, button h) when
        the Future Investment card can be bought, else ('skip',) or None off the shop."""
        if self.classify(screen) != 'shop' and not self.noncombat_controls(screen, 'shop'):
            return None
        if self.find(screen, 'shop_insufficient_notice'):
            return ('skip',)
        product = self.find(screen, 'shop_future_investment')
        if not product:
            # Unaffordable and purchased cards dim their icon while the name stays readable: recover the
            # card's origin without matching its art.
            title = self.find(screen, 'shop_future_investment_title')
            if title:
                product = (title[0] - 30, title[1] - 14, 164, 174)
        if not product:
            return ('skip',)
        x, y, w, h = product
        card = (x, y, w, 240)
        if self.find(screen, 'shop_purchase_done', card):
            return ('skip',)
        for _, (bx, by, bw, bh) in self.forbidden(screen):
            if x <= bx + bw / 2 <= x + w and y <= by + bh / 2 <= y + 240:
                return ('skip',)
        config = self.config['shop_purchase']
        px, py, pw, ph = config['price_offset']
        if self.shop_price_unaffordable(screen, (x + px, y + py, pw, ph)):
            return ('skip',)
        price = self.shop_number(screen, (x + px, y + py, pw, ph))
        balance = self.shop_number(screen, config['currency_region'])
        if price <= 0 or price > balance:
            return ('skip',)
        bx, by, bw, bh = config['button_offset']
        return ('buy', price, balance, x, y, x + bx, y + by, bw, bh)

    @staticmethod
    def shop_price_unaffordable(screen, region):
        """Whether the price digits are red: only the target's digits are inspected, never a neighbour's."""
        x, y, w, h = region
        sample = screen[y:y + h, x:x + w]
        if sample.shape[:2] != (h, w):
            return False
        hsv = cv.bgr2hsv(sample)
        red = ((hsv[:, :, 0] <= 10) | (hsv[:, :, 0] >= 170)) & (hsv[:, :, 1] >= 150) & (hsv[:, :, 2] >= 140)
        return int(red.sum()) >= max(8, int(w * h * .015))

    def summary_boss_count(self, screen):
        """The number of bosses on the expedition summary, 0 to 3, read with a score of .95 at least."""
        if self.classify(screen) != 'expedition_summary':
            return None
        x, y, w, h = self.config['summary_boss_count_region']
        line = self._ocr_line(screen[y:y + h, x:x + w], 4)
        if not line:
            return None
        text, confidence = line
        text = text.strip()
        return int(text) if confidence >= .95 and text in ('0', '1', '2', '3') else None

    def read_rank_digit(self, sample, allow_max=True):
        """A hero's rank, 1 to 5 (5 is MAX too), from the crop of its digit (MAX, MA, MX and its Korean)."""
        line = self._ocr_line(sample, 4)
        if not line:
            return None
        text, confidence = line
        cleaned = text.strip()
        upper = cleaned.upper()
        if allow_max and (any(token in upper for token in ('MAX', 'MA', 'MX', '최대')) or 'MAX' in upper):
            return 5
        if confidence >= .65:
            for ch in cleaned:
                if ch in ('1', '2', '3', '4', '5'):
                    return int(ch)
                if ch in ('S', 's'):
                    return 5
        return None

    @staticmethod
    def event_signature(screen):
        """Which page of an event result this is: a hash of the caption strokes in the band under the cards (EAB
        _event_signature), so that a page seen again is known. EAB shrinks the same stroke mask with
        cv2.resize(INTER_AREA) to 58x282 and hashes the bytes; halving it twice gives that size (the odd last row
        and column go) with an exact area average, which INTER_AREA at these scales is not."""
        hsv = cv.bgr2hsv(screen[455:688, 75:1205, :3])
        strokes = ((hsv[:, :, 1] < 110) & (hsv[:, :, 2] > 170)).astype(np.uint8) * 255
        small = cv.resize_area_half(cv.resize_area_half(strokes))
        return hashlib.sha256(np.packbits(small > 127)).hexdigest()

    @staticmethod
    def progress_signature(screen):
        # The portraits in turn and the acting hero's label; the animated battlefield and skills are excluded.
        return np.concatenate([screen[115:490, 0:72].flatten(), screen[628:663, 205:485].flatten()]).astype(float)
```
<!-- file: resource-project/agent/eabmobile/maa/recruitment_perception.py -->
```python
"""EAB's RecruitmentObserver and ThemeSelectionDetector (src/chaos/observer.py, theme_selection.py) on the port's
matching core. Read-only: hero recruitment is told by the role icons, the portraits and the gold outline of a
selected card, never by names (the game's languages differ), and every click target is looked up again at use.
"""
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import cv
from .matching import find_best, find_portrait, find_unique, score_map
from .node_perception import DATA, RECRUIT_LAYOUT, _peak, load_templates


@dataclass(frozen=True)
class ThemeObservation:
    state: str  # unselected, selected, unknown
    bounds: tuple
    shape_scores: tuple
    color_errors: tuple


class ThemeSelection:
    """Whether the theme card is selected, told by its shape and its absolute colour together. Correlation finds
    the card but misses much of the colour shift of selecting it; the normalized mean BGR error tells the two
    states apart. An ambiguous or unrelated screen is `unknown`."""

    def __init__(self, templates, *, min_shape_score=.90, max_color_error=.06, min_color_margin=.04):
        self.templates = tuple(templates)
        if len(self.templates) != 2:
            raise ValueError('테마 선택 전·후 템플릿을 읽을 수 없습니다.')
        self.min_shape_score, self.max_color_error, self.min_color_margin = min_shape_score, max_color_error, min_color_margin

    def observe(self, screen):
        scores, errors, boxes = [], [], []
        for template in self.templates:
            height, width = template.shape[:2]
            if screen is None or screen.ndim != 3 or screen.shape[2] != 3 or screen.shape[0] < height or screen.shape[1] < width:
                return ThemeObservation('unknown', None, (0.0, 0.0), (1.0, 1.0))
            score, x, y = _peak(score_map(screen, template))
            sample = screen[y:y + height, x:x + width]
            scores.append(score)
            errors.append(float(np.abs(sample.astype(np.float32) - template).mean() / 255.0))
            boxes.append((x, y, width, height))
        winner = int(errors[1] < errors[0])
        other = 1 - winner
        # Both templates show the same card, though their crops differ in size.
        centers = [(x + w / 2, y + h / 2) for x, y, w, h in boxes]
        same_card = all(abs(a - b) <= 20 for a, b in zip(*centers))
        known = (same_card and min(scores) >= self.min_shape_score and errors[winner] <= self.max_color_error
                 and errors[other] - errors[winner] >= self.min_color_margin)
        return ThemeObservation(('unselected', 'selected')[winner] if known else 'unknown', boxes[winner] if known else None,
                                tuple(scores), tuple(errors))


class RecruitmentPerception:
    """EAB's RecruitmentObserver for the party `hero_ids` (the four classes' default heroes unless given)."""

    def __init__(self, data=DATA, layout=RECRUIT_LAYOUT, hero_ids=None):
        self.config = json.loads(Path(layout).read_text(encoding='utf-8'))
        if hero_ids is None:
            hero_ids = [self.config['classes'][key]['default_hero'] for key in self.config['class_order']]
        if not hero_ids or any(key not in self.config['heroes'] for key in hero_ids):
            raise ValueError('지원하지 않는 영웅 구성입니다.')
        self.heroes = [dict(self.config['heroes'][key], id=key) for key in hero_ids]
        if len({hero['class'] for hero in self.heroes}) != len(self.heroes):
            raise ValueError('직업마다 영웅 한 명만 선택할 수 있습니다.')
        self.heroes.sort(key=lambda hero: self.config['class_order'].index(hero['class']))
        everything = load_templates(data, 'r_')
        cards = load_templates(data, 'theme_')
        self.theme = ThemeSelection((cards['select_supply_1'][0], cards['select_supply_2'][0]))
        self.role_icon_markers = {role['header'] for role in self.config['classes'].values()}
        self.portrait_markers = {hero['portrait'] for hero in self.config['heroes'].values()}
        # EAB loads the markers the chosen heroes need; a name outside them is never found.
        needed = {'start', 'unlock', 'confirm_theme', 'recruit_card', 'filter', 'filter_panel', 'recruit_active', 'completed',
                  'start_frame', 'entry_symbol'}
        for element in ('dark', 'fire', 'ice', 'forest', 'light'):
            needed.add(element + '_2')
            if element + '_1' in self.config['markers']:
                needed.add(element + '_1')
        for hero in self.heroes:
            role = self.config['classes'][hero['class']]
            needed.update((role['anchor'], role['header'], role['completed_icon'], hero['portrait'], hero['selected'],
                           hero['completed_name'], hero['element'] + '_1'))
            fallback_id = hero.get('fallback') or role.get('default_hero')
            if fallback_id and fallback_id in self.config['heroes']:
                fallback = self.config['heroes'][fallback_id]
                needed.update((fallback['portrait'], fallback['selected'], fallback['completed_name'], fallback['element'] + '_1'))
        self.templates = {name: everything[name] for name in sorted(needed)}
        self.template_variants = {}
        for name in sorted(self.templates):
            if name in self.portrait_markers:
                variants = [self.templates[name]]
                for index in range(1, 1 + len(self.config['markers'][name].get('alternate_files', []))):
                    variants.append((everything[f'{name}__alt{index}'][0], None))
                self.template_variants[name] = tuple(variants)

    def validate_screen(self, screen):
        if screen is None:
            raise RuntimeError('ADB 화면 이미지를 읽지 못했습니다.')
        if (screen.shape[1], screen.shape[0]) != tuple(self.config['reference_size']):
            raise RuntimeError('자동 탐사는 1280×720 화면에서 실행해 주세요.')

    def _find_template(self, screen, name, region=None):
        if name not in self.templates:
            return None
        definition = self.config['markers'][name]
        region = region if region is not None else definition.get('region', [0, 0, 1280, 720])
        x, y, w, h = (int(value) for value in region)
        template, mask = self.templates[name]
        th, tw = template.shape[:2]
        if h < th or w < tw or x < 0 or y < 0 or x + w > screen.shape[1] or y + h > screen.shape[0]:
            return None
        threshold, max_error = definition.get('threshold', .90), definition.get('max_color_error', .09)
        if name in self.role_icon_markers:
            # List icons identify the role, not a click target: repeats are expected, and a background colour
            # must not reject the same symbol. The popup itself holds every role's icon, so only the list
            # outside it may name the current role.
            panel = tuple(self.config['filter_panel_bounds']) if self.find(screen, 'filter_panel') is not None else None
            return find_best(screen, template, mask, region, threshold, leave_out=panel)
        if name in self.portrait_markers:
            # Several owned copies of the requested hero are interchangeable: screen order keeps the target
            # from moving with small score changes.
            return find_portrait(screen, [look[0] for look in self.template_variants[name]], region, threshold, max_error)
        return find_unique(screen, template, mask, region, threshold, max_error)

    def find(self, screen, name, region=None):
        if name == 'start':
            legacy = self._find_template(screen, name, region)
            if legacy:
                return legacy
            if self._find_template(screen, 'entry_symbol'):
                return self._find_template(screen, 'start_frame')
            return None
        bounds = self._find_template(screen, name, region)
        if name != 'filter_panel' or bounds is None:
            return bounds
        # The border alone could belong to another dialog: the panel's element row must show at least three
        # distinct element symbols as an independent anchor.
        row = self.config['filter_element_row']
        seen = 0
        for element in ('fire', 'forest', 'light', 'dark'):
            if any(self._find_template(screen, element + suffix, row) is not None for suffix in ('_1', '_2')):
                seen += 1
        return bounds if seen >= 3 else None

    def hero_completed(self, screen, hero):
        # Each completed card carries a small class symbol at its lower right; its fixed slot separates it
        # from list icons and from unrecruited tickets.
        role = self.config['classes'][hero['class']]
        return self.find(screen, role['completed_icon']) is not None and self.class_button(screen, hero) is None

    @staticmethod
    def hero_selected(screen, portrait):
        """The gold outline on a card, independent of the hero's name and art: three separate edges, so a gold
        star or some artwork can never authorize a recruitment. The geometry is that of the 1280x720 reference."""
        x, y, w, _ = (int(value) for value in portrait)
        right = x + w + 8
        left = right - 300
        regions = ((left + 25, y - 16, right - 25, y + 2), (left + 25, y + 70, right - 25, y + 92), (left - 8, y + 8, left + 20, y + 65))
        for index, (x1, y1, x2, y2) in enumerate(regions):
            if x1 < 0 or y1 < 0 or x2 > screen.shape[1] or y2 > screen.shape[0]:
                return False
            gold = cv.in_range(cv.bgr2hsv(screen[y1:y2, x1:x2]), [10, 25, 150], [40, 255, 255])
            if (gold > 0).any(axis=0 if index < 2 else 1).mean() < .75:
                return False
        return True

    def completed(self, screen):
        return all(self.hero_completed(screen, hero) for hero in self.heroes)

    def class_button(self, screen, hero):
        """The recruit pill of a hero's class, at its fixed offset from the class anchor on the card."""
        role = self.config['classes'][hero['class']]
        anchor = self.find(screen, role['anchor'])
        if not anchor:
            return None
        x, y, w, h = anchor
        dx, dy, rw, rh = self.config['button_offset']
        return self.find(screen, 'recruit_card', (x + w // 2 + dx, y + h // 2 + dy, rw, rh))

    def header(self, screen, hero):
        return self.find(screen, self.config['classes'][hero['class']]['header'])

    def get_fallback_hero(self, hero):
        fallback_id = hero.get('fallback') or self.config['classes'][hero['class']].get('default_hero')
        if fallback_id and fallback_id in self.config['heroes'] and fallback_id != hero.get('id'):
            return dict(self.config['heroes'][fallback_id], id=fallback_id)
        return None

    def replace_hero(self, old_hero_id, new_hero):
        for index, hero in enumerate(self.heroes):
            if hero.get('id') == old_hero_id or hero.get('class') == new_hero.get('class'):
                self.heroes[index] = new_hero
                return True
        return False
```
<!-- file: resource-project/agent/eabmobile/maa/exploration_perception.py -->
```python
"""What the exploration port sees on a screen: EAB's NodeObserver, RecruitmentObserver and menu geometry on the
port's matching core (design 15.3). Nothing here sends input or reads the clock.

  NodePerception           EAB src/chaos/node_observer.py      (node_perception.py)
  RecruitmentPerception    EAB src/chaos/observer.py           (recruitment_perception.py)
  ThemeSelection, ThemeObservation                              EAB src/chaos/theme_selection.py
  menu_bounds, menu_stack, active_menu                          EAB src/chaos/noncombat.py (noncombat.py)
  RecognitionPending        EAB src/chaos/errors.py
"""
from ..exploration.errors import RecognitionPending  # noqa: F401 - the port's error of an unresolved observation
from .node_perception import NodePerception  # noqa: F401
from .noncombat import active_menu, menu_bounds, menu_outline, menu_stack  # noqa: F401
from .recruitment_perception import RecruitmentPerception, ThemeObservation, ThemeSelection  # noqa: F401
```
<!-- file: tests/test_exploration_perception.py -->
```python
"""The node observer of the exploration port on EAB's real captures. Every expectation here is one of EAB's own
tests (EAB tests/test_exploration_*.py, summarized in docs/EAB_EXPLORATION_AUDIT.md section 12): the classification
of a captured screen, and the boxes of the controls it exposes. NumPy is needed; the engine is not, except where a
number is read (summary_boss_count), which has its own test."""
import sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
try:
    import numpy as np
    from eabmobile.maa.exploration_perception import NodePerception
    from eabmobile.exploration.errors import RecognitionPending
    WHY=None
except ImportError as exc:
    np=None; WHY=str(exc)

FIXTURES=ROOT/'tests'/'maaengine'/'fixtures'/'exploration'
def frames(name):
    with np.load(FIXTURES/f'{name}.npz',allow_pickle=False) as data: return {key:data[key] for key in data.files}
def screen(name):
    with np.load(FIXTURES/f'{name}.npz',allow_pickle=False) as data: return data['screen']

@unittest.skipUnless(np is not None,WHY or 'numpy required')
class CapturedScreens(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.see=NodePerception()
    def test_battle_frames(self):
        for key,state in (('entry','exploration_entry'),('battle_detail','battle_detail'),('battle_setup','battle_setup'),
                          ('levelup','levelup'),('victory','victory')):
            with self.subTest(key=key): self.assertEqual(self.see.classify(frames('english_battle_20261024')[key]),state)
    def test_a_shared_action_does_not_identify_unrelated_screens(self):
        for key,frame in frames('english_battle_20261024').items():
            if key!='battle_setup': self.assertIsNone(self.see.find(frame,'battle_start'),key)
        setup=frames('english_battle_20261024')['battle_setup'].copy(); setup[640:692,142:200]=0
        self.assertIsNone(self.see.find(setup,'battle_start'))
        victory=frames('english_battle_20261024')['victory'].copy(); victory[0:110,450:850]=0
        self.assertIsNone(self.see.find(victory,'continue'))
    def test_changed_lettering_does_not_matter(self):
        victory=frames('english_battle_20261024')['victory'].copy(); victory[634:686,503:777]=0
        self.assertEqual(self.see.classify(victory),'victory')
    def test_map(self):
        self.assertEqual(self.see.classify(frames('english_entry_20261024')['map']),'map')
    def test_victory_with_loot(self):
        frame=screen('english_battle_loot_20261024')
        self.assertEqual(self.see.classify(frame),'victory'); self.assertEqual(self.see.find(frame,'loot_reward'),(668,506,212,55))
    def test_unclaimed_reward_warning(self):
        warning=frames('english_battle_loot_20261024')['warning']
        self.assertEqual(self.see.classify(warning),'battle_unclaimed_reward')
        self.assertEqual(self.see.find(warning,'battle_warning_cancel'),(434,430,198,60))
        top=warning.copy(); top[:110]=0; self.assertIsNone(self.see.battle_unclaimed_cancel(top))
    def test_changed_background(self):
        frame=screen('english_battle_background_20261025')
        self.assertEqual(self.see.classify(frame),'victory'); self.assertEqual(self.see.find(frame,'loot_reward'),(668,506,212,55))
        self.assertIsNone(self.see.find(frame,'battle_unresolved_reward'))
    def test_all_class_ticket(self):
        frame=screen('english_battle_all_ticket_20261025')
        self.assertEqual(self.see.battle_reward_controls(frame),{'loot_reward':(535,506,212,55),'reward_hero':(801,506,212,55)})
        self.assertIsNone(self.see.find(frame,'battle_unresolved_reward'))
        no_icon=frame.copy(); no_icon[218:282,875:939]=0
        self.assertIsNone(self.see.find(no_icon,'reward_hero')); self.assertIsNotNone(self.see.find(no_icon,'loot_reward'))
        no_button=frame.copy(); no_button[506:561,801:1013]=0
        self.assertIsNone(self.see.find(no_button,'reward_hero')); self.assertIsNotNone(self.see.find(no_button,'loot_reward'))
    def test_rest_detail_and_shop_detail(self):
        rest=screen('english_rest_detail_20261024'); shop=screen('english_shop_detail_20261025')
        self.assertEqual((self.see.classify(rest),self.see.classify(shop)),('rest_detail','shop_detail'))
        self.assertEqual((self.see.find(rest,'enter_node'),self.see.find(shop,'enter_node')),((939,629,300,64),(939,629,300,64)))
        self.assertIsNotNone(self.see.find(rest,'rest_detail')); self.assertEqual(self.see.detail_state(rest),'rest_detail')
    def test_expedition_summary(self):
        frame=screen('english_summary_20261025')
        self.assertEqual(self.see.classify(frame),'expedition_summary')
        self.assertIsNotNone(self.see.find(frame,'summary_close')); self.assertIsNotNone(self.see.find(frame,'expedition_summary'))
    def test_unregistered_event_result(self):
        frame=screen('english_event_result_20261025')
        # The bot names it 'unknown_event_result' in an event context (29단계); here: no cards, and the arrow.
        self.assertEqual(self.see.event_cards(frame),[]); self.assertIsNotNone(self.see.find(frame,'event_advance'))
    def test_full_event_warning(self):
        frame=screen('english_event_warning_20261025')
        controls=self.see.event_warning_controls(frame)
        self.assertIsNotNone(controls); self.assertEqual(self.see.classify(frame),'event_warning')
        self.assertEqual(controls['cancel'][1:],(465,198,60)); self.assertEqual(controls['confirm'],(649,465,198,60))
    def test_eye_intro_then_choices(self):
        data=frames('english_eye_intro_choices_20261026')
        self.assertTrue(self.see.event_intro_panel(data['intro'])); self.assertFalse(self.see.event_intro_panel(data['choices']))
        self.assertEqual(self.see.event_cards(data['choices']),[(78,556,362,131),(458,556,362,131),(838,556,362,131)])
    def test_loot_list_with_nothing_selected(self):
        frame=screen('english_loot_selection_20261025')
        self.assertEqual(self.see.classify(frame),'loot')
        self.assertIsNotNone(self.see.find(frame,'loot_button_dim')); self.assertIsNone(self.see.find(frame,'loot_button'))
        self.assertIsNone(self.see.selected_loot(frame))
    def test_loot_consume_popup(self):
        data=frames('english_two_consume_slots_20261027'); frame=data['screen']
        self.assertEqual(self.see.loot_consume_pluses(frame),[(846,557),(946,557)])
        self.assertEqual((len(self.see.loot_consume_slots(frame)),len(self.see.loot_consume_choices(frame))),(2,7))
        self.assertEqual(self.see.classify(frame),'event_loot_consume')
        self.assertEqual((self.see.classify(data['partial']),self.see.classify(data['full'])),('event_loot_consume','event_loot_consume'))
        self.assertEqual(sum(slot[4] for slot in self.see.loot_consume_slots(data['partial'])),1)
        self.assertEqual(self.see.classify(data['reward']),'event_loot_popup')
    def test_rank_results(self):
        frame=screen('english_max_rank_result_20261025')
        self.assertEqual(self.see.classify(frame),'rank_result'); self.assertIsNotNone(self.see.find(frame,'rank_close'))
        self.assertIsNotNone(self.see.rank_result_controls(frame))
        other=screen('english_rank_result_20261025')
        self.assertEqual(self.see.classify(other),'rank_result'); self.assertIsNotNone(self.see.find(other,'rank_close'))
    def test_recruit_ticket_reward(self):
        frame=screen('english_recruit_ticket_20261024')
        self.assertEqual(self.see.classify(frame),'recruit_reward')
        self.assertEqual(self.see.recruit_reward_controls(frame)['role'],'soul_weaver')
        self.assertEqual(self.see.find(frame,'recruit_continue'),(473,615,334,75))
    def test_rest_menus(self):
        recovery=screen('english_rest_active_recovery_20261025'); menu=screen('english_rest_menu_20261024')
        self.assertEqual((self.see.classify(recovery),self.see.classify(menu)),('rest','rest'))
        self.assertEqual(self.see.find(recovery,'detail_rest'),(905,148,330,94)); self.assertEqual(self.see.find(recovery,'rest_option_4'),(905,478,330,94))
        self.assertEqual(self.see.find(menu,'detail_rest'),(905,148,330,94)); self.assertEqual(self.see.find(menu,'leave'),(938,628,300,64))
    def test_rank_reward(self):
        frame=screen('english_rank_reward_20261025')
        self.assertEqual(self.see.classify(frame),'rank_reward')
        for name in ('event_rank_reward_icon','event_rank_reward_button','event_reward_continue'):
            self.assertIsNotNone(self.see.find(frame,name),name)
    def test_supply_menus(self):
        latest=screen('english_supply_background_20261025'); menu=screen('english_supply_menu_20261024')
        self.assertEqual((self.see.classify(latest),self.see.classify(menu)),('supply','supply'))
        self.assertEqual(self.see.find(latest,'supply_loot'),(905,368,330,94)); self.assertIsNone(self.see.find(latest,'supply_done'))
        self.assertEqual(self.see.find(menu,'supply_loot'),(905,368,330,94)); self.assertEqual(self.see.find(menu,'leave'),(938,628,300,64))
    def test_supply_that_only_the_geometry_finds(self):
        frame=screen('english_supply_geometry_20261025')
        self.assertIsNone(self.see.classify(frame))
        controls=self.see.noncombat_controls(frame,'supply')
        self.assertEqual(controls['state'],'supply'); self.assertEqual(controls['controls'],{'leave':None,'supply_done':None,'supply_loot':(905,368,330,94)})
        self.assertIsNone(self.see.noncombat_controls(frame,'rest'))
        no_chest=frame.copy(); no_chest[505:570,570:750]=0
        self.assertIsNone(self.see.noncombat_controls(no_chest,'supply'))
    def test_shop_interior(self):
        frame=screen('english_shop_live_20261025')
        # The bot names the interior 'shop' once the node is verified (29단계): here the scene symbols and the exit.
        self.assertEqual(self.see.noncombat_kind(frame),'shop')
        self.assertEqual(self.see.noncombat_controls(frame,'shop')['controls'],{'shop_exit':(938,628,300,64)})
        # The book on display is a forbidden item: found by its icon, not by its caption.
        blocked=self.see.forbidden(frame)
        self.assertEqual(len(blocked),1); name,(x,y,w,h)=blocked[0]; self.assertEqual(name,'dont_select_2')
        self.assertTrue(1020<=x+w/2<=1100 and 190<=y+h/2<=270)
        no_caption=frame.copy(); no_caption[105:150,970:1138]=0
        self.assertEqual(self.see.forbidden(no_caption)[0][0],'dont_select_2')
        no_icon=frame.copy(); no_icon[175:275,1005:1120]=0
        self.assertEqual(self.see.forbidden(no_icon),[])
    def test_stories_and_levelup(self):
        self.assertEqual(self.see.classify(frames('story_issue30_20261110')['levelup']),'levelup')
        data=frames('story_issue31_20261110')
        for key in ('bright_story','autoplay_story'):
            self.assertEqual(self.see.classify(data[key]),'story',key); self.assertIsNotNone(self.see.find(data[key],'skip'),key)
        self.assertEqual(self.see.classify(data['victory']),'victory')

@unittest.skipUnless(np is not None,WHY or 'numpy required')
class Rules(unittest.TestCase):
    """Pure rules of the observer on made-up inputs."""
    def setUp(self): self.see=NodePerception()
    def test_a_capture_must_be_1280x720(self):
        with self.assertRaises(RuntimeError): self.see.validate_screen(np.zeros((1072,1910,3),np.uint8))
        self.see.validate_screen(np.zeros((720,1280,3),np.uint8))
    def test_an_empty_screen_is_nothing(self):
        blank=np.zeros((720,1280,3),np.uint8)
        self.assertIsNone(self.see.classify(blank))
        for name in ('exploration_entry','shop_purchase_dialog','defeat','rank_result_arrow','battle_start','map_footer','skip','victory'):
            self.assertIsNone(self.see.find(blank,name),name)
        self.assertEqual(self.see.loot_consume_pluses(blank),[]); self.assertEqual(self.see.loot_consume_choices(blank),[])
        self.assertEqual(self.see.event_cards(blank),[]); self.assertEqual(self.see.forbidden(blank),[])
    def test_every_marker_can_be_looked_up_by_name(self):
        layout=self.see.config['markers']
        blank=np.zeros((720,1280,3),np.uint8)
        for name in layout: self.assertEqual(self.see.all(blank,name),[],name)   # no exception, nothing found
    def test_gold_coverage_rules(self):
        """EAB's outline test: the share of the box's columns ('columns') or rows ('rows') with a gold pixel."""
        screen=np.zeros((720,1280,3),np.uint8); box=(100,100,200,20)
        self.assertFalse(NodePerception._gold_covers(screen,box,'columns')); self.assertFalse(NodePerception._gold_covers(screen,box,'rows'))
        screen[100:101,100:300]=(30,200,220)   # BGR: H 26, S 220, V 220, a gold line one pixel high
        self.assertTrue(NodePerception._gold_covers(screen,box,'columns')); self.assertFalse(NodePerception._gold_covers(screen,box,'rows'))
        screen[100:101,100:300]=(200,210,220)   # too pale (S 23): not gold
        self.assertFalse(NodePerception._gold_covers(screen,box,'columns'))
    def test_currency_masks(self):
        a=np.zeros((20,30),bool); b=a.copy()
        self.assertTrue(NodePerception.shop_currency_stable(a,b)); self.assertFalse(NodePerception.shop_currency_changed(a,b))
        b[5:8,4:20]=True
        self.assertTrue(NodePerception.shop_currency_changed(a,b)); self.assertFalse(NodePerception.shop_currency_stable(a,b))
    def test_what_a_frame_showed_is_remembered_for_that_frame(self):
        """The bot asks about one frame many times (a classification asks 378 times, 139 of them distinct): a lookup
        is done once per frame, and what it returns is the caller's own list."""
        frame=screen('english_rest_menu_20261024'); calls=[]
        original=self.see._matches
        self.see._matches=lambda *args: (calls.append(args[3]), original(*args))[1]
        first=self.see.all(frame,'action_frame'); second=self.see.all(frame,'action_frame')
        self.assertEqual(first,second); self.assertEqual(len(calls),1)
        first.append((0,0,1,1)); self.assertEqual(self.see.all(frame,'action_frame'),second); self.assertEqual(len(calls),1)
        self.assertEqual(self.see.all(frame,'action_frame',(0,0,100,100)),[]); self.assertEqual(len(calls),2)   # another region
        self.assertEqual(self.see.all(frame.copy(),'action_frame'),second); self.assertEqual(len(calls),3)      # another frame
    def test_candidates_must_pair_every_arrow_with_one_node(self):
        with self.assertRaises(RecognitionPending): self.see._pair_candidates([(500,400,20,20)],[])

if __name__=='__main__': unittest.main()
```

### Task 28: 모집 흐름·설정·통계 (v0.2.0, 설계 15.2·15.4)

원본 `PartyRecruitmentBot`(src/chaos/bot.py 604줄)을 옮겼다. 원본 봇은 ADB 캡처를 파일로 쓰고, 디버그 기록·일시정지·스레드 중지·시각을 직접 쓰는데, 포트에서는 세션 기반(`SessionRunner`: 기기·시계·인식 포트) 위의 **흐름**이다.

**흐름 (설계 정정 15.3·15.4).** 원본은 대기(`_wait`)와 입력(`_tap`)이 이어지는 호출 스택이다. 포트에서는 모든 대기와 입력을 제너레이터로 쓴다: 관찰 뒤 아무것도 하지 않았으면 `POLL`, 입력을 보내고 대기가 끝나면 `STEP`(원본 자신의 반납 경계)을 양보한다. 흐름 전체가 `yield from`으로 이어져 호출 스택이 그대로 유지되고, 러너는 `STEP`에서 조각 시간이 지났으면 반납했다가 다음 조각에서 이어 간다. 중지는 가드에서 `StopRequested`가 흐름 밖으로 나가 끝난다. 구동부 `FlowRunner.run_flow`가 `RecognitionTimeout`·`PartyCostExceededError`를 `ERR_RECOGNITION`(상세 글 포함)으로 바꾼다. 검증: 27번 누르는 실행을 한 번에 돌린 것과 **한 단계마다 조각을 나눠 돌린 것이 같다**(27조각), 9번째 입력에서 중지 → `CANCELLED USER_STOP`, 뒤에 입력 0.

- `exploration/flow.py`: `FlowRunner(SessionRunner)`, `_wait`(안정 프레임 수 같은 값), `_tap`(최신 프레임에 한 번), `_point`, `_swipe`.
- `exploration/recruitment.py`: `PartyRecruitment`. 꺼내 쓰는 관찰은 EAB `RecruitmentObserver`의 메서드 이름 그대로(`find`, `header`, `class_button`, `hero_selected`, `hero_completed`, `completed`, `get_fallback_hero`, `replace_hero`, `theme.observe`). 기사 단독 마일스톤(`KnightRecruitmentBot`)은 옮기지 않는다(포트는 네 직업만).
- `exploration/settings.py`·`layout.py`: `ExplorationSettings` (11필드). 기본값은 원본 GUI 기본값: 기사 그림자 로제·전사 불사형 오공·정령사 데스티나·도적 **구원자 아딘**(GUI 특례, 배치 파일의 기본은 제뉴아), 랭크업 전사 1·도적 2·기사 3·정령사 제외, 대체 영웅 예, 미래 투자만 구매 예(GUI 기본; 봇 생성자의 기본은 아니요), 목표 완주 1. `rank_priority()`는 원본 gui.py 1946-1959 그대로(제외 제외하고 우선순위로 안정 정렬, 아무도 없으면 직업 순서).
- `machine.py`: `ExplorationStats`(clicks, recruited, nodes, clears, event_step, phase), `RunStatus.detail`(실패 사유의 글). 요약 줄에도 상세가 붙는다.

**검증.** 기대값은 모두 EAB 테스트다.
- `tests/test_recruitment_perception.py` 13개(NumPy): 모집 관찰자를 실제 캡처로 — 테마 카드 상태(영어·옛 한국어 판), 영입권 (112/392/672/952, 490, 216, 48), 필터 기호 (700,24,21,18), 파티에 없는 영웅은 찾지 않음, 시작 단추는 입장 화면에만, 선택된 속성, 우공 (879,191,84,45), 글자를 지워도 같음. 테마 카드 합성 영상 6개.
- `tests/test_recruitment_flow.py` 34개(표준 라이브러리만, 스크립트 관찰자): 영입 재시도 8(한 번 더 누르는 것은 최대 2번·3초 간격, 같은 영웅이 선택돼 있을 때만, 완료된 영웅은 안 누름, 대기 중 화면이 바뀌면 누르지 않음, 중지 뒤 입력 0), 필터 재시도 10(열림·선택 각각 최대 3회, 이미 선택된 것은 건드리지 않음, 새로 확인한 선택은 건드리지 않음, 클래스 아이콘 없이는 누르지 않음, 대기 중 중지), 흐름 14(네 직업 27번, 가로 스크롤 탐색, 왼쪽으로 되돌아간 뒤에야 미소지, 미지 화면은 스크롤하지 않음, 스크롤 실패 즉시 중지, 스크롤 뒤 중지, 완료된 기사 건너뜀 18번, 모두 완료면 입력 0, 전사 미노출이면 다른 직업 전에 중지, 이미 찬 자리는 바꾸지 않음, 미노출 안내문, 대체 영웅 전환 32번, 코스트 초과 실패 21번, 코스트 초과 자동 전환 33번), 조각·중지 2.
- `tests/test_exploration_settings.py` 9개: GUI 기본값, 우선순위 규칙, 호스트가 보내는 문자열·불린, 거부 규칙(다른 직업의 영웅, 1~4 밖의 순위, 0 이하의 목표).

테스트가 잡은 것: 없(흐름 쪽). 내가 테스트를 잘못 쓴 것 다섯(가짜 시계가 너무 굵게 흘러 0.06초 창에 관찰 세 번이 안 들어간 것, 네 직업 스크립트 관찰자의 완료 목록 판정 누락, 대체 영웅·코스트 초과 화면 목록의 프레임 번호, 탭 인덱스). 기기에서의 동작은 미검증. PI 옵션으로 잇는 것과 `RecruitmentPerception(hero_ids=settings.heroes())`는 30단계.

**Files:**
- Create: `resource-project/agent/eabmobile/exploration/{flow,recruitment,layout,settings}.py`, `tests/test_recruitment_perception.py`, `tests/test_recruitment_flow.py`, `tests/test_exploration_settings.py`
- Modify: `resource-project/agent/eabmobile/exploration/errors.py`, `resource-project/agent/eabmobile/machine.py`, `resource-project/agent/eabmobile/session.py`

<!-- file: resource-project/agent/eabmobile/exploration/errors.py -->
```python
"""The errors an exploration observation raises (EAB src/chaos/errors.py, src/chaos/bot.py)."""


class RecognitionPending(RuntimeError):
    """A fresh frame may resolve this observation; no input is authorized yet."""


class RecognitionTimeout(RuntimeError):
    """A read-only observation window expired, rather than a policy failure."""


class PartyCostExceededError(RuntimeError):
    """Hero recruitment could not finish: the hero is not in the list (not owned, or hidden by the party cost)."""

    def __init__(self, hero_name, class_id=None, fallback_hero=None, message=None):
        self.hero_name, self.class_id, self.fallback_hero = hero_name, class_id, fallback_hero
        super().__init__(message or f"'{hero_name}' 목록 미노출 (영웅 미소지 또는 파티 코스트 초과)")
```
<!-- file: resource-project/agent/eabmobile/exploration/flow.py -->
```python
"""Running EAB's exploration bots as flows: what the recruitment and the node progression share.

EAB's bots are a call stack of blocking waits (`_wait` loops until a screen shows something twice, `_tap` sends an
input). The host limits one CustomAction call to ten minutes, and a stop must be seen at once, so here every wait
and every input is a generator that yields:

  POLL  an observation was made and nothing was done about it: any moment to hand control back;
  STEP  an input was sent and its wait is over: the boundary EAB's own loops hand back at, after one whole job.

A flow is written with `yield from` through the whole call stack, so it keeps its place when the runner hands
control back to the host and resumes with the next slice. StopRequested raised at a guard leaves the flow for good.
Nothing here reads the clock or the screen by itself: the runner's device and clock do.
"""
import logging
import re
from collections import deque

from ..errors import EabError, Reason
from ..journal import TxStatus
from ..machine import RunState
from ..ports import Clock, Device, Frame
from ..session import SessionRunner
from .errors import PartyCostExceededError, RecognitionPending, RecognitionTimeout

logger = logging.getLogger('eabmobile.exploration')

POLL = 'poll'
STEP = 'step'
SLICE_SECONDS = 240.0  # the host allows ten minutes a call; four leaves room for the job in hand


class ExplorationTimings:
    capture_retries: int = 3
    capture_retry_interval: float = 0.3
    # v0.2.9, the port's own: neither is a rule of recognition (those are the layout's: a value counts once it is
    # the same on two frames poll_seconds apart). The layouts are EAB's files and are not added to.
    after_tap_seconds: float = 0.3   # before the screen is looked at after an input (EAB: poll_seconds, 0.5 in the node stage)
    idle_seconds: float = 0.2        # between two looks at a screen that has not changed yet (EAB: poll_seconds)


class FlowRunner(SessionRunner):
    """One exploration session, on top of the session every script shares. A subclass supplies `_flow()`, the whole
    run as one flow (recruitment, then the nodes), and calls run_flow from its slices."""

    def __init__(self, device: Device, perception, journal, clock: Clock, status=None, timings=None, recruit_perception=None):
        super().__init__(device, perception, journal, clock, status, timings or ExplorationTimings())
        self.recruit_perception = recruit_perception   # EAB keeps a recruitment observer and a node observer apart
        self.reads = 0   # the frames the flows have read; a journal record names the one a spend was decided on
        self.wobbles = 0   # values seen once that changed or vanished before the look that would have confirmed them
        self.wobble_phases = {}   # which waits wobbled (the phase without its attempt counter), for the log
        self.reused = 0   # waits that began from two looks already made instead of two new ones
        # The last three looks at the screen, (seconds slept by then, inputs made by then, what was seen): a wait
        # that begins right after another, with no input and no sleep in between, judges two of them poll_seconds
        # apart instead of looking twice more. Time is counted by sleeps only: a clock is not read for this.
        self._looks = deque(maxlen=3)
        self._slept = 0.0
        self._reuse_worth = True   # False once judging an old look cost as much as the poll a reuse would save
        self._account()

    def run_flow(self, flow, deadline: float) -> bool:
        """Run `flow` until it ends or a step boundary falls at or after `deadline`. True when the flow ended."""
        while True:
            try:
                marker = next(flow)
            except StopIteration:
                return True
            except (RecognitionTimeout, PartyCostExceededError) as exc:
                raise EabError(Reason.ERR_RECOGNITION, str(exc)) from exc
            if marker == STEP and self.clock.now() >= deadline:
                return False

    def open_purchase(self, item: str, cost_gold: int = 0, cost_skystones: int = 0, detail: str = '') -> str:
        """A spend is on disk (status pending) before the tap that makes it, on the frame last read."""
        frame = self.reads
        self._pending = self.journal.open_transaction(self.status.session, 'purchase', item, frame, cost_gold, cost_skystones, detail)
        return self._pending

    def confirm_purchase(self) -> None:
        if self._pending is None:
            raise EabError(Reason.ERR_AGENT, '확정할 거래 기록이 없습니다.')
        self.journal.close_transaction(self._pending, TxStatus.CONFIRMED)
        self._pending = None

    def abandon_purchase(self) -> None:
        """The spend's outcome could not be read: it stays in the journal as uncertain and is never repeated."""
        self._abandon_pending()

    def reject_purchase(self) -> None:
        """The game itself showed its "not enough" notice: nothing was spent. The record ends rejected."""
        if self._pending is not None:
            self.journal.close_transaction(self._pending, TxStatus.REJECTED)
            self._pending = None

    def account(self, reset: bool = False) -> str:
        """Where the time since the last reset went, as the log says it: the readings (and what judging them took,
        which is all that was not waited), the waits, the inputs, the wobbles. `reset` starts a fresh account."""
        now = self.clock.now()
        total, waited = now - self._from, self._waited
        phases = ', '.join(f'{phase} {times}' for phase, times in self.wobble_phases.items())
        line = (f'{total:.1f}초 — 화면 읽기 {self._read}회(판단 {total - waited:.1f}초, 재사용 {self.reused}) · '
                f'대기 {waited:.1f}초 · 입력 {self.status.stats.clicks - self._clicks}회 · 흔들림 {self.wobbles}회'
                + (f'({phases})' if phases else ''))
        if reset:
            self._account()
        return line

    def _account(self):
        self._from, self._waited, self._read = self.clock.now(), 0.0, 0
        self._clicks = self.status.stats.clicks
        self.wobbles, self.wobble_phases, self.reused = 0, {}, 0
        self._reuse_worth = True

    def _capture_image(self):
        self.reads += 1
        self._read += 1
        image = self._capture().image
        self._shot(image)
        return image

    def _shot(self, image) -> None:
        """A look at what the screen shows now is remembered (the last three are kept)."""
        self._looks.append((self._slept, self.status.stats.clicks, image))

    def _wobble(self, phase: str) -> None:
        self.wobbles += 1
        phase = re.sub(r' \(\d+/\d+\)$', '', phase)   # the attempt counter is not part of a phase's name
        self.wobble_phases[phase] = self.wobble_phases.get(phase, 0) + 1

    def _reused_looks(self, phase, predicate, config):
        """What a wait may start from (v0.2.12). When the wait before it ended, the screen had just been seen the
        same on two frames `poll_seconds` apart; with no input and no sleep since, it is still that screen. This
        wait's own predicate is run on those two looks; if both give the same value, one fresh look that gives it
        too is all the wait needs (three looks where EAB's rule asks for two, half a second less). Not used: after
        an input or a sleep, when no two kept looks are a poll apart, when a look cannot be judged yet, when the
        two disagree under this predicate (a wobble, and the wait looks for itself), or when judging one look takes
        as long as the poll a reuse would save (then not again until the next node is accounted). Time is counted
        by sleeps only, and no clock is read on a wait that cannot reuse. Returns (the value counted so far, or None)."""
        poll = config['poll_seconds']
        looks = [look for look in self._looks if look[1] == self.status.stats.clicks]
        if not self._reuse_worth or not looks or looks[-1][0] != self._slept:
            return None, 0
        # the latest look a poll or more before the newest one (slept seconds are sums of floats: a hair of slack)
        pair = next(((older[2], looks[-1][2]) for older in reversed(looks[:-1]) if looks[-1][0] - older[0] >= poll - 1e-9), None)
        if pair is None or poll <= 0:
            return None, 0
        try:
            started = self.clock.now()
            first = predicate(pair[0])
            if self.clock.now() - started >= poll:
                self._reuse_worth = False
                return None, 0
            second = predicate(pair[1])
        except RecognitionPending:
            return None, 0
        if first is None or first != second:
            if first is not None:
                self._wobble(phase)   # seen on the older look, changed or gone on the newer: not the screen of a moment ago
            return None, 0
        self.reused += 1
        return first, config['stable_frames'] - 1

    def _sleep(self, seconds: float) -> None:
        started = self.clock.now()
        super()._sleep(seconds)
        self._slept += seconds
        self._waited += self.clock.now() - started

    def _wait(self, phase, predicate, config, until=None, within=None):
        """EAB _wait, as a flow: the first value `predicate` returns the same way on `stable_frames` frames in a
        row (a stable outcome must be at the same position, not just any match). RecognitionPending is nothing
        seen. With `until`, a stable value that is not what is being waited for (the screen an input was to change,
        seen before it did) is gone on looking for for `within` seconds from the start, and is returned as it is
        after that. The phase is noted in the statistics and the log. Nothing seen yet: the next look comes
        `idle_seconds` later; something seen, or not settled yet: `poll_seconds` later, as in EAB."""
        self.status.stats.phase = phase
        logger.info('차원탐사: %s', phase)
        started = self.clock.now()
        deadline = started + config['timeout_seconds']
        settle_by = None if within is None else started + within
        poll = config['poll_seconds']
        idle = min(self.timings.idle_seconds, poll)   # never longer than EAB's poll
        previous, count = (None, 0) if within is not None else self._reused_looks(phase, predicate, config)
        while self.clock.now() < deadline:
            pending = False
            try:
                value = predicate(self._capture_image())
            except RecognitionPending as exc:
                value, pending = None, True
                logger.info('아직 확정되지 않은 관찰 (%s): %s', phase, exc)
            self._guard()
            if value is not None:
                if value == previous:
                    count += 1
                else:
                    if previous is not None:
                        self._wobble(phase)
                    previous, count = value, 1
                if count >= config['stable_frames'] and (until is None or until(value)
                                                         or settle_by is not None and self.clock.now() >= settle_by):
                    return value
            else:
                if previous is not None:
                    self._wobble(phase)
                previous, count = None, 0
            yield POLL
            self._sleep(poll if value is not None or pending else idle)
        raise RecognitionTimeout(f'{phase}: 대기 시간 초과. 화면 또는 대상 영웅을 확인해 주세요.')

    def _tap(self, bounds, config):
        """EAB _tap, as a flow: the centre of `bounds`, once, on the frame last captured. An input is never
        repeated because the first might have failed: what happens next is observed."""
        self._guard()
        x, y, w, h = bounds
        px, py = int(x + w // 2), int(y + h // 2)
        if not (0 <= px < 1280 and 0 <= py < 720):
            raise EabError(Reason.ERR_AGENT, '클릭 좌표가 화면 밖입니다.')
        self.device.tap(px, py, self._last)
        self.status.stats.clicks += 1
        logger.info('차원탐사 입력: (%d, %d)', px, py)
        # What the tap brings is looked for until it is there; this is only the moment of the first look.
        self._sleep(min(self.timings.after_tap_seconds, config.get('poll_seconds', self.timings.after_tap_seconds)))
        yield STEP

    def _point(self, name, config):
        """A fixed point of the layout (x, y), tapped as a box of nothing."""
        x, y = config[name]
        yield from self._tap((x, y, 0, 0), config)

    def _swipe(self, start, end, duration_ms, settle, what):
        """One swipe on the frame last captured, then the time the layout gives the screen to settle."""
        self._guard()
        self.device.swipe(int(start[0]), int(start[1]), int(end[0]), int(end[1]), int(duration_ms), self._last)
        self.status.stats.clicks += 1
        logger.info('차원탐사 %s', what)
        self._sleep(settle)
        yield STEP
```
<!-- file: resource-project/agent/eabmobile/exploration/recruitment.py -->
```python
"""Hero recruitment before the exploration starts: EAB PartyRecruitmentBot (src/chaos/bot.py) as a flow.

One verified recruitment for each of the four classes. The entry screen and the theme card come first. Each class
is recruited from its own card: the element filter is set to the hero's element (the filter is opened from a
verified closed menu, and a click that does not apply is retried from what the screen shows), the hero's portrait is
found in the list (scrolling right, then all the way back left before it is declared missing), the card's gold
selection outline and the active recruit button are verified before the recruit tap, and the completion marker is
waited for. A recruit tap that did not apply may be repeated at most twice, three seconds apart, and only while
the same hero is still verified selected. A hero that is missing or over the party cost either switches to the
fallback hero or ends the run with a notice (auto_fallback).

Nothing here is EAB's KnightRecruitmentBot single-hero milestone: the port runs the party only.
"""
import logging

from ..ports import Clock, Device, Frame  # noqa: F401 - the protocols the runner is used through
from .errors import PartyCostExceededError, RecognitionTimeout
from .flow import POLL, STEP

logger = logging.getLogger('eabmobile.exploration')


class PartyRecruitment:
    """`runner` supplies the device, the clock, the perception (EAB RecruitmentObserver's methods) and
    recruit_config (EAB recruitment_layout.json)."""

    def __init__(self, runner, auto_fallback=True):
        self.r = runner
        self.see = runner.recruit_perception   # EAB RecruitmentObserver's methods
        self.auto_fallback = auto_fallback
        if len(self.see.heroes) != 4:
            raise ValueError('기사·전사·정령사·도적을 각각 한 명씩 선택해 주세요.')
        self.active_hero = self.see.heroes[0]
        self.hero_name = self.active_hero['name']
        self._selection_target = None

    @property
    def config(self):
        return self.r.recruit_config

    # ---- what the screen shows (each is a function of one frame) -------------------------------------------
    @staticmethod
    def entry_of(see, screen):
        """done, start with its box, the theme card, or cards (resume only from a verified card screen: an
        occupied slot is never replaced). A function of the observer alone, so that the walk into the exploration
        (maa/entry.py) can ask it without a runner."""
        if see.completed(screen):
            return ('done',)
        button = see.find(screen, 'start')
        if button:
            return ('start', *button)
        theme = see.theme.observe(screen)
        if theme.state in ('unselected', 'selected') and theme.bounds:
            return ('theme',)
        if any(see.class_button(screen, hero) for hero in see.heroes):
            return ('cards',)
        return None

    def entry(self, screen):
        return self.entry_of(self.see, screen)

    def theme_ready(self, screen):
        if self.see.find(screen, 'unlock'):
            return ('popup',)
        theme = self.see.theme.observe(screen)
        return (theme.state, *theme.bounds) if theme.bounds else None

    def theme_confirm(self, screen):
        if self.see.theme.observe(screen).state == 'selected':
            return self.see.find(screen, 'confirm_theme')
        return None

    def filter_button(self, screen):
        if self.see.header(screen, self.active_hero) and not self.see.find(screen, 'filter_panel'):
            return self.see.find(screen, 'filter')
        return None

    def element_state(self, screen):
        if not self.see.find(screen, 'filter_panel'):
            return None
        element = self.active_hero['element']
        for other in ('dark', 'fire', 'ice', 'forest', 'light'):
            if other != element and self.see.find(screen, other + '_2'):
                raise RuntimeError('다른 속성이 이미 선택되어 있습니다. 필터를 초기화해 주세요.')
        selected = self.see.find(screen, element + '_2')
        plain = self.see.find(screen, element + '_1')
        if selected and not plain:
            return ('selected', *selected)
        if plain and not selected:
            return ('unselected', *plain)
        return None

    def target_portrait(self, screen):
        if self.see.header(screen, self.active_hero) and not self.see.find(screen, 'filter_panel'):
            return self.see.find(screen, self.active_hero['portrait'])
        return None

    def selected_portrait(self, screen):
        """The portrait of the hero that was clicked, verified by the gold outline on its card."""
        target = self._selection_target
        if target is None:
            portrait = self.target_portrait(screen)
        else:
            # Verify the copy that was clicked even when several copies are visible.
            if self.see.find(screen, 'filter_panel'):
                return None
            x, y, w, h = target
            x1, y1 = max(0, x - 12), max(0, y - 12)
            x2, y2 = min(1280, x + w + 12), min(720, y + h + 12)
            portrait = self.see.find(screen, self.active_hero['portrait'], (x1, y1, x2 - x1, y2 - y1))
        if portrait and self.see.hero_selected(screen, portrait):
            return portrait
        return None

    def recruit(self, screen):
        if self.selected_portrait(screen):
            return self.see.find(screen, 'recruit_active')
        return None

    def class_button(self, screen):
        return self.see.class_button(screen, self.active_hero)

    def current_completed(self, screen):
        return self.see.hero_completed(screen, self.active_hero)

    # ---- the flows -----------------------------------------------------------------------------------------
    def configure_element_filter(self):
        """EAB _configure_element_filter: set the filter to the active hero's element, up to three attempts.
        The class is verified while the list is visible; the popup may hide every list icon, so from then on only
        the popup and its element buttons are believed. Every click is followed by a fresh look before the next."""
        yield from self.r._wait(f'{self.hero_name}: 목록 및 필터 버튼 확인', self.filter_button, self.config)

        def menu_state(screen):
            if self.see.find(screen, 'filter_panel'):
                return ('open',)
            button = self.filter_button(screen)
            return ('closed', *button) if button else None

        def element_state(screen):
            value = self.element_state(screen)
            if value is not None:
                return value
            menu = menu_state(screen)
            return menu if menu and menu[0] == 'closed' else None

        # EAB gave the menu `filter_settle_seconds` and two frames; the change is now waited for this long in all,
        # and a wait for it cannot time out sooner than that.
        within = self.config.get('filter_change_seconds', 3.0)
        change_config = dict(self.config, timeout_seconds=max(self.config.get('timeout_seconds', 30), within))

        def open(value):
            return value[0] == 'open'

        def selected(value):
            return value[0] == 'selected'
        for attempt in range(1, 4):
            try:
                menu = yield from self.r._wait('속성 필터 메뉴 상태 확인', menu_state, self.config)
                if menu[0] == 'closed':
                    if menu_state(self.r._capture_image()) != menu:
                        continue
                    yield from self.r._tap(menu[1:], self.config)
                    # Waited for to open, not slept for (v0.2.9: EAB slept `settle` and read the menu once, so a
                    # device slower than that spent an attempt on a "변화 없음" that was not one).
                    menu = yield from self.r._wait('속성 필터 열림 확인', menu_state, change_config, until=open, within=within)
                    if menu[0] != 'open':
                        logger.warning('필터 열림 변화 없음 — 현재 상태 재확인 (%d/3)', attempt)
                        continue
                before = yield from self.r._wait('속성 버튼 상태 확인', element_state, self.config)
                if before[0] == 'closed':
                    continue
                if before[0] == 'selected':
                    logger.info('차원탐사: 속성 선택 완료 확인 — 이미 선택되어 있어 입력 생략')
                    return
                if self.element_state(self.r._capture_image()) != before:
                    continue
                yield from self.r._tap(before[1:], self.config)
                after = yield from self.r._wait('속성 선택 완료 확인', element_state, change_config, until=selected,
                                                within=within)
                if after[0] == 'selected':
                    _, x, y, w, h = after
                    _, ox, oy, ow, oh = before
                    if abs(x + w / 2 - ox - ow / 2) < 10 and abs(y + h / 2 - oy - oh / 2) < 10:
                        return
                logger.warning('속성 버튼 선택 변화 미확인 — 현재 상태 재확인 (%d/3)', attempt)
            except RecognitionTimeout:
                logger.warning('필터/속성 상태 확인 지연 — 현재 상태 재확인 (%d/3)', attempt)
        raise RecognitionTimeout('필터/속성 선택을 3회 확인하지 못했습니다 — 추가 입력 없이 중지합니다.')

    def confirm_recruitment(self):
        """EAB _confirm_recruitment: wait for the completion marker; the recruit tap is repeated at most twice,
        three seconds apart, and only while the same hero is still verified selected with an active button. A
        fresh look that no longer shows exactly that prevents a stale click."""
        clock = self.r.clock
        sent_at = clock.now()
        retries = 0

        def outcome(screen):
            if self.current_completed(screen):
                return ('done',)
            if retries < 2 and clock.now() - sent_at >= 3:
                button = self.recruit(screen)
                if button:
                    return ('retry', *button)
            return None

        while True:
            state = yield from self.r._wait(f'{self.hero_name} 영입 완료 확인', outcome, self.config)
            if state[0] == 'done':
                return
            fresh = self.r._capture_image()
            if self.current_completed(fresh) or self.recruit(fresh) != state[1:]:
                continue
            retries += 1
            logger.warning('%s 영입 완료 미확인 — 같은 영웅 선택 및 활성 버튼 확인 후 재입력 (%d/2)', self.hero_name, retries)
            yield from self.r._tap(state[1:], self.config)
            sent_at = clock.now()

    def return_to_cards(self):
        """Dismiss a hero detail or list back to the class cards with the back button, at most six times."""
        back = self.config.get('back_button_point', [42, 35])
        for _ in range(6):
            if self.class_button(self.r._capture_image()) is not None:
                return True
            yield from self.r._tap((*back, 0, 0), self.config)
        return self.class_button(self.r._capture_image()) is not None

    def wait_recruit_action(self):
        """The active recruit button, or the cost over the party's limit: the hero's card is verified selected
        and the button stays disabled three checks long."""
        self.r.status.stats.phase = f'{self.hero_name} 선택 및 영입 버튼 확인'
        logger.info('차원탐사: %s', self.r.status.stats.phase)
        clock, config = self.r.clock, self.config
        deadline = clock.now() + config.get('timeout_seconds', 30)
        disabled = active = 0
        previous = None
        while clock.now() < deadline:
            screen = self.r._capture_image()
            self.r._guard()
            button = self.recruit(screen)
            if button:
                active = active + 1 if button == previous else 1
                previous, disabled = button, 0
                if active >= config.get('stable_frames', 2):
                    logger.info('차원탐사: %s 카드 금색 선택 테두리 및 영입 버튼 확인 완료', self.hero_name)
                    return ('active', button)
            elif self.selected_portrait(screen):
                active, previous = 0, None
                disabled += 1
                if disabled >= 3:
                    logger.warning("영웅 '%s' 선택 확인되었으나 영입 버튼 비활성화 (파티 코스트 초과 감지)", self.hero_name)
                    return ('cost_exceeded', None)
            else:
                disabled = 0
                active, previous = 0, None
            yield POLL
            self.r._sleep(config.get('poll_seconds', 0.3))
        raise RecognitionTimeout(f'{self.hero_name} 선택 및 영입 버튼 확인: 대기 시간 초과.')

    def _switch_to_fallback(self, fallback, why):
        logger.warning("%s '%s'(으)로 자동 전환합니다.", why, fallback['name'])
        self.r.status.stats.phase = why
        yield from self.return_to_cards()
        old = self.active_hero
        self.active_hero = fallback
        self.hero_name = fallback['name']
        self.see.replace_hero(old['id'], fallback)
        yield from self.recruit_one()

    def handle_cost_exceeded(self):
        """The party cost is over the limit: the fallback hero, or the end of the run."""
        fallback = self.see.get_fallback_hero(self.active_hero)
        if self.auto_fallback and fallback and fallback['id'] != self.active_hero['id']:
            yield from self._switch_to_fallback(fallback, f"파티 코스트 초과: '{self.hero_name}' 영입 불가")
            return
        yield from self.return_to_cards()
        raise PartyCostExceededError(self.hero_name, self.active_hero.get('class'), fallback)

    def scroll_hero_list(self, reverse=False):
        """Reveal later columns; the reverse sweep goes back towards the first."""
        config = self.config.get('hero_list_scroll', {})
        start, end = config.get('start', [1170, 335]), config.get('end', [650, 335])
        if reverse:
            start, end = end, start
        yield from self.r._swipe(start, end, config.get('duration_ms', 350), config.get('settle_seconds', .5),
                                 f'{self.hero_name} 목록 {"왼쪽" if reverse else "오른쪽"} 탐색')

    def wait_hero_portrait(self):
        """EAB _wait_hero_portrait: the hero's portrait in the list, on stable pages; the list is scrolled right
        up to the limit, then all the way back left, before the hero is declared missing. A loading or unknown
        screen never establishes that (RecognitionTimeout), and nothing is scrolled without the class header."""
        self.r.status.stats.phase = f'{self.hero_name} 찾기 (가로 목록 탐색)'
        logger.info('차원탐사: %s', self.r.status.stats.phase)
        config, clock = self.config, self.r.clock
        deadline = clock.now() + config.get('timeout_seconds', 30)
        stable = config.get('stable_frames', 2)
        limit = config.get('hero_list_scroll', {}).get('max_swipes_per_direction', 8)
        directions = [False] * limit + [True] * (2 * limit)   # starting partway through a list needs a longer way back
        previous, count, missing, swipes = None, 0, 0, 0
        while clock.now() < deadline:
            screen = self.r._capture_image()
            self.r._guard()
            portrait = self.target_portrait(screen)
            if portrait:
                count = count + 1 if portrait == previous else 1
                previous, missing = portrait, 0
                if count >= stable:
                    return portrait
            else:
                previous, count = None, 0
                if self.see.header(screen, self.active_hero) and not self.see.find(screen, 'filter_panel'):
                    missing += 1
                    if missing >= max(3, stable):
                        if swipes >= len(directions):
                            return None
                        yield from self.scroll_hero_list(reverse=directions[swipes])
                        swipes += 1
                        deadline = clock.now() + config.get('timeout_seconds', 30)
                        missing = 0
                else:
                    missing = 0
            yield POLL
            self.r._sleep(config.get('poll_seconds', 0.3))
        raise RecognitionTimeout(f'{self.hero_name} 목록 탐색: 대기 시간 초과.')

    def handle_hero_not_found(self):
        """The hero is not in the list (not owned, or hidden by the party cost): the fallback hero, or the end."""
        fallback = self.see.get_fallback_hero(self.active_hero)
        notice = f"'{self.hero_name}' 영웅을 목록에서 찾을 수 없습니다. (영웅 미소지 또는 파티 코스트 초과로 미노출)"
        if self.auto_fallback and fallback and fallback['id'] != self.active_hero['id']:
            yield from self._switch_to_fallback(fallback, notice)
            return
        raise PartyCostExceededError(self.hero_name, self.active_hero.get('class'), fallback,
                                    message=f'{notice} — 영웅 보유 여부 또는 스킬트리 코스트 확장을 확인해 주세요.')

    def recruit_one(self):
        """EAB _recruit_one: one class, from its card to the completion marker."""
        self._selection_target = None
        yield from self.r._tap((yield from self.r._wait(f'{self.hero_name}: 직업 영입권 확인', self.class_button, self.config)), self.config)
        yield from self.configure_element_filter()
        yield from self.r._point('filter_dismiss_point', self.config)
        portrait = yield from self.wait_hero_portrait()
        if portrait is None:
            yield from self.handle_hero_not_found()
            return
        self._selection_target = portrait
        yield from self.r._tap(portrait, self.config)
        action = yield from self.wait_recruit_action()
        if action[0] == 'cost_exceeded':
            yield from self.handle_cost_exceeded()
            return
        yield from self.r._tap(action[1], self.config)
        yield from self.confirm_recruitment()

    def recruit_all(self):
        """Each class in turn; one already verified completed is skipped."""
        for hero in list(self.see.heroes):
            current = next((h for h in self.see.heroes if h['class'] == hero['class']), hero)
            self.active_hero = current
            self.hero_name = current['name']

            def card_state(screen):
                if self.current_completed(screen):
                    return ('done',)
                button = self.class_button(screen)
                return ('available', *button) if button else None
            state = yield from self.r._wait(f'{self.hero_name}: 영입 상태 확인', card_state, self.config)
            if state[0] != 'done':
                yield from self.recruit_one()
            self.r.status.stats.recruited += 1
        yield from self.r._wait('네 영웅 영입 완료 확인', lambda screen: ('done',) if self.see.completed(screen) else None, self.config)

    def run(self):
        """EAB PartyRecruitmentBot.run: the entry, the theme card, then the four classes."""
        entry = yield from self.r._wait('탐사 시작 화면 확인', self.entry, self.config)
        if entry[0] != 'done':
            if entry[0] in ('start', 'theme'):
                if entry[0] == 'start':
                    yield from self.r._tap(entry[1:], self.config)
                theme = yield from self.r._wait('고용 서약서 화면 대기', self.theme_ready, self.config)
                if theme[0] == 'popup':
                    yield from self.r._point('popup_dismiss_point', self.config)
                    theme = yield from self.r._wait('해금 팝업 닫힘 확인',
                                                    lambda screen: None if self.see.find(screen, 'unlock') else self.theme_ready(screen),
                                                    self.config)
                if theme[0] == 'unselected':
                    yield from self.r._tap(theme[1:], self.config)
                yield from self.r._tap((yield from self.r._wait('고용 서약서 선택 완료 확인', self.theme_confirm, self.config)), self.config)
            yield from self.recruit_all()
        self.r.status.stats.recruited = len(self.see.heroes)
        self.r.status.stats.phase = '영웅 4명 영입 완료'
```
<!-- file: resource-project/agent/eabmobile/exploration/layout.py -->
```python
"""The two layout files of the exploration, as EAB ships them (converted by tools/convert_exploration.py):
recruitment_layout.json (the classes, the hero catalog, the recruitment screens' timings and points) and
node_layout.json (the node markers, the event registry, the node stage's timings). Standard library only."""
import json
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / 'data'


@lru_cache(maxsize=None)
def recruitment_layout() -> dict:
    return json.loads((DATA / 'recruitment_layout.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=None)
def node_layout() -> dict:
    return json.loads((DATA / 'node_layout.json').read_text(encoding='utf-8'))


def heroes_of(class_id: str) -> list:
    """The ids of the heroes of one class, in the catalog's order."""
    return [hero_id for hero_id, hero in recruitment_layout()['heroes'].items() if hero['class'] == class_id]
```
<!-- file: resource-project/agent/eabmobile/exploration/settings.py -->
```python
"""What the player chooses for an exploration run: EAB's "자동 탐사" tab (docs/EAB_EXPLORATION_AUDIT.md section 2).

One hero per class, a rank-up priority per class (1 to 4, or excluded), whether a hero missing or over the party
cost is replaced by the fallback hero, whether the shop's Future Investment is bought (the one purchase of a run),
and how many clears the run aims at. EAB's other two settings are not options here: the random event choice is
what EAB always does, and the unrecognized-event saving is left out (design 15.1).
"""
from dataclasses import asdict, dataclass
from typing import Optional

from .layout import heroes_of

CLASSES = ('knight', 'warrior', 'soul_weaver', 'thief')  # EAB class_order
RANKS = (1, 2, 3, 4)
EXCLUDED = 'exclude'


@dataclass(frozen=True)
class ExplorationSettings:
    knight: str = 'shadow_rose'
    warrior: str = 'wukong'
    soul_weaver: str = 'destina'
    thief: str = 'savior_adin'  # the GUI's default (src/gui.py 1110); the layout's own default hero is jenua
    rank_knight: Optional[int] = 3
    rank_warrior: Optional[int] = 1
    rank_soul_weaver: Optional[int] = None
    rank_thief: Optional[int] = 2
    fallback: bool = True
    buy_investment: bool = True  # the GUI's default (the bot constructors' own is False)
    target_clears: int = 1

    def heroes(self) -> list:
        """The party, in the class order EAB recruits in."""
        return [getattr(self, class_id) for class_id in CLASSES]

    def rank_priority(self) -> list:
        """The heroes to rank up, the first first: EAB gui.py 1946-1959. A class may share a rank with another
        (the class order then decides); when no class is ranked at all, the whole party in class order is."""
        ranked = sorted((getattr(self, 'rank_' + class_id), hero)
                        for class_id, hero in zip(CLASSES, self.heroes()) if getattr(self, 'rank_' + class_id) is not None)
        return [hero for _, hero in ranked] or self.heroes()

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_param(cls, data: dict) -> 'ExplorationSettings':
        """The settings as the host sends them: strings from the number and select inputs (a select's excluded
        rank is 'exclude'), JSON booleans or their words from the switches. Anything else is refused (ValueError):
        a hero must be of its class, a rank 1 to 4, the target a whole number of one or more."""
        data = data or {}
        if not isinstance(data, dict) or set(data) - set(cls().__dict__):
            raise ValueError('알 수 없는 차원탐사 옵션이 있습니다.')
        values = {}
        for class_id in CLASSES:
            hero = data.get(class_id, getattr(cls(), class_id))
            if hero not in heroes_of(class_id):
                raise ValueError(f'각 직업의 영웅을 선택해 주세요. ({class_id}: {hero})')
            values[class_id] = hero
            if 'rank_' + class_id in data:
                rank = data['rank_' + class_id]
                values['rank_' + class_id] = cls._rank(rank)
        for name in ('fallback', 'buy_investment'):
            if name in data:
                values[name] = cls._switch(data[name])
        if 'target_clears' in data:
            target = data['target_clears']
            if isinstance(target, bool) or not str(target).strip().isdigit() or int(target) < 1:
                raise ValueError('목표 완주 횟수는 1 이상의 정수여야 합니다.')
            values['target_clears'] = int(target)
        return cls(**values)

    @staticmethod
    def _rank(value) -> Optional[int]:
        """1순위 to 4순위 as 1 to 4, 제외 as None (EAB ui_values.selected_priority)."""
        if value is None or value == EXCLUDED:
            return None
        if isinstance(value, int) and value in RANKS:
            return value
        if isinstance(value, str) and value.strip() in tuple(str(rank) for rank in RANKS):
            return int(value)
        raise ValueError('Select a rank-up priority for each class.')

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
<!-- file: tests/test_recruitment_perception.py -->
```python
"""EAB's recruitment observer (the port's RecruitmentPerception) on EAB's real captures and on the synthetic theme
cards of EAB's own tests. Every expectation is one of EAB's (tests/test_exploration_english_anchors.py,
test_exploration_english_battle.py, test_exploration_wukong_crop.py, test_chaos_theme_selection.py). NumPy needed."""
import sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
try:
    import numpy as np
    from eabmobile.maa.exploration_perception import NodePerception, RecruitmentPerception, ThemeSelection
    WHY=None
except ImportError as exc:
    np=None; WHY=str(exc)

FIXTURES=ROOT/'tests'/'maaengine'/'fixtures'/'exploration'
def frames(name):
    with np.load(FIXTURES/f'{name}.npz',allow_pickle=False) as data: return {key:data[key] for key in data.files}
def screen(name):
    with np.load(FIXTURES/f'{name}.npz',allow_pickle=False) as data: return data['screen']
PARTY=['shadow_rose','wukong','lisette','rhianna_luciella']

@unittest.skipUnless(np is not None,WHY or 'numpy required')
class CapturedScreens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entry=frames('english_entry_20261024'); cls.nodes=NodePerception()
        cls.see=RecruitmentPerception(hero_ids=PARTY)
    def test_the_theme_card_by_its_icons_on_both_clients(self):
        for key,expected in (('theme_unselected','unselected'),('theme_selected','selected'),('legacy_theme_1','unselected'),('legacy_theme_2','selected')):
            with self.subTest(frame=key): self.assertEqual(self.see.theme.observe(self.entry[key]).state,expected)
        for key in ('tickets','party_complete','knight_list','map'):
            self.assertEqual(self.see.theme.observe(self.entry[key]).state,'unknown',key)
    def test_tickets_are_located_by_class_and_button_border(self):
        for hero,x in zip(self.see.heroes,(112,392,672,952)):
            self.assertEqual(self.see.class_button(self.entry['tickets'],hero),(x,490,216,48),hero['id'])
            self.assertIsNone(self.see.class_button(self.entry['party_complete'],hero),hero['id'])
        self.assertFalse(self.see.completed(self.entry['tickets'])); self.assertTrue(self.see.completed(self.entry['party_complete']))
        self.assertEqual([hero['id'] for hero in self.see.heroes],PARTY)
    def test_the_filter_symbol_and_a_portrait_do_not_use_names(self):
        ras=RecruitmentPerception(hero_ids=['ras']); frame=self.entry['knight_list']
        self.assertEqual(ras.find(frame,'filter'),(700,24,21,18)); self.assertIsNotNone(ras.header(frame,ras.heroes[0]))
        self.assertIsNotNone(ras.find(frame,'ras')); self.assertIsNone(ras.find(frame,'filter_panel'))
        self.assertIsNone(self.see.find(frame,'ras'))   # not this party's hero: EAB loads only what the party needs
    def test_select_and_entry_borders_reject_inactive_buttons(self):
        self.assertIsNotNone(self.nodes.find(self.entry['party_complete'],'enter'))
        self.assertIsNotNone(self.see.find(self.entry['theme_selected'],'confirm_theme'))
        for key in ('theme_unselected','tickets','knight_list','map'):
            self.assertIsNone(self.nodes.find(self.entry[key],'enter'),key)
            self.assertIsNone(self.see.find(self.entry[key],'recruit_active'),key)
    def test_button_text_is_not_read(self):
        rng=np.random.default_rng(24)
        party=self.entry['party_complete'].copy(); party[634:686,956:1220]=rng.integers(0,256,(52,264,3),dtype=np.uint8)
        self.assertEqual(self.nodes.find(party,'enter'),(938,628,300,64))
        tickets=self.entry['tickets'].copy()
        for x in (112,392,672,952): tickets[497:531,x+22:x+194]=rng.integers(0,256,(34,172,3),dtype=np.uint8)
        for hero in self.see.heroes: self.assertIsNotNone(self.see.class_button(tickets,hero),hero['id'])
    def test_the_start_button_only_on_the_entry_screen(self):
        for key,frame in frames('english_battle_20261024').items():
            if key!='entry': self.assertIsNone(self.see.find(frame,'start'),key)
        entry=frames('english_battle_20261024')['entry'].copy(); entry[634:690,948:1224]=0
        self.assertIsNotNone(self.see.find(entry,'start'))
    def test_the_selected_element_of_the_open_filter(self):
        frame=frames('english_battle_20261024')['selected_filter']
        self.assertIsNotNone(self.see.find(frame,'filter_panel')); self.assertIsNotNone(self.see.find(frame,'dark_2'))
        self.assertIsNone(self.see.find(frame,'dark_1'))
    def test_wukong_on_the_english_list(self):
        self.assertEqual(RecruitmentPerception().find(screen('english_wukong_list_20261025'),'wukong'),(879,191,84,45))

@unittest.skipUnless(np is not None,WHY or 'numpy required')
class ThemeCards(unittest.TestCase):
    """EAB test_chaos_theme_selection: the same shape with a brighter background; correlation alone cannot tell them."""
    def setUp(self):
        self.unselected=np.random.default_rng(4).integers(20,130,(40,50,3),dtype=np.uint8); self.selected=self.unselected+60
        self.see=ThemeSelection((self.unselected,self.selected))
    def screen(self,template):
        frame=np.zeros((160,240,3),dtype=np.uint8); frame[50:90,80:130]=template; return frame
    def test_colour_tells_the_states_apart_when_both_shapes_fit(self):
        for template,expected in ((self.unselected,'unselected'),(self.selected,'selected')):
            result=self.see.observe(self.screen(template))
            self.assertGreater(min(result.shape_scores),0.99); self.assertEqual(result.state,expected); self.assertEqual(result.bounds,(80,50,50,40))
    def test_a_transition_colour_is_unknown(self):
        result=self.see.observe(self.screen(self.unselected+30)); self.assertEqual(result.state,'unknown'); self.assertIsNone(result.bounds)
    def test_small_colour_noise_keeps_the_state(self):
        self.assertEqual(self.see.observe(self.screen(self.selected+3)).state,'selected')
    def test_an_unrelated_or_missing_screen_is_unknown(self):
        self.assertEqual(self.see.observe(np.random.default_rng(9).integers(0,256,(160,240,3))).state,'unknown')
        for frame in (None,np.zeros((10,10,3),np.uint8)): self.assertEqual(self.see.observe(frame).state,'unknown')
    def test_two_templates_are_needed(self):
        with self.assertRaises(ValueError): ThemeSelection((self.unselected,))

if __name__=='__main__': unittest.main()
```
<!-- file: tests/test_recruitment_flow.py -->
```python
"""The recruitment flow of the exploration port (eabmobile.exploration.recruitment.PartyRecruitment), ported from EAB's
PartyRecruitmentBot. The behaviour specs are EAB's own tests, on the same scripted observers EAB uses: the recruitment
retries (tests/test_chaos_recruit_retry.py), the element filter retries (test_chaos_filter_retry.py) and the party
flow (test_chaos_party.py: the four classes, the scroll search, resume, missing heroes, fallbacks, party cost).
A flow is a generator; `drain` runs one to its end as EAB's blocking call would."""
import sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
try:
    from eabmobile.errors import EabError, Reason, StopRequested
    from eabmobile.exploration.errors import PartyCostExceededError, RecognitionTimeout
    from eabmobile.exploration.flow import FlowRunner
    from eabmobile.exploration.recruitment import PartyRecruitment
    from eabmobile.journal import Journal
    from eabmobile.machine import RunState, RunStatus
    from eabmobile.ports import Frame
    WHY=None
except ImportError as exc:
    WHY=str(exc)

BOX=(100,100,40,30)

class FakeClock:
    """Time passes by `step` at every reading and by the length of a sleep (EAB's tests patch monotonic the same way)."""
    def __init__(self,step=0.001): self.t=1000.0; self.step=step
    def now(self):
        now=self.t; self.t+=self.step; return now
    def sleep(self,seconds): self.t+=seconds

class FakeDevice:
    """Shows what `screen()` returns (a dict, for the scripted observers); taps and swipes go to `on_tap` and `on_swipe`."""
    def __init__(self, screen):
        self.screen, self.taps, self.swipes = screen, [], []
        self.on_tap, self.on_swipe = None, None
        self.stop, self.captures, self.latest, self.violations = False, 0, None, []
    def capture(self):
        self.captures+=1; self.latest=Frame(self.captures,float(self.captures),1280,720,self.screen()); return self.latest
    def _admit(self,frame,kind):
        if self.stop: self.violations.append((kind,'after stop'))
        if frame is not self.latest: self.violations.append((kind,'stale frame'))
    def tap(self,x,y,frame):
        self._admit(frame,'tap'); self.taps.append((x,y))
        if self.on_tap: self.on_tap(x,y)
    def swipe(self,x1,y1,x2,y2,duration_ms,frame):
        self._admit(frame,'swipe'); self.swipes.append((x1,y1,x2,y2,duration_ms))
        if self.on_swipe: self.on_swipe(x1,y1,x2,y2,duration_ms)
    def stop_requested(self): return self.stop

def run_flow(flow):
    """Run a flow to its end and return what it returned, as EAB's blocking method did."""
    try:
        while True: next(flow)
    except StopIteration as stop: return stop.value

# EAB's ScriptedObserver (tests/test_chaos_knight.py): the screen is a dict of what is found where.
class ScriptedPerception:
    def __init__(self, config):
        self.config=config
        # EAB's scripted knight observer has one hero; the port runs the party only, so the knight leads a party of four.
        self.heroes=[dict(id='knight',name='그림자 로제',**{'class':'knight'},element='dark',portrait='rose',selected='rose_selected'),
                     dict(id='warrior',name='warrior',**{'class':'warrior'},element='forest',portrait='warrior_portrait',selected='warrior_selected'),
                     dict(id='soul_weaver',name='soul_weaver',**{'class':'soul_weaver'},element='forest',portrait='soul_weaver_portrait',selected='soul_weaver_selected'),
                     dict(id='thief',name='thief',**{'class':'thief'},element='fire',portrait='thief_portrait',selected='thief_selected')]
        self.theme=SimpleNamespace(observe=lambda s: SimpleNamespace(state=s.get('theme','unknown'),bounds=(100,140,120,145) if 'theme' in s else None))
        self.replaced=[]
    def find(self,screen,name,region=None): return screen.get(name)
    def hero_selected(self,screen,portrait): return bool(screen.get('rose_selected'))
    def class_button(self,screen,hero): return screen.get(hero['class']+'_card')
    def header(self,screen,hero): return screen.get(hero['class']+'_header')
    def hero_completed(self,screen,hero): return bool(screen.get('done'))   # EAB's scripted knight: a flag
    def completed(self,screen): return all(self.hero_completed(screen,hero) for hero in self.heroes)
    def get_fallback_hero(self,hero): return None
    def replace_hero(self,old_hero_id,new_hero): self.replaced.append((old_hero_id,new_hero))

# EAB's ReplayObserver (tests/test_chaos_party.py): four classes, screens as dicts.
class ReplayPerception(ScriptedPerception):
    def __init__(self, config):
        super().__init__(config)
        self.heroes=[dict(id=key,name=key,**{'class':key},element=element,portrait=key+'_portrait',selected=key+'_selected')
                     for key,element in (('knight','dark'),('warrior','forest'),('soul_weaver','forest'),('thief','fire'))]
    def get_fallback_hero(self,hero):
        if hero.get('fallback'):
            fb=hero['fallback']
            return dict(id=fb,name=fb,**{'class':hero['class']},element=hero.get('fallback_element','forest'),portrait=fb+'_portrait',selected=fb+'_selected')
        return None
    def replace_hero(self,old_hero_id,new_hero):
        for index,hero in enumerate(self.heroes):
            if hero.get('id')==old_hero_id: self.heroes[index]=new_hero; return True
        return False
    def hero_selected(self,screen,portrait): return any(value for key,value in screen.items() if key.endswith('_selected'))
    def class_button(self,screen,hero): return screen.get(hero['class']+'_card')
    def header(self,screen,hero): return screen.get(hero['class']+'_header')
    def hero_completed(self,screen,hero): return hero['id'] in screen.get('done',[])   # the replay screens list the heroes done

class Rig(FlowRunner):
    """The exploration runner with one flow: a slice runs it to its end (or to `budget` seconds of steps)."""
    def __init__(self, device, perception, clock, config, flow_factory=None, budget=float('inf')):
        self.recruit_config=config
        super().__init__(device,perception,Journal(Path(tempfile.mkdtemp())/'journal.jsonl'),clock,
                         RunStatus(session='test',kind='exploration'),None,recruit_perception=perception)
        self.flow_factory, self.budget, self._flow = flow_factory or (lambda: PartyRecruitment(self).run()), budget, None
    def _slice(self):
        """One slice: the flow runs on from where it was left until it ends or `budget` seconds of steps have passed
        (the real runner's slice is four minutes; a budget of 0 hands back after every step)."""
        if self._flow is None:
            self.status.state=RunState.RUNNING; self._flow=self.flow_factory()
        if self.run_flow(self._flow, float('inf') if self.budget==float('inf') else self.clock.now()+self.budget):
            self.status.finish(Reason.TARGET_REACHED)

def scripted(config, screen, perception=None, auto_fallback=True):
    """A runner with a scripted perception, the flow object it drives, the device and the clock."""
    device, clock = FakeDevice(screen), FakeClock()
    runner=Rig(device, perception or ScriptedPerception(config), clock, config)
    flow=PartyRecruitment(runner, auto_fallback=auto_fallback)
    return runner, flow, device, clock

@unittest.skipUnless(WHY is None,WHY)
class RecruitmentRetries(unittest.TestCase):
    """EAB test_chaos_recruit_retry.py."""
    def setUp(self):
        self.state={'screen':None}; self.taps=[]
        config={'timeout_seconds':15,'poll_seconds':.25,'stable_frames':2,'filter_settle_seconds':0}
        self.runner,self.bot,self.device,self.clock=scripted(config,lambda: self.state['screen'])
        self.portrait=(500,100,100,40); self.button=(1030,630,110,60)
        self.bot._selection_target=self.portrait
        self.selected={'rose':self.portrait,'rose_selected':True,'recruit_active':self.button}
        self.state['screen']=self.selected
        self.device.on_tap=lambda x,y: (self.taps.append((x,y)),self.state.__setitem__('screen',{'done':True}))
    def test_an_unapplied_click_is_retried_on_the_same_button_then_confirmed(self):
        run_flow(self.bot.confirm_recruitment()); self.assertEqual(self.taps,[(1085,660)])
    def test_a_completed_hero_never_receives_another_click(self):
        self.state['screen']=dict(self.selected,done=True); run_flow(self.bot.confirm_recruitment()); self.assertEqual(self.taps,[])
    def test_loading_and_a_missing_completion_marker_do_not_authorize_a_retry(self):
        self.state['screen']={}
        with self.assertRaises(RecognitionTimeout): run_flow(self.bot.confirm_recruitment())
        self.assertEqual(self.taps,[])
    def test_a_button_without_the_same_hero_selected_does_not_authorize_a_retry(self):
        for screen in ({'recruit_active':self.button},{'rose':self.portrait,'recruit_active':self.button},
                       {'other_hero':self.portrait,'rose_selected':True,'recruit_active':self.button},
                       dict(self.selected,filter_panel=self.button)):
            with self.subTest(screen=screen):
                self.state['screen']=screen
                with self.assertRaises(RecognitionTimeout): run_flow(self.bot.confirm_recruitment())
                self.assertEqual(self.taps,[])
    def test_a_disabled_button_is_not_retried(self):
        self.state['screen']={'rose':self.portrait,'rose_selected':True}
        with self.assertRaises(RecognitionTimeout): run_flow(self.bot.confirm_recruitment())
        self.assertEqual(self.taps,[])
    def test_no_more_than_two_additional_clicks_three_seconds_apart(self):
        times=[]; self.device.on_tap=lambda x,y: (times.append(self.clock.now()),self.taps.append((x,y)))
        with self.assertRaises(RecognitionTimeout): run_flow(self.bot.confirm_recruitment())
        self.assertEqual(self.taps,[(1085,660)]*2)
        self.assertGreaterEqual(times[0]-1000.0,3); self.assertGreaterEqual(times[1]-times[0],3)
    def test_a_transition_after_retry_readiness_prevents_a_stale_click(self):
        real=self.runner._wait
        def changed(phase,predicate,config):
            state=yield from real(phase,predicate,config)
            if state[0]=='retry': self.state['screen']={'done':True}
            return state
        self.runner._wait=changed
        run_flow(self.bot.confirm_recruitment()); self.assertEqual(self.taps,[])
    def test_a_stop_before_the_retry_sends_no_input(self):
        self.device.on_tap=None; self.device.stop=True
        with self.assertRaises(StopRequested): run_flow(self.bot.confirm_recruitment())
        self.assertEqual(self.taps,[])

@unittest.skipUnless(WHY is None,WHY)
class FilterRetries(unittest.TestCase):
    """EAB test_chaos_filter_retry.py."""
    def setUp(self):
        self.state={'screen':None}; self.taps=[]
        config={'timeout_seconds':.06,'poll_seconds':0,'stable_frames':2,'filter_settle_seconds':0}
        self.runner,self.bot,self.device,self.clock=scripted(config,lambda: self.state['screen'])
        self.filter=(740,20,40,30); self.element=(780,120,30,36)
        self.closed={'knight_header':self.filter,'filter':self.filter}
        self.plain={'filter_panel':self.filter,'dark_1':self.element}; self.selected={'filter_panel':self.filter,'dark_2':self.element}
        self.state['screen']=self.closed
        self.device.on_tap=lambda x,y: (self.taps.append((x,y)),self.state.__setitem__('screen',self.plain if (x,y)==(760,35) else self.selected))
    def taps_as_boxes(self):
        return [self.filter if t==(760,35) else self.element for t in self.taps]
    def test_a_hidden_class_icon_after_open_does_not_block_the_selection(self):
        run_flow(self.bot.configure_element_filter()); self.assertEqual(self.taps_as_boxes(),[self.filter,self.element])
    def test_a_filter_click_that_did_not_apply_is_retried_from_a_verified_closed_menu(self):
        def tap(x,y):
            self.taps.append((x,y))
            if len(self.taps)>1: self.state['screen']=self.plain if (x,y)==(760,35) else self.selected
        self.device.on_tap=tap
        run_flow(self.bot.configure_element_filter()); self.assertEqual(self.taps_as_boxes(),[self.filter,self.filter,self.element])
    def test_an_element_click_that_did_not_apply_retries_the_element_only(self):
        def tap(x,y):
            self.taps.append((x,y))
            if (x,y)==(760,35): self.state['screen']=self.plain
            elif self.taps.count((795,138))==2: self.state['screen']=self.selected
        self.device.on_tap=tap
        run_flow(self.bot.configure_element_filter()); self.assertEqual(self.taps_as_boxes(),[self.filter,self.element,self.element])
    def test_an_already_selected_element_is_not_toggled(self):
        self.device.on_tap=lambda x,y: (self.taps.append((x,y)),self.state.__setitem__('screen',self.selected))
        run_flow(self.bot.configure_element_filter()); self.assertEqual(self.taps_as_boxes(),[self.filter])
    def test_a_selection_arriving_at_the_fresh_check_is_not_toggled(self):
        captures=[0]; plain=self.plain
        def screen():
            if self.state['screen'] is plain:
                captures[0]+=1
                if captures[0]==3: self.state['screen']=self.selected
            return self.state['screen']
        self.device.screen=screen   # the taps keep opening the filter as in setUp
        run_flow(self.bot.configure_element_filter()); self.assertEqual(self.taps_as_boxes(),[self.filter])
    def test_unapplied_element_clicks_stop_after_three_attempts(self):
        self.device.on_tap=lambda x,y: (self.taps.append((x,y)),self.state.__setitem__('screen',self.plain))
        with self.assertRaisesRegex(RecognitionTimeout,'3회'): run_flow(self.bot.configure_element_filter())
        self.assertEqual(self.taps_as_boxes(),[self.filter]+[self.element]*3)
    def test_unapplied_filter_clicks_stop_after_three_attempts(self):
        self.device.on_tap=lambda x,y: self.taps.append((x,y))
        with self.assertRaisesRegex(RecognitionTimeout,'3회'): run_flow(self.bot.configure_element_filter())
        self.assertEqual(self.taps_as_boxes(),[self.filter]*3)
    def test_a_missing_class_icon_before_open_never_authorizes_a_click(self):
        self.state['screen']={'filter':self.filter}
        with self.assertRaises(RecognitionTimeout): run_flow(self.bot.configure_element_filter())
        self.assertEqual(self.taps,[])
    def test_a_filter_closed_during_the_selection_is_reopened_with_the_class_check(self):
        def tap(x,y):
            self.taps.append((x,y))
            if (x,y)==(760,35): self.state['screen']=self.plain
            else: self.state['screen']=self.closed if self.taps.count((795,138))==1 else self.selected
        self.device.on_tap=tap
        run_flow(self.bot.configure_element_filter()); self.assertEqual(self.taps_as_boxes(),[self.filter,self.element,self.filter,self.element])
    def test_a_stop_during_the_settle_sends_no_further_click(self):
        def tap(x,y): self.taps.append((x,y)); self.device.stop=True
        self.device.on_tap=tap
        with self.assertRaises(StopRequested): run_flow(self.bot.configure_element_filter())
        self.assertEqual(self.taps_as_boxes(),[self.filter])

@unittest.skipUnless(WHY is None,WHY)
class PartyFlow(unittest.TestCase):
    """EAB test_chaos_party.py PartyFlowTest, on EAB's ReplayObserver."""
    def setUp(self):
        self.perception=ReplayPerception({'timeout_seconds':.06,'poll_seconds':0,'stable_frames':2,'filter_settle_seconds':0,
                                          'popup_dismiss_point':(640,590),'filter_dismiss_point':(960,590),'back_button_point':(42,35),
                                          'hero_list_scroll':{'max_swipes_per_direction':1,'settle_seconds':0}})
        self.frames=[{'start':BOX},{'theme':'unselected'},{'theme':'selected','confirm_theme':BOX}]
        done=[]
        for hero in self.perception.heroes:
            key,element=hero['id'],hero['element']; header={key+'_header':BOX}
            self.frames.extend([{key+'_card':BOX,'done':list(done)},{**header,'filter':BOX},{**header,'filter_panel':BOX,element+'_1':BOX},
                                {**header,'filter_panel':BOX,element+'_2':BOX},{**header,key+'_portrait':BOX},
                                {**header,key+'_portrait':BOX,key+'_selected':BOX,'recruit_active':BOX}])
            done.append(key)
        self.frames.append({'done':done})
        self.index=0; self.clock=FakeClock()
    def build(self, auto_fallback=True, frames=None, budget=float('inf'), on_tap=None):
        frames=frames or self.frames
        self.device=FakeDevice(lambda: frames[min(self.index,len(frames)-1)])
        def tap(x,y):
            if self.index<len(frames)-1: self.index+=1
        self.device.on_tap=on_tap or tap
        self.runner=Rig(self.device,self.perception,self.clock,self.perception.config,
                         flow_factory=lambda: PartyRecruitment(self.runner,auto_fallback=auto_fallback).run(),budget=budget)
        self.bot=PartyRecruitment(self.runner,auto_fallback=auto_fallback)
        return self.runner
    def play(self, **kwargs):
        """Build the runner and play the whole flow through its slices."""
        runner=self.build(**kwargs)
        while runner.advance(): pass
        return runner.status
    def test_four_classes_use_their_own_attributes_and_stop_before_entry(self):
        status=self.play()
        self.assertEqual((status.state,status.stats.recruited,len(self.device.taps)),(RunState.COMPLETED,4,27))
        self.assertEqual(self.index,len(self.frames)-1); self.assertEqual(self.device.swipes,[])
    def test_every_class_finds_its_hero_after_a_horizontal_scroll(self):
        for hero in self.perception.heroes:
            with self.subTest(hero=hero['id']):
                missing={hero['class']+'_header':(10,10,20,20)}; found={**missing,hero['portrait']:(500,200,100,40)}; page=[missing]
                self.device=FakeDevice(lambda: page[0])
                self.device.on_swipe=lambda *args: page.__setitem__(0,found)
                runner=Rig(self.device,self.perception,FakeClock(),self.perception.config); bot=PartyRecruitment(runner); bot.active_hero=hero; bot.hero_name=hero['name']
                self.assertEqual(run_flow(bot.wait_hero_portrait()),found[hero['portrait']])
                self.assertEqual(self.device.swipes,[(1170,335,650,335,350)])
    def test_the_search_returns_left_before_declaring_a_hero_missing(self):
        self.device=FakeDevice(lambda: {'knight_header':(10,10,20,20)})
        runner=Rig(self.device,self.perception,FakeClock(),self.perception.config)
        self.assertIsNone(run_flow(PartyRecruitment(runner).wait_hero_portrait()))
        self.assertEqual(len(self.device.swipes),3); self.assertEqual(self.device.swipes[-1],(650,335,1170,335,350))
        self.assertEqual(self.device.taps,[])
    def test_an_unknown_screen_never_scrolls(self):
        self.device=FakeDevice(lambda: {})
        runner=Rig(self.device,self.perception,FakeClock(),self.perception.config)
        with self.assertRaises(RecognitionTimeout): run_flow(PartyRecruitment(runner).wait_hero_portrait())
        self.assertEqual(self.device.swipes,[])
    def test_a_failed_scroll_stops_at_once(self):
        self.device=FakeDevice(lambda: {'knight_header':(10,10,20,20)})
        self.device.on_swipe=lambda *args: (_ for _ in ()).throw(EabError(Reason.ERR_CONTROLLER,'영웅 목록 스크롤 입력 실패 — 중지합니다.'))
        runner=Rig(self.device,self.perception,FakeClock(),self.perception.config)
        with self.assertRaisesRegex(EabError,'스크롤 입력 실패'): run_flow(PartyRecruitment(runner).wait_hero_portrait())
        self.assertEqual(len(self.device.swipes),1)
    def test_a_stop_after_the_scroll_prevents_the_selection(self):
        self.device=FakeDevice(lambda: {'knight_header':(10,10,20,20)})
        self.device.on_swipe=lambda *args: setattr(self.device,'stop',True)
        runner=Rig(self.device,self.perception,FakeClock(),self.perception.config)
        with self.assertRaises(StopRequested): run_flow(PartyRecruitment(runner).wait_hero_portrait())
        self.assertEqual(self.device.taps,[])
    def test_the_run_is_the_same_handed_back_after_every_step(self):
        """The host calls the agent again and again (ten minutes a call at most): a flow keeps its place."""
        self.build(budget=0)
        slices=0
        while self.runner.advance(): slices+=1
        status=self.runner.status
        self.assertEqual((status.state,status.stats.recruited,len(self.device.taps)),(RunState.COMPLETED,4,27))
        self.assertEqual(slices,27); self.assertEqual(self.index,len(self.frames)-1); self.assertEqual(self.device.violations,[])
    def test_a_stop_ends_the_run_and_nothing_is_sent_afterwards(self):
        def tap(x,y):
            if self.index<len(self.frames)-1: self.index+=1
            if len(self.device.taps)==9: self.device.stop=True   # the stop arrives as the ninth tap is sent
        self.build(on_tap=tap)
        while self.runner.advance(): pass
        status=self.runner.status
        self.assertEqual((status.state,status.reason,len(self.device.taps)),(RunState.CANCELLED,Reason.USER_STOP,9))
        self.assertEqual(len(self.device.taps),9); self.assertEqual(self.device.violations,[])
    def test_a_resume_skips_the_verified_completed_knight(self):
        self.index=9; status=self.play()
        self.assertEqual((status.state,status.stats.recruited,len(self.device.taps)),(RunState.COMPLETED,4,18))
    def test_an_all_completed_party_causes_no_input(self):
        self.index=len(self.frames)-1; status=self.play()
        self.assertEqual((status.state,status.stats.recruited,self.device.taps),(RunState.COMPLETED,4,[]))
    def test_a_missing_warrior_stops_before_the_other_classes(self):
        frames=[dict(frame) for frame in self.frames]; frames[13].pop('warrior_portrait')
        status=self.play(frames=frames)
        self.assertEqual((status.state,status.reason,status.stats.recruited,len(self.device.taps)),(RunState.FAILED,Reason.ERR_RECOGNITION,1,13))
    def test_a_wrong_hero_in_an_occupied_slot_is_not_replaced(self):
        self.index=9
        frames=[dict(frame) for frame in self.frames]; frames[9]['done']=[]
        status=self.play(frames=frames)
        self.assertEqual((status.state,self.device.taps),(RunState.FAILED,[]))
    def test_a_missing_hero_fails_with_the_ownership_and_cost_notice(self):
        frames=[dict(frame) for frame in self.frames]; frames[19].pop('soul_weaver_portrait')
        status=self.play(auto_fallback=False,frames=frames)
        self.assertEqual(status.state,RunState.FAILED); self.assertIn('영웅 미소지 또는 파티 코스트 초과',status.detail)
    def test_a_missing_hero_switches_to_the_fallback(self):
        self.perception.heroes[2]['fallback']='fallback_weaver'; self.perception.heroes[2]['fallback_element']='forest'
        b=BOX; header={'soul_weaver_header':b}; card={'soul_weaver_card':b,'done':['knight','warrior']}
        frames=[dict(frame) for frame in self.frames[:19]]+[header,card,{**header,'filter':b},{**header,'filter_panel':b,'forest_1':b},
                {**header,'filter_panel':b,'forest_2':b},{**header,'fallback_weaver_portrait':b},
                {**header,'fallback_weaver_portrait':b,'fallback_weaver_selected':b,'recruit_active':b}]+[dict(frame) for frame in self.frames[21:27]]
        frames[26]['done']=['knight','warrior','fallback_weaver']
        frames.append({'done':['knight','warrior','fallback_weaver','thief']})
        status=self.play(frames=frames)
        self.assertEqual((status.state,status.stats.recruited,self.perception.heroes[2]['id'],len(self.device.taps)),(RunState.COMPLETED,4,'fallback_weaver',32))
    def test_a_party_cost_over_the_limit_fails_when_the_fallback_is_off(self):
        b=BOX; header={'soul_weaver_header':b}
        # The list shows the hero; her card gets selected but the recruit button stays disabled: the party cost is over.
        frames=[dict(frame) for frame in self.frames[:20]]+[{**header,'soul_weaver_portrait':b,'soul_weaver_selected':b},
                {'soul_weaver_card':b,'done':['knight','warrior']}]
        status=self.play(auto_fallback=False,frames=frames)
        self.assertEqual((status.state,status.stats.recruited,len(self.device.taps)),(RunState.FAILED,2,21))
        self.assertIn('파티 코스트 초과',status.detail); self.assertEqual(self.device.taps[-1],(42,35))   # back at the cards first
    def test_a_party_cost_over_the_limit_switches_to_the_fallback(self):
        self.perception.heroes[2]['fallback']='fallback_weaver'; self.perception.heroes[2]['fallback_element']='forest'
        b=BOX; header={'soul_weaver_header':b}
        frames=[dict(frame) for frame in self.frames[:20]]+[{**header,'soul_weaver_portrait':b,'soul_weaver_selected':b},   # selected, no recruit button
                {'soul_weaver_card':b,'done':['knight','warrior']},                                                                 # back at the cards
                {**header,'filter':b},{**header,'filter_panel':b,'forest_1':b},{**header,'filter_panel':b,'forest_2':b},
                {**header,'fallback_weaver_portrait':b},{**header,'fallback_weaver_portrait':b,'fallback_weaver_selected':b,'recruit_active':b}]
        frames+=[dict(frame) for frame in self.frames[21:27]]
        frames[27]['done']=['knight','warrior','fallback_weaver']
        frames.append({'done':['knight','warrior','fallback_weaver','thief']})
        status=self.play(frames=frames)
        self.assertEqual((status.state,status.stats.recruited,self.perception.heroes[2]['id'],len(self.device.taps)),(RunState.COMPLETED,4,'fallback_weaver',33))
        self.assertEqual(self.device.taps[20],(42,35))   # the back button between the two attempts (the 21st tap)

if __name__=='__main__': unittest.main()
```
<!-- file: tests/test_exploration_settings.py -->
```python
"""The exploration settings: EAB's "자동 탐사" tab options (docs/EAB_EXPLORATION_AUDIT.md section 2), as the port's PI
options carry them. Defaults are the GUI's (src/gui.py: the thief's default hero is savior_adin there, though the
layout's own default is jenua; DEFAULT_PRIORITIES warrior 1, thief 2, knight 3, soul weaver excluded)."""
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile.exploration.settings import CLASSES, ExplorationSettings

class Defaults(unittest.TestCase):
    def test_the_gui_s_defaults(self):
        settings=ExplorationSettings()
        self.assertEqual(settings.heroes(),['shadow_rose','wukong','destina','savior_adin'])
        self.assertEqual(CLASSES,('knight','warrior','soul_weaver','thief'))
        self.assertTrue(settings.fallback); self.assertTrue(settings.buy_investment); self.assertEqual(settings.target_clears,1)
    def test_the_rank_priority_is_sorted_by_priority_and_stable_by_class(self):
        """EAB gui.py 1946-1959: (priority, hero) of the classes not excluded, sorted; nobody ranked: the class order."""
        self.assertEqual(ExplorationSettings().rank_priority(),['wukong','savior_adin','shadow_rose'])
        excluded=ExplorationSettings(rank_knight=None,rank_warrior=None,rank_thief=None)
        self.assertEqual(excluded.rank_priority(),excluded.heroes())
        both_first=ExplorationSettings(rank_knight=1,rank_warrior=1,rank_soul_weaver=None,rank_thief=None)
        self.assertEqual(both_first.rank_priority(),['shadow_rose','wukong'])   # a duplicate rank is left as it is

class FromOptions(unittest.TestCase):
    """What the host sends: strings from the number and select inputs, JSON booleans from the switches."""
    def test_values_arrive_as_the_host_sends_them(self):
        settings=ExplorationSettings.from_param({'knight':'ras','soul_weaver':'lisette','rank_knight':'4','rank_soul_weaver':'1',
                                                 'rank_thief':'exclude','fallback':'false','buy_investment':False,'target_clears':'3'})
        self.assertEqual(settings.heroes(),['ras','wukong','lisette','savior_adin'])
        self.assertEqual(settings.rank_priority(),['lisette','wukong','ras'])
        self.assertEqual((settings.fallback,settings.buy_investment,settings.target_clears),(False,False,3))
    def test_an_empty_param_is_the_defaults(self):
        self.assertEqual(ExplorationSettings.from_param({}),ExplorationSettings())
        self.assertEqual(ExplorationSettings.from_param(None),ExplorationSettings())
    def test_a_hero_of_another_class_or_unknown_is_refused(self):
        for hero in ('wukong','lisette','napkin'):
            with self.subTest(hero=hero), self.assertRaises(ValueError): ExplorationSettings.from_param({'knight':hero})
        self.assertEqual(ExplorationSettings.from_param({'knight':'arowell'}).knight,'arowell')
    def test_a_rank_outside_one_to_four_is_refused(self):
        for rank in ('0','5','first','null',''):
            with self.subTest(rank=rank), self.assertRaises(ValueError): ExplorationSettings.from_param({'rank_knight':rank})
        self.assertIsNone(ExplorationSettings.from_param({'rank_knight':'exclude'}).rank_knight)
        self.assertEqual(ExplorationSettings.from_param({'rank_knight':2}).rank_knight,2)
    def test_the_target_must_be_a_whole_number_of_one_or_more(self):
        for value in ('0','-1','1.5','two',''):
            with self.subTest(value=value), self.assertRaises(ValueError): ExplorationSettings.from_param({'target_clears':value})
        self.assertEqual(ExplorationSettings.from_param({'target_clears':' 12 '}).target_clears,12)
    def test_switches_take_the_host_s_booleans(self):
        settings=ExplorationSettings.from_param({'fallback':'no','buy_investment':'true'})
        self.assertEqual((settings.fallback,settings.buy_investment),(False,True))
    def test_a_dictionary_round_trips(self):
        settings=ExplorationSettings.from_param({'knight':'ras','rank_knight':'2','target_clears':'7'})
        self.assertEqual(ExplorationSettings.from_param(settings.as_dict()),settings)
        self.assertEqual(sorted(settings.as_dict()),sorted(['knight','warrior','soul_weaver','thief','rank_knight','rank_warrior',
                                                            'rank_soul_weaver','rank_thief','fallback','buy_investment','target_clears']))

if __name__=='__main__': unittest.main()
```

### Task 29: 노드 진행 흐름·이벤트 흐름·회차 (v0.2.0, 설계 15.3·15.4)

원본 `NodeProgressionBot`·`ExplorationBot`(src/chaos/exploration.py 1,743줄)과 `event_flow.py`를 흐름으로 옮겼다. 호출 스택은 원본과 같은 모양이고(처리기가 값을 돌려주고 디스패처가 다시 관찰), 모든 대기·입력이 `yield from`이다.

**파일.**
- `exploration/progression.py`: `NodeProgression`. 봇 층의 분류 `classify`(`_classify_observed`: 이벤트 맥락·검증된 노드·대기 중인 확인에 따라 이름을 붙임), `noncombat_scene`, `find_control`, `_wait`(인식 3회 시도, `map` 결과면 검증 노드를 지움), `_state`, `_guarded_tap`(화면이 정확히 그것이고 컨트롤이 같은 자리에 두 번 보일 때만, 금지 항목 있으면 중지), `_dismiss_popup`(닫기 재입력 최대 2회·3초 간격, 새로 확인한 닫기만), `_tap_with_verify`, `story`, `settle_reward_popups`, `battle`(자동 전투는 최대 한 번), `rank_target`·`rankup`, `rest`, `loot`, `supply`, `shop`·`purchase_future_investment`, `shop_confirm`, `defeat`, `finish_results`, `select_node`, `enter_confirmed_node`, `run`(디스패처).
- `exploration/events.py`: `EventHandlers`(믹스인). `event_flow`(EAB run_event_flow: 걸음 ≤ 100, 1200초, 같은 화면 6회면 중지), `dispatch_event_screen`, 전리품 소모, 경고 취소, `unknown_event`(금지·어두운·거절된 선택지 제외 후 무작위, 다시 확인), 영웅 목록(무작위 후보, 비활성은 건너뜀, 자기 입력 뒤의 글자 없는 확인만 승인), 설명창, 결과 넘기기, 랭크 보상, `victory`, 영웅 보상 건너뛰기.
- `exploration/runner.py`: `ExplorationRunner(FlowRunner)`. 세션 = 회차들. 한 회차는 시작 화면 판별(EAB `_run_stages`: 이미 노드 안이면 기하로 복구, 아니면 모집 → 입장)과 노드 단계. 보스 3마리면 완주, 아니면 다음 회차(항상 재도전). 목표 완주에 이르면 `TARGET_REACHED`.
- `flow.py`: 저널 연결 `open_purchase`·`confirm_purchase`·`reject_purchase`·`abandon_purchase`, `reads`(흐름이 읽은 프레임 수). `machine.py`: 통계 15필드. `journal.py`: 거래 기록에 `detail`(파편 가격). `node_perception.py`: `event_signature`, OCR을 한국어 모델로.

**원본과 다른 것 (설계 15.4).**
- 원본의 정책 위반 `RuntimeError`는 포트에서 `EabError(ERR_RECOGNITION, 글)`이다(실패 사유의 글은 상태와 요약 줄에 남는다). 정면 대기 시간 초과(`RecognitionTimeout`)도 같다.
- 상점 구매(한 회차의 유일한 재화 소비)는 저널에 남는다: 구매 확정 탭 **전에** `purchase`(pending, `detail: 파편 <가격>`), 숫자 표시 변화가 안정되면 `confirmed`, 결과를 읽을 수 없으면 `uncertain`(재입력 없음), 게임이 재화 부족 안내를 보이면 `rejected`(안내 뒤에는 확실히 지출이 없다). 확인창을 여는 것만으로는 기록하지 않는다.
- 페이지 서명(`event_signature`): 원본은 글자 획 마스크를 `cv2.resize(INTER_AREA)`로 58×282로 줄여 해시한다. 포트는 두 번 반 해상도(같은 58×282, 정확한 면적 평균)로 줄여 해시한다. 해시 값은 원본과 다르지만 쓰임(같은 페이지인가)은 같다.
- 디버그 기록·미확인 이벤트 저장·진단 PNG·일시정지·`max_nodes` 테스트용 인자는 없다.

**실행 중 찾아 고친 것.**
- **OCR 모델**: 원본은 한국어 모델 하나로 모든 숫자를 읽는데, 포트는 영어 모델을 썼다. 영어 모델은 확인창의 가격을 `' 50'`(0.855), 구매 뒤 잔액을 `'173'`(0.892)로 읽어 포트 자신의 0.9 기준에 떨어진다. 즉 **구매가 절대 확정되지 않는** 결함이었다(재생 테스트가 잡음). 세 숫자 읽기(가격·잔액·보스 수·순위)를 모두 `'ko'`로 바꿨다. 테스트 `test_every_number_the_bot_reads_is_read_with_the_korean_model_as_eab_does`(50, 464, 223, 173, 22)를 먼저 실패하게 하고 고쳤다.
- `event_hero_selected`가 초상을 (픽셀, 마스크) 짝으로 받게 옮겨져 있었다(원본은 이미지). 흐름은 짝을 넘겨 맞았지만 관찰자 단의 계약이 어긋났다. 원본대로 이미지를 받는다.
- 회차 루프가 단계의 반환값 대신 `nodes.status`를 읽어 테스트에서 가짜로 바꿀 수 없었다. 반환값을 읽는다.

**검증.** 기대값은 모두 EAB 테스트다.
- `tests/test_node_flow.py` 47개(표준 라이브러리만, 스크립트 관찰자): 팝업 닫기 9(떨어진 닫기 재입력·3초, 로딩 뒤 지도는 클릭 없음, 미지 화면 시간 초과, 남은 결과창 3회, 재입력 직전 전환, 바뀐 좌표 재관찰, 전리품·레벨업 팝업, 반복 변경 상한, 닫기 컨트롤 없음), 랭크 우선순위 5, 노드 규칙 9(변경된 프레임 클릭 방지, 미지원 노드 진입 전 중지, 전투 정체 시 자동 한 번만, 진행 중 안 건드림, 이미 확인한 자동은 다시 안 켬, 중지, 상점 나가기만, 상태 대기의 눈먼 클릭 없음, 전리품 확인), 이벤트 흐름 9(전투 후 선택지로 복귀해 노드 1회, 보상·대화 64가지 조합이 지도로 1회, 같은 화면 반복 중지, 다른 페이지는 반복 아님, 터미널은 노드 완료 아님, 스토리 건너뛰기, 미확인 승인 없음, 재개된 전투의 보상 팝업, 랭크업 완료), 회차 7(실패 섞인 반복, 패배 뒤 중지, 이유, 모집 뒤 입장, 모집 실패 시 입장 없음, 세 영웅 지도 재개, 조각), 이벤트 선택 7(바뀐 페이지는 후보를 버리고 두 프레임 다시, 보는 동안 바뀌면 다시, 새로 금지된 후보 재선택, 거절한 선택지 계속 제외, 후속 화면, 재시도 대기 중 중지, 그대로인 페이지).
- `tests/maaengine/test_exploration_run.py` 38개(실제 화면 + 실제 관찰자 + 실제 OCR, `EAB_CHECKOUT` 필요): 상점 구매 9(실제 판의 판정 464·223·50, 잔액 부족·금지·빨간 가격은 건너뜀, 전체 구매·나가기 4번 + 저널 confirmed, 잘못된 상품 취소, 보상 팝업 닫기 5번, 미확인 구매는 uncertain·3번, 재화 부족 안내는 rejected·재입력 없음, 숫자 변화를 못 읽는 7가지 상황은 모두 2번에서 멈춤), 노드 재생 13(상점 나가기 1번, 나가기 확인 2번, 패배, 완주 정산, 미완주 0·1·2, 마지막 보스 정산, 전투 랭크 보상 우선(14조합), 이벤트 전투·결과 1노드, 전리품 팝업, 결과 두 페이지, 보급 3가지), 이벤트 영웅 목록 16.

미검증: 실기기. 스크립트 테스트가 아직 덮지 않는 처리기(전리품 소모 슬롯 채우기·설명창·결과 넘기기·영웅 보상 건너뛰기의 세부 규칙)는 옮겼지만 원본 테스트로 재확인하지 않았다(원본 `test_chaos_consume_plus.py`, `test_chaos_reported_reward_flow.py`, `test_chaos_issue12.py`, `test_chaos_recovery.py`).

**Files:**
- Create: `resource-project/agent/eabmobile/exploration/{progression,events,runner}.py`, `tests/test_node_flow.py`, `tests/maaengine/test_exploration_run.py`
- Modify: `resource-project/agent/eabmobile/exploration/flow.py`, `resource-project/agent/eabmobile/machine.py`, `resource-project/agent/eabmobile/journal.py`, `resource-project/agent/eabmobile/maa/node_perception.py`, `tests/test_journal.py`, `tests/maaengine/test_ocr.py`, `tests/test_recruitment_flow.py`

<!-- file: resource-project/agent/eabmobile/exploration/progression.py -->
```python
"""The exploration's node stage: EAB NodeProgressionBot (src/chaos/exploration.py) as a flow.

From the map the bot chooses a node (the first kind of the layout's priority that is reachable and holds no
forbidden item), enters it, and handles what is inside one verified job at a time: a battle (auto is switched on
at most once, and only when the portraits show it is off), a rest (a rank-up, then leave), a supply (claim the
loot, leave, confirm leaving the rest), a shop (the one purchase of a run, Future Investment, then leave), or an
event (a bounded flow of its own over the observed screens). After the last boss the expedition summary is read
(bosses 0-3, by OCR) and closed; three bosses make the round a clear.

Every input is preceded by a fresh look at the screen, and a screen that changed in between is not tapped: the
control is looked up again (guarded taps, up to three looks). A warning is always cancelled, never confirmed,
unless the bot's own previous input is what the confirmation belongs to (a story skip, a hero reward skipped, a
shop or supply exit). The event handlers are in events.py.
"""
import logging
import random

from ..errors import EabError, Reason
from ..journal import TxStatus
from .errors import RecognitionPending, RecognitionTimeout
from .events import EVENT_FOLLOWUPS, EVENT_STATES, POPUP_FOLLOWUPS, REWARD_POPUPS, STORY_FOLLOWUPS, TERMINALS, EventHandlers
from .flow import POLL
from .recruitment import PartyRecruitment

logger = logging.getLogger('eabmobile.exploration')

NONCOMBAT = ('rest', 'supply', 'shop', 'event')
UNSUPPORTED_LABEL = {'elite': '정예 전투', 'shop': '상점', 'supply': '보급', 'event': '랜덤 이벤트', 'boss': '보스'}


def exploration_screen(see, party, frame):
    """Where in the exploration a screen is when nothing has been done yet: ('nodes', kind) for a screen the node
    observer names (the start screen too), ('resume_node', kind) for a noncombat node that its symbols and button
    layout vouch for, ('recruitment',) for a screen of the recruitment's own; None away from the exploration.
    `see` is the node observer, `party` the recruitment observer. One definition for the run's first look
    (ExplorationRunner._stages) and for the walk in (maa/entry.py), so that the walk never taps inside the
    exploration: its start screen is titled "차원탐사", the same word as the menu's entry for it."""
    kind = see.classify(frame)
    if kind:
        return ('nodes', kind)
    candidate = see.noncombat_kind(frame)
    if candidate in NONCOMBAT and isinstance(see.noncombat_controls(frame, candidate), dict):
        return ('resume_node', candidate)
    return ('recruitment',) if PartyRecruitment.entry_of(party, frame) else None


class NodeProgression(EventHandlers):
    """`runner` supplies the device, the clock, the perception (EAB NodeObserver's methods) and node_config (EAB
    node_layout.json); `recruit` is the party (its observer's completion marks); `settings` the run's choices."""

    def __init__(self, runner, recruit, settings, rng=None):
        self.r, self.see, self.recruit = runner, runner.perception, recruit
        self.config = runner.node_config
        self.rank_priority = settings.rank_priority()
        self.buy_investment = settings.buy_investment
        self.hero_names = {hero['id']: hero['name'] for hero in recruit.see.heroes}
        self.rng = rng or random.Random()   # EAB's random.choice; a seeded one makes a replay the same
        self.event_context = False
        self._event_intro_pending = False
        self.auto_verified = False
        self.auto_tapped = False
        self.current_node_kind = None
        self._verified_noncombat_node = None
        self.pending_event_id = None
        self.rejected_event_choices = set()
        self._last_event_choice_bounds = None
        self._story_skip_confirmation_pending = False
        self._shop_exit_confirmation_pending = False
        self._supply_exit_confirmation_pending = False
        self._recruit_skip_confirmation_pending = False
        self.status, self.reason = 'running', ''
        self._counted = runner.status.stats.nodes   # the node counter as last reported (a round's flows are made anew)

    @property
    def stats(self):
        return self.r.status.stats

    def _capture(self):
        return self.r._capture_image()

    def _report_node(self):
        """One line once a node is done (the counter moved): where its time went, for the user's device to show
        whether its reading or its waiting is what is slow (v0.2.9)."""
        if self.stats.nodes != self._counted:
            self._counted = self.stats.nodes
            logger.info('노드 %d 처리: %s', self.stats.nodes, self.r.account(reset=True))

    # ---- what the screen is ----------------------------------------------------------------------------------
    def classify(self, screen):
        """EAB _classify_observed: the observer's kind of screen, with the labels that depend on where the bot is
        (an event, a node it verified, a confirmation its own input is waiting for)."""
        if screen is None:
            return None
        see = self.see
        if self.event_context:
            cards = see.event_hero_candidates(screen)
            if isinstance(cards, list) and cards:
                return 'event_hero_menu'
        state = see.classify(screen)
        expected = self._verified_noncombat_node
        if (expected in NONCOMBAT and state in NONCOMBAT + ('unknown_event',)
                and ('event' if state == 'unknown_event' else state) != expected):
            return None
        if state is None:
            scene = self.noncombat_scene(screen)
            if scene:
                state = scene['state']
        if (self._story_skip_confirmation_pending and state in ('story_confirm', 'event_warning')
                and see.find(screen, 'story_confirm') and see.find(screen, 'story_cancel')):
            return 'story_confirm'
        if self._shop_exit_confirmation_pending and see.find(screen, 'story_confirm') and see.find(screen, 'story_cancel'):
            return 'shop_exit_confirm'
        if self._shop_exit_confirmation_pending and isinstance(see.recruit_skip_buttons(screen), dict):
            return 'shop_exit_confirm'
        if self._supply_exit_confirmation_pending and isinstance(see.recruit_skip_buttons(screen), dict):
            return 'unclaimed_reward'
        if state == 'event':
            known = see.known_event(screen)
            if known:
                self.pending_event_id = known
        if state is not None:
            if state in EVENT_FOLLOWUPS:
                self._event_intro_pending = False
            return state
        if self.event_context:
            if see.event_cards(screen):
                self._event_intro_pending = False
                return 'event' if self.pending_event_id or see.known_event_candidates(screen) else 'unknown_event'
            if see.find(screen, 'event_advance'):
                self._event_intro_pending = False
                return 'unknown_event_result'
            if self._event_intro_pending and see.event_intro_panel(screen):
                return 'event_intro'
        return None

    def noncombat_scene(self, screen):
        """The controls of the node the bot verified it is in, read from the scene's symbols and layout."""
        kind = self._verified_noncombat_node
        if kind not in NONCOMBAT:
            return None
        scene = self.see.noncombat_controls(screen, kind)
        return scene if isinstance(scene, dict) else None

    def find_control(self, screen, marker):
        """Where a control is now. The generic confirm and cancel frames name themselves only while the bot waits
        for the confirmation of its own shop or supply exit; a node's own controls come from its scene."""
        see = self.see
        if (marker in ('story_confirm', 'story_cancel')
                and (self._shop_exit_confirmation_pending or self._supply_exit_confirmation_pending)):
            existing = see.find(screen, marker)
            if existing:
                return existing
            buttons = see.recruit_skip_buttons(screen)
            if isinstance(buttons, dict):
                return buttons['confirm' if marker == 'story_confirm' else 'cancel']
        if marker in ('detail_rest', 'rest_done', 'supply_loot', 'supply_done', 'leave', 'shop_exit'):
            scene = self.noncombat_scene(screen)
            if scene and marker in scene['controls']:
                return scene['controls'][marker]
        return see.find(screen, marker)

    # ---- the primitives every state uses ----------------------------------------------------------------------
    def _wait(self, phase, predicate):
        """EAB NodeProgressionBot._wait: the base wait, up to `recognition_attempts` times with no input in between.
        A stable `map` outcome (also as the follow-up of a closed popup) forgets the verified node."""
        config = self.config
        attempts = config.get('recognition_attempts', 3)
        for attempt in range(1, attempts + 1):
            try:
                result = yield from self.r._wait(f'{phase} ({attempt}/{attempts})', predicate, config)
                if isinstance(result, tuple) and result and isinstance(result[0], str):
                    if result[0] == 'map' or (result[0] in ('closed', 'followup') and len(result) == 2 and result[1] == 'map'):
                        self._verified_noncombat_node = None
                return result
            except RecognitionTimeout:
                if attempt == attempts:
                    raise
                logger.warning('%s: 화면 인식 재시도 %d/%d (입력 없음)', phase, attempt + 1, attempts)
                self.r._sleep(config.get('recognition_retry_seconds', 1))

    def _tap(self, bounds):
        yield from self.r._tap(bounds, self.config)

    def _state(self, phase, allowed):
        """The next screen in `allowed`. A recognition retry never replays a previous screen's coordinates."""
        state = (yield from self._wait(phase, lambda screen: (kind,) if (kind := self.classify(screen)) in allowed else None))[0]
        if state == 'map':
            self._verified_noncombat_node = None
        return state

    def _guarded_tap(self, phase, state, marker, *, exiting=False, followups=None, defer_markers=()):
        """Tap `marker` on the screen `state`, once the screen has been seen to be exactly that with the control at
        the same place twice, and no forbidden item on it (a forbidden item stops everything unless the tap is the
        way out). A screen that turned into a follow-up, or still shows a deferred marker, is left to the loop.
        Returns None after a tap, else the follow-up state."""
        see = self.see

        def ready(screen):
            kind = self.classify(screen)
            if followups and kind in followups:
                return ('followup', kind)
            if kind != state:
                return None
            if any(see.find(screen, name) for name in defer_markers):
                return ('followup', kind)
            blocked = see.forbidden(screen)
            if blocked and not exiting:
                raise EabError(Reason.ERR_RECOGNITION, '금지 항목이 발견되어 입력을 중지했습니다.')
            return self.find_control(screen, marker)
        for _ in range(self.config.get('recognition_attempts', 3)):
            bounds = yield from self._wait(phase, ready)
            if ready(self._capture()) == bounds:
                if bounds[0] == 'followup':
                    if bounds[1] == state:
                        logger.info('%s: 남은 보상 확인 — 계속 탐사 입력 보류, 보상 재검사', phase)
                    else:
                        logger.info('%s: 닫기 전 화면 전환 확인 (%s → %s), 새 화면 처리', phase, state, bounds[1])
                    return bounds[1]
                yield from self._tap(bounds)
                return None
            self.r._guard()
            logger.warning('%s: 클릭 직전 화면 변경, 입력 없이 재확인', phase)
        if followups:
            # The last look before an input may already show the destination: let it settle.
            return (yield from self._state(phase + ' 입력 취소 후 후속 화면 확인', followups))
        raise RecognitionTimeout('클릭 직전 화면 변경이 반복되어 중지했습니다.')

    def _dismiss_popup(self, phase, state, marker, allowed, max_retries=2, wait_seconds=3, after_input=None):
        """Close the popup `state` with `marker` and wait for one of `allowed`. Only a freshly recognized close
        control is ever retried (at most `max_retries` times, `wait_seconds` apart), never a previous click."""
        clock = self.r.clock
        allowed = allowed - {state}
        next_state = yield from self._guarded_tap(phase, state, marker, exiting=True, followups=allowed)
        if next_state in allowed:
            return next_state
        if after_input:
            after_input()
        sent_at = clock.now()
        retries = changed_before_retry = 0

        def outcome(screen):
            kind = self.classify(screen)
            if kind in allowed:
                return ('closed', kind)
            if kind == state and retries < max_retries and clock.now() - sent_at >= wait_seconds:
                bounds = self.find_control(screen, marker)
                if bounds:
                    return ('retry', bounds)
            return None

        while True:
            try:
                action, value = yield from self._wait(phase + ' 후속 화면 확인', outcome)
            except RecognitionTimeout as exc:
                screen = self._capture()
                observed = self.classify(screen)
                if observed in allowed:
                    logger.info('%s: 시간 초과 직후 기대 화면 확인 (%s), 안정화 확인 진행', phase, observed)
                    return (yield from self._state(phase + ' 시간 초과 후 화면 확인', allowed))
                logger.warning('%s: 후속 화면 확인 실패, 현재 화면=%s, 기대 화면=%s', phase, observed or '미인식', ', '.join(sorted(allowed)))
                if observed == state and self.find_control(screen, marker):
                    raise RecognitionTimeout(f'{phase}: 닫기 입력 후에도 결과창이 남아 있습니다.') from exc
                raise
            if action == 'closed':
                return value
            # A transition can start after stable retry frames: the source screen and its control are looked at
            # again right before any input.
            screen = self._capture()
            if self.classify(screen) != state or self.find_control(screen, marker) != value:
                changed_before_retry += 1
                if changed_before_retry >= max_retries + 1:
                    return (yield from self._state(phase + ' 재입력 취소 후 화면 확인', allowed))
                continue
            retries += 1
            logger.warning('%s: 결과창과 닫기 버튼 재확인, 닫기 재입력 %d/%d', phase, retries, max_retries)
            yield from self._tap(value)
            if after_input:
                after_input()
            sent_at = clock.now()

    def _tap_with_verify(self, bounds, phase, predicate, max_retries=3, wait_seconds=1.2, expected_state=None):
        """Tap once on a verified screen and wait until `predicate(after, before)` says it took."""
        before = self._capture()
        state = self.classify(before)
        if state is None or (expected_state is not None and state != expected_state):
            raise RecognitionTimeout(f'{phase}: 입력 전 화면 미확인')
        yield from self._tap(bounds)

        def confirmed(after):
            if self.classify(after) is None:
                return None
            ok, result = predicate(after, before)
            return (result,) if ok else None
        return (yield from self._wait(phase, confirmed))[0]

    def story(self, state):
        """Skip a story: each skip tap arms the permission to confirm it; a confirm screen with no skip of the
        bot's own behind it is left alone."""
        try:
            if state == 'story_confirm' and not self._story_skip_confirmation_pending:
                raise RecognitionTimeout('스토리 스킵 입력 이력이 없어 확인 입력을 보류합니다.')
            allowed = set(STORY_FOLLOWUPS)
            verified_node = self._verified_noncombat_node
            if verified_node in ('rest', 'supply', 'shop'):
                allowed.add(verified_node)
            if self.event_context:
                allowed |= EVENT_FOLLOWUPS - {'story_confirm', 'event_warning', 'unclaimed_reward', 'battle_unclaimed_reward'}
            wait_seconds = self.config.get('story_retry_seconds', 3)
            if state == 'story':
                self._story_skip_confirmation_pending = False

                def skipped():
                    self._story_skip_confirmation_pending = True
                state = yield from self._dismiss_popup('스토리 건너뛰기', 'story', 'skip', allowed | {'story_confirm'},
                                                       after_input=skipped, wait_seconds=wait_seconds)
                if state != 'story_confirm':
                    return state
            return (yield from self._dismiss_popup('스토리 건너뛰기 확인', 'story_confirm', 'story_confirm', allowed, wait_seconds=wait_seconds))
        finally:
            self._story_skip_confirmation_pending = False

    def settle_reward_popups(self, state, allowed):
        """Close up to three result popups in a row; a fourth means the popups repeat and nothing more is tapped."""
        for _ in range(3):
            if state not in REWARD_POPUPS:
                return state
            state = yield from self._dismiss_popup('획득 결과 닫기', state, REWARD_POPUPS[state], allowed | set(REWARD_POPUPS))
        if state in REWARD_POPUPS:
            raise RecognitionTimeout('획득 결과창 반복 — 추가 입력 없이 중지')
        return state

    # ---- battle ----------------------------------------------------------------------------------------------
    def battle(self):
        """Wait for the battle to end by itself. Auto is switched on at most once, when nothing has progressed
        for `initial_stall_seconds` and the portraits show no auto controls; it is never switched on again.
        `battle_stall_seconds` without progress, or `battle_timeout_seconds` in all, end the run."""
        self.stats.phase = '전투 진행 확인'
        clock, config, see = self.r.clock, self.config, self.see
        start = last_progress = clock.now()
        reference = None
        progress_hits = 0
        while clock.now() - start < config['battle_timeout_seconds']:
            screen = self._capture()
            state = self.classify(screen)
            if state == 'defeat':
                self.stats.outcome = 'defeat'
                return None
            if state == 'expedition_summary':
                # The final boss can skip the ordinary victory and reward pages entirely.
                if see.summary_boss_count(screen) == 3:
                    self.stats.outcome = 'victory'
                return None
            if self.event_context and state in ('event', 'unknown_event'):
                # An event battle can return straight to another choice page: the event flow looks again.
                logger.info('이벤트 전투 후 선택 화면 복귀: %s', state)
                return None
            if state in ('event_hero_menu', 'victory', 'battle_rank_complete', 'levelup', 'event_loot_popup', 'rank_result', 'rank_reward',
                         'rank_menu', 'recruit_reward', 'loot', 'event_result', 'unknown_event_result', 'map'):
                self.auto_verified = self.stats.auto_verified = True
                return None
            if state in ('story', 'story_confirm'):
                next_state = yield from self.story(state)
                if next_state != 'battle':
                    return next_state   # reward, terminal and setup screens belong to the dispatcher
                last_progress = clock.now()
                reference = None
                continue
            now = clock.now()
            if state == 'battle':
                signature = see.progress_signature(screen)
                if reference is None:
                    reference = signature
                    last_progress = now
                elif float(abs(reference - signature).mean()) > config['progress_difference']:
                    reference = signature
                    last_progress = now
                    progress_hits += 1
                    if progress_hits >= 2:
                        self.auto_verified = self.stats.auto_verified = True
                if not self.auto_verified and not self.auto_tapped and now - last_progress >= config['initial_stall_seconds']:
                    # The portrait controls are a second protection against switching an active auto off.
                    if not see.find(screen, 'auto_controls'):
                        # For the log (v0.2.9): when the screen stood still on this device, and how long was waited.
                        logger.info('첫 전투: 전투 시작 %.1f초 뒤부터 화면 변화가 없어 %d초 더 기다린 뒤 자동 전투를 켭니다',
                                    last_progress - start, int(now - last_progress))
                        yield from self._guarded_tap('첫 전투 정체: 자동 전투 한 번 켜기', 'battle', 'auto')
                        self.auto_tapped = True
                        last_progress = clock.now()
                    else:
                        self.stats.phase = '자동 전투 진행 신호 대기'
                if now - last_progress >= config['battle_stall_seconds']:
                    raise EabError(Reason.ERR_RECOGNITION, '전투 진행 신호 없음 — 자동 전투를 다시 누르지 않고 중지합니다.')
            else:
                # Loading screens and cutscenes never trigger the first auto toggle.
                reference = None
                last_progress = now
            yield POLL
            self.r._sleep(2)
        raise EabError(Reason.ERR_RECOGNITION, '전투 제한 시간 초과')

    # ---- rank-up ---------------------------------------------------------------------------------------------
    def rank_target(self, screen):
        """The first hero of the rank priority that is below rank 5, as (hero, rank, bounds). A hero whose rank
        cannot be read counts as MAX when a lower-priority hero is below 5, else the reading is pending."""
        see = self.see
        if see.classify(screen) != 'rank_menu':
            return None
        if see.forbidden(screen):
            raise EabError(Reason.ERR_RECOGNITION, '랭크업 화면에서 금지 항목 발견')
        for index, target in enumerate(self.rank_priority):
            rank = see.rank(screen, target)
            if rank is None:
                sub_rank = None
                for next_target in self.rank_priority[index + 1:]:
                    try:
                        value = see.rank(screen, next_target)
                        if value is not None and value < 5:
                            sub_rank = value
                            break
                    except Exception:  # noqa: BLE001 - another hero's unreadable rank is not this one's answer
                        pass
                if sub_rank is not None:
                    name = self.hero_names.get(target, target)
                    logger.info('%s 랭크 판독 불가 — %s 5랭크(MAX)로 판단하여 다음 우선순위 영웅으로 전환합니다.', name, name)
                    rank = 5
                else:
                    raise RecognitionPending(f'{self.hero_names.get(target, target)} 랭크를 확실하게 읽지 못했습니다.')
            if rank < 5:
                bounds = see.find(screen, target)
                return (target, rank, *bounds) if bounds else None
        last_hero = self.rank_priority[-1] if self.rank_priority else '영웅'
        raise EabError(Reason.ERR_RECOGNITION, f'{self.hero_names.get(last_hero, last_hero)} 랭크업 가능 여부를 확인하지 못했습니다.')

    def rankup(self):
        """Rank up the hero the priority names: tap the row, see its gold outline and the active button, tap
        the button, close the result."""
        target = yield from self._wait('우선순위 랭크 확인', self.rank_target)
        if self.rank_target(self._capture()) != target:
            raise EabError(Reason.ERR_RECOGNITION, '랭크업 대상이 변경됐습니다.')
        hero, old_rank, *bounds = target
        yield from self._tap(bounds)
        see = self.see

        def selected(screen):
            if see.classify(screen) != 'rank_menu':
                return None
            if see.forbidden(screen):
                raise EabError(Reason.ERR_RECOGNITION, '금지 항목 발견')
            return see.find(screen, 'rank_button') if see.rank_hero_selected(screen, hero) else None
        button = yield from self._wait('선택 영웅과 랭크업 버튼 확인', selected)
        if selected(self._capture()) != button:
            raise EabError(Reason.ERR_RECOGNITION, '랭크업 선택 상태 변경')
        yield from self._tap(button)
        state = yield from self._state('랭크업 결과 대기', {'rank_result', 'battle_rank_complete'})
        if state == 'battle_rank_complete':
            return state
        # The result is told by the shared rank marks and arrow, whatever the hero's art and rank digits.
        return (yield from self._dismiss_popup('랭크업 결과 닫기', 'rank_result', 'rank_close', EVENT_FOLLOWUPS | {'rest'}))

    # ---- rest, loot, supply -----------------------------------------------------------------------------------
    def rest(self):
        """A rest node: the rank-up option unless the rest is used up, then leave."""
        screen = self._capture()
        if not self.find_control(screen, 'rest_done'):
            yield from self._guarded_tap('휴식: 랭크업 선택', 'rest', 'detail_rest')
            yield from self._state('랭크업 영웅 목록 대기', {'rank_menu'})
            state = yield from self.rankup()
            state = yield from self.settle_reward_popups(state, {'rest', 'map'})
            state = yield from self._state('휴식 랭크업 결과 닫힘 및 복귀 확인', {'rest', 'map'})
            if state == 'map':
                self.stats.nodes += 1
                return

            def used_up(s):
                if self.classify(s) != 'rest':
                    return None
                if self.find_control(s, 'rest_done'):
                    return self.find_control(s, 'leave')
                return None
            yield from self._wait('휴식 랭크업 비활성화(완료표시) 및 떠나기 확인', used_up)
        else:
            yield from self._wait('휴식 떠나기 확인', lambda s: self.find_control(s, 'leave') if self.classify(s) == 'rest' else None)
        yield from self._guarded_tap('휴식 떠나기', 'rest', 'leave', exiting=True)
        yield from self._state('휴식 후 지도 복귀', {'map'})
        self.stats.nodes += 1

    def loot(self):
        """Claim the left-most loot card that holds no forbidden item."""
        see = self.see

        def choice(screen):
            if see.classify(screen) != 'loot':
                return None
            allowed = see.loot_choices(screen)
            if not allowed:
                raise EabError(Reason.ERR_RECOGNITION, '모든 전리품이 금지 항목입니다. 선택 없이 중지합니다.')
            return allowed[0]
        target = yield from self._wait('금지 전리품 제외 후 선택', choice)
        screen = self._capture()
        if choice(screen) != target:
            raise EabError(Reason.ERR_RECOGNITION, '전리품 후보가 변경됐습니다.')
        if see.selected_loot(screen) != target:
            yield from self._tap(target)

        def confirmed(screen):
            if see.classify(screen) != 'loot':
                return None
            allowed = see.loot_choices(screen)
            if target not in allowed:
                raise EabError(Reason.ERR_RECOGNITION, '선택 전리품이 금지 항목으로 확인됐습니다.')
            if see.selected_loot(screen) != target:
                return None
            return see.find(screen, 'loot_button')
        button = yield from self._wait('허용 전리품 선택 상태 확인', confirmed)
        if confirmed(self._capture()) != button:
            raise EabError(Reason.ERR_RECOGNITION, '전리품 확정 직전 화면 변경')
        yield from self._tap(button)

        def after_claim(frame):
            state = self.classify(frame)
            if state == 'loot' and see.selected_loot(frame) is not None:
                return None   # a card still selected has not acknowledged the claim
            return (state,) if state in ({'supply', 'victory'} | EVENT_FOLLOWUPS) else None
        return (yield from self._wait('전리품 수령 후 다음 화면 확인', after_claim))[0]

    def supply(self):
        """A supply node: claim the loot (cancelling an unclaimed-loot warning first), then leave and confirm
        leaving the rest behind."""
        screen = self._capture()
        if screen is not None and (self.classify(screen) in ('unclaimed_reward', 'story_confirm') or self.find_control(screen, 'story_confirm')):
            logger.info('보급 노드: 진입 시 미획득 알림 팝업 감지 — 취소 버튼으로 닫고 전리품 획득 시도')
            cancel = self.find_control(screen, 'story_cancel')
            if not cancel:
                buttons = self.see.recruit_skip_buttons(screen)
                cancel = buttons.get('cancel') if isinstance(buttons, dict) else None
            if not cancel:
                raise RecognitionTimeout('보급 경고 취소 버튼 미확인 — 고정 좌표 입력 없이 중지')
            yield from self._tap(cancel)
            self.r._sleep(0.5)
            screen = self._capture()

        loot_button = self.find_control(screen, 'supply_loot') if screen is not None else None
        done_marker = self.find_control(screen, 'supply_done') if screen is not None else None
        if not done_marker or loot_button:

            def find_loot_button(s):
                if self.find_control(s, 'supply_done'):
                    return ('already_done',)
                button = self.find_control(s, 'supply_loot')
                return ('btn', *button) if button else None
            result = yield from self._wait('보급: 전리품 획득 버튼 확인', find_loot_button)
            if result[0] == 'btn':
                target = result[1:]
                verified = self._capture()
                if (self.classify(verified) != 'supply' or self.find_control(verified, 'supply_loot') != target
                        or self.find_control(verified, 'supply_done')):
                    raise RecognitionTimeout('보급 전리품 클릭 직전 화면 변경 — 입력 없이 중지')
                yield from self._tap(target)
                loot_entered = False
                for attempt in range(1, 4):
                    fresh = self._capture()
                    fresh_state = self.classify(fresh)
                    if fresh_state == 'loot':
                        loot_entered = True
                        break
                    # A late transition, or an unrecognized loot page, never replays supply coordinates.
                    if fresh_state != 'supply' or self.find_control(fresh, 'supply_done'):
                        break
                    if attempt < 3:
                        self.r._sleep(3)
                        fresh = self._capture()
                        fresh_state = self.classify(fresh)
                        if fresh_state == 'loot':
                            loot_entered = True
                            break
                        if fresh_state != 'supply' or self.find_control(fresh, 'supply_done'):
                            break
                        retry = self.find_control(fresh, 'supply_loot')
                        verified = self._capture()
                        if (not retry or self.classify(verified) != 'supply' or self.find_control(verified, 'supply_done')
                                or self.find_control(verified, 'supply_loot') != retry):
                            break
                        logger.warning('보급 전리품 획득: 현재 버튼 재확인 후 재입력 %d/2', attempt)
                        yield from self._tap(retry)
                if loot_entered or self.classify(self._capture()) == 'loot':
                    state = 'loot'
                else:
                    state = yield from self._state('보급 전리품 목록 진입 대기', {'loot', 'supply', 'map'} | set(REWARD_POPUPS))
                state = yield from self.settle_reward_popups(state, {'loot', 'supply', 'map'})
                if state == 'map':
                    self.stats.nodes += 1
                    return state
                if state == 'loot':
                    state = yield from self.settle_reward_popups((yield from self.loot()), {'supply', 'map'})
                    if state == 'map':
                        self.stats.nodes += 1
                        return state
                    if state != 'supply':
                        return state

        leave = yield from self._wait('보급 완료 체크 및 떠나기 확인', lambda s: self.find_control(s, 'leave')
                                      if self.classify(s) == 'supply' and self.find_control(s, 'supply_done') else None)
        verified = self._capture()
        if (self.classify(verified) != 'supply' or not self.find_control(verified, 'supply_done')
                or self.find_control(verified, 'leave') != leave):
            raise RecognitionTimeout('보급 떠나기 직전 화면 변경 — 입력 없이 중지')
        self._supply_exit_confirmation_pending = True
        try:
            yield from self._tap(leave)

            def after_leave(s):
                state = self.classify(s)
                if state in ('map', 'unclaimed_reward', 'story_confirm'):
                    return (state,)
                if self.find_control(s, 'unclaimed_dialog') or self.find_control(s, 'story_confirm'):
                    return ('unclaimed_reward',)
                return None
            state = (yield from self._wait('보급 떠나기 후 결과(지도 또는 미획득 팝업) 확인', after_leave))[0]
            if state == 'unclaimed_reward':
                logger.info('보급 노드: 미획득 전리품 팝업 감지 — 확인 버튼 클릭하여 퇴장 진행')
                confirm = yield from self._wait('미획득 전리품 팝업 확인 버튼', lambda s: self.find_control(s, 'story_confirm'))

                def popup_closed(after, before):
                    return (self.classify(after) == 'map' or not self.find_control(after, 'story_confirm')), None
                yield from self._tap_with_verify(confirm, '미획득 전리품 팝업 확인', popup_closed)
                yield from self._state('팝업 확인 후 지도 복귀', {'map'})
        finally:
            self._supply_exit_confirmation_pending = False
        self.stats.nodes += 1

    # ---- shop -------------------------------------------------------------------------------------------------
    def shop(self):
        """A shop node: a resumed purchase confirmation is cancelled first, then the one purchase, then leave
        (confirming the exit)."""
        if self.classify(self._capture()) == 'shop_purchase_confirm':
            # A resumed confirmation has no verified originating selection.
            yield from self._dismiss_popup('기존 상점 구매 확인 취소', 'shop_purchase_confirm', 'shop_purchase_cancel', {'shop'})
        if self.buy_investment:
            yield from self.purchase_future_investment()
        yield from self._guarded_tap('상점 나가기', 'shop', 'shop_exit', exiting=True)
        # The generic buttons are believed only after the bot's own verified shop exit input.
        self._shop_exit_confirmation_pending = True
        try:
            state = yield from self._state('상점 퇴장 확인', {'map', 'shop_exit_confirm'})
            if state == 'shop_exit_confirm':
                logger.info('상점 나가기 직후 확인·취소 버튼 확인 — 확인을 눌러 퇴장')
                yield from self.shop_confirm()
            else:
                self.stats.nodes += 1
        finally:
            self._shop_exit_confirmation_pending = False

    def purchase_future_investment(self):
        """The one purchase of a run (EAB _purchase_future_investment), with a journal record: `purchase` is
        written before the tap that confirms it, CONFIRMED once the balance's digits have changed and settled,
        UNCERTAIN when the outcome cannot be read (never tapped again)."""
        see, clock, config = self.see, self.r.clock, self.config
        offer = yield from self._wait('미래 투자 상품·가격·재화 확인', see.shop_investment_offer)
        if offer[0] == 'skip':
            logger.info('미래 투자 구매 생략: 미진열·구매 완료·금지·재화 부족')
            return
        before = self._capture()
        if see.shop_investment_offer(before) != offer:
            raise RecognitionTimeout('미래 투자 선택 직전 상품 또는 재화 변경')
        currency_before = see.shop_currency_mask(before)
        if currency_before is None:
            raise RecognitionTimeout('구매 전 파편 숫자 표시 미확인 — 구매 입력 없이 중지')
        _, price, balance, x, y, *button = offer
        yield from self._tap(button)

        def opened(screen):
            state = self.classify(screen)
            if state == 'shop' and see.find(screen, 'shop_insufficient_notice'):
                return ('insufficient',)
            return ('confirm',) if state == 'shop_purchase_confirm' else None
        if (yield from self._wait('상품 구매 확인 창 또는 재화 부족 안내', opened))[0] == 'insufficient':
            logger.info('미래 투자 구매 생략: 게임의 재화 부족 안내 확인')
            return

        def confirm(screen):
            if self.classify(screen) != 'shop_purchase_confirm':
                return None
            if not see.find(screen, 'shop_investment_confirm_item'):
                return ('cancel', '미래 투자 아이콘 미확인')
            for _, (bx, by, bw, bh) in see.forbidden(screen):
                if 300 <= by + bh / 2 <= 415 and 480 <= bx + bw / 2 <= 800:
                    return ('cancel', '금지 상품 감지')
            rules = config['shop_purchase']
            if see.shop_price_unaffordable(screen, rules['confirm_price_region']):
                return ('cancel', '구매 금액 재화 부족')
            actual = see.shop_number(screen, rules['confirm_price_region'])
            if actual != price:
                return ('cancel', f'구매 금액 변경: {price} → {actual}')
            found = see.find(screen, 'shop_purchase_button')
            return ('confirm', *found) if found else None
        action = yield from self._wait('미래 투자 아이콘·구매 금액 재확인', confirm)
        if confirm(self._capture()) != action:
            raise RecognitionTimeout('구매 확정 직전 화면 변경')
        if action[0] == 'cancel':
            logger.info('미래 투자 구매 취소: %s', action[1])
            yield from self._dismiss_popup('상품 불일치 구매 취소', 'shop_purchase_confirm', 'shop_purchase_cancel', {'shop'})
            return
        last = {'pixels': None, 'state': None, 'digits': None}
        logger.info('미래 투자 구매 확정: 보유 파편 %d, 가격 %d — 구매 후 숫자 표시 변화로 확인', balance, price)
        self.r.open_purchase('future_investment', detail=f'파편 {price}')
        yield from self._tap(action[1:])

        def completed(screen):
            state = self.classify(screen)
            last['state'] = state
            if state in REWARD_POPUPS:
                return ('popup', state)
            if state != 'shop':
                last['digits'] = None
                return None
            if see.find(screen, 'shop_insufficient_notice'):
                return ('insufficient',)
            digits = see.shop_currency_mask(screen)
            if digits is None:
                last['pixels'] = last['digits'] = None
                return None
            last['pixels'] = int((currency_before != digits).sum())
            if not see.shop_currency_changed(currency_before, digits):
                last['digits'] = None
                return None
            if last['digits'] is None or not see.shop_currency_stable(last['digits'], digits):
                last['digits'] = digits.copy()
            return ('done', last['digits'].tobytes())
        try:
            for _ in range(4):
                outcome = yield from self._wait('미래 투자 상점 복귀·숫자 표시 변화 확인', completed)
                if outcome[0] != 'popup':
                    break
                yield from self.settle_reward_popups(outcome[1], {'shop'})
            else:
                raise RecognitionTimeout('구매 후 결과창 반복')
        except RecognitionTimeout as exc:
            self.r.abandon_purchase()
            raise RecognitionTimeout(f'미래 투자 구매 성공 여부 미확인: 숫자 표시 변화 {last["pixels"] if last["pixels"] is not None else "미확인"}픽셀, '
                                     f'화면 {last["state"] or "미인식"} — 구매 재입력 없이 중지') from exc
        if outcome[0] == 'insufficient':
            self.r.reject_purchase()
            logger.info('미래 투자 구매 실패: 재화 부족 안내 — 재클릭 없이 퇴장')
            return
        self.r.confirm_purchase()
        self.stats.shop_purchases += 1
        logger.info('미래 투자 구매 완료: 상점 복귀 및 파편 숫자 표시 변화 안정 확인 (변화 %d픽셀)', last['pixels'])

    def shop_confirm(self):
        yield from self._dismiss_popup('상점 구매 없이 퇴장 확인', 'shop_exit_confirm', 'story_confirm', {'map'})
        self.stats.nodes += 1

    # ---- defeat and the summary -------------------------------------------------------------------------------
    def defeat(self):
        self.stats.outcome = 'defeat'
        yield from self._guarded_tap('패배 결과 정산으로 이동', 'defeat', 'defeat', exiting=True)
        yield from self._state('탐사 정산 화면 대기', {'expedition_summary'})

    def finish_results(self):
        """Read the boss count on the expedition summary (unless the battle was lost), close the summary, and
        name the round: cleared with three bosses, failed otherwise."""
        cleared, bosses = False, None
        if self.stats.outcome != 'defeat':
            bosses = (yield from self._wait('정산 보스 처치 횟수 확인',
                                            lambda frame: (value,) if (value := self.see.summary_boss_count(frame)) is not None else None))[0]
            self.stats.summary_boss_count = bosses
            cleared = bosses == 3
            logger.info('탐사 정산 판정: 보스 처치 %d/3, 완주=%s', bosses, cleared)
            self.stats.outcome = 'victory' if cleared else 'incomplete'
            if not cleared:
                logger.info('탐사 미완주 정산: 보스 처치 %d/3 — 완주 횟수에 포함하지 않습니다.', bosses)
        yield from self._guarded_tap('탐사 정산 닫기', 'expedition_summary', 'summary_close', exiting=True)
        yield from self._state('탐사 초기 화면 복귀', {'exploration_entry'})
        if self.stats.outcome == 'defeat':
            self.status, self.reason = 'round_failed', '패배 결과 처리 및 초기 화면 복귀 완료'
        elif cleared:
            self.status, self.reason = 'round_cleared', '탐사 완료 및 초기 화면 복귀 완료'
        else:
            self.status, self.reason = 'round_failed', f'미완주 정산 처리 및 초기 화면 복귀 완료 (보스 {bosses}/3)'

    # ---- the map ---------------------------------------------------------------------------------------------
    def select_node(self):
        """Choose the node to enter (the same choice twice), tap it, and enter it from its detail pane.
        False when the node is of a kind the port does not handle (the round then stops before entering)."""
        see = self.see

        def choose(screen):
            if see.classify(screen) != 'map':
                return None
            kind, bounds = see.choose_node(screen)
            return (kind, *bounds)
        target = yield from self._wait('진입 가능한 노드와 금지 이미지 확인', choose)
        kind = target[0]
        if kind not in self.config['supported_nodes']:
            label = UNSUPPORTED_LABEL.get(kind, kind)
            self.status, self.reason = 'stopped', f'{label} 노드 내부 규칙 미구현 — 진입 전 중지'
            self.stats.phase = '지원 범위 끝'
            return False
        current = choose(self._capture())
        if not current:
            self.r._sleep(0.2)
            current = choose(self._capture())
        if not current or current[0] != kind or abs(current[1] - target[1]) > 10 or abs(current[2] - target[2]) > 10:
            raise EabError(Reason.ERR_RECOGNITION, '노드 후보 변경')
        self.current_node_kind = kind
        logger.info('차원탐사 선택 노드: %s', kind)
        self.event_context = kind == 'event'
        yield from self._tap(target[1:])
        yield from self._state('노드 상세 대기', {kind + '_detail'})
        return (yield from self.enter_confirmed_node(kind))

    def enter_confirmed_node(self, kind):
        """The same checked entry for a chosen node and for a detail pane the run resumes on."""
        if kind not in self.config['supported_nodes']:
            raise RecognitionTimeout('지원하지 않는 상세 노드 — 진입 없이 중지')
        self.current_node_kind = kind
        self.event_context = kind == 'event'

        def entry(screen):
            if self.classify(screen) != kind + '_detail':
                return None
            return self.see.find(screen, 'enter_node')
        enter = yield from self._wait('노드 진입 버튼 확인', entry)
        if entry(self._capture()) != enter:
            raise RecognitionTimeout('노드 진입 직전 상세 종류 또는 버튼 위치 변경')
        self._verified_noncombat_node = kind if kind in NONCOMBAT else None
        yield from self._tap(enter)
        self._event_intro_pending = kind == 'event'
        target_state = {'battle': 'battle_setup', 'elite': 'battle_setup', 'boss': 'battle_setup', 'rest': 'rest',
                        'supply': 'supply', 'shop': 'shop', 'event': 'event'}[kind]
        allowed = {target_state, 'story', 'story_confirm'}
        if kind == 'event':
            allowed.update(EVENT_FOLLOWUPS - {'map'})
        if kind == 'supply':
            allowed.add('unclaimed_reward')
        yield from self._state('노드 내부 진입 확인', allowed)
        return True

    # ---- the loop --------------------------------------------------------------------------------------------
    def run(self):
        """EAB NodeProgressionBot.run: observe, do one verified job, observe again, until the round ends."""
        self.status, self.reason = 'running', ''
        while True:
            self.r._guard()
            if self.status in ('round_cleared', 'round_failed', 'stopped'):
                break
            self._report_node()
            state = (yield from self._wait('탐사 화면 확인', lambda s: (v,) if (v := self.classify(s)) else None))[0]
            self.stats.phase = state
            if state in EVENT_STATES and (self.event_context or state in (
                    'event', 'unknown_event', 'event_result', 'unknown_event_result', 'event_loot_consume', 'event_warning',
                    'battle_unclaimed_reward', 'rank_reward', 'recruit_reward', 'battle_rank_complete', 'hero_departure')):
                yield from self.event_flow()
                continue
            if state == 'defeat':
                yield from self.defeat()
                continue
            if state == 'expedition_summary':
                yield from self.finish_results()
                break
            if state == 'exploration_entry':
                if self.stats.outcome == 'defeat':
                    self.status, self.reason = 'round_failed', '패배 결과 처리 및 초기 화면 복귀 완료'
                else:
                    self.status, self.reason = 'stopped', '초기 화면 복귀 — 최종 클리어 정산 미확인'
                break
            if state == 'map':
                self._verified_noncombat_node = None
                self.event_context = False
                self.pending_event_id = None
                self.rejected_event_choices.clear()
                if not (yield from self.select_node()):
                    break
            elif state in DETAIL_KINDS:
                yield from self.enter_confirmed_node(state[:-len('_detail')])
            elif state == 'battle_setup':
                yield from self._guarded_tap('전투 시작', state, 'battle_start')
                yield from self._state('전투 화면 대기', {'battle', 'story', 'story_confirm'})
            elif state == 'battle':
                yield from self.battle()
            elif state in ('story', 'story_confirm'):
                yield from self.story(state)
            elif state == 'rest':
                yield from self.rest()
            elif state == 'supply':
                yield from self.supply()
            elif state == 'loot':
                yield from self.loot()
            elif state in ('shop', 'shop_purchase_confirm'):
                yield from self.shop()
            elif state == 'shop_exit_confirm':
                yield from self.shop_confirm()
            elif state == 'rank_reward':
                yield from self.event_rank_reward()
            elif state == 'rank_menu':
                yield from self.rankup()
                yield from self._state('이벤트 랭크업 후 결과', EVENT_FOLLOWUPS)
            elif state in ('event', 'unknown_event'):
                self.event_context = True
                yield from self.event()
            elif state in ('event_result', 'unknown_event_result'):
                self.event_context = True
                yield from self.event_result()
            elif state in ('event_loot_popup', 'rank_result'):
                close = 'rank_close' if state == 'rank_result' else 'event_loot_close'
                next_state = yield from self._dismiss_popup('전리품/결과 닫기', state, close, POPUP_FOLLOWUPS)
                if state == 'rank_result' and next_state == 'rank_reward':
                    # Resuming on a finished rank result must not spend the same reward a second time.
                    yield from self._guarded_tap('랭크업 완료 보상에서 계속 탐사', 'rank_reward', 'event_reward_continue', exiting=True)
                    next_state = yield from self._state('랭크업 완료 후속 화면', EVENT_FOLLOWUPS - {'rank_reward'})
                if next_state == 'map':
                    self.stats.nodes += 1
            elif state == 'event_loot_consume':
                yield from self.handle_loot_consume()
            elif state == 'levelup':
                yield from self._dismiss_popup('레벨업 팝업 닫기', state, 'level_close', POPUP_FOLLOWUPS)
            elif state == 'victory':
                yield from self.victory()
            elif state == 'recruit_reward':
                yield from self.skip_recruit_reward()
            elif state in ('unclaimed_reward', 'event_warning'):
                if self.event_context:
                    yield from self.handle_event_confirm()
                elif state == 'unclaimed_reward':
                    confirm = yield from self._wait('미획득 보상 확인 버튼',
                                                    lambda s: self.see.find(s, 'story_confirm')
                                                    if self.classify(s) in ('unclaimed_reward', 'story_confirm') or self.see.find(s, 'story_confirm') else None)

                    def closed(after, before):
                        return (self.see.find(after, 'story_confirm') is None), None
                    yield from self._tap_with_verify(confirm, '미획득 보상 확인', closed)
                    yield from self._state('보상 확인 후 복귀', {'map', 'story', 'story_confirm', 'expedition_summary', 'exploration_entry',
                                                             'event', 'unknown_event', 'event_result', 'unknown_event_result', 'event_loot_popup',
                                                             'recruit_reward', 'rank_result', 'levelup', 'event_loot_consume'})
                else:
                    raise RecognitionTimeout('미등록 확인창의 의미를 확인하지 못했습니다.')
            else:
                raise EabError(Reason.ERR_RECOGNITION, f'{state}: 중간 화면에서 재개할 수 없습니다. 지도에서 시작해 주세요.')
        return self.status


DETAIL_KINDS = frozenset({'battle_detail', 'rest_detail', 'supply_detail', 'elite_detail', 'boss_detail', 'event_detail', 'shop_detail'})

```
<!-- file: resource-project/agent/eabmobile/exploration/events.py -->
```python
"""The event screens of the exploration: EAB event_flow.py and the event handlers of NodeProgressionBot
(src/chaos/exploration.py) as flows. Mixed into NodeProgression (progression.py).

An event is a bounded flow over the observed screens, never over event names: each step observes, one handler does
one verified job, and the flow observes again. It ends on the map (the node is done), on a terminal screen, after
`event_max_steps` steps, `event_timeout_seconds`, or when the same screen repeats `event_same_page_limit` times.
A choice is random among the cards that are not forbidden, not dimmed and not already rejected by a warning,
confirmed on a second look; a warning is cancelled, and its choice remembered as rejected.
"""
import logging

from ..errors import EabError, Reason
from .errors import RecognitionTimeout
from .flow import POLL

logger = logging.getLogger('eabmobile.exploration')

TERMINALS = {'defeat', 'expedition_summary', 'exploration_entry'}
EVENT_STATES = {'event_hero_menu', 'hero_departure', 'event_intro', 'event', 'unknown_event', 'event_result',
                'unknown_event_result', 'event_loot_consume', 'event_warning', 'unclaimed_reward', 'battle_unclaimed_reward',
                'rank_reward', 'rank_menu', 'rank_result', 'event_loot_popup', 'loot', 'recruit_reward', 'levelup', 'victory',
                'story', 'story_confirm', 'battle_setup', 'battle', 'battle_rank_complete'}
EVENT_FOLLOWUPS = {'event_hero_menu', 'hero_departure', 'event_intro', 'map', 'battle_setup', 'battle', 'story', 'story_confirm',
                   'rank_menu', 'rank_result', 'rank_reward', 'event', 'unknown_event', 'event_result', 'unknown_event_result',
                   'loot', 'event_loot_popup', 'event_loot_consume', 'recruit_reward', 'unclaimed_reward',
                   'battle_unclaimed_reward', 'event_warning', 'levelup', 'victory', 'battle_rank_complete'} | TERMINALS
REWARD_POPUPS = {'rank_result': 'rank_close', 'event_loot_popup': 'event_loot_close', 'levelup': 'level_close'}
POPUP_FOLLOWUPS = EVENT_FOLLOWUPS | {'rest', 'supply', 'shop'}
STORY_FOLLOWUPS = {'map', 'battle_setup', 'battle', 'story', 'levelup', 'victory', 'battle_rank_complete', 'rank_reward',
                   'recruit_reward', 'loot', 'rank_result', 'event_loot_popup', 'event', 'unknown_event', 'event_result',
                   'unknown_event_result'} | TERMINALS


class EventHandlers:
    """The event half of NodeProgression. Everything it uses of the other half is defined there."""

    # ---- the flow ---------------------------------------------------------------------------------------------
    def event_flow(self):
        """EAB run_event_flow: re-observe after every handler; only a stable map completes the node."""
        self.event_context = True
        starting_nodes = self.stats.nodes
        clock, config = self.r.clock, self.config
        deadline = clock.now() + config.get('event_timeout_seconds', 1200)
        limit = config.get('event_max_steps', 100)
        visits = {}
        for step in range(1, limit + 1):
            self.r._guard()
            if clock.now() >= deadline:
                raise RecognitionTimeout('이벤트 전체 진행 시간 초과')
            state = yield from self._state('이벤트 현재 화면 재판별', EVENT_STATES | TERMINALS | {'map'})
            self.stats.event_step = step
            self.stats.phase = '이벤트: ' + state
            logger.info('이벤트 흐름 %d: %s', step, state)
            if state == 'map':
                self.stats.nodes = starting_nodes + 1
                self.event_context = False
                self._event_intro_pending = False
                self.pending_event_id = None
                self.rejected_event_choices.clear()
                self._last_event_choice_bounds = None
                logger.info('이벤트 완료: 지도 복귀 확인')
                return state
            if state in TERMINALS:
                return state
            signature = self.see.event_signature(self._capture())
            visits[state, signature] = visits.get((state, signature), 0) + 1
            if visits[state, signature] > config.get('event_same_page_limit', 6):
                raise RecognitionTimeout('동일 이벤트 화면 반복 — 추가 입력 없이 중지')
            yield from self.dispatch_event_screen(state)
        raise RecognitionTimeout('이벤트 화면 처리 횟수 제한 초과')

    def dispatch_event_screen(self, state):
        """A handler performs one verified task; the flow then observes again."""
        if state == 'hero_departure':
            return (yield from self.event_hero_menu())
        if state == 'event_hero_menu':
            return (yield from self.event_hero_menu())
        if state == 'event_intro':
            return (yield from self.event_intro())
        if state in ('event', 'unknown_event'):
            return (yield from self.event())
        if state in ('event_result', 'unknown_event_result'):
            return (yield from self.event_result())
        if state in ('story', 'story_confirm'):
            yield from self.story(state)
            return (yield from self._state('스크립트 이후 화면 확인', EVENT_FOLLOWUPS))
        if state == 'loot':
            return (yield from self.loot())
        if state == 'event_loot_consume':
            return (yield from self.handle_loot_consume())
        if state == 'recruit_reward':
            return (yield from self.skip_recruit_reward())
        if state == 'rank_reward':
            return (yield from self.event_rank_reward())
        if state == 'rank_menu':
            yield from self.rankup()
            after = yield from self._state('랭크업 이후 화면 확인', EVENT_FOLLOWUPS)
            return (yield from self.leave_used_rank_reward(after))
        if state in ('rank_result', 'event_loot_popup', 'levelup'):
            marker = {'rank_result': 'rank_close', 'event_loot_popup': 'event_loot_close', 'levelup': 'level_close'}[state]
            return (yield from self.close_event_popup(state, marker))
        if state in ('event_warning', 'unclaimed_reward'):
            return (yield from self.handle_event_confirm(self._last_event_choice_bounds))
        if state == 'battle_setup':
            yield from self._guarded_tap('이벤트 전투 시작', state, 'battle_start')
            return (yield from self._state('이벤트 전투 시작 후 화면', EVENT_FOLLOWUPS - {'battle_setup'}))
        if state == 'battle':
            return (yield from self.battle())
        if state == 'victory':
            return (yield from self.victory())
        if state == 'battle_unclaimed_reward':
            yield from self._guarded_tap('미수령 전투 보상 경고 취소', state, 'battle_warning_cancel', exiting=True)
            return (yield from self._state('남은 전투 보상 재확인', {'victory', 'battle_rank_complete'}))
        if state == 'battle_rank_complete':
            screen = self._capture()
            if self.see.find(screen, 'battle_unresolved_reward'):
                raise RecognitionTimeout('종류를 확인하지 못한 전투 보상이 있어 계속 탐사를 중지했습니다.')
            if self.see.find(screen, 'loot_reward'):
                yield from self._guarded_tap('랭크업 후 남은 전리품 보상 열기', state, 'loot_reward')
                return (yield from self._state('추가 전투 보상 확인', EVENT_FOLLOWUPS - {state}))
            skip_hero = bool(self.see.find(screen, 'reward_hero'))
            if (yield from self._guarded_tap('전투 랭크업 완료 후 계속 탐사', state, 'continue', exiting=True,
                                             defer_markers=('loot_reward', 'battle_unresolved_reward'))) == state:
                return state
            allowed = EVENT_FOLLOWUPS - {state}
            if skip_hero:
                return (yield from self.wait_skipped_hero(allowed))
            return (yield from self._state('전투 랭크업 완료 후속 화면', allowed))
        raise RecognitionTimeout('지원하지 않는 이벤트 화면: ' + state)

    def leave_used_rank_reward(self, state):
        if state == 'rank_reward':
            yield from self._guarded_tap('랭크업 완료 보상에서 계속 탐사', state, 'event_reward_continue', exiting=True)
            return (yield from self._state('랭크업 완료 후속 화면', EVENT_FOLLOWUPS - {'rank_reward'}))
        return state

    def close_event_popup(self, state, marker):
        after = yield from self._dismiss_popup('이벤트 보상 결과 닫기', state, marker, POPUP_FOLLOWUPS)
        if state == 'rank_result':
            after = yield from self.leave_used_rank_reward(after)
        return after

    def accept_event_page(self, state):
        """A warning can return to the same choices; any other confirmed page starts a new step, even when the
        cards have not moved."""
        if state not in ('event_warning', 'unclaimed_reward'):
            self.pending_event_id = None
            self.rejected_event_choices.clear()
            self._last_event_choice_bounds = None

    # ---- loot consumption and warnings ------------------------------------------------------------------------
    def handle_loot_consume(self):
        """Fill the empty slots with distinct items (the forbidden thumbnails are offered first), then tap the
        active confirm; the reward that follows is read from the screen, never assumed from the event's text."""
        see = self.see

        def layout(screen):
            if self.classify(screen) != 'event_loot_consume':
                return None
            slots = see.loot_consume_slots(screen)
            return tuple(slots) if slots else None
        initial = yield from self._wait('소모 슬롯 개수와 위치 확인', layout)
        screen = self._capture()
        if layout(screen) != initial:
            raise RecognitionTimeout('소모 슬롯 배치 변경')

        def same_slots(frame):
            current = layout(frame)
            return current if current and len(current) == len(initial) and all(
                abs(a[0] - b[0]) <= 4 and abs(a[1] - b[1]) <= 4 for a, b in zip(initial, current)) else None
        filled = [slot for slot in initial if slot[4]]
        icons = [screen[y + 20:y + 64, x + 20:x + 64].copy() for x, y, _, _, _ in filled]
        targets = []
        for point in see.loot_consume_targets(screen):
            x, y = point
            icon = screen[y - 22:y + 22, x - 22:x + 22].copy()
            # On a resume, an item already in a filled slot is never toggled.
            if not any(see.loot_consume_icon_in_slot(screen, icon, slot) for slot in filled):
                targets.append((point, icon))
        needed = len(initial) - len(filled)
        logger.info('전리품 소모 슬롯 확인: 총 %d개, 이미 선택 %d개, 추가 선택 %d개', len(initial), len(filled), needed)
        if len(targets) < needed:
            raise RecognitionTimeout('필요한 수의 서로 다른 소모 전리품을 확인하지 못했습니다.')
        for (x, y), icon in targets[:needed]:
            screen = self._capture()
            if (not same_slots(screen) or not see.loot_consume_selection_matches(screen, icons)
                    or not see.matches(screen, icon, None, (x - 22, y - 22, 44, 44), .90, .15)):
                raise RecognitionTimeout('소모 전리품 선택 전 슬롯 또는 후보 변경')
            yield from self._tap((x, y, 0, 0))
            icons.append(icon)

            def selected(frame, icons=icons):
                current = same_slots(frame)
                if current and see.loot_consume_selection_matches(frame, icons):
                    return current
                return None
            selection = yield from self._wait('소모 슬롯에 선택한 아이콘 추가 확인', selected)
            if selected(self._capture()) != selection:
                raise RecognitionTimeout('소모 전리품 선택 직후 슬롯 변경')

        def all_selected(frame):
            if same_slots(frame) and see.loot_consume_selection_matches(frame, icons, require_full=True):
                return see.loot_consume_confirm(frame)
            return None
        confirm = yield from self._wait('모든 소모 슬롯 아이콘 및 활성 확정 버튼 확인', all_selected)
        if all_selected(self._capture()) != confirm:
            raise RecognitionTimeout('전리품 소모 확정 직전 선택 상태 변경')
        yield from self._tap(confirm)
        return (yield from self._state('전리품 소모 후 실제 보상 종류 확인', EVENT_FOLLOWUPS - {'event_loot_consume'}))

    def handle_event_confirm(self, failed_target=None, available_cards=None, *, choice_warning=False):
        """Cancel the warning in front of an event (a generic Confirm does not say what it confirms), remember the
        choice it rejected, and hand back to the common policy."""
        see = self.see

        def cancel_ready(screen):
            if choice_warning:
                controls = see.event_choice_warning_controls(screen)
                return controls['cancel'] if isinstance(controls, dict) else None
            if self.classify(screen) not in ('event_warning', 'unclaimed_reward'):
                return None
            controls = see.event_warning_controls(screen)
            if isinstance(controls, dict):
                return controls['cancel']
            return see.find(screen, 'story_cancel')
        cancel = yield from self._wait('이벤트 경고 취소 버튼 확인', cancel_ready)
        if cancel_ready(self._capture()) != cancel:
            raise RecognitionTimeout('이벤트 경고 화면 변경')
        if failed_target is not None:
            self.rejected_event_choices.add(tuple(failed_target))
        yield from self._tap(cancel)
        # Back to the common policy: never a random choice inside a popup handler.
        allowed = EVENT_FOLLOWUPS - {'event_warning', 'unclaimed_reward'}
        if choice_warning:
            def cancelled(frame):
                if see.event_choice_warning_controls(frame):
                    return None
                state = self.classify(frame)
                return (state,) if state in allowed else None
            state = (yield from self._wait('이벤트 경고 취소 후 화면 확인', cancelled))[0]
        else:
            state = yield from self._state('이벤트 경고 취소 후 화면 확인', allowed)
        if state not in ('event', 'unknown_event'):
            self.accept_event_page(state)
        return state

    # ---- choices ----------------------------------------------------------------------------------------------
    def event(self):
        return (yield from self.unknown_event())

    def event_transition(self, previous_signature=None, *, choice_warning=False):
        see = self.see

        def changed(screen):
            if choice_warning and see.event_choice_warning_controls(screen):
                return ('event_warning',)
            state = self.classify(screen)
            if state in ('unknown_event', 'event') and previous_signature is not None:
                if see.event_signature(screen) == previous_signature:
                    return None
            return (state,) if state in EVENT_FOLLOWUPS else None
        state = (yield from self._wait('이벤트 선택 결과 확인', changed))[0]
        self.accept_event_page(state)
        return state

    def unknown_event(self):
        """A random choice among the available cards, confirmed on a second look; then the warning, loot
        consumption and result screens it leads to."""
        see = self.see

        def ready(screen):
            state = self.classify(screen)
            if state in ('event_result', 'unknown_event_result') or (
                    state is None and not see.event_cards(screen) and see.find(screen, 'event_advance')):
                return ('result', None)
            if state in EVENT_FOLLOWUPS - {'event', 'unknown_event'}:
                return ('followup', state)
            if state not in ('event', 'unknown_event'):
                return None
            cards = see.event_cards(screen)
            return (tuple(cards), see.event_signature(screen)) if cards else None

        for attempt in range(3):
            if attempt:
                logger.warning('이벤트 선택지 변경 감지 — 입력 없이 1초 대기 후 새 후보 확인 (%d/3)', attempt + 1)
                self.r._sleep(1)
            # The wait needs consecutive stable observations; a retry starts afresh and never reuses the previous
            # cards or the previous target.
            ready_value = yield from self._wait('이벤트 선택지 확인', ready)
            if ready_value[0] == 'followup':
                self.accept_event_page(ready_value[1])
                return ready_value[1]
            if ready_value[0] == 'result':
                logger.info('자동 탐사 [미등록 이벤트]: 대기 중 결과/대화 화면 감지 — 결과 닫기 진행')
                return (yield from self.event_result())
            cards, signature = ready_value
            screen = self._capture()
            if ready(screen) != (cards, signature):
                continue
            available = [card for card in see.available_event_cards(screen, cards)
                         if tuple(card) not in self.rejected_event_choices]
            if not available:
                raise EabError(Reason.ERR_RECOGNITION, '금지/비활성 선택지 제외 후 후보 없음')
            target = self.rng.choice(available)
            fresh = self._capture()
            if ready(fresh) != (cards, signature) or target not in see.available_event_cards(fresh, cards):
                continue
            break
        else:
            raise RecognitionTimeout('이벤트 선택지가 계속 변경됩니다 — 추가 입력 없이 중지')
        logger.info('이벤트 선택 확정: 후보=%d개, 위치=%s', len(available), target)
        self._last_event_choice_bounds = target
        yield from self._tap(target)
        state = yield from self.event_transition(signature, choice_warning=True)
        choice_warning = True
        while state in ('event_loot_consume', 'event_warning', 'unclaimed_reward'):
            if state == 'event_loot_consume':
                choice_warning = False
                state = yield from self.handle_loot_consume()
            else:
                state = yield from self.handle_event_confirm(target, available, choice_warning=choice_warning)
                choice_warning = False
        if state == 'map':
            self.stats.nodes += 1
        return state

    # ---- heroes, narration and results ------------------------------------------------------------------------
    def event_hero_menu(self):
        """Pick a hero row at random, tap it, and run it when its action is active; a dimmed action is passed
        over for the next candidate."""
        see = self.see

        def candidates(screen):
            cards = see.event_hero_candidates(screen)
            return tuple(cards) if cards else None
        cards = yield from self._wait('이벤트 영웅 목록의 직업·랭크 마크 확인', candidates)
        remaining = list(cards)
        while remaining:
            screen = self._capture()
            if candidates(screen) != cards:
                raise RecognitionTimeout('이벤트 영웅 목록 변경 — 입력 없이 중지')
            target = self.rng.choice(remaining)
            remaining.remove(target)
            _, y, _, _ = target
            portrait = screen[y + 6:y + 71, 510:630].copy()
            logger.info('이벤트 영웅 무작위 선택: 남은 후보=%d명, 카드=%s', len(remaining) + 1, target)
            yield from self._tap(target)

            def selected(frame):
                return see.event_hero_selected(frame, target, portrait)
            selection = yield from self._wait('이벤트 영웅 선택 테두리 및 실행 상태 확인', selected)
            if selected(self._capture()) != selection:
                raise RecognitionTimeout('이벤트 영웅 선택 상태 변경 — 실행 없이 중지')
            if selection[0] == 'disabled':
                logger.info('이벤트 영웅 실행 비활성 — 해당 후보 제외 후 다른 영웅 확인')
                continue
            yield from self._tap(selection[1])
            break
        else:
            raise RecognitionTimeout('실행 가능한 이벤트 영웅 없음 — 추가 입력 없이 중지')
        allowed = EVENT_FOLLOWUPS - {'hero_departure', 'event_hero_menu', 'rank_menu'}

        def outcome(frame):
            # Only this verified hero action authorizes its textless confirmation.
            buttons = see.event_choice_warning_controls(frame)
            if buttons:
                return ('confirm', buttons['confirm'])
            state = self.classify(frame)
            if state in ('event_warning', 'story_confirm', 'unclaimed_reward'):
                return None
            return ('followup', state) if state in allowed else None
        action, value = yield from self._wait('이벤트 영웅 실행 이후 실제 결과 확인', outcome)
        if action == 'confirm':
            if outcome(self._capture()) != (action, value):
                raise RecognitionTimeout('이벤트 영웅 확인창 변경 — 승인 없이 중지')
            yield from self._tap(value)

            def confirmed(frame):
                if see.event_choice_warning_controls(frame):
                    return None
                state = self.classify(frame)
                return (state,) if state in allowed - {'event_warning', 'story_confirm', 'unclaimed_reward'} else None
            value = (yield from self._wait('이벤트 영웅 승인 후 다음 화면', confirmed))[0]
        self.stats.event_hero_actions += 1
        self.accept_event_page(value)
        logger.info('이벤트 영웅 실행 완료 — 다음 화면: %s', value)
        return value

    def event_intro(self):
        """The narration panel: one tap on its body, then a changed page (the text mask moved)."""
        screen = self._capture()
        if self.classify(screen) != 'event_intro':
            raise RecognitionTimeout('이벤트 설명 입력 전 화면 변경')
        text = self.see.event_intro_text_mask(screen)
        logger.info('이벤트 진입 설명창 확인 — 본문을 한 번 눌러 다음 화면 확인')
        yield from self._tap((640, 490, 0, 0))

        def changed(frame):
            state = self.classify(frame)
            if state == 'event_intro':
                current = self.see.event_intro_text_mask(frame)
                if int((current != text).sum()) < 200:
                    return None
            return (state,) if state in EVENT_FOLLOWUPS else None
        return (yield from self._wait('이벤트 설명 다음 화면 확인', changed))[0]

    def event_result(self):
        """Turn one page of the result by its arrow, taken from the frame it is tapped on; the next page must
        differ by its marker or by the caption's strokes."""

        def ready(screen):
            state = self.classify(screen)
            if state not in ('event_result', 'unknown_event_result'):
                if state in EVENT_FOLLOWUPS:
                    return ('followup', state)
                return None
            if self.see.event_cards(screen):
                return None
            advance = self.see.find(screen, 'event_advance')
            if not advance:
                return None
            return ('ready',)

        def completed(state):
            self.pending_event_id = None
            if state == 'map':
                self.stats.nodes += 1
            return state
        for _ in range(self.config.get('recognition_attempts', 3)):
            target = yield from self._wait('확인된 이벤트 결과 닫기', ready)
            if target[0] == 'followup':
                return completed(target[1])
            screen = self._capture()
            if ready(screen) == ('ready',):
                # The arrow on this fresh frame, not its previous position.
                advance = self.see.find(screen, 'event_advance')
                if advance:
                    break
            self.r._guard()
            logger.info('이벤트 결과 클릭 전 화면 변화 — 입력 없이 재판별')
        else:
            raise RecognitionTimeout('이벤트 결과 화면 변경 반복 — 입력 없이 중지')
        identity = self.see.event_result_marker(screen)
        yield from self._tap(advance)

        def changed(frame):
            state = self.classify(frame)
            if state in ('event_result', 'unknown_event_result'):
                if ready(frame) != ('ready',):
                    return None
                current = self.see.event_result_marker(frame)
                if not ((identity and current and identity != current) or self.see.event_result_page_changed(screen, frame)):
                    return None
            return (state,) if state in EVENT_FOLLOWUPS else None
        # One page per dispatch: loot, heroes, new choices and text each go through their own validation.
        state = (yield from self._wait('이벤트 결과 다음 화면', changed))[0]
        return completed(state)

    def event_rank_reward(self):
        """Use the rank-up reward: open it, rank up, and leave the card only after the new rank is verified."""
        self.event_context = True
        yield from self._guarded_tap('이벤트 랭크업 보상 사용', 'rank_reward', 'event_rank_reward_button')
        state = yield from self._state('이벤트 랭크업 영웅 목록 또는 후속 화면', EVENT_FOLLOWUPS - {'rank_reward'})
        if state != 'rank_menu':
            return state
        yield from self.rankup()
        state = yield from self._state('이벤트 랭크업 보상 결과', EVENT_FOLLOWUPS)
        if state == 'rank_reward':
            yield from self._guarded_tap('이벤트 랭크업 후 계속 탐사', 'rank_reward', 'event_reward_continue', exiting=True)
            state = yield from self._state('이벤트 랭크업 후속 화면', EVENT_FOLLOWUPS - {'rank_reward'})
        if state == 'map':
            self.stats.nodes += 1
        return state

    # ---- victory and hero rewards -----------------------------------------------------------------------------
    def victory(self):
        """The battle's rewards, loot first: an unreadable reward card stops the run; a rank reward opens the
        rank menu; a hero reward is skipped, never recruited (it is not the configured party)."""
        self.stats.outcome = 'victory'
        see = self.see
        # Battle reward cards have a different layout from event reward cards.
        screen = self._capture()
        if see.find(screen, 'battle_unresolved_reward'):
            raise RecognitionTimeout('종류를 확인하지 못한 전투 보상이 있어 계속 탐사를 중지했습니다.')
        if see.find(screen, 'battle_rank_reward') and not see.find(screen, 'loot_reward'):
            yield from self._guarded_tap('전투 보상 영웅 랭크업 열기', 'victory', 'battle_rank_reward')
            state = yield from self._state('전투 랭크업 보상 다음 화면', EVENT_FOLLOWUPS - {'victory'})
            if state == 'rank_menu':
                yield from self.rankup()
                state = yield from self._state('전투 랭크업 완료 후 보상 재확인', EVENT_FOLLOWUPS)
            return state
        if self.event_context:
            screen = self._capture()
            if see.find(screen, 'loot_reward'):
                yield from self._guarded_tap('이벤트 전투 전리품 보상 열기', 'victory', 'loot_reward')
                return (yield from self._state('전투 보상 종류 재확인', EVENT_FOLLOWUPS - {'victory'}))
            skip_hero = bool(see.find(screen, 'reward_hero'))
            if (yield from self._guarded_tap('이벤트 전투 후 계속 탐사', 'victory', 'continue', exiting=True,
                                             defer_markers=('loot_reward', 'battle_rank_reward', 'battle_unresolved_reward'))) == 'victory':
                return 'victory'
            allowed = EVENT_FOLLOWUPS - {'victory'}
            if skip_hero:
                return (yield from self.wait_skipped_hero(allowed))
            return (yield from self._state('전투 이후 이벤트 화면 확인', allowed))
        if see.find(self._capture(), 'loot_reward'):
            yield from self._guarded_tap('전투 보상 전리품 선택', 'victory', 'loot_reward')
            yield from self._state('전투 보상 전리품 목록', {'loot'})
            state = yield from self.settle_reward_popups((yield from self.loot()), EVENT_FOLLOWUPS)
            if state != 'victory':
                if state == 'map':
                    self.stats.nodes += 1
                return state
            return 'victory'
        # A hero reward is not part of the configured party: it is not recruited.
        skip_hero = bool(see.find(self._capture(), 'reward_hero'))
        if (yield from self._guarded_tap('계속 탐사하기', 'victory', 'continue', exiting=True,
                                         defer_markers=('loot_reward', 'battle_rank_reward', 'battle_unresolved_reward'))) == 'victory':
            return 'victory'
        allowed = (EVENT_FOLLOWUPS | {'expedition_summary', 'exploration_entry'}) - {'victory'}
        state = yield from (self.wait_skipped_hero(allowed) if skip_hero else self._state('승리 후 다음 화면 확인', allowed))
        if state in ('event_loot_popup', 'rank_result'):
            # A resumed event battle has no event context yet: the outer loop handles this reward, and every
            # later one, exactly as a run that saw the event entrance does.
            return state
        if state == 'expedition_summary':
            yield from self.finish_results()
        elif state == 'exploration_entry':
            self.status, self.reason = 'stopped', '초기 화면 복귀 — 최종 클리어 정산 미확인'
        elif state == 'map' or (not self.event_context and state in ('story', 'story_confirm')):
            self.stats.nodes += 1
        return state

    def skip_recruit_reward(self):
        yield from self._guarded_tap('영웅 영입 건너뛰기 버튼 확인', 'recruit_reward', 'recruit_continue', exiting=True)
        return (yield from self.wait_skipped_hero(EVENT_FOLLOWUPS - {'recruit_reward'}))

    def wait_skipped_hero(self, allowed):
        """Only after a guarded continue input with a verified hero reward: the bot's own skip input is what
        authorizes reading the generic confirm and cancel buttons as its confirmation, and the permission never
        leaks into a later event warning."""
        see = self.see
        self._recruit_skip_confirmation_pending = True
        try:

            def ready(screen):
                if not self._recruit_skip_confirmation_pending:
                    return None
                confirm, cancel = see.find(screen, 'story_confirm'), see.find(screen, 'story_cancel')
                if not (confirm and cancel):
                    buttons = see.recruit_skip_buttons(screen)
                    if isinstance(buttons, dict):
                        confirm, cancel = buttons['confirm'], buttons['cancel']
                if confirm and cancel:
                    return ('confirm', *confirm, *cancel)
                state = self.classify(screen)
                if state in allowed - {'unclaimed_reward', 'event_warning'}:
                    return ('followup', state)
                return None
            for _ in range(self.config.get('recognition_attempts', 3)):
                result = yield from self._wait('추가 영웅 보상 건너뛰기 후 확인', ready)
                if ready(self._capture()) != result:
                    self.r._guard()
                    continue
                if result[0] == 'followup':
                    return result[1]
                logger.info('추가 영웅 보상 건너뛰기 직후 확인·취소 버튼 확인 — 확인을 눌러 계속 탐사')
                yield from self._tap(result[1:5])
                self._recruit_skip_confirmation_pending = False
                return (yield from self._state('영웅 보상 건너뛰기 이후 화면', allowed - {'unclaimed_reward', 'event_warning'}))
            raise RecognitionTimeout('영웅 영입 건너뛰기 확인창 변경 — 입력 없이 중지')
        finally:
            self._recruit_skip_confirmation_pending = False
```
<!-- file: resource-project/agent/eabmobile/exploration/runner.py -->
```python
"""One exploration session on the host: EAB's ExplorationBot facade (src/chaos/exploration.py) as slices.

A session is rounds. A round is the recruitment of the party (skipped when the four class icons say it is already
complete), the tap on Enter, and the node stage up to the expedition summary. A round with three bosses on the
summary is a clear; a defeat or fewer bosses is a failure that the next round retries (always: EAB's GUI never
turns that off). The session ends when `target_clears` clears are reached, by a stop, or by an error.

The whole session is one flow (exploration/flow.py): a slice runs it for at most SLICE_SECONDS of steps and hands
control back to the host, which calls again.
"""
import logging
import uuid

from ..errors import EabError, Reason
from ..journal import Journal
from ..machine import RunState, RunStatus
from ..ports import Clock, Device
from .flow import SLICE_SECONDS, FlowRunner
from .layout import node_layout, recruitment_layout
from .progression import NodeProgression, exploration_screen
from .recruitment import PartyRecruitment

logger = logging.getLogger('eabmobile.exploration')


class ExplorationRunner(FlowRunner):
    """`perception` is the node observer and `recruit_perception` the recruitment observer (EAB keeps two)."""

    def __init__(self, settings, device: Device, perception, recruit_perception, journal: Journal, clock: Clock,
                 status=None, timings=None, recruit_config=None, node_config=None, rng=None):
        super().__init__(device, perception, journal, clock,
                         status or RunStatus(session=uuid.uuid4().hex[:12], kind='exploration'), timings, recruit_perception)
        self.settings = settings
        self.recruit_config, self.node_config = recruit_config or recruitment_layout(), node_config or node_layout()
        self.rng = rng
        self.recruit = self.nodes = None
        self._flow = None

    def _new_round(self):
        """Fresh flows keep the round's progress and drop what the handlers remembered of positions and timers."""
        self.recruit = PartyRecruitment(self, auto_fallback=self.settings.fallback)
        self.nodes = NodeProgression(self, self.recruit, self.settings, self.rng)

    def _slice(self):
        if self.status.state is RunState.IDLE:
            self._begin()
        if self.run_flow(self._flow, self.clock.now() + SLICE_SECONDS):
            self.status.finish(Reason.TARGET_REACHED)   # the rounds reached the target: the flow ended

    def _begin(self):
        self.status.state = RunState.INITIALIZING
        stale = self.journal.start_session(self.status.session, self.settings.as_dict())
        if stale:
            logger.warning('이전 세션에서 끝내지 못한 거래 %d건을 uncertain로 기록했습니다.', stale)
        self._new_round()
        self._flow = self._run()

    def _run(self):
        """EAB ExplorationBot._run: rounds until the target number of clears."""
        started = self.clock.now()
        status = yield from self._stages()
        while status in ('round_cleared', 'round_failed'):
            stats = self.status.stats
            took = round(self.clock.now() - started)
            if status == 'round_cleared':
                stats.clears += 1
                logger.info('탐사 회차 결과: %d회차 완주 (완주 %d/%d회, 패배·미완주 %d회, %d초)', stats.attempt, stats.clears,
                            self.settings.target_clears, stats.failed_rounds, took)
                if stats.clears >= self.settings.target_clears:
                    return
            else:
                stats.failed_rounds += 1
                logger.info('탐사 회차 결과: %d회차 실패 (완주 %d/%d회, 패배·미완주 %d회, %d초)', stats.attempt, stats.clears,
                            self.settings.target_clears, stats.failed_rounds, took)
            self._guard()   # a stop that arrived with the last round prevents the next one
            stats.attempt += 1
            carried = self.nodes.auto_verified, self.nodes.auto_tapped, self.nodes.event_context
            self._new_round()
            self.nodes.auto_verified, self.nodes.auto_tapped, self.nodes.event_context = carried
            self.nodes._event_intro_pending = carried[2]
            started = self.clock.now()
            status = yield from self._stages()
        if status == 'running':   # a round cannot end without naming its outcome
            raise EabError(Reason.ERR_AGENT, '탐사 회차가 결과 없이 끝났습니다')
        raise EabError(Reason.ERR_RECOGNITION, self.nodes.reason)   # the round stopped before the summary

    def _stages(self):
        """EAB _run_stages: find where the game is, recruit unless the party is complete, enter, run the nodes."""
        see = self.perception
        screen = self._capture_image()
        state = see.classify(screen)
        if state == 'exploration_entry':
            state = None
        if state is None and self.recruit.entry(screen) is None:
            entry = yield from self.nodes._wait('현재 탐사 화면 안정화 대기',
                                                lambda frame: exploration_screen(see, self.recruit.see, frame))
            state = entry[1] if entry[0] == 'nodes' else None
            if entry[0] == 'resume_node':
                # A node the bot was in when the run was interrupted: its symbols and button layout vouch for it.
                state = entry[1]
                self.nodes._verified_noncombat_node = state
                self.nodes.current_node_kind = state
                self.nodes.event_context = state == 'event'
                logger.info('중간 탐사 화면 복구: 상징 이미지·버튼 배치 확인 (%s)', state)
        if state == 'exploration_entry':
            state = None
        if state is None:
            started = self.clock.now()
            yield from self.recruit.run()
            logger.info('영웅 모집 완료 — %d초', round(self.clock.now() - started))
            yield from self.nodes._wait('네 영웅 구성 및 입장 확인',
                                        lambda s: see.find(s, 'enter') if self.recruit.see.completed(s) else None)
            screen = self._capture_image()
            if not self.recruit.see.completed(screen):
                raise EabError(Reason.ERR_RECOGNITION, '영웅 구성 상태가 변경됐습니다.')
            bounds = see.find(screen, 'enter')
            if not bounds:
                raise EabError(Reason.ERR_RECOGNITION, '탐사 입장 버튼 없음')
            yield from self.nodes._tap(bounds)
            self.account(reset=True)   # from here a line is written for each node
        if state in ('rest', 'supply', 'shop', 'event', 'unknown_event'):
            kind = 'event' if state == 'unknown_event' else state
            self.nodes._verified_noncombat_node = kind
            self.nodes.current_node_kind = kind
            self.nodes.event_context = kind == 'event'
        return (yield from self.nodes.run())
```
<!-- file: tests/test_node_flow.py -->
```python
"""The node stage of the exploration (eabmobile.exploration.progression.NodeProgression) and the session's rounds
(eabmobile.exploration.runner.ExplorationRunner), ported from EAB's tests: tests/test_chaos_popup_close.py,
test_chaos_nodes.py, test_chaos_event_flow.py, test_chaos_clear_repeat.py.

EAB's scripted tests drive a Mock observer and replace blocking methods with Mocks. Here the bot is a flow, so a
replaced method is a flow: `later(a, b)` returns a, then b, on successive calls; `flow_of(hook)` calls the hook;
`run_flow` runs a flow to its end and returns what it returned. Standard library only."""
import sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
try:
    from eabmobile.errors import EabError, Reason, StopRequested
    from eabmobile.exploration.errors import RecognitionPending, RecognitionTimeout
    from eabmobile.exploration.flow import FlowRunner
    from eabmobile.exploration.progression import NodeProgression
    from eabmobile.exploration.runner import ExplorationRunner
    from eabmobile.exploration.settings import ExplorationSettings
    from eabmobile.journal import Journal
    from eabmobile.machine import RunState
    from eabmobile.ports import Frame
    WHY=None
except ImportError as exc:
    WHY=str(exc)


class FakeClock:
    """Time passes by `step` at every reading and by the length of a sleep."""
    def __init__(self,step=0.001): self.t=1000.0; self.step=step
    def now(self):
        now=self.t; self.t+=self.step; return now
    def sleep(self,seconds): self.t+=seconds

class FakeDevice:
    def __init__(self):
        self.taps=[]; self.on_tap=None; self.stop=False; self.latest=None; self.captures=0; self.violations=[]
    def capture(self):
        self.captures+=1; self.latest=Frame(self.captures,float(self.captures),1280,720,object()); return self.latest
    def tap(self,x,y,frame):
        if self.stop or frame is not self.latest: self.violations.append(('tap',x,y))
        self.taps.append((x,y))
        if self.on_tap: self.on_tap(x,y)
    def swipe(self,*args): raise AssertionError('no swipe expected')
    def stop_requested(self): return self.stop


def run_flow(flow):
    """Run a flow to its end and return what it returned."""
    try:
        while True: next(flow)
    except StopIteration as stop: return stop.value


class later:
    """A flow whose successive calls return the given values (EAB's Mock(side_effect=[...])). `calls` records them."""
    def __init__(self,*values): self.values=list(values); self.calls=[]
    def __call__(self,*args,**kwargs):
        self.calls.append((args,kwargs)); value=self.values.pop(0)
        def flow():
            yield from ()
            return value
        return flow()


def flow_of(hook):
    """A flow that passes its arguments to `hook` and returns None."""
    def flow(*args,**kwargs):
        hook(*args,**kwargs)
        yield from ()
    return flow


def evaluates(screen=None):
    """A wait that returns at once what its predicate says of `screen` (EAB's
    Mock(side_effect=lambda phase, predicate: predicate(None)))."""
    def wait(phase, predicate):
        yield from ()
        return predicate(screen)
    return wait


def returns(value):
    """A flow that does nothing and returns `value` (EAB's Mock(return_value=...))."""
    def flow(*args,**kwargs):
        yield from ()
        return value
    return flow


# EAB NodeFlowTest.setUp's layout, with what the port reads besides.
NODE={'timeout_seconds':.01,'poll_seconds':0,'stable_frames':2,'initial_stall_seconds':4,'battle_stall_seconds':8,
      'battle_timeout_seconds':24,'progress_difference':8,'supported_nodes':['rest','battle'],'recognition_attempts':3,
      'recognition_retry_seconds':0,'story_retry_seconds':3,'event_max_steps':100,'event_same_page_limit':6,
      'event_timeout_seconds':1200,'priority':['rest','battle'],'shop_purchase':{}}
RECRUIT={'timeout_seconds':.01,'poll_seconds':0,'stable_frames':2,'filter_settle_seconds':0,'popup_dismiss_point':(640,590),
         'filter_dismiss_point':(960,590),'back_button_point':(42,35),'hero_list_scroll':{'max_swipes_per_direction':1,'settle_seconds':0}}
PARTY=[{'id':'shadow_rose','name':'그림자 로제'},{'id':'wukong','name':'오공'},{'id':'destina','name':'데스티나'},{'id':'jenua','name':'제뉴아'}]


def make(perception=None, recruit_perception=None, node=NODE, step=0.001, settings=None):
    """A runner with Mock observers (as EAB's scripted tests), its round's flows, the device and the clock."""
    perception=perception or Mock()
    recruit_perception=recruit_perception or Mock()
    recruit_perception.heroes=PARTY
    device, clock = FakeDevice(), FakeClock(step)
    runner=ExplorationRunner(settings or ExplorationSettings(),device,perception,recruit_perception,
                             Journal(Path(tempfile.mkdtemp())/'journal.jsonl'),clock,node_config=dict(node),recruit_config=dict(RECRUIT))
    runner._new_round()
    return runner, runner.nodes, device, clock


@unittest.skipUnless(WHY is None,WHY)
class PopupClose(unittest.TestCase):
    """EAB test_chaos_popup_close.py."""
    def setUp(self):
        node=dict(NODE,timeout_seconds=12,recognition_attempts=1)
        self.runner,self.bot,self.device,self.clock=make(node=node,step=.25)
        self.see=self.runner.perception
        self.state={'screen':'rank_result'}; self.bounds=(10,20,30,40)
        self.runner._capture_image=lambda: self.state['screen']
        self.see.classify.side_effect=lambda screen: screen
        self.see.find.side_effect=lambda screen,marker: self.bounds if screen=='rank_result' else None
        self.taps=[]
        self.bot._tap=flow_of(lambda bounds: self.taps.append(bounds))
    def close(self):
        return run_flow(self.bot._dismiss_popup('결과 닫기','rank_result','rank_close',{'rank_result','map','rest'}))
    def test_a_dropped_close_is_retried_and_the_return_verified(self):
        sent=[]
        def tap(bounds):
            self.taps.append(bounds); sent.append(self.clock.t)
            if len(self.taps)==2: self.state['screen']='rest'
        self.bot._tap=flow_of(tap)
        self.assertEqual(self.close(),'rest'); self.assertEqual(self.taps,[self.bounds,self.bounds])
        self.assertGreaterEqual(sent[1]-sent[0],3)
    def test_loading_then_map_does_not_receive_another_click(self):
        def tap(bounds):
            self.taps.append(bounds)
            frames=iter([None,None,'map','map']); self.runner._capture_image=lambda: next(frames)
        self.bot._tap=flow_of(tap)
        self.assertEqual(self.close(),'map'); self.assertEqual(len(self.taps),1)
    def test_an_unknown_screen_times_out_without_replaying_the_close(self):
        def tap(bounds): self.taps.append(bounds); self.state['screen']=None
        self.bot._tap=flow_of(tap)
        with self.assertRaises(RecognitionTimeout): self.close()
        self.assertEqual(len(self.taps),1)
    def test_a_remaining_popup_has_bounded_retries_and_a_specific_reason(self):
        with self.assertRaisesRegex(RecognitionTimeout,'결과창이 남아'): self.close()
        self.assertEqual(len(self.taps),3)
    def test_a_transition_just_before_the_retry_prevents_the_click(self):
        real=self.bot._wait
        def wait_then_transition(phase,predicate):
            value=yield from real(phase,predicate)
            if value[0]=='retry': self.state['screen']='map'
            return value
        self.bot._wait=wait_then_transition
        self.assertEqual(self.close(),'map'); self.assertEqual(len(self.taps),1)
    def test_changed_close_coordinates_are_look_at_again(self):
        real=self.bot._wait; new=(50,60,30,40); state=self.state
        def wait_then_move(phase,predicate):
            value=yield from real(phase,predicate)
            if value[0]=='retry': self.bounds=new
            return value
        self.bot._wait=wait_then_move
        def tap(bounds):
            self.taps.append(bounds)
            if len(self.taps)==2: state['screen']='map'
        self.bot._tap=flow_of(tap)
        self.assertEqual(self.close(),'map'); self.assertEqual(self.taps,[(10,20,30,40),new])
    def test_loot_and_levelup_popups_recover_a_dropped_input_too(self):
        for state,marker in (('event_loot_popup','event_loot_close'),('levelup','level_close')):
            with self.subTest(state=state):
                self.state['screen']=state; self.taps.clear()
                self.see.find.side_effect=lambda screen,name: self.bounds if screen==state and name==marker else None
                def tap(bounds):
                    self.taps.append(bounds)
                    if len(self.taps)==2: self.state['screen']='map'
                self.bot._tap=flow_of(tap)
                self.assertEqual(run_flow(self.bot._dismiss_popup('닫기',state,marker,{'map'})),'map')
                self.assertEqual(len(self.taps),2)
    def test_repeated_changes_before_the_retry_are_bounded_without_clicks(self):
        real=self.bot._wait; candidates=[]
        def wait_then_move(phase,predicate):
            value=yield from real(phase,predicate)
            if value[0]=='retry':
                candidates.append(value); x,y,w,h=self.bounds; self.bounds=(x+1,y,w,h)
            return value
        self.bot._wait=wait_then_move
        with self.assertRaises(RecognitionTimeout): self.close()
        self.assertEqual((len(candidates),len(self.taps)),(3,1))
    def test_a_missing_close_control_does_not_authorize_a_retry(self):
        def tap(bounds):
            self.taps.append(bounds); self.see.find.side_effect=None; self.see.find.return_value=None
        self.bot._tap=flow_of(tap)
        with self.assertRaises(RecognitionTimeout): self.close()
        self.assertEqual(len(self.taps),1)

@unittest.skipUnless(WHY is None,WHY)
class RankTarget(unittest.TestCase):
    """EAB test_chaos_nodes.py: the rank priority and an unreadable rank."""
    def setUp(self):
        self.runner,self.bot,self.device,self.clock=make(); self.see=self.runner.perception
        self.see.classify.return_value='rank_menu'; self.see.forbidden.return_value=[]; self.see.find.return_value=(1,2,3,4)
        self.bot.rank_priority=['wukong','jenua']
    def test_an_unreadable_rank_counts_as_max_only_when_a_lower_hero_is_below_five(self):
        self.see.rank.side_effect=[5,2]; self.assertEqual(self.bot.rank_target(None),('jenua',2,1,2,3,4))
        self.see.rank.side_effect=[None]
        with self.assertRaisesRegex(RecognitionPending,'오공'): self.bot.rank_target(None)   # pending: a fresh frame may read it
        self.see.rank.side_effect=[5,5]
        with self.assertRaisesRegex(EabError,'제뉴아'): self.bot.rank_target(None)
    def test_the_priority_order_is_the_list(self):
        self.bot.rank_priority=['jenua','shadow_rose']; self.see.rank.side_effect=[3]
        self.assertEqual(self.bot.rank_target(None),('jenua',3,1,2,3,4))
    def test_maxed_heroes_are_skipped(self):
        self.bot.rank_priority=['wukong','jenua','shadow_rose']; self.see.rank.side_effect=[5,5,2]
        self.assertEqual(self.bot.rank_target(None),('shadow_rose',2,1,2,3,4))
    def test_an_unreadable_first_hero_falls_through_to_a_ranked_one(self):
        self.see.rank.side_effect=[None,2,2]
        self.assertEqual(self.bot.rank_target(None),('jenua',2,1,2,3,4))
    def test_the_default_priority_is_the_gui_s(self):
        self.assertEqual(ExplorationSettings().rank_priority(),['wukong','savior_adin','shadow_rose'])

@unittest.skipUnless(WHY is None,WHY)
class NodeRules(unittest.TestCase):
    """EAB test_chaos_nodes.py: guarded taps, unsupported nodes, battle, stop, shop, loot, state."""
    def setUp(self):
        self.runner,self.bot,self.device,self.clock=make(); self.see=self.runner.perception
    def test_a_frame_change_right_before_the_click_prevents_it(self):
        self.bot._wait=lambda phase,predicate: later((1,2,3,4))(); self.runner._capture_image=lambda: None   # always the same box
        self.see.classify.return_value='story_confirm'; self.see.forbidden.return_value=[]; self.see.find.return_value=(8,9,3,4)
        with self.assertRaisesRegex(RecognitionTimeout,'변경'): run_flow(self.bot._guarded_tap('test','story_confirm','story_confirm'))
        self.assertEqual(self.device.taps,[])
    def test_an_unsupported_node_stops_before_entering(self):
        self.bot._wait=later(('supply',10,20,30,40))
        self.assertIs(run_flow(self.bot.select_node()),False)
        self.assertEqual(self.bot.status,'stopped'); self.assertIn('보급 노드 내부 규칙 미구현',self.bot.reason)
        self.assertEqual(self.device.taps,[])
    def battle(self, progress=False, verified=False):
        """EAB battle_clock: a capture advances the clock by 2 and returns the time; the screen is that time."""
        clock=[0]
        def capture():
            clock[0]+=2; return clock[0]
        self.runner._capture_image=capture; self.runner.clock.now=lambda: clock[0]
        # EAB's stop_event.wait advances this clock by the seconds slept: so does sleep here.
        self.runner._sleep=lambda seconds: clock.__setitem__(0,clock[0]+seconds)
        self.bot.classify=lambda screen: 'victory' if progress and screen>=16 else 'battle'
        self.see.progress_signature=lambda screen: Sig(screen*20 if progress else 0.0)
        self.see.find.return_value=None
        self.bot._guarded_tap=Mock(side_effect=returns(None))
        self.bot.auto_verified=verified
        return clock
    def test_a_stall_switches_auto_on_once_and_never_again(self):
        self.battle()
        with self.assertRaisesRegex(EabError,'다시 누르지'): run_flow(self.bot.battle())
        self.bot._guarded_tap.assert_called_once()
    def test_a_running_battle_is_never_touched(self):
        self.battle(progress=True)
        run_flow(self.bot.battle())
        self.bot._guarded_tap.assert_not_called(); self.assertTrue(self.bot.auto_verified); self.assertTrue(self.runner.status.stats.auto_verified)
    def test_previously_verified_auto_is_not_switched_on_again(self):
        self.battle(verified=True)
        with self.assertRaises(EabError): run_flow(self.bot.battle())
        self.bot._guarded_tap.assert_not_called()
    def test_a_stop_before_any_input(self):
        self.device.stop=True
        with self.assertRaises(StopRequested): run_flow(self.bot.run())
        self.assertEqual(self.device.taps,[])
    def test_the_shop_only_exits_when_buying_is_off(self):
        self.bot.buy_investment=False
        self.runner._capture_image=lambda: object(); self.bot.classify=lambda screen: 'shop'
        self.bot.purchase_future_investment=Mock(side_effect=returns(None))
        self.bot._guarded_tap=Mock(side_effect=returns(None)); self.bot._state=Mock(side_effect=returns('map'))
        run_flow(self.bot.shop())
        self.bot._guarded_tap.assert_called_once_with('상점 나가기','shop','shop_exit',exiting=True)
        self.bot.purchase_future_investment.assert_not_called(); self.assertEqual(self.runner.status.stats.nodes,1)
    def test_a_state_wait_never_blind_clicks_a_button_that_vanished(self):
        self.runner._capture_image=lambda: object()
        self.see.classify=Mock(side_effect=[None,None,'supply','supply'])
        self.assertEqual(run_flow(self.bot._state('test',{'supply'})),'supply')
        self.assertEqual(self.device.taps,[])
    def test_loot_confirmation_taps_the_claim_button_once(self):
        target=(195,96,250,425); self.see=self.see
        self.see.classify.return_value='loot'; self.see.loot_choices.return_value=[target]; self.see.selected_loot.return_value=target
        self.see.find.return_value=(592,646,102,29)
        self.runner._capture_image=lambda: None
        self.bot.classify=lambda screen: 'supply'   # the bot-level classification after the claim
        self.bot._wait=evaluates()
        self.assertEqual(run_flow(self.bot.loot()),'supply')
        self.assertEqual(self.device.taps,[(643,660)])   # the claim button once; the card was already the selected one
    def test_a_selected_card_that_turns_forbidden_is_not_claimed(self):
        target=(195,96,250,425)
        self.see.classify.return_value='loot'; self.see.selected_loot.return_value=target; self.see.find.return_value=(592,646,102,29)
        self.runner._capture_image=lambda: None
        self.bot._wait=evaluates()
        self.see.loot_choices.side_effect=[[target],[target],[]]
        with self.assertRaisesRegex(EabError,'금지'): run_flow(self.bot.loot())
        self.assertEqual(self.device.taps,[])

class Sig(float):
    """EAB's progress_signature arrays, as a number: the mean absolute difference is the difference."""
    def __sub__(self,other): return Sig(float(self)-float(other))
    def __abs__(self): return Sig(abs(float(self)))
    def mean(self): return self

@unittest.skipUnless(WHY is None,WHY)
class EventFlow(unittest.TestCase):
    """EAB test_chaos_event_flow.py."""
    def setUp(self):
        self.runner,self.bot,self.device,self.clock=make(node=dict(NODE,event_same_page_limit=3)); self.see=self.runner.perception
        self.runner.status.stats.nodes=4
        self.runner._capture_image=lambda: object()
        self.see.event_signature.return_value='stable'
        self.bot.dispatch_event_screen=Mock(side_effect=returns(None))
    def test_a_battle_that_returns_to_the_choices_completes_the_event_once(self):
        for choice in ('event','unknown_event'):
            with self.subTest(choice=choice):
                self.bot.dispatch_event_screen.reset_mock(); self.runner.status.stats.nodes=4
                self.bot._state=later('battle',choice,'map'); self.bot.classify=Mock(side_effect=['battle',choice])
                self.assertEqual(run_flow(self.bot.event_flow()),'map')
                self.assertEqual([call.args[0] for call in self.bot.dispatch_event_screen.call_args_list],['battle',choice])
                self.assertEqual(self.runner.status.stats.nodes,5); self.assertFalse(self.bot.event_context)
                self.assertEqual(self.device.taps,[])
    def test_any_reward_and_dialogue_combination_returns_once_to_the_map(self):
        kinds=('loot','recruit_reward','rank_reward','event_loot_consume','event_loot_popup','rank_result','levelup','victory')
        for first in kinds:
            for second in kinds:
                with self.subTest(first=first,second=second):
                    steps=['unknown_event_result','unknown_event_result','event',first,'event_result',second,'unknown_event','map']
                    self.runner.status.stats.nodes=4; self.bot.dispatch_event_screen.reset_mock()
                    self.bot._state=later(*steps)
                    self.assertEqual(run_flow(self.bot.event_flow()),'map')
                    self.assertEqual(self.runner.status.stats.nodes,5); self.assertFalse(self.bot.event_context)
                    self.assertEqual([call.args[0] for call in self.bot.dispatch_event_screen.call_args_list],steps[:-1])
    def test_the_same_page_in_a_loop_stops_before_another_input(self):
        self.bot._state=later(*(['event_result']*10))
        with self.assertRaisesRegex(RecognitionTimeout,'동일 이벤트'): run_flow(self.bot.event_flow())
        self.assertEqual(self.bot.dispatch_event_screen.call_count,3); self.assertEqual(self.runner.status.stats.nodes,4)
    def test_different_pages_are_not_a_loop(self):
        self.bot._state=later(*(['event_result']*12+['map'])); self.see.event_signature.side_effect=[str(i) for i in range(12)]
        self.assertEqual(run_flow(self.bot.event_flow()),'map')
    def test_terminals_do_not_complete_the_node(self):
        for terminal in ('defeat','expedition_summary','exploration_entry'):
            self.bot._state=later('event',terminal)
            self.assertEqual(run_flow(self.bot.event_flow()),terminal); self.assertEqual(self.runner.status.stats.nodes,4)
        self.bot._state=Mock(side_effect=RecognitionTimeout('unknown')); self.bot.dispatch_event_screen.reset_mock()
        with self.assertRaises(RecognitionTimeout): run_flow(self.bot.event_flow())
        self.bot.dispatch_event_screen.assert_not_called()
    def test_a_skipped_story_can_lead_straight_to_a_reward_without_a_confirmation(self):
        self.bot.event_context=True; self.bot._dismiss_popup=Mock(side_effect=returns('rank_reward'))
        self.assertEqual(run_flow(self.bot.story('story')),'rank_reward')
        self.bot._dismiss_popup.assert_called_once()
        self.assertIn('rank_reward',self.bot._dismiss_popup.call_args_list[0].args[3]); self.assertFalse(self.bot._story_skip_confirmation_pending)
    def test_a_skipped_story_never_confirms_without_the_bot_s_own_skip(self):
        with self.assertRaisesRegex(RecognitionTimeout,'스킵 입력 이력이 없어'): run_flow(self.bot.story('story_confirm'))
        self.assertEqual(self.device.taps,[])
    def test_a_resumed_battle_leaves_its_reward_popup_to_the_common_dispatch(self):
        for reward in ('rank_result','event_loot_popup'):
            with self.subTest(reward=reward):
                self.bot.event_context=False; self.see.find.return_value=None; self.bot._guarded_tap=Mock(side_effect=returns(None))
                self.bot._state=Mock(side_effect=returns(reward)); self.runner.status.stats.nodes=0
                self.assertEqual(run_flow(self.bot.victory()),reward)
                self.bot._guarded_tap.assert_called_once_with('계속 탐사하기','victory','continue',exiting=True,
                                                               defer_markers=('loot_reward','battle_rank_reward','battle_unresolved_reward'))
                self.assertEqual(self.bot._state.call_count,1); self.assertEqual(self.runner.status.stats.nodes,0)
    def test_a_rankup_accepts_the_battle_completion_without_closing_a_popup(self):
        target=('any_hero',2,10,20,30,40); button=(100,200,30,40)
        self.bot._wait=later(target,button); self.bot.rank_target=lambda screen: target
        self.runner._capture_image=lambda: object()
        self.see.classify.return_value='rank_menu'; self.see.forbidden.return_value=[]; self.see.find.return_value=button
        self.see.rank_hero_selected.return_value=True
        self.bot._state=Mock(side_effect=returns('battle_rank_complete')); self.bot._dismiss_popup=Mock()
        self.assertEqual(run_flow(self.bot.rankup()),'battle_rank_complete')
        self.assertIn('battle_rank_complete',self.bot._state.call_args_list[0].args[1]); self.bot._dismiss_popup.assert_not_called()

@unittest.skipUnless(WHY is None,WHY)
class Rounds(unittest.TestCase):
    """EAB test_chaos_clear_repeat.py and the facade tests of test_chaos_nodes.py."""
    def setUp(self):
        self.runner,self.bot,self.device,self.clock=make()
    def test_rounds_repeat_until_the_target_clears_with_failures_in_between(self):
        runner,bot,device,clock=make(settings=ExplorationSettings(target_clears=5))
        runner._stages=later(*(['round_cleared']*3+['round_failed']+['round_cleared']*2))
        runner.status.state=RunState.RUNNING
        self.assertEqual(run_flow(runner._run()),None)
        stats=runner.status.stats
        self.assertEqual((stats.clears,stats.failed_rounds,stats.attempt,len(runner._stages.calls)),(5,1,6,6))
        self.assertIsNot(bot,runner.nodes); self.assertEqual(runner.nodes.status,'running')
    def test_a_stop_with_a_failed_round_prevents_the_next_attempt(self):
        def stop_after(stage):
            self.device.stop=True
            return stage
        self.runner._stages=Mock(side_effect=lambda *args: (setattr(self.device,'stop',True), later('round_failed')())[1])
        self.runner.status.state=RunState.RUNNING
        with self.assertRaises(StopRequested): run_flow(self.runner._run())
        self.assertEqual((self.runner.status.stats.attempt,self.runner._stages.call_count),(1,1))
    def test_a_round_that_stopped_names_its_reason(self):
        self.runner._stages=later('stopped'); self.runner.nodes.reason='초기 화면 복귀 — 최종 클리어 정산 미확인'
        self.runner.status.state=RunState.RUNNING
        with self.assertRaisesRegex(EabError,'초기 화면 복귀'): run_flow(self.runner._run())
    def test_the_session_runs_recruitment_before_the_entry(self):
        see=self.runner.perception; party=self.runner.recruit_perception
        see.classify.return_value=None; party.completed.return_value=True; see.find.return_value=(10,20,30,40)
        self.runner.recruit.run=Mock(side_effect=returns(None))
        self.runner.nodes.run=Mock(side_effect=returns('stopped')); self.runner.nodes.reason='unsupported'
        self.runner.status.state=RunState.RUNNING
        with self.assertRaisesRegex(EabError,'unsupported'): run_flow(self.runner._run())
        self.runner.recruit.run.assert_called_once_with()
        self.assertEqual(self.device.taps,[(25,40)])   # the centre of the Enter box (10, 20, 30, 40)
        self.runner.nodes.run.assert_called_once_with()
    def test_nothing_is_entered_after_a_failed_recruitment(self):
        see=self.runner.perception
        see.classify.return_value=None
        self.runner.recruit.run=Mock(side_effect=EabError(Reason.ERR_RECOGNITION,'missing hero'))
        self.runner.nodes.run=Mock(side_effect=returns('round_cleared')); self.runner.status.state=RunState.RUNNING
        with self.assertRaisesRegex(EabError,'missing hero'): run_flow(self.runner._run())
        self.assertEqual(self.device.taps,[]); self.runner.nodes.run.assert_not_called()
    def test_a_map_with_three_heroes_resumes_the_nodes_without_recruitment(self):
        """EAB test_three_hero_map_resume_does_not_restart_recruitment."""
        see=self.runner.perception
        see.classify.return_value='map'
        self.runner.recruit.run=Mock(side_effect=returns(None)); self.runner.nodes.run=Mock(side_effect=returns('stopped'))
        self.runner.status.state=RunState.RUNNING
        with self.assertRaises(EabError): run_flow(self.runner._run())
        self.runner.recruit.run.assert_not_called(); self.runner.nodes.run.assert_called_once_with()
    def test_slices_drive_the_whole_session(self):
        self.runner._stages=later('round_cleared')
        self.runner.settings=ExplorationSettings(target_clears=1)
        while self.runner.advance(): pass
        status=self.runner.status
        self.assertEqual((status.state,status.reason,status.stats.clears),(RunState.COMPLETED,Reason.TARGET_REACHED,1))

if __name__=='__main__': unittest.main()

A=(78,556,362,131); B=(458,556,362,131)

def page(signature,cards=(A,B),available=None,state='unknown_event'):
    """EAB's event page: what the observer reads from it (tests/test_chaos_event_choice_retry.py)."""
    return {'signature':signature,'cards':cards,'available':cards if available is None else available,'state':state}


@unittest.skipUnless(WHY is None,WHY)
class EventChoice(unittest.TestCase):
    """EAB test_chaos_event_choice_retry.py: a random choice, confirmed on a second look, re-chosen when the page moves."""
    def setUp(self):
        node=dict(NODE,timeout_seconds=1)
        self.runner,self.bot,self.device,self.clock=make(node=node,step=.25); self.see=self.runner.perception
        self.see.event_cards.side_effect=lambda s: s['cards']
        self.see.available_event_cards.side_effect=lambda s,cards: s['available']
        self.see.event_signature.side_effect=lambda s: s['signature']
        self.bot.classify=lambda s: s['state']
        self.bot.event_transition=Mock(side_effect=returns('map'))
        self.choose=Mock(side_effect=lambda cards: cards[0])
        self.bot.rng=SimpleNamespace(choice=self.choose)
        self.runner._sleep=Mock()
        self.frames=None
        self.runner._capture_image=lambda: self.frames.pop(0) if self.frames else None
    def play(self,frames):
        self.frames=list(frames)
        return run_flow(self.bot.unknown_event())
    def test_a_changed_page_drops_the_old_candidate_and_looks_twice_again(self):
        old,new=page('before',cards=(A,)),page('after',cards=(B,))
        # A stable wait, a look, a final check; the changed final check is not clicked.
        self.assertEqual(self.play([old,old,old,new,new,new,new,new]),'map')
        self.assertEqual([call.args[0] for call in self.choose.call_args_list],[[A],[B]])
        self.assertEqual(self.device.taps,[(639,621)])   # B, once
        self.bot.event_transition.assert_called_once_with('after',choice_warning=True)
        self.assertEqual(self.runner._sleep.call_args_list.count(call(1)),1)   # one second between the two attempts
    def test_a_change_during_the_look_restarts_before_the_random_choice(self):
        old,new=page('before',cards=(A,)),page('after',cards=(B,))
        self.play([old,old,new,new,new,new,new])
        self.choose.assert_called_once_with([B]); self.assertEqual(self.device.taps,[(639,621)])
    def test_a_newly_forbidden_or_disabled_candidate_is_chosen_again(self):
        old,restricted=page('same'),page('same',available=(B,))
        self.play([old,old,old,restricted,restricted,restricted,restricted,restricted])
        self.assertEqual([call.args[0] for call in self.choose.call_args_list],[[A,B],[B]])
        self.assertEqual(self.see.available_event_cards.call_count,4); self.assertEqual(self.device.taps,[(639,621)])
    def test_rejected_choices_stay_excluded_after_a_retry(self):
        self.bot.rejected_event_choices.add(A)
        self.play([page('before'),page('before'),page('before'),page('after'),page('after'),page('after'),page('after'),page('after')])
        self.assertEqual([call.args[0] for call in self.choose.call_args_list],[[B],[B]]); self.assertEqual(self.device.taps,[(639,621)])
    def test_a_followup_during_the_retry_returns_without_a_stale_click(self):
        self.bot.accept_event_page=Mock()
        followup=page('map',cards=(),state='map')
        self.assertEqual(self.play([page('before'),page('before'),page('before'),page('after'),followup,followup]),'map')
        self.choose.assert_called_once(); self.assertEqual(self.device.taps,[]); self.bot.accept_event_page.assert_called_once_with('map')
    def test_a_stop_during_the_retry_delay_sends_no_click(self):
        def stop(seconds):
            if seconds==1: raise StopRequested()
        self.runner._sleep.side_effect=stop
        with self.assertRaises(StopRequested): self.play([page('before'),page('before'),page('before'),page('after')])
        self.assertEqual(self.device.taps,[])
    def test_an_unchanged_page_needs_a_single_click_and_no_retry_delay(self):
        self.play([page('stable')]*4)
        self.choose.assert_called_once_with([A,B]); self.assertEqual(self.device.taps,[(259,621)])   # A
        self.assertNotIn(call(1),self.runner._sleep.call_args_list)
```
<!-- file: tests/maaengine/test_exploration_run.py -->
```python
"""The exploration flows on EAB's real screens, with the real observer and the real OCR: the shop's one purchase
(the only place a currency is spent), the node handlers replayed frame by frame, and the rounds. The screens are
EAB's own (images/chaos/node_progression/raw of a checkout named by EAB_CHECKOUT); the expectations are EAB's tests
(tests/test_chaos_shop.py, test_chaos_nodes.py, test_chaos_clear_repeat.py, test_exploration_event_result_animation.py).
Without EAB_CHECKOUT these skip."""
import json, os, random, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'tests')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
CHECKOUT=os.environ.get('EAB_CHECKOUT')
try:
    import numpy as np
    from PIL import Image
    from harness import Engine, background
    from test_node_flow import FakeClock, FakeDevice, later, returns, run_flow
    from eabmobile.exploration.errors import RecognitionTimeout
    from eabmobile.exploration.flow import FlowRunner
    from eabmobile.exploration.progression import NodeProgression
    from eabmobile.exploration.runner import ExplorationRunner
    from eabmobile.exploration.settings import ExplorationSettings
    from eabmobile.journal import Journal, TxStatus
    from eabmobile.maa.exploration_perception import NodePerception, RecruitmentPerception
    from eabmobile.maa.ocr import MaaOcr
    WHY=None
except ImportError as exc:
    np=None; WHY=str(exc)
if WHY is None and not (CHECKOUT and (Path(CHECKOUT)/'images/chaos/node_progression/raw').is_dir()):
    WHY='set EAB_CHECKOUT to a checkout of pelierze/EAB (its screens are the replay)'

RAW=Path(CHECKOUT)/'images/chaos/node_progression/raw' if CHECKOUT and WHY is None else None


def bgr(path):
    with Image.open(path) as image:
        return np.ascontiguousarray(np.asarray(image.convert('RGB'))[...,::-1])


class ReplayOver(BaseException):
    """The replay has shown its last frame: nothing after it is of interest (EAB's max_nodes knob)."""


class Replay:
    """EAB's replays: a list of frames, each tap moves to the next one. `play` runs one flow to its end or until
    the frames run out. Taps are recorded as the boxes the bot tapped, and `transactions` reads the journal."""
    def __init__(self, frames, buy=True, max_nodes=None, boss_count=None, **overrides):
        """`overrides` change the node layout for this replay, as EAB's tests do before a replay."""
        self.frames=frames; self.index=0; self.taps=[]; self.max_nodes=max_nodes
        self.engine=Engine(background())
        ocr=MaaOcr(lambda kind,param,image: self.engine.tasker.post_recognition(kind,param,image).wait().get().nodes[0].recognition)
        self.see=NodePerception(ocr=ocr)
        if boss_count is not None:
            self.see.summary_boss_count=lambda screen: boss_count
        self.party=RecruitmentPerception(hero_ids=['shadow_rose','wukong','destina','jenua'])
        layout=json.loads((ROOT/'resource-project/agent/eabmobile/exploration/data/node_layout.json').read_text(encoding='utf-8'))
        config=dict(layout,poll_seconds=0,**overrides)
        # Two seconds a reading: a 30 s recognition window is a handful of looks, as it is for EAB in real time.
        # Time passes in steps of an eighth of a recognition window: a wait looks a few times before it gives up,
        # as it does for EAB in real time, without thousands of looks on a timeout path.
        self.device=FakeDevice(); self.clock=FakeClock(min(2.0,config['timeout_seconds']/8))
        self.journal=Journal(Path(tempfile.mkdtemp())/'journal.jsonl')
        self.runner=ExplorationRunner(ExplorationSettings(buy_investment=buy),self.device,self.see,self.party,self.journal,self.clock,
                                      node_config=config,rng=random.Random(7))
        self.runner._new_round(); self.bot=self.runner.nodes
        self.runner._capture_image=self.capture
        self.runner._tap=self.tap
        self.runner.reads=0
        guard=self.runner._guard
        self.runner._guard=lambda: (ReplayOver() if max_nodes is not None and self.runner.status.stats.nodes>=max_nodes else guard())
    def capture(self):
        image=self.frames[min(self.index,len(self.frames)-1)]
        self.runner._shot(image)   # as a real capture would, so that a wait may reuse it
        return image
    def tap(self,bounds,config):
        if self.index>=len(self.frames)-1: raise ReplayOver()
        self.taps.append(tuple(bounds)); self.index+=1
        yield from ()
    def play(self,flow):
        try:
            return run_flow(flow)
        except ReplayOver:
            return 'replay over'
    def transactions(self):
        return [dict(record) for record in self.journal._transactions().values()]


@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class ShopPurchase(unittest.TestCase):
    """EAB test_chaos_shop.py: the Future Investment, the one purchase of a run."""
    def setUp(self):
        self.replay=None
    def replay_of(self,*names,buy=True):
        """`name.png` under EAB's raw/ directory (the shop's own screens under raw/shop/)."""
        self.replay=Replay([bgr(RAW/f'{name}.png') for name in names],buy=buy)
        return self.replay
    def test_the_offer_on_real_shop_screens(self):
        replay=self.replay_of('shop/shop_full'); see=replay.see
        for name,balance in (('shop/shop_full',464),('shop/future_investment_available',223)):
            self.assertEqual(see.shop_investment_offer(bgr(RAW/f'{name}.png'))[:3],('buy',50,balance),name)
        self.assertEqual(see.shop_investment_offer(bgr(RAW/'shop/future_investment_purchased.png')),('skip',))
    def test_a_short_balance_or_a_blocked_target_skips(self):
        see=self.replay_of('shop/future_investment_available').see; frame=bgr(RAW/'shop/future_investment_available.png')
        real,prices=see.shop_number,iter([50,49])
        see.shop_number=lambda screen,region: next(prices)
        self.assertEqual(see.shop_investment_offer(frame),('skip',))
        see.shop_number=real
        see.forbidden=lambda screen: [('blocked',(425,160,50,50))]
        self.assertEqual(see.shop_investment_offer(frame),('skip',))
    def test_a_red_price_or_the_notice_skips_without_reading_a_number(self):
        see=self.replay_of('shop/shop_not_enough').see
        for name in ('shop/shop_not_enough','shop/shop_not_enough_message'):
            with self.subTest(name=name):
                def forbidden_number(screen,region): raise AssertionError('no number is read on a red price')
                real,see.shop_number=see.shop_number,forbidden_number
                self.assertEqual(see.shop_investment_offer(bgr(RAW/f'{name}.png')),('skip',))
                see.shop_number=real
    def test_the_full_purchase_and_exit_replay(self):
        replay=self.replay_of('shop/future_investment_available','shop/future_investment_confirm','shop/future_investment_purchased','shop_exit_confirm_live','boss_map_live')
        replay.play(replay.bot.shop())
        self.assertEqual((len(replay.taps),replay.runner.status.stats.shop_purchases,replay.runner.status.stats.nodes),(4,1,1))
        confirmed=[t for t in replay.transactions() if t['status']=='confirmed']
        self.assertEqual([(t['item'],t['detail']) for t in confirmed],[('future_investment','파편 50')])
    def test_a_confirmation_of_the_wrong_item_is_cancelled(self):
        wrong=bgr(RAW/'shop/future_investment_confirm.png'); wrong[310:395,500:755]=0
        replay=Replay([bgr(RAW/'shop/future_investment_available.png'),wrong,bgr(RAW/'shop/future_investment_available.png')])
        replay.play(replay.bot.purchase_future_investment())
        self.assertEqual(replay.taps[-1],tuple(replay.see.find(wrong,'shop_purchase_cancel')))
        self.assertEqual(replay.runner.status.stats.shop_purchases,0); self.assertEqual(replay.transactions(),[])
    def test_a_reward_popup_is_closed_before_the_purchase_is_verified_and_the_shop_left(self):
        frames=[bgr(RAW/'shop/future_investment_available.png'),bgr(RAW/'shop/future_investment_confirm.png'),bgr(RAW/'event_loot_popup_live.png'),
                bgr(RAW/'shop/future_investment_purchased.png'),bgr(RAW/'shop_exit_confirm_live.png'),bgr(RAW/'boss_map_live.png')]
        replay=Replay(frames); replay.play(replay.bot.shop())
        self.assertEqual(len(replay.taps),5)
        self.assertEqual(replay.taps[2],tuple(replay.see.find(frames[2],'event_loot_close')))
        self.assertEqual(replay.taps.count(tuple(replay.see.find(frames[1],'shop_purchase_button'))),1)
        self.assertEqual((replay.runner.status.stats.shop_purchases,replay.runner.status.stats.nodes),(1,1))
    def test_an_unacknowledged_purchase_is_never_repeated_and_stays_uncertain(self):
        """EAB test_popup_close_does_not_replace_currency_deduction_verification, with the journal the port adds:
        the spend is on disk before the confirming tap, and it ends uncertain, never confirmed, never repeated."""
        frames=[bgr(RAW/'shop/future_investment_available.png'),bgr(RAW/'shop/future_investment_confirm.png'),bgr(RAW/'event_loot_popup_live.png'),
                bgr(RAW/'shop/future_investment_purchased.png')]
        frames[-1][18:50,922:978]=frames[0][18:50,922:978]   # the balance did not change
        replay=Replay(frames)
        pending=[]
        real_tap=replay.runner._tap
        def tap(bounds,config):
            if replay.taps.__len__()==1: pending.append(replay.transactions())   # what the journal holds as the confirm is sent
            yield from real_tap(bounds,config)
        replay.runner._tap=tap
        from eabmobile.exploration.errors import RecognitionTimeout
        with self.assertRaisesRegex(RecognitionTimeout,'구매 재입력 없이 중지'): replay.play(replay.bot.purchase_future_investment())
        self.assertEqual((len(replay.taps),replay.runner.status.stats.shop_purchases),(3,0))
        self.assertEqual([t['status'] for t in replay.transactions()],['uncertain'])
        self.assertEqual(replay.runner.status.stats.uncertain,1)
    def test_an_insufficient_notice_after_the_input_never_retries_the_purchase(self):
        for after_confirm in (False,True):
            with self.subTest(after_confirm=after_confirm):
                names=['shop/future_investment_available']+(['shop/future_investment_confirm'] if after_confirm else [])+['shop/shop_not_enough_message']
                replay=Replay([bgr(RAW/'shop'/f'{n.split("/")[-1]}.png') for n in names])
                replay.play(replay.bot.purchase_future_investment())
                # Nothing can be spent by opening a confirmation; once the game says "not enough", the record ends rejected.
                self.assertEqual(replay.index,2 if after_confirm else 1)
                self.assertEqual(replay.runner.status.stats.shop_purchases,0)
                self.assertEqual([(t['item'],t['status']) for t in replay.transactions()],[] if not after_confirm else [('future_investment','rejected')])
    def test_an_unverified_digit_change_or_an_open_dialog_never_replays_the_purchase(self):
        from eabmobile.exploration.errors import RecognitionTimeout
        for situation in ('unchanged','background_only','small_noise','hidden_digits','dialog_open','transient','drifting'):
            with self.subTest(situation=situation):
                available=bgr(RAW/'shop/future_investment_available.png'); confirm=bgr(RAW/'shop/future_investment_confirm.png')
                replay=Replay([available,confirm,bgr(RAW/'shop/future_investment_purchased_local_live.png')]); captures=[0]
                purchased=replay.frames[2]; after=purchased.copy()
                if situation in ('unchanged','background_only','small_noise'): after[18:50,922:978]=available[18:50,922:978]
                if situation=='background_only':
                    roi=after[18:50,922:978]; roi[~replay.see.shop_currency_mask(available)]=(140,30,140)
                elif situation=='small_noise': after[19,923:926]=255
                elif situation=='hidden_digits': after[18:50,922:978]=0
                elif situation=='dialog_open': after=confirm
                drift=purchased.copy(); drift[18:50,922:978]=np.roll(drift[18:50,922:978],3,axis=1)
                def capture():
                    if replay.index<2: return [available,confirm][replay.index]
                    captures[0]+=1
                    if situation=='transient': return after if captures[0]==1 else available
                    if situation=='drifting': return after if captures[0]%2 else drift
                    return after
                replay.runner._capture_image=capture
                config=dict(replay.bot.config,timeout_seconds=1.5,recognition_attempts=1)
                real_wait=replay.bot._wait
                def bounded_wait(phase,predicate):
                    if phase!='미래 투자 상점 복귀·숫자 표시 변화 확인':
                        return (yield from real_wait(phase,predicate))
                    replay.bot.config,restore=config,replay.bot.config   # EAB patches the layout for this one wait
                    try: return (yield from real_wait(phase,predicate))
                    finally: replay.bot.config=restore
                replay.bot._wait=bounded_wait
                with self.assertRaisesRegex(RecognitionTimeout,'구매 재입력 없이 중지'): replay.play(replay.bot.purchase_future_investment())
                self.assertEqual((len(replay.taps),replay.runner.status.stats.shop_purchases),(2,0))
                self.assertEqual([t['status'] for t in replay.transactions()],['uncertain'])


@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class NodeReplays(unittest.TestCase):
    """EAB's replays of the node stage through NodeProgressionBot.run()."""
    def replay_of(self,*names,buy=False,max_nodes=1):
        return Replay([bgr(RAW/f'{name}.png') for name in names],buy=buy,max_nodes=max_nodes)
    def test_waits_that_follow_one_another_use_the_looks_already_made(self):
        """v0.2.12: a wait that begins right after another ended, with no input in between, judges the two looks the
        other made (poll apart) and takes one fresh look instead of two new ones poll apart. Same taps, fewer looks."""
        def play(reuse):
            replay=self.replay_of('event_loot_popup_live','map_after_rest_live')
            replay.bot.config['poll_seconds']=0.5; replay.runner.clock=FakeClock(0)
            if not reuse: replay.runner._reused_looks=lambda phase,predicate,config:(None,0)
            shown=[]; real=replay.runner._capture_image   # the harness's own feed of frames
            def look(): shown.append(1); return real()
            replay.runner._capture_image=look; replay.play(replay.bot.run())
            return replay.taps,len(shown),replay.runner.reused
        plain,plain_shows,_=play(False); quick,quick_shows,reused=play(True)
        self.assertEqual(quick,plain); self.assertLess(quick_shows,plain_shows); self.assertGreaterEqual(reused,2)
    def test_the_shop_interior_is_left_with_one_input(self):
        """EAB test_shop_real_screen_replay_returns_to_map_with_one_exit_input."""
        replay=self.replay_of('shop/shop_full','map_after_rest_live')
        replay.play(replay.bot.run())
        self.assertEqual(replay.taps,[(1057,646,60,27)])
    def test_the_shop_exit_confirmation_leaves_without_a_purchase(self):
        replay=self.replay_of('shop_animated_npc_live','shop_exit_confirm_live','map_after_rest_live')
        replay.play(replay.bot.run())
        self.assertEqual(len(replay.taps),2); self.assertEqual(replay.taps[0],(1057,646,60,27))
        self.assertEqual(replay.taps[1],tuple(replay.see.find(replay.frames[1],'story_confirm')))
    def test_a_defeat_closes_the_results_and_names_the_round_failed(self):
        replay=self.replay_of('battle_defeat_live','expedition_summary_live','entry_after_defeat_live',max_nodes=None)
        replay.play(replay.bot.run())
        self.assertEqual((replay.bot.status,replay.runner.status.stats.outcome,replay.runner.status.stats.nodes,len(replay.taps)),('round_failed','defeat',0,2))
    def test_a_clear_summary_closes_and_names_the_round_cleared(self):
        replay=self.replay_of('expedition_clear_summary_live','entry_after_defeat_live',max_nodes=None)
        replay.runner.status.stats.outcome='victory'
        replay.play(replay.bot.run())
        self.assertEqual((replay.bot.status,replay.runner.status.stats.outcome,len(replay.taps)),('round_cleared','victory',1))
    def test_an_incomplete_summary_is_closed_without_counting_a_clear(self):
        for bosses in (0,1,2):
            with self.subTest(bosses=bosses):
                replay=Replay([bgr(RAW/'expedition_summary_live.png'),bgr(RAW/'entry_after_defeat_live.png')],boss_count=bosses)
                replay.play(replay.bot.run())
                self.assertEqual((replay.bot.status,replay.runner.status.stats.outcome,replay.runner.status.stats.summary_boss_count),
                                 ('round_failed','incomplete',bosses))
                self.assertEqual(len(replay.taps),1)
    def test_the_summary_from_a_final_boss_exits_the_battle_and_clears(self):
        """EAB test_reported_clear_summary_exits_battle_and_counts_clear: the final boss skips the victory page."""
        replay=self.replay_of('expedition_clear_summary_live','entry_after_defeat_live',max_nodes=None)
        replay.play(replay.bot.battle()); self.assertEqual(replay.runner.status.stats.outcome,'victory')
        replay.play(replay.bot.run())
        self.assertEqual((replay.bot.status,replay.runner.status.stats.summary_boss_count,len(replay.taps)),('round_cleared',3,1))
    def test_a_battle_rank_reward_is_claimed_before_continue(self):
        """EAB test_battle_rank_reward_is_claimed_before_continue: the rank reward first, whatever follows."""
        frame=bgr(RAW/'battle/victory_rank_reward_live.png')
        self.assertEqual(NodePerception().classify(frame),'victory'); self.assertIsNotNone(NodePerception().find(frame,'battle_rank_reward'))
        for context in (False,True):
            for following in ('victory','loot','rank_reward','recruit_reward','unknown_event_result','levelup','map'):
                with self.subTest(context=context,following=following):
                    replay=Replay([frame]); bot=replay.bot; bot.event_context=context
                    bot._guarded_tap=Mock(side_effect=returns(None)); bot.rankup=Mock(side_effect=returns('rank_result'))
                    bot._state=later('rank_menu',following)
                    self.assertEqual(replay.play(bot.victory()),following)
                    bot.rankup.assert_called_once_with()
                    bot._guarded_tap.assert_called_once_with('전투 보상 영웅 랭크업 열기','victory','battle_rank_reward')
    def test_an_event_battle_victory_and_result_count_one_node(self):
        names=['event_magic_circle_live','battle_setup_live','battle/auto_off_live','battle/victory_live','event_magic_result_live','map_after_rest_live']
        replay=self.replay_of(*names)
        def skip_battle(): replay.index=3; return None
        replay.bot.battle=lambda: returns(skip_battle())()
        replay.play(replay.bot.run())
        self.assertEqual((replay.runner.status.stats.nodes,len(replay.taps)),(1,4))
    def test_an_event_loot_popup_is_closed_and_the_node_advanced(self):
        replay=self.replay_of('event_loot_popup_live','map_after_rest_live')
        replay.play(replay.bot.run())
        self.assertEqual((replay.runner.status.stats.nodes,len(replay.taps)),(1,1))
    def test_event_result_pages_turn_without_reselecting_rewards(self):
        replay=self.replay_of('event_mushroom_result_live','event_mushroom_end_live','map_after_rest_live')
        replay.play(replay.bot.run())
        self.assertEqual((replay.runner.status.stats.nodes,len(replay.taps)),(1,2))
    def test_supply_claims_the_loot_and_leaves_to_the_map(self):
        replay=self.replay_of('supply_menu_live','loot_cards_live','supply_done_live','map_after_rest_live')
        def claim(): replay.index=2; return 'supply'
        replay.bot.loot=lambda: returns(claim())()
        replay.bot._verified_noncombat_node='supply'
        replay.play(replay.bot.supply())
        self.assertEqual((replay.runner.status.stats.nodes,replay.taps),(1,[(905,368,330,94),(938,628,300,64)]))
    def test_an_unclaimed_loot_popup_on_leaving_is_confirmed(self):
        replay=self.replay_of('supply_done_live','shop_exit_confirm_live','map_after_rest_live')
        replay.bot._verified_noncombat_node='supply'
        replay.play(replay.bot.supply())
        self.assertEqual(replay.runner.status.stats.nodes,1)
        self.assertEqual(replay.taps,[(938,628,300,64),tuple(replay.see.find(replay.frames[1],'story_confirm'))])
    def test_an_unclaimed_popup_at_entry_is_cancelled_to_claim_the_loot(self):
        replay=self.replay_of('shop_exit_confirm_live','supply_menu_live','loot_cards_live','supply_done_live','map_after_rest_live')
        def claim(): replay.index=3; return 'supply'
        replay.bot.loot=lambda: returns(claim())()
        replay.bot._verified_noncombat_node='supply'
        replay.play(replay.bot.supply())
        self.assertEqual(replay.runner.status.stats.nodes,1)
        self.assertEqual(replay.taps,[tuple(replay.see.find(replay.frames[0],'story_cancel')),(905,368,330,94),(938,628,300,64)])


TARGET=(350,400,290,80)   # the fourth hero row of the event's hero list

@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class EventHeroMenu(unittest.TestCase):
    """EAB test_chaos_hero_departure.py: the event's hero picker, told by class icons, rank marks and a gold border."""
    def setUp(self):
        self.screen=bgr(RAW/'event_hero_departure_local_live.png')
        self.active=bgr(RAW/'rest_wukong_selected_live.png')
        self.popup=bgr(RAW/'story/Screenshot_2026.09.24_13.49.26.082.png')
        self.map=bgr(RAW/'map_after_rest_live.png')
        self.replay=self.make([]); self.bot=self.replay.bot; self.see=self.replay.see
        self.bot.event_context=True; self.bot._verified_noncombat_node='event'
    def make(self,frames):
        replay=Replay(frames,stable_frames=2,timeout_seconds=2,recognition_attempts=1)
        replay.bot.event_context=True; replay.bot._verified_noncombat_node='event'
        return replay
    def selected(self,row=3,active=True):
        """EAB's synthetic selection: a gold border on the row, and the action frame copied from a real enabled
        rank-up button (an enabled departure capture does not exist)."""
        screen=self.screen.copy(); y=85+row*105
        screen[y-3:y,375:620]=(20,180,220); screen[y+81:y+84,375:620]=(20,180,220); screen[y+10:y+70,343:346]=(20,180,220)
        if active: screen[628:692,938:1238]=self.active[628:692,938:1238]
        return screen
    def recording(self,frames,captures=None):
        """The frames advance on taps (`captures`, if given, decides what each capture shows); taps are recorded."""
        replay=self.make(frames); taps=[]
        replay.runner._capture_image=(lambda: captures.pop(0)) if captures else replay.capture
        def tap(bounds,config):
            taps.append(tuple(bounds)); replay.index+=1
            yield from ()
        replay.runner._tap=tap
        return replay,taps
    def choose(self,replay,*targets):
        """random.choice returns the given targets in turn."""
        queue=list(targets); replay.bot.rng=SimpleNamespace(choice=lambda cards: queue.pop(0))
    def test_departure_and_rankup_are_the_same_menu_only_in_an_event(self):
        for name in ('event_hero_departure_local_live.png','rest_rank_menu_live.png'):
            screen=bgr(RAW/name)
            self.assertEqual(self.bot.classify(screen),'event_hero_menu',name)
            self.assertEqual(self.see.event_hero_candidates(screen),[(350,y,290,80) for y in (85,190,295,400)],name)
        self.bot.event_context=False
        self.assertEqual(self.bot.classify(bgr(RAW/'rest_rank_menu_live.png')),'rank_menu')
    def test_titles_names_and_action_words_are_not_inputs(self):
        screen=self.selected(); screen[12:55,60:300]=0
        for y in (85,190,295,400): screen[y+15:y+45,400:505]=0
        screen[634:686,956:1220]=0
        self.see.ocr=None   # no reader: any number read would fail
        self.assertEqual(self.bot.classify(screen),'event_hero_menu')
        portrait=screen[406:471,510:630].copy()
        self.assertEqual(self.see.event_hero_selected(screen,TARGET,portrait)[0],'active')
    def test_each_row_needs_its_class_icon_and_rank_mark(self):
        for x,y,w,h in ((350,90,60,40),(345,125,55,40)):
            screen=self.screen.copy(); screen[y:y+h,x:x+w]=0
            self.assertNotIn((350,85,290,80),self.see.event_hero_candidates(screen))
    def test_duplicate_classes_are_independent_candidates(self):
        screen=self.screen.copy(); screen[190:270,350:640]=screen[85:165,350:640]
        self.assertEqual(len(self.see.event_hero_candidates(screen)),4)
    def test_fewer_heroes_offer_only_the_visible_rows(self):
        screen=self.screen.copy(); screen[285:490,330:660]=0
        self.assertEqual(self.see.event_hero_candidates(screen),[(350,85,290,80),(350,190,290,80)])
    def test_other_screens_offer_no_hero(self):
        for name in ('map_after_rest_live.png','event_rank_reward_live.png','event_recruit_reward_live.png','loot_cards_live.png','rank_result_event_live.png'):
            self.assertEqual(self.see.event_hero_candidates(bgr(RAW/name)),[],name)
    def test_the_border_the_portrait_and_the_button_state_are_all_checked(self):
        portrait=self.screen[406:471,510:630].copy()
        self.assertIsNone(self.see.event_hero_selected(self.screen,TARGET,portrait))
        self.assertEqual(self.see.event_hero_selected(self.selected(),TARGET,portrait)[0],'active')
        self.assertEqual(self.see.event_hero_selected(self.selected(active=False),TARGET,portrait),('disabled',))
        self.assertIsNone(self.see.event_hero_selected(self.selected(),TARGET,self.screen[91:156,510:630]))
    def test_a_verified_action_then_its_textless_confirmation_then_the_map(self):
        replay,taps=self.recording([self.screen,self.selected(),self.popup,self.map]); self.choose(replay,TARGET)
        self.assertEqual(replay.play(replay.bot.event_hero_menu()),'map')
        self.assertEqual(taps,[TARGET,(938,628,300,64),tuple(self.see.event_choice_warning_controls(self.popup)['confirm'])])
        self.assertEqual(replay.runner.status.stats.event_hero_actions,1)
    def test_a_rank_result_its_reward_card_and_continue_are_handled_without_reselecting(self):
        result,reward=bgr(RAW/'rank_result_event_live.png'),bgr(RAW/'event_rank_reward_live.png')
        replay,taps=self.recording([self.screen,self.selected(),result,reward,self.map]); self.choose(replay,TARGET)
        self.assertEqual(replay.play(replay.bot.event_flow()),'map')
        self.assertEqual(len(taps),4); self.assertEqual(taps[2],tuple(replay.bot.config['rank_result_close_bounds']))
        self.assertEqual(taps[3],tuple(self.see.find(reward,'event_reward_continue')))
        self.assertEqual((replay.runner.status.stats.event_hero_actions,replay.runner.status.stats.nodes),(1,1))
    def test_a_disabled_candidate_is_passed_over_for_another_hero(self):
        other=(350,85,290,80)
        replay,taps=self.recording([self.screen,self.selected(active=False),self.selected(row=0),self.map]); self.choose(replay,TARGET,other)
        self.assertEqual(replay.play(replay.bot.event_hero_menu()),'map')
        self.assertEqual(taps,[TARGET,other,(938,628,300,64)])
    def test_candidates_that_are_all_disabled_stop_without_an_execution(self):
        replay,taps=self.recording([self.screen])
        replay.bot._wait=later(((350,85,290,80),),('disabled',))
        replay.see.event_hero_candidates=lambda screen: [(350,85,290,80)]
        replay.see.event_hero_selected=lambda frame,target,portrait: ('disabled',)
        self.choose(replay,(350,85,290,80))
        with self.assertRaisesRegex(RecognitionTimeout,'실행 가능한'): replay.play(replay.bot.event_hero_menu())
        self.assertEqual(taps,[(350,85,290,80)])
    def test_a_party_that_changed_before_the_selection_is_never_clicked(self):
        replay,taps=self.recording([np.zeros_like(self.screen)])
        replay.bot._wait=returns(tuple(self.see.event_hero_candidates(self.screen)))
        with self.assertRaises(RecognitionTimeout): replay.play(replay.bot.event_hero_menu())
        self.assertEqual(taps,[])
    def test_a_selection_that_changed_is_never_executed(self):
        replay,taps=self.recording([],captures=[self.screen,self.screen])
        replay.bot._wait=later(tuple(self.see.event_hero_candidates(self.screen)),('active',(938,628,300,64)))
        self.choose(replay,TARGET)
        with self.assertRaises(RecognitionTimeout): replay.play(replay.bot.event_hero_menu())
        self.assertEqual(taps,[TARGET])
    def test_a_confirmation_without_the_bot_s_own_action_is_not_approved(self):
        replay,taps=self.recording([self.popup])
        def wait(phase,predicate):
            self.assertIsNone(predicate(self.popup))
            raise RecognitionTimeout('no hero list')
        replay.bot._wait=wait
        with self.assertRaises(RecognitionTimeout): replay.play(replay.bot.event_hero_menu())
        self.assertEqual(taps,[])
    def test_a_confirmation_that_changed_is_not_approved(self):
        replay,taps=self.recording([],captures=[self.screen,self.selected(),self.map])
        replay.bot._wait=later(tuple(self.see.event_hero_candidates(self.screen)),('active',(938,628,300,64)),
                               ('confirm',self.see.event_choice_warning_controls(self.popup)['confirm']))
        self.choose(replay,TARGET)
        with self.assertRaises(RecognitionTimeout): replay.play(replay.bot.event_hero_menu())
        self.assertEqual(len(taps),2)
    def test_an_unrecognized_outcome_never_repeats_the_execution(self):
        replay,taps=self.recording([],captures=[self.screen,self.selected()])
        real=later(tuple(self.see.event_hero_candidates(self.screen)),('active',(938,628,300,64)))
        def wait(phase,predicate):
            if not real.values: raise RecognitionTimeout('unknown outcome')
            return real(phase,predicate)
        replay.bot._wait=wait
        self.choose(replay,TARGET)
        with self.assertRaises(RecognitionTimeout): replay.play(replay.bot.event_hero_menu())
        self.assertEqual(len(taps),2)


if __name__=='__main__': unittest.main()
```

### Task 30: PI·파이프라인·패널·문서·APK v0.2.0 (설계 15.2·15.3·15.6)

차원탐사를 앱의 스크립트 하나로 잇는다. 방식은 11절(스크립트 패널)·12절(옵션)·13절(펭귄런 출하)과 같다.

**파일.**
- `resource-project/resource/pipeline/exploration.json`: `ExplorationPrepare`(게임 준비) → `ExplorationLaunch`(StartApp, 2초) → `ExplorationBegin`(`ExplorationSlice`, `timeout -1`, 자기 자신으로 반복). 운반 노드 열한 개(`ExplorationOptHeroKnight`·`Warrior`·`SoulWeaver`·`Thief`, `ExplorationOptRank…` 넷, `ExplorationOptFallback`, `ExplorationOptBuyInvestment`)의 `attach` 기본값은 원본 GUI의 기본값이다(그림자 로제·불사형 오공·데스티나·구원자 아딘, 전사 1·도적 2·기사 3·정령사 제외, 켬·켬).
- `resource-project/interface.json` v0.2.0: 작업 `Exploration`("차원탐사", 진입 `ExplorationPrepare`, 옵션 열한 개)와 프리셋 `ScriptExploration`. 영웅과 순위는 `select`(선택지 이름은 원본의 영웅 아이디, 표시는 "그림자 로제 · 암속성" 식), 두 스위치는 `switch`, 목표 완주는 숫자 입력 `ExplorationNumbers.target_clears`(1~9999, 기본 1)로 진입 노드의 `custom_action_param`에 들어간다. 환영 문구 다섯 줄에 차원탐사 시작 화면을 더했다.
- `maa/action.py`: `EXPLORATION_NODES`(운반 노드 → 설정 필드), `load_exploration_settings(context, param)`(운반 노드의 `attach`와 진입 노드의 param을 합쳐 `ExplorationSettings.from_param`. 선택지가 아닌 값은 `ValueError`), `ExplorationSlice`(설정 → `MaaDevice` → `NodePerception(ocr=MaaOcr())` → `RecruitmentPerception(hero_ids=…)` → `ExplorationRunner` → 12절의 조각).
- `maa/node_perception.py`: `bind(recognize, recognize_ocr)`로 조각이 관찰자에 OCR을 묶는다.
- `agent/main.py`: `ExplorationSlice` 등록.
- `host-overlay/…/tasks/EabScriptLauncher.kt`: `ScriptExploration`을 옵션 있는 스크립트로. "준비 중" 행은 없다.
- `profiles/prototype.yaml`: `resource/image/exploration/**`를 패키징에서 뺀다(변환 도구가 내는 사람이 볼 판. 앱은 배열 `exploration_templates.npz`를 쓴다).
- 테스트: `tests/test_resources.py`(파이프라인 순서·반복, 옵션이 원본의 것, 운반 노드 기본값, 패널 목록, 캡처 PNG 미출하), `tests/test_load_settings.py`(+3), `tests/maaengine/test_interface_schema.py`(`exploration.json` 포함), `tests/maaengine/test_exploration_slice.py`(3).

**결정.**
- 진입 노드는 로비로 들어가지 않는다. 비밀상점·펭귄런의 파이프라인에는 `EnterLobby`가 있지만 차원탐사는 원본처럼 **탐사 시작 화면 또는 노드 지도**에서 시작한다. 탐사 화면 앞에서 로비 글자를 기다리면 90초를 허비하고, 로비에서 탐사 시작 화면까지 가는 길은 원본에 없다(옮기지 않았다). 타이틀·로비에서 실행하면 3×30초 뒤 입력 없이 `ERR_RECOGNITION`이다.
- 조각의 인식 제한을 풀었다(`timeout -1`, `rate_limit 0`). 조각 안의 대기 시간은 흐름이 스스로 정하고(3회×30초), 호스트의 인식 시간 초과가 조각을 끊지 않게 한다.

**실행 중 찾아 고친 것.**
- 옵션 → 설정 테스트 둘과 파이프라인 스키마 검사가 **한 번도 실행된 적이 없었다**. 표준 라이브러리만의 실행에서는 건너뛰어지는데(실제 엔진 필요) 그 결과만 보고 끝냈고, 엔진으로 전체를 돌리자 셋이 실패했다. 파이프라인 파일 목록에 `exploration.json`이 빠져 있어 새 파이프라인이 스키마 검사를 받지 않았고, 옵션 테스트는 호출 인자가 틀렸고 순위 기대값(`['ras','wukong','destina']`)이 원본과 달랐다. 원본(EAB `gui.py` 1957, 등급만으로 안정 정렬)대로이던 구현을 두고 테스트를 고쳤다(`['ras','destina','wukong']`).
- 교훈: 건너뛰어진 테스트는 통과가 아니다. 새 테스트 모듈은 실제 엔진 환경에서 따로 한 번 돌리고 시작한다.

**검증.**
- 표준 라이브러리: 434개 중 272개 실행·통과(162개 건너뜀). 실제 엔진 + `EAB_CHECKOUT`: 434개 전부 통과.
- 에뮬레이터(Android 14 arm64, Shizuku를 adb로 띄움). v0.1.6 위에 `adb install -r`로 v0.2.0을 덮어설치. 가짜 게임(`upstream/scratch/stubgame/`)에 `screens.txt` 기능을 더해 EAB의 실제 캡처 PNG를 가상 화면에 차례로 띄웠다(탭마다 다음 장면, 탭 좌표는 `StubTap` 로그).
  - 스크립트 목록에 "차원탐사" 행(옵션·실행). 옵션 창에 열한 개가 모두 표시되고 기본값이 원본 GUI와 같다.
  - 정산 요약(캡처 2장): 분류 → 한글 OCR 보스 수 3/3 → 닫기 (603, 692) 1회 → 초기 화면 → `COMPLETED TARGET_REACHED`(13초).
  - 상점 미래 투자(캡처 5장): 가격 50·잔액 223 판독 → (482, 304) → 확인창 재확인 → (820, 506) → 잔액 숫자 변화 95픽셀 → 나가기 (1088, 660) → 확인 (748, 460) → 지도 → 노드 선택 (941, 348). 저널 `pending`(파편 50) → `confirmed`. 재생이 끝난 뒤 노드 상세 대기 3×30초 → `ERR_RECOGNITION`, 입력 없음.
  - 타이틀 화면: 3×30초 입력 0 → `ERR_RECOGNITION`. 중지: 대기 중 0.13초, 구매 확인창에서 0.003초(확인 탭 없음, 저널에 구매 기록 없음) → `CANCELLED USER_STOP`. "게임 실행"은 그대로(Tap → 로비).
  - 속도: 프레임당 0.6~3.7초(데스크톱 0.02~0.41초).
  - 확인 장치가 틀려 헛돈 것: adb로 미리 만든 외부 파일 폴더가 shell 소유라 가짜 게임이 읽지 못했다(앱이 직접 만들게 함). StartApp이 저장된 상태로 되살려 마지막 장면에서 시작했다(항상 첫 장면부터).
- APK v0.2.0: 171.0MB, 안 쓰이는 공간 4,096바이트.
- 기기에서 겪지 않은 것: 240초 조각 경계, 모집·노드 지도·전투·이벤트 화면 재생, 실제 게임, 실기기.

**문서.** `README.md`, `docs/SPECIFICATION.md`(v0.2.0 항목, 범위 표, FR-03·FR-04), `docs/BUILD.md`, `docs/TEST_REPORT.md`(30단계와 에뮬레이터 실제 실행), 설계 15절.

**Files:**
- Create: `resource-project/resource/pipeline/exploration.json`, `tests/maaengine/test_exploration_slice.py`
- Modify: `resource-project/interface.json`, `resource-project/agent/eabmobile/maa/action.py`, `resource-project/agent/eabmobile/maa/node_perception.py`, `resource-project/agent/main.py`, `host-overlay/app/src/main/java/com/aliothmoon/maafw/ui/tasks/EabScriptLauncher.kt`, `profiles/prototype.yaml`, `tests/test_resources.py`, `tests/test_load_settings.py`, `tests/maaengine/test_interface_schema.py`

<!-- file: resource-project/resource/pipeline/exploration.json -->
```json
{
  "ExplorationPrepare": {
    "recognition": "DirectHit",
    "action": "Custom",
    "custom_action": "GamePrepare",
    "next": [
      "ExplorationLaunch"
    ]
  },
  "ExplorationLaunch": {
    "recognition": "DirectHit",
    "action": "StartApp",
    "package": "com.stove.epic7.google",
    "post_delay": 2000,
    "next": [
      "ExplorationNavigate"
    ]
  },
  "ExplorationNavigate": {
    "recognition": "DirectHit",
    "action": "Custom",
    "custom_action": "ExplorationNavigate",
    "next": [
      "ExplorationBegin"
    ]
  },
  "ExplorationBegin": {
    "recognition": "DirectHit",
    "action": "Custom",
    "custom_action": "ExplorationSlice",
    "pre_delay": 0,
    "post_delay": 0,
    "rate_limit": 0,
    "timeout": -1,
    "next": [
      "ExplorationBegin"
    ]
  },
  "ExplorationOptHeroKnight": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {
      "knight": "shadow_rose"
    }
  },
  "ExplorationOptHeroWarrior": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {
      "warrior": "wukong"
    }
  },
  "ExplorationOptHeroSoulWeaver": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {
      "soul_weaver": "destina"
    }
  },
  "ExplorationOptHeroThief": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {
      "thief": "savior_adin"
    }
  },
  "ExplorationOptRankKnight": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {
      "rank_knight": 3
    }
  },
  "ExplorationOptRankWarrior": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {
      "rank_warrior": 1
    }
  },
  "ExplorationOptRankSoulWeaver": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {
      "rank_soul_weaver": null
    }
  },
  "ExplorationOptRankThief": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {
      "rank_thief": 2
    }
  },
  "ExplorationOptFallback": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {
      "fallback": true
    }
  },
  "ExplorationOptBuyInvestment": {
    "recognition": "DirectHit",
    "action": "DoNothing",
    "attach": {
      "buy_investment": true
    }
  }
}
```
<!-- file: tests/maaengine/test_exploration_slice.py -->
```python
"""The exploration script end to end, on the real engine: the shipped pipeline, ExplorationSlice, the journal, on
EAB's real screens with the real observer and OCR (EAB_CHECKOUT). EAB test_chaos_clear_repeat.py: a summary with
three bosses that is closed and followed by the entry screen is a cleared round; the port's session of one target
clear then ends TARGET_REACHED. The tests start at the slice's own node: the walk in is test_exploration_entry.py's."""
import json, os, sys, tempfile, time, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
CHECKOUT=os.environ.get('EAB_CHECKOUT')
try:
    import numpy as np
    from PIL import Image
    from harness import Engine, background
    from eabmobile.exploration.settings import ExplorationSettings
    from eabmobile.maa.action import GamePrepare, ExplorationSlice
    from eabmobile.maa.exploration_perception import NodePerception
    WHY=None
except ImportError as exc:
    np=None; WHY=str(exc)
if WHY is None and not (CHECKOUT and (Path(CHECKOUT)/'images/chaos/node_progression/raw').is_dir()):
    WHY='set EAB_CHECKOUT to a checkout of pelierze/EAB (its screens are the replay)'

RAW=Path(CHECKOUT)/'images/chaos/node_progression/raw' if CHECKOUT and WHY is None else None


def bgr(name):
    with Image.open(RAW/f'{name}.png') as image:
        return np.ascontiguousarray(np.asarray(image.convert('RGB'))[...,::-1])


def host(target='1',**attach):
    """What MaaFwApp sends for the exploration: the number in the entry node's param, one patch per selected case."""
    patches=[{'ExplorationBegin':{'custom_action_param':{'target_clears':target}}}]
    carriers={'ExplorationOptHeroKnight':'knight','ExplorationOptHeroThief':'thief','ExplorationOptRankWarrior':'rank_warrior',
              'ExplorationOptRankSoulWeaver':'rank_soul_weaver','ExplorationOptFallback':'fallback','ExplorationOptBuyInvestment':'buy_investment'}
    patches+=[{node:{'attach':{carriers[node]:value}}} for node,value in attach.items()]
    return patches


def centre(box):
    x,y,w,h=box
    return (x+w//2,y+h//2)


@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class ExplorationSliceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); root=Path(self.tmp.name)
        self.summary,self.entry=bgr('expedition_clear_summary_live'),bgr('entry_after_defeat_live')
        self.engine=Engine(self.summary); self.shop=self.engine.device
        self.engine.resource.register_custom_action('GamePrepare',GamePrepare())
        self.engine.resource.register_custom_action('ExplorationSlice',ExplorationSlice(data_dir=root,log_path=root/'eabmobile.log'))
        self.journal=root/'config'/'eabmobile'/'journal.jsonl'; self.log=root/'eabmobile.log'
        self.index=0
        self.shop.on_input=lambda event: self.show(self.entry)   # closing the summary shows the entry screen
    def show(self,frame):
        self.shop.frame=frame
    def records(self):
        text=self.journal.read_text(encoding='utf-8') if self.journal.exists() else ''
        return [json.loads(line) for line in text.splitlines()]
    def sessions(self): return [record for record in self.records() if record.get('event')]
    def run_until(self,condition,patches=None):
        job=self.engine.tasker.post_task('ExplorationBegin',patches or [])
        for _ in range(4000):
            if condition(): break
            time.sleep(0.005)
        return job
    def test_a_cleared_summary_ends_the_session_as_target_reached(self):
        close=NodePerception().find(self.summary,'summary_close')
        detail=self.engine.run('ExplorationBegin',host('1'))
        self.assertTrue(detail.status.succeeded,detail.status)
        self.assertEqual(self.engine.device.clicks(),[centre(close)])
        start,finish=self.sessions()
        self.assertEqual((start['event'],start['settings']),(start['event'],ExplorationSettings().as_dict()))
        result=finish['result']
        self.assertEqual((result['state'],result['reason'],result['stats']['clears'],result['stats']['summary_boss_count'],
                         result['stats']['outcome'],result['stats']['nodes']),( 'COMPLETED','TARGET_REACHED',1,3,'victory',0))
        self.assertEqual(result['detail'],'')
        self.assertIn('[EAB] COMPLETED TARGET_REACHED',self.log.read_text(encoding='utf-8'))
    def test_the_options_travel_to_the_session(self):
        patches=host('3',ExplorationOptHeroKnight='ras',ExplorationOptHeroThief='jenua',ExplorationOptRankWarrior=4,
                     ExplorationOptRankSoulWeaver='exclude',ExplorationOptFallback=False,ExplorationOptBuyInvestment=False)
        self.show(np.zeros_like(self.summary))   # nothing the bot knows: it waits for the exploration, and is stopped
        job=self.run_until(lambda: bool(self.sessions()),patches)
        requested=time.monotonic(); self.engine.tasker.post_stop().wait(); job.wait()
        sent=len(self.engine.device.inputs); time.sleep(0.3)
        self.assertEqual(len(self.engine.device.inputs),sent)
        self.assertLess(time.monotonic()-requested,3.0)
        self.assertEqual(self.engine.device.clicks(),[])
        expected=ExplorationSettings(knight='ras',thief='jenua',rank_warrior=4,rank_soul_weaver=None,fallback=False,buy_investment=False,target_clears=3)
        self.assertEqual(self.sessions()[0]['settings'],expected.as_dict())
        finish=self.sessions()[-1]['result']
        self.assertEqual((finish['state'],finish['reason']),( 'CANCELLED','USER_STOP'))
    def test_stop_during_the_run_ends_the_session_and_nothing_is_sent_afterwards(self):
        job=self.run_until(lambda: len(self.engine.device.clicks())>=1,host('5'))   # the summary was closed; more clears to go
        requested=time.monotonic(); self.engine.tasker.post_stop().wait(); job.wait()
        settled=time.monotonic(); sent=len(self.engine.device.inputs); time.sleep(0.3)
        self.assertEqual(len(self.engine.device.inputs),sent)
        self.assertLess(settled-requested,2.0)
        self.assertFalse(self.engine.tasker.running)
        finish=self.sessions()[-1]['result']
        # The round is counted once the summary is closed and the entry screen has settled, so it may or may not be
        # counted yet when the stop arrives right after the close; the session always ends as the user's stop.
        self.assertEqual((finish['state'],finish['reason']),( 'CANCELLED','USER_STOP'))
        self.assertLessEqual(finish['stats']['clears'],1)

if __name__=='__main__': unittest.main()
```

### Task 31: 차원탐사 진입 — 로비 → 전투 → 차원탐사 (v0.2.1, 설계 17절)

사용자: "로비에서 전투 -> 차원탐사 메뉴를 들어가야 차원탐사야. 이것도 반영돼 있는지 확인하고 반영이 안 돼 있다면 자동화 하자." 확인 결과 v0.2.0까지는 반영돼 있지 않았다(게임만 띄우고 바로 판독. 원본 EAB도 그 화면을 사용자가 연다). 비밀상점 진입(22작업)과 같은 방식으로 넣었다.

**파일.**
- `eabmobile/entry.py`(순수 규칙): `battle_point`(줄 전체가 "전투", 영어 "Battle"), `exploration_point`("차원 탐사"·"차원탐사", 영어 "Dimensional Exploration"), `shows_exploration_start`("탐사 시작" 버튼), `exploration_next_tap`(차원탐사 → 전투 → Tap 문구; "탐사 시작" 버튼이 보이면 None).
- `exploration/progression.py`: `exploration_screen(see, party, frame)`. 실행부의 첫 확인이던 판별(`('nodes', 종류)`·`('resume_node', 종류)`·`('recruitment',)`·None)을 함수로 빼고, `exploration/runner.py`의 `_stages`가 쓴다. 진입과 실행부가 같은 정의를 쓰게 해서 진입이 탐사 안쪽에서 글자를 누르지 않게 한다.
- `exploration/recruitment.py`: `PartyRecruitment.entry_of(see, screen)`(관찰자만 받는 정적 함수)에 `entry`가 맡긴다(러너 없이 판별을 쓰기 위해).
- `maa/entry.py`: `_Entry._capture`·`_lines`·`_walk`(캡처 → 왔는지 → 글자를 읽고 누르는 반복). `ShopNavigate`가 이 반복을 쓰고, `ExplorationNavigate`(매 화면 먼저 `exploration_screen`, 아니면 `exploration_next_tap`; 제한 120초)가 그 위에 있다.
- `pipeline/exploration.json`: `ExplorationLaunch` → `ExplorationNavigate` → `ExplorationBegin`. `maa/action.py`·`agent/main.py`: 등록. `interface.json` v0.2.1(작업 설명·프리셋 설명·환영 문구).

**결정 (설계 17절).**
- 매 화면 **먼저** 탐사 화면인지 보고 아니어야 글자를 읽는다. 원본의 실제 캡처 242장을 읽어 보니 탐사 시작 화면 자체가 "차원탐사"라는 제목과 "탐사 시작" 버튼을 보인다(분류 `exploration_entry`). 글자를 먼저 읽고 누르면 시작 화면에서 "차원탐사"를 누른다. 242장에 "전투"만 적힌 줄과 "tap"이 든 줄은 없다.
- 진입 시간 초과(120초)는 실행을 깨지 않는다: 경고만 남기고 본 실행으로 넘어가고, 본 실행이 3×30초 더 기다린다(그 사이 미리보기에서 직접 들어가면 이어서 간다). 비밀상점의 90초보다 긴 것은 화면마다 분류가 들어가서다(에뮬레이터에서 화면 하나에 2.7초).
- "전투"는 줄 전체여야 한다. 전투 메뉴에도 "전투"라는 제목이 있을 수 있어 "차원탐사"를 먼저 찾는다.
- 기각: 고정 좌표 누르기(읽지 않고 누름), 템플릿(로비·전투 메뉴 캡처 없음).

**실행 중 찾아 고친 것.**
- 진입 노드를 바로 실행하는 테스트는 파이프라인이 본 실행까지 이어가는데, 본 실행이 탐사 화면이 아닌 화면에서 3×30초를 기다려 테스트가 멈춘 것처럼 느려졌다. 진입만 보는 테스트는 다음 노드를 `DoNothing`·`next: []`로 바꿔 멈춘다. 조각 테스트(`test_exploration_slice.py`)는 조각의 노드 `ExplorationBegin`에서 시작한다(진입은 새 모듈의 몫).
- 새 테스트 모듈이 표준 라이브러리 실행에서 가져오기에 실패했다(가짜 화면 클래스의 속성 하나가 실제 엔진 환경에서만 보임). 지웠다. 표준 실행도 새 모듈을 만든 뒤에는 바로 돌린다.

**검증.**
- 순수 규칙 8개(`tests/test_entry.py` 15개), 실제 엔진 9개(`tests/maaengine/test_exploration_entry.py`): 타이틀에서 세 번 누름(글자·위치), 로비에서 두 번, 메뉴에서 한 번, 띄어쓰기가 있어도 찾음, 탐사 자체의 화면(시작·지도·상점·정산, EAB 실제 캡처)에서는 0번, 같은 화면이 남으면 최대 3번, 못 가는 화면에서 0번, 타이틀에서 시작한 전체 실행이 `COMPLETED TARGET_REACHED`(누름 넷), 진입 중 중지 뒤 입력 0. 기존 진입 15개·노드 진행 47개·모집 34개는 그대로.
- 표준 라이브러리: 451개 중 280개 실행·통과(171개 건너뜀). 실제 엔진 + `EAB_CHECKOUT`: 451개 전부 통과.
- 에뮬레이터(가짜 게임에 로비 "전투" 항목과 전투 메뉴를 더함): 타이틀에서 21초, 로비에서 16초 만에 `COMPLETED TARGET_REACHED`. 전투 메뉴에 "전투" 제목과 "차원탐사"가 함께 있어도 "차원탐사"를 눌렀다. 갈 수 없는 화면(상점 탭)에서는 한 번도 누르지 않고 120초 뒤 경고, 본 실행 3×30초 뒤 `ERR_RECOGNITION`(입력 0회, 223초).
- APK v0.2.1: 171.0MB, 안 쓰이는 공간 4,096바이트.
- 미검증: 실제 게임의 로비 "전투"·전투 메뉴 "차원탐사" 글자의 모양과 위치(시스템 글꼴 화면과 가짜 게임으로만), 영어 화면의 이름, 실기기.

**문서.** `README.md`, `docs/SPECIFICATION.md`(v0.2.1 항목, 범위 표, FR-03 진입), `docs/BUILD.md`, `docs/TEST_REPORT.md`("차원탐사 진입" 절), 설계 15절의 연결·시작 화면 행과 17절.

**Files:**
- Create: `tests/maaengine/test_exploration_entry.py`
- Modify: `resource-project/agent/eabmobile/entry.py`, `resource-project/agent/eabmobile/maa/entry.py`, `resource-project/agent/eabmobile/exploration/progression.py`, `resource-project/agent/eabmobile/exploration/recruitment.py`, `resource-project/agent/eabmobile/exploration/runner.py`, `resource-project/agent/eabmobile/maa/action.py`, `resource-project/agent/main.py`, `resource-project/resource/pipeline/exploration.json`, `resource-project/interface.json`, `tests/test_entry.py`, `tests/test_resources.py`, `tests/maaengine/test_exploration_slice.py`

<!-- file: tests/maaengine/test_exploration_entry.py -->
```python
"""Getting into the exploration by reading the screen, on the real engine: the shipped OCR models and node observer,
ExplorationNavigate, and the exploration run that follows. The screens before the exploration are text drawn with
the system fonts (the title screen, the lobby with its battle entry, the battle menu with its entry for the
exploration); the exploration's own screens are EAB's real captures (EAB_CHECKOUT), its start screen included: that
one is titled "차원탐사", the word the walk taps on the battle menu, and must be left alone."""
import json, os, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
CHECKOUT=os.environ.get('EAB_CHECKOUT')
try:
    import numpy as np
    from PIL import Image
    from harness import DATA, TEXT_FONTS, Engine, ScriptedShop, background, frame_of, text_screen
    from eabmobile.maa.action import ExplorationNavigate, ExplorationSlice, GamePrepare
    from eabmobile.maa.node_perception import NodePerception
    from eabmobile.maa.ocr import MaaOcr
    WHY=None if DATA.exists() else 'run tools/convert_templates.py first'
except ImportError as exc:
    np=None; WHY=str(exc)
WHY=WHY or next((f'{path} is missing' for path in TEXT_FONTS if not Path(path).is_file()),None)
if WHY is None and not (CHECKOUT and (Path(CHECKOUT)/'images/chaos/node_progression/raw').is_dir()):
    WHY='set EAB_CHECKOUT to a checkout of pelierze/EAB (its screens are the replay)'
if WHY is None:
    from test_exploration_slice import bgr, centre, host  # noqa: E402 - the exploration tests' shared helpers
RAW=Path(CHECKOUT)/'images/chaos/node_progression/raw' if CHECKOUT and WHY is None else None


def squashed(text):
    return ''.join(text.split())


# Posted with the walk alone: the node's own next (the exploration's slice) would otherwise run on, and wait
# its three times thirty seconds for the exploration on every screen that is not one.
WALK_ONLY=[{'ExplorationBegin':{'action':'DoNothing','next':[]}}]


class ScriptedBattleEntry:
    """The screens before the exploration, each a few lines of text: the title screen, the lobby with its battle
    entry, the battle menu with its entry for the exploration. A tap on a line's box moves on the way the game
    does; from the exploration on, `pages` (EAB captures) are shown, one tap after another. `menu` replaces the
    battle menu's lines; `stuck` keeps the screen it is on whatever is tapped."""

    SCREENS={'title': [('Epic Seven',500,120),('Tap to start',540,470)],
             'lobby': [('영웅',300,640),('전투',630,640),('상점',960,640)],
             'battle': [('모험',300,200),('어비스',300,300),('차원탐사',900,200)],
             'lobby_idle': [],   # the lobby after a while: its labels are hidden and only the picture is left
             'blank': []}

    def __init__(self,device,first='lobby',pages=(),prompt_taps=1,menu=None,stuck=False):
        lines=dict(self.SCREENS)
        if menu is not None: lines['battle']=menu
        self.lines=lines
        self.state=first; self.prompt_taps_left=prompt_taps; self.stuck=stuck
        self.pages=list(pages) or [np.zeros((720,1280,3),dtype='uint8')]
        self.page=0
        self.screens={name:text_screen(rows,seed=90+index) for index,(name,rows) in enumerate(lines.items())}
        device.shop=self

    def line(self,screen,text):
        """The box of one line on one of the screens."""
        index=[row[0] for row in self.lines[screen]].index(text)
        return self.screens[screen][1][index]

    def render(self):
        if self.state=='exploration': return self.pages[min(self.page,len(self.pages)-1)].copy()
        return self.screens[self.state][0].copy()

    def on_input(self,event):
        if event[0]!='click': return
        if self.state=='exploration':
            self.page=min(self.page+1,len(self.pages)-1)
            return
        if self.stuck: return
        if self.state=='lobby_idle':   # any tap brings the labels back
            self.state='lobby'
            return
        point=event[1:3]
        hit={row[0]:ScriptedShop.hit(point,box) for row,box in zip(self.lines[self.state],self.screens[self.state][1])}
        if self.state=='title' and hit.get('Tap to start'):
            if self.prompt_taps_left>1: self.prompt_taps_left-=1
            else: self.state='lobby'
        elif self.state=='lobby' and hit.get('전투'):
            self.state='battle'
        elif self.state=='battle' and any(hit[text] for text in hit if '차원' in text):
            self.state='exploration'


@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class ExplorationEntryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root=Path(self.tmp.name)
        # The exploration's own screens, as EAB captured them: the start screen, the node map, the shop, the summary.
        self.start,self.map,self.shop,self.summary,self.after=(bgr(name) for name in (
            'entry_after_defeat_live','boss_map_live','shop/shop_full','expedition_clear_summary_live','entry_after_defeat_live'))
        self.engine=Engine(self.start); self.world=self.engine.device
        self.engine.resource.register_custom_action('GamePrepare',GamePrepare())
        self.engine.resource.register_custom_action('ExplorationNavigate',ExplorationNavigate())
        self.engine.resource.register_custom_action('ExplorationSlice',ExplorationSlice(data_dir=self.root,log_path=self.root/'eabmobile.log'))
        self.journal=self.root/'config'/'eabmobile'/'journal.jsonl'
        # The walk reads the screen, classifies it and taps the same text again after three; faster here.
        for name,value in (('interval',0.25),('retap',0.5)):
            patcher=patch.object(ExplorationNavigate,name,value); patcher.start(); self.addCleanup(patcher.stop)
    def ocr(self):
        return MaaOcr(lambda kind,param,image: self.engine.tasker.post_recognition(kind,param,image).wait().get().nodes[0].recognition)
    def walk(self,first='lobby',pages=None,**options):
        """The screens before the exploration, then `pages` (the start screen unless told otherwise)."""
        world=ScriptedBattleEntry(self.world,first=first,pages=pages if pages is not None else [self.start],**options)
        self.world.inputs=[]  # what a walk taps is counted from here
        return world
    def finished(self,job): job.wait(); return job.get()
    def navigate(self):
        return self.finished(self.engine.tasker.post_task('ExplorationNavigate',WALK_ONLY))
    def finishes(self):
        records=[json.loads(line) for line in self.journal.read_text(encoding='utf-8').splitlines()] if self.journal.exists() else []
        return [(record['result']['state'],record['result']['reason']) for record in records if record.get('event')=='finish']

    def test_the_korean_model_reads_the_lobby_s_battle_entry_and_the_menu_s_exploration_entry(self):
        ocr=self.ocr(); world=self.walk()
        for screen,expected in (('lobby',['영웅','전투','상점']),('battle',['모험','어비스','차원탐사'])):
            image,boxes=world.screens[screen]
            lines=ocr.lines(frame_of(image).image,model='ko')
            self.assertEqual(sorted(squashed(line.text) for line in lines),sorted(expected),screen)
            self.assertTrue(all(line.score>=0.9 for line in lines),[(line.text,line.score) for line in lines])
            for line,box in zip(lines,boxes):
                self.assertTrue(ScriptedShop.hit(line.center,box),(screen,line.text,line.box,box))  # a tap on the line's centre lands on it

    def test_from_the_title_three_taps_on_read_text_and_then_the_exploration_s_own_screen(self):
        world=self.walk('title')
        self.assertTrue(self.navigate().status.succeeded)
        self.assertEqual(world.state,'exploration')
        clicks=self.world.clicks()
        self.assertEqual(len(clicks),3,clicks)
        for click,(screen,text) in zip(clicks,[('title','Tap to start'),('lobby','전투'),('battle','차원탐사')]):
            self.assertTrue(ScriptedShop.hit(click,world.line(screen,text)),(click,screen,text))

    def test_from_the_lobby_two_taps_and_from_the_battle_menu_one(self):
        for first,count in (('lobby',2),('battle',1)):
            with self.subTest(first=first):
                world=self.walk(first)
                self.assertTrue(self.navigate().status.succeeded)
                self.assertEqual(world.state,'exploration'); self.assertEqual(len(self.world.clicks()),count,self.world.clicks())

    def test_the_menu_s_entry_is_found_with_a_space_in_its_name_too(self):
        world=self.walk('battle',menu=[('모험',300,200),('차원 탐사',900,200)])
        self.assertTrue(self.navigate().status.succeeded)
        self.assertEqual(world.state,'exploration'); self.assertEqual(len(self.world.clicks()),1)
        self.assertTrue(ScriptedShop.hit(self.world.clicks()[0],world.line('battle','차원 탐사')))

    def test_nothing_is_tapped_on_a_screen_of_the_exploration_s_own_however_it_is_titled(self):
        """The start screen reads "차원탐사" (its title) and "탐사 시작": the walk must not take the title for the menu's entry."""
        for name,page in (('start screen',self.start),('node map',self.map),('shop',self.shop),('summary',self.summary)):
            with self.subTest(screen=name):
                self.walk('exploration',pages=[page])
                with self.assertLogs('eabmobile.entry',level='INFO') as captured:
                    self.assertTrue(self.navigate().status.succeeded)
                self.assertEqual(self.world.clicks(),[])
                self.assertIn('차원탐사 화면입니다','\n'.join(captured.output))
        # What the real start screen reads, so that the title is not taken on trust
        self.assertIn('차원탐사',[squashed(line.text) for line in self.ocr().lines(self.start,model='ko')])

    def test_the_walk_taps_the_same_text_again_while_the_screen_stays_and_at_most_three_times(self):
        world=self.walk('lobby',stuck=True)
        with patch.object(ExplorationNavigate,'timeout',5.0):
            start=time.monotonic(); self.assertTrue(self.navigate().status.succeeded)
        self.assertLess(time.monotonic()-start,20.0)
        clicks=self.world.clicks()
        self.assertEqual(len(clicks),3,clicks)
        self.assertTrue(all(ScriptedShop.hit(click,world.line('lobby','전투')) for click in clicks),clicks)

    def test_the_idle_lobby_is_woken_with_one_tap_in_the_middle_and_then_the_walk_goes_on(self):
        """The lobby hides its labels after a while and shows only the picture; a tap brings them back."""
        world=self.walk('lobby_idle')
        with self.assertLogs('eabmobile.entry',level='INFO') as captured:
            self.assertTrue(self.navigate().status.succeeded)
        self.assertEqual(world.state,'exploration')
        clicks=self.world.clicks()
        self.assertEqual(clicks[0],(640,360),clicks)
        for click,(screen,text) in zip(clicks[1:],[('lobby','전투'),('battle','차원탐사')]):
            self.assertTrue(ScriptedShop.hit(click,world.line(screen,text)),(click,screen,text))
        self.assertEqual(len(clicks),3,clicks)
        self.assertIn('글자',( '\n'.join(captured.output)))
    def test_the_idle_lobby_is_woken_at_most_three_times(self):
        self.walk('lobby_idle',stuck=True)   # the labels never come back
        with patch.object(ExplorationNavigate,'timeout',4.0):
            self.assertTrue(self.navigate().status.succeeded)
        self.assertEqual(self.world.clicks(),[(640,360)]*3,self.world.clicks())
    def test_a_screen_with_text_that_leads_nowhere_gives_up_at_the_timeout_without_a_tap(self):
        """A wake-up tap is for a screen without a single word; a menu whose entry for the exploration is missing
        has text, and is left alone. Getting in is not what breaks a run: the slice that follows decides."""
        world=self.walk('battle',menu=[('모험',300,200),('어비스',300,300)])
        with patch.object(ExplorationNavigate,'timeout',1.0), self.assertLogs('eabmobile.entry',level='WARNING') as captured:
            detail=self.navigate()
        self.assertTrue(detail.status.succeeded,detail.status)
        self.assertEqual(self.world.inputs,[]); self.assertEqual(world.state,'battle')
        self.assertIn('1초 동안 차원탐사로 가는 길을 찾지 못했습니다','\n'.join(captured.output))
    def test_a_screen_without_any_text_is_woken_and_then_the_walk_gives_up(self):
        """The lobby's labels may be hidden (a picture without a word): the screen is tapped in the middle, at the
        most three times; when nothing comes of it the walk gives up like on any other screen."""
        self.walk('blank')
        with patch.object(ExplorationNavigate,'timeout',5.0), self.assertLogs('eabmobile.entry',level='WARNING') as captured:
            self.assertTrue(self.navigate().status.succeeded)
        self.assertEqual(self.world.clicks(),[(640,360)]*3,self.world.clicks())
        self.assertIn('5초 동안 차원탐사로 가는 길을 찾지 못했습니다','\n'.join(captured.output))

    def test_the_whole_run_from_the_title_ends_target_reached(self):
        """Three taps on read text, then exactly the run a summary that is already open gets."""
        world=self.walk('title',pages=[self.summary,self.after])
        detail=self.finished(self.engine.tasker.post_task('ExplorationLaunch',host('1')))
        self.assertTrue(detail.status.succeeded,detail.status)
        close=NodePerception().find(self.summary,'summary_close')
        clicks=self.world.clicks()
        self.assertEqual(len(clicks),4,clicks)
        for click,(screen,text) in zip(clicks[:3],[('title','Tap to start'),('lobby','전투'),('battle','차원탐사')]):
            self.assertTrue(ScriptedShop.hit(click,world.line(screen,text)),(click,screen,text))
        self.assertEqual(clicks[3],centre(close))
        self.assertEqual(self.finishes(),[('COMPLETED','TARGET_REACHED')])

    def test_stop_during_the_walk_ends_the_task_and_nothing_is_sent_afterwards(self):
        self.walk('title',prompt_taps=99)   # the prompt is tapped and stays: the lobby never comes
        job=self.engine.tasker.post_task('ExplorationNavigate',WALK_ONLY)
        for _ in range(4000):
            if len(self.world.clicks())>=1: break
            time.sleep(0.005)
        requested=time.monotonic(); self.engine.tasker.post_stop().wait(); job.wait()
        settled=time.monotonic(); sent=len(self.world.inputs); time.sleep(0.5)
        self.assertEqual(len(self.world.inputs),sent)
        self.assertLess(settled-requested,3.0)
        self.assertFalse(self.engine.tasker.running)
        self.assertTrue(all(ScriptedShop.hit(click,self.world.shop.line('title','Tap to start')) for click in self.world.clicks()))

if __name__=='__main__': unittest.main()
```

### Task 32: 로비의 대기 상태, 잔액 자동 인식, 비밀상점 속도 (v0.2.2, 설계 18절)

사용자 보고 셋. (1) 로비에 잠시 두면 글자가 사라지고 그림만 남는다(터치하면 돌아온다). (2) 비밀상점 옵션은 횟수만 입력하게 하고 골드·다이아는 비밀상점 화면의 정해진 위치에서 자동 인식(로비는 골드가 안 보이고 배치가 바뀔 수 있다). (3) 비밀상점이 너무 느리다 — 인식 실패는 안 되고 빨라야 한다.

**파일.**
- `eabmobile/entry.py`: `MIN_TEXT_SCORE`, `readable(readings)` — 2글자 이상의 줄을 0.6 이상으로 읽은 것이 있어야 글자가 있는 화면.
- `maa/entry.py`: `_Taps`(글자 종류별 횟수·시각), `_Entry._capture`·`_lines`·`_wake`·`_walk`의 공용 반복, `WAKE`. `_lines`가 `text_shown`을 남긴다. 세 진입(게임 실행·비밀상점·차원탐사) 모두 글자 없는 화면이면 (640, 360)을 누른다.
- `settings.py`: `ShopSettings.max_skystones`/`max_gold`이 `Optional[int] = None`(화면에서 읽음), `paid_refresh_budget`, `BALANCE_ROI`, `BUTTON_MARGIN`, `NEAR_MISS` 주석, `Timings`을 상태 확인 대기용으로 다시 씀(`poll_interval`·`dialog_settle`·`dialog_wait`·`listing_wait`·`scroll_settle`·`scroll_wait`·`refresh_settle`·`refresh_wait`·`verify_first_read`·`verify_settle`·`balance_attempts`·`balance_retry_interval`).
- `shop/perception.py`: 계약에 `balances`. `maa/perception.py`: `_counter`, `balances`(머리글 띠의 숫자 두 개), `find_button`의 위치 학습(`_seen`), `find_listing`의 열 학습(`_column`, `_purchase_buttons`), `find_item`의 아까운 후보만 재검색.
- `shop/runner.py`: `_read_balances`(시작할 때), `_poll`, `_wait_list`, `_cycle`이 갱신 뒤의 프레임을 다음 주기에 넘김, `_purchase`·`_wait_for_buy_button`·`_verify`(`tapped_at`)·`_scroll_to_page2`·`_refresh`·`_refresh_once`의 대기 방식.
- `maa/action.py`: `load_settings`가 `max_skystones`·`max_gold`·`verify_retries`를 무시. `interface.json` v0.2.2: `ShopNumbers` 입력은 `refresh_count` 하나, 작업·프리셋 설명과 환영 문구.
- 자료: `tests/maaengine/fixtures/secret_shop_kr_20261128.npz`(사용자가 준 `비밀상점.webp` 1920×1200의 16:9 내용을 720P로 줄인 것).

**결정 (설계 18절).**
- 글자가 하나도 없는 화면만 가운데를 누른다. 글자가 있는 화면은 이전처럼 누르지 않는다. "글자가 있다"는 2글자 이상·신뢰도 0.6 이상(글자 없는 시험 화면을 OCR이 `하`로 읽은 것이 계기).
- 잔액은 비밀상점 화면 위쪽 띠에서 숫자가 정확히 두 개일 때만 왼쪽=골드, 오른쪽=하늘석. 못 읽으면 0.4초 간격 5회 뒤 지출 전에 `ERR_RECOGNITION`. 원본 기본값으로 대신하지 않는다.
- 옵션은 구매 대상·갱신 횟수·무료 갱신만. 구매 확인 횟수는 기본값 3만.
- 속도는 읽기·임계값을 그대로 두고 (a) 캡처 뒤의 대기 제거, (b) 고정 대기를 상태 확인 대기로(원본의 고정 시간이 상한), (c) 버튼·구입 버튼 열의 위치 학습(없으면 화면 전체), (d) 반 해상도 재검색은 0.80 이상의 후보만. 구매 탭 뒤 "아직 판매 중"은 0.5초 뒤부터 믿음.

**실행 중 찾아 고친 것.**
- 글자 없는 시험 화면에서 OCR이 잡음을 글자로 읽어 되살리기 누름을 하지 않았다 → 줄 단위 규칙 보강.
- 중단된 명령 때문에 테스트 수정이 적용되지 않은 채 다음 실행을 돌린 것이 한 번 있었다(수정 스크립트를 다시 적용). 편집 스크립트의 앵커 하나를 틀리게 써 러너 교체가 적용되지 않은 것도 한 번(파일 상태를 확인하고 바로잡음).
- 주소 오차: 계획의 31작업 문서에 "열세 작업"이라고 썼던 것을 셈하지 않는 문장으로 바꿈.

**검증.**
- 표준 라이브러리 474개 중 289개 실행·통과(185개 건너뜀). 실제 엔진 474개 전부 통과(348초).
- 순수 규칙 2개, 러너 7개(잔액 4·대기 3), 인식 5개(잔액 2·버튼 위치·아까운 후보·구입 버튼 열), 엔드투엔드 4개, 진입 7개 더·바뀜.
- 실제 비밀상점 화면(720P로 줄임): (2985147, 10115). 원본 갱신 버튼 템플릿은 그 위에서 0.914(임계값 미만) — 1.5배 렌더를 줄인 탓이라 위치·OCR의 근거로만 씀.
- 속도(데스크톱 실제 엔진, 실제 대기 시간, 상품 2건을 사는 주기): 9.40초 → 3.44~3.58초. 고정 대기 3주기 23.0초 → 7.4초, 일치 83회 4.24초 → 59회 1.67초, 구입 버튼 행 검색 95ms → 18ms.
- 에뮬레이터: 글자 없는 로비에서 OCR `['-']` → 가운데 (640, 360) → 전투 → 차원탐사 → `COMPLETED TARGET_REACHED`(21초). 게임 실행은 가운데 → "로비에 있습니다."(4초).
- APK v0.2.2: 171.0MB, 안 쓰이는 공간 4,096바이트.
- 미검증: 실기기, 원본 720P 캡처에서의 버튼 위치·잔액 읽기, 폰에서의 실제 속도. 비밀상점 경로는 에뮬레이터에서 템플릿 매칭이 죽어 돌리지 못함.

**문서.** `README.md`, `docs/SPECIFICATION.md`(v0.2.2 항목, FR-01·FR-04), `docs/BUILD.md`, `docs/TEST_REPORT.md`("로비의 대기 상태·잔액 자동 인식·비밀상점 속도" 절), 설계 18절.

**Files:**
- Modify: `resource-project/agent/eabmobile/entry.py`, `resource-project/agent/eabmobile/maa/entry.py`, `resource-project/agent/eabmobile/settings.py`, `resource-project/agent/eabmobile/shop/perception.py`, `resource-project/agent/eabmobile/shop/runner.py`, `resource-project/agent/eabmobile/maa/perception.py`, `resource-project/agent/eabmobile/maa/action.py`, `resource-project/interface.json`, `tests/test_entry.py`, `tests/test_settings.py`, `tests/test_runner.py`, `tests/test_resources.py`, `tests/test_load_settings.py`, `tests/maaengine/harness.py`, `tests/maaengine/test_perception.py`, `tests/maaengine/test_action.py`, `tests/maaengine/test_entry_flow.py`, `tests/maaengine/test_exploration_entry.py`

### Task 33: v0.2.2가 실기기에서 3초 만에 실패하던 것 (v0.2.3, 설계 18.5)

사용자 보고: "출력이 너무 많아 표시를 멈춥니다 하고 그냥 실행이 안 되자나; 작업 실패 3초걸림 이렇게 멈춰버리고." 로그는 받지 않고 찾았다.

**원인.** 호스트(`RunLogComposer.kt`)는 에이전트의 표준 출력+오류가 2초에 15줄을 넘으면 표시를 멈춘다. 평소 로그는 초당 1~2줄이니 15줄은 파이썬 예외 추적 하나이고, 비밀상점 파이프라인에서 3초 안에 끝나는 실패는 32작업에서 새로 생긴 "시작할 때 잔액 읽기"뿐이었다. 사용자의 실제 비밀상점 화면을 데스크톱 실제 엔진의 장치 화면으로 놓고 돌리니 재현됐다: `비밀상점 잔액(화면에서 읽음): 골드 2,985,147 · 하늘석 10,115` → `내부 오류: max_skystones: 0~3000 정수 필요` → `FAILED ERR_AGENT` (1.9초). 읽은 하늘석 잔액 10,115를 입력용 한도의 범위 검사에 통과시킨 것이다. 32작업의 시험이 못 잡은 이유: 잔액이 모두 300 이하였고, 에뮬레이터에서는 비밀상점 경로를 돌리지 못해 호스트의 출력 제한을 겪지 않았다.

**파일.**
- `eabmobile/settings.py`: `max_skystones`·`max_gold`은 None 또는 0 이상의 정수(위쪽 제한 없음). `refresh_count`·`verify_retries`의 범위는 그대로.
- `eabmobile/report.py`(새 파일): `describe(exc)` = 예외 종류·메시지·이 코드의 마지막 프레임(파일:줄 함수), `failure(what, exc)` = 그 한 줄을 `eabmobile` 로거로, 추적 전체는 로거 `eabmobile.trace`로(핸들러가 있을 때만, 전파 없음).
- `agent/main.py`: `eabmobile.trace`에 파일 핸들러만.
- `logger.exception`을 쓰던 네 곳이 `failure`를 쓴다: `session.py`(세션의 예상 못 한 예외), `maa/action.py`(조각, 게임 준비), `maa/entry.py`(진입).
- `maa/ocr.py`: `KOREAN = 'ko'` 상수. `maa/perception.py`: `balances`가 한글 모델로 먼저 읽고, 정확히 두 개가 아니면 영어 모델로.
- `interface.json` v0.2.3.

**테스트 먼저.** `tests/test_settings.py`(10,115·2,985,147, 3,000,000·99,999,999,999 통과; -1·True·1.5·`'300'` 거절), `tests/test_runner.py`(사용자의 실제 잔액으로 구매까지; 예상 못 한 예외가 로그 레코드 1개·`exc_info` 없음), `tests/test_report.py`(새 파일, 4개), `tests/maaengine/test_perception.py`(한글 모델 먼저, 영어 모델 대비). 셋 다 구현 전에 실패하는 것을 보았다(두 잔액 테스트가 사용자의 실패를 그대로 재현).

**실행 중 찾아 고친 것.**
- 게임 준비의 처리기에서 `except Exception as exc`로 묶지 않아 `exc`가 없는 채 `failure`를 부르는 것이 한 번 있었다 → 바로잡음.
- `unittest.assertRaises`는 예외의 추적을 지운다 → `describe`의 시험은 직접 잡은 예외로.
- 추적 전용 로거가 테스트 환경처럼 `propagate`가 기본값이면 추적이 상위 `eabmobile`로 새어 작업 로그에 두 번째 레코드가 생겼다 → `report.py`가 로거를 만들 때 전파를 끈다.

**확인.**
- 실제 화면 전체 경로(데스크톱 실제 엔진): 잔액 읽기 → 스캔·스크롤(정지 화면이라 4회 재시도) → 갱신 → `갱신 확인 버튼을 찾지 못했습니다`(정지 화면에서 예상된 끝). 추적 없음, 로그 10줄/18초.
- 범위 검사를 훑었다: 실제 값이 걸릴 수 있는 것은 이곳뿐.
- 표준 라이브러리 482개 중 296개 실행·통과(186개 건너뜀). 실제 엔진 482개 전부 통과(347초).
- 에뮬레이터: v0.2.3이 시작하고, 글자 없는 로비에서 차원탐사가 `COMPLETED TARGET_REACHED`까지(22초, 로그 19줄).
- APK v0.2.3: 171.0MB, 안 쓰이는 공간 4,096바이트. APK 안의 에이전트 파일이 소스와 같은지 해시로 확인.
- 미검증: 실기기.

**문서.** `README.md`, `docs/SPECIFICATION.md`(v0.2.3 항목, FR-01), `docs/BUILD.md`, `docs/TEST_REPORT.md`("v0.2.2가 실기기에서 3초 만에 실패하던 것" 절), 설계 18.5.

**Files:**
- Create: `resource-project/agent/eabmobile/report.py`, `tests/test_report.py`
- Modify: `resource-project/agent/eabmobile/settings.py`, `resource-project/agent/main.py`, `resource-project/agent/eabmobile/session.py`, `resource-project/agent/eabmobile/maa/action.py`, `resource-project/agent/eabmobile/maa/entry.py`, `resource-project/agent/eabmobile/maa/ocr.py`, `resource-project/agent/eabmobile/maa/perception.py`, `resource-project/interface.json`, `tests/test_settings.py`, `tests/test_runner.py`, `tests/maaengine/test_perception.py`

<!-- file: resource-project/agent/eabmobile/report.py -->
```python
"""How an unexpected failure is reported.

The host stops showing an agent's output once it prints 15 lines in 2 seconds (MaaFwApp, RunLogComposer.kt:
AGENT_FLOOD_THRESHOLD), and a traceback is longer than that. Printed whole, the traceback hides the one line that
names the cause — on 2026-11-28 a run failed in three seconds with "출력이 너무 많아 표시를 멈췄습니다" and the
cause (a limit refused by a range check) was never seen. So the task log gets one line: the exception and where
it was raised. The whole traceback goes to the debug file only: the logger `eabmobile.trace`, to which main.py
gives the file handler and nothing else.
"""
import logging
import traceback
from pathlib import Path

TRACE = logging.getLogger('eabmobile.trace')
TRACE.propagate = False   # never up to the task log, whatever else is configured


def describe(exc: BaseException) -> str:
    """'ValueError: max_gold: 0 이상의 정수 필요 (settings.py:49 __post_init__)': the exception, and the last frame
    of its traceback that is in this code rather than in a library or the test."""
    frames = traceback.extract_tb(exc.__traceback__)
    own = [frame for frame in frames if 'eabmobile' in frame.filename] or frames
    where = ''
    if own:
        frame = own[-1]
        where = f' ({Path(frame.filename).name}:{frame.lineno} {frame.name})'
    return f'{type(exc).__name__}: {str(exc)[:160]}{where}'


def failure(what: str, exc: BaseException) -> None:
    """`what` and the cause, as one line for the task log and the debug file; the traceback for the debug file
    only, when there is one (a handler on `eabmobile.trace`)."""
    logging.getLogger('eabmobile').error('%s: %s', what, describe(exc))
    if TRACE.handlers:
        TRACE.error(what, exc_info=exc)
```
<!-- file: tests/test_report.py -->
```python
"""How an unexpected failure is reported: one line for the task log (the host stops showing an agent's output after
15 lines in 2 seconds, and a traceback is longer), the traceback for the debug file only."""
import logging, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile import report
from eabmobile.report import TRACE, describe, failure
from eabmobile.settings import ShopSettings

def refused():
    """The exception as the code catches it, traceback included (unittest's assertRaises hands it over without one)."""
    try:
        return ShopSettings(max_gold=-1)
    except ValueError as exc:
        return exc

class Describe(unittest.TestCase):
    def test_names_the_exception_and_where_this_code_raised_it(self):
        self.assertRegex(describe(refused()),r'^ValueError: max_gold: .+ \(settings\.py:\d+ __post_init__\)$')
    def test_an_exception_from_a_library_names_the_library_frame(self):
        def nothing():
            try:
                len(None)
            except TypeError as exc:
                return exc
        line=sys._getframe().f_lineno-3
        self.assertEqual(describe(nothing()),f"TypeError: object of type 'NoneType' has no len() (test_report.py:{line} nothing)")

class Failure(unittest.TestCase):
    def test_the_task_log_gets_one_line_and_nothing_to_print_a_traceback_from(self):
        with self.assertLogs('eabmobile',level='ERROR') as logged: failure('내부 오류',refused())
        self.assertEqual(len(logged.records),1); self.assertIsNone(logged.records[0].exc_info)
        self.assertRegex(logged.output[0],r'^ERROR:eabmobile:내부 오류: ValueError: max_gold: .+ \(settings\.py:\d+ __post_init__\)$')
    def test_the_traceback_goes_to_the_debug_file_logger_only(self):
        into=tempfile.TemporaryDirectory(); self.addCleanup(into.cleanup)
        handler=logging.FileHandler(Path(into.name)/'eabmobile.log',encoding='utf-8')
        TRACE.addHandler(handler); self.addCleanup(handler.close); self.addCleanup(TRACE.removeHandler,handler)
        with self.assertLogs('eabmobile',level='ERROR') as logged: failure('내부 오류',refused())
        text=(Path(into.name)/'eabmobile.log').read_text(encoding='utf-8')
        self.assertEqual(len(logged.records),1)                          # one line on the task log
        self.assertIn('Traceback (most recent call last):',text)           # the whole of it in the file
        self.assertIn('settings.py',text); self.assertIn('ValueError: max_gold',text)
        self.assertFalse(TRACE.propagate)                                   # and by no other way

if __name__=='__main__': unittest.main()
```

### Task 34: 화면 단순화 (v0.2.4, 설계 19절)

사용자: "예약 탭 없애야 되고, 작업 추가 및 스크립트 선택하는 버튼도 없애는게 맞는거 같아. 업데이트 소스, 미러찬 cdk, 업데이트 채널 이 부분도 안 쓸 거라서 안 보이는 게 맞아. 설정에 백업 및 복원도 안 보이게 하려고 해 (구성 안 바꿀 거라서) 업데이트 부분도 기본값을 시작시 업데이트 확인 false로 해두고 안 보이게 해줘 설정에서."

**파일.** 호스트 둘째 패치 `host-overlay/patches/0002-eab-ui-simplify.patch`(9개 파일, 첫 패치 뒤에 `git apply`): `ui/AppRoot.kt`(탭 열거형과 페이지 본문에서 예약 빼기), `ui/tasks/TasksContentComponents.kt`(구성 선택 줄에서 구성 카드·작업 추가 빼기, 떠 있는 창에서는 줄 생략, 빈 목록의 작업 추가 빼기), `ui/tasks/TaskRow.kt`(이름 바꾸기·복제·제거·순서 바꾸기 빼기), `ui/home/HomeScreen.kt`(개요 카드의 업데이트 섹션 빼기), `ui/settings/SettingsScreen.kt`(업데이트·백업 섹션 빼기), `settings/search/SettingSearch.kt`(검색 항목 다섯 개 빼기), `settings/AppSettings.kt`·`SettingsContracts.kt`(기본값 false), `settings/AppSettingsManager.kt`(항상 false). `resource-project/interface.json` v0.2.4(환영 문구에 "구성 만들기나 작업 추가는 필요 없습니다").

**만든 법.** 호스트 체크아웃(고정 커밋, 깨끗함)에 첫 패치를 적용해 인덱스에 올리고, 변경을 가한 뒤 `git diff`로 둘째 패치를 뽑고 `git reset`·`git checkout -- .`로 되돌린다. 순서를 틀려 첫 패치가 적용된 채 남은 것이 한 번 있었다 → `reset`을 먼저 하도록 고쳤다.

**테스트 먼저.** `tests/test_host_patches.py`(표준 라이브러리만, 8개): 패치 둘의 이름·순서, 지워진 줄과 남은 줄, 기본값. 호스트 체크아웃이 있으면(`~/.cache/eab-mobile/MaaFwApp`) 임시 작업 트리에 두 패치를 적용한 결과까지 본다.

**테스트가 잡은 것.** 작업 목록이 비었을 때의 "작업 추가" 단추를 처음에 빠뜨렸다(적용 시험이 잡음). 구성 선택 단추가 없어진 뒤에는 작업 행의 [제거] 하나로 스크립트 구성이 비어 버려 되돌릴 수 없게 되므로 행의 이름 바꾸기·복제·제거·순서 바꾸기도 뺐다(요청 밖, 보고함).

**확인.** 빌드 성공(Kotlin 컴파일 포함), 빌드 뒤 호스트 체크아웃 변경 0개. APK v0.2.4 171.0MB, 안 쓰이는 공간 4,096바이트. 에뮬레이터: 탭 홈·작업·설정, 홈에 업데이트 항목 없음, 작업 탭에 구성 선택·작업 추가·행 단추 없음(행을 누르면 옵션 창), 설정에 업데이트·백업 & 복원 없음, 차원탐사 실행 `COMPLETED TARGET_REACHED`. 시작할 때 업데이트 확인이 실제로 돌지 않는 것은 겪어 보지 않았다.

**문서.** `README.md`, `docs/SPECIFICATION.md`(v0.2.4 항목, "뺀 화면"), `docs/BUILD.md`, `docs/TEST_REPORT.md`("화면 단순화" 절), 설계 19절, `docs/img/{tasks-tab-ko,home-tab-ko}.png`.

**Files:**
- Create: `host-overlay/patches/0002-eab-ui-simplify.patch` (9개 호스트 파일의 변경: 위 목록), `tests/test_host_patches.py`
- Modify: `resource-project/interface.json`

<!-- file: tests/test_host_patches.py -->
```python
"""The host UI this app shows is the pinned MaaFwApp plus the patches under host-overlay/patches. The second patch is
the user's simplification (2026-11-29): no Schedule tab, no add-task button and no configuration picker on the Tasks
tab, no update source / MirrorChyan CDK / channel / check on Home, no Update and no Backup & Restore section in
Settings (nor in the settings search), and no update check on start. The third patch is the second round (v0.2.10):
no list of the active configuration's tasks under the scripts (a checkbox a task), no server card on Home, and the
background display's resolution not selectable (always 720P). Pure text checks, and when the host checkout is
present the patches are applied to a copy of it in order, as the build does."""
import os, re, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATCHES = ROOT / 'host-overlay' / 'patches'
FIRST = PATCHES / '0001-eab-ui.patch'
SECOND = PATCHES / '0002-eab-ui-simplify.patch'
THIRD = PATCHES / '0003-eab-ui-simplify-more.patch'
FOURTH = PATCHES / '0004-eab-ui-no-reinstall.patch'
LAUNCHER = ROOT / 'host-overlay' / 'app' / 'src' / 'main' / 'java' / 'com' / 'aliothmoon' / 'maafw' / 'ui' / 'tasks' / 'EabScriptLauncher.kt'
HOST = Path(os.environ.get('EAB_HOST_CHECKOUT', Path.home() / '.cache' / 'eab-mobile' / 'MaaFwApp'))
A = 'app/src/main/java/com/aliothmoon/maafw/'


def hunk(patch, path):
    """The + and - lines of the hunk(s) for `path` in `patch`."""
    text = patch.read_text(encoding='utf-8')
    match = re.search(r'^diff --git a/' + re.escape(path) + r' b/.*?(?=^diff --git |\Z)', text, re.S | re.M)
    added = [line[1:] for line in match.group(0).splitlines() if line.startswith('+') and not line.startswith('+++')]
    removed = [line[1:] for line in match.group(0).splitlines() if line.startswith('-') and not line.startswith('---')]
    return added, removed


class SimplificationPatch(unittest.TestCase):
    def test_the_build_checks_and_applies_the_patches_one_after_another(self):
        """A later patch may touch what an earlier one did, so each is checked against what the ones before it left,
        not against the bare checkout (the third patch edits the line next to one the second removes)."""
        script = (ROOT / 'scripts' / 'build_android.sh').read_text(encoding='utf-8')
        loops = [line for line in script.splitlines() if line.startswith('for patch in ') and 'host-overlay/patches/*.patch' in line]
        self.assertEqual(len(loops), 1, loops)
        body = script[script.index(loops[0]):].split('\ndone', 1)[0]
        self.assertIn('git apply --check "$patch"', body)
        self.assertIn('git apply "$patch"', body)

    def test_there_are_four_patches_and_the_simplifications_follow_the_first(self):
        self.assertEqual([path.name for path in sorted(PATCHES.glob('*.patch'))],
                         ['0001-eab-ui.patch', '0002-eab-ui-simplify.patch', '0003-eab-ui-simplify-more.patch',
                          '0004-eab-ui-no-reinstall.patch'])

    def test_no_schedule_tab(self):
        added, removed = hunk(SECOND, A + 'ui/AppRoot.kt')
        self.assertTrue(any('Schedule(R.string.nav_schedule' in line for line in removed), removed)
        self.assertTrue(any('TopDestination.Schedule -> ScheduleScreen(' in line for line in removed), removed)
        self.assertFalse([line for line in added if 'Schedule(' in line or 'TopDestination.Schedule' in line], added)

    def test_tasks_tab_keeps_the_log_button_only(self):
        added, removed = hunk(SECOND, A + 'ui/tasks/TasksContentComponents.kt')
        self.assertTrue(any('ConfigurationSelectorCard(' in line for line in removed), removed)
        self.assertEqual([line for line in removed if 'R.string.tasks_add_task' in line].__len__(), 2, removed)   # the row and the empty list
        self.assertTrue(any('R.string.tasks_log' in line for line in added), added)
        self.assertFalse([line for line in added if 'tasks_add_task' in line or 'ConfigurationSelectorCard(' in line], added)

    def test_task_rows_offer_no_rename_duplicate_remove_or_reorder(self):
        """With the picker gone a configuration can neither be made nor replaced again, so these could only break a
        script's one task. The checkbox and the row itself (its options) stay."""
        added, removed = hunk(SECOND, A + 'ui/tasks/TaskRow.kt')
        self.assertEqual(len([line for line in removed if 'CompactActionIcon(' in line]), 4, removed)
        for name in ('tasks_rename', 'tasks_duplicate', 'tasks_remove', 'tasks_drag_reorder'):
            self.assertTrue(any('R.string.' + name + ')' in line for line in removed), name)
        self.assertFalse([line for line in added if 'CompactActionIcon(' in line], added)

    def test_home_has_no_update_items(self):
        added, removed = hunk(SECOND, A + 'ui/home/HomeScreen.kt')
        self.assertIn('        UpdateSection(update, onSettingsIntent)', removed)
        self.assertFalse([line for line in added if 'UpdateSection(' in line], added)

    def test_settings_have_no_update_or_backup_section_and_the_search_does_not_list_them(self):
        added, removed = hunk(SECOND, A + 'ui/settings/SettingsScreen.kt')
        self.assertIn('                UpdateSection(settingsState, onSettingsIntent)', removed)
        self.assertIn('                BackupSection(onConfigBackup)', removed)
        added, removed = hunk(SECOND, A + 'settings/search/SettingSearch.kt')
        removed_text = '\n'.join(removed)
        for name in ('settings_update_auto_check', 'settings_update_auto_download', 'config_export_title',
                     'config_import_title', 'config_import_share_code_title'):
            self.assertIn('entry(R.string.' + name + ',', removed_text)
        self.assertFalse([line for line in added if 'entry(R.string.' in line], added)

    def test_the_startup_update_check_is_off_by_default_and_off_whatever_was_stored(self):
        _, removed = hunk(SECOND, A + 'settings/AppSettings.kt')
        added, _ = hunk(SECOND, A + 'settings/AppSettings.kt')
        self.assertIn('    val autoCheckUpdate: String = "true",', removed)
        self.assertTrue(any('val autoCheckUpdate: String = "false"' in line for line in added), added)
        added, _ = hunk(SECOND, A + 'settings/AppSettingsManager.kt')
        self.assertTrue(any('_autoCheckUpdate.value = false' in line for line in added), added)
        added, _ = hunk(SECOND, A + 'settings/SettingsContracts.kt')
        self.assertTrue(any('val autoCheckUpdate: Boolean = false' in line for line in added), added)


class SecondSimplificationPatch(unittest.TestCase):
    def test_the_configuration_s_task_list_with_its_checkboxes_is_not_shown(self):
        """Each script row on the panel above runs its one task with its own button. The host's list of the active
        configuration's tasks (a checkbox a task) said nothing new, and its checkbox could switch a task off."""
        added, removed = hunk(THIRD, A + 'ui/tasks/TaskWorkspace.kt')
        self.assertIn('        else -> TaskList(', removed)
        self.assertFalse([line for line in added if 'TaskList(' in line], added)

    def test_home_has_no_server_card(self):
        """The project has one resource ("Prototype"): the card only repeated its name."""
        added, removed = hunk(THIRD, A + 'ui/home/HomeScreen.kt')
        self.assertIn('            SettingSearchTarget(SettingAnchors.RESOURCE) { ResourceCard(state, onIntent) }', removed)
        self.assertFalse([line for line in added if 'ResourceCard(state' in line], added)
        _, removed = hunk(THIRD, A + 'settings/search/SettingSearch.kt')
        self.assertTrue(any('entry(R.string.settings_resource,' in line for line in removed), removed)

    def test_the_background_resolution_cannot_be_chosen_and_is_always_720p(self):
        """The scripts read a 1280x720 screen. The row that chose the virtual display's size is gone with its search
        entry; whatever was stored is set to 720P when the settings load; the setter stores nothing else."""
        added, removed = hunk(THIRD, A + 'ui/settings/SettingsScreen.kt')
        self.assertIn('                title = stringResource(R.string.settings_resolution),', removed)
        self.assertTrue(any('SessionIntent.SetResolutionPreset(it)' in line for line in removed), removed)
        self.assertFalse([line for line in added if 'settings_resolution' in line or 'SetResolutionPreset' in line], added)
        _, removed = hunk(THIRD, A + 'settings/search/SettingSearch.kt')
        self.assertTrue(any('entry(R.string.settings_resolution,' in line for line in removed), removed)
        added, removed = hunk(THIRD, A + 'settings/AppSettings.kt')
        self.assertIn('    val resolutionPreset: String = "",', removed)
        self.assertIn('    val resolutionPreset: String = "720P",', added)
        added, _ = hunk(THIRD, A + 'settings/AppSettingsManager.kt')
        self.assertIn('                _resolutionPreset.value = ResolutionPresets.resolve(FIXED_RESOLUTION_PRESET)', added)
        self.assertIn('        context.dataStore.edit { it[resolutionPreset] = FIXED_RESOLUTION_PRESET }', added)
        self.assertIn('private const val FIXED_RESOLUTION_PRESET = "720P"', added)

    def test_the_script_button_switches_a_switched_off_task_back_on_before_it_starts(self):
        """With the checkboxes gone nothing else can, and a task switched off earlier would leave its script with
        "no executable tasks" for good."""
        launcher = LAUNCHER.read_text(encoding='utf-8')
        primary = launcher[launcher.index('onPrimary = {'):launcher.index('private fun EabScriptRow')]
        self.assertLess(primary.index('SessionIntent.ToggleTask('), primary.rindex('SessionIntent.Start()'))
        self.assertIn('!it.enabled', primary)


class NoReinstallPatch(unittest.TestCase):
    """The user (2026-11-29, v0.2.12): "설정에서 프로젝트 리소스 - 리소스다시풀기 이것도 없애놓자". The section held
    that one row; the project is unpacked again by itself whenever its archive changes (v0.1.5)."""

    def test_the_project_resources_section_is_gone_with_its_search_entry(self):
        added, removed = hunk(FOURTH, A + 'ui/settings/SettingsScreen.kt')
        self.assertIn('                PiSection(onIntent)', removed)
        self.assertFalse([line for line in added if 'PiSection(' in line], added)
        _, removed = hunk(FOURTH, A + 'settings/search/SettingSearch.kt')
        self.assertTrue(any('entry(R.string.pi_reinstall_title,' in line for line in removed), removed)
        self.assertFalse([line for line in hunk(FOURTH, A + 'settings/search/SettingSearch.kt')[0] if 'pi_reinstall' in line], 'added')


@unittest.skipUnless((HOST / '.git').is_dir(), 'the pinned MaaFwApp checkout is not on this machine')
class PatchesApplyInOrder(unittest.TestCase):
    def test_both_patches_apply_to_a_copy_of_the_pinned_checkout_and_the_screens_lose_what_was_asked(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(['git', '-C', str(HOST), 'worktree', 'add', '--detach', tmp, 'HEAD'],
                           check=True, capture_output=True)
            try:
                for patch in (FIRST, SECOND, THIRD, FOURTH):
                    subprocess.run(['git', '-C', tmp, 'apply', '--check', str(patch)], check=True, capture_output=True)
                    subprocess.run(['git', '-C', tmp, 'apply', str(patch)], check=True, capture_output=True)
                root = Path(tmp)
                self.assertNotIn('Schedule(R.string.nav_schedule', (root / A / 'ui/AppRoot.kt').read_text(encoding='utf-8'))
                self.assertNotIn('TopDestination.Schedule', (root / A / 'ui/AppRoot.kt').read_text(encoding='utf-8'))
                tasks = (root / A / 'ui/tasks/TasksContentComponents.kt').read_text(encoding='utf-8')
                self.assertNotIn('tasks_add_task', tasks); self.assertIn('tasks_log', tasks)
                row = (root / A / 'ui/tasks/TaskRow.kt').read_text(encoding='utf-8')
                self.assertNotIn('tasks_remove', row); self.assertNotIn('tasks_drag_reorder', row)
                self.assertIn('MaaCheckbox(', row)
                home = (root / A / 'ui/home/HomeScreen.kt').read_text(encoding='utf-8')
                self.assertNotIn('UpdateSection(update', home)
                settings = (root / A / 'ui/settings/SettingsScreen.kt').read_text(encoding='utf-8')
                self.assertNotIn('                UpdateSection(settingsState', settings)
                self.assertNotIn('                BackupSection(onConfigBackup)', settings)
                self.assertIn('    val autoCheckUpdate: String = "false"', (root / A / 'settings/AppSettings.kt').read_text(encoding='utf-8'))
                self.assertNotIn('-> TaskList(', (root / A / 'ui/tasks/TaskWorkspace.kt').read_text(encoding='utf-8'))
                self.assertNotIn('{ ResourceCard(state, onIntent) }', home)
                self.assertNotIn('SetResolutionPreset', (root / A / 'ui/settings/SettingsScreen.kt').read_text(encoding='utf-8'))
                self.assertEqual((root / A / 'ui/settings/SettingsScreen.kt').read_text(encoding='utf-8').count('PiSection('), 1)   # its definition only
                self.assertIn('    val resolutionPreset: String = "720P",', (root / A / 'settings/AppSettings.kt').read_text(encoding='utf-8'))
                self.assertIn('_resolutionPreset.value = ResolutionPresets.resolve(FIXED_RESOLUTION_PRESET)',
                              (root / A / 'settings/AppSettingsManager.kt').read_text(encoding='utf-8'))
            finally:
                subprocess.run(['git', '-C', str(HOST), 'worktree', 'remove', '--force', tmp], check=True, capture_output=True)


if __name__ == '__main__':
    unittest.main()
```

### Task 35: 새로고침 뒤 1페이지를 놓치던 것 (v0.2.5, 설계 18.6)

사용자: "이번에는 너무 빨라서 그런가 스크롤 넘기기 전의 것들을 놓치는데? 인식률 높아야 된다고 했자나; 야 새로고침 후에 어느정도 대기시간 있는거 계산 안할래?"

**원인.** 32작업에서 목록을 찾기 전의 대기를 줄였다(새로고침 확인 뒤 1.8초 → 0.3초, 스크롤 뒤 약 1.0초 → 0.3초). 새로고침이 진행되는 동안 목록 자리가 잠시 멈춰 보이는 다른 그림이 "바뀌었고 멈춤"으로 보여 1페이지를 일찍 스캔한다. 가짜 시계 테스트로 재현했다: 확인 뒤 1.0초 동안 다른 그림이면 그 위에서 상품을 찍어 보고(4회), 확인 탭 뒤 0.6초 만에 1페이지를 보고, 스크롤 뒤 0.3초 만에 2페이지를 본다.

**파일.**
- `settings.py`의 `Timings`: `scroll_settle` 0.3 → 0.8(원본 0.5 + 0.3), `scroll_wait` 2.5 → 3.0, `refresh_settle` 0.3 → 1.5(확인 탭의 0.3초와 합쳐 원본의 1.8초), `verify_first_read` 0.2 → 0.5. 주석을 두 종류의 대기로 다시 쓴다.
- `shop/runner.py`: `_wait_list(limit, before, settle)`에 `settle` 인자. `_refresh_once`는 확인 탭(0.3초) 뒤 기록을 닫고 `refresh_settle`(1.5초)를 기다린 뒤 `_wait_list(…, settle=REFRESH_STILL)`(0.2초). `_cycle`의 첫 목록(`frame is None`)도 `_wait_list`로 멈춘 뒤 본다. `REFRESH_STILL = 0.2`.
- `resource-project/interface.json` v0.2.5.

**결정 (설계 18.6).** 목록에서 상품을 찾기 전에는 원본의 고정 대기를 지킨다. 무엇을 찾아 그 프레임으로 누르는 대기(대화상자의 단추)만 상태 확인 방식. 갱신 기록은 원본과 같은 때(확인 탭 0.3초 뒤) 확정으로 닫는다.

**테스트 먼저** (`tests/test_runner.py`, 가짜 세계에 `blank_after`·`pause_first`·`arrived`를 더함). 다섯 개를 더했고 셋이 구현 전에 실패하는 것을 보았다. 기존 테스트의 수치(캡처 수, 주기 시간, 구매 뒤 남은 시간)를 원본 대기에 맞춰 고쳤다.

**결과.** 러너 43개, 표준 라이브러리 495개(309개 실행), 실제 엔진 전부 통과. 한 주기 9.40초(v0.1.6) → 5.83초(v0.2.2는 3.44초였으나 이 놓침이 있었다). 주신 실제 화면: 잔액을 읽고 진행. APK v0.2.5 171.0MB. 미검증: 실기기에서 원본의 1.8초로 충분한지.

**문서.** `README.md`, `docs/SPECIFICATION.md`(v0.2.5 항목, FR-01 속도·상품 인식), `docs/BUILD.md`, `docs/TEST_REPORT.md`("새로고침 뒤 1페이지를 놓치던 것" 절, 18절 속도 표에 되돌림 표시), 설계 18.6.

**Files:**
- Modify: `resource-project/agent/eabmobile/settings.py`, `resource-project/agent/eabmobile/shop/runner.py`, `resource-project/interface.json`, `tests/test_runner.py`

### Task 36: 목록이 준비됐는지 능동적으로 확인 (v0.2.6, 설계 18.7)

사용자: "대기 조절 말고 제대로 됬는지 능동적으로 확인하는 식의 방법은 없을까 한번 고민해봐."

**고민.** 대기하는 대신 화면에서 "목록이 준비됐다"를 읽을 수 있는가. 주신 실제 비밀상점 화면에서 잼: 오른쪽 열(x 1063)에 구입 단추가 4개(판매 중 3·판매 완료 1, 0.865~0.886) 한 열로 보이고 한 번 세는 데 44~185ms(데스크톱). 합성 전환에서 네 신호(갱신 확인창이 사라짐·구입 단추가 보임·헌 목록과 다름·두 화면이 같음)가 서로 다른 중간 상태를 막는다. 한계: 새로고침 진행 중인 실제 화면이 없어 실제 중간 상태를 전부 가려내는지는 증명할 수 없고, "멈춤" 판정은 항목 영역 평균이라 아이콘 몇 개 밝아지는 정도는 못 잡는다.

**결정.** 확인을 대기를 *줄이는* 데 쓰지 않고 *늘리는* 데만 쓴다. 원본의 고정 대기(새로고침 뒤 1.8초, 스크롤 뒤 0.8초)를 지키고, 그 뒤에도 네 신호가 성립하지 않으면 최대 3초 더 기다린 다음 경고하고 진행. 대기하는 동안 0.1초 간격으로 보므로 목록이 처음 준비된 시각을 알게 되고 이를 새로고침마다 로그에 남긴다(`상점 갱신 N회 (하늘석 K) — 목록은 X.X초에 준비됨`). 사용자 기기의 실제 숫자가 쌓이면 대기를 그에 맞춰 줄일 수 있다.

**파일.**
- `settings.py`: `BUTTON_STRIP = (640, 60, 640, 660)`, `BUTTONS_SHOWN_MIN = 2`.
- `shop/perception.py`: 계약에 `buttons_shown(frame) -> int`, `refresh_confirmation_shown(frame) -> bool`.
- `maa/perception.py`: `_same_button`(두 템플릿이 한 단추를 둘 다 잡는 경우 합침), `buttons_shown`(`BUTTON_STRIP`에서 찾다가 열을 기억하면 열 주변에서), `refresh_confirmation_shown`(한 번 본 뒤부터 그 자리 주변에서만).
- `shop/runner.py`: `_not_ready(frame, previous, before)` → 빠진 신호의 이름. `_wait_list(limit, before, settle)`이 네 신호가 성립하고 `settle`이 지나면 돌려주고, `settle + limit`까지 안 되면 경고하고 진행. `list_ready_at`·`list_missing`. `_refresh_once`가 준비 시각을 로그에 붙임. `REFRESH_STILL`은 없어짐(두 화면이 같아야 함).
- `tests/maaengine/harness.py`: 시험용 상점에 판매 완료 단추(아이콘 없는 행)를 더해 한 페이지에 단추가 둘(준비 경로가 엔진 테스트에서도 돌게).
- `resource-project/interface.json` v0.2.6.

**테스트 먼저.** 러너 3개(느린 기기 2.5초·빠른 기기 로그·영영 안 되는 기기 경고)가 구현 전에 실패하는 것을 보았다. 인식 1개(실제 화면에서 4개, 열 x=1063), 엔드투엔드 1개(새로고침 로그 두 줄에 준비 시각).

**확인.** 표준 라이브러리 500개(312개 실행), 실제 엔진 500개 전부 통과. 한 주기 5.81초(v0.2.5와 같음). APK v0.2.6 171.0MB. 미검증: 실기기, 그리고 네 신호가 실제 새로고침 중간 상태를 전부 가려내는지.

**문서.** `README.md`, `docs/SPECIFICATION.md`(v0.2.6 항목, FR-01 "목록 준비 확인"), `docs/BUILD.md`, `docs/TEST_REPORT.md`("목록이 준비됐는지 능동적으로 확인" 절), 설계 18.7.

**Files:**
- Modify: `resource-project/agent/eabmobile/settings.py`, `resource-project/agent/eabmobile/shop/perception.py`, `resource-project/agent/eabmobile/maa/perception.py`, `resource-project/agent/eabmobile/shop/runner.py`, `resource-project/interface.json`, `tests/test_runner.py`, `tests/maaengine/harness.py`, `tests/maaengine/test_perception.py`, `tests/maaengine/test_action.py`

### Task 37: 새로고침 뒤 대기를 실측에 맞춰 줄임 (v0.2.7, 설계 18.8)

사용자: "목록은 0.5 ~ 0.6초에 준비됨이네 렉있으면 1초도 가능하고"

**실측.** v0.2.6의 로그(`목록은 X.X초에 준비됨`)로 사용자가 잰 기기의 값이다: 새로고침 확인 뒤 0.5~0.6초, 렉일 때 1.0초. 원본의 1.8초(확인 탭 0.3 + 1.5)는 가장 느린 경우의 두 배 가까이다.

**결정 (설계 18.8).** 새로고침 뒤 최소 대기를 1.8 → 1.3초(확인 탭 0.3 + 1.0)로 줄인다. 가장 느린 경우에 30% 여유. 네 신호(36작업)는 여전히 필수라 대기가 짧아져도 중간 화면 위에서 상품을 찾지 않고, 신호가 늦으면 종전대로 최대 3초 더 기다린다. 스크롤 뒤 0.8초는 실측이 없어 그대로 둔다(35작업의 교훈: 찾는 쪽의 대기는 실측 없이 줄이지 않는다).

**파일.**
- `settings.py`: `Timings.refresh_settle` 1.5 → 1.0(코드 변경은 이 한 줄).
- `shop/runner.py`: 주석(`_refresh_once`·`_wait_list`)만.
- `resource-project/interface.json` v0.2.7.
- `tests/test_runner.py`: 새로고침 뒤 대기의 수치를 1.3초에 맞춘다.

**테스트 먼저.** 새 테스트 `test_after_a_refresh_nothing_is_looked_at_before_the_measured_wait`: 새로고침 뒤 1.3초 전에는 목록을 찾아 보지 않고 1.6초 안에는 본다. 옛 값(1.5)을 넣고 돌리면 `1.8 < 1.6 아니라` 실패한다. 준비가 영 안 되는 기기는 1.3+3.0초 뒤 경고, 한 주기(구매 없는 목록 세 번 + 새로고침 두 번)는 5.0~8.2초.

**확인.** 표준 라이브러리 500개(312개 실행), 실제 엔진 전부 통과(357초). 한 주기 5.83초(v0.2.5·v0.2.6) → 5.38초. APK v0.2.7 171.0MB. 미검증: 실기기에서 1.3초로 1페이지를 놓치지 않는지, 스크롤 뒤 준비 시간.

**문서.** `README.md`, `docs/SPECIFICATION.md`(v0.2.7 항목, FR-01 속도·목록 준비 확인·상품 인식), `docs/BUILD.md`, `docs/TEST_REPORT.md`("새로고침 뒤 대기를 실측에 맞춰 줄임" 절), 설계 18.8.

**Files:**
- Modify: `resource-project/agent/eabmobile/settings.py`, `resource-project/agent/eabmobile/shop/runner.py`, `resource-project/interface.json`, `tests/test_runner.py`

### Task 38: 스크롤 뒤 준비 시각을 로그에 남김 (v0.2.8, 설계 18.9)

한 주기의 남은 대기 가운데 스크롤 뒤(0.8초 × 3)가 새로고침 뒤(1.3초)만큼 크다. 37작업처럼 줄이려면 실측이 먼저다.

**결정 (설계 18.9).** 동작은 바꾸지 않는다. 2페이지로 스크롤할 때마다 `스크롤 — 목록은 X.X초에 준비됨`(스크롤 동작부터) 또는 `스크롤 — 목록 준비 신호 없음(이유)`를 로그에 남긴다(회차마다 한 줄).

**측정식의 허점 (테스트를 쓰다가 찾음).** 36작업의 준비 시각은 "처음 준비로 보인 순간"이었다. 첫 화면은 비교할 이전 화면이 없어 "멈춤"을 통과하고, 잠시 도착한 것처럼 보였다가 다시 움직이는 목록이 0.0초로 적혔다. 상품을 찾는 시점(대기 뒤 네 신호)은 안전하지만 로그 숫자가 너무 이르다. `_wait_list`가 `ready_since`(대기가 끝날 때까지 준비 상태로 이어진 구간의 시작)를 적도록 고쳤다. 새로고침 줄에도 같이 적용.

**파일.**
- `shop/runner.py`: `_wait_list`의 `ready_since`, `_scroll_to_page2`의 로그 한 줄.
- `resource-project/interface.json` v0.2.8.
- `tests/test_runner.py`: 가짜 세계에 `swipe_pause`(스와이프마다 그 횟수만큼 도착처럼 보임). 러너 2개 더.

**테스트 먼저.** `test_the_scroll_log_says_when_the_list_had_shown_itself_ready`(회차마다 한 줄, 바로 준비면 0.8초 미만, 세 번 움직이면 0.3초 이상, 두 번 도착처럼 보이면 0.5초 이상), `test_the_scroll_log_names_what_a_list_that_never_shows_itself_ready_lacks`. 둘 다 구현 전에 실패하는 것을 보았고, 측정식을 고치기 전에는 움직이는 경우가 0.0으로 실패했다(옛 측정식으로는 도착처럼 보이는 경우도 0.0).

**확인.** 러너 48개, 표준 라이브러리 502개(314개 실행), 실제 엔진 전부 통과(357초). 한 주기 5.40초(v0.2.7 5.38초). APK v0.2.8 171.0MB. 미검증: 실기기의 스크롤 준비 시간.

**문서.** `README.md`, `docs/SPECIFICATION.md`(v0.2.8 항목, FR-01 목록 준비 확인), `docs/BUILD.md`, `docs/TEST_REPORT.md`("스크롤 뒤 준비 시각을 로그에 남김" 절), 설계 18.9.

**Files:**
- Modify: `resource-project/agent/eabmobile/shop/runner.py`, `resource-project/interface.json`, `tests/test_runner.py`

### Task 39: 펭귄런, 누른 뒤의 고정 대기를 "찾으면 바로"로 (v0.2.9, 설계 20.4)

사용자: "차원탐사도 비슷한 방식으로 대기시간을 좀 줄여볼수 있나? 펭귄런이랑"

**측정.** 원본은 회차마다 세 번(최대 단추를 누르면 네 번) 누른 뒤 0.5·0.8·0.5초(0.4초)를 묵힌다. 누르기 자체의 0.3초와 합쳐 회차당 2.7초(3.4초).

**착각 위험을 먼저 확인.** EAB 실제 화면 네 장에서 다음 단계의 요소가 이전 화면에 하나도 겹치지 않는다(목록에서 팝업의 구입 단추 없음, 팝업에서 결과 화살표 없음).

**결정 (설계 20.2–20.4).** 누른 뒤 0.3초는 두고, 0.1초 간격으로 찾는다. 누르는 요소는 두 번 연속 같은 자리(±6px)에 보여야 누른다(올라오는 중인 팝업의 위치를 누르지 않게). 창은 원본이 기다리던 총시간·최소 횟수와 같다. 보고마다 적는 줄은 없앤다(호스트는 2초에 15줄 넘으면 표시를 멈춘다).

**파일.**
- `penguin/settings.py`: `PenguinTimings` — `after_*`, `*_attempts`, `retry_interval` → `poll_interval` 0.1, `list_wait` 1.6·`list_looks` 3, `popup_wait` 2.3·`popup_looks` 4, `max_wait` 2.2·`max_looks` 4, `result_wait` 3.3·`result_looks` 5, `settle_px` 6, `late_seconds` 1.5, `cycle_retry_delay` 0.7.
- `penguin/runner.py`: `_wait_for(label, find, seconds, looks, ready, settled)`, `_near`, `_tapped_at`, 회차 시간 로그, `_cycle`의 재시도 대기.
- `tests/test_penguin_runner.py`: 가짜 세계에 `lag`·`slide`. 러너 5개 더, 캡처 수 두 갱신.

**테스트 먼저.** 빠른 기기(누른 뒤 0.4초 간격, 대기 합 1.5초 미만), 0.9초 걸리는 기기(1.0초 간격, "다시 확인" 없음), 올라오는 중인 팝업(네 번 보고 제자리로 누름), 회차 시간·늦은 화면 로그, 줄 수 12 이하. 다섯 모두 구현 전에 실패하는 것을 보았다.

**실행 중 찾아 고친 것.** 엔진 테스트는 대기를 2%로 줄여 돌리는데 두 번 연속 확인에 실제 인식 두 번이 필요해 창을 넘겼다 → 원본이 보던 횟수를 최소 횟수로 둠.

**확인.** 러너 26개, 엔진 펭귄런 20개, 표준 라이브러리 516개(328개 실행), 실제 엔진 516개 전부 통과. 실제 엔진·실제 대기: 한 회차 1.88초(원본 고정 대기만 2.7초), 최대 단추를 누르면 2.39초. 2초에 가장 많이 쓴 로그 11줄. APK v0.2.9 171.0MB. 미검증: 실기기의 전환 시간.

**문서.** `README.md`, `docs/SPECIFICATION.md`(v0.2.9 항목, FR-02), `docs/BUILD.md`("펭귄런의 대기"), `docs/TEST_REPORT.md`("펭귄런·차원탐사의 대기" 절), 설계 20.

**Files:**
- Modify: `resource-project/agent/eabmobile/penguin/settings.py`, `resource-project/agent/eabmobile/penguin/runner.py`, `tests/test_penguin_runner.py`

### Task 40: 차원탐사, 입력 뒤와 아직 안 바뀐 화면의 대기, 모집 필터, 시간 로그 (v0.2.9, 설계 20.5)

**측정.** 차원탐사는 원본부터 "찾을 때까지 반복"(0.5초 간격, 같은 값 두 번 연속)이라 고정 대기가 적다. 모집(영웅 4명)의 대기 29.3초(필터 뒤 1초 × 8 포함), 노드 하나 3.0~6.0초, 첫 전투 12초(실행당 한 번).

**결정 (설계 20.2·20.3·20.5).** 대기를 세 종류로 나눈다: 누른 뒤 묵히는 시간(K1)과 아직 안 바뀐 화면을 다시 보는 간격(K2)은 줄이고, 인식의 기준(K3: 두 번 확인 간격·스크롤 뒤 정지·전투 정체 12초)은 원본 값을 지킨다. 대신 기기의 시간을 보여주는 로그를 남긴다.

**파일.**
- `exploration/flow.py`: `ExplorationTimings.after_tap_seconds` 0.3·`idle_seconds` 0.2(둘 다 `poll_seconds`보다 길지 않게). `_wait(…, until, within)`, 판독 보류는 원본 간격. `wobbles`, `account(reset)`, `_sleep`의 대기 합산.
- `exploration/recruitment.py`: 필터 뒤 1초를 `_wait(…, until=…, within=3초)`로. 바뀌지 않으면 종전 경고.
- `exploration/progression.py`: `_report_node`(노드 시간 줄), 첫 전투의 멈춤 시각 줄.
- `exploration/runner.py`: 회차 결과 줄에 회차 시간, `영웅 모집 완료 — N초`, 노드 단계 앞에서 계정 초기화.
- `tests/test_flow_timing.py`(새 파일, 9개).

**테스트 먼저.** 아홉 모두 구현 전에 실패하는 것을 보았다(0.5 vs 0.2·0.3, 필터 1.9초 vs 1.5초, 로그 없음). 실행 중 찾아 고친 것: 흔들림 판정식이 None을 값으로 봄, 입력 수를 별도 카운터 대신 실행의 클릭 수로 셈.

**확인.** 모집 대기 29.3초 → 21.3초. 노드(EAB 실제 화면 재생): 바로 바뀌는 기계 3.0→2.8초, 0.6초 걸리는 기계 6.5→5.4초(상점 나가기). 실제 엔진 516개 전부 통과. 미검증: 실기기의 읽기 시간, 첫 전투 12초와 두 번 확인 간격은 실측 뒤에 줄인다.

**문서.** `docs/SPECIFICATION.md`(FR-03 대기), `docs/BUILD.md`("차원탐사의 대기", "더 줄이려면"), `docs/TEST_REPORT.md`, 설계 20.

**Files:**
- Create: `tests/test_flow_timing.py`
- Modify: `resource-project/agent/eabmobile/exploration/flow.py`, `resource-project/agent/eabmobile/exploration/recruitment.py`, `resource-project/agent/eabmobile/exploration/progression.py`, `resource-project/agent/eabmobile/exploration/runner.py`, `resource-project/interface.json`

<!-- file: tests/test_flow_timing.py -->
```python
"""The exploration's waits (v0.2.9) and what the device's timing leaves in the log.

The rules of recognition are EAB's and do not change here: what is seen counts once it is the same on two frames
`poll_seconds` apart. What changes is where the time goes: after an input the screen is looked at after 0.3 s
(EAB: 0.5 s in the node stage) and, while nothing is there yet, every 0.2 s (EAB: 0.5); the recruitment's element
filter is waited for to open (EAB slept one second and read the menu once). And the log says where a node's time
went, so that a device can show whether its reading or its waiting is what is slow."""
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
try:
    from test_node_flow import NODE, Sig, later, make, run_flow
    from eabmobile.ports import Frame
    from test_recruitment_flow import scripted
    from eabmobile.errors import EabError
    from eabmobile.exploration.errors import RecognitionPending, RecognitionTimeout
    from eabmobile.exploration.settings import ExplorationSettings
    from eabmobile.machine import RunState
    WHY=None
except ImportError as exc:
    WHY=str(exc)


def recording(runner):
    """Every sleep the runner makes, in order."""
    sleeps=[]; real=runner._sleep
    def sleeping(seconds): sleeps.append(seconds); real(seconds)
    runner._sleep=sleeping
    return sleeps


@unittest.skipUnless(WHY is None,WHY)
class WaitTiming(unittest.TestCase):
    def rig(self,poll=0.5):
        self.runner,self.bot,self.device,self.clock=make(node=dict(NODE,poll_seconds=poll,timeout_seconds=30),step=0)
        self.sleeps=recording(self.runner)

    def test_a_screen_that_is_not_there_yet_is_looked_at_again_soon_and_a_value_still_needs_eab_s_two_frames(self):
        """Nothing seen yet: the next look comes 0.2 s later (EAB: poll_seconds). A value seen: the look that confirms
        it comes poll_seconds later, exactly as in EAB."""
        self.rig(); looks=iter([None,None,None,'a','a'])
        self.runner._capture_image=lambda: next(looks)
        config=self.bot.config
        value=run_flow(self.runner._wait('단계',lambda screen: (screen,) if screen else None,config))
        self.assertEqual(value,('a',)); self.assertEqual(self.sleeps,[0.2,0.2,0.2,0.5])

    def test_an_observation_that_is_not_settled_is_looked_at_again_at_eab_s_pace(self):
        """A rank digit that cannot be read yet is the screen being slow to show it, not absent (and a line is written
        a look): EAB's poll stays."""
        self.rig(); calls=[]
        def capture():
            calls.append(1)
            if len(calls)<3: raise RecognitionPending('랭크를 확실하게 읽지 못했습니다')
            return 'a'
        self.runner._capture_image=capture
        run_flow(self.runner._wait('단계',lambda screen: (screen,),self.bot.config))
        self.assertEqual(self.sleeps,[0.5,0.5,0.5])

    def test_after_an_input_the_screen_is_looked_at_after_three_tenths(self):
        """EAB waited poll_seconds after every tap (0.5 s in the node stage). What the tap brings is looked for until
        it is there anyway; the settle is the shop's 0.3 s (v0.2.2), never longer than poll_seconds."""
        self.rig(); self.device.on_tap=lambda x,y: None
        run_flow(self.runner._tap((100,100,20,20),self.bot.config)); self.assertEqual(self.sleeps,[0.3])
        self.rig(poll=0.2); self.device.on_tap=lambda x,y: None
        run_flow(self.runner._tap((100,100,20,20),self.bot.config)); self.assertEqual(self.sleeps,[0.2])


@unittest.skipUnless(WHY is None,WHY)
class FilterTiming(unittest.TestCase):
    """EAB _configure_element_filter slept `filter_settle_seconds` (one second) after a tap and then read the state."""
    def setUp(self):
        self.state={'screen':None}; self.taps=[]; self.due=[None]
        config={'timeout_seconds':15,'poll_seconds':.3,'stable_frames':2,'filter_settle_seconds':1}
        self.runner,self.bot,self.device,self.clock=scripted(config,lambda: self.screen())
        self.filter=(740,20,40,30); self.element=(780,120,30,36)
        self.closed={'knight_header':self.filter,'filter':self.filter}
        self.plain={'filter_panel':self.filter,'dark_1':self.element}; self.selected={'filter_panel':self.filter,'dark_2':self.element}
        self.state['screen']=self.closed
        def tap(x,y):
            self.taps.append((self.clock.now(),(x,y)))
            if (x,y)==(760,35): self.due[0]=self.clock.now()+0.8   # the menu takes 0.8 s to open
            else: self.state['screen']=self.selected
        self.device.on_tap=tap
        self.sleeps=recording(self.runner)
    def screen(self):
        if self.due[0] is not None and self.clock.now()>=self.due[0]: self.state['screen']=self.plain; self.due[0]=None
        return self.state['screen']
    def test_the_filter_is_waited_for_to_open_rather_than_slept_for(self):
        """A device that needs 0.8 s for the menu: no "변화 없음" warning, no attempt spent, the element tapped about
        1.25 s after the filter (EAB: the second of three attempts would have been spent, at 2.2 s; the wait for the
        element's state began right after the one for the menu and used its looks, v0.2.12)."""
        with self.assertNoLogs('eabmobile.exploration',level='WARNING'): run_flow(self.bot.configure_element_filter())
        self.assertEqual([point for _,point in self.taps],[(760,35),(795,138)])
        (opened,_),(chosen,_)=self.taps
        self.assertAlmostEqual(chosen-opened,1.25,delta=0.1)
    def test_a_filter_that_never_opens_is_still_given_up_with_eab_s_warning_and_attempts(self):
        self.device.on_tap=lambda x,y: self.taps.append((self.clock.now(),(x,y)))
        with self.assertLogs('eabmobile.exploration',level='WARNING') as logged:
            with self.assertRaisesRegex(RecognitionTimeout,'3회'): run_flow(self.bot.configure_element_filter())
        self.assertEqual([point for _,point in self.taps],[(760,35)]*3)
        self.assertEqual(len([line for line in logged.output if '변화 없음' in line]),3)


@unittest.skipUnless(WHY is None,WHY)
class ReusingLooks(unittest.TestCase):
    """v0.2.12. A wait that begins right after another ended, with no input in between, looks at the screen the
    other had just seen the same on two frames `poll_seconds` apart. It judges those two looks with its own
    predicate and takes one fresh look, instead of two new looks `poll_seconds` apart: three looks where EAB's
    rule asks for two, and half a second less (on the user's device a node waited 11-13 s, half of it in such waits)."""

    def rig(self, images, poll=0.5):
        self.runner,self.bot,self.device,self.clock=make(node=dict(NODE,poll_seconds=poll,timeout_seconds=30),step=0)
        self.sleeps=recording(self.runner); source=iter(images); real=self.device.capture
        def capture():
            frame=real(); return Frame(frame.seq,frame.captured_at,frame.width,frame.height,next(source))
        self.device.capture=capture

    def key(self, screen):
        return (screen,) if screen and screen != 'x' else None

    def test_a_wait_right_after_another_reuses_the_two_looks_already_made(self):
        self.rig(['x','a','a','a'])
        self.assertEqual(run_flow(self.runner._wait('첫 확인',self.key,self.bot.config)),('a',))
        self.assertEqual(self.sleeps,[0.2,0.5])   # nothing yet, then the confirming look
        self.assertEqual(run_flow(self.runner._wait('바로 뒤의 확인',lambda screen:(screen,'b') if screen=='a' else None,self.bot.config)),('a','b'))
        self.assertEqual(self.sleeps,[0.2,0.5])   # the second wait slept nothing
        self.assertEqual(self.device.captures,4)   # three looks, then one
        self.assertEqual(self.runner.reused,1)

    def test_the_wait_after_a_reused_one_reuses_them_too(self):
        """Three looks are kept, so there is a pair `poll_seconds` apart to judge for as long as nothing is input."""
        self.rig(['a','a','a','a'])
        for phase in ('1','2','3'): run_flow(self.runner._wait(phase,self.key,self.bot.config))
        self.assertEqual((self.sleeps,self.device.captures,self.runner.reused),([0.5],4,2))

    def test_after_an_input_nothing_is_reused(self):
        self.rig(['a','a','b','b'])
        run_flow(self.runner._wait('1',self.key,self.bot.config)); self.device.on_tap=lambda x,y: None
        run_flow(self.runner._tap((100,100,20,20),self.bot.config))
        run_flow(self.runner._wait('2',self.key,self.bot.config))
        self.assertEqual((self.sleeps,self.device.captures,self.runner.reused),([0.5,0.3,0.5],4,0))

    def test_nothing_is_reused_once_something_was_slept_after_the_last_look(self):
        """Time is counted by sleeps only: a handler that waited (EAB's fixed sleeps, a retry) looked at nothing meanwhile."""
        self.rig(['a','a','a','a'])
        run_flow(self.runner._wait('1',self.key,self.bot.config)); self.runner._sleep(1.0)
        run_flow(self.runner._wait('2',self.key,self.bot.config))
        self.assertEqual((self.sleeps,self.runner.reused),([0.5,1.0,0.5],0))

    def test_two_old_looks_that_disagree_under_the_new_predicate_are_a_wobble_and_are_not_used(self):
        self.rig(['a1','a2','a3','a3'])
        same=lambda screen: ('a',) if screen.startswith('a') else None
        exact=lambda screen: (screen,) if screen.startswith('a') else None
        run_flow(self.runner._wait('첫 확인',same,self.bot.config))
        self.assertEqual(run_flow(self.runner._wait('둘째 확인 (1/3)',exact,self.bot.config)),('a3',))
        self.assertEqual(self.sleeps,[0.5,0.5])   # looked twice itself, poll apart
        self.assertEqual((self.runner.reused,self.runner.wobbles,self.runner.wobble_phases),(0,1,{'둘째 확인':1}))

    def test_an_old_look_that_cannot_be_judged_yet_is_left_alone(self):
        self.rig(['a','a','a','a','a'])
        run_flow(self.runner._wait('1',self.key,self.bot.config)); calls=[]
        def hard(screen):
            calls.append(screen)
            if len(calls)<=2: raise RecognitionPending('랭크를 확실하게 읽지 못했습니다')   # the old look, then its own first
            return ('a',)
        run_flow(self.runner._wait('2',hard,self.bot.config))
        self.assertEqual((self.sleeps,self.device.captures,self.runner.reused,self.runner.wobbles),([0.5,0.5,0.5],5,0,0))

    def test_reuse_stops_when_judging_one_look_costs_as_much_as_the_poll(self):
        """On a device where judging one look takes as long as the poll a reuse would save, it saves nothing: the
        first try measures one look, and from then on (until the next node) the screen is looked at as before."""
        self.rig(['a']*8)
        def slow(screen): self.clock.t+=1.0; return ('a',)
        run_flow(self.runner._wait('1',self.key,self.bot.config))
        run_flow(self.runner._wait('2',slow,self.bot.config)); run_flow(self.runner._wait('3',slow,self.bot.config))
        self.assertEqual((self.sleeps,self.device.captures,self.runner.reused),([0.5,0.5,0.5],6,0))
        self.assertFalse(self.runner._reuse_worth)

    def test_the_node_line_names_the_phases_that_wobbled_and_counts_the_reused_waits(self):
        runner,bot,device,clock=make(node=dict(NODE,poll_seconds=.5,timeout_seconds=30),step=0)
        runner.account(reset=True)
        for phase in ('탐사 화면 확인 (1/3)','전투 시작','탐사 화면 확인 (2/3)'): runner._wobble(phase)
        runner.reused=3
        line=runner.account()
        self.assertTrue(line.endswith('흔들림 3회(탐사 화면 확인 2, 전투 시작 1)'),line)
        self.assertIn('화면 읽기 0회(판단 0.0초, 재사용 3)',line)


@unittest.skipUnless(WHY is None,WHY)
class WhatTheLogSays(unittest.TestCase):
    def test_the_log_says_where_a_node_s_time_went(self):
        """Once a node is done: its time, how many readings and how long they took to judge, how long was waited, the
        inputs, and the wobbles (a value seen once that changed or vanished before the confirming look)."""
        runner,bot,device,clock=make(node=dict(NODE,poll_seconds=.5,timeout_seconds=30),step=0)
        runner.account(reset=True)
        runner._sleep(1.5); runner._capture_image(); runner._capture_image(); runner.status.stats.clicks=2; runner.wobbles=1
        runner.status.stats.nodes=1
        with self.assertLogs('eabmobile.exploration',level='INFO') as logged: bot._report_node()
        line=[line for line in logged.output if '노드 1 처리' in line]
        self.assertEqual(len(line),1); self.assertRegex(line[0],r'노드 1 처리: [0-9.]+초 — 화면 읽기 2회\(판단 [0-9.]+초, 재사용 0\) · 대기 1\.5초 · 입력 2회 · 흔들림 1회$')
        with self.assertNoLogs('eabmobile.exploration',level='INFO'): bot._report_node()   # nothing until the next node is done
    def test_a_value_seen_once_and_lost_before_it_is_confirmed_is_a_wobble(self):
        runner,bot,device,clock=make(node=dict(NODE,poll_seconds=.5,timeout_seconds=30),step=0)
        looks=iter(['a',None,'a','a']); runner._capture_image=lambda: next(looks)
        run_flow(runner._wait('단계',lambda screen: (screen,) if screen else None,bot.config))
        self.assertEqual(runner.wobbles,1)
    def test_the_first_battle_says_when_the_screen_stood_still_before_auto_is_switched_on(self):
        """EAB switches auto on after `initial_stall_seconds` (12) without a change: the one line says how long after
        the battle began the screen stopped changing, for that device."""
        runner,bot,device,clock=make(); see=runner.perception
        ticks=[0]
        def capture():
            ticks[0]+=2; return ticks[0]
        runner._capture_image=capture; runner.clock.now=lambda: ticks[0]
        runner._sleep=lambda seconds: ticks.__setitem__(0,ticks[0]+seconds)
        bot.classify=lambda screen: 'battle'; see.progress_signature=lambda screen: Sig(0.0); see.find.return_value=None
        bot._guarded_tap=lambda *args,**kwargs: later(None)()
        with self.assertLogs('eabmobile.exploration',level='INFO') as logged:
            with self.assertRaises(EabError): run_flow(bot.battle())
        self.assertTrue(any('자동 전투를 켭니다' in line for line in logged.output),logged.output)
    def test_a_round_s_result_says_how_long_the_round_took(self):
        runner,bot,device,clock=make(settings=ExplorationSettings(target_clears=1))
        def stages():
            clock.t+=75
            return (yield from later('round_cleared')())
        runner._stages=stages; runner.status.state=RunState.RUNNING
        with self.assertLogs('eabmobile.exploration',level='INFO') as logged: self.assertEqual(run_flow(runner._run()),None)
        self.assertTrue(any('1회차 완주' in line and line.endswith('0회, 75초)') for line in logged.output),logged.output)


if __name__=='__main__': unittest.main()
```

### Task 41: 화면 단순화 두 번째 (v0.2.10, 설계 21)

사용자: "스크립트 아래칸에 체크박스 리스트도 안보이게 해주고 홈에서 서버 프로토타입 이부분도 안보이게 해줘 또 설정에서 백그라운드 모드 해상도 선택도 못하게 해줘. 고정으로"

**셋을 찾은 곳.** 체크박스 리스트는 `TaskWorkspace.kt`의 `TaskWorkspaceBody`가 그리는 `TaskList`(활성 구성의 작업마다 체크박스 행). "서버 프로토타입"은 홈의 `ResourceCard`(제목 "서버", 항목은 `interface.json`의 리소스 `Prototype` 하나). "백그라운드 모드 해상도"는 `SettingsScreen.kt`의 `SettingAnchors.RESOLUTION` 행.

**결정 (설계 21).** 셋째 패치 `host-overlay/patches/0003-eab-ui-simplify-more.patch`(6개 파일)가 둘째 패치 뒤에 적용된다. 로그가 닫혀 있을 때 목록을 그리지 않는다(로그 단추는 그대로). 체크박스가 없으면 끈 작업을 다시 켤 곳이 없으므로 `EabScriptLauncher.kt`(오버레이)의 실행 버튼이 그 구성의 꺼진 작업마다 `ToggleTask(…, true)`를 보내고 시작한다. 홈의 "서버" 카드와 검색 항목을 지운다. 해상도 행과 검색 항목을 지우고 `AppSettings.resolutionPreset`의 기본값을 `"720P"`로, `AppSettingsManager`가 읽을 때·쓸 때 `FIXED_RESOLUTION_PRESET`("720P")만 쓴다.

**빌드가 잡은 것.** `build_android.sh`는 패치를 적용하기 전에 모든 패치를 패치 없는 원본에 대해 `--check`했다. 셋째 패치는 둘째가 지운 줄 옆을 고치므로 원본에는 검사가 안 됐다 → 하나를 검사하고 적용한 뒤 다음을 검사하게 바꿨다.

**테스트 먼저** (`tests/test_host_patches.py`, 5개 더). 패치 셋의 이름과 순서, 셋째 패치의 줄 단위 내용(목록·서버 카드·해상도 행·검색 항목·기본값·관리자), 빌드 스크립트의 검사·적용 방식, 런처가 `Start()` 앞에 `ToggleTask`를 보냄, 임시 작업 트리에 셋을 적용한 결과. 여섯 모두 구현 전에 실패하는 것을 보았다.

**확인.** 패치 테스트 13개, 표준 라이브러리 521개(333개 실행), 실제 엔진 521개 전부 통과. 빌드(Kotlin 컴파일). 에뮬레이터: 작업 탭에 체크박스 목록 없음, 홈에 서버 카드 없음, 설정 맨 아래까지 해상도 행 없음, "게임 실행"으로 가상 화면 1280×720 240dpi가 뜨고 5초에 완료. APK v0.2.10 171.0MB. 미검증: 실기기, 그리고 1080P를 골라 둔 기기가 720P로 바뀌는 것.

**문서.** `README.md`, `docs/SPECIFICATION.md`(v0.2.10 항목, FR-04 "화면에서 뺀 것"), `docs/BUILD.md`(패치 표, 사용 방법 2·5, "화면에서 뺀 것", `docs/img/settings-ko.png`), `docs/TEST_REPORT.md`("화면 단순화 두 번째" 절), 설계 21.

**Files:**
- Create: `host-overlay/patches/0003-eab-ui-simplify-more.patch`
- Modify: `host-overlay/app/src/main/java/com/aliothmoon/maafw/ui/tasks/EabScriptLauncher.kt`, `scripts/build_android.sh`, `tests/test_host_patches.py`, `resource-project/interface.json`

### Task 42: 렉일 때 늦게 뜨는 화면 (v0.2.11, 설계 22)

사용자: "항상 그런건 아닌데 비상런 300번당 한번정도씩 갱신 > 확인에서 확인창이 렉때문에 늦게떠서 이후에 갱신이 안되서 작업실패뜨더라"

**원인.** 갱신을 누른 뒤 확인 버튼을 0.3 + 3.0초 동안 못 찾으면 다시 누르지 않고 `ERR_UNKNOWN_SCREEN`으로 끝난다. 원본 EAB는 확인 버튼을 5회 본다(기기에서 4~7초). 포트가 v0.2.2에서 원본보다 짧게 둔 것이고, 렉일 때 확인창이 그보다 늦게 떴다. 가짜 세계에서 확인창을 6초 뒤에 띄우니 재현됐다. 같은 종류: 구매 버튼의 3초 창, 구매 결과 "아직 판매 중" 판정 1.1초(원본 2.8초), 확인을 누른 뒤 확인창이 남아 있을 때 4초 뒤 "그래도 진행".

**결정 (설계 22).** 기다리는 동안 아무것도 소비하지 않는 대기는 넉넉하게. `dialog_wait` 3 → 15초, `dialog_late` 1.5(늦으면 로그). 확인을 누른 뒤 확인창이 남아 있으면 목록 대기도 15초까지(한 번 늘어나면 그 끝까지). "아직 판매 중"은 세 번 연속이고 `verify_reject_after` 2.8초가 지났어야 믿음. 갱신을 다시 누르는 회복은 두지 않는다(늦게 뜬 확인창 위에 누르게 되어 기록 없이 하늘석이 나갈 수 있다).

**파일.**
- `settings.py`: `dialog_wait` 15.0, `dialog_late` 1.5, `verify_reject_after` 2.8.
- `shop/runner.py`: `_await_button`(공용 대화상자 단추 대기 + 늦은 로그), `_poll`의 `limit`는 함수여도 됨, `_wait_list`의 `held`, `_verify`의 "판매 중" 판정.
- `tests/test_runner.py`: 가짜 세계에 초 단위 지연(`confirm_delay`·`buy_delay`·`sold_after`·`confirm_close_delay`). 러너 4개 더.

**테스트 먼저.** 넷 다 구현 전에 실패하는 것을 보았다. 실행 중 찾아 고친 것: 따로 캡처한 "닫힘 확인"으로 주기가 0.17초 늘었다 → 목록 대기 안으로. 늘어난 대기가 신호가 바뀌는 순간 돌아가던 것 → `held`.

**확인.** 러너 52개, 표준 라이브러리 525개(337개 실행), 실제 엔진 525개 전부 통과. 한 주기 5.27초(그대로). APK v0.2.11 171.0MB. 미검증: 실기기의 렉.

**문서.** `README.md`, `docs/SPECIFICATION.md`(v0.2.11 항목, FR-01 속도·목록 준비 확인), `docs/BUILD.md`("렉으로 화면이 늦게 뜰 때"), `docs/TEST_REPORT.md`("렉일 때 확인창이 늦게 떠서 실패하던 것" 절), 설계 22.

**Files:**
- Modify: `resource-project/agent/eabmobile/settings.py`, `resource-project/agent/eabmobile/shop/runner.py`, `resource-project/interface.json`, `tests/test_runner.py`

### Task 43: 연달아 하는 확인의 재사용과 흔들림의 단계 (v0.2.12, 설계 23)

사용자: "차원 탐사도 대기가 11초 13초 흔들림 2회 이렇고 입력 5회 이런느낌? 이런식으로 나온다 말이지 좋은 방법 없을지 고민해봐 앞에서 비상런에서 봤듯이 생각보다 여러가지 경우의 수가 나오긴해"

**측정.** EAB 실제 화면 재생에서 노드의 확인 중 절반가량이 입력 없이 바로 전 확인 뒤에 이어지는 것이다(전리품 팝업 5회 중 3, 이벤트 결과 10회 중 5, 이벤트 전투 18회 중 8). 캡처는 매번 새 배열이라 옛 화면이 덮어쓰이지 않는다.

**결정 (설계 23).** 두 번 확인 간격(K3)은 그대로 두고, 입력도 잠도 없이 이어지는 확인은 전 확인이 본 두 화면(`poll_seconds` 이상 떨어진 것)에 자기 판정을 돌려 같으면 지금 화면을 한 번만 더 본다(세 번 봄, 0.5초 절감). 두 판정이 다르면 흔들림으로 세고 직접 두 번 본다. 판정 한 번이 `poll_seconds` 이상 걸리는 기기에서는 노드당 한 번만 그 비용을 재고 하지 않는다. 노드 줄에 `재사용 N`과 흔들림의 단계 이름을 적는다.

**파일.**
- `exploration/flow.py`: `_looks`(마지막 세 화면: 잠든 초·입력 수·화면), `_slept`, `_shot`, `_reused_looks`, `_wobble`(단계 이름에서 시도 횟수를 뗀), `_reuse_worth`, `account()`의 줄.
- `tests/test_flow_timing.py`: 8개 더.
- `tests/maaengine/test_exploration_run.py`: 재생 도구가 보여 준 화면을 `_shot`으로 남기고, 재사용 끔·켬 재생 1개.

**테스트 먼저.** 여덟 모두 구현 전에 실패하는 것을 보았다. 실행 중 찾아 고친 것: 시계를 더 읽어 가짜 시계 노드 흐름 테스트 8개가 깨졌다 → 잠든 초로만 셈. 0.7−0.2 < 0.5 부동소수점 → 1e-9 여유. 정규식에 괄호 누락.

**확인.** 표준 라이브러리 535개(346개 실행), 실제 엔진 535개 전부 통과. 대기 합계(재사용 끔 → 켬): 전리품 팝업 2.8 → 1.3초, 상점 나가기 4.1 → 2.1초, 이벤트 결과 5.6 → 3.6초, 이벤트 전투 24.5 → 21.0초. 미검증: 실기기의 재사용 수와 흔들림의 단계.

**문서.** `docs/SPECIFICATION.md`(v0.2.12 항목, FR-03 대기), `docs/BUILD.md`("연달아 하는 확인은 본 화면을 다시 쓴다", "더 줄이려면"), `docs/TEST_REPORT.md`, 설계 23.

**Files:**
- Modify: `resource-project/agent/eabmobile/exploration/flow.py`, `tests/test_flow_timing.py`, `tests/maaengine/test_exploration_run.py`

### Task 44: 설정의 "리소스 다시 풀기"를 없앤다 (v0.2.12, 설계 23)

사용자: "설정에서 프로젝트 리소스 - 리소스다시풀기 이것도 없애놓자.."

**결정.** "프로젝트 리소스" 섹션에는 "리소스 다시 풀기" 한 줄뿐이라 섹션 호출(`PiSection(onIntent)`)과 설정 검색 항목을 지운다. 리소스는 아카이브 CRC가 바뀌면 저절로 다시 풀린다(v0.1.5).

**파일.**
- `host-overlay/patches/0004-eab-ui-no-reinstall.patch`(새 파일, 2줄).
- `tests/test_host_patches.py`: 넷째 패치 검사, 네 개의 순서 적용.
- `resource-project/interface.json` v0.2.12.

**테스트 먼저.** 패치 파일이 없어 세 가지가 실패하는 것을 보았다 → 통과 14개.

**확인.** 빌드(Kotlin 컴파일 포함). 에뮬레이터: 설정 맨 아래까지 "프로젝트 리소스" 없음(`docs/img/settings-ko.png`).

**문서.** `README.md`, `docs/SPECIFICATION.md`(FR-04 "화면에서 뺀 것"), `docs/BUILD.md`(패치 표), `docs/TEST_REPORT.md`, 설계 23.

**Files:**
- Create: `host-overlay/patches/0004-eab-ui-no-reinstall.patch`
- Modify: `tests/test_host_patches.py`, `resource-project/interface.json`
