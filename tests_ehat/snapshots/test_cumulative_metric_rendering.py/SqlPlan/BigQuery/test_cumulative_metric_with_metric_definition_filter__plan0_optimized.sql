test_name: test_cumulative_metric_with_metric_definition_filter
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a cumulative metric that has a filter defined in the YAML metric definition.
sql_engine: BigQuery
---
WITH fct_revenue_with_dim_users_latest AS (
  SELECT
    TIMESTAMP_TRUNC(fct_revenue.created_at, day) AS metric_time__day
    , dim_users_latest.home_state_latest AS user__home_state_latest
    , fct_revenue.revenue AS revenue
  FROM ***************************.fct_revenue
  LEFT OUTER JOIN
    ***************************.dim_users_latest
  ON
    fct_revenue.user_id = dim_users_latest.user_id
)

, revenue_by_day AS (
  SELECT
    metric_time__day
    , SUM(revenue) AS __revenue
  FROM fct_revenue_with_dim_users_latest
  WHERE user__home_state_latest = 'CA'
  GROUP BY
    metric_time__day
)

SELECT
  mf_time_spine.ds AS metric_time__day
  , SUM(revenue_by_day.__revenue) AS trailing_2_months_revenue_with_filter
FROM ***************************.mf_time_spine
INNER JOIN
  revenue_by_day
ON
  (
    revenue_by_day.metric_time__day <= mf_time_spine.ds
  ) AND (
    revenue_by_day.metric_time__day > DATE_SUB(CAST(mf_time_spine.ds AS DATETIME), INTERVAL 2 month)
  )
GROUP BY
  metric_time__day
