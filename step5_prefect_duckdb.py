import os
import logging
import duckdb
import pandas as pd

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("Bangkok-Traffic-DE-Pipeline")

DATA_DIR = "data_processed"
DB_PATH = os.path.join(DATA_DIR, "traffic_warehouse.duckdb")

PARQUET_FILES = {
    "dim_camera": os.path.join(DATA_DIR, "dim_camera.parquet"),
    "images_manifest": os.path.join(DATA_DIR, "images_manifest.parquet"),
    "dim_weather": os.path.join(DATA_DIR, "dim_weather.parquet"),
    "fact_traffic": os.path.join(DATA_DIR, "fact_traffic.parquet"),
}


def validate_parquet_files(files_map: dict) -> dict:
    summary = {}
    for table_name, file_path in files_map.items():
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Missing required parquet file: {file_path}")

        df = pd.read_parquet(file_path)
        row_count = len(df)
        logger.info(f"Validated '{table_name}': {row_count:,} rows, {len(df.columns)} columns")
        summary[table_name] = row_count
    return summary


def build_duckdb_warehouse(files_map: dict, db_path: str) -> int:
    con = duckdb.connect(db_path)

    for table_name, file_path in files_map.items():
        clean_path = file_path.replace("\\", "/")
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

    view_count = con.execute("SELECT COUNT(*) FROM vw_traffic_enriched").fetchone()[0]
    con.close()
    return view_count


def run_de_warehouse_flow():
    summary = validate_parquet_files(PARQUET_FILES)
    enriched_rows = build_duckdb_warehouse(PARQUET_FILES, DB_PATH)

    logger.info("=== Data Engineering Pipeline Summary ===")
    for tbl, cnt in summary.items():
        logger.info(f"  - {tbl}: {cnt:,} rows")
    logger.info(f"  - vw_traffic_enriched (Joined View): {enriched_rows:,} rows")
    logger.info(f"DuckDB Warehouse saved at: {DB_PATH}")


if __name__ == "__main__":
    run_de_warehouse_flow()