import logging
from pathlib import Path
import duckdb
import pandas as pd

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("Bangkok-Traffic-DE-Pipeline")

DE_DIR = Path(__file__).resolve().parent
DATA_DIR = DE_DIR / "data_processed"
DB_PATH = DATA_DIR / "traffic_warehouse.duckdb"
DATAMART_PATH = DATA_DIR / "traffic_datamart.parquet"

PARQUET_FILES = {
    "dim_camera": DATA_DIR / "dim_camera.parquet",
    "images_manifest": DATA_DIR / "images_manifest.parquet",
    "dim_weather": DATA_DIR / "dim_weather.parquet",
    "fact_traffic": DATA_DIR / "fact_traffic.parquet",
    "dim_district": DATA_DIR / "dim_district.parquet",
    "dim_camera_district": DATA_DIR / "dim_camera_district.parquet",
    "dim_holiday": DATA_DIR / "dim_holiday.parquet",
}


def validate_parquet_files(files_map: dict) -> dict:
  summary = {}
  for table_name, file_path in files_map.items():
    if not file_path.exists():
      raise FileNotFoundError(f"Missing required parquet file: {file_path}")

    df = pd.read_parquet(file_path)
    row_count = len(df)
    logger.info(
        f"Validated '{table_name}': {row_count:,} rows, {len(df.columns)}"
        " columns"
    )
    summary[table_name] = row_count
  return summary


def build_duckdb_warehouse(files_map: dict, db_path: Path) -> int:
  con = duckdb.connect(str(db_path))

  for table_name, file_path in files_map.items():
    clean_path = str(file_path).replace("\\", "/")
    con.execute(f"""
            CREATE OR REPLACE TABLE {table_name} AS
            SELECT * FROM read_parquet('{clean_path}');
        """)
    logger.info(f"Loaded table '{table_name}' into DuckDB.")

  con.execute("""
        CREATE OR REPLACE VIEW vw_traffic_enriched AS
        SELECT
            f.*,
            c.* EXCLUDE (camera_id),
            w.* EXCLUDE (camera_id, hour_timestamp)
        FROM fact_traffic f
        LEFT JOIN dim_camera c
            ON f.camera_id = c.camera_id
        LEFT JOIN dim_weather w
            ON f.camera_id = w.camera_id
            AND f.hour_timestamp = w.hour_timestamp;
    """)
  logger.info("Created analytical view 'vw_traffic_enriched'.")

  con.execute("""
        CREATE OR REPLACE VIEW vw_traffic_final AS
        SELECT
            e.*,
            cd.district_code,
            d.district_name_th,
            d.office_name,
            cd.match_method AS district_match_method,
            h.day_of_week,
            h.is_weekend,
            h.is_public_holiday,
            h.is_non_working_day,
            h.holiday_name_local
        FROM vw_traffic_enriched e
        LEFT JOIN dim_camera_district cd
            ON e.camera_id = cd.camera_id
        LEFT JOIN dim_district d
            ON cd.district_code = d.district_code
        LEFT JOIN dim_holiday h
            ON CAST(e.timestamp AS DATE) = h.date;
    """)
  logger.info(
      "Created final analytical view 'vw_traffic_final' with Bangkok district"
      " and holiday data."
  )

  clean_datamart_path = str(DATAMART_PATH).replace("\\", "/")
  con.execute(f"""
        COPY (SELECT * FROM vw_traffic_final)
        TO '{clean_datamart_path}' (FORMAT PARQUET);
    """)
  logger.info(f"Exported final Data Mart to: {DATAMART_PATH}")

  view_count = con.execute("SELECT COUNT(*) FROM vw_traffic_final").fetchone()[0]
  con.close()
  return view_count


def run_de_warehouse_flow():
  summary = validate_parquet_files(PARQUET_FILES)
  final_rows = build_duckdb_warehouse(PARQUET_FILES, DB_PATH)

  logger.info("=== Data Engineering Pipeline Summary ===")
  for tbl, cnt in summary.items():
    logger.info(f"  - {tbl}: {cnt:,} rows")
  logger.info(f"  - vw_traffic_final (Joined View): {final_rows:,} rows")
  logger.info(f"DuckDB Warehouse saved at: {DB_PATH}")
  logger.info(f"Final Data Mart saved at: {DATAMART_PATH}")


if __name__ == "__main__":
  run_de_warehouse_flow()