test_name: test_cumulative_metric_no_window_with_time_constraint
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a windowless cumulative metric query with an adjustable time constraint.
sql_engine: ClickHouse
---
SELECT
  subq_12.metric_time__day AS metric_time__day
  , SUM(revenue_src_28000.revenue) AS revenue_all_time
FROM (
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine subq_13
  WHERE ds BETWEEN '2020-01-01' AND '2020-01-01'
) subq_12
INNER JOIN
  ***************************.fct_revenue revenue_src_28000
ON
  (
    toStartOfDay(revenue_src_28000.created_at) <= subq_12.metric_time__day
  )
GROUP BY
  subq_12.metric_time__day
SETTINGS join_use_nulls = 1
