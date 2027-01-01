test_name: test_cumulative_metric_with_non_default_grain
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative all-time metric queried with non-default grain.
sql_engine: ClickHouse
---
WITH revenue_by_day_and_week AS (
  SELECT
    toStartOfDay(created_at) AS metric_time__day
    , toStartOfWeek(created_at, 1) AS metric_time__week
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    toStartOfDay(created_at)
    , toStartOfWeek(created_at, 1)
)

, revenue_all_time_by_day_and_week AS (
  SELECT
    mf_time_spine.ds AS metric_time__day
    , toStartOfWeek(mf_time_spine.ds, 1) AS metric_time__week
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
    , toStartOfWeek(mf_time_spine.ds, 1)
)

, revenue_all_time_by_week AS (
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
SETTINGS join_use_nulls = 1
