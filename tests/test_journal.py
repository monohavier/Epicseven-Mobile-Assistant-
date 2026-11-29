import json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile.journal import Journal, TxStatus

class JournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'config'/'eabmobile'/'journal.jsonl'
    def tearDown(self): self.tmp.cleanup()
    def status_of(self,tx):
        return {r['tx']:r['status'] for r in Journal(self.path).read() if r.get('tx')}.get(tx)
    def test_pending_is_on_disk_after_open(self):
        tx=Journal(self.path).open_transaction('s1','purchase','mystic_medal',7,280000,0)
        record=Journal(self.path).read()[-1]
        self.assertEqual((record['tx'],record['status'],record['frame'],record['cost_gold'],record['session']),(tx,'pending',7,280000,'s1'))
    def test_close_updates_the_last_status(self):
        journal=Journal(self.path); tx=journal.open_transaction('s1','refresh',None,3,0,3)
        journal.close_transaction(tx,TxStatus.CONFIRMED)
        self.assertEqual(self.status_of(tx),'confirmed')
        self.assertEqual(journal.count('s1','refresh',TxStatus.CONFIRMED),1)
        self.assertEqual(journal.count('s1','refresh',TxStatus.PENDING),0)
    def test_previous_session_pending_becomes_uncertain(self):
        journal=Journal(self.path)
        stale=journal.open_transaction('s1','purchase','mystic_medal',1,280000,0)
        done=journal.open_transaction('s1','refresh',None,2,0,3); journal.close_transaction(done,TxStatus.CONFIRMED)
        rejected=journal.open_transaction('s1','purchase','covenant_bookmark',4,184000,0); journal.close_transaction(rejected,TxStatus.REJECTED)
        self.assertEqual(Journal(self.path).start_session('s2',{'refresh_count':5}),1)
        self.assertEqual(self.status_of(stale),'uncertain'); self.assertEqual(self.status_of(done),'confirmed'); self.assertEqual(self.status_of(rejected),'rejected')
        self.assertEqual(Journal(self.path).start_session('s3',{}),0)
    def test_current_session_pending_is_left_alone(self):
        journal=Journal(self.path); journal.start_session('s1',{})
        tx=journal.open_transaction('s1','purchase','mystic_medal',1,280000,0)
        journal.start_session('s1',{})
        self.assertEqual(self.status_of(tx),'pending')
    def test_session_records(self):
        journal=Journal(self.path); journal.start_session('s1',{'refresh_count':2})
        journal.finish_session('s1',{'state':'COMPLETED','reason':'TARGET_REACHED'})
        events=[r for r in journal.read() if r.get('kind')=='session']
        self.assertEqual([e['event'] for e in events],['start','finish'])
        self.assertEqual(events[0]['settings'],{'refresh_count':2}); self.assertEqual(events[1]['result']['state'],'COMPLETED')
    def test_damaged_line_is_ignored(self):
        journal=Journal(self.path); journal.append({'tx':'a','status':'pending'})
        with self.path.open('a',encoding='utf-8') as handle: handle.write('{not json\n[1,2]\n\n')
        self.assertEqual(len(journal.read()),1)
    def test_rotation_at_the_size_cap(self):
        journal=Journal(self.path)
        with patch.object(Journal,'MAX_BYTES',120):
            for n in (1,2,3): journal.append({'n':n,'pad':'x'*110})
        rotated=self.path.with_name('journal.1.jsonl')
        self.assertEqual([r['n'] for r in journal.read()],[3])
        self.assertEqual([r['n'] for r in Journal(rotated).read()],[2])
    def test_records_have_the_documented_fields(self):
        tx=Journal(self.path).open_transaction('s1','purchase','mystic_medal',9,280000,0)
        record=Journal(self.path).read()[0]
        self.assertEqual(sorted(record),['cost_gold','cost_skystones','detail','frame','item','kind','seq','session','status','ts','tx'])
        self.assertEqual(record['detail'],'')   # what a spend outside gold and Skystones cost, when there is one
        spent=Journal(self.path).open_transaction('s1','purchase','future_investment',3,0,0,detail='파편 184')
        self.assertEqual(Journal(self.path)._transactions()[spent]['detail'],'파편 184')
        json.dumps(record)

if __name__=='__main__': unittest.main()
