"""Windows taskbar branding is cosmetic: it must never raise or block Studio start-up."""
import os
import sys
import unittest
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'client')]
import agent_studio as S


class TaskbarBrand(unittest.TestCase):
    def test_no_matching_window_is_harmless(self):
        self.assertFalse(S.brand_window('TeamAgent-no-such-window-' + str(os.getpid())))

    @unittest.skipUnless(os.name == 'nt', 'Windows taskbar only')
    def test_process_identity(self):
        import ctypes
        S.taskbar_identity()
        value = ctypes.c_wchar_p()
        ctypes.windll.shell32.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(value))
        self.assertEqual(value.value, S.APP_ID)

    def test_relaunch_command_quotes_paths(self):
        self.assertEqual(S.subprocess_list(['C:/Program Files/py.exe', 'a b.py']), '"C:/Program Files/py.exe" "a b.py"')


if __name__ == '__main__':
    unittest.main()
