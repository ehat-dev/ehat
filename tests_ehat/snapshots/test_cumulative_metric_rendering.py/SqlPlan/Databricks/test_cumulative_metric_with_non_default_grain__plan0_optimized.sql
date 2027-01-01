test_name: test_cumulative_metric_with_non_default_grain
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative all-time metric queried with non-default grain.
sql_engine: Databricks
---
WITH revenue_by_day_and_week AS (
  -- Read Elements From Semantic Model 'revenue'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', created_at) AS metric_time__day
    , DATE_TRUNC('week', created_at) AS metric_time__week
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    DATE_TRUNC('day', created_at)
    , DATE_TRUNC('week', created_at)
)

, revenue_all_time_by_day_and_week AS (
  -- Join Self Over Time Range
  SELECT
    mf_time_spine.ds AS metric_time__day
    , DATE_TRUNC('week', mf_time_spine.ds) AS metric_time__week
    , SUM(revenue_by_day_and_week.__revenue) AS revenue_all_time
  FROM ***************************.mf_time_spine
  INNER JOIN
    revenue_by_day_and_week
  ON
    (
      revenue_by_day_and_week.metric_time__day <= mf_time_spine.ds
    )
  GROUP BY
    mf_time_spine.ds
    , DATE_TRUNC('week', mf_time_spine.ds)
)

, revenue_all_time_by_week AS (
  -- Window Function for Metric Re-aggregation
  SELECT
    metric_time__week
    , LAST_VALUE(revenue_all_time) OVER (
      PARTITION BY metric_time__week
      ORDER BY metric_time__day
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS revenue_all_time
  FROM revenue_all_time_by_day_and_week
)

SELECT
  metric_time__week
  , revenue_all_time
FROM revenue_all_time_by_week
GROUP BY
  metric_time__week
  , revenue_all_time
