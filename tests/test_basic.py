import os
import tempfile
import time
import unittest

from sivrtse import hints, server
from sivrtse.scanner import Scanner, SMALL_FILE_LIMIT


def write(path, size):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(os.urandom(size))


class ScanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        write(os.path.join(self.tmp, "a", "big.bin"), 3 * SMALL_FILE_LIMIT)
        write(os.path.join(self.tmp, "a", "small.txt"), 1000)
        write(os.path.join(self.tmp, "b", "node_modules", "x.js"), 2 * SMALL_FILE_LIMIT)
        self.s = Scanner()
        self.s.start(self.tmp)
        while self.s.state == "scanning":
            time.sleep(0.05)

    def test_sizes(self):
        self.assertEqual(self.s.state, "done")
        root = self.s.root
        a = self.s.find(os.path.join(self.tmp, "a"))
        self.assertEqual(a.count, 2)
        self.assertGreaterEqual(a.size, 3 * SMALL_FILE_LIMIT)
        self.assertEqual(root.size, sum(c.size for c in root.children.values()) + root.small_size)

    def test_hint_and_json(self):
        d = server.node_json(self.s.root, 2, time.time())
        b = [c for c in d["children"] if c["name"] == "b"][0]
        nm = [c for c in b["children"] if c["name"] == "node_modules"][0]
        self.assertEqual(nm["hint"]["level"], "safe")

    def test_remove_updates_sizes(self):
        a = self.s.find(os.path.join(self.tmp, "a"))
        big = a.children["big.bin"]
        before = self.s.root.size
        self.s.remove(big)
        self.assertEqual(self.s.root.size, before - big.size)

    def test_protected(self):
        self.assertIsNotNone(server.can_delete(self.s.root))
        self.assertTrue(hints.is_system_path("/usr/bin") or os.name == "nt")


class AppIndexTest(unittest.TestCase):
    def test_matching(self):
        idx = hints.AppIndex()
        idx.loaded_at = time.time()
        idx.ids = {"com.google.chrome", "com.tinyspeck.slackmacgap"}
        idx.words = {"googlechrome", "chrome", "google", "slack", "tinyspeck"}
        self.assertTrue(idx.is_installed("Google"))
        self.assertTrue(idx.is_installed("com.google.Chrome"))
        self.assertTrue(idx.is_installed("com.apple.Safari"))
        self.assertTrue(idx.is_installed("com.tinyspeck.slackmacgap.ShipIt"))
        self.assertFalse(idx.is_installed("com.skype.skype"))
        self.assertFalse(idx.is_installed("Zoom"))


if __name__ == "__main__":
    unittest.main()
