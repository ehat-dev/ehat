test_name: test_cumulative_metric_with_multiple_metric_time_dimensions
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative metric queried with multiple metric time dimensions.
sql_engine: BigQuery
---
-- Join Self Over Time Range
SELECT
  mf_time_spine.ds AS metric_time__day
  , TIMESTAMP_TRUNC(mf_time_spine.ds, month) AS metric_time__month
  , SUM(revenue_by_day_and_month.__revenue) AS trailing_2_months_revenue
FROM ***************************.mf_time_spine
INNER JOIN (
  -- Read Elements From Semantic Model 'revenue'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(created_at, day) AS metric_time__day
    , TIMESTAMP_TRUNC(created_at, month) AS metric_time__month
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    metric_time__day
    , metric_time__month
) revenue_by_day_and_month
ON
  (
    revenue_by_day_and_month.metric_time__day <= mf_time_spine.ds
  ) AND (
    revenue_by_day_and_month.metric_time__day > DATE_SUB(CAST(mf_time_spine.ds AS DATETIME), INTERVAL 2 month)
  )
GROUP BY
  metric_time__day
  , metric_time__month
