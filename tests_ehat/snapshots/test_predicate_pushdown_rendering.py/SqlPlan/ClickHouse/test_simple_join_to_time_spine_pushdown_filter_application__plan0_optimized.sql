test_name: test_simple_join_to_time_spine_pushdown_filter_application
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests rendering a query where we join to a time spine and query the filter input.

  This should produce a SQL query that applies the filter outside of the time spine join.
sql_engine: ClickHouse
---
WITH fct_bookings_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , is_instant AS booking__is_instant
    , 1 AS bookings_join_to_time_spine
  FROM ***************************.fct_bookings
)

, filtered_fct_bookings AS (
  SELECT
    bookings_join_to_time_spine AS __bookings_join_to_time_spine
    , booking__is_instant
    , metric_time__day
  FROM fct_bookings_rows
  WHERE booking__is_instant
)

, bookings_join_to_time_spine_by_day_and_more AS (
  SELECT
    metric_time__day
    , booking__is_instant
    , SUM(__bookings_join_to_time_spine) AS __bookings_join_to_time_spine
  FROM filtered_fct_bookings
  GROUP BY
    metric_time__day
    , booking__is_instant
)

, bookings_join_to_time_spine_by_day_and_more_2 AS (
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

, bookings_join_to_time_spine_by_is_instant_and_more AS (
  SELECT
    bookings_join_to_time_spine AS __bookings_join_to_time_spine
    , booking__is_instant
    , metric_time__day
  FROM bookings_join_to_time_spine_by_day_and_more_2
  WHERE booking__is_instant
)

SELECT
  metric_time__day
  , booking__is_instant
  , __bookings_join_to_time_spine AS bookings_join_to_time_spine
FROM bookings_join_to_time_spine_by_is_instant_and_more
SETTINGS join_use_nulls = 1
