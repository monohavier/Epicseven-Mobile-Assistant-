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

    def test_the_secret_shop_says_how_to_get_by_a_misread_header(self):
        """v0.2.19. The balances are read from the shop's header by default; the README says that the reading can be
        switched off and the limits typed instead."""
        row=[line for line in self.lines() if line.startswith('| **비밀상점 자동 구매**')][0]
        self.assertIn('잔액 자동 인식',row)
        self.assertTrue(any(line.startswith('- ') and '잔액 자동 인식' in line and '직접' in line for line in self.lines()))

    def test_the_exploration_row_says_the_options_open_first_and_what_it_needs(self):
        """v0.2.21. One exploration script (the quick ways are its), four scripts tested on a real device; its row says
        that 실행 opens the options first and where to press, and a line says the heroes chosen must be in the game's
        recruitment list."""
        rows = [line for line in self.lines() if line.startswith('| **')]
        self.assertEqual([row.split('|')[1].strip().strip('*') for row in rows],
                         ['게임 실행', '비밀상점 자동 구매', '펭귄런', '차원탐사', '이벤트 (아르티나 키우기)'])   # the event since v0.3.10
        row = rows[3]
        self.assertIn('탐사 시작', row); self.assertIn('11개', row); self.assertIn('옵션 창이 먼저', row)
        self.assertTrue(any(line.startswith('- ') and '모집 목록' in line and '탐사 시작' in line for line in self.lines()))
        self.assertIn('다섯 스크립트 가운데 넷은 **실기기에서 테스트했습니다**', README)
        self.assertNotIn('차원탐사v2', README)

    def test_the_event_row_says_where_it_starts_and_that_no_device_has_seen_it_yet(self):
        """v0.3.10: EAB v1.8's event bot, ported from EAB's own screens and tests. Its row says where to start it and
        what can be chosen; a line says it is not verified on a real device and that it ends with the event."""
        row = [line for line in self.lines() if line.startswith('| **이벤트 (아르티나 키우기)**')][0]
        for word in ('미니게임 메인 화면', '가방 확인 주기', '피버 자동 사용', '자동 업그레이드', '자동 도전하기'):
            self.assertIn(word, row)
        self.assertTrue(any(line.startswith('- ') and '**이벤트**' in line and '실패로 끝나' in line for line in self.lines()))
        self.assertIn('이벤트(아르티나 키우기)만 아직 실기기에서 확인하지 못했습니다', README)

    def test_the_tabs_are_home_tasks_gear_and_settings_and_the_gear_tab_is_described(self):
        """v0.3.10 (user: "에픽코치 탭을 일단 없애고 … 장비 옵티마이저 기능을 그냥 넣으려고해"). The EpicCoach tab is
        out, the gear optimizer's is in: how a box comes in, what comes out, and that Fribbels gave the file format
        and the game's numbers only."""
        self.assertIn('앱은 **홈·작업·장비·설정** 네 탭', README)
        self.assertNotIn('**홈·작업·에픽코치·설정**', README)
        self.assertIn('**에픽코치 탭은 빼 두었습니다**', README)
        self.assertFalse(any(line.startswith('**에픽코치 탭') for line in self.lines()))
        gear = [line for line in self.lines() if line.startswith('**장비 탭 (v0.3.10).**')]
        self.assertEqual(len(gear), 1)
        for word in ('Fribbels', 'gear.txt', '직접 입력', '딜러·브루저·탱커·서포터·속도', '10·25·50개', '필수 4세트', '다른 영웅이 착용 중인 장비', '패킷도 읽지 않습니다', '라이선스가 없어'):
            self.assertIn(word, gear[0], word)
        self.assertTrue(any(line.startswith('- ') and '**장비 탭**' in line and '**최적화**' in line for line in self.lines()))


class License(unittest.TestCase):
    """The license check of 2026-11-29: EAB is GPL-3.0-only, MaaFramework LGPL-3.0, the host MaaFwApp AGPL-3.0. The
    APK is built on the host, so the whole of it goes out under the host's license; the parts derived from EAB keep
    EAB's, which AGPLv3 work may include."""

    def test_the_whole_app_is_agpl_like_its_host_and_the_eab_parts_keep_their_license(self):
        section = README[README.index('## 라이선스'):]
        self.assertIn('AGPL-3.0', section)
        self.assertIn('LGPL-3.0', section)
        self.assertIn('GPL-3.0', section)   # the parts from EAB
        self.assertIn('`resource-project/LICENSE`', section)
        root = (ROOT / 'LICENSE').read_text(encoding='utf-8')
        self.assertTrue(root.lstrip().startswith('GNU AFFERO GENERAL PUBLIC LICENSE'), root[:60])
        self.assertIn('Version 3, 19 November 2007', root)
        self.assertNotIn('GNU GENERAL PUBLIC LICENSE\n', root)   # not the plain GPL any more
        eab = (ROOT / 'resource-project' / 'LICENSE').read_text(encoding='utf-8')
        self.assertTrue(eab.lstrip().startswith('GNU GENERAL PUBLIC LICENSE'), eab[:60])


if __name__ == '__main__':
    unittest.main()
