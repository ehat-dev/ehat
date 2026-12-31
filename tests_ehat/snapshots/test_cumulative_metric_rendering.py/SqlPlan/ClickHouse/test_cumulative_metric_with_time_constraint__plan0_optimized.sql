test_name: test_cumulative_metric_with_time_constraint
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a cumulative metric query with an adjustable time constraint.

  Not all query inputs with time constraint filters allow us to adjust the time constraint to include the full
  span of input data for a cumulative metric, but when we receive a time constraint filter expression we can
  automatically adjust it should render a query similar to this one.
sql_engine: ClickHouse
---
SELECT
  subq_19.metric_time__day AS metric_time__day
  , SUM(subq_18.__revenue) AS trailing_2_months_revenue
FROM (
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine subq_20
  WHERE ds BETWEEN '2020-01-01' AND '2020-01-01'
) subq_19
INNER JOIN (
  SELECT
    toStartOfDay(created_at) AS metric_time__day
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue revenue_src_28000
  WHERE toStartOfDay(created_at) BETWEEN '2019-11-01' AND '2020-01-01'
  GROUP BY
    toStartOfDay(created_at)
) subq_18
ON
  (
    subq_18.metric_time__day <= subq_19.metric_time__day
  ) AND (
    subq_18.metric_time__day > addMonths(subq_19.metric_time__day, -2)
  )
GROUP BY
  subq_19.metric_time__day
SETTINGS join_use_nulls = 1
