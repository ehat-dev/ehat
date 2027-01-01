test_name: test_grain_to_date_metric_with_non_default_grain
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative grain to date metric queried with non-default grain.
sql_engine: BigQuery
---
WITH revenue_by_day_and_month AS (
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
)

, revenue_mtd_by_day_and_month AS (
  -- Join Self Over Time Range
  SELECT
    mf_time_spine.ds AS metric_time__day
    , TIMESTAMP_TRUNC(mf_time_spine.ds, month) AS metric_time__month
    , SUM(revenue_by_day_and_month.__revenue) AS revenue_mtd
  FROM ***************************.mf_time_spine
  INNER JOIN
    revenue_by_day_and_month
  ON
    (
      revenue_by_day_and_month.metric_time__day <= mf_time_spine.ds
    ) AND (
      TIMESTAMP_TRUNC(revenue_by_day_and_month.metric_time__day, month) = TIMESTAMP_TRUNC(mf_time_spine.ds, month)
    )
  GROUP BY
    metric_time__day
    , metric_time__month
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
