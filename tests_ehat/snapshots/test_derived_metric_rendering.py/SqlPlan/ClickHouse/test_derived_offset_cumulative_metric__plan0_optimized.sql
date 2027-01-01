test_name: test_derived_offset_cumulative_metric
test_filename: test_derived_metric_rendering.py
sql_engine: ClickHouse
---
WITH distinct_day AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
  FROM ***************************.fct_bookings
  GROUP BY
    toStartOfDay(ds)
)

, bookers_by_day AS (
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
      distinct_day.metric_time__day > addDays(mf_time_spine.ds, -2)
    )
  INNER JOIN
    ***************************.fct_bookings
  ON
    distinct_day.metric_time__day = toStartOfDay(fct_bookings.ds)
  GROUP BY
    mf_time_spine.ds
)

, every_2_days_bookers_2_days_ago_by_day AS (
  SELECT
    mf_time_spine.ds AS metric_time__day
    , bookers_by_day.__bookers AS every_2_days_bookers_2_days_ago
  FROM ***************************.mf_time_spine
  INNER JOIN
    bookers_by_day
  ON
    addDays(mf_time_spine.ds, -2) = bookers_by_day.metric_time__day
)

SELECT
  metric_time__day
  , every_2_days_bookers_2_days_ago AS every_2_days_bookers_2_days_ago
FROM every_2_days_bookers_2_days_ago_by_day
SETTINGS join_use_nulls = 1
