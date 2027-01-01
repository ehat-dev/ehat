test_name: test_derived_cumulative_metric_with_non_default_grains
test_filename: test_cumulative_metric_rendering.py
docstring:
  Test querying a derived metric with a cumulative input metric using non-default grains.
sql_engine: ClickHouse
---
SELECT
  metric_time__week
  , t2mr - 10 AS trailing_2_months_revenue_sub_10
FROM (
  SELECT
    metric_time__week
    , t2mr
  FROM (
    SELECT
      metric_time__week
      , AVG(__revenue) OVER (PARTITION BY metric_time__week) AS t2mr
    FROM (
      SELECT
        subq_18.ds AS metric_time__day
        , toStartOfWeek(subq_18.ds, 1) AS metric_time__week
        , SUM(subq_16.__revenue) AS __revenue
      FROM ***************************.mf_time_spine subq_18
      INNER JOIN (
        SELECT
          toStartOfDay(created_at) AS metric_time__day
          , toStartOfWeek(created_at, 1) AS metric_time__week
          , SUM(revenue) AS __revenue
        FROM ***************************.fct_revenue revenue_src_28000
        GROUP BY
          toStartOfDay(created_at)
          , toStartOfWeek(created_at, 1)
      ) subq_16
      ON
        (
          subq_16.metric_time__day <= subq_18.ds
        ) AND (
          subq_16.metric_time__day > addMonths(subq_18.ds, -2)
        )
      GROUP BY
        subq_18.ds
        , toStartOfWeek(subq_18.ds, 1)
    ) subq_21
  ) subq_24
  GROUP BY
    metric_time__week
    , t2mr
) subq_25
SETTINGS join_use_nulls = 1
