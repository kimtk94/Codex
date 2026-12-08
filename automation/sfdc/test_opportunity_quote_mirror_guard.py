"""Offline tests for finance-linked mirror safety; no credentials or network."""
import copy
import unittest
from unittest.mock import patch
import opportunity_quote_mirror as m


class MirrorGuardTests(unittest.TestCase):
    def setUp(self):
        self.rows = [["invoice", "project"], ["doc1", "p1"], ["doc2", "p2"]]
        self.old = [["invoice", "project"], ["doc1", "p1"]]
        self.grid = (1, 10, 5)
        self.tab = "CSS Tax Invoices"
        self.puts = []
        self.target = copy.deepcopy(self.old)
        self.original_grid = m._mirror_grid
        self.grid_patch = patch.object(m, "_mirror_grid", return_value=self.grid)
        self.matrix_patch = patch.object(m, "_mirror_matrix", side_effect=self.read)
        self.call_patch = patch.object(m, "call", side_effect=self.write)
        for p in (self.grid_patch, self.matrix_patch, self.call_patch):
            p.start()
            self.addCleanup(p.stop)

    def read(self, session, book, tab, grid, mode):
        return copy.deepcopy(self.target)

    def write(self, session, verb, url, **kwargs):
        self.assertEqual(verb, "PUT")
        self.assertIn("valueInputOption=RAW", url)
        self.puts.append(kwargs["json"]["values"])
        self.target = copy.deepcopy(self.puts[-1])
        return {}

    def run_guard(self, source=None):
        with patch.object(m, "guarded_source_rows", return_value=(self.grid, source if source is not None else self.rows)):
            return m.guarded_replace_tab(None, self.tab, "source", "source-tab", 10, self.grid, self.rows)

    def test_one_put_full_readback_and_no_clear(self):
        self.assertEqual(self.run_guard(), "READBACK_MATCH")
        self.assertEqual(self.puts, [self.rows])

    def test_equal_no_write(self):
        self.target = copy.deepcopy(self.rows)
        self.assertEqual(self.run_guard(), "UNCHANGED")
        self.assertEqual(self.puts, [])

    def test_shrink_and_header_drift_hold(self):
        for old in ([["different", "project"], ["doc1", "p1"]],
                    self.rows + [["doc3", "p3"]]):
            with self.subTest(old=old):
                self.target = old
                with self.assertRaisesRegex(RuntimeError, "HEADER_OR_ROW_SHRINK"):
                    self.run_guard()
        self.assertEqual(self.puts, [])

    def test_formula_hold(self):
        self.target[1][1] = "=A1"
        with self.assertRaisesRegex(RuntimeError, "FORMULA_REVIEW"):
            self.run_guard()
        self.assertEqual(self.puts, [])

    def test_source_changed_holds(self):
        with self.assertRaisesRegex(RuntimeError, "SOURCE_CHANGED"):
            self.run_guard(source=self.old)
        self.assertEqual(self.puts, [])

    def test_target_changed_holds(self):
        old = copy.deepcopy(self.old)
        altered = [["invoice", "project"], ["doc1", "other"]]
        with patch.object(m, "_mirror_matrix", side_effect=[old, old, altered, altered]):
            with self.assertRaisesRegex(RuntimeError, "TARGET_CHANGED"):
                self.run_guard()
        self.assertEqual(self.puts, [])

    def test_readback_mismatch_never_replays(self):
        def uncertain_write(*args, **kwargs):
            self.puts.append(kwargs["json"]["values"])
            return {}
        with patch.object(m, "call", side_effect=uncertain_write):
            with self.assertRaisesRegex(RuntimeError, "READBACK_MISMATCH"):
                self.run_guard()
        self.assertEqual(len(self.puts), 1)

    def test_grid_bounds(self):
        with patch.object(m, "_mirror_grid", wraps=self.original_grid), patch.object(m, "call", return_value={
            "spreadsheetId": "source", "sheets": [{"properties": {"sheetId": 1, "title": "tab",
              "gridProperties": {"rowCount": 11, "columnCount": 5}}}]}):
            with self.assertRaisesRegex(RuntimeError, "GRID_OUT_OF_BOUNDS"):
                m._mirror_grid(None, "source", "tab", 10)

    def test_empty_source_holds(self):
        self.target = [["invoice", "project"]]
        with self.assertRaisesRegex(RuntimeError, "SOURCE_EMPTY"):
            m.guarded_source_rows(None, "source", "tab", 10)
        self.assertEqual(self.puts, [])


if __name__ == "__main__":
    unittest.main()
