test_name: test_window_metric_with_non_default_grain
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative window metric queried with non-default grain.
sql_engine: BigQuery
---
WITH revenue_by_day_and_year AS (
  -- Read Elements From Semantic Model 'revenue'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(created_at, day) AS metric_time__day
    , TIMESTAMP_TRUNC(created_at, year) AS metric_time__year
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    metric_time__day
    , metric_time__year
)

, revenue_by_day_and_year_2 AS (
  -- Join Self Over Time Range
  SELECT
    mf_time_spine.ds AS metric_time__day
    , TIMESTAMP_TRUNC(mf_time_spine.ds, year) AS metric_time__year
    , SUM(revenue_by_day_and_year.__revenue) AS __revenue
  FROM ***************************.mf_time_spine
  INNER JOIN
    revenue_by_day_and_year
  ON
    (
      revenue_by_day_and_year.metric_time__day <= mf_time_spine.ds
    ) AND (
      revenue_by_day_and_year.metric_time__day > DATE_SUB(CAST(mf_time_spine.ds AS DATETIME), INTERVAL 2 month)
    )
  GROUP BY
    metric_time__day
    , metric_time__year
)

, trailing_2_months_revenue_by_year AS (
  -- Window Function for Metric Re-aggregation
  SELECT
    metric_time__year
    , AVG(__revenue) OVER (PARTITION BY metric_time__year) AS trailing_2_months_revenue
  FROM revenue_by_day_and_year_2
)

SELECT
  metric_time__year
  , trailing_2_months_revenue
FROM trailing_2_months_revenue_by_year
GROUP BY
  metric_time__year
  , trailing_2_months_revenue
