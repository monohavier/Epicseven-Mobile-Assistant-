"""Where the agent's log lines go, and what the entry actions say about the screen. The host's run log shows
every line the agent prints on standard error in red as an error (RunLogComposer.kt: fromStderr -> AgentError),
so ordinary messages must go to standard output."""
import io, logging, os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'resource-project'/'agent'))
try:
    import main
    WHY=None
except Exception as exc:  # noqa: BLE001
    main=None; WHY=str(exc)

class LogStream(unittest.TestCase):
    def test_log_lines_go_to_standard_output_and_the_debug_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, eab = logging.getLogger(), logging.getLogger('eabmobile')
            saved = (list(root.handlers), root.level, list(eab.handlers), eab.level)
            cwd = os.getcwd(); out, err, real = io.StringIO(), io.StringIO(), (sys.stdout, sys.stderr)
            try:
                os.chdir(tmp); sys.stdout, sys.stderr = out, err
                main.configure_logging()
                logging.getLogger('eabmobile.entry').warning('로그 줄')
            finally:
                sys.stdout, sys.stderr = real; os.chdir(cwd)
                for handler in list(root.handlers) + list(eab.handlers): handler.close()
                root.handlers[:], root.level, eab.handlers[:], eab.level = saved[0], saved[1], saved[2], saved[3]
            self.assertIn('WARNING eabmobile.entry: 로그 줄', out.getvalue())
            self.assertEqual(err.getvalue(), '')
            self.assertIn('로그 줄', (Path(tmp)/'debug'/'eabmobile.log').read_text(encoding='utf-8'))

if __name__=='__main__': unittest.main()
