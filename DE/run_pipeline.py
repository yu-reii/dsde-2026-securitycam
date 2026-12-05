"""End-to-end orchestrator for the Bangkok CCTV data-engineering pipeline.

Usage
-----
    python run_pipeline.py                 # run everything, skip steps whose outputs already exist
    python run_pipeline.py --force         # re-run every step
    python run_pipeline.py --only 3        # run just step 3
    python run_pipeline.py --from 5        # run step 5 onwards
    python run_pipeline.py --list          # show the plan and exit

Step 4 (YOLO vehicle counting) runs on a Colab GPU (step4_yolo_inference.ipynb).
Download its output `fact_traffic.parquet` into data_processed/ before step 7.
The pipeline stops with a clear message if that file is missing.
"""
import argparse
import logging
import subprocess
import sys
import time

from config import (
    CAMERA_DISTRICT_PATH, CAMERA_PATH, CCTV_INFO_CSV, DATAMART_PATH, DATA_DIR,
    DE_DIR, DISTRICT_PATH, FACT_PATH, HOLIDAY_PATH, LOG_DIR, MANIFEST_PATH,
    WAREHOUSE_PATH, WEATHER_PATH, ZIP_PATH,
)

DQ_REPORT = DATA_DIR / "dq_report.md"

# (number, name, script, required inputs, outputs, always_rerun)
STEPS = [
    (1, "Camera dimension + OSM features", "step1_init_and_osm.py",
     [CCTV_INFO_CSV], [CAMERA_PATH], False),
    (2, "Image cleaning + manifest", "step2_clean_images.py",
     [ZIP_PATH], [MANIFEST_PATH], False),
    (3, "Weather + air quality (Open-Meteo)", "step3_fetch_weather.py",
     [CAMERA_PATH, MANIFEST_PATH], [WEATHER_PATH], False),
    (4, "YOLO vehicle counting (Colab, manual)", None,
     [MANIFEST_PATH], [FACT_PATH], False),
    (5, "BKK districts scrape + camera mapping", "step5_scrape_bkk_districts.py",
     [CAMERA_PATH], [DISTRICT_PATH, CAMERA_DISTRICT_PATH], False),
    (6, "Thai holidays calendar", "step6_fetch_holidays.py",
     [MANIFEST_PATH], [HOLIDAY_PATH], False),
    (7, "DuckDB warehouse + data mart", "step7_build_warehouse.py",
     [CAMERA_PATH, MANIFEST_PATH, WEATHER_PATH, FACT_PATH, DISTRICT_PATH,
      CAMERA_DISTRICT_PATH, HOLIDAY_PATH],
     [WAREHOUSE_PATH, DATAMART_PATH], True),
    (8, "Data quality checks + dashboard marts", "step8_dq_checks_and_marts.py",
     [WAREHOUSE_PATH], [DQ_REPORT], True),
]

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_DIR / "pipeline.log", encoding="utf-8"),
    ],
)
log = logging.getLogger("pipeline")


def run_step(num, name, script, requires, outputs, always, force):
    missing = [p for p in requires if not p.exists()]
    if missing:
        log.error("Step %d (%s) is missing inputs:", num, name)
        for p in missing:
            log.error("  - %s", p)
        if script is None or FACT_PATH in missing:
            log.error(
                "Run step4_yolo_inference.ipynb on Colab, then download "
                "fact_traffic.parquet into %s", DATA_DIR)
        return False

    if script is None:  # manual step, inputs/outputs verified above
        log.info("Step %d (%s): output found, nothing to run.", num, name)
        return True

    if not force and not always and all(p.exists() for p in outputs):
        log.info("Step %d (%s): outputs exist, skipping (use --force).", num, name)
        return True

    log.info("=== Step %d: %s (%s) ===", num, name, script)
    t0 = time.time()
    proc = subprocess.run([sys.executable, script], cwd=DE_DIR)
    if proc.returncode != 0:
        log.error("Step %d FAILED (exit code %d).", num, proc.returncode)
        return False
    log.info("Step %d finished in %.1fs.", num, time.time() - t0)
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="re-run steps even if outputs exist")
    ap.add_argument("--only", type=int, help="run only this step number")
    ap.add_argument("--from", dest="start", type=int, default=1, help="start from this step")
    ap.add_argument("--list", action="store_true", help="print the plan and exit")
    args = ap.parse_args()

    if args.list:
        for num, name, script, _, outs, always in STEPS:
            print(f"{num}. {name:<42} {script or '(manual / Colab)'}")
        return 0

    t0 = time.time()
    for num, name, script, requires, outputs, always in STEPS:
        if args.only is not None and num != args.only:
            continue
        if num < args.start:
            continue
        if not run_step(num, name, script, requires, outputs, always, args.force):
            log.error("Pipeline stopped at step %d.", num)
            return 1

    log.info("Pipeline completed in %.1fs. See %s", time.time() - t0, DQ_REPORT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
