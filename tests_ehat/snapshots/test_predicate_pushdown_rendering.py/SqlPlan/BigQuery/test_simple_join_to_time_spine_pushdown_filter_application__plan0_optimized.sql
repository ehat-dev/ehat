test_name: test_simple_join_to_time_spine_pushdown_filter_application
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests rendering a query where we join to a time spine and query the filter input.

  This should produce a SQL query that applies the filter outside of the time spine join.
sql_engine: BigQuery
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , is_instant AS booking__is_instant
    , 1 AS bookings_join_to_time_spine
  FROM ***************************.fct_bookings
)

, bookings_join_to_time_spine_by_day_and_more AS (
  SELECT
    metric_time__day
    , booking__is_instant
    , SUM(bookings_join_to_time_spine) AS __bookings_join_to_time_spine
  FROM fct_bookings_rows
  WHERE booking__is_instant
  GROUP BY
    metric_time__day
    , booking__is_instant
)

, bookings_join_to_time_spine_by_day_and_more_2 AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine.ds AS metric_time__day
    , bookings_join_to_time_spine_by_day_and_more.booking__is_instant AS booking__is_instant
    , bookings_join_to_time_spine_by_day_and_more.__bookings_join_to_time_spine AS bookings_join_to_time_spine
  FROM ***************************.mf_time_spine
  LEFT OUTER JOIN
    bookings_join_to_time_spine_by_day_and_more
  ON
    mf_time_spine.ds = bookings_join_to_time_spine_by_day_and_more.metric_time__day
)

SELECT
  metric_time__day
  , booking__is_instant
  , bookings_join_to_time_spine
FROM bookings_join_to_time_spine_by_day_and_more_2
WHERE booking__is_instant
