test_name: test_derived_cumulative_metric_with_non_default_grains
test_filename: test_cumulative_metric_rendering.py
docstring:
  Test querying a derived metric with a cumulative input metric using non-default grains.
sql_engine: Postgres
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

, revenue_by_day_and_week_2 AS (
  -- Join Self Over Time Range
  SELECT
    mf_time_spine.ds AS metric_time__day
    , DATE_TRUNC('week', mf_time_spine.ds) AS metric_time__week
    , SUM(revenue_by_day_and_week.__revenue) AS __revenue
  FROM ***************************.mf_time_spine
  INNER JOIN
    revenue_by_day_and_week
  ON
    (
      revenue_by_day_and_week.metric_time__day <= mf_time_spine.ds
    ) AND (
      revenue_by_day_and_week.metric_time__day > mf_time_spine.ds - MAKE_INTERVAL(months => 2)
    )
  GROUP BY
    mf_time_spine.ds
    , DATE_TRUNC('week', mf_time_spine.ds)
)

, t2mr_by_week AS (
  -- Window Function for Metric Re-aggregation
  SELECT
    metric_time__week
    , AVG(__revenue) OVER (PARTITION BY metric_time__week) AS t2mr
  FROM revenue_by_day_and_week_2
)

, distinct_t2mr_by_week AS (
  -- Re-aggregate Metric via Group By
  SELECT
    metric_time__week
    , t2mr
  FROM t2mr_by_week
  GROUP BY
    metric_time__week
    , t2mr
)

SELECT
  metric_time__week
  , t2mr - 10 AS trailing_2_months_revenue_sub_10
FROM distinct_t2mr_by_week
