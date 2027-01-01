test_name: test_cumulative_metric_with_multiple_agg_time_dimensions
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative metric queried with multiple agg time dimensions.
sql_engine: ClickHouse
---
SELECT
  subq_15.ds AS revenue_instance__ds__day
  , toStartOfMonth(subq_15.ds) AS revenue_instance__ds__month
  , SUM(subq_13.__revenue) AS trailing_2_months_revenue
FROM ***************************.mf_time_spine subq_15
INNER JOIN (
  SELECT
    toStartOfDay(created_at) AS revenue_instance__ds__day
    , toStartOfMonth(created_at) AS revenue_instance__ds__month
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue revenue_src_28000
  GROUP BY
    toStartOfDay(created_at)
    , toStartOfMonth(created_at)
) subq_13
ON
  (
    subq_13.revenue_instance__ds__day <= subq_15.ds
  ) AND (
    subq_13.revenue_instance__ds__day > addMonths(subq_15.ds, -2)
  )
GROUP BY
  subq_15.ds
  , toStartOfMonth(subq_15.ds)
SETTINGS join_use_nulls = 1
