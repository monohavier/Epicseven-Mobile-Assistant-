"""e7gear's batch judgment as the app runs it (agent/eabmobile/e7gear/runner.py): what the site's script does to an
item before and after the engine answers (`ri`, `Pr`, `$r`, `Qr`, `gi`, read from index-DUg1bVa-.js of the
2026-12-13 deploy and written again here), the request the app sends, and the slices that judge it. The engine is
answered from a table here; the vendored engine itself is in tests/test_e7gear_engine.py."""
import json, sys, tempfile, unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'resource-project' / 'agent'))
from eabmobile.e7gear import runner as judge
from eabmobile.e7gear.runner import JudgeRunner, RequestError, read_request, settle, to_engine_item
from eabmobile.machine import GearJudgeStats, RunState
from eabmobile.errors import Reason
try:
    from eabmobile.maa.action import GearJudgeSlice, IDLE_SECONDS
    WHY = None
except ImportError as exc:   # the engine's Python package is not here: the tests of the action wait for it
    GearJudgeSlice, IDLE_SECONDS, WHY = None, 0.0, str(exc)


def item(**fields):
    """An item as this app writes it (Fribbels' shape): a legendary speed set ring at +15."""
    gear = {'gear': 'Ring', 'rank': 'Epic', 'set': 'SpeedSet', 'level': 85, 'enhance': 15, 'id': 7,
            'main': {'type': 'AttackPercent', 'value': 50}, 'substats': [{'type': 'CriticalHitChancePercent', 'value': 20}]}
    gear.update(fields)
    return gear


def answer(category='review', action='확인 필요', tone='hold', **more):
    """What the engine answers for one item in the batch; `classification` is there unless the engine had none."""
    result = {'category': category, 'action': action, 'tone': tone, 'reason': '근거', 'heroes': []}
    result.update(more)
    return result


KEEP = answer('keep', '보관 추천', 'keep', classification='recommend')


def useful(*subs, **fields):
    """A legendary item at +0 (the only stage the site's common floor looks at) with the given substats."""
    gear = dict(item(rank='Epic', enhance=0, set='AttackSet', gear='Weapon', main={'type': 'Attack', 'value': 100}),
                substats=[{'type': name, 'value': value} for name, value in subs])
    gear.update(fields)
    return gear


class FakeEngine:
    """Answers like the engine does, from a table by a gear's place in the box (1, 2, …: the engine is not told ids);
    a place that is not in the table gets `default`. `ranges()` says which places each call was asked about."""

    def __init__(self, answers=None, default=KEEP, error=None):
        self.answers, self.default, self.error = {str(key): value for key, value in (answers or {}).items()}, default, error
        self.calls, self.sent, self.ranges_, self.place = [], [], [], 0

    def profiles(self):
        return [{'hero': '영웅 1', 'set_combination': '속도+속도', 'stats': {}}]

    def today(self):
        return '2026-12-13'

    def judge(self, items, settings):
        first = self.place + 1
        self.calls.append(settings)
        self.sent.append(items)
        if self.error:
            raise self.error
        answers = []
        for _ in items:
            self.place += 1
            answers.append(self.answers.get(str(self.place), self.default))
        self.ranges_.append([first, self.place])
        return answers

    def ranges(self):
        return [list(pair) for pair in self.ranges_]


class Clock:
    """A clock the test moves: every reading is `step` seconds later than the one before."""

    def __init__(self, step=1.0):
        self.now, self.step = 0.0, step

    def __call__(self):
        self.now += self.step
        return self.now


def request(count, grade='warlord', fingerprint='abc', level=85, fresh=None):
    items = [dict(item(id=n + 1), level=level) for n in range(count)]
    asked = {'version': 1, 'grade': grade, 'fingerprint': fingerprint, 'items': items}
    if fresh is not None:
        asked['fresh'] = fresh
    return json.dumps(asked, ensure_ascii=False)


class Folder:
    """A request on disk and the runner over it."""

    def __init__(self, test, text, engine=None, step=1.0, run='run-1'):
        self.root = Path(tempfile.mkdtemp())
        test.addCleanup(lambda: [p.unlink() for p in self.root.iterdir()] and self.root.rmdir())
        (self.root / 'request.json').write_text(text, encoding='utf-8')
        self.engine = engine or FakeEngine()
        self.clock = Clock(step)
        self.run = run
        day = patch.object(judge, 'today', lambda: '2026-12-13'); day.start(); test.addCleanup(day.stop)
        self.runner = JudgeRunner(read_request(text), self.root, engine=self.engine, clock=self.clock, run=run)
        self.folder = self.root

    def progress(self):
        path = self.root / 'progress.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None

    def lines(self):
        # split on the newline alone, as the runner does: a U+2028 in a reason is a character of its line
        path = self.root / 'results.jsonl'
        return [json.loads(line) for line in path.read_text(encoding='utf-8').split('\n') if line.strip()] if path.exists() else []


class WhatTheSiteSends(unittest.TestCase):
    def test_an_item_becomes_what_the_site_sends(self):
        """`ri(e, false)`: the site's names, the level as the growth level, no gear score when the file has none, and
        no `modification_state` key at all — the engine reads a missing key and a null differently (11 of the 600
        gears of the reference box changed sides when a null was sent)."""
        self.assertEqual(to_engine_item(item()), {
            'slot': '반지', 'set': '속도', 'grade': '전설', 'growth_level': 85, 'enhancement': 15,
            'mainstat': '공격력%', 'mainstat_value': 50, 'gear_score': None,
            'substats': [{'stat': '치명확률%', 'value': 20}]})

    def test_only_what_the_file_says_goes_with_it(self):
        gear = item(gear_score=71.4, modification_state='unmodified', level=90, enhance=9,
                    substats=[{'type': 'Speed', 'value': 4, 'modified': True}, {'type': 'Health', 'value': 120, 'modified': False},
                              {'type': 'Attack', 'value': 9}, {'type': 'HealthPercent', 'value': 5}])
        self.assertEqual(to_engine_item(gear), {
            'slot': '반지', 'set': '속도', 'grade': '전설', 'growth_level': 90, 'enhancement': 9,
            'mainstat': '공격력%', 'mainstat_value': 50, 'gear_score': 71.4,
            'substats': [{'stat': '속도', 'value': 4, 'modified': True}, {'stat': '생명력', 'value': 120, 'modified': False},
                         {'stat': '공격력', 'value': 9}, {'stat': '생명력%', 'value': 5}],
            'modification_state': 'unmodified'})

    def test_a_gear_score_that_is_not_a_positive_number_is_sent_as_none(self):
        """`ti(e)`: a finite number above zero, or null."""
        for score in (None, 0, -5, 'abc', float('nan'), float('inf')):
            self.assertIs(to_engine_item(item(gear_score=score))['gear_score'], None, score)
        self.assertEqual(to_engine_item(item(gear_score=88))['gear_score'], 88)

    def test_a_gear_that_is_not_at_a_max_level_has_no_growth_level(self):
        self.assertIsNone(to_engine_item(item(level=0))['growth_level'])
        self.assertIsNone(to_engine_item(item(level=None))['growth_level'])

    def test_a_modified_flag_goes_only_when_the_file_says_yes_or_no(self):
        subs = to_engine_item(item(substats=[{'type': 'Speed', 'value': 4, 'modified': 1}, {'type': 'Speed', 'value': 4, 'modified': 'no'}]))['substats']
        self.assertEqual(subs, [{'stat': '속도', 'value': 4}, {'stat': '속도', 'value': 4}])

    def test_only_gear_of_level_85_or_more_is_judged(self):
        chosen = judge.select([item(id=1, level=85), item(id=2, level=0), item(id=3, level=44), item(id=4, level=90)])
        self.assertEqual([gear['id'] for gear in chosen], [1, 4])


class WhoWearsItAndWhoLockedIt(unittest.TestCase):
    def test_lock_is_what_the_site_counts_as_true(self):
        """`!!(e.locked || e.lock)`: JavaScript's truth — a word is true, a zero is not."""
        for locked, lock, expected in ((True, None, True), (None, True, True), ('false', None, True), (1, None, True), ([], None, True),
                                       (False, None, False), (0, None, False), ('', None, False), (None, None, False), (False, False, False)):
            self.assertIs(judge.is_locked(item(locked=locked, lock=lock)), expected, (locked, lock))

    def test_equipped_is_an_owner_the_file_names(self):
        """`Pr(e).equipped`: an owner id or a name with a letter in it — the site counts a gear as worn on any of them, a
        word that only says the owner is unknown included. A blank is no owner; of an in-game id, 0 is none too."""
        for fields, expected in (({'equippedById': 'h1'}, True), ({'ownerId': 'h1'}, True), ({'equippedBy': 'h1'}, True),
                                 ({'equippedByName': '고독한 늑대 페이라'}, True), ({'equippedById': ' ', 'ingameEquippedId': 'x9'}, True),
                                 ({'equippedByName': '미확인'}, True), ({'equippedByName': '12345'}, True), ({'ownerUnresolved': True}, True),
                                 ({'equippedById': '', 'ingameEquippedId': '0'}, False), ({'equippedByName': '  '}, False),
                                 ({'equippedById': 'undefined'}, True), ({'equippedById': None}, False), ({}, False)):
            self.assertIs(judge.is_equipped(item(**fields)), expected, fields)


class TheCommonFloor(unittest.TestCase):
    def test_three_useful_substats_are_needed_of_a_plus_zero_legendary(self):
        reason = judge.common_floor(to_engine_item(useful(('AttackPercent', 8), ('CriticalHitChancePercent', 5), ('Health', 100))), answer())
        self.assertEqual(reason, '공통 유효옵 기준 미달: 딜러 기준 유효 부옵 2개 (필요 3개)')

    def test_or_a_roll_sum_of_two_and_a_half(self):
        gear = useful(('AttackPercent', 5), ('CriticalHitChancePercent', 3), ('CriticalHitDamagePercent', 3))   # 0.83 + 0.75 + 0.55
        self.assertEqual(judge.common_floor(to_engine_item(gear), answer()), '공통 유효옵 기준 미달: 딜러 기준 유효 부옵 롤 합 2.13 (필요 2.5)')
        gear = useful(('AttackPercent', 6), ('CriticalHitChancePercent', 4), ('CriticalHitDamagePercent', 6))    # 1 + 1 + 1.09
        self.assertIsNone(judge.common_floor(to_engine_item(gear), answer()))

    def test_the_roll_sum_is_shown_with_two_decimals(self):
        gear = useful(('AttackPercent', 5), ('CriticalHitDamagePercent', 4), ('CriticalHitChancePercent', 3))   # 0.83 + 0.73 + 0.75
        self.assertEqual(judge.common_floor(to_engine_item(gear), answer()), '공통 유효옵 기준 미달: 딜러 기준 유효 부옵 롤 합 2.31 (필요 2.5)')

    def test_the_basis_with_more_useful_substats_wins_and_a_tie_goes_to_the_supporter(self):
        """`Qr`: the dealer's list and the supporter's; more substats, then the greater roll sum, then the greater name."""
        gear = useful(('HealthPercent', 6), ('EffectivenessPercent', 6), ('EffectResistancePercent', 6))
        self.assertIsNone(judge.common_floor(to_engine_item(gear), answer()))
        gear = useful(('HealthPercent', 6), ('HealthPercent', 3))                               # in both lists, and in neither again: a tie
        self.assertEqual(judge.common_floor(to_engine_item(gear), answer()), '공통 유효옵 기준 미달: 서포터·탱커 기준 유효 부옵 2개 (필요 3개)')
        gear = useful(('HealthPercent', 5), ('EffectivenessPercent', 6), ('EffectResistancePercent', 5))
        self.assertIsNone(judge.common_floor(to_engine_item(gear), answer()))

    def test_the_stat_a_set_gives_does_not_count(self):
        """`Jr`: on a critical set effectiveness is left out, on a hit set critical chance and damage are."""
        gear = useful(('CriticalHitDamagePercent', 5), ('CriticalHitDamagePercent', 5), ('EffectivenessPercent', 6), set='CriticalSet')
        self.assertEqual(judge.common_floor(to_engine_item(gear), answer()), '공통 유효옵 기준 미달: 딜러 기준 유효 부옵 2개 (필요 3개)')
        gear = useful(('CriticalHitChancePercent', 4), ('CriticalHitDamagePercent', 5), ('EffectivenessPercent', 6), set='HitSet')
        self.assertEqual(judge.common_floor(to_engine_item(gear), answer()), '공통 유효옵 기준 미달: 서포터·탱커 기준 유효 부옵 1개 (필요 3개)')

    def test_a_substat_counts_only_with_a_positive_number(self):
        gear = useful(('AttackPercent', 0), ('CriticalHitDamagePercent', -5), ('CriticalHitChancePercent', '6'), ('CriticalHitChancePercent', 6), ('AttackPercent', 8))
        self.assertEqual(judge.common_floor(to_engine_item(gear), answer()), '공통 유효옵 기준 미달: 딜러 기준 유효 부옵 2개 (필요 3개)')

    def test_the_floor_looks_at_plus_zero_legendary_and_heroic_gear_only(self):
        """Not a speed boot, not a gear with a speed substat, not one the engine recommended outright."""
        for gear in (useful(enhance=3), useful(rank='Heroic', enhance=12), useful(rank='Rare'),
                     item(enhance=0, set='AttackSet', substats=[{'type': 'Speed', 'value': 2}]),
                     item(enhance=0, gear='Boots', main={'type': 'Speed', 'value': 40}, set='AttackSet')):
            self.assertIsNone(judge.common_floor(to_engine_item(gear), answer()), gear['substats'])
        self.assertIsNone(judge.common_floor(to_engine_item(useful()), KEEP))   # what the engine recommended outright stands
        self.assertEqual(judge.common_floor(to_engine_item(useful(('CriticalHitChancePercent', 4), rank='Heroic')), answer()),
                         '공통 유효옵 기준 미달: 딜러 기준 유효 부옵 1개 (필요 3개)')
        speed = to_engine_item(useful(('CriticalHitChancePercent', 4), ('Speed', 0)))
        self.assertIsNone(judge.common_floor(speed, answer()))   # a speed substat at all, at 0 too, is a use of its own


class WhatTheThreeTabsSay(unittest.TestCase):
    def test_below_score_is_left_as_it_is(self):
        below = answer('below_score', '보관 보류', 'hold', classification='conditional')
        self.assertEqual(settle(item(), below), below)

    def test_everything_else_the_engine_did_not_put_up_for_disposal_is_kept(self):
        for result in (KEEP, answer('conditional', '보관 보류'), answer('review', '확인 필요'), answer('review', '보류')):
            self.assertEqual(settle(item(enhance=15), result), dict(result, category='keep'))

    def test_a_plus_zero_gear_under_the_floor_is_put_up_for_disposal_with_its_reason(self):
        settled = settle(useful(('CriticalHitChancePercent', 4)), answer('keep', '보관 추천', 'keep', classification='conditional'))
        self.assertEqual((settled['category'], settled['action'], settled['tone'], settled['classification']), ('dispose', '처분 후보', 'stop', 'conditional'))
        self.assertEqual(settled['reason'], '공통 유효옵 기준 미달: 딜러 기준 유효 부옵 1개 (필요 3개). 영웅별 판정: 보관 추천')

    def test_a_disposal_that_has_no_action_named_says_kept(self):
        settled = settle(useful(substats=[]), {'category': 'keep', 'reason': 'r'})
        self.assertTrue(settled['reason'].endswith('영웅별 판정: 보관'))

    def test_a_locked_or_worn_gear_is_never_put_up_for_disposal(self):
        for fields, said in (({'locked': True}, '잠금'), ({'equippedById': 'h1'}, '착용 중'), ({'lock': True, 'equippedById': 'h1'}, '잠금 · 착용 중')):
            dispose = answer('dispose', '처분 후보', 'stop', classification='stop')
            settled = settle(useful(substats=[{'type': 'AttackPercent', 'value': 5}], **fields), dispose)
            self.assertEqual(settled, dict(dispose, category='keep', action='보관', tone='keep', reason=f'파일에 {said} 상태가 기록되어 있습니다.'))

    def test_the_floor_is_not_even_looked_at_for_a_locked_or_worn_gear(self):
        held = answer('keep', '보관 보류', 'hold')   # not recommended outright: this small a gear would go under the floor
        self.assertEqual(settle(useful(), held)['category'], 'dispose')
        for fields in ({'locked': True}, {'lock': 1}, {'equippedByName': '영웅'}, {'equippedById': 'h1'}, {'ownerUnresolved': True}):
            self.assertEqual(settle(useful(**fields), held), dict(held, category='keep'), fields)

    def test_an_item_the_engine_did_not_answer_comes_back_as_it_went(self):
        self.assertIsNone(settle(item(), None))


class TheRequest(unittest.TestCase):
    def test_a_request_names_its_version_grade_fingerprint_and_items(self):
        read = read_request(request(3, grade='legend', fingerprint='f' * 64))
        self.assertEqual((read['version'], read['grade'], read['fingerprint'], [gear['id'] for gear in read['items']]), (1, 'legend', 'f' * 64, [1, 2, 3]))

    def test_anything_else_is_refused(self):
        base = json.loads(request(2))
        cases = {'another version': dict(base, version=2), 'no version': {k: v for k, v in base.items() if k != 'version'},
                 'a grade that is not one of the three': dict(base, grade='champion'), 'no grade': dict(base, grade=None),
                 'no fingerprint': dict(base, fingerprint=''), 'a fingerprint that is not a word': dict(base, fingerprint=7),
                 'no items': dict(base, items=[]), 'items that are not a list': dict(base, items={}),
                 'an item that is not an object': dict(base, items=[base['items'][0], 5]),
                 'more items than one judgment takes': dict(base, items=[base['items'][0]] * (judge.MOST_ITEMS + 1)),
                 'not an object': [1, 2]}
        for name, document in cases.items():
            with self.subTest(name), self.assertRaises(RequestError):
                read_request(json.dumps(document))
        with self.assertRaises(RequestError):
            read_request('{not json')
        for fresh in ('yes', 1):
            with self.subTest(fresh=fresh), self.assertRaises(RequestError):
                read_request(request(2, fresh=fresh))

    def test_a_request_may_ask_to_judge_again_rather_than_take_todays_answer(self):
        self.assertIs(read_request(request(2))['fresh'], False)
        self.assertIs(read_request(request(2, fresh=True))['fresh'], True)


class OneJudgement(unittest.TestCase):
    def test_the_engine_is_asked_in_the_sites_chunks_with_the_sites_settings(self):
        folder = Folder(self, request(9))
        folder.runner.advance()
        self.assertEqual(folder.engine.ranges(), [[1, 4], [5, 8], [9, 9]])
        settings = folder.engine.calls[0]
        # what goes to the engine is the site's form of a gear, never the file's
        document = json.loads(request(9))
        for sent, at in zip(folder.engine.sent, range(0, 9, 4)):
            self.assertEqual(sent, [to_engine_item(item) for item in document['items'][at:at + 4]])
        self.assertEqual(sorted(settings), ['hero_specs', 'rta_target_grade'])
        self.assertEqual(settings['rta_target_grade'], 'warlord')
        self.assertEqual(settings['hero_specs'], folder.engine.profiles())

    def test_the_grade_of_the_request_is_the_grade_judged(self):
        folder = Folder(self, request(2, grade='emperor'))
        folder.runner.advance()
        self.assertEqual(folder.engine.calls[0]['rta_target_grade'], 'emperor')

    def test_only_gear_of_level_85_or_more_is_sent_to_the_engine(self):
        text = request(4)
        document = json.loads(text)
        document['items'][1]['level'], document['items'][3]['level'] = 0, 70
        folder = Folder(self, json.dumps(document))
        folder.runner.advance()
        self.assertEqual(folder.engine.ranges(), [[1, 2]])   # the second and the fourth gear are under level 85

    def test_what_comes_back_is_what_the_app_shows_one_line_per_gear(self):
        hero = {'name': '혼돈의 로자리아', 'build': '반격 탱커', 'action': '보관 추천', 'sets': '반격+생명', 'reason': '이유', 'attainment': 71.5}
        folder = Folder(self, request(2), FakeEngine({1: answer(heroes=[hero]), 2: answer('dispose', '처분 후보', 'stop', classification='stop')}))
        folder.runner.advance()
        self.assertEqual(folder.lines(), [dict(answer(heroes=[hero]), category='keep', id='1'), dict(answer('dispose', '처분 후보', 'stop', classification='stop'), id='2')])

    def test_progress_is_written_as_it_goes(self):
        folder = Folder(self, request(5))
        folder.runner.advance()
        self.assertEqual(folder.progress(), {'version': 1, 'fingerprint': 'abc', 'grade': 'warlord', 'judged_on': '2026-12-13', 'total': 5, 'done': 5,
                                            'status': 'done', 'counts': {'keep': 5, 'below_score': 0, 'dispose': 0}, 'run': 'run-1'})

    def test_the_progress_is_there_before_the_engine_is_asked_for_anything(self):
        """The app shows what the agent wrote last. Until this judgment has written, what stands in the file is the last
        judgment's, and the app would show it as this one's for as long as the engine takes to load."""
        seen = []

        class Looking(FakeEngine):
            def profiles(inner):
                seen.append(('profiles', folder.progress(), len(folder.lines())))
                return super().profiles()

            def judge(inner, items, settings):
                seen.append(('judge', folder.progress(), len(folder.lines())))
                return super().judge(items, settings)
        folder = Folder(self, request(20), engine=Looking(), step=6.0)
        with patch.object(judge, 'SLICE_SECONDS', 13.0):
            for _ in range(20):
                if not folder.runner.advance():
                    break
        self.assertEqual([what for what, _, _ in seen][:2], ['profiles', 'judge'])
        self.assertEqual(seen[0][1:], ({'version': 1, 'fingerprint': 'abc', 'grade': 'warlord', 'judged_on': '2026-12-13', 'total': 20, 'done': 0,
                                        'status': 'running', 'counts': {'keep': 0, 'below_score': 0, 'dispose': 0}, 'run': 'run-1'}, 0))
        self.assertEqual(seen[1][1]['run'], 'run-1')
        self.assertEqual({progress['run'] for _, progress, _ in seen}, {'run-1'})

    def test_each_judgment_has_a_run_of_its_own(self):
        """A judgment gone on with, and a box judged today given back as it was, are judgments too: each writes the
        progress with a run of its own, so that the app can tell what was written before from what was written now."""
        folder = Folder(self, request(12))
        folder.runner.stopping = lambda: folder.runner._done >= 8   # (the stop is looked for between two chunks)
        folder.runner.advance()
        self.assertEqual((folder.progress()['status'], folder.progress()['done'], folder.progress()['run']), ('cancelled', 8, 'run-1'))
        gone = JudgeRunner(read_request(request(12)), folder.root, engine=folder.engine, clock=folder.clock, run='run-2')
        gone.advance()
        self.assertEqual((folder.progress()['status'], folder.progress()['done'], folder.progress()['run']), ('done', 12, 'run-2'))
        self.assertEqual(len(folder.engine.calls), 3)   # two chunks before the stop, the one that was left after
        calls = len(folder.engine.calls)
        again = JudgeRunner(read_request(request(12)), folder.root, engine=folder.engine, clock=folder.clock, run='run-3')
        again.advance()
        self.assertEqual((folder.progress()['status'], folder.progress()['done'], folder.progress()['run'], folder.progress()['counts']['keep']), ('done', 12, 'run-3', 12))
        self.assertEqual(len(folder.engine.calls), calls)   # the day's answer, not judged again

    def test_no_two_judgments_have_the_same_run(self):
        one, two, three = Folder(self, request(4), run=None), Folder(self, request(4), run=None), Folder(self, request(4), run='said')
        self.assertNotEqual(one.runner.run, two.runner.run)
        for folder in (one, two):
            self.assertRegex(folder.runner.run, r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z#\d+$')   # when it began, in UTC, and a number
        self.assertEqual(three.runner.run, 'said')

        class Frozen(datetime):
            """`datetime` as the runner sees it for a moment: every now() is one told moment."""
            @classmethod
            def now(cls, tz=None):
                moment = datetime(2026, 12, 13, 12, 0, 0, 123456, tzinfo=timezone.utc)
                return moment.astimezone(tz) if tz else moment.astimezone(ZoneInfo('Asia/Seoul'))   # asked of no zone: the clock's own
        with patch.object(judge, 'datetime', Frozen):
            self.assertEqual(JudgeRunner(read_request(request(1)), one.root, engine=FakeEngine()).run.split('#')[0], '2026-12-13T12:00:00.123456Z')

    def test_a_slice_stops_at_its_time_and_the_next_one_goes_on(self):
        folder = Folder(self, request(20), step=6.0)
        with patch.object(judge, 'SLICE_SECONDS', 13.0):
            self.assertTrue(folder.runner.advance())
            after_first = folder.progress()
            self.assertEqual((after_first['status'], after_first['done'] > 0, after_first['done'] < 20, folder.runner.status.state), ('running', True, True, RunState.RUNNING))
            for _ in range(20):
                if not folder.runner.advance():
                    break
        self.assertEqual((folder.progress()['done'], folder.progress()['status'], folder.runner.status.state), (20, 'done', RunState.COMPLETED))
        self.assertEqual(len(folder.lines()), 20)
        self.assertFalse(folder.runner.advance())   # nothing more to do

    def test_a_stop_ends_the_judgment_as_cancelled_and_keeps_what_was_done(self):
        folder = Folder(self, request(12))
        stop_at = {'at': 0}

        def stopping():
            stop_at['at'] += 1
            return stop_at['at'] > 2
        folder.runner.stopping = stopping
        folder.runner.advance()
        progress = folder.progress()
        self.assertEqual((progress['status'], progress['done'], len(folder.lines())), ('cancelled', 8, 8))
        self.assertEqual((folder.runner.status.state, folder.runner.status.reason), (RunState.CANCELLED, Reason.USER_STOP))
        self.assertEqual(folder.runner.status.summary(), 'CANCELLED USER_STOP · 판별 8/12 · 보관 8 · 점수 미달 0 · 처분 0')
        self.assertFalse(folder.runner.advance())

    def test_a_judgment_cut_off_in_the_middle_goes_on_from_where_it_stopped(self):
        folder = Folder(self, request(10))
        (folder.root / 'progress.json').write_text(json.dumps({'version': 1, 'fingerprint': 'abc', 'grade': 'warlord', 'judged_on': '2026-12-13',
                                                               'total': 10, 'done': 4, 'status': 'running'}), encoding='utf-8')
        (folder.root / 'results.jsonl').write_text('{"id": "1"}\n{"id": "2"}\n{"id": "3"}\n{"id": "4"}\n{"id": "5"}\n{"id"', encoding='utf-8')   # a line half written when it was cut off
        folder.engine.place = 4   # the run that was cut off had been answered for the first four gears
        folder.runner.advance()
        self.assertEqual(folder.engine.ranges(), [[5, 8], [9, 10]])
        self.assertEqual([line['id'] for line in folder.lines()], ['1', '2', '3', '4', '5', '6', '7', '8', '9', '10'])
        self.assertEqual(folder.progress()['status'], 'done')

    def test_a_line_cut_inside_a_letter_ends_the_results_and_no_judgment_is_lost_to_it(self):
        """A write torn inside a multibyte letter (the phone losing power as the agent wrote) leaves bytes that are not
        UTF-8 at the end of the file. They are the end of the results, as a line cut anywhere else is — not an
        unreadable file, which every later judgment, of this box or another, would fail on."""
        torn = ''.join('{"id": "%d", "reason": "근거"}\n' % n for n in range(1, 5)).encode('utf-8') + '{"id": "5", "reason": "'.encode('utf-8') + '근'.encode('utf-8')[:2]
        for fingerprint, done, asked in (('abc', 4, [[5, 8], [9, 10]]), ('abc', 0, [[1, 4], [5, 8], [9, 10]]), ('other', None, [[1, 4], [5, 6]])):
            with self.subTest(fingerprint=fingerprint, done=done):
                folder = Folder(self, request(10 if fingerprint == 'abc' else 6, fingerprint=fingerprint))
                (folder.root / 'progress.json').write_text(json.dumps({'version': 1, 'fingerprint': 'abc', 'grade': 'warlord', 'judged_on': '2026-12-13',
                                                                       'total': 10, 'done': done, 'status': 'running'}), encoding='utf-8')
                (folder.root / 'results.jsonl').write_bytes(torn)
                folder.engine.place = done or 0   # the run that was cut off had been answered for the gears before
                folder.runner.advance()
                self.assertEqual(folder.runner.status.state, RunState.COMPLETED, folder.runner.status.detail)
                self.assertEqual(folder.engine.ranges(), asked)
                self.assertEqual([line['id'] for line in folder.lines()], [str(n) for n in range(1, 11 if fingerprint == 'abc' else 7)])
                self.assertEqual(folder.progress()['status'], 'done')

    def test_a_line_cut_off_half_way_ends_the_results_even_when_whole_lines_follow_it(self):
        """What stands after a line that is not whole was written after a write was torn: which gear each was the
        answer of cannot be known (the progress says four were done, and four whole lines there are — two before the
        torn one and two after). The results end at the torn line, and the box is judged from the first gear: nothing
        is lined up with a gear by where it stands."""
        whole = [json.dumps({'id': str(n), 'category': 'keep', 'old': True}, ensure_ascii=False) for n in range(1, 6)]
        text = '\n'.join(whole[:2] + ['{"id": "3", "reason": "' + '\ud800'] + whole[2:]) + '\n'   # \ud800 alone: not UTF-8, whatever wrote it meant
        folder = Folder(self, request(10))
        (folder.root / 'progress.json').write_text(json.dumps({'version': 1, 'fingerprint': 'abc', 'grade': 'warlord', 'judged_on': '2026-12-13',
                                                               'total': 10, 'done': 4, 'status': 'running'}), encoding='utf-8')
        (folder.root / 'results.jsonl').write_bytes(text.encode('utf-8', errors='surrogatepass'))
        folder.runner.advance()
        self.assertEqual((folder.runner.status.state, folder.engine.ranges()), (RunState.COMPLETED, [[1, 4], [5, 8], [9, 10]]))
        self.assertEqual([line['id'] for line in folder.lines()], [str(n) for n in range(1, 11)])
        self.assertFalse(any(line.get('old') for line in folder.lines()), folder.lines())   # none of the file's own lines was kept

    def test_a_line_with_the_line_separator_in_it_is_one_line(self):
        """The engine's words are written as they are (`ensure_ascii=False`): a U+2028 in a reason is a character of its
        line, not the end of it, and a judgment gone on with keeps every line."""
        folder = Folder(self, request(8), FakeEngine({2: answer('keep', '보관 추천', 'keep', classification='recommend', reason='첫째\u2028둘째')}))
        folder.runner.stopping = iter([False, True]).__next__   # stopped after the first chunk of four
        folder.runner.advance()
        JudgeRunner(read_request(request(8)), folder.root, engine=folder.engine).advance()
        self.assertEqual(folder.engine.ranges(), [[1, 4], [5, 8]])
        self.assertEqual([line['id'] for line in folder.lines()], [str(n) for n in range(1, 9)])
        self.assertEqual(folder.lines()[1]['reason'], '첫째\u2028둘째')

    def test_a_changed_box_or_grade_starts_over(self):
        for change in ({'fingerprint': 'other'}, {'grade': 'emperor'}, {'judged_on': '2026-12-12'}):
            folder = Folder(self, request(6))
            old = dict({'version': 1, 'fingerprint': 'abc', 'grade': 'warlord', 'judged_on': '2026-12-13', 'total': 6, 'done': 4, 'status': 'running'}, **change)
            (folder.root / 'progress.json').write_text(json.dumps(old), encoding='utf-8')
            (folder.root / 'results.jsonl').write_text('{"id": "1"}\n' * 4, encoding='utf-8')
            folder.runner.advance()
            self.assertEqual(folder.engine.ranges(), [[1, 4], [5, 6]], change)
            self.assertEqual(len(folder.lines()), 6)

    def test_a_progress_that_promises_more_lines_than_there_are_starts_over(self):
        folder = Folder(self, request(6))
        (folder.root / 'progress.json').write_text(json.dumps({'version': 1, 'fingerprint': 'abc', 'grade': 'warlord', 'judged_on': '2026-12-13',
                                                               'total': 6, 'done': 4, 'status': 'running'}), encoding='utf-8')
        (folder.root / 'results.jsonl').write_text('{"id": "1"}\n{"id": "2"}\n', encoding='utf-8')
        folder.runner.advance()
        self.assertEqual(folder.engine.ranges(), [[1, 4], [5, 6]])

    def test_a_box_judged_today_is_not_judged_again(self):
        folder = Folder(self, request(4))
        folder.runner.advance()
        again = JudgeRunner(read_request(request(4)), folder.root, engine=folder.engine)
        again.advance()
        self.assertEqual(len(folder.engine.calls), 1)
        self.assertEqual((folder.progress()['status'], again.status.state, len(folder.lines())), ('done', RunState.COMPLETED, 4))

    def test_a_request_asked_to_judge_again_does_not_take_todays_answer(self):
        """The app asks so when its engine may have changed with an update: what was judged today is judged again."""
        folder = Folder(self, request(4))
        folder.runner.advance()
        self.assertEqual(len(folder.engine.calls), 1)
        JudgeRunner(read_request(request(4, fresh=True)), folder.root, engine=folder.engine).advance()
        self.assertEqual(len(folder.engine.calls), 2)
        self.assertEqual([line['id'] for line in folder.lines()], ['1', '2', '3', '4'])
        self.assertEqual(folder.progress()['status'], 'done')

    def test_asking_to_judge_again_still_goes_on_from_where_a_stop_left_it(self):
        folder = Folder(self, request(8))
        first = JudgeRunner(read_request(request(8, fresh=True)), folder.root, engine=folder.engine, clock=folder.clock)
        first.stopping = iter([False, True]).__next__
        first.advance()
        self.assertEqual((first.status.state, folder.progress()['done']), (RunState.CANCELLED, 4))
        JudgeRunner(read_request(request(8, fresh=True)), folder.root, engine=folder.engine).advance()
        self.assertEqual(folder.engine.ranges(), [[1, 4], [5, 8]])
        self.assertEqual(folder.progress()['status'], 'done')

    def test_a_box_judged_today_is_given_back_with_its_counts_reckoned_from_its_lines(self):
        folder = Folder(self, request(4), FakeEngine({1: answer('below_score', '보관 보류', 'hold', classification='conditional'),
                                                      2: answer('dispose', '처분 후보', 'stop', classification='stop'), 3: None}))
        folder.runner.advance()
        again = JudgeRunner(read_request(request(4)), folder.root, engine=folder.engine)
        again.advance()
        self.assertEqual((again.status.stats.keep, again.status.stats.below_score, again.status.stats.dispose), (1, 1, 1))
        self.assertEqual(folder.progress()['counts'], {'keep': 1, 'below_score': 1, 'dispose': 1})

    def test_a_judgment_gone_on_with_reckons_its_counts_from_its_lines(self):
        folder = Folder(self, request(6), FakeEngine({1: answer('below_score', '보관 보류', 'hold', classification='conditional'),
                                                      2: answer('dispose', '처분 후보', 'stop', classification='stop'), 3: None}))
        first = JudgeRunner(read_request(request(6)), folder.root, engine=folder.engine)
        first.stopping = iter([False, True]).__next__   # stopped after one chunk
        first.advance()
        self.assertEqual((first.status.state, first.status.stats.keep, first.status.stats.below_score, first.status.stats.dispose), (RunState.CANCELLED, 1, 1, 1))
        folder.engine.place = 4   # the fake counts places from the first gear of a box: the first four were asked
        again = JudgeRunner(read_request(request(6)), folder.root, engine=folder.engine)
        again.advance()
        self.assertEqual((again.status.stats.keep, again.status.stats.below_score, again.status.stats.dispose), (3, 1, 1))
        self.assertEqual(folder.progress()['counts'], {'keep': 3, 'below_score': 1, 'dispose': 1})

    def test_a_box_judged_yesterday_is_judged_again(self):
        folder = Folder(self, request(4))
        folder.runner.advance()
        with patch.object(judge, 'today', lambda: '2026-12-14'):
            JudgeRunner(read_request(request(4)), folder.root, engine=folder.engine).advance()
        self.assertEqual(len(folder.engine.calls), 2)

    def test_a_box_judged_today_is_not_judged_again_even_if_the_engine_cannot_be_loaded(self):
        """The day is read without the engine: what was judged today is given back without the 19.5 MB catalog."""
        folder = Folder(self, request(4))
        folder.runner.advance()
        broken = FakeEngine(error=MemoryError()); broken.profiles = lambda: (_ for _ in ()).throw(MemoryError())
        again = JudgeRunner(read_request(request(4)), folder.root, engine=broken)
        again.advance()
        self.assertEqual((again.status.state, len(folder.lines())), (RunState.COMPLETED, 4))

    def test_a_gear_the_engine_does_not_answer_is_counted_and_marked(self):
        folder = Folder(self, request(3), FakeEngine({2: None}))
        folder.runner.advance()
        self.assertEqual([(line['id'], line.get('skipped')) for line in folder.lines()], [('1', None), ('2', True), ('3', None)])
        self.assertEqual(folder.progress()['done'], 3)

    def test_a_count_of_each_tab_is_kept_as_it_goes(self):
        folder = Folder(self, request(4), FakeEngine({1: answer('below_score', '보관 보류', 'hold', classification='conditional'),
                                                      3: answer('dispose', '처분 후보', 'stop', classification='stop')}))
        folder.runner.advance()
        self.assertEqual(folder.progress()['counts'], {'keep': 2, 'below_score': 1, 'dispose': 1})

    def test_the_engine_refusing_is_its_words(self):
        folder = Folder(self, request(4), FakeEngine(error=ValueError('한 요청에 장비 1~8개의 입력이 필요합니다.')))
        folder.runner.advance()
        status = folder.runner.status
        self.assertEqual((status.state, status.reason, status.detail), (RunState.FAILED, Reason.ERR_AGENT, '한 요청에 장비 1~8개의 입력이 필요합니다.'))
        self.assertEqual((folder.progress()['status'], folder.progress()['message']), ('failed', '한 요청에 장비 1~8개의 입력이 필요합니다.'))
        self.assertFalse(folder.runner.advance())

    def test_running_out_of_memory_is_said_so(self):
        folder = Folder(self, request(4), FakeEngine(error=MemoryError()))
        folder.runner.advance()
        self.assertEqual(folder.runner.status.detail, judge.OUT_OF_MEMORY)
        self.assertEqual(folder.progress()['status'], 'failed')

    def test_anything_else_the_engine_raises_is_one_line_in_the_log_and_a_failure(self):
        folder = Folder(self, request(4), FakeEngine(error=KeyError('공격력')))
        folder.runner.advance()
        self.assertEqual((folder.runner.status.state, folder.runner.status.detail), (RunState.FAILED, "'공격력'"))

    def test_a_short_answer_from_the_engine_fails_the_judgment_without_writing_the_chunk(self):
        """Three answers for four gears are not lined up with the gears by guesswork: the chunk is refused whole."""
        engine = FakeEngine()
        asked = engine.judge
        engine.judge = lambda items, settings: asked(items, settings)[:len(items) - 1]
        folder = Folder(self, request(8), engine)
        folder.runner.advance()
        self.assertEqual((folder.runner.status.state, folder.runner.status.detail), (RunState.FAILED, '일부 장비의 판별 결과를 받지 못했습니다.'))
        self.assertEqual((folder.progress()['status'], folder.progress()['done'], folder.lines()), ('failed', 0, []))

    def test_the_day_of_a_judgment_is_koreas(self):
        moment = datetime(2026, 12, 13, 17, 30, tzinfo=timezone.utc)   # half past two in the morning of the 14th in Korea
        with patch.object(judge, 'datetime', wraps=datetime) as hands:
            hands.now.side_effect = lambda tz=None: moment.astimezone(tz) if tz else moment
            self.assertEqual(judge.today(), '2026-12-14')

    def test_the_id_of_a_result_line_is_the_sites_text_of_the_id(self):
        """The site's `String(e.id)`: a whole number a file wrote as 12.0 is "12"."""
        document = json.loads(request(2))
        document['items'][0]['id'], document['items'][1]['id'] = 12.0, 'a7'
        folder = Folder(self, json.dumps(document))
        folder.runner.advance()
        self.assertEqual([line['id'] for line in folder.lines()], ['12', 'a7'])


@unittest.skipUnless(WHY is None, WHY or 'maa required (.venv)')
class TheSliceAction(unittest.TestCase):
    class Tasker:
        def __init__(self):
            self.stopping, self.done = False, []

    class Context:
        def __init__(self):
            self.tasker = TheSliceAction.Tasker()

        def run_action_direct(self, kind, action):
            self.tasker.done.append(kind.name)

    def folder(self, text=None):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: [p.unlink() for p in (root / 'e7gear').iterdir()] and (root / 'e7gear').rmdir() and root.rmdir())
        (root / 'e7gear').mkdir()
        if text is not None:
            (root / 'e7gear' / 'request.json').write_text(text, encoding='utf-8')
        return root

    def action(self, root, engine):
        """The action as the agent makes it, its log in the folder of the test: a test writes nothing where it runs from."""
        return GearJudgeSlice(data_dir=root, log_path=root / 'eabmobile.log', engine=engine)

    def test_the_action_judges_slice_by_slice_and_stops_the_task_when_done(self):
        root, engine, context = self.folder(request(12)), FakeEngine(), self.Context()
        clock = Clock(step=1.0)
        action = GearJudgeSlice(data_dir=root, log_path=root / 'eabmobile.log', engine=engine, clock=clock)
        with patch.object(judge, 'SLICE_SECONDS', 1.5):
            self.assertIs(action.run(context, None), True)
            self.assertEqual((context.tasker.done, json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))['done']), ([], 8))
            for _ in range(10):
                if context.tasker.done:
                    break
                self.assertIs(action.run(context, None), True)
        self.assertEqual(context.tasker.done, ['StopTask'])
        self.assertEqual(len(engine.calls), 3)
        self.assertIn('COMPLETED TARGET_REACHED · 판별 12/12 · 보관 12 · 점수 미달 0 · 처분 0', (root / 'eabmobile.log').read_text(encoding='utf-8'))

    def test_slices_that_follow_at_once_are_one_judgment(self):
        """The host calls again the moment a slice returns: slices that follow at once are one judgment — one run from
        the first gear to the last, gone on with from where the last stopped."""
        root, engine, context = self.folder(request(12)), FakeEngine(), self.Context()
        clock = Clock(step=1.0)
        action = GearJudgeSlice(data_dir=root, log_path=root / 'eabmobile.log', engine=engine, clock=clock)
        runs = set()
        with patch.object(judge, 'SLICE_SECONDS', 1.5):
            for _ in range(10):
                if context.tasker.done:
                    break
                self.assertIs(action.run(context, None), True)
                runs.add(json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))['run'])
        self.assertEqual(context.tasker.done, ['StopTask'])
        self.assertEqual(len(engine.calls), 3)
        self.assertEqual(len(runs), 1)
        self.assertEqual(engine.ranges(), [[1, 4], [5, 8], [9, 12]])

    def test_a_runner_leftByATaskThatEndedBetweenTwoSlicesIsNotGoneOnWith(self):
        """A task that ended between two slices (a stop landing in the moment after a slice returned) leaves its runner
        going. The next task is another one: it begins a new judgment of the request on disk, with a run of its own,
        going on from what the files say — not with the earlier one's gears."""
        root, engine, context = self.folder(request(12)), FakeEngine(), self.Context()
        clock = Clock(step=1.0)
        action = GearJudgeSlice(data_dir=root, log_path=root / 'eabmobile.log', engine=engine, clock=clock)
        with patch.object(judge, 'SLICE_SECONDS', 0.0):
            self.assertIs(action.run(context, None), True)   # one chunk of four judged, and the task ends there
        first_run = json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))['run']
        self.assertEqual(engine.ranges(), [[1, 4]])
        (root / 'e7gear' / 'request.json').write_text(request(8, fingerprint='later'), encoding='utf-8')   # what the next task is asked of
        engine.place = 0
        clock.now += 61   # past the idle while (sixty seconds: v0.3.13's rule), in real seconds
        context = self.Context()
        with patch.object(judge, 'SLICE_SECONDS', 1.5):
            for _ in range(10):
                if context.tasker.done:
                    break
                self.assertIs(action.run(context, None), True)
        self.assertEqual(context.tasker.done, ['StopTask'])
        self.assertEqual(engine.ranges(), [[1, 4], [1, 4], [5, 8]])
        progress = json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))
        self.assertEqual((progress['fingerprint'], progress['total'], progress['status']), ('later', 8, 'done'))
        self.assertNotEqual(progress['run'], first_run)

    def test_the_same_box_askedOfAgainIsGoneOnWithFromWhatTheFilesSay(self):
        """The next task asking of the same box, the new runner finds what the earlier one wrote and judges the rest only."""
        root, engine, context = self.folder(request(12)), FakeEngine(), self.Context()
        clock = Clock(step=1.0)
        action = GearJudgeSlice(data_dir=root, log_path=root / 'eabmobile.log', engine=engine, clock=clock)
        with patch.object(judge, 'SLICE_SECONDS', 0.0):
            self.assertIs(action.run(context, None), True)
        first_run = json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))['run']
        clock.now += 61   # past the idle while (sixty seconds: v0.3.13's rule), in real seconds
        context = self.Context()
        with patch.object(judge, 'SLICE_SECONDS', 1.5):
            for _ in range(10):
                if context.tasker.done:
                    break
                self.assertIs(action.run(context, None), True)
        self.assertEqual(context.tasker.done, ['StopTask'])
        self.assertEqual(engine.ranges(), [[1, 4], [5, 8], [9, 12]])
        self.assertEqual([json.loads(line)['id'] for line in (root / 'e7gear' / 'results.jsonl').read_text(encoding='utf-8').split('\n') if line.strip()],
                         [str(n) for n in range(1, 13)])
        self.assertNotEqual(json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))['run'], first_run)

    def test_a_stop_is_seen_between_two_chunks(self):
        root, engine, context = self.folder(request(12)), FakeEngine(), self.Context()
        action = self.action(root, engine)
        with patch.object(judge, 'SLICE_SECONDS', 0.0):
            self.assertIs(action.run(context, None), True)
            context.tasker.stopping = True
            self.assertIs(action.run(context, None), True)
        self.assertEqual(len(engine.calls), 1)
        self.assertEqual(json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))['status'], 'cancelled')
        self.assertEqual(context.tasker.done, ['StopTask'])

    def test_no_request_fails_the_task_without_loading_the_engine(self):
        root, engine = self.folder(), FakeEngine()
        self.assertIs(self.action(root, engine).run(self.Context(), None), False)
        self.assertEqual(engine.calls, [])

    def test_a_request_that_cannot_be_read_fails_the_task(self):
        root = self.folder('{"version": 1, "grade": "champion", "items": []}')
        self.assertIs(self.action(root, FakeEngine()).run(self.Context(), None), False)

    def test_a_failed_judgment_fails_the_task_and_is_not_stopped_as_if_it_ended(self):
        root, context = self.folder(request(4)), self.Context()
        action = self.action(root, FakeEngine(error=ValueError('깨진 요청')))
        self.assertIs(action.run(context, None), False)
        self.assertEqual(context.tasker.done, [])
        self.assertEqual(json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))['status'], 'failed')

    def test_a_second_task_judges_the_request_it_is_given(self):
        """The action lives as long as the agent does: a judgment that ended is not handed back to the next task."""
        root, engine, context = self.folder(request(4)), FakeEngine(), self.Context()
        action = self.action(root, engine)
        self.assertIs(action.run(context, None), True)
        first_run = json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))['run']
        (root / 'e7gear' / 'request.json').write_text(request(6, fingerprint='next'), encoding='utf-8')
        engine.place = 0   # the fake counts places from the first gear of a box
        context = self.Context()
        self.assertIs(action.run(context, None), True)
        self.assertEqual(engine.ranges(), [[1, 4], [1, 4], [5, 6]])
        self.assertEqual(context.tasker.done, ['StopTask'])
        progress = json.loads((root / 'e7gear' / 'progress.json').read_text(encoding='utf-8'))
        self.assertEqual(progress['total'], 6)
        self.assertNotEqual(progress['run'], first_run)   # the next task is a judgment of its own, not the last one gone on
        self.assertIsInstance(first_run, str)


class Statistics(unittest.TestCase):
    def test_the_status_counts_the_three_tabs(self):
        stats = GearJudgeStats(total=600)
        stats.keep, stats.below_score, stats.dispose = 455, 24, 121
        self.assertEqual(stats.judged, 600)
        from eabmobile.machine import RunStatus
        self.assertEqual(RunStatus('s', kind='gearjudge', stats=stats).summary(), 'IDLE - · 판별 600/600 · 보관 455 · 점수 미달 24 · 처분 121')


if __name__ == '__main__':
    unittest.main()
