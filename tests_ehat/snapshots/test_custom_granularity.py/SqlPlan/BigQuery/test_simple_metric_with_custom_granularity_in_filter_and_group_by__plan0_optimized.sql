test_name: test_simple_metric_with_custom_granularity_in_filter_and_group_by
test_filename: test_custom_granularity.py
docstring:
  Simple metric queried with a filter on a custom grain, where that grain is also used in the group by.
sql_engine: BigQuery
---
-- Metric Time Dimension 'ds'
-- Join to Custom Granularity Dataset
SELECT
  mf_time_spine.alien_day AS metric_time__alien_day
  , SUM(fct_bookings_rows.__bookings) AS bookings
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  SELECT
    1 AS __bookings
    , TIMESTAMP_TRUNC(ds, day) AS ds__day
  FROM ***************************.fct_bookings
) fct_bookings_rows
LEFT OUTER JOIN
  ***************************.mf_time_spine
ON
  fct_bookings_rows.ds__day = mf_time_spine.ds
WHERE mf_time_spine.alien_day = '2020-01-01'
GROUP BY
  metric_time__alien_day
