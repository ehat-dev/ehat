test_name: test_simple_join_to_time_spine
test_filename: test_time_spine_join_rendering.py
sql_engine: BigQuery
---
-- Join to Time Spine Dataset
SELECT
  mf_time_spine.ds AS metric_time__day
  , bookings_join_to_time_spine_by_day.__bookings_join_to_time_spine AS bookings_join_to_time_spine
FROM ***************************.mf_time_spine
LEFT OUTER JOIN (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , SUM(1) AS __bookings_join_to_time_spine
  FROM ***************************.fct_bookings
  GROUP BY
    metric_time__day
) bookings_join_to_time_spine_by_day
ON
  mf_time_spine.ds = bookings_join_to_time_spine_by_day.metric_time__day
