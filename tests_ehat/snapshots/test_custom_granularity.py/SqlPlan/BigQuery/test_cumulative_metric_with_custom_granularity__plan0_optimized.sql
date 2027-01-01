test_name: test_cumulative_metric_with_custom_granularity
test_filename: test_custom_granularity.py
sql_engine: BigQuery
---
-- Re-aggregate Metric via Group By
-- Write to DataTable
SELECT
  metric_time__alien_day
  , trailing_2_months_revenue
FROM (
  -- Compute Metrics via Expressions
  -- Compute Metrics via Expressions
  -- Window Function for Metric Re-aggregation
  SELECT
    metric_time__alien_day
    , AVG(__revenue) OVER (PARTITION BY metric_time__alien_day) AS trailing_2_months_revenue
  FROM (
    -- Join Self Over Time Range
    -- Join to Custom Granularity Dataset
    -- Select: ['__revenue', 'metric_time__alien_day', 'metric_time__day']
    -- Aggregate Inputs for Simple Metrics
    SELECT
      subq_19.alien_day AS metric_time__alien_day
      , subq_18.ds AS metric_time__day
      , SUM(subq_16.__revenue) AS __revenue
    FROM ***************************.mf_time_spine subq_18
    INNER JOIN (
      -- Read Elements From Semantic Model 'revenue'
      -- Metric Time Dimension 'ds'
      -- Select: ['__revenue', 'metric_time__day']
      -- Aggregate Inputs for Simple Metrics
      SELECT
        TIMESTAMP_TRUNC(created_at, day) AS metric_time__day
        , SUM(revenue) AS __revenue
      FROM ***************************.fct_revenue revenue_src_28000
      GROUP BY
        metric_time__day
    ) subq_16
    ON
      (
        subq_16.metric_time__day <= subq_18.ds
      ) AND (
        subq_16.metric_time__day > DATE_SUB(CAST(subq_18.ds AS DATETIME), INTERVAL 2 month)
      )
    LEFT OUTER JOIN
      ***************************.mf_time_spine subq_19
    ON
      subq_18.ds = subq_19.ds
    GROUP BY
      metric_time__alien_day
      , metric_time__day
  ) subq_22
) subq_25
GROUP BY
  metric_time__alien_day
  , trailing_2_months_revenue
