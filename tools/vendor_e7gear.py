"""Take e7gear's judgment engine (https://e7gear.github.io/, the repository E7gear/e7gear.github.io) into this app.

Usage: python3 tools/vendor_e7gear.py <engine-bundle.json> [--commit COMMIT] [--deployed-at TEXT]
                                      [--golden CORPUS.json FIXTURE.json [--python PYTHON]]

The site has no build tree: its `engine-bundle.json` is `{schema_version: 1, files: {path: text}}`, and in it the
engine's Python (27 files: 26 under app/ and web_api.py) and its data (11 JSON files) as plain text. This writes them to
resource-project/agent/eabmobile/e7gear/vendor/:
  - the code letter for letter (the engine imports its own modules as `app.…`, so its folder is what goes on the path);
  - the data as it is, except `app/data/meta_targets.json`, which keeps only what the engine reads: 59.9 MB became
    19.5 MB, and with it the engine's memory after loading 445 MB became 183 MB (a desktop Python 3.14). The rules
    are in `slim()` below. They were read off the engine's code and then checked two ways: by tracing which keys the
    engine asks for (1,500 gears over the three grades, 1,200 hero-focus and 180 single-gear requests; not one key it
    asked for is missing from the slimmed file), and by running the original and the slimmed engine side by side on
    400 gears over the three grades and every request shape — the batch judgment, the hero-focus judgment and the
    hero profiles came out byte for byte the same; the single-gear and settings answers differed only in keys of the
    catalog they echo whole (a value, a length or a type differing nowhere), and the app sends neither;
  - `provenance.json`: the repository, the deploy, the bundle's hash, each file's hash and kind (a test reads it);
  - `NOTICE.md`: whose code it is and where the permission to take it comes from.

--golden writes the answers of the ORIGINAL bundle (extracted as it is into a new empty directory, run with
tools/e7gear_answers.py under `python -I`) for the gears of CORPUS.json: the fixture the tests hold the vendored
engine to. The permission to take the engine is the maker's, relayed by this project's owner on 2026-12-13 (the
maker had asked for the port); the repository carries no LICENSE file.
"""
import argparse
import datetime
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'resource-project' / 'agent' / 'eabmobile' / 'e7gear' / 'vendor'
MAKER = 'Jaeones'
REPOSITORY = 'E7gear/e7gear.github.io'
PERMISSION = ('만든이의 허락이다. 이 프로젝트의 소유자가 2026-12-13에 확인했다(만든이가 포팅을 부탁했다). '
              '저장소에는 LICENSE 파일이 없다.')

# What the engine reads of a stat's row, of an official target, of a histogram, of a display bin and of a tail supplement.
STAT_ROW = ('p25', 'p50', 'p75', 'target', 'target_source', 'rta_rank_verified', 'sample_count', 'reference_range')
OFFICIAL_TARGET = ('source', 'target', 'display_value', 'quantile', 'display_bin', 'displayed_observation_count', 'grade')
HISTOGRAM = ('status', 'counts', 'display_boundaries', 'displayed_observation_count', 'grade', 'scope', 'quantile', 'display_bin')
DISPLAY_BIN = ('index', 'lower_display_bound', 'upper_display_bound', 'tail_handling_unverified')
TAIL = ('status', 'target', 'display_ceiling', 'used_sample_count', 'minimum_samples', 'target_source')
# What `_effective_reference` reads of a grade profile — or of a build that stands in for one.
REFERENCE = ('official_grade', 'status', 'priority_source', 'target_policy', 'sample_count', 'assessment_weights', 'target_values')
# The same, after it has copied a build that has grade profiles of its own: the profile's values replace these four, so
# at the build level they are never read there (where there is no profile, the build is the profile and they stay).
REPLACED_BY_PROFILE = ('official_targets', 'official_distributions', 'tail_supplements', 'target_policy')


class VendorError(ValueError):
    """The bundle is not the site's engine bundle."""


def _pick(record, fields):
    return {key: record[key] for key in fields if key in record}


def _bin(entry, fields):
    out = _pick(entry, fields)
    if isinstance(out.get('display_bin'), dict):
        out['display_bin'] = _pick(out['display_bin'], DISPLAY_BIN)
    return out


def _reference(reference, sample_source):
    out = _pick(reference, REFERENCE)
    if isinstance(reference.get('stats'), dict):
        out['stats'] = {stat: _pick(row, STAT_ROW) for stat, row in reference['stats'].items() if isinstance(row, dict)}
    if isinstance(reference.get('official_targets'), dict):
        out['official_targets'] = {stat: _bin(row, OFFICIAL_TARGET) for stat, row in reference['official_targets'].items()}
    if isinstance(reference.get('official_distributions'), dict):
        out['official_distributions'] = {stat: _bin(row, HISTOGRAM) for stat, row in reference['official_distributions'].items()}
    if isinstance(reference.get('tail_supplements'), dict):
        out['tail_supplements'] = {stat: _pick(row, TAIL) for stat, row in reference['tail_supplements'].items()}
    basis = reference.get('priority_basis')
    if isinstance(basis, dict):
        out['priority_basis'] = {}
        if isinstance(basis.get('role'), dict):
            out['priority_basis']['role'] = _pick(basis['role'], ('source', 'applied_weights', 'minimum_weights'))
        floor = basis.get('prevalence_floor')
        if isinstance(floor, dict) and 'raised' in floor:
            out['priority_basis']['prevalence_floor'] = {'raised': floor['raised']}
    if sample_source and isinstance(reference.get('sample_source'), dict):
        out['sample_source'] = _pick(reference['sample_source'], ('observed_at', 'window_start', 'window_end', 'source_url'))
    return out


def _build(build):
    out = _pick(build, ('set_combination', 'official_grade', 'official', 'warnings'))
    out.update(_reference(build, sample_source=True))
    profiles = build.get('grade_profiles')
    if isinstance(profiles, dict) and profiles:
        for key in REPLACED_BY_PROFILE:
            out.pop(key, None)
        out['grade_profiles'] = {grade: _reference(profile, sample_source=False)
                                 for grade, profile in profiles.items() if isinstance(profile, dict)}
    return out


def _hero(hero):
    out = _pick(hero, ('name', 'code', 'english_name', 'reference_only', 'observed_at', 'base_stats', 'builds'))
    if isinstance(hero.get('usage'), list):
        # official_snapshot reads the three rates of a grade; what the file says of the set data it never asks for.
        out['usage'] = [_pick(entry, ('grade', 'pick_pct', 'win_pct', 'ban_pct')) for entry in hero['usage'] if isinstance(entry, dict)]
    priorities = hero.get('official_priorities')
    if isinstance(priorities, dict):
        # apply_priority_cap reads one number of each stat; the histograms and weights beside it are never read.
        out['official_priorities'] = {
            grade: {'stats': {stat: {'relative_concentration': row['relative_concentration']}
                              for stat, row in (entry.get('stats') or {}).items()
                              if isinstance(entry, dict) and isinstance(row, dict) and 'relative_concentration' in row}}
            for grade, entry in priorities.items()}
    out['builds'] = [_build(build) for build in hero.get('builds', []) if isinstance(build, dict)]
    return out


def slim(document):
    """The catalog with only what the engine reads, in the order it had. The hero's own `grade_profiles` (6.6 MB no
    code reads) and the display-only fields of every statistics row go; so do the four fields a build's grade profile
    replaces."""
    out = _pick(document, ('schema_version', 'target_policy', 'observed_at', 'patch', 'sources'))
    out['heroes'] = {code: _hero(hero) for code, hero in document['heroes'].items()}
    return out


def taken(files):
    """The bundle's members this app takes, with their kind: the engine's code and its data, nothing of the site."""
    for name, text in sorted(files.items()):
        if name.endswith('.py') and (name == 'web_api.py' or name.startswith('app/')):
            yield name, text, 'code'
        elif name.startswith('app/data/') and name.endswith('.json'):
            yield name, text, 'data'


def check(bundle):
    files = bundle.get('files') if isinstance(bundle, dict) else None
    if not isinstance(files, dict) or bundle.get('schema_version') != 1:
        raise VendorError('engine-bundle.json는 {schema_version: 1, files: {경로: 글자}}이어야 합니다.')
    if 'web_api.py' not in files or 'app/data/meta_targets.json' not in files:
        raise VendorError('묶음에 web_api.py나 app/data/meta_targets.json이 없습니다: 사이트의 engine-bundle.json이 아닙니다.')
    try:
        catalog = json.loads(files['app/data/meta_targets.json'])
    except ValueError as exc:
        raise VendorError('app/data/meta_targets.json이 JSON이 아닙니다.') from exc
    if not isinstance(catalog, dict) or not isinstance(catalog.get('heroes'), dict):
        raise VendorError('app/data/meta_targets.json에 heroes 사전이 없습니다.')
    return catalog


def notice(provenance):
    source = provenance['source']
    catalog = provenance['catalog']
    return f'''# e7gear 판별 엔진

이 폴더의 `web_api.py`와 `app/`는 **e7gear**(https://e7gear.github.io/, 저장소 `{source['repository']}`, 만든이 {MAKER})의
장비 판별 엔진이다. 에픽세븐 어시스턴트가 사이트의 "보유 장비 일괄 판별"을 앱 안에서 하게 한다.

- 가져온 것: 사이트의 `engine-bundle.json` — 배치 `{source['commit']}`({source['deployed_at']}), 묶음 sha256 `{source['bundle_sha256']}`.
- **코드는 한 글자도 바꾸지 않았다.** 파일마다의 sha256은 `provenance.json`에 있고 시험이 대조한다.
- 자료 11파일 가운데 `app/data/meta_targets.json`만 엔진이 읽는 칸으로 줄였다({catalog['original_bytes']:,}바이트 → {catalog['slim_bytes']:,}바이트; 결과가 같음을 원본 엔진과 대조했다). 나머지는 그대로다.
- **허락**: {PERMISSION}
- 이 코드의 저작권은 만든이에게 있다. 이 프로젝트의 `LICENSE`는 이 폴더의 코드와 자료에 적용되지 않는다.
- 사이트의 그림(영웅 초상·장비 아이콘)과 자바스크립트는 가져오지 않았다.
- 사이트가 바뀌면 `tools/vendor_e7gear.py <engine-bundle.json>`을 다시 돌린다(`docs/BUILD.md`).
'''


def take(bundle_path, out, source):
    """Write the engine and its data to `out` with the provenance and the notice; the provenance."""
    raw = Path(bundle_path).read_bytes()
    try:
        bundle = json.loads(raw)
    except ValueError as exc:
        raise VendorError('engine-bundle.json이 JSON이 아닙니다.') from exc
    catalog = check(bundle)
    out = Path(out)
    files, original = {}, None
    for name, text, kind in taken(bundle['files']):
        if name == 'app/data/meta_targets.json':
            original = len(text.encode('utf-8'))
            data = json.dumps(slim(catalog), ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            kind = 'data-slimmed'
        else:
            data = text.encode('utf-8')
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        files[name] = {'kind': kind, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    kept = set(files) | {'provenance.json', 'NOTICE.md'}
    for stale in out.rglob('*'):   # what an earlier vendoring left and this one does not bring
        if stale.is_file() and str(stale.relative_to(out)) not in kept and '__pycache__' not in stale.parts:
            stale.unlink()
    provenance = {
        'source': {'repository': source.get('repository', REPOSITORY), 'commit': source['commit'], 'deployed_at': source['deployed_at'],
                   'bundle_bytes': len(raw), 'bundle_sha256': hashlib.sha256(raw).hexdigest()},
        'vendored_on': datetime.date.today().isoformat(),
        'permission': PERMISSION,
        'catalog': {'original_bytes': original, 'slim_bytes': files['app/data/meta_targets.json']['bytes']},
        'files': files,
    }
    (out / 'provenance.json').write_text(json.dumps(provenance, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    (out / 'NOTICE.md').write_text(notice(provenance), encoding='utf-8')
    return provenance


def golden(bundle_path, corpus, fixture, python):
    """The ORIGINAL engine's answers for the gears of the corpus: the site's files as they are, in a new empty
    directory of their own, asked by tools/e7gear_answers.py under `python -I`."""
    bundle = json.loads(Path(bundle_path).read_bytes())
    check(bundle)
    original = Path(tempfile.mkdtemp(prefix='e7gear-original-'))
    try:
        for name, text, _ in taken(bundle['files']):
            path = original / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode('utf-8'))
        subprocess.run([python, '-I', str(ROOT / 'tools' / 'e7gear_answers.py'), str(original), str(corpus), str(fixture)], check=True)
    finally:
        shutil.rmtree(original, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--commit', required=True, help="the site repository's commit the bundle was deployed from")
    parser.add_argument('--deployed-at', default='', help='when it was deployed, as the site says')
    parser.add_argument('--out', type=Path, default=OUT)
    parser.add_argument('--golden', nargs=2, type=Path, metavar=('CORPUS', 'FIXTURE'),
                        help='also write the original engine\'s answers for these gears to this fixture')
    parser.add_argument('--python', default=sys.executable, help='the interpreter that runs the original engine')
    args = parser.parse_args()
    provenance = take(args.bundle, args.out, {'commit': args.commit, 'deployed_at': args.deployed_at})
    print('%d files (%d code, %d data, 1 data slimmed %s -> %s) -> %s' % (
        len(provenance['files']), sum(1 for f in provenance['files'].values() if f['kind'] == 'code'),
        sum(1 for f in provenance['files'].values() if f['kind'] == 'data'),
        f"{provenance['catalog']['original_bytes']:,}", f"{provenance['catalog']['slim_bytes']:,}", args.out))
    if args.golden:
        golden(args.bundle, *args.golden, args.python)
        print('the original engine\'s answers ->', args.golden[1])


if __name__ == '__main__':
    main()
