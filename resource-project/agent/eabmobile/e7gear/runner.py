"""e7gear's "보유 장비 일괄 판별" as this app runs it. The site feeds its engine each gear through a function of its
own script and sorts what comes back into three tabs with two more; those are written again here, read from the
site's script (index-DUg1bVa-.js of its 2026-12-13 deploy: `ri`, `Pr`, `$r`, `Qr`, `gi`), so that a gear gets here
what it gets there. The engine itself sits untouched under vendor/ and is asked through its JSON door, the way
the site's worker asks it.

A judgment is one request (the app's `request.json`), judged slice by slice: a call of the action judges for at
most SLICE_SECONDS, notes how far it got (`progress.json`; one line a gear in `results.jsonl`) and returns, and
the host calls again. A judgment cut off — a stop, the agent dying — goes on from where it stopped while the
box, the grade and the day are the same; a box judged today is not judged again (the same inputs give the same
answers for a day)."""
import itertools
import json
import logging
import math
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..errors import EabError, Reason, StopRequested
from ..machine import GearJudgeStats, RunState, RunStatus
from ..report import failure

logger = logging.getLogger('eabmobile')

GRADES = ('warlord', 'emperor', 'legend')
GRADE_LABELS = {'warlord': '워로드', 'emperor': '엠페러', 'legend': '레전드'}
# The site's names (its `Un`, `Wn`, `Kn`, `br`): a gear, a set, a stat and a rank by what a Fribbels file calls them.
SLOT = {'Weapon': '무기', 'Helmet': '투구', 'Armor': '갑옷', 'Necklace': '목걸이', 'Ring': '반지', 'Boots': '신발'}
SET = {'HealthSet': '체력', 'DefenseSet': '방어', 'AttackSet': '공격', 'SpeedSet': '속도', 'CriticalSet': '치명', 'HitSet': '적중',
       'DestructionSet': '파멸', 'LifestealSet': '흡혈', 'CounterSet': '반격', 'ResistSet': '저항', 'UnitySet': '협공',
       'RageSet': '분노', 'ImmunitySet': '면역', 'PenetrationSet': '관통', 'RevengeSet': '복수', 'InjurySet': '상처',
       'ProtectionSet': '수호', 'TorrentSet': '격류', 'ReversalSet': '역습', 'RiposteSet': '응수', 'WarfareSet': '개전',
       'PursuitSet': '추격', 'WeakeningSet': '약화', 'FervorSet': '혼신'}
STAT = {'Attack': '공격력', 'AttackPercent': '공격력%', 'Health': '생명력', 'HealthPercent': '생명력%', 'Defense': '방어력',
        'DefensePercent': '방어력%', 'Speed': '속도', 'CriticalHitChancePercent': '치명확률%',
        'CriticalHitDamagePercent': '치명피해%', 'EffectivenessPercent': '효과적중%', 'EffectResistancePercent': '효과저항%'}
RANK = {'Normal': '일반', 'Good': '고급', 'Rare': '희귀', 'Heroic': '영웅', 'Epic': '전설'}

# One call of a custom action may last ten minutes at most (MaaRunner). A slice keeps well inside it.
SLICE_SECONDS = 200.0
CHUNK = 4                   # the site asks for four gears at a time
MOST_ITEMS = 20_000         # the app sends at most this many; the site's own limit is a hundred thousand
LEAST_LEVEL = 85            # the site judges gear of level 85 or more only
OUT_OF_MEMORY = '메모리가 부족해 판별을 시작하지 못했습니다. 다른 앱을 끄고 다시 시도하세요.'
TAB_LABELS = {'keep': '보관할 장비', 'below_score': '점수 미달 장비', 'dispose': '처분할 장비'}

# The site's common floor for gear at +0 (`Yr`, `Xr`, `Kr`, `qr`, `Jr`).
FLOOR_REQUIRED_USEFUL = {'전설': 3, '영웅': 3}
FLOOR_LEAST_ROLL_SUM = 2.5
ROLL_UNITS = {'공격력%': 6, '생명력%': 6, '방어력%': 6, '효과적중%': 6, '효과저항%': 6, '치명확률%': 4, '치명피해%': 5.5, '속도': 3}
ROLE_GROUPS = (('딜러', ('공격력%', '치명확률%', '치명피해%', '속도', '생명력%')),
               ('서포터·탱커', ('생명력%', '효과적중%', '효과저항%', '속도', '방어력%')))
SET_EXCLUSIONS = {'치명': ('효과적중%',), '적중': ('치명확률%', '치명피해%')}


class RequestError(ValueError):
    """요청이 이 앱이 쓰는 꼴이 아니다."""


def _number(value):
    """JavaScript's Number() of what a file may hold; None where that is NaN."""
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, str):
        try:
            return float(value.strip() or 'nan')
        except ValueError:
            return None
    if value is None:
        return 0.0
    return None


def _truthy(value):
    """JavaScript's truth of a JSON value: a word, a list or an object is true; 0, '' and null are not."""
    if value is None or value is False:
        return False
    if value is True:
        return True
    if isinstance(value, (int, float)):
        return value != 0 and not (isinstance(value, float) and math.isnan(value))
    if isinstance(value, str):
        return value != ''
    return True


def _named(value):
    """The site's `Sr`: not null and not only blanks."""
    return value is not None and str(value).strip() != ''


def _owner_id(item):
    """The site's `Dr`: the first owner field that says anything, else an in-game id that is not 0."""
    for key in ('equippedById', 'ownerId', 'equippedBy'):
        if _named(item.get(key)):
            return item[key]
    in_game = item.get('ingameEquippedId')
    if _named(in_game) and re.fullmatch(r'undefined|null|none|0', str(in_game).strip(), re.I) is None:
        return in_game
    return None


def _gear_score(value):
    """The site's `ti`: a finite number above zero, or None."""
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0:
        return value
    return None


def to_engine_item(item):
    """The site's `ri(e, false)`: what it sends the engine for a gear of a file. A key the site has no name for is
    not sent at all — `undefined` does not survive JSON — and `modification_state` is sent only when the file has
    it: the engine reads a missing key and a null differently (11 of the 600 gears of the reference box changed
    sides when a null was sent)."""
    main = item.get('main') if isinstance(item.get('main'), dict) else {}
    level = item.get('level')
    number = _number(level)
    substats = []
    for sub in item.get('substats') or []:
        sub = sub if isinstance(sub, dict) else {}
        sent = {}
        if sub.get('type') in STAT:
            sent['stat'] = STAT[sub['type']]
        if 'value' in sub:
            sent['value'] = sub['value']
        if isinstance(sub.get('modified'), bool):
            sent['modified'] = sub['modified']
        substats.append(sent)
    sent = {'set': SET.get(item.get('set')) or '', 'growth_level': level if number is not None and number > 0 else None,
            'gear_score': _gear_score(item.get('gear_score')), 'substats': substats}
    for key, name in (('slot', SLOT.get(item.get('gear'))), ('grade', RANK.get(item.get('rank'))),
                      ('mainstat', STAT.get(main.get('type')))):
        if name is not None:
            sent[key] = name
    for key, value in (('enhancement', item.get('enhance')), ('mainstat_value', main.get('value')),
                       ('modification_state', item.get('modification_state'))):
        if (key == 'modification_state' and key in item) or value is not None:
            sent[key] = value
    return sent


def select(items):
    """The gears the site judges: those of level 85 or more (`e.level >= 85`, a missing level being no level)."""
    chosen = []
    for item in items:
        level = _number(item.get('level')) if item.get('level') is not None else None
        if level is not None and level >= LEAST_LEVEL:
            chosen.append(item)
    return chosen


def is_locked(item):
    """The site's `!!(e.locked || e.lock)`."""
    return _truthy(item.get('locked')) or _truthy(item.get('lock'))


def is_equipped(item):
    """The site's `Pr(e).equipped`: worn when the file names an owner — an id or a name with a letter in it, a word
    that only says the owner is unknown included."""
    return item.get('ownerUnresolved') is True or bool(_named(item.get('equippedByName')) or _named(_owner_id(item)))


def useful_counts(item):
    """The site's `Qr`: of the two lists of useful substats, the one with more of them (then the greater roll sum,
    then the greater name) — `[count, roll sum, name]`, or None when neither was met (the site's null)."""
    best = None
    excluded = SET_EXCLUSIONS.get(item.get('set')) or ()
    substats = item.get('substats') if isinstance(item.get('substats'), list) else []
    for name, stats in ROLE_GROUPS:
        useful = [sub for sub in substats
                  if isinstance(sub, dict) and sub.get('stat') in stats and sub['stat'] not in excluded
                  and isinstance(sub.get('value'), (int, float)) and not isinstance(sub.get('value'), bool)
                  and math.isfinite(sub['value']) and sub['value'] > 0]
        total = 0.0   # added one to the next, as the site does
        for sub in useful:
            total += sub['value'] / ROLL_UNITS[sub['stat']]
        count = [len(useful), math.floor(total * 100 + 0.5) / 100, name]   # Math.round(x * 100) / 100
        if best is None or count[0] > best[0] or (count[0] == best[0] and (count[1] > best[1] or (count[1] == best[1] and count[2] > best[2]))):
            best = count
    return best


def common_floor(item, result=None):
    """The site's `$r`: why a piece of gear at +0 fails the common floor for useful options (None when it does not
    fall under it at all or stands on it). Only legendary and heroic gear at +0, none the engine recommended
    outright, no speed boot, none with a speed substat."""
    substats = item.get('substats') if isinstance(item.get('substats'), list) else []
    if (item.get('enhancement') != 0 or item.get('grade') not in FLOOR_REQUIRED_USEFUL
            or (result or {}).get('classification') == 'recommend'
            or (item.get('slot') == '신발' and item.get('mainstat') == '속도')
            or any(isinstance(sub, dict) and sub.get('stat') == '속도' for sub in substats)):
        return None
    count, roll_sum, name = useful_counts(item)
    needed = FLOOR_REQUIRED_USEFUL[item['grade']]
    if count < needed:
        return f'공통 유효옵 기준 미달: {name} 기준 유효 부옵 {count}개 (필요 {needed}개)'
    if roll_sum < FLOOR_LEAST_ROLL_SUM:
        return f'공통 유효옵 기준 미달: {name} 기준 유효 부옵 롤 합 {roll_sum} (필요 {FLOOR_LEAST_ROLL_SUM})'
    return None


def settle(item, result):
    """The site's `gi(e, t, true)`: under which of its three tabs a gear goes with what the engine answered. The
    engine's own five kinds come out of here as three: what it did not put up for disposal is kept, unless the
    common floor puts it up; what it put up for disposal is kept when the file says the gear is locked or worn."""
    if not result:
        return None
    if result.get('category') == 'below_score':
        return result
    locked, worn = is_locked(item), is_equipped(item)
    if result.get('category') != 'dispose':
        short = common_floor(to_engine_item(item), result) if not locked and not worn else None
        if short:
            return dict(result, category='dispose', action='처분 후보', tone='stop',
                        reason=f'{short}. 영웅별 판정: {result.get("action") or "보관"}')
        return dict(result, category='keep')
    if not locked and not worn:
        return result
    said = ' · '.join(word for word, on in (('잠금', locked), ('착용 중', worn)) if on)
    return dict(result, category='keep', action='보관', tone='keep', reason=f'파일에 {said} 상태가 기록되어 있습니다.')


def read_request(text):
    """The app's request: `{"version": 1, "grade", "fingerprint", "items": [...]}`, the gears as this app writes a
    Fribbels file, and `fresh` (true) when the app asks for the box to be judged again rather than given back what was
    judged today (its engine may have changed with an update). [RequestError] when it is anything else."""
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise RequestError('판별 요청이 JSON이 아닙니다.') from exc
    if not isinstance(document, dict) or document.get('version') != 1 or isinstance(document.get('version'), bool):
        raise RequestError('판별 요청의 version이 1이 아닙니다.')
    grade = document.get('grade')
    if grade not in GRADES:
        raise RequestError('판별 요청의 grade가 워로드·엠페러·레전드 중 하나가 아닙니다.')
    fingerprint = document.get('fingerprint')
    if not isinstance(fingerprint, str) or not fingerprint.strip():
        raise RequestError('판별 요청에 fingerprint가 없습니다.')
    items = document.get('items')
    if not isinstance(items, list) or not 1 <= len(items) <= MOST_ITEMS or any(not isinstance(item, dict) for item in items):
        raise RequestError(f'판별 요청의 items는 장비 1~{MOST_ITEMS}개의 목록이어야 합니다.')
    fresh = False if document.get('fresh') is None else document.get('fresh')
    if not isinstance(fresh, bool):
        raise RequestError('판별 요청의 fresh는 참이나 거짓이어야 합니다.')
    return {'version': 1, 'grade': grade, 'fingerprint': fingerprint, 'items': items, 'fresh': fresh}


def today():
    """The day the engine judges by: Korea's (its `judge_date`)."""
    return datetime.now(timezone(timedelta(hours=9))).date().isoformat()


VENDOR = Path(__file__).parent / 'vendor'
_ENGINE = None


class Engine:
    """The vendored e7gear engine, loaded the first time it is asked for it (its catalog is 19.5 MB of JSON)."""

    def __init__(self, folder=None):
        self._folder = Path(folder) if folder else VENDOR
        self._api, self._profiles = None, None

    def _load(self):
        if self._api is None:
            # The engine imports its own modules as `app.…`: its folder has to be on the path as it is on the site's.
            if str(self._folder) not in sys.path:
                sys.path.append(str(self._folder))
            import web_api
            self._api = web_api

    def dispatch_json(self, path, body_json):
        """The engine's own JSON door, as the site's worker calls it: a request as JSON text in, the answer as JSON
        text out. The batch judgment takes `/api/hero-specs` and `/api/evaluate-inventory`."""
        self._load()
        return self._api.dispatch_json(path, body_json)

    def answer(self, path, body):
        """The same with Python values on both sides."""
        return json.loads(self.dispatch_json(path, json.dumps(body, ensure_ascii=False)))

    def profiles(self):
        """The hero builds the site judges by (`/api/hero-specs` with nothing saved: its packaged ones)."""
        if self._profiles is None:
            self._profiles = self.answer('/api/hero-specs', {})['profiles']
        return self._profiles

    def judge(self, items, settings):
        """`/api/evaluate-inventory` without a hero: one answer a gear, None for one it does not answer."""
        return self.answer('/api/evaluate-inventory', {'items': items, 'hero': None, 'recheck': False, 'settings': settings})['results']


def default_engine():
    """One engine for the process: loaded once, it stays loaded between a run's slices and between runs."""
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = Engine()
    return _ENGINE


def _id_text(value):
    """The site's `String(e.id)`."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _write_whole(path, text):
    """Written beside the file and moved over it in one step: the app may read at any moment."""
    temporary = path.with_name(path.name + '.tmp')
    with temporary.open('w', encoding='utf-8') as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def _read_json(path):
    try:
        document = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


_RUNS = itertools.count(1)


def run_stamp():
    """What tells the progress of one judgment from that of an earlier one: when it began, in UTC, and a number."""
    return f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')}Z#{next(_RUNS)}"


class JudgeRunner:
    """One judgment of one request, advanced slice by slice (the shape the other scripts' runners have: `terminal`,
    `advance()`, `status`, and a `stopping` the action rebinds on every call). Every progress it writes carries `run`,
    the judgment's own: the app shows what was written last, and so must be able to tell what this judgment wrote
    from what stood there before it began."""

    def __init__(self, request, folder, engine=None, clock=time.monotonic, run=None):
        self.grade, self.fingerprint, self.fresh = request['grade'], request['fingerprint'], request.get('fresh', False)
        self.items = select(request['items'])
        self.folder, self._engine, self._clock = Path(folder), engine or default_engine(), clock
        self.run = run or run_stamp()
        self.status = RunStatus(session=f'gearjudge-{self.fingerprint[:12]}', kind='gearjudge',
                                stats=GearJudgeStats(total=len(self.items)))
        self._done, self._settings, self._day = 0, None, today()
        self.stopping = lambda: False

    @property
    def terminal(self) -> bool:
        return self.status.terminal

    def advance(self) -> bool:
        """Judge for one slice. True when the host should call again."""
        if self.terminal:
            return False
        try:
            self._slice()
        except StopRequested:
            self.status.finish(Reason.USER_STOP)
            logger.info('사용자 중지')
        except EabError as exc:
            self.status.detail = (exc.detail or exc.reason.value)[:300]
            self.status.finish(exc.reason)
            logger.error('%s', exc)
        except MemoryError:
            self._fail(OUT_OF_MEMORY)
        except Exception as exc:  # noqa: BLE001 - anything unexpected must still end the judgment
            self._fail(str(exc) or repr(exc))
            failure('장비 판별 실패', exc)   # one line: the host hides an agent's output after 15 lines in 2 seconds
        if self.terminal:
            self._note_progress()
            logger.info('종료: %s', self.status.summary())
        return not self.terminal

    def _fail(self, detail: str) -> None:
        self.status.detail = detail[:300]
        self.status.finish(Reason.ERR_AGENT)

    def _slice(self) -> None:
        if self._settings is None:
            self._open()
            if self.status.terminal:
                return
        deadline = self._clock() + SLICE_SECONDS
        while self._done < len(self.items):
            if self.stopping():
                raise StopRequested()
            chunk = self.items[self._done:self._done + CHUNK]
            self._take(chunk, self._engine.judge([to_engine_item(item) for item in chunk], self._settings))
            self._note_progress()
            if self._done < len(self.items) and self._clock() >= deadline:
                logger.info('판별 중… %d/%d', self._done, len(self.items))
                return
        self.status.finish(Reason.TARGET_REACHED)

    def _open(self) -> None:
        """What an earlier call or run left: a box judged today is given back as it was (unless the app asked to judge
        again), one cut off is gone on with, anything else is judged from the first gear."""
        progress, total = _read_json(self.folder / 'progress.json'), len(self.items)
        same = (progress is not None and progress.get('version') == 1 and progress.get('fingerprint') == self.fingerprint
                and progress.get('grade') == self.grade and progress.get('judged_on') == self._day and progress.get('total') == total
                and type(progress.get('done')) is int and 0 <= progress['done'] <= total)
        lines = self._lines() if same else []
        if same and not self.fresh and progress['status'] == 'done' and progress['done'] == total and len(lines) >= total:
            self._count(lines[:total])
            self._done = total
            self.status.finish(Reason.TARGET_REACHED)
            logger.info('오늘 이미 판별한 보관함입니다(장비 %d개, %s): 그 결과를 그대로 드립니다.', total, GRADE_LABELS[self.grade])
            return
        if same and 0 < progress['done'] < total and len(lines) >= progress['done']:
            self._done, kept = progress['done'], self._keep_lines(progress['done'])
            self._count(kept)
            logger.info('장비 판별을 이어 갑니다: %d/%d(%s)', self._done, total, GRADE_LABELS[self.grade])
        else:
            self._done = 0
            self._keep_lines(0)
            logger.info('장비 판별: 85레벨 이상 장비 %d개, 목표 실레나 등급 %s', total, GRADE_LABELS[self.grade])
        # Where this judgment stands is written before the engine is loaded (a second or three): what stood in the
        # file until then is the last judgment's, and the app shows it as this one's.
        self.status.state = RunState.RUNNING
        self._note_progress()
        # The site sends no saved settings on top of these two: the engine fills its own defaults in.
        self._settings = {'rta_target_grade': self.grade,
                          'hero_specs': json.loads(json.dumps(self._engine.profiles(), ensure_ascii=False))}

    def _take(self, chunk, results) -> None:
        """One answer a gear, a line each, in the order asked (the site refuses a short answer the same way)."""
        if not isinstance(results, list) or len(results) != len(chunk):
            raise EabError(Reason.ERR_AGENT, '일부 장비의 판별 결과를 받지 못했습니다.')
        with (self.folder / 'results.jsonl').open('a', encoding='utf-8') as handle:
            for item, result in zip(chunk, results):
                line = {'id': _id_text(item.get('id'))}
                settled = settle(item, result)
                if settled is None:
                    line['skipped'] = True   # the engine did not answer: in none of the tabs, as on the site
                else:
                    line.update(settled)
                    setattr(self.status.stats, settled['category'], getattr(self.status.stats, settled['category']) + 1)
                handle.write(json.dumps(line, ensure_ascii=False) + '\n')
                self._done += 1
            handle.flush()
            os.fsync(handle.fileno())

    def _lines(self) -> list:
        """The result lines whole ones first; a line cut off half way (the agent dying as it wrote) ends them. One cut
        inside a multibyte letter leaves bytes that are not UTF-8: read as the unreadable sign, the line is still only a
        line cut off half way (read strictly it would be an error, and one every later judgment would fail on)."""
        lines = []
        try:
            text = (self.folder / 'results.jsonl').read_text(encoding='utf-8', errors='replace')
        except OSError:
            return lines
        for line in text.split('\n'):
            if not line.strip():
                continue
            try:
                lines.append(json.loads(line))
            except ValueError:
                break
        return lines

    def _keep_lines(self, count: int) -> list:
        """The result file cut down to its first `count` lines; those lines."""
        kept = self._lines()[:count]
        _write_whole(self.folder / 'results.jsonl', ''.join(json.dumps(line, ensure_ascii=False) + '\n' for line in kept))
        return kept

    def _count(self, lines) -> None:
        for name in ('keep', 'below_score', 'dispose'):
            setattr(self.status.stats, name, sum(1 for line in lines if line.get('category') == name))

    def _note_progress(self) -> None:
        state = {RunState.RUNNING: 'running', RunState.COMPLETED: 'done', RunState.CANCELLED: 'cancelled', RunState.FAILED: 'failed'}
        progress = {'version': 1, 'fingerprint': self.fingerprint, 'grade': self.grade, 'judged_on': self._day,
                    'total': len(self.items), 'done': self._done,
                    'status': state.get(self.status.state, 'failed'),
                    'counts': {name: getattr(self.status.stats, name) for name in ('keep', 'below_score', 'dispose')},
                    'run': self.run}
        if self.status.state is RunState.FAILED:
            progress['message'] = self.status.detail
        _write_whole(self.folder / 'progress.json', json.dumps(progress, ensure_ascii=False))
