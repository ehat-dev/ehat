test_name: test_no_metric_custom_granularity_non_metric_time
test_filename: test_custom_granularity.py
sql_engine: ClickHouse
---
SELECT
  mf_time_spine.alien_day AS booking__ds__alien_day
FROM ***************************.fct_bookings
LEFT OUTER JOIN
  ***************************.mf_time_spine
ON
  toStartOfDay(fct_bookings.ds) = mf_time_spine.ds
GROUP BY
  mf_time_spine.alien_day
SETTINGS join_use_nulls = 1
