test_name: test_derived_cumulative_metric_with_non_default_grains
test_filename: test_cumulative_metric_rendering.py
docstring:
  Test querying a derived metric with a cumulative input metric using non-default grains.
sql_engine: Postgres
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
        , DATE_TRUNC('week', subq_18.ds) AS metric_time__week
        , SUM(subq_16.__revenue) AS __revenue
      FROM ***************************.mf_time_spine subq_18
      INNER JOIN (
        -- Read Elements From Semantic Model 'revenue'
        -- Metric Time Dimension 'ds'
        -- Select: ['__revenue', 'metric_time__week', 'metric_time__day']
        -- Aggregate Inputs for Simple Metrics
        SELECT
          DATE_TRUNC('day', created_at) AS metric_time__day
          , DATE_TRUNC('week', created_at) AS metric_time__week
          , SUM(revenue) AS __revenue
        FROM ***************************.fct_revenue revenue_src_28000
        GROUP BY
          DATE_TRUNC('day', created_at)
          , DATE_TRUNC('week', created_at)
      ) subq_16
      ON
        (
          subq_16.metric_time__day <= subq_18.ds
        ) AND (
          subq_16.metric_time__day > subq_18.ds - MAKE_INTERVAL(months => 2)
        )
      GROUP BY
        subq_18.ds
        , DATE_TRUNC('week', subq_18.ds)
    ) subq_21
  ) subq_24
  GROUP BY
    metric_time__week
    , t2mr
) subq_25
