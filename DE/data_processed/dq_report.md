# Data Quality Report (2026-12-05 14:06)

**0 failed, 1 warnings**

| Status | Check | Detail |
|---|---|---|
| PASS | No join fan-out | fact_traffic=51,131 rows, vw_traffic_final=51,131 rows |
| PASS | Unique (camera_id, timestamp) | 0 duplicated keys |
| PASS | Referential integrity fact -> dim_camera | 0 camera_id values missing from dim_camera |
| PASS | congestion_index within 0-100 | 0 rows out of range |
| PASS | No negative vehicle counts / PCU | 0 rows |
| PASS | All cameras present in fact | 100 cameras in fact vs 100 in dim_camera |
| PASS | Null rate of rain_mm | 0.00% |
| PASS | Null rate of temperature_c | 0.00% |
| PASS | Null rate of pm2_5 | 0.00% |
| PASS | Null rate of district_code | 0.00% |
| PASS | Null rate of road_type | 2.78% |
| PASS | Rows without weather data (rain_category='unknown') | 0 rows |
| PASS | Cameras without a district | 0 cameras |
| WARN | Public holidays inside the data range | 0 holiday date(s) - dim_holiday carries no signal for this date range |
| INFO | Date range | 2026-08-25 06:00:00 -> 2026-08-31 21:01:19 (7 distinct dates) |
| INFO | Valid images per camera | min=209, max=611, mean=511 |
| INFO | District match method (cameras) | spatial_nearest=76, text=24 |
| INFO | Congestion level distribution | Free Flow=19,123, Moderate=13,209, Heavy=10,553, Severe=8,246 |
| INFO | Marts exported | mart_camera_hour=10,362 rows, mart_district_hour=2,484 rows |
