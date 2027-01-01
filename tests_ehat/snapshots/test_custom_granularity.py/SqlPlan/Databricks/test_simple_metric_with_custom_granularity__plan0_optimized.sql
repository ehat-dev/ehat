test_name: test_simple_metric_with_custom_granularity
test_filename: test_custom_granularity.py
sql_engine: Databricks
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
    , DATE_TRUNC('day', ds) AS booking__ds__day
  FROM ***************************.fct_bookings
) fct_bookings_rows
LEFT OUTER JOIN
  ***************************.mf_time_spine
ON
  fct_bookings_rows.booking__ds__day = mf_time_spine.ds
GROUP BY
  mf_time_spine.alien_day
