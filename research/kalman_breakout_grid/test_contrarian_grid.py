import unittest
from contrarian_grid import direction, aggregate, MODELS

class ContrarianTests(unittest.TestCase):
    def test_reverse(self):
        for s in (-2.,0.,2.):
            f={"kalman_slope_bps":s,"kalman_innovation_bps":s}
            self.assertEqual(direction("reverse_slope",f),-direction("kalman_sign",f))
            self.assertEqual(direction("reverse_innovation",f),-direction("kalman_sign",f))
    def test_innovation_separate(self):
        f={"kalman_slope_bps":1.,"kalman_innovation_bps":-1.}
        self.assertEqual(direction("reverse_slope",f),-1)
        self.assertEqual(direction("reverse_innovation",f),1)
    def test_abstain(self):
        for m in MODELS[1:]:
            self.assertEqual(direction(m,None),0)
    def test_nonfinite(self):
        for x in (float("nan"),float("inf")):
            with self.assertRaises(ValueError):
                direction("reverse_slope",{"kalman_slope_bps":x})
    def test_unknown(self):
        with self.assertRaises(ValueError): direction("unknown",None)
    def test_empty_aggregate(self):
        self.assertTrue(all(x["fills"]==0 and x["traded_hours"]==0 for x in aggregate([])))
