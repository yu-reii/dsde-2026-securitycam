from pathlib import Path
import duckdb

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# ระบุตำแหน่งไฟล์ฐานข้อมูลตัวจริงในโฟลเดอร์ DE/data_processed
db_path = PROJECT_ROOT / "DE" / "data_processed" / "traffic_warehouse.duckdb"
csv_path = PROJECT_ROOT / "DS" / "data" / "camera_clusters.csv"
output_parquet = (
    PROJECT_ROOT / "DE" / "data_processed" / "traffic_datamart.parquet"
)

if not db_path.exists():
  raise FileNotFoundError(f"ไม่พบไฟล์ฐานข้อมูลที่ {db_path}")
if not csv_path.exists():
  raise FileNotFoundError(f"ไม่พบไฟล์ CSV ที่ {csv_path}")

con = duckdb.connect(str(db_path))

# 1. สร้างตาราง dim_camera_cluster จากผลลัพธ์ของฝั่ง DS
con.execute(f"""
    CREATE OR REPLACE TABLE dim_camera_cluster AS
    SELECT 
        camera_id,
        cluster AS cluster_id,
        cluster_name AS cluster_label
    FROM read_csv_auto('{str(csv_path).replace(chr(92), "/")}')
""")
print("สร้างตาราง dim_camera_cluster สำเร็จ")

# 2. สร้าง View รวมข้อมูลจราจร อากาศ พิกัดกล้อง เขต กทม. และกลุ่ม Cluster ครบทั้งหมด
con.execute("""
    CREATE OR REPLACE VIEW vw_traffic_final AS
    SELECT 
        v.*,
        cd.district_code,
        d.district_name_th,
        d.office_name,
        cd.match_method AS district_match_method,
        c.cluster_id,
        c.cluster_label
    FROM vw_traffic_enriched v
    LEFT JOIN dim_camera_district cd
        ON v.camera_id = cd.camera_id
    LEFT JOIN dim_district d
        ON cd.district_code = d.district_code
    LEFT JOIN dim_camera_cluster c 
        ON v.camera_id = c.camera_id
""")
print("สร้าง View vw_traffic_final (รวมข้อมูลเขตและ Cluster) สำเร็จ")

# 3. ตรวจสอบความถูกต้องของข้อมูล (Data Quality Check)
check_df = con.execute("""
    SELECT 
        cluster_id, 
        cluster_label, 
        COUNT(DISTINCT camera_id) AS total_cameras,
        COUNT(*) AS total_records
    FROM vw_traffic_final
    GROUP BY cluster_id, cluster_label
    ORDER BY cluster_id
""").df()

print("\nสรุปข้อมูลตามกลุ่ม Cluster ใน vw_traffic_final:")
print(check_df)

null_cameras = con.execute("""
    SELECT COUNT(DISTINCT camera_id) 
    FROM vw_traffic_final 
    WHERE cluster_id IS NULL
""").fetchone()[0]
print(f"จำนวนกล้องที่ไม่มีข้อมูล Cluster (Null): {null_cameras} กล้อง")

null_districts = con.execute("""
    SELECT COUNT(DISTINCT camera_id) 
    FROM vw_traffic_final 
    WHERE district_code IS NULL
""").fetchone()[0]
print(f"จำนวนกล้องที่ไม่มีข้อมูลเขต (Null): {null_districts} กล้อง")

# 4. Export ข้อมูลพร้อมใช้งานเป็น Parquet สำหรับทีม DS และ Visualization
con.execute(
    f"COPY vw_traffic_final TO '{str(output_parquet).replace(chr(92), "/")}'"
    " (FORMAT PARQUET);"
)
print(f"\nส่งออกไฟล์ Data Mart สำเร็จที่: {output_parquet}")

con.close()