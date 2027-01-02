"""Unit test radio autoplay tanpa jaringan."""
import unittest

from core.resolver import Resolver, Track


class _Fake:
    """Ini berfungsi untuk meniru YTMusic.get_watch_playlist."""

    def get_watch_playlist(self, **_kw):
        """Mengembalikan bentuk data seperti ytmusicapi (termasuk duplikat dan entri kosong)."""
        row = lambda v: {"videoId": v, "title": v, "length": "3:05", "artists": [{"name": "X"}], "thumbnail": []}
        return {"tracks": [row("seed"), row("old"), row("new1"), row("new1"), {}, row("new2")]}


class RadioTest(unittest.TestCase):
    """Ini berfungsi untuk menguji penyaringan dan penanganan gagal Resolver.radio."""

    def test_filter(self):
        """Lagu asal, yang baru diputar, dan duplikat dilewati."""
        r = Resolver({})
        r._get_ytm = _Fake
        out = r.radio(Track("seed", "s", "c", 1, "music"), ["old"])
        self.assertEqual([t.video_id for t in out], ["new1", "new2"])
        self.assertEqual((out[0].duration, out[0].kind), (185, "music"))

    def test_network_error(self):
        """Gagal jaringan menghasilkan daftar kosong dan log."""
        r = Resolver({})
        r._get_ytm = lambda: (_ for _ in ()).throw(OSError("offline"))
        with self.assertLogs("raaplay.resolver", "WARNING"):
            self.assertEqual(r.radio(Track("seed", "s", "c", 1)), [])


if __name__ == "__main__":
    unittest.main()
