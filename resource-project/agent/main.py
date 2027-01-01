"""MaaFramework Agent entry: lobby entry, smoke probe, secret-shop, penguin, exploration and event slices, and e7gear's judgment of the gear box. Gameplay input only through the entry and the slices."""
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from engine import Settings, Session, FixtureController, State

def smoke():
    session=Session(Settings(target=3),FixtureController()); session.start()
    for _ in range(20):
        if session.state!=State.RUNNING: break
        session.step()
    return session.state==State.COMPLETED and session.result.refreshes==3

def configure_logging():
    """로그를 표준 출력과 debug/eabmobile.log 에 남긴다(호스트 로그 내보내기 logs.include 에 포함). 표준 출력인 이유: 호스트는
    에이전트가 표준 오류에 찍은 줄을 모두 빨간 오류(RunLogKind.AgentError)로 보여 준다(RunLogComposer.kt)."""
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(name)s: %(message)s',stream=sys.stdout)
    Path('debug').mkdir(exist_ok=True)
    handler=RotatingFileHandler('debug/eabmobile.log',maxBytes=1_000_000,backupCount=1,encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s'))
    logger=logging.getLogger('eabmobile'); logger.addHandler(handler); logger.setLevel(logging.INFO)
    # Tracebacks of unexpected failures go to the file by this logger only (eabmobile/report.py): the host stops
    # showing an agent's output after 15 lines in 2 seconds, and a traceback printed whole hides its own cause.
    trace=logging.getLogger('eabmobile.trace'); trace.addHandler(handler); trace.setLevel(logging.ERROR); trace.propagate=False

def main():
    if len(sys.argv)<2: raise SystemExit('Agent identifier required')
    from maa.agent.agent_server import AgentServer
    from maa.custom_action import CustomAction
    from maa.toolkit import Toolkit
    from eabmobile.maa.action import EnterLobby, EventSlice, ExplorationSlice, GamePrepare, GearJudgeSlice, PenguinSlice, SecretShopSlice, ShopNavigate
    @AgentServer.custom_action('EabPrototypeSmoke')
    class Smoke(CustomAction):
        def run(self, context, argv):
            ok=smoke()
            path=Path('debug/eab-prototype.log'); path.parent.mkdir(exist_ok=True)
            with path.open('a',encoding='utf-8') as f: f.write(f'Python fixture smoke: {ok}\n')
            return ok
    AgentServer.register_custom_action('GamePrepare',GamePrepare())
    AgentServer.register_custom_action('EnterLobby',EnterLobby())
    AgentServer.register_custom_action('ShopNavigate',ShopNavigate())
    AgentServer.register_custom_action('SecretShopSlice',SecretShopSlice())
    AgentServer.register_custom_action('PenguinSlice',PenguinSlice())
    AgentServer.register_custom_action('ExplorationSlice',ExplorationSlice())
    AgentServer.register_custom_action('EventSlice',EventSlice())
    AgentServer.register_custom_action('GearJudgeSlice',GearJudgeSlice())
    Toolkit.init_option('./')
    configure_logging()
    if AgentServer.start_up(sys.argv[-1]) is False: raise SystemExit('AgentServer failed')
    try: AgentServer.join()
    finally: AgentServer.shut_down()

if __name__=='__main__': main()
