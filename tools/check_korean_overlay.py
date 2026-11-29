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
