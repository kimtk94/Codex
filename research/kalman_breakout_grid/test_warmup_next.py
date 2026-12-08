import unittest
from warmup_next import parse_label, verify_transition, TRAIN_ID

class WarmupNextTests(unittest.TestCase):
    def test_explicit_label_only(self):
        self.assertEqual(parse_label("grid-warmup-next-46600183463-15463601560"),(46600183463,15463601560))
        for x in ("grid-warmup-next-0-3","grid-warmup-next-1-0","grid-warmup-next-1-2-extra","grid-warmup-next-1"):
            with self.assertRaises(ValueError):
                parse_label(x)
    def test_lineage_bound_and_hold_preservation(self):
        old={"warmup_pairs":39}
        new={"warmup_pairs":40}
        oq={"old.csv":"a","old.manifest.json":"b"}
        nq=dict(oq,**{"new.csv":"c","new.manifest.json":"d"})
        oh={"old-hold":{"reason":"quality"}}
        nh=dict(oh)
        rd={"ready_preserved":18,"ready_added":0,"new_target_present":0}
        rec=dict(status="EXPLORATORY_ONLY",training_artifact=TRAIN_ID,old=old,new=new,
            quotes={"preserved":2,"added":2},holds={"preserved":1,"added":0,"recovery_compatible":[],"retry_counter_advanced":[]},readiness=rd)
        verify_transition(old,new,rec,oq,nq,oh,nh,rd)
        for bad in (dict(rec,training_artifact=0),dict(rec,quotes={"preserved":1,"added":2})):
            with self.assertRaises(ValueError):
                verify_transition(old,new,bad,oq,nq,oh,nh,rd)
        with self.assertRaises(ValueError):
            verify_transition(old,new,rec,oq,nq,oh,{},rd)
        with self.assertRaises(ValueError):
            verify_transition(old,new,rec,oq,dict(nq,**{"old.csv":"changed"}),oh,nh,rd)
