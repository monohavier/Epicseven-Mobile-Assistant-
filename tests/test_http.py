import json, subprocess, sys, time, unittest, urllib.request, urllib.error, socket
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class HTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with socket.socket() as s: s.bind(('127.0.0.1',0)); port=s.getsockname()[1]
        cls.base=f'http://127.0.0.1:{port}'; cls.proc=subprocess.Popen([sys.executable,str(ROOT/'demo/server.py'),str(port)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(50):
            try: cls.req('/api/status'); return
            except OSError: time.sleep(.05)
        cls.proc.terminate(); raise RuntimeError('server startup failed')
    @classmethod
    def tearDownClass(cls): cls.proc.terminate(); cls.proc.wait(timeout=5)
    @classmethod
    def req(cls,path,payload=None):
        r=urllib.request.Request(cls.base+path,data=None if payload is None else json.dumps(payload).encode(),headers={'Content-Type':'application/json'}); return json.loads(urllib.request.urlopen(r,timeout=3).read())
    def test_lifecycle(self):
        self.assertIn(b'EAB Mobile',urllib.request.urlopen(self.base).read()); s=self.req('/api/start',{'settings':{'target':40}}); self.assertEqual(s['state'],'RUNNING'); self.assertEqual(self.req('/api/pause',{})['state'],'PAUSED'); self.assertEqual(self.req('/api/resume',{})['state'],'RUNNING'); self.assertEqual(self.req('/api/stop',{})['state'],'CANCELLED'); time.sleep(.6); self.assertEqual(self.req('/api/status')['state'],'CANCELLED')
    def test_validation(self):
        with self.assertRaises(urllib.error.HTTPError) as e: self.req('/api/start',{'settings':{'target':0}})
        self.assertEqual(e.exception.code,400)
if __name__=='__main__': unittest.main()
