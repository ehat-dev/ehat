test_name: test_join_to_time_spine_with_input_simple_metric_constraint
test_filename: test_time_spine_join_rendering.py
docstring:
  Check filter hierarchy.

  Ensure that the measure filter 'booking__is_instant' doesn't get applied again post-aggregation.
sql_engine: BigQuery
---
WITH filtered_mf_time_spine AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
  WHERE ds > '2020-01-01'
)

, instant_bookings_with_measure_filter_by_day_and_more AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , is_instant AS booking__is_instant
    , SUM(1) AS __instant_bookings_with_measure_filter
  FROM ***************************.fct_bookings
  WHERE (
    is_instant
  ) AND (
    listing_id IS NOT NULL
  ) AND (
    TIMESTAMP_TRUNC(ds, day) > '2020-01-01'
  )
  GROUP BY
    metric_time__day
    , booking__is_instant
)

SELECT
  filtered_mf_time_spine.metric_time__day AS metric_time__day
  , instant_bookings_with_measure_filter_by_day_and_more.booking__is_instant AS booking__is_instant
  , instant_bookings_with_measure_filter_by_day_and_more.__instant_bookings_with_measure_filter AS instant_bookings_with_measure_filter
FROM filtered_mf_time_spine
LEFT OUTER JOIN
  instant_bookings_with_measure_filter_by_day_and_more
ON
  filtered_mf_time_spine.metric_time__day = instant_bookings_with_measure_filter_by_day_and_more.metric_time__day
