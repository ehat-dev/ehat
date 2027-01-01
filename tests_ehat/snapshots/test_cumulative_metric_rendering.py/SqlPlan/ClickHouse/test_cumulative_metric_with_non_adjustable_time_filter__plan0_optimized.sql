test_name: test_cumulative_metric_with_non_adjustable_time_filter
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a cumulative metric query with a time filter that cannot be automatically adjusted.

  Not all query inputs with time constraint filters allow us to adjust the time constraint to include the full
  span of input data for a cumulative metric. When we do not have an adjustable time filter we must include all
  input data in order to ensure the cumulative metric is correct.
sql_engine: ClickHouse
---
WITH sma_28009_cte AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , guest_id AS __bookers
  FROM ***************************.fct_bookings bookings_source_src_28000
)

SELECT
  metric_time__day AS metric_time__day
  , COUNT(DISTINCT __bookers) AS every_two_days_bookers
FROM (
  SELECT
    bookers AS __bookers
    , metric_time__day
  FROM (
    SELECT
      subq_14.ds AS metric_time__day
      , sma_28009_cte.__bookers AS bookers
    FROM ***************************.mf_time_spine subq_14
    INNER JOIN (
      SELECT
        metric_time__day
      FROM sma_28009_cte
      GROUP BY
        metric_time__day
    ) subq_16
    ON
      (
        subq_16.metric_time__day <= subq_14.ds
      ) AND (
        subq_16.metric_time__day > addDays(subq_14.ds, -2)
      )
    INNER JOIN
      sma_28009_cte
    ON
      subq_16.metric_time__day = sma_28009_cte.metric_time__day
  ) subq_18
  WHERE metric_time__day = '2020-01-03' or metric_time__day = '2020-01-07'
) subq_19
GROUP BY
  metric_time__day
SETTINGS join_use_nulls = 1
