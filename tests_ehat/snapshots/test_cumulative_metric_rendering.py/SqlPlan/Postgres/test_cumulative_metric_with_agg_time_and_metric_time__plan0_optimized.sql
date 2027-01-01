test_name: test_cumulative_metric_with_agg_time_and_metric_time
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative metric queried with one agg time dimension and one metric time dimension.
sql_engine: Postgres
---
-- Join Self Over Time Range
SELECT
  DATE_TRUNC('month', mf_time_spine.ds) AS revenue_instance__ds__month
  , mf_time_spine.ds AS metric_time__day
  , SUM(revenue_by_month_and_day.__revenue) AS trailing_2_months_revenue
FROM ***************************.mf_time_spine
INNER JOIN (
  -- Read Elements From Semantic Model 'revenue'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('month', created_at) AS revenue_instance__ds__month
    , DATE_TRUNC('day', created_at) AS metric_time__day
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    DATE_TRUNC('month', created_at)
    , DATE_TRUNC('day', created_at)
) revenue_by_month_and_day
ON
  (
    revenue_by_month_and_day.metric_time__day <= mf_time_spine.ds
  ) AND (
    revenue_by_month_and_day.metric_time__day > mf_time_spine.ds - MAKE_INTERVAL(months => 2)
  )
GROUP BY
  DATE_TRUNC('month', mf_time_spine.ds)
  , mf_time_spine.ds
