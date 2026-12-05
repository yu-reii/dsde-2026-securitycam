import time

import numpy as np
import pandas as pd
import requests

from config import CAMERA_PATH, MANIFEST_PATH, WEATHER_PATH

WEATHER_URL = "https://archive-api.open-meteo.com/v1/archive"
AQ_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
MAX_FAILED_GRID_RATIO = 0.20  # abort if more than 20% of grid points have no weather

# 1. โหลดข้อมูลกล้องและช่วงวันที่จาก manifest
print("[1/3] Loading camera coordinates and date range...")
df_cam = pd.read_parquet(CAMERA_PATH)
df_img = pd.read_parquet(MANIFEST_PATH, columns=["timestamp"])

start_date = df_img["timestamp"].min().strftime("%Y-%m-%d")
end_date = df_img["timestamp"].max().strftime("%Y-%m-%d")
print(f"Target date range: {start_date} to {end_date}")

# จัดกลุ่มพิกัดเป็น Grid (ทศนิยม 2 ตำแหน่ง ~1.1 กม.) เพื่อลดจำนวนการยิง API ซ้ำซ้อน
df_cam["lat_grid"] = df_cam["latitude"].round(2)
df_cam["lon_grid"] = df_cam["longitude"].round(2)
unique_grids = df_cam[["lat_grid", "lon_grid"]].drop_duplicates().reset_index(drop=True)
print(f"Grouped {len(df_cam)} cameras into {len(unique_grids)} spatial grid points.")


def fetch_hourly(url, params, retries=3):
    """Return the 'hourly' dict, or {} after all retries failed (caller tracks failures)."""
    for attempt in range(retries):
        try:
            r = requests.get(url, params=params, timeout=30)
            r.raise_for_status()
            return r.json().get("hourly", {})
        except Exception as e:
            print(f"    attempt {attempt + 1}/{retries} failed: {e}")
            time.sleep(2 * (attempt + 1))
    return {}


# 2. ดึงข้อมูลสภาพอากาศและฝุ่น
print("\n[2/3] Fetching hourly weather and air quality data...")
weather_records = []
failed_weather, failed_aq = [], []

for idx, row in unique_grids.iterrows():
    lat, lon = row["lat_grid"], row["lon_grid"]

    w_data = fetch_hourly(WEATHER_URL, {
        "latitude": lat, "longitude": lon,
        "start_date": start_date, "end_date": end_date,
        "hourly": "temperature_2m,relative_humidity_2m,precipitation,rain,weather_code,cloud_cover,wind_speed_10m",
        "timezone": "Asia/Bangkok",
    })
    aq_data = fetch_hourly(AQ_URL, {
        "latitude": lat, "longitude": lon,
        "start_date": start_date, "end_date": end_date,
        "hourly": "pm2_5,pm10",
        "timezone": "Asia/Bangkok",
    })

    if "time" not in w_data:
        failed_weather.append((lat, lon))
        print(f"  WARNING: no weather for grid ({lat}, {lon})")
    else:
        df_w = pd.DataFrame({
            "lat_grid": lat,
            "lon_grid": lon,
            "hour_timestamp": pd.to_datetime(w_data["time"]),
            "temperature_c": w_data.get("temperature_2m"),
            "humidity_pct": w_data.get("relative_humidity_2m"),
            "precipitation_mm": w_data.get("precipitation"),
            "rain_mm": w_data.get("rain"),
            "weather_code": w_data.get("weather_code"),
            "cloud_cover_pct": w_data.get("cloud_cover"),
            "wind_speed_kmh": w_data.get("wind_speed_10m"),
        })
        if "time" in aq_data:
            df_aq = pd.DataFrame({
                "hour_timestamp": pd.to_datetime(aq_data["time"]),
                "pm2_5": aq_data.get("pm2_5"),
                "pm10": aq_data.get("pm10"),
            })
            df_w = df_w.merge(df_aq, on="hour_timestamp", how="left")
        else:
            failed_aq.append((lat, lon))
            df_w["pm2_5"] = np.nan
            df_w["pm10"] = np.nan
        weather_records.append(df_w)

    if (idx + 1) % 5 == 0 or (idx + 1) == len(unique_grids):
        print(f"  Fetched {idx + 1}/{len(unique_grids)} grid points...")
    time.sleep(0.3)

n_grids = len(unique_grids)
print(f"\nWeather failures: {len(failed_weather)}/{n_grids} grids | Air-quality failures: {len(failed_aq)}/{n_grids} grids")
if not weather_records or len(failed_weather) / n_grids > MAX_FAILED_GRID_RATIO:
    raise RuntimeError(
        f"Too many weather fetch failures ({len(failed_weather)}/{n_grids}). "
        "Check your network / Open-Meteo availability and re-run."
    )

# 3. เชื่อมข้อมูลสภาพอากาศกลับเข้ากับ camera_id
print("\n[3/3] Mapping weather features to cameras and categorizing rain intensity...")
df_grid_weather = pd.concat(weather_records, ignore_index=True)

dim_weather = df_cam[["camera_id", "lat_grid", "lon_grid"]].merge(
    df_grid_weather, on=["lat_grid", "lon_grid"], how="left"
).drop(columns=["lat_grid", "lon_grid"])


# แบ่งระดับความรุนแรงของฝน (มม./ชม.) ตามเกณฑ์กรมอุตุนิยมวิทยา
# FIX: missing data is now "unknown" instead of being silently labelled "no_rain"
def classify_rain(mm):
    if pd.isna(mm):
        return "unknown"
    if mm == 0:
        return "no_rain"
    if mm < 2.5:
        return "light_rain"
    if mm < 10.0:
        return "moderate_rain"
    return "heavy_rain"


dim_weather["rain_category"] = dim_weather["rain_mm"].apply(classify_rain)
dim_weather["is_raining"] = (
    (dim_weather["rain_mm"] > 0).astype("boolean").mask(dim_weather["rain_mm"].isna())
)
dim_weather["weather_available"] = dim_weather["rain_mm"].notna()

dim_weather.to_parquet(WEATHER_PATH, index=False)

print(f"\nCompleted. Saved weather dimension to: {WEATHER_PATH}")
print(f"Total rows: {len(dim_weather):,}")
print("\nRain category distribution (camera-hours):")
print(dim_weather["rain_category"].value_counts())
print("\nSample rows:")
print(dim_weather[["camera_id", "hour_timestamp", "temperature_c", "rain_mm", "rain_category", "pm2_5"]].head())
