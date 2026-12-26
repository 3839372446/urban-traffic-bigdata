"""确定性清洗规则与数据质量评估。"""
import csv
from datetime import datetime
from pathlib import Path

from .generator import RAW_HEADER

REQUIRED_COLUMNS = set(RAW_HEADER)
RULE_NAMES = [
    "R1_empty_field", "R2_invalid_timestamp", "R3_unknown_road",
    "R4_invalid_direction", "R5_out_of_range", "R6_duplicate_id",
]


class CleanError(ValueError):
    """输入结构错误。"""


def clean_value(row, cfg):
    """返回 (是否通过, 命中的规则名或 None)。"""
    q = cfg["quality"]
    road_map = cfg["road_map"]
    start_dt = datetime.combine(cfg["start_date_obj"], datetime.min.time())
    end_dt = datetime.combine(
        datetime.fromisoformat(cfg["data"]["end_date_exclusive"]).date(), datetime.min.time()
    )

    if any(row.get(col) is None or str(row.get(col)).strip() == "" for col in RAW_HEADER):
        return False, "R1_empty_field"

    try:
        ts = datetime.strptime(row["timestamp"], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return False, "R2_invalid_timestamp"
    if not (start_dt <= ts < end_dt):
        return False, "R2_invalid_timestamp"

    road = road_map.get(row["road_id"])
    if road is None:
        return False, "R3_unknown_road"
    if row["direction"] not in road["directions"]:
        return False, "R4_invalid_direction"

    try:
        vc = int(row["vehicle_count"])
        speed = float(row["avg_speed"])
        occ = float(row["occupancy"])
    except ValueError:
        return False, "R5_out_of_range"
    if not (q["min_vehicle_count"] <= vc <= q["max_vehicle_count"]):
        return False, "R5_out_of_range"
    if not (q["min_speed"] <= speed <= q["max_speed"]):
        return False, "R5_out_of_range"
    if not (q["min_occupancy"] <= occ <= q["max_occupancy"]):
        return False, "R5_out_of_range"
    if row["vehicle_type"] not in q["vehicle_types"]:
        return False, "R5_out_of_range"
    return True, None


def clean_file(raw_csv, cfg, out_csv):
    """清洗 CSV，返回 (质量报告 dict, 输出路径)。"""
    raw_csv = Path(raw_csv)
    out_csv = Path(out_csv)
    if not raw_csv.is_file():
        raise CleanError(f"原始文件不存在: {raw_csv}")
    out_csv.parent.mkdir(parents=True, exist_ok=True)

    rejected = {name: 0 for name in RULE_NAMES}
    seen_ids = set()
    total = 0
    kept = 0
    sensor_minutes = {}
    with raw_csv.open("r", encoding="utf-8-sig", newline="") as fin, \
            out_csv.open("w", encoding="utf-8", newline="") as fout:
        reader = csv.DictReader(fin)
        if reader.fieldnames is None or not REQUIRED_COLUMNS.issubset(set(reader.fieldnames)):
            raise CleanError(f"缺少必要列: {sorted(REQUIRED_COLUMNS - set(reader.fieldnames or []))}")
        writer = csv.DictWriter(fout, fieldnames=RAW_HEADER)
        writer.writeheader()
        for row in reader:
            total += 1
            ok, rule = clean_value(row, cfg)
            if not ok:
                rejected[rule] += 1
                continue
            if row["event_id"] in seen_ids:
                rejected["R6_duplicate_id"] += 1
                continue
            seen_ids.add(row["event_id"])
            writer.writerow({c: row[c] for c in RAW_HEADER})
            kept += 1
            sid = row["sensor_id"]
            sensor_minutes[sid] = sensor_minutes.get(sid, 0) + 1

    report = {
        "raw_rows": total,
        "clean_rows": kept,
        "rejected_total": sum(rejected.values()),
        "rejected_by_rule": rejected,
        "keep_rate": round(kept / total, 6) if total else 0.0,
        "sensor_count": len(sensor_minutes),
        "expected_minutes_per_sensor": cfg["data"]["days"] * 1440,
        "min_sensor_coverage": min(sensor_minutes.values()) if sensor_minutes else 0,
        "max_sensor_coverage": max(sensor_minutes.values()) if sensor_minutes else 0,
    }
    return report, out_csv
