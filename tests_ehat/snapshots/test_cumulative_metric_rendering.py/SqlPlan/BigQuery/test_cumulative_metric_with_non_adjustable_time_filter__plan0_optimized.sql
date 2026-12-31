test_name: test_cumulative_metric_with_non_adjustable_time_filter
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a cumulative metric query with a time filter that cannot be automatically adjusted.

  Not all query inputs with time constraint filters allow us to adjust the time constraint to include the full
  span of input data for a cumulative metric. When we do not have an adjustable time filter we must include all
  input data in order to ensure the cumulative metric is correct.
sql_engine: BigQuery
---
-- Constrain Output with WHERE
-- Select: ['__bookers', 'metric_time__day']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Compute Metrics via Expressions
-- Write to DataTable
WITH sma_28009_cte AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , guest_id AS __bookers
  FROM ***************************.fct_bookings bookings_source_src_28000
)

SELECT
  metric_time__day AS metric_time__day
  , COUNT(DISTINCT bookers) AS every_two_days_bookers
FROM (
  -- Join Self Over Time Range
  -- Select: ['__bookers', 'metric_time__day']
  SELECT
    subq_14.ds AS metric_time__day
    , sma_28009_cte.__bookers AS bookers
  FROM ***************************.mf_time_spine subq_14
  INNER JOIN (
    -- Read From CTE For node_id=sma_28009
    -- Select: ['metric_time__day']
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
      subq_16.metric_time__day > DATE_SUB(CAST(subq_14.ds AS DATETIME), INTERVAL 2 day)
    )
  INNER JOIN
    sma_28009_cte
  ON
    subq_16.metric_time__day = sma_28009_cte.metric_time__day
) subq_18
WHERE metric_time__day = '2020-01-03' or metric_time__day = '2020-01-07'
GROUP BY
  metric_time__day
