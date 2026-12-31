test_name: test_simple_query_with_multiple_date_parts
test_filename: test_granularity_date_part_rendering.py
sql_engine: ClickHouse
---
SELECT
  toYear(ds) AS metric_time__extract_year
  , toQuarter(ds) AS metric_time__extract_quarter
  , toMonth(ds) AS metric_time__extract_month
  , toDayOfMonth(ds) AS metric_time__extract_day
  , toDayOfWeek(ds, 0) AS metric_time__extract_dow
  , toDayOfYear(ds) AS metric_time__extract_doy
  , SUM(1) AS bookings
FROM ***************************.fct_bookings bookings_source_src_28000
GROUP BY
  toYear(ds)
  , toQuarter(ds)
  , toMonth(ds)
  , toDayOfMonth(ds)
  , toDayOfWeek(ds, 0)
  , toDayOfYear(ds)
SETTINGS join_use_nulls = 1
