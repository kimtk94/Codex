import copy,hashlib,json,tempfile,unittest
from pathlib import Path
from preflight import HERE,load_member,validate_proposal,governance

class PreflightContracts(unittest.TestCase):
    def setUp(self):
        self.p=json.loads((HERE/"PROPOSAL.json").read_text())
    def test_draft_only(self):
        validate_proposal(self.p)
        for k,v in (("capture_authorized",True),("status","ACTIVE"),("start_session","2026-12-03"),
                    ("approved_protocol_sha256","a"*64),("new_study_admitted_sessions",1)):
            x=copy.deepcopy(self.p);x[k]=v
            with self.assertRaises(ValueError):validate_proposal(x)
    def test_cost_policy_cannot_change(self):
        for k,v in (("bull_secondary_extra_admission_cost_bp",0),("sensitivity_signals_fixed",False),
                    ("bull_primary_ticket_multiplier",1.),("max_positions",6),("exit","NEXT_CLOSE")):
            x=copy.deepcopy(self.p);x[k]=v
            with self.assertRaises(ValueError):validate_proposal(x)
    def test_missing_approval_fields_fail(self):
        del self.p["start_session"]
        with self.assertRaises(ValueError):validate_proposal(self.p)
    def test_governance_strict_boolean(self):
        d={"research_only":True,"production_writes":False,"strategy_promoted":False,"live_execution":False}
        governance(d)
        for k,v in (("research_only",1),("production_writes",0),("strategy_promoted",True),("live_execution",True)):
            x=dict(d,**{k:v})
            with self.assertRaises(ValueError):governance(x)
    def test_member_bytes_not_just_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);b=b'{"ok":true}';sha=hashlib.sha256(b).hexdigest()
            (root/"report.json").write_bytes(b)
            self.assertEqual(load_member(root,"**/report.json",sha),{"ok":True})
            (root/"report.json").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError,"MEMBER_HASH"):load_member(root,"**/report.json",sha)
    def test_member_missing_and_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);b=b"{}";sha=hashlib.sha256(b).hexdigest()
            with self.assertRaisesRegex(ValueError,"MEMBER_COUNT"):load_member(root,"**/report.json",sha)
            (root/"a").mkdir();(root/"b").mkdir()
            (root/"a"/"report.json").write_bytes(b);(root/"b"/"report.json").write_bytes(b)
            with self.assertRaisesRegex(ValueError,"MEMBER_COUNT"):load_member(root,"**/report.json",sha)

if __name__=="__main__":unittest.main()
