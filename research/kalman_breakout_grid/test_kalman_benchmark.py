import unittest
from baseline import Tick
from kalman_benchmark import predictions,random_walk,replay,MODELS
from kalman_covariance import BASELINE

class BenchmarkTests(unittest.TestCase):
    def test_random_walk_exact(self):
        r=random_walk([list(range(60))])
        self.assertEqual(r,dict(n=40,rmse=1.,mae=1.))
    def test_future_prefix_invariance(self):
        z=list(range(60))
        a=predictions(z,*BASELINE)
        b=predictions(z[:30]+[1000]*30,*BASELINE)
        self.assertEqual({k:v for k,v in a.items() if k<=30},{k:v for k,v in b.items() if k<=30})
    def test_first_update(self):
        self.assertEqual(predictions([0.,6.],1.,4.)[2],(2.,1))
    def test_replay_identical_covariance(self):
        ticks=[Tick(i*15,100+i*.0001,100+i*.0001+.0001) for i in range(240)]
        r=replay(ticks,BASELINE)
        self.assertEqual(len(r),8)
        for fee in (.25,.5):
            a,b=[v for v in r if v["fee"]==fee and v["model"] in ("fixed","fitted")]
            self.assertEqual({k:v for k,v in a.items() if k!="model"},{k:v for k,v in b.items() if k!="model"})
