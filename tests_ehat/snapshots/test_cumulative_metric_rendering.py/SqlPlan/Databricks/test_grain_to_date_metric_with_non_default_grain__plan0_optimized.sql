test_name: test_grain_to_date_metric_with_non_default_grain
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative grain to date metric queried with non-default grain.
sql_engine: Databricks
---
-- Re-aggregate Metric via Group By
-- Write to DataTable
SELECT
  metric_time__month
  , revenue_mtd
FROM (
  -- Window Function for Metric Re-aggregation
  SELECT
    metric_time__month
    , FIRST_VALUE(revenue_mtd) OVER (
      PARTITION BY metric_time__month
      ORDER BY metric_time__day
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS revenue_mtd
  FROM (
    -- Join Self Over Time Range
    -- Select: ['__revenue', 'metric_time__month', 'metric_time__day']
    -- Aggregate Inputs for Simple Metrics
    -- Compute Metrics via Expressions
    -- Compute Metrics via Expressions
    SELECT
      subq_17.ds AS metric_time__day
      , DATE_TRUNC('month', subq_17.ds) AS metric_time__month
      , SUM(subq_15.__revenue) AS revenue_mtd
    FROM ***************************.mf_time_spine subq_17
    INNER JOIN (
      -- Read Elements From Semantic Model 'revenue'
      -- Metric Time Dimension 'ds'
      -- Select: ['__revenue', 'metric_time__month', 'metric_time__day']
      -- Aggregate Inputs for Simple Metrics
      SELECT
        DATE_TRUNC('day', created_at) AS metric_time__day
        , DATE_TRUNC('month', created_at) AS metric_time__month
        , SUM(revenue) AS __revenue
      FROM ***************************.fct_revenue revenue_src_28000
      GROUP BY
        DATE_TRUNC('day', created_at)
        , DATE_TRUNC('month', created_at)
    ) subq_15
    ON
      (
        subq_15.metric_time__day <= subq_17.ds
      ) AND (
        subq_15.metric_time__day >= DATE_TRUNC('month', subq_17.ds)
      )
    GROUP BY
      subq_17.ds
      , DATE_TRUNC('month', subq_17.ds)
  ) subq_22
) subq_23
GROUP BY
  metric_time__month
  , revenue_mtd
