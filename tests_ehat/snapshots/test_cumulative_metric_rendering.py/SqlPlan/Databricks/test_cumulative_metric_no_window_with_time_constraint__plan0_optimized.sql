test_name: test_cumulative_metric_no_window_with_time_constraint
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a windowless cumulative metric query with an adjustable time constraint.
sql_engine: Databricks
---
-- Join Self Over Time Range
-- Select: ['__revenue', 'metric_time__day']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  subq_14.metric_time__day AS metric_time__day
  , SUM(subq_13.__revenue) AS revenue_all_time
FROM (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine subq_15
  WHERE ds BETWEEN '2020-01-01' AND '2020-01-01'
) subq_14
INNER JOIN (
  -- Read Elements From Semantic Model 'revenue'
  -- Metric Time Dimension 'ds'
  -- Select: ['__revenue', 'metric_time__day']
  -- Aggregate Inputs for Simple Metrics
  SELECT
    DATE_TRUNC('day', created_at) AS metric_time__day
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue revenue_src_28000
  GROUP BY
    DATE_TRUNC('day', created_at)
) subq_13
ON
  (subq_13.metric_time__day <= subq_14.metric_time__day)
GROUP BY
  subq_14.metric_time__day
