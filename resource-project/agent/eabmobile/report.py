"""How an unexpected failure is reported.

The host stops showing an agent's output once it prints 15 lines in 2 seconds (MaaFwApp, RunLogComposer.kt:
AGENT_FLOOD_THRESHOLD), and a traceback is longer than that. Printed whole, the traceback hides the one line that
names the cause — on 2026-11-28 a run failed in three seconds with "출력이 너무 많아 표시를 멈췄습니다" and the
cause (a limit refused by a range check) was never seen. So the task log gets one line: the exception and where
it was raised. The whole traceback goes to the debug file only: the logger `eabmobile.trace`, to which main.py
gives the file handler and nothing else.
"""
import logging
import traceback
from pathlib import Path

TRACE = logging.getLogger('eabmobile.trace')
TRACE.propagate = False   # never up to the task log, whatever else is configured


def describe(exc: BaseException) -> str:
    """'ValueError: max_gold: 0 이상의 정수 필요 (settings.py:49 __post_init__)': the exception, and the last frame
    of its traceback that is in this code rather than in a library or the test."""
    frames = traceback.extract_tb(exc.__traceback__)
    own = [frame for frame in frames if 'eabmobile' in frame.filename] or frames
    where = ''
    if own:
        frame = own[-1]
        where = f' ({Path(frame.filename).name}:{frame.lineno} {frame.name})'
    return f'{type(exc).__name__}: {str(exc)[:160]}{where}'


def failure(what: str, exc: BaseException) -> None:
    """`what` and the cause, as one line for the task log and the debug file; the traceback for the debug file
    only, when there is one (a handler on `eabmobile.trace`)."""
    logging.getLogger('eabmobile').error('%s: %s', what, describe(exc))
    if TRACE.handlers:
        TRACE.error(what, exc_info=exc)
