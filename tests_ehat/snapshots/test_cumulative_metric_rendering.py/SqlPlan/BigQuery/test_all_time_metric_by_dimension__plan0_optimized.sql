test_name: test_all_time_metric_by_dimension
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests the same for a dimension. BigQuery can't partition by a FLOAT64, so it still joins all earlier days.
sql_engine: BigQuery
---
-- Join Self Over Time Range
SELECT
  mf_time_spine.ds AS metric_time__day
  , revenue_by_day_and_home_state_latest.user__home_state_latest AS user__home_state_latest
  , SUM(revenue_by_day_and_home_state_latest.__revenue) AS revenue_all_time
FROM ***************************.mf_time_spine
INNER JOIN (
  SELECT
    TIMESTAMP_TRUNC(fct_revenue.created_at, day) AS metric_time__day
    , dim_users_latest.home_state_latest AS user__home_state_latest
    , SUM(fct_revenue.revenue) AS __revenue
  FROM ***************************.fct_revenue
  LEFT OUTER JOIN
    ***************************.dim_users_latest
  ON
    fct_revenue.user_id = dim_users_latest.user_id
  GROUP BY
    metric_time__day
    , user__home_state_latest
) revenue_by_day_and_home_state_latest
ON
  (
    revenue_by_day_and_home_state_latest.metric_time__day <= mf_time_spine.ds
  )
GROUP BY
  metric_time__day
  , user__home_state_latest
