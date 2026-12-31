test_name: test_no_metric_custom_granularity_non_metric_time
test_filename: test_custom_granularity.py
sql_engine: BigQuery
---
-- Read Elements From Semantic Model 'bookings_source'
-- Join to Custom Granularity Dataset
SELECT
  mf_time_spine.alien_day AS booking__ds__alien_day
FROM ***************************.fct_bookings
LEFT OUTER JOIN
  ***************************.mf_time_spine
ON
  TIMESTAMP_TRUNC(fct_bookings.ds, day) = mf_time_spine.ds
GROUP BY
  booking__ds__alien_day
