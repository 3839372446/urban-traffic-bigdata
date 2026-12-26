"""合成城市交通断面检测数据，并输出无噪声的理论高峰基准。"""
import csv
import json
import math
import random
from datetime import datetime, timedelta
from pathlib import Path

RAW_HEADER = [
    "event_id", "timestamp", "road_id", "direction", "sensor_id",
    "vehicle_count", "avg_speed", "occupancy", "vehicle_type", "weather",
]
DIRTY_KINDS = [
    "empty_field", "bad_timestamp", "unknown_road", "bad_direction",
    "out_of_range", "duplicate_id",
]


def peak_factor(hour, road, peaks):
    am = (road["am_peak_factor"] - 1.0) * math.exp(-((hour - peaks["am_center"]) ** 2) / 1.8)
    pm = (road["pm_peak_factor"] - 1.0) * math.exp(-((hour - peaks["pm_center"]) ** 2) / 2.0)
    return 1.0 + am + pm


def expected_direction_hour(road, hour, day_factor, weather_factor, peaks):
    """单向理论小时流量（veh/h），不含随机噪声。"""
    return (road["base_flow_hour"] / 2.0) * peak_factor(hour, road, peaks) * day_factor * weather_factor


def _build_day_factors(cfg, rng):
    peaks = cfg["peaks"]
    factors = []
    for d in range(cfg["data"]["days"]):
        dt = cfg["start_date_obj"] + timedelta(days=d)
        day_factor = 1.0 if dt.weekday() < 5 else peaks["weekend_factor"]
        rainy = rng.random() < 0.20
        weather_factor = peaks["rainy_factor"] if rainy else 1.0
        factors.append((day_factor, weather_factor, "rainy" if rainy else "sunny"))
    return factors


def _cell_from_index(idx, n_roads, n_dirs, n_sensors):
    minute = idx % 1440
    idx //= 1440
    sensor = idx % n_sensors
    idx //= n_sensors
    direction = idx % n_dirs
    idx //= n_dirs
    road = idx % n_roads
    day = idx // n_roads
    return day, road, direction, sensor, minute


def generate_raw(cfg, out_csv, truth_json=None, records=None, dirty_ratio=None, seed=None):
    """生成原始检测记录 CSV 与理论基准 JSON，返回统计信息。"""
    data = cfg["data"]
    peaks = cfg["peaks"]
    quality = cfg["quality"]
    roads = cfg["roads"]
    n_roads = len(roads)
    n_sensors = data["sensors_per_direction"]
    total_records = records if records is not None else data["records"]
    dirty_ratio = dirty_ratio if dirty_ratio is not None else data["dirty_ratio"]
    rng = random.Random(seed if seed is not None else cfg["project"]["random_seed"])

    days = data["days"]
    total_cells = days * n_roads * 2 * n_sensors * 1440
    stride = total_cells / total_records
    day_factors = _build_day_factors(cfg, rng)

    # 理论基准：按抽样比例缩放后的期望累计流量（与生成记录数匹配）
    # 理论基准按抽样比例与预期清洗保留率缩放，使其与有效明细可比
    scale = (total_records / total_cells) * (1.0 - dirty_ratio)
    truth = {}
    for road in roads:
        for direction in road["directions"]:
            for hour in range(24):
                truth[f"{road['road_id']}|{direction}|{hour}"] = round(
                    sum(expected_direction_hour(road, hour, df, wf, peaks)
                        for df, wf, _ in day_factors) * scale, 2
                )

    out_csv = Path(out_csv)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    dirty_count = 0
    seen_ids = set()
    start_dt = datetime.combine(cfg["start_date_obj"], datetime.min.time())

    with out_csv.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(RAW_HEADER)
        for n in range(total_records):
            cell = int(n * stride)
            day, ri, di, si, minute = _cell_from_index(cell, n_roads, 2, n_sensors)
            road = roads[ri]
            direction = road["directions"][di]
            hour = minute // 60
            dt = start_dt + timedelta(days=day, minutes=minute)
            day_factor, weather_factor, weather = day_factors[day]
            exp_hour = expected_direction_hour(road, hour, day_factor, weather_factor, peaks)
            mu = exp_hour / (60.0 * n_sensors)
            vc = max(0, int(round(rng.gauss(mu, peaks["noise_ratio"] * mu))))
            load = exp_hour / road["capacity_per_hour"]
            speed = road["free_speed"] / (1.0 + 0.55 * load) + rng.gauss(0, 2.0)
            speed = round(min(120.0, max(5.0, speed)), 1)
            occ = round(min(0.99, max(0.02, load + rng.gauss(0, 0.02))), 3)

            row = [
                f"E{n:08d}",
                dt.strftime("%Y-%m-%d %H:%M:%S"),
                road["road_id"],
                direction,
                f"{road['road_id']}-S{si + 1}-{direction}",
                str(vc),
                str(speed),
                str(occ),
                rng.choices(quality["vehicle_types"], weights=[0.82, 0.08, 0.10])[0],
                weather,
            ]

            if rng.random() < dirty_ratio:
                kind = DIRTY_KINDS[dirty_count % len(DIRTY_KINDS)]
                dirty_count += 1
                row = _inject_fault(row, kind, road, rng, n)
            if row[0] not in seen_ids:
                seen_ids.add(row[0])
            writer.writerow(row)

    if truth_json:
        truth_path = Path(truth_json)
        truth_path.parent.mkdir(parents=True, exist_ok=True)
        truth_path.write_text(json.dumps({
            "note": "无噪声理论累计流量，按 (road_id|direction|hour) 索引，仅用于高峰核对",
            "days": days,
            "sensors_per_direction": n_sensors,
            "scale": round(scale, 8),
            "expected": truth,
        }, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "total": total_records,
        "injected_dirty": dirty_count,
        "grid_cells": total_cells,
        "roads": n_roads,
        "days": days,
        "sensors_per_direction": n_sensors,
        "out_csv": str(out_csv),
    }


def _inject_fault(row, kind, road, rng, current_index):
    bad = list(row)
    if kind == "empty_field":
        bad[5] = ""
    elif kind == "bad_timestamp":
        bad[1] = "2026-99-99 25:61:00"
    elif kind == "unknown_road":
        bad[2] = "R99"
        bad[4] = "R99-S1-未知"
    elif kind == "bad_direction":
        bad[3] = "逆行"
    elif kind == "out_of_range":
        bad[5] = str(rng.choice([-5, 999]))
        bad[6] = str(rng.choice([-1.0, 999.0]))
    elif kind == "duplicate_id":
        bad[0] = f"E{rng.randrange(0, max(1, current_index)):08d}"
    return bad
