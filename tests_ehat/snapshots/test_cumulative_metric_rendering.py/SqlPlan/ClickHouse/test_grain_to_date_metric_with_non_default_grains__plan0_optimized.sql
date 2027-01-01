test_name: test_grain_to_date_metric_with_non_default_grains
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative grain to date metric queried with non-default grains.

  Uses agg time dimension instead of metric_time. Excludes default grain.
sql_engine: ClickHouse
---
SELECT
  revenue_instance__ds__quarter
  , revenue_instance__ds__year
  , revenue_mtd
FROM (
  SELECT
    revenue_instance__ds__quarter
    , revenue_instance__ds__year
    , FIRST_VALUE(revenue_mtd) OVER (
      PARTITION BY
        revenue_instance__ds__quarter
        , revenue_instance__ds__year
      ORDER BY metric_time__day
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS revenue_mtd
  FROM (
    SELECT
      toStartOfQuarter(subq_17.ds) AS revenue_instance__ds__quarter
      , toStartOfYear(subq_17.ds) AS revenue_instance__ds__year
      , subq_17.ds AS metric_time__day
      , SUM(subq_15.__revenue) AS revenue_mtd
    FROM ***************************.mf_time_spine subq_17
    INNER JOIN (
      SELECT
        toStartOfQuarter(created_at) AS revenue_instance__ds__quarter
        , toStartOfYear(created_at) AS revenue_instance__ds__year
        , toStartOfDay(created_at) AS metric_time__day
        , SUM(revenue) AS __revenue
      FROM ***************************.fct_revenue revenue_src_28000
      GROUP BY
        toStartOfQuarter(created_at)
        , toStartOfYear(created_at)
        , toStartOfDay(created_at)
    ) subq_15
    ON
      (
        subq_15.metric_time__day <= subq_17.ds
      ) AND (
        subq_15.metric_time__day >= toStartOfMonth(subq_17.ds)
      )
    GROUP BY
      toStartOfQuarter(subq_17.ds)
      , toStartOfYear(subq_17.ds)
      , subq_17.ds
  ) subq_22
) subq_23
GROUP BY
  revenue_instance__ds__quarter
  , revenue_instance__ds__year
  , revenue_mtd
SETTINGS join_use_nulls = 1
