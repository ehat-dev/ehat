test_name: test_join_to_time_spine_with_filter_not_in_group_by_using_agg_time
test_filename: test_fill_nulls_with_rendering.py
sql_engine: BigQuery
---
-- Join to Time Spine Dataset
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  subq_23.booking__ds__day AS booking__ds__day
  , subq_18.__bookings_join_to_time_spine_with_tiered_filters AS bookings_join_to_time_spine_with_tiered_filters
FROM (
  -- Read From Time Spine 'mf_time_spine'
  -- Change Column Aliases
  -- Select: ['booking__ds__day', 'metric_time__day', 'booking__ds__month']
  -- Constrain Output with WHERE
  -- Select: ['booking__ds__day']
  SELECT
    ds AS booking__ds__day
  FROM ***************************.mf_time_spine time_spine_src_28006
  WHERE (
    ds >= '2020-01-02'
  ) AND (
    ds <= '2020-01-02'
  ) AND (
    TIMESTAMP_TRUNC(ds, month) > '2020-01-01'
  )
) subq_23
LEFT OUTER JOIN (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  -- Select: ['__bookings_join_to_time_spine_with_tiered_filters', 'booking__ds__day', 'metric_time__day', 'booking__ds__month']
  -- Constrain Output with WHERE
  -- Select: ['__bookings_join_to_time_spine_with_tiered_filters', 'booking__ds__day']
  -- Aggregate Inputs for Simple Metrics
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS booking__ds__day
    , SUM(1) AS __bookings_join_to_time_spine_with_tiered_filters
  FROM ***************************.fct_bookings bookings_source_src_28000
  WHERE (
    TIMESTAMP_TRUNC(ds, day) >= '2020-01-02'
  ) AND (
    TIMESTAMP_TRUNC(ds, day) <= '2020-01-02'
  ) AND (
    TIMESTAMP_TRUNC(ds, month) > '2020-01-01'
  )
  GROUP BY
    booking__ds__day
) subq_18
ON
  subq_23.booking__ds__day = subq_18.booking__ds__day
