test_name: test_nested_offset_metric_with_non_queried_element_in_filter
test_filename: test_offset_metrics_with_filters.py
docstring:
  Tests that a non-queried filter element does not remain in the aggregation grain.
sql_engine: DuckDB
expectation_description:
  The non-queried listing filter should be available for filtering the nested
  offset metric, but it should not remain part of the aggregation grain after
  filtering.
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
  -- Join to Time Spine Dataset
  SELECT
    pfe_9_cte.metric_time__day AS metric_time__day
    , subq_31.bookings_offset_once AS bookings_offset_once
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
        , subq_24.__bookings AS bookings
      FROM pfe_9_cte
      INNER JOIN (
        -- Constrain Output with WHERE
        -- Select: ['__bookings', 'metric_time__day']
        -- Aggregate Inputs for Simple Metrics
        SELECT
          metric_time__day
          , SUM(bookings) AS __bookings
        FROM (
          -- Read Elements From Semantic Model 'bookings_source'
          -- Metric Time Dimension 'ds'
          -- Select: ['__bookings', 'metric_time__day', 'listing']
          SELECT
            DATE_TRUNC('day', ds) AS metric_time__day
            , listing_id AS listing
            , 1 AS bookings
          FROM ***************************.fct_bookings bookings_source_src_28000
        ) subq_21
        WHERE listing = '1'
        GROUP BY
          metric_time__day
      ) subq_24
      ON
        pfe_9_cte.metric_time__day - INTERVAL 5 day = subq_24.metric_time__day
    ) subq_30
  ) subq_31
  ON
    pfe_9_cte.metric_time__day - INTERVAL 2 day = subq_31.metric_time__day
) subq_33
