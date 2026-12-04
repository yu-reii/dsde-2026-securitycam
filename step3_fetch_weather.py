import os
import time
import requests
import pandas as pd
import numpy as np

CAMERA_PATH = os.path.join("data_processed", "dim_camera.parquet")
MANIFEST_PATH = os.path.join("data_processed", "images_manifest.parquet")
OUTPUT_PATH = os.path.join("data_processed", "dim_weather.parquet")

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
print(f"Grouped 100 cameras into {len(unique_grids)} spatial grid points.")

# 2. ดึงข้อมูลสภาพอากาศ (ฝน, อุณหภูมิ, ความชื้น, เมฆ, รหัสสภาพอากาศ) จาก Open-Meteo Archive API
print("\n[2/3] Fetching hourly weather and air quality data...")
WEATHER_URL = "https://archive-api.open-meteo.com/v1/archive"
AQ_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"

weather_records = []

for idx, row in unique_grids.iterrows():
    lat = row["lat_grid"]
    lon = row["lon_grid"]

    # ดึงข้อมูลสภาพอากาศรายชั่วโมง
    w_params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start_date,
        "end_date": end_date,
        "hourly": "temperature_2m,relative_humidity_2m,precipitation,rain,weather_code,cloud_cover,wind_speed_10m",
        "timezone": "Asia/Bangkok",
    }

    w_data = {}
    for attempt in range(3):
        try:
            r = requests.get(WEATHER_URL, params=w_params, timeout=30)
            r.raise_for_status()
            w_data = r.json().get("hourly", {})
            break
        except Exception:
            time.sleep(2)

    # ดึงข้อมูลฝุ่น PM2.5 และ PM10 รายชั่วโมง
    aq_params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start_date,
        "end_date": end_date,
        "hourly": "pm2_5,pm10",
        "timezone": "Asia/Bangkok",
    }

    aq_data = {}
    for attempt in range(3):
        try:
            r_aq = requests.get(AQ_URL, params=aq_params, timeout=30)
            r_aq.raise_for_status()
            aq_data = r_aq.json().get("hourly", {})
            break
        except Exception:
            time.sleep(2)

    if "time" in w_data:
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
            df_w["pm2_5"] = np.nan
            df_w["pm10"] = np.nan

        weather_records.append(df_w)

    if (idx + 1) % 5 == 0 or (idx + 1) == len(unique_grids):
        print(f"  Fetched {idx + 1}/{len(unique_grids)} grid points...")
    time.sleep(0.3)

# 3. เชื่อมข้อมูลสภาพอากาศกลับเข้ากับ camera_id ทั้ง 100 กล้อง และจัดกลุ่มระดับฝน
print("\n[3/3] Mapping weather features to cameras and categorizing rain intensity...")
df_grid_weather = pd.concat(weather_records, ignore_index=True)

dim_weather = df_cam[["camera_id", "lat_grid", "lon_grid"]].merge(
    df_grid_weather, on=["lat_grid", "lon_grid"], how="left"
).drop(columns=["lat_grid", "lon_grid"])

# แบ่งระดับความรุนแรงของฝน (มม./ชม.) ตามเกณฑ์กรมอุตุนิยมวิทยา
def classify_rain(mm):
    if pd.isna(mm) or mm == 0:
        return "no_rain"
    elif mm < 2.5:
        return "light_rain"
    elif mm < 10.0:
        return "moderate_rain"
    else:
        return "heavy_rain"

dim_weather["rain_category"] = dim_weather["rain_mm"].apply(classify_rain)
dim_weather["is_raining"] = dim_weather["rain_mm"] > 0

dim_weather.to_parquet(OUTPUT_PATH, index=False)

print(f"\nCompleted. Saved weather dimension to: {OUTPUT_PATH}")
print(f"Total rows: {len(dim_weather):,}")
print("\nRain category distribution (camera-hours):")
print(dim_weather["rain_category"].value_counts())
print("\nSample rows:")
print(dim_weather[["camera_id", "hour_timestamp", "temperature_c", "rain_mm", "rain_category", "pm2_5"]].head())