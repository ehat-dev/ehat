test_name: test_derived_cumulative_metric_with_non_default_grains
test_filename: test_cumulative_metric_rendering.py
docstring:
  Test querying a derived metric with a cumulative input metric using non-default grains.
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

, revenue_by_day_and_week_2 AS (
  SELECT
    mf_time_spine.ds AS metric_time__day
    , toStartOfWeek(mf_time_spine.ds, 1) AS metric_time__week
    , SUM(revenue_by_day_and_week.__revenue) AS __revenue
  FROM ***************************.mf_time_spine
  INNER JOIN
    revenue_by_day_and_week
  ON
    (
      revenue_by_day_and_week.metric_time__day <= mf_time_spine.ds
    ) AND (
      revenue_by_day_and_week.metric_time__day > addMonths(mf_time_spine.ds, -2)
    )
  GROUP BY
    mf_time_spine.ds
    , toStartOfWeek(mf_time_spine.ds, 1)
)

, t2mr_by_week AS (
  SELECT
    metric_time__week
    , AVG(__revenue) OVER (PARTITION BY metric_time__week) AS t2mr
  FROM revenue_by_day_and_week_2
)

, distinct_t2mr_by_week AS (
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
SETTINGS join_use_nulls = 1
