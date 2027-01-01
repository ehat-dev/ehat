test_name: test_nested_derived_metric_with_offset_multiple_input_metrics
test_filename: test_derived_metric_rendering.py
sql_engine: Databricks
---
-- Compute Metrics via Expressions
-- Write to DataTable
WITH am_2_cte AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  -- Select: ['__booking_value', 'metric_time__day']
  -- Select: ['__booking_value', 'metric_time__day']
  -- Aggregate Inputs for Simple Metrics
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , SUM(booking_value) AS __booking_value
  FROM ***************************.fct_bookings bookings_source_src_28000
  GROUP BY
    DATE_TRUNC('day', ds)
)

SELECT
  metric_time__day AS metric_time__day
  , booking_fees - booking_fees_start_of_month AS booking_fees_since_start_of_month
FROM (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(subq_26.metric_time__day, subq_34.metric_time__day) AS metric_time__day
    , MAX(subq_26.booking_fees) AS booking_fees
    , MAX(subq_34.booking_fees_start_of_month) AS booking_fees_start_of_month
  FROM (
    -- Compute Metrics via Expressions
    SELECT
      metric_time__day
      , booking_value * 0.05 AS booking_fees
    FROM (
      -- Read From CTE For node_id=am_2
      -- Compute Metrics via Expressions
      SELECT
        metric_time__day
        , __booking_value AS booking_value
      FROM am_2_cte
    ) subq_25
  ) subq_26
  FULL OUTER JOIN (
    -- Join to Time Spine Dataset
    SELECT
      time_spine_src_28006.ds AS metric_time__day
      , subq_29.booking_fees_start_of_month AS booking_fees_start_of_month
    FROM ***************************.mf_time_spine time_spine_src_28006
    INNER JOIN (
      -- Compute Metrics via Expressions
      SELECT
        metric_time__day
        , booking_value * 0.05 AS booking_fees_start_of_month
      FROM (
        -- Read From CTE For node_id=am_2
        -- Compute Metrics via Expressions
        SELECT
          metric_time__day
          , __booking_value AS booking_value
        FROM am_2_cte
      ) subq_28
    ) subq_29
    ON
      DATE_TRUNC('month', time_spine_src_28006.ds) = subq_29.metric_time__day
  ) subq_34
  ON
    subq_26.metric_time__day = subq_34.metric_time__day
  GROUP BY
    COALESCE(subq_26.metric_time__day, subq_34.metric_time__day)
) subq_35
