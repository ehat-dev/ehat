test_name: test_all_time_metric_by_entity
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests that each day is joined to the running total of each user, instead of to all earlier days.
sql_engine: BigQuery
---
-- Join Self Over Time Range
SELECT
  mf_time_spine.ds AS metric_time__day
  , revenue_by_day_and_user.user AS user
  , SUM(revenue_by_day_and_user.__revenue) AS revenue_all_time
FROM ***************************.mf_time_spine
INNER JOIN (
  -- Read Elements From Semantic Model 'revenue'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(created_at, day) AS metric_time__day
    , user_id AS user
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    metric_time__day
    , user
) revenue_by_day_and_user
ON
  (
    revenue_by_day_and_user.metric_time__day <= mf_time_spine.ds
  )
GROUP BY
  metric_time__day
  , user
