test_name: test_join_to_time_spine_with_input_simple_metric_constraint
test_filename: test_time_spine_join_rendering.py
docstring:
  Check filter hierarchy.

  Ensure that the measure filter 'booking__is_instant' doesn't get applied again post-aggregation.
sql_engine: ClickHouse
---
SELECT
  subq_23.metric_time__day AS metric_time__day
  , subq_18.booking__is_instant AS booking__is_instant
  , subq_18.__instant_bookings_with_measure_filter AS instant_bookings_with_measure_filter
FROM (
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine time_spine_src_28006
  WHERE ds > '2020-01-01'
) subq_23
LEFT OUTER JOIN (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , is_instant AS booking__is_instant
    , SUM(1) AS __instant_bookings_with_measure_filter
  FROM ***************************.fct_bookings bookings_source_src_28000
  WHERE (
    is_instant
  ) AND (
    listing_id IS NOT NULL
  ) AND (
    toStartOfDay(ds) > '2020-01-01'
  )
  GROUP BY
    toStartOfDay(ds)
    , is_instant
) subq_18
ON
  subq_23.metric_time__day = subq_18.metric_time__day
SETTINGS join_use_nulls = 1
