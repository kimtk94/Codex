import unittest
from unittest.mock import patch
import monthly_revenue_cancellation_dashboard as m

class DashboardTests(unittest.TestCase):
    def test_only_management_source_and_missing_baseline_filter(self):
        c=m.components()
        cfg=c[m.COMPARE][1]
        self.assertEqual(cfg["table_name"],m.TABLE)
        self.assertEqual([r["field_name"] for r in cfg["series"]],list(m.AMOUNTS))
        self.assertEqual({r["field_name"] for r in cfg["filter"]["conditions"]},
                         {m.AMOUNTS[0],m.AMOUNTS[2]})
        self.assertNotIn("filter",c[m.CANDIDATES][1])
        self.assertNotIn("Monthly Tax Invoice",str(c))
    def test_foreign_duplicate_wrong_type_block_fails(self):
        name=m.COMPARE
        row={"block_id":"cht1","name":name,"type":"column"}
        for rows in ([row,row],[{**row,"name":"foreign"}],[{**row,"type":"line"}]):
            with self.assertRaises(RuntimeError):m.block_index(rows)
    def test_existing_mismatch_blocks_before_create(self):
        row={"block_id":"cht1","name":m.COMPARE,"type":"column"}
        with patch.object(m,"cli",side_effect=[[row],{"data_config":{}}]) as call:
            with self.assertRaisesRegex(RuntimeError,"CONFIG_READBACK"):
                m.reconcile("blk1","apply")
            self.assertEqual(call.call_count,2)
    def test_config_checks_filter_and_series(self):
        cfg=m.components()[m.COMPARE][1]
        self.assertTrue(m.contains(dict(cfg,extra="ignored"),cfg))
        self.assertFalse(m.contains(dict(cfg,filter={}),cfg))
        self.assertFalse(m.contains(dict(cfg,series=[]),cfg))
    def test_idempotent_and_no_update_delete(self):
        rows=[{"block_id":"cht"+str(i),"name":name,"type":kind}
              for i,(name,(kind,_)) in enumerate(m.components().items())]
        cfgs=[{"data_config":cfg} for _,cfg in m.components().values()]
        with patch.object(m,"cli",side_effect=[rows,*cfgs,rows,*cfgs]) as call:
            m.reconcile("blk1","apply")
            self.assertTrue(all(x.args[0] in ("+dashboard-block-list","+dashboard-block-get")
                                for x in call.call_args_list))
