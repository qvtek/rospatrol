import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from netcheck import NetCheck, parse_hosts  # noqa: E402


class NetCheckTest(unittest.TestCase):
    def make(self, seq):
        calls = []
        n = NetCheck([("x", 1)], ttl=0, on_change=lambda up, since: calls.append(up))
        it = iter(seq)
        n._probe = lambda: next(it)
        return n, calls

    def test_parse(self):
        self.assertEqual([("1.1.1.1", 443), ("8.8.8.8", 53)], parse_hosts("1.1.1.1:443, 8.8.8.8:53"))
        self.assertEqual([], parse_hosts("off"))
        self.assertEqual([], parse_hosts(""))

    def test_never_online_never_blocks(self):
        # máy không cho ra Internet: không bao giờ coi là "mất mạng", cảnh báo chạy như cũ
        n, calls = self.make([False, False, False])
        self.assertTrue(n.online())
        self.assertTrue(n.online())
        self.assertEqual([], calls)

    def test_down_then_up(self):
        n, calls = self.make([True, False, False, True])
        self.assertTrue(n.online())
        self.assertFalse(n.online())
        self.assertFalse(n.online())
        self.assertTrue(n.online())
        self.assertEqual([False, True], calls)   # báo 1 lần lúc mất, 1 lần lúc có lại

    def test_off(self):
        self.assertTrue(NetCheck([]).online())


if __name__ == "__main__":
    unittest.main()
