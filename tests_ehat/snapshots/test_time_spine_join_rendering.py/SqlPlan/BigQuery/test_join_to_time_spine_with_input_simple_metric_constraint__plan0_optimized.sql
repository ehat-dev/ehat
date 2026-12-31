test_name: test_join_to_time_spine_with_input_simple_metric_constraint
test_filename: test_time_spine_join_rendering.py
docstring:
  Check filter hierarchy.

  Ensure that the measure filter 'booking__is_instant' doesn't get applied again post-aggregation.
sql_engine: BigQuery
---
WITH mf_time_spine_rows AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
)

, filtered_mf_time_spine AS (
  SELECT
    metric_time__day
  FROM mf_time_spine_rows
  WHERE metric_time__day > '2020-01-01'
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , listing_id AS listing
    , is_instant AS booking__is_instant
    , 1 AS instant_bookings_with_measure_filter
  FROM ***************************.fct_bookings
)

, instant_bookings_with_measure_filter_by_day_and_more AS (
  SELECT
    metric_time__day
    , booking__is_instant
    , SUM(instant_bookings_with_measure_filter) AS __instant_bookings_with_measure_filter
  FROM fct_bookings_rows
  WHERE (
    booking__is_instant
  ) AND (
    listing IS NOT NULL
  ) AND (
    metric_time__day > '2020-01-01'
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
