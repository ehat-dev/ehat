test_name: test_cumulative_metric_with_multiple_metric_time_dimensions
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative metric queried with multiple metric time dimensions.
sql_engine: ClickHouse
---
SELECT
  mf_time_spine.ds AS metric_time__day
  , toStartOfMonth(mf_time_spine.ds) AS metric_time__month
  , SUM(revenue_by_day_and_month.__revenue) AS trailing_2_months_revenue
FROM ***************************.mf_time_spine
INNER JOIN (
  SELECT
    toStartOfDay(created_at) AS metric_time__day
    , toStartOfMonth(created_at) AS metric_time__month
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    toStartOfDay(created_at)
    , toStartOfMonth(created_at)
) revenue_by_day_and_month
ON
  (
    revenue_by_day_and_month.metric_time__day <= mf_time_spine.ds
  ) AND (
    revenue_by_day_and_month.metric_time__day > addMonths(mf_time_spine.ds, -2)
  )
GROUP BY
  mf_time_spine.ds
  , toStartOfMonth(mf_time_spine.ds)
SETTINGS join_use_nulls = 1
