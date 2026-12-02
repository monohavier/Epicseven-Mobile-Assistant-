"""The exploration flows on EAB's real screens, with the real observer and the real OCR: the shop's one purchase
(the only place a currency is spent), the node handlers replayed frame by frame, and the rounds. The screens are
EAB's own (images/chaos/node_progression/raw of a checkout named by EAB_CHECKOUT); the expectations are EAB's tests
(tests/test_chaos_shop.py, test_chaos_nodes.py, test_chaos_clear_repeat.py, test_exploration_event_result_animation.py).
Without EAB_CHECKOUT these skip."""
import json, os, random, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'/'maaengine')); sys.path.insert(0,str(ROOT/'tests')); sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
CHECKOUT=os.environ.get('EAB_CHECKOUT')
try:
    import numpy as np
    from PIL import Image
    from harness import Engine, background
    from test_node_flow import FakeClock, FakeDevice, later, returns, run_flow
    from eabmobile.exploration.errors import RecognitionTimeout
    from eabmobile.exploration.flow import FlowRunner
    from eabmobile.exploration.progression import NodeProgression
    from eabmobile.exploration.runner import ExplorationRunner
    from eabmobile.exploration.settings import ExplorationSettings
    from eabmobile.journal import Journal, TxStatus
    from eabmobile.maa.exploration_perception import NodePerception, RecruitmentPerception
    from eabmobile.maa.ocr import MaaOcr
    WHY=None
except ImportError as exc:
    np=None; WHY=str(exc)
if WHY is None and not (CHECKOUT and (Path(CHECKOUT)/'images/chaos/node_progression/raw').is_dir()):
    WHY='set EAB_CHECKOUT to a checkout of pelierze/EAB (its screens are the replay)'

RAW=Path(CHECKOUT)/'images/chaos/node_progression/raw' if CHECKOUT and WHY is None else None


def bgr(path):
    with Image.open(path) as image:
        return np.ascontiguousarray(np.asarray(image.convert('RGB'))[...,::-1])


class ReplayOver(BaseException):
    """The replay has shown its last frame: nothing after it is of interest (EAB's max_nodes knob)."""


class Replay:
    """EAB's replays: a list of frames, each tap moves to the next one. `play` runs one flow to its end or until
    the frames run out. Taps are recorded as the boxes the bot tapped, and `transactions` reads the journal."""
    matcher = None   # a NativeMatcher when a test plays the replays through MaaFramework's own matcher (test_native_engine)
    quick = None     # True when a test plays them the way of the script 차원탐사v2 (test_native_engine)
    hint = None      # True when a test plays them with the v2 observer's hint (test_native_engine)

    def __init__(self, frames, buy=True, max_nodes=None, boss_count=None, **overrides):
        """`overrides` change the node layout for this replay, as EAB's tests do before a replay."""
        self.frames=frames; self.index=0; self.taps=[]; self.max_nodes=max_nodes
        self.engine=Engine(background())
        ocr=MaaOcr(lambda kind,param,image: self.engine.tasker.post_recognition(kind,param,image).wait().get().nodes[0].recognition)
        self.see=NodePerception(ocr=ocr,matcher=type(self).matcher,quick=type(self).quick,hint=type(self).hint)
        if boss_count is not None:
            self.see.summary_boss_count=lambda screen: boss_count
        self.party=RecruitmentPerception(hero_ids=['shadow_rose','wukong','destina','jenua'])
        layout=json.loads((ROOT/'resource-project/agent/eabmobile/exploration/data/node_layout.json').read_text(encoding='utf-8'))
        config={**layout,'poll_seconds':0,**overrides}
        # Two seconds a reading: a 30 s recognition window is a handful of looks, as it is for EAB in real time.
        # Time passes in steps of an eighth of a recognition window: a wait looks a few times before it gives up,
        # as it does for EAB in real time, without thousands of looks on a timeout path.
        self.device=FakeDevice(); self.clock=FakeClock(min(2.0,config['timeout_seconds']/8))
        self.journal=Journal(Path(tempfile.mkdtemp())/'journal.jsonl')
        self.runner=ExplorationRunner(ExplorationSettings(buy_investment=buy),self.device,self.see,self.party,self.journal,self.clock,
                                      node_config=config,rng=random.Random(7))
        self.runner._new_round(); self.bot=self.runner.nodes
        self.runner._capture_image=self.capture
        self.runner._tap=self.tap
        self.runner.reads=0
        guard=self.runner._guard
        self.runner._guard=lambda: (ReplayOver() if max_nodes is not None and self.runner.status.stats.nodes>=max_nodes else guard())
    def capture(self):
        image=self.frames[min(self.index,len(self.frames)-1)]
        self.runner._shot(image)   # as a real capture would, so that a wait may reuse it
        return image
    def tap(self,bounds,config,again=None):
        if self.index>=len(self.frames)-1: raise ReplayOver()
        self.taps.append(tuple(bounds)); self.index+=1
        yield from ()
    def play(self,flow):
        try:
            return run_flow(flow)
        except ReplayOver:
            return 'replay over'
    def transactions(self):
        return [dict(record) for record in self.journal._transactions().values()]


@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class ShopPurchase(unittest.TestCase):
    """EAB test_chaos_shop.py: the Future Investment, the one purchase of a run."""
    def setUp(self):
        self.replay=None
    def replay_of(self,*names,buy=True):
        """`name.png` under EAB's raw/ directory (the shop's own screens under raw/shop/)."""
        self.replay=Replay([bgr(RAW/f'{name}.png') for name in names],buy=buy)
        return self.replay
    def test_the_offer_on_real_shop_screens(self):
        replay=self.replay_of('shop/shop_full'); see=replay.see
        for name,balance in (('shop/shop_full',464),('shop/future_investment_available',223)):
            self.assertEqual(see.shop_investment_offer(bgr(RAW/f'{name}.png'))[:3],('buy',50,balance),name)
        self.assertEqual(see.shop_investment_offer(bgr(RAW/'shop/future_investment_purchased.png')),('skip',))
    def test_a_short_balance_or_a_blocked_target_skips(self):
        see=self.replay_of('shop/future_investment_available').see; frame=bgr(RAW/'shop/future_investment_available.png')
        real,prices=see.shop_number,iter([50,49])
        see.shop_number=lambda screen,region: next(prices)
        self.assertEqual(see.shop_investment_offer(frame),('skip',))
        see.shop_number=real
        see.forbidden=lambda screen: [('blocked',(425,160,50,50))]
        self.assertEqual(see.shop_investment_offer(frame),('skip',))
    def test_a_red_price_or_the_notice_skips_without_reading_a_number(self):
        see=self.replay_of('shop/shop_not_enough').see
        for name in ('shop/shop_not_enough','shop/shop_not_enough_message'):
            with self.subTest(name=name):
                def forbidden_number(screen,region): raise AssertionError('no number is read on a red price')
                real,see.shop_number=see.shop_number,forbidden_number
                self.assertEqual(see.shop_investment_offer(bgr(RAW/f'{name}.png')),('skip',))
                see.shop_number=real
    def test_the_full_purchase_and_exit_replay(self):
        replay=self.replay_of('shop/future_investment_available','shop/future_investment_confirm','shop/future_investment_purchased','shop_exit_confirm_live','boss_map_live')
        replay.play(replay.bot.shop())
        self.assertEqual((len(replay.taps),replay.runner.status.stats.shop_purchases,replay.runner.status.stats.nodes),(4,1,1))
        confirmed=[t for t in replay.transactions() if t['status']=='confirmed']
        self.assertEqual([(t['item'],t['detail']) for t in confirmed],[('future_investment','파편 50')])
    def test_a_confirmation_of_the_wrong_item_is_cancelled(self):
        wrong=bgr(RAW/'shop/future_investment_confirm.png'); wrong[310:395,500:755]=0
        replay=Replay([bgr(RAW/'shop/future_investment_available.png'),wrong,bgr(RAW/'shop/future_investment_available.png')])
        replay.play(replay.bot.purchase_future_investment())
        self.assertEqual(replay.taps[-1],tuple(replay.see.find(wrong,'shop_purchase_cancel')))
        self.assertEqual(replay.runner.status.stats.shop_purchases,0); self.assertEqual(replay.transactions(),[])
    def test_a_reward_popup_is_closed_before_the_purchase_is_verified_and_the_shop_left(self):
        frames=[bgr(RAW/'shop/future_investment_available.png'),bgr(RAW/'shop/future_investment_confirm.png'),bgr(RAW/'event_loot_popup_live.png'),
                bgr(RAW/'shop/future_investment_purchased.png'),bgr(RAW/'shop_exit_confirm_live.png'),bgr(RAW/'boss_map_live.png')]
        replay=Replay(frames); replay.play(replay.bot.shop())
        self.assertEqual(len(replay.taps),5)
        self.assertEqual(replay.taps[2],tuple(replay.see.find(frames[2],'event_loot_close')))
        self.assertEqual(replay.taps.count(tuple(replay.see.find(frames[1],'shop_purchase_button'))),1)
        self.assertEqual((replay.runner.status.stats.shop_purchases,replay.runner.status.stats.nodes),(1,1))
    def test_an_unacknowledged_purchase_is_never_repeated_and_stays_uncertain(self):
        """EAB test_popup_close_does_not_replace_currency_deduction_verification, with the journal the port adds:
        the spend is on disk before the confirming tap, and it ends uncertain, never confirmed, never repeated."""
        frames=[bgr(RAW/'shop/future_investment_available.png'),bgr(RAW/'shop/future_investment_confirm.png'),bgr(RAW/'event_loot_popup_live.png'),
                bgr(RAW/'shop/future_investment_purchased.png')]
        frames[-1][18:50,922:978]=frames[0][18:50,922:978]   # the balance did not change
        replay=Replay(frames)
        pending=[]
        real_tap=replay.runner._tap
        def tap(bounds,config,again=None):
            if replay.taps.__len__()==1: pending.append(replay.transactions())   # what the journal holds as the confirm is sent
            yield from real_tap(bounds,config,again=again)
        replay.runner._tap=tap
        from eabmobile.exploration.errors import RecognitionTimeout
        with self.assertRaisesRegex(RecognitionTimeout,'구매 재입력 없이 중지'): replay.play(replay.bot.purchase_future_investment())
        self.assertEqual((len(replay.taps),replay.runner.status.stats.shop_purchases),(3,0))
        self.assertEqual([t['status'] for t in replay.transactions()],['uncertain'])
        self.assertEqual(replay.runner.status.stats.uncertain,1)
    def test_an_insufficient_notice_after_the_input_never_retries_the_purchase(self):
        for after_confirm in (False,True):
            with self.subTest(after_confirm=after_confirm):
                names=['shop/future_investment_available']+(['shop/future_investment_confirm'] if after_confirm else [])+['shop/shop_not_enough_message']
                replay=Replay([bgr(RAW/'shop'/f'{n.split("/")[-1]}.png') for n in names])
                replay.play(replay.bot.purchase_future_investment())
                # Nothing can be spent by opening a confirmation; once the game says "not enough", the record ends rejected.
                self.assertEqual(replay.index,2 if after_confirm else 1)
                self.assertEqual(replay.runner.status.stats.shop_purchases,0)
                self.assertEqual([(t['item'],t['status']) for t in replay.transactions()],[] if not after_confirm else [('future_investment','rejected')])
    def test_an_unverified_digit_change_or_an_open_dialog_never_replays_the_purchase(self):
        from eabmobile.exploration.errors import RecognitionTimeout
        for situation in ('unchanged','background_only','small_noise','hidden_digits','dialog_open','transient','drifting'):
            with self.subTest(situation=situation):
                available=bgr(RAW/'shop/future_investment_available.png'); confirm=bgr(RAW/'shop/future_investment_confirm.png')
                replay=Replay([available,confirm,bgr(RAW/'shop/future_investment_purchased_local_live.png')]); captures=[0]
                purchased=replay.frames[2]; after=purchased.copy()
                if situation in ('unchanged','background_only','small_noise'): after[18:50,922:978]=available[18:50,922:978]
                if situation=='background_only':
                    roi=after[18:50,922:978]; roi[~replay.see.shop_currency_mask(available)]=(140,30,140)
                elif situation=='small_noise': after[19,923:926]=255
                elif situation=='hidden_digits': after[18:50,922:978]=0
                elif situation=='dialog_open': after=confirm
                drift=purchased.copy(); drift[18:50,922:978]=np.roll(drift[18:50,922:978],3,axis=1)
                def capture():
                    if replay.index<2: return [available,confirm][replay.index]
                    captures[0]+=1
                    if situation=='transient': return after if captures[0]==1 else available
                    if situation=='drifting': return after if captures[0]%2 else drift
                    return after
                replay.runner._capture_image=capture
                config=dict(replay.bot.config,timeout_seconds=1.5,recognition_attempts=1)
                real_wait=replay.bot._wait
                def bounded_wait(phase,predicate):
                    if phase!='미래 투자 상점 복귀·숫자 표시 변화 확인':
                        return (yield from real_wait(phase,predicate))
                    replay.bot.config,restore=config,replay.bot.config   # EAB patches the layout for this one wait
                    try: return (yield from real_wait(phase,predicate))
                    finally: replay.bot.config=restore
                replay.bot._wait=bounded_wait
                with self.assertRaisesRegex(RecognitionTimeout,'구매 재입력 없이 중지'): replay.play(replay.bot.purchase_future_investment())
                self.assertEqual((len(replay.taps),replay.runner.status.stats.shop_purchases),(2,0))
                self.assertEqual([t['status'] for t in replay.transactions()],['uncertain'])


@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class NodeReplays(unittest.TestCase):
    """EAB's replays of the node stage through NodeProgressionBot.run()."""
    def replay_of(self,*names,buy=False,max_nodes=1):
        return Replay([bgr(RAW/f'{name}.png') for name in names],buy=buy,max_nodes=max_nodes)
    def test_waits_that_follow_one_another_use_the_looks_already_made(self):
        """v0.2.12: a wait that begins right after another ended, with no input in between, judges the two looks the
        other made (poll apart) and takes one fresh look instead of two new ones poll apart. Same taps, fewer looks."""
        def play(reuse):
            replay=self.replay_of('event_loot_popup_live','map_after_rest_live')
            replay.bot.config['poll_seconds']=0.5; replay.runner.clock=FakeClock(0)
            if not reuse: replay.runner._reused_looks=lambda phase,predicate,config:(None,0)
            shown=[]; real=replay.runner._capture_image   # the harness's own feed of frames
            def look(): shown.append(1); return real()
            replay.runner._capture_image=look; replay.play(replay.bot.run())
            return replay.taps,len(shown),replay.runner.reused
        plain,plain_shows,_=play(False); quick,quick_shows,reused=play(True)
        self.assertEqual(quick,plain); self.assertLess(quick_shows,plain_shows); self.assertGreaterEqual(reused,2)
    def test_the_shop_interior_is_left_with_one_input(self):
        """EAB test_shop_real_screen_replay_returns_to_map_with_one_exit_input."""
        replay=self.replay_of('shop/shop_full','map_after_rest_live')
        replay.play(replay.bot.run())
        self.assertEqual(replay.taps,[(1057,646,60,27)])
    def test_the_shop_exit_confirmation_leaves_without_a_purchase(self):
        replay=self.replay_of('shop_animated_npc_live','shop_exit_confirm_live','map_after_rest_live')
        replay.play(replay.bot.run())
        self.assertEqual(len(replay.taps),2); self.assertEqual(replay.taps[0],(1057,646,60,27))
        self.assertEqual(replay.taps[1],tuple(replay.see.find(replay.frames[1],'story_confirm')))
    def test_a_defeat_closes_the_results_and_names_the_round_failed(self):
        replay=self.replay_of('battle_defeat_live','expedition_summary_live','entry_after_defeat_live',max_nodes=None)
        replay.play(replay.bot.run())
        self.assertEqual((replay.bot.status,replay.runner.status.stats.outcome,replay.runner.status.stats.nodes,len(replay.taps)),('round_failed','defeat',0,2))
    def test_a_clear_summary_closes_and_names_the_round_cleared(self):
        replay=self.replay_of('expedition_clear_summary_live','entry_after_defeat_live',max_nodes=None)
        replay.runner.status.stats.outcome='victory'
        replay.play(replay.bot.run())
        self.assertEqual((replay.bot.status,replay.runner.status.stats.outcome,len(replay.taps)),('round_cleared','victory',1))
    def test_an_incomplete_summary_is_closed_without_counting_a_clear(self):
        for bosses in (0,1,2):
            with self.subTest(bosses=bosses):
                replay=Replay([bgr(RAW/'expedition_summary_live.png'),bgr(RAW/'entry_after_defeat_live.png')],boss_count=bosses)
                replay.play(replay.bot.run())
                self.assertEqual((replay.bot.status,replay.runner.status.stats.outcome,replay.runner.status.stats.summary_boss_count),
                                 ('round_failed','incomplete',bosses))
                self.assertEqual(len(replay.taps),1)
    def test_the_summary_from_a_final_boss_exits_the_battle_and_clears(self):
        """EAB test_reported_clear_summary_exits_battle_and_counts_clear: the final boss skips the victory page."""
        replay=self.replay_of('expedition_clear_summary_live','entry_after_defeat_live',max_nodes=None)
        replay.play(replay.bot.battle()); self.assertEqual(replay.runner.status.stats.outcome,'victory')
        replay.play(replay.bot.run())
        self.assertEqual((replay.bot.status,replay.runner.status.stats.summary_boss_count,len(replay.taps)),('round_cleared',3,1))
    def test_a_battle_rank_reward_is_claimed_before_continue(self):
        """EAB test_battle_rank_reward_is_claimed_before_continue: the rank reward first, whatever follows."""
        frame=bgr(RAW/'battle/victory_rank_reward_live.png')
        self.assertEqual(NodePerception().classify(frame),'victory'); self.assertIsNotNone(NodePerception().find(frame,'battle_rank_reward'))
        for context in (False,True):
            for following in ('victory','loot','rank_reward','recruit_reward','unknown_event_result','levelup','map'):
                with self.subTest(context=context,following=following):
                    replay=Replay([frame]); bot=replay.bot; bot.event_context=context
                    bot._guarded_tap=Mock(side_effect=returns(None)); bot.rankup=Mock(side_effect=returns('rank_result'))
                    bot._state=later('rank_menu',following)
                    self.assertEqual(replay.play(bot.victory()),following)
                    bot.rankup.assert_called_once_with()
                    bot._guarded_tap.assert_called_once_with('전투 보상 영웅 랭크업 열기','victory','battle_rank_reward')
    def test_an_event_battle_victory_and_result_count_one_node(self):
        names=['event_magic_circle_live','battle_setup_live','battle/auto_off_live','battle/victory_live','event_magic_result_live','map_after_rest_live']
        replay=self.replay_of(*names)
        def skip_battle(): replay.index=3; return None
        replay.bot.battle=lambda: returns(skip_battle())()
        replay.play(replay.bot.run())
        self.assertEqual((replay.runner.status.stats.nodes,len(replay.taps)),(1,4))
    def test_an_event_loot_popup_is_closed_and_the_node_advanced(self):
        replay=self.replay_of('event_loot_popup_live','map_after_rest_live')
        replay.play(replay.bot.run())
        self.assertEqual((replay.runner.status.stats.nodes,len(replay.taps)),(1,1))
    def test_event_result_pages_turn_without_reselecting_rewards(self):
        replay=self.replay_of('event_mushroom_result_live','event_mushroom_end_live','map_after_rest_live')
        replay.play(replay.bot.run())
        self.assertEqual((replay.runner.status.stats.nodes,len(replay.taps)),(1,2))
    def test_supply_claims_the_loot_and_leaves_to_the_map(self):
        replay=self.replay_of('supply_menu_live','loot_cards_live','supply_done_live','map_after_rest_live')
        def claim(): replay.index=2; return 'supply'
        replay.bot.loot=lambda: returns(claim())()
        replay.bot._verified_noncombat_node='supply'
        replay.play(replay.bot.supply())
        self.assertEqual((replay.runner.status.stats.nodes,replay.taps),(1,[(905,368,330,94),(938,628,300,64)]))
    def test_an_unclaimed_loot_popup_on_leaving_is_confirmed(self):
        replay=self.replay_of('supply_done_live','shop_exit_confirm_live','map_after_rest_live')
        replay.bot._verified_noncombat_node='supply'
        replay.play(replay.bot.supply())
        self.assertEqual(replay.runner.status.stats.nodes,1)
        self.assertEqual(replay.taps,[(938,628,300,64),tuple(replay.see.find(replay.frames[1],'story_confirm'))])
    def test_an_unclaimed_popup_at_entry_is_cancelled_to_claim_the_loot(self):
        replay=self.replay_of('shop_exit_confirm_live','supply_menu_live','loot_cards_live','supply_done_live','map_after_rest_live')
        def claim(): replay.index=3; return 'supply'
        replay.bot.loot=lambda: returns(claim())()
        replay.bot._verified_noncombat_node='supply'
        replay.play(replay.bot.supply())
        self.assertEqual(replay.runner.status.stats.nodes,1)
        self.assertEqual(replay.taps,[tuple(replay.see.find(replay.frames[0],'story_cancel')),(905,368,330,94),(938,628,300,64)])


TARGET=(350,400,290,80)   # the fourth hero row of the event's hero list

@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class EventHeroMenu(unittest.TestCase):
    """EAB test_chaos_hero_departure.py: the event's hero picker, told by class icons, rank marks and a gold border."""
    def setUp(self):
        self.screen=bgr(RAW/'event_hero_departure_local_live.png')
        self.active=bgr(RAW/'rest_wukong_selected_live.png')
        self.popup=bgr(RAW/'story/Screenshot_2026.09.24_13.49.26.082.png')
        self.map=bgr(RAW/'map_after_rest_live.png')
        self.replay=self.make([]); self.bot=self.replay.bot; self.see=self.replay.see
        self.bot.event_context=True; self.bot._verified_noncombat_node='event'
    def make(self,frames):
        replay=Replay(frames,stable_frames=2,timeout_seconds=2,recognition_attempts=1)
        replay.bot.event_context=True; replay.bot._verified_noncombat_node='event'
        return replay
    def selected(self,row=3,active=True):
        """EAB's synthetic selection: a gold border on the row, and the action frame copied from a real enabled
        rank-up button (an enabled departure capture does not exist)."""
        screen=self.screen.copy(); y=85+row*105
        screen[y-3:y,375:620]=(20,180,220); screen[y+81:y+84,375:620]=(20,180,220); screen[y+10:y+70,343:346]=(20,180,220)
        if active: screen[628:692,938:1238]=self.active[628:692,938:1238]
        return screen
    def recording(self,frames,captures=None):
        """The frames advance on taps (`captures`, if given, decides what each capture shows); taps are recorded."""
        replay=self.make(frames); taps=[]
        replay.runner._capture_image=(lambda: captures.pop(0)) if captures else replay.capture
        def tap(bounds,config,again=None):
            taps.append(tuple(bounds)); replay.index+=1
            yield from ()
        replay.runner._tap=tap
        return replay,taps
    def choose(self,replay,*targets):
        """random.choice returns the given targets in turn."""
        queue=list(targets); replay.bot.rng=SimpleNamespace(choice=lambda cards: queue.pop(0))
    def test_departure_and_rankup_are_the_same_menu_only_in_an_event(self):
        for name in ('event_hero_departure_local_live.png','rest_rank_menu_live.png'):
            screen=bgr(RAW/name)
            self.assertEqual(self.bot.classify(screen),'event_hero_menu',name)
            self.assertEqual(self.see.event_hero_candidates(screen),[(350,y,290,80) for y in (85,190,295,400)],name)
        self.bot.event_context=False
        self.assertEqual(self.bot.classify(bgr(RAW/'rest_rank_menu_live.png')),'rank_menu')
    def test_titles_names_and_action_words_are_not_inputs(self):
        screen=self.selected(); screen[12:55,60:300]=0
        for y in (85,190,295,400): screen[y+15:y+45,400:505]=0
        screen[634:686,956:1220]=0
        self.see.ocr=None   # no reader: any number read would fail
        self.assertEqual(self.bot.classify(screen),'event_hero_menu')
        portrait=screen[406:471,510:630].copy()
        self.assertEqual(self.see.event_hero_selected(screen,TARGET,portrait)[0],'active')
    def test_each_row_needs_its_class_icon_and_rank_mark(self):
        for x,y,w,h in ((350,90,60,40),(345,125,55,40)):
            screen=self.screen.copy(); screen[y:y+h,x:x+w]=0
            self.assertNotIn((350,85,290,80),self.see.event_hero_candidates(screen))
    def test_duplicate_classes_are_independent_candidates(self):
        screen=self.screen.copy(); screen[190:270,350:640]=screen[85:165,350:640]
        self.assertEqual(len(self.see.event_hero_candidates(screen)),4)
    def test_fewer_heroes_offer_only_the_visible_rows(self):
        screen=self.screen.copy(); screen[285:490,330:660]=0
        self.assertEqual(self.see.event_hero_candidates(screen),[(350,85,290,80),(350,190,290,80)])
    def test_other_screens_offer_no_hero(self):
        for name in ('map_after_rest_live.png','event_rank_reward_live.png','event_recruit_reward_live.png','loot_cards_live.png','rank_result_event_live.png'):
            self.assertEqual(self.see.event_hero_candidates(bgr(RAW/name)),[],name)
    def test_the_border_the_portrait_and_the_button_state_are_all_checked(self):
        portrait=self.screen[406:471,510:630].copy()
        self.assertIsNone(self.see.event_hero_selected(self.screen,TARGET,portrait))
        self.assertEqual(self.see.event_hero_selected(self.selected(),TARGET,portrait)[0],'active')
        self.assertEqual(self.see.event_hero_selected(self.selected(active=False),TARGET,portrait),('disabled',))
        self.assertIsNone(self.see.event_hero_selected(self.selected(),TARGET,self.screen[91:156,510:630]))
    def test_a_verified_action_then_its_textless_confirmation_then_the_map(self):
        replay,taps=self.recording([self.screen,self.selected(),self.popup,self.map]); self.choose(replay,TARGET)
        self.assertEqual(replay.play(replay.bot.event_hero_menu()),'map')
        self.assertEqual(taps,[TARGET,(938,628,300,64),tuple(self.see.event_choice_warning_controls(self.popup)['confirm'])])
        self.assertEqual(replay.runner.status.stats.event_hero_actions,1)
    def test_a_rank_result_its_reward_card_and_continue_are_handled_without_reselecting(self):
        result,reward=bgr(RAW/'rank_result_event_live.png'),bgr(RAW/'event_rank_reward_live.png')
        replay,taps=self.recording([self.screen,self.selected(),result,reward,self.map]); self.choose(replay,TARGET)
        self.assertEqual(replay.play(replay.bot.event_flow()),'map')
        self.assertEqual(len(taps),4); self.assertEqual(taps[2],tuple(replay.bot.config['rank_result_close_bounds']))
        self.assertEqual(taps[3],tuple(self.see.find(reward,'event_reward_continue')))
        self.assertEqual((replay.runner.status.stats.event_hero_actions,replay.runner.status.stats.nodes),(1,1))
    def test_a_disabled_candidate_is_passed_over_for_another_hero(self):
        other=(350,85,290,80)
        replay,taps=self.recording([self.screen,self.selected(active=False),self.selected(row=0),self.map]); self.choose(replay,TARGET,other)
        self.assertEqual(replay.play(replay.bot.event_hero_menu()),'map')
        self.assertEqual(taps,[TARGET,other,(938,628,300,64)])
    def test_candidates_that_are_all_disabled_stop_without_an_execution(self):
        replay,taps=self.recording([self.screen])
        replay.bot._wait=later(((350,85,290,80),),('disabled',))
        replay.see.event_hero_candidates=lambda screen: [(350,85,290,80)]
        replay.see.event_hero_selected=lambda frame,target,portrait: ('disabled',)
        self.choose(replay,(350,85,290,80))
        with self.assertRaisesRegex(RecognitionTimeout,'실행 가능한'): replay.play(replay.bot.event_hero_menu())
        self.assertEqual(taps,[(350,85,290,80)])
    def test_a_party_that_changed_before_the_selection_is_never_clicked(self):
        replay,taps=self.recording([np.zeros_like(self.screen)])
        replay.bot._wait=returns(tuple(self.see.event_hero_candidates(self.screen)))
        with self.assertRaises(RecognitionTimeout): replay.play(replay.bot.event_hero_menu())
        self.assertEqual(taps,[])
    def test_a_selection_that_changed_is_never_executed(self):
        replay,taps=self.recording([],captures=[self.screen,self.screen])
        replay.bot._wait=later(tuple(self.see.event_hero_candidates(self.screen)),('active',(938,628,300,64)))
        self.choose(replay,TARGET)
        with self.assertRaises(RecognitionTimeout): replay.play(replay.bot.event_hero_menu())
        self.assertEqual(taps,[TARGET])
    def test_a_confirmation_without_the_bot_s_own_action_is_not_approved(self):
        replay,taps=self.recording([self.popup])
        def wait(phase,predicate):
            self.assertIsNone(predicate(self.popup))
            raise RecognitionTimeout('no hero list')
        replay.bot._wait=wait
        with self.assertRaises(RecognitionTimeout): replay.play(replay.bot.event_hero_menu())
        self.assertEqual(taps,[])
    def test_a_confirmation_that_changed_is_not_approved(self):
        replay,taps=self.recording([],captures=[self.screen,self.selected(),self.map])
        replay.bot._wait=later(tuple(self.see.event_hero_candidates(self.screen)),('active',(938,628,300,64)),
                               ('confirm',self.see.event_choice_warning_controls(self.popup)['confirm']))
        self.choose(replay,TARGET)
        with self.assertRaises(RecognitionTimeout): replay.play(replay.bot.event_hero_menu())
        self.assertEqual(len(taps),2)
    def test_an_unrecognized_outcome_never_repeats_the_execution(self):
        replay,taps=self.recording([],captures=[self.screen,self.selected()])
        real=later(tuple(self.see.event_hero_candidates(self.screen)),('active',(938,628,300,64)))
        def wait(phase,predicate):
            if not real.values: raise RecognitionTimeout('unknown outcome')
            return real(phase,predicate)
        replay.bot._wait=wait
        self.choose(replay,TARGET)
        with self.assertRaises(RecognitionTimeout): replay.play(replay.bot.event_hero_menu())
        self.assertEqual(len(taps),2)


@unittest.skipUnless(np is not None and WHY is None,WHY or '.venv with maafw and numpy required')
class UntakenTapReplays(unittest.TestCase):
    """Real EAB screens played through the real FlowRunner._tap (not stubbed) with a device that drops selected
    first taps (v0.2.23). Proves dropped non-spending taps recover without slowdown, and a dropped spend confirm
    never repeats."""

    def live_replay(self, *names, drop_at=(), buy=False, max_nodes=1, timeout=15):
        frames = [bgr(RAW / f'{name}.png') for name in names]
        replay = Replay(frames, buy=buy, max_nodes=max_nodes, timeout_seconds=timeout, poll_seconds=0.5, recognition_attempts=1)
        replay.runner.clock = FakeClock(0.0)   # exact sleep-driven clock, no artificial jumps
        # Restore the real FlowRunner._tap so _watch_untaken and device.tap run for real
        replay.runner._tap = FlowRunner._tap.__get__(replay.runner, ExplorationRunner)
        replay.runner._capture_image = FlowRunner._capture_image.__get__(replay.runner, ExplorationRunner)
        from eabmobile.ports import Frame
        def capture():
            replay.device.captures += 1
            img = frames[min(replay.index, len(frames) - 1)]
            replay.device.latest = Frame(replay.device.captures, float(replay.device.captures), 1280, 720, img)
            return replay.device.latest
        replay.device.capture = capture
        remaining = {idx: count for idx, count in drop_at}
        def on_tap(x, y):
            if remaining.get(replay.index, 0) > 0:
                remaining[replay.index] -= 1
                return
            if replay.index >= len(frames) - 1:
                raise ReplayOver()
            replay.index += 1
        replay.device.on_tap = on_tap
        base_guard = FlowRunner._guard.__get__(replay.runner, ExplorationRunner)
        def stop_at_max():
            if max_nodes is not None and replay.runner.status.stats.nodes >= max_nodes:
                raise ReplayOver()
            base_guard()
        replay.runner._guard = stop_at_max
        return replay

    def test_a_dropped_shop_exit_tap_is_retapped_and_returns_to_map(self):
        replay = self.live_replay('shop/shop_full', 'map_after_rest_live', drop_at=[(0, 1)])
        with self.assertLogs('eabmobile.exploration', level='WARNING') as logged:
            replay.play(replay.bot.run())
        self.assertEqual(replay.runner.status.stats.nodes, 1)
        self.assertEqual(len(replay.device.taps), 2)
        self.assertEqual(replay.device.taps[0], replay.device.taps[1])
        self.assertEqual(replay.device.violations, [])
        self.assertTrue(any('누른 화면이 그대로여 다시 누릅니다 (1/2)' in line for line in logged.output), logged.output)

    def test_a_dropped_event_result_arrow_is_retapped_and_advances(self):
        replay = self.live_replay('event_mushroom_result_live', 'event_mushroom_end_live', 'map_after_rest_live', drop_at=[(0, 1)])
        with self.assertLogs('eabmobile.exploration', level='WARNING'):
            replay.play(replay.bot.run())
        self.assertEqual(replay.runner.status.stats.nodes, 1)
        self.assertEqual(len(replay.device.taps), 3)
        self.assertEqual(replay.device.taps[0], replay.device.taps[1])
        self.assertEqual(replay.device.violations, [])

    def test_a_dropped_battle_start_and_continue_taps_are_retapped(self):
        names = ['event_magic_circle_live', 'battle_setup_live', 'battle/auto_off_live',
                 'battle/victory_live', 'event_magic_result_live', 'map_after_rest_live']
        replay = self.live_replay(*names, drop_at=[(1, 1), (3, 1)])   # drop battle_start and victory continue
        def skip_battle():
            replay.index = 3
            return None
        replay.bot.battle = lambda: returns(skip_battle())()
        with self.assertLogs('eabmobile.exploration', level='WARNING'):
            replay.play(replay.bot.run())
        self.assertEqual(replay.runner.status.stats.nodes, 1)
        self.assertEqual(len(replay.device.taps), 6)   # 4 normal taps + 2 recovered dropped taps
        self.assertEqual(replay.device.violations, [])

    def test_a_dropped_purchase_confirm_tap_is_never_retapped_and_stays_uncertain(self):
        """The shop confirm tap spends currency and is journaled before the tap: even if dropped, it MUST NOT repeat."""
        replay = self.live_replay('shop/future_investment_available', 'shop/future_investment_confirm',
                                  'shop/future_investment_purchased', drop_at=[(1, 99)], buy=True, timeout=6)
        with self.assertRaisesRegex(RecognitionTimeout, '구매 재입력 없이 중지'):
            replay.play(replay.bot.purchase_future_investment())
        self.assertEqual(len(replay.device.taps), 2)   # offer tap once + confirm tap ONCE (never retapped)
        self.assertEqual(replay.runner.status.stats.shop_purchases, 0)
        self.assertEqual([t['status'] for t in replay.transactions()], ['uncertain'])

    def test_normal_replay_adds_zero_wait_and_zero_extra_captures(self):
        """With zero dropped taps, watching opted-in taps adds zero extra captures and zero extra sleep time."""
        def measure(retap_after):
            replay = self.live_replay('event_mushroom_result_live', 'event_mushroom_end_live', 'map_after_rest_live')
            replay.runner.timings.retap_after = retap_after
            replay.play(replay.bot.run())
            return replay.device.taps, replay.device.captures, round(replay.runner._waited, 6)
        self.assertEqual(measure(3.0), measure(9999.0))


if __name__=='__main__': unittest.main()
