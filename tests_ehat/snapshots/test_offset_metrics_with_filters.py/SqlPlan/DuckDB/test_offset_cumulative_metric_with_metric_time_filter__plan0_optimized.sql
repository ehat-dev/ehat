test_name: test_offset_cumulative_metric_with_metric_time_filter
test_filename: test_offset_metrics_with_filters.py
docstring:
  Tests querying a cumulative metric that is offset with a filter on metric time.
sql_engine: DuckDB
expectation_description:
  The metric_time filter should be applied on the time spine / output side of the
  cumulative offset, ideally by pushing it to the time spine before the join
  rather than inside the pre-offset cumulative input.
---
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  metric_time__day
  , trailing_7_days_bookings_1_week_ago AS trailing_7_days_bookings_offset_1_week
FROM (
  -- Join to Time Spine Dataset
  -- Compute Metrics via Expressions
  -- Compute Metrics via Expressions
  SELECT
    subq_30.metric_time__day AS metric_time__day
    , subq_25.__bookings AS trailing_7_days_bookings_1_week_ago
  FROM (
    -- Constrain Output with WHERE
    -- Select: ['metric_time__day']
    SELECT
      metric_time__day
    FROM (
      -- Read From Time Spine 'mf_time_spine'
      -- Change Column Aliases
      -- Select: ['metric_time__day']
      SELECT
        ds AS metric_time__day
      FROM ***************************.mf_time_spine time_spine_src_28006
    ) subq_28
    WHERE metric_time__day = '2020-01-01'
  ) subq_30
  INNER JOIN (
    -- Join Self Over Time Range
    -- Select: ['__bookings', 'metric_time__day']
    -- Aggregate Inputs for Simple Metrics
    SELECT
      subq_22.ds AS metric_time__day
      , SUM(subq_20.__bookings) AS __bookings
    FROM ***************************.mf_time_spine subq_22
    INNER JOIN (
      -- Aggregate Inputs for Simple Metrics
      SELECT
        metric_time__day
        , SUM(__bookings) AS __bookings
      FROM (
        -- Read Elements From Semantic Model 'bookings_source'
        -- Metric Time Dimension 'ds'
        -- Select: ['__bookings', 'metric_time__day']
        SELECT
          DATE_TRUNC('day', ds) AS metric_time__day
          , 1 AS __bookings
        FROM ***************************.fct_bookings bookings_source_src_28000
      ) subq_19
      GROUP BY
        metric_time__day
    ) subq_20
    ON
      (
        subq_20.metric_time__day <= subq_22.ds
      ) AND (
        subq_20.metric_time__day > subq_22.ds - INTERVAL 7 day
      )
    GROUP BY
      subq_22.ds
  ) subq_25
  ON
    subq_30.metric_time__day - INTERVAL 1 week = subq_25.metric_time__day
) subq_33
