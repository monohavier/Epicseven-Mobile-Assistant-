"""The exploration port's data, converted from EAB by tools/convert_exploration.py: the two layout files as EAB
ships them, one template image per entry, and the archive the agent reads. Standard library only; the pixels and
masks are checked in tests/test_exploration_templates.py."""
import json, os, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'resource-project'/'agent'/'eabmobile'/'exploration'/'data'
IMAGES=ROOT/'resource-project'/'resource'/'image'/'exploration'
ARCHIVE=ROOT/'resource-project'/'agent'/'eabmobile'/'maa'/'data'/'exploration_templates.npz'
CLASSES=('knight','soul_weaver','thief','warrior')
THEMES=('select_supply_1','select_supply_2')
def load(path): return json.loads(path.read_text(encoding='utf-8'))
def layouts():
    return load(DATA/'node_layout.json'),load(DATA/'recruitment_layout.json')
def entries():
    """Every entry of the archive: each marker of both layouts (n_ / r_), the alternate portraits, the three
    blocked-item icons, the four class icons and the two theme cards."""
    node,recruit=layouts()
    names={'n_'+name for name in node['markers']}|{'r_'+name for name in recruit['markers']}
    for name,definition in recruit['markers'].items():
        names.update(f'r_{name}__alt{index}' for index in range(1,len(definition.get('alternate_files',[]))+1))
    names.update('blocked_'+Path(name).stem for name in node['blocked_choice_crops'])
    names.update('class_'+role for role in CLASSES)
    names.update('theme_'+theme for theme in THEMES)
    return names

class Layouts(unittest.TestCase):
    def test_both_layouts_are_shipped(self):
        node,recruit=layouts()
        self.assertEqual((node['reference_size'],recruit['reference_size']),([1280,720],[1280,720]))
        self.assertEqual((len(node["markers"]),len(recruit["markers"])),(239,59))  # 297 at the audit (v1.7.8); v1.7.9 has one marker for two
        self.assertEqual(len(node['events']),42)
        self.assertEqual(sorted(node['blocked_choice_crops']),['dont_select_1.png','dont_select_2.png','dont_select_3.png'])
        self.assertEqual(recruit['class_order'],['knight','warrior','soul_weaver','thief'])
        for name in ('priority','supported_nodes','loot_cards','event_effect_priority','event_advance_bounds','event_loot_consume_bounds',
                     'recognition_attempts','recognition_retry_seconds','summary_boss_count_region','rank_result_close_bounds',
                     'shop_purchase','levelup_close_bounds','event_loot_consume_plus_region','event_result_markers','timeout_seconds',
                     'poll_seconds','stable_frames','initial_stall_seconds','battle_timeout_seconds','battle_stall_seconds','progress_difference'):
            self.assertIn(name,node,name)
        for name in ('filter_panel_bounds','filter_dismiss_point','popup_dismiss_point','back_button_point','button_offset','classes',
                     'heroes','hero_list_scroll','filter_element_row','timeout_seconds','poll_seconds','stable_frames'):
            self.assertIn(name,recruit,name)
    def test_every_marker_definition_has_what_the_port_reads(self):
        """A marker names its file and its region (the recruitment layout may leave the region out: the whole screen);
        the crop and the exclusions are what the loader needed to cut it out; the thresholds default where the
        layout leaves them out (EAB's RecruitmentObserver: thr .90 / err .09)."""
        node,recruit=layouts()
        allowed={'file','crop','exclude','region','threshold','max_color_error','match_scales','alternate_files'}
        for label,markers in (('node',node['markers']),('recruitment',recruit['markers'])):
            for name,definition in markers.items():
                where=(label,name)
                self.assertTrue(definition['file'].endswith('.png'),where)
                self.assertLessEqual(set(definition),allowed,where)
                x,y,w,h=definition.get('region',[0,0,1280,720])
                self.assertGreater(min(w,h),0,where)
                if label=='node': self.assertIn('region',definition,where)
                if 'crop' in definition:
                    cx,cy,cw,ch=definition['crop']
                    self.assertGreater(min(cw,ch),0,where)
                    self.assertLessEqual(cw,w,where); self.assertLessEqual(ch,h,where)  # EAB's matches(): the region holds the template
                for ex,ey,ew,eh in definition.get('exclude',[]):
                    self.assertGreater(min(ew,eh),0,where)
                    if 'crop' in definition:
                        self.assertGreaterEqual(min(ex,ey),0,where)
                        self.assertLessEqual(ex+ew,cw,where); self.assertLessEqual(ey+eh,ch,where)
                self.assertIsInstance(definition.get('threshold',.9),(int,float),where)
                self.assertIsInstance(definition.get('max_color_error',.09),(int,float),where)
                self.assertTrue(all(definition.get('match_scales',[1])),where)
    def test_every_marker_the_flow_names_is_defined(self):
        node,recruit=layouts()
        for event in node['events']:
            for key in ('state_marker','result_marker'):
                if key in event: self.assertIn(event[key],node['markers'],(event['id'],key))
            for choice in event.get('choices',[]): self.assertIn(choice['choice_marker'],node['markers'],event['id'])
        for marker in node['event_result_markers']: self.assertIn(marker,node['markers'])
        for role in recruit['classes'].values():
            for key in ('anchor','header','completed_icon'): self.assertIn(role[key],recruit['markers'],(role['label'],key))
        for hero_id,hero in recruit['heroes'].items():
            for key in ('portrait','selected','completed_name'): self.assertIn(hero[key],recruit['markers'],(hero_id,key))
            self.assertIn(hero['class'],recruit['classes'],hero_id)
            self.assertIn(hero['element']+('_1' if hero['element']+'_1' in recruit['markers'] else '_2'),recruit['markers'],hero_id)
    def test_the_layouts_are_eab_s_unchanged(self):
        checkout=os.environ.get('EAB_CHECKOUT')
        if not checkout or not (Path(checkout)/'src/chaos/node_layout.json').is_file():
            self.skipTest('set EAB_CHECKOUT to a checkout of pelierze/EAB')
        for name in ('node_layout.json','recruitment_layout.json'):
            self.assertEqual((DATA/name).read_bytes(),(Path(checkout)/'src/chaos'/name).read_bytes(),name)

class Shipped(unittest.TestCase):
    def test_one_image_per_entry(self):
        self.assertEqual({path.stem for path in IMAGES.glob('*.png')},entries())
    def test_the_agent_reads_them_from_one_archive(self):
        self.assertTrue(ARCHIVE.is_file())

if __name__=='__main__': unittest.main()
