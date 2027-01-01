test_name: test_derived_metric_with_offset_window_and_time_filter
test_filename: test_derived_metric_rendering.py
sql_engine: Postgres
---
-- Compute Metrics via Expressions
-- Write to DataTable
WITH pfe_6_cte AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  -- Select: ['__bookings', 'metric_time__day']
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings bookings_source_src_28000
)

SELECT
  metric_time__day AS metric_time__day
  , bookings - bookings_2_weeks_ago AS bookings_growth_2_weeks
FROM (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(subq_26.metric_time__day, subq_36.metric_time__day) AS metric_time__day
    , MAX(subq_26.bookings) AS bookings
    , MAX(subq_36.bookings_2_weeks_ago) AS bookings_2_weeks_ago
  FROM (
    -- Constrain Output with WHERE
    -- Select: ['__bookings', 'metric_time__day']
    -- Aggregate Inputs for Simple Metrics
    -- Compute Metrics via Expressions
    SELECT
      metric_time__day
      , SUM(bookings) AS bookings
    FROM (
      -- Read From CTE For node_id=pfe_6
      SELECT
        metric_time__day
        , __bookings AS bookings
      FROM pfe_6_cte
    ) subq_22
    WHERE metric_time__day = '2020-01-01' or metric_time__day = '2020-01-14'
    GROUP BY
      metric_time__day
  ) subq_26
  FULL OUTER JOIN (
    -- Join to Time Spine Dataset
    -- Compute Metrics via Expressions
    SELECT
      subq_34.metric_time__day AS metric_time__day
      , subq_29.__bookings AS bookings_2_weeks_ago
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
      ) subq_32
      WHERE metric_time__day = '2020-01-01' or metric_time__day = '2020-01-14'
    ) subq_34
    INNER JOIN (
      -- Read From CTE For node_id=pfe_6
      -- Select: ['__bookings', 'metric_time__day']
      -- Aggregate Inputs for Simple Metrics
      SELECT
        metric_time__day
        , SUM(__bookings) AS __bookings
      FROM pfe_6_cte
      GROUP BY
        metric_time__day
    ) subq_29
    ON
      subq_34.metric_time__day - MAKE_INTERVAL(days => 14) = subq_29.metric_time__day
  ) subq_36
  ON
    subq_26.metric_time__day = subq_36.metric_time__day
  GROUP BY
    COALESCE(subq_26.metric_time__day, subq_36.metric_time__day)
) subq_37
