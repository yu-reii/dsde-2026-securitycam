import pandas as pd
m = pd.read_parquet("data_processed/images_manifest.parquet").sort_values(["camera_id","timestamp"])
m["same_size_prev"] = m.groupby("camera_id")["file_size"].diff() == 0
d = m[m.is_duplicate]
print("share of 'duplicates' with identical file size:", round(d.same_size_prev.mean(), 3))
print(d.hash_diff_prev.value_counts().sort_index())
c = m[m.camera_id == 1076]
print(c.groupby(c.timestamp.dt.date).is_duplicate.mean())