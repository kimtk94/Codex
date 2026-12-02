"""Frozen research-only attribution contracts."""
import unittest
import numpy as np
import pandas as pd
from strategy_attribution import omit,attribution,matched_tickets

class AttributionContracts(unittest.TestCase):
    def setUp(self):
        self.cal=pd.bdate_range("2024-01-02",periods=12)
        self.h=pd.DataFrame([
            dict(symbol="NVDA",signal_date=self.cal[0],entry_date=self.cal[1],exit_date=self.cal[4],entry_notional=10000.,net_pnl=500.,signal_regime="BULL"),
            dict(symbol="AAPL",signal_date=self.cal[1],entry_date=self.cal[2],exit_date=self.cal[5],entry_notional=20000.,net_pnl=-200.,signal_regime="BEAR"),
        ])
        self.prices={"SMH":pd.DataFrame({"open":100.,"close":100.},index=self.cal)}
    def test_attribution_reconciles_and_keeps_losses(self):
        r=attribution(self.h,300.)
        self.assertEqual(r["net"],300.)
        self.assertEqual(r["gross_profit"],500.)
        self.assertEqual(r["gross_loss"],200.)
        self.assertEqual(r["semi_net"],500.)
        self.assertEqual(r["semi_positive_share"],1.)
        self.assertEqual(r["regimes"]["BEAR"]["net"],-200.)
        with self.assertRaises(ValueError):
            attribution(self.h,301.)
    def test_same_dollar_ticket_friction(self):
        r=matched_tickets(self.h,self.prices,"SMH",20)
        want=30000*((1-.001)/(1+.001)-1)
        self.assertAlmostEqual(r["etf_pnl"],want)
        self.assertEqual(r["entry_notional"],30000.)
        self.assertEqual(r["fills"],2)
        self.assertAlmostEqual(r["stock_minus_etf"],300-want)
        self.assertAlmostEqual(r["stock_net_per_ticket_dollar"],.01)
        self.assertTrue(r["explanatory_only"])
    def test_missing_benchmark_price_fails_closed(self):
        self.prices["SMH"].loc[self.cal[4],"close"]=np.nan
        with self.assertRaises(ValueError):
            matched_tickets(self.h,self.prices,"SMH",20)
    def test_fixed_omissions_do_not_mutate_or_retrain(self):
        events=[dict(symbol="NVDA",signal_date=pd.Timestamp("2024-01-02")),
                dict(symbol="AAPL",signal_date=pd.Timestamp("2025-01-02")),
                dict(symbol="AMD",signal_date=pd.Timestamp("2026-01-02"))]
        self.assertEqual([x["symbol"] for x in omit(events,"NO_SEMI4")],["AAPL"])
        self.assertEqual([x["symbol"] for x in omit(events,"NO_2025")],["NVDA","AMD"])
        self.assertEqual(len(events),3)
        with self.assertRaises(ValueError):
            omit(events,"UNKNOWN")

if __name__=="__main__":
    unittest.main()
