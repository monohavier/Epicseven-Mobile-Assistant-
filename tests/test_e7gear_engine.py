"""The vendored e7gear engine (resource-project/agent/eabmobile/e7gear/vendor/): the code is the site's, letter for
letter; it imports nothing beyond the standard library and itself, evaluates nothing, starts nothing, reaches no
network and writes nothing that a judgment can reach; and it answers what the site's own engine, run as it is on
these same gears, answered (tests/fixtures/e7gear-golden.json, written by tools/vendor_e7gear.py from the original
bundle). The catalog it loads is the slimmed one (tools/vendor_e7gear.py `slim`), so this is also the proof that the
slimming changed no answer."""
import ast, hashlib, json, re, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'e7gear' / 'vendor'
FIXTURES = ROOT / 'tests' / 'fixtures'
sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
sys.path.insert(0, str(ROOT / 'tools'))
from e7gear_answers import GRADES, answers
from eabmobile.e7gear.runner import Engine

PROVENANCE = json.loads((VENDOR / 'provenance.json').read_text(encoding='utf-8'))
FILES = PROVENANCE['files']
CODE = sorted(name for name, entry in FILES.items() if entry['kind'] == 'code')
STDLIB = {'__future__', 'calendar', 'collections', 'copy', 'datetime', 'functools', 'hashlib', 'itertools', 'json',
          'math', 'pathlib', 're', 'typing', 'unicodedata'}
# The three functions of the engine that write a file — a hero profile a visitor of the site's local server saves.
WRITERS = ('save_default_profile', 'save_user_profile', 'delete_profile')


def tree(name):
    return ast.parse((VENDOR / name).read_text(encoding='utf-8'), filename=name)


def imported(name):
    """The top-level module of every import of one file."""
    for node in ast.walk(tree(name)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split('.')[0]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module.split('.')[0]


def plain_calls(name):
    """The names a file calls as plain functions: `eval(...)`, `open(...)` — not `re.compile(...)`."""
    return {node.func.id for node in ast.walk(tree(name)) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}


def method_calls(name):
    """The names of the methods a file calls on something: `x.system(...)`, `(...).write_text(...)`."""
    return {node.func.attr for node in ast.walk(tree(name)) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}


class Untouched(unittest.TestCase):
    def test_every_file_is_what_the_site_shipped(self):
        for name, entry in FILES.items():
            data = (VENDOR / name).read_bytes()
            self.assertEqual((hashlib.sha256(data).hexdigest(), len(data)), (entry['sha256'], entry['bytes']), name)

    def test_the_engine_is_27_files_and_the_code_was_not_touched(self):
        self.assertEqual(len(CODE), 27)
        self.assertEqual(len(FILES), 38)
        self.assertEqual(FILES['app/data/meta_targets.json']['kind'], 'data-slimmed')
        self.assertEqual([name for name, entry in FILES.items() if entry['kind'] == 'data-slimmed'], ['app/data/meta_targets.json'])

    def test_nothing_else_is_in_the_folder(self):
        present = sorted(str(path.relative_to(VENDOR)) for path in VENDOR.rglob('*') if path.is_file() and '__pycache__' not in path.parts)
        self.assertEqual(present, sorted(list(FILES) + ['NOTICE.md', 'provenance.json']))

    def test_the_source_is_named(self):
        source = PROVENANCE['source']
        self.assertEqual((source['repository'], source['commit'], source['bundle_bytes']), ('E7gear/e7gear.github.io', 'fcbf1da25972b9a5f0dae94ee863834c51fdb17a', 67725016))
        self.assertEqual(source['bundle_sha256'], '1f98a0208ec8bd8fd2013d5f33f8f4451f19c9c0758b0a9db6baf3ae12985074')
        self.assertEqual(PROVENANCE['catalog']['original_bytes'], 59937217)
        self.assertLess(PROVENANCE['catalog']['slim_bytes'], PROVENANCE['catalog']['original_bytes'] * 0.34)
        self.assertIn('LICENSE', PROVENANCE['permission'])
        self.assertIn('만든이', PROVENANCE['permission'])


class Harmless(unittest.TestCase):
    def test_it_imports_only_the_standard_library_and_itself(self):
        for name in CODE:
            self.assertFalse(set(imported(name)) - STDLIB - {'app'}, name)

    def test_it_evaluates_nothing_and_opens_no_file(self):
        for name in CODE:
            made = plain_calls(name)
            self.assertFalse(made & {'eval', 'exec', 'compile', '__import__', 'open', 'input', 'breakpoint'}, name)

    def test_it_starts_nothing_and_reaches_nowhere(self):
        outward = {'system', 'popen', 'fork', 'spawn', 'socket', 'connect', 'urlopen', 'request', 'run', 'Popen', 'load', 'loads_env'}
        for name in CODE:
            self.assertFalse(method_calls(name) & outward, name)
            self.assertFalse(plain_calls(name) & outward, name)

    def test_what_writes_is_three_functions_of_one_file_and_no_judgment_reaches_them(self):
        writes = {'write_text', 'write_bytes', 'unlink', 'mkdir', 'rename', 'rmdir', 'touch'}
        for name in CODE:
            made = method_calls(name) | plain_calls(name)
            if name == 'app/user_specs.py':
                self.assertTrue(made & writes)
                continue
            self.assertFalse(made & writes, name)
            text = (VENDOR / name).read_text(encoding='utf-8')
            self.assertEqual([word for word in WRITERS if re.search(r'\b%s\b' % word, text)], [], name)
        defined = {node.name for node in ast.walk(tree('app/user_specs.py')) if isinstance(node, ast.FunctionDef)}
        self.assertTrue(set(WRITERS) <= defined)


class SameAnswers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = json.loads((FIXTURES / 'e7gear-corpus.json').read_text(encoding='utf-8'))
        cls.golden = json.loads((FIXTURES / 'e7gear-golden.json').read_text(encoding='utf-8'))

    def test_the_gear_the_answers_were_taken_for_is_kept(self):
        self.assertEqual(len(self.corpus), 40)
        self.assertEqual(sorted(self.golden), sorted(list(GRADES) + ['hero_specs']))

    def test_it_answers_what_the_site_shipped_engine_answered(self):
        got = answers(Engine().dispatch_json, self.corpus)
        for label in ('hero_specs',) + GRADES:
            self.assertEqual(json.dumps(got[label], ensure_ascii=False, sort_keys=True),
                             json.dumps(self.golden[label], ensure_ascii=False, sort_keys=True), label)

    def test_the_gear_and_the_grades_between_them_meet_all_five_kinds(self):
        """So that the golden answers are a real check: an answer for all but the gears with no level or an unknown
        stat (they get None — the site leaves them out of every tab), and each of the engine's five kinds in them."""
        got = answers(Engine().dispatch_json, self.corpus)
        for grade in GRADES:
            self.assertGreaterEqual(sum(r is not None for r in got[grade]), 35, grade)
        kinds = {r['category'] for grade in GRADES for r in got[grade] if r}
        self.assertEqual(kinds, {'keep', 'conditional', 'review', 'below_score', 'dispose'})


if __name__ == '__main__':
    unittest.main()
