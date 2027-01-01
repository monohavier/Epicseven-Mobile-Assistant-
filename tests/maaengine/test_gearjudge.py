"""End to end on the real engine: the shipped GearJudge task — the pipeline node that loops into itself, GearJudgeSlice
with the vendored e7gear engine — the request the gear tab writes and the files the tab reads back. Nothing is pressed:
the judgment of the gear box does not touch the game."""
import json, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests' / 'maaengine')); sys.path.insert(0, str(ROOT / 'resource-project' / 'agent'))
try:
    import numpy as np
    from harness import DATA, Engine, background
    from eabmobile.e7gear import runner as judge
    from eabmobile.e7gear.runner import settle, to_engine_item
    from eabmobile.maa.action import GearJudgeSlice
    WHY = None if DATA.exists() else 'run tools/convert_templates.py first'
except ImportError as exc:
    np = None; WHY = str(exc)

SLOTS = [('Weapon', 'Attack', 500), ('Helmet', 'Health', 2970), ('Armor', 'Defense', 602),
         ('Necklace', 'AttackPercent', 60), ('Ring', 'EffectivenessPercent', 60), ('Boots', 'Speed', 45)]
SETS = ['SpeedSet', 'AttackSet', 'CriticalSet', 'HitSet', 'ResistSet', 'DestructionSet', 'HealthSet', 'PenetrationSet']


def gear(n, **fields):
    """A legendary (every fifth a heroic) gear of the box as this app writes it; +15 unless told otherwise."""
    slot, main, value = SLOTS[n % 6]
    subs = [{'type': 'CriticalHitChancePercent', 'value': 3 + n % 20}, {'type': 'AttackPercent', 'value': 4 + n % 5},
            {'type': 'HealthPercent', 'value': 4 + (n + 1) % 5}]
    if slot != 'Boots':   # speed is a boot's main option only
        subs.insert(0, {'type': 'Speed', 'value': 2 + n % 23})
    item = {'gear': slot, 'rank': 'Heroic' if n % 5 == 0 else 'Epic', 'set': SETS[n % len(SETS)], 'level': 85, 'enhance': 15,
            'id': n + 1, 'main': {'type': main, 'value': value}, 'substats': subs[:3 + n % 2]}
    item.update(fields)
    return item


@unittest.skipUnless(np is not None and WHY is None, WHY or '.venv with maafw and numpy required')
class GearJudgeEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.engine = Engine(background())
        self.engine.resource.register_custom_action('GearJudgeSlice', GearJudgeSlice(data_dir=self.root, log_path=self.root / 'eabmobile.log'))
        self.folder = self.root / 'e7gear'
        self.log = self.root / 'eabmobile.log'

    def ask(self, items, grade='warlord', fresh=False):
        """What the gear tab writes before it starts the task."""
        self.folder.mkdir(exist_ok=True)
        asked = {'version': 1, 'grade': grade, 'fingerprint': 'f' * 64, 'items': items}
        if fresh:
            asked['fresh'] = True
        (self.folder / 'request.json').write_text(json.dumps(asked, ensure_ascii=False), encoding='utf-8')

    def progress(self):
        path = self.folder / 'progress.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None

    def lines(self):
        path = self.folder / 'results.jsonl'
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []

    def run_by_itself(self):
        """The task ends without anybody's help. A watchdog stops it after a minute and the test fails if it had to:
        a task that loops into itself must never be one that only a stop can end."""
        fired = []
        watchdog = threading.Timer(60, lambda: (fired.append(True), self.engine.tasker.post_stop()))
        watchdog.daemon = True
        watchdog.start()
        try:
            detail = self.engine.run('GearJudgeSlice')
        finally:
            watchdog.cancel()
        self.assertEqual(fired, [], '과업이 저절로 끝나지 않아 감시 개가 멈췄다')
        return detail

    def what_the_site_would_say(self, items, grade='warlord'):
        """The same gears asked of the engine the way the site does and sorted by its script: an oracle of its own."""
        engine = judge.Engine()
        answers = []
        for at in range(0, len(items), 4):
            answers += engine.judge([to_engine_item(item) for item in items[at:at + 4]], {'rta_target_grade': grade, 'hero_specs': engine.profiles()})
        return [dict(settle(item, answer), id=str(item['id'])) for item, answer in zip(items, answers)]

    def test_the_task_judges_the_box_and_ends_by_itself_without_a_tap(self):
        items = [gear(n) for n in range(8)] + [gear(100, level=44), gear(101, level=0)]
        self.ask(items)
        detail = self.run_by_itself()
        self.assertTrue(detail.status.succeeded, detail.status)
        self.assertEqual(self.engine.device.inputs, [])
        self.assertEqual((self.progress()['status'], self.progress()['total'], self.progress()['done']), ('done', 8, 8))
        self.assertEqual(self.lines(), self.what_the_site_would_say(items[:8]))
        self.assertIn('[EAB] COMPLETED TARGET_REACHED · 판별 8/8', self.log.read_text(encoding='utf-8'))

    def test_the_grade_of_the_request_is_judged(self):
        items = [gear(n) for n in range(6)]
        self.ask(items, grade='legend')
        self.assertTrue(self.run_by_itself().status.succeeded)
        self.assertEqual(self.lines(), self.what_the_site_would_say(items, 'legend'))

    def test_a_stop_ends_the_judgment_and_keeps_what_was_done(self):
        self.ask([gear(n) for n in range(400)])
        job = self.engine.tasker.post_task('GearJudgeSlice', [])
        until = time.monotonic() + 30
        while time.monotonic() < until and not (self.progress() and self.progress()['done'] >= 8):
            time.sleep(0.005)
        self.assertTrue(self.engine.tasker.post_stop().wait().succeeded)
        job.wait()
        progress = self.progress()
        self.assertEqual(progress['status'], 'cancelled')
        self.assertGreaterEqual(progress['done'], 8); self.assertLess(progress['done'], 400)
        lines = self.lines()
        self.assertEqual(len(lines), progress['done'])
        time.sleep(0.3)
        self.assertEqual(len(self.lines()), len(lines))   # nothing is judged after the stop
        self.assertFalse(self.engine.tasker.running)
        self.assertIn('[EAB] CANCELLED USER_STOP · 판별', self.log.read_text(encoding='utf-8'))

    def test_slice_boundaries_re_enter_through_the_pipeline(self):
        """Every slice hands control back to the host, which calls again through `next`: a slice per chunk still judges all."""
        self.ask([gear(n) for n in range(24)])
        with patch.object(judge, 'SLICE_SECONDS', 0.0):
            detail = self.run_by_itself()
        self.assertTrue(detail.status.succeeded)
        self.assertEqual((self.progress()['done'], len(self.lines())), (24, 24))

    def test_a_box_judged_today_is_given_back_without_asking_the_engine(self):
        self.ask([gear(n) for n in range(8)])
        self.assertTrue(self.run_by_itself().status.succeeded)
        before = self.lines()
        with patch.object(judge.default_engine(), 'judge', side_effect=AssertionError('the engine was asked again')):
            self.assertTrue(self.run_by_itself().status.succeeded)
        self.assertEqual(self.lines(), before)

    def test_asking_to_judge_again_judges_again_today(self):
        items = [gear(n) for n in range(8)]
        self.ask(items)
        self.assertTrue(self.run_by_itself().status.succeeded)
        before = self.lines()
        self.ask(items, fresh=True)   # the day's answer is still on disk, and it is not to be given back
        real, asked = judge.default_engine().judge, []
        with patch.object(judge.default_engine(), 'judge', side_effect=lambda chunk, settings: asked.append(len(chunk)) or real(chunk, settings)):
            self.assertTrue(self.run_by_itself().status.succeeded)
        self.assertEqual(asked, [4, 4])
        self.assertEqual(self.lines(), before)

    def test_a_judgment_cut_off_goes_on_from_where_it_stopped(self):
        """The agent died after four gears (its progress still says running): the next run judges the other twelve only."""
        items = [gear(n) for n in range(16)]
        self.ask(items)
        self.folder.mkdir(exist_ok=True)
        (self.folder / 'progress.json').write_text(json.dumps({'version': 1, 'fingerprint': 'f' * 64, 'grade': 'warlord', 'judged_on': judge.today(),
                                                               'total': 16, 'done': 4, 'status': 'running'}), encoding='utf-8')
        (self.folder / 'results.jsonl').write_text(''.join(json.dumps(line) + '\n' for line in self.what_the_site_would_say(items[:4])), encoding='utf-8')
        real, asked = judge.default_engine().judge, []
        with patch.object(judge.default_engine(), 'judge', side_effect=lambda chunk, settings: asked.append(len(chunk)) or real(chunk, settings)):
            self.assertTrue(self.run_by_itself().status.succeeded)
        self.assertEqual(asked, [4, 4, 4])
        self.assertEqual(self.lines(), self.what_the_site_would_say(items))

    def test_a_request_that_is_not_what_the_tab_writes_fails_the_task(self):
        self.ask([gear(0)])
        (self.folder / 'request.json').write_text('{"version": 1, "grade": "champion", "items": [1]}', encoding='utf-8')
        detail = self.run_by_itself()   # a task that fails ends too: it is not left looping into itself
        self.assertTrue(detail.status.failed)
        self.assertEqual(self.engine.device.inputs, [])


if __name__ == '__main__':
    unittest.main()
