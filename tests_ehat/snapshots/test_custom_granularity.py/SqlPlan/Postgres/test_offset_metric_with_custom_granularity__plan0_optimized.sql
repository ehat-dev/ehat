test_name: test_offset_metric_with_custom_granularity
test_filename: test_custom_granularity.py
sql_engine: Postgres
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS booking__ds__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_5_days_ago_by_alien_day AS (
  -- Join to Time Spine Dataset
  -- Join to Custom Granularity Dataset
  SELECT
    mf_time_spine_2.alien_day AS booking__ds__alien_day
    , SUM(fct_bookings_rows.__bookings) AS bookings_5_days_ago
  FROM ***************************.mf_time_spine
  INNER JOIN
    fct_bookings_rows
  ON
    mf_time_spine.ds - MAKE_INTERVAL(days => 5) = fct_bookings_rows.booking__ds__day
  LEFT OUTER JOIN
    ***************************.mf_time_spine mf_time_spine_2
  ON
    mf_time_spine.ds = mf_time_spine_2.ds
  GROUP BY
    mf_time_spine_2.alien_day
)

SELECT
  booking__ds__alien_day
  , bookings_5_days_ago AS bookings_5_day_lag
FROM bookings_5_days_ago_by_alien_day
