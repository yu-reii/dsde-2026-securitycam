import logging
from pathlib import Path
import re
import pandas as pd
import requests

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("TH-Holiday-Fetcher")

DE_DIR = Path(__file__).resolve().parent
DATA_DIR = DE_DIR / "data_processed"
MANIFEST_PATH = DATA_DIR / "images_manifest.parquet"
HOLIDAY_OUT_PATH = DATA_DIR / "dim_holiday.parquet"


def fetch_thai_holidays_ical(target_years: list[int]) -> pd.DataFrame:
  # แหล่งข้อมูลทางการ: Google Calendar Public Holiday Feed (Thailand - ภาษาไทย)
  url = "https://calendar.google.com/calendar/ical/th.th%23holiday%40group.v.calendar.google.com/public/basic.ics"
  logger.info(f"กำลังดึงข้อมูลปฏิทินวันหยุดของไทยจาก Google Calendar iCal: {url}")

  resp = requests.get(url, timeout=20)
  resp.raise_for_status()
  resp.encoding = "utf-8"

  # Parse ข้อมูล VEVENT จากไฟล์ .ics
  events = resp.text.split("BEGIN:VEVENT")
  records = []

  for ev in events[1:]:
    dt_match = re.search(r"DTSTART;VALUE=DATE:(\d{8})", ev)
    # รองรับกรณีชื่อวันหยุดยาวหลายบรรทัดในไฟล์ iCal (folded lines)
    unfolded_ev = re.sub(r"\r?\n[ \t]", "", ev)
    sum_match = re.search(r"SUMMARY:(.*)", unfolded_ev)

    if dt_match and sum_match:
      dt_obj = pd.to_datetime(dt_match.group(1), format="%Y%m%d").date()
      if dt_obj.year in target_years:
        holiday_name = sum_match.group(1).strip()
        records.append({
            "date": dt_obj,
            "holiday_name_local": holiday_name,
            "is_public_holiday": True,
            "source": "Google Calendar Public Holidays (Thailand iCal)",
        })

  if not records:
    return pd.DataFrame(
        columns=["date", "holiday_name_local", "is_public_holiday", "source"]
    )

  df_hol = (
      pd.DataFrame(records)
      .groupby("date", as_index=False)
      .agg({
          "holiday_name_local": lambda s: " / ".join(dict.fromkeys(s)),
          "is_public_holiday": "first",
          "source": "first",
      })
  )
  logger.info(
      f"ดึงข้อมูลวันหยุดของไทยสำหรับปี {target_years} สำเร็จจำนวน"
      f" {len(df_hol)} วัน"
  )
  return df_hol


def build_calendar_dimension() -> pd.DataFrame:
  # อ่านช่วงวันที่ทั้งหมดที่มีในชุดข้อมูลภาพ CCTV
  df_img = pd.read_parquet(MANIFEST_PATH, columns=["timestamp"])
  min_date = df_img["timestamp"].min().date()
  max_date = df_img["timestamp"].max().date()

  # สร้างตารางปฏิทินทุกวันในช่วงที่เก็บข้อมูล
  all_dates = pd.date_range(start=min_date, end=max_date, freq="D")
  dt_series = pd.to_datetime(all_dates)

  df_cal = pd.DataFrame({
      "date": all_dates.date,
      "day_of_week": dt_series.day_name(),
      "is_weekend": dt_series.day_of_week >= 5,  # ใช้ day_of_week รองรับ Pandas 4
  })

  # ดึงข้อมูลวันหยุดจาก Google Calendar iCal
  years = sorted({min_date.year, max_date.year})
  df_holidays = fetch_thai_holidays_ical(years)

  # รวมเข้ากับตารางปฏิทิน
  dim_date = df_cal.merge(
      df_holidays[["date", "holiday_name_local", "is_public_holiday"]],
      on="date",
      how="left",
  )
  dim_date["is_public_holiday"] = (
      dim_date["is_public_holiday"].fillna(False).astype(bool)
  )
  dim_date["holiday_name_local"] = dim_date["holiday_name_local"].fillna(
      "วันปกติ"
  )
  dim_date["is_non_working_day"] = (
      dim_date["is_weekend"] | dim_date["is_public_holiday"]
  )

  return dim_date


if __name__ == "__main__":
  dim_holiday = build_calendar_dimension()
  dim_holiday.to_parquet(HOLIDAY_OUT_PATH, index=False)

  logger.info(f"บันทึกตาราง dim_holiday สำเร็จที่: {HOLIDAY_OUT_PATH}")
  print("\nตัวอย่างข้อมูลใน dim_holiday:")
  print(dim_holiday.head(10))

  holidays_in_range = dim_holiday[dim_holiday["is_public_holiday"]]
  print(f"\nวันหยุดที่พบในช่วงเก็บข้อมูล ({len(holidays_in_range)} วัน):")
  print(holidays_in_range[["date", "day_of_week", "holiday_name_local"]])