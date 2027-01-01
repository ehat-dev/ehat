test_name: test_offset_metric_with_custom_granularity
test_filename: test_custom_granularity.py
sql_engine: ClickHouse
---
SELECT
  mf_time_spine_2.alien_day AS booking__ds__alien_day
  , SUM(fct_bookings_rows.__bookings) AS bookings_5_day_lag
FROM ***************************.mf_time_spine
INNER JOIN (
  SELECT
    toStartOfDay(ds) AS booking__ds__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
) fct_bookings_rows
ON
  addDays(mf_time_spine.ds, -5) = fct_bookings_rows.booking__ds__day
LEFT OUTER JOIN
  ***************************.mf_time_spine mf_time_spine_2
ON
  mf_time_spine.ds = mf_time_spine_2.ds
GROUP BY
  mf_time_spine_2.alien_day
SETTINGS join_use_nulls = 1
