# Data Science Insights: Bangkok CCTV Congestion

## Overview

| Item                 | Details                                                                                                                                      |
| -------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| **Data**             | 51,131 cleaned CCTV images from 100 cameras, 25-31 Aug 2026, with hourly weather (Open-Meteo) and road features (OSM)                        |
| **Analysis window**  | Daytime only (06:00-17:59). After dark, YOLO confidence falls from 0.43 to 0.27, so evening hours are not used for conclusions                |
| **Congestion index** | Scaled per camera (each camera has its own fixed divisor), so it shows _when_ a camera is busy, not which camera has more traffic             |

## Insights

### Daily patterns

| #   | Insight                                                                                                                    | Strength                                                                  |
| --- | -------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------- |
| 1   | Congestion rises from about 30 at 06:00 to about 47 by 11:00, then stays flat (46-48) until 17:00.                         | Strong (51k images)                                                       |
| 2   | Cameras fall into three daily patterns: **morning peak** (26 cameras), **midday peak** (42), **late-afternoon rise** (32). | Moderate: groups overlap (silhouette about 0.18), so these are tendencies |
| 3   | Which pattern a camera follows is not explained by road type, lanes, traffic signals, transit stations nearby, or location. | Strong as a negative finding                                              |
| 4   | Weekdays are busier than weekends in the early morning (06:00-10:00) and afternoon (15:00-17:00), and similar around noon. | Moderate: only 2 weekend days                                             |

### Rain

| #   | Insight                                                                                                                                              | Strength                                              |
| --- | ---------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------- |
| 5   | Rain showed no measurable effect on congestion when comparing the same camera at the same hour (mean change +0.13 points, Wilcoxon p = 0.67).        | Strong for this week: mostly light rain, daytime only |
| 6   | The raw rain gap (45.0 rainy vs 42.3 dry) came from timing, because rain was more common in the afternoon and on certain days, not from rain itself. | Strong                                                |

### Prediction model

| #   | Insight                                                                                                                                                                                                                             | Strength                       |
| --- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------ |
| 7   | A model with hour, weekday/weekend, weather, and road features explains only about 14% of the variation on unseen cameras (R² = 0.142, MAE = 0.439). Weekday/weekend and hour matter most; weather and road features matter little. | Moderate: low predictive power |

## Caveats

**Time period**

- **One week only** (25-31 Aug 2026), so findings describe this period, not Bangkok in general.
- **Weekend = 2 days** (29-30 Aug), and 29 Aug was about 99% rainy, so weekend and weather effects are mixed together.
- **Late-afternoon cluster:** its peak is cut off at 17:00 where the daytime window ends.

**Data quality**

- **Data gap:** 27 Aug 06:00-07:59 has only 2 images per hour (normally about 450), so those hours give an index of 0. The dashboard hides them; they have little effect on the hourly averages.
- **Weather is from a shared grid** (55 points for 100 cameras), not measured at each camera. Heavy rain has only 10 rows, so it was excluded.
- **Object counts are conservative:** YOLOv8n undercounts small objects (motorcycles average 0.2 per image), and confidence is lowest at 06:00 and after dark.

**Interpretation**

- **SHAP shows what the model used, not causes.** Hour, weather, and date overlap within one week.

## Files

```text
DS/
├── ds_analysis.ipynb   full analysis
├── app.py              Streamlit dashboard
├── insights.md         this file
├── data/               6 CSV files for the dashboard
└── figures/            6 PNG charts
```

**Code**

| File                | Purpose                          |
| ------------------- | -------------------------------- |
| `ds_analysis.ipynb` | Full analysis                    |
| `app.py`            | Streamlit dashboard              |

**Data: `data/` (exported by Section 9 of the notebook, used by `app.py`)**

| File                         | Contents                                                       |
| ---------------------------- | -------------------------------------------------------------- |
| `camera_clusters.csv`        | One row per camera: location, road features, cluster and name (also read by `DE/update_warehouse_clusters.py`) |
| `hourly_weekday_weekend.csv` | Average index by weekday/weekend and hour                      |
| `camera_hourly.csv`          | Average index by camera and hour                               |
| `date_hourly.csv`            | Average index by date and hour                                 |
| `camera_district.csv`        | Camera names (EN/TH) and district                              |
| `date_rain.csv`              | Rain share and image count by date and hour                    |

**Charts: `figures/`**

| File                  | Shows                                  | Insight |
| --------------------- | -------------------------------------- | ------- |
| `hourly_pattern.png`  | Average congestion by hour             | 1       |
| `clusters_k3.png`     | Daily shape of the three clusters      | 2       |
| `cluster_map.png`     | Cameras on the map, coloured by cluster | 2, 3    |
| `weekday_weekend.png` | Weekday vs weekend by hour             | 4       |
| `rain_vs_dry.png`     | Raw rain gap vs same-camera change     | 5, 6    |
| `shap_summary.png`    | Feature importance of the model        | 7       |

## How to run

```bash
pip install "duckdb==2.0.1" pandas numpy matplotlib scipy scikit-learn shap xgboost plotly streamlit

# 1. Run ds_analysis.ipynb (Run All) to refresh the charts and CSV files
# 2. Start the dashboard
cd DS && streamlit run app.py
```

DuckDB must be 2.x, because `traffic_warehouse.duckdb` was created with DuckDB 2.0.1.
