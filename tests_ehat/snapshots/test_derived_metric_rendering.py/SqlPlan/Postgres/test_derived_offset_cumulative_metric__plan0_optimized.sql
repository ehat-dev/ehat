test_name: test_derived_offset_cumulative_metric
test_filename: test_derived_metric_rendering.py
sql_engine: Postgres
---
WITH bookers_by_day AS (
  -- Join Self Over Time Range
  SELECT
    mf_time_spine.ds AS metric_time__day
    , COUNT(DISTINCT fct_bookings.guest_id) AS __bookers
  FROM ***************************.mf_time_spine
  INNER JOIN
    ***************************.fct_bookings
  ON
    (
      DATE_TRUNC('day', fct_bookings.ds) <= mf_time_spine.ds
    ) AND (
      DATE_TRUNC('day', fct_bookings.ds) > mf_time_spine.ds - MAKE_INTERVAL(days => 2)
    )
  GROUP BY
    mf_time_spine.ds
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
    mf_time_spine.ds - MAKE_INTERVAL(days => 2) = bookers_by_day.metric_time__day
)

SELECT
  metric_time__day
  , every_2_days_bookers_2_days_ago AS every_2_days_bookers_2_days_ago
FROM every_2_days_bookers_2_days_ago_by_day
