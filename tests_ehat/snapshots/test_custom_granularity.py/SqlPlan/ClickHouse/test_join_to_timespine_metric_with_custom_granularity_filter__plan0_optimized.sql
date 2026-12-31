test_name: test_join_to_timespine_metric_with_custom_granularity_filter
test_filename: test_custom_granularity.py
sql_engine: ClickHouse
---
WITH mf_time_spine_rows AS (
  SELECT
    alien_day AS metric_time__alien_day
  FROM ***************************.mf_time_spine
)

, filtered_mf_time_spine AS (
  SELECT
    metric_time__alien_day
  FROM mf_time_spine_rows
  WHERE metric_time__alien_day = '2020-01-01'
)

, distinct_alien_day AS (
  SELECT
    metric_time__alien_day
  FROM filtered_mf_time_spine
  GROUP BY
    metric_time__alien_day
)

, fct_bookings_rows AS (
  SELECT
    1 AS __bookings_join_to_time_spine
    , toStartOfDay(ds) AS ds__day
  FROM ***************************.fct_bookings
)

, fct_bookings_with_mf_time_spine AS (
  SELECT
    mf_time_spine.alien_day AS metric_time__alien_day
    , fct_bookings_rows.__bookings_join_to_time_spine AS bookings_join_to_time_spine
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    ***************************.mf_time_spine
  ON
    fct_bookings_rows.ds__day = mf_time_spine.ds
)

, filtered_fct_bookings AS (
  SELECT
    bookings_join_to_time_spine AS __bookings_join_to_time_spine
    , metric_time__alien_day
  FROM fct_bookings_with_mf_time_spine
  WHERE metric_time__alien_day = '2020-01-01'
)

, bookings_join_to_time_spine_by_alien_day AS (
  SELECT
    metric_time__alien_day
    , SUM(__bookings_join_to_time_spine) AS __bookings_join_to_time_spine
  FROM filtered_fct_bookings
  GROUP BY
    metric_time__alien_day
)

SELECT
  distinct_alien_day.metric_time__alien_day AS metric_time__alien_day
  , bookings_join_to_time_spine_by_alien_day.__bookings_join_to_time_spine AS bookings_join_to_time_spine
FROM distinct_alien_day
LEFT OUTER JOIN
  bookings_join_to_time_spine_by_alien_day
ON
  distinct_alien_day.metric_time__alien_day = bookings_join_to_time_spine_by_alien_day.metric_time__alien_day
SETTINGS join_use_nulls = 1
