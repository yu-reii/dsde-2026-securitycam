import os
import requests
import pandas as pd
import numpy as np

from config import CCTV_INFO_CSV as CSV_PATH, CAMERA_PATH as OUTPUT_PATH

df = pd.read_csv(CSV_PATH)
noise_patterns = [r"^connect BMAcctv$", r"^17/5000\s*"]
for col in ["location_en", "location_detail_en"]:
    df[col] = df[col].replace(noise_patterns, "", regex=True).str.strip()
    df[col] = df[col].replace("", np.nan)

df["display_name_en"] = df["location_en"].fillna(df["location"])
df["is_intersection_name"] = df["location"].str.contains("แยก", na=False)
df["is_footbridge_name"] = df["location"].str.contains("สะพานลอย", na=False)

min_lat, max_lat = df["latitude"].min() - 0.01, df["latitude"].max() + 0.01
min_lon, max_lon = df["longitude"].min() - 0.01, df["longitude"].max() + 0.01

OVERPASS_URLS = [
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
]

query = f"""
[out:json][timeout:60];
(
  way({min_lat},{min_lon},{max_lat},{max_lon})["highway"~"^(motorway|trunk|primary|secondary|tertiary|residential)$"];
  node({min_lat},{min_lon},{max_lat},{max_lon})["highway"="traffic_signals"];
  node({min_lat},{min_lon},{max_lat},{max_lon})["railway"="station"];
);
out center tags;
"""

elements = []
for url in OVERPASS_URLS:
    try:
        print(f"Querying OSM from {url} ...")
        resp = requests.post(url, data={"data": query}, timeout=60)
        resp.raise_for_status()
        elements = resp.json().get("elements", [])
        print(f"Downloaded {len(elements):,} OSM elements.")
        break
    except Exception as e:
        print(f"Failed ({e}), trying next mirror...")

# FIX: fail loudly instead of silently writing an all-null road_type/lanes table
if not elements:
    raise RuntimeError("All Overpass mirrors failed - no OSM data downloaded. Re-run later.")

ways, signals, stations = [], [], []
for el in elements:
    tags = el.get("tags", {})
    if el["type"] == "way" and "center" in el:
        lanes_val = np.nan
        if "lanes" in tags:
            try:
                lanes_val = int(str(tags["lanes"]).split(";")[0])
            except ValueError:
                pass
        ways.append({
            "lat": el["center"]["lat"],
            "lon": el["center"]["lon"],
            "highway": tags.get("highway"),
            "lanes": lanes_val,
        })
    elif el["type"] == "node":
        if tags.get("highway") == "traffic_signals":
            signals.append((el["lat"], el["lon"]))
        elif tags.get("railway") == "station":
            stations.append((el["lat"], el["lon"]))

ways_df = pd.DataFrame(ways)
signals_arr = np.array(signals) if signals else np.empty((0, 2))
stations_arr = np.array(stations) if stations else np.empty((0, 2))

def haversine_m(lat1, lon1, lat2_arr, lon2_arr):
    r = 6371000.0
    phi1, phi2 = np.radians(lat1), np.radians(lat2_arr)
    dphi = np.radians(lat2_arr - lat1)
    dlambda = np.radians(lon2_arr - lon1)
    a = np.sin(dphi / 2.0) ** 2 + np.cos(phi1) * np.cos(phi2) * np.sin(dlambda / 2.0) ** 2
    return 2 * r * np.arctan2(np.sqrt(a), np.sqrt(1 - a))

priority = ["motorway", "trunk", "primary", "secondary", "tertiary", "residential"]
osm_records = []
for _, row in df.iterrows():
    lat, lon = row["latitude"], row["longitude"]
    main_road = None
    max_lanes = np.nan
    if not ways_df.empty:
        dists = haversine_m(lat, lon, ways_df["lat"].values, ways_df["lon"].values)
        near_ways = ways_df[dists <= 150]
        if not near_ways.empty:
            found_roads = set(near_ways["highway"].dropna())
            main_road = next((r for r in priority if r in found_roads), None)
            if near_ways["lanes"].notna().any():
                max_lanes = float(near_ways["lanes"].max())

    sig_count = int((haversine_m(lat, lon, signals_arr[:, 0], signals_arr[:, 1]) <= 100).sum()) if len(signals_arr) > 0 else 0
    sta_count = int((haversine_m(lat, lon, stations_arr[:, 0], stations_arr[:, 1]) <= 500).sum()) if len(stations_arr) > 0 else 0

    osm_records.append({
        "camera_id": row["camera_id"],
        "road_type": main_road,
        "lanes": max_lanes,
        "traffic_signals_100m": sig_count,
        "transit_stations_500m": sta_count,
    })

dim_camera = df.merge(pd.DataFrame(osm_records), on="camera_id", how="left")
dim_camera.to_parquet(OUTPUT_PATH, index=False)
print("\nPreview:")
print(dim_camera[["camera_id", "location", "road_type", "lanes", "traffic_signals_100m", "transit_stations_500m"]].head(10))