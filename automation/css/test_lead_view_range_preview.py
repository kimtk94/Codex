import datetime as dt
import unittest
from lead_view_range_preview import VIEWS, plan, proposed_formula

FORMULA = '=IFERROR(FILTER(\'Lead My Sent Audit\'!A2:T650,\'Lead My Sent Audit\'!O2:O650="NO_PERSONAL_OUTBOUND_EVIDENCE"),"")'
HEAD = ["Lead ID","Created Date","Institution","Customer","Email","Description","Description Class","Lead Status","Opportunity ID","My Sent After Lead","My Sent Before Lead","My Sent Ever","Last Sent After Lead","Last Sent Ever","My Mail Status","QQ Message-ID (Evidence)","To / CC","QQ Source","Latest QQ Outbound Checked","Follow-up Action"]

def fixture():
    a = [HEAD]
    for i in range(651):
        row = [""]*20
        row[0],row[1],row[4],row[6],row[7],row[14] = str(i), "2026-11-01", "synthetic@example.invalid", "MISSING", "New", "NO_PERSONAL_OUTBOUND_EVIDENCE"
        a.append(row)
    a[-1][1] = "2024-01-01"
    a[-2][7] = "Qualified"
    raw = [["SFDC Lead ID"]]+[[r[0]] for r in a[1:]]
    views = {name:(FORMULA, [["Lead ID"]], 1000, width) for name,(_,width) in VIEWS.items()}
    return a,raw,[["Lead ID","Decision"],["1","SKIP"]],[["Source","Record ID","Done"],["LEAD","2",True]],views

class LeadViews(unittest.TestCase):
    def test_open_ranges_only(self):
        new = proposed_formula(FORMULA)
        self.assertNotIn("650", new)
        self.assertIn("A2:T",new)
        with self.assertRaises(ValueError):
            proposed_formula(FORMULA.replace("650","649"))
        with self.assertRaises(ValueError):
            proposed_formula(FORMULA.replace('"")','\'Other\'!A1)'))
    def test_full_scope_and_policy_hold(self):
        result = plan(*fixture(),dt.date(2026,12,2))
        self.assertEqual(result["source_count"],651)
        self.assertEqual(result["first_contact"],647)
        self.assertEqual(result["views"]["Lead My Never Sent"]["missing"],651)
        self.assertEqual(result["views"]["Lead My First Contact"]["missing"],647)
        self.assertTrue(result["views"]["Lead My First Contact"]["policy_hold"])
        self.assertIsNone(result["views"]["Lead My First Contact"]["formula_range_proposal"])
        self.assertEqual(result["target_writes"],0)
    def test_source_parity(self):
        a,raw,d,c,v=fixture()
        raw.pop()
        with self.assertRaises(ValueError):
            plan(a,raw,d,c,v,dt.date(2026,12,2))
    def test_capacity(self):
        a,raw,d,c,v=fixture()
        name="Lead My Never Sent"
        f,r,_,w=v[name]
        v[name]=(f,r,650,w)
        self.assertFalse(plan(a,raw,d,c,v,dt.date(2026,12,2))["views"][name]["capacity_ok"])

if __name__=="__main__":
    unittest.main()
