test_name: test_time_offset_metric_with_time_constraint
test_filename: test_derived_metric_rendering.py
sql_engine: Databricks
---
-- Join to Time Spine Dataset
SELECT
  mf_time_spine.ds AS metric_time__day
  , bookings_by_day.__bookings AS bookings_5_day_lag
FROM ***************************.mf_time_spine
INNER JOIN (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , SUM(1) AS __bookings
  FROM ***************************.fct_bookings
  WHERE ds >= CAST('2019-12-14' AS TIMESTAMP) AND ds < CAST('2019-12-29' AS TIMESTAMP)
  GROUP BY
    DATE_TRUNC('day', ds)
) bookings_by_day
ON
  DATEADD(day, -5, mf_time_spine.ds) = bookings_by_day.metric_time__day
WHERE mf_time_spine.ds BETWEEN '2019-12-19' AND '2020-01-02'
