test_name: test_window_metric_with_non_default_grain
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative window metric queried with non-default grain.
sql_engine: ClickHouse
---
WITH revenue_by_day_and_year AS (
  SELECT
    toStartOfDay(created_at) AS metric_time__day
    , toStartOfYear(created_at) AS metric_time__year
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    toStartOfDay(created_at)
    , toStartOfYear(created_at)
)

, revenue_by_day_and_year_2 AS (
  SELECT
    mf_time_spine.ds AS metric_time__day
    , toStartOfYear(mf_time_spine.ds) AS metric_time__year
    , SUM(revenue_by_day_and_year.__revenue) AS __revenue
  FROM ***************************.mf_time_spine
  INNER JOIN
    revenue_by_day_and_year
  ON
    (
      revenue_by_day_and_year.metric_time__day <= mf_time_spine.ds
    ) AND (
      revenue_by_day_and_year.metric_time__day > addMonths(mf_time_spine.ds, -2)
    )
  GROUP BY
    mf_time_spine.ds
    , toStartOfYear(mf_time_spine.ds)
)

, trailing_2_months_revenue_by_year AS (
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
SETTINGS join_use_nulls = 1
