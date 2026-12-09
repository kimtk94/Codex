import os
import unittest
from unittest import mock

import retire_superseded_dashboard_widgets as m


class MarkTest(unittest.TestCase):
    def fake(self, state):
        def cli(*args):
            op = args[0]
            if op == "+dashboard-list":
                return {"items": [{"dashboard_id": m.OVERVIEW_DASHBOARD, "name": state["dash"]},
                                  *[{"dashboard_id": d, "name": state.get(d, m.MARK_PREFIX + n)}
                                    for d, n in m.MARK_DASHBOARDS[1:]],
                                  {"dashboard_id": m.PROJECT_DASHBOARD, "name": "Novogene 프로젝트 운영 대시보드"}]}
            if op == "+dashboard-block-list":
                return {"items": [{"block_id": "chtSif", "name": state["pie"], "type": "pie"},
                                  {"block_id": "chtKeep", "name": "전체 프로젝트", "type": "statistics"}]}
            if op == "+dashboard-block-update":
                self.assertEqual(args[args.index("--block-id") + 1], "chtSif")
                state["pie"] = args[args.index("--name") + 1]
                return {}
            if op == "+dashboard-update":
                d = args[args.index("--dashboard-id") + 1]
                self.assertIn(d, [x for x, _ in m.MARK_DASHBOARDS])
                state["dash" if d == m.OVERVIEW_DASHBOARD else d] = args[args.index("--name") + 1]
                return {}
            raise AssertionError("unexpected " + op)
        return cli

    def test_mark_renames_only_listed_items_and_is_idempotent(self):
        state = {"dash": "Novogene 통합 운영 대시보드", "pie": "SIF 상태"}
        with mock.patch.object(m, "cli", side_effect=self.fake(state)):
            m.mark()
            self.assertEqual(state["pie"], "[삭제 예정] SIF 상태")
            self.assertEqual(state["dash"], "[삭제 예정] Novogene 통합 운영 대시보드")
            m.mark()

    def test_mark_renames_unused_dashboards(self):
        state = {"dash": m.MARK_PREFIX + "Novogene 통합 운영 대시보드", "pie": m.MARK_PREFIX + "SIF 상태"}
        state.update({d: n for d, n in m.MARK_DASHBOARDS[1:]})
        with mock.patch.object(m, "cli", side_effect=self.fake(state)):
            m.mark()
        for d, n in m.MARK_DASHBOARDS[1:]:
            self.assertEqual(state[d], m.MARK_PREFIX + n)

    def test_mark_refuses_unexpected_dashboard_name(self):
        state = {"dash": "다른 이름", "pie": "[삭제 예정] SIF 상태"}
        with mock.patch.object(m, "cli", side_effect=self.fake(state)):
            with self.assertRaisesRegex(RuntimeError, "MARK_DASHBOARD_NAME_UNEXPECTED"):
                m.mark()

    def test_mode_mark_never_deletes(self):
        state = {"dash": "Novogene 통합 운영 대시보드", "pie": "SIF 상태"}
        with mock.patch.dict(os.environ, {"FEISHU_BASE_APP_TOKEN": m.BASE, "FEISHU_RETIRE_MODE": "mark"}), \
             mock.patch.object(m, "cli", side_effect=self.fake(state)) as call:
            m.main()
        self.assertNotIn("+dashboard-block-delete", [c.args[0] for c in call.call_args_list])

    def test_inventory_is_read_only(self):
        state = {"dash": "Novogene 통합 운영 대시보드", "pie": "SIF 상태"}
        with mock.patch.dict(os.environ, {"FEISHU_BASE_APP_TOKEN": m.BASE, "FEISHU_RETIRE_MODE": "inventory"}), \
             mock.patch.object(m, "cli", side_effect=self.fake(state)) as call:
            m.main()
        ops = {c.args[0] for c in call.call_args_list}
        self.assertEqual(ops, {"+dashboard-list", "+dashboard-block-list"})


if __name__ == "__main__":
    unittest.main()
