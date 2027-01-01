test_name: test_cumulative_metric_with_non_adjustable_time_filter
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a cumulative metric query with a time filter that cannot be automatically adjusted.

  Not all query inputs with time constraint filters allow us to adjust the time constraint to include the full
  span of input data for a cumulative metric. When we do not have an adjustable time filter we must include all
  input data in order to ensure the cumulative metric is correct.
sql_engine: BigQuery
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , guest_id AS __bookers
  FROM ***************************.fct_bookings
)

, distinct_day AS (
  SELECT
    metric_time__day
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

SELECT
  mf_time_spine.ds AS metric_time__day
  , COUNT(DISTINCT fct_bookings_rows.__bookers) AS every_two_days_bookers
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
  fct_bookings_rows
ON
  distinct_day.metric_time__day = fct_bookings_rows.metric_time__day
WHERE mf_time_spine.ds = '2020-01-03' or mf_time_spine.ds = '2020-01-07'
GROUP BY
  metric_time__day
