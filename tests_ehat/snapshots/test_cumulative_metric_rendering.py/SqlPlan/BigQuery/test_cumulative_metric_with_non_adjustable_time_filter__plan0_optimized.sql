test_name: test_cumulative_metric_with_non_adjustable_time_filter
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a cumulative metric query with a time filter that cannot be automatically adjusted.

  Not all query inputs with time constraint filters allow us to adjust the time constraint to include the full
  span of input data for a cumulative metric. When we do not have an adjustable time filter we must include all
  input data in order to ensure the cumulative metric is correct.
sql_engine: BigQuery
---
SELECT
  metric_time__day
  , COUNT(DISTINCT bookers) AS every_two_days_bookers
FROM (
  -- Join Self Over Time Range
  SELECT
    mf_time_spine.ds AS metric_time__day
    , fct_bookings.guest_id AS bookers
  FROM ***************************.mf_time_spine
  INNER JOIN
    ***************************.fct_bookings
  ON
    (
      TIMESTAMP_TRUNC(fct_bookings.ds, day) <= mf_time_spine.ds
    ) AND (
      TIMESTAMP_TRUNC(fct_bookings.ds, day) > DATE_SUB(CAST(mf_time_spine.ds AS DATETIME), INTERVAL 2 day)
    )
) fct_bookings_with_mf_time_spine
WHERE metric_time__day = '2020-01-03' or metric_time__day = '2020-01-07'
GROUP BY
  metric_time__day
