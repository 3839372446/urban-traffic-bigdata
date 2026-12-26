"""一键编排：生成 → 清洗 → 双路径聚合 → 高峰核对 → 报告输出。"""
import argparse
import json
import shutil
import sys
import time
from pathlib import Path

from .analytics import aggregate_sql, aggregate_stream, compare_aggregations, verify_peaks
from .cleaner import clean_file
from .config import load_config
from .generator import generate_raw
from .report import write_reports
from .storage import load_sqlite

ROOT = Path(__file__).resolve().parent.parent


def run(args):
    cfg = load_config(args.config)
    data = cfg["data"]
    records = args.records or (100000 if args.quick else data["records"])
    dirty_ratio = data["dirty_ratio"] if args.dirty_ratio is None else args.dirty_ratio
    seed = args.seed if args.seed is not None else cfg["project"]["random_seed"]
    slot_minutes = args.slot_minutes or data["slot_minutes"]
    cfg["data"]["slot_minutes"] = slot_minutes

    work = Path(args.workdir) if args.workdir else ROOT
    raw_dir = work / "data"
    out_dir = work / "outputs"
    raw_csv = raw_dir / "traffic_raw.csv"
    clean_csv = raw_dir / "traffic_clean.csv"
    truth_json = raw_dir / "ground_truth.json"
    db_path = raw_dir / "traffic.db"
    raw_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    timings = {}
    print(f"[1/6] 生成合成数据 records={records:,} seed={seed} dirty_ratio={dirty_ratio}")
    t0 = time.perf_counter()
    gen_info = generate_raw(cfg, raw_csv, truth_json, records=records, dirty_ratio=dirty_ratio, seed=seed)
    timings["数据生成"] = time.perf_counter() - t0
    print(f"      原始 {gen_info['total']:,} 行，注入脏数据 {gen_info['injected_dirty']:,} 行，耗时 {timings['数据生成']:.2f}s")

    print("[2/6] 规则清洗与质量评估")
    t0 = time.perf_counter()
    quality, _ = clean_file(raw_csv, cfg, clean_csv)
    timings["规则清洗"] = time.perf_counter() - t0
    print(f"      有效 {quality['clean_rows']:,} 行，剔除 {quality['rejected_total']:,} 行，保留率 {quality['keep_rate']*100:.2f}%，耗时 {timings['规则清洗']:.2f}s")

    print(f"[3/6] 路径一：流式分块聚合（slot={slot_minutes}min）")
    t0 = time.perf_counter()
    stream_agg = aggregate_stream(clean_csv, cfg)
    timings["流式聚合"] = time.perf_counter() - t0
    print(f"      统计单元 {len(stream_agg):,}，耗时 {timings['流式聚合']:.2f}s")

    print("[4/6] 路径二：SQLite 入库与 SQL 聚合")
    t0 = time.perf_counter()
    loaded = load_sqlite(clean_csv, db_path, chunk_size=data["chunk_size"])
    sql_agg = aggregate_sql(db_path, slot_minutes)
    timings["SQLite入库与聚合"] = time.perf_counter() - t0
    print(f"      入库 {loaded:,} 行，统计单元 {len(sql_agg):,}，耗时 {timings['SQLite入库与聚合']:.2f}s")

    print("[5/6] 双路径一致性与高峰核对")
    t0 = time.perf_counter()
    comparison = compare_aggregations(stream_agg, sql_agg)
    peak_rows, peak_summary = verify_peaks(stream_agg, sql_agg, truth_json, cfg)
    timings["高峰核对"] = time.perf_counter() - t0
    print(f"      双路径差异 {comparison['max_flow_diff']}，高峰核对 {peak_summary['passed']}/{peak_summary['total_pairs']} PASS，"
          f"最大相对误差 {peak_summary['max_relative_error']*100:.2f}%，耗时 {timings['高峰核对']:.2f}s")

    print("[6/6] 输出报告")
    t0 = time.perf_counter()
    # 保留可分享的小样例（前 N 行原始记录）
    sample_csv = work / "data" / "sample" / "traffic_sample.csv"
    sample_csv.parent.mkdir(parents=True, exist_ok=True)
    with raw_csv.open("r", encoding="utf-8-sig", newline="") as fin, \
            sample_csv.open("w", encoding="utf-8", newline="") as fout:
        for i, line in enumerate(fin):
            if i > data["sample_records"]:
                break
            fout.write(line)
    timings["报告与样例输出"] = time.perf_counter() - t0
    rep = write_reports(out_dir, cfg, quality, stream_agg, comparison, peak_rows, peak_summary, timings, seed)
    print(f"      报告输出至 {out_dir}（{rep['flow_rows']} 条时段统计，{rep['peak_rows']} 条高峰核对）")
    print(f"总耗时 {sum(timings.values()):.2f}s")

    ok = comparison["passed"] and peak_summary["failed"] == 0
    print("验收判定:", "PASS" if ok else "FAIL")
    return 0 if ok else 2


def main(argv=None):
    p = argparse.ArgumentParser(description="基于大数据的城市交通网流量分析系统")
    p.add_argument("--config", default=None, help="配置文件路径")
    p.add_argument("--records", type=int, default=None, help="生成记录数（默认取配置）")
    p.add_argument("--dirty-ratio", type=float, default=None, help="脏数据注入比例")
    p.add_argument("--slot-minutes", type=int, default=None, choices=[5, 10, 15, 20, 30, 60])
    p.add_argument("--seed", type=int, default=None, help="随机种子")
    p.add_argument("--quick", action="store_true", help="CI 冒烟模式（10 万行）")
    p.add_argument("--workdir", default=None, help="数据与输出目录")
    return run(p.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
