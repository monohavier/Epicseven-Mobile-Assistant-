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

    def test_the_event_says_that_a_screen_it_cannot_name_is_waited_for_once_the_minigame_was_seen(self):
        """v0.3.11 (user: "절대 멈추지 않게 작업하고"). EAB ends the run at the sixth look at a screen it cannot name; here,
        once the minigame has been seen, nothing is pressed and the run waits up to three minutes for it to come back."""
        self.assertTrue(any(line.startswith('- ') and '**이벤트**' in line and '3분까지 기다렸다' in line and '아무것도 누르지 않고' in line
                            for line in self.lines()))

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

    def test_the_gear_tab_says_its_file_goes_into_the_e7gear_sites_batch_judgment_and_that_it_only_judges(self):
        """v0.3.11 (user: "… 이게 자동으로 장비 처분하는 깃허브거든? 이 코드도 추가하자"). Its site's "옵티마이저 파일로 일괄
        판별" takes what 내보내기 writes, and the README says so, that the site judges and does not sell in the game, and
        that a gear typed in takes the main option its slot gives."""
        gear = [line for line in self.lines() if line.startswith('**장비 탭 (v0.3.10).**')][0]
        for word in ('e7gear', '옵티마이저 파일로 일괄 판별', '게임에서 파는 것은 아니다', '주 옵션만 고를 수 있습니다'):
            self.assertIn(word, gear, word)

    def test_the_gear_tab_says_the_box_is_judged_in_the_app_by_e7gears_engine_with_its_makers_permission(self):
        """v0.3.12 (user: "이 코드도 추가하자"; of the permission, when asked: "만든이가 포팅해달라고 부탁해서 하고있는건데"). The
        engine is in the app by its maker's permission, changed in no letter. The README says what is judged and how it is
        split, that a lock or a wearer keeps a gear out of disposal, what was compared with the site, that the game is
        neither looked at nor touched, that the day's answer is given back and a stopped judgment goes on, and where the
        permission and the missing license file are written. What was said until v0.3.11 — that none of it is here — is gone."""
        judged = [line for line in self.lines() if line.startswith('**일괄 판별 (v0.3.12).**')]
        self.assertEqual(1, len(judged))
        for word in ('보유 장비 일괄 판별', '85레벨 이상', '20,000개', '일괄 판별 시작', '보관할 장비·점수 미달 장비·처분할 장비',
                     '잠금했거나 착용 중인 장비는 처분 목록에 들지 않습니다', '455·24·121', '이어서 판별', '게임 화면을 보지도 건드리지도 않습니다',
                     '만든이의 허락', '한 글자도 바꾸지 않고', '라이선스 파일이 없어', '`docs/UPSTREAM.md`', '`NOTICE.md`', '가져오지 않았습니다'):
            self.assertIn(word, judged[0], word)
        self.assertNotIn('e7gear에도 라이선스가 없어 코드와 자료는 가져오지 않았습니다', README)
        self.assertIn('현재 버전 v0.3.16.', README)
        # v0.3.13: what is said when the tab opens on a judgment that ended while it was closed, and of a results file torn inside a letter
        for word in ('다시 열면 멈춘 곳과 그 이유를 말해 줍니다(v0.3.13)', '글자 가운데 끊긴 채 남아도', '이어서 판별합니다'):
            self.assertIn(word, judged[0], word)
        self.assertTrue(any(line.startswith('- ') and '**장비 탭**' in line and '**일괄 판별 시작**' in line for line in self.lines()))

    def test_the_extraction_says_what_it_reads_sends_and_needs_and_that_the_real_server_is_untested(self):
        """v0.3.14: EAB's gear extraction, on the owner's word ("아냐 패킷방식을 원해"). Reading alone, the consent, the
        connection only the game goes through, EAB's server and that its maker has not been asked yet."""
        extracted = [line for line in self.lines() if line.startswith('**장비 추출 (v0.3.14).**')]
        self.assertEqual(1, len(extracted))
        for word in ('장비 추출 시작', '읽기만', '바꾸지 않고 조작하지도 않습니다', '동의 창', 'VPN 연결 요청', '게임 앱만 지나갑니다', '2분까지 기다리', '5분을 기록',
                     '끝내기', 'https://gear.dpadpa.com', '보관함에 합치기', '기기 초기화', 'GPL-3.0', '만든이의 허락은 아직 없습니다', '가짜 서버로만',
                     '진짜 게임·진짜 서버로는 아직 확인하지 못했습니다'):
            self.assertIn(word, extracted[0], word)
        upstream = (ROOT / 'docs' / 'UPSTREAM.md').read_text(encoding='utf-8')
        self.assertIn('EAB v1.9.2', upstream)  # the tables are taken from that revision, as data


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

    def test_the_e7gear_engine_is_said_to_be_its_makers_and_to_be_in_by_permission(self):
        """v0.3.12: the engine has no license file of its own, so the README says whose it is, that this project's license
        does not reach it, that it is in by its maker's permission, and where that is written down."""
        section = README[README.index('## 라이선스'):]
        for word in ('e7gear 판별 엔진', '저작권이 만든이 Jaeones에게 있다', '라이선스 파일이 없고', '적용되지 않는다', '만든이의 허락으로 넣었고', '`NOTICE.md`'):
            self.assertIn(word, section, word)


if __name__ == '__main__':
    unittest.main()
