test_name: test_window_metric_with_non_default_grain
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative window metric queried with non-default grain.
sql_engine: ClickHouse
---
SELECT
  metric_time__year
  , trailing_2_months_revenue
FROM (
  SELECT
    metric_time__year
    , AVG(__revenue) OVER (PARTITION BY metric_time__year) AS trailing_2_months_revenue
  FROM (
    SELECT
      subq_17.ds AS metric_time__day
      , toStartOfYear(subq_17.ds) AS metric_time__year
      , SUM(subq_15.__revenue) AS __revenue
    FROM ***************************.mf_time_spine subq_17
    INNER JOIN (
      SELECT
        toStartOfDay(created_at) AS metric_time__day
        , toStartOfYear(created_at) AS metric_time__year
        , SUM(revenue) AS __revenue
      FROM ***************************.fct_revenue revenue_src_28000
      GROUP BY
        toStartOfDay(created_at)
        , toStartOfYear(created_at)
    ) subq_15
    ON
      (
        subq_15.metric_time__day <= subq_17.ds
      ) AND (
        subq_15.metric_time__day > addMonths(subq_17.ds, -2)
      )
    GROUP BY
      subq_17.ds
      , toStartOfYear(subq_17.ds)
  ) subq_20
) subq_23
GROUP BY
  metric_time__year
  , trailing_2_months_revenue
SETTINGS join_use_nulls = 1
