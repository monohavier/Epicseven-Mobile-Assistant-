"""tools/gear_tables.py (v0.3.14) writes EAB's two catalog tables — the game's facts, an item code's slot and level and
a hero code's English name — as the generated GearTables.kt. EAB's checkout is data alone: the two dictionary literals
are taken out of the text with ast.literal_eval, and no line of EAB's is imported or run (docs/UPSTREAM.md). The
generator is checked on literals of its own; the file in the repository on its shape; with EAB_CHECKOUT, on identity."""
import ast
import io
import os
import re
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import gear_tables  # noqa: E402

GENERATED = ROOT / 'host-overlay/app/src/main/java/com/aliothmoon/maafw/gearopt/extract/GearTables.kt'
EAB = os.environ.get('EAB_CHECKOUT')


class ReadingTheTables(unittest.TestCase):
    def test_a_dictionary_literal_is_taken_out_of_the_text_by_its_name(self):
        text = 'GEAR = {"e1j6w": ("weapon", 78),\n      "eah13h": ("helm", 88)}\nHEROES = {"c1144": "Abigail"}\nOTHER = 1\n'
        self.assertEqual(gear_tables.literal(text, 'GEAR'), {'e1j6w': ('weapon', 78), 'eah13h': ('helm', 88)})
        self.assertEqual(gear_tables.literal(text, 'HEROES'), {'c1144': 'Abigail'})
        # braces inside strings do not count, and a dictionary nested deeper closes only when the outer one does
        # a brace inside a string is not counted, nor one in a comment
        deep = 'X = {"a": {"b": {"c": "}"}}}  # { \nY = {"q": "it\'s"}\n'
        self.assertEqual(gear_tables.literal(deep, 'X'), {'a': {'b': {'c': '}'}}})
        self.assertEqual(gear_tables.literal(deep, 'Y'), {'q': "it's"})

    def test_nothing_of_the_checkout_is_run(self):
        """The checkout is data: a literal is read, a call is not made."""
        with self.assertRaises(Exception) as refused:
            gear_tables.literal('GEAR = {"x": __import__("os").getcwd()}\n', 'GEAR')
        self.assertNotIsInstance(refused.exception, SystemExit)
        with self.assertRaises(ValueError):
            gear_tables.literal('GEAR = [1, 2]\n', 'GEAR')                 # not a dictionary's start: nothing to take
        with self.assertRaises(SystemExit):
            gear_tables.literal('GEAR = {"a": ("helm", 1)', 'GEAR')        # never closed
        with self.assertRaises(ValueError):
            gear_tables.literal('HEROES = {}\n', 'GEAR')                   # not there at all

    def test_the_shape_of_the_tables_is_checked(self):
        good = {'e1j6w': ('weapon', 78), 'eah13h': ('helm', 88)}
        gear_tables.check(good, {'c1144': 'Abigail', 'c9999': 'Abigail'})  # two codes, one name: a note only
        for bad in ({'': ('helm', 1)}, {'x': ('shield', 1)}, {'x': ('helm', 0)}, {'x': ('helm', 101)}, {'x': ('helm', '78')}, {7: ('helm', 1)}):
            with self.assertRaises(SystemExit, msg=bad):
                gear_tables.check(bad, {})
        for bad in ({'': 'Name'}, {'c1': ''}, {'c1': '   '}, {'c1': 12}):
            with self.assertRaises(SystemExit, msg=bad):
                gear_tables.check(good, bad)
        notes = io.StringIO()
        with redirect_stderr(notes):
            gear_tables.check(good, {'c1144': 'Abigail', 'c9999': 'Abigail'})
        self.assertIn('share a name', notes.getvalue())

    def test_kotlin_strings_are_escaped_and_the_file_is_eab_s_free_of_code(self):
        self.assertEqual(gear_tables.kotlin('a"b$c\\d\ne'), '"a\\"b\\$c\\\\d\\ne"')
        text = gear_tables.render({'e1j6w': ('weapon', 78)}, {'c1144': 'Abigail'}, 'b5f2d99', 'add4a910297e6d2f')
        self.assertIn('package com.aliothmoon.maafw.gearopt.extract', text)
        self.assertIn('internal object GearTables {', text)
        self.assertIn('"e1j6w" to ("weapon" to 78),', text)
        self.assertIn('"c1144" to "Abigail",', text)
        self.assertIn('커밋 b5f2d99, 파일 sha256 add4a910297e6d2f', text)
        self.assertIn('GPL-3.0', text)
        self.assertNotIn('import ', text)
        self.assertFalse(re.search(r'^\s*(def|class|import) ', text, re.M), text)
        self.assertTrue(text.endswith('}\n'))


class TheGeneratedFile(unittest.TestCase):
    def setUp(self):
        self.text = GENERATED.read_text(encoding='utf-8')

    def test_it_says_it_is_generated_and_where_the_tables_come_from(self):
        self.assertTrue(self.text.startswith('// 생성 파일 — 손으로 고치지 않는다. tools/gear_tables.py --eab <EAB 체크아웃>이 다시 쓴다.\n'))
        self.assertRegex(self.text, r'(?m)^// EAB src/gear_catalog\.py의 정적 표 두 개\(커밋 [0-9a-f]{7}, 파일 sha256 [0-9a-f]{16}\)')
        self.assertIn('// EAB는 GPL-3.0이고', self.text)
        self.assertIn('README의 라이선스 항·docs/UPSTREAM.md', self.text)   # the repository has no NOTICE.md of its own

    def test_every_entry_is_as_expected(self):
        gear = re.findall(r'^        "([^"]+)" to \("(weapon|helm|armor|neck|ring|boot)" to (\d+)\),$', self.text, re.M)
        heroes = re.findall(r'^        "([^"]+)" to "([^"]+)",$', self.text, re.M)
        self.assertEqual(len(gear), 460)
        self.assertEqual(len(heroes), 396)
        self.assertEqual(len({code for code, _, _ in gear}), 460)
        self.assertEqual(len({code for code, _ in heroes}), 396)
        self.assertTrue(all(1 <= int(level) <= 100 for _, _, level in gear))
        self.assertTrue(all(name.strip() for _, name in heroes))
        # nothing else is in the object
        body = self.text[self.text.index('internal object GearTables {'):]
        self.assertEqual(len([line for line in body.splitlines() if line.startswith('        "')]), 460 + 396)

    def test_the_tool_never_imports_nor_runs_the_checkout(self):
        tool = (ROOT / 'tools/gear_tables.py').read_text(encoding='utf-8')
        self.assertIn('ast.literal_eval(', tool)
        for word in ('importlib', 'exec(', 'eval(', 'runpy', 'subprocess.run([sys.executable'):
            self.assertNotIn(word, tool.replace('ast.literal_eval(', ''), word)
        self.assertIn("'git', '-C', str(args.eab), 'rev-parse'", tool)


@unittest.skipUnless(EAB and (Path(EAB) / 'src/gear_catalog.py').is_file(), 'the EAB checkout is not on this machine')
class AgainstTheCheckout(unittest.TestCase):
    def test_the_file_in_the_repository_is_what_the_checkout_makes_now(self):
        done = subprocess.run([sys.executable, '-I', str(ROOT / 'tools/gear_tables.py'), '--eab', EAB, '--check'],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('identical: gear 460, heroes 396', done.stdout)


if __name__ == '__main__':
    unittest.main()
