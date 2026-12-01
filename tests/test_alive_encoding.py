"""teamctl._alive must not depend on the console code page: on Chinese Windows tasklist prints GBK, and
Python 3.15 defaults to UTF-8 mode, so decoding its output as text crashed Studio start-up."""
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'client'))
import teamctl as C  # noqa: E402


class AliveEncoding(unittest.TestCase):
    def fake(self, stdout):
        return lambda *a, **k: subprocess.CompletedProcess(a[0], 0, stdout=stdout, stderr=b'')

    @unittest.skipUnless(os.name == 'nt', 'tasklist path is Windows only')
    def test_gbk_tasklist_output(self):
        found = 'python.exe                   34556 Console                    1     41,232 K\r\n'.encode('gbk')
        missing = '信息: 没有运行的任务匹配指定标准。\r\n'.encode('gbk')
        with patch.object(subprocess, 'run', self.fake(found)):
            self.assertTrue(C._alive(34556))
        with patch.object(subprocess, 'run', self.fake(missing)):
            self.assertFalse(C._alive(34556))

    @unittest.skipUnless(os.name == 'nt', 'tasklist path is Windows only')
    def test_real_tasklist(self):
        self.assertTrue(C._alive(os.getpid()))
        self.assertFalse(C._alive(4_000_000))


if __name__ == '__main__':
    unittest.main()
