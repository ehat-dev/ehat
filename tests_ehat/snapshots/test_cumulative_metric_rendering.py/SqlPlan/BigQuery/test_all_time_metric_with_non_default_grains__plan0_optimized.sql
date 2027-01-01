test_name: test_all_time_metric_with_non_default_grains
test_filename: test_cumulative_metric_rendering.py
docstring:
  Tests rendering a query for a cumulative all-time metric queried with non-default grains.

  Uses only metric_time. Excludes default grain.
sql_engine: BigQuery
---
-- Re-aggregate Metric via Group By
-- Write to DataTable
SELECT
  metric_time__week
  , metric_time__quarter
  , revenue_all_time
FROM (
  -- Window Function for Metric Re-aggregation
  SELECT
    metric_time__week
    , metric_time__quarter
    , LAST_VALUE(revenue_all_time) OVER (
      PARTITION BY
        metric_time__week
        , metric_time__quarter
      ORDER BY metric_time__day
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS revenue_all_time
  FROM (
    -- Join Self Over Time Range
    -- Select: ['__revenue', 'metric_time__week', 'metric_time__quarter', 'metric_time__day']
    -- Aggregate Inputs for Simple Metrics
    -- Compute Metrics via Expressions
    -- Compute Metrics via Expressions
    SELECT
      subq_17.ds AS metric_time__day
      , TIMESTAMP_TRUNC(subq_17.ds, isoweek) AS metric_time__week
      , TIMESTAMP_TRUNC(subq_17.ds, quarter) AS metric_time__quarter
      , SUM(subq_15.__revenue) AS revenue_all_time
    FROM ***************************.mf_time_spine subq_17
    INNER JOIN (
      -- Read Elements From Semantic Model 'revenue'
      -- Metric Time Dimension 'ds'
      -- Select: ['__revenue', 'metric_time__week', 'metric_time__quarter', 'metric_time__day']
      -- Aggregate Inputs for Simple Metrics
      SELECT
        TIMESTAMP_TRUNC(created_at, day) AS metric_time__day
        , TIMESTAMP_TRUNC(created_at, isoweek) AS metric_time__week
        , TIMESTAMP_TRUNC(created_at, quarter) AS metric_time__quarter
        , SUM(revenue) AS __revenue
      FROM ***************************.fct_revenue revenue_src_28000
      GROUP BY
        metric_time__day
        , metric_time__week
        , metric_time__quarter
    ) subq_15
    ON
      (subq_15.metric_time__day <= subq_17.ds)
    GROUP BY
      metric_time__day
      , metric_time__week
      , metric_time__quarter
  ) subq_22
) subq_23
GROUP BY
  metric_time__week
  , metric_time__quarter
  , revenue_all_time
