# 基于大数据的城市交通网流量分析系统

面向《大数据综合实训》的独立可复现项目。以分钟级断面检测数据为输入，完成规则清洗、按「路段 × 时段」统计流量，并通过**流式分块聚合 vs SQLite SQL 聚合**与**理论高峰基准**三重核对高峰值。

## 核心验收条件

- 按路段和时段统计流量（12 条路段 × 2 方向 × 24 小时，可配 5/15/60 分钟粒度）
- 核对高峰值：早高峰 07:00–08:59、晚高峰 17:00–18:59，核对峰值时段、峰值流量、理论误差与饱和度
- 全部数据由固定随机种子程序化合成，不含个人与敏感信息

## 环境要求

Python 3.9+，**零第三方依赖**（仅使用标准库 `csv/sqlite3/json/random/unittest`）。无需安装 Spark、Pandas 或数据库服务，适合实验室离线环境现场运行。

## 快速运行

```bash
# 全量运行（967,680 条原始记录，约 100 万行）
python -m src.pipeline

# CI 冒烟模式（10 万行，约 6 秒完成）
python -m src.pipeline --quick

# 自定义参数
python -m src.pipeline --records 200000 --slot-minutes 15 --seed 20261012
```

Windows 可直接双击 `scripts/run_demo.bat`。

## 输出说明

| 文件 | 内容 |
|---|---|
| `data/traffic_raw.csv` | 原始分钟级检测记录（含 3% 注入脏数据） |
| `data/traffic_clean.csv` | 清洗后有效明细 |
| `data/ground_truth.json` | 无噪声理论累计流量（仅用于核对） |
| `data/traffic.db` | SQLite 仓储与索引 |
| `data/sample/traffic_sample.csv` | 可分享样例（5001 行） |
| `outputs/flow_by_road_slot.csv` | 路段 × 方向 × 时段流量统计表 |
| `outputs/peak_verification.csv` | 高峰核对明细表（含 PASS/FAIL） |
| `outputs/quality_report.json` | 清洗质量与双路径核对统计 |
| `outputs/run_report.md` / `.html` | 面向报告与答辩的运行报告 |

## 测试

```bash
python -m unittest discover -s tests -v
```

覆盖：6 条清洗规则单元测试、时段边界、异常输入、流式 vs SQL 一致性、固定种子回归测试、高峰核对失败场景。

## 目录与文档

- `docs/01-总体设计文档.md`：需求、架构、数据规模、验收指标、扩展路径
- `docs/02-详细设计文档.md`：数据字典、清洗规则、算法公式、模块接口、SQLite 表结构、测试设计
- `docs/03-AI协作与决策记录.md`：工具/智能体/模型对比与两次人工决策
- `docs/04-项目管理与里程碑.md`：看板、里程碑、计划/实际进度与偏差
- `docs/05-答辩准备.md`：答辩问题与现场演示脚本
