"""EAB의 장비 카탈로그 표 두 개를 읽어 코틀린 생성 파일로 쓴다 (v0.3.14, 설계 §9.5).

EAB 체크아웃은 자료일 뿐이다: ``src/gear_catalog.py``의 글을 읽어 ``GEAR``·``HEROES`` 두 딕셔너리 리터럴을
``ast.literal_eval``로 값만 꺼낸다 — EAB의 코드를 가져오지도 실행하지도 않는다. 표는 게임의 사실이다
(아이템 코드→부위·레벨, 영웅 코드→영문 이름). EAB는 이 표를 Fribbels에서 왔다고 적었고 EAB는 GPL-3.0이다
(이 프로젝트는 AGPL-3.0 — docs/UPSTREAM.md·README의 라이선스 항).

사용: python3 tools/gear_tables.py --eab <EAB 체크아웃> [--check]
  --check  저장소의 생성 파일이 지금 다시 만든 것과 같은지만 본다 (EAB_CHECKOUT으로도 줄 수 있다).
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'host-overlay/app/src/main/java/com/aliothmoon/maafw/gearopt/extract/GearTables.kt'
SLOTS = ('weapon', 'helm', 'armor', 'neck', 'ring', 'boot')


def literal(text: str, name: str) -> dict:
    """`NAME = {` 로 시작하는 딕셔너리 리터럴의 값. 글줄 속의 중괄호와 주석은 세지 않고, 바깥 중괄호가 닫히는
    곳까지 글을 잘라낸다."""
    found = re.search(rf'(?m)^{re.escape(name)} = \{{', text)                    # a line of its own
    if found is None:
        raise ValueError(f'{name} is not there')
    start = found.end() - 1
    depth, index, length = 0, start, len(text)
    while index < length:
        char = text[index]
        if char in "'\"":
            quote = text[index:index + 3] if text[index:index + 3] in ('"""', "'''") else char
            index += len(quote)
            while index < length and not text.startswith(quote, index):
                index += 2 if text[index] == '\\' else 1
            index += len(quote)
            continue
        if char == '#':
            index = text.find('\n', index)
            if index < 0:
                break
            continue
        if char == '{':
            depth += 1
        elif char == '}':
            depth -= 1
            if depth == 0:
                value = ast.literal_eval(text[start:index + 1])
                if not isinstance(value, dict):
                    raise SystemExit(f'{name} is not a dictionary')
                return value
        index += 1
    raise SystemExit(f'{name} is not closed')


def check(gear: dict, heroes: dict) -> None:
    """표의 모양: 코드는 글자, 부위·레벨은 게임의 범위, 영웅 이름은 비지 않은 글자."""
    for code, (slot, level) in gear.items():
        if not isinstance(code, str) or not code or slot not in SLOTS or type(level) is not int or not 1 <= level <= 100:
            raise SystemExit(f'a gear entry is not as expected: {code!r}')
    for code, name in heroes.items():
        if not isinstance(code, str) or not code or not isinstance(name, str) or not name.strip():
            raise SystemExit(f'a hero entry is not as expected: {code!r}')
    if len(set(heroes.values())) != len(heroes):
        print('note: two hero codes share a name', file=sys.stderr)


def kotlin(text: str) -> str:
    return '"' + text.replace('\\', '\\\\').replace('"', '\\"').replace('$', '\\$').replace('\n', '\\n') + '"'


def render(gear: dict, heroes: dict, commit: str, digest: str) -> str:
    lines = [
        '// 생성 파일 — 손으로 고치지 않는다. tools/gear_tables.py --eab <EAB 체크아웃>이 다시 쓴다.',
        '// EAB src/gear_catalog.py의 정적 표 두 개(커밋 ' + commit + ', 파일 sha256 ' + digest + ') — 게임의 사실만 담은 자료다.',
        '// EAB는 GPL-3.0이고 이 표를 "Fribbels 코드 표"라 적었다. 라이선스는 README의 라이선스 항·docs/UPSTREAM.md.',
        'package com.aliothmoon.maafw.gearopt.extract',
        '',
        '/** EAB의 장비 카탈로그 표: 아이템 코드 → 부위·레벨, 영웅 코드 → 영문 이름 (v0.3.14, 설계 §9.5). */',
        'internal object GearTables {',
        '    /** 아이템 코드 → (부위, 레벨). */',
        '    val GEAR: Map<String, Pair<String, Int>> = mapOf(',
    ]
    lines += [f'        {kotlin(code)} to ({kotlin(slot)} to {level}),' for code, (slot, level) in gear.items()]
    lines += [
        '    )',
        '',
        '    /** 영웅 코드 → 영문 이름. */',
        '    val HEROES: Map<String, String> = mapOf(',
    ]
    lines += [f'        {kotlin(code)} to {kotlin(name)},' for code, name in heroes.items()]
    lines += ['    )', '}', '']
    return '\n'.join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--eab', required=True, type=Path, help='EAB 체크아웃 (v1.9.2에서 읽었다)')
    parser.add_argument('--check', action='store_true', help='저장소의 생성 파일과 비교만 한다')
    args = parser.parse_args()
    source = (args.eab / 'src/gear_catalog.py').read_text(encoding='utf-8')
    gear, heroes = literal(source, 'GEAR'), literal(source, 'HEROES')
    check(gear, heroes)
    try:
        commit = subprocess.run(['git', '-C', str(args.eab), 'rev-parse', '--short=7', 'HEAD'], capture_output=True,
                                text=True, timeout=10, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        commit = 'unknown'
    text = render(gear, heroes, commit, hashlib.sha256(source.encode('utf-8')).hexdigest()[:16])
    if args.check:
        current = OUTPUT.read_text(encoding='utf-8') if OUTPUT.exists() else ''
        if current != text:
            print('DIFFERS', OUTPUT)
            return 1
        print(f'identical: gear {len(gear)}, heroes {len(heroes)}')
        return 0
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(text, encoding='utf-8')
    print(f'{OUTPUT.relative_to(ROOT)}: gear {len(gear)}, heroes {len(heroes)} (EAB {commit})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
