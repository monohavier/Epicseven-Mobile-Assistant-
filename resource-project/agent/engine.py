"""Platform-independent, deterministic shop simulator; NOT the upstream EAB engine."""
from dataclasses import dataclass, asdict
from enum import Enum

class State(str, Enum):
    IDLE='IDLE'; RUNNING='RUNNING'; PAUSED='PAUSED'; COMPLETED='COMPLETED'; CANCELLED='CANCELLED'; FAILED='FAILED'

@dataclass(frozen=True)
class Settings:
    target: int = 20
    max_skystones: int = 60
    max_gold: int = 2000000
    mystic: bool = True
    covenant: bool = True
    def __post_init__(self):
        for field, lo, hi in [('target',1,1000),('max_skystones',0,3000),('max_gold',0,1000000000)]:
            value=getattr(self,field)
            if type(value) is not int or not lo <= value <= hi:
                raise ValueError(f'{field}: {lo}–{hi} 정수 필요')
        if type(self.mystic) is not bool or type(self.covenant) is not bool:
            raise ValueError('구매 옵션은 boolean 필요')

@dataclass(frozen=True)
class Offer:
    id: str
    item: str
    qty: int
    gold: int

@dataclass
class Result:
    refreshes: int = 0
    skystones: int = 0
    gold: int = 0
    mystic: int = 0
    covenant: int = 0
    uncertain: int = 0

class FixtureController:
    """Fake controller. No game interaction or network. All prices/rates are fixtures."""
    def __init__(self, scenario='normal'):
        if scenario not in ('normal','unknown','permission','ambiguous'):
            raise ValueError('지원하지 않는 시나리오')
        self.scenario=scenario; self.generation=0; self.purchased=set(); self.calls=[]
    def capture(self):
        if self.scenario=='permission' and self.generation>=3: raise RuntimeError('ERR_PERMISSION')
        if self.scenario=='unknown' and self.generation>=3: raise RuntimeError('ERR_UNKNOWN_SCREEN')
        i=self.generation
        offers=[]
        if i%3==1: offers.append(Offer(f'{i}:m','mystic',50,280000))
        if i%2==0 and i>0: offers.append(Offer(f'{i}:c','covenant',5,184000))
        return [x for x in offers if x.id not in self.purchased]
    def refresh(self):
        self.calls.append(('refresh',self.generation)); self.generation+=1; return True
    def purchase(self, offer):
        if offer.id in self.purchased: raise RuntimeError('ERR_DUPLICATE')
        self.calls.append(('purchase',offer.id)); self.purchased.add(offer.id)
        return None if self.scenario=='ambiguous' else True

class Session:
    """One step = at most one mutation. Caller serializes commands and steps."""
    def __init__(self, settings, controller):
        self.settings=settings; self.controller=controller; self.result=Result(); self.state=State.IDLE
        self.reason=''; self.logs=[]; self.confirmed=set(); self.pending=None
    def log(self, msg): self.logs.append(msg)
    def start(self):
        if self.state!=State.IDLE: raise ValueError('이미 시작된 세션')
        self.state=State.RUNNING; self.log('시뮬레이션 시작 (실제 게임 입력 없음)')
    def pause(self):
        if self.state==State.RUNNING: self.state=State.PAUSED; self.log('일시정지')
    def resume(self):
        if self.state==State.PAUSED: self.state=State.RUNNING; self.log('재개')
    def stop(self):
        if self.state in (State.RUNNING,State.PAUSED): self.finish(State.CANCELLED,'USER_STOP')
    def finish(self,state,reason):
        self.state=state; self.reason=reason; self.log(f'{state.value}: {reason}')
    def step(self):
        if self.state!=State.RUNNING: return
        r,s=self.result,self.settings
        try:
            offers=self.controller.capture()
            for o in offers:
                if o.id in self.confirmed or not getattr(s,o.item): continue
                if r.gold+o.gold>s.max_gold:
                    self.finish(State.COMPLETED,'GOLD_LIMIT'); return
                self.pending=o.id
                ok=self.controller.purchase(o)
                if ok is not True:
                    r.uncertain+=1; self.finish(State.FAILED,'ERR_TRANSACTION_UNKNOWN'); return
                self.confirmed.add(o.id); self.pending=None; r.gold+=o.gold
                setattr(r,o.item,getattr(r,o.item)+o.qty)
                self.log(f'확인된 모의 구매: {o.item} +{o.qty}'); return
            if r.refreshes>=s.target:
                self.finish(State.COMPLETED,'TARGET_REACHED'); return
            if r.skystones+3>s.max_skystones:
                self.finish(State.COMPLETED,'SKYSTONE_LIMIT'); return
            self.pending='refresh'
            if self.controller.refresh() is not True:
                r.uncertain+=1; self.finish(State.FAILED,'ERR_TRANSACTION_UNKNOWN'); return
            self.pending=None; r.refreshes+=1; r.skystones+=3
            self.log(f'모의 갱신 {r.refreshes}/{s.target}')
        except Exception as exc:
            if self.pending is not None: r.uncertain+=1
            self.finish(State.FAILED,str(exc))
    def snapshot(self):
        return {'state':self.state.value,'reason':self.reason,'settings':asdict(self.settings),
                'result':asdict(self.result),'pending':self.pending,'logs':self.logs[-60:]}
