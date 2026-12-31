test_name: test_simple_metric_with_custom_granularity_filter
test_filename: test_custom_granularity.py
docstring:
  Simple metric queried with a filter on a custom grain, where that grain is not used in the group by.
sql_engine: ClickHouse
---
WITH fct_bookings_rows AS (
  SELECT
    1 AS __bookings
    , toStartOfDay(ds) AS ds__day
  FROM ***************************.fct_bookings
)

, fct_bookings_with_mf_time_spine AS (
  SELECT
    mf_time_spine.alien_day AS metric_time__alien_day
    , fct_bookings_rows.__bookings AS bookings
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    ***************************.mf_time_spine
  ON
    fct_bookings_rows.ds__day = mf_time_spine.ds
)

, filtered_fct_bookings AS (
  SELECT
    bookings AS __bookings
  FROM fct_bookings_with_mf_time_spine
  WHERE metric_time__alien_day = '2020-01-01'
)

SELECT
  SUM(__bookings) AS bookings
FROM filtered_fct_bookings
SETTINGS join_use_nulls = 1
