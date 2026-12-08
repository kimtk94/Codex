import unittest
import numpy as np
import pandas as pd
from alpha import labels,splits,select,selection_metrics,rank_ic,accuracy,SYMBOLS
from stability import rank_persistence,window_mask,MONTHS,WINDOWS

class Contracts(unittest.TestCase):
    def test_label_algebra_and_beta_causality(self):
        d=pd.bdate_range("2014-01-01",periods=550)
        rng=np.random.default_rng(42);b={}
        for s in sorted(set(SYMBOLS)|{"SMH","^VIX","HYG","LQD","TLT","GLD"}):
            c=pd.Series(100*np.exp(np.cumsum(rng.normal(0,.01,len(d)))),index=d)
            b[s]=pd.DataFrame({"adj_close":c,"adj_open":c*.999,"close":c,"volume":1e6})
        a=labels(b,4)
        z=a[a.gross.notna()]
        np.testing.assert_allclose(z.spy,z.gross-z.spy_forward)
        np.testing.assert_allclose(z.qqq,z.gross-z.qqq_forward)
        np.testing.assert_allclose(z.beta_spy,z.gross-z.beta*z.spy_forward)
        tail=a[a.signal_date==d[-1]]
        self.assertEqual(len(tail),len(SYMBOLS));self.assertTrue(tail.spy.isna().all())
        changed={s:x.copy() for s,x in b.items()}
        for x in changed.values():x.loc[d[500]:,"adj_close"]*=3
        q=labels(changed,4)
        key=["signal_date","symbol"]
        aa=a[a.signal_date<d[500]].set_index(key).sort_index()
        qq=q[q.signal_date<d[500]].set_index(key).sort_index()
        pd.testing.assert_series_equal(aa.beta,qq.beta)
    def test_purge_and_unknown_inference(self):
        d=pd.bdate_range("2014-01-01","2017-12-31")
        p=pd.DataFrame({"signal_date":d,"exit_date":d+pd.offsets.BDay(4),"spy":.01})
        p.loc[p.index[-4:],"spy"]=np.nan
        t,c,z=splits(p,"spy",2017,3)
        self.assertLess(t.exit_date.max(),c.signal_date.min())
        self.assertLess(c.exit_date.max(),z.signal_date.min())
        self.assertEqual(z.spy.isna().sum(),4)
    def test_top_k_order_and_cash_slots(self):
        d=pd.bdate_range("2017-01-02",periods=16)
        q=pd.DataFrame({"signal_date":np.repeat(d,3),"symbol":["B","A","C"]*len(d),"forecast":[.02,.02,-.01]*len(d),"actual":[.02,.01,-.03]*len(d),"gross":[.03,.04,.01]*len(d)})
        a,anchors=select(q,d,4,1,20)
        self.assertTrue(a.symbol.eq("A").all())
        self.assertEqual(len(a),len(anchors))
        self.assertEqual(len(anchors),3)
        b,_=select(q,d,4,5,20)
        self.assertAlmostEqual(selection_metrics(b,anchors,5)["slot_fill"],.4)
        self.assertAlmostEqual(selection_metrics(a,anchors,1)["mean_anchor_relative_net"],.008)
    def test_selected_unknown_outcome_rejected(self):
        d=pd.bdate_range("2017-01-02",periods=10)
        q=pd.DataFrame({"signal_date":d,"symbol":"A","forecast":.03,"actual":np.nan,"gross":np.nan})
        with self.assertRaises(ValueError):select(q,d,4,1,20)
    def test_rank_accuracy(self):
        a=pd.DataFrame({"signal_date":pd.to_datetime(["2020-01-01"]*3),"actual":[-.1,0,.1],"forecast":[-.1,0,.1],"baseline":0.})
        self.assertAlmostEqual(rank_ic(a)["mean_daily_rank_ic"],1.)
        self.assertAlmostEqual(accuracy(a)["mse_skill"],1.)
    def test_temporal_windows_and_rank_ties(self):
        self.assertEqual(len(WINDOWS),14)
        self.assertEqual(window_mask(MONTHS,"full").sum(),119)
        self.assertEqual(window_mask(MONTHS,"exclude_2026").sum(),108)
        self.assertEqual(sum(window_mask(MONTHS,x).sum() for x in WINDOWS[1:4]),119)
        ids=[f"x{i:02d}" for i in range(30)]
        a=pd.DataFrame(np.tile(np.arange(30),(24,1)),columns=ids)
        b=pd.DataFrame(np.tile(np.arange(30),(12,1)),columns=ids)
        r=rank_persistence(a,b,"mean_excess")
        self.assertAlmostEqual(r["rank_spearman"],1.)
        self.assertGreater(r["top_minus_bottom_median"],0.)
if __name__=="__main__":unittest.main()
