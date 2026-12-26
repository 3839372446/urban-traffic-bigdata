"""配置加载与校验。"""
import json
from datetime import date, timedelta
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config" / "settings.json"


class ConfigError(ValueError):
    """配置不合法。"""


def load_config(path=None):
    path = Path(path) if path else DEFAULT_CONFIG
    if not path.is_file():
        raise ConfigError(f"配置文件不存在: {path}")
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"配置文件解析失败: {exc}") from exc

    for section in ("project", "data", "peaks", "quality", "roads"):
        if section not in cfg:
            raise ConfigError(f"缺少配置节: {section}")

    data = cfg["data"]
    if not isinstance(data.get("days"), int) or data["days"] <= 0:
        raise ConfigError("data.days 必须为正整数")
    if not isinstance(data.get("records"), int) or data["records"] <= 0:
        raise ConfigError("data.records 必须为正整数")
    if data.get("slot_minutes") not in (5, 10, 15, 20, 30, 60):
        raise ConfigError("data.slot_minutes 必须为 5/10/15/20/30/60")
    if not 0 <= data.get("dirty_ratio", -1) < 1:
        raise ConfigError("data.dirty_ratio 必须在 [0, 1) 内")
    try:
        start = date.fromisoformat(data["start_date"])
    except (KeyError, ValueError, TypeError) as exc:
        raise ConfigError(f"data.start_date 非法: {exc}") from exc
    data["end_date_exclusive"] = (start + timedelta(days=data["days"])).isoformat()

    roads = cfg["roads"]
    if not isinstance(roads, list) or not roads:
        raise ConfigError("roads 不能为空")
    ids = [r.get("road_id") for r in roads]
    if len(set(ids)) != len(ids):
        raise ConfigError("road_id 存在重复")
    for r in roads:
        for key in ("road_id", "name", "directions", "capacity_per_hour", "base_flow_hour"):
            if key not in r:
                raise ConfigError(f"路段配置 {r.get('road_id')} 缺少 {key}")
        if r["capacity_per_hour"] <= 0 or r["base_flow_hour"] <= 0:
            raise ConfigError(f"路段 {r['road_id']} 流量参数必须为正")
    cfg["road_map"] = {r["road_id"]: r for r in roads}
    cfg["start_date_obj"] = start
    return cfg
