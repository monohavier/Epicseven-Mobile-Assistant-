"""tools/vendor_e7gear.py — what it takes out of the site's engine bundle and how it slims the one big data file. A
bundle small enough to read stands in for the real one (67.7 MB); the real one was vendored with the same code and
checked against the original engine (docs/SPECIFICATION.md / TEST_REPORT.md v0.3.12)."""
import hashlib, json, re, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import vendor_e7gear as vendor

WEB_API = '"""Browser-only bridge."""\nimport json\nfrom app.evaluator import evaluate_item\n'
EVALUATOR = 'from copy import deepcopy\nfrom .meta_targets import CATALOG\n\nRULES = {}\n'
META_TARGETS = 'import json\nfrom pathlib import Path\n\nDATA_PATH = Path(__file__).parent / "data" / "meta_targets.json"\n'


def profile(**fields):
    """A grade profile as the catalog carries it: what the engine reads and, round it, what it only displays."""
    row = {'p25': 100, 'p50': 120, 'p75': 142, 'target': 142, 'target_source': 'official_display', 'rta_rank_verified': True,
           'sample_count': 80, 'reference_range': {'source': 'official_display', 'lower': 142, 'upper': 158},
           'importance': 3, 'priority_source': 'x', 'tail_supplement_status': 'ok', 'range_scope': 'scope'}
    row.update(fields)
    return row


def catalog():
    """Two heroes, each a build with grade profiles of its own and one without."""
    def build(official_grade, profiles, **extra):
        return dict({'set_combination': '속도+속도', 'official': [{'grade': 'warlord', 'use_pct': 37.5}], 'official_grade': official_grade,
                     'key': 'k', 'sets': ['SpeedSet'], 'selection': {}, 'collection_status': 'ok', 'window_start': 'w', 'window_end': 'w',
                     'source_url': 'u', 'sample_assessment_weights': {}, 'sample_priority_basis': {}, 'sample_source': {'observed_at': 'o', 'junk': 1},
                     'status': 'ready', 'priority_source': 'official_rta_distribution', 'target_policy': 'official_grade_distribution_first_v1',
                     'sample_count': 80, 'assessment_weights': {'속도': 3}, 'target_values': {'속도': 142},
                     'stats': {'속도': profile(), '공격력%': profile()},
                     'official_targets': {'속도': {'source': 'official_display', 'target': 142, 'display_value': 142, 'quantile': .75,
                                               'display_bin': {'index': 2, 'lower_display_bound': 142, 'upper_display_bound': 158,
                                                               'tail_handling_unverified': False, 'junk': 1},
                                               'displayed_observation_count': 3216, 'grade': 'warlord', 'hero_code': 'c1', 'season': 's'}},
                     'official_distributions': {'속도': {'status': 'available', 'counts': [1] * 10, 'display_boundaries': list(range(11)),
                                                         'displayed_observation_count': 10, 'grade': 'warlord', 'scope': 'hero_grade_all_sets_and_artifacts',
                                                         'quantile': .75, 'display_bin': {'index': 2, 'lower_display_bound': 2, 'upper_display_bound': 3,
                                                                                         'tail_handling_unverified': False},
                                                         'hero_code': 'c1', 'season': 's'}},
                     'tail_supplements': {'속도': {'status': 'resolved_whole_sample', 'target': 142, 'display_ceiling': 142, 'used_sample_count': 80,
                                                   'minimum_samples': 30, 'target_source': 'official_display', 'official_weight': 1, 'resolved_weight': 1}},
                     'priority_basis': {'role': {'source': 's', 'applied_weights': {'속도': 2}, 'minimum_weights': {'속도': 2}, 'junk': 1},
                                        'prevalence_floor': {'raised': {'속도': 2}, 'policy': 'p'}, 'sample': {}},
                     'warnings': ['w']}, **extra, grade_profiles=profiles)
    with_profiles = build('warlord', {'warlord': {'official_grade': 'warlord', 'status': 'ready', 'priority_source': 'official_rta_distribution',
                                                  'target_policy': 'official_grade_distribution_first_v1', 'sample_count': 80,
                                                  'sample_source': {'observed_at': 'p', 'window_start': 'w', 'window_end': 'w', 'source_url': 'u'},
                                                  'assessment_weights': {'속도': 3}, 'target_values': {'속도': 142},
                                                  'stats': {'속도': profile()},
                                                  'official_targets': {'속도': {'source': 'official_display', 'target': 142, 'display_value': 142,
                                                                                'quantile': .75, 'display_bin': {'index': 2, 'lower_display_bound': 142,
                                                                                                                'upper_display_bound': 158,
                                                                                                                'tail_handling_unverified': False},
                                                                                'displayed_observation_count': 3216, 'grade': 'warlord', 'hero_code': 'c1'}},
                                                  'official_distributions': {'속도': {'status': 'available', 'counts': [1] * 10, 'display_boundaries': list(range(11)),
                                                                                      'displayed_observation_count': 10, 'grade': 'warlord',
                                                                                      'scope': 'hero_grade_all_sets_and_artifacts', 'quantile': .75,
                                                                                      'display_bin': {'index': 2, 'lower_display_bound': 2, 'upper_display_bound': 3,
                                                                                                      'tail_handling_unverified': False}}},
                                                  'tail_supplements': {'속도': {'status': 'resolved_whole_sample', 'target': 142, 'display_ceiling': 142,
                                                                                'used_sample_count': 80, 'minimum_samples': 30, 'target_source': 'official_display'}}}},
                          official_targets={'속도': {'source': 'official_display', 'target': 99}},     # copied, then thrown away
                          official_distributions={'속도': {'status': 'stale'}}, tail_supplements={'속도': {'status': 'stale'}}, target_policy='stale')
    without = build(None, {})
    hero = {'name': '영웅', 'code': 'c1', 'english_name': 'Hero', 'reference_only': False, 'observed_at': 'o', 'base_stats': {'속도': 100},
            'usage': [{'grade': 'warlord', 'pick_pct': 1, 'win_pct': 2, 'ban_pct': 3, 'set_data_status': 'x', 'set_data_notice': 'y'}],
            'official_priorities': {'warlord': {'available': True, 'status': 'x', 'stats': {'속도': {'relative_concentration': 1.5, 'weights': {}, 'counts': []}}}},
            'grade_profiles': {'warlord': {}}, 'fetch_failure': None, 'collection_status': 'ok', 'sample_source': {}, 'priority_notice': 'n',
            'sources': {}, 'official_source': {}, 'builds': [with_profiles, without]}
    return {'schema_version': 1, 'target_policy': 'p', 'observed_at': 'o', 'patch': 'x', 'sources': {'fribbels': {'url': 'u'}, 'official': {'url': 'u2'}},
            'refresh_id': 'r', 'collection': {}, 'heroes': {'c1': hero, 'c2': dict(hero, name='둘')}}


def bundle():
    return {'schema_version': 1, 'files': {
        'web_api.py': WEB_API, 'app/__init__.py': '', 'app/evaluator.py': EVALUATOR, 'app/meta_targets.py': META_TARGETS,
        'app/data/meta_targets.json': json.dumps(catalog(), ensure_ascii=False), 'app/data/rules.json': '{"builds": []}',
        'assets/index-abc.js': 'alert(1)', 'assets/heroes/c1.png': 'not really', 'vendor/pyodide.js': 'x',
        'index.html': '<html>', 'README.md': '# site', 'scripts/build.py': 'print(1)', 'deploy.py': 'print(2)'}}


class TheSlimmedCatalog(unittest.TestCase):
    def setUp(self):
        self.slim = vendor.slim(catalog())

    def test_the_heroes_keep_their_order_and_what_the_engine_reads_of_them(self):
        self.assertEqual(list(self.slim['heroes']), ['c1', 'c2'])
        hero = self.slim['heroes']['c1']
        self.assertEqual(sorted(hero), ['base_stats', 'builds', 'code', 'english_name', 'name', 'observed_at', 'official_priorities', 'reference_only', 'usage'])
        self.assertEqual(hero['usage'], [{'grade': 'warlord', 'pick_pct': 1, 'win_pct': 2, 'ban_pct': 3}])
        self.assertEqual(hero['official_priorities'], {'warlord': {'stats': {'속도': {'relative_concentration': 1.5}}}})
        self.assertEqual((self.slim['target_policy'], self.slim['sources']), ('p', {'fribbels': {'url': 'u'}, 'official': {'url': 'u2'}}))
        self.assertNotIn('refresh_id', self.slim)

    def test_a_build_keeps_what_is_read_directly_and_what_its_profile_does_not_bring(self):
        with_profiles, without = self.slim['heroes']['c1']['builds']
        self.assertEqual((with_profiles['set_combination'], with_profiles['official'], with_profiles['official_grade'], with_profiles['warnings']),
                         ('속도+속도', [{'grade': 'warlord', 'use_pct': 37.5}], 'warlord', ['w']))
        for unread in ('key', 'sets', 'selection', 'collection_status', 'window_start', 'window_end', 'source_url', 'sample_assessment_weights',
                       'sample_priority_basis'):
            self.assertNotIn(unread, with_profiles, unread)
        self.assertEqual(with_profiles['sample_source'], {'observed_at': 'o'})
        self.assertEqual(with_profiles['priority_basis'], {'role': {'source': 's', 'applied_weights': {'속도': 2}, 'minimum_weights': {'속도': 2}},
                                                           'prevalence_floor': {'raised': {'속도': 2}}})
        self.assertEqual((with_profiles['assessment_weights'], with_profiles['target_values'], with_profiles['status']), ({'속도': 3}, {'속도': 142}, 'ready'))
        # apply_priority_cap looks at these two before anything else
        self.assertEqual((with_profiles['priority_source'], with_profiles['sample_count']), ('official_rta_distribution', 80))
        profile = with_profiles['grade_profiles']['warlord']
        self.assertEqual((profile['priority_source'], profile['sample_count']), ('official_rta_distribution', 80))
        self.assertNotIn('sample_source', profile)   # of a build's: the engine reads it of a build only

    def test_what_a_grade_profile_replaces_is_dropped_at_the_build_but_kept_where_there_is_no_profile(self):
        """`_effective_reference` copies a build and throws these four away when the build has grade profiles: there they
        are never read. A build without profiles stands in for one, and there they are what is read."""
        with_profiles, without = self.slim['heroes']['c1']['builds']
        for key in ('official_targets', 'official_distributions', 'tail_supplements', 'target_policy'):
            self.assertNotIn(key, with_profiles, key)
            self.assertIn(key, without, key)
        # what a profile may fail to bring stays where the build had it, slimmed like a profile's
        self.assertEqual(sorted(with_profiles['stats']['속도']), ['p25', 'p50', 'p75', 'reference_range', 'rta_rank_verified', 'sample_count', 'target', 'target_source'])
        self.assertIn('stats', without)
        self.assertEqual(with_profiles['grade_profiles']['warlord']['official_targets']['속도']['target'], 142)

    def test_a_stat_keeps_its_numbers_and_loses_what_is_only_shown(self):
        row = self.slim['heroes']['c1']['builds'][0]['grade_profiles']['warlord']['stats']['속도']
        self.assertEqual(row, {'p25': 100, 'p50': 120, 'p75': 142, 'target': 142, 'target_source': 'official_display', 'rta_rank_verified': True,
                               'sample_count': 80, 'reference_range': {'source': 'official_display', 'lower': 142, 'upper': 158}})

    def test_an_official_target_a_histogram_and_a_tail_keep_what_is_checked(self):
        profile = self.slim['heroes']['c1']['builds'][0]['grade_profiles']['warlord']
        self.assertEqual(profile['official_targets']['속도'], {'source': 'official_display', 'target': 142, 'display_value': 142, 'quantile': .75,
                                                               'display_bin': {'index': 2, 'lower_display_bound': 142, 'upper_display_bound': 158,
                                                                               'tail_handling_unverified': False},
                                                               'displayed_observation_count': 3216, 'grade': 'warlord'})
        histogram = profile['official_distributions']['속도']
        self.assertEqual((histogram['counts'], histogram['display_boundaries'], histogram['scope'], sorted(histogram)),
                         ([1] * 10, list(range(11)), 'hero_grade_all_sets_and_artifacts',
                          ['counts', 'display_bin', 'display_boundaries', 'displayed_observation_count', 'grade', 'quantile', 'scope', 'status']))
        # target_source is read (official_display_target): the list written from the code alone had lost it
        self.assertEqual(profile['tail_supplements']['속도'], {'status': 'resolved_whole_sample', 'target': 142, 'display_ceiling': 142,
                                                             'used_sample_count': 80, 'minimum_samples': 30, 'target_source': 'official_display'})

    def test_the_original_is_not_changed(self):
        original = catalog()
        vendor.slim(original)
        self.assertIn('grade_profiles', original['heroes']['c1'])
        self.assertIn('refresh_id', original)


class TakingTheBundle(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: [p.unlink() for p in self.root.rglob('*') if p.is_file()] and [d.rmdir() for d in sorted(self.root.rglob('*'), reverse=True) if d.is_dir()] and self.root.rmdir())
        self.bundle_file = self.root / 'bundle.json'
        self.bundle_file.write_text(json.dumps(bundle(), ensure_ascii=False), encoding='utf-8')
        self.out = self.root / 'vendor'
        self.provenance = vendor.take(self.bundle_file, self.out, {'repository': 'E7gear/e7gear.github.io', 'commit': 'fcbf1da259', 'deployed_at': '2026-12-13 04:06 UTC'})

    def test_the_code_is_copied_letter_for_letter(self):
        self.assertEqual((self.out / 'web_api.py').read_text(encoding='utf-8'), WEB_API)
        self.assertEqual((self.out / 'app' / 'evaluator.py').read_text(encoding='utf-8'), EVALUATOR)
        self.assertEqual((self.out / 'app' / '__init__.py').read_text(encoding='utf-8'), '')

    def test_nothing_but_the_code_and_the_data_is_taken(self):
        taken = sorted(str(path.relative_to(self.out)) for path in self.out.rglob('*') if path.is_file())
        self.assertEqual(taken, ['NOTICE.md', 'app/__init__.py', 'app/data/meta_targets.json', 'app/data/rules.json', 'app/evaluator.py',
                                 'app/meta_targets.py', 'provenance.json', 'web_api.py'])

    def test_the_small_data_files_are_copied_as_they_are(self):
        self.assertEqual((self.out / 'app' / 'data' / 'rules.json').read_text(encoding='utf-8'), '{"builds": []}')

    def test_the_catalog_is_the_slimmed_one(self):
        slim = json.loads((self.out / 'app' / 'data' / 'meta_targets.json').read_text(encoding='utf-8'))
        self.assertNotIn('refresh_id', slim)
        self.assertEqual(slim, vendor.slim(catalog()))

    def test_every_file_is_listed_with_its_hash_and_its_kind(self):
        files = self.provenance['files']
        self.assertEqual(sorted(files), ['app/__init__.py', 'app/data/meta_targets.json', 'app/data/rules.json', 'app/evaluator.py', 'app/meta_targets.py', 'web_api.py'])
        for name, entry in files.items():
            data = (self.out / name).read_bytes()
            self.assertEqual((entry['sha256'], entry['bytes']), (hashlib.sha256(data).hexdigest(), len(data)), name)
        self.assertEqual({name: entry['kind'] for name, entry in files.items()},
                         {'app/__init__.py': 'code', 'app/evaluator.py': 'code', 'app/meta_targets.py': 'code', 'web_api.py': 'code',
                          'app/data/rules.json': 'data', 'app/data/meta_targets.json': 'data-slimmed'})

    def test_the_source_is_named(self):
        raw = self.bundle_file.read_bytes()
        self.assertEqual(self.provenance['source'], {'repository': 'E7gear/e7gear.github.io', 'commit': 'fcbf1da259', 'deployed_at': '2026-12-13 04:06 UTC',
                                                     'bundle_bytes': len(raw), 'bundle_sha256': hashlib.sha256(raw).hexdigest()})
        original, slim = len(bundle()['files']['app/data/meta_targets.json'].encode()), (self.out / 'app' / 'data' / 'meta_targets.json').stat().st_size
        self.assertEqual(self.provenance['catalog'], {'original_bytes': original, 'slim_bytes': slim})

    def test_the_notice_names_the_maker_and_where_the_permission_comes_from(self):
        notice = (self.out / 'NOTICE.md').read_text(encoding='utf-8')
        self.assertIn('E7gear/e7gear.github.io', notice)
        self.assertIn('fcbf1da259', notice)
        self.assertIn('Jaeones', notice)
        self.assertIn('2026-12-13', notice)
        self.assertIn('LICENSE', notice)
        self.assertIn(vendor.PERMISSION, notice)
        self.assertIn('만든이의 허락', notice)
        self.assertNotIn('프로젝트의 LICENSE는 이 폴더의 코드와 자료에 적용되지 않는다.', '')

    def test_what_an_earlier_vendoring_left_and_this_one_does_not_bring_is_removed(self):
        stale = [self.out / 'app' / 'gone.py', self.out / 'gone.txt', self.out / 'app' / 'data' / 'gone.json']
        for path in stale:
            path.write_text('stale', encoding='utf-8')
        vendor.take(self.bundle_file, self.out, {'repository': 'E7gear/e7gear.github.io', 'commit': 'fcbf1da259', 'deployed_at': '2026-12-13 04:06 UTC'})
        self.assertEqual([path.exists() for path in stale], [False, False, False])
        self.assertEqual((self.out / 'web_api.py').read_text(encoding='utf-8'), WEB_API)

    def test_a_bundle_that_is_not_the_sites_shape_is_refused(self):
        for broken in ({'files': {}}, {'schema_version': 2, 'files': {'web_api.py': ''}}, {'schema_version': 1, 'files': {'x.txt': ''}},
                       {'schema_version': 1, 'files': {'app/data/meta_targets.json': '{"heroes": "x"}'}}):
            with self.subTest(broken), self.assertRaises(vendor.VendorError):
                vendor.take(_write(self.root, 'bad.json', broken), self.root / 'elsewhere', {'repository': 'r'})


def _write(root, name, document):
    path = root / name
    path.write_text(json.dumps(document), encoding='utf-8')
    return path


class TheVendoredEngineInTheRepository(unittest.TestCase):
    """What the repository holds under e7gear/vendor is what provenance.json names — byte for byte, CRLF line endings
    included. (v0.3.15: the repository's `* text=auto` turned nineteen of the maker's files to LF in git's index the
    day they were first committed; the working copy kept the bytes, so nothing showed.)"""
    VENDOR = Path('resource-project/agent/eabmobile/e7gear/vendor')
    KEPT = re.compile(r'(?m)^\s*resource-project/agent/eabmobile/e7gear/vendor/\*\*\s+-text\s*$')

    def setUp(self):
        self.repo = Path(__file__).resolve().parents[1]
        self.vendor = self.repo / self.VENDOR
        self.provenance = json.loads((self.vendor / 'provenance.json').read_text(encoding='utf-8'))

    def test_every_file_is_what_the_provenance_names_and_nothing_else_is_there(self):
        for name, entry in self.provenance['files'].items():
            data = (self.vendor / name).read_bytes()
            self.assertEqual((entry['sha256'], entry['bytes']), (hashlib.sha256(data).hexdigest(), len(data)), name)
        held = sorted(str(path.relative_to(self.vendor)) for path in self.vendor.rglob('*') if path.is_file() and '__pycache__' not in path.parts)
        self.assertEqual(held, sorted([*self.provenance['files'], 'provenance.json', 'NOTICE.md']))

    def test_git_keeps_them_as_they_are(self):
        self.assertRegex((self.repo / '.gitattributes').read_text(encoding='utf-8'), self.KEPT)
        try:                                     # an exported copy without git has no index to ask
            listed = subprocess.run(['git', 'ls-files', '--eol', '-z', '--', str(self.VENDOR)], cwd=self.repo, capture_output=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            return
        fields = listed.split(b'\0')                                  # "i/<eol> w/<eol> attr/<attrs>\0<path>\0…"
        for info, path in zip(fields[0::2], fields[1::2]):
            index, tree = info.split()[:2]
            self.assertEqual(index[2:], tree[2:], path.decode())        # the index holds what the working copy holds


if __name__ == '__main__':
    unittest.main()
