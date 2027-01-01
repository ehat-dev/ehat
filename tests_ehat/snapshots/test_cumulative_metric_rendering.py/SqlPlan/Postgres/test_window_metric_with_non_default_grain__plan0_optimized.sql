test_name: test_window_metric_with_non_default_grain
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative window metric queried with non-default grain.
sql_engine: Postgres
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
      , DATE_TRUNC('year', subq_17.ds) AS metric_time__year
      , SUM(subq_15.__revenue) AS __revenue
    FROM ***************************.mf_time_spine subq_17
    INNER JOIN (
      -- Read Elements From Semantic Model 'revenue'
      -- Metric Time Dimension 'ds'
      -- Select: ['__revenue', 'metric_time__year', 'metric_time__day']
      -- Aggregate Inputs for Simple Metrics
      SELECT
        DATE_TRUNC('day', created_at) AS metric_time__day
        , DATE_TRUNC('year', created_at) AS metric_time__year
        , SUM(revenue) AS __revenue
      FROM ***************************.fct_revenue revenue_src_28000
      GROUP BY
        DATE_TRUNC('day', created_at)
        , DATE_TRUNC('year', created_at)
    ) subq_15
    ON
      (
        subq_15.metric_time__day <= subq_17.ds
      ) AND (
        subq_15.metric_time__day > subq_17.ds - MAKE_INTERVAL(months => 2)
      )
    GROUP BY
      subq_17.ds
      , DATE_TRUNC('year', subq_17.ds)
  ) subq_20
) subq_23
GROUP BY
  metric_time__year
  , trailing_2_months_revenue
