test_name: test_nested_offsets_with_where_constraint
test_filename: test_derived_metric_rendering.py
sql_engine: BigQuery
---
-- Compute Metrics via Expressions
-- Write to DataTable
WITH pfe_9_cte AS (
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
  , 2 * bookings_offset_once AS bookings_offset_twice
FROM (
  -- Constrain Output with WHERE
  SELECT
    metric_time__day
    , bookings_offset_once
  FROM (
    -- Join to Time Spine Dataset
    SELECT
      pfe_9_cte.metric_time__day AS metric_time__day
      , subq_30.bookings_offset_once AS bookings_offset_once
    FROM pfe_9_cte
    INNER JOIN (
      -- Compute Metrics via Expressions
      SELECT
        metric_time__day
        , 2 * bookings AS bookings_offset_once
      FROM (
        -- Join to Time Spine Dataset
        -- Compute Metrics via Expressions
        SELECT
          pfe_9_cte.metric_time__day AS metric_time__day
          , subq_23.__bookings AS bookings
        FROM pfe_9_cte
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
          ) subq_22
          GROUP BY
            metric_time__day
        ) subq_23
        ON
          DATE_SUB(CAST(pfe_9_cte.metric_time__day AS DATETIME), INTERVAL 5 day) = subq_23.metric_time__day
      ) subq_29
    ) subq_30
    ON
      DATE_SUB(CAST(pfe_9_cte.metric_time__day AS DATETIME), INTERVAL 2 day) = subq_30.metric_time__day
  ) subq_32
  WHERE metric_time__day = '2020-01-12' or metric_time__day = '2020-01-13'
) subq_33
