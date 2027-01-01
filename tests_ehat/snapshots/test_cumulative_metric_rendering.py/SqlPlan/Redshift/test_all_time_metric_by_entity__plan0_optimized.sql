test_name: test_all_time_metric_by_entity
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests that each day is joined to the running total of each user, instead of to all earlier days.
sql_engine: Redshift
---
WITH revenue_by_day_and_user AS (
  -- Read Elements From Semantic Model 'revenue'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', created_at) AS metric_time__day
    , user_id AS "user"
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    DATE_TRUNC('day', created_at)
    , user_id
)

, filtered_revenue_by_day_and_user AS (
  -- Running Totals
  SELECT
    metric_time__day
    , revenue_by_day_and_user."user"
    , SUM(__revenue) OVER (
      PARTITION BY revenue_by_day_and_user."user"
      ORDER BY metric_time__day
      ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS __revenue
    , LEAD(metric_time__day) OVER (
      PARTITION BY revenue_by_day_and_user."user"
      ORDER BY metric_time__day
    ) AS metric_time__day__lead
  FROM revenue_by_day_and_user
  WHERE metric_time__day IS NOT NULL
)

SELECT
  mf_time_spine.ds AS metric_time__day
  , filtered_revenue_by_day_and_user."user" AS "user"
  , SUM(filtered_revenue_by_day_and_user.__revenue) AS revenue_all_time
FROM ***************************.mf_time_spine
INNER JOIN
  filtered_revenue_by_day_and_user
ON
  (
    (
      filtered_revenue_by_day_and_user.metric_time__day <= mf_time_spine.ds
    )
  ) AND (
    (
      filtered_revenue_by_day_and_user.metric_time__day__lead > mf_time_spine.ds
    ) OR (
      filtered_revenue_by_day_and_user.metric_time__day__lead IS NULL
    )
  )
GROUP BY
  mf_time_spine.ds
  , filtered_revenue_by_day_and_user."user"
