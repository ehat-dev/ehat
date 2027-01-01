test_name: test_join_to_time_spine_with_filter_not_in_group_by_using_agg_time_and_metric_time
test_filename: test_fill_nulls_with_rendering.py
sql_engine: ClickHouse
---
SELECT
  subq_23.metric_time__day AS metric_time__day
  , subq_18.__bookings_join_to_time_spine_with_tiered_filters AS bookings_join_to_time_spine_with_tiered_filters
FROM (
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine time_spine_src_28006
  WHERE (
    ds >= '2020-01-02'
  ) AND (
    ds <= '2020-01-02'
  ) AND (
    toStartOfMonth(ds) > '2020-01-01'
  )
) subq_23
LEFT OUTER JOIN (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , SUM(1) AS __bookings_join_to_time_spine_with_tiered_filters
  FROM ***************************.fct_bookings bookings_source_src_28000
  WHERE (
    toStartOfDay(ds) >= '2020-01-02'
  ) AND (
    toStartOfDay(ds) <= '2020-01-02'
  ) AND (
    toStartOfMonth(ds) > '2020-01-01'
  )
  GROUP BY
    toStartOfDay(ds)
) subq_18
ON
  subq_23.metric_time__day = subq_18.metric_time__day
SETTINGS join_use_nulls = 1
