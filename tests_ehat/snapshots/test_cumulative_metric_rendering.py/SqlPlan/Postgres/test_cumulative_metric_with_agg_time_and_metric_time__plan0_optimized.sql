test_name: test_cumulative_metric_with_agg_time_and_metric_time
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative metric queried with one agg time dimension and one metric time dimension.
sql_engine: Postgres
---
-- Join Self Over Time Range
-- Select: ['__revenue', 'metric_time__day', 'revenue_instance__ds__month']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  DATE_TRUNC('month', subq_15.ds) AS revenue_instance__ds__month
  , subq_15.ds AS metric_time__day
  , SUM(subq_13.__revenue) AS trailing_2_months_revenue
FROM ***************************.mf_time_spine subq_15
INNER JOIN (
  -- Read Elements From Semantic Model 'revenue'
  -- Metric Time Dimension 'ds'
  -- Select: ['__revenue', 'metric_time__day', 'revenue_instance__ds__month']
  -- Aggregate Inputs for Simple Metrics
  SELECT
    DATE_TRUNC('month', created_at) AS revenue_instance__ds__month
    , DATE_TRUNC('day', created_at) AS metric_time__day
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue revenue_src_28000
  GROUP BY
    DATE_TRUNC('month', created_at)
    , DATE_TRUNC('day', created_at)
) subq_13
ON
  (
    subq_13.metric_time__day <= subq_15.ds
  ) AND (
    subq_13.metric_time__day > subq_15.ds - MAKE_INTERVAL(months => 2)
  )
GROUP BY
  DATE_TRUNC('month', subq_15.ds)
  , subq_15.ds
