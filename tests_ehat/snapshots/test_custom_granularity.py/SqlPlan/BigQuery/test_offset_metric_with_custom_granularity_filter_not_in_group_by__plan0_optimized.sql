test_name: test_offset_metric_with_custom_granularity_filter_not_in_group_by
test_filename: test_custom_granularity.py
sql_engine: BigQuery
---
WITH mf_time_spine_rows AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
    , alien_day AS metric_time__alien_day
  FROM ***************************.mf_time_spine
)

, filtered_mf_time_spine AS (
  SELECT
    metric_time__day
  FROM mf_time_spine_rows
  WHERE metric_time__alien_day = '2020-01-01'
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  SELECT
    1 AS __bookings
    , TIMESTAMP_TRUNC(ds, day) AS ds__day
  FROM ***************************.fct_bookings
)

, bookings_by_day AS (
  -- Metric Time Dimension 'ds'
  -- Join to Custom Granularity Dataset
  SELECT
    fct_bookings_rows.ds__day AS metric_time__day
    , SUM(fct_bookings_rows.__bookings) AS __bookings
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    ***************************.mf_time_spine
  ON
    fct_bookings_rows.ds__day = mf_time_spine.ds
  GROUP BY
    metric_time__day
)

, bookings_5_days_ago_by_day AS (
  -- Join to Time Spine Dataset
  SELECT
    filtered_mf_time_spine.metric_time__day AS metric_time__day
    , bookings_by_day.__bookings AS bookings_5_days_ago
  FROM filtered_mf_time_spine
  INNER JOIN
    bookings_by_day
  ON
    DATE_SUB(CAST(filtered_mf_time_spine.metric_time__day AS DATETIME), INTERVAL 5 day) = bookings_by_day.metric_time__day
)

SELECT
  metric_time__day
  , bookings_5_days_ago AS bookings_5_day_lag
FROM bookings_5_days_ago_by_day
