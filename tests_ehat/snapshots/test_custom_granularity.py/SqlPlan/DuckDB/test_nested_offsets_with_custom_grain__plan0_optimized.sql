test_name: test_nested_offsets_with_custom_grain
test_filename: test_custom_granularity.py
docstring:
  Check that a query for a nested offset metric does not select `metric_time` at different grains if not requested.

  It should not have `metric_time__day` in the output query.
sql_engine: DuckDB
---
-- Compute Metrics via Expressions
-- Write to DataTable
WITH pfe_7_cte AS (
  -- Read From Time Spine 'mf_time_spine'
  -- Change Column Aliases
  -- Select: ['metric_time__day']
  -- Select: ['metric_time__day']
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine time_spine_src_28006
)

SELECT
  metric_time__alien_day AS metric_time__alien_day
  , 2 * bookings_offset_once AS bookings_offset_twice
FROM (
  -- Compute Metrics via Expressions
  SELECT
    metric_time__alien_day
    , 2 * bookings AS bookings_offset_once
  FROM (
    -- Join to Time Spine Dataset
    -- Join to Custom Granularity Dataset
    -- Select: ['__bookings', 'metric_time__alien_day']
    -- Select: ['__bookings', 'metric_time__alien_day']
    -- Aggregate Inputs for Simple Metrics
    -- Compute Metrics via Expressions
    SELECT
      subq_27.alien_day AS metric_time__alien_day
      , SUM(subq_25.__bookings) AS bookings
    FROM (
      -- Read From CTE For node_id=pfe_7
      SELECT
        metric_time__day
      FROM pfe_7_cte
    ) subq_26
    INNER JOIN (
      -- Join to Time Spine Dataset
      SELECT
        pfe_7_cte.metric_time__day AS metric_time__day
        , subq_20.__bookings AS __bookings
      FROM pfe_7_cte
      INNER JOIN (
        -- Read Elements From Semantic Model 'bookings_source'
        -- Metric Time Dimension 'ds'
        SELECT
          DATE_TRUNC('day', ds) AS metric_time__day
          , 1 AS __bookings
        FROM ***************************.fct_bookings bookings_source_src_28000
      ) subq_20
      ON
        pfe_7_cte.metric_time__day - INTERVAL 5 day = subq_20.metric_time__day
    ) subq_25
    ON
      subq_26.metric_time__day - INTERVAL 2 day = subq_25.metric_time__day
    LEFT OUTER JOIN
      ***************************.mf_time_spine subq_27
    ON
      subq_26.metric_time__day = subq_27.ds
    GROUP BY
      subq_27.alien_day
  ) subq_32
) subq_33
