#!/usr/bin/env bash
# Build the MaaFwApp host at a pinned commit with this project's resource and Python agent: a debug APK by
# default, a signed release APK with `--release` (R8 shrinking, the host's own release build type).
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

VARIANT=debug
case "${1:-}" in
  ''|--debug) VARIANT=debug ;;
  --release) VARIANT=release ;;
  *) die "usage: build_android.sh [--debug|--release]" ;;
esac
TASK="$VARIANT"
[[ "$VARIANT" == release ]] && TASK=Release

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
# Left out are caches nothing is built from (`__pycache__`, the matcher's PNG cache): every test run writes them
# anew and sync copies them again, so counting them would stop the build for nothing.
duplicates="$(cd "$ROOT" && find host-overlay resource-project/agent resource-project/resource \
  \( -name __pycache__ -o -name eabmobile-cache \) -prune -o -name '* [2-9].*' -print)"
# Read to the end before showing the first few: cut short by `head`, find is stopped by the closed pipe, and pipefail
# would then end the build with a bare 141 instead of this message
[[ -z "$duplicates" ]] || die "duplicate copies made by file sync; delete them first: $(printf '%s\n' "$duplicates" | awk 'NR <= 5')"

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
VERSION_NAME="$("$PYTHON" -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["version"].lstrip("v"))' \
  "$ROOT/resource-project/interface.json")"
"$PYTHON" - "$ABI" "${NDK_VERSION:-}" "$VERSION_NAME" <<'PY'
import re
import sys
from pathlib import Path

abi, ndk, version = sys.argv[1], sys.argv[2], sys.argv[3]
props = Path('local.properties')
drop = re.compile(r'^\s*(pi\.profile|build\.(debugAbi|releaseAbi|ndkVersion|versionName))\s*[=:]')
lines = [line for line in props.read_text(encoding='utf-8').splitlines() if line.strip() and not drop.match(line)] \
    if props.exists() else []
lines += [f'build.debugAbi={abi}', f'build.releaseAbi={abi}', f'build.versionName={version}']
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
  rm -rf "$HOST/app/src/main/res/values-ko" \
         "$HOST/app/src/main/res/values/eab_epiccoach_strings.xml" \
         "$HOST/app/src/main/java/com/aliothmoon/maafw/ui/tasks/EabScriptLauncher.kt" \
         "$HOST/app/src/main/java/com/aliothmoon/maafw/remote/internal/KeyboardHandoverActivity.kt" \
         "$HOST/app/src/main/java/com/aliothmoon/maafw/epiccoach" \
         "$HOST/app/src/test/java/com/aliothmoon/maafw/epiccoach" \
         "$HOST/app/src/main/res/values/eab_gear_strings.xml" \
         "$HOST/app/src/main/res/xml/eab_gear_network_security.xml" \
         "$HOST/app/src/main/java/com/aliothmoon/maafw/gearopt" \
         "$HOST/app/src/test/java/com/aliothmoon/maafw/gearopt"
}
trap restore_host EXIT

# Korean UI for the host shell, which ships only Chinese and English, and the launcher source.
"$PYTHON" "$ROOT/scripts/fetch_ocr_models.py" --check || die "OCR models missing or altered: python3 scripts/fetch_ocr_models.py"
"$PYTHON" "$ROOT/tools/check_korean_overlay.py" --host "$HOST"
cp -R "$ROOT/host-overlay/app/src/main/res/." app/src/main/res/
cp -R "$ROOT/host-overlay/app/src/main/java/." app/src/main/java/

# The release signing key (v0.2.14). It is made on first use, outside the project: inside it could be committed,
# and whoever holds it could sign an update. Its password is random and kept beside it. A release installs only
# over a build signed with this key (a debug build has the debug key and is uninstalled first); back the folder up.
KEYSTORE_DIR="$BUILD_ROOT/keystore"
KEYSTORE="$KEYSTORE_DIR/release.jks"
SIGNING="$KEYSTORE_DIR/signing.properties"
release_signing() {
  if [[ ! -f "$KEYSTORE" ]]; then
    info "making the release keystore in $KEYSTORE_DIR (keep it: every later release must be signed with it)"
    local password
    password="$("$PYTHON" -c 'import secrets; print(secrets.token_urlsafe(24))')"
    mkdir -p "$KEYSTORE_DIR" && chmod 700 "$KEYSTORE_DIR"
    "$JAVA_HOME/bin/keytool" -genkeypair -keystore "$KEYSTORE" -storetype PKCS12 -alias eab-mobile \
      -keyalg RSA -keysize 4096 -validity 10950 -storepass "$password" -keypass "$password" \
      -dname "CN=Epic Seven Assistant" >/dev/null 2>&1 || die "could not make the release keystore"
    chmod 600 "$KEYSTORE"
    ( umask 077; printf 'KEYSTORE_PASSWORD=%s\nKEY_ALIAS=eab-mobile\nKEY_PASSWORD=%s\n' "$password" "$password" > "$SIGNING" )
  fi
  # shellcheck disable=SC1090
  . "$SIGNING"
  export KEYSTORE_PATH="$KEYSTORE" KEYSTORE_PASSWORD KEY_ALIAS KEY_PASSWORD
}
[[ "$VARIANT" == release ]] && release_signing

# Incremental Kotlin and dex outputs go stale when the host sources change shape (patches applied or
# reverted, host unit tests run unpatched): D8 then fails on an unrelated class. Forget them when the
# source state differs from the last build.
STATE_FILE="$BUILD_ROOT/.host-build-state"
STATE="$(find "$ROOT/host-overlay" -type f | LC_ALL=C sort | xargs cat | "$PYTHON" -c 'import hashlib,sys; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())')"
if [[ "$(cat "$STATE_FILE" 2>/dev/null)" != "$MAAFWAPP_COMMIT $STATE" ]]; then
  rm -rf app/build/intermediates/built_in_kotlinc app/build/intermediates/dex \
         app/build/intermediates/packaged_res app/build/intermediates/incremental
  echo "$MAAFWAPP_COMMIT $STATE" > "$STATE_FILE"
fi

# AGP packages a debug APK by updating the file in place, and the room of an entry it replaces (assets/pi.zip
# changes with every change to the agent or the resources) stays in the file unused: a build grew by 38 MB that
# way. Packaging into a file that does not exist yet keeps the APK as small as its contents (checked afterwards).
rm -f "app/build/outputs/apk/$VARIANT"/*.apk

info "Gradle assemble$TASK (JDK $JAVA_MAJOR)"
bash ./gradlew --console=plain ":app:assemble$TASK"

shopt -s nullglob
apks=("$HOST"/app/build/outputs/apk/"$VARIANT"/*.apk)
AAPT2="$(ls -d "$SDK"/build-tools/*/aapt2 | sort -V | tail -1)"
# grep -q closes the pipe early and pipefail would turn that into a false failure; match a whole line instead.
"$AAPT2" dump configurations "${apks[0]}" | grep -qx "ko" || die "Korean UI resources are missing from the APK"
[[ ${#apks[@]} -eq 1 ]] || die "expected exactly one $VARIANT APK, found ${#apks[@]}"
SIGNING_NOTE=""
if [[ "$VARIANT" == release ]]; then
  APKSIGNER="$(ls -d "$SDK"/build-tools/*/apksigner | sort -V | tail -1)"
  CERT="$("$APKSIGNER" verify --print-certs "${apks[0]}" | awk '/certificate SHA-256 digest/ { print $NF; exit }')"
  [[ -n "$CERT" ]] || die "the release APK is not signed"
  SIGNING_NOTE="signing_cert_sha256=$CERT"
fi
"$PYTHON" "$ROOT/scripts/apk_waste.py" "${apks[0]}" || die "the APK carries unused space (see scripts/apk_waste.py)"
cp "${apks[0]}" "$ROOT/dist/"
APK_SHA="$("$PYTHON" -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "${apks[0]}")"
{
  echo "maafwapp_commit=$(git rev-parse HEAD)"
  echo "maafw_framework_tag=$MAAFW_TAG"
  echo "agent_core_tag=$CORE_TAG"
  cat "$ROOT/dist/downloads.txt"
  echo "abi=$ABI"
  echo "variant=$VARIANT"
  echo "version_name=$VERSION_NAME"
  [[ -z "$SIGNING_NOTE" ]] || echo "$SIGNING_NOTE"
  echo "jdk=$JAVA_MAJOR"
  echo "ndk=$NDK_NOTE"
  echo "apk=$(basename "${apks[0]}")"
  echo "apk_sha256=$APK_SHA"
  echo "built_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "$ROOT/dist/build-versions.txt"
cp "$ROOT/dist/build-versions.txt" "$ROOT/dist/build-versions-$VARIANT.txt"   # the latest of each kind, whatever was built after it
cat "$ROOT/dist/build-versions.txt"
if [[ "$VARIANT" == release ]]; then
  echo "Release APK in $ROOT/dist (signed with $KEYSTORE). It installs over a build signed with the same key;"
  echo "a debug build has another signature and is uninstalled first. Device checks are still required."
else
  echo "Debug APK in $ROOT/dist (Korean UI included). Device checks (install, Shizuku, virtual display, capture/input) are still required."
fi
echo "Install over the previous build with 'adb install -r'. Project resources are unpacked again whenever the"
echo "packaged project changes (host patch: install marker = versionCode + PI archive CRC); settings are kept."
