test_name: test_cumulative_metric_with_multiple_agg_time_dimensions
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative metric queried with multiple agg time dimensions.
sql_engine: Postgres
---
-- Join Self Over Time Range
-- Select: ['__revenue', 'revenue_instance__ds__day', 'revenue_instance__ds__month']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  subq_15.ds AS revenue_instance__ds__day
  , DATE_TRUNC('month', subq_15.ds) AS revenue_instance__ds__month
  , SUM(subq_13.__revenue) AS trailing_2_months_revenue
FROM ***************************.mf_time_spine subq_15
INNER JOIN (
  -- Read Elements From Semantic Model 'revenue'
  -- Metric Time Dimension 'ds'
  -- Select: ['__revenue', 'revenue_instance__ds__day', 'revenue_instance__ds__month']
  -- Aggregate Inputs for Simple Metrics
  SELECT
    DATE_TRUNC('day', created_at) AS revenue_instance__ds__day
    , DATE_TRUNC('month', created_at) AS revenue_instance__ds__month
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue revenue_src_28000
  GROUP BY
    DATE_TRUNC('day', created_at)
    , DATE_TRUNC('month', created_at)
) subq_13
ON
  (
    subq_13.revenue_instance__ds__day <= subq_15.ds
  ) AND (
    subq_13.revenue_instance__ds__day > subq_15.ds - MAKE_INTERVAL(months => 2)
  )
GROUP BY
  subq_15.ds
  , DATE_TRUNC('month', subq_15.ds)
