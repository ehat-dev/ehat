test_name: test_derived_offset_metric_with_one_input_metric
test_filename: test_derived_metric_rendering.py
sql_engine: BigQuery
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_by_day AS (
  SELECT
    metric_time__day
    , SUM(__bookings) AS __bookings
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

, bookings_5_days_ago_by_day AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine.ds AS metric_time__day
    , bookings_by_day.__bookings AS bookings_5_days_ago
  FROM ***************************.mf_time_spine
  INNER JOIN
    bookings_by_day
  ON
    DATE_SUB(CAST(mf_time_spine.ds AS DATETIME), INTERVAL 5 day) = bookings_by_day.metric_time__day
)

SELECT
  metric_time__day
  , bookings_5_days_ago AS bookings_5_day_lag
FROM bookings_5_days_ago_by_day
