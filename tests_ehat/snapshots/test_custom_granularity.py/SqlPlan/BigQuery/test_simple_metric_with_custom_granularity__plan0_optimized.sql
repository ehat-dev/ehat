test_name: test_simple_metric_with_custom_granularity
test_filename: test_custom_granularity.py
sql_engine: BigQuery
---
-- Metric Time Dimension 'ds'
-- Join to Custom Granularity Dataset
SELECT
  mf_time_spine.alien_day AS booking__ds__alien_day
  , SUM(fct_bookings_rows.__bookings) AS bookings
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  SELECT
    1 AS __bookings
    , TIMESTAMP_TRUNC(ds, day) AS booking__ds__day
  FROM ***************************.fct_bookings
) fct_bookings_rows
LEFT OUTER JOIN
  ***************************.mf_time_spine
ON
  fct_bookings_rows.booking__ds__day = mf_time_spine.ds
GROUP BY
  booking__ds__alien_day
