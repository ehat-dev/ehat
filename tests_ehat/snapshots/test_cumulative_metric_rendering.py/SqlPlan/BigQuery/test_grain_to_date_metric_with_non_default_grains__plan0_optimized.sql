test_name: test_grain_to_date_metric_with_non_default_grains
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative grain to date metric queried with non-default grains.

  Uses agg time dimension instead of metric_time. Excludes default grain.
sql_engine: BigQuery
---
WITH revenue_by_quarter_year_and_day AS (
  -- Read Elements From Semantic Model 'revenue'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(created_at, quarter) AS revenue_instance__ds__quarter
    , TIMESTAMP_TRUNC(created_at, year) AS revenue_instance__ds__year
    , TIMESTAMP_TRUNC(created_at, day) AS metric_time__day
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    revenue_instance__ds__quarter
    , revenue_instance__ds__year
    , metric_time__day
)

, revenue_mtd_by_quarter_year_and_day AS (
  -- Join Self Over Time Range
  SELECT
    TIMESTAMP_TRUNC(mf_time_spine.ds, quarter) AS revenue_instance__ds__quarter
    , TIMESTAMP_TRUNC(mf_time_spine.ds, year) AS revenue_instance__ds__year
    , mf_time_spine.ds AS metric_time__day
    , SUM(revenue_by_quarter_year_and_day.__revenue) AS revenue_mtd
  FROM ***************************.mf_time_spine
  INNER JOIN
    revenue_by_quarter_year_and_day
  ON
    (
      revenue_by_quarter_year_and_day.metric_time__day <= mf_time_spine.ds
    ) AND (
      TIMESTAMP_TRUNC(revenue_by_quarter_year_and_day.metric_time__day, month) = TIMESTAMP_TRUNC(mf_time_spine.ds, month)
    )
  GROUP BY
    revenue_instance__ds__quarter
    , revenue_instance__ds__year
    , metric_time__day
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
