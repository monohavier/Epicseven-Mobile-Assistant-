import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile.errors import EabError, Reason, StopRequested
from eabmobile.maa.device import MaaDevice, RealClock
from eabmobile.ports import Frame

class Image:
    def __init__(self,shape): self.shape=shape; self.ndim=len(shape)

class FakeJob:
    def __init__(self,ok,value=None): self.ok=ok; self.value=value
    def wait(self): return self
    @property
    def succeeded(self): return self.ok
    def get(self): return self.value

class FakeController:
    def __init__(self): self.calls=[]; self.screencap_ok=True; self.input_ok=True
    def post_screencap(self): self.calls.append(('screencap',)); return FakeJob(self.screencap_ok,Image((720,1280,3)))
    def post_click(self,x,y): self.calls.append(('click',x,y)); return FakeJob(self.input_ok)
    def post_swipe(self,x1,y1,x2,y2,duration): self.calls.append(('swipe',x1,y1,x2,y2,duration)); return FakeJob(self.input_ok)

class MaaDeviceTests(unittest.TestCase):
    def setUp(self):
        self.controller=FakeController(); self.stopping=False
        self.device=MaaDevice(self.controller,lambda: self.stopping)
    def test_capture_numbers_frames(self):
        first,second=self.device.capture(),self.device.capture()
        self.assertEqual((first.seq,second.seq,first.width,first.height),(1,2,1280,720))
    def test_input_on_the_latest_frame_is_sent(self):
        frame=self.device.capture()
        self.device.tap(10,20,frame); self.device.swipe(1,2,3,4,200,frame)
        self.assertEqual(self.controller.calls[1:],[('click',10,20),('swipe',1,2,3,4,200)])
    def test_stale_frame_is_refused(self):
        first=self.device.capture(); self.device.capture()
        with self.assertRaises(EabError) as caught: self.device.tap(10,20,first)
        self.assertIs(caught.exception.reason,Reason.ERR_AGENT)
        self.assertEqual(self.controller.calls,[('screencap',),('screencap',)])
    def test_nothing_is_sent_after_a_stop(self):
        frame=self.device.capture(); self.stopping=True
        self.assertTrue(self.device.stop_requested())
        with self.assertRaises(StopRequested): self.device.tap(10,20,frame)
        with self.assertRaises(StopRequested): self.device.swipe(1,2,3,4,200,frame)
        self.assertEqual(self.controller.calls,[('screencap',)])
    def test_failed_input_is_a_controller_error(self):
        frame=self.device.capture(); self.controller.input_ok=False
        with self.assertRaises(EabError) as caught: self.device.tap(10,20,frame)
        self.assertIs(caught.exception.reason,Reason.ERR_CONTROLLER)
    def test_input_refused_while_stopping_is_a_stop(self):
        device=MaaDevice(self.controller,lambda: self.stopping); frame=device.capture()
        self.controller.input_ok=False; self.stopping=True
        with self.assertRaises(StopRequested): device.tap(10,20,frame)
    def test_failed_capture_raises_for_the_runner_to_retry(self):
        self.controller.screencap_ok=False
        with self.assertRaises(RuntimeError): self.device.capture()
    def test_bind_swaps_the_controller_between_slices(self):
        other=FakeController()
        self.device.bind(other,lambda: True)
        with self.assertRaises(StopRequested): self.device.tap(1,1,self.device.capture())
        self.assertEqual(other.calls,[('screencap',)])
    def test_real_clock(self):
        self.assertLessEqual(RealClock.now(),RealClock.now()); RealClock.sleep(0)

if __name__=='__main__': unittest.main()
