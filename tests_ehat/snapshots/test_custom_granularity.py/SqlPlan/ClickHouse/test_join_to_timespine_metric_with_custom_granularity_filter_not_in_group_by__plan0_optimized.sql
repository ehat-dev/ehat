test_name: test_join_to_timespine_metric_with_custom_granularity_filter_not_in_group_by
test_filename: test_custom_granularity.py
sql_engine: ClickHouse
---
WITH mf_time_spine_rows AS (
  SELECT
    ds AS metric_time__day
    , alien_day AS metric_time__alien_day
  FROM ***************************.mf_time_spine
)

, filtered_mf_time_spine AS (
  SELECT
    metric_time__day
  FROM mf_time_spine_rows
  WHERE metric_time__alien_day = '2020-01-02'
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
    , fct_bookings_rows.ds__day AS metric_time__day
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
    , metric_time__day
  FROM fct_bookings_with_mf_time_spine
  WHERE metric_time__alien_day = '2020-01-02'
)

, bookings_join_to_time_spine_by_day AS (
  SELECT
    metric_time__day
    , SUM(__bookings_join_to_time_spine) AS __bookings_join_to_time_spine
  FROM filtered_fct_bookings
  GROUP BY
    metric_time__day
)

SELECT
  filtered_mf_time_spine.metric_time__day AS metric_time__day
  , bookings_join_to_time_spine_by_day.__bookings_join_to_time_spine AS bookings_join_to_time_spine
FROM filtered_mf_time_spine
LEFT OUTER JOIN
  bookings_join_to_time_spine_by_day
ON
  filtered_mf_time_spine.metric_time__day = bookings_join_to_time_spine_by_day.metric_time__day
SETTINGS join_use_nulls = 1
