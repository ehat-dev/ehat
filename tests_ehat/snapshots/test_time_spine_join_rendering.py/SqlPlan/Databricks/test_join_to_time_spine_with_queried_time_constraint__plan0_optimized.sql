test_name: test_join_to_time_spine_with_queried_time_constraint
test_filename: test_time_spine_join_rendering.py
docstring:
  Test case where metric that fills nulls is queried with metric time and a time constraint. Should apply constraint twice.
sql_engine: Databricks
---
-- Join to Time Spine Dataset
SELECT
  mf_time_spine.ds AS metric_time__day
  , COALESCE(bookings_fill_nulls_with_0_by_day.__bookings_fill_nulls_with_0, 0) AS bookings_fill_nulls_with_0
FROM ***************************.mf_time_spine
LEFT OUTER JOIN (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , SUM(1) AS __bookings_fill_nulls_with_0
  FROM ***************************.fct_bookings
  WHERE ds >= CAST('2020-01-03' AS TIMESTAMP) AND ds < CAST('2020-01-06' AS TIMESTAMP)
  GROUP BY
    DATE_TRUNC('day', ds)
) bookings_fill_nulls_with_0_by_day
ON
  mf_time_spine.ds = bookings_fill_nulls_with_0_by_day.metric_time__day
WHERE mf_time_spine.ds BETWEEN '2020-01-03' AND '2020-01-05'
