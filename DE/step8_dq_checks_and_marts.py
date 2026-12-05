"""Step 8: data-quality checks on the warehouse + pre-aggregated marts for the BI dashboard.

Outputs (in data_processed/):
  dq_report.md / dq_report.json     - result of every check
  mart_camera_hour.parquet          - 1 row per camera x hour
  mart_district_hour.parquet        - 1 row per district x hour
Exit code 1 if any hard (error) check fails.
"""
import json
import sys
from datetime import datetime

import duckdb

from config import DATA_DIR, WAREHOUSE_PATH

REPORT_MD = DATA_DIR / "dq_report.md"
REPORT_JSON = DATA_DIR / "dq_report.json"
MART_CAM_HOUR = DATA_DIR / "mart_camera_hour.parquet"
MART_DIST_HOUR = DATA_DIR / "mart_district_hour.parquet"

NULL_WARN_PCT = 5.0
CRITICAL_COLS = ["rain_mm", "temperature_c", "pm2_5", "district_code", "road_type"]


def q(con, sql):
    return con.execute(sql).fetchone()[0]


def run(db_path=WAREHOUSE_PATH, out_dir=DATA_DIR):
    con = duckdb.connect(str(db_path))
    results = []  # (status, name, detail)  status: PASS / FAIL / WARN / INFO

    def add(status, name, detail):
        results.append({"status": status, "check": name, "detail": detail})
        print(f"[{status}] {name}: {detail}")

    # ---------- hard checks ----------
    n_fact = q(con, "SELECT COUNT(*) FROM fact_traffic")
    n_final = q(con, "SELECT COUNT(*) FROM vw_traffic_final")
    add("PASS" if n_fact == n_final else "FAIL", "No join fan-out",
        f"fact_traffic={n_fact:,} rows, vw_traffic_final={n_final:,} rows")

    dups = q(con, """SELECT COUNT(*) FROM (SELECT camera_id, timestamp FROM fact_traffic
                     GROUP BY 1, 2 HAVING COUNT(*) > 1)""")
    add("PASS" if dups == 0 else "FAIL", "Unique (camera_id, timestamp)", f"{dups} duplicated keys")

    orphans = q(con, """SELECT COUNT(DISTINCT camera_id) FROM fact_traffic
                        WHERE camera_id NOT IN (SELECT camera_id FROM dim_camera)""")
    add("PASS" if orphans == 0 else "FAIL", "Referential integrity fact -> dim_camera",
        f"{orphans} camera_id values missing from dim_camera")

    bad_idx = q(con, "SELECT COUNT(*) FROM fact_traffic WHERE congestion_index < 0 OR congestion_index > 100")
    add("PASS" if bad_idx == 0 else "FAIL", "congestion_index within 0-100", f"{bad_idx} rows out of range")

    neg = q(con, "SELECT COUNT(*) FROM fact_traffic WHERE total_vehicles < 0 OR pcu_total < 0")
    add("PASS" if neg == 0 else "FAIL", "No negative vehicle counts / PCU", f"{neg} rows")

    # ---------- warnings ----------
    n_cam_fact = q(con, "SELECT COUNT(DISTINCT camera_id) FROM fact_traffic")
    n_cam_dim = q(con, "SELECT COUNT(*) FROM dim_camera")
    add("PASS" if n_cam_fact == n_cam_dim else "WARN", "All cameras present in fact",
        f"{n_cam_fact} cameras in fact vs {n_cam_dim} in dim_camera")

    for col in CRITICAL_COLS:
        pct = q(con, f"""SELECT 100.0 * SUM(CASE WHEN {col} IS NULL THEN 1 ELSE 0 END) / COUNT(*)
                         FROM vw_traffic_final""")
        add("PASS" if pct <= NULL_WARN_PCT else "WARN", f"Null rate of {col}", f"{pct:.2f}%")

    unknown_w = q(con, "SELECT COUNT(*) FROM vw_traffic_final WHERE rain_category = 'unknown'")
    add("PASS" if unknown_w == 0 else "WARN", "Rows without weather data (rain_category='unknown')",
        f"{unknown_w:,} rows")

    no_dist = q(con, "SELECT COUNT(DISTINCT camera_id) FROM vw_traffic_final WHERE district_code IS NULL")
    add("PASS" if no_dist == 0 else "WARN", "Cameras without a district", f"{no_dist} cameras")

    n_holidays = q(con, "SELECT COUNT(DISTINCT CAST(timestamp AS DATE)) FROM vw_traffic_final WHERE is_public_holiday")
    add("PASS" if n_holidays > 0 else "WARN", "Public holidays inside the data range",
        f"{n_holidays} holiday date(s) - " + ("" if n_holidays > 0 else
            "dim_holiday carries no signal for this date range"))

    # ---------- info ----------
    lo, hi, n_days = con.execute("""SELECT MIN(timestamp), MAX(timestamp), COUNT(DISTINCT CAST(timestamp AS DATE))
                                    FROM fact_traffic""").fetchone()
    add("INFO", "Date range", f"{lo} -> {hi} ({n_days} distinct dates)")

    mn, mx, avg = con.execute("""SELECT MIN(c), MAX(c), AVG(c) FROM
                                 (SELECT COUNT(*) c FROM fact_traffic GROUP BY camera_id)""").fetchone()
    add("INFO", "Valid images per camera", f"min={mn}, max={mx}, mean={avg:.0f}")

    methods = con.execute("""SELECT district_match_method, COUNT(DISTINCT camera_id)
                             FROM vw_traffic_final GROUP BY 1 ORDER BY 2 DESC""").fetchall()
    add("INFO", "District match method (cameras)", ", ".join(f"{m}={n}" for m, n in methods))

    lvl = con.execute("""SELECT congestion_level, COUNT(*) FROM fact_traffic
                         GROUP BY 1 ORDER BY 2 DESC""").fetchall()
    add("INFO", "Congestion level distribution", ", ".join(f"{l}={n:,}" for l, n in lvl))

    # ---------- marts for the dashboard ----------
    con.execute("""
        CREATE OR REPLACE TABLE mart_camera_hour AS
        SELECT
            camera_id,
            hour_timestamp,
            any_value("hour")              AS "hour",
            bool_or(is_night)              AS is_night,
            any_value(location)            AS location,
            any_value(latitude)            AS latitude,
            any_value(longitude)           AS longitude,
            any_value(district_name_th)    AS district_name_th,
            any_value(road_type)           AS road_type,
            any_value(temperature_c)       AS temperature_c,
            any_value(rain_mm)             AS rain_mm,
            any_value(rain_category)       AS rain_category,
            any_value(is_raining)          AS is_raining,
            any_value(pm2_5)               AS pm2_5,
            any_value(day_of_week)         AS day_of_week,
            COUNT(*)                       AS n_images,
            AVG(total_vehicles)            AS avg_vehicles,
            AVG(pcu_total)                 AS avg_pcu,
            AVG(congestion_index)          AS avg_congestion_index,
            MAX(congestion_index)          AS max_congestion_index,
            AVG(mean_conf)                 AS avg_detection_conf
        FROM vw_traffic_final
        GROUP BY camera_id, hour_timestamp
    """)
    con.execute("""
        CREATE OR REPLACE TABLE mart_district_hour AS
        SELECT
            district_name_th,
            hour_timestamp,
            COUNT(DISTINCT camera_id)      AS n_cameras,
            SUM(n_images)                  AS n_images,
            AVG(avg_pcu)                   AS avg_pcu,
            AVG(avg_congestion_index)      AS avg_congestion_index,
            MAX(max_congestion_index)      AS max_congestion_index,
            AVG(rain_mm)                   AS avg_rain_mm,
            AVG(temperature_c)             AS avg_temperature_c,
            AVG(pm2_5)                     AS avg_pm2_5
        FROM mart_camera_hour
        WHERE district_name_th IS NOT NULL
        GROUP BY district_name_th, hour_timestamp
    """)
    cam_path = str(out_dir / MART_CAM_HOUR.name).replace("\\", "/")
    dist_path = str(out_dir / MART_DIST_HOUR.name).replace("\\", "/")
    con.execute(f"COPY mart_camera_hour TO '{cam_path}' (FORMAT PARQUET)")
    con.execute(f"COPY mart_district_hour TO '{dist_path}' (FORMAT PARQUET)")
    n1 = q(con, "SELECT COUNT(*) FROM mart_camera_hour")
    n2 = q(con, "SELECT COUNT(*) FROM mart_district_hour")
    add("INFO", "Marts exported", f"mart_camera_hour={n1:,} rows, mart_district_hour={n2:,} rows")
    con.close()

    # ---------- report ----------
    failed = [r for r in results if r["status"] == "FAIL"]
    warned = [r for r in results if r["status"] == "WARN"]
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [f"# Data Quality Report ({stamp})", "",
             f"**{len(failed)} failed, {len(warned)} warnings**", "",
             "| Status | Check | Detail |", "|---|---|---|"]
    lines += [f"| {r['status']} | {r['check']} | {r['detail']} |" for r in results]
    (out_dir / REPORT_MD.name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out_dir / REPORT_JSON.name).write_text(
        json.dumps({"generated": stamp, "results": results}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    print(f"\nReport written to {out_dir / REPORT_MD.name}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(run())
