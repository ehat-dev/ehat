test_name: test_cumulative_metric_with_multiple_agg_time_dimensions
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative metric queried with multiple agg time dimensions.
sql_engine: BigQuery
---
-- Join Self Over Time Range
SELECT
  mf_time_spine.ds AS revenue_instance__ds__day
  , TIMESTAMP_TRUNC(mf_time_spine.ds, month) AS revenue_instance__ds__month
  , SUM(revenue_by_day_and_month.__revenue) AS trailing_2_months_revenue
FROM ***************************.mf_time_spine
INNER JOIN (
  -- Read Elements From Semantic Model 'revenue'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(created_at, day) AS revenue_instance__ds__day
    , TIMESTAMP_TRUNC(created_at, month) AS revenue_instance__ds__month
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    revenue_instance__ds__day
    , revenue_instance__ds__month
) revenue_by_day_and_month
ON
  (
    revenue_by_day_and_month.revenue_instance__ds__day <= mf_time_spine.ds
  ) AND (
    revenue_by_day_and_month.revenue_instance__ds__day > DATE_SUB(CAST(mf_time_spine.ds AS DATETIME), INTERVAL 2 month)
  )
GROUP BY
  revenue_instance__ds__day
  , revenue_instance__ds__month
