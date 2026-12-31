test_name: test_join_to_timespine_metric_with_custom_granularity_filter_not_in_group_by
test_filename: test_custom_granularity.py
sql_engine: ClickHouse
---
SELECT
  subq_25.metric_time__day AS metric_time__day
  , subq_20.__bookings_join_to_time_spine AS bookings_join_to_time_spine
FROM (
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine time_spine_src_28006
  WHERE alien_day = '2020-01-02'
) subq_25
LEFT OUTER JOIN (
  SELECT
    subq_14.ds__day AS metric_time__day
    , SUM(subq_14.__bookings_join_to_time_spine) AS __bookings_join_to_time_spine
  FROM (
    SELECT
      1 AS __bookings_join_to_time_spine
      , toStartOfDay(ds) AS ds__day
    FROM ***************************.fct_bookings bookings_source_src_28000
  ) subq_14
  LEFT OUTER JOIN
    ***************************.mf_time_spine subq_15
  ON
    subq_14.ds__day = subq_15.ds
  WHERE subq_15.alien_day = '2020-01-02'
  GROUP BY
    subq_14.ds__day
) subq_20
ON
  subq_25.metric_time__day = subq_20.metric_time__day
SETTINGS join_use_nulls = 1
