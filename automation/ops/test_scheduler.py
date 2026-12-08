"""Offline tests for the single repository scheduler."""
import datetime as dt
import pathlib
import re
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import scheduler  # noqa: E402

W = pathlib.Path(__file__).resolve().parents[2] / ".github" / "workflows"
U = dt.timezone.utc


def at(*a):
    return dt.datetime(*a, tzinfo=U)


def run(created, event="workflow_dispatch", status="completed", branch="main"):
    return {"created_at": created, "event": event, "status": status, "head_branch": branch}


class CronTests(unittest.TestCase):
    def test_last_tick(self):
        self.assertEqual(scheduler.last_tick(["7,37 * * * *"], at(2026, 12, 8, 15, 44)), at(2026, 12, 8, 15, 37))
        self.assertEqual(scheduler.last_tick(["*/10 * * * *"], at(2026, 12, 8, 15, 40)), at(2026, 12, 8, 15, 40))
        # Sunday 01:00 -> previous Friday 07:20 for a weekday cron.
        self.assertEqual(scheduler.last_tick(["20 0,7 * * 1-5"], at(2026, 12, 13, 1, 0)), at(2026, 12, 11, 7, 20))
        self.assertEqual(scheduler.last_tick(["5 2,5,8 * * *", "50 23 * * *"], at(2026, 12, 8, 1, 0)),
                         at(2026, 12, 7, 23, 50))

    def test_invalid_cron_rejected(self):
        for bad in ("61 * * * *", "* * *", "5-1 * * * *"):
            with self.assertRaises(ValueError):
                scheduler.parse(bad)


class DueTests(unittest.TestCase):
    now = at(2026, 12, 8, 15, 44)

    def test_due_when_no_run_since_tick(self):
        self.assertTrue(scheduler.due("x.yml", ["7,37 * * * *"], self.now, [run("2026-12-08T15:08:00Z")])[0])
        self.assertTrue(scheduler.due("x.yml", ["7,37 * * * *"], self.now, [])[0])

    def test_not_due_after_run_or_while_running(self):
        self.assertFalse(scheduler.due("x.yml", ["7,37 * * * *"], self.now, [run("2026-12-08T15:37:30Z")])[0])
        self.assertFalse(scheduler.due("x.yml", ["7,37 * * * *"], self.now,
                                       [run("2026-12-08T15:00:00Z", status="in_progress")])[0])
        self.assertFalse(scheduler.due("x.yml", ["7,37 * * * *"], self.now,
                                       [run("2026-12-08T15:38:00Z", event="schedule")])[0])

    def test_pr_push_and_branch_runs_do_not_count(self):
        for r in (run("2026-12-08T15:40:00Z", event="pull_request"),
                  run("2026-12-08T15:40:00Z", event="push"),
                  run("2026-12-08T15:40:00Z", branch="feature")):
            self.assertTrue(scheduler.due("x.yml", ["7,37 * * * *"], self.now, [r])[0])


class MigrationContractTests(unittest.TestCase):
    def test_every_scheduled_workflow_has_no_own_cron_and_is_dispatchable(self):
        for name, crons in scheduler.SCHEDULE.items():
            text = (W / name).read_text(encoding="utf-8")
            trigger = text.split("\njobs:", 1)[0]
            self.assertNotIn("cron:", trigger, name)
            self.assertIn("\n  workflow_dispatch:", trigger, name)
            for c in crons:
                scheduler.parse(c)

    def test_dispatched_run_behaves_like_scheduled_run(self):
        # A listed workflow must not branch on the event name or on dispatch inputs.
        for name in scheduler.SCHEDULE:
            if name in scheduler.DISPATCH:
                continue
            text = (W / name).read_text(encoding="utf-8")
            self.assertNotRegex(text, r"schedule['\"]", name)
            self.assertNotRegex(text, r"github\.event_name\s*}}", name)
            self.assertNotIn("inputs.", text, name)

    def test_input_driven_workflows_mark_their_scheduled_runs(self):
        for name, inputs in scheduler.DISPATCH.items():
            self.assertIn(name, scheduler.SCHEDULE)
            text = (W / name).read_text(encoding="utf-8")
            trigger = text.split("\njobs:", 1)[0]
            self.assertIn("run-name: ${{ inputs.scheduler_tick && format('scheduled {0}', inputs.scheduler_tick)", text, name)
            dispatch = trigger.split("\n  workflow_dispatch:\n", 1)[1]
            self.assertIn("      scheduler_tick:\n", dispatch, name)
            for key in inputs:
                self.assertRegex(dispatch, r"\n      %s:\n" % key, name)

    def test_manual_dispatch_is_not_a_tick_for_input_driven_workflows(self):
        name = "qq-mail-feishu-sync.yml"
        now = at(2026, 12, 8, 15, 50)
        manual = dict(run("2026-12-08T15:45:00Z"), triggering_actor={"login": "kim"})
        bot = dict(run("2026-12-08T15:45:00Z"), triggering_actor={"login": scheduler.BOT})
        self.assertTrue(scheduler.due(name, ["13,43 * * * *"], now, [manual])[0])
        self.assertFalse(scheduler.due(name, ["13,43 * * * *"], now, [bot])[0])

    def test_active_manual_qq_recovery_blocks_duplicate_dispatch(self):
        now = at(2026, 12, 8, 15, 50)
        for name in ("qq-mail-feishu-sync.yml", "css-mail-readonly.yml"):
            for status in ("queued", "in_progress", "waiting", "pending", "requested", "unknown"):
                with self.subTest(name=name, status=status):
                    manual = dict(run("2026-12-08T15:00:00Z", status=status),
                                  triggering_actor={"login": "operator"})
                    self.assertFalse(scheduler.due(name, ["7,37 * * * *"], now, [manual])[0])

    def test_scheduler_is_the_only_frequent_cron(self):
        text = (W / "scheduler.yml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"cron:\s*'([^']+)'", text), ["*/5 * * * *"])
        self.assertIn("actions: write", text)
        self.assertNotIn("scheduler.yml", scheduler.SCHEDULE)


if __name__ == "__main__":
    unittest.main()
