test_name: test_join_to_time_spine_with_filters
test_filename: test_fill_nulls_with_rendering.py
sql_engine: ClickHouse
---
WITH mf_time_spine_rows AS (
  SELECT
    ds AS metric_time__day
    , toStartOfWeek(ds, 1) AS metric_time__week
  FROM ***************************.mf_time_spine
)

, filtered_mf_time_spine AS (
  SELECT
    metric_time__day
  FROM mf_time_spine_rows
  WHERE metric_time__week > '2020-01-01'
)

, filtered_mf_time_spine_2 AS (
  SELECT
    metric_time__day
  FROM filtered_mf_time_spine
  WHERE metric_time__day BETWEEN '2020-01-03' AND '2020-01-05'
)

, filtered_fct_bookings AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , toStartOfWeek(ds, 1) AS metric_time__week
    , 1 AS bookings_fill_nulls_with_0
  FROM ***************************.fct_bookings
  WHERE toStartOfDay(ds) BETWEEN '2020-01-03' AND '2020-01-05'
)

, filtered_fct_bookings_2 AS (
  SELECT
    bookings_fill_nulls_with_0 AS __bookings_fill_nulls_with_0
    , metric_time__day
  FROM filtered_fct_bookings
  WHERE metric_time__week > '2020-01-01'
)

, bookings_fill_nulls_with_0_by_day AS (
  SELECT
    metric_time__day
    , SUM(__bookings_fill_nulls_with_0) AS __bookings_fill_nulls_with_0
  FROM filtered_fct_bookings_2
  GROUP BY
    metric_time__day
)

, filtered_bookings_fill_nulls_with_0_by_day AS (
  SELECT
    filtered_mf_time_spine_2.metric_time__day AS metric_time__day
    , bookings_fill_nulls_with_0_by_day.__bookings_fill_nulls_with_0 AS __bookings_fill_nulls_with_0
  FROM filtered_mf_time_spine_2
  LEFT OUTER JOIN
    bookings_fill_nulls_with_0_by_day
  ON
    filtered_mf_time_spine_2.metric_time__day = bookings_fill_nulls_with_0_by_day.metric_time__day
  WHERE filtered_mf_time_spine_2.metric_time__day BETWEEN '2020-01-03' AND '2020-01-05'
)

SELECT
  metric_time__day
  , COALESCE(__bookings_fill_nulls_with_0, 0) AS bookings_fill_nulls_with_0
FROM filtered_bookings_fill_nulls_with_0_by_day
SETTINGS join_use_nulls = 1
