test_name: test_cumulative_metric_with_time_constraint
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a cumulative metric query with an adjustable time constraint.

  Not all query inputs with time constraint filters allow us to adjust the time constraint to include the full
  span of input data for a cumulative metric, but when we receive a time constraint filter expression we can
  automatically adjust it should render a query similar to this one.
sql_engine: Databricks
---
WITH filtered_mf_time_spine AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
  WHERE ds BETWEEN '2020-01-01' AND '2020-01-01'
)

, revenue_by_day AS (
  -- Read Elements From Semantic Model 'revenue'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', created_at) AS metric_time__day
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  WHERE created_at >= CAST('2019-11-01' AS TIMESTAMP) AND created_at < CAST('2020-01-02' AS TIMESTAMP)
  GROUP BY
    DATE_TRUNC('day', created_at)
)

SELECT
  filtered_mf_time_spine.metric_time__day AS metric_time__day
  , SUM(revenue_by_day.__revenue) AS trailing_2_months_revenue
FROM filtered_mf_time_spine
INNER JOIN
  revenue_by_day
ON
  (
    revenue_by_day.metric_time__day <= filtered_mf_time_spine.metric_time__day
  ) AND (
    revenue_by_day.metric_time__day > DATEADD(month, -2, filtered_mf_time_spine.metric_time__day)
  )
GROUP BY
  filtered_mf_time_spine.metric_time__day
