import json, re, sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
ROOT=Path(__file__).resolve().parents[1]
R=ROOT/'resource-project'
EXPLORATION_CARRIERS=[('ExplorationOptHeroKnight','knight','shadow_rose'),('ExplorationOptHeroWarrior','warrior','wukong'),
    ('ExplorationOptHeroSoulWeaver','soul_weaver','destina'),('ExplorationOptHeroThief','thief','savior_adin'),
    ('ExplorationOptRankKnight','rank_knight',3),('ExplorationOptRankWarrior','rank_warrior',1),('ExplorationOptRankSoulWeaver','rank_soul_weaver',None),
    ('ExplorationOptRankThief','rank_thief',2),('ExplorationOptFallback','fallback',True),('ExplorationOptBuyInvestment','buy_investment',True)]
CLASS_LABELS={'knight':'Knight','warrior':'Warrior','soul_weaver':'SoulWeaver','thief':'Thief'}   # option names, design 15.2
DEFAULT_RANKS={'knight':3,'warrior':1,'soul_weaver':None,'thief':2}   # EAB ui_values.DEFAULT_PRIORITIES
FIELD={'ExplorationFallback':'fallback','ExplorationBuyInvestment':'buy_investment'}
CARRIER={'ExplorationFallback':'ExplorationOptFallback','ExplorationBuyInvestment':'ExplorationOptBuyInvestment'}
ELEMENT={'dark':'암속성','light':'광속성','forest':'자연속성','fire':'화염속성','ice':'냉기속성'}   # EAB gui.py _chaos_hero_label
CARRIERS={'SecretShopOptBuyMystic':{'buy_mystic':False},'SecretShopOptBuyCovenant':{'buy_covenant':False},'SecretShopOptBuyFriendship':{'buy_friendship':False},'SecretShopOptFreeRefreshOnly':{'free_refresh_only':False}}
def load(path): return json.loads(path.read_text(encoding='utf-8'))
def pipeline_nodes():
    nodes={}
    for path in sorted((R/'resource'/'pipeline').glob('*.json')): nodes.update(load(path))
    return nodes
class Resources(unittest.TestCase):
    def test_pi_crossrefs(self):
        pi=load(R/'interface.json'); nodes=pipeline_nodes(); self.assertEqual(pi['interface_version'],2)
        for task in pi['task']:
            self.assertIn(task['entry'],nodes)
            for option in task.get('option',[]): self.assertIn(option,pi['option'])
        for option in pi['option'].values():
            for node in option.get('pipeline_override',{}): self.assertIn(node,nodes)
            for case in option.get('cases',[]):
                for node in case.get('pipeline_override',{}): self.assertIn(node,nodes)
        for resource in pi['resource']:
            for path in resource['path']: self.assertTrue((R/path).is_dir())
        self.assertTrue((R/pi['license']).is_file()); self.assertIn('GNU GENERAL PUBLIC LICENSE',(R/pi['license']).read_text(encoding='utf-8'))
        self.assertTrue((R/pi['agent'][0]['child_args'][0]).is_file())
        self.assertEqual(nodes['LaunchEpicSeven']['action'],'StartApp'); self.assertEqual(nodes['AgentSmoke']['custom_action'],'EabPrototypeSmoke')
        # Launching the game goes on until the lobby: the title prompt is tapped for the player.
        self.assertEqual(nodes['LaunchEpicSeven']['next'],['EnterLobby'])
        self.assertEqual((nodes['EnterLobby']['recognition'],nodes['EnterLobby']['action'],nodes['EnterLobby']['custom_action']),('DirectHit','Custom','EnterLobby'))
    def test_shop_pipeline_prepares_launches_then_loops_into_itself(self):
        nodes=pipeline_nodes()
        for prepare,target in (('GameLaunchPrepare','LaunchEpicSeven'),('SecretShopPrepare','SecretShopLaunch')):
            self.assertEqual((nodes[prepare]['action'],nodes[prepare]['custom_action'],nodes[prepare]['next']),('Custom','GamePrepare',[target]))
        # The shop is walked into from wherever the game is (title, lobby, shop tabs) before the run begins.
        self.assertEqual((nodes['SecretShopLaunch']['action'],nodes['SecretShopLaunch']['next']),('StartApp',['SecretShopNavigate']))
        navigate=nodes['SecretShopNavigate']
        self.assertEqual((navigate['recognition'],navigate['action'],navigate['custom_action'],navigate['next']),('DirectHit','Custom','ShopNavigate',['SecretShopBegin']))
        begin=nodes['SecretShopBegin']
        self.assertEqual((begin['recognition'],begin['action'],begin['custom_action'],begin['next']),('DirectHit','Custom','SecretShopSlice',['SecretShopBegin']))
        self.assertEqual(begin['timeout'],-1)
    def test_exploration_pipeline_prepares_launches_then_loops_into_itself(self):
        nodes=pipeline_nodes()
        self.assertEqual((nodes['ExplorationPrepare']['action'],nodes['ExplorationPrepare']['custom_action'],nodes['ExplorationPrepare']['next']),('Custom','GamePrepare',['ExplorationLaunch']))
        # The way in is not walked (v0.2.13): the lobby's road to the exploration proved more winding than modelled,
        # and EAB has the player open the start screen. The slice waits for an exploration screen as it always does.
        self.assertEqual((nodes['ExplorationLaunch']['action'],nodes['ExplorationLaunch']['package'],nodes['ExplorationLaunch']['next']),('StartApp','com.stove.epic7.google',['ExplorationBegin']))
        self.assertNotIn('ExplorationNavigate',nodes)
        self.assertFalse(any(node.get('custom_action')=='EnterLobby' for node in nodes.values() if 'ExplorationBegin' in (node.get('next') or [])))
        begin=nodes['ExplorationBegin']
        self.assertEqual((begin['recognition'],begin['action'],begin['custom_action'],begin['next'],begin['timeout']),('DirectHit','Custom','ExplorationSlice',['ExplorationBegin'],-1))
        # Every carrier holds the GUI's default: a patch replaces a node's attach whole, and no patch leaves the default.
        for node,field,default in EXPLORATION_CARRIERS: self.assertEqual(nodes[node]['attach'],{field:default},node)
    def test_exploration_options_are_eab_s(self):
        """EAB gui.py 1102-1119 and ui_values.py: a hero and a rank-up priority per class, the fallback switch, the shop switch."""
        sys.path.insert(0,str(R/'agent'))
        from eabmobile.exploration.layout import heroes_of, recruitment_layout
        pi=load(R/'interface.json'); options=pi['option']; catalog=recruitment_layout()['heroes']
        task={task['name']:task for task in pi['task']}['Exploration']
        self.assertEqual((task['entry'],task['label']),('ExplorationPrepare','차원탐사'))
        self.assertEqual(task['option'],['ExplorationHeroKnight','ExplorationHeroWarrior','ExplorationHeroSoulWeaver','ExplorationHeroThief',
                                        'ExplorationRankKnight','ExplorationRankWarrior','ExplorationRankSoulWeaver','ExplorationRankThief',
                                        'ExplorationFallback','ExplorationBuyInvestment','ExplorationNumbers'])
        for class_id in ('knight','warrior','soul_weaver','thief'):
            option=options['ExplorationHero'+CLASS_LABELS[class_id]]
            self.assertEqual(option['type'],'select')
            self.assertEqual([(case['name'],case['label']) for case in option['cases']],
                             [(hero,f"{catalog[hero]['name']} · {ELEMENT[catalog[hero]['element']]}") for hero in heroes_of(class_id)])
            for case in option['cases']:
                self.assertEqual(list(case['pipeline_override']),['ExplorationOptHero'+CLASS_LABELS[class_id]])
                self.assertEqual(list(case['pipeline_override'].values())[0],{'attach':{class_id:case['name']}})
            self.assertIn(options['ExplorationHero'+CLASS_LABELS[class_id]]['default_case'],heroes_of(class_id))
            rank=options['ExplorationRank'+CLASS_LABELS[class_id]]
            self.assertEqual([(case['name'],case['label']) for case in rank['cases']],[('1','1순위'),('2','2순위'),('3','3순위'),('4','4순위'),('exclude','제외')])
            self.assertEqual([case['pipeline_override']['ExplorationOptRank'+CLASS_LABELS[class_id]]['attach'] for case in rank['cases']],
                             [{'rank_'+class_id:value} for value in (1,2,3,4,None)])
            self.assertEqual(rank['default_case'],{1:'1',2:'2',3:'3',None:'exclude'}[DEFAULT_RANKS[class_id]])
        for name,label,default in (('ExplorationFallback','코스트 초과 시 대체 영웅 자동 영입',True),('ExplorationBuyInvestment','미래 투자만 구매 (상점마다 1회)',True)):
            switch=options[name]; self.assertEqual((switch['type'],switch['label']),('switch',label))
            self.assertEqual([(case['name'],case['label']) for case in switch['cases']],[('Yes','예'),('No','아니요')])
            self.assertEqual([case['pipeline_override'] for case in switch['cases']],[{CARRIER[name]:{'attach':{FIELD[name]:default}}},{CARRIER[name]:{'attach':{FIELD[name]:not default}}}])
            self.assertEqual(switch['default_case'],'Yes')
        numbers=options['ExplorationNumbers']
        self.assertEqual(numbers['type'],'input')
        self.assertEqual([(field['name'],field['label'],field['default'],field['pipeline_type']) for field in numbers['inputs']],[('target_clears','목표 완주','1','int')])
        self.assertEqual(numbers['pipeline_override'],{'ExplorationBegin':{'custom_action_param':{'target_clears':'{target_clears}'}}})
        verify=numbers['inputs'][0]['verify']
        self.assertIsNone(__import__('re').fullmatch(verify,'0')); self.assertIsNone(__import__('re').fullmatch(verify,'10000'))
        for ok in ('1','10','9999'): self.assertIsNotNone(__import__('re').fullmatch(verify,ok))
    def test_penguin_pipeline_prepares_launches_then_loops_into_itself(self):
        nodes=pipeline_nodes()
        self.assertEqual((nodes['PenguinPrepare']['action'],nodes['PenguinPrepare']['custom_action'],nodes['PenguinPrepare']['next']),('Custom','GamePrepare',['PenguinLaunch']))
        self.assertEqual((nodes['PenguinLaunch']['action'],nodes['PenguinLaunch']['package'],nodes['PenguinLaunch']['next']),('StartApp','com.stove.epic7.google',['PenguinBegin']))
        begin=nodes['PenguinBegin']
        self.assertEqual((begin['recognition'],begin['action'],begin['custom_action'],begin['next'],begin['timeout']),('DirectHit','Custom','PenguinSlice',['PenguinBegin'],-1))
    def test_options_write_to_a_node_of_their_own(self):
        pi=load(R/'interface.json'); nodes=pipeline_nodes()
        # Every carrier defaults to off: an option patch replaces a node's key whole, and an
        # unchecked box sends no patch at all.
        for node,default in CARRIERS.items(): self.assertEqual(nodes[node]['attach'],default)
        items=pi['option']['ShopItems']
        self.assertEqual(items['type'],'checkbox'); self.assertEqual(items['min_count'],1)
        self.assertEqual(items['default_case'],['mystic','covenant'])
        self.assertEqual([(case['name'],case['label']) for case in items['cases']],[('mystic','신비의 메달'),('covenant','성약의 책갈피'),('friendship','우정 포인트')])
        for case,node,key in (('mystic','SecretShopOptBuyMystic','buy_mystic'),('covenant','SecretShopOptBuyCovenant','buy_covenant'),('friendship','SecretShopOptBuyFriendship','buy_friendship')):
            self.assertEqual(items['cases'][0 if case=='mystic' else 1 if case=='covenant' else 2]['pipeline_override'],{node:{'attach':{key:True}}})
        free=pi['option']['ShopFreeRefreshOnly']
        self.assertEqual(free['type'],'switch'); self.assertIn('SecretShopOptFreeRefreshOnly',free['cases'][0]['pipeline_override'])
        numbers=pi['option']['ShopNumbers']
        # The gold and the skystones are read from the shop's header (user, 2026-11-28); v0.2.19: the two limits may be
        # typed instead, for a device whose header is misread, and they go with the count in the one box the host
        # writes whole (a second input option would replace the first's custom_action_param).
        self.assertEqual([(field['name'],field['label'],field['default'],field['pipeline_type']) for field in numbers['inputs']],
                         [('refresh_count','목표 갱신 횟수','100','int'),
                          ('max_skystones','사용 하늘석 (자동 인식을 끄면 씀)','300','int'),('max_gold','사용 골드 (자동 인식을 끄면 씀)','10000000','int')])
        self.assertEqual(numbers['pipeline_override'],{'SecretShopBegin':{'custom_action_param':{'refresh_count':'{refresh_count}','max_skystones':'{max_skystones}','max_gold':'{max_gold}'}}})
        self.assertEqual(numbers['type'],'input')
        limit=__import__('re').compile('^[1-9][0-9]{0,9}$|^0$')
        for field in numbers['inputs'][1:]:
            self.assertIsNotNone(__import__('re').fullmatch(field['verify'],'0'),field['name']); self.assertIsNotNone(__import__('re').fullmatch(field['verify'],'10115'),field['name'])
            for bad in ('-1','1.5','many','12345678901'): self.assertIsNone(__import__('re').fullmatch(field['verify'],bad),(field['name'],bad))
        auto=pi['option']['ShopAutoBalance']
        self.assertEqual((auto['type'],auto['label'],auto['default_case']),('switch','잔액 자동 인식','Yes'))
        self.assertEqual([(case['name'],case['label']) for case in auto['cases']],[('Yes','예'),('No','아니요')])
        self.assertEqual([case['pipeline_override'] for case in auto['cases']],
                         [{'SecretShopOptAutoBalance':{'attach':{'auto_balance':True}}},{'SecretShopOptAutoBalance':{'attach':{'auto_balance':False}}}])
        self.assertEqual(nodes['SecretShopOptAutoBalance']['attach'],{'auto_balance':True})   # on unless it is switched off: what every run did until v0.2.18
    def test_every_custom_action_is_registered_by_the_agent(self):
        names=sorted({node['custom_action'] for node in pipeline_nodes().values() if node.get('action')=='Custom'})
        source=(R/'agent'/'main.py').read_text(encoding='utf-8')
        for name in names: self.assertIn(f"'{name}'",source)
        self.assertEqual(names,['EabPrototypeSmoke','EnterLobby','EventSlice','ExplorationSlice','GamePrepare','GearJudgeSlice','PenguinSlice','SecretShopSlice','ShopNavigate'])
    def test_the_gear_judgment_is_one_task_that_loops_into_itself_and_touches_nothing(self):
        """v0.3.12: e7gear's batch judgment of the gear box, a PI task like the probe (a custom action the host calls
        again until it stops the task itself). No screen is read and nothing is pressed: the one node hits directly,
        waits for nothing, and the task names no app. The gear tab starts it; it has no option."""
        nodes=pipeline_nodes(); pi=load(R/'interface.json')
        node=nodes['GearJudgeSlice']
        self.assertEqual((node['recognition'],node['action'],node['custom_action'],node['next'],node['timeout']),('DirectHit','Custom','GearJudgeSlice',['GearJudgeSlice'],-1))
        self.assertEqual((node['pre_delay'],node['post_delay'],node['rate_limit']),(0,0,0))
        self.assertFalse([key for key in node if key in ('package','target_offset','custom_action_param')])
        task={task['name']:task for task in pi['task']}['GearJudge']
        self.assertEqual((task['entry'],task['label']),('GearJudgeSlice','장비 일괄 판별'))
        self.assertNotIn('option',task)
        self.assertIn('게임을 건드리지 않습니다',task['description'])
        preset={preset['name']:preset for preset in pi['preset']}['ScriptGearJudge']
        self.assertEqual(([t['name'] for t in preset['task']],preset['label']),(['GearJudge'],'장비 일괄 판별'))
        self.assertEqual(load(R/'resource'/'pipeline'/'gearjudge.json'),{'GearJudgeSlice':node})   # the file holds that node and nothing else
    def test_tasks_read_as_steps_in_korean(self):
        pi=load(R/'interface.json'); by_name={task['name']:task for task in pi['task']}
        self.assertEqual(by_name['LaunchProbe']['entry'],'GameLaunchPrepare'); self.assertEqual(by_name['SecretShop']['entry'],'SecretShopPrepare')
        self.assertEqual(by_name['LaunchProbe']['label'],'게임 실행'); self.assertEqual(by_name['SecretShop']['label'],'비밀상점 자동 구매')
        self.assertEqual((by_name['PenguinRun']['entry'],by_name['PenguinRun']['label']),('PenguinPrepare','펭귄런'))
        self.assertIn('스티그마',by_name['PenguinRun']['description'])
        self.assertTrue(any('스크립트 목록' in line for line in pi['welcome']))
        # v0.2.14: the user has tested every script on a real device; the first line says so and no longer calls the build experimental.
        self.assertIn('실기기',pi['welcome'][0]); self.assertNotIn('검증 중',pi['welcome'][0]); self.assertNotIn('실험 단계',pi['welcome'][0])
        # The steps must say what the app does by itself now: tapping "Tap" into the lobby, walking into the secret shop.
        self.assertTrue(any('Tap' in line and '로비' in line for line in pi['welcome']))
        self.assertIn('로비',by_name['SecretShop']['description'])
        # The exploration (v0.2.13) is started on its own start screen, as in EAB: its description says so and
        # promises no way in from the lobby, in the task, in the preset and in the welcome's step for it.
        preset={entry['name']:entry for entry in pi['preset']}['ScriptExploration']
        self.assertTrue(any('잔액 자동 인식' in line and '직접' in line for line in pi['welcome']),pi['welcome'][4])   # v0.2.19: the way out of a misread header
        self.assertFalse([line for line in pi['welcome'] if line.startswith('차원탐사v2')],pi['welcome'])   # v0.2.21: the v2 script is gone
        step=[line for line in pi['welcome'] if '차원탐사' in line and '영웅' in line]
        self.assertEqual(len(step),1,pi['welcome'])
        for text in (by_name['Exploration']['description'],preset['description'],step[0]):
            self.assertIn('탐사 시작',text); self.assertNotIn('전투 메뉴',text)
            self.assertIn('직접',text)   # the player opens it
        # The app is called what the user asked for, on the launcher and on the home screen alike.
        self.assertEqual(pi['label'],'에픽세븐 어시스턴트')
        profile=(ROOT/'profiles'/'prototype.yaml').read_text(encoding='utf-8')
        self.assertRegex(profile,r'(?m)^\s*label: 에픽세븐 어시스턴트\s*$')
        self.assertTrue(pi['welcome'][0].startswith(f'에픽세븐 어시스턴트 {pi["version"]} '))
    def test_one_preset_per_script(self):
        pi=load(R/'interface.json'); tasks={task['name']:task for task in pi['task']}
        presets={preset['name']:preset for preset in pi['preset']}
        self.assertEqual(sorted(presets),['ScriptEvent','ScriptExploration','ScriptGameLaunch','ScriptGearJudge','ScriptPenguin','ScriptSecretShop'])
        self.assertEqual(([t['name'] for t in presets['ScriptEvent']['task']],presets['ScriptEvent']['label']),(['Event'],'이벤트 (아르티나 키우기)'))
        self.assertEqual(([t['name'] for t in presets['ScriptExploration']['task']],presets['ScriptExploration']['label']),(['Exploration'],'차원탐사'))
        self.assertEqual([t['name'] for t in presets['ScriptGameLaunch']['task']],['LaunchProbe'])
        self.assertEqual([t['name'] for t in presets['ScriptSecretShop']['task']],['SecretShop'])
        self.assertEqual(([t['name'] for t in presets['ScriptPenguin']['task']],presets['ScriptPenguin']['label']),(['PenguinRun'],'펭귄런'))
        for preset in presets.values():
            for task in preset['task']: self.assertIn(task['name'],tasks)
        # the launcher finds a script's configuration by its label, so labels must be unique
        self.assertEqual(len({preset['label'] for preset in presets.values()}),len(presets))
    def test_the_exploration_is_one_script_that_starts_from_its_options_and_says_what_it_needs(self):
        """v0.2.21 (user: the speed patch worked, so the plain script goes and the quick ways are 차원탐사's; pressing 실행
        opens the options first; people mistake the hero option and where to press). No v2 task, preset, option, node or
        action is left; the one task's Begin node runs ExplorationSlice, registered once. The task's description, the four
        hero options and the welcome's step say where to press (the screen with the 탐사 시작 button), that the heroes
        chosen must be in the game's recruitment list, and that 실행 opens the options first."""
        pi=load(R/'interface.json'); nodes=pipeline_nodes(); source=(R/'agent'/'main.py').read_text(encoding='utf-8')
        everywhere=json.dumps(pi,ensure_ascii=False)+json.dumps(nodes)+source
        for name in ('ExplorationV2','ScriptExplorationV2','ExplorationV2Numbers','ExplorationSliceV2','차원탐사v2'): self.assertNotIn(name,everywhere,name)
        self.assertEqual((nodes['ExplorationBegin']['custom_action'],source.count("register_custom_action('ExplorationSlice'")),('ExplorationSlice',1))
        tasks={task['name']:task for task in pi['task']}; preset={entry['name']:entry for entry in pi['preset']}['ScriptExploration']
        self.assertEqual(([t['name'] for t in preset['task']],preset['label']),(['Exploration'],'차원탐사'))
        step=[line for line in pi['welcome'] if '차원탐사' in line and '영웅' in line]; self.assertEqual(len(step),1,pi['welcome'])
        for text in (tasks['Exploration']['description'],step[0]):
            self.assertIn('탐사 시작',text); self.assertIn('모집 목록',text); self.assertIn('옵션 창',text)
        for name,option in pi['option'].items():
            if name.startswith('ExplorationHero'):
                self.assertIn('모집 목록',option['description'],name); self.assertIn('실패',option['description'],name)
        self.assertEqual([name for name in pi['option'] if name.startswith('ExplorationHero')],['ExplorationHeroKnight','ExplorationHeroWarrior','ExplorationHeroSoulWeaver','ExplorationHeroThief'])
        for text in (tasks['Exploration']['description'],preset['description']):
            self.assertIn('탐사 시작',text); self.assertNotIn('전투 메뉴',text); self.assertIn('직접',text)
        # the game package found on the device goes to every node that starts the game
        from eabmobile.game import GAME_NODES
        self.assertEqual(sorted(GAME_NODES),sorted(name for name,node in nodes.items() if node.get('action')=='StartApp' and node.get('package')=='com.stove.epic7.google'))
    def test_the_event_has_the_options_eab_s_tab_has(self):
        """v0.3.10, EAB v1.8.0~v1.8.3's 이벤트 tab (gui.py _create_event_widgets, _start_event_bot): six settings, EAB's
        labels and defaults, and nothing more (EAB's other values are its event_config.json, not options). The player
        opens the minigame's main screen: as with the exploration nothing is pressed on the way in."""
        pi=load(R/'interface.json'); nodes=pipeline_nodes(); re=__import__('re')
        self.assertEqual((nodes['EventPrepare']['action'],nodes['EventPrepare']['custom_action'],nodes['EventPrepare']['next']),('Custom','GamePrepare',['EventLaunch']))
        self.assertEqual((nodes['EventLaunch']['action'],nodes['EventLaunch']['package'],nodes['EventLaunch']['next']),('StartApp','com.stove.epic7.google',['EventBegin']))
        begin=nodes['EventBegin']
        self.assertEqual((begin['recognition'],begin['action'],begin['custom_action'],begin['next'],begin['timeout']),('DirectHit','Custom','EventSlice',['EventBegin'],-1))
        self.assertNotIn('EventNavigate',nodes); self.assertFalse(any(node.get('custom_action')=='EnterLobby' for node in nodes.values() if 'EventBegin' in (node.get('next') or [])))
        task={task['name']:task for task in pi['task']}['Event']
        self.assertEqual((task['entry'],task['label']),('EventPrepare','이벤트 (아르티나 키우기)'))
        self.assertEqual(task['option'],['EventNumbers','EventAutoFever','EventAutoUpgrade','EventAutoChallenge'])
        numbers=pi['option']['EventNumbers']
        self.assertEqual([(field['name'],field['label'],field['default'],field['pipeline_type']) for field in numbers['inputs']],
                         [('bag_check_minutes','가방 확인 주기 (분)','5','string'),('upgrade_retry_sells','업그레이드 재시도 판매 횟수 (0이면 재시도 안 함)','3','int'),
                          ('challenge_retry_upgrades','도전 재시도 업그레이드 사이클 (0이면 재도전 안 함)','1','int')])
        self.assertEqual(numbers['pipeline_override'],{'EventBegin':{'custom_action_param':{name:'{'+name+'}' for name in ('bag_check_minutes','upgrade_retry_sells','challenge_retry_upgrades')}}})
        minutes,whole=numbers['inputs'][0]['verify'],numbers['inputs'][1]['verify']
        for ok in ('5','1','0.5','0.25','999','12.5','0.20','0.02'): self.assertIsNotNone(re.fullmatch(minutes,ok),ok)
        for bad in ('0','0.0','-1','다섯','1000','1.234','.5',''): self.assertIsNone(re.fullmatch(minutes,bad),bad)
        self.assertEqual(numbers['inputs'][2]['verify'],whole)
        for ok in ('0','1','3','999'): self.assertIsNotNone(re.fullmatch(whole,ok),ok)
        for bad in ('-1','1.5','a','1000',''): self.assertIsNone(re.fullmatch(whole,bad),bad)
        carriers={'EventAutoFever':('auto_fever','피버 버튼 자동 사용 (휴식 중 자동 대기)'),
                  'EventAutoUpgrade':('auto_upgrade','자동 업그레이드 (가능 시 왼쪽부터 진행)'),
                  'EventAutoChallenge':('auto_challenge','자동 도전하기 (초록불 4개 시 진입)')}
        for name,(field,label) in carriers.items():
            switch=pi['option'][name]; node='EventOpt'+name[len('Event'):]   # EventAutoFever -> EventOptAutoFever
            self.assertEqual((switch['type'],switch['label'],switch['default_case']),('switch',label,'Yes'))
            self.assertEqual([(case['name'],case['label']) for case in switch['cases']],[('Yes','예'),('No','아니요')])
            self.assertEqual([case['pipeline_override'] for case in switch['cases']],[{node:{'attach':{field:value}}} for value in (True,False)])
            self.assertEqual(nodes[node]['attach'],{field:True})   # EAB's checkboxes are on by default
        self.assertEqual(sorted(name for name in pi['option'] if name.startswith('Event')),['EventAutoChallenge','EventAutoFever','EventAutoUpgrade','EventNumbers'])
        # the task says where to start and that this one was not yet tried on a real device
        preset={entry['name']:entry for entry in pi['preset']}['ScriptEvent']
        step=[line for line in pi['welcome'] if '아르티나 키우기' in line]; self.assertEqual(len(step),1,pi['welcome'])
        for text in (task['description'],preset['description'],step[0]):
            self.assertIn('메인 화면',text); self.assertIn('직접',text)
        self.assertIn('실기기',task['description']); self.assertIn('하지 못했습니다',task['description'])
        # the game package found on the device goes to the node that starts the game for the event too
        from eabmobile.game import GAME_NODES
        self.assertIn('EventLaunch',GAME_NODES)
        self.assertEqual(sorted(GAME_NODES),sorted(name for name,node in nodes.items() if node.get('action')=='StartApp' and node.get('package')=='com.stove.epic7.google'))
    def test_switch_cases_have_korean_labels(self):
        pi=load(R/'interface.json')
        self.assertEqual([(case['name'],case.get('label')) for case in pi['option']['ShopFreeRefreshOnly']['cases']],[('Yes','예'),('No','아니요')])
        self.assertEqual([task['option'] for task in pi['task'] if task['name']=='SecretShop'],[['ShopItems','ShopNumbers','ShopFreeRefreshOnly','ShopAutoBalance']])
    def test_penguin_has_the_one_option_eab_has(self):
        """EAB's PenguinBot takes a single setting from its GUI: 구매 사이클 횟수, 1 이상의 정수, 기본 10."""
        pi=load(R/'interface.json')
        self.assertEqual([task['option'] for task in pi['task'] if task['name']=='PenguinRun'],[['PenguinNumbers']])
        numbers=pi['option']['PenguinNumbers']
        self.assertEqual(numbers['type'],'input')
        self.assertEqual([(field['name'],field['label'],field['default'],field['pipeline_type']) for field in numbers['inputs']],[('cycle_count','구매 횟수','10','int')])
        self.assertEqual(numbers['pipeline_override'],{'PenguinBegin':{'custom_action_param':{'cycle_count':'{cycle_count}'}}})
        verify=numbers['inputs'][0]['verify']
        self.assertIsNone(__import__('re').fullmatch(verify,'0')); self.assertIsNone(__import__('re').fullmatch(verify,'10000'))
        for ok in ('1','10','9999'): self.assertIsNotNone(__import__('re').fullmatch(verify,ok))
    def test_the_templates_the_perception_uses_are_shipped(self):
        image=R/'resource'/'image'/'shop'
        for name in ('btn_buy','btn_confirm','btn_purchase','btn_purchase_disabled','btn_refresh','item_mystic_medal','item_covenant_bookmark','item_friendship_point','iteminner_mystic_medal','iteminner_covenant_bookmark','iteminner_friendship_point'):
            self.assertTrue((image/f'{name}.png').is_file(),name)
        self.assertTrue((R/'agent'/'eabmobile'/'maa'/'data'/'shop_templates.npz').is_file())
    def test_the_penguin_templates_the_perception_uses_are_shipped(self):
        image=R/'resource'/'image'/'penguin'
        names=['close','fifty','max_box','plus_one','stigma_s095','stigma_s100','stigma_s105']+['egg_s%03d'%round(scale*100) for scale in (0.55,0.6,0.65,0.7,0.75,0.8,0.85,0.9,0.95,1.0)]
        for name in names: self.assertTrue((image/f'{name}.png').is_file(),name)
        self.assertEqual(sorted(path.stem for path in image.glob('*.png')),sorted(names))
        self.assertTrue((R/'agent'/'eabmobile'/'maa'/'data'/'penguin_templates.npz').is_file())
    def test_ocr_models_match_upstream_lock(self):
        """MaaFramework 는 리소스의 model/ocr 에서 OCR 모델을 읽는다. 내용이 바뀌었으면 빌드가 멈춘다."""
        import hashlib
        lock=dict(line.split('=',1) for line in (ROOT/'upstream.lock').read_text(encoding='utf-8').splitlines()
                  if line and not line.startswith('#') and '=' in line)
        ocr=R/'resource'/'model'/'ocr'
        for key,name in (('DET','det.onnx'),('REC','rec.onnx'),('KEYS','keys.txt'),('KO_DET','ko/det.onnx'),('KO_REC','ko/rec.onnx'),('KO_KEYS','ko/keys.txt')):
            self.assertEqual(hashlib.sha256((ocr/name).read_bytes()).hexdigest(),lock[f'OCR_{key}_SHA256'],name)
        self.assertEqual(sorted(path.name for path in ocr.iterdir()),['LICENSE-PaddleOCR.txt','LICENSE-RapidOCR.txt','NOTICE.txt','det.onnx','keys.txt','ko','rec.onnx'])
        self.assertEqual(sorted(path.name for path in (ocr/'ko').iterdir()),['det.onnx','keys.txt','rec.onnx'])
        # The Korean model is what reads the lobby's shop entries; the price model cannot (no Hangul in its dictionary).
        self.assertTrue(all(0xAC00<=ord(character)<=0xD7A3 for character in '비밀상점'))
        self.assertNotIn('비'.encode('utf-8'),(ocr/'keys.txt').read_bytes())
    def test_the_script_panel_lists_every_script_with_its_options(self):
        """Every preset gets a row of its own; those with settings get an options button too (the bare launch has none
        by design); no script is left as "준비 중"."""
        pi=load(R/'interface.json'); launcher=(ROOT/'host-overlay/app/src/main/java/com/aliothmoon/maafw/ui/tasks/EabScriptLauncher.kt').read_text(encoding='utf-8')
        with_options=set(re.findall(r'SCRIPTS_WITH_OPTIONS\s*=\s*setOf\(([^)]*)\)',launcher)[0].replace(' ','').strip().split(','))
        # v0.3.12: the gear judgment (started from the gear tab, no settings of its own) gets neither a row nor an options button
        self.assertEqual({name.strip('"') for name in with_options},{preset['name'] for preset in pi['preset']}-{'ScriptGameLaunch','ScriptGearJudge'})
        hidden=set(re.findall(r'HIDDEN\s*=\s*setOf\(([^)]*)\)',launcher)[0].replace(' ','').strip().split(','))
        self.assertEqual({name.strip('"') for name in hidden},{'ScriptGearJudge'})
        self.assertNotIn('준비 중',launcher)
        self.assertNotIn('차원탐사 준비',launcher)
    def test_profile_paths(self):
        p=(ROOT/'profiles/prototype.yaml').read_text(); self.assertIn('assets: ../resource-project',p); self.assertIn('sourceDir: ../agent-dist',p); self.assertIn('abi: [arm64-v8a]',p); self.assertIn('- LICENSE',p); self.assertTrue((ROOT/'resource-project/agent/main.py').exists())
    def test_the_exploration_screenshots_are_not_shipped(self):
        """The exploration's 308 PNGs are what the converter looked at (3.8MB); the agent reads the archive only."""
        p=(ROOT/'profiles/prototype.yaml').read_text()
        self.assertIn('- "resource/image/exploration/**"',p)
        self.assertIn('- "resource/image/eabmobile-cache/**"',p)   # the matcher's PNG cache is made on the device
        self.assertTrue((ROOT/'resource-project/resource/image/exploration').is_dir())
        self.assertTrue((ROOT/'resource-project/agent/eabmobile/maa/data/exploration_templates.npz').is_file())
        self.assertIn('resource/**',p)
if __name__=='__main__': unittest.main()
