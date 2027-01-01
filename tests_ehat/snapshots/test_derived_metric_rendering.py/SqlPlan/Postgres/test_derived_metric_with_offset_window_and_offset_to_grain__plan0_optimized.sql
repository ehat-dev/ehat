test_name: test_derived_metric_with_offset_window_and_offset_to_grain
test_filename: test_derived_metric_rendering.py
sql_engine: Postgres
---
-- Compute Metrics via Expressions
-- Write to DataTable
WITH am_2_cte AS (
  -- Aggregate Inputs for Simple Metrics
  SELECT
    metric_time__day
    , SUM(__bookings) AS __bookings
  FROM (
    -- Read Elements From Semantic Model 'bookings_source'
    -- Metric Time Dimension 'ds'
    -- Select: ['__bookings', 'metric_time__day']
    -- Select: ['__bookings', 'metric_time__day']
    SELECT
      DATE_TRUNC('day', ds) AS metric_time__day
      , 1 AS __bookings
    FROM ***************************.fct_bookings bookings_source_src_28000
  ) subq_26
  GROUP BY
    metric_time__day
)

, pfe_11_cte AS (
  -- Read From Time Spine 'mf_time_spine'
  -- Change Column Aliases
  -- Select: ['metric_time__day']
  -- Select: ['metric_time__day']
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine time_spine_src_28006
)

SELECT
  metric_time__day AS metric_time__day
  , month_start_bookings - bookings_1_month_ago AS bookings_month_start_compared_to_1_month_prior
FROM (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(subq_33.metric_time__day, subq_37.metric_time__day) AS metric_time__day
    , MAX(subq_33.month_start_bookings) AS month_start_bookings
    , MAX(subq_37.bookings_1_month_ago) AS bookings_1_month_ago
  FROM (
    -- Join to Time Spine Dataset
    -- Compute Metrics via Expressions
    SELECT
      pfe_11_cte.metric_time__day AS metric_time__day
      , am_2_cte.__bookings AS month_start_bookings
    FROM pfe_11_cte
    INNER JOIN
      am_2_cte
    ON
      DATE_TRUNC('month', pfe_11_cte.metric_time__day) = am_2_cte.metric_time__day
  ) subq_33
  FULL OUTER JOIN (
    -- Join to Time Spine Dataset
    -- Compute Metrics via Expressions
    SELECT
      pfe_11_cte.metric_time__day AS metric_time__day
      , am_2_cte.__bookings AS bookings_1_month_ago
    FROM pfe_11_cte
    INNER JOIN
      am_2_cte
    ON
      pfe_11_cte.metric_time__day - MAKE_INTERVAL(months => 1) = am_2_cte.metric_time__day
  ) subq_37
  ON
    subq_33.metric_time__day = subq_37.metric_time__day
  GROUP BY
    COALESCE(subq_33.metric_time__day, subq_37.metric_time__day)
) subq_38
