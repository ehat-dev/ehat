test_name: test_cumulative_fill_nulls
test_filename: test_fill_nulls_with_rendering.py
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

, bookers_fill_nulls_with_0_join_to_timespine_by_day AS (
  -- Join Self Over Time Range
  SELECT
    mf_time_spine.ds AS metric_time__day
    , COUNT(DISTINCT fct_bookings.guest_id) AS __bookers_fill_nulls_with_0_join_to_timespine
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

, bookers_fill_nulls_with_0_join_to_timespine_by_day_2 AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine.ds AS metric_time__day
    , bookers_fill_nulls_with_0_join_to_timespine_by_day.__bookers_fill_nulls_with_0_join_to_timespine AS __bookers_fill_nulls_with_0_join_to_timespine
  FROM ***************************.mf_time_spine
  LEFT OUTER JOIN
    bookers_fill_nulls_with_0_join_to_timespine_by_day
  ON
    mf_time_spine.ds = bookers_fill_nulls_with_0_join_to_timespine_by_day.metric_time__day
)

SELECT
  metric_time__day
  , COALESCE(__bookers_fill_nulls_with_0_join_to_timespine, 0) AS every_two_days_bookers_fill_nulls_with_0
FROM bookers_fill_nulls_with_0_join_to_timespine_by_day_2
