"""Unit test playlist (core/library.py)."""
import tempfile
import unittest
from pathlib import Path

from core.library import Library
from core.resolver import Track

A = Track("aaaaaaaaaaa", "A", "x", 10, "music", "")
B = Track("bbbbbbbbbbb", "B", "y", 20)


class LibraryTest(unittest.TestCase):
    """Ini berfungsi untuk menguji simpan, duplikat, rename, hapus, dan database rusak."""

    def setUp(self):
        """Ini berfungsi untuk database sementara per test."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "library.db"

    def test_crud(self):
        """Data bertahan antar instance; hapus playlist ikut menghapus isinya."""
        lib = Library(self.path)
        pid, name = lib.create("Favorit", [A, A])
        self.assertEqual(lib.create("Favorit")[1], "Favorit 2")
        self.assertTrue(lib.add(pid, B))
        self.assertFalse(lib.add(pid, B))
        self.assertEqual([t for _, t in Library(self.path).items(pid)], [A, B])
        self.assertTrue(lib.remove_item(lib.items(pid)[0][0]))
        self.assertTrue(lib.rename(pid, "Santai"))
        with self.assertLogs("raaplay.library", "ERROR"):
            self.assertFalse(lib.rename(pid, "Favorit 2"))
        self.assertTrue(lib.delete(pid))
        self.assertEqual(lib.items(pid), [])

    def test_corrupt_kept(self):
        """Berkas rusak tidak ditimpa dan tidak membuat crash."""
        self.path.write_bytes(b"bukan sqlite" * 50)
        with self.assertLogs("raaplay.library", "ERROR"):
            lib = Library(self.path)
            self.assertEqual(lib.playlists(), [])
            self.assertIsNone(lib.create("x"))
        self.assertTrue(self.path.read_bytes().startswith(b"bukan sqlite"))


if __name__ == "__main__":
    unittest.main()
