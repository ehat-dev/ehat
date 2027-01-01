test_name: test_derived_offset_cumulative_metric
test_filename: test_derived_metric_rendering.py
sql_engine: BigQuery
---
WITH distinct_day AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
  FROM ***************************.fct_bookings
  GROUP BY
    metric_time__day
)

, bookers_by_day AS (
  -- Join Self Over Time Range
  SELECT
    mf_time_spine.ds AS metric_time__day
    , COUNT(DISTINCT fct_bookings.guest_id) AS __bookers
  FROM ***************************.mf_time_spine
  INNER JOIN
    distinct_day
  ON
    (
      distinct_day.metric_time__day <= mf_time_spine.ds
    ) AND (
      distinct_day.metric_time__day > DATE_SUB(CAST(mf_time_spine.ds AS DATETIME), INTERVAL 2 day)
    )
  INNER JOIN
    ***************************.fct_bookings
  ON
    distinct_day.metric_time__day = TIMESTAMP_TRUNC(fct_bookings.ds, day)
  GROUP BY
    metric_time__day
)

, every_2_days_bookers_2_days_ago_by_day AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine.ds AS metric_time__day
    , bookers_by_day.__bookers AS every_2_days_bookers_2_days_ago
  FROM ***************************.mf_time_spine
  INNER JOIN
    bookers_by_day
  ON
    DATE_SUB(CAST(mf_time_spine.ds AS DATETIME), INTERVAL 2 day) = bookers_by_day.metric_time__day
)

SELECT
  metric_time__day
  , every_2_days_bookers_2_days_ago AS every_2_days_bookers_2_days_ago
FROM every_2_days_bookers_2_days_ago_by_day
