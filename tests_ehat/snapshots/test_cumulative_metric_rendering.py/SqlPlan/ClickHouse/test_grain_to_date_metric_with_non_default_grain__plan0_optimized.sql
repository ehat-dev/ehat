test_name: test_grain_to_date_metric_with_non_default_grain
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative grain to date metric queried with non-default grain.
sql_engine: ClickHouse
---
WITH revenue_by_day_and_month AS (
  SELECT
    toStartOfDay(created_at) AS metric_time__day
    , toStartOfMonth(created_at) AS metric_time__month
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    toStartOfDay(created_at)
    , toStartOfMonth(created_at)
)

, revenue_mtd_by_day_and_month AS (
  SELECT
    mf_time_spine.ds AS metric_time__day
    , toStartOfMonth(mf_time_spine.ds) AS metric_time__month
    , SUM(revenue_by_day_and_month.__revenue) AS revenue_mtd
  FROM ***************************.mf_time_spine
  INNER JOIN
    revenue_by_day_and_month
  ON
    (
      revenue_by_day_and_month.metric_time__day <= mf_time_spine.ds
    ) AND (
      toStartOfMonth(revenue_by_day_and_month.metric_time__day) = toStartOfMonth(mf_time_spine.ds)
    )
  GROUP BY
    mf_time_spine.ds
    , toStartOfMonth(mf_time_spine.ds)
)

, revenue_mtd_by_month AS (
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
SETTINGS join_use_nulls = 1
