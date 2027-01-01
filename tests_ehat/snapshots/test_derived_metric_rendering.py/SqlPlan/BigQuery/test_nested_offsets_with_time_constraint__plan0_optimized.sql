test_name: test_nested_offsets_with_time_constraint
test_filename: test_derived_metric_rendering.py
sql_engine: BigQuery
---
-- Compute Metrics via Expressions
-- Write to DataTable
WITH pfe_8_cte AS (
  -- Read From Time Spine 'mf_time_spine'
  -- Change Column Aliases
  -- Select: ['metric_time__day']
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine time_spine_src_28006
)

SELECT
  metric_time__day AS metric_time__day
  , 2 * bookings_offset_once AS bookings_offset_twice
FROM (
  -- Join to Time Spine Dataset
  SELECT
    subq_35.metric_time__day AS metric_time__day
    , subq_32.bookings_offset_once AS bookings_offset_once
  FROM (
    -- Read From CTE For node_id=pfe_8
    -- Constrain Time Range to [2020-01-12T00:00:00, 2020-01-13T00:00:00]
    -- Select: ['metric_time__day']
    SELECT
      metric_time__day
    FROM pfe_8_cte
    WHERE metric_time__day BETWEEN '2020-01-12' AND '2020-01-13'
  ) subq_35
  INNER JOIN (
    -- Compute Metrics via Expressions
    SELECT
      metric_time__day
      , 2 * bookings AS bookings_offset_once
    FROM (
      -- Join to Time Spine Dataset
      -- Compute Metrics via Expressions
      SELECT
        pfe_8_cte.metric_time__day AS metric_time__day
        , subq_25.__bookings AS bookings
      FROM pfe_8_cte
      INNER JOIN (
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
            TIMESTAMP_TRUNC(ds, day) AS metric_time__day
            , 1 AS __bookings
          FROM ***************************.fct_bookings bookings_source_src_28000
        ) subq_24
        GROUP BY
          metric_time__day
      ) subq_25
      ON
        DATE_SUB(CAST(pfe_8_cte.metric_time__day AS DATETIME), INTERVAL 5 day) = subq_25.metric_time__day
    ) subq_31
  ) subq_32
  ON
    DATE_SUB(CAST(subq_35.metric_time__day AS DATETIME), INTERVAL 2 day) = subq_32.metric_time__day
) subq_36
