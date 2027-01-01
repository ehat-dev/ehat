test_name: test_cumulative_fill_nulls
test_filename: test_fill_nulls_with_rendering.py
sql_engine: ClickHouse
---
WITH distinct_day AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
  FROM ***************************.fct_bookings
  GROUP BY
    toStartOfDay(ds)
)

, bookers_fill_nulls_with_0_join_to_timespine_by_day AS (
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
      distinct_day.metric_time__day > addDays(mf_time_spine.ds, -2)
    )
  INNER JOIN
    ***************************.fct_bookings
  ON
    distinct_day.metric_time__day = toStartOfDay(fct_bookings.ds)
  GROUP BY
    mf_time_spine.ds
)

SELECT
  mf_time_spine.ds AS metric_time__day
  , COALESCE(bookers_fill_nulls_with_0_join_to_timespine_by_day.__bookers_fill_nulls_with_0_join_to_timespine, 0) AS every_two_days_bookers_fill_nulls_with_0
FROM ***************************.mf_time_spine
LEFT OUTER JOIN
  bookers_fill_nulls_with_0_join_to_timespine_by_day
ON
  mf_time_spine.ds = bookers_fill_nulls_with_0_join_to_timespine_by_day.metric_time__day
SETTINGS join_use_nulls = 1
