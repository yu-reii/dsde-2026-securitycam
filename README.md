# Bangkok CCTV Traffic Congestion

Final project for **2110403 Data Science and Data Engineering (DSDE), CEDT03**.

We turn one week of Bangkok traffic-camera snapshots into a congestion measure, enrich it with weather, road and district data, and analyse **when** roads get congested and whether rain, day type or road features explain it. Results are shown in a Streamlit dashboard.

## Goals

1. **Data engineering:** build a reproducible pipeline that cleans the CCTV images, counts vehicles with YOLO, joins outside data sources, and loads everything into a DuckDB warehouse.
2. **Data science:** find daily congestion patterns, group cameras by the shape of their day, test the effect of rain and weekday/weekend, and check how much a model can predict.
3. **Visualisation:** give a dashboard to explore congestion by camera, district, hour, date and rain.

## Data sources

| Data | Source | How we got it | Used for |
| --- | --- | --- | --- |
| CCTV snapshots (`cctv_images.zip`, 61,319 images) | Bangkok Metropolitan Administration (BMA) traffic cameras, 100 cameras, 25-31 Aug 2026, about one image every 10 minutes | Provided as a zip file (not stored in this repo, see `.gitignore`) | Vehicle counts and congestion index |
| Camera list (`cctv_info.csv`) | Same camera set: ID, Thai/English location name, latitude, longitude | Provided with the images | Camera dimension, map positions |
| Road features | OpenStreetMap via the [Overpass API](https://overpass-api.de/) | API query around each camera: road type and lanes within 150 m, traffic signals within 100 m, rail stations within 500 m | Explaining differences between cameras |
| Hourly weather | [Open-Meteo Historical Weather API](https://open-meteo.com/) | API, grouped into 55 grid points (about 1.1 km) | Rain vs no-rain analysis |
| Air quality (PM2.5, PM10) | [Open-Meteo Air Quality API](https://open-meteo.com/en/docs/air-quality-api) | API, same grid | Extra feature in the warehouse |
| Bangkok districts (50 districts) | [Bangkok Metropolitan Administration web portal](https://webportal.bangkok.go.th/) | Web scraping (BeautifulSoup), then each camera matched to a district by name or nearest district centre | District filter in the dashboard |
| Thai public holidays | Google Calendar public holiday feed for Thailand (iCal) | Download and parse `.ics` | Holiday flag (no holidays fall inside 25-31 Aug 2026) |

## How the congestion index is built

1. **Clean images** (step 2): drop corrupted, black/blank and frozen (duplicate) frames. 61,319 raw images give **51,131 usable images**.
2. **Count vehicles** (step 4): YOLOv8n (COCO classes bicycle, car, motorcycle, bus, truck; confidence 0.25) on a Colab GPU.
3. **Convert to PCU** (passenger car units): bicycle 0.2, motorcycle 0.33, car 1.0, bus 2.5, truck 2.5.
4. **Scale per camera:** `congestion_index = pcu_total / (camera's 95th percentile PCU) * 100`, clipped to 0-100. Levels: Free Flow < 25, Moderate < 50, Heavy < 75, Severe ≥ 75.

Because each camera is scaled by its own 95th percentile, the index shows **when a camera is busy compared with its own normal**, not which camera carries more traffic.

## Project structure

```text
dsde-2026-securitycam/
├── README.md
├── cctv_info.csv                     camera list (input)
│
├── DE/                               data engineering pipeline
│   ├── config.py                     shared paths
│   ├── run_pipeline.py               runs steps 1-8 in order
│   ├── step1_init_and_osm.py         camera dimension + OSM road features
│   ├── step2_clean_images.py         image quality checks, image manifest
│   ├── step3_fetch_weather.py        weather + air quality (Open-Meteo)
│   ├── step4_yolo_inference.ipynb    YOLOv8n vehicle counting (run on Colab GPU)
│   ├── step5_scrape_bkk_districts.py scrape BMA districts, map cameras to districts
│   ├── step6_fetch_holidays.py       Thai public holidays
│   ├── step7_build_warehouse.py      DuckDB warehouse + data mart
│   ├── step8_dq_checks_and_marts.py  data quality report + aggregated marts
│   ├── update_warehouse_clusters.py  adds DS camera clusters to the warehouse
│   ├── inspect_duplicates.py         saves sample duplicate frames to check by eye
│   ├── logs/                         pipeline log
│   └── data_processed/
│       ├── traffic_warehouse.duckdb  main warehouse (DuckDB 2.0.1)
│       ├── dim_*.parquet             camera, weather, district, holiday tables
│       ├── fact_traffic.parquet      one row per image with vehicle counts
│       ├── mart_*.parquet            camera-hour and district-hour aggregates
│       ├── dq_report.md / .json      data quality report
│       └── dup_samples/              example duplicate-frame pairs
│
└── DS/                               data science + dashboard
    ├── ds_analysis.ipynb             full analysis
    ├── app.py                        Streamlit dashboard
    ├── insights.md                   findings and caveats
    ├── data/                         6 CSV files exported for the dashboard
    └── figures/                      6 PNG charts
```

### Warehouse tables

| Table / view | Contents |
| --- | --- |
| `fact_traffic` | One row per usable image: camera, timestamp, vehicle counts by type, PCU, congestion index and level |
| `dim_camera` | Camera name, location, OSM road features |
| `dim_weather` | Hourly weather and air quality per grid point |
| `dim_district`, `dim_camera_district` | 50 Bangkok districts and the camera-to-district mapping |
| `dim_holiday` | Thai public holidays |
| `images_manifest` | Every raw image with its quality flags |
| `vw_traffic_enriched` | Fact joined with camera and weather (used by the DS notebook) |

## How to run

### Install

```bash
pip install "duckdb==2.0.1" pandas numpy pyarrow requests beautifulsoup4 pillow \
            matplotlib scipy scikit-learn shap xgboost plotly streamlit
```

DuckDB must be 2.x, because `traffic_warehouse.duckdb` was created with DuckDB 2.0.1.

### 1. Data engineering pipeline (optional, outputs are already in the repo)

Put `cctv_images.zip` in the project root or in `DE/`, then:

```bash
cd DE
python run_pipeline.py --list     # show the steps
python run_pipeline.py            # run all steps, skip those already done
```

Step 4 runs on Google Colab (`step4_yolo_inference.ipynb`). Download its output `fact_traffic.parquet` into `DE/data_processed/` before step 7. After the DS notebook has produced `DS/data/camera_clusters.csv`, run `python update_warehouse_clusters.py` to add the clusters to the warehouse.

### 2. Data science notebook

Open `DS/ds_analysis.ipynb` and run all cells. It reads the warehouse and writes the charts to `DS/figures/` and the CSV files to `DS/data/`.

### 3. Dashboard

```bash
cd DS
streamlit run app.py
```

## Key findings

Full table and caveats: [DS/insights.md](DS/insights.md).

- Congestion rises from about 30 at 06:00 to about 47 by 11:00, then stays flat until 17:00.
- Cameras fall into three daily patterns: morning peak (26), midday peak (42) and late-afternoon rise (32). Road features do not explain which pattern a camera follows.
- Weekdays are busier than weekends in the early morning and afternoon.
- Rain had no measurable effect when comparing the same camera at the same hour.
- A model with time, weather and road features explains only about 14% of the variation on unseen cameras.

## Limitations

- One week of data (25-31 Aug 2026), with only 2 weekend days.
- Daytime only (06:00-17:59) for conclusions, because detection quality drops after dark.
- YOLOv8n undercounts small objects such as motorcycles.
- Weather comes from a shared grid, not from each camera.
