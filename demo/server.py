"""Local-only functional UI prototype. No external dependencies."""
import json, sys, threading, time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'resource-project'/'agent'))
from engine import Session, Settings, FixtureController, State
class App:
    def __init__(self):
        self.lock=threading.Lock(); self.session=Session(Settings(),FixtureController()); self.history=[]
    def action(self, command, payload):
        with self.lock:
            if command=='start':
                if self.session.state in (State.RUNNING,State.PAUSED): raise ValueError('이미 실행 중')
                candidate=Session(Settings(**payload['settings']),FixtureController(payload.get('scenario','normal')))
                if self.session.state!=State.IDLE: self.history=(self.history+[self.session.snapshot()])[-10:]
                self.session=candidate; self.session.start()
            elif command in ('pause','resume','stop'): getattr(self.session,command)()
            else: raise ValueError('Unknown command')
            return self.status_unlocked()
    def status_unlocked(self): return {**self.session.snapshot(),'history':self.history[-10:]}
    def status(self):
        with self.lock: return self.status_unlocked()
    def tick(self):
        with self.lock: self.session.step()
app=App()
class Handler(BaseHTTPRequestHandler):
    def send(self,status,body,ctype='application/json; charset=utf-8'):
        if not isinstance(body,bytes): body=json.dumps(body,ensure_ascii=False).encode()
        self.send_response(status); self.send_header('Content-Type',ctype); self.send_header('Content-Length',str(len(body))); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path=='/': self.send(200,(ROOT/'demo'/'index.html').read_bytes(),'text/html; charset=utf-8')
        elif self.path=='/api/status': self.send(200,app.status())
        else: self.send(404,{'error':'Not found'})
    def do_POST(self):
        if not self.path.startswith('/api/'): self.send(404,{'error':'Not found'}); return
        try:
            if self.headers.get_content_type()!='application/json': raise ValueError('JSON required')
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=8192: raise ValueError('Invalid body size')
            p=json.loads(self.rfile.read(n)); self.send(200,app.action(self.path[5:],p))
        except (ValueError,TypeError,KeyError) as e: self.send(400,{'error':str(e)})
    def log_message(self,*args): pass

def loop():
    while True: time.sleep(.5); app.tick()
if __name__=='__main__':
    threading.Thread(target=loop,daemon=True).start()
    port=int(sys.argv[1]) if len(sys.argv)>1 else 8765
    print(f'Open http://127.0.0.1:{port}',flush=True)
    ThreadingHTTPServer(('127.0.0.1',port),Handler).serve_forever()
