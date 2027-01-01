test_name: test_offset_to_grain_metric_filter_and_query_have_different_granularities
test_filename: test_derived_metric_rendering.py
docstring:
  Test a query where an offset to grain metric is queried with one granularity and filtered by a different one.
sql_engine: Databricks
---
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  metric_time__month
  , bookings_start_of_month AS bookings_at_start_of_month
FROM (
  -- Join to Time Spine Dataset
  -- Compute Metrics via Expressions
  SELECT
    subq_22.metric_time__month AS metric_time__month
    , subq_17.__bookings AS bookings_start_of_month
  FROM (
    -- Read From Time Spine 'mf_time_spine'
    -- Change Column Aliases
    -- Select: ['metric_time__month', 'metric_time__day']
    -- Constrain Output with WHERE
    -- Select: ['metric_time__month']
    SELECT
      DATE_TRUNC('month', ds) AS metric_time__month
    FROM ***************************.mf_time_spine time_spine_src_28006
    WHERE ds = '2020-01-01'
    GROUP BY
      DATE_TRUNC('month', ds)
  ) subq_22
  INNER JOIN (
    -- Read Elements From Semantic Model 'bookings_source'
    -- Metric Time Dimension 'ds'
    -- Select: ['__bookings', 'metric_time__month']
    -- Select: ['__bookings', 'metric_time__month']
    -- Aggregate Inputs for Simple Metrics
    SELECT
      DATE_TRUNC('month', ds) AS metric_time__month
      , SUM(1) AS __bookings
    FROM ***************************.fct_bookings bookings_source_src_28000
    GROUP BY
      DATE_TRUNC('month', ds)
  ) subq_17
  ON
    DATE_TRUNC('month', subq_22.metric_time__month) = subq_17.metric_time__month
) subq_24
