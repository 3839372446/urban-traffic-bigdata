"""清洗规则单元测试与异常测试。"""
import csv
import json
import tempfile
import unittest
from pathlib import Path

from src.cleaner import CleanError, clean_file, clean_value
from src.config import load_config
from src.generator import RAW_HEADER

CFG = load_config()


def valid_row():
    return {
        "event_id": "E00000001",
        "timestamp": "2026-10-05 08:30:00",
        "road_id": "R01",
        "direction": "东向",
        "sensor_id": "R01-S1-东向",
        "vehicle_count": "35",
        "avg_speed": "45.2",
        "occupancy": "0.45",
        "vehicle_type": "small",
        "weather": "sunny",
    }


class CleanerRulesTest(unittest.TestCase):
    def test_valid_row_passes(self):
        ok, rule = clean_value(valid_row(), CFG)
        self.assertTrue(ok)
        self.assertIsNone(rule)

    def test_r1_empty_field(self):
        row = valid_row()
        row["vehicle_count"] = ""
        self.assertEqual(clean_value(row, CFG), (False, "R1_empty_field"))

    def test_r2_invalid_timestamp(self):
        for bad in ("2026-99-99 25:61:00", "2026-10-05 08:30", "2026-01-01 08:00:00"):
            row = valid_row()
            row["timestamp"] = bad
            self.assertEqual(clean_value(row, CFG), (False, "R2_invalid_timestamp"))

        row = valid_row()
        row["timestamp"] = "2026-10-19 00:00:00"  # 超出 14 天窗口
        self.assertEqual(clean_value(row, CFG), (False, "R2_invalid_timestamp"))

    def test_r3_unknown_road(self):
        row = valid_row()
        row["road_id"] = "R99"
        self.assertEqual(clean_value(row, CFG), (False, "R3_unknown_road"))

    def test_r4_invalid_direction(self):
        row = valid_row()
        row["direction"] = "逆行"
        self.assertEqual(clean_value(row, CFG), (False, "R4_invalid_direction"))

    def test_r5_out_of_range_and_boundaries(self):
        for field, bad in [("vehicle_count", "-1"), ("vehicle_count", "121"),
                           ("avg_speed", "-0.1"), ("avg_speed", "150.1"),
                           ("occupancy", "1.2"), ("vehicle_type", "unknown")]:
            row = valid_row()
            row[field] = bad
            self.assertEqual(clean_value(row, CFG), (False, "R5_out_of_range"), field)

        for field, good in [("vehicle_count", "0"), ("vehicle_count", "120"),
                            ("avg_speed", "0.0"), ("avg_speed", "150.0"),
                            ("occupancy", "0.0"), ("occupancy", "1.0")]:
            row = valid_row()
            row[field] = good
            self.assertTrue(clean_value(row, CFG)[0], field)

    def test_r6_duplicate_id_in_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw.csv"
            out = Path(tmp) / "clean.csv"
            r1, r2 = valid_row(), valid_row()
            r2["timestamp"] = "2026-10-05 08:31:00"
            with raw.open("w", encoding="utf-8", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=RAW_HEADER)
                w.writeheader()
                w.writerows([r1, r2])
            report, _ = clean_file(raw, CFG, out)
            self.assertEqual(report["raw_rows"], 2)
            self.assertEqual(report["clean_rows"], 1)
            self.assertEqual(report["rejected_by_rule"]["R6_duplicate_id"], 1)

    def test_missing_columns_and_empty_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "bad.csv"
            out = Path(tmp) / "clean.csv"
            raw.write_text("event_id,timestamp\nE1,2026-10-05 08:00:00\n", encoding="utf-8")
            with self.assertRaises(CleanError):
                clean_file(raw, CFG, out)
            raw.write_text("", encoding="utf-8")
            with self.assertRaises(CleanError):
                clean_file(raw, CFG, out)

    def test_config_validation(self):
        from src.config import ConfigError
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "cfg.json"
            bad.write_text(json.dumps({"project": {}, "data": {"slot_minutes": 7}}), encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(bad)


if __name__ == "__main__":
    unittest.main()
