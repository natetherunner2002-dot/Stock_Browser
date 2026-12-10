"""Volume-spike signals: no lookahead, sides, and filters. No network."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from predictors import volume_spikes as VS  # noqa: E402
from predictors.signal_lab import Market  # noqa: E402
from tests.test_signal_lab import fake_bars  # noqa: E402


class TestVolumeSpikes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = Market(fake_bars())

    def test_no_lookahead(self):
        cut = 380
        mt = self.m.truncated(cut)
        for kind in VS.KINDS:
            for measure in ("ratio", "z"):
                full = {(e.t, e.sym) for e in VS.spikes(self.m, kind, 1.5, measure) if e.t <= cut}
                part = {(e.t, e.sym) for e in VS.spikes(mt, kind, 1.5, measure)}
                self.assertEqual(full, part, (kind, measure))

    def test_sides_and_filters(self):
        self.assertTrue(all(e.side == -1 for e in VS.spikes(self.m, "down_short", 1.5)))
        self.assertTrue(all(e.side == +1 for e in VS.spikes(self.m, "up", 1.5)))
        a = {(e.t, e.sym) for e in VS.spikes(self.m, "up", 1.5)}
        b = {(e.t, e.sym) for e in VS.spikes(self.m, "up", 1.5, filt="trend")}
        self.assertTrue(b <= a)


if __name__ == "__main__":
    unittest.main()
