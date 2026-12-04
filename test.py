import pandas as pd

df = pd.read_parquet("DE/data_processed/dim_camera.parquet")
print("คอลัมน์ทั้งหมด:", df.columns.tolist())
print(df.head(3))