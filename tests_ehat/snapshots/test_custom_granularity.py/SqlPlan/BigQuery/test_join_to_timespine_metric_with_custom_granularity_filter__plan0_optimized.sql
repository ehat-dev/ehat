test_name: test_join_to_timespine_metric_with_custom_granularity_filter
test_filename: test_custom_granularity.py
sql_engine: BigQuery
---
WITH mf_time_spine_rows AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    alien_day AS metric_time__alien_day
  FROM ***************************.mf_time_spine
)

, distinct_alien_day AS (
  SELECT
    metric_time__alien_day
  FROM mf_time_spine_rows
  WHERE metric_time__alien_day = '2020-01-01'
  GROUP BY
    metric_time__alien_day
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  SELECT
    1 AS __bookings_join_to_time_spine
    , TIMESTAMP_TRUNC(ds, day) AS ds__day
  FROM ***************************.fct_bookings
)

, fct_bookings_with_mf_time_spine AS (
  -- Metric Time Dimension 'ds'
  -- Join to Custom Granularity Dataset
  SELECT
    mf_time_spine.alien_day AS metric_time__alien_day
    , fct_bookings_rows.__bookings_join_to_time_spine AS bookings_join_to_time_spine
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    ***************************.mf_time_spine
  ON
    fct_bookings_rows.ds__day = mf_time_spine.ds
)

, bookings_join_to_time_spine_by_alien_day AS (
  SELECT
    metric_time__alien_day
    , SUM(bookings_join_to_time_spine) AS __bookings_join_to_time_spine
  FROM fct_bookings_with_mf_time_spine
  WHERE metric_time__alien_day = '2020-01-01'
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
