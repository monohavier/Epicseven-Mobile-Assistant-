"""README.md is what a visitor to the GitHub repository reads first (v0.2.14): what the app is and that it spends
real money, how to install it in the two steps the user named, where to start each script, how to build, and the
projects it stands on, linked. It no longer calls the real device untested: the user has tested every script there."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / 'README.md').read_text(encoding='utf-8')


class Readme(unittest.TestCase):
    def lines(self):
        return [line for line in README.splitlines()]

    def test_installation_is_shizuku_first_then_the_apk_with_install_with_option(self):
        lines = self.lines()
        first = [i for i, line in enumerate(lines) if line.startswith('1.') and 'Shizuku' in line]
        second = [i for i, line in enumerate(lines) if line.startswith('2.') and 'Install with Option' in line]
        self.assertEqual((len(first), len(second)), (1, 1), (first, second))
        self.assertLess(first[0], second[0])
        self.assertTrue(any('https://github.com/RikkaApps/Shizuku' in line for line in lines))

    def test_it_says_the_scripts_were_tested_on_a_real_device_and_no_longer_the_opposite(self):
        self.assertIn('실기기', README)
        for stale in ('아직 실기기에서 검증하지 않았', '실험 단계입니다', '실제 기기에서의 동작은 아직 검증 중'):
            self.assertNotIn(stale, README)

    def test_the_projects_it_stands_on_are_linked(self):
        for url in ('https://github.com/pelierze/EAB',
                    'https://github.com/MaaAssistantArknights/MaaFramework',
                    'https://github.com/Aliothmoon/MaaFwApp'):
            self.assertIn(url, README)

    def test_it_names_both_apks_and_the_release_build(self):
        self.assertIn('app-release.apk', README)
        self.assertIn('app-debug.apk', README)
        self.assertIn('build_android.sh --release', README)

    def test_every_script_says_where_it_must_be_started(self):
        """The secret shop walks in by itself; the penguin run and the exploration are started on screens the
        player opens (v0.2.13: the exploration's start screen)."""
        self.assertIn('펭귄 둥지', README)
        self.assertIn('탐사 시작 화면', README)


if __name__ == '__main__':
    unittest.main()
