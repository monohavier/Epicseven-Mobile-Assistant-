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
