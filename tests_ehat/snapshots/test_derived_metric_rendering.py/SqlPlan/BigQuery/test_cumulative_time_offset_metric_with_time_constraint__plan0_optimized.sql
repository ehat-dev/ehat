test_name: test_cumulative_time_offset_metric_with_time_constraint
test_filename: test_derived_metric_rendering.py
sql_engine: BigQuery
---
WITH filtered_fct_bookings AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , guest_id AS __bookers
  FROM ***************************.fct_bookings
  WHERE TIMESTAMP_TRUNC(ds, day) BETWEEN '2019-12-15' AND '2019-12-31'
)

, filtered_mf_time_spine AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
  WHERE ds BETWEEN '2019-12-19' AND '2020-01-02'
)

, filtered_mf_time_spine_2 AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
  WHERE ds BETWEEN '2019-12-17' AND '2019-12-31'
)

, distinct_day AS (
  SELECT
    metric_time__day
  FROM filtered_fct_bookings
  GROUP BY
    metric_time__day
)

, bookers_by_day AS (
  -- Join Self Over Time Range
  SELECT
    filtered_mf_time_spine_2.metric_time__day AS metric_time__day
    , COUNT(DISTINCT filtered_fct_bookings.__bookers) AS __bookers
  FROM filtered_mf_time_spine_2
  INNER JOIN
    distinct_day
  ON
    (
      distinct_day.metric_time__day <= filtered_mf_time_spine_2.metric_time__day
    ) AND (
      distinct_day.metric_time__day > DATE_SUB(CAST(filtered_mf_time_spine_2.metric_time__day AS DATETIME), INTERVAL 2 day)
    )
  INNER JOIN
    filtered_fct_bookings
  ON
    distinct_day.metric_time__day = filtered_fct_bookings.metric_time__day
  GROUP BY
    metric_time__day
)

, every_2_days_bookers_2_days_ago_by_day AS (
  -- Join to Time Spine Dataset
  SELECT
    filtered_mf_time_spine.metric_time__day AS metric_time__day
    , bookers_by_day.__bookers AS every_2_days_bookers_2_days_ago
  FROM filtered_mf_time_spine
  INNER JOIN
    bookers_by_day
  ON
    DATE_SUB(CAST(filtered_mf_time_spine.metric_time__day AS DATETIME), INTERVAL 2 day) = bookers_by_day.metric_time__day
  WHERE filtered_mf_time_spine.metric_time__day BETWEEN '2019-12-19' AND '2020-01-02'
)

SELECT
  metric_time__day
  , every_2_days_bookers_2_days_ago AS every_2_days_bookers_2_days_ago
FROM every_2_days_bookers_2_days_ago_by_day
