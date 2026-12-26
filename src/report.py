"""输出 CSV、Markdown 与自包含 HTML 报告（无外部依赖）。"""
import csv
import html
import json
from datetime import datetime
from pathlib import Path

from .analytics import _slot_label

FLOW_FIELDS = ["road_id", "road_name", "direction", "hour_slot", "flow", "avg_speed", "sample_count"]
PEAK_FIELDS = [
    "road_id", "road_name", "direction", "am_peak_slot", "am_peak_flow", "am_rel_err",
    "pm_peak_slot", "pm_peak_flow", "pm_rel_err", "day_peak_slot", "day_peak_flow",
    "day_peak_avg_per_day", "capacity_per_hour", "saturation", "congestion_level",
    "dual_path_max_diff", "status",
]


def write_reports(out_dir, cfg, quality, stream_agg, comparison, peak_rows, peak_summary, timings, seed):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    road_map = cfg["road_map"]
    slot_minutes = cfg["data"]["slot_minutes"]

    flow_rows = []
    for (rid, direction, slot), val in sorted(stream_agg.items()):
        flow_rows.append({
            "road_id": rid,
            "road_name": road_map[rid]["name"],
            "direction": direction,
            "hour_slot": _slot_label(slot, slot_minutes),
            "flow": val["flow"],
            "avg_speed": round(val["speed_sum"] / val["count"], 2),
            "sample_count": val["count"],
        })
    _write_csv(out_dir / "flow_by_road_slot.csv", FLOW_FIELDS, flow_rows)
    _write_csv(out_dir / "peak_verification.csv", PEAK_FIELDS, peak_rows)
    (out_dir / "quality_report.json").write_text(
        json.dumps({"quality": quality, "dual_path_comparison": comparison, "peak_summary": peak_summary,
                    "timings_seconds": timings, "seed": seed}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    md = _markdown(cfg, quality, comparison, peak_rows, peak_summary, timings, seed)
    (out_dir / "run_report.md").write_text(md, encoding="utf-8")
    (out_dir / "run_report.html").write_text(
        _html(cfg, quality, comparison, peak_rows, peak_summary, timings, seed, flow_rows),
        encoding="utf-8",
    )
    return {"flow_rows": len(flow_rows), "peak_rows": len(peak_rows), "out_dir": str(out_dir)}


def _write_csv(path, fields, rows):
    with Path(path).open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def _markdown(cfg, quality, comparison, peak_rows, peak_summary, timings, seed):
    lines = [
        "# 城市交通网流量分析系统 —— 运行与核对报告",
        "",
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}　|　随机种子：`{seed}`　|　版本：{cfg['project']['version']}",
        "",
        "## 1. 数据质量",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 原始记录数 | {quality['raw_rows']:,} |",
        f"| 清洗后有效记录数 | {quality['clean_rows']:,} |",
        f"| 剔除总数 | {quality['rejected_total']:,} |",
        f"| 保留率 | {quality['keep_rate'] * 100:.2f}% |",
        f"| 检测断面数 | {quality['sensor_count']} |",
        "",
        "| 清洗规则 | 剔除条数 |",
        "|---|---|",
    ]
    for k, v in quality["rejected_by_rule"].items():
        lines.append(f"| {k} | {v:,} |")
    lines += [
        "",
        "## 2. 双路径一致性核对",
        "",
        f"- 统计单元数：{comparison['cells']}",
        f"- 流式聚合 vs SQLite SQL 最大流量差：**{comparison['max_flow_diff']}**",
        f"- 不一致单元数：**{comparison['mismatch_count']}**",
        f"- 判定：{'PASS' if comparison['passed'] else 'FAIL'}",
        "",
        "## 3. 高峰核对结果",
        "",
        f"- 路段×方向组合：{peak_summary['total_pairs']}，通过 **{peak_summary['passed']}**，失败 {peak_summary['failed']}",
        f"- 峰值相对理论基准最大误差：**{peak_summary['max_relative_error'] * 100:.2f}%**（阈值 < 5%）",
        f"- 超饱和组合：{peak_summary['oversaturated']}，接近饱和：{peak_summary['near_saturated']}",
        "",
        "| 路段 | 方向 | 早高峰时段 | 早高峰流量 | 晚高峰时段 | 晚高峰流量 | 全天峰值时段 | 峰值/设计能力 | 判定 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in peak_rows:
        lines.append(
            f"| {r['road_name']}({r['road_id']}) | {r['direction']} | {r['am_peak_slot']} | {r['am_peak_flow']:,} "
            f"| {r['pm_peak_slot']} | {r['pm_peak_flow']:,} | {r['day_peak_slot']} | {r['saturation']:.2f} | {r['status']} |"
        )
    lines += ["", "## 4. 性能实测", "", "| 阶段 | 耗时（秒） |", "|---|---|"]
    for k, v in timings.items():
        lines.append(f"| {k} | {v:.2f} |")
    lines.append(f"| **合计** | **{sum(timings.values()):.2f}** |")
    lines += ["", "> 注：全部数据由固定随机种子程序化合成，不含任何真实个人出行信息；高峰基准由生成模型注入，仅用于链路正确性校验。", ""]
    return "\n".join(lines)


def _html(cfg, quality, comparison, peak_rows, peak_summary, timings, seed, flow_rows):
    e = html.escape
    top = sorted(peak_rows, key=lambda r: -r["day_peak_flow"])[:8]
    bars = "".join(
        f'<div class="bar-row"><span class="bar-label">{e(r["road_name"])} {e(r["direction"])}</span>'
        f'<div class="bar-track"><div class="bar" style="width:{min(100, r["day_peak_flow"] / top[0]["day_peak_flow"] * 100):.1f}%"></div></div>'
        f'<span class="bar-val">{r["day_peak_flow"]:,}</span></div>'
        for r in top
    )
    rows_html = "".join(
        "<tr>" + "".join(f"<td>{e(str(r[k]))}</td>" for k in
                         ["road_name", "direction", "am_peak_slot", "am_peak_flow", "pm_peak_slot",
                          "pm_peak_flow", "day_peak_slot", "saturation", "congestion_level", "status"]) + "</tr>"
        for r in peak_rows
    )
    rule_html = "".join(f"<li><code>{e(k)}</code>：{v:,} 条</li>" for k, v in quality["rejected_by_rule"].items())
    timing_html = "".join(f"<tr><td>{e(k)}</td><td>{v:.2f} s</td></tr>" for k, v in timings.items())
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>城市交通网流量分析 - 运行报告</title>
<style>
body{{font-family:"Microsoft YaHei",sans-serif;background:#f5f7fb;color:#1f2937;margin:0;padding:32px}}
.wrap{{max-width:1180px;margin:auto;background:#fff;padding:32px 40px;border-radius:12px;box-shadow:0 2px 16px #e5e7eb}}
h1{{margin:0 0 6px;font-size:26px}} .sub{{color:#6b7280;font-size:13px;margin-bottom:24px}}
h2{{font-size:18px;margin:28px 0 12px;border-left:4px solid #2563eb;padding-left:10px}}
.cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}}
.card{{background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:14px}}
.card .k{{font-size:12px;color:#64748b}} .card .v{{font-size:22px;font-weight:700;color:#0f172a;margin-top:4px}}
.pass{{color:#15803d;font-weight:700}} .warn{{color:#b45309;font-weight:700}}
table{{width:100%;border-collapse:collapse;font-size:13px;margin-top:8px}}
th,td{{border:1px solid #e5e7eb;padding:7px 9px;text-align:center}} th{{background:#eff6ff;color:#1e40af}}
.bar-row{{display:flex;align-items:center;gap:10px;margin:7px 0;font-size:13px}}
.bar-label{{width:140px;text-align:right}} .bar-track{{flex:1;background:#e5e7eb;height:16px;border-radius:8px;overflow:hidden}}
.bar{{height:100%;background:linear-gradient(90deg,#3b82f6,#ef4444)}} .bar-val{{width:90px;text-align:right;font-weight:600}}
.badge{{display:inline-block;background:#dcfce7;color:#166534;padding:3px 10px;border-radius:12px;font-weight:700}}
code{{background:#f1f5f9;padding:1px 5px;border-radius:4px}} ul{{font-size:13px;line-height:1.8}}
.foot{{margin-top:24px;font-size:12px;color:#6b7280;border-top:1px solid #e5e7eb;padding-top:12px}}
</style></head><body><div class="wrap">
<h1>基于大数据的城市交通网流量分析系统 · 运行与高峰核对报告</h1>
<div class="sub">生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ｜ 随机种子：{seed} ｜ v{cfg['project']['version']} ｜ 统计时段粒度：{cfg['data']['slot_minutes']} 分钟</div>
<div class="cards">
<div class="card"><div class="k">原始记录</div><div class="v">{quality['raw_rows']:,}</div></div>
<div class="card"><div class="k">清洗后有效记录</div><div class="v">{quality['clean_rows']:,}</div></div>
<div class="card"><div class="k">双路径最大差值</div><div class="v">{comparison['max_flow_diff']}</div></div>
<div class="card"><div class="k">高峰核对通过</div><div class="v pass">{peak_summary['passed']}/{peak_summary['total_pairs']}</div></div>
</div>
<h2>一、数据清洗质量（保留率 {quality['keep_rate']*100:.2f}%）</h2>
<ul>{rule_html}</ul>
<h2>二、双路径一致性 & 峰值误差</h2>
<p>流式分块聚合 vs SQLite SQL 聚合：共 {comparison['cells']} 个统计单元，不一致 {comparison['mismatch_count']} 个，判定
<span class="badge">{'PASS' if comparison['passed'] else 'FAIL'}</span>；峰值相对理论基准最大误差
<b>{peak_summary['max_relative_error']*100:.2f}%</b>（验收阈值 &lt; 5%）。超饱和路段×方向组合：{peak_summary['oversaturated']} 个。</p>
<h2>三、全天峰值 TOP8（14 天累计流量，veh）</h2>
{bars}
<h2>四、分路段高峰核对明细</h2>
<table><thead><tr><th>路段</th><th>方向</th><th>早高峰时段</th><th>早高峰流量</th><th>晚高峰时段</th><th>晚高峰流量</th><th>全天峰值时段</th><th>峰值/设计能力</th><th>拥堵等级</th><th>核对</th></tr></thead><tbody>{rows_html}</tbody></table>
<h2>五、性能实测</h2>
<table><thead><tr><th>阶段</th><th>耗时</th></tr></thead><tbody>{timing_html}<tr><td><b>合计</b></td><td><b>{sum(timings.values()):.2f} s</b></td></tr></tbody></table>
<div class="foot">说明：数据为固定随机种子合成数据，不含车牌或个人轨迹；理论基准由生成模型注入，用于独立核对高峰统计结果。本报告由 <code>src/pipeline.py</code> 自动生成，可在答辩现场重复运行验证。</div>
</div></body></html>"""
