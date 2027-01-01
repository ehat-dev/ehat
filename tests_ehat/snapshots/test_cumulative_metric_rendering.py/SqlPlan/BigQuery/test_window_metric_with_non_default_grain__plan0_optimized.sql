test_name: test_window_metric_with_non_default_grain
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative window metric queried with non-default grain.
sql_engine: BigQuery
---
-- Re-aggregate Metric via Group By
-- Write to DataTable
SELECT
  metric_time__year
  , trailing_2_months_revenue
FROM (
  -- Compute Metrics via Expressions
  -- Compute Metrics via Expressions
  -- Window Function for Metric Re-aggregation
  SELECT
    metric_time__year
    , AVG(__revenue) OVER (PARTITION BY metric_time__year) AS trailing_2_months_revenue
  FROM (
    -- Join Self Over Time Range
    -- Select: ['__revenue', 'metric_time__year', 'metric_time__day']
    -- Aggregate Inputs for Simple Metrics
    SELECT
      subq_17.ds AS metric_time__day
      , TIMESTAMP_TRUNC(subq_17.ds, year) AS metric_time__year
      , SUM(subq_15.__revenue) AS __revenue
    FROM ***************************.mf_time_spine subq_17
    INNER JOIN (
      -- Read Elements From Semantic Model 'revenue'
      -- Metric Time Dimension 'ds'
      -- Select: ['__revenue', 'metric_time__year', 'metric_time__day']
      -- Aggregate Inputs for Simple Metrics
      SELECT
        TIMESTAMP_TRUNC(created_at, day) AS metric_time__day
        , TIMESTAMP_TRUNC(created_at, year) AS metric_time__year
        , SUM(revenue) AS __revenue
      FROM ***************************.fct_revenue revenue_src_28000
      GROUP BY
        metric_time__day
        , metric_time__year
    ) subq_15
    ON
      (
        subq_15.metric_time__day <= subq_17.ds
      ) AND (
        subq_15.metric_time__day > DATE_SUB(CAST(subq_17.ds AS DATETIME), INTERVAL 2 month)
      )
    GROUP BY
      metric_time__day
      , metric_time__year
  ) subq_20
) subq_23
GROUP BY
  metric_time__year
  , trailing_2_months_revenue
