test_name: test_cumulative_metric_with_non_default_grain
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative all-time metric queried with non-default grain.
sql_engine: ClickHouse
---
SELECT
  metric_time__week
  , revenue_all_time
FROM (
  SELECT
    metric_time__week
    , LAST_VALUE(revenue_all_time) OVER (
      PARTITION BY metric_time__week
      ORDER BY metric_time__day
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS revenue_all_time
  FROM (
    SELECT
      subq_17.ds AS metric_time__day
      , toStartOfWeek(subq_17.ds, 1) AS metric_time__week
      , SUM(subq_15.__revenue) AS revenue_all_time
    FROM ***************************.mf_time_spine subq_17
    INNER JOIN (
      SELECT
        toStartOfDay(created_at) AS metric_time__day
        , toStartOfWeek(created_at, 1) AS metric_time__week
        , SUM(revenue) AS __revenue
      FROM ***************************.fct_revenue revenue_src_28000
      GROUP BY
        toStartOfDay(created_at)
        , toStartOfWeek(created_at, 1)
    ) subq_15
    ON
      (subq_15.metric_time__day <= subq_17.ds)
    GROUP BY
      subq_17.ds
      , toStartOfWeek(subq_17.ds, 1)
  ) subq_22
) subq_23
GROUP BY
  metric_time__week
  , revenue_all_time
SETTINGS join_use_nulls = 1
