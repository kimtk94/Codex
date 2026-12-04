import unittest
import kalman_eurusd_session_engine_v1 as e
import kalman_eurusd_sma20_freeze_v1 as f
class Tests(unittest.TestCase):
    def setUp(self): self.rows=e.fixture()
    def test_pin(self): self.assertEqual(e.verify_pins()['status'],'LOCAL_RESEARCH_FREEZE_NOT_CERTIFIED')
    def test_qc(self): self.assertEqual(e.qc(self.rows)['minutes'],660)
    def test_empty(self): self.assertEqual(e.replay([])['status'],'QC_HOLD')
    def test_duplicate(self): self.assertEqual(e.replay(self.rows[:10]+[self.rows[9]]+self.rows[10:])['reason'],'NONINCREASING_TIMESTAMP')
    def test_reverse(self): self.assertEqual(e.replay(list(reversed(self.rows)))['status'],'QC_HOLD')
    def test_crossed(self): self.rows[0]=(0,2,1);self.assertEqual(e.replay(self.rows)['reason'],'QUOTE_INVALID')
    def test_nan(self): self.rows[0]=(0,float('nan'),1);self.assertEqual(e.replay(self.rows)['status'],'QC_HOLD')
    def test_outside(self): self.rows.append((39600,1,1));self.assertEqual(e.replay(self.rows)['status'],'QC_HOLD')
    def test_missing_minute(self): self.assertEqual(e.replay([r for r in self.rows if not 3600<=r[0]<3660])['reason'],'MISSING_MINUTE')
    def test_cross_hour_gap(self): self.assertEqual(e.replay([r for r in self.rows if not 3540<=r[0]<3670])['reason'],'GAP_GT_120')
    def test_flat(self): x=e.replay(e.fixture('flat'));self.assertEqual(x['decisions'],396);self.assertEqual(x['metrics']['mid']['trades'],0);self.assertEqual(x['metrics']['mid']['net'],0)
    def test_trend(self): x=e.replay(self.rows);self.assertEqual(x['status'],'SYNTHETIC_MECHANICS_PASS');self.assertEqual(x['decisions'],396);self.assertEqual(len(x['trades']),27)
    def test_nonoverlap(self): x=e.replay(self.rows)['trades'];self.assertTrue(all(a['exit_time']<b['entry_time'] for a,b in zip(x,x[1:])))
    def test_monotonic_cost(self): m=e.replay(self.rows)['metrics'];self.assertGreater(m['low']['net'],m['mid']['net']);self.assertGreater(m['mid']['net'],m['high']['net'])
    def test_future_prefix(self): a=e.replay(self.rows);b=e.replay([r if r[0]<14400 else (r[0],r[1]+.01,r[2]+.01) for r in self.rows]);self.assertEqual([x for x in a['ledger'] if x['hour']<4],[x for x in b['ledger'] if x['hour']<4])
    def test_missing_entry(self): rows=[r for r in self.rows if not 7210<=r[0]<7260];x=e.replay(rows);self.assertEqual(x['status'],'EXECUTION_HOLD');self.assertIsNone(x['metrics']);self.assertTrue(any(r['reason']=='ENTRY_MISSING' for r in x['censors']))
    def test_censor_schedule(self): rows=[r for r in self.rows if not 7210<=r[0]<7260];x=e.replay(rows);self.assertEqual(x['ledger'],e.replay(self.rows)['ledger'])
    def test_oos_locked(self):
        with self.assertRaises(ValueError): f.authorize_date('oos',f.make_dates()['oos'][0],'EURUSD')
if __name__=='__main__': unittest.main(verbosity=2)
