"""SQLite 仓储：清洗明细入库与索引。"""
import csv
import sqlite3
from pathlib import Path

from .generator import RAW_HEADER


def init_db(db_path):
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE traffic_clean (
            event_id TEXT PRIMARY KEY,
            timestamp TEXT NOT NULL,
            hour_slot INTEGER NOT NULL,
            road_id TEXT NOT NULL,
            direction TEXT NOT NULL,
            sensor_id TEXT NOT NULL,
            vehicle_count INTEGER NOT NULL,
            avg_speed REAL NOT NULL,
            occupancy REAL NOT NULL,
            vehicle_type TEXT NOT NULL,
            weather TEXT NOT NULL
        )
    """)
    return conn


def load_sqlite(clean_csv, db_path, chunk_size=50000):
    """将清洗明细按块写入 SQLite 并建索引，返回入库行数。"""
    clean_csv = Path(clean_csv)
    conn = init_db(db_path)
    columns = ["event_id", "timestamp", "hour_slot"] + [c for c in RAW_HEADER if c != "event_id" and c != "timestamp"]
    sql = "INSERT INTO traffic_clean (" + ",".join(columns) + ") VALUES (" + ",".join(["?"] * len(columns)) + ")"
    total = 0
    try:
        with clean_csv.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames is None or not set(RAW_HEADER).issubset(set(reader.fieldnames)):
                raise ValueError("清洗文件缺少必要列")
            batch = []
            for row in reader:
                batch.append((
                    row["event_id"], row["timestamp"], int(row["timestamp"][11:13]),
                    row["road_id"], row["direction"], row["sensor_id"],
                    int(row["vehicle_count"]), float(row["avg_speed"]), float(row["occupancy"]),
                    row["vehicle_type"], row["weather"],
                ))
                if len(batch) >= chunk_size:
                    conn.executemany(sql, batch)
                    total += len(batch)
                    batch.clear()
            if batch:
                conn.executemany(sql, batch)
                total += len(batch)
        conn.execute("CREATE INDEX idx_road_dir_slot ON traffic_clean(road_id, direction, hour_slot)")
        conn.execute("CREATE INDEX idx_timestamp ON traffic_clean(timestamp)")
        conn.commit()
    finally:
        conn.close()
    return total
