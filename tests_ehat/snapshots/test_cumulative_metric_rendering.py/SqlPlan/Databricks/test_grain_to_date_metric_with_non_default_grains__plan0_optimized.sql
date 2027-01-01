test_name: test_grain_to_date_metric_with_non_default_grains
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative grain to date metric queried with non-default grains.

  Uses agg time dimension instead of metric_time. Excludes default grain.
sql_engine: Databricks
---
WITH revenue_by_quarter_year_and_day AS (
  -- Read Elements From Semantic Model 'revenue'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('quarter', created_at) AS revenue_instance__ds__quarter
    , DATE_TRUNC('year', created_at) AS revenue_instance__ds__year
    , DATE_TRUNC('day', created_at) AS metric_time__day
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    DATE_TRUNC('quarter', created_at)
    , DATE_TRUNC('year', created_at)
    , DATE_TRUNC('day', created_at)
)

, revenue_mtd_by_quarter_year_and_day AS (
  -- Join Self Over Time Range
  SELECT
    DATE_TRUNC('quarter', mf_time_spine.ds) AS revenue_instance__ds__quarter
    , DATE_TRUNC('year', mf_time_spine.ds) AS revenue_instance__ds__year
    , mf_time_spine.ds AS metric_time__day
    , SUM(revenue_by_quarter_year_and_day.__revenue) AS revenue_mtd
  FROM ***************************.mf_time_spine
  INNER JOIN
    revenue_by_quarter_year_and_day
  ON
    (
      revenue_by_quarter_year_and_day.metric_time__day <= mf_time_spine.ds
    ) AND (
      DATE_TRUNC('month', revenue_by_quarter_year_and_day.metric_time__day) = DATE_TRUNC('month', mf_time_spine.ds)
    )
  GROUP BY
    DATE_TRUNC('quarter', mf_time_spine.ds)
    , DATE_TRUNC('year', mf_time_spine.ds)
    , mf_time_spine.ds
)

, revenue_mtd_by_quarter_and_year AS (
  -- Window Function for Metric Re-aggregation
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
