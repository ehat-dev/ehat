test_name: test_cumulative_metric_with_custom_granularity
test_filename: test_custom_granularity.py
sql_engine: BigQuery
---
WITH revenue_by_day AS (
  -- Read Elements From Semantic Model 'revenue'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(created_at, day) AS metric_time__day
    , SUM(revenue) AS __revenue
  FROM ***************************.fct_revenue
  GROUP BY
    metric_time__day
)

, revenue_by_alien_day_and_day AS (
  -- Join Self Over Time Range
  -- Join to Custom Granularity Dataset
  SELECT
    mf_time_spine_2.alien_day AS metric_time__alien_day
    , mf_time_spine.ds AS metric_time__day
    , SUM(revenue_by_day.__revenue) AS __revenue
  FROM ***************************.mf_time_spine
  INNER JOIN
    revenue_by_day
  ON
    (
      revenue_by_day.metric_time__day <= mf_time_spine.ds
    ) AND (
      revenue_by_day.metric_time__day > DATE_SUB(CAST(mf_time_spine.ds AS DATETIME), INTERVAL 2 month)
    )
  LEFT OUTER JOIN
    ***************************.mf_time_spine mf_time_spine_2
  ON
    mf_time_spine.ds = mf_time_spine_2.ds
  GROUP BY
    metric_time__alien_day
    , metric_time__day
)

, trailing_2_months_revenue_by_alien_day AS (
  -- Window Function for Metric Re-aggregation
  SELECT
    metric_time__alien_day
    , AVG(__revenue) OVER (PARTITION BY metric_time__alien_day) AS trailing_2_months_revenue
  FROM revenue_by_alien_day_and_day
)

SELECT
  metric_time__alien_day
  , trailing_2_months_revenue
FROM trailing_2_months_revenue_by_alien_day
GROUP BY
  metric_time__alien_day
  , trailing_2_months_revenue
