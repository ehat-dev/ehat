test_name: test_cumulative_metric_no_window_with_time_constraint
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a windowless cumulative metric query with an adjustable time constraint.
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
  GROUP BY
    DATE_TRUNC('day', created_at)
)

SELECT
  filtered_mf_time_spine.metric_time__day AS metric_time__day
  , SUM(revenue_by_day.__revenue) AS revenue_all_time
FROM filtered_mf_time_spine
INNER JOIN
  revenue_by_day
ON
  (
    revenue_by_day.metric_time__day <= filtered_mf_time_spine.metric_time__day
  )
GROUP BY
  filtered_mf_time_spine.metric_time__day
