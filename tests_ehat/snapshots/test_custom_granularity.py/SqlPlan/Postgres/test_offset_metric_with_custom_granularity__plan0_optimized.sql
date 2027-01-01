test_name: test_offset_metric_with_custom_granularity
test_filename: test_custom_granularity.py
sql_engine: Postgres
---
-- Join to Time Spine Dataset
-- Join to Custom Granularity Dataset
SELECT
  mf_time_spine_2.alien_day AS booking__ds__alien_day
  , SUM(fct_bookings_rows.__bookings) AS bookings_5_day_lag
FROM ***************************.mf_time_spine
INNER JOIN (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS booking__ds__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
) fct_bookings_rows
ON
  mf_time_spine.ds - MAKE_INTERVAL(days => 5) = fct_bookings_rows.booking__ds__day
LEFT OUTER JOIN
  ***************************.mf_time_spine mf_time_spine_2
ON
  mf_time_spine.ds = mf_time_spine_2.ds
GROUP BY
  mf_time_spine_2.alien_day
