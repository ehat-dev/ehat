test_name: test_cumulative_metric_with_multiple_metric_time_dimensions
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative metric queried with multiple metric time dimensions.
sql_engine: ClickHouse
---
SELECT
  subq_15.ds AS metric_time__day
  , toStartOfMonth(subq_15.ds) AS metric_time__month
  , SUM(subq_13.__revenue) AS trailing_2_months_revenue
FROM ***************************.mf_time_spine subq_15
INNER JOIN (
  SELECT
    toStartOfDay(created_at) AS metric_time__day
    , toStartOfMonth(created_at) AS metric_time__month
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue revenue_src_28000
  GROUP BY
    toStartOfDay(created_at)
    , toStartOfMonth(created_at)
) subq_13
ON
  (
    subq_13.metric_time__day <= subq_15.ds
  ) AND (
    subq_13.metric_time__day > addMonths(subq_15.ds, -2)
  )
GROUP BY
  subq_15.ds
  , toStartOfMonth(subq_15.ds)
SETTINGS join_use_nulls = 1
