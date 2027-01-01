test_name: test_grain_to_date_metric_with_non_default_grains
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative grain to date metric queried with non-default grains.

  Uses agg time dimension instead of metric_time. Excludes default grain.
sql_engine: ClickHouse
---
WITH revenue_by_quarter_year_and_day AS (
  SELECT
    toStartOfQuarter(created_at) AS revenue_instance__ds__quarter
    , toStartOfYear(created_at) AS revenue_instance__ds__year
    , toStartOfDay(created_at) AS metric_time__day
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    toStartOfQuarter(created_at)
    , toStartOfYear(created_at)
    , toStartOfDay(created_at)
)

, revenue_mtd_by_quarter_year_and_day AS (
  SELECT
    toStartOfQuarter(mf_time_spine.ds) AS revenue_instance__ds__quarter
    , toStartOfYear(mf_time_spine.ds) AS revenue_instance__ds__year
    , mf_time_spine.ds AS metric_time__day
    , SUM(revenue_by_quarter_year_and_day.__revenue) AS revenue_mtd
  FROM ***************************.mf_time_spine
  INNER JOIN
    revenue_by_quarter_year_and_day
  ON
    (
      revenue_by_quarter_year_and_day.metric_time__day <= mf_time_spine.ds
    ) AND (
      toStartOfMonth(revenue_by_quarter_year_and_day.metric_time__day) = toStartOfMonth(mf_time_spine.ds)
    )
  GROUP BY
    toStartOfQuarter(mf_time_spine.ds)
    , toStartOfYear(mf_time_spine.ds)
    , mf_time_spine.ds
)

, revenue_mtd_by_quarter_and_year AS (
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
  FROM revenue_mtd_by_quarter_year_and_day
)

SELECT
  revenue_instance__ds__quarter
  , revenue_instance__ds__year
  , revenue_mtd
FROM revenue_mtd_by_quarter_and_year
GROUP BY
  revenue_instance__ds__quarter
  , revenue_instance__ds__year
  , revenue_mtd
SETTINGS join_use_nulls = 1
