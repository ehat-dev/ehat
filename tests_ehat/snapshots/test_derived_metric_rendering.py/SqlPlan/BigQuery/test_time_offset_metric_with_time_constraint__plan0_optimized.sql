test_name: test_time_offset_metric_with_time_constraint
test_filename: test_derived_metric_rendering.py
sql_engine: BigQuery
---
WITH filtered_mf_time_spine AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
  WHERE ds BETWEEN '2019-12-19' AND '2020-01-02'
)

, fct_bookings_rows AS (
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
    filtered_mf_time_spine.metric_time__day AS metric_time__day
    , bookings_by_day.__bookings AS bookings_5_days_ago
  FROM filtered_mf_time_spine
  INNER JOIN
    bookings_by_day
  ON
    DATE_SUB(CAST(filtered_mf_time_spine.metric_time__day AS DATETIME), INTERVAL 5 day) = bookings_by_day.metric_time__day
  WHERE filtered_mf_time_spine.metric_time__day BETWEEN '2019-12-19' AND '2020-01-02'
)

SELECT
  metric_time__day
  , bookings_5_days_ago AS bookings_5_day_lag
FROM bookings_5_days_ago_by_day
