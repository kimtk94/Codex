import unittest
import math
from baseline import Tick
from kalman_covariance import closes,score,fit,compare,metrics,BASELINE

class CalibrationTests(unittest.TestCase):
    def test_score_manual_first_scored_prediction(self):
        z=[0.]*20+[2.]
        p=1.
        for _ in range(19):
            p=(p+1)*4/(p+5)
        var=p+5
        out=score(z,1.,4.)
        self.assertEqual(out["n"],1)
        self.assertAlmostEqual(out["nll"],.5*(math.log(2*math.pi*var)+4/var))
        self.assertAlmostEqual(out["nis"],4/var)
    def test_late_data_does_not_change_parameters(self):
        a=[[float(i%3) for i in range(60)]]
        x=compare(a,[[float(i) for i in range(60)]])
        y=compare(a,[[float(i*100) for i in range(60)]])
        self.assertEqual((x["q"],x["r"]),(y["q"],y["r"]))
        self.assertLessEqual(x["early_fitted"]["mean_nll"],x["early_fixed"]["mean_nll"])
    def test_contiguous_hour_and_scale(self):
        t=[Tick(i*60,100+i,100+i) for i in range(60)]
        self.assertAlmostEqual(closes(t)[-1],5900.)
        self.assertEqual(len(closes(t)),60)
        with self.assertRaises(ValueError):
            closes(t[:5]+t[6:])
    def test_invalid_covariance(self):
        with self.assertRaises(ValueError):
            score([0.]*60,0.,4.)
        with self.assertRaises(ValueError):
            metrics([], *BASELINE)
