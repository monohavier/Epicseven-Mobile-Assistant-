"""The sessions of the slices (agent/eabmobile/maa/action.py: `ScriptSlice`, the shape of the shop, the exploration,
the event and the penguin nest): a script is one action and keeps its session across the host's calls — but only while
the task that runs it goes on. The host calls again the moment a slice returns; a session not called for
`IDLE_SECONDS` was left by a task that ended between two slices (a stop landing in the moment after one returned),
and the next task begins a session of its own."""
import sys, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'resource-project' / 'agent'))
try:
    from eabmobile.maa.action import IDLE_SECONDS, ScriptSlice
    from eabmobile.machine import RunState
    WHY = None
except ImportError as exc:   # the engine's Python package is not here: these tests wait for it
    ScriptSlice, IDLE_SECONDS, RunState, WHY = object, 0.0, None, str(exc)


class Session:
    """A session that goes on for two slices and ends on the third."""

    def __init__(self):
        self.calls = 0
        self.status = SimpleNamespace(summary=lambda: 'COMPLETED · 가짜 2회', state=RunState.COMPLETED)

    @property
    def terminal(self):
        return self.calls >= 3

    def advance(self):
        self.calls += 1
        return not self.terminal


class Adapter:
    def bind(self, *bindings):
        self.bindings = bindings


class Context:
    class tasker:
        controller, stopping = object(), False

    def __init__(self):
        self.done = []

    def run_recognition_direct(self, *args):
        return None

    def run_action_direct(self, kind, do):
        self.done.append(kind.name)


class AScript(ScriptSlice):
    """The shape of every script's slice, with nothing of a device or a journal in it."""

    def __init__(self):
        super().__init__()
        self.sessions, self.lines = [], []

    def _start(self, context, argv):
        self._device, self._perception = Adapter(), Adapter()
        self.sessions.append(Session())
        self._runner = self.sessions[-1]

    def _log(self, line):
        self.lines.append(line)


@unittest.skipUnless(WHY is None, WHY or 'maa required (.venv)')
class TheSessionsOfSlices(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        clock = patch('time.monotonic', lambda: self.now[0])
        clock.start()
        self.addCleanup(clock.stop)
        self.action = AScript()

    def test_slices_that_follow_at_once_are_one_session(self):
        context = Context()
        for _ in range(3):
            self.assertIs(self.action.run(context, None), True)
        self.assertEqual((len(self.action.sessions), self.action.sessions[0].calls, context.done), (1, 3, ['StopTask']))

    def test_a_session_called_again_within_the_idle_while_is_the_same(self):
        # the while is sixty seconds (v0.3.13's choice): in real seconds, not as a multiple of the constant — a
        # constant of forever would then pass here too (v0.3.14 found the tests tied to the constant that way)
        self.assertEqual(IDLE_SECONDS, 60.0)
        context = Context()
        self.assertIs(self.action.run(context, None), True)
        self.now[0] += 59
        self.assertIs(self.action.run(context, None), True)
        self.assertEqual((len(self.action.sessions), self.action.sessions[0].calls), (1, 2))

    def test_a_session_left_by_a_task_that_ended_between_two_slices_is_not_gone_on_with(self):
        """The task that ran the first slice ended there, and a long while after it another task begins: it begins a
        session of its own (the settings it was asked with, from its first step) — the earlier one's is not gone on with."""
        context = Context()
        self.assertIs(self.action.run(context, None), True)
        self.now[0] += 61
        self.assertIs(self.action.run(Context(), None), True)
        self.assertEqual([session.calls for session in self.action.sessions], [1, 1])

    def test_a_session_that_ended_is_handed_to_no_task_whatever_the_while(self):
        context = Context()
        for _ in range(3):
            self.action.run(context, None)
        self.now[0] += 1
        self.assertIs(self.action.run(Context(), None), True)
        self.assertEqual([session.calls for session in self.action.sessions], [3, 1])


if __name__ == '__main__':
    unittest.main()
