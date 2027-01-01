test_name: test_grain_to_date_metric_with_non_default_grain
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative grain to date metric queried with non-default grain.
sql_engine: ClickHouse
---
SELECT
  metric_time__month
  , revenue_mtd
FROM (
  SELECT
    metric_time__month
    , FIRST_VALUE(revenue_mtd) OVER (
      PARTITION BY metric_time__month
      ORDER BY metric_time__day
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS revenue_mtd
  FROM (
    SELECT
      subq_17.ds AS metric_time__day
      , toStartOfMonth(subq_17.ds) AS metric_time__month
      , SUM(subq_15.__revenue) AS revenue_mtd
    FROM ***************************.mf_time_spine subq_17
    INNER JOIN (
      SELECT
        toStartOfDay(created_at) AS metric_time__day
        , toStartOfMonth(created_at) AS metric_time__month
        , SUM(revenue) AS __revenue
      FROM ***************************.fct_revenue revenue_src_28000
      GROUP BY
        toStartOfDay(created_at)
        , toStartOfMonth(created_at)
    ) subq_15
    ON
      (
        subq_15.metric_time__day <= subq_17.ds
      ) AND (
        subq_15.metric_time__day >= toStartOfMonth(subq_17.ds)
      )
    GROUP BY
      subq_17.ds
      , toStartOfMonth(subq_17.ds)
  ) subq_22
) subq_23
GROUP BY
  metric_time__month
  , revenue_mtd
SETTINGS join_use_nulls = 1
