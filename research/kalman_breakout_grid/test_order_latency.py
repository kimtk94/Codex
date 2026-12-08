"""Research-only lifecycle contracts; zero-delay parity and cancel races."""
import unittest
from baseline import Config, Tick, simulate

def cfg(timeout=2):
    return Config(1,2,1,0,0,100,100,timeout,10,1,4,1000)

def ticks(*rows):
    return [Tick(t,p,p) for t,p in rows]

class OrderLatencyTests(unittest.TestCase):
    def test_zero_parity(self):
        a=ticks((0,100),(1,102),(2,103),(3,99))
        self.assertEqual(simulate(a,cfg()),simulate(a,cfg(),activation_latency_ms=0,cancel_latency_ms=0))

    def test_activation_misses_transient_touch(self):
        a=ticks((0,100),(.1,101.1),(.5,100),(1,100),(2,100))
        self.assertEqual(simulate(a,cfg())["fills"],1)
        r=simulate(a,cfg(),activation_latency_ms=500)
        self.assertEqual(r["fills"],0)
        self.assertEqual(r["activation_wait_ticks"],1)

    def test_activation_uses_observed_quote(self):
        a=ticks((0,100),(.1,101.1),(.5,102.5),(1,103),(2,103))
        trace=[]
        r=simulate(a,cfg(),activation_latency_ms=500,trace=trace.append)
        self.assertEqual(r["fills"],2)
        self.assertTrue(all(x["fill_ts"]==.5 for x in trace[0]["legs"]))

    def test_cancel_race_and_ack_precedence(self):
        a=ticks((0,100),(1,100),(2,101.1),(2.25,102.1),(2.5,98),(3,98))
        trace=[]
        simulate(a,cfg(),trace=trace.append)
        self.assertEqual(trace[0]["reason"],"timeout")
        self.assertEqual(trace[0]["legs"],[])
        r=simulate(a,cfg(),cancel_latency_ms=500)
        self.assertEqual(r["late_fills"],2)
        self.assertEqual(r["fills"],2)
        self.assertEqual(r["cancel_requests"][0]["ack_ts"],2.5)
        self.assertFalse(r["cancel_requests"][0]["censored"])

    def test_cancel_censor(self):
        a=ticks((0,100),(1,100),(2,101.1),(2.1,101.1))
        r=simulate(a,cfg(),cancel_latency_ms=500)
        self.assertEqual(r["cancel_censored"],1)
        self.assertIsNone(r["cancel_requests"][0]["ack_ts"])
        self.assertEqual(r["baskets"][0]["reason"],"cancel_latency_censored")

    def test_invalid_or_combined(self):
        a=ticks((0,100),(1,100))
        for kwargs in (dict(activation_latency_ms=-1),dict(cancel_latency_ms=float("nan")),
                       dict(cancel_latency_ms=1,exit_latency_ms=1),dict(activation_latency_ms=1,oco=True)):
            with self.assertRaises(ValueError):
                simulate(a,cfg(),**kwargs)
