import datetime as dt
import unittest
from lead_view_range_preview import VIEWS, plan, proposed_formula, policy_formula, classify_formula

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
    def test_mixed_repaired_and_legacy_views_do_not_abort_or_rewrite(self):
        a,raw,d,c,v=fixture()
        for name,(kind,width) in VIEWS.items():
            if kind in {"first","prior"}:
                continue
            f,rows,capacity,columns=v[name]
            if kind=="qualified":
                f=policy_formula("qualified")
            else:
                f=proposed_formula(f)
            v[name]=(f,rows,capacity,columns)
        result=plan(a,raw,d,c,v,dt.date(2026,12,6),timezone="Etc/GMT")
        for name,(kind,width) in VIEWS.items():
            out=result["views"][name]
            if kind in {"first","prior"}:
                self.assertEqual(out["formula_state"],"LEGACY_650_CAP")
                self.assertFalse(out["policy_dependencies_ready"])
            else:
                self.assertEqual(out["formula_state"],"POLICY_ALREADY_PRESENT" if kind=="qualified" else "OPEN_RANGE_OBSERVED")
                self.assertIsNone(out["formula_range_proposal"])
            self.assertIsNone(out["policy_formula_proposal"])
            self.assertFalse(out["formula_engine_verified"])
        self.assertEqual(result["target_writes"],0)

    def test_mixed_caps_and_unrelated_sources_fail_closed(self):
        open_formula=proposed_formula(FORMULA)
        for formula in (open_formula.replace("A2:T","A2:T650"),
                        open_formula.replace("A2:T","A2:T649"),
                        open_formula.replace('"")',"'Other'!A1)")):
            with self.subTest(formula=formula), self.assertRaises(ValueError):
                classify_formula(formula,"never")
        self.assertEqual(classify_formula(policy_formula("first","Etc/GMT"),"first","Etc/GMT"),
                         ("POLICY_ALREADY_PRESENT",None))
        with self.assertRaises(ValueError):
            classify_formula(policy_formula("first","Etc/GMT"),"first","Asia/Seoul")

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

    def test_qualified_exclusion_independent_of_pool_and_timezone(self):
        result = plan(*fixture(), dt.date(2026,12,2), timezone=None)
        qualified = result["views"]["Lead My Qualified Excluded"]
        self.assertFalse(result["nba_pool_parity"])
        self.assertFalse(result["workbook_timezone_verified"])
        self.assertEqual(qualified["expected_count"], 1)
        self.assertTrue(qualified["policy_dependencies_ready"])
        self.assertIsNotNone(qualified["policy_formula_proposal"])
        self.assertFalse(qualified["formula_engine_verified"])
        for name in ("Lead My First Contact", "Lead My Prior Contact"):
            self.assertFalse(result["views"][name]["policy_dependencies_ready"])
            self.assertIsNone(result["views"][name]["policy_formula_proposal"])
        self.assertEqual(result["target_writes"], 0)

    def test_insufficient_capacity_withholds_raw_and_qualified_proposals(self):
        a,raw,d,c,v = fixture()
        for name in ("Lead My Never Sent", "Lead My Qualified Excluded"):
            f,r,_,w = v[name]
            v[name] = (f,r,1,w)
        result = plan(a,raw,d,c,v,dt.date(2026,12,2))
        for name in ("Lead My Never Sent", "Lead My Qualified Excluded"):
            view = result["views"][name]
            self.assertFalse(view["capacity_ok"])
            self.assertIsNone(view["formula_range_proposal"])
            self.assertIsNone(view["policy_formula_proposal"])
        self.assertEqual(result["target_writes"], 0)

    def test_policy_proposal_requires_pool_parity_and_kst(self):
        a,raw,d,c,v=fixture()
        header=["Rank","Priority","Score","Source","Record ID","Institution","Customer","Project ID","Issue","Next Action","Due/Event Date","Verification"]
        ids=[r[0] for r in a[1:-2] if r[0] not in {"1","2"}]
        pool=[header]+[["","","","LEAD",k,"","","","","","","NO_PERSONAL_OUTBOUND_EVIDENCE"] for k in ids]
        result=plan(a,raw,d,c,v,dt.date(2026,12,2),pool=pool,timezone="Asia/Seoul")
        self.assertTrue(result["nba_pool_parity"])
        self.assertTrue(result["workbook_timezone_verified"])
        for name in ("Lead My First Contact","Lead My Prior Contact","Lead My Qualified Excluded"):
            self.assertTrue(result["views"][name]["policy_hold"])
            self.assertFalse(result["views"][name]["formula_engine_verified"])
            self.assertIsNotNone(result["views"][name]["policy_formula_proposal"])
        wrong=plan(a,raw,d,c,v,dt.date(2026,12,2),pool=pool,timezone="America/New_York")
        self.assertIsNone(wrong["views"]["Lead My First Contact"]["policy_formula_proposal"])
        utc=plan(a,raw,d,c,v,dt.date(2026,12,2),pool=pool,timezone="Etc/GMT")
        self.assertTrue(utc["workbook_timezone_verified"])
        self.assertEqual(utc["kst_day_expression"],"INT(NOW()+9/24)")
        self.assertIn("INT(NOW()+9/24)-365",utc["views"]["Lead My First Contact"]["policy_formula_proposal"])
        stale=plan(a,raw,d,c,v,dt.date(2026,12,2),pool=pool[:-1],timezone="Asia/Seoul")
        self.assertFalse(stale["nba_pool_parity"])
        self.assertIsNone(stale["views"]["Lead My First Contact"]["policy_formula_proposal"])
        dup=plan(a,raw,d,c,v,dt.date(2026,12,2),pool=pool+[pool[-1]],timezone="Asia/Seoul")
        self.assertFalse(dup["nba_pool_parity"])

    def test_policy_formula_boundaries(self):
        for kind in ("first","prior"):
            f=policy_formula(kind)
            for token in ("TODAY()-365","QUALIFIED|CONVERTED|CLOSED|UNQUALIFIED","NBA Action Pool","Lead Decision Ledger","NBA Decision Checkboxes","ISNA(MATCH","LEAD"):
                self.assertIn(token,f)
            self.assertNotIn("650",f)
        self.assertIn("SENT_BEFORE_LEAD_ONLY",policy_formula("prior"))
        self.assertIn("NO_PERSONAL_OUTBOUND_EVIDENCE",policy_formula("first"))
        self.assertNotIn("NBA Action Pool",policy_formula("qualified"))
        self.assertIn("ARRAYFORMULA",policy_formula("first"))
        self.assertIn("INT(NOW()+9/24)-365",policy_formula("first","Etc/GMT"))
        with self.assertRaises(ValueError):
            policy_formula("first","America/New_York")
        with self.assertRaises(ValueError):
            policy_formula("unknown")

if __name__=="__main__":
    unittest.main()
