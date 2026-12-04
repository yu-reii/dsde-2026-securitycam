from concurrent.futures import ThreadPoolExecutor
import io
import os
from pathlib import Path
import re
import zipfile
import numpy as np
import pandas as pd
from PIL import Image

DE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = DE_DIR.parent

# ค้นหาไฟล์ cctv_images.zip ทั้งในโฟลเดอร์ DE และโฟลเดอร์หลักของโปรเจกต์
ZIP_PATH = (
    DE_DIR / "cctv_images.zip"
    if (DE_DIR / "cctv_images.zip").exists()
    else PROJECT_ROOT / "cctv_images.zip"
)
OUTPUT_DIR = DE_DIR / "data_processed"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# รูปแบบชื่อไฟล์ เช่น cctv_images/1028/1028_แยกสะพานแดง_แยกสะพานแดง_20260825_061012.jpg
FILENAME_PATTERN = re.compile(
    r"(\d+)_.*_(\d{8})_(\d{6})\.(jpg|jpeg|png)$", re.IGNORECASE
)


def compute_ahash(img_gray, hash_size=8):
  resized = img_gray.resize((hash_size, hash_size), Image.Resampling.LANCZOS)
  pixels = np.asarray(resized, dtype=np.float32)
  avg = pixels.mean()
  diff = pixels > avg
  return "".join(["1" if b else "0" for b in diff.flatten()])


def process_single_entry(file_info):
  zip_member_path, file_size = file_info
  filename = os.path.basename(zip_member_path)

  # ดึง camera_id และ timestamp จากชื่อไฟล์
  match = FILENAME_PATTERN.search(filename)
  if match:
    camera_id = int(match.group(1))
    dt_str = f"{match.group(2)}_{match.group(3)}"
    timestamp = pd.to_datetime(dt_str, format="%Y%m%d_%H%M%S", errors="coerce")
  else:
    parts = zip_member_path.split("/")
    camera_id = (
        int(parts[-2]) if len(parts) >= 2 and parts[-2].isdigit() else -1
    )
    timestamp = pd.NaT

  return {
      "zip_path": zip_member_path,
      "filename": filename,
      "camera_id": camera_id,
      "timestamp": timestamp,
      "file_size": file_size,
  }


print(f"[1/3] Reading file list and parsing timestamps from: {ZIP_PATH}")
with zipfile.ZipFile(ZIP_PATH, "r") as z:
  entries = [
      (info.filename, info.file_size)
      for info in z.infolist()
      if not info.is_dir()
      and info.filename.lower().endswith((".jpg", ".jpeg", ".png"))
  ]

records = [process_single_entry(e) for e in entries]
df = pd.DataFrame(records)
print(f"Total image files indexed: {len(df):,}")
print(f"Missing timestamps from filename: {df['timestamp'].isna().sum():,}")

# ตรวจสอบคุณภาพรูปภาพ (ความสว่าง, รูปเสีย, ภาพซ้ำ) แบบขนาน
print("\n[2/3] Checking image brightness, corruption, and hashes...")


def inspect_image_batch(zip_paths):
  results = []
  with zipfile.ZipFile(ZIP_PATH, "r") as z:
    for p in zip_paths:
      try:
        raw_bytes = z.read(p)
        with Image.open(io.BytesIO(raw_bytes)) as img:
          width, height = img.size
          gray = img.convert("L")
          arr = np.asarray(gray, dtype=np.float32)
          mean_b = float(arr.mean())
          std_b = float(arr.std())
          ahash = compute_ahash(gray)
          results.append((p, width, height, mean_b, std_b, ahash, False))
      except Exception:
        results.append((p, 0, 0, 0.0, 0.0, None, True))
  return results


num_workers = min(8, os.cpu_count() or 4)
chunks = np.array_split(df["zip_path"].values, num_workers * 4)
chunks = [c.tolist() for c in chunks if len(c) > 0]

img_stats = []
with ThreadPoolExecutor(max_workers=num_workers) as executor:
  for idx, batch_res in enumerate(executor.map(inspect_image_batch, chunks)):
    img_stats.extend(batch_res)
    if (idx + 1) % 8 == 0 or (idx + 1) == len(chunks):
      print(f"  Processed {len(img_stats):,}/{len(df):,} images...")

df_stats = pd.DataFrame(
    img_stats,
    columns=[
        "zip_path",
        "width",
        "height",
        "mean_brightness",
        "std_brightness",
        "ahash",
        "is_corrupted",
    ],
)
df = df.merge(df_stats, on="zip_path", how="left")

# เรียงตามกล้องและเวลา เพื่อหาภาพซ้ำ (กล้องค้าง)
print("\n[3/3] Detecting frozen cameras (duplicates) and flagging valid images...")
df = df.sort_values(["camera_id", "timestamp", "filename"]).reset_index(
    drop=True
)


def hamming_distance(h1, h2):
  if not isinstance(h1, str) or not isinstance(h2, str) or len(h1) != len(h2):
    return 999
  return sum(c1 != c2 for c1, c2 in zip(h1, h2))


prev_cam = df["camera_id"].shift(1)
prev_hash = df["ahash"].shift(1)

hamming_dists = [
    hamming_distance(h1, h2) if c1 == c2 else 999
    for c1, c2, h1, h2 in zip(df["camera_id"], prev_cam, df["ahash"], prev_hash)
]
df["hash_diff_prev"] = hamming_dists
df["is_duplicate"] = df["hash_diff_prev"] <= 2

# ระบุรูปเสีย (ไฟล์พัง, จอดำสนิท, หรือภาพสีเดียว/กล้องหลุด)
df["is_black_or_blank"] = (df["mean_brightness"] < 10.0) | (
    df["std_brightness"] < 5.0
)
df["is_valid"] = (
    (~df["is_corrupted"])
    & (~df["is_black_or_blank"])
    & (~df["is_duplicate"])
    & (df["timestamp"].notna())
)

# สร้างคอลัมน์เวลาสำหรับ Join กับ Weather API และวิเคราะห์รายชั่วโมง
df["hour_timestamp"] = df["timestamp"].dt.floor("h")
df["hour"] = df["timestamp"].dt.hour
df["is_night"] = (df["hour"] >= 18) | (df["hour"] < 6)

output_path = OUTPUT_DIR / "images_manifest.parquet"
df.to_parquet(output_path, index=False)

print(f"\nCompleted. Saved manifest to: {output_path}")
print(f"Total images       : {len(df):,}")
print(f"Valid images       : {df['is_valid'].sum():,}")
print(f"Corrupted images   : {df['is_corrupted'].sum():,}")
print(f"Black/Blank images : {df['is_black_or_blank'].sum():,}")
print(f"Duplicate images   : {df['is_duplicate'].sum():,}")
print(f"Date range         : {df['timestamp'].min()} to {df['timestamp'].max()}")