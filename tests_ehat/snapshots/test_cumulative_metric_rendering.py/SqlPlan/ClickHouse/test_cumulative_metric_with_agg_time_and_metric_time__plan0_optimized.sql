test_name: test_cumulative_metric_with_agg_time_and_metric_time
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative metric queried with one agg time dimension and one metric time dimension.
sql_engine: ClickHouse
---
SELECT
  toStartOfMonth(mf_time_spine.ds) AS revenue_instance__ds__month
  , mf_time_spine.ds AS metric_time__day
  , SUM(revenue_by_month_and_day.__revenue) AS trailing_2_months_revenue
FROM ***************************.mf_time_spine
INNER JOIN (
  SELECT
    toStartOfMonth(created_at) AS revenue_instance__ds__month
    , toStartOfDay(created_at) AS metric_time__day
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    toStartOfMonth(created_at)
    , toStartOfDay(created_at)
) revenue_by_month_and_day
ON
  (
    revenue_by_month_and_day.metric_time__day <= mf_time_spine.ds
  ) AND (
    revenue_by_month_and_day.metric_time__day > addMonths(mf_time_spine.ds, -2)
  )
GROUP BY
  toStartOfMonth(mf_time_spine.ds)
  , mf_time_spine.ds
SETTINGS join_use_nulls = 1
