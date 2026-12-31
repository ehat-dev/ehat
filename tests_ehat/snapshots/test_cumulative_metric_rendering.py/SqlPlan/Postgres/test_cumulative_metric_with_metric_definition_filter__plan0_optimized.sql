test_name: test_cumulative_metric_with_metric_definition_filter
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a cumulative metric that has a filter defined in the YAML metric definition.
sql_engine: Postgres
---
-- Join Self Over Time Range
-- Select: ['__revenue', 'metric_time__day']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  subq_27.ds AS metric_time__day
  , SUM(subq_25.__revenue) AS trailing_2_months_revenue_with_filter
FROM ***************************.mf_time_spine subq_27
INNER JOIN (
  -- Join Standard Outputs
  -- Select: ['__revenue', 'user__home_state_latest', 'metric_time__day']
  -- Constrain Output with WHERE
  -- Select: ['__revenue', 'metric_time__day']
  -- Aggregate Inputs for Simple Metrics
  SELECT
    DATE_TRUNC('day', revenue_src_28000.created_at) AS metric_time__day
    , SUM(revenue_src_28000.revenue) AS __revenue
  FROM ***************************.fct_revenue revenue_src_28000
  LEFT OUTER JOIN
    ***************************.dim_users_latest users_latest_src_28000
  ON
    revenue_src_28000.user_id = users_latest_src_28000.user_id
  WHERE users_latest_src_28000.home_state_latest = 'CA'
  GROUP BY
    DATE_TRUNC('day', revenue_src_28000.created_at)
) subq_25
ON
  (
    subq_25.metric_time__day <= subq_27.ds
  ) AND (
    subq_25.metric_time__day > subq_27.ds - MAKE_INTERVAL(months => 2)
  )
GROUP BY
  subq_27.ds
