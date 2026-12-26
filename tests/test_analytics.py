"""聚合一致性、高峰核对与异常场景测试。"""
import tempfile
import unittest
from pathlib import Path

from src.analytics import aggregate_sql, aggregate_stream, compare_aggregations, verify_peaks
from src.cleaner import clean_file
from src.config import load_config
from src.generator import generate_raw
from src.storage import load_sqlite

CFG = load_config()


class AnalyticsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.raw = cls.dir / "raw.csv"
        cls.clean = cls.dir / "clean.csv"
        cls.truth = cls.dir / "truth.json"
        cls.db = cls.dir / "traffic.db"
        generate_raw(CFG, cls.raw, cls.truth, records=100000, dirty_ratio=0.03, seed=20261012)
        cls.quality, _ = clean_file(cls.raw, CFG, cls.clean)
        load_sqlite(cls.clean, cls.db)
        cls.stream = aggregate_stream(cls.clean, CFG)
        cls.sql = aggregate_sql(cls.db, 60)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_dual_path_consistency(self):
        cmp = compare_aggregations(self.stream, self.sql)
        self.assertEqual(cmp["cells"], 576)
        self.assertEqual(cmp["max_flow_diff"], 0)
        self.assertEqual(cmp["mismatch_count"], 0)
        self.assertTrue(cmp["passed"])

    def test_slot_boundary(self):
        self.assertEqual(len(self.stream), 24 * 2 * 12)
        self.assertIn(("R01", "东向", 0), self.stream)
        self.assertIn(("R01", "东向", 23), self.stream)
        self.assertNotIn(("R01", "东向", 24), self.stream)

    def test_peak_verification_all_pass(self):
        rows, summary = verify_peaks(self.stream, self.sql, self.truth, CFG)
        self.assertEqual(summary["total_pairs"], 24)
        self.assertEqual(summary["passed"], 24)
        self.assertLess(summary["max_relative_error"], 0.05)
        for r in rows:
            self.assertEqual(r["am_peak_slot"], "08:00-09:00", r["road_id"])
            self.assertEqual(r["pm_peak_slot"], "18:00-19:00", r["road_id"])

    def test_peak_verification_detects_failure(self):
        """人为篡改理论基准，验证核对逻辑能检出 FAIL（异常测试）。"""
        bad_truth = self.dir / "bad_truth.json"
        data = self.truth.read_text(encoding="utf-8").replace('"expected"', '"ignored"')
        import json
        obj = json.loads(data)
        obj["expected"] = {k: v * 3 for k, v in json.loads(self.truth.read_text(encoding="utf-8"))["expected"].items()}
        bad_truth.write_text(json.dumps(obj), encoding="utf-8")
        _, summary = verify_peaks(self.stream, self.sql, bad_truth, CFG)
        self.assertEqual(summary["failed"], 24)


if __name__ == "__main__":
    unittest.main()
