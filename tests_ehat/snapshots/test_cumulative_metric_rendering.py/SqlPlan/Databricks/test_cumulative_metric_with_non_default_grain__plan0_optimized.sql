test_name: test_cumulative_metric_with_non_default_grain
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative all-time metric queried with non-default grain.
sql_engine: Databricks
---
-- Re-aggregate Metric via Group By
-- Write to DataTable
SELECT
  metric_time__week
  , revenue_all_time
FROM (
  -- Window Function for Metric Re-aggregation
  SELECT
    metric_time__week
    , LAST_VALUE(revenue_all_time) OVER (
      PARTITION BY metric_time__week
      ORDER BY metric_time__day
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS revenue_all_time
  FROM (
    -- Join Self Over Time Range
    -- Select: ['__revenue', 'metric_time__week', 'metric_time__day']
    -- Aggregate Inputs for Simple Metrics
    -- Compute Metrics via Expressions
    -- Compute Metrics via Expressions
    SELECT
      subq_17.ds AS metric_time__day
      , DATE_TRUNC('week', subq_17.ds) AS metric_time__week
      , SUM(subq_15.__revenue) AS revenue_all_time
    FROM ***************************.mf_time_spine subq_17
    INNER JOIN (
      -- Read Elements From Semantic Model 'revenue'
      -- Metric Time Dimension 'ds'
      -- Select: ['__revenue', 'metric_time__week', 'metric_time__day']
      -- Aggregate Inputs for Simple Metrics
      SELECT
        DATE_TRUNC('day', created_at) AS metric_time__day
        , DATE_TRUNC('week', created_at) AS metric_time__week
        , SUM(revenue) AS __revenue
      FROM ***************************.fct_revenue revenue_src_28000
      GROUP BY
        DATE_TRUNC('day', created_at)
        , DATE_TRUNC('week', created_at)
    ) subq_15
    ON
      (subq_15.metric_time__day <= subq_17.ds)
    GROUP BY
      subq_17.ds
      , DATE_TRUNC('week', subq_17.ds)
  ) subq_22
) subq_23
GROUP BY
  metric_time__week
  , revenue_all_time
