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
