test_name: test_derived_metric_with_offset_window_and_granularity
test_filename: test_derived_metric_rendering.py
sql_engine: BigQuery
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , TIMESTAMP_TRUNC(ds, quarter) AS metric_time__quarter
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_by_quarter AS (
  SELECT
    metric_time__quarter
    , SUM(__bookings) AS bookings
  FROM fct_bookings_rows
  GROUP BY
    metric_time__quarter
)

, bookings_2_weeks_ago_by_quarter AS (
  -- Join to Time Spine Dataset
  SELECT
    TIMESTAMP_TRUNC(mf_time_spine.ds, quarter) AS metric_time__quarter
    , SUM(fct_bookings_rows.__bookings) AS bookings_2_weeks_ago
  FROM ***************************.mf_time_spine
  INNER JOIN
    fct_bookings_rows
  ON
    DATE_SUB(CAST(mf_time_spine.ds AS DATETIME), INTERVAL 14 day) = fct_bookings_rows.metric_time__day
  GROUP BY
    metric_time__quarter
)

, bookings_and_more_by_quarter AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(bookings_by_quarter.metric_time__quarter, bookings_2_weeks_ago_by_quarter.metric_time__quarter) AS metric_time__quarter
    , MAX(bookings_by_quarter.bookings) AS bookings
    , MAX(bookings_2_weeks_ago_by_quarter.bookings_2_weeks_ago) AS bookings_2_weeks_ago
  FROM bookings_by_quarter
  FULL OUTER JOIN
    bookings_2_weeks_ago_by_quarter
  ON
    bookings_by_quarter.metric_time__quarter = bookings_2_weeks_ago_by_quarter.metric_time__quarter
  GROUP BY
    metric_time__quarter
)

SELECT
  metric_time__quarter
  , bookings - bookings_2_weeks_ago AS bookings_growth_2_weeks
FROM bookings_and_more_by_quarter
