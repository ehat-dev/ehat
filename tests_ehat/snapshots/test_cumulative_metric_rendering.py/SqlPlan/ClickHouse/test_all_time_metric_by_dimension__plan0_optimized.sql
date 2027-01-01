test_name: test_all_time_metric_by_dimension
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests the same for a dimension. BigQuery can't partition by a FLOAT64, so it still joins all earlier days.
sql_engine: ClickHouse
---
WITH revenue_by_day_and_home_state_latest AS (
  SELECT
    toStartOfDay(fct_revenue.created_at) AS metric_time__day
    , dim_users_latest.home_state_latest AS user__home_state_latest
    , SUM(fct_revenue.revenue) AS __revenue
  FROM ***************************.fct_revenue
  LEFT OUTER JOIN
    ***************************.dim_users_latest
  ON
    fct_revenue.user_id = dim_users_latest.user_id
  GROUP BY
    toStartOfDay(fct_revenue.created_at)
    , dim_users_latest.home_state_latest
)

, filtered_revenue_by_day_and_home_state_latest AS (
  SELECT
    metric_time__day
    , user__home_state_latest
    , SUM(__revenue) OVER (
      PARTITION BY user__home_state_latest
      ORDER BY metric_time__day
      ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS __revenue
    , leadInFrame(toNullable(metric_time__day)) OVER (
      PARTITION BY user__home_state_latest
      ORDER BY metric_time__day
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS metric_time__day__lead
  FROM revenue_by_day_and_home_state_latest
  WHERE metric_time__day IS NOT NULL
)

SELECT
  mf_time_spine.ds AS metric_time__day
  , filtered_revenue_by_day_and_home_state_latest.user__home_state_latest AS user__home_state_latest
  , SUM(filtered_revenue_by_day_and_home_state_latest.__revenue) AS revenue_all_time
FROM ***************************.mf_time_spine
INNER JOIN
  filtered_revenue_by_day_and_home_state_latest
ON
  (
    (
      filtered_revenue_by_day_and_home_state_latest.metric_time__day <= mf_time_spine.ds
    )
  ) AND (
    (
      filtered_revenue_by_day_and_home_state_latest.metric_time__day__lead > mf_time_spine.ds
    ) OR (
      filtered_revenue_by_day_and_home_state_latest.metric_time__day__lead IS NULL
    )
  )
GROUP BY
  mf_time_spine.ds
  , filtered_revenue_by_day_and_home_state_latest.user__home_state_latest
SETTINGS join_use_nulls = 1
