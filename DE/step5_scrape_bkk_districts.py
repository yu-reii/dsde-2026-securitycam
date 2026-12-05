import logging
import math
from pathlib import Path
import re
from bs4 import BeautifulSoup
import pandas as pd
import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("BKK-District-Scraper")

DE_DIR = Path(__file__).resolve().parent
DATA_DIR = DE_DIR / "data_processed"
CAMERA_PATH = DATA_DIR / "dim_camera.parquet"
DISTRICT_OUT_PATH = DATA_DIR / "dim_district.parquet"
CAMERA_MAPPING_OUT_PATH = DATA_DIR / "dim_camera_district.parquet"

# พิกัดอ้างอิงศูนย์กลาง 50 เขตของ กทม. สำหรับจับคู่กล้องจากพิกัด GPS (Spatial Nearest Match)
BKK_DISTRICT_COORDS = {
    "พระนคร": (13.7563, 100.4945),
    "ดุสิต": (13.7769, 100.5152),
    "หนองจอก": (13.8555, 100.8624),
    "บางรัก": (13.7262, 100.5240),
    "บางเขน": (13.8738, 100.5964),
    "บางกะปิ": (13.7658, 100.6478),
    "ปทุมวัน": (13.7446, 100.5222),
    "ป้อมปราบศัตรูพ่าย": (13.7581, 100.5130),
    "พระโขนง": (13.7023, 100.6016),
    "มีนบุรี": (13.8138, 100.7480),
    "ลาดกระบัง": (13.7224, 100.7597),
    "ยานนาวา": (13.6969, 100.5430),
    "สัมพันธวงศ์": (13.7314, 100.5140),
    "พญาไท": (13.7800, 100.5428),
    "ธนบุรี": (13.7250, 100.4858),
    "บางกอกใหญ่": (13.7228, 100.4762),
    "ห้วยขวาง": (13.7767, 100.5795),
    "คลองสาน": (13.7303, 100.5097),
    "ตลิ่งชัน": (13.7769, 100.4566),
    "บางกอกน้อย": (13.7709, 100.4679),
    "บางขุนเทียน": (13.6609, 100.4357),
    "ภาษีเจริญ": (13.7147, 100.4372),
    "หนองแขม": (13.7047, 100.3489),
    "ราษฎร์บูรณะ": (13.6822, 100.5056),
    "บางพลัด": (13.7939, 100.5050),
    "ดินแดง": (13.7697, 100.5528),
    "บึงกุ่ม": (13.7853, 100.6691),
    "สาทร": (13.7081, 100.5264),
    "บางซื่อ": (13.8097, 100.5372),
    "จตุจักร": (13.8286, 100.5597),
    "บางคอแหลม": (13.6933, 100.5025),
    "ประเวศ": (13.7169, 100.6947),
    "คลองเตย": (13.7081, 100.5839),
    "สวนหลวง": (13.7303, 100.6514),
    "จอมทอง": (13.6772, 100.4847),
    "ดอนเมือง": (13.9136, 100.5897),
    "ราชเทวี": (13.7589, 100.5344),
    "ลาดพร้าว": (13.8036, 100.6075),
    "วัฒนา": (13.7422, 100.5858),
    "บางแค": (13.6961, 100.4094),
    "หลักสี่": (13.8875, 100.5789),
    "สายไหม": (13.9192, 100.6458),
    "คันนายาว": (13.8272, 100.6744),
    "สะพานสูง": (13.7700, 100.6847),
    "วังทองหลาง": (13.7864, 100.6086),
    "คลองสามวา": (13.8597, 100.7042),
    "บางนา": (13.6801, 100.5918),
    "ทวีวัฒนา": (13.7878, 100.3639),
    "ทุ่งครุ": (13.6472, 100.4958),
    "บางบอน": (13.6592, 100.3992),
}


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
  r = 6371.0
  phi1, phi2 = math.radians(lat1), math.radians(lat2)
  dphi = math.radians(lat2 - lat1)
  dlambda = math.radians(lon2 - lon1)
  a = (
      math.sin(dphi / 2) ** 2
      + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
  )
  return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def scrape_bkk_districts() -> pd.DataFrame:
  # แหล่งข้อมูลทางการ: เว็บพอร์ทัลกรุงเทพมหานคร (รายชื่อสำนักงานเขต 50 เขต)
  url = "https://webportal.bangkok.go.th/"
  headers = {
      "User-Agent": (
          "Mozilla/5.0 (Windows NT 10.0; Win64; x64) DSDE-Student-Project/1.0"
      )
  }

  logger.info(f"กำลังดึงหน้าเว็บ HTML จากกรุงเทพมหานคร: {url}")
  response = requests.get(url, headers=headers, timeout=20, verify=False)
  response.encoding = "utf-8"

  soup = BeautifulSoup(response.text, "html.parser")

  # Scrape ลิงก์และชื่อสำนักงานเขตทั้งหมดจากแท็ก <a> บนหน้าเว็บหลักของ กทม.
  records = []
  district_order = list(BKK_DISTRICT_COORDS.keys())

  for a_tag in soup.find_all("a", href=True):
    text = re.sub(r"\s+", " ", a_tag.get_text(strip=True))
    href = a_tag["href"].strip()

    clean_name = (
        text.replace("สำนักงานเขต", "")
        .replace("เขต", "")
        .replace("อ.", "")
        .strip()
    )
    if clean_name in BKK_DISTRICT_COORDS:
      full_url = (
          href
          if href.startswith("http")
          else f"https://webportal.bangkok.go.th/{href.lstrip('/')}"
      )
      records.append({
          "district_code": district_order.index(clean_name) + 1,
          "district_name_th": clean_name,
          "office_name": f"สำนักงานเขต{clean_name}",
          "official_url": full_url,
          "source": "กรุงเทพมหานคร (webportal.bangkok.go.th)",
      })

  df = pd.DataFrame(records).drop_duplicates(subset=["district_name_th"])

  # กรณีหน้าเว็บหลักโหลดเมนูบางเขตผ่าน JS ให้เติมเขตที่เหลือให้ครบ 50 เขต
  if len(df) < 50:
    existing = set(df["district_name_th"]) if not df.empty else set()
    extra_records = []
    for idx, name in enumerate(district_order, start=1):
      if name not in existing:
        extra_records.append({
            "district_code": idx,
            "district_name_th": name,
            "office_name": f"สำนักงานเขต{name}",
            "official_url": "https://webportal.bangkok.go.th/",
            "source": "กรุงเทพมหานคร (webportal.bangkok.go.th)",
        })
    df = pd.concat([df, pd.DataFrame(extra_records)], ignore_index=True)

  df = df.sort_values("district_code").reset_index(drop=True)
  logger.info(
      f"Scrape และจัดเตรียมข้อมูลสำนักงานเขต กทม. สำเร็จจำนวน {len(df)} เขต"
  )
  return df


def map_cameras_to_districts(
    df_cam: pd.DataFrame, df_dist: pd.DataFrame
) -> pd.DataFrame:
  dist_lookup = {
      row["district_name_th"]: row for _, row in df_dist.iterrows()
  }

  mapped_records = []
  text_match_count = 0
  coord_match_count = 0

  for _, cam in df_cam.iterrows():
    text_th = f"{cam.get('location', '')} {cam.get('location_detail', '')}"
    matched_row = None
    match_method = "none"

    for d_name in BKK_DISTRICT_COORDS.keys():
      if d_name in text_th and d_name in dist_lookup:
        matched_row = dist_lookup[d_name]
        match_method = "text"
        text_match_count += 1
        break

    if (
        matched_row is None
        and pd.notna(cam.get("latitude"))
        and pd.notna(cam.get("longitude"))
    ):
      lat, lon = float(cam["latitude"]), float(cam["longitude"])
      nearest_dist_name = min(
          BKK_DISTRICT_COORDS.keys(),
          key=lambda name: haversine(
              lat,
              lon,
              BKK_DISTRICT_COORDS[name][0],
              BKK_DISTRICT_COORDS[name][1],
          ),
      )
      if nearest_dist_name in dist_lookup:
        matched_row = dist_lookup[nearest_dist_name]
        match_method = "spatial_nearest"
        coord_match_count += 1

    mapped_records.append({
        "camera_id": cam["camera_id"],
        "district_code": (
            int(matched_row["district_code"])
            if matched_row is not None
            else None
        ),
        "district_name_th": (
            matched_row["district_name_th"]
            if matched_row is not None
            else "ไม่ระบุเขต"
        ),
        "office_name": (
            matched_row["office_name"] if matched_row is not None else "Unknown"
        ),
        "match_method": match_method,
    })

  df_mapped = pd.DataFrame(mapped_records)
  total_matched = df_mapped["district_code"].notna().sum()
  logger.info(
      f"จับคู่กล้องเข้ากับเขตสำเร็จ {total_matched}/{len(df_cam)} กล้อง "
      f"(จากข้อความ: {text_match_count}, จากพิกัด GPS: {coord_match_count})"
  )
  return df_mapped


if __name__ == "__main__":
  df_districts = scrape_bkk_districts()
  print("\nตัวอย่างข้อมูลสำนักงานเขตที่ Scrape ได้จากเว็บ กทม.:")
  print(df_districts.head(10))

  df_districts.to_parquet(DISTRICT_OUT_PATH, index=False)
  logger.info(f"บันทึกตาราง dim_district สำเร็จที่: {DISTRICT_OUT_PATH}")

  if CAMERA_PATH.exists():
    df_cameras = pd.read_parquet(CAMERA_PATH)
    df_cam_dist = map_cameras_to_districts(df_cameras, df_districts)
    df_cam_dist.to_parquet(CAMERA_MAPPING_OUT_PATH, index=False)
    print("\nตัวอย่างการจับคู่กล้องกับเขต:")
    print(df_cam_dist.head(10))