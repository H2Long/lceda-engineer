import unittest
from scripts.sense import estimate


class SenseTest(unittest.TestCase):
    def calc(self, **kwargs):
        params = dict(milliohm=20, gain=50, ref=1.65, low=.1, high=3.2)
        return estimate(**{**params, **kwargs})

    def test_peak_vs_rms(self):
        self.assertAlmostEqual(self.calc(peak=1.3)["min_v"], .35)
        self.assertFalse(self.calc(sine_rms=1.3)["within_window"])
        lower = self.calc(sine_rms=1.3, milliohm=10)
        self.assertTrue(lower["within_window"])
        self.assertAlmostEqual(lower["max_v"], 2.56924, places=4)
        self.assertEqual(lower["volts_per_amp"], .5)

    def test_limiting_side(self):
        self.assertAlmostEqual(self.calc(peak=1, ref=1)["margin_v"], -.1)
        self.assertAlmostEqual(self.calc(peak=1, ref=2.5)["margin_v"], -.3)

    def test_invalid(self):
        for args in ({}, dict(peak=1, sine_rms=1), dict(peak=float("nan")),
                     dict(peak=-1), dict(peak=1, milliohm=0), dict(peak=1, high=.1)):
            with self.assertRaises(ValueError):
                self.calc(**args)
