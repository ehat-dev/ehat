test_name: test_simple_metric_with_custom_granularity_in_filter_and_group_by
test_filename: test_custom_granularity.py
docstring:
  Simple metric queried with a filter on a custom grain, where that grain is also used in the group by.
sql_engine: BigQuery
---
-- Metric Time Dimension 'ds'
-- Join to Custom Granularity Dataset
-- Select: ['__bookings', 'metric_time__alien_day']
-- Constrain Output with WHERE
-- Select: ['__bookings', 'metric_time__alien_day']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  subq_9.alien_day AS metric_time__alien_day
  , SUM(subq_8.__bookings) AS bookings
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  SELECT
    1 AS __bookings
    , TIMESTAMP_TRUNC(ds, day) AS ds__day
  FROM ***************************.fct_bookings bookings_source_src_28000
) subq_8
LEFT OUTER JOIN
  ***************************.mf_time_spine subq_9
ON
  subq_8.ds__day = subq_9.ds
WHERE subq_9.alien_day = '2020-01-01'
GROUP BY
  metric_time__alien_day
