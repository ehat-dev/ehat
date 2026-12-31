test_name: test_simple_join_to_time_spine_with_queried_filter
test_filename: test_time_spine_join_rendering.py
docstring:
  Test case where metric fills nulls and filter is in group by. Should apply constraint twice.
sql_engine: BigQuery
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , is_instant AS booking__is_instant
    , 1 AS bookings_fill_nulls_with_0
  FROM ***************************.fct_bookings
)

, bookings_fill_nulls_with_0_by_day_and_more AS (
  SELECT
    metric_time__day
    , booking__is_instant
    , SUM(bookings_fill_nulls_with_0) AS __bookings_fill_nulls_with_0
  FROM fct_bookings_rows
  WHERE booking__is_instant
  GROUP BY
    metric_time__day
    , booking__is_instant
)

, bookings_fill_nulls_with_0_by_day_and_more_2 AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine.ds AS metric_time__day
    , bookings_fill_nulls_with_0_by_day_and_more.booking__is_instant AS booking__is_instant
    , bookings_fill_nulls_with_0_by_day_and_more.__bookings_fill_nulls_with_0 AS bookings_fill_nulls_with_0
  FROM ***************************.mf_time_spine
  LEFT OUTER JOIN
    bookings_fill_nulls_with_0_by_day_and_more
  ON
    mf_time_spine.ds = bookings_fill_nulls_with_0_by_day_and_more.metric_time__day
)

, bookings_fill_nulls_with_0_by_is_instant_and_more AS (
  SELECT
    bookings_fill_nulls_with_0 AS __bookings_fill_nulls_with_0
    , booking__is_instant
    , metric_time__day
  FROM bookings_fill_nulls_with_0_by_day_and_more_2
  WHERE booking__is_instant
)

SELECT
  metric_time__day
  , booking__is_instant
  , COALESCE(__bookings_fill_nulls_with_0, 0) AS bookings_fill_nulls_with_0
FROM bookings_fill_nulls_with_0_by_is_instant_and_more
