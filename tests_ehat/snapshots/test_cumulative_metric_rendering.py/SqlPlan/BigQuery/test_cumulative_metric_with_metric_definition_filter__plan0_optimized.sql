test_name: test_cumulative_metric_with_metric_definition_filter
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a cumulative metric that has a filter defined in the YAML metric definition.
sql_engine: BigQuery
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
  -- Constrain Output with WHERE
  -- Select: ['__revenue', 'metric_time__day']
  -- Aggregate Inputs for Simple Metrics
  SELECT
    metric_time__day
    , SUM(revenue) AS __revenue
  FROM (
    -- Join Standard Outputs
    -- Select: ['__revenue', 'user__home_state_latest', 'metric_time__day']
    SELECT
      TIMESTAMP_TRUNC(revenue_src_28000.created_at, day) AS metric_time__day
      , users_latest_src_28000.home_state_latest AS user__home_state_latest
      , revenue_src_28000.revenue AS revenue
    FROM ***************************.fct_revenue revenue_src_28000
    LEFT OUTER JOIN
      ***************************.dim_users_latest users_latest_src_28000
    ON
      revenue_src_28000.user_id = users_latest_src_28000.user_id
  ) subq_22
  WHERE user__home_state_latest = 'CA'
  GROUP BY
    metric_time__day
) subq_25
ON
  (
    subq_25.metric_time__day <= subq_27.ds
  ) AND (
    subq_25.metric_time__day > DATE_SUB(CAST(subq_27.ds AS DATETIME), INTERVAL 2 month)
  )
GROUP BY
  metric_time__day
