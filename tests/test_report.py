"""How an unexpected failure is reported: one line for the task log (the host stops showing an agent's output after
15 lines in 2 seconds, and a traceback is longer), the traceback for the debug file only."""
import logging, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
from eabmobile import report
from eabmobile.report import TRACE, describe, failure
from eabmobile.settings import ShopSettings

def refused():
    """The exception as the code catches it, traceback included (unittest's assertRaises hands it over without one)."""
    try:
        return ShopSettings(max_gold=-1)
    except ValueError as exc:
        return exc

class Describe(unittest.TestCase):
    def test_names_the_exception_and_where_this_code_raised_it(self):
        self.assertRegex(describe(refused()),r'^ValueError: max_gold: .+ \(settings\.py:\d+ __post_init__\)$')
    def test_an_exception_from_a_library_names_the_library_frame(self):
        def nothing():
            try:
                len(None)
            except TypeError as exc:
                return exc
        line=sys._getframe().f_lineno-3
        self.assertEqual(describe(nothing()),f"TypeError: object of type 'NoneType' has no len() (test_report.py:{line} nothing)")

class Failure(unittest.TestCase):
    def test_the_task_log_gets_one_line_and_nothing_to_print_a_traceback_from(self):
        with self.assertLogs('eabmobile',level='ERROR') as logged: failure('내부 오류',refused())
        self.assertEqual(len(logged.records),1); self.assertIsNone(logged.records[0].exc_info)
        self.assertRegex(logged.output[0],r'^ERROR:eabmobile:내부 오류: ValueError: max_gold: .+ \(settings\.py:\d+ __post_init__\)$')
    def test_the_traceback_goes_to_the_debug_file_logger_only(self):
        into=tempfile.TemporaryDirectory(); self.addCleanup(into.cleanup)
        handler=logging.FileHandler(Path(into.name)/'eabmobile.log',encoding='utf-8')
        TRACE.addHandler(handler); self.addCleanup(handler.close); self.addCleanup(TRACE.removeHandler,handler)
        with self.assertLogs('eabmobile',level='ERROR') as logged: failure('내부 오류',refused())
        text=(Path(into.name)/'eabmobile.log').read_text(encoding='utf-8')
        self.assertEqual(len(logged.records),1)                          # one line on the task log
        self.assertIn('Traceback (most recent call last):',text)           # the whole of it in the file
        self.assertIn('settings.py',text); self.assertIn('ValueError: max_gold',text)
        self.assertFalse(TRACE.propagate)                                   # and by no other way

if __name__=='__main__': unittest.main()
