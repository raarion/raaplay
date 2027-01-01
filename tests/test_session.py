"""Unit test sesi. Jalankan: python3 -m unittest discover -s tests"""
import tempfile
import unittest
from pathlib import Path

from core.resolver import Track
from core.session import Session, SessionStore


class SessionTest(unittest.TestCase):
    """Ini berfungsi untuk menguji SessionStore (core/session.py): normal, kosong, korup."""

    def setUp(self):
        """Ini berfungsi untuk menyiapkan folder sementara per test."""
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "session.json"

    def test_roundtrip(self):
        """Semua field kembali utuh setelah simpan dan muat."""
        t = Track("abcdefghijk", "Judul é", "Artis", 200, "music", "")
        s = Session([t], [t], t, 42.5, 33)
        self.assertTrue(SessionStore(self.path).save(s))
        self.assertEqual(SessionStore(self.path).load(80), s)

    def test_missing(self):
        """Berkas belum ada: sesi kosong dengan volume bawaan."""
        self.assertEqual(SessionStore(self.path).load(70), Session(volume=70))

    def test_corrupt_is_backed_up(self):
        """JSON rusak dicadangkan, bukan dihapus."""
        for bad in ("{oops", "[]", '{"version":1,"queue":5}', '{"version":1,"volume":1e999}'):
            self.path.write_text(bad)
            with self.assertLogs("raaplay.session", "WARNING"):
                self.assertEqual(SessionStore(self.path).load(80), Session())
            self.assertEqual(self.path.with_name("session.json.corrupt").read_text(), bad)

    def test_bad_entry_skipped(self):
        """Satu lagu rusak tidak membuang lagu lain; posisi tanpa lagu diabaikan."""
        self.path.write_text('{"version":1,"position":9,"volume":500,"queue":[{"video_id":"x"},'
                             '{"video_id":"abcdefghijk","title":"a","creator":"b"}]}')
        with self.assertLogs("raaplay.session", "WARNING"):
            s = SessionStore(self.path).load(80)
        self.assertEqual((len(s.queue), s.position, s.volume), (1, 0.0, 100))


if __name__ == "__main__":
    unittest.main()
