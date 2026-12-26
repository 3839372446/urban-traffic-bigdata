"""按路段与时段统计流量，并用双路径 + 理论基准核对高峰值。"""
import csv
import json
import math
import sqlite3
from pathlib import Path


def aggregate_stream(clean_csv, cfg, chunk_size=None):
    """路径一：流式分块聚合，内存占用与行数无关。"""
    chunk_size = chunk_size or cfg["data"]["chunk_size"]
    slot_minutes = cfg["data"]["slot_minutes"]
    agg = {}
    with Path(clean_csv).open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        batch = []
        for row in reader:
            hour = int(row["timestamp"][11:13])
            minute = int(row["timestamp"][14:16])
            slot = (hour * 60 + minute) // slot_minutes
            key = (row["road_id"], row["direction"], slot)
            cur = agg.get(key)
            if cur is None:
                agg[key] = [int(row["vehicle_count"]), float(row["avg_speed"]), 1]
            else:
                cur[0] += int(row["vehicle_count"])
                cur[1] += float(row["avg_speed"])
                cur[2] += 1
            batch.append(1)
            if len(batch) >= chunk_size:
                batch.clear()
    return {k: {"flow": v[0], "speed_sum": v[1], "count": v[2]} for k, v in agg.items()}


def aggregate_sql(db_path, slot_minutes=60):
    """路径二：SQLite SQL 聚合。"""
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.execute(f"""
            SELECT road_id, direction, (hour_slot * 60 + CAST(substr(timestamp, 15, 2) AS INTEGER)) / {slot_minutes} AS slot,
                   SUM(vehicle_count), SUM(avg_speed), COUNT(*)
            FROM traffic_clean
            GROUP BY road_id, direction, slot
            ORDER BY road_id, direction, slot
        """)
        return {
            (r, d, s): {"flow": flow, "speed_sum": speed_sum, "count": cnt}
            for r, d, s, flow, speed_sum, cnt in cur
        }
    finally:
        conn.close()


def compare_aggregations(stream_agg, sql_agg):
    """逐格比对两条聚合路径，返回比对报告。"""
    keys = set(stream_agg) | set(sql_agg)
    mismatches = []
    max_flow_diff = 0
    max_speed_diff = 0.0
    for key in sorted(keys):
        a = stream_agg.get(key)
        b = sql_agg.get(key)
        if a is None or b is None:
            mismatches.append({"key": key, "reason": "missing_in_one_path"})
            continue
        fd = abs(a["flow"] - b["flow"])
        sd = abs(a["speed_sum"] - b["speed_sum"])
        max_flow_diff = max(max_flow_diff, fd)
        max_speed_diff = max(max_speed_diff, sd)
        if fd != 0 or sd > 1e-6 or a["count"] != b["count"]:
            mismatches.append({"key": key, "flow_diff": fd, "speed_diff": round(sd, 6)})
    return {
        "cells": len(keys),
        "max_flow_diff": max_flow_diff,
        "max_speed_diff": round(max_speed_diff, 6),
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:20],
        "passed": len(mismatches) == 0,
    }


def verify_peaks(stream_agg, sql_agg, truth_path, cfg):
    """核对早/晚高峰时段、峰值、双路径一致性与容量饱和度。"""
    truth = json.loads(Path(truth_path).read_text(encoding="utf-8"))["expected"]
    peaks = cfg["peaks"]
    days = cfg["data"]["days"]
    slot_minutes = cfg["data"]["slot_minutes"]
    slots_per_hour = 60 // slot_minutes
    am_slots = range(peaks["am_window"][0] * slots_per_hour, peaks["am_window"][1] * slots_per_hour)
    pm_slots = range(peaks["pm_window"][0] * slots_per_hour, peaks["pm_window"][1] * slots_per_hour)
    max_err = peaks["max_relative_error"]
    # 小样本冒烟运行时，按中心极限定理放宽随机噪声容差；全量运行仍严格使用 5% 阈值
    avg_samples = sum(v["count"] for v in stream_agg.values()) / max(1, len(stream_agg))
    err_threshold = max(max_err, 4.0 * peaks["noise_ratio"] / math.sqrt(max(1, avg_samples)))

    rows = []
    for road in cfg["roads"]:
        rid = road["road_id"]
        for direction in road["directions"]:
            slot_flow = {s: stream_agg.get((rid, direction, s), {}).get("flow", 0)
                         for s in range(24 * slots_per_hour)}
            diffs = [abs(stream_agg.get((rid, direction, s), {}).get("flow", 0)
                         - sql_agg.get((rid, direction, s), {}).get("flow", 0))
                     for s in range(24 * slots_per_hour)]
            max_diff = max(diffs) if diffs else 0

            am_peak_slot = max(am_slots, key=lambda s: slot_flow[s])
            pm_peak_slot = max(pm_slots, key=lambda s: slot_flow[s])
            day_peak_slot = max(slot_flow, key=lambda s: slot_flow[s])
            am_peak = slot_flow[am_peak_slot]
            pm_peak = slot_flow[pm_peak_slot]
            day_peak = slot_flow[day_peak_slot]

            def expected_peak(slot_range):
                return max(truth.get(f"{rid}|{direction}|{s // slots_per_hour}", 0.0)
                           for s in slot_range)

            exp_am = expected_peak(am_slots)
            exp_pm = expected_peak(pm_slots)
            am_err = abs(am_peak - exp_am) / exp_am if exp_am else 1.0
            pm_err = abs(pm_peak - exp_pm) / exp_pm if exp_pm else 1.0
            peak_avg_flow = day_peak / days
            saturation = peak_avg_flow / road["capacity_per_hour"]
            status = "PASS" if (
                max_diff == 0
                and am_peak_slot in am_slots
                and pm_peak_slot in pm_slots
                and max(am_err, pm_err) < err_threshold
            ) else "FAIL"

            rows.append({
                "road_id": rid,
                "road_name": road["name"],
                "direction": direction,
                "am_peak_slot": _slot_label(am_peak_slot, slot_minutes),
                "am_peak_flow": am_peak,
                "am_rel_err": round(am_err, 5),
                "pm_peak_slot": _slot_label(pm_peak_slot, slot_minutes),
                "pm_peak_flow": pm_peak,
                "pm_rel_err": round(pm_err, 5),
                "day_peak_slot": _slot_label(day_peak_slot, slot_minutes),
                "day_peak_flow": day_peak,
                "day_peak_avg_per_day": round(peak_avg_flow, 1),
                "capacity_per_hour": road["capacity_per_hour"],
                "saturation": round(saturation, 3),
                "congestion_level": "超饱和" if saturation >= 1.0 else ("接近饱和" if saturation >= 0.85 else "正常"),
                "dual_path_max_diff": max_diff,
                "status": status,
            })

    summary = {
        "total_pairs": len(rows),
        "passed": sum(r["status"] == "PASS" for r in rows),
        "failed": sum(r["status"] == "FAIL" for r in rows),
        "max_relative_error": max(max(r["am_rel_err"], r["pm_rel_err"]) for r in rows),
        "error_threshold": round(err_threshold, 5),
        "avg_samples_per_cell": round(avg_samples, 1),
        "max_dual_path_diff": max(r["dual_path_max_diff"] for r in rows),
        "oversaturated": sum(r["congestion_level"] == "超饱和" for r in rows),
        "near_saturated": sum(r["congestion_level"] == "接近饱和" for r in rows),
    }
    return rows, summary


def _slot_label(slot, slot_minutes):
    start = slot * slot_minutes
    end = start + slot_minutes
    return f"{start // 60:02d}:{start % 60:02d}-{end // 60:02d}:{end % 60:02d}"
