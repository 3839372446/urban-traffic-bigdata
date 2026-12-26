"""回归测试：固定种子可复现性 + 端到端冒烟。"""
import hashlib
import tempfile
import unittest
from pathlib import Path

from src.config import load_config
from src.generator import generate_raw
from src.pipeline import main

CFG = load_config()


class RegressionTest(unittest.TestCase):
    def test_seed_reproducibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.csv"
            b = Path(tmp) / "b.csv"
            generate_raw(CFG, a, records=5000, seed=20261012)
            generate_raw(CFG, b, records=5000, seed=20261012)
            ha = hashlib.sha256(a.read_bytes()).hexdigest()
            hb = hashlib.sha256(b.read_bytes()).hexdigest()
            self.assertEqual(ha, hb)

    def test_end_to_end_quick(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = main(["--quick", "--workdir", tmp])
            self.assertEqual(code, 0)
            out = Path(tmp) / "outputs"
            for name in ("flow_by_road_slot.csv", "peak_verification.csv",
                         "quality_report.json", "run_report.md", "run_report.html"):
                self.assertTrue((out / name).is_file(), name)
            self.assertTrue((Path(tmp) / "data" / "sample" / "traffic_sample.csv").is_file())


if __name__ == "__main__":
    unittest.main()
