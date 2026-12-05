"""Step 2: index the CCTV zip, check image quality and flag frozen / black / corrupted frames.

FIX vs previous version: duplicate detection used an 8x8 average hash (Hamming <= 2), which is so coarse
that two different frames from a static camera often look "identical". Frames are now compared on a
64x64 grayscale thumbnail (top/bottom bands cropped out to ignore the burned-in clock/camera name) and a
frame is a duplicate only if (almost) no pixel changed versus the previous frame of the same camera.
The raw metrics (pixel_diff_mean / pixel_diff_frac) are stored so the threshold can be re-tuned
from the manifest without re-reading the images.
"""
import io
import os
import re
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
from PIL import Image

from config import MANIFEST_PATH, ZIP_PATH

THUMB = (64, 64)
CROP_TOP, CROP_BOTTOM = 0.12, 0.88   # ignore burned-in timestamp / camera-name bands
PIXEL_CHANGE_LEVEL = 12              # gray-level change (0-255) that counts as a changed pixel
DUP_FRAC_THRESHOLD = 0.0005          # < 0.05% pixels changed (i.e. none) -> duplicate frame
CHUNK = 4000

FILENAME_PATTERN = re.compile(r"(\d+)_.*_(\d{8})_(\d{6})\.(jpg|jpeg|png)$", re.IGNORECASE)


def compute_ahash(img_gray, hash_size=8):
    resized = img_gray.resize((hash_size, hash_size), Image.Resampling.LANCZOS)
    pixels = np.asarray(resized, dtype=np.float32)
    return "".join("1" if b else "0" for b in (pixels > pixels.mean()).flatten())


def process_single_entry(file_info):
    zip_member_path, file_size = file_info
    filename = os.path.basename(zip_member_path)
    match = FILENAME_PATTERN.search(filename)
    if match:
        camera_id = int(match.group(1))
        timestamp = pd.to_datetime(f"{match.group(2)}_{match.group(3)}", format="%Y%m%d_%H%M%S", errors="coerce")
    else:
        parts = zip_member_path.split("/")
        camera_id = int(parts[-2]) if len(parts) >= 2 and parts[-2].isdigit() else -1
        timestamp = pd.NaT
    return {"zip_path": zip_member_path, "filename": filename, "camera_id": camera_id,
            "timestamp": timestamp, "file_size": file_size}


def inspect_image_batch(zip_paths):
    results = []
    with zipfile.ZipFile(ZIP_PATH, "r") as z:
        for p in zip_paths:
            try:
                with Image.open(io.BytesIO(z.read(p))) as img:
                    width, height = img.size
                    gray = img.convert("L")
                    arr = np.asarray(gray, dtype=np.float32)
                    body = gray.crop((0, int(CROP_TOP * height), width, int(CROP_BOTTOM * height)))
                    thumb = np.asarray(body.resize(THUMB, Image.Resampling.BILINEAR), dtype=np.uint8).tobytes()
                    results.append((p, width, height, float(arr.mean()), float(arr.std()),
                                    compute_ahash(gray), False, thumb))
            except Exception:
                results.append((p, 0, 0, 0.0, 0.0, None, True, None))
    return results


def hamming_distance(h1, h2):
    if not isinstance(h1, str) or not isinstance(h2, str) or len(h1) != len(h2):
        return 999
    return sum(c1 != c2 for c1, c2 in zip(h1, h2))


def main():
    print(f"[1/3] Reading file list and parsing timestamps from: {ZIP_PATH}")
    with zipfile.ZipFile(ZIP_PATH, "r") as z:
        entries = [(i.filename, i.file_size) for i in z.infolist()
                   if not i.is_dir() and i.filename.lower().endswith((".jpg", ".jpeg", ".png"))]
    df = pd.DataFrame([process_single_entry(e) for e in entries])
    print(f"Total image files indexed: {len(df):,}")
    print(f"Missing timestamps from filename: {df['timestamp'].isna().sum():,}")

    print("\n[2/3] Checking image brightness, corruption and building thumbnails...")
    num_workers = min(8, os.cpu_count() or 4)
    chunks = [c.tolist() for c in np.array_split(df["zip_path"].values, num_workers * 4) if len(c) > 0]
    img_stats, thumbs = [], {}
    with ThreadPoolExecutor(max_workers=num_workers) as ex:
        for idx, batch in enumerate(ex.map(inspect_image_batch, chunks)):
            for (p, w, h, mb, sb, ah, bad, th) in batch:
                img_stats.append((p, w, h, mb, sb, ah, bad))
                if th is not None:
                    thumbs[p] = th
            if (idx + 1) % 8 == 0 or (idx + 1) == len(chunks):
                print(f"  Processed {len(img_stats):,}/{len(df):,} images...")

    df_stats = pd.DataFrame(img_stats, columns=["zip_path", "width", "height", "mean_brightness",
                                                "std_brightness", "ahash", "is_corrupted"])
    df = df.merge(df_stats, on="zip_path", how="left")

    print("\n[3/3] Detecting frozen cameras (duplicates) and flagging valid images...")
    df = df.sort_values(["camera_id", "timestamp", "filename"]).reset_index(drop=True)
    n = len(df)

    # pixel-level comparison with the previous frame of the same camera
    A = np.zeros((n, THUMB[0] * THUMB[1]), dtype=np.uint8)
    for i, p in enumerate(df["zip_path"]):
        b = thumbs.get(p)
        if b is not None:
            A[i] = np.frombuffer(b, dtype=np.uint8)
    del thumbs

    cam = df["camera_id"].to_numpy()
    corr = df["is_corrupted"].to_numpy(dtype=bool)
    mean_d = np.full(n, np.nan)
    frac_d = np.full(n, np.nan)
    for s in range(1, n, CHUNK):
        e = min(s + CHUNK, n)
        d = np.abs(A[s:e].astype(np.int16) - A[s - 1:e - 1].astype(np.int16))
        mean_d[s:e] = d.mean(axis=1)
        frac_d[s:e] = (d > PIXEL_CHANGE_LEVEL).mean(axis=1)
    same = np.zeros(n, dtype=bool)
    same[1:] = (cam[1:] == cam[:-1]) & ~corr[1:] & ~corr[:-1]
    mean_d[~same] = np.nan
    frac_d[~same] = np.nan
    df["pixel_diff_mean"] = mean_d
    df["pixel_diff_frac"] = frac_d

    # kept for reference only (no longer used for the decision)
    prev_cam, prev_hash = df["camera_id"].shift(1), df["ahash"].shift(1)
    df["hash_diff_prev"] = [hamming_distance(h1, h2) if c1 == c2 else 999
                            for c1, c2, h1, h2 in zip(df["camera_id"], prev_cam, df["ahash"], prev_hash)]

    df["is_duplicate"] = pd.Series(same & (frac_d < DUP_FRAC_THRESHOLD), index=df.index)
    df["is_black_or_blank"] = (df["mean_brightness"] < 10.0) | (df["std_brightness"] < 5.0)
    df["is_valid"] = ((~df["is_corrupted"]) & (~df["is_black_or_blank"])
                      & (~df["is_duplicate"]) & (df["timestamp"].notna()))

    df["hour_timestamp"] = df["timestamp"].dt.floor("h")
    df["hour"] = df["timestamp"].dt.hour
    df["is_night"] = (df["hour"] >= 18) | (df["hour"] < 6)

    df.to_parquet(MANIFEST_PATH, index=False)

    print(f"\nCompleted. Saved manifest to: {MANIFEST_PATH}")
    print(f"Total images       : {len(df):,}")
    print(f"Valid images       : {df['is_valid'].sum():,}")
    print(f"Corrupted images   : {df['is_corrupted'].sum():,}")
    print(f"Black/Blank images : {df['is_black_or_blank'].sum():,}")
    print(f"Duplicate images   : {df['is_duplicate'].sum():,}  (threshold pixel_diff_frac < {DUP_FRAC_THRESHOLD})")
    print(f"Date range         : {df['timestamp'].min()} to {df['timestamp'].max()}")
    print("\nHow many frames would be flagged at other thresholds (pixel_diff_frac < t):")
    for t in (0.0005, 0.001, 0.002, 0.005, 0.01, 0.02):
        print(f"  t={t:<7} -> {int(np.nansum(frac_d < t)):,}")


if __name__ == "__main__":
    main()
