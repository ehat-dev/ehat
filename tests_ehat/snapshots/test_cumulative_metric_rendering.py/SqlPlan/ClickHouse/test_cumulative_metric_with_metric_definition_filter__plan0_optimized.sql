test_name: test_cumulative_metric_with_metric_definition_filter
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a cumulative metric that has a filter defined in the YAML metric definition.
sql_engine: ClickHouse
---
WITH fct_revenue_with_dim_users_latest AS (
  SELECT
    toStartOfDay(fct_revenue.created_at) AS metric_time__day
    , dim_users_latest.home_state_latest AS user__home_state_latest
    , fct_revenue.revenue AS revenue
  FROM ***************************.fct_revenue
  LEFT OUTER JOIN
    ***************************.dim_users_latest
  ON
    fct_revenue.user_id = dim_users_latest.user_id
)

, filtered_fct_revenue AS (
  SELECT
    revenue AS __revenue
    , metric_time__day
  FROM fct_revenue_with_dim_users_latest
  WHERE user__home_state_latest = 'CA'
)

, revenue_by_day AS (
  SELECT
    metric_time__day
    , SUM(__revenue) AS __revenue
  FROM filtered_fct_revenue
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
    revenue_by_day.metric_time__day > addMonths(mf_time_spine.ds, -2)
  )
GROUP BY
  mf_time_spine.ds
SETTINGS join_use_nulls = 1
