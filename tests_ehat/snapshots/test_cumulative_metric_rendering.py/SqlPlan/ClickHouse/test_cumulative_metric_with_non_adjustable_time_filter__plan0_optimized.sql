test_name: test_cumulative_metric_with_non_adjustable_time_filter
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a cumulative metric query with a time filter that cannot be automatically adjusted.

  Not all query inputs with time constraint filters allow us to adjust the time constraint to include the full
  span of input data for a cumulative metric. When we do not have an adjustable time filter we must include all
  input data in order to ensure the cumulative metric is correct.
sql_engine: ClickHouse
---
WITH fct_bookings_with_mf_time_spine AS (
  SELECT
    mf_time_spine.ds AS metric_time__day
    , fct_bookings.guest_id AS bookers
  FROM ***************************.mf_time_spine
  INNER JOIN
    ***************************.fct_bookings
  ON
    (
      toStartOfDay(fct_bookings.ds) <= mf_time_spine.ds
    ) AND (
      toStartOfDay(fct_bookings.ds) > addDays(mf_time_spine.ds, -2)
    )
)

, filtered_fct_bookings AS (
  SELECT
    bookers AS __bookers
    , metric_time__day
  FROM fct_bookings_with_mf_time_spine
  WHERE metric_time__day = '2020-01-03' or metric_time__day = '2020-01-07'
)

SELECT
  metric_time__day
  , COUNT(DISTINCT __bookers) AS every_two_days_bookers
FROM filtered_fct_bookings
GROUP BY
  metric_time__day
SETTINGS join_use_nulls = 1
