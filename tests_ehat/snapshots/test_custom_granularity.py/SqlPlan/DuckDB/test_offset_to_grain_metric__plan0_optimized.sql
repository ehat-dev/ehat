test_name: test_offset_to_grain_metric
test_filename: test_custom_granularity.py
docstring:
  Test a nested offset-to-grain metric with metric time at a custom grain.
sql_engine: DuckDB
---
-- Compute Metrics via Expressions
-- Write to DataTable
WITH jcg_2_cte AS (
  -- Metric Time Dimension 'ds'
  -- Join to Custom Granularity Dataset
  SELECT
    DATE_TRUNC('day', bookings_source_src_28000.ds) AS metric_time__day
    , bookings_source_src_28000.booking_value AS __booking_value
    , subq_24.alien_day AS metric_time__alien_day
  FROM ***************************.fct_bookings bookings_source_src_28000
  LEFT OUTER JOIN
    ***************************.mf_time_spine subq_24
  ON
    DATE_TRUNC('day', bookings_source_src_28000.ds) = subq_24.ds
)

SELECT
  metric_time__alien_day AS metric_time__alien_day
  , booking_fees - booking_fees_start_of_month AS booking_fees_since_start_of_month
FROM (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(subq_30.metric_time__alien_day, subq_42.metric_time__alien_day) AS metric_time__alien_day
    , MAX(subq_30.booking_fees) AS booking_fees
    , MAX(subq_42.booking_fees_start_of_month) AS booking_fees_start_of_month
  FROM (
    -- Compute Metrics via Expressions
    SELECT
      metric_time__alien_day
      , booking_value * 0.05 AS booking_fees
    FROM (
      -- Read From CTE For node_id=jcg_2
      -- Select: ['__booking_value', 'metric_time__alien_day']
      -- Select: ['__booking_value', 'metric_time__alien_day']
      -- Aggregate Inputs for Simple Metrics
      -- Compute Metrics via Expressions
      SELECT
        metric_time__alien_day
        , SUM(__booking_value) AS booking_value
      FROM jcg_2_cte
      GROUP BY
        metric_time__alien_day
    ) subq_29
  ) subq_30
  FULL OUTER JOIN (
    -- Join to Time Spine Dataset
    -- Select: ['metric_time__alien_day', 'booking_fees_start_of_month']
    SELECT
      subq_40.metric_time__alien_day AS metric_time__alien_day
      , subq_36.booking_fees_start_of_month AS booking_fees_start_of_month
    FROM (
      -- Read From Time Spine 'mf_time_spine'
      -- Change Column Aliases
      -- Select: ['metric_time__alien_day']
      -- Select: ['metric_time__alien_day']
      SELECT
        alien_day AS metric_time__alien_day
      FROM ***************************.mf_time_spine time_spine_src_28006
      GROUP BY
        alien_day
    ) subq_40
    INNER JOIN (
      -- Compute Metrics via Expressions
      SELECT
        metric_time__alien_day
        , booking_value * 0.05 AS booking_fees_start_of_month
      FROM (
        -- Read From CTE For node_id=jcg_2
        -- Select: ['__booking_value', 'metric_time__alien_day', 'metric_time__day']
        -- Select: ['__booking_value', 'metric_time__alien_day', 'metric_time__day']
        -- Aggregate Inputs for Simple Metrics
        -- Compute Metrics via Expressions
        SELECT
          metric_time__alien_day
          , metric_time__day
          , SUM(__booking_value) AS booking_value
        FROM jcg_2_cte
        GROUP BY
          metric_time__alien_day
          , metric_time__day
      ) subq_35
    ) subq_36
    ON
      DATE_TRUNC('month', subq_40.metric_time__alien_day) = subq_36.metric_time__alien_day
  ) subq_42
  ON
    subq_30.metric_time__alien_day = subq_42.metric_time__alien_day
  GROUP BY
    COALESCE(subq_30.metric_time__alien_day, subq_42.metric_time__alien_day)
) subq_43
