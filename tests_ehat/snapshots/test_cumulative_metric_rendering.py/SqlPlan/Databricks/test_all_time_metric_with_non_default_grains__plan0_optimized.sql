test_name: test_all_time_metric_with_non_default_grains
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative all-time metric queried with non-default grains.

  Uses only metric_time. Excludes default grain.
sql_engine: Databricks
---
WITH revenue_by_day_week_and_quarter AS (
  -- Read Elements From Semantic Model 'revenue'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', created_at) AS metric_time__day
    , DATE_TRUNC('week', created_at) AS metric_time__week
    , DATE_TRUNC('quarter', created_at) AS metric_time__quarter
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    DATE_TRUNC('day', created_at)
    , DATE_TRUNC('week', created_at)
    , DATE_TRUNC('quarter', created_at)
)

, revenue_all_time_by_day_week_and_quarter AS (
  -- Join Self Over Time Range
  SELECT
    mf_time_spine.ds AS metric_time__day
    , DATE_TRUNC('week', mf_time_spine.ds) AS metric_time__week
    , DATE_TRUNC('quarter', mf_time_spine.ds) AS metric_time__quarter
    , SUM(revenue_by_day_week_and_quarter.__revenue) AS revenue_all_time
  FROM ***************************.mf_time_spine
  INNER JOIN
    revenue_by_day_week_and_quarter
  ON
    (
      revenue_by_day_week_and_quarter.metric_time__day <= mf_time_spine.ds
    )
  GROUP BY
    mf_time_spine.ds
    , DATE_TRUNC('week', mf_time_spine.ds)
    , DATE_TRUNC('quarter', mf_time_spine.ds)
)

, revenue_all_time_by_week_and_quarter AS (
  -- Window Function for Metric Re-aggregation
  SELECT
    metric_time__week
    , metric_time__quarter
    , LAST_VALUE(revenue_all_time) OVER (
      PARTITION BY
        metric_time__week
        , metric_time__quarter
      ORDER BY metric_time__day
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS revenue_all_time
  FROM revenue_all_time_by_day_week_and_quarter
)

SELECT
  metric_time__week
  , metric_time__quarter
  , revenue_all_time
FROM revenue_all_time_by_week_and_quarter
GROUP BY
  metric_time__week
  , metric_time__quarter
  , revenue_all_time
