test_name: test_derived_cumulative_metric_with_non_default_grains
test_filename: test_cumulative_metric_rendering.py
docstring:
  Test querying a derived metric with a cumulative input metric using non-default grains.
sql_engine: BigQuery
---
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  metric_time__week
  , t2mr - 10 AS trailing_2_months_revenue_sub_10
FROM (
  -- Re-aggregate Metric via Group By
  SELECT
    metric_time__week
    , t2mr
  FROM (
    -- Compute Metrics via Expressions
    -- Compute Metrics via Expressions
    -- Window Function for Metric Re-aggregation
    SELECT
      metric_time__week
      , AVG(__revenue) OVER (PARTITION BY metric_time__week) AS t2mr
    FROM (
      -- Join Self Over Time Range
      -- Select: ['__revenue', 'metric_time__week', 'metric_time__day']
      -- Aggregate Inputs for Simple Metrics
      SELECT
        subq_18.ds AS metric_time__day
        , TIMESTAMP_TRUNC(subq_18.ds, isoweek) AS metric_time__week
        , SUM(subq_16.__revenue) AS __revenue
      FROM ***************************.mf_time_spine subq_18
      INNER JOIN (
        -- Read Elements From Semantic Model 'revenue'
        -- Metric Time Dimension 'ds'
        -- Select: ['__revenue', 'metric_time__week', 'metric_time__day']
        -- Aggregate Inputs for Simple Metrics
        SELECT
          TIMESTAMP_TRUNC(created_at, day) AS metric_time__day
          , TIMESTAMP_TRUNC(created_at, isoweek) AS metric_time__week
          , SUM(revenue) AS __revenue
        FROM ***************************.fct_revenue revenue_src_28000
        GROUP BY
          metric_time__day
          , metric_time__week
      ) subq_16
      ON
        (
          subq_16.metric_time__day <= subq_18.ds
        ) AND (
          subq_16.metric_time__day > DATE_SUB(CAST(subq_18.ds AS DATETIME), INTERVAL 2 month)
        )
      GROUP BY
        metric_time__day
        , metric_time__week
    ) subq_21
  ) subq_24
  GROUP BY
    metric_time__week
    , t2mr
) subq_25
