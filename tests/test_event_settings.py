"""The event's settings: EAB's "이벤트" tab (gui.py _start_event_bot) as the host sends them. Standard library only."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'resource-project' / 'agent'))
from eabmobile.event.settings import EventSettings
from eabmobile.event.layout import event_config


class Defaults(unittest.TestCase):
    def test_eab_s_defaults(self):
        settings = EventSettings()
        self.assertEqual(settings, EventSettings(bag_check_minutes=5.0, auto_fever=True, auto_upgrade=True,
                                                 upgrade_retry_sells=3, auto_challenge=True, challenge_retry_upgrades=1))
        self.assertEqual(settings.bag_check_interval_sec, 300.0)

    def test_the_constants_that_are_not_options_are_eab_s(self):
        """EAB's event_config.json: what the runner waits and how often it retries. Not options in EAB's GUI."""
        config = event_config()
        self.assertEqual({key: config[key] for key in (
            'auto_fever', 'auto_upgrade', 'auto_challenge', 'bag_check_interval_sec', 'poll_interval_sec', 'fever_rest_backoff_sec',
            'fever_verify_timeout_sec', 'bag_transition_timeout_sec', 'upgrade_retry_sell_count', 'upgrade_effect_timeout_sec',
            'max_upgrades_per_visit', 'challenge_backoff_sec', 'challenge_start_timeout_sec', 'challenge_retry_upgrade_count',
            'mission_tap_count', 'mission_tap_interval_sec', 'max_consecutive_unknown', 'end_time')}, {
            'auto_fever': True, 'auto_upgrade': True, 'auto_challenge': True, 'bag_check_interval_sec': 300.0,
            'poll_interval_sec': 2.0, 'fever_rest_backoff_sec': 20.0, 'fever_verify_timeout_sec': 3.0,
            'bag_transition_timeout_sec': 5.0, 'upgrade_retry_sell_count': 3, 'upgrade_effect_timeout_sec': 3.5,
            'max_upgrades_per_visit': 30, 'challenge_backoff_sec': 15.0, 'challenge_start_timeout_sec': 10.0,
            'challenge_retry_upgrade_count': 1, 'mission_tap_count': 5, 'mission_tap_interval_sec': 0.5,
            'max_consecutive_unknown': 5, 'end_time': None})
        self.assertEqual((config['poll_interval_sec'], config['max_consecutive_unknown']), (2.0, 5))


class FromTheHost(unittest.TestCase):
    def test_the_numbers_come_as_strings_and_the_switches_as_words(self):
        settings = EventSettings.from_param({'bag_check_minutes': '2.5', 'upgrade_retry_sells': '0', 'challenge_retry_upgrades': '2',
                                             'auto_fever': 'No', 'auto_upgrade': False, 'auto_challenge': 'true'})
        self.assertEqual(settings, EventSettings(bag_check_minutes=2.5, upgrade_retry_sells=0, challenge_retry_upgrades=2,
                                                 auto_fever=False, auto_upgrade=False, auto_challenge=True))

    def test_nothing_sent_is_eab_s_defaults(self):
        self.assertEqual(EventSettings.from_param({}), EventSettings())
        self.assertEqual(EventSettings.from_param(None), EventSettings())

    def test_what_eab_s_dialog_would_refuse_is_refused_before_anything_is_pressed(self):
        for data in ({'bag_check_minutes': '0'}, {'bag_check_minutes': '-1'}, {'bag_check_minutes': '다섯'}, {'bag_check_minutes': ''},
                     {'bag_check_minutes': 'nan'}, {'bag_check_minutes': 'inf'}, {'bag_check_minutes': True},
                     {'upgrade_retry_sells': '-1'}, {'upgrade_retry_sells': '1.5'}, {'upgrade_retry_sells': 'a'},
                     {'upgrade_retry_sells': '1000'}, {'challenge_retry_upgrades': '-2'}, {'challenge_retry_upgrades': True},
                     {'auto_fever': 'maybe'}, {'auto_fever': 1}, {'auto_challenge': None}, {'unknown': 1}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                EventSettings.from_param(data)

    def test_a_minute_may_be_a_fraction_but_not_infinite(self):
        self.assertEqual(EventSettings.from_param({'bag_check_minutes': '0.5'}).bag_check_interval_sec, 30.0)
        self.assertEqual(EventSettings(bag_check_minutes=0.25).bag_check_interval_sec, 15.0)
        for value in (float('inf'), float('nan'), 0, -0.0, True, '5'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                EventSettings(bag_check_minutes=value)

    def test_the_journal_gets_them_as_a_dict(self):
        self.assertEqual(EventSettings(upgrade_retry_sells=0).as_dict(), EventSettings().as_dict() | {'upgrade_retry_sells': 0})


if __name__ == '__main__':
    unittest.main()
