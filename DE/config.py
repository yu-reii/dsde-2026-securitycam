"""Shared paths for the Bangkok CCTV DE pipeline.

Every step imports from here, so the pipeline works no matter which
directory you launch it from.
"""
from pathlib import Path

DE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = DE_DIR.parent
DATA_DIR = DE_DIR / "data_processed"
LOG_DIR = DE_DIR / "logs"
DATA_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)


def _find(name: str) -> Path:
    """Look in the DE folder first, then the project root."""
    p = DE_DIR / name
    return p if p.exists() else PROJECT_ROOT / name


# Raw inputs
CCTV_INFO_CSV = _find("cctv_info.csv")
ZIP_PATH = _find("cctv_images.zip")

# Processed tables
CAMERA_PATH = DATA_DIR / "dim_camera.parquet"
MANIFEST_PATH = DATA_DIR / "images_manifest.parquet"
WEATHER_PATH = DATA_DIR / "dim_weather.parquet"
FACT_PATH = DATA_DIR / "fact_traffic.parquet"  # produced by the YOLO notebook (Colab)
DISTRICT_PATH = DATA_DIR / "dim_district.parquet"
CAMERA_DISTRICT_PATH = DATA_DIR / "dim_camera_district.parquet"
HOLIDAY_PATH = DATA_DIR / "dim_holiday.parquet"

# Warehouse / outputs
WAREHOUSE_PATH = DATA_DIR / "traffic_warehouse.duckdb"
DATAMART_PATH = DATA_DIR / "traffic_datamart.parquet"
