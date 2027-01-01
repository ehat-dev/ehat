test_name: test_grain_to_date_metric_with_non_default_grain
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative grain to date metric queried with non-default grain.
sql_engine: Databricks
---
WITH revenue_by_day_and_month AS (
  -- Read Elements From Semantic Model 'revenue'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', created_at) AS metric_time__day
    , DATE_TRUNC('month', created_at) AS metric_time__month
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    DATE_TRUNC('day', created_at)
    , DATE_TRUNC('month', created_at)
)

, revenue_mtd_by_day_and_month AS (
  -- Join Self Over Time Range
  SELECT
    mf_time_spine.ds AS metric_time__day
    , DATE_TRUNC('month', mf_time_spine.ds) AS metric_time__month
    , SUM(revenue_by_day_and_month.__revenue) AS revenue_mtd
  FROM ***************************.mf_time_spine
  INNER JOIN
    revenue_by_day_and_month
  ON
    (
      revenue_by_day_and_month.metric_time__day <= mf_time_spine.ds
    ) AND (
      DATE_TRUNC('month', revenue_by_day_and_month.metric_time__day) = DATE_TRUNC('month', mf_time_spine.ds)
    )
  GROUP BY
    mf_time_spine.ds
    , DATE_TRUNC('month', mf_time_spine.ds)
)

, revenue_mtd_by_month AS (
  -- Window Function for Metric Re-aggregation
  SELECT
    metric_time__month
    , FIRST_VALUE(revenue_mtd) OVER (
      PARTITION BY metric_time__month
      ORDER BY metric_time__day
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS revenue_mtd
  FROM revenue_mtd_by_day_and_month
)

SELECT
  metric_time__month
  , revenue_mtd
FROM revenue_mtd_by_month
GROUP BY
  metric_time__month
  , revenue_mtd
